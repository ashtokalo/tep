"""Message list screen: folder messages."""

import logging
import math
import time

from tep.config import Config
from tep.i18n import _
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
        self._all_uids: list = []  # all UIDs, newest first
        self._uids_loaded = False  # True after first _load_uids call
        self._static_uids = False  # True = pre-set UIDs, no bg refresh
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

    def resolve_index(self, idx: int) -> str | None:
        """Resolve page index to full message path."""
        if 0 <= idx < len(self._page_messages):
            from tep.screens._helpers import account_index
            ai = account_index(self.config, self.account_id)
            uid = self._page_messages[idx].uid
            return f"/{ai}/{self.folder_name}/#{uid}"
        return None

    def on_messages_deleted(self, deleted: set):
        self._remove_uids_by_set(deleted)

    def on_messages_moved(self, moved: set):
        self._remove_uids_by_set(moved)

    def on_messages_marked(self, refs: set, field: str, value):
        for msg in self._page_messages:
            if (self.account_id, self.folder_raw, msg.uid) in refs:
                setattr(msg, field, value)
        self.invalidate()

    def _remove_uids_by_set(self, refs: set):
        """Remove UIDs matching (account_id, folder_raw, uid) from local list."""
        to_remove = []
        for abs_idx, uid_b in enumerate(self._all_uids):
            uid_str = uid_b.decode() if isinstance(uid_b, bytes) else str(uid_b)
            if (self.account_id, self.folder_raw, uid_str) in refs:
                to_remove.append(abs_idx)
        for i in reversed(to_remove):
            self._all_uids.pop(i)
        if to_remove:
            self.modified = True
            self._cached_page = -1
            self.total_pages = max(1, math.ceil(len(self._all_uids) / PAGE_SIZE))
            if self.page >= self.total_pages:
                self.page = max(0, self.total_pages - 1)

    def get_breadcrumb(self) -> list[str]:
        return [self._account_name, self.folder_name]

    def _load_uids(self):
        """Load UIDs from cache first, then start background IMAP refresh."""
        self._uids_loaded = True

        if self._static_uids:
            # Pre-set UIDs (e.g. linked messages) — no refresh
            return

        # Try cached UIDs
        if self.cache:
            cached_uids = self.cache.get_folder_uids(
                self.account_id, self.folder_raw)
            if cached_uids:
                self._all_uids = cached_uids
                self.total_pages = max(1, math.ceil(
                    len(self._all_uids) / PAGE_SIZE))

        # Always start background refresh for fresh UIDs
        self._start_bg_uid_fetch()

    def _start_bg_uid_fetch(self):
        """Fetch UIDs from IMAP in background."""
        client = self._get_client()
        if not client:
            return
        from tep.bg_fetch import instance as bg
        if not bg:
            return
        key = ("uids", self.account_id, self.folder_raw)
        if bg.is_pending(key):
            return
        self._bg_loading = True
        bg.submit_imap(key, self.account_id, self._fetch_uids_bg, client,
                       urgent=True)

    def _fetch_uids_bg(self, client):
        """Runs in background thread."""
        return client.get_message_uids(self.folder_raw)

    def _load_page(self):
        """Show current page from cache, start bg fetch for missing headers."""
        if self._cached_page == self.page:
            return
        start = self.page * PAGE_SIZE
        page_uids_b = self._all_uids[start : start + PAGE_SIZE]
        page_uids = [u.decode() if isinstance(u, bytes) else str(u)
                     for u in page_uids_b]

        # Multi-folder support: _uid_folders maps uid_bytes → folder_raw
        uid_folders = getattr(self, "_uid_folders", None)

        # Fill from cache — query per-folder if multi-folder
        cached_by_uid = {}
        if self.cache:
            from tep.cache import _crypto_params
            salt, enc = _crypto_params(self.config)
            if uid_folders:
                # Group UIDs by folder for cache lookup
                by_folder: dict[str, list[str]] = {}
                for uid_b, uid_str in zip(page_uids_b, page_uids):
                    folder = uid_folders.get(uid_b, self.folder_raw)
                    by_folder.setdefault(folder, []).append(uid_str)
                for folder, fuids in by_folder.items():
                    cached_by_uid.update(
                        self.cache.get_messages_by_uids(
                            self.account_id, folder, fuids, salt=salt))
            else:
                cached_by_uid = self.cache.get_messages_by_uids(
                    self.account_id, self.folder_raw, page_uids, salt=salt)

        # Assemble what we have from cache
        result: list[MessageInfo] = []
        missing_uids_b = []
        for uid_b, uid_str in zip(page_uids_b, page_uids):
            if uid_str in cached_by_uid:
                m = cached_by_uid[uid_str]
                result.append(MessageInfo(
                    m["uid"], m["sender"], m["subject"], m["date"],
                    m["unread"], m.get("flagged", False),
                    m.get("has_attachments", False),
                    m["size"], preview=m.get("preview", ""),
                ))
            else:
                missing_uids_b.append(uid_b)

        self._page_messages = result
        self._cached_page = self.page
        self._page_loaded_at = time.monotonic()

        # Collect contacts
        if self.cache and result:
            from tep.cache import extract_addresses
            addrs = extract_addresses(*(m.sender for m in result))
            if addrs:
                self.cache.add_contacts(addrs)

        # Start background fetch for missing headers
        if missing_uids_b:
            client = self._get_client()
            if client:
                from tep.bg_fetch import instance as bg
                if bg:
                    # Cancel stale prefetch tasks for other pages
                    bg.cancel_prefix(("page", self.account_id, self.folder_raw))
                    key = ("page", self.account_id, self.folder_raw, self.page)
                    self._bg_loading = True
                    if uid_folders:
                        bg.submit_imap(key, self.account_id,
                                       self._fetch_page_multi_bg,
                                       client, missing_uids_b, uid_folders,
                                       urgent=True)
                    else:
                        bg.submit_imap(key, self.account_id,
                                       self._fetch_page_bg, client,
                                       missing_uids_b,
                                       urgent=True)

        # Prefetch next page (safe — imap_lock serializes access)
        if (not missing_uids_b and self.config.prefetch
                and not uid_folders and self.page + 1 < self.total_pages):
            self._prefetch_next_page()

    def _prefetch_next_page(self):
        """Prefetch next page headers in background."""
        next_start = (self.page + 1) * PAGE_SIZE
        next_uids_b = self._all_uids[next_start:next_start + PAGE_SIZE]
        if not next_uids_b:
            return
        next_uids_b = [u.encode() if isinstance(u, str) else u
                       for u in next_uids_b]
        client = self._get_client()
        if not client:
            return
        from tep.bg_fetch import instance as bg
        if bg:
            nkey = ("page", self.account_id, self.folder_raw, self.page + 1)
            if not bg.is_pending(nkey):
                bg.submit_imap(nkey, self.account_id,
                               self._fetch_page_bg, client, next_uids_b)

    def _fetch_page_multi_bg(self, client, missing_uids_b, uid_folders):
        """Fetch headers from multiple folders (for linked messages)."""
        by_folder: dict[str, list] = {}
        for uid_b in missing_uids_b:
            folder = uid_folders.get(uid_b, self.folder_raw)
            by_folder.setdefault(folder, []).append(uid_b)
        all_fetched = []
        for folder, fuids in by_folder.items():
            fetched = client.fetch_headers(folder, fuids)
            extra = client.fetch_extra_info(
                folder, fuids,
                with_preview=self.config.message_list_preview)
            for msg in fetched:
                info = extra.get(msg.uid, {})
                msg.has_attachments = info.get("has_attachments", False)
                msg.preview = info.get("preview", "")
                if info.get("high_priority"):
                    msg.flagged = True
            all_fetched.extend(fetched)
        return all_fetched

    def _fetch_page_bg(self, client, missing_uids_b):
        """Fetch missing headers in background thread."""
        fetched = client.fetch_headers(self.folder_raw, missing_uids_b)
        extra = client.fetch_extra_info(
            self.folder_raw, missing_uids_b,
            with_preview=self.config.message_list_preview,
        )
        for msg in fetched:
            info = extra.get(msg.uid, {})
            msg.has_attachments = info.get("has_attachments", False)
            msg.preview = info.get("preview", "")
            if info.get("high_priority"):
                msg.flagged = True
        return fetched

    def on_bg_result(self, key, result, error) -> bool:
        """Handle completed background tasks."""
        if error or not result:
            self._bg_loading = False
            return True

        if key[0] == "uids" and key[1] == self.account_id and not self._static_uids:
            self._bg_loading = False
            self._all_uids = result
            self.total_pages = max(1, math.ceil(
                len(self._all_uids) / PAGE_SIZE))
            if self.page >= self.total_pages:
                self.page = max(0, self.total_pages - 1)
            # Cache the UID list
            if self.cache:
                self.cache.set_folder_uids(
                    self.account_id, self.folder_raw, result)
            # Reset page cache to force re-render with new UIDs
            self._cached_page = -1
            return True

        if key[0] == "page" and key[1] == self.account_id:
            self._bg_loading = False
            fetched = result
            if self.cache and fetched:
                from tep.cache import _crypto_params
                salt, enc = _crypto_params(self.config)
                uid_folders = getattr(self, "_uid_folders", None)
                if uid_folders:
                    # Multi-folder: group messages by their real folder
                    by_folder: dict[str, list[dict]] = {}
                    for m in fetched:
                        uid_b = m.uid.encode() if isinstance(m.uid, str) else m.uid
                        folder = uid_folders.get(uid_b, self.folder_raw)
                        by_folder.setdefault(folder, []).append(m)
                    for folder, msgs in by_folder.items():
                        self.cache.set_messages(self.account_id, folder, [
                            {"uid": m.uid, "sender": m.sender,
                             "subject": m.subject, "date": m.date,
                             "unread": m.unread, "flagged": m.flagged,
                             "has_attachments": m.has_attachments,
                             "size": m.size, "preview": m.preview}
                            for m in msgs
                        ], salt=salt, encrypt=enc)
                else:
                    self.cache.set_messages(self.account_id, self.folder_raw, [
                        {"uid": m.uid, "sender": m.sender,
                         "subject": m.subject, "date": m.date,
                         "unread": m.unread, "flagged": m.flagged,
                         "has_attachments": m.has_attachments,
                         "size": m.size, "preview": m.preview}
                        for m in fetched
                    ], salt=salt, encrypt=enc)
                # Collect contacts
                from tep.cache import extract_addresses
                addrs = extract_addresses(*(m.sender for m in fetched))
                if addrs:
                    self.cache.add_contacts(addrs)
            # Force page re-load from cache (now complete)
            self._cached_page = -1
            # Prefetch next page after current finishes
            if self.config.prefetch and not getattr(self, "_uid_folders", None):
                self._prefetch_next_page()
            return True

        return False

    def invalidate(self):
        """Invalidate page cache (e.g. on flag change). Next render refetches
        the current page from IMAP, bypassing the per-UID SQLite cache."""
        self._cached_page = -1
        self._page_loaded_at = 0
        # Drop cached rows for the visible page so flags get refreshed
        if self.cache and self._all_uids:
            start = self.page * PAGE_SIZE
            page_uids = [u.decode() if isinstance(u, bytes) else u
                         for u in self._all_uids[start:start + PAGE_SIZE]]
            self.cache.delete_messages(self.account_id, self.folder_raw, page_uids)

    def invalidate_full(self):
        """Full reset — reload UIDs and headers (e.g. structural change)."""
        if self._static_uids:
            # Pre-set UIDs — only invalidate page cache, keep UIDs
            self._cached_page = -1
            self._page_loaded_at = 0
            return
        self._all_uids = []
        self._uids_loaded = False
        self._cached_page = -1
        self._page_messages = []
        self._page_loaded_at = 0

    def render(self):
        if not self._uids_loaded:
            self._load_uids()
        self._load_page()

        rows = []
        uid_folders = getattr(self, "_uid_folders", None)
        start = self.page * PAGE_SIZE
        for i, msg in enumerate(self._page_messages):
            folder = ""
            if uid_folders and start + i < len(self._all_uids):
                uid_b = self._all_uids[start + i]
                folder = uid_folders.get(uid_b, "")
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                has_attachments=getattr(msg, "has_attachments", False),
                error=msg.error,
                preview=getattr(msg, "preview", ""),
                folder=folder,
            ))

        if not rows:
            from tep.utils import dim as _dim
            if self._bg_loading or self.get_loading_progress() > 0:
                writeln(_dim(_("(loading...)")))
            else:
                writeln(_("(no messages)"))
        else:
            render_message_list(rows)

        render_hint(self.get_hint())

    def get_loading_progress(self) -> int:
        from tep.bg_fetch import instance as bg
        if not bg:
            return 0
        if bg.is_pending(("page", self.account_id, self.folder_raw, self.page)):
            return 50
        if bg.is_pending(("uids", self.account_id, self.folder_raw)):
            return 25
        return 0

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            if 0 <= idx < len(self._page_messages):
                return self._open_message(idx)
        return ScreenResult.none()

    def get_command_prefill(self, cmd: str) -> str:
        if cmd == "move":
            return "move "
        return cmd + " "

    def _open_message(self, index_on_page: int) -> ScreenResult:
        if 0 <= index_on_page < len(self._page_messages):
            msg_info = self._page_messages[index_on_page]
            absolute_idx = self.page * PAGE_SIZE + index_on_page
            # For multi-folder lists (linked messages), resolve correct folder
            uid_folders = getattr(self, "_uid_folders", None)
            folder_raw = self.folder_raw
            folder_name = self.folder_name
            if uid_folders:
                uid_b = self._all_uids[absolute_idx]
                folder_raw = uid_folders.get(uid_b, self.folder_raw)
                folder_name = folder_raw
            from tep.screens.reader import ReaderScreen
            return ScreenResult.push(ReaderScreen(
                self.config, self.connections,
                self.account_id, folder_raw, folder_name,
                msg_info, self._all_uids, absolute_idx, self.cache,
                skip_linked=self._static_uids,
            ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return _("q:back j/k:scroll b/e:top/end r:reply u:unread i:flag x:export s:search g:regex h:help")
