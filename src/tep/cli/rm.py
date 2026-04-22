"""CLI command: tep rm <path> [path ...]

Deletes messages (/1/INBOX/#12345) or empty folders (/1/FolderName).
"""

import json

from tep.cli._helpers import error, resolve_account, resolve_folder, resolve_uid_path


def run(config, connections, positional, output):
    if not positional:
        error("Использование: tep rm /аккаунт/#UID или /аккаунт/папка [...]")
        return 1

    deleted = 0
    errors = 0
    for path in positional:
        if "#" in path:
            # Message deletion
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
        else:
            # Folder deletion
            if not path.startswith("/"):
                error(f"Путь должен начинаться с /: {path}")
                errors += 1
                continue
            parts = path.lstrip("/").split("/", 1)
            if len(parts) < 2:
                error(f"Укажите папку: {path}")
                errors += 1
                continue
            account_id = resolve_account(config, parts[0])
            if account_id is None:
                error(f"Аккаунт не найден: {parts[0]}")
                errors += 1
                continue
            client = connections.get(account_id)
            if not client:
                error("Нет подключения")
                errors += 1
                continue
            raw = resolve_folder(config, connections, account_id, parts[1])
            if not raw:
                error(f"Папка не найдена: {parts[1]}")
                errors += 1
                continue
            err = client.delete_folder(raw)
            if err:
                error(f"Ошибка удаления папки «{parts[1]}»: {err}")
                errors += 1
            else:
                deleted += 1

    if output == "json":
        print(json.dumps({"deleted": deleted, "errors": errors},
                          ensure_ascii=False))
    else:
        print(f"Удалено: {deleted}" + (f", ошибок: {errors}" if errors else ""))
    return 1 if errors and not deleted else 0
