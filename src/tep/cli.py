"""Command-line interface for non-interactive one-shot operations.

All paths are absolute and start with '/'.

Usage:
  tep ls                           — list accounts
  tep ls /1                        — list folders of account 1
  tep ls /1/Входящие               — list messages in Inbox
  tep ls /0                        — new messages from all accounts
  tep cat /1/Входящие/0            — show first message (by page index)
  tep cat /1/#12345                — show message by IMAP UID
  tep rm /1/#12345                 — delete message by UID
  tep rm /1/#12345 /1/#12346       — delete multiple
  tep export /1/#12345 out.eml     — save message as .eml
  tep export /1/#12345/* ./dir     — save all attachments
  tep export /1/#12345/*.pdf ./dir — save matching attachments

Options:
  --page N         page number (default: 1)
  --page-size N    items per page (default: 10)
  --output text|json  output format (default: text)
"""

import fnmatch
import json
import os
import sys

from tep.config import Config
from tep.imap_client import ImapClient, MessageInfo
from tep.mime_handler import parse_message


def run_cli_discover(args: list[str], fmt: str = "text") -> int:
    """Run discover command: tep discover <email>"""
    if not args or "@" not in args[0]:
        print("Использование: tep discover <email>", file=sys.stderr)
        return 1

    email = args[0]
    from tep.services.discover import discover
    result = discover(email)

    if fmt == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"IMAP:  {result['imap_server'] or ''}:{result['imap_port'] or ''}")
        print(f"SMTP:  {result['smtp_server'] or ''}:{result['smtp_port'] or ''}")
        print(f"MX:    {result['mx_server'] or ''}")
    return 0


def run_cli(args: list[str], config: Config, fmt: str = "text"):
    """Entry point for CLI mode."""
    if not args:
        _error("Использование: tep ls|cat|rm|mv|cp|export|search|grep [путь] [опции]")
        return 1

    cmd = args[0]
    rest = args[1:]

    # Parse command-specific options
    page = 1
    page_size = 10
    preview = False
    output = fmt
    positional = []

    i = 0
    while i < len(rest):
        if rest[i] == "--page" and i + 1 < len(rest):
            page = int(rest[i + 1])
            i += 2
        elif rest[i] == "--page-size" and i + 1 < len(rest):
            page_size = int(rest[i + 1])
            i += 2
        elif rest[i] == "--preview":
            preview = True
            i += 1
        elif rest[i].startswith("--"):
            _error(f"Неизвестный параметр: {rest[i]}")
            return 1
        else:
            positional.append(rest[i])
            i += 1

    connections = _connect_all(config)
    try:
        if cmd == "ls":
            return _cmd_ls(config, connections, positional, page, page_size, output, preview)
        elif cmd == "cat":
            return _cmd_cat(config, connections, positional, output)
        elif cmd == "rm":
            return _cmd_rm(config, connections, positional, output)
        elif cmd == "mv":
            return _cmd_mv(config, connections, positional, output)
        elif cmd == "cp":
            return _cmd_cp(config, connections, positional, output)
        elif cmd == "export":
            return _cmd_export(config, connections, positional)
        elif cmd == "grep":
            return _cmd_grep(config, connections, positional, page, page_size, output, preview)
        elif cmd == "search":
            return _cmd_search(config, connections, positional, page, page_size, output, preview)
        elif cmd in ("mark-read", "mr"):
            return _cmd_mark_seen(config, connections, positional, output, seen=True)
        elif cmd in ("mark-unread", "mur"):
            return _cmd_mark_seen(config, connections, positional, output, seen=False)
        elif cmd in ("mark-important", "mi"):
            return _cmd_mark_flagged(config, connections, positional, output, flagged=True)
        elif cmd in ("mark-not-important", "mni"):
            return _cmd_mark_flagged(config, connections, positional, output, flagged=False)
        else:
            _error(f"Неизвестная команда: {cmd}")
            return 1
    finally:
        for c in connections.values():
            c.disconnect()


def _account_index(config: Config, account_id: int) -> int:
    """Return 1-based index of the account, or 0 if not found."""
    for i, acc in enumerate(config.accounts):
        if acc.get("id") == account_id:
            return i + 1
    return 0


def _account_path(config: Config, account_id: int) -> str:
    return f"/{_account_index(config, account_id)}"


def _folder_name_for(client: ImapClient | None, folder_raw: str) -> str:
    """Return the human-readable folder name for a raw IMAP name."""
    if not client:
        return folder_raw
    try:
        for f in client.get_folders():
            if f.raw_name == folder_raw:
                return f.name
    except Exception:
        pass
    return folder_raw


def _folder_path(config: Config, client: ImapClient | None, account_id: int,
                 folder_raw: str) -> str:
    return f"{_account_path(config, account_id)}/{_folder_name_for(client, folder_raw)}"


def _message_path(config: Config, client: ImapClient | None, account_id: int,
                  folder_raw: str, uid) -> str:
    return f"{_folder_path(config, client, account_id, folder_raw)}/#{uid}"


def _connect_all(config: Config) -> dict[int, ImapClient]:
    connections = {}
    for acc in config.accounts:
        aid = acc.get("id", 0)
        client = ImapClient()
        err = client.connect(
            acc["imap_server"], int(acc.get("imap_port", 993)),
            acc["login"], acc["password"],
        )
        if not err:
            connections[aid] = client
        else:
            print(f"Ошибка подключения к {acc.get('name', '?')}: {err}", file=sys.stderr)
    return connections


def _resolve_path(config: Config, connections: dict, path_str: str):
    """Parse absolute path like '/1/Входящие/0' or '/1/#12345' into components.

    Returns (account_id, folder_raw, msg_identifier).
    Path must start with '/'. If second segment starts with # — it's a UID.
    """
    if not path_str:
        return None, None, None

    if not path_str.startswith("/"):
        _error(f"Путь должен начинаться с /: {path_str}")
        return None, None, None

    parts = path_str.lstrip("/").split("/", 2)
    if not parts or not parts[0]:
        return None, None, None

    account_id = _resolve_account(config, parts[0])
    if account_id is None:
        _error(f"Аккаунт не найден: {parts[0]}")
        return None, None, None

    if len(parts) < 2:
        return account_id, None, None

    # #UID syntax: /1/#12345
    if parts[1].startswith("#"):
        uid = parts[1][1:]  # strip #
        return account_id, None, uid

    folder_raw = _resolve_folder(config, connections, account_id, parts[1])
    if folder_raw is None:
        _error(f"Папка не найдена: {parts[1]}")
        return None, None, None

    if len(parts) < 3:
        return account_id, folder_raw, None

    # /1/Входящие/#12345 or /1/Входящие/0 (page index)
    msg_id = parts[2]
    if msg_id.startswith("#"):
        return account_id, folder_raw, msg_id[1:]

    return account_id, folder_raw, msg_id


def _resolve_account(config: Config, name_or_idx: str) -> int | None:
    from tep.services.resolve import resolve_account
    return resolve_account(config, name_or_idx)


def _resolve_folder(config: Config, connections: dict, account_id: int,
                    name_or_idx: str) -> str | None:
    client = connections.get(account_id)
    if not client:
        return None
    from tep.services.resolve import resolve_folder
    return resolve_folder(client, name_or_idx)


def _resolve_message(connections: dict, account_id: int, folder_raw: str,
                     identifier: str, page: int, page_size: int) -> str | None:
    """Resolve message identifier to UID. Can be page index or UID directly."""
    client = connections.get(account_id)
    if not client:
        return None

    identifier = identifier.strip()

    # Try as page index (0-9)
    try:
        idx = int(identifier)
        if 0 <= idx < page_size:
            uids = client.get_message_uids(folder_raw)
            start = (page - 1) * page_size
            if start + idx < len(uids):
                return uids[start + idx].decode()
        # If number is large, treat as UID
        if idx > page_size:
            return identifier
        return None
    except ValueError:
        pass

    # Treat as UID string
    return identifier


# --- Commands ---

def _cmd_ls(config, connections, positional, page, page_size, output, preview=False):
    """List accounts, folders, or messages."""
    if not positional:
        return _ls_accounts(config, connections, output)

    account_id, folder_raw, _ = _resolve_path(config, connections, positional[0])
    if account_id is None:
        return 1

    if account_id == 0:
        return _ls_new_messages(config, connections, page, page_size, output, preview)

    if folder_raw is None:
        return _ls_folders(config, connections, account_id, output)

    return _ls_messages(config, connections, account_id, folder_raw, page, page_size, output, preview)


def _ls_accounts(config, connections, output):
    items = []
    for i, acc in enumerate(config.accounts):
        aid = acc.get("id", 0)
        unseen = 0
        if aid in connections:
            unseen = connections[aid].get_unseen_count("INBOX")
        items.append({
            "path": f"/{i + 1}",
            "index": i + 1,
            "id": aid,
            "name": acc.get("name", acc.get("login", "?")),
            "unseen": unseen,
        })

    if output == "json":
        print(json.dumps(items, ensure_ascii=False, indent=2))
    else:
        print(f"/0 Новые письма - {sum(a['unseen'] for a in items)}")
        for a in items:
            unseen_s = f" - {a['unseen']} новых" if a["unseen"] else ""
            print(f"{a['path']} {a['name']}{unseen_s}")
    return 0


def _ls_folders(config, connections, account_id, output):
    client = connections.get(account_id)
    if not client:
        _error("Нет подключения к аккаунту")
        return 1
    folders = client.get_folders()
    acc_path = _account_path(config, account_id)
    items = []
    for i, f in enumerate(folders):
        items.append({
            "path": f"{acc_path}/{f.name}",
            "index": i,
            "name": f.name,
            "raw_name": f.raw_name,
            "unseen": f.unseen,
            "total": f.total,
        })

    if output == "json":
        print(json.dumps(items, ensure_ascii=False, indent=2))
    else:
        for f in items:
            unseen_s = f" - {f['unseen']} новых" if f["unseen"] else ""
            print(f"{f['path']}{unseen_s}")
    return 0


def _ls_messages(config, connections, account_id, folder_raw, page, page_size, output,
                  preview=False):
    client = connections.get(account_id)
    if not client:
        _error("Нет подключения")
        return 1

    uids = client.get_message_uids(folder_raw)
    total = len(uids)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    page_uids = uids[start:start + page_size]

    if not page_uids:
        if output == "json":
            print(json.dumps({"messages": [], "total": total, "page": page, "total_pages": total_pages}, ensure_ascii=False))
        else:
            print("(нет писем)")
        return 0

    messages = client.fetch_headers(folder_raw, page_uids)

    # Fetch extra info (preview + attachments + priority)
    extra = {}
    if messages:
        extra = client.fetch_extra_info(folder_raw, page_uids, with_preview=preview)
        for m in messages:
            if extra.get(m.uid, {}).get("high_priority"):
                m.flagged = True

    folder_path = _folder_path(config, client, account_id, folder_raw)

    if output == "json":
        items = []
        for i, m in enumerate(messages):
            info = extra.get(m.uid, {})
            item = {
                "path": f"{folder_path}/#{m.uid}",
                "index": i,
                "uid": f"#{m.uid}",
                "sender": m.sender,
                "subject": m.subject,
                "date": m.date,
                "unread": m.unread,
                "flagged": m.flagged,
                "has_attachments": info.get("has_attachments", False),
            }
            if preview:
                item["preview"] = info.get("preview", "")
            items.append(item)
        print(json.dumps({"messages": items, "total": total, "page": page,
                          "total_pages": total_pages}, ensure_ascii=False, indent=2))
    else:
        from tep.utils import format_date_list, sanitize
        print(f"Страница {page} из {total_pages} (всего {total})")
        for i, m in enumerate(messages):
            info = extra.get(m.uid, {})
            mark = "*" if m.unread else " "
            flag = "!" if m.flagged else ""
            attach = "@ " if info.get("has_attachments") else ""
            date_s = format_date_list(m.date)
            print(f"{folder_path}/#{m.uid}{mark}{flag}{sanitize(m.subject)}")
            print(f"   {attach}{date_s}  {sanitize(m.sender)}")
            if preview and info.get("preview"):
                print(f"     {sanitize(info['preview'])[:120]}")
    return 0


def _ls_new_messages(config, connections, page, page_size, output, preview=False):
    all_msgs = []
    for acc in config.accounts:
        aid = acc.get("id", 0)
        aname = acc.get("name", acc.get("login", "?"))
        if aid in connections:
            client = connections[aid]
            try:
                uids = client.search_unseen("INBOX")
                if uids:
                    msgs = client.fetch_headers("INBOX", uids)
                    extra = {}
                    if msgs:
                        extra = client.fetch_extra_info("INBOX", uids, with_preview=preview)
                    for m in msgs:
                        info = extra.get(m.uid, {})
                        all_msgs.append((m, aid, aname, info))
            except Exception:
                pass

    all_msgs.sort(key=lambda x: x[0].date, reverse=True)
    total = len(all_msgs)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    page_msgs = all_msgs[start:start + page_size]

    if output == "json":
        items = []
        for i, (m, aid, aname, info) in enumerate(page_msgs):
            client = connections.get(aid)
            path = _message_path(config, client, aid, "INBOX", m.uid)
            item = {
                "path": path,
                "index": i,
                "uid": f"#{m.uid}",
                "account_id": aid,
                "account_name": aname,
                "sender": m.sender,
                "subject": m.subject,
                "date": m.date,
                "has_attachments": info.get("has_attachments", False),
            }
            if preview:
                item["preview"] = info.get("preview", "")
            items.append(item)
        print(json.dumps({"messages": items, "total": total, "page": page,
                          "total_pages": total_pages}, ensure_ascii=False, indent=2))
    else:
        from tep.utils import format_date_list, sanitize
        print(f"Новые письма: {total} (стр. {page} из {total_pages})")
        for i, (m, aid, aname, info) in enumerate(page_msgs):
            client = connections.get(aid)
            path = _message_path(config, client, aid, "INBOX", m.uid)
            attach = "@ " if info.get("has_attachments") else ""
            print(f"{path}*{sanitize(m.subject)}")
            print(f"   {attach}{format_date_list(m.date)}  {sanitize(m.sender)}  [{aname}]")
            if preview and info.get("preview"):
                print(f"     {sanitize(info['preview'])[:120]}")
    return 0


def _resolve_uid_path(config, connections, path):
    """Parse message path: 1/#UID or 1/Folder/#UID or 1/Folder/index.
    Returns (account_id, folder_raw_or_None, uid) or None on error."""
    account_id, folder_raw, identifier = _resolve_path(config, connections, path)
    if account_id is None:
        return None

    if folder_raw is None and identifier:
        # 1/#UID — UID without folder, need to find it
        client = connections.get(account_id)
        if not client:
            _error("Нет подключения")
            return None
        folder_raw = _find_message_folder(client, identifier)
        if not folder_raw:
            _error(f"Письмо #{identifier} не найдено")
            return None
        return account_id, folder_raw, identifier

    if folder_raw and identifier:
        # 1/Folder/#UID or 1/Folder/index
        uid = _resolve_message(connections, account_id, folder_raw, identifier, 1, 10)
        if not uid:
            _error(f"Письмо не найдено: {identifier}")
            return None
        return account_id, folder_raw, uid

    _error("Укажите письмо: аккаунт/#UID или аккаунт/папка/номер")
    return None


def _cmd_cat(config, connections, positional, output):
    """Show a message."""
    if not positional:
        _error("Использование: tep cat аккаунт/#UID или tep cat аккаунт/папка/номер")
        return 1

    resolved = _resolve_uid_path(config, connections, positional[0])
    if not resolved:
        return 1
    account_id, folder_raw, uid = resolved

    client = connections.get(account_id)
    if not client:
        _error("Нет подключения")
        return 1

    msg = client.fetch_message(folder_raw, uid)
    if not msg:
        _error(f"Не удалось загрузить письмо #{uid}")
        return 1

    parsed = parse_message(msg)
    msg_path = _message_path(config, client, account_id, folder_raw, uid)

    if output == "json":
        data = {
            "path": msg_path,
            "uid": f"#{uid}",
            "from": parsed.from_addr,
            "to": parsed.to_addr,
            "cc": parsed.cc_addr,
            "date": parsed.date,
            "subject": parsed.subject,
            "body": parsed.text_body,
            "attachments": [
                {
                    "path": f"{msg_path}/{a.filename}",
                    "filename": a.filename,
                    "content_type": a.content_type,
                    "size": a.size,
                }
                for a in parsed.attachments
            ],
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        from tep.utils import sanitize, format_date_full
        print(f"Путь: {msg_path}")
        print(f"От: {sanitize(parsed.from_addr)}")
        print(f"Кому: {sanitize(parsed.to_addr)}")
        if parsed.cc_addr:
            print(f"Копия: {sanitize(parsed.cc_addr)}")
        print(f"Дата: {format_date_full(parsed.date)}")
        print(f"Тема: {sanitize(parsed.subject)}")
        print()
        print(parsed.text_body or "(пустое письмо)")
        if parsed.attachments:
            print()
            print("--- Вложения ---")
            for a in parsed.attachments:
                from tep.utils import format_size
                print(f"  {msg_path}/{a.filename} ({format_size(a.size)}, {a.content_type})")
    return 0


def _cmd_rm(config, connections, positional, output):
    """Delete messages: tep rm ACC/#UID [ACC/#UID ...]"""
    if not positional:
        _error("Использование: tep rm аккаунт/#UID [аккаунт/#UID ...]")
        return 1

    deleted = 0
    errors = 0
    for path in positional:
        resolved = _resolve_uid_path(config, connections, path)
        if not resolved:
            errors += 1
            continue
        account_id, folder_raw, uid = resolved

        client = connections.get(account_id)
        if not client:
            _error(f"Нет подключения")
            errors += 1
            continue

        err = client.delete_message(folder_raw, uid)
        if err:
            _error(f"Ошибка удаления #{uid}: {err}")
            errors += 1
        else:
            deleted += 1

    if output == "json":
        print(json.dumps({"deleted": deleted, "errors": errors}, ensure_ascii=False))
    else:
        print(f"Удалено: {deleted}" + (f", ошибок: {errors}" if errors else ""))
    return 1 if errors and not deleted else 0


def _cmd_mark_seen(config, connections, positional, output, seen: bool):
    """Mark messages as read/unread: tep mr/mur /ACC/#UID [...]"""
    cmd_name = "mr" if seen else "mur"
    if not positional:
        _error(f"Использование: tep {cmd_name} /аккаунт/#UID [...]")
        return 1

    # Group UIDs by (account_id, folder_raw) for batch operations
    by_target: dict[tuple, list[str]] = {}
    errors = 0
    for path in positional:
        resolved = _resolve_uid_path(config, connections, path)
        if not resolved:
            errors += 1
            continue
        account_id, folder_raw, uid = resolved
        by_target.setdefault((account_id, folder_raw), []).append(uid)

    changed = 0
    for (account_id, folder_raw), uids in by_target.items():
        client = connections.get(account_id)
        if not client:
            _error(f"Нет подключения к аккаунту {account_id}")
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


def _cmd_mark_flagged(config, connections, positional, output, flagged: bool):
    """Mark messages as important/not important: tep mi/mni /ACC/#UID [...]"""
    cmd_name = "mi" if flagged else "mni"
    if not positional:
        _error(f"Использование: tep {cmd_name} /аккаунт/#UID [...]")
        return 1

    by_target: dict[tuple, list[str]] = {}
    errors = 0
    for path in positional:
        resolved = _resolve_uid_path(config, connections, path)
        if not resolved:
            errors += 1
            continue
        account_id, folder_raw, uid = resolved
        by_target.setdefault((account_id, folder_raw), []).append(uid)

    changed = 0
    for (account_id, folder_raw), uids in by_target.items():
        client = connections.get(account_id)
        if not client:
            _error(f"Нет подключения к аккаунту {account_id}")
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


def _cmd_mv(config, connections, positional, output):
    """Move messages: tep mv ACC/UID ACC/FOLDER [ACC/UID ACC/FOLDER ...]"""
    if len(positional) < 2:
        _error("Использование: tep mv /аккаунт/UID /аккаунт/папка [...]")
        return 1

    if len(positional) % 2 != 0:
        _error("Каждому письму должна соответствовать папка назначения")
        return 1

    moved = 0
    errors = 0

    for i in range(0, len(positional), 2):
        src = positional[i]
        dst = positional[i + 1]

        # Parse source: ACC/#UID
        resolved = _resolve_uid_path(config, connections, src)
        if not resolved:
            errors += 1
            continue
        src_account_id, src_folder, uid = resolved

        # Parse destination: /ACC/FOLDER
        if not dst.startswith("/"):
            _error(f"Путь должен начинаться с /: {dst}")
            errors += 1
            continue
        dst_parts = dst.lstrip("/").split("/", 1)
        if len(dst_parts) != 2 or not dst_parts[0]:
            _error(f"Неверный формат назначения: {dst}. Ожидается: /аккаунт/папка")
            errors += 1
            continue

        dst_account_id = _resolve_account(config, dst_parts[0])
        if dst_account_id is None:
            _error(f"Аккаунт не найден: {dst_parts[0]}")
            errors += 1
            continue

        if src_account_id != dst_account_id:
            _error(f"Перемещение между аккаунтами не поддерживается")
            errors += 1
            continue

        target_folder = _resolve_folder(config, connections, dst_account_id, dst_parts[1])
        if target_folder is None:
            _error(f"Папка не найдена: {dst_parts[1]}")
            errors += 1
            continue

        client = connections.get(src_account_id)
        if not client:
            _error("Нет подключения")
            errors += 1
            continue

        err = client.move_message(src_folder, uid, target_folder)
        if err:
            _error(f"Ошибка перемещения #{uid}: {err}")
            errors += 1
        else:
            moved += 1

    if output == "json":
        print(json.dumps({"moved": moved, "errors": errors}, ensure_ascii=False))
    else:
        print(f"Перемещено: {moved}" + (f", ошибок: {errors}" if errors else ""))
    return 1 if errors and not moved else 0


def _cmd_cp(config, connections, positional, output):
    """Copy messages: tep cp /ACC/#UID /ACC/FOLDER [/ACC/#UID /ACC/FOLDER ...]"""
    if len(positional) < 2:
        _error("Использование: tep cp /аккаунт/UID /аккаунт/папка [...]")
        return 1

    if len(positional) % 2 != 0:
        _error("Каждому письму должна соответствовать папка назначения")
        return 1

    copied = 0
    errors = 0

    for i in range(0, len(positional), 2):
        src = positional[i]
        dst = positional[i + 1]

        resolved = _resolve_uid_path(config, connections, src)
        if not resolved:
            errors += 1
            continue
        src_account_id, src_folder, uid = resolved

        if not dst.startswith("/"):
            _error(f"Путь должен начинаться с /: {dst}")
            errors += 1
            continue
        dst_parts = dst.lstrip("/").split("/", 1)
        if len(dst_parts) != 2 or not dst_parts[0]:
            _error(f"Неверный формат назначения: {dst}. Ожидается: /аккаунт/папка")
            errors += 1
            continue

        dst_account_id = _resolve_account(config, dst_parts[0])
        if dst_account_id is None:
            _error(f"Аккаунт не найден: {dst_parts[0]}")
            errors += 1
            continue

        if src_account_id != dst_account_id:
            _error(f"Копирование между аккаунтами не поддерживается")
            errors += 1
            continue

        target_folder = _resolve_folder(config, connections, dst_account_id, dst_parts[1])
        if target_folder is None:
            _error(f"Папка не найдена: {dst_parts[1]}")
            errors += 1
            continue

        client = connections.get(src_account_id)
        if not client:
            _error("Нет подключения")
            errors += 1
            continue

        err = client.copy_message(src_folder, uid, target_folder)
        if err:
            _error(f"Ошибка копирования #{uid}: {err}")
            errors += 1
        else:
            copied += 1

    if output == "json":
        print(json.dumps({"copied": copied, "errors": errors}, ensure_ascii=False))
    else:
        print(f"Скопировано: {copied}" + (f", ошибок: {errors}" if errors else ""))
    return 1 if errors and not copied else 0


def _find_message_folder(client: ImapClient, uid: str) -> str | None:
    from tep.services.resolve import find_message_folder
    return find_message_folder(client, uid)


def _cmd_export(config, connections, positional):
    """Export message or attachments to disk."""
    if not positional:
        _error("Использование: tep export /аккаунт/папка/#UID [имя]\n"
               "             или tep export /аккаунт/папка/#UID/маска [путь]")
        return 1

    path = positional[0]
    dest = positional[1] if len(positional) > 1 else ""

    # Detect attachment selector at the end of the path:
    #   /N/folder/#UID/*.pdf   — wildcard mask
    #   /N/folder/#UID/file.pdf — exact filename
    # An attachment selector is the last segment if it doesn't start with '#'
    # and a '#UID' segment appears earlier in the path.
    parts = path.split("/")
    att_mask = None
    if len(parts) >= 4 and not parts[-1].startswith("#"):
        # Look for a '#UID' segment earlier
        if any(p.startswith("#") for p in parts[:-1]):
            att_mask = parts[-1]
            path = "/".join(parts[:-1])

    # Resolve message
    resolved = _resolve_uid_path(config, connections, path)
    if not resolved:
        return 1
    account_id, folder_raw, uid = resolved

    client = connections.get(account_id)
    if not client:
        _error("Нет подключения")
        return 1

    msg = client.fetch_message(folder_raw, uid)
    if not msg:
        _error(f"Не удалось загрузить письмо #{uid}")
        return 1

    if att_mask:
        # Save attachments
        parsed = parse_message(msg)
        save_dir = dest or "."
        os.makedirs(save_dir, exist_ok=True)
        saved = 0
        for att in parsed.attachments:
            if fnmatch.fnmatch(att.filename.lower(), att_mask.lower()):
                filepath = os.path.join(save_dir, att.filename)
                with open(filepath, "wb") as f:
                    f.write(att.data)
                print(f"Сохранено: {filepath} ({len(att.data)} байт)")
                saved += 1
        if not saved:
            _error(f"Нет вложений, подходящих под маску: {att_mask}")
            return 1
        return 0
    else:
        # Save message as .eml
        if not dest:
            from tep.utils import message_eml_filename
            parsed = parse_message(msg)
            dest = message_eml_filename(uid, parsed.subject)
        if not dest.endswith(".eml") and "." not in dest.rsplit("/", 1)[-1]:
            dest += ".eml"

        with open(dest, "wb") as f:
            f.write(msg.as_bytes())
        print(f"Сохранено: {dest} ({len(msg.as_bytes())} байт)")
        return 0


def _cmd_grep(config, connections, positional, page, page_size, output, preview):
    """Client-side regex search: tep grep "regex" [/account/folder]"""
    return _run_search(config, connections, positional, page, page_size, output,
                       imap_only=False, cmd_name="grep")


def _cmd_search(config, connections, positional, page, page_size, output, preview):
    """Server-side IMAP TEXT search: tep search "text" [/account/folder]"""
    return _run_search(config, connections, positional, page, page_size, output,
                       imap_only=True, cmd_name="search")


def _run_search(config, connections, positional, page, page_size, output,
                imap_only: bool, cmd_name: str):
    """Shared implementation for grep (regex) and search (IMAP TEXT)."""
    if not positional:
        _error(f'Использование: tep {cmd_name} "текст" [/аккаунт[/папка]]')
        return 1

    import hashlib
    import re as _re

    query = positional[0]
    scope = positional[1] if len(positional) > 1 else None

    # Build search scope: list of (account_id, folder_raw, account_name)
    targets = []
    if scope:
        if not scope.startswith("/"):
            _error(f"Путь должен начинаться с /: {scope}")
            return 1
        parts = scope.lstrip("/").split("/", 1)
        if not parts or not parts[0]:
            _error("Не указан аккаунт")
            return 1
        account_id = _resolve_account(config, parts[0])
        if account_id is None:
            _error(f"Аккаунт не найден: {parts[0]}")
            return 1
        acc = config.get_account(account_id)
        aname = acc.get("name", "?") if acc else "?"

        if len(parts) > 1:
            folder_raw = _resolve_folder(config, connections, account_id, parts[1])
            if folder_raw is None:
                _error(f"Папка не найдена: {parts[1]}")
                return 1
            targets.append((account_id, folder_raw, aname))
        else:
            client = connections.get(account_id)
            if client:
                for f in client.get_folders():
                    targets.append((account_id, f.raw_name, aname))
    else:
        for acc in config.accounts:
            aid = acc.get("id", 0)
            aname = acc.get("name", acc.get("login", "?"))
            client = connections.get(aid)
            if client:
                for f in client.get_folders():
                    targets.append((aid, f.raw_name, aname))

    # Cache key based on query + scope + mode
    cache_key = hashlib.md5(f"{cmd_name}:{query}:{scope}".encode()).hexdigest()
    cache_file = _get_grep_cache_path(cache_key)

    # Page 1 or no --page = fresh search; other pages use cache
    results = None
    if page > 1 and cache_file.exists():
        try:
            results = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    if results is None:
        pattern = None
        if not imap_only:
            try:
                pattern = _re.compile(query, _re.IGNORECASE)
            except _re.error:
                pattern = _re.compile(_re.escape(query), _re.IGNORECASE)

        results = []
        for account_id, folder_raw, aname in targets:
            client = connections.get(account_id)
            if not client:
                continue

            if imap_only:
                uids = client.search_text(folder_raw, query)
            else:
                uids = client.search_messages(folder_raw, query)
            if not uids:
                continue

            batch_size = 50
            for i in range(0, len(uids), batch_size):
                batch = uids[i:i + batch_size]
                msgs = client.fetch_headers(folder_raw, batch)
                for m in msgs:
                    if pattern is not None:
                        haystack = f"{m.sender} {m.subject}"
                        if not pattern.search(haystack):
                            continue
                    item = {
                        "uid": m.uid,
                        "account_id": account_id,
                        "account_name": aname,
                        "folder": folder_raw,
                        "sender": m.sender,
                        "subject": m.subject,
                        "date": m.date,
                        "unread": m.unread,
                        "flagged": m.flagged,
                    }
                    results.append(item)

        # Save cache
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    # Paginate
    total = len(results)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    page_results = results[start:start + page_size]

    if output == "json":
        items = []
        for i, r in enumerate(page_results):
            client = connections.get(r["account_id"])
            path = _message_path(config, client, r["account_id"], r["folder"], r["uid"])
            item = {
                "path": path,
                "uid": f"#{r['uid']}",
                "account_id": r["account_id"],
                "account_name": r["account_name"],
                "folder": r["folder"],
                "sender": r["sender"],
                "subject": r["subject"],
                "date": r["date"],
                "unread": r["unread"],
                "flagged": r["flagged"],
            }
            items.append(item)
        print(json.dumps({"query": query, "mode": cmd_name, "results": items,
                          "total": total, "page": page, "total_pages": total_pages},
                         ensure_ascii=False, indent=2))
    else:
        from tep.utils import format_date_list, sanitize
        print(f'{cmd_name} "{query}": найдено {total} (стр. {page} из {total_pages})')
        for r in page_results:
            client = connections.get(r["account_id"])
            path = _message_path(config, client, r["account_id"], r["folder"], r["uid"])
            mark = "*" if r["unread"] else " "
            flag = "!" if r["flagged"] else ""
            print(f"{path}{mark}{flag}{sanitize(r['subject'])}")
            print(f"   {format_date_list(r['date'])}  {sanitize(r['sender'])}  [{r['account_name']}]")
    return 0


def _get_grep_cache_path(cache_key: str):
    from tep.config import get_cache_dir
    return get_cache_dir() / f"grep_{cache_key}.json"


def _error(msg: str):
    print(f"Ошибка: {msg}", file=sys.stderr)
