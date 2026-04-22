"""New messages screen: aggregated unread messages from all accounts."""

import math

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
        return [_("New messages")]

    def _load(self):
        render_status(_("Loading new messages..."))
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
            writeln(_("(no new messages)"))
        else:
            render_message_list(rows)

        render_hint(self.get_hint(), self.get_loading_text())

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
                    account_id, folder_raw, _("Inbox"),
                    msg, None, abs_idx,
                ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return _("q:back j/k:scroll h:help")
