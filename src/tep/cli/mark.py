"""CLI commands: tep mark-read/mr, mark-unread/mur, mark-important/mi, mark-not-important/mni."""

import json

from tep.cli._helpers import error, resolve_uid_path


def run_seen(config, connections, positional, output, seen: bool):
    cmd_name = "mr" if seen else "mur"
    if not positional:
        error(f"Использование: tep {cmd_name} /аккаунт/#UID [...]")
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
            error(f"Нет подключения к аккаунту {account_id}")
            errors += len(uids)
            continue
        n, e = client.set_seen_batch(folder_raw, uids, seen)
        changed += n
        errors += e
    if output == "json":
        key = "marked_read" if seen else "marked_unread"
        print(json.dumps({key: changed, "errors": errors}, ensure_ascii=False))
    else:
        verb = "прочитанными" if seen else "непрочитанными"
        suffix = f", ошибок: {errors}" if errors else ""
        print(f"Помечено {verb}: {changed}{suffix}")
    return 1 if errors and not changed else 0


def run_flagged(config, connections, positional, output, flagged: bool):
    cmd_name = "mi" if flagged else "mni"
    if not positional:
        error(f"Использование: tep {cmd_name} /аккаунт/#UID [...]")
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
            error(f"Нет подключения к аккаунту {account_id}")
            errors += len(uids)
            continue
        n, e = client.set_flagged_batch(folder_raw, uids, flagged)
        changed += n
        errors += e
    if output == "json":
        key = "marked_important" if flagged else "marked_not_important"
        print(json.dumps({key: changed, "errors": errors}, ensure_ascii=False))
    else:
        verb = "важными" if flagged else "неважными"
        suffix = f", ошибок: {errors}" if errors else ""
        print(f"Помечено {verb}: {changed}{suffix}")
    return 1 if errors and not changed else 0
