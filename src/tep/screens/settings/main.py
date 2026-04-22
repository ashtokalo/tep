"""Main settings screen."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
from tep.imap_client import ImapClient
from tep.input import read_input_cooked
from tep.screens.base import Screen, ScreenResult
from tep.utils import green


class SettingsScreen(Screen):
    def __init__(self, config: Config, connections: dict[int, ImapClient], cache=None):
        self.config = config
        self.connections = connections
        self.cache = cache
        self.page = 0
        self.total_pages = 0

    def get_breadcrumb(self):
        return [_("settings")]

    def render(self):
        from tep.i18n import get_lang
        preview_status = green(_("on")) if self.config.message_list_preview else _("off")
        lang = self.config.language or (get_lang() + " " + _("(auto)"))
        rows = [
            _("Account management"),
            _("Contacts"),
            _("Data storage"),
            _("Downloads folder: {path}").format(path=self.config.downloads_dir),
            _("External editor: {editor}").format(editor=self.config.get_editor()),
            _("Message preview: {status}").format(status=preview_status),
            _("Language: {lang}").format(lang=lang),
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            from tep.screens.settings.accounts import AccountsSettingsScreen
            return ScreenResult.push(AccountsSettingsScreen(
                self.config, self.connections,
            ))
        if key == "1":
            from tep.screens.settings.contacts import ContactsScreen
            return ScreenResult.push(ContactsScreen(self.cache))
        if key == "2":
            from tep.screens.settings.storage import StorageSettingsScreen
            return ScreenResult.push(StorageSettingsScreen(self.config, self.cache))
        if key == "3":
            return self._edit_downloads()
        if key == "4":
            return self._edit_editor()
        if key == "5":
            return self._toggle_preview()
        if key == "6":
            return self._select_language()
        return ScreenResult.none()

    def _edit_downloads(self) -> ScreenResult:
        path = read_input_cooked(_("Downloads folder [{path}]: ").format(path=self.config.downloads_dir))
        if path:
            self.config.downloads_dir = path
            self.config.save()
            writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_editor(self) -> ScreenResult:
        editor = read_input_cooked(_("Editor [{editor}]: ").format(editor=self.config.get_editor()))
        if editor:
            self.config.editor = editor
            self.config.save()
            writeln(_("Saved."))
        return ScreenResult.none()

    def _toggle_preview(self) -> ScreenResult:
        self.config.message_list_preview = not self.config.message_list_preview
        self.config.save()
        status = _("enabled") if self.config.message_list_preview else _("disabled")
        writeln(_("Message preview: {status}").format(status=status))
        return ScreenResult.none()

    def _select_language(self) -> ScreenResult:
        from tep.i18n import list_languages, get_lang
        from tep.display import render_list_items
        from tep.input import read_key

        langs = list_languages()
        current = self.config.language or get_lang()
        rows = [_("Auto-detect")] + langs
        writeln(_("Current: {lang}").format(lang=current))
        render_list_items(rows)
        key = read_key()
        if key.isdigit():
            idx = int(key)
            if idx == 0:
                self.config.language = ""
            elif 1 <= idx <= len(langs):
                self.config.language = langs[idx - 1]
            else:
                return ScreenResult.none()
            self.config.save()
            writeln(_("Language changed. Restart to apply."))
        return ScreenResult.none()

    def get_hint(self):
        return _("q:back h:help")
