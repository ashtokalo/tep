"""IMAP client wrapper: connection, folders, messages."""

import email
import email.header
import imaplib
import logging
import re
import ssl
from collections.abc import Iterable
from email.message import Message

from tep.i18n import _

logger = logging.getLogger(__name__)


def _uid_set(uids: Iterable[bytes | str]) -> bytes:
    """Encode consecutive numeric UIDs as IMAP ranges without changing caller order."""
    numbers = sorted({int(uid) for uid in uids})
    parts = []
    i = 0
    while i < len(numbers):
        start = numbers[i]
        while i + 1 < len(numbers) and numbers[i + 1] == numbers[i] + 1:
            i += 1
        end = numbers[i]
        parts.append(str(start) if start == end else f"{start}:{end}")
        i += 1
    return ",".join(parts).encode("ascii")


def _decode_header(value: str | None) -> str:
    """Decode RFC 2047 encoded header to UTF-8 string."""
    from tep.services.encoding import decode_header
    return decode_header(value)


def _decode_imap_utf7(data: bytes) -> str:
    """Decode IMAP modified UTF-7 (RFC 3501 §5.1.3).
    '&' is the shift character (not '+'), '&-' is literal '&'."""
    s = data.decode("ascii", errors="replace")
    result = []
    i = 0
    while i < len(s):
        if s[i] == "&":
            j = s.index("-", i + 1) if "-" in s[i + 1:] else len(s)
            if j == i + 1:
                # &- = literal &
                result.append("&")
            else:
                # Convert modified UTF-7 to standard UTF-7:
                # & → +, comma → / (different base64 alphabet)
                encoded = "+" + s[i + 1:j].replace(",", "/")
                try:
                    result.append(encoded.encode("ascii").decode("utf-7"))
                except Exception:
                    result.append(s[i:j + 1])
            i = j + 1
        else:
            result.append(s[i])
            i += 1
    return "".join(result)


def _parse_folder_line(line: bytes) -> tuple[str | None, str]:
    """Parse folder name and delimiter from IMAP LIST response line.
    Returns (name, delimiter). delimiter defaults to '.' if not parsed."""
    # Format: (\\Flags) "delimiter" "name" or (\\Flags) "delimiter" name
    match = re.match(rb'\(.*?\)\s+"?(.)"?\s+("?)(.+?)\2$', line)
    if match:
        delimiter = match.group(1).decode("ascii", errors="replace")
        name = match.group(3).strip()
        try:
            return _decode_imap_utf7(name), delimiter
        except Exception:
            try:
                return name.decode("utf-8"), delimiter
            except Exception:
                return name.decode("latin-1"), delimiter
    return None, "."


def _parse_folder_name(line: bytes) -> str | None:
    """Parse folder name from IMAP LIST response line."""
    name, _ = _parse_folder_line(line)
    return name


class MessageInfo:
    """Lightweight message header info for list display."""
    __slots__ = ("uid", "sender", "subject", "date", "unread", "flagged",
                 "has_attachments", "size", "error", "preview")

    def __init__(self, uid: str, sender: str, subject: str, date: str,
                 unread: bool = False, flagged: bool = False,
                 has_attachments: bool = False,
                 size: int = 0, error: bool = False, preview: str = ""):
        self.uid = uid
        self.sender = sender
        self.subject = subject
        self.date = date
        self.unread = unread
        self.flagged = flagged
        self.has_attachments = has_attachments
        self.size = size
        self.error = error
        self.preview = preview


class FolderInfo:
    """Folder info."""
    __slots__ = ("name", "raw_name", "unseen", "total")

    def __init__(self, name: str, raw_name: str, unseen: int = 0, total: int = 0):
        self.name = name
        self.raw_name = raw_name
        self.unseen = unseen
        self.total = total


def _clean_preview(text: str) -> str:
    """Remove visual noise from preview text: quotes, images, links, markdown."""
    lines = text.splitlines()
    clean_lines = []
    skip_mode = False

    for line in lines:
        stripped = line.strip()
        # Quoted line ("> text" or ">> text")
        if stripped.startswith(">"):
            skip_mode = True
            continue
        # Quote attribution line: "15.10.2022 19:01, Name пишет:" or similar
        # Detected by: contains digits + ends with ":" and precedes quotes
        if skip_mode and not stripped:
            continue  # blank line after/between quotes
        if not skip_mode and re.match(r'.*\d.*:$', stripped):
            # Peek: this might be a quote attribution — skip it
            skip_mode = True
            continue
        # Non-quoted line — keep it
        skip_mode = False
        if stripped:
            clean_lines.append(stripped)

    text = " ".join(clean_lines)

    # Strip HTML tags
    text = re.sub(r'<[^>]+>', ' ', text)
    # Decode HTML entities
    from html import unescape
    text = unescape(text)
    # Remove anything in square/curly brackets (and preceding ! for images)
    text = re.sub(r'!\[[^\]]*\]', '', text)
    text = re.sub(r'\[[^\]]*\]', '', text)
    text = re.sub(r'\{[^}]*\}', '', text)
    # Remove markdown link tails: ](url) and bare URLs
    text = re.sub(r'\]\([^)]*\)', '', text)
    text = re.sub(r'\([^)]*https?://[^)]*\)', '', text)
    text = re.sub(r'https?://\S+', '', text)
    # Remove zero-width and invisible chars (used by marketing emails for padding)
    text = re.sub(
        r'[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5'
        r'\u180e\u2000-\u200f\u202a-\u202f\u205f-\u2064'
        r'\u2066-\u206f\u2800\u3000\u3164\ufeff\uffa0'
        r'\U000e0001-\U000e007f]+', ' ', text)
    # Remove repeated punctuation/decorators
    text = re.sub(r'[_*~]{2,}', '', text)
    text = re.sub(r'-{3,}', '', text)
    text = re.sub(r'={3,}', '', text)
    # Collapse multiple spaces
    text = re.sub(r'  +', ' ', text)
    return text.strip()


def _has_attachments(bodystructure: str) -> bool:
    """Check if BODYSTRUCTURE indicates attachments (non-inline, non-text parts)."""
    bs = bodystructure.upper()
    # Attachment indicators: "ATTACHMENT" disposition or non-text types in multipart
    if '"ATTACHMENT"' in bs:
        return True
    # Check for APPLICATION, IMAGE, AUDIO, VIDEO parts (not inline text/html)
    for part_type in ('"APPLICATION"', '"IMAGE"', '"AUDIO"', '"VIDEO"'):
        if part_type in bs:
            return True
    return False


def _is_high_priority(msg) -> bool:
    """Check if email headers indicate high priority/importance."""
    xpr = (msg.get("X-Priority", "") or "").strip().lower()
    if xpr.startswith("1") or xpr.startswith("2"):
        return True
    importance = (msg.get("Importance", "") or "").strip().lower()
    if importance == "high":
        return True
    priority = (msg.get("Priority", "") or "").strip().lower()
    if priority == "urgent":
        return True
    return False


def _find_text_part(bodystructure: str) -> tuple[str, str, str, str]:
    """Parse BODYSTRUCTURE response to find the text/plain (or text/html) part.
    Returns (part_number, charset, transfer_encoding, content_type).
    Returns ("", "", "", "") if not found.

    BODYSTRUCTURE examples:
      Single:    ("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 1234 56)
      Multi:     (("TEXT" "PLAIN" ...) ("TEXT" "HTML" ...) "ALTERNATIVE")
      Nested:    ((("TEXT" "PLAIN" ...) ("TEXT" "HTML" ...) "ALTERNATIVE") ("APPLICATION" ...) "MIXED")
    """
    bs = bodystructure.upper()

    # Extract the BODYSTRUCTURE value after the keyword
    idx = bs.find("BODYSTRUCTURE")
    if idx < 0:
        return ("", "", "", "")
    bs = bodystructure[idx + 13:].strip()

    # Simple heuristic: find "TEXT" "PLAIN" or "TEXT" "HTML" and count nesting
    # to determine part number
    parts = _parse_bs_parts(bs)
    if not parts:
        return ("", "", "", "")

    # Prefer text/plain over text/html
    for part_num, ct, charset, enc in parts:
        if ct == "text/plain":
            return (part_num, charset, enc, ct)
    for part_num, ct, charset, enc in parts:
        if ct == "text/html":
            return (part_num, charset, enc, ct)
    return ("", "", "", "")


def _parse_bs_parts(bs: str) -> list[tuple[str, str, str, str]]:
    """Extract text parts from BODYSTRUCTURE string.
    Returns list of (part_number, content_type, charset, transfer_encoding)."""
    results = []
    # Find all occurrences of "TEXT" "PLAIN" or "TEXT" "HTML" with their attributes
    # Pattern: "TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT"
    pattern = re.compile(
        r'"TEXT"\s+"(PLAIN|HTML)"\s+'
        r'\(([^)]*)\)\s+'  # params (CHARSET etc)
        r'[^"]*?"([^"]*)"',  # ... transfer encoding
        re.IGNORECASE | re.DOTALL
    )

    for m in pattern.finditer(bs):
        subtype = m.group(1).lower()
        params = m.group(2)
        transfer_enc = m.group(3).lower()

        charset = "utf-8"
        cm = re.search(r'"CHARSET"\s+"([^"]+)"', params, re.IGNORECASE)
        if cm:
            charset = cm.group(1).lower()

        content_type = f"text/{subtype}"

        # Determine part number by counting the nesting
        pos = m.start()
        part_num = _calc_part_number(bs, pos)

        results.append((part_num, content_type, charset, transfer_enc))

    return results


def _calc_part_number(bs: str, pos: int) -> str:
    """Calculate IMAP part number for a text part at given position in BODYSTRUCTURE.

    IMAP part numbering: the outermost multipart is not numbered.
    Its children are 1, 2, 3... If child 1 is also multipart,
    its children are 1.1, 1.2... etc.
    """
    depth = 0
    counters = [0]

    for i in range(pos):
        ch = bs[i]
        if ch == '(':
            depth += 1
            if depth >= len(counters):
                counters.append(0)
            counters[depth] += 1
        elif ch == ')':
            # Reset deeper counters when leaving a level
            for d in range(depth + 1, len(counters)):
                counters[d] = 0
            if depth > 0:
                depth -= 1

    # Skip depth 1 (outermost BODYSTRUCTURE wrapper)
    # Part numbers start from depth 2
    parts = []
    for d in range(2, len(counters)):
        if counters[d] > 0:
            parts.append(str(counters[d]))

    return ".".join(parts) if parts else "1"


class ImapClient:
    def __init__(self):
        import threading
        self._conn: imaplib.IMAP4_SSL | None = None
        self._lock = threading.RLock()
        self._server: str = ""
        self._port: int = 993
        self._login: str = ""
        self._password: str = ""
        self._auth_method: str = "password"  # "password" or "oauth2"
        self._oauth2_token_cmd: str = ""
        self._delimiter: str = ""  # folder hierarchy delimiter (. / |)
        self._capabilities: set[str] = set()

    @property
    def connected(self) -> bool:
        return self._conn is not None

    _last_activity: float = 0  # timestamp of last successful IMAP command

    def _check_connection(self):
        """Check if connection is alive, attempt reconnect if not.
        Skips noop if recent activity (within 30 seconds)."""
        import time as _time
        if not self._conn:
            if self._server and self._login:
                self.reconnect()
            return
        # Skip noop if we had recent successful activity
        if _time.time() - self._last_activity < 30:
            return
        try:
            self._conn.socket().settimeout(5)  # short timeout for noop
            self._conn.noop()
            self._last_activity = _time.time()
        except Exception:
            logger.warning("IMAP connection lost, reconnecting to %s", self._server)
            self._conn = None
            self.reconnect()
        finally:
            if self._conn:
                try:
                    self._conn.socket().settimeout(15)  # restore normal timeout
                except Exception:
                    pass

    def reconnect(self) -> str | None:
        """Reconnect using stored credentials. Returns error or None."""
        if not self._server or not self._login:
            return _("No credentials for reconnection")
        return self.connect(self._server, self._port, self._login,
                            self._password, auth_method=self._auth_method,
                            oauth2_token_cmd=self._oauth2_token_cmd)

    def connect(self, server: str, port: int, login: str, password: str,
                timeout: int = 15, auth_method: str = "password",
                oauth2_token_cmd: str = "") -> str | None:
        """Connect and login. Returns error message or None on success."""
        try:
            import socket
            prev_timeout = socket.getdefaulttimeout()
            socket.setdefaulttimeout(timeout)
            try:
                ctx = ssl.create_default_context()
                self._conn = imaplib.IMAP4_SSL(server, port, ssl_context=ctx)
            finally:
                socket.setdefaulttimeout(prev_timeout)
            self._conn.socket().settimeout(timeout)
            # Disable Nagle's algorithm for lower latency
            self._conn.socket().setsockopt(
                socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            # Increase read buffer for faster large responses
            try:
                self._conn.socket().setsockopt(
                    socket.SOL_SOCKET, socket.SO_RCVBUF, 256 * 1024)
            except Exception:
                pass
            if auth_method == "oauth2" and oauth2_token_cmd:
                self._xoauth2_login(login, oauth2_token_cmd)
            else:
                self._conn.login(login, password)
            self._server = server
            self._port = port
            self._login = login
            self._password = password
            self._auth_method = auth_method
            self._oauth2_token_cmd = oauth2_token_cmd
            # Cache capabilities (available after login)
            try:
                status, data = self._conn.capability()
                if status == "OK" and data and data[0]:
                    self._capabilities = {
                        c.upper() for c in data[0].decode().split()}
            except Exception:
                pass
            return None
        except imaplib.IMAP4.error as e:
            self._conn = None
            return _("IMAP error: {e}").format(e=e)
        except Exception as e:
            self._conn = None
            return _("Connection error: {e}").format(e=e)

    def _xoauth2_login(self, login: str, token_cmd: str):
        """Authenticate via XOAUTH2 SASL mechanism (RFC 7628)."""
        from tep.crypto import run_password_cmd_ex
        token, detail = run_password_cmd_ex(token_cmd)
        if not token:
            msg = detail or "token command returned empty"
            raise imaplib.IMAP4.error(msg)
        auth_string = f"user={login}\x01auth=Bearer {token}\x01\x01"
        self._conn.authenticate("XOAUTH2",
                                lambda challenge: auth_string.encode())

    def disconnect(self):
        if self._conn:
            try:
                self._conn.socket().shutdown(2)
            except Exception:
                pass
            try:
                self._conn.socket().close()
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

            name, delim = _parse_folder_line(line)
            if not name:
                continue
            if not self._delimiter:
                self._delimiter = delim

            unseen, total = self.get_folder_status(name)
            display_name = _translate_folder_name(name)
            folders.append(FolderInfo(display_name, name, unseen, total))

        return _sort_folders(folders)

    def get_folder_status(self, raw_name: str) -> tuple[int, int]:
        """Return (unseen, total) for a folder. Tries STATUS first;
        if STATUS returns no useful data (some servers refuse it on the
        currently-selected mailbox or on INBOX), falls back to
        EXAMINE + SEARCH UNSEEN."""
        if not self._conn:
            return 0, 0
        quoted = f'"{raw_name}"' if " " in raw_name else raw_name
        # Primary: STATUS
        try:
            st, cnt = self._conn.status(quoted, "(UNSEEN MESSAGES)")
            if st == "OK" and cnt and cnt[0]:
                resp = cnt[0].decode("utf-8", errors="replace")
                m_u = re.search(r"UNSEEN\s+(\d+)", resp)
                m_t = re.search(r"MESSAGES\s+(\d+)", resp)
                if m_u or m_t:
                    return (int(m_u.group(1)) if m_u else 0,
                            int(m_t.group(1)) if m_t else 0)
        except Exception as e:
            logger.debug("STATUS %s failed: %s", raw_name, e)
        # Fallback: EXAMINE (read-only) + UID SEARCH UNSEEN
        try:
            st, data = self._conn.examine(quoted)
            total = int(data[0]) if st == "OK" and data and data[0] else 0
            st2, data2 = self._conn.uid("search", None, "UNSEEN")
            unseen = (len(data2[0].split())
                      if st2 == "OK" and data2 and data2[0] else 0)
            return unseen, total
        except Exception as e:
            logger.debug("EXAMINE/SEARCH UNSEEN %s failed: %s", raw_name, e)
        return 0, 0

    def refresh_folder_counts(self, folders: list[FolderInfo]):
        """Update unseen/total fields on existing FolderInfo objects in-place
        via per-folder STATUS calls. Cheap: no LIST, no SELECT-state changes."""
        if not folders:
            return
        for f in folders:
            unseen, total = self.get_folder_status(f.raw_name)
            f.unseen = unseen
            f.total = total

    @property
    def delimiter(self) -> str:
        """Folder hierarchy delimiter (e.g., '.', '/', '|').
        Detected from LIST response during get_folders()."""
        return self._delimiter or "."

    def create_folder(self, name: str) -> str | None:
        """Create a folder. Returns error or None."""
        self._check_connection()
        if not self._conn:
            return _("No connection")
        try:
            status, resp = self._conn.create(name)
            if status != "OK":
                return _("Folder creation error: {e}").format(e=status)
            self._conn.subscribe(name)
            return None
        except Exception as e:
            return _("Folder creation error: {e}").format(e=e)

    def delete_folder(self, name: str) -> str | None:
        """Delete an empty folder. Returns error or None."""
        self._check_connection()
        if not self._conn:
            return _("No connection")
        try:
            # Check if folder is empty
            unseen, total = self.get_folder_status(name)
            if total > 0:
                return _("Folder not empty ({count} messages)").format(count=total)
            self._conn.unsubscribe(name)
            status, resp = self._conn.delete(name)
            if status != "OK":
                return _("Folder deletion error: {e}").format(e=status)
            return None
        except Exception as e:
            return _("Folder deletion error: {e}").format(e=e)

    def rename_folder(self, old_name: str, new_name: str) -> str | None:
        """Rename a folder. Returns error or None."""
        self._check_connection()
        if not self._conn:
            return _("No connection")
        try:
            status, resp = self._conn.rename(old_name, new_name)
            if status != "OK":
                return _("Rename error: {e}").format(e=status)
            # Update subscription
            try:
                self._conn.unsubscribe(old_name)
                self._conn.subscribe(new_name)
            except Exception:
                pass
            return None
        except Exception as e:
            return _("Rename error: {e}").format(e=e)

    def select_folder(self, folder_name: str) -> int:
        """Select a folder. Returns message count. Auto-reconnects on failure."""
        import time as _time
        self._check_connection()
        if not self._conn:
            return 0
        for attempt in range(2):
            try:
                quoted = f'"{folder_name}"' if " " in folder_name else folder_name
                status, data = self._conn.select(quoted)
                if status == "OK" and data and data[0]:
                    self._last_activity = _time.time()
                    return int(data[0])
                return 0
            except Exception as e:
                if attempt == 0:
                    logger.warning("select_folder %s failed (%s), reconnecting",
                                   folder_name, e)
                    self._conn = None
                    self.reconnect()
                    if not self._conn:
                        return 0
                else:
                    logger.error("Failed to select folder %s: %s", folder_name, e)
                    return 0
        return 0

    def get_message_uids(self, folder_name: str) -> list[bytes]:
        """Get all message UIDs in folder, newest first (by date)."""
        with self._lock:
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

    @property
    def has_thread_references(self) -> bool:
        return "THREAD=REFERENCES" in self._capabilities

    def find_sent_folder(self) -> str | None:
        """Find the Sent folder raw name. Returns None if not found."""
        sent_names = {"Sent", "INBOX.Sent", "[Gmail]/Sent Mail",
                      "Sent Items", "Sent Messages"}
        sent_display = {_("Sent").lower(), "sent",
                        "sent items", "sent messages"}
        for f in self.get_folders():
            if f.raw_name in sent_names or f.name.lower() in sent_display:
                return f.raw_name
        return None

    def search_thread(self, folder_name: str,
                      message_ids: list[str]) -> list[bytes]:
        """Find related messages by Message-ID, In-Reply-To, References.
        Uses IMAP THREAD REFERENCES if available, falls back to OR HEADER search."""
        if not message_ids or not self._conn:
            return []
        self.select_folder(folder_name)
        if self.has_thread_references:
            uids = self._search_thread_native(message_ids)
            if uids is not None:
                return uids
        return self._search_thread_header(message_ids)

    def _search_thread_native(self, message_ids: list[str]) -> list[bytes] | None:
        """Use IMAP THREAD REFERENCES to find thread members.
        Returns UIDs or None on failure (caller should fallback)."""
        try:
            clean_ids = []
            for mid in message_ids:
                mid = mid.strip().strip("<>")
                if mid:
                    clean_ids.append(mid)
            if not clean_ids:
                return None

            criteria = self._build_thread_search_criteria(clean_ids)

            # UID THREAD REFERENCES UTF-8 <criteria>
            status, data = self._conn.uid(
                "THREAD", "REFERENCES", "UTF-8", *criteria)
            if status != "OK" or not data or not data[0]:
                return None  # fallback to HEADER search

            raw = data[0].decode() if isinstance(data[0], bytes) else str(data[0])
            uids = self._parse_thread_response(raw)
            # Only trust THREAD result if it found something;
            # empty = server may not have parsed criteria properly
            return uids if uids else None
        except Exception as e:
            logger.debug("THREAD REFERENCES failed, falling back: %s", e)
            return None

    def _build_thread_search_criteria(self, message_ids: list[str]) -> list[str]:
        """Build IMAP search criteria to match messages by Message-ID headers.
        Returns list of tokens for uid() call, or empty list."""
        clean_ids = []
        seen = set()
        for mid in message_ids:
            mid = mid.strip().strip("<>")
            if mid and mid not in seen:
                clean_ids.append(mid)
                seen.add(mid)
        if not clean_ids:
            return []

        parts = []
        for mid in clean_ids:
            parts.append(f'HEADER Message-ID "{mid}"')
            parts.append(f'HEADER References "{mid}"')
            parts.append(f'HEADER In-Reply-To "{mid}"')

        if len(parts) == 1:
            return parts[0].split(None, 2)

        # Build nested OR: OR a (OR b (OR c d))
        result = parts[-1]
        for p in reversed(parts[:-1]):
            result = f"OR {p} {result}"
        return result.split()

    @staticmethod
    def _parse_thread_response(raw: str) -> list[bytes]:
        """Parse THREAD response s-expression into flat UID list.
        E.g. '(2 3 (6 7) 8) (4 5) 9' → [b'2', b'3', b'6', b'7', b'8', b'4', b'5', b'9']"""
        import re
        uids = re.findall(r'\d+', raw)
        return sorted({u.encode() for u in uids}, reverse=True)

    def _search_thread_header(self, message_ids: list[str]) -> list[bytes]:
        """Fallback: search by HEADER fields with OR query."""
        criteria = self._build_thread_search_criteria(message_ids)
        if not criteria:
            return []

        # Try single OR query first
        try:
            criteria_str = " ".join(criteria)
            status, data = self._conn.uid("search", None, criteria_str)
            if status == "OK" and data and data[0]:
                return sorted(data[0].split(), reverse=True)
        except Exception:
            # Fallback: some servers can't handle deep OR nesting;
            # try individual queries
            clean_ids = []
            seen = set()
            for mid in message_ids:
                mid = mid.strip().strip("<>")
                if mid and mid not in seen:
                    clean_ids.append(mid)
                    seen.add(mid)
            all_uids = set()
            for mid in clean_ids:
                for header in ("Message-ID", "References", "In-Reply-To"):
                    try:
                        status, data = self._conn.uid(
                            "search", None, f'HEADER {header} "{mid}"')
                        if status == "OK" and data and data[0]:
                            all_uids.update(data[0].split())
                    except Exception:
                        pass
            return sorted(all_uids, reverse=True)
        return []

    def search_text(self, folder_name: str, query: str,
                    constraint_uids: list[bytes] | None = None) -> list[bytes]:
        """Pure server-side IMAP TEXT search. Returns matching UIDs (newest first).
        Uses CHARSET UTF-8 for non-ASCII queries (RFC 3501 §6.4.4).
        If constraint_uids given, narrows search to that UID set
        (RFC 3501: 'UID SEARCH UID <set> TEXT ...')."""
        self.select_folder(folder_name)
        if constraint_uids is not None and not constraint_uids:
            return []
        is_ascii = all(ord(c) < 128 for c in query)
        uid_set = None
        if constraint_uids:
            uid_set = _uid_set(constraint_uids).decode("ascii")
        try:
            args: list = []
            if not is_ascii:
                args.extend(["CHARSET", "UTF-8"])
            if uid_set:
                args.extend(["UID", uid_set])
            if is_ascii:
                # Split multi-word query into AND criteria:
                # "check spp" → TEXT "check" TEXT "spp"
                words = query.split()
                for word in words:
                    args.extend(["TEXT", f'"{word}"'])
                status, data = self._conn.uid("search", None, *args)
            else:
                args.append("TEXT")
                self._conn.literal = query.encode("utf-8")
                status, data = self._conn.uid("search", *args)
            if status == "OK" and data and data[0]:
                uids = data[0].split()
                uids.reverse()
                return uids
        except Exception as e:
            logger.error("IMAP search_text failed for %r: %s", query, e)
            raise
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
                words = query.split()
                text_args = []
                for word in words:
                    text_args.extend(["TEXT", f'"{word}"'])
                status, data = self._conn.uid("search", None, *text_args)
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
        with self._lock:
            return self._fetch_headers_locked(folder_name, uids)

    def _fetch_headers_locked(self, folder_name, uids):
        import time as _t
        t0 = _t.time()
        self.select_folder(folder_name)
        t1 = _t.time()
        try:
            uid_str = _uid_set(uids)
            fetch_parts = ("(UID FLAGS BODY.PEEK[HEADER.FIELDS "
                           "(FROM SUBJECT DATE X-PRIORITY IMPORTANCE PRIORITY)] "
                           "RFC822.SIZE)")
            status, data = self._conn.uid("fetch", uid_str, fetch_parts)
            t2 = _t.time()
            if t2 - t0 > 2:
                from tep.bg_fetch import _queue_log
                _queue_log(f"[timing] fetch_headers n={len(uids)} select={t1-t0:.1f}s fetch={t2-t1:.1f}s")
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
                        subject = _decode_header(msg.get("Subject", _("(no subject)")))
                        date = msg.get("Date", "")

                        # High-priority headers also count as flagged
                        if not flagged and _is_high_priority(msg):
                            flagged = True

                        messages.append(MessageInfo(uid, sender, subject, date, unread, flagged, size=size))
                    except Exception as e:
                        logger.warning("Failed to parse message header: %s", e)
                        # Show broken message so user knows it exists
                        uid = ""
                        uid_match = re.search(r"UID\s+(\d+)", str(item[0]))
                        if uid_match:
                            uid = uid_match.group(1)
                        messages.append(MessageInfo(
                            uid, _("(parse error)"), str(e), "", True, 0,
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

    def fetch_extra_info(self, folder_name: str, uids: list[bytes],
                         with_preview: bool = False) -> dict[str, dict]:
        """Fetch extra info for UIDs. Returns {uid: {"preview": str, "has_attachments": bool, "high_priority": bool}}.
        Uses single batch FETCH for BODYSTRUCTURE + priority headers."""
        if not uids:
            return {}
        with self._lock:
            return self._fetch_extra_info_locked(folder_name, uids, with_preview)

    def _fetch_extra_info_locked(self, folder_name, uids, with_preview):
        self.select_folder(folder_name)
        result = {}
        bs_by_uid = {}  # uid_str → bodystructure raw string

        # Batch fetch BODYSTRUCTURE + priority headers in one command
        uid_set = _uid_set(uids)
        fetch_arg = ("(UID BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS "
                     "(X-PRIORITY IMPORTANCE PRIORITY)])")
        try:
            status, data = self._conn.uid("fetch", uid_set, fetch_arg)
        except Exception as e:
            logger.debug("Batch extra info fetch failed: %s", e)
            data = None
            status = "NO"

        # Parse batch response — multiple UIDs in one response
        uid_re = re.compile(rb'UID (\d+)')
        if status == "OK" and data:
            current_uid = None
            bs_raw = ""
            headers_raw = b""

            def _flush():
                if current_uid is None:
                    return
                info = {"preview": "", "has_attachments": False,
                        "high_priority": False}
                info["has_attachments"] = _has_attachments(bs_raw)
                if headers_raw.strip():
                    try:
                        hmsg = email.message_from_bytes(headers_raw)
                        if _is_high_priority(hmsg):
                            info["high_priority"] = True
                    except Exception:
                        pass
                result[current_uid] = info
                bs_by_uid[current_uid] = bs_raw

            for item in data:
                if isinstance(item, tuple):
                    meta = item[0]
                    meta_str = meta.decode("utf-8", errors="replace") if isinstance(meta, bytes) else str(meta)
                    m = uid_re.search(meta if isinstance(meta, bytes) else meta.encode())
                    if m:
                        _flush()
                        current_uid = m.group(1).decode()
                        bs_raw = meta_str
                        headers_raw = b""
                    else:
                        bs_raw += meta_str
                    if len(item) >= 2 and isinstance(item[1], bytes):
                        headers_raw += item[1]
                elif isinstance(item, bytes):
                    bs_raw += item.decode("utf-8", errors="replace")
            _flush()

        # Ensure all requested UIDs have entries
        for u in uids:
            uid_str = u.decode() if isinstance(u, bytes) else u
            if uid_str not in result:
                result[uid_str] = {"preview": "", "has_attachments": False,
                                   "high_priority": False}

        # Batch preview: group UIDs by text part number, one FETCH per group
        if with_preview:
            # Map part_num → [(uid_bytes, uid_str, charset, transfer_enc, ct)]
            by_part: dict[str, list] = {}
            for uid in uids:
                uid_str = uid.decode() if isinstance(uid, bytes) else uid
                bs = bs_by_uid.get(uid_str, "")
                if not bs:
                    continue
                try:
                    part_num, charset, transfer_enc, ct = _find_text_part(bs)
                    if part_num:
                        by_part.setdefault(part_num, []).append(
                            (uid, uid_str, charset, transfer_enc, ct))
                except Exception:
                    pass

            for part_num, entries in by_part.items():
                uid_set = _uid_set(e[0] for e in entries)
                try:
                    st, d = self._conn.uid(
                        "fetch", uid_set,
                        f"(UID BODY.PEEK[{part_num}])")
                    if st != "OK" or not d:
                        continue
                    # Parse batch: extract uid → raw_body
                    bodies = self._parse_batch_bodies(d)
                    for _uid, uid_str, charset, transfer_enc, ct in entries:
                        raw = bodies.get(uid_str, b"")
                        if raw:
                            preview = self._decode_preview(
                                raw, charset, transfer_enc, ct)
                            if preview:
                                result[uid_str]["preview"] = preview
                except Exception as e:
                    logger.debug("Batch preview fetch failed: %s", e)

        return result

    @staticmethod
    def _parse_batch_bodies(data) -> dict[str, bytes]:
        """Parse batch FETCH response into {uid_str: raw_body}."""
        uid_re = re.compile(rb'UID (\d+)')
        bodies: dict[str, bytes] = {}
        for item in data:
            if isinstance(item, tuple) and len(item) >= 2:
                meta = item[0] if isinstance(item[0], bytes) else item[0].encode()
                m = uid_re.search(meta)
                if m and isinstance(item[1], bytes):
                    bodies[m.group(1).decode()] = item[1]
        return bodies

    @staticmethod
    def _decode_preview(raw_body: bytes, charset: str,
                        transfer_enc: str, content_type: str) -> str:
        """Decode raw MIME part into preview text."""
        import base64
        import quopri
        try:
            if transfer_enc == "base64":
                raw_body = base64.b64decode(raw_body, validate=False)
            elif transfer_enc == "quoted-printable":
                raw_body = quopri.decodestring(raw_body)
        except Exception:
            pass
        from tep.services.encoding import decode_bytes
        text = decode_bytes(raw_body, charset)
        if not text:
            return ""
        if content_type == "text/html":
            from tep.mime_handler import convert_html_to_text
            text = convert_html_to_text(text)
        text = _clean_preview(text)
        return " ".join(text.split())[:200]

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
        """Fetch complete message by UID. Thread-safe."""
        import time as _t
        with self._lock:
            t0 = _t.time()
            self.select_folder(folder_name)
            t1 = _t.time()
            try:
                status, data = self._conn.uid("fetch", uid, "(RFC822)")
                t2 = _t.time()
                if t2 - t0 > 2:
                    from tep.bg_fetch import _queue_log
                    sz = len(data[0][1]) if data and isinstance(data[0], tuple) else 0
                    _queue_log(f"[timing] fetch_message uid={uid} select={t1-t0:.1f}s fetch={t2-t1:.1f}s size={sz}")
                if status != "OK" or not data or not data[0]:
                    return None
                if isinstance(data[0], tuple):
                    raw = data[0][1]
                    from tep.mime_handler import parse_raw_eml
                    return parse_raw_eml(raw)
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

    def mark_unseen(self, uid: str):
        """Mark message as unseen (unread)."""
        if not self._conn:
            return
        try:
            self._conn.uid("store", uid, "-FLAGS", "(\\Seen)")
        except Exception as e:
            logger.error("Failed to mark unseen %s: %s", uid, e)

    def set_seen_batch(self, folder_name: str, uids: list[str],
                       seen: bool) -> tuple[int, int]:
        """Mark multiple messages as read (seen=True) or unread (seen=False).
        Returns (changed_count, error_count)."""
        self.select_folder(folder_name)
        op = "+FLAGS" if seen else "-FLAGS"
        changed = 0
        errors = 0
        for uid in uids:
            try:
                self._conn.uid("store", uid, op, "(\\Seen)")
                changed += 1
            except Exception as e:
                logger.error("Failed to set \\Seen on uid %s: %s", uid, e)
                errors += 1
        return changed, errors

    def mark_flagged(self, uid: str):
        """Set IMAP \\Flagged flag on a message."""
        if not self._conn:
            return
        try:
            self._conn.uid("store", uid, "+FLAGS", "(\\Flagged)")
        except Exception as e:
            logger.error("Failed to set \\Flagged on %s: %s", uid, e)

    def mark_unflagged(self, uid: str):
        """Remove IMAP \\Flagged flag from a message."""
        if not self._conn:
            return
        try:
            self._conn.uid("store", uid, "-FLAGS", "(\\Flagged)")
        except Exception as e:
            logger.error("Failed to clear \\Flagged on %s: %s", uid, e)

    def set_flagged_batch(self, folder_name: str, uids: list[str],
                          flagged: bool) -> tuple[int, int]:
        """Mark multiple messages as important (\\Flagged) or not.
        Returns (changed_count, error_count)."""
        self.select_folder(folder_name)
        op = "+FLAGS" if flagged else "-FLAGS"
        changed = 0
        errors = 0
        for uid in uids:
            try:
                self._conn.uid("store", uid, op, "(\\Flagged)")
                changed += 1
            except Exception as e:
                logger.error("Failed to set \\Flagged on uid %s: %s", uid, e)
                errors += 1
        return changed, errors

    def delete_message(self, folder_name: str, uid: str) -> str | None:
        """Delete message (move to Trash or flag). Returns error or None."""
        self.select_folder(folder_name)
        try:
            # Try to find Trash folder
            trash_names = ["Trash", "[Gmail]/Trash", "Deleted",
                          "Deleted Items"]
            trash_display = {_("Trash").lower(), "trash",
                             _("Deleted").lower(), "deleted"}
            trash = None
            folders = self.get_folders()
            for f in folders:
                if f.raw_name in trash_names or f.name.lower() in trash_display:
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
            return _("Delete error: {e}").format(e=e)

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
            return _("Move error: {e}").format(e=e)

    def delete_batch(self, folder_name: str, uids: list[str]) -> tuple[int, int]:
        """Delete multiple messages. Returns (deleted_count, error_count)."""
        self.select_folder(folder_name)
        deleted = 0
        errors = 0
        for uid in uids:
            try:
                self._conn.uid("store", uid, "+FLAGS", "(\\Deleted)")
                deleted += 1
            except Exception as e:
                logger.error("Failed to delete uid %s: %s", uid, e)
                errors += 1
        try:
            self._conn.expunge()
        except Exception:
            pass
        return deleted, errors

    def move_batch(self, folder_name: str, uids: list[str], target: str) -> tuple[int, int]:
        """Move multiple messages. Returns (moved_count, error_count)."""
        self.select_folder(folder_name)
        moved = 0
        errors = 0
        quoted = f'"{target}"' if " " in target else target
        for uid in uids:
            try:
                self._conn.uid("copy", uid, quoted)
                self._conn.uid("store", uid, "+FLAGS", "(\\Deleted)")
                moved += 1
            except Exception as e:
                logger.error("Failed to move uid %s: %s", uid, e)
                errors += 1
        try:
            self._conn.expunge()
        except Exception:
            pass
        return moved, errors

    def copy_message(self, folder_name: str, uid: str, target: str) -> str | None:
        """Copy a single message to another folder. Returns error or None."""
        self.select_folder(folder_name)
        try:
            quoted = f'"{target}"' if " " in target else target
            self._conn.uid("copy", uid, quoted)
            return None
        except Exception as e:
            logger.error("Failed to copy message %s: %s", uid, e)
            return _("Copy error: {e}").format(e=e)

    def copy_batch(self, folder_name: str, uids: list[str], target: str) -> tuple[int, int]:
        """Copy multiple messages. Returns (copied_count, error_count)."""
        self.select_folder(folder_name)
        copied = 0
        errors = 0
        quoted = f'"{target}"' if " " in target else target
        for uid in uids:
            try:
                self._conn.uid("copy", uid, quoted)
                copied += 1
            except Exception as e:
                logger.error("Failed to copy uid %s: %s", uid, e)
                errors += 1
        return copied, errors

    def search_unseen(self, folder_name: str) -> list[bytes]:
        """Search for UNSEEN messages in folder. Returns UIDs."""
        self.select_folder(folder_name)
        try:
            status, data = self._conn.uid("search", None, "UNSEEN")
            if status == "OK" and data and data[0]:
                return data[0].split()
        except Exception as e:
            logger.error("Failed to search unseen: %s", e)
        return []

    def append_to_sent(self, message_bytes: bytes,
                       flagged: bool = False) -> str | None:
        """Save sent message to Sent folder via IMAP APPEND. Returns error or None."""
        self._check_connection()
        if not self._conn:
            return _("No connection")
        try:
            sent_folder = self.find_sent_folder()
            if not sent_folder:
                return _("Sent folder not found")

            import time as _time
            quoted = f'"{sent_folder}"' if " " in sent_folder else sent_folder
            flags = "\\Seen \\Flagged" if flagged else "\\Seen"
            self._conn.append(quoted, flags,
                            imaplib.Time2Internaldate(_time.time()),
                            message_bytes)
            return None
        except Exception as e:
            logger.error("Failed to append to sent: %s", e)
            return _("Error saving to Sent: {e}").format(e=e)


    def append_to_drafts(self, message_bytes: bytes,
                         flagged: bool = False) -> str | None:
        """Save draft to Drafts folder via IMAP APPEND. Returns error or None."""
        self._check_connection()
        if not self._conn:
            return _("No connection")
        try:
            drafts_names = ["Drafts", "INBOX.Drafts", "[Gmail]/Drafts",
                            "Draft"]
            drafts_display = {_("Drafts").lower(), "drafts", "draft"}
            drafts_folder = None
            folders = self.get_folders()
            for f in folders:
                if f.raw_name in drafts_names or f.name.lower() in drafts_display:
                    drafts_folder = f.raw_name
                    break

            if not drafts_folder:
                return _("Drafts folder not found")

            import time as _time
            quoted = f'"{drafts_folder}"' if " " in drafts_folder else drafts_folder
            flags = "\\Draft \\Flagged" if flagged else "\\Draft"
            self._conn.append(quoted, flags,
                            imaplib.Time2Internaldate(_time.time()),
                            message_bytes)
            return None
        except Exception as e:
            logger.error("Failed to append to drafts: %s", e)
            return _("Error saving to Drafts: {e}").format(e=e)


# Folder name translation

_FOLDER_NAMES = {
    "inbox": "Inbox",
    "sent": "Sent",
    "drafts": "Drafts",
    "trash": "Trash",
    "junk": "Spam",
    "spam": "Spam",
    "archive": "Archive",
    "deleted": "Deleted",
    "deleted items": "Deleted",
    "[gmail]/sent mail": "Sent",
    "[gmail]/drafts": "Drafts",
    "[gmail]/trash": "Trash",
    "[gmail]/spam": "Spam",
    "[gmail]/all mail": "All Mail",
    "[gmail]/starred": "Starred",
    "[gmail]/important": "Important",
}

# Priority order for folder sorting (uses English canonical names)
_FOLDER_ORDER_EN = {
    "Inbox": 0,
    "Sent": 1,
    "Drafts": 2,
    "Archive": 3,
    "Spam": 4,
    "Trash": 5,
    "Deleted": 5,
}


def _translate_folder_name(name: str) -> str:
    lower = name.lower()
    if lower in _FOLDER_NAMES:
        en_name = _FOLDER_NAMES[lower]
        return _(en_name)
    return name


def _sort_folders(folders: list[FolderInfo]) -> list[FolderInfo]:
    # Build a translated order map by translating the English canonical names
    folder_order = {}
    for en_name, priority in _FOLDER_ORDER_EN.items():
        folder_order[_(en_name)] = priority
    def key(f: FolderInfo) -> tuple[int, str]:
        return (folder_order.get(f.name, 99), f.name)
    return sorted(folders, key=key)
