"""CLI commands: tep search, tep grep (shared search engine)."""

import hashlib
import json
import re as _re

from tep.cli._helpers import (
    error, message_path, resolve_account, resolve_folder, get_grep_cache_path,
)
from tep.i18n import _


def run(config, connections, positional, page, page_size, output, preview):
    return run_search(config, connections, positional, page, page_size, output,
                      imap_only=True, cmd_name="search")


def run_search(config, connections, positional, page, page_size, output,
               imap_only: bool, cmd_name: str):
    if not positional:
        error(_('Usage: tep {cmd} "text" [/account[/folder]]').format(cmd=cmd_name))
        return 1
    query = positional[0]
    scope = positional[1] if len(positional) > 1 else None
    targets = []
    if scope:
        if not scope.startswith("/"):
            error(_("Path must start with /: {path}").format(path=scope))
            return 1
        parts = scope.lstrip("/").split("/", 1)
        if not parts or not parts[0]:
            error(_("Account not specified"))
            return 1
        account_id = resolve_account(config, parts[0])
        if account_id is None:
            error(_("Account not found: {name}").format(name=parts[0]))
            return 1
        acc = config.get_account(account_id)
        aname = acc.get("name", "?") if acc else "?"
        if len(parts) > 1:
            folder_raw = resolve_folder(config, connections, account_id, parts[1])
            if folder_raw is None:
                error(_("Folder not found: {name}").format(name=parts[1]))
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
    cache_key = hashlib.md5(f"{cmd_name}:{query}:{scope}".encode()).hexdigest()
    cache_file = get_grep_cache_path(cache_key)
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
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(results, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    total = len(results)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    page_results = results[start:start + page_size]
    if output == "json":
        items = []
        for i, r in enumerate(page_results):
            client = connections.get(r["account_id"])
            path = message_path(config, client, r["account_id"], r["folder"], r["uid"])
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
        print(_('{cmd} "{query}": found {total} (p. {page} of {total_pages})').format(
            cmd=cmd_name, query=query, total=total, page=page, total_pages=total_pages))
        for r in page_results:
            client = connections.get(r["account_id"])
            path = message_path(config, client, r["account_id"], r["folder"], r["uid"])
            mark = "*" if r["unread"] else " "
            flag = "!" if r["flagged"] else ""
            print(f"{path}{mark}{flag}{sanitize(r['subject'])}")
            print(f"   {format_date_list(r['date'])}  {sanitize(r['sender'])}  [{r['account_name']}]")
    return 0
