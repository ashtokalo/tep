"""Shared action handlers for screen operations.

These functions handle the IMAP side of bulk operations (mark, delete, export,
move/copy). Screens handle index parsing and local state updates themselves.

All functions accept a list of (folder_raw, uid) pairs to support both
single-folder (MessagesScreen) and multi-folder (SearchResultsScreen) cases.
"""

import os
import logging
from tep.display import render_status, writeln
from tep.i18n import _
from tep.utils import red

logger = logging.getLogger(__name__)


def _show_progress(verb: str, done: int, total: int) -> bool:
    """Show progress for bulk operations. Returns False if user wants to cancel."""
    if total <= 10:
        return True
    pct = int(done * 100 / total) if total else 0
    render_status(f"{verb}: {done}/{total} ({pct}%)")
    # Check for user interrupt (non-blocking)
    try:
        from tep.input import _has_byte, read_key, confirm
        if _has_byte(0):
            key = read_key()
            # q, Esc, Ctrl+C
            if key in ("q", "\x1b", "\x03"):
                if confirm(_("Cancel operation? (y/n)")):
                    return False
    except Exception:
        pass
    return True


def batch_set_seen(client, items: list[tuple[str, str]],
                   seen: bool) -> int:
    """Mark messages as read/unread. Batch STORE with uid sets."""
    return _batch_flag(client, items, "+FLAGS" if seen else "-FLAGS",
                       "(\\Seen)")


def batch_set_flagged(client, items: list[tuple[str, str]],
                      flagged: bool) -> int:
    """Mark messages as important/not-important. Batch STORE with uid sets."""
    return _batch_flag(client, items, "+FLAGS" if flagged else "-FLAGS",
                       "(\\Flagged)")


def _batch_flag(client, items, op, flag) -> int:
    """Batch STORE flag operation with chunked progress."""
    verb = _("Marking")
    total_items = len(items)
    chunk_size = _calc_chunk_size(total_items)
    by_folder: dict[str, list[str]] = {}
    for folder, uid in items:
        by_folder.setdefault(folder, []).append(uid)
    done = 0
    errors = 0
    cancelled = False
    for folder, uids in by_folder.items():
        client.select_folder(folder)
        for i in range(0, len(uids), chunk_size):
            chunk = uids[i:i + chunk_size]
            uid_set = ",".join(chunk)
            try:
                client._conn.uid("store", uid_set, op, flag)
                done += len(chunk)
            except Exception as e:
                logger.error("Failed to store %s %s: %s", op, flag, e)
                errors += len(chunk)
            if not _show_progress(verb, done + errors, total_items):
                cancelled = True
                break
        if cancelled:
            break
    if errors:
        writeln(red(_(", errors: {count}").format(count=errors)))
    return done


def batch_delete(client, items: list[tuple[str, str]]) -> tuple[int, int]:
    """Delete messages. Finds Trash once, then batch COPY+DELETE+EXPUNGE."""
    verb = _("Deleting")
    total_items = len(items)
    chunk_size = _calc_chunk_size(total_items)

    # Find Trash folder once
    trash = None
    try:
        trash_names = {"Trash", "[Gmail]/Trash", "Deleted", "Deleted Items"}
        trash_display = {_("Trash").lower(), "trash",
                         _("Deleted").lower(), "deleted"}
        for f in client.get_folders():
            if f.raw_name in trash_names or f.name.lower() in trash_display:
                trash = f.raw_name
                break
    except Exception:
        pass

    by_folder: dict[str, list[str]] = {}
    for folder, uid in items:
        by_folder.setdefault(folder, []).append(uid)

    deleted = 0
    errors = 0
    cancelled = False
    for folder, uids in by_folder.items():
        client.select_folder(folder)
        trash_quoted = ""
        if trash and folder != trash:
            trash_quoted = f'"{trash}"' if " " in trash else trash
        for i in range(0, len(uids), chunk_size):
            chunk = uids[i:i + chunk_size]
            uid_set = ",".join(chunk)
            try:
                if trash_quoted:
                    client._conn.uid("copy", uid_set, trash_quoted)
                client._conn.uid("store", uid_set, "+FLAGS", "(\\Deleted)")
                deleted += len(chunk)
            except Exception as e:
                logger.error("Failed to delete chunk: %s", e)
                errors += len(chunk)
            if not _show_progress(verb, deleted + errors, total_items):
                cancelled = True
                break
        try:
            client._conn.expunge()
        except Exception:
            pass
        if cancelled:
            break
    return deleted, errors


def batch_export(client, items: list[tuple[str, str, str]],
                 save_dir: str) -> int:
    """Export messages as .eml files. items: [(folder_raw, uid, subject), ...]."""
    from tep.utils import message_eml_filename
    verb = _("Exporting")
    total_items = len(items)
    saved = 0
    for i, (folder, uid, subject) in enumerate(items):
        msg = client.fetch_message(folder, uid)
        if not msg:
            writeln(red(_("#{uid}: failed to load").format(uid=uid)))
            if not _show_progress(verb, i + 1, total_items):
                break
            continue
        if not subject:
            subject = msg.get("Subject", "") or ""
        filename = message_eml_filename(uid, subject)
        path = os.path.join(save_dir, filename)
        try:
            with open(path, "wb") as f:
                f.write(msg.as_bytes())
            saved += 1
        except Exception as e:
            writeln(red(f"#{uid}: {e}"))
        if not _show_progress(verb, i + 1, total_items):
            break
    return saved


def _calc_chunk_size(total: int) -> int:
    """Calculate chunk size: min 10, max total/100, capped at total."""
    if total <= 10:
        return total
    size = max(10, total // 100)
    return min(size, total)


def move_or_copy_same_account(client, items: list[tuple[str, str]],
                              target_folder: str,
                              copy_only: bool) -> tuple[int, int]:
    """Move/copy within same account. items: [(folder_raw, uid), ...]."""
    verb = _("Copying") if copy_only else _("Moving")
    total_items = len(items)
    chunk_size = _calc_chunk_size(total_items)
    by_folder: dict[str, list[str]] = {}
    for folder, uid in items:
        by_folder.setdefault(folder, []).append(uid)
    done = 0
    errors = 0
    cancelled = False
    for folder, uids in by_folder.items():
        quoted = f'"{target_folder}"' if " " in target_folder else target_folder
        client.select_folder(folder)
        for i in range(0, len(uids), chunk_size):
            chunk = uids[i:i + chunk_size]
            uid_set = ",".join(chunk)
            try:
                client._conn.uid("copy", uid_set, quoted)
                if not copy_only:
                    client._conn.uid("store", uid_set, "+FLAGS", "(\\Deleted)")
                done += len(chunk)
            except Exception as e:
                logger.error("Failed to %s chunk: %s",
                             "copy" if copy_only else "move", e)
                errors += len(chunk)
            if not _show_progress(verb, done + errors, total_items):
                cancelled = True
                break
        if not copy_only:
            try:
                client._conn.expunge()
            except Exception:
                pass
        if cancelled:
            break
    return done, errors


def move_or_copy_cross_account(src_client, dst_client,
                               items: list[tuple[str, str]],
                               target_folder: str,
                               copy_only: bool) -> tuple[int, int]:
    """Move/copy between accounts via fetch+APPEND. items: [(folder_raw, uid), ...]."""
    from tep.screens._helpers import cross_account_copy
    verb = _("Copying") if copy_only else _("Moving")
    total_items = len(items)
    chunk_size = _calc_chunk_size(total_items)
    done = 0
    errors = 0
    for i in range(0, len(items), chunk_size):
        chunk = items[i:i + chunk_size]
        for folder, uid in chunk:
            err = cross_account_copy(src_client, folder, uid,
                                     dst_client, target_folder)
            if err:
                writeln(red(f"#{uid}: {err}"))
                errors += 1
            else:
                if not copy_only:
                    src_client.delete_message(folder, uid)
                done += 1
        if not _show_progress(verb, done + errors, total_items):
            break
    return done, errors
