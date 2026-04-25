"""Path resolution -- accounts, folders, messages by name/index/UID."""

from tep.config import Config
from tep.i18n import _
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


def resolve_folder(client: ImapClient, name_or_idx: str,
                    cache=None, account_id: int = 0) -> str | None:
    """Resolve folder by index or display name (case-insensitive).
    Tries SQLite cache first to avoid IMAP round-trip."""
    name_or_idx = name_or_idx.strip()

    # Try SQLite cache first (no IMAP needed)
    if cache and account_id:
        cached = cache.get_folders(account_id)
        if cached:
            result = _resolve_from_folder_list_dicts(cached, name_or_idx)
            if result:
                return result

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


def _resolve_from_folder_list_dicts(folders: list[dict],
                                     name_or_idx: str) -> str | None:
    """Resolve folder from cached dict list (from cache.get_folders)."""
    try:
        idx = int(name_or_idx)
        if 0 <= idx < len(folders):
            return folders[idx]["raw_name"]
        return None
    except ValueError:
        pass
    lower = name_or_idx.lower()
    for f in folders:
        if f["name"].strip().lower() == lower or \
           f["raw_name"].strip().lower() == lower:
            return f["raw_name"]
    return None


def resolve_folder_path(config: Config, connections: dict, path: str,
                        cur_account_id: int | None = None,
                        cur_folder_name: str | None = None,
                        ) -> tuple[int, str, str] | tuple[None, str, None]:
    """Resolve a path string to (account_id, folder_raw_name, folder_display_name).

    Absolute paths start with '/', relative paths start with '..'.
    On error returns (None, error_message, None).

    Examples (current = account_id=A, folder='Inbox'):
      '/1/Archive'       -> (acc1_id, 'Archive_raw', 'Archive')
      '../Archive'       -> (A, 'Archive_raw', 'Archive')      # up to account, then Archive
      '../../1/Spam'     -> (acc1_id, 'Spam_raw', 'Spam')      # up to root, then /1/Spam
    """
    path = path.strip()
    if not path:
        return None, _("Empty path"), None

    if path.startswith("/"):
        rest = path.lstrip("/")
        parts = [p for p in rest.split("/") if p]
    elif path.startswith(".."):
        # Build current absolute path components, then apply ..
        cur_parts: list[str] = []
        if cur_account_id is not None:
            idx = _account_index(config, cur_account_id)
            if idx:
                cur_parts.append(str(idx))
                if cur_folder_name:
                    cur_parts.append(cur_folder_name)
        rel_parts = path.split("/")
        i = 0
        while i < len(rel_parts) and rel_parts[i] == "..":
            if cur_parts:
                cur_parts.pop()
            i += 1
        cur_parts.extend(p for p in rel_parts[i:] if p)
        parts = cur_parts
    else:
        return None, _("Path must start with / or ..: {path}").format(path=path), None

    if len(parts) < 2:
        return None, _("Folder not specified: {path}").format(path=path), None

    account_id = resolve_account(config, parts[0])
    if account_id is None:
        return None, _("Account not found: {name}").format(name=parts[0]), None

    client = connections.get(account_id)
    if not client:
        return None, _("No connection to account"), None

    folder_query = "/".join(parts[1:])

    # Try SQLite cache first (avoids IMAP round-trip from main thread)
    cached_folders = None
    try:
        from tep.cache import Cache
        _cache = Cache()
        _cache.open()
        cached_folders = _cache.get_folders(account_id)
        _cache.close()
    except Exception:
        pass

    folder_raw = None
    folder_display = folder_query
    if cached_folders:
        folder_raw = _resolve_from_folder_list_dicts(cached_folders, folder_query)
        if folder_raw:
            for f in cached_folders:
                if f["raw_name"] == folder_raw:
                    folder_display = f["name"]
                    break

    # Fallback: IMAP (if cache miss)
    if folder_raw is None:
        folder_raw = resolve_folder(client, folder_query)

    if folder_raw is None:
        return None, _("Folder not found: {name}").format(name=folder_query), None

    if folder_display == folder_query and not cached_folders:
        for f in client.get_folders():
            if f.raw_name == folder_raw:
                folder_display = f.name
                break

    return account_id, folder_raw, folder_display


def _account_index(config: Config, account_id: int) -> int:
    for i, acc in enumerate(config.accounts):
        if acc.get("id") == account_id:
            return i + 1
    return 0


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
