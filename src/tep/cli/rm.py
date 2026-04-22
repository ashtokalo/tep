"""CLI command: tep rm <path> [path ...]

Deletes messages (/1/INBOX/#12345) or empty folders (/1/FolderName).
"""

import json

from tep.cli._helpers import error, resolve_account, resolve_folder, resolve_uid_path
from tep.i18n import _


def run(config, connections, positional, output):
    if not positional:
        error(_("Usage: tep rm /account/#UID or /account/folder [...]"))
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
                error(_("No connection"))
                errors += 1
                continue
            err = client.delete_message(folder_raw, uid)
            if err:
                error(_("Delete error #{uid}: {err}").format(uid=uid, err=err))
                errors += 1
            else:
                deleted += 1
        else:
            # Folder deletion
            if not path.startswith("/"):
                error(_("Path must start with /: {path}").format(path=path))
                errors += 1
                continue
            parts = path.lstrip("/").split("/", 1)
            if len(parts) < 2:
                error(_("Specify folder: {path}").format(path=path))
                errors += 1
                continue
            account_id = resolve_account(config, parts[0])
            if account_id is None:
                error(_("Account not found: {name}").format(name=parts[0]))
                errors += 1
                continue
            client = connections.get(account_id)
            if not client:
                error(_("No connection"))
                errors += 1
                continue
            raw = resolve_folder(config, connections, account_id, parts[1])
            if not raw:
                error(_("Folder not found: {name}").format(name=parts[1]))
                errors += 1
                continue
            err = client.delete_folder(raw)
            if err:
                error(_("Folder deletion error '{name}': {err}").format(name=parts[1], err=err))
                errors += 1
            else:
                deleted += 1

    if output == "json":
        print(json.dumps({"deleted": deleted, "errors": errors},
                          ensure_ascii=False))
    else:
        print(_("Deleted: {count}").format(count=deleted) + (", " + _("errors: {count}").format(count=errors) if errors else ""))
    return 1 if errors and not deleted else 0
