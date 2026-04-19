"""CLI command: tep export <path> [dest]"""

import fnmatch
import os

from tep.cli._helpers import error, resolve_uid_path
from tep.mime_handler import parse_message


def run(config, connections, positional):
    if not positional:
        error("Использование: tep export /аккаунт/папка/#UID [имя]\n"
              "             или tep export /аккаунт/папка/#UID/маска [путь]")
        return 1
    path = positional[0]
    dest = positional[1] if len(positional) > 1 else ""
    parts = path.split("/")
    att_mask = None
    if len(parts) >= 4 and not parts[-1].startswith("#"):
        if any(p.startswith("#") for p in parts[:-1]):
            att_mask = parts[-1]
            path = "/".join(parts[:-1])
    resolved = resolve_uid_path(config, connections, path)
    if not resolved:
        return 1
    account_id, folder_raw, uid = resolved
    client = connections.get(account_id)
    if not client:
        error("Нет подключения")
        return 1
    msg = client.fetch_message(folder_raw, uid)
    if not msg:
        error(f"Не удалось загрузить письмо #{uid}")
        return 1
    if att_mask:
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
            error(f"Нет вложений, подходящих под маску: {att_mask}")
            return 1
        return 0
    else:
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
