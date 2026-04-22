"""Contacts screen."""

from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim


class ContactsScreen(Screen):
    """Browse and delete contacts from the address cache."""

    def __init__(self, cache):
        self.cache = cache
        self.page = 0
        self.total_pages = 0
        self._contacts: list[tuple[str, str]] = []

    def get_breadcrumb(self):
        return [_("settings"), _("contacts")]

    def _load(self):
        if self.cache:
            self._contacts = self.cache.all_contacts()
        else:
            self._contacts = []

    def render(self):
        self._load()
        from tep.display import PAGE_SIZE, paginate
        page_items, self.total_pages = paginate(self._contacts, self.page)
        if not self._contacts:
            writeln(dim(_("(no contacts)")))
            render_hint(self.get_hint())
            return
        rows = []
        for email, name in page_items:
            if name:
                rows.append(f"{name} <{email}>")
            else:
                rows.append(email)
        render_list_items(rows)
        if self.total_pages > 1:
            writeln(dim(_("  page {current}/{total}").format(current=self.page + 1, total=self.total_pages)))
        render_hint(self.get_hint())

    def handle_key(self, key):
        return ScreenResult.none()

    def handle_command(self, command: str) -> ScreenResult:
        parts = command.strip().split()
        cmd = parts[0].lower() if parts else ""
        if cmd in ("delete", "del", _("delete")):
            return self._delete(parts[1:])
        return ScreenResult.none()

    def get_command_prefill(self, cmd: str) -> str:
        if cmd == "delete":
            return "delete "
        return cmd + " "

    def _delete(self, args: list[str]) -> ScreenResult:
        if not self.cache or not args:
            return ScreenResult.none()
        from tep.display import PAGE_SIZE
        indices = []
        for a in args:
            try:
                indices.append(int(a))
            except ValueError:
                pass
        if not indices:
            return ScreenResult.none()
        offset = self.page * PAGE_SIZE
        to_delete = []
        for idx in indices:
            abs_idx = offset + idx
            if 0 <= abs_idx < len(self._contacts):
                to_delete.append(self._contacts[abs_idx])
        if not to_delete:
            return ScreenResult.none()
        for email, name in to_delete:
            try:
                self.cache._conn.execute(
                    "DELETE FROM contacts WHERE email = ? AND name = ?",
                    (email, name))
            except Exception:
                pass
        try:
            self.cache._conn.commit()
        except Exception:
            pass
        writeln(_("Deleted: {count}").format(count=len(to_delete)))
        return ScreenResult.none()

    def get_hint(self):
        return _("q:back j/k:scroll d:del h:help")
