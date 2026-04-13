"""Command-line interface for non-interactive one-shot operations.

Usage:
  tep ls                        — list accounts
  tep ls 1                      — list folders of account 1
  tep ls 1/Входящие             — list messages in Inbox
  tep ls 0                      — new messages from all accounts
  tep cat 1/Входящие/0          — show first message (by page index)
  tep cat 1/12345               — show message by IMAP UID
  tep del 1/12345               — delete message by UID
  tep del 1/12345 1/12346       — delete multiple
  tep save 1/12345 out.eml      — save message as .eml
  tep save 1/12345/* ./dir      — save all attachments
  tep save 1/12345/*.pdf ./dir  — save matching attachments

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


def run_cli(args: list[str], config: Config, fmt: str = "text"):
    """Entry point for CLI mode."""
    if not args:
        _error("Использование: tep ls|cat|del|save [путь] [опции]")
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
        elif cmd == "save":
            return _cmd_save(config, connections, positional)
        elif cmd == "grep":
            return _cmd_grep(config, connections, positional, page, page_size, output, preview)
        else:
            _error(f"Неизвестная команда: {cmd}")
            return 1
    finally:
        for c in connections.values():
            c.disconnect()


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
    """Parse path like '1/Входящие/0' or '1/#12345' into components.

    Returns (account_id, folder_raw, msg_identifier).
    If second part starts with # — it's a UID (no folder needed).
    """
    if not path_str:
        return None, None, None

    parts = path_str.split("/", 2)
    account_id = _resolve_account(config, parts[0])
    if account_id is None:
        _error(f"Аккаунт не найден: {parts[0]}")
        return None, None, None

    if len(parts) < 2:
        return account_id, None, None

    # #UID syntax: 1/#12345
    if parts[1].startswith("#"):
        uid = parts[1][1:]  # strip #
        return account_id, None, uid

    folder_raw = _resolve_folder(config, connections, account_id, parts[1])
    if folder_raw is None:
        _error(f"Папка не найдена: {parts[1]}")
        return None, None, None

    if len(parts) < 3:
        return account_id, folder_raw, None

    # 1/Входящие/#12345 or 1/Входящие/0 (page index)
    msg_id = parts[2]
    if msg_id.startswith("#"):
        return account_id, folder_raw, msg_id[1:]

    return account_id, folder_raw, msg_id


def _resolve_account(config: Config, name_or_idx: str) -> int | None:
    """Resolve account by index or name. 0 = new messages pseudo-account."""
    name_or_idx = name_or_idx.strip()
    # By index (0-based in CLI: 0=new, 1=first account, etc.)
    try:
        idx = int(name_or_idx)
        if idx == 0:
            return 0  # pseudo-account
        if 1 <= idx <= len(config.accounts):
            return config.accounts[idx - 1].get("id", 0)
        return None
    except ValueError:
        pass
    # By name
    for acc in config.accounts:
        if acc.get("name", "").strip().lower() == name_or_idx.lower():
            return acc.get("id", 0)
    return None


def _resolve_folder(config: Config, connections: dict, account_id: int,
                    name_or_idx: str) -> str | None:
    """Resolve folder by index or name."""
    name_or_idx = name_or_idx.strip()
    client = connections.get(account_id)
    if not client:
        return None
    folders = client.get_folders()
    if not folders:
        return None

    # By index
    try:
        idx = int(name_or_idx)
        if 0 <= idx < len(folders):
            return folders[idx].raw_name
        return None
    except ValueError:
        pass

    # By display name or raw name (case-insensitive)
    lower = name_or_idx.lower()
    for f in folders:
        if f.name.strip().lower() == lower or f.raw_name.strip().lower() == lower:
            return f.raw_name
    return None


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
            "index": i + 1,
            "id": aid,
            "name": acc.get("name", acc.get("login", "?")),
            "unseen": unseen,
        })

    if output == "json":
        print(json.dumps(items, ensure_ascii=False, indent=2))
    else:
        print(f"[0] Новые письма - {sum(a['unseen'] for a in items)}")
        for a in items:
            unseen_s = f" - {a['unseen']} новых" if a["unseen"] else ""
            print(f"[{a['index']}] {a['name']}{unseen_s}")
    return 0


def _ls_folders(config, connections, account_id, output):
    client = connections.get(account_id)
    if not client:
        _error("Нет подключения к аккаунту")
        return 1
    folders = client.get_folders()
    items = []
    for i, f in enumerate(folders):
        items.append({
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
            print(f"[{f['index']}] {f['name']}{unseen_s}")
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

    # Fetch extra info (preview + attachments)
    extra = {}
    if messages:
        extra = client.fetch_extra_info(folder_raw, page_uids, with_preview=preview)

    if output == "json":
        items = []
        for i, m in enumerate(messages):
            info = extra.get(m.uid, {})
            item = {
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
            print(f"#{m.uid}{mark}{flag}{sanitize(m.subject)}")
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
                client.select_folder("INBOX")
                status, data = client._conn.uid("search", None, "UNSEEN")
                if status == "OK" and data and data[0]:
                    uids = data[0].split()
                    if uids:
                        msgs = client.fetch_headers("INBOX", uids)
                        # Fetch extra info if needed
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
            item = {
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
            attach = "@ " if info.get("has_attachments") else ""
            print(f"#{m.uid}*{sanitize(m.subject)}")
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

    if output == "json":
        data = {
            "uid": f"#{uid}",
            "from": parsed.from_addr,
            "to": parsed.to_addr,
            "cc": parsed.cc_addr,
            "date": parsed.date,
            "subject": parsed.subject,
            "body": parsed.text_body,
            "attachments": [
                {"filename": a.filename, "content_type": a.content_type, "size": a.size}
                for a in parsed.attachments
            ],
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        from tep.utils import sanitize, format_date_full
        print(f"От: {sanitize(parsed.from_addr)}")
        print(f"Кому: {sanitize(parsed.to_addr)}")
        if parsed.cc_addr:
            print(f"Копия: {sanitize(parsed.cc_addr)}")
        print(f"Дата: {format_date_full(parsed.date)}")
        print(f"Тема: {sanitize(parsed.subject)}")
        print(f"UID: #{uid}")
        print()
        print(parsed.text_body or "(пустое письмо)")
        if parsed.attachments:
            print()
            print("--- Вложения ---")
            for a in parsed.attachments:
                from tep.utils import format_size
                print(f"  {a.filename} ({format_size(a.size)}, {a.content_type})")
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


def _cmd_mv(config, connections, positional, output):
    """Move messages: tep mv ACC/UID ACC/FOLDER [ACC/UID ACC/FOLDER ...]"""
    if len(positional) < 2:
        _error("Использование: tep mv аккаунт/UID аккаунт/папка [...]")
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

        # Parse destination: ACC/FOLDER
        dst_parts = dst.split("/", 1)
        if len(dst_parts) != 2:
            _error(f"Неверный формат назначения: {dst}. Ожидается: аккаунт/папка")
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


def _find_message_folder(client: ImapClient, uid: str) -> str | None:
    """Find which folder contains a message with given UID. Tries INBOX first."""
    # Try INBOX first (most common)
    for folder_name in ("INBOX",):
        client.select_folder(folder_name)
        try:
            status, data = client._conn.uid("search", None, "UID", uid)
            if status == "OK" and data and data[0]:
                return folder_name
        except Exception:
            pass

    # Search all folders
    folders = client.get_folders()
    for f in folders:
        if f.raw_name == "INBOX":
            continue
        try:
            client.select_folder(f.raw_name)
            status, data = client._conn.uid("search", None, "UID", uid)
            if status == "OK" and data and data[0]:
                return f.raw_name
        except Exception:
            pass
    return None


def _cmd_save(config, connections, positional):
    """Save message or attachments."""
    if not positional:
        _error("Использование: tep save аккаунт/UID [имя] или tep save аккаунт/UID/маска [путь]")
        return 1

    path = positional[0]
    dest = positional[1] if len(positional) > 1 else ""

    # Check if path contains attachment mask: 1/#UID/* or 1/#UID/*.pdf
    parts = path.split("/")
    att_mask = None
    if len(parts) >= 3 and ("*" in parts[-1] or "?" in parts[-1]):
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
            parsed = parse_message(msg)
            safe = "".join(c if c.isalnum() or c in " -_." else "_" for c in parsed.subject)[:50]
            dest = f"{safe}.eml"
        if not dest.endswith(".eml") and "." not in dest.rsplit("/", 1)[-1]:
            dest += ".eml"

        with open(dest, "wb") as f:
            f.write(msg.as_bytes())
        print(f"Сохранено: {dest} ({len(msg.as_bytes())} байт)")
        return 0


def _cmd_grep(config, connections, positional, page, page_size, output, preview):
    """Search messages: tep grep "query" [account/folder]"""
    if not positional:
        _error('Использование: tep grep "текст" [аккаунт[/папка]]')
        return 1

    import hashlib
    import re

    query = positional[0]
    scope = positional[1] if len(positional) > 1 else None

    # Build search scope: list of (account_id, folder_raw, account_name)
    targets = []
    if scope:
        parts = scope.split("/", 1)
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

    # Cache key based on query + scope
    cache_key = hashlib.md5(f"{query}:{scope}".encode()).hexdigest()
    cache_file = _get_grep_cache_path(cache_key)

    # Page 1 or no --page = fresh search; other pages use cache
    results = None
    if page > 1 and cache_file.exists():
        try:
            results = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    if results is None:
        # Perform search
        try:
            pattern = re.compile(query, re.IGNORECASE)
        except re.error:
            pattern = re.compile(re.escape(query), re.IGNORECASE)

        results = []
        for account_id, folder_raw, aname in targets:
            client = connections.get(account_id)
            if not client:
                continue

            uids = client.search_messages(folder_raw, query)
            if not uids:
                continue

            # Fetch headers in batches, filter client-side
            batch_size = 50
            for i in range(0, len(uids), batch_size):
                batch = uids[i:i + batch_size]
                msgs = client.fetch_headers(folder_raw, batch)
                for m in msgs:
                    haystack = f"{m.sender} {m.subject}"
                    if pattern.search(haystack):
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
            item = {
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
        print(json.dumps({"query": query, "results": items, "total": total,
                          "page": page, "total_pages": total_pages},
                         ensure_ascii=False, indent=2))
    else:
        from tep.utils import format_date_list, sanitize
        print(f'Поиск "{query}": найдено {total} (стр. {page} из {total_pages})')
        for r in page_results:
            mark = "*" if r["unread"] else " "
            flag = "!" if r["flagged"] else ""
            print(f"#{r['uid']}{mark}{flag}{sanitize(r['subject'])}")
            print(f"   {format_date_list(r['date'])}  {sanitize(r['sender'])}  [{r['account_name']}]")
    return 0


def _get_grep_cache_path(cache_key: str):
    from tep.config import get_cache_dir
    return get_cache_dir() / f"grep_{cache_key}.json"


def _error(msg: str):
    print(f"Ошибка: {msg}", file=sys.stderr)
