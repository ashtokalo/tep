"""Account editor screen: profile fields, protocol settings, delete."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
from tep.imap_client import ImapClient
from tep.input import confirm, read_input_cooked
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, green, red


class AccountEditScreen(Screen):
    """Top-level account editor: account profile fields (name, from_name,
    email), dispatches to per-protocol settings, delete."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return [_("settings"), _("accounts"), self._acc.get("name", "?")]

    def render(self):
        a = self._acc
        from_name = a.get("from_name", "") or dim(_("(not set)"))
        email = a.get("email", "") or dim(_("(uses login)"))
        sig_status = green(_("yes")) if a.get("signature") else dim(_("no"))
        html_sig_status = green(_("yes")) if a.get("html_signature") else dim(_("no"))
        rows = [
            _("Name: {value}").format(value=a.get('name', '?')),
            _("Sender name: {value}").format(value=from_name),
            _("Email: {value}").format(value=email),
            _("Signature: {value}").format(value=sig_status),
            _("HTML signature: {value}").format(value=html_sig_status),
            _("Security"),
            _("IMAP settings"),
            _("SMTP settings"),
            red(_("Delete account")),
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return self._edit_name()
        if key == "1":
            return self._edit_from_name()
        if key == "2":
            return self._edit_email()
        if key == "3":
            return self._edit_signature()
        if key == "4":
            return self._edit_html_signature()
        if key == "5":
            from tep.screens.settings.security import SecuritySettingsScreen
            return ScreenResult.push(SecuritySettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "6":
            from tep.screens.settings.protocol import ImapSettingsScreen
            return ScreenResult.push(ImapSettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "7":
            from tep.screens.settings.protocol import SmtpSettingsScreen
            return ScreenResult.push(SmtpSettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "8":
            return self._delete_account()
        return ScreenResult.none()

    def _edit_name(self) -> ScreenResult:
        v = read_input_cooked(_("Account name: "),
                              prefill=self._acc.get("name", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["name"] = v
            self.config.save()
            writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_from_name(self) -> ScreenResult:
        v = read_input_cooked(_("Sender name: "),
                              prefill=self._acc.get("from_name", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["from_name"] = v
        else:
            self._acc.pop("from_name", None)
        self.config.save()
        writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_email(self) -> ScreenResult:
        writeln(dim(_("Email for From header. Empty = use login.")))
        v = read_input_cooked("Email: ",
                              prefill=self._acc.get("email", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["email"] = v
        else:
            self._acc.pop("email", None)
        self.config.save()
        writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_signature(self) -> ScreenResult:
        import os
        import tempfile
        current = self._acc.get("signature", "")
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False,
                                         encoding="utf-8") as f:
            f.write(current)
            tmp = f.name
        editor = self.config.get_editor()
        os.system(f"{editor} {tmp}")
        try:
            with open(tmp, "r", encoding="utf-8") as f:
                new_sig = f.read()
            os.unlink(tmp)
        except Exception:
            return ScreenResult.none()
        new_sig = new_sig.rstrip()
        if new_sig:
            self._acc["signature"] = new_sig
        else:
            self._acc.pop("signature", None)
        self.config.save()
        writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_html_signature(self) -> ScreenResult:
        import os
        import tempfile
        current = self._acc.get("html_signature", "")
        with tempfile.NamedTemporaryFile(mode="w", suffix=".md", delete=False,
                                         encoding="utf-8") as f:
            f.write(current)
            tmp = f.name
        editor = self.config.get_editor()
        os.system(f"{editor} {tmp}")
        try:
            with open(tmp, "r", encoding="utf-8") as f:
                new_sig = f.read()
            os.unlink(tmp)
        except Exception:
            return ScreenResult.none()
        new_sig = new_sig.rstrip()
        if new_sig:
            self._acc["html_signature"] = new_sig
        else:
            self._acc.pop("html_signature", None)
        self.config.save()
        writeln(_("Saved."))
        return ScreenResult.none()

    def _delete_account(self) -> ScreenResult:
        name = self._acc.get("name", "?")
        if confirm(_('Delete account "{name}"? (y/n)').format(name=name)):
            if self.account_id in self.connections:
                self.connections[self.account_id].disconnect()
                del self.connections[self.account_id]
            self.config.remove_account(self.account_id)
            writeln(_('Account "{name}" deleted.').format(name=name))
            return ScreenResult.quit()
        return ScreenResult.none()

    def get_hint(self):
        return _("q:back h:help")
