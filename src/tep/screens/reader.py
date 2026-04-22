"""Message reader screen with scrolling and attachment navigation."""

import logging
import math
import os
import subprocess
import tempfile

from tep.config import Config
from tep.i18n import _
from tep.display import (
    PAGE_SIZE,
    render_hint,
    render_list_items,
    render_status,
    writeln,
    write,
)
from tep.imap_client import ImapClient, MessageInfo
from tep.input import confirm, read_input_cooked
from tep.mime_handler import Attachment, ParsedMessage, parse_message
from tep.screens.base import Screen, ScreenResult
from tep.utils import (
    bold,
    cyan,
    dim,
    format_date_full,
    format_size,
    get_terminal_height,
    get_terminal_width,
    green,
    red,
    yellow,
)

logger = logging.getLogger(__name__)


class ReaderScreen(Screen):
    _is_single_message = True  # commands auto-resolve to current message

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int, folder_raw: str, folder_name: str,
                 msg_info: MessageInfo,
                 all_uids: list[bytes] | None,
                 current_index: int,
                 cache=None,
                 skip_linked: bool = False):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folder_raw = folder_raw
        self.folder_name = folder_name
        self.msg_info = msg_info
        self.all_uids = all_uids  # None if nav not supported (e.g. NewMessages)
        self.cache = cache
        self.current_index = current_index
        self._skip_linked = skip_linked  # True when opened from linked list
        self._parsed: ParsedMessage | None = None
        self._raw_msg = None  # original email.message.Message for GPG verify
        self._last_verify_result = None
        self._linked_by_folder: dict[str, list[bytes]] = {}  # folder → UIDs
        self._linked_loaded = skip_linked  # already done if from linked list
        self._lines: list[str] = []
        self._scroll_offset = 0
        self._account_name = ""

        acc = config.get_account(account_id)
        if acc:
            self._account_name = acc.get("name", acc.get("login", "?"))

    def _load_message(self):
        """Load message. Try body cache first, then background IMAP fetch."""
        uid = self.msg_info.uid

        # Try body cache
        if self.cache and self.config.cache_bodies:
            from tep.cache import _crypto_params
            salt, enc = _crypto_params(self.config)
            raw = self.cache.get_message_body(
                self.account_id, self.folder_raw, uid, salt=salt)
            if raw:
                import email
                from tep.mime_handler import parse_raw_eml
                msg = parse_raw_eml(raw)
                self._on_message_loaded(msg)
                return

        # No cache — show headers immediately, fetch in background
        client = self.connections.get(self.account_id)
        if not client:
            self._parsed = ParsedMessage()
            self._parsed.text_body = _("(no connection)")
            self._parsed.from_addr = self.msg_info.sender
            self._parsed.subject = self.msg_info.subject
            self._parsed.signature_status = _("none")
            self._build_lines()
            return

        self._parsed = ParsedMessage()
        self._parsed.from_addr = self.msg_info.sender
        self._parsed.subject = self.msg_info.subject
        self._parsed.date = self.msg_info.date
        self._parsed.text_body = ""
        self._parsed.signature_status = _("none")
        self._build_lines()

        from tep.bg_fetch import instance as bg
        if bg:
            self._bg_loading = True
            key = ("message", self.account_id, self.folder_raw, uid)
            bg.submit(key, self._fetch_message_bg, client)

    def _fetch_message_bg(self, client):
        """Fetch and parse message in background thread."""
        msg = client.fetch_message(self.folder_raw, self.msg_info.uid)
        if not msg:
            return None
        try:
            client.mark_seen(self.msg_info.uid)
        except Exception:
            pass
        return msg

    def _on_message_loaded(self, msg):
        """Process fetched message (called from on_bg_result or cache hit)."""
        self._raw_msg = msg

        # Cache the raw bytes for next time
        if self.cache and self.config.cache_bodies:
            try:
                from tep.cache import _crypto_params
                salt, enc = _crypto_params(self.config)
                self.cache.set_message_body(
                    self.account_id, self.folder_raw,
                    self.msg_info.uid, msg.as_bytes(),
                    salt=salt, encrypt=enc)
            except Exception:
                pass

        try:
            self._parsed = parse_message(msg)
        except Exception as e:
            logger.error("Failed to parse message: %s", e)
            self._parsed = ParsedMessage()
            self._parsed.subject = self.msg_info.subject
            self._parsed.from_addr = self.msg_info.sender
            self._parsed.text_body = _("(message parse error: {error})").format(error=e)

        # Collect contacts
        if self.cache and self._parsed:
            from tep.cache import extract_addresses
            p = self._parsed
            addrs = extract_addresses(
                p.from_addr, p.to_addr, p.cc_addr,
                self._raw_msg.get("Bcc", "") if self._raw_msg else "",
                self._raw_msg.get("Reply-To", "") if self._raw_msg else "",
            )
            if addrs:
                self.cache.add_contacts(addrs)

        # Determine signature status
        p = self._parsed
        if p.pgp_signed:
            if not p.signature_status:
                acc = self.config.get_account(self.account_id)
                if acc and acc.get("gpg_verify_all"):
                    self._verify_signature()
                else:
                    p.signature_status = _("present, not verified")
        else:
            p.signature_status = _("none")

        self._build_lines()
        self._start_linked_search()

    def _start_linked_search(self):
        """Find linked/threaded messages in background."""
        if self._linked_loaded or not self._raw_msg:
            return

        # Check cache first
        if self.cache:
            cached = self.cache.get_linked_uids(
                self.account_id, self.folder_raw, self.msg_info.uid)
            if cached is not None:
                self._linked_loaded = True
                current = self.msg_info.uid.encode() if isinstance(
                    self.msg_info.uid, str) else self.msg_info.uid
                # cached is {folder: [uid, ...]}
                self._linked_by_folder = {
                    f: [u for u in uids if u != current]
                    for f, uids in cached.items()
                }
                # Remove empty folders
                self._linked_by_folder = {
                    f: u for f, u in self._linked_by_folder.items() if u}
                self._build_lines()
                return

        # Collect all message IDs from thread headers
        msg_ids = []
        for header in ("Message-ID", "In-Reply-To", "References"):
            val = self._raw_msg.get(header, "")
            if val:
                msg_ids.extend(val.split())
        if not msg_ids:
            self._linked_loaded = True
            return
        from tep.bg_fetch import instance as bg
        if bg:
            key = ("linked", self.account_id, self.folder_raw,
                   self.msg_info.uid)
            bg.submit(key, self._search_linked_bg, msg_ids)

    def _search_linked_bg(self, msg_ids):
        """Search for linked messages across folders in background thread."""
        client = self.connections.get(self.account_id)
        if not client:
            return {}
        current = self.msg_info.uid.encode() if isinstance(
            self.msg_info.uid, str) else self.msg_info.uid

        result = {}  # folder_raw → [uid_bytes]
        searched_folders = set()

        def _search_folder(folder):
            if folder in searched_folders:
                return
            searched_folders.add(folder)
            try:
                uids = client.search_thread(folder, msg_ids)
                filtered = [u for u in uids if u != current]
                if filtered:
                    result.setdefault(folder, []).extend(filtered)
            except Exception:
                pass

        # Search current folder
        _search_folder(self.folder_raw)

        # Search Sent folder (replies/forwards often there)
        try:
            sent = client.find_sent_folder()
            if sent:
                _search_folder(sent)
        except Exception:
            pass

        # Search INBOX
        _search_folder("INBOX")

        # Fallback: if no cross-folder results found by Message-ID,
        # try Subject-based search in other folders (for legacy messages
        # without In-Reply-To/References headers)
        if len(result) <= 1 and self.msg_info.subject:
            import re
            subj = re.sub(r'^(Re|Fwd|Fw):\s*', '', self.msg_info.subject,
                          flags=re.IGNORECASE).strip()
            if subj and len(subj) > 3:
                for folder in searched_folders:
                    if folder == self.folder_raw:
                        continue
                    try:
                        client.select_folder(folder)
                        status, data = client._conn.uid(
                            "search", None, f'SUBJECT "{subj}"')
                        if status == "OK" and data and data[0]:
                            uids = [u for u in data[0].split()
                                    if u != current]
                            if uids:
                                existing = {u for u in result.get(folder, [])}
                                new = [u for u in uids if u not in existing]
                                if new:
                                    result.setdefault(folder, []).extend(new)
                    except Exception:
                        pass

        return result

    def on_bg_result(self, key, result, error) -> bool:
        if (key[0] == "message" and key[1] == self.account_id
                and len(key) > 3 and key[3] == self.msg_info.uid):
            self._bg_loading = False
            if result:
                self._on_message_loaded(result)
            else:
                self._parsed.text_body = _("(failed to load message)")
                self._build_lines()
            return True
        if (key[0] == "linked" and key[1] == self.account_id
                and len(key) > 3 and key[3] == self.msg_info.uid):
            self._linked_loaded = True
            self._linked_by_folder = result or {}
            # Cache for all messages in the thread
            if self._linked_by_folder and self.cache:
                self.cache.set_linked_uids(
                    self.account_id, self.msg_info.uid,
                    self._linked_by_folder)
            self._build_lines()
            return True
        return False

    def _build_lines(self):
        """Build display lines from parsed message."""
        p = self._parsed
        if not p:
            self._lines = [_("(failed to load message)")]
            return

        from tep.utils import sanitize
        lines = []
        lines.append(f"{bold(_('From:'))} {sanitize(p.from_addr)}")
        lines.append(f"{bold(_('To:'))} {sanitize(p.to_addr)}")
        if p.cc_addr:
            lines.append(f"{bold(_('Cc:'))} {sanitize(p.cc_addr)}")
        lines.append(f"{bold(_('Date:'))} {format_date_full(p.date)}")
        lines.append(f"{bold(_('Subject:'))} {sanitize(p.subject)}")

        # Encryption status
        if p.pgp_encrypted:
            lines.append(f"{bold(_('Encryption:'))} {green(_('encrypted'))}")

        # Signature status
        sig = p.signature_status or _("none")
        if sig == _("verified"):
            sig_display = green(sig)
            if p.signature_info:
                sig_display += f" ({p.signature_info})"
        elif sig == _("invalid"):
            sig_display = red(sig)
        elif sig in (_("not verified — key not found"), _("present, not verified")):
            sig_display = yellow(sig)
        else:
            sig_display = dim(sig)
        lines.append(f"{bold(_('Signature:'))} {sig_display}")

        # Linked messages (thread) — hide when already inside linked list
        if self._linked_by_folder and not self._skip_linked:
            total = sum(len(v) for v in self._linked_by_folder.values())
            lines.append(f"{bold(_('Linked:'))} {cyan(str(total))} {_('messages (l to view)')}")

        lines.append("")

        # Body
        body = p.text_body or _("(empty message)")
        for line in body.splitlines():
            lines.append(line)

        # Attachments
        if p.attachments:
            lines.append("")
            lines.append(dim(_("--- Attachments ---")))
            for i, att in enumerate(p.attachments):
                idx = i % 10
                lines.append(f"[{idx}] {att.filename} ({format_size(att.size)})")

        self._lines = lines

    def _verify_signature(self):
        """Run GPG verification on the parsed message signature."""
        p = self._parsed
        if not p or not p.pgp_signed:
            return

        # PGP/MIME verification
        if p.pgp_signed_data and p.pgp_signature:
            from tep.services.gpg import verify_mime
            result = verify_mime(p.pgp_signed_data, p.pgp_signature)
            self._last_verify_result = result
            self._apply_verify_result(result)
            return

        # Inline PGP verification
        if p.pgp_inline_blocks:
            from tep.services.gpg import verify_inline
            for btype, block in p.pgp_inline_blocks:
                if btype == "signed":
                    result = verify_inline(block)
                    self._last_verify_result = result
                    self._apply_verify_result(result)
                    return  # use first signed block for status

    def _apply_verify_result(self, result: dict):
        p = self._parsed
        if result["valid"]:
            p.signature_status = _("verified")
            if result.get("uid"):
                p.signature_info = result["uid"]
        elif result.get("error") == "no_key":
            key_id = result.get("key_id", "")
            p.signature_status = _("key not found ({key_id})").format(key_id=key_id) if key_id else _("key not found")
            p.signature_info = ""
        else:
            p.signature_status = _("invalid")
            p.signature_info = ""

    def resolve_index(self, idx: int) -> str | None:
        """Reader always resolves to current message (index 0 or any)."""
        from tep.screens._helpers import account_index
        ai = account_index(self.config, self.account_id)
        return f"/{ai}/{self.folder_name}/#{self.msg_info.uid}"

    def on_messages_marked(self, refs: set, field: str, value):
        if (self.account_id, self.folder_raw, self.msg_info.uid) in refs:
            setattr(self.msg_info, field, value)
            self.modified = True

    def on_messages_deleted(self, deleted: set):
        if (self.account_id, self.folder_raw, self.msg_info.uid) in deleted:
            self.modified = True
            self._deleted = True  # flag for post-command navigation

    def on_messages_moved(self, moved: set):
        if (self.account_id, self.folder_raw, self.msg_info.uid) in moved:
            self.modified = True
            self._deleted = True  # same navigation as delete

    def get_breadcrumb(self) -> list[str]:
        return [self._account_name, self.folder_name, f"#{self.msg_info.uid}"]

    @staticmethod
    def _screen_lines(text: str, width: int) -> int:
        """How many terminal rows a line occupies (accounting for wrap)."""
        # Strip ANSI codes for length calculation
        import re
        clean = re.sub(r"\033\[[0-9;]*m", "", text)
        if not clean:
            return 1
        return max(1, (len(clean) + width - 1) // width)

    def render(self):
        if not self._parsed:
            self._load_message()

        term_height = get_terminal_height() - 3  # room for hint + breadcrumb + prompt
        term_width = get_terminal_width()

        # Output lines from scroll_offset, counting actual screen rows used
        screen_rows = 0
        lines_shown = 0
        for i in range(self._scroll_offset, len(self._lines)):
            line = self._lines[i]
            rows_needed = self._screen_lines(line, term_width)
            if screen_rows + rows_needed > term_height:
                break
            writeln(line)
            screen_rows += rows_needed
            lines_shown += 1

        # Scroll indicator
        remaining = len(self._lines) - self._scroll_offset - lines_shown
        if remaining > 0:
            writeln(dim(_("-- {count} more lines (j/Down/Space) --").format(count=remaining)))

        render_hint(self.get_hint(), self.get_loading_text())

    def _visible_line_count(self) -> int:
        """How many logical lines fit on screen from current offset."""
        term_height = get_terminal_height() - 3
        term_width = get_terminal_width()
        screen_rows = 0
        count = 0
        for i in range(self._scroll_offset, len(self._lines)):
            rows = self._screen_lines(self._lines[i], term_width)
            if screen_rows + rows > term_height:
                break
            screen_rows += rows
            count += 1
        return max(count, 1)

    def scroll_down(self):
        count = self._visible_line_count()
        if self._scroll_offset + count < len(self._lines):
            self._scroll_offset += count

    def scroll_up(self):
        count = self._visible_line_count()
        self._scroll_offset = max(0, self._scroll_offset - count)

    def handle_key(self, key: str) -> ScreenResult:
        # Digit: select attachment
        if key.isdigit() and self._parsed and self._parsed.attachments:
            idx = int(key)
            if 0 <= idx < len(self._parsed.attachments):
                from tep.screens.attachment import AttachmentScreen
                return ScreenResult.push(AttachmentScreen(
                    self.config, self._parsed.attachments[idx],
                    self.get_breadcrumb(),
                ))
        return ScreenResult.none()

    def get_command_prefill(self, cmd: str) -> str:
        """Return prefill string for command mode.
        Empty string means 'handle immediately, no : mode'."""
        if cmd == "move":
            return ""  # immediate — open folder picker directly
        if cmd == "mark-unread":
            return ""  # immediate — toggle current message to unread
        if cmd == "mark-important":
            return ""  # immediate — flag current message as important
        if cmd == "verify":
            return ""  # immediate — verify PGP signature
        if cmd == "linked":
            return ""  # immediate — show linked messages
        if cmd == "export":
            from tep.utils import message_eml_filename
            subject = self._parsed.subject if self._parsed else "message"
            filename = message_eml_filename(self.msg_info.uid, subject)
            path = os.path.expanduser(f"{self.config.downloads_dir}/{filename}")
            return f"export {path}"
        return cmd + " "

    # All command handlers in screens/commands/ — no handle_command override needed

    def _fetch_by_index(self, idx: int) -> MessageInfo | None:
        """Get message header by index — from cache first, IMAP as fallback."""
        if not self.all_uids or idx < 0 or idx >= len(self.all_uids):
            return None
        uid = self.all_uids[idx]
        uid_str = uid.decode() if isinstance(uid, bytes) else str(uid)

        # Try cache first
        if self.cache:
            from tep.cache import _crypto_params
            salt, enc = _crypto_params(self.config)
            cached = self.cache.get_messages_by_uids(
                self.account_id, self.folder_raw, [uid_str], salt=salt)
            if uid_str in cached:
                m = cached[uid_str]
                return MessageInfo(
                    m["uid"], m["sender"], m["subject"], m["date"],
                    m["unread"], m.get("flagged", False),
                    m.get("has_attachments", False),
                    m["size"], preview=m.get("preview", ""),
                )

        # Fallback to IMAP
        client = self.connections.get(self.account_id)
        if not client:
            return None
        msgs = client.fetch_headers(self.folder_raw, [uid])
        return msgs[0] if msgs else None

    def _go_next_or_quit(self) -> ScreenResult:
        """After delete: go to next message or quit to list."""
        if self.all_uids and self.current_index < len(self.all_uids):
            # Remove deleted UID
            self.all_uids.pop(self.current_index)
        if self.all_uids and self.current_index < len(self.all_uids):
            msg = self._fetch_by_index(self.current_index)
            if msg:
                return ScreenResult.replace(ReaderScreen(
                    self.config, self.connections,
                    self.account_id, self.folder_raw, self.folder_name,
                    msg, self.all_uids, self.current_index, self.cache,
                    skip_linked=self._skip_linked,
                ))
        return ScreenResult.quit()

    def go_next(self) -> ScreenResult:
        """Navigate to next message."""
        if not self.all_uids:
            writeln(dim(_("(navigation unavailable)")))
            return ScreenResult.none()
        next_idx = self.current_index + 1
        msg = self._fetch_by_index(next_idx)
        if msg:
            return ScreenResult.replace(ReaderScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.folder_name,
                msg, self.all_uids, next_idx, self.cache,
                skip_linked=self._skip_linked,
            ))
        writeln(dim(_("(last message)")))
        return ScreenResult.none()

    def go_prev(self) -> ScreenResult:
        """Navigate to previous message."""
        if not self.all_uids:
            writeln(dim(_("(navigation unavailable)")))
            return ScreenResult.none()
        prev_idx = self.current_index - 1
        msg = self._fetch_by_index(prev_idx)
        if msg:
            return ScreenResult.replace(ReaderScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.folder_name,
                msg, self.all_uids, prev_idx, self.cache,
                skip_linked=self._skip_linked,
            ))
        writeln(dim(_("(first message)")))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return _("q:back d:del r:reply f:fwd x:export v:verify u:unread i:flag h:help")


    # _MovePicker and _BulkMovePicker replaced by FolderPicker in _helpers.py
