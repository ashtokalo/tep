"""Shared helpers for CLI command modules."""

import sys

from tep.config import Config
from tep.i18n import _
from tep.imap_client import ImapClient


def error(msg: str):
    print(_("Error: {msg}").format(msg=msg), file=sys.stderr)


def account_index(config: Config, account_id: int) -> int:
    for i, acc in enumerate(config.accounts):
        if acc.get("id") == account_id:
            return i + 1
    return 0


def account_path(config: Config, account_id: int) -> str:
    return f"/{account_index(config, account_id)}"


def folder_name_for(client: ImapClient | None, folder_raw: str) -> str:
    if not client:
        return folder_raw
    try:
        for f in client.get_folders():
            if f.raw_name == folder_raw:
                return f.name
    except Exception:
        pass
    return folder_raw


def folder_path(config: Config, client: ImapClient | None, account_id: int,
                folder_raw: str) -> str:
    return f"{account_path(config, account_id)}/{folder_name_for(client, folder_raw)}"


def message_path(config: Config, client: ImapClient | None, account_id: int,
                 folder_raw: str, uid) -> str:
    return f"{folder_path(config, client, account_id, folder_raw)}/#{uid}"


def connect_all(config: Config) -> dict[int, ImapClient]:
    connections = {}
    for acc in config.accounts:
        aid = acc.get("id", 0)
        if acc.get("auth_method") != "oauth2" and not acc.get("password"):
            print(_("Connection error to {name}: {err}").format(
                      name=acc.get("name", "?"), err=_("password not set")),
                  file=sys.stderr)
            continue
        if acc.get("auth_method") == "oauth2" and not acc.get("oauth2_token_cmd"):
            print(_("Connection error to {name}: {err}").format(
                      name=acc.get("name", "?"),
                      err=_("OAuth2 token command not set")),
                  file=sys.stderr)
            continue
        client = ImapClient()
        err = client.connect(
            acc["imap_server"], int(acc.get("imap_port", 993)),
            acc["login"], acc["password"],
            auth_method=acc.get("auth_method", "password"),
            oauth2_token_cmd=acc.get("oauth2_token_cmd", ""),
        )
        if not err:
            connections[aid] = client
        else:
            print(_("Connection error to {name}: {err}").format(
                      name=acc.get("name", "?"), err=err),
                  file=sys.stderr)
    return connections


def resolve_path(config: Config, connections: dict, path_str: str):
    if not path_str:
        return None, None, None
    if not path_str.startswith("/"):
        error(_("Path must start with /: {path}").format(path=path_str))
        return None, None, None
    parts = path_str.lstrip("/").split("/", 2)
    if not parts or not parts[0]:
        return None, None, None
    account_id = resolve_account(config, parts[0])
    if account_id is None:
        error(_("Account not found: {name}").format(name=parts[0]))
        return None, None, None
    if len(parts) < 2:
        return account_id, None, None
    if parts[1].startswith("#"):
        uid = parts[1][1:]
        return account_id, None, uid
    folder_raw = resolve_folder(config, connections, account_id, parts[1])
    if folder_raw is None:
        error(_("Folder not found: {name}").format(name=parts[1]))
        return None, None, None
    if len(parts) < 3:
        return account_id, folder_raw, None
    msg_id = parts[2]
    if msg_id.startswith("#"):
        return account_id, folder_raw, msg_id[1:]
    return account_id, folder_raw, msg_id


def resolve_account(config: Config, name_or_idx: str) -> int | None:
    from tep.services.resolve import resolve_account as _resolve
    return _resolve(config, name_or_idx)


def resolve_folder(config: Config, connections: dict, account_id: int,
                   name_or_idx: str) -> str | None:
    client = connections.get(account_id)
    if not client:
        return None
    from tep.services.resolve import resolve_folder as _resolve
    return _resolve(client, name_or_idx)


def resolve_message(connections: dict, account_id: int, folder_raw: str,
                    identifier: str, page: int, page_size: int) -> str | None:
    client = connections.get(account_id)
    if not client:
        return None
    identifier = identifier.strip()
    try:
        idx = int(identifier)
        if 0 <= idx < page_size:
            uids = client.get_message_uids(folder_raw)
            start = (page - 1) * page_size
            if start + idx < len(uids):
                return uids[start + idx].decode()
        if idx > page_size:
            return identifier
        return None
    except ValueError:
        pass
    return identifier


def resolve_uid_path(config, connections, path):
    account_id, folder_raw, identifier = resolve_path(config, connections, path)
    if account_id is None:
        return None
    if folder_raw is None and identifier:
        client = connections.get(account_id)
        if not client:
            error(_("No connection"))
            return None
        folder_raw = find_message_folder(client, identifier)
        if not folder_raw:
            error(_("Message #{uid} not found").format(uid=identifier))
            return None
        return account_id, folder_raw, identifier
    if folder_raw and identifier:
        uid = resolve_message(connections, account_id, folder_raw, identifier, 1, 10)
        if not uid:
            error(_("Message not found: {id}").format(id=identifier))
            return None
        return account_id, folder_raw, uid
    error(_("Specify message: account/#UID or account/folder/index"))
    return None


def find_message_folder(client: ImapClient, uid: str) -> str | None:
    from tep.services.resolve import find_message_folder as _find
    return _find(client, uid)


def get_grep_cache_path(cache_key: str):
    from tep.config import get_cache_dir
    return get_cache_dir() / f"grep_{cache_key}.json"
