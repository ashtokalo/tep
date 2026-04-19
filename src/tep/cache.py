"""SQLite cache for folders and message headers."""

import logging
import sqlite3
from email.utils import getaddresses
from pathlib import Path

from tep.config import get_cache_dir

logger = logging.getLogger(__name__)


def extract_addresses(*header_values: str) -> list[tuple[str, str]]:
    """Extract (email, name) pairs from email header strings.
    Handles 'Name <email>', bare 'email', comma-separated lists."""
    results = []
    for val in header_values:
        if not val:
            continue
        for name, addr in getaddresses([val]):
            if addr and "@" in addr:
                results.append((addr.lower(), name))
    return results


class Cache:
    def __init__(self):
        self._db_path = get_cache_dir() / "cache.db"
        self._conn: sqlite3.Connection | None = None

    def open(self):
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._conn = sqlite3.connect(str(self._db_path))
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._create_tables()
        except sqlite3.OperationalError:
            # Corrupted DB — delete and recreate
            logger.warning("Cache corrupted, recreating: %s", self._db_path)
            self._conn = None
            for suffix in ("", "-shm", "-wal", "-journal"):
                p = Path(str(self._db_path) + suffix)
                if p.exists():
                    p.unlink()
            self._conn = sqlite3.connect(str(self._db_path))
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._create_tables()

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    def _create_tables(self):
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS folders (
                account_id INTEGER,
                name TEXT,
                raw_name TEXT,
                unseen INTEGER DEFAULT 0,
                total INTEGER DEFAULT 0,
                sort_order INTEGER DEFAULT 99,
                counts_updated_at INTEGER DEFAULT 0,
                PRIMARY KEY (account_id, raw_name)
            );
            CREATE TABLE IF NOT EXISTS messages (
                account_id INTEGER,
                folder TEXT,
                uid TEXT,
                sender TEXT,
                subject TEXT,
                date TEXT,
                unread INTEGER DEFAULT 0,
                flagged INTEGER DEFAULT 0,
                has_attachments INTEGER DEFAULT 0,
                size INTEGER DEFAULT 0,
                preview TEXT DEFAULT '',
                PRIMARY KEY (account_id, folder, uid)
            );
            CREATE TABLE IF NOT EXISTS folder_uids (
                account_id INTEGER,
                folder TEXT,
                uid_list TEXT DEFAULT '',
                updated_at INTEGER DEFAULT 0,
                PRIMARY KEY (account_id, folder)
            );
            CREATE TABLE IF NOT EXISTS message_bodies (
                account_id INTEGER,
                folder TEXT,
                uid TEXT,
                raw_bytes BLOB,
                PRIMARY KEY (account_id, folder, uid)
            );
            CREATE TABLE IF NOT EXISTS contacts (
                email TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                use_count INTEGER DEFAULT 0,
                PRIMARY KEY (email, name)
            );
        """)
        # Migrations
        try:
            self._conn.execute("SELECT sort_order FROM folders LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE folders ADD COLUMN sort_order INTEGER DEFAULT 99")
        try:
            self._conn.execute("SELECT counts_updated_at FROM folders LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE folders ADD COLUMN counts_updated_at INTEGER DEFAULT 0")
        try:
            self._conn.execute("SELECT flagged FROM messages LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE messages ADD COLUMN flagged INTEGER DEFAULT 0")
        try:
            self._conn.execute("SELECT preview FROM messages LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE messages ADD COLUMN preview TEXT DEFAULT ''")
        try:
            self._conn.execute("SELECT has_attachments FROM messages LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE messages ADD COLUMN has_attachments INTEGER DEFAULT 0")
        try:
            self._conn.execute("SELECT use_count FROM contacts LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE contacts ADD COLUMN use_count INTEGER DEFAULT 0")

    def set_folders(self, account_id: int, folders: list[dict]):
        if not self._conn:
            return
        import time as _time
        now = int(_time.time())
        self._conn.execute("DELETE FROM folders WHERE account_id=?", (account_id,))
        for i, f in enumerate(folders):
            self._conn.execute(
                "INSERT OR REPLACE INTO folders VALUES (?,?,?,?,?,?,?)",
                (account_id, f["name"], f["raw_name"], f.get("unseen", 0),
                 f.get("total", 0), i, now),
            )
        self._conn.commit()

    def get_folders(self, account_id: int) -> list[dict]:
        if not self._conn:
            return []
        cur = self._conn.execute(
            "SELECT name, raw_name, unseen, total, counts_updated_at "
            "FROM folders WHERE account_id=? ORDER BY sort_order",
            (account_id,),
        )
        return [
            {"name": r[0], "raw_name": r[1], "unseen": r[2], "total": r[3],
             "counts_updated_at": r[4] or 0}
            for r in cur.fetchall()
        ]

    # --- Folder UIDs ---

    def set_folder_uids(self, account_id: int, folder: str, uids: list):
        """Cache UID list for a folder (newest first)."""
        if not self._conn:
            return
        import time as _t
        uid_str = ",".join(u.decode() if isinstance(u, bytes) else str(u)
                           for u in uids)
        self._conn.execute(
            "INSERT OR REPLACE INTO folder_uids VALUES (?,?,?,?)",
            (account_id, folder, uid_str, int(_t.time())),
        )
        self._conn.commit()

    def get_folder_uids(self, account_id: int, folder: str) -> list[str] | None:
        """Return cached UID list or None if not cached."""
        if not self._conn:
            return None
        cur = self._conn.execute(
            "SELECT uid_list FROM folder_uids WHERE account_id=? AND folder=?",
            (account_id, folder),
        )
        row = cur.fetchone()
        if not row or not row[0]:
            return None
        return row[0].split(",")

    # --- Messages ---

    def set_messages(self, account_id: int, folder: str, messages: list[dict]):
        """Upsert per-message rows. Existing entries with the same UID are
        replaced; entries for other UIDs are preserved (no folder-wide DELETE).
        This way switching between pages reuses cached headers."""
        if not self._conn:
            return
        for m in messages:
            self._conn.execute(
                "INSERT OR REPLACE INTO messages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (account_id, folder, m["uid"], m["sender"], m["subject"],
                 m["date"], int(m.get("unread", False)),
                 int(m.get("flagged", False)),
                 int(m.get("has_attachments", False)),
                 m.get("size", 0), m.get("preview", "")),
            )
        self._conn.commit()

    def get_messages_by_uids(self, account_id: int, folder: str,
                             uids: list[str]) -> dict[str, dict]:
        """Return {uid: row_dict} for the given UIDs. Missing UIDs are absent."""
        if not self._conn or not uids:
            return {}
        placeholders = ",".join("?" * len(uids))
        cur = self._conn.execute(
            f"SELECT uid, sender, subject, date, unread, flagged, "
            f"has_attachments, size, preview "
            f"FROM messages WHERE account_id=? AND folder=? "
            f"AND uid IN ({placeholders})",
            (account_id, folder, *uids),
        )
        result: dict[str, dict] = {}
        for r in cur.fetchall():
            result[r[0]] = {
                "uid": r[0], "sender": r[1], "subject": r[2], "date": r[3],
                "unread": bool(r[4]), "flagged": bool(r[5]),
                "has_attachments": bool(r[6]), "size": r[7],
                "preview": r[8] or "",
            }
        return result

    def delete_messages(self, account_id: int, folder: str, uids: list[str]):
        """Remove specific UIDs from cache (e.g. after delete/move)."""
        if not self._conn or not uids:
            return
        placeholders = ",".join("?" * len(uids))
        self._conn.execute(
            f"DELETE FROM messages WHERE account_id=? AND folder=? "
            f"AND uid IN ({placeholders})",
            (account_id, folder, *uids),
        )
        self._conn.commit()

    def get_messages(self, account_id: int, folder: str) -> list[dict]:
        if not self._conn:
            return []
        cur = self._conn.execute(
            "SELECT uid, sender, subject, date, unread, flagged, has_attachments, size, preview "
            "FROM messages WHERE account_id=? AND folder=? ORDER BY rowid DESC",
            (account_id, folder),
        )
        return [
            {"uid": r[0], "sender": r[1], "subject": r[2], "date": r[3],
             "unread": bool(r[4]), "flagged": bool(r[5]),
             "has_attachments": bool(r[6]), "size": r[7],
             "preview": r[8] or ""}
            for r in cur.fetchall()
        ]

    # --- Message bodies ---

    def set_message_body(self, account_id: int, folder: str, uid: str,
                         raw_bytes: bytes):
        if not self._conn:
            return
        self._conn.execute(
            "INSERT OR REPLACE INTO message_bodies VALUES (?,?,?,?)",
            (account_id, folder, uid, raw_bytes),
        )
        self._conn.commit()

    def get_message_body(self, account_id: int, folder: str,
                         uid: str) -> bytes | None:
        if not self._conn:
            return None
        cur = self._conn.execute(
            "SELECT raw_bytes FROM message_bodies "
            "WHERE account_id=? AND folder=? AND uid=?",
            (account_id, folder, uid),
        )
        row = cur.fetchone()
        return row[0] if row else None

    # --- Contacts ---

    _NOREPLY_PREFIXES = (
        "no-reply", "noreply", "no_reply", "donotreply", "do-not-reply",
        "do_not_reply", "mailer-daemon", "postmaster", "mailbot",
    )

    def add_contacts(self, addresses: list[tuple[str, str]]):
        """Add (email, name) pairs to contacts cache. Skips noreply addresses."""
        if not self._conn or not addresses:
            return
        for email, name in addresses:
            email = email.strip().lower()
            if not email or "@" not in email:
                continue
            local = email.split("@")[0]
            if any(local == p or local.startswith(p + "_") or local.startswith(p + "-")
                   or local.startswith(p + ".") for p in self._NOREPLY_PREFIXES):
                continue
            name = name.strip()
            try:
                self._conn.execute(
                    "INSERT OR IGNORE INTO contacts (email, name) VALUES (?, ?)",
                    (email, name),
                )
            except Exception:
                pass
        try:
            self._conn.commit()
        except Exception:
            pass

    def bump_contacts(self, addresses: list[str]):
        """Increment use_count for addresses used in sending.
        Accepts raw address strings like 'Name <email>' or bare 'email'."""
        if not self._conn or not addresses:
            return
        for addr in addresses:
            email = addr.strip()
            if "<" in email and ">" in email:
                email = email.split("<")[1].rstrip(">").strip()
            email = email.lower()
            if not email or "@" not in email:
                continue
            try:
                self._conn.execute(
                    "UPDATE contacts SET use_count = use_count + 1 "
                    "WHERE email = ?", (email,))
            except Exception:
                pass
        try:
            self._conn.commit()
        except Exception:
            pass

    def all_contacts(self) -> list[tuple[str, str]]:
        """Return all contacts as [(email, name)] sorted by use_count desc."""
        if not self._conn:
            return []
        cur = self._conn.execute(
            "SELECT email, name FROM contacts ORDER BY use_count DESC, email")
        return [(r[0], r[1]) for r in cur.fetchall()]

    def search_contacts(self, query: str, limit: int = 10) -> list[tuple[str, str]]:
        """Search contacts by substring match on email or name.
        Returns [(email, name)] sorted by use_count desc."""
        if not self._conn or not query:
            return []
        q = query.strip().lower()
        # SQLite LOWER() only handles ASCII; do case-insensitive
        # search in Python for non-ASCII queries
        cur = self._conn.execute(
            "SELECT email, name, use_count FROM contacts "
            "ORDER BY use_count DESC, email")
        results = []
        for email, name, _ in cur.fetchall():
            if q in email or q in name.lower():
                results.append((email, name))
                if len(results) >= limit:
                    break
        return results

    def clear(self, account_id: int | None = None):
        if not self._conn:
            return
        if account_id is not None:
            self._conn.execute("DELETE FROM folders WHERE account_id=?", (account_id,))
            self._conn.execute("DELETE FROM messages WHERE account_id=?", (account_id,))
        else:
            self._conn.execute("DELETE FROM folders")
            self._conn.execute("DELETE FROM messages")
        self._conn.commit()
