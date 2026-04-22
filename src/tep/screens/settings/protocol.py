"""Protocol settings screens: IMAP and SMTP configuration."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.imap_client import ImapClient
from tep.input import read_input_cooked, read_password
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, green, red, yellow


class _ProtocolSettingsBase(Screen):
    """Base class for protocol-specific settings (IMAP/SMTP).
    Subclasses set class attributes to parameterize behavior."""

    # Subclass must set these:
    _protocol: str = ""           # "IMAP" or "SMTP"
    _server_field: str = ""       # "imap_server" or "smtp_server"
    _port_field: str = ""         # "imap_port" or "smtp_port"
    _default_port: int = 0        # 993 or 587
    _login_field: str = ""        # "login" or "smtp_login"
    _password_field: str = ""     # "password" or "smtp_password"
    _password_cmd_field: str = "" # "password_cmd" or "smtp_password_cmd"
    _login_optional: bool = False # SMTP login is optional (falls back to main)
    _password_optional: bool = False  # SMTP password is optional

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return ["настройки", "аккаунты",
                self._acc.get("name", "?"), self._protocol]

    def render(self):
        a = self._acc
        login_val = a.get(self._login_field, "")
        if self._login_optional:
            login_status = login_val or dim("(используется общий)")
            login_label = "Логин (опц.)"
        else:
            login_status = login_val
            login_label = "Логин"
        cmd_status = a.get(self._password_cmd_field, "") or dim("(не задана)")
        if self._password_optional:
            pw_status = (green("задан") if a.get(self._password_field)
                         else dim("(используется общий)"))
            cmd_label = "Команда для пароля (опц.)"
            pw_label = "Пароль (опц.)"
        else:
            pw_status = green("задан") if a.get(self._password_field) else dim("(нет)")
            cmd_label = "Команда для пароля"
            pw_label = "Пароль"
        rows = [
            f"Сервер: {a.get(self._server_field, '')}",
            f"Порт: {a.get(self._port_field, self._default_port)}",
            f"{login_label}: {login_status}",
            f"{cmd_label}: {cmd_status}",
            f"{pw_label}: {pw_status}",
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
        v = read_input_cooked(f"{self._protocol} сервер: ",
                              prefill=self._acc.get(self._server_field, ""))
        if v is None:
            return ScreenResult.none()
        self._acc[self._server_field] = v.strip()
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_port(self) -> ScreenResult:
        v = read_input_cooked(
            f"{self._protocol} порт: ",
            prefill=str(self._acc.get(self._port_field, self._default_port)))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if not v:
            return ScreenResult.none()
        try:
            self._acc[self._port_field] = int(v)
        except ValueError:
            writeln(red(f"Неверный порт: {v}"))
            return ScreenResult.none()
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_login(self) -> ScreenResult:
        if self._login_optional:
            writeln(dim(f"Логин для {self._protocol}. "
                        "Пусто = использовать общий логин аккаунта."))
        v = read_input_cooked(
            f"{self._protocol + ' ' if self._login_optional else ''}Логин: ",
            prefill=self._acc.get(self._login_field, ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if self._login_optional:
            if v:
                self._acc[self._login_field] = v
            else:
                self._acc.pop(self._login_field, None)
        else:
            self._acc[self._login_field] = v
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_password_cmd(self) -> ScreenResult:
        writeln(dim(self._password_cmd_hint()))
        writeln(dim(self._password_cmd_clear_hint()))
        v = read_input_cooked(
            f"{self._protocol + ' ' if self._password_optional else ''}Команда: ",
            prefill=self._acc.get(self._password_cmd_field, ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc[self._password_cmd_field] = v
            from tep.crypto import run_password_cmd
            pw = run_password_cmd(v)
            if pw:
                self._acc[self._password_field] = pw
                writeln(green("Команда сохранена, пароль получен."))
            else:
                writeln(red("Команда сохранена, но пароль не получен "
                            "— проверьте её работу."))
        else:
            self._acc.pop(self._password_cmd_field, None)
            writeln("Команда очищена.")
        self.config.save()
        return ScreenResult.none()

    def _password_cmd_hint(self) -> str:
        if self._password_optional:
            return (f"Shell-команда для {self._protocol}-пароля "
                    "(например: pass show smtp/sendgrid).")
        return ("Shell-команда, печатающая пароль в stdout "
                "(например: pass show email/work).")

    def _password_cmd_clear_hint(self) -> str:
        if self._password_optional:
            return (f"Пустое значение = очистить "
                    f"(использовать общий пароль или {self._protocol}-пароль).")
        return "Пустое значение = очистить (использовать обычный пароль)."

    def _edit_password(self) -> ScreenResult:
        if self._acc.get(self._password_cmd_field):
            if self._password_optional:
                writeln(yellow(f"Внимание: задана команда для "
                               f"{self._protocol}-пароля — она в приоритете."))
            else:
                writeln(yellow("Внимание: задана команда для пароля "
                               "— она в приоритете"))
                writeln(yellow("над обычным паролем. Очистите её, "
                               "чтобы пароль использовался."))
        if self._password_optional:
            writeln(dim(f"Пустой ввод не изменяет текущий "
                        f"{self._protocol}-пароль."))
        prompt = (f"{self._protocol}-пароль (пусто = не менять): "
                  if self._password_optional
                  else "Пароль (пусто = не менять): ")
        p = read_password(prompt)
        if p is None:
            return ScreenResult.none()
        if p:
            self._acc[self._password_field] = p
            self.config.save()
            writeln("Сохранено.")
        return ScreenResult.none()

    def _test_connection(self) -> ScreenResult:
        """Subclass must override this."""
        raise NotImplementedError

    def get_hint(self):
        return "q-назад  h-помощь"


class ImapSettingsScreen(_ProtocolSettingsBase):
    """IMAP-specific settings: server, port, login, password, password_cmd,
    test connection."""

    _protocol = "IMAP"
    _server_field = "imap_server"
    _port_field = "imap_port"
    _default_port = 993
    _login_field = "login"
    _password_field = "password"
    _password_cmd_field = "password_cmd"
    _login_optional = False
    _password_optional = False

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


class SmtpSettingsScreen(_ProtocolSettingsBase):
    """SMTP-specific settings: server, port + optional login/password/cmd
    overrides, test connection."""

    _protocol = "SMTP"
    _server_field = "smtp_server"
    _port_field = "smtp_port"
    _default_port = 587
    _login_field = "smtp_login"
    _password_field = "smtp_password"
    _password_cmd_field = "smtp_password_cmd"
    _login_optional = True
    _password_optional = True

    def _test_connection(self) -> ScreenResult:
        from tep.config import get_smtp_credentials
        from tep.smtp_client import SmtpClient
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
