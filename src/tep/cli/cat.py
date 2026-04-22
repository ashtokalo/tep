"""CLI command: tep cat <path>"""

import json

from tep.cli._helpers import error, message_path, resolve_uid_path
from tep.i18n import _
from tep.mime_handler import parse_message


def run(config, connections, positional, output):
    if not positional:
        error(_("Usage: tep cat account/#UID or tep cat account/folder/index"))
        return 1
    resolved = resolve_uid_path(config, connections, positional[0])
    if not resolved:
        return 1
    account_id, folder_raw, uid = resolved
    client = connections.get(account_id)
    if not client:
        error(_("No connection"))
        return 1
    msg = client.fetch_message(folder_raw, uid)
    if not msg:
        error(_("Failed to load message #{uid}").format(uid=uid))
        return 1
    parsed = parse_message(msg)
    msg_path = message_path(config, client, account_id, folder_raw, uid)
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
        print(f"{_('Path:')} {msg_path}")
        print(f"{_('From:')} {sanitize(parsed.from_addr)}")
        print(f"{_('To:')} {sanitize(parsed.to_addr)}")
        if parsed.cc_addr:
            print(f"{_('Cc:')} {sanitize(parsed.cc_addr)}")
        print(f"{_('Date:')} {format_date_full(parsed.date)}")
        print(f"{_('Subject:')} {sanitize(parsed.subject)}")
        print()
        print(parsed.text_body or _("(empty message)"))
        if parsed.attachments:
            print()
            print("--- " + _("Attachments") + " ---")
            for a in parsed.attachments:
                from tep.utils import format_size
                print(f"  {msg_path}/{a.filename} ({format_size(a.size)}, {a.content_type})")
    return 0
