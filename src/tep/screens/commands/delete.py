"""Command: delete — delete messages or empty folders.

Usage: delete /1/INBOX/#12345 /1/INBOX/#12346  — delete messages
       delete /1/OldFolder                     — delete empty folder
In screens with indices: delete 0 3 (resolved to paths by dispatcher)
"""

from tep.display import writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import red


def run(ctx, cmd: str, args: str) -> ScreenResult:
    from tep.input import confirm

    if not args.strip():
        return None

    # Check if any arg is a folder path (has / but no #)
    tokens = args.strip().split()
    folder_paths = [t for t in tokens if t.startswith("/") and "#" not in t]
    if folder_paths:
        return _delete_folders(ctx, folder_paths)

    # Otherwise — delete messages
    from tep.screens.commands._path import parse_message_paths
    refs, rest = parse_message_paths(ctx.config, ctx.connections, args)
    if not refs:
        return None

    # Confirm
    if len(refs) == 1:
        msg = _('Delete #{uid}? (y/n)').format(uid=refs[0].uid)
    else:
        msg = _("Delete {count} messages? (y/n)").format(count=len(refs))
    if not confirm(msg):
        return ScreenResult.none()

    # Group by (account_id, folder) for batch operations
    from tep.screens.actions import batch_delete
    by_account: dict[int, list[tuple[str, str]]] = {}
    for ref in refs:
        by_account.setdefault(ref.account_id, []).append(
            (ref.folder_raw, ref.uid))

    total_deleted = 0
    total_errors = 0
    for aid, items in by_account.items():
        client = ctx.get_client(aid)
        if not client:
            writeln(red(_("No connection to account {id}").format(id=aid)))
            total_errors += len(items)
            continue
        d, e = batch_delete(client, items)
        total_deleted += d
        total_errors += e

    writeln(_("Deleted: {count}").format(count=total_deleted) +
            (_(", errors: {count}").format(count=total_errors) if total_errors else ""))
    if total_deleted > 10:
        confirm(_("Press any key"))

    # Invalidate caches for deleted messages
    if total_deleted and ctx.cache:
        by_folder: dict[tuple, list] = {}
        for r in refs:
            by_folder.setdefault((r.account_id, r.folder_raw), []).append(r.uid)
        for (aid, folder), uid_list in by_folder.items():
            ctx.cache.delete_messages(aid, folder, uid_list)
            ctx.cache.invalidate_linked(aid, folder, uid_list)
        # Reset folder counts TTL (exact counts refreshed by bg sync)
        aids = {r.account_id for r in refs}
        for aid in aids:
            ctx.cache.invalidate_folder_counts(aid)

    # Notify screen to update its state
    screen = ctx.screen
    if total_deleted and hasattr(screen, "on_messages_deleted"):
        deleted_uids = {(r.account_id, r.folder_raw, r.uid) for r in refs}
        screen.on_messages_deleted(deleted_uids)

    # Reader: navigate to next message after delete
    if total_deleted and getattr(screen, "_deleted", False):
        if hasattr(screen, "_go_next_or_quit"):
            return screen._go_next_or_quit()

    return ScreenResult.none()


def _delete_folders(ctx, folder_paths: list[str]) -> ScreenResult:
    """Delete empty folders by absolute path."""
    from tep.input import confirm
    from tep.utils import green

    for path in folder_paths:
        parts = path.lstrip("/").split("/", 1)
        if len(parts) < 2:
            writeln(red(_("Invalid path: {path}").format(path=path)))
            continue
        try:
            acc_idx = int(parts[0])
        except ValueError:
            writeln(red(_("Invalid account: {value}").format(value=parts[0])))
            continue
        if acc_idx < 1 or acc_idx > len(ctx.config.accounts):
            writeln(red(_("Account not found: {id}").format(id=acc_idx)))
            continue

        account_id = ctx.config.accounts[acc_idx - 1].get("id", 0)
        folder_name = parts[1]

        client = ctx.get_client(account_id)
        if not client:
            writeln(red(_("No connection")))
            continue

        # Resolve folder name to raw name
        from tep.services.resolve import resolve_folder
        raw = resolve_folder(client, folder_name)
        if not raw:
            writeln(red(_("Folder not found: {name}").format(name=folder_name)))
            continue

        if not confirm(_('Delete folder "{name}"? (y/n)').format(name=folder_name)):
            continue

        err = client.delete_folder(raw)
        if err:
            writeln(red(err))
            confirm(_("Press any key"))
        else:
            writeln(green(_('Folder "{name}" deleted.').format(name=folder_name)))
            ctx.invalidate_folders(account_id)

    return ScreenResult.none()
