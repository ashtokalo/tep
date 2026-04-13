"""Folder list screen for an account."""

import logging

from tep.config import Config
from tep.display import (
    format_folder_row,
    paginate,
    render_hint,
    render_list_items,
    render_status,
    writeln,
)
from tep.imap_client import FolderInfo, ImapClient
from tep.screens.base import Screen, ScreenResult
from tep.utils import red

logger = logging.getLogger(__name__)


class FoldersScreen(Screen):
    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int, cache):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.cache = cache
        self.page = 0
        self.total_pages = 0
        self._folders: list[FolderInfo] = []
        self._loaded = False
        self._account_name = ""

        acc = config.get_account(account_id)
        if acc:
            self._account_name = acc.get("name", acc.get("login", "?"))

    def _ensure_connected(self) -> ImapClient | None:
        if self.account_id in self.connections and self.connections[self.account_id].connected:
            return self.connections[self.account_id]

        acc = self.config.get_account(self.account_id)
        if not acc:
            return None

        client = ImapClient()
        err = client.connect(
            acc["imap_server"], int(acc.get("imap_port", 993)),
            acc["login"], acc["password"],
        )
        if err:
            writeln(red(err))
            return None
        self.connections[self.account_id] = client
        return client

    _COUNTS_TTL = 300  # seconds; refresh unseen/total at most every 5 minutes

    def _load_folders(self):
        """Load folders. Structure comes from cache instantly; unseen counts
        are refreshed from IMAP only if older than _COUNTS_TTL."""
        import time as _time

        cached = self.cache.get_folders(self.account_id)
        if cached:
            self._folders = [
                FolderInfo(
                    name=f["name"],
                    raw_name=f["raw_name"],
                    unseen=f.get("unseen", 0),
                    total=f.get("total", 0),
                )
                for f in cached
            ]
            updated_at = max((f.get("counts_updated_at", 0) for f in cached),
                             default=0)
            age = _time.time() - updated_at
            if age > self._COUNTS_TTL:
                client = self._ensure_connected()
                if client:
                    render_status("Обновление счётчиков...")
                    client.refresh_folder_counts(self._folders)
                    self.cache.set_folders(self.account_id, [
                        {"name": f.name, "raw_name": f.raw_name,
                         "unseen": f.unseen, "total": f.total}
                        for f in self._folders
                    ])
            self._loaded = True
            return

        # No cache — full load from IMAP
        render_status("Загрузка папок...")
        client = self._ensure_connected()
        if client:
            self._folders = client.get_folders()
            self.cache.set_folders(self.account_id, [
                {"name": f.name, "raw_name": f.raw_name,
                 "unseen": f.unseen, "total": f.total}
                for f in self._folders
            ])
        else:
            self._folders = []
        self._loaded = True

    def invalidate(self):
        """Mark as needing refresh. Keeps existing folder list until re-render."""
        self._loaded = False

    def get_breadcrumb(self) -> list[str]:
        return [self._account_name]

    def render(self):
        if not self._loaded:
            self._load_folders()

        page_items, self.total_pages = paginate(self._folders, self.page)

        rows = []
        for folder in page_items:
            rows.append(format_folder_row(folder.name, folder.unseen))

        if not rows:
            writeln("(нет папок)")
        else:
            render_list_items(rows)

        render_hint(self.get_hint())

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            page_items, _ = paginate(self._folders, self.page)
            if 0 <= idx < len(page_items):
                folder = page_items[idx]
                from tep.screens.messages import MessagesScreen
                return ScreenResult.push(MessagesScreen(
                    self.config, self.connections,
                    self.account_id, folder.raw_name, folder.name,
                    cache=self.cache,
                ))
        return ScreenResult.none()

    def handle_command(self, command: str) -> ScreenResult:
        parts = command.strip().split(None, 1)
        cmd = parts[0].lower() if parts else ""
        args = parts[1].strip() if len(parts) > 1 else ""

        alias_map = {
            "поиск-regex": "grep",
            "найти": "search", "find": "search", "поиск": "search",
        }
        cmd = alias_map.get(cmd, cmd)

        if cmd in ("grep", "search") and args:
            # Search across all folders in this account
            from tep.screens.messages import SearchResultsScreen
            return ScreenResult.push(SearchResultsScreen(
                self.config, self.connections,
                self.account_id, None, self._account_name,
                args, imap_only=(cmd == "search"),
            ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  j/k-листать  s-поиск  g-regex  h-помощь"
