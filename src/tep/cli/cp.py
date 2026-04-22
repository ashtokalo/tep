"""CLI command: tep cp <src> <dst> [src dst ...]"""

import json

from tep.cli._helpers import error, resolve_account, resolve_folder, resolve_uid_path
from tep.i18n import _


def run(config, connections, positional, output):
    if len(positional) < 2:
        error(_("Usage: tep cp /account/UID /account/folder [...]"))
        return 1
    if len(positional) % 2 != 0:
        error(_("Each message must have a destination folder"))
        return 1
    copied = 0
    errors = 0
    for i in range(0, len(positional), 2):
        src = positional[i]
        dst = positional[i + 1]
        resolved = resolve_uid_path(config, connections, src)
        if not resolved:
            errors += 1
            continue
        src_account_id, src_folder, uid = resolved
        if not dst.startswith("/"):
            error(_("Path must start with /: {path}").format(path=dst))
            errors += 1
            continue
        dst_parts = dst.lstrip("/").split("/", 1)
        if len(dst_parts) != 2 or not dst_parts[0]:
            error(_("Invalid destination format: {path}").format(path=dst))
            errors += 1
            continue
        dst_account_id = resolve_account(config, dst_parts[0])
        if dst_account_id is None:
            error(_("Account not found: {name}").format(name=dst_parts[0]))
            errors += 1
            continue
        if src_account_id != dst_account_id:
            error(_("Cross-account copy is not supported"))
            errors += 1
            continue
        target_folder = resolve_folder(config, connections, dst_account_id, dst_parts[1])
        if target_folder is None:
            error(_("Folder not found: {name}").format(name=dst_parts[1]))
            errors += 1
            continue
        client = connections.get(src_account_id)
        if not client:
            error(_("No connection"))
            errors += 1
            continue
        err = client.copy_message(src_folder, uid, target_folder)
        if err:
            error(_("Copy error #{uid}: {err}").format(uid=uid, err=err))
            errors += 1
        else:
            copied += 1
    if output == "json":
        print(json.dumps({"copied": copied, "errors": errors}, ensure_ascii=False))
    else:
        print(_("Copied: {count}").format(count=copied) + (", " + _("errors: {count}").format(count=errors) if errors else ""))
    return 1 if errors and not copied else 0
