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

    if hasattr(ctx.screen, "on_messages_marked"):
        uid_set = {(r.account_id, r.folder_raw, r.uid) for r in refs}
        ctx.screen.on_messages_marked(uid_set, field, value)

    return ScreenResult.none()
