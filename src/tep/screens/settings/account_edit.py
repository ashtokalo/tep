"""Account editor screen: profile fields, protocol settings, delete."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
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
            from tep.screens.settings.security import SecuritySettingsScreen
            return ScreenResult.push(SecuritySettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "5":
            from tep.screens.settings.protocol import ImapSettingsScreen
            return ScreenResult.push(ImapSettingsScreen(
                self.config, self.connections, self.account_id,
            ))
        if key == "6":
            from tep.screens.settings.protocol import SmtpSettingsScreen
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
