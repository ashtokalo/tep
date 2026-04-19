"""Shared helpers for screen modules — alias maps, index parsing,
send result handling, bulk operations."""

from tep.display import writeln
from tep.screens.base import ScreenResult
from tep.utils import red


# --- Command aliases (shared across messages, search, reader screens) ---

COMMAND_ALIASES = {
    "del": "delete", "удалить": "delete",
    "mv": "move", "переместить": "move",
    "cp": "copy", "копировать": "copy", "скопировать": "copy",
    "поиск-regex": "grep",
    "найти": "search", "find": "search", "поиск": "search",
    "ответить": "reply",
    "всем": "reply-all",
    "переслать": "forward",
    "написать": "compose", "new": "compose",
    "save": "export", "сохранить": "export",
    "mr": "mark-read", "прочитано": "mark-read",
    "mur": "mark-unread", "непрочитано": "mark-unread",
    "mi": "mark-important", "важное": "mark-important",
    "mni": "mark-not-important", "неважное": "mark-not-important",
    "проверить": "verify",
}


def resolve_command(command: str) -> tuple[str, str]:
    """Parse command string into (resolved_cmd, args).
    Applies alias resolution."""
    parts = command.strip().split(None, 1)
    cmd = parts[0].lower() if parts else ""
    args = parts[1].strip() if len(parts) > 1 else ""
    resolved = COMMAND_ALIASES.get(cmd, cmd)
    return resolved, args


# --- Index parsing for bulk operations ---

def parse_indices(args: str, max_count: int,
                  cmd_example: str) -> list[int] | None:
    """Parse comma/space-separated indices from args string.
    Returns sorted unique list of valid indices, or None (with error printed)."""
    raw = args.replace(",", " ")
    # Separate indices from trailing non-numeric tokens (like path)
    tokens = raw.split()
    try:
        indices = sorted(set(int(x) for x in tokens if x.lstrip("-").isdigit()))
    except ValueError:
        writeln(red(f"Укажите номера писем, например: {cmd_example}"))
        return None
    valid = [i for i in indices if 0 <= i < max_count]
    if not valid:
        writeln(red("Нет писем с такими номерами"))
        return None
    return valid


def parse_indices_with_path(args: str, max_count: int,
                            cmd_example: str) -> tuple[list[int] | None, str]:
    """Parse indices + optional trailing path argument (starts with / or ..).
    Returns (indices, path_or_empty)."""
    tokens = args.replace(",", " ").split()
    path = ""
    if tokens and (tokens[-1].startswith("/") or tokens[-1].startswith("..")):
        path = tokens[-1]
        tokens = tokens[:-1]
    try:
        indices = sorted(set(int(x) for x in tokens if x))
    except ValueError:
        writeln(red(f"Укажите номера писем, например: {cmd_example}"))
        return None, ""
    valid = [i for i in indices if 0 <= i < max_count]
    if not valid:
        writeln(red("Нет писем с такими номерами"))
        return None, ""
    return valid, path


def parse_indices_with_dir(args: str, max_count: int,
                           cmd_example: str) -> tuple[list[int] | None, str]:
    """Parse indices + optional trailing directory argument (any non-numeric last token).
    Returns (indices, dir_or_empty). Used by export commands."""
    tokens = args.replace(",", " ").split()
    dest_dir = ""
    if tokens and not tokens[-1].lstrip("-").isdigit():
        dest_dir = tokens[-1]
        tokens = tokens[:-1]
    try:
        indices = sorted(set(int(x) for x in tokens if x))
    except ValueError:
        writeln(red(f"Укажите номера писем, например: {cmd_example}"))
        return None, ""
    valid = [i for i in indices if 0 <= i < max_count]
    if not valid:
        writeln(red("Нет писем с такими номерами"))
        return None, ""
    return valid, dest_dir


# --- Send result handling ---

def handle_send_result(err: str | None, success_msg: str = "Отправлено!",
                       on_success=None) -> ScreenResult:
    """Show send result with proper error handling (waits for Enter on error)."""
    if err:
        writeln(red(err))
        from tep.input import confirm
        confirm("Нажмите Enter")
    else:
        if on_success:
            on_success()
        writeln(success_msg)
    return ScreenResult.none()


# --- Send message from compose result ---

def send_from_result(acc: dict, imap_client, result: dict) -> str | None:
    """Call send_message with all fields from compose result dict."""
    from tep.services.compose import send_message
    return send_message(
        acc, imap_client,
        result["to"], result["cc"],
        result["subject"], result["body"],
        result.get("attachments"), result.get("bcc"),
        result.get("priority", False),
        result.get("read_receipt", False),
        result.get("gpg_sign", False),
        result.get("gpg_encrypt", False),
        result.get("gpg_attach_key", False),
    )


# --- GPG defaults from account ---

def gpg_defaults(acc: dict) -> tuple[str, bool, bool]:
    """Return (gpg_key, gpg_sign_default, gpg_attach_key_default) from account."""
    gpg_key = acc.get("gpg_key", "")
    sign = bool(gpg_key and acc.get("gpg_sign_all"))
    attach = bool(gpg_key and acc.get("gpg_attach_key"))
    return gpg_key, sign, attach
