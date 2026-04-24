"""Protocol settings screens: IMAP and SMTP configuration."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
from tep.imap_client import ImapClient
from tep.input import read_input_cooked, read_password
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, green, red, yellow


def _get_oauth2_servers() -> dict[str, str]:
    """IMAP server → OAuth2 provider mapping (loaded from provider configs)."""
    try:
        from tep.oauth2 import IMAP_SERVER_MAP
        return IMAP_SERVER_MAP
    except Exception:
        return {}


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
        return [_("settings"), _("accounts"),
                self._acc.get("name", "?"), self._protocol]

    def render(self):
        a = self._acc
        login_val = a.get(self._login_field, "")
        if self._login_optional:
            login_status = login_val or dim(_("(uses shared)"))
            login_label = _("Login (opt.)")
        else:
            login_status = login_val
            login_label = _("Login")

        auth = a.get("auth_method", "password")
        auth_label = "OAuth2" if auth == "oauth2" else _("password")

        rows = [
            _("Server: {value}").format(value=a.get(self._server_field, '')),
            _("Port: {value}").format(value=a.get(self._port_field, self._default_port)),
            f"{login_label}: {login_status}",
            _("Auth: {method}").format(method=auth_label),
        ]

        if auth == "oauth2":
            token_cmd = a.get("oauth2_token_cmd", "") or dim(_("(not set)"))
            rows.append(_("Token command: {value}").format(value=token_cmd))
        else:
            cmd_status = a.get(self._password_cmd_field, "") or dim(_("(not set)"))
            if self._password_optional:
                pw_status = (green(_("set")) if a.get(self._password_field)
                             else dim(_("(uses shared)")))
                cmd_label = _("Password command (opt.)")
                pw_label = _("Password (opt.)")
            else:
                pw_status = green(_("set")) if a.get(self._password_field) else dim(_("(none)"))
                cmd_label = _("Password command")
                pw_label = _("Password")
            rows.append(f"{cmd_label}: {cmd_status}")
            rows.append(f"{pw_label}: {pw_status}")

        rows.append(_("Test connection"))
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
            return self._cycle_auth_method()

        auth = self._acc.get("auth_method", "password")
        if auth == "oauth2":
            if key == "4":
                return self._edit_token_cmd()
            if key == "5":
                return self._test_connection()
        else:
            if key == "4":
                return self._edit_password_cmd()
            if key == "5":
                return self._edit_password()
            if key == "6":
                return self._test_connection()
        return ScreenResult.none()

    def _cycle_auth_method(self) -> ScreenResult:
        current = self._acc.get("auth_method", "password")
        new_method = "oauth2" if current != "oauth2" else "password"
        self._acc["auth_method"] = new_method
        # Auto-prefill token command for known providers
        if new_method == "oauth2" and not self._acc.get("oauth2_token_cmd"):
            cmd = self._suggest_token_cmd()
            if cmd:
                self._acc["oauth2_token_cmd"] = cmd
        self.config.save()
        return ScreenResult.none()

    def _suggest_token_cmd(self) -> str:
        """Suggest oauth2_token_cmd based on IMAP server."""
        imap_server = self._acc.get("imap_server", "").lower()
        provider = _get_oauth2_servers().get(imap_server)
        if not provider:
            return ""
        login = self._acc.get("login", "")
        if not login:
            return ""
        import secrets
        secret = secrets.token_urlsafe(16)  # 22 chars
        return f"tep oauth {provider} {login} {secret}"

    def _edit_token_cmd(self) -> ScreenResult:
        writeln(dim(_("Shell command that prints OAuth2 access token to stdout.")))
        writeln(dim(_("Example: tep oauth gmail user@gmail.com")))
        prefill = self._acc.get("oauth2_token_cmd", "")
        if not prefill:
            prefill = self._suggest_token_cmd()
        v = read_input_cooked(
            _("Token command: "),
            prefill=prefill)
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["oauth2_token_cmd"] = v
            self.config.save()
            writeln(_("Running token command..."))
            from tep.crypto import run_token_cmd_interactive
            token, error = run_token_cmd_interactive(v)
            if token:
                writeln(green(_("Command saved, token obtained.")))
            else:
                if error:
                    writeln(red(error))
                writeln(red(_("Command saved, but token not obtained — check the command.")))
            from tep.input import confirm
            confirm(_("Press Enter"))
        else:
            self._acc.pop("oauth2_token_cmd", None)
            writeln(_("Command cleared."))
            self.config.save()
        return ScreenResult.none()

    def _edit_server(self) -> ScreenResult:
        v = read_input_cooked(_("{protocol} server: ").format(protocol=self._protocol),
                              prefill=self._acc.get(self._server_field, ""))
        if v is None:
            return ScreenResult.none()
        self._acc[self._server_field] = v.strip()
        self.config.save()
        writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_port(self) -> ScreenResult:
        v = read_input_cooked(
            _("{protocol} port: ").format(protocol=self._protocol),
            prefill=str(self._acc.get(self._port_field, self._default_port)))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if not v:
            return ScreenResult.none()
        try:
            self._acc[self._port_field] = int(v)
        except ValueError:
            writeln(red(_("Invalid port: {value}").format(value=v)))
            return ScreenResult.none()
        self.config.save()
        writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_login(self) -> ScreenResult:
        if self._login_optional:
            writeln(dim(_("Login for {protocol}. Empty = use shared account login.").format(
                protocol=self._protocol)))
        v = read_input_cooked(
            _("{protocol} Login: ").format(protocol=self._protocol + ' ') if self._login_optional
            else _("Login: "),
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
        writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_password_cmd(self) -> ScreenResult:
        writeln(dim(self._password_cmd_hint()))
        writeln(dim(self._password_cmd_clear_hint()))
        v = read_input_cooked(
            _("{protocol} Command: ").format(protocol=self._protocol + ' ') if self._password_optional
            else _("Command: "),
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
                writeln(green(_("Command saved, password obtained.")))
            else:
                writeln(red(_("Command saved, but password not obtained — check the command.")))
        else:
            self._acc.pop(self._password_cmd_field, None)
            writeln(_("Command cleared."))
        self.config.save()
        return ScreenResult.none()

    def _password_cmd_hint(self) -> str:
        if self._password_optional:
            return _("Shell command for {protocol} password (e.g.: pass show smtp/sendgrid).").format(
                protocol=self._protocol)
        return _("Shell command that prints password to stdout (e.g.: pass show email/work).")

    def _password_cmd_clear_hint(self) -> str:
        if self._password_optional:
            return _("Empty = clear (use shared or {protocol} password).").format(
                protocol=self._protocol)
        return _("Empty = clear (use regular password).")

    def _edit_password(self) -> ScreenResult:
        if self._acc.get(self._password_cmd_field):
            if self._password_optional:
                writeln(yellow(_("Note: password command is set for {protocol} — it takes priority.").format(
                    protocol=self._protocol)))
            else:
                writeln(yellow(_("Note: password command is set — it takes priority.")))
                writeln(yellow(_("Clear it to use the regular password.")))
        if self._password_optional:
            writeln(dim(_("Empty input does not change the current {protocol} password.").format(
                protocol=self._protocol)))
        prompt = (_("{protocol} password (empty = no change): ").format(protocol=self._protocol)
                  if self._password_optional
                  else _("Password (empty = no change): "))
        p = read_password(prompt)
        if p is None:
            return ScreenResult.none()
        if p:
            self._acc[self._password_field] = p
            self.config.save()
            writeln(_("Saved."))
        return ScreenResult.none()

    def _run_oauth_setup(self) -> bool:
        """Run OAuth2 token command interactively. Returns True if token obtained."""
        token_cmd = self._acc.get("oauth2_token_cmd", "")
        if not token_cmd:
            writeln(red(_("OAuth2 token command not set")))
            return False
        writeln(_("Running OAuth2 setup..."))
        from tep.crypto import run_token_cmd_interactive
        token, error = run_token_cmd_interactive(token_cmd)
        if token:
            writeln(green(_("Token obtained.")))
            return True
        if error:
            writeln(red(error))
        return False

    def _test_connection(self) -> ScreenResult:
        """Subclass must override this."""
        raise NotImplementedError

    def get_hint(self):
        return _("q:back h:help")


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
        writeln(_("Testing IMAP..."))
        err = self._try_imap_connect()
        if err and a.get("auth_method") == "oauth2":
            writeln(red(f"IMAP: {err}"))
            if self._run_oauth_setup():
                writeln(_("Retrying IMAP..."))
                err = self._try_imap_connect()
        if err:
            writeln(red(f"IMAP: {err}"))
        else:
            writeln(green("IMAP: OK"))
        return ScreenResult.none()

    def _try_imap_connect(self) -> str | None:
        a = self._acc
        imap = ImapClient()
        err = imap.connect(a["imap_server"], int(a.get("imap_port", 993)),
                           a.get("login", ""), a.get("password", ""),
                           auth_method=a.get("auth_method", "password"),
                           oauth2_token_cmd=a.get("oauth2_token_cmd", ""))
        if not err:
            imap.disconnect()
        return err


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
        a = self._acc
        writeln(_("Testing SMTP..."))
        err = self._try_smtp_connect()
        if err and a.get("auth_method") == "oauth2":
            writeln(red(f"SMTP: {err}"))
            if self._run_oauth_setup():
                writeln(_("Retrying SMTP..."))
                err = self._try_smtp_connect()
        if err:
            writeln(red(f"SMTP: {err}"))
        else:
            writeln(green("SMTP: OK"))

    def _try_smtp_connect(self) -> str | None:
        from tep.config import get_smtp_credentials
        from tep.smtp_client import SmtpClient
        a = self._acc
        smtp_login, smtp_password = get_smtp_credentials(a)
        smtp = SmtpClient()
        return smtp.test_connection(
            a["smtp_server"], int(a.get("smtp_port", 587)),
            smtp_login, smtp_password,
            auth_method=a.get("auth_method", "password"),
            oauth2_token_cmd=a.get("oauth2_token_cmd", ""))
        return ScreenResult.none()
