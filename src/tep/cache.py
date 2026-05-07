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


def _crypto_params(config) -> tuple[str, bool]:
    """Extract (salt, encrypt) from config for cache encryption."""
    if config and getattr(config, "cache_encrypted", False):
        return getattr(config, "salt", ""), True
    return "", False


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
            CREATE TABLE IF NOT EXISTS linked_messages (
                account_id INTEGER,
                folder TEXT,
                uid TEXT,
                linked_uids TEXT DEFAULT '',
                PRIMARY KEY (account_id, folder, uid)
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
        # Encrypted flag for message bodies and previews
        try:
            self._conn.execute("SELECT encrypted FROM message_bodies LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE message_bodies ADD COLUMN encrypted INTEGER DEFAULT 0")
        try:
            self._conn.execute("SELECT encrypted FROM messages LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE messages ADD COLUMN encrypted INTEGER DEFAULT 0")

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

    def invalidate_folder_counts(self, account_id: int,
                                 folder: str = "",
                                 unseen_delta: int = 0):
        """Reset folder counts TTL and optionally adjust unseen count.
        unseen_delta: negative = marked read, positive = marked unread."""
        if not self._conn:
            return
        if folder and unseen_delta:
            self._conn.execute(
                "UPDATE folders SET unseen=MAX(0, unseen + ?), "
                "counts_updated_at=0 WHERE account_id=? AND raw_name=?",
                (unseen_delta, account_id, folder))
        else:
            self._conn.execute(
                "UPDATE folders SET counts_updated_at=0 WHERE account_id=?",
                (account_id,))
        self._conn.commit()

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

    def set_messages(self, account_id: int, folder: str, messages: list[dict],
                     salt: str = "", encrypt: bool = False):
        """Upsert per-message rows. If encrypt=True, preview is encrypted."""
        if not self._conn:
            return
        for m in messages:
            preview = m.get("preview", "")
            encrypted = 0
            if encrypt and salt and preview:
                try:
                    from tep.crypto import encrypt as _enc
                    preview = _enc(preview, salt)
                    encrypted = 1
                except Exception:
                    pass
            self._conn.execute(
                "INSERT OR REPLACE INTO messages "
                "(account_id, folder, uid, sender, subject, date, "
                "unread, flagged, has_attachments, size, preview, encrypted) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (account_id, folder, m["uid"], m["sender"], m["subject"],
                 m["date"], int(m.get("unread", False)),
                 int(m.get("flagged", False)),
                 int(m.get("has_attachments", False)),
                 m.get("size", 0), preview, encrypted),
            )
        self._conn.commit()

    def update_extra_info(self, account_id: int, folder: str,
                          extra: dict[str, dict]):
        """Update has_attachments, flagged, preview for existing cache rows."""
        if not self._conn or not extra:
            return
        for uid_str, info in extra.items():
            sets = ["has_attachments = ?"]
            vals = [int(info.get("has_attachments", False))]
            if info.get("preview"):
                sets.append("preview = ?")
                vals.append(info["preview"])
            if info.get("high_priority"):
                sets.append("flagged = 1")
            vals.extend([account_id, folder, uid_str])
            self._conn.execute(
                f"UPDATE messages SET {', '.join(sets)} "
                "WHERE account_id = ? AND folder = ? AND uid = ?",
                vals)
        self._conn.commit()

    def get_messages_by_uids(self, account_id: int, folder: str,
                             uids: list[str],
                             salt: str = "") -> dict[str, dict]:
        """Return {uid: row_dict} for the given UIDs. Decrypts preview if needed."""
        if not self._conn or not uids:
            return {}
        placeholders = ",".join("?" * len(uids))
        cur = self._conn.execute(
            f"SELECT uid, sender, subject, date, unread, flagged, "
            f"has_attachments, size, preview, encrypted "
            f"FROM messages WHERE account_id=? AND folder=? "
            f"AND uid IN ({placeholders})",
            (account_id, folder, *uids),
        )
        result: dict[str, dict] = {}
        for r in cur.fetchall():
            preview = r[8] or ""
            if r[9] and salt and preview:  # encrypted
                try:
                    from tep.crypto import decrypt as _dec
                    preview = _dec(preview, salt) or ""
                except Exception:
                    preview = ""
            result[r[0]] = {
                "uid": r[0], "sender": r[1], "subject": r[2], "date": r[3],
                "unread": bool(r[4]), "flagged": bool(r[5]),
                "has_attachments": bool(r[6]), "size": r[7],
                "preview": preview,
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
                         raw_bytes: bytes, salt: str = "",
                         encrypt: bool = False):
        if not self._conn:
            return
        data = raw_bytes
        encrypted = 0
        if encrypt and salt:
            try:
                from tep.crypto import encrypt_bytes
                data = encrypt_bytes(raw_bytes, salt)
                encrypted = 1
            except Exception:
                pass  # store unencrypted on failure
        self._conn.execute(
            "INSERT OR REPLACE INTO message_bodies "
            "(account_id, folder, uid, raw_bytes, encrypted) "
            "VALUES (?,?,?,?,?)",
            (account_id, folder, uid, data, encrypted),
        )
        self._conn.commit()

    def get_message_body(self, account_id: int, folder: str,
                         uid: str, salt: str = "") -> bytes | None:
        if not self._conn:
            return None
        cur = self._conn.execute(
            "SELECT raw_bytes, encrypted FROM message_bodies "
            "WHERE account_id=? AND folder=? AND uid=?",
            (account_id, folder, uid),
        )
        row = cur.fetchone()
        if not row:
            return None
        data, is_encrypted = row[0], row[1]
        if is_encrypted and salt:
            try:
                from tep.crypto import decrypt_bytes
                decrypted = decrypt_bytes(data, salt)
                return decrypted  # None if decryption fails
            except Exception:
                return None
        return data

    # --- Linked messages (thread cache) ---

    def get_linked_uids(self, account_id: int, folder: str,
                        uid: str) -> dict[str, list[bytes]] | None:
        """Return cached linked UIDs as {folder: [uid_bytes]} or None."""
        if not self._conn:
            return None
        cur = self._conn.execute(
            "SELECT linked_uids FROM linked_messages "
            "WHERE account_id=? AND folder=? AND uid=?",
            (account_id, folder, uid),
        )
        row = cur.fetchone()
        if not row or not row[0]:
            return None
        import json
        try:
            data = json.loads(row[0])
            if isinstance(data, dict):
                return {f: [u.encode() for u in uids]
                        for f, uids in data.items()}
            # Legacy format: comma-separated UIDs (same folder)
            if isinstance(data, list):
                return {folder: [u.encode() for u in data]}
        except (json.JSONDecodeError, TypeError):
            # Legacy: plain comma-separated
            return {folder: [u.encode() for u in row[0].split(",")]}
        return None

    def set_linked_uids(self, account_id: int,
                        current_folder: str, current_uid: str,
                        by_folder: dict[str, list[bytes]]):
        """Cache linked UIDs for a message and all its thread members.
        current_folder/current_uid: the message that triggered the search.
        by_folder: {folder_raw: [uid_bytes, ...]} — found linked messages.
        Empty by_folder caches negative result (no linked messages found).
        Stores reverse mappings so any thread member gets instant results."""
        if not self._conn:
            return
        import json
        if not by_folder:
            # Negative result — store empty marker
            self._conn.execute(
                "INSERT OR REPLACE INTO linked_messages VALUES (?,?,?,?)",
                (account_id, current_folder, current_uid, "{}"),
            )
            self._conn.commit()
            return
        import json
        # All thread members including the current message
        all_pairs: list[tuple[str, str]] = [(current_folder, current_uid)]
        for folder, uids in by_folder.items():
            for u in uids:
                uid_s = u.decode() if isinstance(u, bytes) else str(u)
                all_pairs.append((folder, uid_s))

        # For each member, store the mapping to all others
        for src_folder, src_uid in all_pairs:
            others: dict[str, list[str]] = {}
            for f, u in all_pairs:
                if f == src_folder and u == src_uid:
                    continue
                others.setdefault(f, []).append(u)
            if not others:
                continue
            val = json.dumps(others, ensure_ascii=False)
            self._conn.execute(
                "INSERT OR REPLACE INTO linked_messages VALUES (?,?,?,?)",
                (account_id, src_folder, src_uid, val),
            )
        self._conn.commit()

    def invalidate_linked(self, account_id: int, folder: str, uids: list[str]):
        """Remove linked cache entries for moved/deleted messages.
        Also clears entries that reference these UIDs so other thread
        members will re-discover on next open."""
        if not self._conn or not uids:
            return
        placeholders = ",".join("?" * len(uids))
        # Remove entries for the affected UIDs
        self._conn.execute(
            f"DELETE FROM linked_messages WHERE account_id=? AND folder=? "
            f"AND uid IN ({placeholders})",
            (account_id, folder, *uids),
        )
        # Remove entries that reference any of these UIDs (stale reverse mappings)
        for uid in uids:
            self._conn.execute(
                "DELETE FROM linked_messages WHERE account_id=? "
                "AND linked_uids LIKE ?",
                (account_id, f'%"{uid}"%'),
            )
        self._conn.commit()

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
            for table in ("folders", "messages", "folder_uids",
                          "message_bodies", "contacts", "linked_messages"):
                self._conn.execute(f"DELETE FROM {table}")
        self._conn.commit()
        self._conn.execute("VACUUM")

    def get_stats(self) -> dict:
        """Return cache statistics: table row counts and file size."""
        import os
        stats = {"file_size_bytes": 0, "tables": {}}
        try:
            stats["file_size_bytes"] = os.path.getsize(self._db_path)
        except OSError:
            pass
        if not self._conn:
            return stats
        for table in ("folders", "messages", "folder_uids",
                      "message_bodies", "contacts", "linked_messages"):
            try:
                cur = self._conn.execute(f"SELECT COUNT(*) FROM {table}")
                stats["tables"][table] = cur.fetchone()[0]
            except Exception:
                stats["tables"][table] = 0
        return stats

    def prune(self, max_bytes: int):
        """Delete oldest message_bodies until cache is under max_bytes.
        Frees 10% extra space below the limit."""
        if not self._conn or max_bytes <= 0:
            return
        import os
        try:
            current = os.path.getsize(self._db_path)
        except OSError:
            return
        if current <= max_bytes:
            return
        target = int(max_bytes * 0.9)
        # Delete oldest message bodies first (biggest data)
        while current > target:
            cur = self._conn.execute(
                "SELECT account_id, folder, uid FROM message_bodies "
                "ORDER BY rowid ASC LIMIT 100")
            rows = cur.fetchall()
            if not rows:
                break
            for aid, folder, uid in rows:
                self._conn.execute(
                    "DELETE FROM message_bodies "
                    "WHERE account_id=? AND folder=? AND uid=?",
                    (aid, folder, uid))
            self._conn.commit()
            try:
                current = os.path.getsize(self._db_path)
            except OSError:
                break
        # If still over, delete old messages cache
        if current > target:
            self._conn.execute(
                "DELETE FROM messages WHERE rowid NOT IN "
                "(SELECT rowid FROM messages ORDER BY rowid DESC LIMIT 1000)")
            self._conn.commit()
        # Compact
        try:
            self._conn.execute("VACUUM")
        except Exception:
            pass
