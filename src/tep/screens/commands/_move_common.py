"""Shared logic for move/copy commands."""

from tep.display import writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import red


def run_move_or_copy(ctx, cmd: str, args: str, copy_only: bool) -> ScreenResult:
    from tep.screens.commands._path import parse_message_paths

    if not args.strip():
        return None

    # Check if first arg is a folder path (rename: move /1/Old /1/New)
    if not copy_only:
        tokens = args.strip().split()
        if tokens and tokens[0].startswith("/") and "#" not in tokens[0]:
            return _rename_folder(ctx, tokens)

    from tep.screens.commands._path import parse_message_paths
    refs, remaining = parse_message_paths(ctx.config, ctx.connections, args)

    target_path = ""
    if remaining.strip().startswith("/") or remaining.strip().startswith(".."):
        target_path = remaining.strip()

    if not refs:
        writeln(red(_("Specify messages")))
        return ScreenResult.none()

    if target_path:
        return _execute(ctx, refs, target_path, copy_only)

    # No target — show folder picker, which will return command continuation
    return _show_picker(ctx, refs, cmd, args, copy_only)


def _execute(ctx, refs, target_path: str, copy_only: bool) -> ScreenResult:
    """Execute move/copy with resolved target path."""
    from tep.services.resolve import resolve_folder_path

    # Use first message's context for relative path resolution
    first = refs[0]
    # cur_folder_name from screen context (no IMAP needed)
    cur_folder_name = getattr(ctx.screen, "folder_name", "") or first.folder_raw

    account_id, folder_raw, folder_name = resolve_folder_path(
        ctx.config, ctx.connections, target_path,
        cur_account_id=first.account_id,
        cur_folder_name=cur_folder_name,
    )
    if account_id is None:
        writeln(red(folder_raw))  # error message
        return ScreenResult.none()

    # Confirm for bulk operations
    from tep.input import confirm
    verb = _("Copy") if copy_only else _("Move")
    if len(refs) > 10:
        if not confirm(_("{verb} {count} messages to {folder}? (y/n)").format(
                verb=verb, count=len(refs), folder=folder_name)):
            return ScreenResult.none()

    # Group refs by source account
    by_src_account: dict[int, list] = {}
    for r in refs:
        by_src_account.setdefault(r.account_id, []).append(r)

    total_done = 0
    total_errors = 0
    for src_aid, account_refs in by_src_account.items():
        src_client = ctx.get_client(src_aid)
        if not src_client:
            writeln(red(_("No connection to source account")))
            total_errors += len(account_refs)
            continue

        items = [(r.folder_raw, r.uid) for r in account_refs]

        if src_aid == account_id:
            # Same account
            from tep.screens.actions import move_or_copy_same_account
            done, errors = move_or_copy_same_account(
                src_client, items, folder_raw, copy_only)
        else:
            # Cross-account
            dst_client = ctx.get_client(account_id)
            if not dst_client:
                writeln(red(_("No connection to target account")))
                total_errors += len(account_refs)
                continue
            from tep.screens.actions import move_or_copy_cross_account
            done, errors = move_or_copy_cross_account(
                src_client, dst_client, items, folder_raw, copy_only)

        total_done += done
        total_errors += errors

    verb = _("Copied") if copy_only else _("Moved")
    writeln(_("{verb} to {folder}: {count}").format(verb=verb, folder=folder_name, count=total_done) +
            (_(", errors: {count}").format(count=total_errors) if total_errors else ""))
    if total_done > 10:
        from tep.input import confirm
        confirm(_("Press any key"))

    # Invalidate caches for moved messages
    if not copy_only and total_done and ctx.cache:
        by_folder: dict[tuple, list] = {}
        for r in refs:
            by_folder.setdefault((r.account_id, r.folder_raw), []).append(r.uid)
        for (aid, folder), uid_list in by_folder.items():
            ctx.cache.delete_messages(aid, folder, uid_list)
            ctx.cache.invalidate_linked(aid, folder, uid_list)
            ctx.cache.invalidate_folder_counts(aid)

    # Notify screen
    screen = ctx.screen
    if not copy_only and total_done:
        moved_set = {(r.account_id, r.folder_raw, r.uid) for r in refs}
        if hasattr(screen, "on_messages_moved"):
            screen.on_messages_moved(moved_set)

    # Reader: navigate to next message after move
    if not copy_only and total_done and getattr(screen, "_deleted", False):
        if hasattr(screen, "_go_next_or_quit"):
            return screen._go_next_or_quit()

    return ScreenResult.none()


def _show_picker(ctx, refs, cmd, args, copy_only):
    """Show FolderPicker for target selection."""
    first = refs[0]
    folders = []
    if ctx.cache:
        cached = ctx.cache.get_folders(first.account_id)
        if cached:
            from tep.imap_client import FolderInfo
            folders = [FolderInfo(f["name"], f["raw_name"],
                                 f.get("unseen", 0), f.get("total", 0))
                       for f in cached]
    if not folders:
        client = ctx.get_client(first.account_id)
        if client:
            folders = client.get_folders()
    if not folders:
        writeln(red(_("Failed to get folder list")))
        return ScreenResult.none()

    # Build original command with full paths for continuation
    paths = " ".join(r.path for r in refs)
    orig_cmd = f"{cmd} {paths}"

    from tep.screens._helpers import FolderPicker
    return ScreenResult.push(FolderPicker(
        ctx.config, ctx.connections, first.account_id,
        folders, copy_only=copy_only,
        original_command=orig_cmd, cache=ctx.cache,
    ))


def _rename_folder(ctx, tokens: list[str]) -> ScreenResult:
    """Rename folder: move /1/OldName /1/NewName or move /1/OldName NewName."""
    from tep.utils import green

    src_path = tokens[0]
    parts = src_path.lstrip("/").split("/", 1)
    if len(parts) < 2:
        writeln(red(_("Invalid path: {path}").format(path=src_path)))
        return ScreenResult.none()

    try:
        acc_idx = int(parts[0])
    except ValueError:
        writeln(red(_("Invalid account: {value}").format(value=parts[0])))
        return ScreenResult.none()
    if acc_idx < 1 or acc_idx > len(ctx.config.accounts):
        writeln(red(_("Account not found: {id}").format(id=acc_idx)))
        return ScreenResult.none()

    account_id = ctx.config.accounts[acc_idx - 1].get("id", 0)
    folder_name = parts[1]

    client = ctx.get_client(account_id)
    if not client:
        writeln(red(_("No connection")))
        return ScreenResult.none()

    from tep.services.resolve import resolve_folder
    old_raw = resolve_folder(client, folder_name)
    if not old_raw:
        writeln(red(_("Folder not found: {name}").format(name=folder_name)))
        return ScreenResult.none()

    if len(tokens) < 2:
        writeln(red(_("Specify new name: move /1/OldName /1/NewName")))
        return ScreenResult.none()

    new_name = tokens[1]

    # If new_name is absolute (/1/NewName) — extract folder part
    if new_name.startswith("/"):
        new_parts = new_name.lstrip("/").split("/", 1)
        if len(new_parts) < 2:
            writeln(red(_("Specify folder name")))
            return ScreenResult.none()
        new_name = new_parts[1]

    # Replace / with IMAP delimiter for nested paths
    delim = client.delimiter
    if "/" in new_name and delim != "/":
        new_name = new_name.replace("/", delim)

    err = client.rename_folder(old_raw, new_name)
    if err:
        writeln(red(err))
    else:
        writeln(green(_("Folder renamed: {old} -> {new}").format(old=folder_name, new=new_name)))
        ctx.invalidate_folders(account_id)

    return ScreenResult.none()
