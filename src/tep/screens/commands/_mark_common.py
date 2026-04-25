"""Shared logic for mark-* commands."""

from tep.display import writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import red


def mark_messages(ctx, args, *, field, value, verb, action, **action_kwargs):
    """Common mark implementation.
    field: 'unread' or 'flagged'. value: new value for the field.
    action: 'batch_set_seen' or 'batch_set_flagged'.
    action_kwargs: passed to the action (seen=True/False or flagged=True/False).
    """
    if not args.strip():
        return None
    from tep.screens.commands._path import parse_message_paths
    refs, rest = parse_message_paths(ctx.config, ctx.connections, args)
    if not refs:
        return None

    # Confirm for bulk operations (more than one page)
    from tep.input import confirm
    if len(refs) > 10:
        if not confirm(_("{verb} {count} messages? (y/n)").format(
                verb=verb, count=len(refs))):
            return ScreenResult.none()

    import tep.screens.actions as actions
    action_fn = getattr(actions, action)

    by_account: dict[int, list[tuple[str, str]]] = {}
    for r in refs:
        by_account.setdefault(r.account_id, []).append(
            (r.folder_raw, r.uid))

    total = 0
    for aid, items in by_account.items():
        client = ctx.get_client(aid)
        if not client:
            writeln(red(_("No connection to account {id}").format(id=aid)))
            continue
        total += action_fn(client, items, **action_kwargs)

    writeln(_("Marked as {verb}: {count}").format(verb=verb, count=total))
    if total > 10:
        from tep.input import confirm
        confirm(_("Press any key"))

    # Invalidate message cache so flags refresh
    if total and ctx.cache:
        by_folder: dict[tuple, list] = {}
        for r in refs:
            by_folder.setdefault((r.account_id, r.folder_raw), []).append(r.uid)
        for (aid, folder), uid_list in by_folder.items():
            ctx.cache.delete_messages(aid, folder, uid_list)
            # Adjust unseen count: mark-read = -N, mark-unread = +N
            if field == "unread":
                delta = len(uid_list) if value else -len(uid_list)
                ctx.cache.invalidate_folder_counts(aid, folder, delta)
            else:
                ctx.cache.invalidate_folder_counts(aid)

    if hasattr(ctx.screen, "on_messages_marked"):
        uid_set = {(r.account_id, r.folder_raw, r.uid) for r in refs}
        ctx.screen.on_messages_marked(uid_set, field, value)

    return ScreenResult.none()
