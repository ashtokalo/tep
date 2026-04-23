"""Message path parsing for unified commands.

Path format: /account_index/folder_name/#uid
Examples: /1/INBOX/#12345, /1/#12345 (folder auto-detected), /2/Archive/#999
"""

from dataclasses import dataclass


@dataclass
class MessageRef:
    """Resolved message reference."""
    account_id: int
    folder_raw: str
    uid: str
    path: str  # original path string


def parse_message_paths(config, connections, args: str
                        ) -> tuple[list[MessageRef], str]:
    """Parse args string, extracting message paths and remaining args.
    Returns (refs, remaining_args).
    Message paths start with / and contain #uid."""
    tokens = args.split()
    refs = []
    remaining = []
    for token in tokens:
        if token.startswith("/") and "#" in token:
            ref = _parse_one(config, connections, token)
            if ref:
                refs.append(ref)
                continue
        remaining.append(token)
    return refs, " ".join(remaining)


def _parse_one(config, connections, path: str) -> MessageRef | None:
    """Parse single message path like /1/INBOX/#12345 or /1/#12345."""
    parts = path.lstrip("/").split("/")
    if not parts:
        return None

    # Resolve account
    try:
        acc_idx = int(parts[0])
    except ValueError:
        return None
    if acc_idx < 1 or acc_idx > len(config.accounts):
        return None
    account = config.accounts[acc_idx - 1]
    account_id = account.get("id", 0)

    if len(parts) == 2 and parts[1].startswith("#"):
        # /1/#uid — no folder, need to find it
        uid = parts[1][1:]
        folder_raw = _find_folder(connections, account_id, uid)
        return MessageRef(account_id, folder_raw or "", uid, path) if folder_raw else None

    if len(parts) >= 3 and parts[2].startswith("#"):
        # /1/folder/#uid
        uid = parts[2][1:]
        folder_name = parts[1]
        folder_raw = _resolve_folder(connections, account_id, folder_name)
        if folder_raw:
            return MessageRef(account_id, folder_raw, uid, path)

    return None


_folder_cache: dict[tuple, str] = {}

def _resolve_folder(connections, account_id: int, name_or_idx: str) -> str | None:
    """Resolve folder by name or index. Cached per session."""
    cache_key = (account_id, name_or_idx)
    if cache_key in _folder_cache:
        return _folder_cache[cache_key]
    client = connections.get(account_id)
    if not client:
        return None
    try:
        from tep.services.resolve import resolve_folder
        raw = resolve_folder(client, name_or_idx)
        if raw:
            _folder_cache[cache_key] = raw
        return raw
    except Exception:
        return None


def _find_folder(connections, account_id: int, uid: str) -> str | None:
    """Find which folder contains this UID."""
    client = connections.get(account_id)
    if not client:
        return None
    try:
        from tep.services.resolve import find_message_folder
        return find_message_folder(client, uid)
    except Exception:
        return None
