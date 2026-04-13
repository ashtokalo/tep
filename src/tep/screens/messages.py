"""Message list screens: folder messages, new messages, search results."""

import logging
import math
import re
import time

from tep.config import Config
from tep.display import (
    PAGE_SIZE,
    format_message_row,
    render_hint,
    render_message_list,
    render_status,
    writeln,
)
from tep.imap_client import ImapClient, MessageInfo
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, red, yellow

logger = logging.getLogger(__name__)


class MessagesScreen(Screen):
    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int, folder_raw: str, folder_name: str,
                 cache=None):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folder_raw = folder_raw
        self.folder_name = folder_name
        self.cache = cache
        self.page = 0
        self.total_pages = 0
        self._all_uids: list[bytes] = []  # all UIDs, newest first
        self._page_messages: list[MessageInfo] = []  # current page only
        self._cached_page: int = -1  # which page is cached
        self._page_loaded_at: float = 0  # timestamp of last page fetch
        self._account_name = ""

        acc = config.get_account(account_id)
        if acc:
            self._account_name = acc.get("name", acc.get("login", "?"))

    def _get_client(self) -> ImapClient | None:
        if self.account_id in self.connections:
            return self.connections[self.account_id]
        return None

    def get_breadcrumb(self) -> list[str]:
        return [self._account_name, self.folder_name]

    def _load_uids(self):
        """Load all UIDs once (lightweight)."""
        render_status("Загрузка списка писем...")
        client = self._get_client()
        if client:
            self._all_uids = client.get_message_uids(self.folder_raw)
        else:
            self._all_uids = []
        self.total_pages = max(1, math.ceil(len(self._all_uids) / PAGE_SIZE))

    _PAGE_TTL = 60  # seconds before page cache is considered stale

    def _load_page(self):
        """Fetch headers only for current page (with SQLite cache)."""
        stale = (time.monotonic() - self._page_loaded_at) > self._PAGE_TTL
        if self._cached_page == self.page and not stale:
            return
        render_status("Загрузка...")
        start = self.page * PAGE_SIZE
        page_uids = self._all_uids[start : start + PAGE_SIZE]

        client = self._get_client()
        if client and page_uids:
            self._page_messages = client.fetch_headers(self.folder_raw, page_uids)
            # Fetch extra info (attachments flag + optional preview)
            if self._page_messages:
                extra = client.fetch_extra_info(
                    self.folder_raw, page_uids,
                    with_preview=self.config.message_list_preview,
                )
                for msg in self._page_messages:
                    info = extra.get(msg.uid, {})
                    msg.has_attachments = info.get("has_attachments", False)
                    msg.preview = info.get("preview", "")
                    if info.get("high_priority"):
                        msg.flagged = True
            # Save to SQLite cache
            if self.cache and self._page_messages:
                self.cache.set_messages(self.account_id, self.folder_raw, [
                    {"uid": m.uid, "sender": m.sender, "subject": m.subject,
                     "date": m.date, "unread": m.unread,
                     "flagged": m.flagged, "has_attachments": m.has_attachments,
                     "size": m.size, "preview": m.preview}
                    for m in self._page_messages
                ])
        elif self.cache:
            # IMAP unavailable — try SQLite cache
            cached = self.cache.get_messages(self.account_id, self.folder_raw)
            uid_set = {u.decode() if isinstance(u, bytes) else u for u in page_uids}
            self._page_messages = [
                MessageInfo(m["uid"], m["sender"], m["subject"],
                            m["date"], m["unread"], m.get("flagged", False),
                            m.get("has_attachments", False),
                            m["size"], preview=m.get("preview", ""))
                for m in cached if m["uid"] in uid_set
            ]
        else:
            self._page_messages = []

        self._cached_page = self.page
        self._page_loaded_at = time.monotonic()

    def invalidate(self):
        """Invalidate page cache — next render re-fetches headers from IMAP."""
        self._cached_page = -1
        self._page_loaded_at = 0

    def invalidate_full(self):
        """Full reset — reload UIDs and headers."""
        self._all_uids = []
        self._cached_page = -1
        self._page_messages = []
        self._page_loaded_at = 0

    def render(self):
        if not self._all_uids:
            self._load_uids()
        self._load_page()

        rows = []
        for msg in self._page_messages:
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                has_attachments=getattr(msg, "has_attachments", False),
                error=msg.error,
                preview=getattr(msg, "preview", ""),
            ))

        if not rows:
            writeln("(нет писем)")
        else:
            render_message_list(rows)

        render_hint(self.get_hint())

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            if 0 <= idx < len(self._page_messages):
                return self._open_message(idx)
        return ScreenResult.none()

    def handle_command(self, command: str) -> ScreenResult:
        parts = command.strip().split(None, 1)
        cmd = parts[0].lower() if parts else ""
        args = parts[1].strip() if len(parts) > 1 else ""

        alias_map = {
            "del": "delete", "удалить": "delete",
            "mv": "move", "переместить": "move",
            "cp": "copy", "копировать": "copy", "скопировать": "copy",
            "search": "grep", "поиск": "grep", "find": "grep",
            "ответить": "reply",
            "всем": "reply-all",
            "переслать": "forward",
            "написать": "compose", "new": "compose",
            "save": "export", "сохранить": "export",
        }
        cmd = alias_map.get(cmd, cmd)

        if cmd == "delete" and args:
            return self._handle_bulk_delete(args)
        if cmd == "move" and args:
            return self._handle_bulk_move(args)
        if cmd == "copy" and args:
            return self._handle_bulk_copy(args)
        if cmd == "grep" and args:
            return self._handle_grep(args)
        if cmd in ("reply", "reply-all", "forward") and args:
            return self._handle_reply_from_list(cmd, args)
        if cmd == "compose" and args:
            return self._handle_compose_from_draft(args)
        if cmd == "export" and args:
            return self._handle_bulk_export(args)
        return ScreenResult.none()

    def _handle_bulk_export(self, args: str) -> ScreenResult:
        """Export selected messages from current page to .eml files.
        'export 0 1' → save into config.downloads_dir.
        'export 0 1 ~/path' → save into the given directory."""
        import os
        from tep.utils import message_eml_filename

        raw = args.replace(",", " ")
        tokens = raw.split()

        # Optional destination dir as last token (anything non-numeric)
        dest_dir = None
        if tokens and not tokens[-1].lstrip("-").isdigit():
            dest_dir = tokens[-1]
            tokens = tokens[:-1]

        try:
            indices = sorted(set(int(x) for x in tokens if x))
        except ValueError:
            writeln(red("Укажите номера писем, например: export 0 1 [путь]"))
            return ScreenResult.none()

        valid = [i for i in indices if 0 <= i < len(self._page_messages)]
        if not valid:
            writeln(red("Нет писем с такими номерами"))
            return ScreenResult.none()

        save_dir = os.path.expanduser(dest_dir or self.config.downloads_dir)
        try:
            os.makedirs(save_dir, exist_ok=True)
        except Exception as e:
            writeln(red(f"Ошибка создания каталога: {e}"))
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        saved = 0
        for i in valid:
            mi = self._page_messages[i]
            msg = client.fetch_message(self.folder_raw, mi.uid)
            if not msg:
                writeln(red(f"#{mi.uid}: не удалось загрузить"))
                continue
            filename = message_eml_filename(mi.uid, mi.subject)
            path = os.path.join(save_dir, filename)
            try:
                with open(path, "wb") as f:
                    f.write(msg.as_bytes())
                writeln(f"Сохранено: {path}")
                saved += 1
            except Exception as e:
                writeln(red(f"#{mi.uid}: {e}"))

        if saved > 1:
            writeln(f"Всего сохранено: {saved}")
        return ScreenResult.none()

    def _handle_compose_from_draft(self, args: str) -> ScreenResult:
        """Open compose with fields pre-filled from a draft message."""
        try:
            idx = int(args.strip())
        except ValueError:
            writeln(red("Укажите номер письма, например: compose 0"))
            return ScreenResult.none()

        if idx < 0 or idx >= len(self._page_messages):
            writeln(red("Нет письма с таким номером"))
            return ScreenResult.none()

        msg_info = self._page_messages[idx]
        client = self._get_client()
        if not client:
            return ScreenResult.none()

        from tep.mime_handler import parse_message
        render_status("Загрузка черновика...")
        msg = client.fetch_message(self.folder_raw, msg_info.uid)
        if not msg:
            writeln(red("Не удалось загрузить письмо"))
            return ScreenResult.none()

        parsed = parse_message(msg)

        # Extract attachments from parsed message
        att_list = [(a.filename, a.data) for a in parsed.attachments]

        # Check priority/read-receipt from original headers
        priority = False
        read_receipt = False
        raw_priority = msg.get("X-Priority", "") or msg.get("Importance", "")
        if "1" in raw_priority or "high" in raw_priority.lower():
            priority = True
        if msg.get("Disposition-Notification-To"):
            read_receipt = True

        from tep.services.compose import compose_interactive, send_message, save_draft
        acc = self.config.get_account(self.account_id)
        if not acc:
            return ScreenResult.none()

        # Extract Bcc from raw message (parse_message doesn't store it)
        from tep.services.encoding import decode_header
        bcc_raw = decode_header(msg.get("Bcc", ""))

        result = compose_interactive(
            self.config,
            to=parsed.to_addr,
            cc=parsed.cc_addr,
            subject=parsed.subject,
            body=parsed.text_body or "",
            bcc=bcc_raw,
            attachments=att_list,
            priority=priority,
            read_receipt=read_receipt,
            skip_input=True,
            is_draft=True,
        )
        if not result:
            return ScreenResult.none()

        imap = self._get_client()

        if result.get("draft"):
            err = save_draft(acc, imap, result)
            if err:
                writeln(red(err))
            else:
                # Delete old draft
                client.delete_message(self.folder_raw, msg_info.uid)
                self.modified = True
                writeln("Сохранено в черновики (старый черновик удалён).")
            return ScreenResult.none()

        err = send_message(acc, imap, result["to"], result["cc"],
                         result["subject"], result["body"],
                         result.get("attachments"), result.get("bcc"),
                         result.get("priority", False),
                         result.get("read_receipt", False))
        if err:
            writeln(red(err))
        else:
            # Delete draft after successful send
            client.delete_message(self.folder_raw, msg_info.uid)
            self.modified = True
            writeln("Отправлено! (черновик удалён)")
        return ScreenResult.none()

    def _handle_reply_from_list(self, cmd: str, args: str) -> ScreenResult:
        """Handle reply/forward from message list.
        'reply 3' — interactive compose, 'reply 3 text' — quick send."""
        tokens = args.split(None, 1)
        try:
            idx = int(tokens[0])
        except (ValueError, IndexError):
            writeln(red("Укажите номер письма, например: reply 3"))
            return ScreenResult.none()

        quick_text = tokens[1] if len(tokens) > 1 else ""

        if idx < 0 or idx >= len(self._page_messages):
            writeln(red("Нет письма с таким номером"))
            return ScreenResult.none()

        msg_info = self._page_messages[idx]
        client = self._get_client()
        if not client:
            return ScreenResult.none()

        from tep.mime_handler import parse_message
        from tep.services.compose import build_reply, build_forward, compose_interactive, send_message
        render_status("Загрузка письма...")
        msg = client.fetch_message(self.folder_raw, msg_info.uid)
        if not msg:
            writeln(red("Не удалось загрузить письмо"))
            return ScreenResult.none()

        parsed = parse_message(msg)

        # Build reply/forward data
        if cmd == "forward":
            r = build_forward(parsed)
        else:
            r = build_reply(parsed, reply_all=(cmd == "reply-all"))

        acc = self.config.get_account(self.account_id)
        if not acc:
            return ScreenResult.none()

        if quick_text:
            # Quick reply — send immediately
            from tep.utils import format_date_full
            body = quick_text
            if cmd != "forward":
                quoted = "\n".join(f"> {line}" for line in (parsed.text_body or "").splitlines())
                body += f"\n\n{format_date_full(parsed.date)}, {parsed.from_addr}:\n{quoted}"

            from tep.input import confirm
            writeln(f"Кому: {r['to']}")
            writeln(f"Тема: {r['subject']}")
            writeln(f"Текст: {quick_text}")
            if not confirm("Отправить? (y/n)"):
                return ScreenResult.none()

            to_addrs = [a.strip() for a in r["to"].split(",") if a.strip()]
            cc_addrs = [a.strip() for a in r["cc"].split(",") if a.strip()]
            imap = self._get_client()
            err = send_message(acc, imap, to_addrs, cc_addrs, r["subject"], body)
            if err:
                writeln(red(err))
            else:
                writeln("Отправлено!")
            return ScreenResult.none()

        # Interactive compose with menu
        result = compose_interactive(
            self.config,
            to=r["to"], cc=r["cc"], subject=r["subject"], body=r["body"],
        )
        if not result:
            return ScreenResult.none()

        if result.get("draft"):
            from tep.services.compose import save_draft
            imap = self._get_client()
            err = save_draft(acc, imap, result)
            writeln("Сохранено в черновики." if not err else red(err))
            return ScreenResult.none()

        imap = self._get_client()
        err = send_message(acc, imap, result["to"], result["cc"],
                         result["subject"], result["body"],
                         result.get("attachments"), result.get("bcc"),
                         result.get("priority", False),
                         result.get("read_receipt", False))
        if err:
            writeln(red(err))
        else:
            writeln("Отправлено!")
        return ScreenResult.none()

    def get_command_prefill(self, cmd: str) -> str:
        if cmd == "move":
            return "move "
        return cmd + " "

    def _handle_bulk_move(self, indices_str: str) -> ScreenResult:
        return self._handle_bulk_move_or_copy(indices_str, copy_only=False)

    def _handle_bulk_copy(self, indices_str: str) -> ScreenResult:
        return self._handle_bulk_move_or_copy(indices_str, copy_only=True)

    def _handle_bulk_move_or_copy(self, indices_str: str,
                                   copy_only: bool) -> ScreenResult:
        """Move/copy messages. Args: '1 3 5' → folder picker;
        '1 3 5 /1/Архив' or '1 3 ../Spam' → direct to that path."""
        verb_cmd = "copy" if copy_only else "move"
        raw = indices_str.replace(",", " ")
        tokens = raw.split()

        target_path = None
        if tokens and (tokens[-1].startswith("/") or tokens[-1].startswith("..")):
            target_path = tokens[-1]
            tokens = tokens[:-1]

        try:
            indices = sorted(set(int(x) for x in tokens if x))
        except ValueError:
            writeln(red(f"Укажите номера писем, например: {verb_cmd} 1 3 5 [/путь]"))
            return ScreenResult.none()

        valid = [i for i in indices if 0 <= i < len(self._page_messages)]
        if not valid:
            writeln(red("Нет писем с такими номерами"))
            return ScreenResult.none()

        if target_path:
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
                op = "Копирование" if copy_only else "Перемещение"
                writeln(red(f"{op} между аккаунтами не поддерживается"))
                return ScreenResult.none()
            return self._do_bulk_move_or_copy(valid, folder_raw, folder_name, copy_only)

        # Otherwise — show folder picker
        folders = None
        if self.cache:
            from tep.imap_client import FolderInfo
            cached = self.cache.get_folders(self.account_id)
            if cached:
                folders = [FolderInfo(f["name"], f["raw_name"], f.get("unseen", 0), f.get("total", 0))
                           for f in cached]
        if not folders:
            client = self._get_client()
            if not client:
                return ScreenResult.none()
            folders = client.get_folders()

        msgs = [(self._page_messages[i], self.page * PAGE_SIZE + i) for i in valid]
        from tep.screens.reader import _BulkMovePicker
        return ScreenResult.push(_BulkMovePicker(
            self.config, self.connections, self.cache,
            self.account_id, self.folder_raw,
            msgs, self._all_uids, folders, copy_only=copy_only,
        ))

    def _do_bulk_move(self, valid_indices: list[int], target_folder_raw: str,
                      target_folder_name: str) -> ScreenResult:
        return self._do_bulk_move_or_copy(valid_indices, target_folder_raw,
                                          target_folder_name, copy_only=False)

    def _do_bulk_move_or_copy(self, valid_indices: list[int],
                               target_folder_raw: str,
                               target_folder_name: str,
                               copy_only: bool) -> ScreenResult:
        """Perform the actual move/copy of selected on-page messages."""
        client = self._get_client()
        if not client:
            return ScreenResult.none()

        items = [(self._page_messages[i], self.page * PAGE_SIZE + i) for i in valid_indices]
        items.sort(key=lambda x: x[1], reverse=True)
        uids = [m.uid for m, _ in items]

        if copy_only:
            n, _ = client.copy_batch(self.folder_raw, uids, target_folder_raw)
            writeln(f"Скопировано в {target_folder_name}: {n}")
        else:
            n, _ = client.move_batch(self.folder_raw, uids, target_folder_raw)
            for _, abs_idx in items:
                if 0 <= abs_idx < len(self._all_uids):
                    self._all_uids.pop(abs_idx)
            writeln(f"Перемещено в {target_folder_name}: {n}")
            self.modified = True
            self.invalidate_full()
        return ScreenResult.none()

    def _handle_grep(self, query: str) -> ScreenResult:
        """Search messages in current folder."""
        return ScreenResult.push(SearchResultsScreen(
            self.config, self.connections,
            self.account_id, self.folder_raw, self.folder_name,
            query,
        ))

    def _handle_bulk_delete(self, indices_str: str) -> ScreenResult:
        """Delete messages by their on-page indices: 'delete 1 3 5' or 'delete 1,2,3'."""
        # Parse: support spaces, commas, or both
        raw = indices_str.replace(",", " ")
        tokens = raw.split()
        try:
            indices = [int(x) for x in tokens if x]
        except ValueError:
            writeln(red("Укажите номера писем, например: delete 1 3 5"))
            return ScreenResult.none()

        # Validate and deduplicate
        valid = sorted(set(i for i in indices if 0 <= i < len(self._page_messages)))
        if not valid:
            writeln(red("Нет писем с такими номерами"))
            return ScreenResult.none()

        if len(valid) == 1:
            msg = f'Удалить "{self._page_messages[valid[0]].subject}"? (y/n)'
        else:
            msg = f"Удалить {len(valid)} писем? (y/n)"

        from tep.input import confirm
        if not confirm(msg):
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        uids_to_delete = [self._page_messages[i].uid for i in sorted(valid, reverse=True)]
        deleted, _ = client.delete_batch(self.folder_raw, uids_to_delete)
        # Remove deleted UIDs from local list
        for i in sorted(valid, reverse=True):
            abs_idx = self.page * PAGE_SIZE + i
            if 0 <= abs_idx < len(self._all_uids):
                self._all_uids.pop(abs_idx)

        writeln(f"Удалено: {deleted}")
        self.modified = True
        self._cached_page = -1  # force reload
        self.total_pages = max(1, math.ceil(len(self._all_uids) / PAGE_SIZE))
        if self.page >= self.total_pages:
            self.page = self.total_pages - 1
        return ScreenResult.none()

    def _open_message(self, index_on_page: int) -> ScreenResult:
        if 0 <= index_on_page < len(self._page_messages):
            msg_info = self._page_messages[index_on_page]
            absolute_idx = self.page * PAGE_SIZE + index_on_page
            from tep.screens.reader import ReaderScreen
            return ScreenResult.push(ReaderScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.folder_name,
                msg_info, self._all_uids, absolute_idx, self.cache,
            ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  j/k-листать  b/e-начало/конец  r-ответить  x-экспорт  g-поиск  h-помощь"


class NewMessagesScreen(Screen):
    """Aggregated new messages from all accounts."""

    def __init__(self, config: Config, connections: dict[int, ImapClient], cache=None):
        self.config = config
        self.connections = connections
        self.cache = cache
        self.page = 0
        self.total_pages = 0
        self._messages: list[tuple[MessageInfo, int, str, str]] = []
        self._loaded = False

    def get_breadcrumb(self) -> list[str]:
        return ["Новые письма"]

    def _load(self):
        render_status("Загрузка новых писем...")
        self._messages = []
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            aname = acc.get("name", acc.get("login", "?"))
            if aid in self.connections and self.connections[aid].connected:
                client = self.connections[aid]
                try:
                    uids = client.search_unseen("INBOX")
                    if uids:
                        msgs = client.fetch_headers("INBOX", uids)
                        for m in msgs:
                            self._messages.append((m, aid, "INBOX", aname))
                except Exception:
                    pass

        # Sort by date newest first
        self._messages.sort(key=lambda x: x[0].date, reverse=True)
        self.total_pages = max(1, math.ceil(len(self._messages) / PAGE_SIZE))
        self._loaded = True

    def render(self):
        if not self._loaded:
            self._load()

        start = self.page * PAGE_SIZE
        page_data = self._messages[start : start + PAGE_SIZE]

        rows = []
        for msg, aid, folder, aname in page_data:
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                account_name=aname, error=msg.error,
            ))

        if not rows:
            writeln("(нет новых писем)")
        else:
            render_message_list(rows)

        render_hint(self.get_hint())

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            start = self.page * PAGE_SIZE
            page_data = self._messages[start : start + PAGE_SIZE]
            if 0 <= idx < len(page_data):
                msg, account_id, folder_raw, aname = page_data[idx]
                abs_idx = start + idx
                all_msgs_info = [m[0] for m in self._messages]
                from tep.screens.reader import ReaderScreen
                return ScreenResult.push(ReaderScreen(
                    self.config, self.connections,
                    account_id, folder_raw, "Входящие",
                    msg, None, abs_idx,
                ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  j/k-листать  h-помощь"


class SearchResultsScreen(Screen):
    """Search results screen — messages matching a query."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int, folder_raw: str | None, context_name: str,
                 query: str):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folder_raw = folder_raw  # None = search all folders
        self.context_name = context_name
        self.query = query
        self.page = 0
        self.total_pages = 0
        self._results: list[MessageInfo] = []
        self._result_folders: list[str] = []  # parallel: folder_raw per result
        self._loaded = False
        self._account_name = ""

        acc = config.get_account(account_id)
        if acc:
            self._account_name = acc.get("name", acc.get("login", "?"))

    def _get_client(self) -> ImapClient | None:
        if self.account_id in self.connections:
            return self.connections[self.account_id]
        return None

    def get_breadcrumb(self) -> list[str]:
        return [self._account_name, f'поиск: {self.query}']

    def _search(self):
        from tep.input import check_cancel

        render_status(f'Поиск "{self.query}"... (Esc/q — отмена)')
        client = self._get_client()
        if not client:
            self._loaded = True
            return

        self._results = []
        self._result_folders = []
        cancelled = False

        if self.folder_raw:
            folders_to_search = [(self.folder_raw, self.context_name)]
        else:
            folders = client.get_folders()
            folders_to_search = [(f.raw_name, f.name) for f in folders]

        try:
            pattern = re.compile(self.query, re.IGNORECASE)
        except re.error:
            pattern = re.compile(re.escape(self.query), re.IGNORECASE)

        for folder_raw, folder_name in folders_to_search:
            if check_cancel():
                cancelled = True
                break

            found = len(self._results)
            render_status(f'Поиск в {folder_name}... (найдено: {found}, Esc/q — отмена)')
            uids = client.search_messages(folder_raw, self.query)
            if not uids:
                continue

            batch_size = 50
            for i in range(0, len(uids), batch_size):
                if check_cancel():
                    cancelled = True
                    break

                batch = uids[i:i + batch_size]
                msgs = client.fetch_headers(folder_raw, batch)
                for msg in msgs:
                    haystack = f"{msg.sender} {msg.subject}"
                    if not pattern.search(haystack):
                        continue
                    self._results.append(msg)
                    self._result_folders.append(folder_raw)

            if cancelled:
                break

        self.total_pages = max(1, math.ceil(len(self._results) / PAGE_SIZE))
        self._loaded = True
        self._cancelled = cancelled

    def render(self):
        if not self._loaded:
            self._search()

        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        rows = []
        for msg in page_items:
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                error=msg.error,
            ))

        status = f'Найдено: {len(self._results)}'
        if getattr(self, '_cancelled', False):
            status += yellow(' (поиск прерван)')

        if not rows:
            if getattr(self, '_cancelled', False):
                writeln(yellow(f'Поиск прерван. Найдено: {len(self._results)}'))
            else:
                writeln(f'Ничего не найдено по запросу "{self.query}"')
        else:
            writeln(dim(status))
            render_message_list(rows)

        render_hint(self.get_hint())

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            start = self.page * PAGE_SIZE
            page_items = self._results[start:start + PAGE_SIZE]
            if 0 <= idx < len(page_items):
                msg = page_items[idx]
                folder_raw = self._result_folders[start + idx]
                from tep.screens.reader import ReaderScreen
                return ScreenResult.push(ReaderScreen(
                    self.config, self.connections,
                    self.account_id, folder_raw,
                    f'поиск: {self.query}',
                    msg, None, start + idx,
                ))
        return ScreenResult.none()

    def _get_client(self) -> ImapClient | None:
        if self.account_id in self.connections:
            return self.connections[self.account_id]
        return None

    def handle_command(self, command: str) -> ScreenResult:
        parts = command.strip().split(None, 1)
        cmd = parts[0].lower() if parts else ""
        args = parts[1].strip() if len(parts) > 1 else ""

        alias_map = {
            "search": "grep", "поиск": "grep", "find": "grep",
            "del": "delete", "удалить": "delete",
            "mv": "move", "переместить": "move",
            "cp": "copy", "копировать": "copy", "скопировать": "copy",
            "save": "export", "сохранить": "export",
        }
        cmd = alias_map.get(cmd, cmd)

        if cmd == "delete":
            return self._handle_delete(args)
        if cmd == "move":
            return self._handle_move(args)
        if cmd == "copy":
            return self._handle_copy(args)
        if cmd == "export" and args:
            return self._handle_export(args)
        if cmd == "grep" and args:
            # New search replaces current
            return ScreenResult.replace(SearchResultsScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.context_name,
                args,
            ))
        return ScreenResult.none()

    def _handle_move(self, args: str) -> ScreenResult:
        return self._handle_move_or_copy(args, copy_only=False)

    def _handle_copy(self, args: str) -> ScreenResult:
        return self._handle_move_or_copy(args, copy_only=True)

    def _handle_move_or_copy(self, args: str, copy_only: bool) -> ScreenResult:
        """Move/copy search-result messages: 'move 1 3' → picker;
        'move 1 /1/Архив' → direct."""
        verb_cmd = "copy" if copy_only else "move"
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        raw = args.replace(",", " ")
        tokens = raw.split()

        target_path = None
        if tokens and (tokens[-1].startswith("/") or tokens[-1].startswith("..")):
            target_path = tokens[-1]
            tokens = tokens[:-1]

        try:
            indices = sorted(set(int(x) for x in tokens if x))
        except ValueError:
            writeln(red(f"Укажите номера писем, например: {verb_cmd} 1 3 [/путь]"))
            return ScreenResult.none()

        valid = [i for i in indices if 0 <= i < len(page_items)]
        if not valid:
            writeln(red("Нет писем с такими номерами"))
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        if target_path:
            from tep.services.resolve import resolve_folder_path
            first_folder_raw = self._result_folders[start + valid[0]]
            cur_folder_name = first_folder_raw
            for f in client.get_folders():
                if f.raw_name == first_folder_raw:
                    cur_folder_name = f.name
                    break
            account_id, folder_raw, folder_name = resolve_folder_path(
                self.config, self.connections, target_path,
                cur_account_id=self.account_id,
                cur_folder_name=cur_folder_name,
            )
            if account_id is None:
                writeln(red(folder_raw))
                return ScreenResult.none()
            if account_id != self.account_id:
                op = "Копирование" if copy_only else "Перемещение"
                writeln(red(f"{op} между аккаунтами не поддерживается"))
                return ScreenResult.none()
            return self._do_search_move_or_copy(client, valid, folder_raw,
                                                folder_name, copy_only)

        folders = client.get_folders()
        return ScreenResult.push(_SearchMovePicker(
            self.config, self.connections,
            self.account_id, self,
            valid, folders, copy_only=copy_only,
        ))

    def _do_search_move(self, client, valid_indices, target_folder_raw,
                        target_folder_name) -> ScreenResult:
        return self._do_search_move_or_copy(client, valid_indices,
                                            target_folder_raw, target_folder_name,
                                            copy_only=False)

    def _do_search_move_or_copy(self, client, valid_indices: list[int],
                                 target_folder_raw: str,
                                 target_folder_name: str,
                                 copy_only: bool) -> ScreenResult:
        """Move/copy selected on-page messages (possibly from different source folders)."""
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        by_folder: dict[str, list] = {}
        for i in valid_indices:
            src_folder = self._result_folders[start + i]
            by_folder.setdefault(src_folder, []).append((i, page_items[i].uid))

        total = 0
        for src_folder, items in by_folder.items():
            uids = [uid for _, uid in items]
            if copy_only:
                n, _ = client.copy_batch(src_folder, uids, target_folder_raw)
            else:
                n, _ = client.move_batch(src_folder, uids, target_folder_raw)
            total += n

        if copy_only:
            writeln(f"Скопировано в {target_folder_name}: {total}")
            return ScreenResult.none()

        for i in sorted(valid_indices, reverse=True):
            abs_idx = start + i
            if 0 <= abs_idx < len(self._results):
                self._results.pop(abs_idx)
                self._result_folders.pop(abs_idx)

        writeln(f"Перемещено в {target_folder_name}: {total}")
        self.modified = True
        self.total_pages = max(1, math.ceil(len(self._results) / PAGE_SIZE))
        if self.page >= self.total_pages:
            self.page = max(0, self.total_pages - 1)
        return ScreenResult.none()

    def _handle_delete(self, args: str) -> ScreenResult:
        """Delete messages from search results by on-page indices."""
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        # Parse indices
        if args:
            raw = args.replace(",", " ")
            try:
                indices = sorted(set(int(x) for x in raw.split() if x))
            except ValueError:
                writeln(red("Укажите номера писем, например: delete 1 3 5"))
                return ScreenResult.none()
        else:
            indices = []

        valid = [i for i in indices if 0 <= i < len(page_items)]
        if not valid:
            writeln(red("Нет писем с такими номерами"))
            return ScreenResult.none()

        if len(valid) == 1:
            msg = f'Удалить "{page_items[valid[0]].subject}"? (y/n)'
        else:
            msg = f"Удалить {len(valid)} писем? (y/n)"

        from tep.input import confirm
        if not confirm(msg):
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        deleted = 0
        for i in sorted(valid, reverse=True):
            mi = page_items[i]
            folder_raw = self._result_folders[start + i]
            err = client.delete_message(folder_raw, mi.uid)
            if not err:
                deleted += 1
                abs_idx = start + i
                self._results.pop(abs_idx)
                self._result_folders.pop(abs_idx)

        writeln(f"Удалено: {deleted}")
        self.modified = True
        self.total_pages = max(1, math.ceil(len(self._results) / PAGE_SIZE))
        if self.page >= self.total_pages:
            self.page = self.total_pages - 1
        return ScreenResult.none()

    def _handle_export(self, args: str) -> ScreenResult:
        """Export search-result messages to .eml files.
        'export 0 1' → save into config.downloads_dir.
        'export 0 1 ~/path' → save into the given directory."""
        import os
        from tep.utils import message_eml_filename

        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        raw = args.replace(",", " ")
        tokens = raw.split()

        dest_dir = None
        if tokens and not tokens[-1].lstrip("-").isdigit():
            dest_dir = tokens[-1]
            tokens = tokens[:-1]

        try:
            indices = sorted(set(int(x) for x in tokens if x))
        except ValueError:
            writeln(red("Укажите номера писем, например: export 0 1 [путь]"))
            return ScreenResult.none()

        valid = [i for i in indices if 0 <= i < len(page_items)]
        if not valid:
            writeln(red("Нет писем с такими номерами"))
            return ScreenResult.none()

        save_dir = os.path.expanduser(dest_dir or self.config.downloads_dir)
        try:
            os.makedirs(save_dir, exist_ok=True)
        except Exception as e:
            writeln(red(f"Ошибка создания каталога: {e}"))
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        saved = 0
        for i in valid:
            mi = page_items[i]
            folder_raw = self._result_folders[start + i]
            msg = client.fetch_message(folder_raw, mi.uid)
            if not msg:
                writeln(red(f"#{mi.uid}: не удалось загрузить"))
                continue
            filename = message_eml_filename(mi.uid, mi.subject)
            path = os.path.join(save_dir, filename)
            try:
                with open(path, "wb") as f:
                    f.write(msg.as_bytes())
                writeln(f"Сохранено: {path}")
                saved += 1
            except Exception as e:
                writeln(red(f"#{mi.uid}: {e}"))

        if saved > 1:
            writeln(f"Всего сохранено: {saved}")
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  j/k-листать  d-удалить  m-переместить  x-экспорт  g-новый поиск  h-помощь"


class _SearchMovePicker(Screen):
    """Folder picker for moving/copying messages from search results.
    Source folders may differ per message; grouping is done by parent screen."""

    def __init__(self, config, connections, account_id,
                 parent: 'SearchResultsScreen', valid_indices: list[int],
                 folders: list, copy_only: bool = False):
        from tep.display import PAGE_SIZE
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.parent = parent
        self.valid_indices = valid_indices
        self.folders = folders
        self.copy_only = copy_only
        self.page = 0
        self.total_pages = math.ceil(len(folders) / PAGE_SIZE) if folders else 0

    def get_breadcrumb(self):
        verb = "Скопировать" if self.copy_only else "Переместить"
        return [f"{verb} {len(self.valid_indices)} писем в"]

    def render(self):
        from tep.display import PAGE_SIZE, render_list_items
        start = self.page * PAGE_SIZE
        page_items = self.folders[start:start + PAGE_SIZE]
        rows = [f.name for f in page_items]
        render_list_items(rows)
        render_hint("q-отмена  j/k-листать")

    def handle_key(self, key):
        from tep.display import PAGE_SIZE
        if key.isdigit():
            idx = int(key)
            start = self.page * PAGE_SIZE
            page_items = self.folders[start:start + PAGE_SIZE]
            if 0 <= idx < len(page_items):
                target = page_items[idx]
                client = self.connections.get(self.account_id)
                if not client:
                    return ScreenResult.quit()
                self.parent._do_search_move_or_copy(
                    client, self.valid_indices,
                    target.raw_name, target.name, copy_only=self.copy_only,
                )
                if not self.copy_only:
                    self.parent.modified = True
                return ScreenResult.quit()
        return ScreenResult.none()
