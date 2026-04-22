"""Command: mkdir — create a new IMAP folder.

Usage: mkdir NewFolder           — relative to current account/folder
       mkdir /1/NewFolder        — absolute path
       mkdir Parent/Child        — nested (uses IMAP delimiter)
"""

from tep.display import writeln
from tep.input import confirm
from tep.screens.base import ScreenResult
from tep.utils import red, green


def _error(msg: str) -> ScreenResult:
    writeln(red(msg))
    confirm("Нажмите Enter")
    return ScreenResult.none()


def run(ctx, cmd: str, args: str) -> ScreenResult:
    if not args.strip():
        return None

    name = args.strip()
    account_id = ctx.account_id

    # Absolute path: /account_idx/folder_name
    if name.startswith("/"):
        parts = name.lstrip("/").split("/", 1)
        if len(parts) < 2 or not parts[1]:
            return _error("Укажите имя папки: mkdir /1/ИмяПапки")
        try:
            acc_idx = int(parts[0])
        except ValueError:
            return _error(f"Неверный аккаунт: {parts[0]}")
        if acc_idx < 1 or acc_idx > len(ctx.config.accounts):
            return _error(f"Аккаунт не найден: {acc_idx}")
        account_id = ctx.config.accounts[acc_idx - 1].get("id", 0)
        name = parts[1]

    if not account_id:
        return _error("Укажите аккаунт: mkdir /1/ИмяПапки")

    client = ctx.get_client(account_id)
    if not client:
        return _error("Нет подключения")

    delim = client.delimiter

    # Replace / in name with IMAP delimiter for nested folders
    if "/" in name and delim != "/":
        name = name.replace("/", delim)

    # If in a message list (inside a folder) — create as subfolder
    current_folder = getattr(ctx.screen, "folder_raw", None)
    if current_folder and delim not in name:
        name = f"{current_folder}{delim}{name}"

    err = client.create_folder(name)
    if err:
        return _error(err)

    writeln(green(f"Папка «{name}» создана."))
    confirm("Нажмите Enter")
    ctx.invalidate_folders(account_id)
    return ScreenResult.none()
