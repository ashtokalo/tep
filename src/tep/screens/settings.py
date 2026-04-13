"""Settings screens: account management, preferences."""

import logging

from tep.config import Config, guess_servers
from tep.display import render_hint, render_list_items, writeln
from tep.imap_client import ImapClient
from tep.input import confirm, read_input_cooked, read_password
from tep.screens.base import Screen, ScreenResult
from tep.smtp_client import SmtpClient
from tep.utils import green, red, yellow

logger = logging.getLogger(__name__)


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
            f"Папка загрузок: {self.config.downloads_dir}",
            f"Внешний редактор: {self.config.get_editor()}",
            f"Превью писем: {preview_status}",
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return ScreenResult.push(AccountsSettingsScreen(
                self.config, self.connections,
            ))
        if key == "1":
            return self._edit_downloads()
        if key == "2":
            return self._edit_editor()
        if key == "3":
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


class AccountsSettingsScreen(Screen):
    def __init__(self, config: Config, connections: dict[int, ImapClient]):
        self.config = config
        self.connections = connections
        self.page = 0
        self.total_pages = 0

    def get_breadcrumb(self):
        return ["настройки", "аккаунты"]

    def render(self):
        rows = []
        for acc in self.config.accounts:
            name = acc.get("name", acc.get("login", "?"))
            server = acc.get("imap_server", "")
            rows.append(f"{name} ({server})")
        rows.append(yellow("добавить аккаунт"))
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key.isdigit():
            idx = int(key)
            if idx < len(self.config.accounts):
                return ScreenResult.push(AccountEditScreen(
                    self.config, self.connections,
                    self.config.accounts[idx].get("id", 0),
                ))
            elif idx == len(self.config.accounts):
                return self._create_account()
        return ScreenResult.none()

    def _create_account(self) -> ScreenResult:
        writeln(yellow("--- Создание аккаунта ---"))

        name = read_input_cooked("Имя аккаунта: ")
        if not name:
            writeln("Отменено.")
            return ScreenResult.none()

        login = read_input_cooked("Email / логин: ")
        if not login:
            writeln("Отменено.")
            return ScreenResult.none()

        password = read_password("Пароль: ")
        if not password:
            writeln("Отменено.")
            return ScreenResult.none()

        imap_srv, imap_port, smtp_srv, smtp_port = guess_servers(login)

        v = read_input_cooked(f"IMAP сервер [{imap_srv}]: ")
        if v is None:
            writeln("Отменено.")
            return ScreenResult.none()
        if v:
            imap_srv = v
        v = read_input_cooked(f"IMAP порт [{imap_port}]: ")
        if v is None:
            writeln("Отменено.")
            return ScreenResult.none()
        if v:
            imap_port = v
        v = read_input_cooked(f"SMTP сервер [{smtp_srv}]: ")
        if v is None:
            writeln("Отменено.")
            return ScreenResult.none()
        if v:
            smtp_srv = v
        v = read_input_cooked(f"SMTP порт [{smtp_port}]: ")
        if v is None:
            writeln("Отменено.")
            return ScreenResult.none()
        if v:
            smtp_port = v

        # Test connection
        writeln("Проверка подключения...")
        imap = ImapClient()
        err = imap.connect(imap_srv, int(imap_port), login, password)
        if err:
            writeln(red(f"IMAP: {err}"))
            if not confirm("Сохранить аккаунт несмотря на ошибку? (y/n)"):
                writeln("Отменено.")
                return ScreenResult.none()
        else:
            writeln(green("IMAP: OK"))
            imap.disconnect()

        smtp = SmtpClient()
        err = smtp.test_connection(smtp_srv, int(smtp_port), login, password)
        if err:
            writeln(red(f"SMTP: {err}"))
        else:
            writeln(green("SMTP: OK"))

        account = {
            "name": name,
            "imap_server": imap_srv,
            "imap_port": int(imap_port),
            "smtp_server": smtp_srv,
            "smtp_port": int(smtp_port),
            "login": login,
            "password": password,
        }
        self.config.add_account(account)
        writeln(green(f"Аккаунт «{name}» создан."))
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад  h-помощь"


class AccountEditScreen(Screen):
    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return ["настройки", "аккаунты", self._acc.get("name", "?")]

    def render(self):
        a = self._acc
        rows = [
            f"Изменить имя: {a.get('name', '')}",
            f"Изменить IMAP: {a.get('imap_server', '')}:{a.get('imap_port', 993)}",
            f"Изменить SMTP: {a.get('smtp_server', '')}:{a.get('smtp_port', 587)}",
            "Изменить логин/пароль",
            "Проверить подключение",
            red("Удалить аккаунт"),
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return self._edit_name()
        if key == "1":
            return self._edit_imap()
        if key == "2":
            return self._edit_smtp()
        if key == "3":
            return self._edit_credentials()
        if key == "4":
            return self._test_connection()
        if key == "5":
            return self._delete_account()
        return ScreenResult.none()

    def _edit_name(self) -> ScreenResult:
        v = read_input_cooked(f"Имя [{self._acc.get('name', '')}]: ")
        if v:
            self._acc["name"] = v
            self.config.save()
            writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_imap(self) -> ScreenResult:
        v = read_input_cooked(f"IMAP сервер [{self._acc.get('imap_server', '')}]: ")
        if v is None:
            return ScreenResult.none()
        if v:
            self._acc["imap_server"] = v
        v = read_input_cooked(f"IMAP порт [{self._acc.get('imap_port', 993)}]: ")
        if v is None:
            return ScreenResult.none()
        if v:
            self._acc["imap_port"] = int(v)
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_smtp(self) -> ScreenResult:
        v = read_input_cooked(f"SMTP сервер [{self._acc.get('smtp_server', '')}]: ")
        if v is None:
            return ScreenResult.none()
        if v:
            self._acc["smtp_server"] = v
        v = read_input_cooked(f"SMTP порт [{self._acc.get('smtp_port', 587)}]: ")
        if v is None:
            return ScreenResult.none()
        if v:
            self._acc["smtp_port"] = int(v)
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_credentials(self) -> ScreenResult:
        v = read_input_cooked(f"Логин [{self._acc.get('login', '')}]: ")
        if v is None:
            return ScreenResult.none()
        if v:
            self._acc["login"] = v
        p = read_password("Новый пароль (пусто = не менять): ")
        if p is None:
            return ScreenResult.none()
        if p:
            self._acc["password"] = p
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _test_connection(self) -> ScreenResult:
        a = self._acc
        writeln("Проверка IMAP...")
        imap = ImapClient()
        err = imap.connect(a["imap_server"], int(a.get("imap_port", 993)),
                          a["login"], a["password"])
        if err:
            writeln(red(f"IMAP: {err}"))
        else:
            writeln(green("IMAP: OK"))
            imap.disconnect()

        writeln("Проверка SMTP...")
        smtp = SmtpClient()
        err = smtp.test_connection(a["smtp_server"], int(a.get("smtp_port", 587)),
                                   a["login"], a["password"])
        if err:
            writeln(red(f"SMTP: {err}"))
        else:
            writeln(green("SMTP: OK"))

        return ScreenResult.none()

    def _delete_account(self) -> ScreenResult:
        name = self._acc.get("name", "?")
        if confirm(f'Удалить аккаунт «{name}»? (y/n)'):
            # Disconnect if connected
            if self.account_id in self.connections:
                self.connections[self.account_id].disconnect()
                del self.connections[self.account_id]
            self.config.remove_account(self.account_id)
            writeln(f"Аккаунт «{name}» удалён.")
            return ScreenResult.quit()
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад  h-помощь"
