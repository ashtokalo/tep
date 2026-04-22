"""Command: export — save messages as .eml files.

Usage: export                          — current message, default path (reader)
       export 0 3                      — messages by index, default dir
       export /1/INBOX/#123            — message by path, default dir
       export /1/INBOX/#123 ~/file.eml — message + specific file
       export ~/file.eml               — current message to specific file (reader)
"""

import os
from tep.display import writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import red


def run(ctx, cmd: str, args: str) -> ScreenResult:
    from tep.screens.commands._path import parse_message_paths

    refs, remaining = parse_message_paths(ctx.config, ctx.connections, args)
    dest = remaining.strip()

    # No message refs found — check if single arg is a file path (reader)
    if not refs and dest:
        # It's a file/dir path without message ref — use current message
        if getattr(ctx.screen, "_is_single_message", False):
            path = ctx.screen.resolve_index(0)
            if path:
                refs2, rest = parse_message_paths(ctx.config, ctx.connections, path)
                refs = refs2

    # Still no refs and no args — auto-resolve for reader
    if not refs and not args.strip():
        if getattr(ctx.screen, "_is_single_message", False):
            path = ctx.screen.resolve_index(0)
            if path:
                refs2, rest = parse_message_paths(ctx.config, ctx.connections, path)
                refs = refs2

    if not refs:
        return None  # can't determine what to export

    # Determine destination: file or directory
    if dest and (dest.endswith(".eml") or "." in os.path.basename(dest)):
        # Specific file path — single message export
        return _export_to_file(ctx, refs[0], dest)

    # Directory export (default or specified)
    save_dir = os.path.expanduser(dest or ctx.config.downloads_dir)
    try:
        os.makedirs(save_dir, exist_ok=True)
    except Exception as e:
        writeln(red(_("Error creating directory: {error}").format(error=e)))
        return ScreenResult.none()

    from tep.screens.actions import batch_export
    by_account: dict[int, list[tuple[str, str, str]]] = {}
    for r in refs:
        by_account.setdefault(r.account_id, []).append(
            (r.folder_raw, r.uid, ""))

    total = 0
    for aid, items in by_account.items():
        client = ctx.get_client(aid)
        if not client:
            writeln(red(_("No connection to account")))
            continue
        total += batch_export(client, items, save_dir)

    if total > 1:
        writeln(_("Total saved: {count}").format(count=total))
    return ScreenResult.none()


def _export_to_file(ctx, ref, dest: str) -> ScreenResult:
    """Export single message to a specific file path."""
    client = ctx.get_client(ref.account_id)
    if not client:
        writeln(red(_("No connection")))
        return ScreenResult.none()

    msg = client.fetch_message(ref.folder_raw, ref.uid)
    if not msg:
        writeln(red(_("Failed to load message #{uid}").format(uid=ref.uid)))
        return ScreenResult.none()

    path = os.path.expanduser(dest)
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "wb") as f:
            f.write(msg.as_bytes())
        writeln(_("Saved: {path}").format(path=path))
    except Exception as e:
        writeln(red(_("Error: {error}").format(error=e)))

    return ScreenResult.none()
