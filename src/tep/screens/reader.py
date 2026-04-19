"""Message reader screen with scrolling and attachment navigation."""

import logging
import math
import os
import subprocess
import tempfile

from tep.config import Config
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
    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int, folder_raw: str, folder_name: str,
                 msg_info: MessageInfo,
                 all_uids: list[bytes] | None,
                 current_index: int,
                 cache=None):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folder_raw = folder_raw
        self.folder_name = folder_name
        self.msg_info = msg_info
        self.all_uids = all_uids  # None if nav not supported (e.g. NewMessages)
        self.cache = cache
        self.current_index = current_index
        self._parsed: ParsedMessage | None = None
        self._raw_msg = None  # original email.message.Message for GPG verify
        self._last_verify_result = None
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
        if self.cache:
            raw = self.cache.get_message_body(
                self.account_id, self.folder_raw, uid)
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
            self._parsed.text_body = "(нет подключения)"
            self._parsed.from_addr = self.msg_info.sender
            self._parsed.subject = self.msg_info.subject
            self._parsed.signature_status = "нет"
            self._build_lines()
            return

        self._parsed = ParsedMessage()
        self._parsed.from_addr = self.msg_info.sender
        self._parsed.subject = self.msg_info.subject
        self._parsed.date = self.msg_info.date
        self._parsed.text_body = ""
        self._parsed.signature_status = "нет"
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
        if self.cache:
            try:
                self.cache.set_message_body(
                    self.account_id, self.folder_raw,
                    self.msg_info.uid, msg.as_bytes())
            except Exception:
                pass

        try:
            self._parsed = parse_message(msg)
        except Exception as e:
            logger.error("Failed to parse message: %s", e)
            self._parsed = ParsedMessage()
            self._parsed.subject = self.msg_info.subject
            self._parsed.from_addr = self.msg_info.sender
            self._parsed.text_body = f"(ошибка разбора письма: {e})"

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
                    p.signature_status = "есть, не проверялась"
        else:
            p.signature_status = "нет"

        self._build_lines()

    def on_bg_result(self, key, result, error) -> bool:
        if (key[0] == "message" and key[1] == self.account_id
                and len(key) > 3 and key[3] == self.msg_info.uid):
            self._bg_loading = False
            if result:
                self._on_message_loaded(result)
            else:
                self._parsed.text_body = "(не удалось загрузить письмо)"
                self._build_lines()
            return True
        return False

    def _build_lines(self):
        """Build display lines from parsed message."""
        p = self._parsed
        if not p:
            self._lines = ["(не удалось загрузить письмо)"]
            return

        from tep.utils import sanitize
        lines = []
        lines.append(f"{bold('От:')} {sanitize(p.from_addr)}")
        lines.append(f"{bold('Кому:')} {sanitize(p.to_addr)}")
        if p.cc_addr:
            lines.append(f"{bold('Копия:')} {sanitize(p.cc_addr)}")
        lines.append(f"{bold('Дата:')} {format_date_full(p.date)}")
        lines.append(f"{bold('Тема:')} {sanitize(p.subject)}")

        # Encryption status
        if p.pgp_encrypted:
            lines.append(f"{bold('Шифрование:')} {green('зашифровано')}")

        # Signature status
        sig = p.signature_status or "нет"
        if sig == "подтверждена":
            sig_display = green(sig)
            if p.signature_info:
                sig_display += f" ({p.signature_info})"
        elif sig == "недействительна":
            sig_display = red(sig)
        elif sig in ("не проверена — ключ не найден", "есть, не проверялась"):
            sig_display = yellow(sig)
        else:
            sig_display = dim(sig)
        lines.append(f"{bold('Подпись:')} {sig_display}")

        lines.append("")

        # Body
        body = p.text_body or "(пустое письмо)"
        for line in body.splitlines():
            lines.append(line)

        # Attachments
        if p.attachments:
            lines.append("")
            lines.append(dim("--- Вложения ---"))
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
            p.signature_status = "подтверждена"
            if result.get("uid"):
                p.signature_info = result["uid"]
        elif result.get("error") == "no_key":
            key_id = result.get("key_id", "")
            p.signature_status = f"ключ не найден ({key_id})" if key_id else "ключ не найден"
            p.signature_info = ""
        else:
            p.signature_status = "недействительна"
            p.signature_info = ""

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
            writeln(dim(f"-- ещё {remaining} строк (j/↓/Space) --"))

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
        if cmd == "export":
            from tep.utils import message_eml_filename
            subject = self._parsed.subject if self._parsed else "message"
            filename = message_eml_filename(self.msg_info.uid, subject)
            path = os.path.expanduser(f"{self.config.downloads_dir}/{filename}")
            return f"export {path}"
        return cmd + " "

    def handle_command(self, command: str) -> ScreenResult:
        from tep.screens._helpers import resolve_command
        resolved, args = resolve_command(command)

        if resolved == "reply-all":
            return self._handle_reply(reply_all=True)
        if resolved == "move":
            return self._handle_move(args)
        if resolved == "copy":
            return self._handle_copy(args)
        if resolved == "delete":
            return self._handle_delete()
        if resolved == "reply":
            return self._handle_reply(reply_all=False)
        if resolved == "forward":
            return self._handle_forward()
        if resolved == "export":
            return self._handle_save(args)
        if resolved == "compose":
            return self._handle_compose()
        if resolved in ("mark-read", "mark-unread"):
            return self._handle_set_seen(seen=(resolved == "mark-read"))
        if resolved in ("mark-important", "mark-not-important"):
            return self._handle_set_flagged(flagged=(resolved == "mark-important"))
        if resolved in ("verify", "проверить"):
            return self._handle_verify()
        return ScreenResult.none()

    def _handle_set_seen(self, seen: bool) -> ScreenResult:
        """Mark current message as read/unread."""
        client = self.connections.get(self.account_id)
        if not client:
            return ScreenResult.none()
        if seen:
            client.mark_seen(self.msg_info.uid)
        else:
            client.mark_unseen(self.msg_info.uid)
        self.msg_info.unread = not seen
        verb = "прочитано" if seen else "непрочитано"
        writeln(f"Помечено как {verb}.")
        self.modified = True
        return ScreenResult.none()

    def _handle_set_flagged(self, flagged: bool) -> ScreenResult:
        """Mark current message as important / not important."""
        client = self.connections.get(self.account_id)
        if not client:
            return ScreenResult.none()
        if flagged:
            client.mark_flagged(self.msg_info.uid)
        else:
            client.mark_unflagged(self.msg_info.uid)
        self.msg_info.flagged = flagged
        verb = "важное" if flagged else "неважное"
        writeln(f"Помечено как {verb}.")
        self.modified = True
        return ScreenResult.none()

    def _handle_verify(self) -> ScreenResult:
        """Manually verify PGP signature."""
        if not self._parsed:
            return ScreenResult.none()

        # If not detected as signed, try re-detection from raw message
        if not self._parsed.pgp_signed and self._raw_msg:
            from tep.mime_handler import _handle_pgp
            _handle_pgp(self._raw_msg, self._parsed)

        if not self._parsed.pgp_signed:
            ct = self._raw_msg.get_content_type() if self._raw_msg else "?"
            self._parsed.signature_status = f"нет (Content-Type: {ct})"
            self._build_lines()
            return ScreenResult.none()

        self._verify_signature()
        self._build_lines()

        # Offer keyserver fetch if key not found
        result = getattr(self, "_last_verify_result", None)
        if result and result.get("error") == "no_key" and result.get("key_id"):
            key_id = result["key_id"]
            if confirm(f"Загрузить ключ {key_id} с keyserver? (y/n)"):
                from tep.services.gpg import recv_from_keyserver
                render_status("Поиск ключа...")
                found, msg = recv_from_keyserver(key_id)
                if found:
                    writeln(green("Ключ загружен. Повторная проверка..."))
                    self._verify_signature()
                    self._build_lines()
                else:
                    writeln(red("Ключ не найден на keyserver."))

        return ScreenResult.none()

    def _handle_delete(self) -> ScreenResult:
        subject = self._parsed.subject if self._parsed else self.msg_info.subject
        if confirm(f'Удалить "{subject}"? (y/n)'):
            client = self.connections.get(self.account_id)
            if client:
                err = client.delete_message(self.folder_raw, self.msg_info.uid)
                if err:
                    writeln(red(err))
                    return ScreenResult.none()
                writeln("Удалено.")
                self.modified = True
                return self._go_next_or_quit()
        return ScreenResult.none()

    def _handle_reply(self, reply_all: bool = False) -> ScreenResult:
        if not self._parsed:
            return ScreenResult.none()
        from tep.services.compose import build_reply
        r = build_reply(self._parsed, reply_all)
        return self._compose_and_send(r["to"], r["cc"], r["subject"], r["body"])

    def _handle_forward(self) -> ScreenResult:
        if not self._parsed:
            return ScreenResult.none()
        from tep.services.compose import build_forward
        r = build_forward(self._parsed)
        return self._compose_and_send(r["to"], r["cc"], r["subject"], r["body"],
                                       attachments=r.get("attachments"))

    def _handle_compose(self) -> ScreenResult:
        return self._compose_and_send("", "", "", "\n")

    def _handle_save(self, path: str = "") -> ScreenResult:
        """Save message as .eml file. Path comes from command args."""
        client = self.connections.get(self.account_id)
        if not client:
            return ScreenResult.none()

        msg = client.fetch_message(self.folder_raw, self.msg_info.uid)
        if not msg:
            writeln(red("Не удалось загрузить письмо"))
            return ScreenResult.none()

        if not path:
            from tep.utils import message_eml_filename
            subject = self._parsed.subject if self._parsed else "message"
            filename = message_eml_filename(self.msg_info.uid, subject)
            path = os.path.expanduser(f"{self.config.downloads_dir}/{filename}")

        path = os.path.expanduser(path)
        try:
            with open(path, "wb") as f:
                f.write(msg.as_bytes())
            writeln(f"Сохранено в {path}")
        except Exception as e:
            writeln(red(f"Ошибка: {e}"))

        return ScreenResult.none()

    def _handle_move(self, target_path: str = "") -> ScreenResult:
        return self._handle_move_or_copy(target_path, copy_only=False)

    def _handle_copy(self, target_path: str = "") -> ScreenResult:
        return self._handle_move_or_copy(target_path, copy_only=True)

    def _handle_move_or_copy(self, target_path: str, copy_only: bool) -> ScreenResult:
        """Move or copy message. With path argument (/abs or ../rel) — direct,
        otherwise — show folder picker."""
        verb_err = "копирования" if copy_only else "перемещения"
        target_path = target_path.strip()
        if target_path and (target_path.startswith("/") or target_path.startswith("..")):
            from tep.services.resolve import resolve_folder_path
            account_id, folder_raw, folder_name = resolve_folder_path(
                self.config, self.connections, target_path,
                cur_account_id=self.account_id,
                cur_folder_name=self.folder_name,
            )
            if account_id is None:
                writeln(red(folder_raw))
                return ScreenResult.none()
            if account_id != self.account_id:
                writeln(red(f"{'Копирование' if copy_only else 'Перемещение'} между аккаунтами не поддерживается"))
                return ScreenResult.none()
            client = self.connections.get(self.account_id)
            if not client:
                return ScreenResult.none()
            if copy_only:
                err = client.copy_message(self.folder_raw, self.msg_info.uid, folder_raw)
            else:
                err = client.move_message(self.folder_raw, self.msg_info.uid, folder_raw)
            if err:
                writeln(red(err))
                return ScreenResult.none()
            if copy_only:
                writeln(f"Скопировано в {folder_name}.")
                return ScreenResult.none()
            writeln(f"Перемещено в {folder_name}.")
            self.modified = True
            return self._go_next_or_quit()

        folders = None
        # Try cache first
        if self.cache:
            from tep.imap_client import FolderInfo
            cached = self.cache.get_folders(self.account_id)
            if cached:
                folders = [FolderInfo(f["name"], f["raw_name"], f.get("unseen", 0), f.get("total", 0))
                           for f in cached]
        # Fallback to IMAP
        if not folders:
            client = self.connections.get(self.account_id)
            if not client:
                return ScreenResult.none()
            folders = client.get_folders()

        return ScreenResult.push(_MovePicker(
            self.config, self.connections,
            self.account_id, self.folder_raw, self.msg_info.uid,
            folders, self.get_breadcrumb(),
            copy_only=copy_only,
        ))

    def _compose_and_send(self, to: str, cc: str, subject: str, body: str,
                          attachments: list[tuple[str, bytes]] | None = None,
                          ) -> ScreenResult:
        """Interactive compose with header input + editor + preview menu."""
        from tep.screens._helpers import gpg_defaults, send_from_result, handle_send_result
        from tep.services.compose import compose_interactive
        acc = self.config.get_account(self.account_id)
        if not acc:
            return ScreenResult.none()

        gpg_key, gpg_sign, gpg_attach = gpg_defaults(acc)
        result = compose_interactive(self.config, to, cc, subject, body,
                                     attachments=attachments,
                                     signature=acc.get("signature", ""),
                                     gpg_key=gpg_key,
                                     gpg_sign_default=gpg_sign,
                                     gpg_attach_key_default=gpg_attach)
        if not result:
            return ScreenResult.none()

        if result.get("draft"):
            from tep.services.compose import save_draft
            imap = self.connections.get(self.account_id)
            err = save_draft(acc, imap, result)
            if err:
                writeln(red(err))
            else:
                writeln("Сохранено в черновики.")
            return ScreenResult.none()

        imap = self.connections.get(self.account_id)
        err = send_from_result(acc, imap, result)
        return handle_send_result(err)

    def _fetch_by_index(self, idx: int) -> MessageInfo | None:
        """Get message header by index — from cache first, IMAP as fallback."""
        if not self.all_uids or idx < 0 or idx >= len(self.all_uids):
            return None
        uid = self.all_uids[idx]
        uid_str = uid.decode() if isinstance(uid, bytes) else str(uid)

        # Try cache first
        if self.cache:
            cached = self.cache.get_messages_by_uids(
                self.account_id, self.folder_raw, [uid_str])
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
                ))
        return ScreenResult.quit()

    def go_next(self) -> ScreenResult:
        """Navigate to next message."""
        if not self.all_uids:
            writeln(dim("(навигация недоступна)"))
            return ScreenResult.none()
        next_idx = self.current_index + 1
        msg = self._fetch_by_index(next_idx)
        if msg:
            return ScreenResult.replace(ReaderScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.folder_name,
                msg, self.all_uids, next_idx, self.cache,
            ))
        writeln(dim("(последнее письмо)"))
        return ScreenResult.none()

    def go_prev(self) -> ScreenResult:
        """Navigate to previous message."""
        if not self.all_uids:
            writeln(dim("(навигация недоступна)"))
            return ScreenResult.none()
        prev_idx = self.current_index - 1
        msg = self._fetch_by_index(prev_idx)
        if msg:
            return ScreenResult.replace(ReaderScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.folder_name,
                msg, self.all_uids, prev_idx, self.cache,
            ))
        writeln(dim("(первое письмо)"))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  →/←-след/пред  d-удалить  r-ответить  f-переслать  x-сохранить  v-подпись  u-непрочитано  i-важное  h-помощь"


class _MovePicker(Screen):
    """Temporary screen for picking a target folder when moving/copying a message."""

    def __init__(self, config, connections, account_id, folder_raw, uid,
                 folders, parent_crumbs, copy_only: bool = False):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folder_raw = folder_raw
        self.uid = uid
        self.folders = folders
        self._crumbs = parent_crumbs
        self.copy_only = copy_only
        self.page = 0
        self.total_pages = math.ceil(len(folders) / PAGE_SIZE) if folders else 0

    def get_breadcrumb(self):
        return ["Скопировать в" if self.copy_only else "Переместить в"]

    def render(self):
        start = self.page * PAGE_SIZE
        page_items = self.folders[start:start + PAGE_SIZE]
        rows = [f.name for f in page_items]
        render_list_items(rows)
        render_hint("q-отмена  j/k-листать")

    def handle_key(self, key):
        if key.isdigit():
            idx = int(key)
            start = self.page * PAGE_SIZE
            page_items = self.folders[start:start + PAGE_SIZE]
            if 0 <= idx < len(page_items):
                target = page_items[idx]
                client = self.connections.get(self.account_id)
                if client:
                    if self.copy_only:
                        err = client.copy_message(self.folder_raw, self.uid, target.raw_name)
                        verb = "Скопировано в"
                    else:
                        err = client.move_message(self.folder_raw, self.uid, target.raw_name)
                        verb = "Перемещено в"
                    if err:
                        writeln(red(err))
                    else:
                        writeln(f"{verb} {target.name}")
                        if not self.copy_only:
                            self.modified = True
                return ScreenResult.quit()
        return ScreenResult.none()


class _BulkMovePicker(Screen):
    """Folder picker for bulk move/copy from message list."""

    def __init__(self, config, connections, cache,
                 account_id, folder_raw,
                 messages, all_uids, folders, copy_only: bool = False):
        self.config = config
        self.connections = connections
        self.cache = cache
        self.account_id = account_id
        self.folder_raw = folder_raw
        self.messages = messages  # list of (MessageInfo, absolute_index)
        self.all_uids = all_uids
        self.folders = folders
        self.copy_only = copy_only
        self.page = 0
        self.total_pages = math.ceil(len(folders) / PAGE_SIZE) if folders else 0

    def get_breadcrumb(self):
        verb = "Скопировать" if self.copy_only else "Переместить"
        return [f"{verb} {len(self.messages)} писем в"]

    def render(self):
        start = self.page * PAGE_SIZE
        page_items = self.folders[start:start + PAGE_SIZE]
        rows = [f.name for f in page_items]
        render_list_items(rows)
        render_hint("q-отмена  j/k-листать")

    def handle_key(self, key):
        if key.isdigit():
            idx = int(key)
            start = self.page * PAGE_SIZE
            page_items = self.folders[start:start + PAGE_SIZE]
            if 0 <= idx < len(page_items):
                target = page_items[idx]
                client = self.connections.get(self.account_id)
                if not client:
                    return ScreenResult.quit()

                uids = [msg.uid for msg, _ in sorted(self.messages, key=lambda x: x[1], reverse=True)]
                if self.copy_only:
                    n, _ = client.copy_batch(self.folder_raw, uids, target.raw_name)
                    writeln(f"Скопировано в {target.name}: {n}")
                else:
                    n, _ = client.move_batch(self.folder_raw, uids, target.raw_name)
                    # Remove moved UIDs from local list
                    for msg, abs_idx in sorted(self.messages, key=lambda x: x[1], reverse=True):
                        if 0 <= abs_idx < len(self.all_uids):
                            self.all_uids.pop(abs_idx)
                    writeln(f"Перемещено в {target.name}: {n}")
                    self.modified = True
                return ScreenResult.quit()
        return ScreenResult.none()
