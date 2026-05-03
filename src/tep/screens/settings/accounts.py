"""Account settings screen: account list."""

from tep.config import Config, guess_servers
from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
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
        return [_("Settings"), _("Account management")]

    def render(self):
        rows = [yellow(_("Add account"))]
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
        writeln(yellow(_("--- Create account ---")))

        name = read_input_cooked(_("Account name: "))
        if not name:
            writeln(_("Cancelled."))
            return ScreenResult.none()

        login = read_input_cooked(_("Email / login: "))
        if not login:
            writeln(_("Cancelled."))
            return ScreenResult.none()

        password = read_password(_("Password (Enter for OAuth2): "))
        if password is None:
            writeln(_("Cancelled."))
            return ScreenResult.none()
        password = password or ""
        use_oauth2 = not password

        if use_oauth2:
            writeln(dim(_("OAuth2 mode — password not needed.")))

        imap_srv, imap_port, smtp_srv, smtp_port = guess_servers(login)

        v = read_input_cooked(_("IMAP server: "), prefill=imap_srv)
        if v is None:
            writeln(_("Cancelled."))
            return ScreenResult.none()
        if v:
            imap_srv = v
        v = read_input_cooked(_("IMAP port: "), prefill=imap_port)
        if v is None:
            writeln(_("Cancelled."))
            return ScreenResult.none()
        if v:
            imap_port = v
        v = read_input_cooked(_("SMTP server: "), prefill=smtp_srv)
        if v is None:
            writeln(_("Cancelled."))
            return ScreenResult.none()
        if v:
            smtp_srv = v
        v = read_input_cooked(_("SMTP port: "), prefill=smtp_port)
        if v is None:
            writeln(_("Cancelled."))
            return ScreenResult.none()
        if v:
            smtp_port = v

        # OAuth2: suggest and edit token command
        oauth2_token_cmd = ""
        if use_oauth2:
            from tep.screens.settings.protocol import _get_oauth2_servers
            import secrets as _secrets
            provider = _get_oauth2_servers().get(imap_srv.lower(), "")
            if provider:
                secret = _secrets.token_urlsafe(16)
                suggested = f"tep oauth {provider} {login} {secret}"
            else:
                suggested = ""
            writeln(dim(_("Token command for OAuth2 authentication.")))
            v = read_input_cooked(_("Token command: "), prefill=suggested)
            if v is None:
                writeln(_("Cancelled."))
                return ScreenResult.none()
            oauth2_token_cmd = v.strip()
            if not oauth2_token_cmd:
                writeln(red(_("Token command is required for OAuth2.")))
                writeln(_("Cancelled."))
                return ScreenResult.none()

        account = {
            "name": name,
            "imap_server": imap_srv,
            "imap_port": int(imap_port),
            "smtp_server": smtp_srv,
            "smtp_port": int(smtp_port),
            "login": login,
            "password": password,
        }
        if use_oauth2:
            account["auth_method"] = "oauth2"
            account["oauth2_token_cmd"] = oauth2_token_cmd

        # Test connection
        if use_oauth2:
            writeln(_("Running OAuth2 setup..."))
            from tep.crypto import run_token_cmd_interactive
            token, error = run_token_cmd_interactive(oauth2_token_cmd)
            if token:
                writeln(green(_("Token obtained.")))
                # Test IMAP with token
                writeln(_("Testing IMAP..."))
                imap = ImapClient()
                err = imap.connect(imap_srv, int(imap_port), login, "",
                                   auth_method="oauth2",
                                   oauth2_token_cmd=oauth2_token_cmd)
                if err:
                    writeln(red(f"IMAP: {err}"))
                else:
                    writeln(green("IMAP: OK"))
                    imap.disconnect()
            else:
                if error:
                    writeln(red(error))
                writeln(yellow(_("OAuth2 setup incomplete — "
                                 "configure later in account settings.")))
        elif password:
            writeln(_("Testing connection..."))
            imap = ImapClient()
            err = imap.connect(imap_srv, int(imap_port), login, password)
            if err:
                writeln(red(f"IMAP: {err}"))
                if not confirm(_("Save account despite error? (y/n)")):
                    writeln(_("Cancelled."))
                    return ScreenResult.none()
            else:
                writeln(green("IMAP: OK"))
                imap.disconnect()

            smtp = SmtpClient()
            err = smtp.test_connection(smtp_srv, int(smtp_port), login,
                                       password)
            if err:
                writeln(red(f"SMTP: {err}"))
            else:
                writeln(green("SMTP: OK"))

        self.config.add_account(account)
        writeln(green(_('Account "{name}" created.').format(name=name)))
        return ScreenResult.none()

    def get_hint(self):
        return _("q:back h:help")
