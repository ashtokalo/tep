"""Configuration management: ~/.config/tep/settings.json"""

import json
import os
import stat
from pathlib import Path


DEFAULT_ALIASES = {
    "delete": ["del", "удалить"],
    "reply": ["ответить"],
    "reply-all": ["всем"],
    "forward": ["переслать"],
    "export": ["сохранить"],
    "move": ["mv", "переместить"],
    "copy": ["cp", "копировать", "скопировать"],
    "compose": ["написать", "new"],
    "quit": ["exit", "выход"],
    "help": ["помощь"],
    "top": ["меню"],
    "grep": ["поиск", "search", "find"],
    "cd": ["перейти", "go"],
}

# Domain -> (imap_server, smtp_server)
KNOWN_PROVIDERS = {
    "gmail.com": ("imap.gmail.com", "smtp.gmail.com"),
    "yandex.ru": ("imap.yandex.ru", "smtp.yandex.ru"),
    "yandex.com": ("imap.yandex.com", "smtp.yandex.com"),
    "ya.ru": ("imap.yandex.ru", "smtp.yandex.ru"),
    "mail.ru": ("imap.mail.ru", "smtp.mail.ru"),
    "inbox.ru": ("imap.mail.ru", "smtp.mail.ru"),
    "bk.ru": ("imap.mail.ru", "smtp.mail.ru"),
    "list.ru": ("imap.mail.ru", "smtp.mail.ru"),
    "outlook.com": ("outlook.office365.com", "smtp.office365.com"),
    "hotmail.com": ("outlook.office365.com", "smtp.office365.com"),
}


def get_config_dir() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "tep"
    return Path.home() / ".config" / "tep"


def get_cache_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg) / "tep"
    return Path.home() / ".cache" / "tep"


def guess_servers(email: str) -> tuple[str, str, str, str]:
    """Return (imap_server, imap_port, smtp_server, smtp_port) based on email domain."""
    domain = email.rsplit("@", 1)[-1].lower() if "@" in email else ""
    if domain in KNOWN_PROVIDERS:
        imap_srv, smtp_srv = KNOWN_PROVIDERS[domain]
        return imap_srv, "993", smtp_srv, "587"
    return f"imap.{domain}", "993", f"smtp.{domain}", "587"


class Config:
    def __init__(self):
        self.path: Path = get_config_dir() / "settings.json"
        self.editor: str | None = None
        self.downloads_dir: str = "~/Downloads"
        self.message_list_preview: bool = False  # extended mode: show body preview
        self.accounts: list[dict] = []
        self.aliases: dict[str, list[str]] = dict(DEFAULT_ALIASES)
        self._data: dict = {}

    def load(self) -> bool:
        """Load config. Returns True if file existed."""
        if not self.path.exists():
            return False
        with open(self.path, "r", encoding="utf-8") as f:
            self._data = json.load(f)
        self.editor = self._data.get("editor")
        self.downloads_dir = self._data.get("downloads_dir", "~/Downloads")
        self.message_list_preview = self._data.get("message_list_preview", False)
        self.accounts = self._data.get("accounts", [])
        stored_aliases = self._data.get("aliases", {})
        self.aliases = dict(DEFAULT_ALIASES)
        self.aliases.update(stored_aliases)
        return True

    def save(self):
        """Save config with 600 permissions."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data = {
            "editor": self.editor,
            "downloads_dir": self.downloads_dir,
            "message_list_preview": self.message_list_preview,
            "accounts": self.accounts,
            "aliases": self.aliases,
        }
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=False, indent=2)
        os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)

    def next_account_id(self) -> int:
        if not self.accounts:
            return 1
        return max(a.get("id", 0) for a in self.accounts) + 1

    def add_account(self, account: dict):
        if "id" not in account:
            account["id"] = self.next_account_id()
        self.accounts.append(account)
        self.save()

    def remove_account(self, account_id: int):
        self.accounts = [a for a in self.accounts if a.get("id") != account_id]
        self.save()

    def get_account(self, account_id: int) -> dict | None:
        for a in self.accounts:
            if a.get("id") == account_id:
                return a
        return None

    def get_editor(self) -> str:
        if self.editor:
            return self.editor
        return os.environ.get("EDITOR", os.environ.get("VISUAL", "nano"))
