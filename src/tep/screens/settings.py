"""Settings screens: account management, preferences."""

import logging

from tep.config import Config, guess_servers
from tep.display import render_hint, render_list_items, writeln
from tep.imap_client import ImapClient
from tep.input import confirm, read_input_cooked, read_password
from tep.screens.base import Screen, ScreenResult
from tep.smtp_client import SmtpClient
from tep.utils import dim, green, red, yellow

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
    """Top-level account editor: dispatches to per-protocol settings screens
    plus the destructive 'delete' action. Account name is renamed via
    :rename <new name>."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return ["настройки", "аккаунты", self._acc.get("name", "?")]

    def render(self):
        rows = [
            "Настройки IMAP",
            "Настройки SMTP",
            red("Удалить аккаунт"),
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return ScreenResult.push(ImapSettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "1":
            return ScreenResult.push(SmtpSettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "2":
            return self._delete_account()
        return ScreenResult.none()

    def handle_command(self, command: str) -> ScreenResult:
        parts = command.strip().split(None, 1)
        cmd = parts[0].lower() if parts else ""
        args = parts[1].strip() if len(parts) > 1 else ""
        if cmd in ("rename", "переименовать") and args:
            self._acc["name"] = args
            self.config.save()
            writeln(f"Имя изменено на «{args}».")
        return ScreenResult.none()

    def _delete_account(self) -> ScreenResult:
        name = self._acc.get("name", "?")
        if confirm(f'Удалить аккаунт «{name}»? (y/n)'):
            if self.account_id in self.connections:
                self.connections[self.account_id].disconnect()
                del self.connections[self.account_id]
            self.config.remove_account(self.account_id)
            writeln(f"Аккаунт «{name}» удалён.")
            return ScreenResult.quit()
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад  :rename имя — переименовать  h-помощь"


class ImapSettingsScreen(Screen):
    """IMAP-specific settings: server, port, login, password, password_cmd,
    test connection."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return ["настройки", "аккаунты",
                self._acc.get("name", "?"), "IMAP"]

    def render(self):
        a = self._acc
        cmd_status = a.get("password_cmd", "") or dim("(не задана)")
        pw_status = green("задан") if a.get("password") else dim("(нет)")
        rows = [
            f"Сервер: {a.get('imap_server', '')}",
            f"Порт: {a.get('imap_port', 993)}",
            f"Логин: {a.get('login', '')}",
            f"Команда для пароля: {cmd_status}",
            f"Пароль: {pw_status}",
            "Проверить подключение",
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return self._edit_server()
        if key == "1":
            return self._edit_port()
        if key == "2":
            return self._edit_login()
        if key == "3":
            return self._edit_password_cmd()
        if key == "4":
            return self._edit_password()
        if key == "5":
            return self._test_connection()
        return ScreenResult.none()

    def _edit_server(self) -> ScreenResult:
        v = read_input_cooked("IMAP сервер: ",
                              prefill=self._acc.get("imap_server", ""))
        if v is None:
            return ScreenResult.none()
        self._acc["imap_server"] = v.strip()
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_port(self) -> ScreenResult:
        v = read_input_cooked("IMAP порт: ",
                              prefill=str(self._acc.get("imap_port", 993)))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if not v:
            return ScreenResult.none()
        try:
            self._acc["imap_port"] = int(v)
        except ValueError:
            writeln(red(f"Неверный порт: {v}"))
            return ScreenResult.none()
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_login(self) -> ScreenResult:
        v = read_input_cooked("Логин: ", prefill=self._acc.get("login", ""))
        if v is None:
            return ScreenResult.none()
        self._acc["login"] = v
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_password_cmd(self) -> ScreenResult:
        writeln(dim("Shell-команда, печатающая пароль в stdout (например: pass show email/work)."))
        writeln(dim("Пустое значение = очистить (использовать обычный пароль)."))
        v = read_input_cooked("Команда: ",
                              prefill=self._acc.get("password_cmd", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["password_cmd"] = v
            from tep.crypto import run_password_cmd
            pw = run_password_cmd(v)
            if pw:
                self._acc["password"] = pw
                writeln(green("Команда сохранена, пароль получен."))
            else:
                writeln(red("Команда сохранена, но пароль не получен — проверьте её работу."))
        else:
            self._acc.pop("password_cmd", None)
            writeln("Команда очищена.")
        self.config.save()
        return ScreenResult.none()

    def _edit_password(self) -> ScreenResult:
        if self._acc.get("password_cmd"):
            writeln(yellow("Внимание: задана команда для пароля — она в приоритете"))
            writeln(yellow("над обычным паролем. Очистите её, чтобы пароль использовался."))
        p = read_password("Пароль (пусто = не менять): ")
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
                           a.get("login", ""), a.get("password", ""))
        if err:
            writeln(red(f"IMAP: {err}"))
        else:
            writeln(green("IMAP: OK"))
            imap.disconnect()
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад  h-помощь"


class SmtpSettingsScreen(Screen):
    """SMTP-specific settings: server, port + optional login/password/cmd
    overrides, test connection."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return ["настройки", "аккаунты",
                self._acc.get("name", "?"), "SMTP"]

    def render(self):
        a = self._acc
        login_status = a.get("smtp_login", "") or dim("(используется общий)")
        cmd_status = a.get("smtp_password_cmd", "") or dim("(не задана)")
        pw_status = (green("задан") if a.get("smtp_password")
                     else dim("(используется общий)"))
        rows = [
            f"Сервер: {a.get('smtp_server', '')}",
            f"Порт: {a.get('smtp_port', 587)}",
            f"Логин (опц.): {login_status}",
            f"Команда для пароля (опц.): {cmd_status}",
            f"Пароль (опц.): {pw_status}",
            "Проверить подключение",
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return self._edit_server()
        if key == "1":
            return self._edit_port()
        if key == "2":
            return self._edit_login()
        if key == "3":
            return self._edit_password_cmd()
        if key == "4":
            return self._edit_password()
        if key == "5":
            return self._test_connection()
        return ScreenResult.none()

    def _edit_server(self) -> ScreenResult:
        v = read_input_cooked("SMTP сервер: ",
                              prefill=self._acc.get("smtp_server", ""))
        if v is None:
            return ScreenResult.none()
        self._acc["smtp_server"] = v.strip()
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_port(self) -> ScreenResult:
        v = read_input_cooked("SMTP порт: ",
                              prefill=str(self._acc.get("smtp_port", 587)))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if not v:
            return ScreenResult.none()
        try:
            self._acc["smtp_port"] = int(v)
        except ValueError:
            writeln(red(f"Неверный порт: {v}"))
            return ScreenResult.none()
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_login(self) -> ScreenResult:
        writeln(dim("Логин для SMTP. Пусто = использовать общий логин аккаунта."))
        v = read_input_cooked("SMTP логин: ",
                              prefill=self._acc.get("smtp_login", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["smtp_login"] = v
        else:
            self._acc.pop("smtp_login", None)
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_password_cmd(self) -> ScreenResult:
        writeln(dim("Shell-команда для SMTP-пароля (например: pass show smtp/sendgrid)."))
        writeln(dim("Пустое значение = очистить (использовать общий пароль или SMTP-пароль)."))
        v = read_input_cooked("SMTP команда: ",
                              prefill=self._acc.get("smtp_password_cmd", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["smtp_password_cmd"] = v
            from tep.crypto import run_password_cmd
            pw = run_password_cmd(v)
            if pw:
                self._acc["smtp_password"] = pw
                writeln(green("Команда сохранена, пароль получен."))
            else:
                writeln(red("Команда сохранена, но пароль не получен — проверьте её работу."))
        else:
            self._acc.pop("smtp_password_cmd", None)
            writeln("Команда очищена.")
        self.config.save()
        return ScreenResult.none()

    def _edit_password(self) -> ScreenResult:
        if self._acc.get("smtp_password_cmd"):
            writeln(yellow("Внимание: задана команда для SMTP-пароля — она в приоритете."))
        writeln(dim("Пустой ввод не изменяет текущий SMTP-пароль."))
        p = read_password("SMTP-пароль (пусто = не менять): ")
        if p is None:
            return ScreenResult.none()
        if p:
            self._acc["smtp_password"] = p
            self.config.save()
            writeln("Сохранено.")
        return ScreenResult.none()

    def _test_connection(self) -> ScreenResult:
        from tep.config import get_smtp_credentials
        a = self._acc
        smtp_login, smtp_password = get_smtp_credentials(a)
        writeln("Проверка SMTP...")
        smtp = SmtpClient()
        err = smtp.test_connection(a["smtp_server"], int(a.get("smtp_port", 587)),
                                   smtp_login, smtp_password)
        if err:
            writeln(red(f"SMTP: {err}"))
        else:
            writeln(green("SMTP: OK"))
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад  h-помощь"
