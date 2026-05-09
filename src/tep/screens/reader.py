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
    help_id = "reader"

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
        self._linked_searching = False  # True while bg search in progress
        self._linked_progress = 0  # 0-100%
        self._lines: list[str] = []
        self._scroll_offset = 0
        self._scroll_x = 0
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
            bg.submit_imap(key, self.account_id,
                           self._fetch_message_bg, client,
                           urgent=True)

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
        """Auto-start linked search based on config mode."""
        if self._linked_loaded or not self._raw_msg:
            return
        mode = self.config.linked_check
        if mode == "none":
            # Check cache only — show cached data without searching
            self._load_linked_from_cache()
            self._linked_loaded = True
            return
        self._do_start_linked_search(mode)

    def _load_linked_from_cache(self):
        """Load linked data from cache if available."""
        if not self.cache:
            return
        cached = self.cache.get_linked_uids(
            self.account_id, self.folder_raw, self.msg_info.uid)
        if cached is not None:
            current_str = str(self.msg_info.uid).strip()
            self._linked_by_folder = {}
            for f, uids in cached.items():
                if f == self.folder_raw:
                    uids = [u for u in uids
                            if (u.decode() if isinstance(u, bytes)
                                else str(u)).strip() != current_str]
                if uids:
                    self._linked_by_folder[f] = uids
            self._build_lines()

    def _do_start_linked_search(self, mode: str):
        """Core linked search: check cache first, then bg search."""
        if not self._raw_msg:
            return

        # Check cache first (skip if we already have data from a prior search)
        if not self._linked_by_folder:
            self._load_linked_from_cache()
            if self._linked_by_folder:
                self._linked_loaded = True
                return

        # Collect message IDs from thread headers
        msg_ids = []
        for header in ("Message-ID", "In-Reply-To", "References"):
            val = self._raw_msg.get(header, "")
            if val:
                msg_ids.extend(val.split())
        if not msg_ids:
            self._linked_loaded = True
            return
        self._linked_searching = True
        self._linked_progress = 0
        self._linked_check_mode = mode
        from tep.bg_fetch import instance as bg
        if bg:
            key = ("linked", self.account_id, self.folder_raw,
                   self.msg_info.uid)
            # Don't start if another linked search is running/queued
            if bg.has_pending_prefix(("linked", self.account_id)):
                self._linked_searching = False
                return
            bg.submit_imap(key, self.account_id,
                           self._search_linked_bg, msg_ids)

    def _search_linked_bg(self, msg_ids):
        """Search for linked messages across folders in background."""
        client = self.connections.get(self.account_id)
        if not client:
            return {}
        current_str = str(self.msg_info.uid).strip()
        mode = getattr(self, "_linked_check_mode", "quick")

        result = {}  # folder_raw → [uid_bytes]
        searched = set()

        def _search_folder(folder):
            if not folder or folder in searched:
                return
            searched.add(folder)
            try:
                uids = client.search_thread(folder, msg_ids)
                if folder == self.folder_raw:
                    uids = [u for u in uids
                            if (u.decode() if isinstance(u, bytes)
                                else str(u)).strip() != current_str]
                if uids:
                    result[folder] = uids
                    self._linked_by_folder = dict(result)
            except Exception:
                pass

        # Priority folders: INBOX, Sent, Archive, current
        sent = None
        archive = None
        try:
            sent = client.find_sent_folder()
        except Exception:
            pass
        try:
            for f in client.get_folders():
                low = f.raw_name.lower()
                if low in ("archive", "inbox.archive", "[gmail]/all mail"):
                    archive = f.raw_name
                    break
        except Exception:
            pass

        priority = [f for f in ["INBOX", sent, archive, self.folder_raw]
                    if f]
        total_priority = len(priority)
        for i, folder in enumerate(priority):
            _search_folder(folder)
            self._linked_progress = int((i + 1) * 100 / total_priority)
            if i > 0:
                self._notify_main_loop()

        # Full mode: search remaining folders
        if mode == "full":
            try:
                folders = client.get_folders()
                total = len(folders)
                for i, f in enumerate(folders):
                    _search_folder(f.raw_name)
                    self._linked_progress = int((i + 1) * 100 / total)
                    if (i + 1) % 3 == 0:
                        self._notify_main_loop()
            except Exception:
                pass

        return result

    @staticmethod
    def _notify_main_loop():
        """Wake main loop for progress re-render."""
        import os as _os
        from tep.bg_fetch import instance as bg
        if bg:
            try:
                _os.write(bg._notify_w, b"\x01")
            except (BlockingIOError, OSError):
                pass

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
            self._linked_searching = False
            self._linked_by_folder = result or {}
            # Cache result (including empty — avoids re-scanning)
            if self.cache:
                self.cache.set_linked_uids(
                    self.account_id, self.folder_raw,
                    self.msg_info.uid, self._linked_by_folder)
            self._build_lines()
            return True
        return False

    def _build_lines(self):
        """Build display lines from parsed message."""
        p = self._parsed
        if not p:
            self._lines = [_("(failed to load message)")]
            return

        from tep.utils import sanitize, format_email_addr
        from tep.theme import theme as T
        E = T.reset
        lines = []
        lines.append(f"{T.bold}{_('From:')}{E} {format_email_addr(sanitize(p.from_addr))}")
        lines.append(f"{T.bold}{_('To:')}{E} {format_email_addr(sanitize(p.to_addr))}")
        if p.cc_addr:
            lines.append(f"{T.bold}{_('Cc:')}{E} {format_email_addr(sanitize(p.cc_addr))}")
        lines.append(f"{T.bold}{_('Date:')}{E} {format_date_full(p.date)}")
        lines.append(f"{T.bold}{_('Subject:')}{E} {sanitize(p.subject)}")

        # Encryption status
        if p.pgp_encrypted:
            lines.append(f"{T.bold}{_('Encryption:')}{E} {T.success}{_('encrypted')}{E}")

        # Signature status
        sig = p.signature_status or _("none")
        if sig == _("verified"):
            sig_display = f"{T.success}{sig}{E}"
            if p.signature_info:
                sig_display += f" ({p.signature_info})"
        elif sig == _("invalid"):
            sig_display = f"{T.error}{sig}{E}"
        elif sig in (_("not verified — key not found"), _("present, not verified")):
            sig_display = f"{T.warning}{sig}{E}"
        else:
            sig_display = f"{T.muted}{sig}{E}"
        lines.append(f"{T.bold}{_('Signature:')}{E} {sig_display}")

        # Linked messages (thread)
        if not self._skip_linked:
            if self._linked_searching and not self._linked_by_folder:
                pct = self._linked_progress
                lines.append(f"{T.bold}{_('Linked:')}{E} {T.muted}{_('checking {pct}%').format(pct=pct)}{E}")
            elif self._linked_by_folder:
                total = sum(len(v) for v in self._linked_by_folder.values())
                if self._linked_searching:
                    pct = self._linked_progress
                    lines.append(f"{T.bold}{_('Linked:')}{E} {T.accent}{total}{E} {_('messages (l to view)')} {T.muted}({pct}%){E}")
                else:
                    lines.append(f"{T.bold}{_('Linked:')}{E} {T.accent}{total}{E} {_('messages (l to view)')}")
            elif self._linked_loaded:
                lines.append(f"{T.bold}{_('Linked:')}{E} {T.muted}{_('none')}{E}")

        # Body
        self._body_start = len(lines)
        body = p.text_body or _("(empty message)")
        for line in body.splitlines():
            lines.append(line)
        self._body_end = len(lines)

        # Attachments
        if p.attachments:
            lines.append("")
            lines.append(f"{T.muted}{_('--- Attachments ---')}{E}")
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
        return f"/{ai}/{self.folder_raw}/#{self.msg_info.uid}"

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
        elif self._linked_searching:
            self._build_lines()

        from tep.display import (_border_top, _border_bottom, _pad_row,
                                 _BG_EVEN, _truncate_ansi)
        from tep.terminal import supports_utf8

        term_height = get_terminal_height() - 3
        term_width = get_terminal_width()
        utf8 = supports_utf8()
        body_start = getattr(self, "_body_start", 0)
        body_end = getattr(self, "_body_end", len(self._lines))
        body_lines = self._lines[body_start:body_end]
        footer_lines = self._lines[body_end:]

        # Fixed layout: header + border + body + border + status + footer + hint
        header_rows = sum(self._screen_lines(self._lines[i], term_width)
                          for i in range(body_start))
        footer_rows = sum(self._screen_lines(l, term_width) for l in footer_lines)
        # Always reserve 1 row for scroll status line
        # body_area = inside borders (including top+bottom padding)
        body_area = max(3, term_height - header_rows - 2 - 1 - footer_rows)

        # Render header
        for i in range(body_start):
            writeln(self._lines[i])

        # Top border
        writeln(_border_top(term_width, utf8))

        # Clamp scroll: last line visible at bottom of content area
        content_limit = body_area - 2  # minus top/bottom padding
        max_scroll = max(0, len(body_lines) - content_limit)
        if self._scroll_offset > max_scroll:
            self._scroll_offset = max_scroll

        # Render exactly body_area rows: 1 top pad + content + fill + 1 bottom pad
        scroll_x = self._scroll_x
        output_rows = 0

        # Top padding
        writeln(_pad_row("", term_width, _BG_EVEN))
        output_rows += 1

        # Content — render lines until body_area - 2 rows used (reserve bottom pad)
        content_limit = body_area - 2
        line_idx = self._scroll_offset
        visible_lines = 0
        while output_rows < body_area - 1 and line_idx < len(body_lines):
            line = body_lines[line_idx]
            if scroll_x > 0:
                line = line[scroll_x:] if scroll_x < len(line) else ""
            # Truncate to terminal width to avoid multi-row wrapping
            line = _truncate_ansi(line, term_width - 2)
            writeln(_pad_row(line, term_width, _BG_EVEN))
            output_rows += 1
            line_idx += 1
            visible_lines += 1

        # Fill remaining space (including bottom padding)
        while output_rows < body_area:
            writeln(_pad_row("", term_width, _BG_EVEN))
            output_rows += 1

        # Bottom border
        writeln(_border_bottom(term_width, utf8))

        # Scroll status (always 1 row)
        remaining = len(body_lines) - self._scroll_offset - visible_lines
        if remaining > 0:
            writeln(dim(_("-- {count} more lines (j/Down/Space) --").format(
                count=remaining)))
        else:
            writeln("")

        # Footer (attachments)
        for line in footer_lines:
            writeln(line)

        render_hint(self.get_hint())

    def scroll_down(self):
        """Scroll body down by one line. Clamping in render()."""
        self._scroll_offset += 1

    def scroll_up(self):
        """Scroll body up by one line."""
        if self._scroll_offset > 0:
            self._scroll_offset -= 1

    def _max_scroll_x(self) -> int:
        """Max horizontal scroll: longest body line minus visible width."""
        body_start = getattr(self, "_body_start", 0)
        body_end = getattr(self, "_body_end", len(self._lines))
        body_lines = self._lines[body_start:body_end]
        if not body_lines:
            return 0
        max_len = max(len(line) for line in body_lines)
        visible = get_terminal_width() - 4  # margins in _pad_row
        return max(0, max_len - visible)

    def scroll_right(self):
        """Scroll body right by one column."""
        max_x = self._max_scroll_x()
        if self._scroll_x < max_x:
            self._scroll_x += 1

    def scroll_left(self):
        """Scroll body left by one column."""
        if self._scroll_x > 0:
            self._scroll_x -= 1

    def page_right(self):
        """Scroll body right by half screen."""
        max_x = self._max_scroll_x()
        self._scroll_x = min(self._scroll_x + get_terminal_width() // 2, max_x)

    def page_left(self):
        """Scroll body left by half screen."""
        half = get_terminal_width() // 2
        self._scroll_x = max(0, self._scroll_x - half)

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

    def get_loading_progress(self) -> int:
        if self._bg_loading:
            return 50
        if self._linked_searching:
            return max(1, self._linked_progress)
        return 0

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
        return _("q:back h:help")


    # _MovePicker and _BulkMovePicker replaced by FolderPicker in _helpers.py
