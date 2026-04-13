"""Folder management — cache ↔ FolderInfo conversion, cached loading."""

from tep.cache import Cache
from tep.imap_client import FolderInfo, ImapClient


def dicts_to_folders(dicts: list[dict]) -> list[FolderInfo]:
    """Convert cached dicts to FolderInfo objects."""
    return [
        FolderInfo(
            name=f["name"],
            raw_name=f["raw_name"],
            unseen=f.get("unseen", 0),
            total=f.get("total", 0),
        )
        for f in dicts
    ]


def folders_to_dicts(folders: list[FolderInfo]) -> list[dict]:
    """Convert FolderInfo objects to dicts for cache storage."""
    return [
        {"name": f.name, "raw_name": f.raw_name,
         "unseen": f.unseen, "total": f.total}
        for f in folders
    ]


def get_folders_cached(client: ImapClient | None, cache: Cache,
                       account_id: int) -> list[FolderInfo]:
    """Get folders: from cache if available, otherwise IMAP.
    Updates cache on IMAP fetch."""
    cached = cache.get_folders(account_id)
    if cached:
        return dicts_to_folders(cached)

    if not client:
        return []

    folders = client.get_folders()
    if folders:
        cache.set_folders(account_id, folders_to_dicts(folders))
    return folders
