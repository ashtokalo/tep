"""Accounts list screen (main screen)."""

import logging

from tep.cache import Cache
from tep.config import Config
from tep.display import (
    format_account_row,
    paginate,
    render_hint,
    render_list_items,
    render_status,
    writeln,
)
from tep.imap_client import ImapClient
from tep.screens.base import Screen, ScreenResult

logger = logging.getLogger(__name__)


class AccountsScreen(Screen):
    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 cache: Cache, connection_errors: dict[int, str] | None = None):
        self.config = config
        self.connections = connections
        self.cache = cache
        self.connection_errors = connection_errors if connection_errors is not None else {}
        self.page = 0
        self.total_pages = 0
        self._items: list[dict] = []
        self._unseen_counts: dict[int, int] = {}
        self._loaded = False

    def _build_items(self) -> list[dict]:
        items = []
        # Pseudo-account: new messages
        total_unseen = sum(self._unseen_counts.values())
        items.append({
            "type": "new_messages",
            "name": "Новые письма",
            "unseen": total_unseen,
        })
        # Real accounts
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            unseen = self._unseen_counts.get(aid, 0)
            items.append({
                "type": "account",
                "id": aid,
                "name": acc.get("name", acc.get("login", "?")),
                "unseen": unseen,
                "error": self.connection_errors.get(aid),
            })
        # Settings
        items.append({"type": "settings", "name": "настройки"})
        return items

    def _load_unseen(self):
        """Load unseen counts: from cache instantly, IMAP only if cache empty."""
        has_cache = False
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            cached_folders = self.cache.get_folders(aid)
            if cached_folders:
                has_cache = True
                for folder in cached_folders:
                    if folder.get("raw_name", "").upper() == "INBOX":
                        self._unseen_counts[aid] = folder.get("unseen", 0)
                        break

        if has_cache:
            return

        # No cache — load from IMAP
        render_status("Проверка новых писем...")
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            if aid in self.connections and self.connections[aid].connected:
                try:
                    count = self.connections[aid].get_unseen_count("INBOX")
                    self._unseen_counts[aid] = count
                except Exception:
                    self._unseen_counts[aid] = 0

    def get_breadcrumb(self) -> list[str]:
        return []

    def render(self):
        if not self._loaded:
            self._load_unseen()
            self._loaded = True
        self._items = self._build_items()
        page_items, self.total_pages = paginate(self._items, self.page)

        rows = []
        for item in page_items:
            if item["type"] == "settings":
                rows.append(item["name"])
            else:
                rows.append(format_account_row(
                    item["name"], item.get("unseen", 0), item.get("error"),
                ))

        render_list_items(rows)
        render_hint("q-выход  h-помощь")

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            page_items, _ = paginate(self._items, self.page)
            if 0 <= idx < len(page_items):
                item = page_items[idx]
                return self._open_item(item)
        return ScreenResult.none()

    def _open_item(self, item: dict) -> ScreenResult:
        if item["type"] == "account":
            from tep.screens.folders import FoldersScreen
            return ScreenResult.push(FoldersScreen(
                self.config, self.connections, item["id"], self.cache,
            ))
        if item["type"] == "new_messages":
            from tep.screens.messages import NewMessagesScreen
            return ScreenResult.push(NewMessagesScreen(
                self.config, self.connections, self.cache,
            ))
        if item["type"] == "settings":
            from tep.screens.settings import SettingsScreen
            return ScreenResult.push(SettingsScreen(
                self.config, self.connections, self.cache,
            ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-выход  h-помощь"
