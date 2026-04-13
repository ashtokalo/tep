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
        self._lines: list[str] = []
        self._scroll_offset = 0
        self._account_name = ""

        acc = config.get_account(account_id)
        if acc:
            self._account_name = acc.get("name", acc.get("login", "?"))

    def _load_message(self):
        """Fetch and parse the full message."""
        render_status("Загрузка письма...")
        client = self.connections.get(self.account_id)
        if not client:
            self._parsed = ParsedMessage()
            self._parsed.text_body = "(нет подключения)"
            self._build_lines()
            return
        msg = client.fetch_message(self.folder_raw, self.msg_info.uid)
        if not msg:
            self._parsed = ParsedMessage()
            self._parsed.text_body = "(не удалось загрузить письмо)"
            self._build_lines()
            return
        try:
            client.mark_seen(self.msg_info.uid)
            self._parsed = parse_message(msg)
        except Exception as e:
            logger.error("Failed to parse message: %s", e)
            self._parsed = ParsedMessage()
            self._parsed.subject = self.msg_info.subject
            self._parsed.from_addr = self.msg_info.sender
            self._parsed.text_body = f"(ошибка разбора письма: {e})"
        self._build_lines()

    def _build_lines(self):
        """Build display lines from parsed message."""
        p = self._parsed
        if not p:
            self._lines = ["(не удалось загрузить письмо)"]
            return

        lines = []
        lines.append(f"{bold('От:')} {p.from_addr}")
        lines.append(f"{bold('Кому:')} {p.to_addr}")
        if p.cc_addr:
            lines.append(f"{bold('Копия:')} {p.cc_addr}")
        lines.append(f"{bold('Дата:')} {format_date_full(p.date)}")
        lines.append(f"{bold('Тема:')} {p.subject}")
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

    def get_breadcrumb(self) -> list[str]:
        subject = self._parsed.subject if self._parsed else self.msg_info.subject
        return [self._account_name, self.folder_name, subject]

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

        render_hint(self.get_hint())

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
        if cmd == "save":
            subject = self._parsed.subject if self._parsed else "message"
            safe_name = "".join(c if c.isalnum() or c in " -_." else "_" for c in subject)[:50]
            path = os.path.expanduser(f"{self.config.downloads_dir}/{safe_name}.eml")
            return f"save {path}"
        return cmd + " "

    def handle_command(self, command: str) -> ScreenResult:
        parts = command.strip().split(None, 1)
        cmd = parts[0] if parts else ""
        args = parts[1].strip() if len(parts) > 1 else ""

        from tep.commands import CommandRegistry
        # Resolve first word
        resolved = cmd.lower()
        # Check common aliases
        alias_map = {
            "aa": "answer-all", "всем": "answer-all",
            "r": "answer", "ответить": "answer",
            "del": "delete", "удалить": "delete",
            "переслать": "forward",
            "сохранить": "save",
            "mv": "move", "переместить": "move",
            "написать": "compose", "new": "compose",
        }
        resolved = alias_map.get(resolved, resolved)

        if resolved == "answer-all":
            return self._handle_reply(reply_all=True)
        if resolved == "move":
            return self._handle_move()
        if resolved == "delete":
            return self._handle_delete()
        if resolved in ("answer", "reply"):
            return self._handle_reply(reply_all=False)
        if resolved == "forward":
            return self._handle_forward()
        if resolved == "save":
            return self._handle_save(args)
        if resolved == "compose":
            return self._handle_compose()
        if command in ("forward", "переслать"):
            return self._handle_forward()
        if command in ("save", "сохранить"):
            return self._handle_save()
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
        p = self._parsed

        to = p.from_addr
        cc = ""
        if reply_all and p.cc_addr:
            cc = p.cc_addr

        subject = p.subject
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"

        # Quote body
        quoted = "\n".join(f"> {line}" for line in (p.text_body or "").splitlines())
        body = f"\n\n{format_date_full(p.date)}, {p.from_addr}:\n{quoted}"

        return self._compose_and_send(to, cc, subject, body)

    def _handle_forward(self) -> ScreenResult:
        if not self._parsed:
            return ScreenResult.none()
        p = self._parsed
        subject = p.subject
        if not subject.lower().startswith("fwd:"):
            subject = f"Fwd: {subject}"

        body = (
            f"\n\n---------- Пересланное сообщение ----------\n"
            f"От: {p.from_addr}\n"
            f"Дата: {format_date_full(p.date)}\n"
            f"Тема: {p.subject}\n"
            f"Кому: {p.to_addr}\n\n"
            f"{p.text_body or ''}"
        )
        return self._compose_and_send("", "", subject, body)

    def _handle_compose(self) -> ScreenResult:
        """Compose new message."""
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
            subject = self._parsed.subject if self._parsed else "message"
            safe_name = "".join(c if c.isalnum() or c in " -_." else "_" for c in subject)[:50]
            path = os.path.expanduser(f"{self.config.downloads_dir}/{safe_name}.eml")

        path = os.path.expanduser(path)
        try:
            with open(path, "wb") as f:
                f.write(msg.as_bytes())
            writeln(f"Сохранено в {path}")
        except Exception as e:
            writeln(red(f"Ошибка: {e}"))

        return ScreenResult.none()

    def _handle_move(self) -> ScreenResult:
        """Show folder picker for move."""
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
        ))

    def _compose_and_send(self, to: str, cc: str, subject: str, body: str) -> ScreenResult:
        """Open editor, then send."""
        acc = self.config.get_account(self.account_id)
        if not acc:
            return ScreenResult.none()

        content = f"To: {to}\nCc: {cc}\nSubject: {subject}\n\n{body}"

        with tempfile.NamedTemporaryFile(mode="w", suffix=".eml", delete=False,
                                         encoding="utf-8") as f:
            f.write(content)
            tmp = f.name

        editor = self.config.get_editor()
        # Temporarily restore terminal for editor
        os.system(f"{editor} {tmp}")

        try:
            with open(tmp, "r", encoding="utf-8") as f:
                edited = f.read()
            os.unlink(tmp)
        except Exception:
            return ScreenResult.none()

        # Parse edited content
        header_part, _, body_part = edited.partition("\n\n")
        headers = {}
        for line in header_part.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip()] = v.strip()

        to_addrs = [a.strip() for a in headers.get("To", "").split(",") if a.strip()]
        cc_addrs = [a.strip() for a in headers.get("Cc", "").split(",") if a.strip()]
        subj = headers.get("Subject", subject)

        if not to_addrs:
            writeln(red("Нет получателя, отправка отменена"))
            return ScreenResult.none()

        if confirm("Отправить? (y/n)"):
            from tep.smtp_client import SmtpClient
            smtp = SmtpClient()
            err = smtp.connect_and_send(
                acc["smtp_server"], int(acc.get("smtp_port", 587)),
                acc["login"], acc["password"],
                acc["login"], to_addrs, cc_addrs, subj, body_part,
            )
            if err:
                writeln(red(err))
            else:
                writeln("Отправлено!")
        else:
            writeln("Отправка отменена. Сохранено в черновиках (если поддерживается).")

        return ScreenResult.none()

    def _fetch_by_index(self, idx: int) -> MessageInfo | None:
        """Fetch message header by index in all_uids."""
        if not self.all_uids or idx < 0 or idx >= len(self.all_uids):
            return None
        client = self.connections.get(self.account_id)
        if not client:
            return None
        uid = self.all_uids[idx]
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
        return "q-назад  →/←-след/пред  d-удалить  a-ответить  f-переслать  s-сохранить  h-помощь"


class _MovePicker(Screen):
    """Temporary screen for picking a target folder when moving messages."""

    def __init__(self, config, connections, account_id, folder_raw, uid,
                 folders, parent_crumbs):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folder_raw = folder_raw
        self.uid = uid
        self.folders = folders
        self._crumbs = parent_crumbs
        self.page = 0
        self.total_pages = math.ceil(len(folders) / PAGE_SIZE) if folders else 0

    def get_breadcrumb(self):
        return ["Переместить в"]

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
                    err = client.move_message(self.folder_raw, self.uid, target.raw_name)
                    if err:
                        writeln(red(err))
                    else:
                        writeln(f"Перемещено в {target.name}")
                        self.modified = True
                return ScreenResult.quit()
        return ScreenResult.none()


class _BulkMovePicker(Screen):
    """Folder picker for bulk move from message list."""

    def __init__(self, config, connections, cache,
                 account_id, folder_raw,
                 messages, all_uids, folders):
        self.config = config
        self.connections = connections
        self.cache = cache
        self.account_id = account_id
        self.folder_raw = folder_raw
        self.messages = messages  # list of (MessageInfo, absolute_index)
        self.all_uids = all_uids
        self.folders = folders
        self.page = 0
        self.total_pages = math.ceil(len(folders) / PAGE_SIZE) if folders else 0

    def get_breadcrumb(self):
        return [f"Переместить {len(self.messages)} писем в"]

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

                # Select folder once, move all
                client.select_folder(self.folder_raw)
                moved = 0
                for msg, abs_idx in sorted(self.messages, key=lambda x: x[1], reverse=True):
                    try:
                        quoted = f'"{target.raw_name}"' if " " in target.raw_name else target.raw_name
                        client._conn.uid("copy", msg.uid, quoted)
                        client._conn.uid("store", msg.uid, "+FLAGS", "(\\Deleted)")
                        moved += 1
                        if 0 <= abs_idx < len(self.all_uids):
                            self.all_uids.pop(abs_idx)
                    except Exception as e:
                        logger.error("Failed to move uid %s: %s", msg.uid, e)

                try:
                    client._conn.expunge()
                except Exception:
                    pass

                writeln(f"Перемещено в {target.name}: {moved}")
                self.modified = True
                return ScreenResult.quit()
        return ScreenResult.none()
