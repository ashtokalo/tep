"""Main settings screen."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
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
        return ["настройки"]

    def render(self):
        preview_status = green("вкл") if self.config.message_list_preview else "выкл"
        rows = [
            "Управление аккаунтами",
            "Контакты",
            f"Папка загрузок: {self.config.downloads_dir}",
            f"Внешний редактор: {self.config.get_editor()}",
            f"Превью писем: {preview_status}",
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
            return self._edit_downloads()
        if key == "3":
            return self._edit_editor()
        if key == "4":
            return self._toggle_preview()
        return ScreenResult.none()

    def _edit_downloads(self) -> ScreenResult:
        path = read_input_cooked(f"Папка загрузок [{self.config.downloads_dir}]: ")
        if path:
            self.config.downloads_dir = path
            self.config.save()
            writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_editor(self) -> ScreenResult:
        editor = read_input_cooked(f"Редактор [{self.config.get_editor()}]: ")
        if editor:
            self.config.editor = editor
            self.config.save()
            writeln("Сохранено.")
        return ScreenResult.none()

    def _toggle_preview(self) -> ScreenResult:
        self.config.message_list_preview = not self.config.message_list_preview
        self.config.save()
        status = "включено" if self.config.message_list_preview else "выключено"
        writeln(f"Превью писем: {status}")
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад  h-помощь"
