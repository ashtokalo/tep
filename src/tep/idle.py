"""IMAP IDLE watcher — background thread that listens for new messages."""

import imaplib
import logging
import select
import ssl
import threading
import time

logger = logging.getLogger(__name__)


class IdleWatcher:
    """Watches INBOX via IMAP IDLE on a separate connection.

    Calls `on_new_mail(account_id)` callback when new messages arrive.
    Uses a dedicated IMAP connection (not the main one used for commands).
    """

    def __init__(self):
        self._watchers: dict[int, _AccountWatcher] = {}
        self._callback = None

    def start(self, accounts: list[dict], on_new_mail):
        """Start watching all accounts. on_new_mail(account_id) is called on new mail."""
        self._callback = on_new_mail
        for acc in accounts:
            self.start_one(acc, on_new_mail)

    def start_one(self, acc: dict, on_new_mail=None):
        """Start watching a single account."""
        if on_new_mail:
            self._callback = on_new_mail
        aid = acc.get("id", 0)
        if aid in self._watchers:
            return
        cb = self._callback
        if not cb:
            return
        w = _AccountWatcher(aid, acc, cb)
        self._watchers[aid] = w
        w.start()

    def stop(self):
        """Stop all watchers."""
        for w in self._watchers.values():
            w.stop()
        self._watchers.clear()


class _AccountWatcher:
    """IDLE watcher for a single account, runs in its own thread."""

    def __init__(self, account_id: int, account: dict, callback):
        self._account_id = account_id
        self._account = account
        self._callback = callback
        self._conn: imaplib.IMAP4_SSL | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        self._thread = threading.Thread(
            target=self._run, daemon=True,
            name=f"idle-{self._account.get('name', self._account_id)}",
        )
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._conn:
            try:
                # Force-close the socket to unblock any readline/select
                self._conn.socket().shutdown(2)
            except Exception:
                pass
            try:
                self._conn.socket().close()
            except Exception:
                pass
            self._conn = None

    def _connect(self) -> bool:
        try:
            acc = self._account
            ctx = ssl.create_default_context()
            self._conn = imaplib.IMAP4_SSL(
                acc["imap_server"], int(acc.get("imap_port", 993)),
                ssl_context=ctx,
            )
            self._conn.login(acc["login"], acc["password"])
            self._conn.select("INBOX")
            return True
        except Exception as e:
            logger.error("IDLE connect failed for %s: %s",
                        self._account.get("name"), e)
            self._conn = None
            return False

    def _run(self):
        """Main loop: connect, IDLE, handle events, reconnect on failure."""
        while not self._stop_event.is_set():
            if not self._conn and not self._connect():
                # Wait before retry
                self._stop_event.wait(60)
                continue

            try:
                self._idle_loop()
            except Exception as e:
                logger.error("IDLE error for %s: %s",
                            self._account.get("name"), e)
                self._conn = None
                self._stop_event.wait(30)

    def _idle_loop(self):
        """Send IDLE, wait for responses, re-IDLE every 25 minutes (RFC recommends < 29 min)."""
        while not self._stop_event.is_set():
            # Send IDLE command
            tag = self._conn._new_tag()
            self._conn.send(tag + b" IDLE\r\n")

            # Read continuation response (+ idling)
            resp = self._conn.readline()
            if not resp.startswith(b"+"):
                logger.warning("IDLE not supported for %s", self._account.get("name"))
                # Server doesn't support IDLE — poll every 2 minutes instead
                self._poll_fallback()
                return

            # Wait for unsolicited responses (new mail notifications)
            idle_start = time.monotonic()
            while not self._stop_event.is_set():
                elapsed = time.monotonic() - idle_start
                if elapsed > 25 * 60:  # Re-IDLE every 25 minutes
                    break

                # Check for data with timeout
                sock = self._conn.socket()
                ready = select.select([sock], [], [], 30)
                if ready[0]:
                    line = self._conn.readline()
                    if b"EXISTS" in line or b"RECENT" in line or b"EXPUNGE" in line:
                        logger.info("Mailbox structure changed for %s: %s",
                                    self._account.get("name"), line.strip())
                        self._callback(self._account_id, "structure")
                    elif b"FETCH" in line:
                        logger.info("Flags changed for %s: %s",
                                    self._account.get("name"), line.strip())
                        self._callback(self._account_id, "flags")

            # Send DONE to end IDLE
            self._conn.send(b"DONE\r\n")
            # Read tagged response
            while True:
                line = self._conn.readline()
                if line.startswith(tag):
                    break

    def _poll_fallback(self):
        """Fallback for servers without IDLE: poll every 2 minutes."""
        while not self._stop_event.is_set():
            self._stop_event.wait(120)
            if self._stop_event.is_set():
                break
            try:
                self._conn.noop()
                status, data = self._conn.status("INBOX", "(UNSEEN)")
                if status == "OK" and data and data[0]:
                    import re
                    resp = data[0].decode("utf-8", errors="replace")
                    m = re.search(r"UNSEEN\s+(\d+)", resp)
                    if m and int(m.group(1)) > 0:
                        self._callback(self._account_id, "structure")
            except Exception:
                self._conn = None
                return
