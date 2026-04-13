"""IMAP client wrapper: connection, folders, messages."""

import email
import email.header
import imaplib
import logging
import re
import ssl
from email.message import Message

logger = logging.getLogger(__name__)


def _decode_header(value: str | None) -> str:
    """Decode RFC 2047 encoded header to UTF-8 string."""
    if not value:
        return ""
    try:
        parts = email.header.decode_header(value)
    except Exception:
        return value
    result = []
    for data, charset in parts:
        if isinstance(data, bytes):
            # Try declared charset, then common fallbacks
            for enc in (charset, "utf-8", "cp1251", "koi8-r", "latin-1"):
                if enc is None:
                    continue
                try:
                    result.append(data.decode(enc))
                    break
                except (UnicodeDecodeError, LookupError):
                    continue
            else:
                result.append(data.decode("utf-8", errors="replace"))
        else:
            result.append(data)
    return " ".join(result)


def _parse_folder_name(line: bytes) -> str | None:
    """Parse folder name from IMAP LIST response line."""
    # Format: (\\Flags) "delimiter" "name" or (\\Flags) "delimiter" name
    match = re.match(rb'\(.*?\)\s+"?(.)"?\s+("?)(.+?)\2$', line)
    if match:
        name = match.group(3)
        try:
            # Try IMAP modified UTF-7 decode
            return name.decode("utf-7").replace("&", "+").rstrip()
        except Exception:
            try:
                return name.decode("utf-8")
            except Exception:
                return name.decode("latin-1")
    return None


class MessageInfo:
    """Lightweight message header info for list display."""
    __slots__ = ("uid", "sender", "subject", "date", "unread", "flagged", "size", "error")

    def __init__(self, uid: str, sender: str, subject: str, date: str,
                 unread: bool = False, flagged: bool = False,
                 size: int = 0, error: bool = False):
        self.uid = uid
        self.sender = sender
        self.subject = subject
        self.date = date
        self.unread = unread
        self.flagged = flagged
        self.size = size
        self.error = error


class FolderInfo:
    """Folder info."""
    __slots__ = ("name", "raw_name", "unseen", "total")

    def __init__(self, name: str, raw_name: str, unseen: int = 0, total: int = 0):
        self.name = name
        self.raw_name = raw_name
        self.unseen = unseen
        self.total = total


class ImapClient:
    def __init__(self):
        self._conn: imaplib.IMAP4_SSL | None = None
        self._server: str = ""
        self._port: int = 993
        self._login: str = ""
        self._password: str = ""

    @property
    def connected(self) -> bool:
        return self._conn is not None

    def _check_connection(self):
        """Check if connection is alive, attempt reconnect if not."""
        if not self._conn:
            if self._server and self._login:
                self.reconnect()
            return
        try:
            self._conn.noop()
        except Exception:
            logger.warning("IMAP connection lost, reconnecting to %s", self._server)
            self._conn = None
            self.reconnect()

    def reconnect(self) -> str | None:
        """Reconnect using stored credentials. Returns error or None."""
        if not self._server or not self._login:
            return "Нет данных для переподключения"
        return self.connect(self._server, self._port, self._login, self._password)

    def connect(self, server: str, port: int, login: str, password: str) -> str | None:
        """Connect and login. Returns error message or None on success."""
        try:
            ctx = ssl.create_default_context()
            self._conn = imaplib.IMAP4_SSL(server, port, ssl_context=ctx)
            self._conn.login(login, password)
            self._server = server
            self._port = port
            self._login = login
            self._password = password
            return None
        except imaplib.IMAP4.error as e:
            self._conn = None
            return f"Ошибка IMAP: {e}"
        except Exception as e:
            self._conn = None
            return f"Ошибка подключения: {e}"

    def disconnect(self):
        if self._conn:
            try:
                self._conn.logout()
            except Exception:
                pass
            self._conn = None

    def get_folders(self) -> list[FolderInfo]:
        """Get list of folders with unseen counts."""
        self._check_connection()
        if not self._conn:
            return []
        try:
            status, data = self._conn.list()
            if status != "OK" or not data:
                return []
        except Exception as e:
            logger.error("Failed to list folders: %s", e)
            return []

        folders = []
        for item in data:
            if not item:
                continue
            if isinstance(item, tuple):
                line = item[0] if isinstance(item[0], bytes) else b""
            else:
                line = item if isinstance(item, bytes) else item.encode()

            name = _parse_folder_name(line)
            if not name:
                continue

            # Get unseen count
            unseen = 0
            try:
                raw_name = name
                # Quote folder name for IMAP
                quoted = f'"{name}"' if " " in name else name
                st, cnt = self._conn.status(quoted, "(UNSEEN MESSAGES)")
                if st == "OK" and cnt and cnt[0]:
                    resp = cnt[0].decode("utf-8", errors="replace")
                    m = re.search(r"UNSEEN\s+(\d+)", resp)
                    if m:
                        unseen = int(m.group(1))
                    total = 0
                    m = re.search(r"MESSAGES\s+(\d+)", resp)
                    if m:
                        total = int(m.group(1))
            except Exception:
                raw_name = name
                total = 0

            # Translate common IMAP folder names to Russian
            display_name = _translate_folder_name(name)
            folders.append(FolderInfo(display_name, name, unseen, total))

        return _sort_folders(folders)

    def select_folder(self, folder_name: str) -> int:
        """Select a folder. Returns message count."""
        self._check_connection()
        if not self._conn:
            return 0
        try:
            quoted = f'"{folder_name}"' if " " in folder_name else folder_name
            status, data = self._conn.select(quoted)
            if status == "OK" and data and data[0]:
                return int(data[0])
            return 0
        except Exception as e:
            logger.error("Failed to select folder %s: %s", folder_name, e)
            return 0

    def get_message_uids(self, folder_name: str) -> list[bytes]:
        """Get all message UIDs in folder, newest first (by date)."""
        count = self.select_folder(folder_name)
        if count == 0:
            return []
        try:
            # Try SORT extension (server-side sort by date, reverse)
            try:
                status, data = self._conn.uid("sort", "(REVERSE DATE)", "UTF-8", "ALL")
                if status == "OK" and data and data[0]:
                    return data[0].split()
            except Exception:
                pass  # SORT not supported, fall back to SEARCH

            # Fallback: UID order (usually chronological, but not guaranteed)
            status, data = self._conn.uid("search", None, "ALL")
            if status != "OK" or not data or not data[0]:
                return []
            uids = data[0].split()
            uids.reverse()
            return uids
        except Exception as e:
            logger.error("Failed to get UIDs: %s", e)
            return []

    def search_messages(self, folder_name: str, query: str) -> list[bytes]:
        """Search messages. Returns UIDs newest first.

        For non-ASCII queries: fetch all UIDs and filter client-side
        (IMAP SEARCH CHARSET support is inconsistent across servers).
        For ASCII queries: use IMAP SEARCH TEXT.
        """
        self.select_folder(folder_name)
        is_ascii = all(ord(c) < 128 for c in query)

        if is_ascii:
            try:
                status, data = self._conn.uid("search", None, "TEXT", query)
                if status == "OK" and data and data[0]:
                    uids = data[0].split()
                    uids.reverse()
                    return uids
            except Exception as e:
                logger.error("IMAP SEARCH failed: %s", e)

        # Non-ASCII or IMAP search failed: return all UIDs,
        # client-side regex filtering happens in SearchResultsScreen
        return self.get_message_uids(folder_name)

    def fetch_headers(self, folder_name: str, uids: list[bytes]) -> list[MessageInfo]:
        """Fetch message headers for given UIDs. Preserves UID order."""
        if not uids:
            return []
        self.select_folder(folder_name)
        try:
            uid_str = b",".join(uids)
            status, data = self._conn.uid(
                "fetch", uid_str,
                "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE)] RFC822.SIZE)"
            )
            if status != "OK" or not data:
                return []

            messages = []
            i = 0
            while i < len(data):
                item = data[i]
                if isinstance(item, tuple) and len(item) == 2:
                    try:
                        meta_line = item[0].decode("utf-8", errors="replace") if isinstance(item[0], bytes) else str(item[0])
                        headers_raw = item[1]

                        uid_match = re.search(r"UID\s+(\d+)", meta_line)
                        uid = uid_match.group(1) if uid_match else ""

                        flags_match = re.search(r"FLAGS\s*\(([^)]*)\)", meta_line)
                        flags = flags_match.group(1) if flags_match else ""
                        unread = "\\Seen" not in flags
                        flagged = "\\Flagged" in flags

                        size_match = re.search(r"RFC822\.SIZE\s+(\d+)", meta_line)
                        size = int(size_match.group(1)) if size_match else 0

                        try:
                            msg = email.message_from_bytes(headers_raw)
                        except Exception:
                            msg = email.message_from_string("")

                        sender = _decode_header(msg.get("From", ""))
                        subject = _decode_header(msg.get("Subject", "(без темы)"))
                        date = msg.get("Date", "")

                        messages.append(MessageInfo(uid, sender, subject, date, unread, flagged, size))
                    except Exception as e:
                        logger.warning("Failed to parse message header: %s", e)
                        # Show broken message so user knows it exists
                        uid = ""
                        uid_match = re.search(r"UID\s+(\d+)", str(item[0]))
                        if uid_match:
                            uid = uid_match.group(1)
                        messages.append(MessageInfo(
                            uid, "(ошибка разбора)", str(e), "", True, 0,
                            error=True,
                        ))
                i += 1

            # Preserve requested order
            uid_order = {uid.decode(): idx for idx, uid in enumerate(uids)}
            messages.sort(key=lambda m: uid_order.get(m.uid, 999999))

            return messages
        except Exception as e:
            logger.error("Failed to get messages: %s", e)
            return []

    def get_message_count(self, folder_name: str) -> int:
        """Get total message count in folder without selecting."""
        if not self._conn:
            return 0
        try:
            quoted = f'"{folder_name}"' if " " in folder_name else folder_name
            st, data = self._conn.status(quoted, "(MESSAGES)")
            if st == "OK" and data and data[0]:
                resp = data[0].decode("utf-8", errors="replace")
                m = re.search(r"MESSAGES\s+(\d+)", resp)
                if m:
                    return int(m.group(1))
        except Exception:
            pass
        return 0

    def get_unseen_count(self, folder_name: str) -> int:
        """Get unseen message count."""
        self._check_connection()
        if not self._conn:
            return 0
        try:
            quoted = f'"{folder_name}"' if " " in folder_name else folder_name
            st, data = self._conn.status(quoted, "(UNSEEN)")
            if st == "OK" and data and data[0]:
                resp = data[0].decode("utf-8", errors="replace")
                m = re.search(r"UNSEEN\s+(\d+)", resp)
                if m:
                    return int(m.group(1))
        except Exception:
            pass
        return 0

    def fetch_message(self, folder_name: str, uid: str) -> Message | None:
        """Fetch complete message by UID."""
        self.select_folder(folder_name)
        try:
            status, data = self._conn.uid("fetch", uid, "(RFC822)")
            if status != "OK" or not data or not data[0]:
                return None
            if isinstance(data[0], tuple):
                raw = data[0][1]
                return email.message_from_bytes(raw)
            return None
        except Exception as e:
            logger.error("Failed to fetch message %s: %s", uid, e)
            return None

    def mark_seen(self, uid: str):
        """Mark message as seen."""
        if not self._conn:
            return
        try:
            self._conn.uid("store", uid, "+FLAGS", "(\\Seen)")
        except Exception as e:
            logger.error("Failed to mark seen %s: %s", uid, e)

    def delete_message(self, folder_name: str, uid: str) -> str | None:
        """Delete message (move to Trash or flag). Returns error or None."""
        self.select_folder(folder_name)
        try:
            # Try to find Trash folder
            trash_names = ["Trash", "[Gmail]/Trash", "Deleted", "Корзина",
                          "[Gmail]/Корзина", "Deleted Items", "Удалённые"]
            trash = None
            folders = self.get_folders()
            for f in folders:
                if f.raw_name in trash_names or f.name.lower() in ("корзина", "trash", "удалённые"):
                    trash = f.raw_name
                    break

            self.select_folder(folder_name)
            if trash and folder_name != trash:
                # Copy to trash, then delete
                quoted = f'"{trash}"' if " " in trash else trash
                self._conn.uid("copy", uid, quoted)

            self._conn.uid("store", uid, "+FLAGS", "(\\Deleted)")
            self._conn.expunge()
            return None
        except Exception as e:
            logger.error("Failed to delete message %s: %s", uid, e)
            return f"Ошибка удаления: {e}"

    def move_message(self, folder_name: str, uid: str, target: str) -> str | None:
        """Move message to another folder. Returns error or None."""
        self.select_folder(folder_name)
        try:
            quoted = f'"{target}"' if " " in target else target
            self._conn.uid("copy", uid, quoted)
            self._conn.uid("store", uid, "+FLAGS", "(\\Deleted)")
            self._conn.expunge()
            return None
        except Exception as e:
            logger.error("Failed to move message %s: %s", uid, e)
            return f"Ошибка перемещения: {e}"


# Folder name translation

_FOLDER_NAMES = {
    "inbox": "Входящие",
    "sent": "Отправленные",
    "drafts": "Черновики",
    "trash": "Корзина",
    "junk": "Спам",
    "spam": "Спам",
    "archive": "Архив",
    "deleted": "Удалённые",
    "deleted items": "Удалённые",
    "[gmail]/sent mail": "Отправленные",
    "[gmail]/drafts": "Черновики",
    "[gmail]/trash": "Корзина",
    "[gmail]/spam": "Спам",
    "[gmail]/all mail": "Вся почта",
    "[gmail]/starred": "Помеченные",
    "[gmail]/important": "Важные",
}

# Priority order for folder sorting
_FOLDER_ORDER = {
    "Входящие": 0,
    "Отправленные": 1,
    "Черновики": 2,
    "Архив": 3,
    "Спам": 4,
    "Корзина": 5,
    "Удалённые": 5,
}


def _translate_folder_name(name: str) -> str:
    lower = name.lower()
    if lower in _FOLDER_NAMES:
        return _FOLDER_NAMES[lower]
    return name


def _sort_folders(folders: list[FolderInfo]) -> list[FolderInfo]:
    def key(f: FolderInfo) -> tuple[int, str]:
        return (_FOLDER_ORDER.get(f.name, 99), f.name)
    return sorted(folders, key=key)
