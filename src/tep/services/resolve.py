"""Path resolution — accounts, folders, messages by name/index/UID."""

from tep.config import Config
from tep.imap_client import ImapClient


def resolve_account(config: Config, name_or_idx: str) -> int | None:
    """Resolve account by index or name. 0 = new messages pseudo-account."""
    name_or_idx = name_or_idx.strip()
    try:
        idx = int(name_or_idx)
        if idx == 0:
            return 0
        if 1 <= idx <= len(config.accounts):
            return config.accounts[idx - 1].get("id", 0)
        return None
    except ValueError:
        pass
    for acc in config.accounts:
        if acc.get("name", "").strip().lower() == name_or_idx.lower():
            return acc.get("id", 0)
    return None


def resolve_folder(client: ImapClient, name_or_idx: str) -> str | None:
    """Resolve folder by index or display name (case-insensitive)."""
    name_or_idx = name_or_idx.strip()
    folders = client.get_folders()
    if not folders:
        return None
    try:
        idx = int(name_or_idx)
        if 0 <= idx < len(folders):
            return folders[idx].raw_name
        return None
    except ValueError:
        pass
    lower = name_or_idx.lower()
    for f in folders:
        if f.name.strip().lower() == lower or f.raw_name.strip().lower() == lower:
            return f.raw_name
    return None


def find_message_folder(client: ImapClient, uid: str) -> str | None:
    """Find which folder contains a message UID. Tries INBOX first."""
    for folder_name in ("INBOX",):
        client.select_folder(folder_name)
        try:
            status, data = client._conn.uid("search", None, "UID", uid)
            if status == "OK" and data and data[0]:
                return folder_name
        except Exception:
            pass
    folders = client.get_folders()
    for f in folders:
        if f.raw_name == "INBOX":
            continue
        try:
            client.select_folder(f.raw_name)
            status, data = client._conn.uid("search", None, "UID", uid)
            if status == "OK" and data and data[0]:
                return f.raw_name
        except Exception:
            pass
    return None
