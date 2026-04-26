"""Configuration management: ~/.config/tep/settings.json"""

import json
import logging
import os
import stat
from pathlib import Path

logger = logging.getLogger(__name__)


DEFAULT_ALIASES = {
    "delete": ["del"],
    "reply": [],
    "reply-all": [],
    "forward": [],
    "export": [],
    "move": ["mv"],
    "copy": ["cp"],
    "mark-read": ["mr"],
    "mark-unread": ["mur"],
    "mark-important": ["mi"],
    "mark-not-important": ["mni"],
    "compose": ["new"],
    "quit": ["exit"],
    "help": [],
    "top": [],
    "grep": [],
    "search": ["find"],
    "cd": ["go"],
    "verify": [],
    "mkdir": [],
    "cache": [],
    "linked": [],
    "search-linked": [],
    "search-linked-full": [],
    "show-linked": [],
}


def _merge_locale_aliases(aliases: dict[str, list[str]]):
    """Merge locale-specific aliases from i18n into the aliases dict."""
    try:
        from tep.i18n import _
        locale_aliases = {
            "delete": _("alias:delete"),
            "reply": _("alias:reply"),
            "reply-all": _("alias:reply-all"),
            "forward": _("alias:forward"),
            "export": _("alias:export"),
            "move": _("alias:move"),
            "copy": _("alias:copy"),
            "mark-read": _("alias:mark-read"),
            "mark-unread": _("alias:mark-unread"),
            "mark-important": _("alias:mark-important"),
            "mark-not-important": _("alias:mark-not-important"),
            "compose": _("alias:compose"),
            "quit": _("alias:quit"),
            "help": _("alias:help"),
            "top": _("alias:top"),
            "grep": _("alias:grep"),
            "search": _("alias:search"),
            "cd": _("alias:cd"),
            "verify": _("alias:verify"),
            "mkdir": _("alias:mkdir"),
            "cache": _("alias:cache"),
        }
        for cmd, translated in locale_aliases.items():
            # If translation exists (not the key itself), add as aliases
            if translated and not translated.startswith("alias:"):
                extra = [a.strip() for a in translated.split(",") if a.strip()]
                if cmd in aliases:
                    for a in extra:
                        if a not in aliases[cmd]:
                            aliases[cmd].append(a)
    except Exception:
        pass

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


def get_from_address(account: dict) -> str:
    """Build From header value from account config.
    Uses 'from_name' and 'email' fields if set, falling back to 'login'."""
    email = account.get("email") or account.get("login", "")
    from_name = account.get("from_name", "")
    if from_name:
        return f"{from_name} <{email}>"
    return email


def get_smtp_credentials(account: dict) -> tuple[str, str]:
    """Return (login, password) to use for SMTP for this account.
    Optional 'smtp_login' / 'smtp_password' (or smtp_password_cmd resolved into
    'smtp_password') override the main login/password — useful when sending
    via a relay (SendGrid, Mailgun, corporate SMTP, etc.) different from the
    receiving IMAP server."""
    login = account.get("smtp_login") or account.get("login", "")
    smtp_pw = account.get("smtp_password")
    if smtp_pw is not None and smtp_pw != "":
        return login, smtp_pw
    return login, account.get("password", "")


def guess_servers(email: str) -> tuple[str, str, str, str]:
    """Return (imap_server, imap_port, smtp_server, smtp_port) based on email domain."""
    domain = email.rsplit("@", 1)[-1].lower() if "@" in email else ""
    if domain in KNOWN_PROVIDERS:
        imap_srv, smtp_srv = KNOWN_PROVIDERS[domain]
        return imap_srv, "993", smtp_srv, "587"
    # Try auto-discovery
    try:
        from tep.services.discover import discover
        result = discover(email)
        imap_srv = result.get("imap_server") or f"imap.{domain}"
        imap_port = result.get("imap_port") or "993"
        smtp_srv = result.get("smtp_server") or f"smtp.{domain}"
        smtp_port = result.get("smtp_port") or "587"
        return imap_srv, str(imap_port), smtp_srv, str(smtp_port)
    except Exception:
        return f"imap.{domain}", "993", f"smtp.{domain}", "587"


class Config:
    def __init__(self):
        self.path: Path = get_config_dir() / "settings.json"
        self.editor: str | None = None
        self.downloads_dir: str = "~/Downloads"
        self.message_list_preview: bool = False  # extended mode: show body preview
        self.linked_check: str = "quick"  # "none", "quick", "full"
        self.prefetch: bool = False  # preload new messages + next page
        self.html_compose: str = "manual"  # "always", "reply", "manual"
        self.language: str = ""  # empty = auto-detect from $LANG
        self.cache_max_mb: int = 100  # max cache size in MB, 0 = unlimited
        self.cache_bodies: bool = True  # cache full message bodies
        self.cache_encrypted: bool = False  # encrypt cache data
        self.accounts: list[dict] = []
        self.aliases: dict[str, list[str]] = {k: list(v) for k, v in DEFAULT_ALIASES.items()}
        self.salt: str = ""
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
        self.linked_check = self._data.get("linked_check", "quick")
        self.prefetch = self._data.get("prefetch", False)
        self.html_compose = self._data.get("html_compose", "manual")
        self.language = self._data.get("language", "")
        self.cache_max_mb = self._data.get("cache_max_mb", 100)
        self.cache_bodies = self._data.get("cache_bodies", True)
        self.cache_encrypted = self._data.get("cache_encrypted", False)
        self.accounts = self._data.get("accounts", [])
        stored_aliases = self._data.get("aliases", {})
        self.aliases = {k: list(v) for k, v in DEFAULT_ALIASES.items()}
        _merge_locale_aliases(self.aliases)
        self.aliases.update(stored_aliases)
        # Salt for password encryption (machine-bound). Generated lazily.
        self.salt = self._data.get("salt", "")
        if not self.salt:
            from tep.crypto import generate_salt
            self.salt = generate_salt()
        # Resolve account passwords into in-memory acc["password"]
        self._resolve_passwords()
        return True

    def _resolve_passwords(self):
        """Populate acc['password'] from password_cmd or password_encrypted.
        Plaintext 'password' fields from old configs are ignored.

        Also resolves optional SMTP-specific credentials into acc['smtp_password']
        (from smtp_password_cmd or smtp_password_encrypted). Absence of these
        means SMTP falls back to the main login/password (see
        get_smtp_credentials())."""
        from tep.crypto import decrypt, run_password_cmd

        for acc in self.accounts:
            # OAuth2 accounts don't need password resolution
            if acc.get("auth_method") == "oauth2":
                acc["password"] = ""
                continue
            # Main IMAP/SMTP password
            cmd = acc.get("password_cmd")
            if cmd:
                pw = run_password_cmd(cmd)
                acc["password"] = pw or ""
            else:
                enc = acc.get("password_encrypted")
                if enc:
                    pw = decrypt(enc, self.salt)
                    acc["password"] = pw or ""
                else:
                    acc["password"] = ""

            # Optional SMTP override
            smtp_cmd = acc.get("smtp_password_cmd")
            if smtp_cmd:
                pw = run_password_cmd(smtp_cmd)
                acc["smtp_password"] = pw or ""
            else:
                enc = acc.get("smtp_password_encrypted")
                if enc:
                    pw = decrypt(enc, self.salt)
                    acc["smtp_password"] = pw or ""
                # else: leave acc['smtp_password'] absent → falls back to main

    def save(self):
        """Save config with 600 permissions. Passwords are encrypted with
        Fernet+PBKDF2(machine-id, salt). password_cmd accounts skip encryption."""
        from tep.crypto import encrypt, generate_salt

        if not self.salt:
            self.salt = generate_salt()

        self.path.parent.mkdir(parents=True, exist_ok=True)

        # Build serialized accounts (don't mutate self.accounts in memory)
        serialized_accounts = []
        for acc in self.accounts:
            a = {k: v for k, v in acc.items()
                 if k not in ("password", "password_encrypted",
                              "smtp_password", "smtp_password_encrypted")}
            # Main password
            if not acc.get("password_cmd"):
                pw = acc.get("password", "")
                if pw:
                    a["password_encrypted"] = encrypt(pw, self.salt)
            # Optional SMTP password override
            if not acc.get("smtp_password_cmd"):
                smtp_pw = acc.get("smtp_password", "")
                if smtp_pw:
                    a["smtp_password_encrypted"] = encrypt(smtp_pw, self.salt)
            serialized_accounts.append(a)

        self._data = {
            "salt": self.salt,
            "editor": self.editor,
            "downloads_dir": self.downloads_dir,
            "message_list_preview": self.message_list_preview,
            "linked_check": self.linked_check,
            "prefetch": self.prefetch,
            "html_compose": self.html_compose,
            "language": self.language,
            "cache_max_mb": self.cache_max_mb,
            "cache_bodies": self.cache_bodies,
            "cache_encrypted": self.cache_encrypted,
            "accounts": serialized_accounts,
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
