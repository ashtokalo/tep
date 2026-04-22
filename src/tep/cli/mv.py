"""CLI command: tep mv <src> <dst> [src dst ...]

Move messages: tep mv /1/#12345 /1/Архив
Rename folder: tep mv /1/OldName /1/NewName
Cross-account: tep mv /1/#12345 /2/INBOX (fetch+APPEND+delete)
"""

import json

from tep.cli._helpers import error, resolve_account, resolve_folder, resolve_uid_path
from tep.i18n import _


def run(config, connections, positional, output):
    if len(positional) < 2:
        error(_("Usage: tep mv /account/#UID /account/folder\n"
              "            or tep mv /account/OldFolder /account/NewFolder"))
        return 1
    if len(positional) % 2 != 0:
        error(_("Each source must have a destination path"))
        return 1

    moved = 0
    errors = 0
    for i in range(0, len(positional), 2):
        src = positional[i]
        dst = positional[i + 1]

        if "#" in src:
            # Message move
            d, e = _move_message(config, connections, src, dst)
            moved += d
            errors += e
        else:
            # Folder rename
            d, e = _rename_folder(config, connections, src, dst)
            moved += d
            errors += e

    if output == "json":
        print(json.dumps({"moved": moved, "errors": errors},
                          ensure_ascii=False))
    else:
        print(_("Moved: {count}").format(count=moved) + (", " + _("errors: {count}").format(count=errors) if errors else ""))
    return 1 if errors and not moved else 0


def _move_message(config, connections, src, dst) -> tuple[int, int]:
    resolved = resolve_uid_path(config, connections, src)
    if not resolved:
        return 0, 1
    src_account_id, src_folder, uid = resolved

    if not dst.startswith("/"):
        error(_("Path must start with /: {path}").format(path=dst))
        return 0, 1
    dst_parts = dst.lstrip("/").split("/", 1)
    if len(dst_parts) != 2 or not dst_parts[0]:
        error(_("Invalid destination format: {path}").format(path=dst))
        return 0, 1
    dst_account_id = resolve_account(config, dst_parts[0])
    if dst_account_id is None:
        error(_("Account not found: {name}").format(name=dst_parts[0]))
        return 0, 1
    target_folder = resolve_folder(config, connections, dst_account_id, dst_parts[1])
    if target_folder is None:
        error(_("Folder not found: {name}").format(name=dst_parts[1]))
        return 0, 1

    src_client = connections.get(src_account_id)
    if not src_client:
        error(_("No connection to source account"))
        return 0, 1

    if src_account_id == dst_account_id:
        err = src_client.move_message(src_folder, uid, target_folder)
    else:
        dst_client = connections.get(dst_account_id)
        if not dst_client:
            error(_("No connection to target account"))
            return 0, 1
        from tep.screens._helpers import cross_account_copy
        err = cross_account_copy(src_client, src_folder, uid,
                                 dst_client, target_folder)
        if not err:
            src_client.delete_message(src_folder, uid)

    if err:
        error(_("Move error #{uid}: {err}").format(uid=uid, err=err))
        return 0, 1
    return 1, 0


def _rename_folder(config, connections, src, dst) -> tuple[int, int]:
    if not src.startswith("/"):
        error(_("Path must start with /: {path}").format(path=src))
        return 0, 1
    parts = src.lstrip("/").split("/", 1)
    if len(parts) < 2:
        error(_("Specify folder: {path}").format(path=src))
        return 0, 1
    account_id = resolve_account(config, parts[0])
    if account_id is None:
        error(_("Account not found: {name}").format(name=parts[0]))
        return 0, 1
    client = connections.get(account_id)
    if not client:
        error(_("No connection"))
        return 0, 1
    old_raw = resolve_folder(config, connections, account_id, parts[1])
    if not old_raw:
        error(_("Folder not found: {name}").format(name=parts[1]))
        return 0, 1

    # Parse new name
    if dst.startswith("/"):
        dst_parts = dst.lstrip("/").split("/", 1)
        if len(dst_parts) < 2:
            error(_("Specify folder name: {path}").format(path=dst))
            return 0, 1
        new_name = dst_parts[1]
    else:
        new_name = dst

    delim = client.delimiter
    if "/" in new_name and delim != "/":
        new_name = new_name.replace("/", delim)

    err = client.rename_folder(old_raw, new_name)
    if err:
        error(_("Rename error: {err}").format(err=err))
        return 0, 1
    return 1, 0
