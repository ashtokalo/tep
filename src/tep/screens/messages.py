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
            "search": "find", "поиск": "find",
            "r": "answer", "ответить": "answer",
            "aa": "answer-all", "всем": "answer-all",
            "переслать": "forward",
            "написать": "compose", "new": "compose",
        }
        cmd = alias_map.get(cmd, cmd)

        if cmd == "delete" and args:
            return self._handle_bulk_delete(args)
        if cmd == "move" and args:
            return self._handle_bulk_move(args)
        if cmd == "find" and args:
            return self._handle_find(args)
        if cmd in ("answer", "answer-all", "forward") and args:
            return self._handle_reply_from_list(cmd, args)
        if cmd == "compose" and args:
            return self._handle_compose_from_draft(args)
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
        """Handle answer/forward from message list.
        'answer 3' — interactive compose, 'answer 3 text' — quick send."""
        tokens = args.split(None, 1)
        try:
            idx = int(tokens[0])
        except (ValueError, IndexError):
            writeln(red("Укажите номер письма, например: answer 3"))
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
            r = build_reply(parsed, reply_all=(cmd == "answer-all"))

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
        """Move messages by their on-page indices, then pick target folder."""
        raw = indices_str.replace(",", " ")
        try:
            indices = sorted(set(int(x) for x in raw.split() if x))
        except ValueError:
            writeln(red("Укажите номера писем, например: move 1 3 5"))
            return ScreenResult.none()

        valid = [i for i in indices if 0 <= i < len(self._page_messages)]
        if not valid:
            writeln(red("Нет писем с такими номерами"))
            return ScreenResult.none()

        # Get folders for picker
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
            msgs, self._all_uids, folders,
        ))

    def _handle_find(self, query: str) -> ScreenResult:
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
        return "q-назад  j/k-листать  b/e-начало/конец  a-ответить  /-поиск  h-помощь"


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
            "search": "find", "поиск": "find",
            "del": "delete", "удалить": "delete",
        }
        cmd = alias_map.get(cmd, cmd)

        if cmd == "delete":
            return self._handle_delete(args)
        if cmd == "find" and args:
            # New search replaces current
            return ScreenResult.replace(SearchResultsScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.context_name,
                args,
            ))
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

    def get_hint(self) -> str:
        return "q-назад  j/k-листать  d-удалить  /-новый поиск  h-помощь"
