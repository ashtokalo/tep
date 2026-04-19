"""CLI command: tep rm <path> [path ...]"""

import json

from tep.cli._helpers import error, resolve_uid_path


def run(config, connections, positional, output):
    if not positional:
        error("Использование: tep rm аккаунт/#UID [аккаунт/#UID ...]")
        return 1
    deleted = 0
    errors = 0
    for path in positional:
        resolved = resolve_uid_path(config, connections, path)
        if not resolved:
            errors += 1
            continue
        account_id, folder_raw, uid = resolved
        client = connections.get(account_id)
        if not client:
            error("Нет подключения")
            errors += 1
            continue
        err = client.delete_message(folder_raw, uid)
        if err:
            error(f"Ошибка удаления #{uid}: {err}")
            errors += 1
        else:
            deleted += 1
    if output == "json":
        print(json.dumps({"deleted": deleted, "errors": errors}, ensure_ascii=False))
    else:
        print(f"Удалено: {deleted}" + (f", ошибок: {errors}" if errors else ""))
    return 1 if errors and not deleted else 0
