"""GPG key management screen: select, create, import, export."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.imap_client import ImapClient
from tep.input import confirm, read_input_cooked, read_password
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
        return ["настройки", "аккаунты",
                self._acc.get("name", "?"), "безопасность", "GPG-ключ"]

    def render(self):
        current_key = self._acc.get("gpg_key", "")
        key_display = _format_gpg_key(current_key)
        writeln(f"Текущий ключ: {key_display}")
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
            writeln(red("GPG не установлен в системе."))
            render_hint("q-назад")
            return

        keys = list_secret_keys()
        self._keys = keys
        current_key = self._acc.get("gpg_key", "")
        rows = [
            yellow("Создать новый ключ"),
            "Импорт ключа из файла",
            "Ввести Key ID вручную",
        ]
        if current_key:
            rows.append("Экспорт публичного ключа")
            rows.append("Экспорт приватного и публичного ключа")
            rows.append("Отправить на keyserver")
            rows.append("Проверить на keyserver")
            rows.append("Очистить")
        self._keys_base = len(rows)
        for k in keys:
            rows.append(f"Выбрать: {k['keyid'][-8:]} {k['uid']}")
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
                writeln("Ключ очищен.")
                return ScreenResult.none()
        ki = idx - self._keys_base
        if 0 <= ki < len(self._keys):
            k = self._keys[ki]
            self._acc["gpg_key"] = k["keyid"]
            self.config.save()
            writeln(f"Ключ установлен: {k['keyid'][-8:]} {k['uid']}")
            return ScreenResult.none()
        return ScreenResult.none()

    def _generate_key(self) -> ScreenResult:
        import os
        import subprocess
        login = self._acc.get("login", "")
        from_name = self._acc.get("from_name", "")
        email = self._acc.get("email", "") or login

        name = read_input_cooked("Имя для ключа: ",
                                 prefill=from_name)
        if name is None:
            return ScreenResult.none()
        name = name.strip()
        if not name:
            writeln(red("Имя обязательно."))
            return ScreenResult.none()

        key_email = read_input_cooked("Email для ключа: ", prefill=email)
        if key_email is None:
            return ScreenResult.none()
        key_email = key_email.strip()
        if not key_email:
            writeln(red("Email обязателен."))
            return ScreenResult.none()

        # Check for existing keys with this email
        from tep.services.gpg import keys_for_email
        existing = keys_for_email(key_email)
        if existing:
            writeln(yellow(f"Для {key_email} уже есть ключ: "
                           f"{existing[0]['keyid'][-8:]} {existing[0]['uid']}"))
            if not confirm("Создать ещё один? (y/n)"):
                return ScreenResult.none()

        passphrase = read_password("Пароль для ключа (пусто = без пароля): ")
        if passphrase is None:
            return ScreenResult.none()
        if passphrase:
            passphrase2 = read_password("Подтверждение пароля: ")
            if passphrase2 is None:
                return ScreenResult.none()
            if passphrase != passphrase2:
                writeln(red("Пароли не совпадают."))
                confirm("Нажмите Enter")
                return ScreenResult.none()

        writeln("Генерация GPG-ключа...")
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
                writeln(red(f"Ошибка генерации: {err[:200]}"))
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
                writeln(green(f"Ключ создан и установлен: {key_id[-8:]}"))
            else:
                writeln(yellow("Ключ создан, но не удалось определить ID. Выберите его из списка."))
        except subprocess.TimeoutExpired:
            writeln(red("Таймаут генерации ключа."))
        except Exception as e:
            writeln(red(f"Ошибка: {e}"))
        return ScreenResult.none()

    def _import_key(self) -> ScreenResult:
        import os
        path = read_input_cooked("Путь к файлу ключа (.asc): ")
        if not path:
            return ScreenResult.none()
        path = os.path.expanduser(path.strip())
        if not os.path.isfile(path):
            writeln(red(f"Файл не найден: {path}"))
            return ScreenResult.none()
        try:
            with open(path, "rb") as f:
                data = f.read()
        except Exception as e:
            writeln(red(f"Ошибка чтения: {e}"))
            return ScreenResult.none()

        # Preview what's in the file
        from tep.services.gpg import inspect_key_file, import_key
        preview = inspect_key_file(data)
        if preview:
            writeln("Ключи в файле:")
            for k in preview:
                writeln(f"  {k['keyid'][-8:]} {k['uid']}")
        else:
            writeln(yellow("Не удалось определить содержимое файла."))
        if not confirm("Импортировать? (y/n)"):
            return ScreenResult.none()

        ok, msg = import_key(data)
        if ok:
            writeln(green("Ключ импортирован."))
            if msg:
                writeln(dim(msg[:200]))
        else:
            writeln(red(f"Ошибка импорта: {msg[:200]}"))
        return ScreenResult.none()

    def _export_public(self) -> ScreenResult:
        import os
        key_id = self._acc.get("gpg_key", "")
        if not key_id:
            return ScreenResult.none()
        default_path = os.path.expanduser(
            f"{self.config.downloads_dir}/{key_id[-8:]}_public.asc")
        path = read_input_cooked("Сохранить публичный ключ: ", prefill=default_path)
        if not path:
            return ScreenResult.none()
        path = os.path.expanduser(path.strip())
        from tep.services.gpg import export_public_key
        data = export_public_key(key_id)
        if not data:
            writeln(red("Не удалось экспортировать ключ."))
            return ScreenResult.none()
        try:
            with open(path, "wb") as f:
                f.write(data)
            writeln(green(f"Публичный ключ сохранён: {path}"))
        except Exception as e:
            writeln(red(f"Ошибка записи: {e}"))
        return ScreenResult.none()

    def _export_secret(self) -> ScreenResult:
        import os
        key_id = self._acc.get("gpg_key", "")
        if not key_id:
            return ScreenResult.none()
        default_path = os.path.expanduser(
            f"{self.config.downloads_dir}/{key_id[-8:]}_secret.asc")
        path = read_input_cooked("Сохранить приватный+публичный ключ: ",
                                 prefill=default_path)
        if not path:
            return ScreenResult.none()
        path = os.path.expanduser(path.strip())
        from tep.services.gpg import export_secret_key
        data = export_secret_key(key_id)
        if not data:
            writeln(red("Не удалось экспортировать ключ."))
            return ScreenResult.none()
        try:
            with open(path, "wb") as f:
                f.write(data)
            os.chmod(path, 0o600)
            writeln(green(f"Ключи сохранены: {path}"))
        except Exception as e:
            writeln(red(f"Ошибка записи: {e}"))
        return ScreenResult.none()

    def _send_to_keyserver(self) -> ScreenResult:
        key_id = self._acc.get("gpg_key", "")
        if not key_id:
            return ScreenResult.none()
        server = read_input_cooked("Keyserver: ", prefill="keys.openpgp.org")
        if not server:
            return ScreenResult.none()
        writeln("Отправка ключа...")
        from tep.services.gpg import send_to_keyserver
        ok, msg = send_to_keyserver(key_id, server.strip())
        if ok:
            writeln(green("Ключ отправлен на сервер."))
            writeln(dim("Для keys.openpgp.org проверьте почту — "
                        "нужно подтвердить email."))
        else:
            writeln(red(f"Ошибка: {msg[:200]}"))
        confirm("Нажмите Enter для продолжения")
        return ScreenResult.none()

    def _check_keyserver(self) -> ScreenResult:
        key_id = self._acc.get("gpg_key", "")
        if not key_id:
            return ScreenResult.none()
        server = read_input_cooked("Keyserver: ", prefill="keys.openpgp.org")
        if not server:
            return ScreenResult.none()
        writeln("Поиск ключа на сервере...")
        from tep.services.gpg import recv_from_keyserver
        found, msg = recv_from_keyserver(key_id, server.strip())
        if found:
            writeln(green("Ключ найден на сервере."))
        else:
            writeln(yellow("Ключ не найден на сервере."))
        if msg:
            writeln(dim(msg[:300]))
        confirm("Нажмите Enter для продолжения")
        return ScreenResult.none()

    def _manual_input(self) -> ScreenResult:
        v = read_input_cooked("GPG Key ID: ",
                              prefill=self._acc.get("gpg_key", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["gpg_key"] = v
            self.config.save()
            writeln(f"Ключ установлен: {v[-8:]}")
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад"
