"""Search results screen: messages matching a query."""

import math
import re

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


class SearchResultsScreen(Screen):
    """Search results screen — messages matching a query."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int, folder_raw: str | None, context_name: str,
                 query: str, imap_only: bool = False,
                 parent_messages: list[tuple] | None = None,
                 nesting_level: int = 0,
                 cache=None):
        """parent_messages: optional list of (MessageInfo, folder_raw) to narrow
        search to a specific subset (used for nested search-in-search).
        nesting_level: depth of nested searches (0 = top-level)."""
        self.config = config
        self.connections = connections
        self.cache = cache
        self.account_id = account_id
        self.folder_raw = folder_raw  # None = search all folders
        self.context_name = context_name
        self.query = query
        self.imap_only = imap_only  # True: pure IMAP TEXT search; False: IMAP+regex
        self.parent_messages = parent_messages
        self.nesting_level = nesting_level
        self.page = 0
        self.total_pages = 0
        self._results: list[MessageInfo] = []
        self._result_folders: list[str] = []  # parallel: folder_raw per result
        self._loaded = False
        self._account_name = ""

        self._error = ""

        acc = config.get_account(account_id)
        if acc:
            self._account_name = acc.get("name", acc.get("login", "?"))

    def _get_client(self) -> ImapClient | None:
        if self.account_id in self.connections:
            return self.connections[self.account_id]
        return None

    def resolve_index(self, idx: int) -> str | None:
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]
        if 0 <= idx < len(page_items):
            from tep.screens._helpers import account_index
            ai = account_index(self.config, self.account_id)
            folder_raw = self._result_folders[start + idx]
            uid = page_items[idx].uid
            # Use folder raw name (not display) for path consistency
            return f"/{ai}/{folder_raw}/#{uid}"
        return None

    def resolve_all(self) -> list[str]:
        from tep.screens._helpers import account_index
        ai = account_index(self.config, self.account_id)
        paths = []
        for i, msg in enumerate(self._results):
            folder = self._result_folders[i] if i < len(self._result_folders) else ""
            paths.append(f"/{ai}/{folder}/#{msg.uid}")
        return paths

    def on_messages_deleted(self, deleted: set):
        self._remove_results_by_set(deleted)

    def on_messages_moved(self, moved: set):
        self._remove_results_by_set(moved)

    def on_messages_marked(self, refs: set, field: str, value):
        for msg, folder in zip(self._results, self._result_folders):
            if (self.account_id, folder, msg.uid) in refs:
                setattr(msg, field, value)

    def _remove_results_by_set(self, refs: set):
        to_remove = []
        for i, (msg, folder) in enumerate(
                zip(self._results, self._result_folders)):
            if (self.account_id, folder, msg.uid) in refs:
                to_remove.append(i)
        for i in reversed(to_remove):
            self._results.pop(i)
            self._result_folders.pop(i)
        if to_remove:
            self.modified = True
            self.total_pages = max(1, math.ceil(len(self._results) / PAGE_SIZE))
            if self.page >= self.total_pages:
                self.page = max(0, self.total_pages - 1)

    def get_breadcrumb(self) -> list[str]:
        label = "search" if self.imap_only else "grep"
        crumb = f'{label}: {self.query}'
        if self.parent_messages is not None:
            crumb += ' ' + _("(from {count})").format(count=len(self.parent_messages))
        return [self._account_name, crumb]

    def _search(self):
        from tep.input import check_cancel

        render_status(_('Searching "{query}"... (Esc/q to cancel)').format(query=self.query))
        client = self._get_client()
        if not client:
            self._loaded = True
            return

        self._results = []
        self._result_folders = []
        cancelled = False

        # Compile regex pattern up-front for grep mode
        pattern = None
        if not self.imap_only:
            try:
                pattern = re.compile(self.query, re.IGNORECASE)
            except re.error:
                pattern = re.compile(re.escape(self.query), re.IGNORECASE)

        # Mode A: nested search — narrow within parent's results
        if self.parent_messages is not None:
            self._search_within_parent(client, pattern, check_cancel)
        else:
            # Mode B: top-level search across folders
            if self.folder_raw:
                folders_to_search = [(self.folder_raw, self.context_name)]
            else:
                folders = client.get_folders()
                folders_to_search = [(f.raw_name, f.name) for f in folders]

            for folder_raw, folder_name in folders_to_search:
                if check_cancel():
                    cancelled = True
                    break

                found = len(self._results)
                render_status(_('Searching {folder}... (found: {count}, Esc/q to cancel)').format(folder=folder_name, count=found))
                try:
                    if self.imap_only:
                        uids = client.search_text(folder_raw, self.query)
                    else:
                        uids = client.search_messages(folder_raw, self.query)
                except Exception as e:
                    self._error = str(e)
                    break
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
                        if self.imap_only:
                            self._results.append(msg)
                            self._result_folders.append(folder_raw)
                        else:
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

    def _search_within_parent(self, client, pattern, check_cancel):
        """Filter parent_messages: regex (grep) is local; IMAP search uses
        UID-constrained 'UID SEARCH UID <set> TEXT ...' to stay server-side."""
        if self.imap_only:
            # Group parent UIDs by folder, then IMAP-filter each group
            by_folder: dict[str, list] = {}
            for msg, folder_raw in self.parent_messages:
                by_folder.setdefault(folder_raw, []).append(msg)

            for folder_raw, msgs in by_folder.items():
                if check_cancel():
                    break
                render_status(_('Searching {folder}... (Esc/q to cancel)').format(folder=folder_raw))
                constraint = [m.uid.encode() if isinstance(m.uid, str) else m.uid
                              for m in msgs]
                try:
                    matched_uids = client.search_text(folder_raw, self.query,
                                                      constraint_uids=constraint)
                except Exception as e:
                    self._error = str(e)
                    break
                # Preserve MessageInfo objects we already have (no re-fetch)
                matched_set = {u.decode() if isinstance(u, bytes) else u
                               for u in matched_uids}
                for m in msgs:
                    if m.uid in matched_set:
                        self._results.append(m)
                        self._result_folders.append(folder_raw)
        else:
            # grep — pure local regex on already-fetched headers
            for msg, folder_raw in self.parent_messages:
                haystack = f"{msg.sender} {msg.subject}"
                if pattern.search(haystack):
                    self._results.append(msg)
                    self._result_folders.append(folder_raw)

    def render(self):
        if not self._loaded:
            self._search()

        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        rows = []
        for i, msg in enumerate(page_items):
            folder = ""
            if self._result_folders and start + i < len(self._result_folders):
                folder = self._result_folders[start + i]
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                error=msg.error,
                folder=folder,
                preview=getattr(msg, "preview", ""),
            ))

        status = _('Found: {count}').format(count=len(self._results))
        if getattr(self, '_cancelled', False):
            status += yellow(' ' + _('(search cancelled)'))

        if not rows:
            if self._error:
                writeln(red(_('Search error: {e}').format(e=self._error)))
            elif getattr(self, '_cancelled', False):
                writeln(yellow(_('Search cancelled. Found: {count}').format(count=len(self._results))))
            else:
                writeln(_('Nothing found for "{query}"').format(query=self.query))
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
                    _('search: {query}').format(query=self.query),
                    msg, None, start + idx,
                    cache=self.cache,
                ))
        return ScreenResult.none()

    def _remove_results(self, valid_indices: list[int]):
        """Remove items from results list after delete/move."""
        start = self.page * PAGE_SIZE
        for i in sorted(valid_indices, reverse=True):
            abs_idx = start + i
            if 0 <= abs_idx < len(self._results):
                self._results.pop(abs_idx)
                self._result_folders.pop(abs_idx)
        self.modified = True
        self.total_pages = max(1, math.ceil(len(self._results) / PAGE_SIZE))
        if self.page >= self.total_pages:
            self.page = max(0, self.total_pages - 1)

    def get_hint(self) -> str:
        return _("q:back j/k:scroll d:del m:move u:unread i:flag x:export s:search g:regex h:help")
