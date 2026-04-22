"""CLI command: tep mkdir /account/folder_name"""

import json
import sys

from tep.cli._helpers import error, resolve_account


def run(config, connections, positional, output):
    if not positional:
        error("Использование: tep mkdir /аккаунт/ИмяПапки")
        return 1

    created = 0
    errors = 0
    for path in positional:
        if not path.startswith("/"):
            error(f"Путь должен начинаться с /: {path}")
            errors += 1
            continue
        parts = path.lstrip("/").split("/", 1)
        if len(parts) < 2 or not parts[1]:
            error(f"Укажите имя папки: {path}")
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
        name = parts[1]
        # Replace / with IMAP delimiter for nested folders
        delim = client.delimiter
        if "/" in name and delim != "/":
            name = name.replace("/", delim)
        err = client.create_folder(name)
        if err:
            error(f"Ошибка создания папки «{parts[1]}»: {err}")
            errors += 1
        else:
            created += 1

    if output == "json":
        print(json.dumps({"created": created, "errors": errors},
                          ensure_ascii=False))
    else:
        print(f"Создано: {created}" + (f", ошибок: {errors}" if errors else ""))
    return 1 if errors and not created else 0
