"""CLI commands: tep mark-read/mr, mark-unread/mur, mark-important/mi, mark-not-important/mni."""

import json

from tep.cli._helpers import error, resolve_uid_path
from tep.i18n import _


def run_seen(config, connections, positional, output, seen: bool):
    cmd_name = "mr" if seen else "mur"
    if not positional:
        error(_("Usage: tep {cmd} /account/#UID [...]").format(cmd=cmd_name))
        return 1
    by_target: dict[tuple, list[str]] = {}
    errors = 0
    for path in positional:
        resolved = resolve_uid_path(config, connections, path)
        if not resolved:
            errors += 1
            continue
        account_id, folder_raw, uid = resolved
        by_target.setdefault((account_id, folder_raw), []).append(uid)
    changed = 0
    for (account_id, folder_raw), uids in by_target.items():
        client = connections.get(account_id)
        if not client:
            error(_("No connection to account {id}").format(id=account_id))
            errors += len(uids)
            continue
        n, e = client.set_seen_batch(folder_raw, uids, seen)
        changed += n
        errors += e
    if output == "json":
        key = "marked_read" if seen else "marked_unread"
        print(json.dumps({key: changed, "errors": errors}, ensure_ascii=False))
    else:
        verb = _("as read") if seen else _("as unread")
        suffix = (", " + _("errors: {count}").format(count=errors)) if errors else ""
        print(_("Marked {verb}: {count}").format(verb=verb, count=changed) + suffix)
    return 1 if errors and not changed else 0


def run_flagged(config, connections, positional, output, flagged: bool):
    cmd_name = "mi" if flagged else "mni"
    if not positional:
        error(_("Usage: tep {cmd} /account/#UID [...]").format(cmd=cmd_name))
        return 1
    by_target: dict[tuple, list[str]] = {}
    errors = 0
    for path in positional:
        resolved = resolve_uid_path(config, connections, path)
        if not resolved:
            errors += 1
            continue
        account_id, folder_raw, uid = resolved
        by_target.setdefault((account_id, folder_raw), []).append(uid)
    changed = 0
    for (account_id, folder_raw), uids in by_target.items():
        client = connections.get(account_id)
        if not client:
            error(_("No connection to account {id}").format(id=account_id))
            errors += len(uids)
            continue
        n, e = client.set_flagged_batch(folder_raw, uids, flagged)
        changed += n
        errors += e
    if output == "json":
        key = "marked_important" if flagged else "marked_not_important"
        print(json.dumps({key: changed, "errors": errors}, ensure_ascii=False))
    else:
        verb = _("as important") if flagged else _("as not important")
        suffix = (", " + _("errors: {count}").format(count=errors)) if errors else ""
        print(_("Marked {verb}: {count}").format(verb=verb, count=changed) + suffix)
    return 1 if errors and not changed else 0
