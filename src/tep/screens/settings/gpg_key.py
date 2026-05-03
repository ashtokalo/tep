"""GPG key management screen: select, create, import, export."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
from tep.imap_client import ImapClient
from tep.input import confirm, path_completer, read_input_cooked, read_password
from tep.screens.base import Screen, ScreenResult
from tep.screens.settings.security import _format_gpg_key
from tep.utils import dim, green, red, yellow


class GpgKeyScreen(Screen):
    """GPG key management: select from keyring, create new, enter manually."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return [_("settings"), _("accounts"),
                self._acc.get("name", "?"), _("security"), _("GPG key")]

    def render(self):
        current_key = self._acc.get("gpg_key", "")
        key_display = _format_gpg_key(current_key)
        writeln(_("Current key: {key}").format(key=key_display))
        if current_key:
            from tep.services.gpg import get_fingerprint
            fp = get_fingerprint(current_key)
            if fp:
                # Format as groups of 4: ABCD 1234 EF56 ...
                spaced = " ".join(fp[i:i+4] for i in range(0, len(fp), 4))
                writeln(f"Fingerprint:  {dim(spaced)}")
        writeln("")

        from tep.services.gpg import gpg_available, list_secret_keys
        if not gpg_available():
            writeln(red(_("GPG is not installed.")))
            render_hint(_("q:back"))
            return

        keys = list_secret_keys()
        self._keys = keys
        current_key = self._acc.get("gpg_key", "")
        rows = [
            yellow(_("Generate new key")),
            _("Import key from file"),
            _("Enter Key ID manually"),
        ]
        if current_key:
            rows.append(_("Export public key"))
            rows.append(_("Export private and public key"))
            rows.append(_("Send to keyserver"))
            rows.append(_("Check on keyserver"))
            rows.append(_("Clear"))
        self._keys_base = len(rows)
        for k in keys:
            rows.append(_("Select: {keyid} {uid}").format(keyid=k['keyid'][-8:], uid=k['uid']))
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        from tep.services.gpg import gpg_available
        if not gpg_available():
            return ScreenResult.none()
        if not key.isdigit():
            return ScreenResult.none()
        idx = int(key)
        if idx == 0:
            return self._generate_key()
        if idx == 1:
            return self._import_key()
        if idx == 2:
            return self._manual_input()
        current_key = self._acc.get("gpg_key", "")
        if current_key:
            if idx == 3:
                return self._export_public()
            if idx == 4:
                return self._export_secret()
            if idx == 5:
                return self._send_to_keyserver()
            if idx == 6:
                return self._check_keyserver()
            if idx == 7:
                self._acc.pop("gpg_key", None)
                self.config.save()
                writeln(_("Key cleared."))
                return ScreenResult.none()
        ki = idx - self._keys_base
        if 0 <= ki < len(self._keys):
            k = self._keys[ki]
            self._acc["gpg_key"] = k["keyid"]
            self.config.save()
            writeln(_("Key set: {keyid} {uid}").format(keyid=k['keyid'][-8:], uid=k['uid']))
            return ScreenResult.none()
        return ScreenResult.none()

    def _generate_key(self) -> ScreenResult:
        import os
        import subprocess
        login = self._acc.get("login", "")
        from_name = self._acc.get("from_name", "")
        email = self._acc.get("email", "") or login

        name = read_input_cooked(_("Name for key: "), prefill=from_name)
        if name is None:
            return ScreenResult.none()
        name = name.strip()
        if not name:
            writeln(red(_("Name is required.")))
            return ScreenResult.none()

        key_email = read_input_cooked(_("Email for key: "), prefill=email)
        if key_email is None:
            return ScreenResult.none()
        key_email = key_email.strip()
        if not key_email:
            writeln(red(_("Email is required.")))
            return ScreenResult.none()

        # Check for existing keys with this email
        from tep.services.gpg import keys_for_email
        existing = keys_for_email(key_email)
        if existing:
            writeln(yellow(_("Key already exists for {email}: {keyid} {uid}").format(
                email=key_email,
                keyid=existing[0]['keyid'][-8:],
                uid=existing[0]['uid'])))
            if not confirm(_("Create another? (y/n)")):
                return ScreenResult.none()

        passphrase = read_password(_("Key passphrase (empty = no passphrase): "))
        if passphrase is None:
            return ScreenResult.none()
        if passphrase:
            passphrase2 = read_password(_("Confirm passphrase: "))
            if passphrase2 is None:
                return ScreenResult.none()
            if passphrase != passphrase2:
                writeln(red(_("Passwords do not match.")))
                confirm(_("Press Enter"))
                return ScreenResult.none()

        writeln(_("Generating GPG key..."))
        try:
            # gpg --batch --gen-key with parameters
            if passphrase:
                protection = f"Passphrase: {passphrase}\n"
            else:
                protection = "%no-protection\n"
            params = (
                "Key-Type: RSA\n"
                "Key-Length: 4096\n"
                "Subkey-Type: RSA\n"
                "Subkey-Length: 4096\n"
                f"Name-Real: {name}\n"
                f"Name-Email: {key_email}\n"
                "Expire-Date: 0\n"
                f"{protection}"
                "%commit\n"
            )
            result = subprocess.run(
                ["gpg", "--batch", "--gen-key", "--status-fd", "2"],
                input=params.encode(), capture_output=True, timeout=60,
            )
            if result.returncode != 0:
                err = result.stderr.decode("utf-8", errors="replace")
                writeln(red(_("Generation error: {error}").format(error=err[:200])))
                return ScreenResult.none()

            # Extract key ID from status output
            key_id = ""
            for line in result.stderr.decode("utf-8", errors="replace").splitlines():
                if "KEY_CREATED" in line:
                    parts = line.split()
                    key_id = parts[-1] if parts else ""

            if not key_id:
                # Fallback: find key by email
                from tep.services.gpg import list_secret_keys
                for k in list_secret_keys():
                    if key_email in k["uid"]:
                        key_id = k["keyid"]
                        break

            if key_id:
                self._acc["gpg_key"] = key_id
                self.config.save()
                writeln(green(_("Key created and set: {keyid}").format(keyid=key_id[-8:])))
            else:
                writeln(yellow(_("Key created but could not determine ID. Select it from the list.")))
        except subprocess.TimeoutExpired:
            writeln(red(_("Key generation timed out.")))
        except Exception as e:
            writeln(red(_("Error: {error}").format(error=e)))
        return ScreenResult.none()

    def _import_key(self) -> ScreenResult:
        import os
        path = read_input_cooked(_("Path to key file (.asc): "),
                                 completer=path_completer, multival=False)
        if not path:
            return ScreenResult.none()
        path = os.path.expanduser(path.strip())
        if not os.path.isfile(path):
            writeln(red(_("File not found: {path}").format(path=path)))
            return ScreenResult.none()
        try:
            with open(path, "rb") as f:
                data = f.read()
        except Exception as e:
            writeln(red(_("Read error: {error}").format(error=e)))
            return ScreenResult.none()

        # Preview what's in the file
        from tep.services.gpg import inspect_key_file, import_key
        preview = inspect_key_file(data)
        if preview:
            writeln(_("Keys in file:"))
            for k in preview:
                writeln(f"  {k['keyid'][-8:]} {k['uid']}")
        else:
            writeln(yellow(_("Could not determine file contents.")))
        if not confirm(_("Import? (y/n)")):
            return ScreenResult.none()

        ok, msg = import_key(data)
        if ok:
            writeln(green(_("Key imported.")))
            if msg:
                writeln(dim(msg[:200]))
        else:
            writeln(red(_("Import error: {error}").format(error=msg[:200])))
        return ScreenResult.none()

    def _export_public(self) -> ScreenResult:
        import os
        key_id = self._acc.get("gpg_key", "")
        if not key_id:
            return ScreenResult.none()
        default_path = os.path.expanduser(
            f"{self.config.downloads_dir}/{key_id[-8:]}_public.asc")
        path = read_input_cooked(_("Save public key: "), prefill=default_path,
                                 completer=path_completer, multival=False)
        if not path:
            return ScreenResult.none()
        path = os.path.expanduser(path.strip())
        from tep.services.gpg import export_public_key
        data = export_public_key(key_id)
        if not data:
            writeln(red(_("Failed to export key.")))
            return ScreenResult.none()
        try:
            with open(path, "wb") as f:
                f.write(data)
            writeln(green(_("Public key saved: {path}").format(path=path)))
        except Exception as e:
            writeln(red(_("Write error: {error}").format(error=e)))
        return ScreenResult.none()

    def _export_secret(self) -> ScreenResult:
        import os
        key_id = self._acc.get("gpg_key", "")
        if not key_id:
            return ScreenResult.none()
        default_path = os.path.expanduser(
            f"{self.config.downloads_dir}/{key_id[-8:]}_secret.asc")
        path = read_input_cooked(_("Save private+public key: "), prefill=default_path,
                                 completer=path_completer, multival=False)
        if not path:
            return ScreenResult.none()
        path = os.path.expanduser(path.strip())
        from tep.services.gpg import export_secret_key
        data = export_secret_key(key_id)
        if not data:
            writeln(red(_("Failed to export key.")))
            return ScreenResult.none()
        try:
            with open(path, "wb") as f:
                f.write(data)
            os.chmod(path, 0o600)
            writeln(green(_("Keys saved: {path}").format(path=path)))
        except Exception as e:
            writeln(red(_("Write error: {error}").format(error=e)))
        return ScreenResult.none()

    def _send_to_keyserver(self) -> ScreenResult:
        key_id = self._acc.get("gpg_key", "")
        if not key_id:
            return ScreenResult.none()
        server = read_input_cooked("Keyserver: ", prefill="keys.openpgp.org")
        if not server:
            return ScreenResult.none()
        writeln(_("Sending key..."))
        from tep.services.gpg import send_to_keyserver
        ok, msg = send_to_keyserver(key_id, server.strip())
        if ok:
            writeln(green(_("Key sent to server.")))
            writeln(dim(_("For keys.openpgp.org check your email to confirm.")))
        else:
            writeln(red(_("Error: {error}").format(error=msg[:200])))
        confirm(_("Press Enter to continue"))
        return ScreenResult.none()

    def _check_keyserver(self) -> ScreenResult:
        key_id = self._acc.get("gpg_key", "")
        if not key_id:
            return ScreenResult.none()
        server = read_input_cooked("Keyserver: ", prefill="keys.openpgp.org")
        if not server:
            return ScreenResult.none()
        writeln(_("Searching key on server..."))
        from tep.services.gpg import recv_from_keyserver
        found, msg = recv_from_keyserver(key_id, server.strip())
        if found:
            writeln(green(_("Key found on server.")))
        else:
            writeln(yellow(_("Key not found on server.")))
        if msg:
            writeln(dim(msg[:300]))
        confirm(_("Press Enter to continue"))
        return ScreenResult.none()

    def _manual_input(self) -> ScreenResult:
        v = read_input_cooked("GPG Key ID: ", prefill=self._acc.get("gpg_key", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["gpg_key"] = v
            self.config.save()
            writeln(_("Key set: {keyid}").format(keyid=v[-8:]))
        return ScreenResult.none()

    def get_hint(self):
        return _("q:back h:help")
