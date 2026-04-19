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
            "Контакты",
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
            return ScreenResult.push(ContactsScreen(self.cache))
        if key == "2":
            return self._edit_downloads()
        if key == "3":
            return self._edit_editor()
        if key == "4":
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


class ContactsScreen(Screen):
    """Browse and delete contacts from the address cache."""

    def __init__(self, cache):
        self.cache = cache
        self.page = 0
        self.total_pages = 0
        self._contacts: list[tuple[str, str]] = []

    def get_breadcrumb(self):
        return ["настройки", "контакты"]

    def _load(self):
        if self.cache:
            self._contacts = self.cache.all_contacts()
        else:
            self._contacts = []

    def render(self):
        self._load()
        from tep.display import PAGE_SIZE, paginate
        page_items, self.total_pages = paginate(self._contacts, self.page)
        if not self._contacts:
            writeln(dim("(нет контактов)"))
            render_hint(self.get_hint())
            return
        rows = []
        for email, name in page_items:
            if name:
                rows.append(f"{name} <{email}>")
            else:
                rows.append(email)
        render_list_items(rows)
        if self.total_pages > 1:
            writeln(dim(f"  стр. {self.page + 1}/{self.total_pages}"))
        render_hint(self.get_hint())

    def handle_key(self, key):
        return ScreenResult.none()

    def handle_command(self, command: str) -> ScreenResult:
        parts = command.strip().split()
        cmd = parts[0].lower() if parts else ""
        if cmd in ("delete", "del", "удалить"):
            return self._delete(parts[1:])
        return ScreenResult.none()

    def get_command_prefill(self, cmd: str) -> str:
        if cmd == "delete":
            return "delete "
        return cmd + " "

    def _delete(self, args: list[str]) -> ScreenResult:
        if not self.cache or not args:
            return ScreenResult.none()
        from tep.display import PAGE_SIZE
        indices = []
        for a in args:
            try:
                indices.append(int(a))
            except ValueError:
                pass
        if not indices:
            return ScreenResult.none()
        offset = self.page * PAGE_SIZE
        to_delete = []
        for idx in indices:
            abs_idx = offset + idx
            if 0 <= abs_idx < len(self._contacts):
                to_delete.append(self._contacts[abs_idx])
        if not to_delete:
            return ScreenResult.none()
        for email, name in to_delete:
            try:
                self.cache._conn.execute(
                    "DELETE FROM contacts WHERE email = ? AND name = ?",
                    (email, name))
            except Exception:
                pass
        try:
            self.cache._conn.commit()
        except Exception:
            pass
        writeln(f"Удалено: {len(to_delete)}")
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад  j/k-листать  d-удалить  h-помощь"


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
        return ["настройки", "аккаунты", self._acc.get("name", "?")]

    def render(self):
        a = self._acc
        from_name = a.get("from_name", "") or dim("(не задано)")
        email = a.get("email", "") or dim("(используется логин)")
        sig_status = green("есть") if a.get("signature") else dim("нет")
        rows = [
            f"Название: {a.get('name', '?')}",
            f"Имя отправителя: {from_name}",
            f"Email: {email}",
            f"Подпись: {sig_status}",
            "Безопасность",
            "Настройки IMAP",
            "Настройки SMTP",
            red("Удалить аккаунт"),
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
            return ScreenResult.push(SecuritySettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "5":
            return ScreenResult.push(ImapSettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "6":
            return ScreenResult.push(SmtpSettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "7":
            return self._delete_account()
        return ScreenResult.none()

    def _edit_name(self) -> ScreenResult:
        v = read_input_cooked("Название аккаунта: ",
                              prefill=self._acc.get("name", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["name"] = v
            self.config.save()
            writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_from_name(self) -> ScreenResult:
        v = read_input_cooked("Имя отправителя: ",
                              prefill=self._acc.get("from_name", ""))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if v:
            self._acc["from_name"] = v
        else:
            self._acc.pop("from_name", None)
        self.config.save()
        writeln("Сохранено.")
        return ScreenResult.none()

    def _edit_email(self) -> ScreenResult:
        writeln(dim("Email для заголовка From. Пусто = использовать логин."))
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
        writeln("Сохранено.")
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
        writeln("Сохранено.")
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
        return "q-назад  h-помощь"


class SecuritySettingsScreen(Screen):
    """GPG signing/encryption settings for an account."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self._acc = config.get_account(account_id) or {}

    def get_breadcrumb(self):
        return ["настройки", "аккаунты",
                self._acc.get("name", "?"), "безопасность"]

    def render(self):
        a = self._acc
        key_display = _format_gpg_key(a.get("gpg_key", ""))
        sign_all = green("да") if a.get("gpg_sign_all") else "нет"
        verify_all = green("да") if a.get("gpg_verify_all") else "нет"
        attach_key = green("да") if a.get("gpg_attach_key") else "нет"
        rows = [
            f"GPG-ключ для подписи: {key_display}",
            f"Подписывать все исходящие: {sign_all}",
            f"Проверять все входящие: {verify_all}",
            f"Всегда отправлять свой открытый ключ: {attach_key}",
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return ScreenResult.push(GpgKeyScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "1":
            self._acc["gpg_sign_all"] = not self._acc.get("gpg_sign_all", False)
            self.config.save()
            status = "включено" if self._acc["gpg_sign_all"] else "выключено"
            writeln(f"Подпись исходящих: {status}")
            return ScreenResult.none()
        if key == "2":
            self._acc["gpg_verify_all"] = not self._acc.get("gpg_verify_all", False)
            self.config.save()
            status = "включено" if self._acc["gpg_verify_all"] else "выключено"
            writeln(f"Проверка входящих: {status}")
            return ScreenResult.none()
        if key == "3":
            self._acc["gpg_attach_key"] = not self._acc.get("gpg_attach_key", False)
            self.config.save()
            status = "включено" if self._acc["gpg_attach_key"] else "выключено"
            writeln(f"Вложение открытого ключа: {status}")
            return ScreenResult.none()
        return ScreenResult.none()

    def get_hint(self):
        return "q-назад  h-помощь"


def _format_gpg_key(key: str) -> str:
    """Format GPG key ID for display, resolving uid if possible."""
    if not key:
        return dim("(не задан)")
    from tep.services.gpg import list_secret_keys
    for k in list_secret_keys():
        if k["keyid"] == key or k["keyid"].endswith(key):
            return f"{key[-8:]} ({k['uid']})"
    return key[-8:]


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
