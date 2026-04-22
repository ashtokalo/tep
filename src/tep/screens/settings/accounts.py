"""Account settings screen: account list."""

from tep.config import Config, guess_servers
from tep.display import render_hint, render_list_items, writeln
from tep.imap_client import ImapClient
from tep.input import confirm, read_input_cooked, read_password
from tep.screens.base import Screen, ScreenResult
from tep.smtp_client import SmtpClient
from tep.utils import dim, green, red, yellow


class AccountsSettingsScreen(Screen):
    def __init__(self, config: Config, connections: dict[int, ImapClient]):
        self.config = config
        self.connections = connections
        self.page = 0
        self.total_pages = 0

    def get_breadcrumb(self):
        return ["настройки", "аккаунты"]

    def render(self):
        rows = [yellow("Добавить аккаунт")]
        for acc in self.config.accounts:
            name = acc.get("name", acc.get("login", "?"))
            server = acc.get("imap_server", "")
            rows.append(f"{name} ({server})")
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key.isdigit():
            idx = int(key)
            if idx == 0:
                return self._create_account()
            acc_idx = idx - 1
            if 0 <= acc_idx < len(self.config.accounts):
                from tep.screens.settings.account_edit import AccountEditScreen
                return ScreenResult.push(AccountEditScreen(
                    self.config, self.connections,
                    self.config.accounts[acc_idx].get("id", 0),
                ))
        return ScreenResult.none()

    def _create_account(self) -> ScreenResult:
        writeln(yellow("--- Создание аккаунта ---"))

        name = read_input_cooked("Название аккаунта: ")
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

        v = read_input_cooked("IMAP сервер: ", prefill=imap_srv)
        if v is None:
            writeln("Отменено.")
            return ScreenResult.none()
        if v:
            imap_srv = v
        v = read_input_cooked("IMAP порт: ", prefill=imap_port)
        if v is None:
            writeln("Отменено.")
            return ScreenResult.none()
        if v:
            imap_port = v
        v = read_input_cooked("SMTP сервер: ", prefill=smtp_srv)
        if v is None:
            writeln("Отменено.")
            return ScreenResult.none()
        if v:
            smtp_srv = v
        v = read_input_cooked("SMTP порт: ", prefill=smtp_port)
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
