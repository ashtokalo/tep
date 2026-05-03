"""New messages screen: aggregated unread messages from all accounts."""

import math

from tep.config import Config
from tep.i18n import _
from tep.display import (
    PAGE_SIZE,
    format_message_row,
    render_hint,
    render_message_list,
    writeln,
)
from tep.imap_client import ImapClient, MessageInfo
from tep.screens.base import Screen, ScreenResult


def _parse_date(date_str: str) -> float:
    """Parse email Date header to timestamp for sorting."""
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(date_str).timestamp()
    except Exception:
        return 0.0


class NewMessagesScreen(Screen):
    """Aggregated new messages from all accounts."""
    help_id = "messages"

    def __init__(self, config: Config, connections: dict[int, ImapClient], cache=None):
        self.config = config
        self.connections = connections
        self.cache = cache
        self.page = 0
        self.total_pages = 0
        self._messages: list[tuple[MessageInfo, int, str, str]] = []
        self._loaded = False
        self._bg_fetching = False

    def get_breadcrumb(self) -> list[str]:
        return [_("New messages")]

    def _load_from_cache(self):
        """Load unseen messages from cache (instant)."""
        if not self.cache:
            return
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            aname = acc.get("name", acc.get("login", "?"))
            from tep.cache import _crypto_params
            salt, enc = _crypto_params(self.config)
            cached = self.cache.get_messages(aid, "INBOX")
            for m in cached:
                if m.get("unread"):
                    self._messages.append((MessageInfo(
                        m["uid"], m["sender"], m["subject"], m["date"],
                        True, m.get("flagged", False),
                        m.get("has_attachments", False),
                        m.get("size", 0), preview=m.get("preview", ""),
                    ), aid, "INBOX", aname))
        self._messages.sort(key=lambda x: _parse_date(x[0].date), reverse=True)
        self.total_pages = max(1, math.ceil(len(self._messages) / PAGE_SIZE))

    def _start_bg_fetch(self):
        """Submit per-account IMAP tasks for unseen messages."""
        from tep.bg_fetch import instance as bg
        if not bg:
            return
        self._bg_pending = set()
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            client = self.connections.get(aid)
            if not client or not client.connected:
                continue
            key = ("new_messages", aid)
            if not bg.is_pending(key):
                aname = acc.get("name", acc.get("login", "?"))
                self._bg_pending.add(aid)
                bg.submit_imap(key, aid, self._fetch_account_bg,
                               client, aid, aname)

    def _fetch_account_bg(self, client, aid, aname):
        """Background: fetch unseen for one account."""
        uids = client.search_unseen("INBOX")
        if not uids:
            return []
        msgs = client.fetch_headers("INBOX", uids)
        if self.config.message_list_preview:
            extra = client.fetch_extra_info("INBOX", uids, with_preview=True)
            for m in msgs:
                info = extra.get(m.uid, {})
                m.has_attachments = info.get("has_attachments", False)
                m.preview = info.get("preview", "")
                if info.get("high_priority"):
                    m.flagged = True
        return [(m, aid, "INBOX", aname) for m in msgs]

    def on_bg_result(self, key, result, error) -> bool:
        if key[0] == "new_messages" and len(key) == 2:
            aid = key[1]
            self._bg_pending.discard(aid)

            # UIDs that were shown as unread from cache
            old_uids = {item[0].uid for item in self._messages
                        if item[1] == aid}
            # Fresh unseen UIDs from server
            fresh_uids = {m.uid for m, *_ in result} if result else set()

            # UIDs no longer unseen — update cache to mark as read
            stale_uids = old_uids - fresh_uids
            if stale_uids and self.cache:
                from tep.cache import _crypto_params
                salt, enc = _crypto_params(self.config)
                for uid in stale_uids:
                    # Find the cached entry and update unread=False
                    cached = self.cache.get_messages_by_uids(
                        aid, "INBOX", [uid], salt=salt)
                    if uid in cached:
                        m = cached[uid]
                        m["unread"] = False
                        self.cache.set_messages(aid, "INBOX", [m],
                                                salt=salt, encrypt=enc)

            # Replace displayed messages for this account
            self._messages = [
                item for item in self._messages if item[1] != aid]
            if result:
                self._messages.extend(result)
                # Cache fresh headers
                if self.cache:
                    from tep.cache import _crypto_params
                    salt, enc = _crypto_params(self.config)
                    for msg, a, folder, aname in result:
                        self.cache.set_messages(a, folder, [
                            {"uid": msg.uid, "sender": msg.sender,
                             "subject": msg.subject, "date": msg.date,
                             "unread": msg.unread, "flagged": msg.flagged,
                             "has_attachments": getattr(msg, "has_attachments", False),
                             "size": msg.size,
                             "preview": getattr(msg, "preview", "")}
                        ], salt=salt, encrypt=enc)
            self._messages.sort(key=lambda x: _parse_date(x[0].date), reverse=True)
            self.total_pages = max(1, math.ceil(
                len(self._messages) / PAGE_SIZE))
            if self.page >= self.total_pages:
                self.page = max(0, self.total_pages - 1)
            return True
        return False

    def get_loading_progress(self) -> int:
        pending = getattr(self, "_bg_pending", set())
        if not pending:
            return 0
        total = len(self.config.accounts)
        done = total - len(pending)
        return max(1, int(done * 100 / total)) if total else 0

    def render(self):
        if not self._loaded:
            self._loaded = True
            self._load_from_cache()
            self._start_bg_fetch()

        start = self.page * PAGE_SIZE
        page_data = self._messages[start : start + PAGE_SIZE]

        rows = []
        for msg, aid, folder, aname in page_data:
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                account_name=aname, error=msg.error,
                folder=folder,
                preview=getattr(msg, "preview", ""),
            ))

        if not rows:
            writeln(_("(no new messages)"))
        else:
            render_message_list(rows)

        render_hint(self.get_hint())

    def on_messages_deleted(self, deleted: set):
        self._messages = [
            item for item in self._messages
            if (item[1], item[2], item[0].uid) not in deleted]
        import math
        self.total_pages = max(1, math.ceil(len(self._messages) / PAGE_SIZE))
        if self.page >= self.total_pages:
            self.page = max(0, self.total_pages - 1)

    def on_messages_moved(self, moved: set):
        self.on_messages_deleted(moved)

    def resolve_index(self, idx: int) -> str | None:
        """Resolve page index to full message path."""
        start = self.page * PAGE_SIZE
        abs_idx = start + idx
        if 0 <= abs_idx < len(self._messages):
            msg, aid, folder, aname = self._messages[abs_idx]
            from tep.screens._helpers import account_index
            ai = account_index(self.config, aid)
            return f"/{ai}/{folder}/#{msg.uid}"
        return None

    def resolve_all(self) -> list[str]:
        from tep.screens._helpers import account_index
        paths = []
        for msg, aid, folder, aname in self._messages:
            ai = account_index(self.config, aid)
            paths.append(f"/{ai}/{folder}/#{msg.uid}")
        return paths

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            start = self.page * PAGE_SIZE
            page_data = self._messages[start : start + PAGE_SIZE]
            if 0 <= idx < len(page_data):
                msg, account_id, folder_raw, aname = page_data[idx]
                abs_idx = start + idx
                from tep.screens.reader import ReaderScreen
                return ScreenResult.push(ReaderScreen(
                    self.config, self.connections,
                    account_id, folder_raw, _("Inbox"),
                    msg, None, abs_idx,
                    cache=self.cache,
                ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return _("q:back h:help")
