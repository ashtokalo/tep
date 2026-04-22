"""Shared action handlers for screen operations.

These functions handle the IMAP side of bulk operations (mark, delete, export,
move/copy). Screens handle index parsing and local state updates themselves.

All functions accept a list of (folder_raw, uid) pairs to support both
single-folder (MessagesScreen) and multi-folder (SearchResultsScreen) cases.
"""

import os
import logging
from tep.display import writeln
from tep.i18n import _
from tep.utils import red

logger = logging.getLogger(__name__)


def batch_set_seen(client, items: list[tuple[str, str]],
                   seen: bool) -> int:
    """Mark messages as read/unread. items: [(folder_raw, uid), ...].
    Returns count of changed messages."""
    by_folder: dict[str, list[str]] = {}
    for folder, uid in items:
        by_folder.setdefault(folder, []).append(uid)
    total = 0
    for folder, uids in by_folder.items():
        n, _ = client.set_seen_batch(folder, uids, seen)
        total += n
    return total


def batch_set_flagged(client, items: list[tuple[str, str]],
                      flagged: bool) -> int:
    """Mark messages as important/not-important. items: [(folder_raw, uid), ...].
    Returns count of changed messages."""
    by_folder: dict[str, list[str]] = {}
    for folder, uid in items:
        by_folder.setdefault(folder, []).append(uid)
    total = 0
    for folder, uids in by_folder.items():
        n, _ = client.set_flagged_batch(folder, uids, flagged)
        total += n
    return total


def batch_delete(client, items: list[tuple[str, str]]) -> tuple[int, int]:
    """Delete messages. items: [(folder_raw, uid), ...].
    Returns (deleted_count, error_count)."""
    by_folder: dict[str, list[str]] = {}
    for folder, uid in items:
        by_folder.setdefault(folder, []).append(uid)
    deleted = 0
    errors = 0
    for folder, uids in by_folder.items():
        for uid in uids:
            err = client.delete_message(folder, uid)
            if err:
                writeln(red(f"#{uid}: {err}"))
                errors += 1
            else:
                deleted += 1
    return deleted, errors


def batch_export(client, items: list[tuple[str, str, str]],
                 save_dir: str) -> int:
    """Export messages as .eml files. items: [(folder_raw, uid, subject), ...].
    save_dir must exist. Returns count of saved files."""
    from tep.utils import message_eml_filename
    saved = 0
    for folder, uid, subject in items:
        msg = client.fetch_message(folder, uid)
        if not msg:
            writeln(red(_("#{uid}: failed to load").format(uid=uid)))
            continue
        if not subject:
            subject = msg.get("Subject", "") or ""
        filename = message_eml_filename(uid, subject)
        path = os.path.join(save_dir, filename)
        try:
            with open(path, "wb") as f:
                f.write(msg.as_bytes())
            writeln(_("Saved: {path}").format(path=path))
            saved += 1
        except Exception as e:
            writeln(red(f"#{uid}: {e}"))
    return saved


def move_or_copy_same_account(client, items: list[tuple[str, str]],
                              target_folder: str,
                              copy_only: bool) -> tuple[int, int]:
    """Move/copy within same account. items: [(folder_raw, uid), ...].
    Returns (done_count, error_count)."""
    by_folder: dict[str, list[str]] = {}
    for folder, uid in items:
        by_folder.setdefault(folder, []).append(uid)
    done = 0
    errors = 0
    for folder, uids in by_folder.items():
        if copy_only:
            n, e = client.copy_batch(folder, uids, target_folder)
        else:
            n, e = client.move_batch(folder, uids, target_folder)
        done += n
        errors += e
    return done, errors


def move_or_copy_cross_account(src_client, dst_client,
                               items: list[tuple[str, str]],
                               target_folder: str,
                               copy_only: bool) -> tuple[int, int]:
    """Move/copy between accounts via fetch+APPEND. items: [(folder_raw, uid), ...].
    Returns (done_count, error_count)."""
    from tep.screens._helpers import cross_account_copy
    done = 0
    errors = 0
    for folder, uid in items:
        err = cross_account_copy(src_client, folder, uid,
                                 dst_client, target_folder)
        if err:
            writeln(red(f"#{uid}: {err}"))
            errors += 1
            continue
        if not copy_only:
            src_client.delete_message(folder, uid)
        done += 1
    return done, errors
