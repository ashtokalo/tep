"""Security settings screen: GPG signing/encryption."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
from tep.imap_client import ImapClient
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, green, red, yellow


def _format_gpg_key(key: str) -> str:
    """Format GPG key ID for display, resolving uid if possible."""
    if not key:
        return dim(_("(not set)"))
    from tep.services.gpg import list_secret_keys
    for k in list_secret_keys():
        if k["keyid"] == key or k["keyid"].endswith(key):
            return f"{key[-8:]} ({k['uid']})"
    return key[-8:]


class SecuritySettingsScreen(Screen):
    """GPG signing/encryption settings for an account."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return [_("Settings"), _("Account management"),
                self._acc.get("name", "?"), _("Security")]

    def render(self):
        a = self._acc
        key_display = _format_gpg_key(a.get("gpg_key", ""))
        sign_all = green(_("yes")) if a.get("gpg_sign_all") else _("no")
        verify_all = green(_("yes")) if a.get("gpg_verify_all") else _("no")
        attach_key = green(_("yes")) if a.get("gpg_attach_key") else _("no")
        rows = [
            _("GPG signing key: {value}").format(value=key_display),
            _("Sign all outgoing: {value}").format(value=sign_all),
            _("Verify all incoming: {value}").format(value=verify_all),
            _("Always attach public key: {value}").format(value=attach_key),
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            from tep.screens.settings.gpg_key import GpgKeyScreen
            return ScreenResult.push(GpgKeyScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "1":
            self._acc["gpg_sign_all"] = not self._acc.get("gpg_sign_all", False)
            self.config.save()
            status = _("enabled") if self._acc["gpg_sign_all"] else _("disabled")
            writeln(_("Outgoing signing: {status}").format(status=status))
            return ScreenResult.none()
        if key == "2":
            self._acc["gpg_verify_all"] = not self._acc.get("gpg_verify_all", False)
            self.config.save()
            status = _("enabled") if self._acc["gpg_verify_all"] else _("disabled")
            writeln(_("Incoming verification: {status}").format(status=status))
            return ScreenResult.none()
        if key == "3":
            self._acc["gpg_attach_key"] = not self._acc.get("gpg_attach_key", False)
            self.config.save()
            status = _("enabled") if self._acc["gpg_attach_key"] else _("disabled")
            writeln(_("Public key attachment: {status}").format(status=status))
            return ScreenResult.none()
        return ScreenResult.none()

    def get_hint(self):
        return _("q:back h:help")
