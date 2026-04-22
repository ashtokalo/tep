"""CLI command: tep ls [path]"""

import json

from tep.cli._helpers import (
    error, account_path, folder_path, message_path, resolve_path,
)
from tep.i18n import _


def run(config, connections, positional, page, page_size, output, preview=False):
    if not positional or positional[0] == "/":
        return _ls_accounts(config, connections, output)
    account_id, folder_raw, _ = resolve_path(config, connections, positional[0])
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
    # Add /0 pseudo-account for new messages
    total_unseen = sum(a["unseen"] for a in items)
    all_items = [{"path": "/0", "index": 0, "name": _("New messages"),
                  "unseen": total_unseen}] + items

    if output == "json":
        print(json.dumps(all_items, ensure_ascii=False, indent=2))
    else:
        for a in all_items:
            unseen_s = (" - " + str(a["unseen"]) + " " + _("new")) if a["unseen"] else ""
            print(f"{a['path']} {a['name']}{unseen_s}")
    return 0


def _ls_folders(config, connections, account_id, output):
    client = connections.get(account_id)
    if not client:
        error(_("No connection to account"))
        return 1
    folders = client.get_folders()
    acc_path = account_path(config, account_id)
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
            unseen_s = (" - " + str(f["unseen"]) + " " + _("new")) if f["unseen"] else ""
            print(f"{f['path']}{unseen_s}")
    return 0


def _ls_messages(config, connections, account_id, folder_raw, page, page_size, output,
                 preview=False):
    client = connections.get(account_id)
    if not client:
        error(_("No connection"))
        return 1
    uids = client.get_message_uids(folder_raw)
    total = len(uids)
    total_pages = max(1, (total + page_size - 1) // page_size)
    start = (page - 1) * page_size
    page_uids = uids[start:start + page_size]
    if not page_uids:
        if output == "json":
            print(json.dumps({"messages": [], "total": total, "page": page,
                               "total_pages": total_pages}, ensure_ascii=False))
        else:
            print(_("(no messages)"))
        return 0
    messages = client.fetch_headers(folder_raw, page_uids)
    extra = {}
    if messages:
        extra = client.fetch_extra_info(folder_raw, page_uids, with_preview=preview)
        for m in messages:
            if extra.get(m.uid, {}).get("high_priority"):
                m.flagged = True
    fpath = folder_path(config, client, account_id, folder_raw)
    if output == "json":
        items = []
        for i, m in enumerate(messages):
            info = extra.get(m.uid, {})
            item = {
                "path": f"{fpath}/#{m.uid}",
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
        print(_("Page {page} of {total_pages} ({total} total)").format(page=page, total_pages=total_pages, total=total))
        for i, m in enumerate(messages):
            info = extra.get(m.uid, {})
            mark = "*" if m.unread else " "
            flag = "!" if m.flagged else ""
            attach = "@ " if info.get("has_attachments") else ""
            date_s = format_date_list(m.date)
            print(f"{fpath}/#{m.uid}{mark}{flag}{sanitize(m.subject)}")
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
            path = message_path(config, client, aid, "INBOX", m.uid)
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
        print(_("New messages: {total} (p. {page} of {total_pages})").format(total=total, page=page, total_pages=total_pages))
        for i, (m, aid, aname, info) in enumerate(page_msgs):
            client = connections.get(aid)
            path = message_path(config, client, aid, "INBOX", m.uid)
            attach = "@ " if info.get("has_attachments") else ""
            print(f"{path}*{sanitize(m.subject)}")
            print(f"   {attach}{format_date_list(m.date)}  {sanitize(m.sender)}  [{aname}]")
            if preview and info.get("preview"):
                print(f"     {sanitize(info['preview'])[:120]}")
    return 0
