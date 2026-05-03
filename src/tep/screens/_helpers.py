"""Shared helpers for screen modules — alias maps, index parsing,
send result handling, bulk operations."""

from tep.display import writeln
from tep.i18n import _
from tep.screens.base import Screen, ScreenResult
from tep.utils import red


# --- Command aliases (shared across messages, search, reader screens) ---

COMMAND_ALIASES = {
    "del": "delete", _("delete"): "delete",
    "mv": "move", _("move"): "move",
    "cp": "copy",
    _("find"): "search", "find": "search",
    _("reply"): "reply",
    _("reply-all"): "reply-all",
    _("forward"): "forward",
    _("compose"): "compose", "new": "compose",
    "save": "export", _("export"): "export",
    "mr": "mark-read",
    "mur": "mark-unread",
    "mi": "mark-important",
    "mni": "mark-not-important",
    _("verify"): "verify",
}


def account_index(config, account_id: int) -> int:
    """Return 1-based index of the account."""
    for i, acc in enumerate(config.accounts):
        if acc.get("id") == account_id:
            return i + 1
    return 0


def folder_path(config, account_id: int, folder_name: str) -> str:
    """Build absolute folder path like /1/Inbox."""
    return f"/{account_index(config, account_id)}/{folder_name}"


class FolderPicker(Screen):
    """Universal folder picker for move/copy — returns selected folder
    as command continuation. Shows 'Other account' at index 0."""

    def __init__(self, config, connections, account_id: int,
                 folders: list, copy_only: bool = False,
                 original_command: str = "", cache=None):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folders = folders
        self.copy_only = copy_only
        self.original_command = original_command
        self.cache = cache
        self._command_continuation = ""
        self._showing_accounts = False
        self._showing_account_folders = None  # account_id if showing other account's folders
        self._other_folders = []
        self.page = 0
        self.total_pages = 0
        self._calc_pages()

    def _calc_pages(self):
        from tep.display import PAGE_SIZE
        import math
        count = len(self._current_items())
        self.total_pages = max(1, math.ceil(count / PAGE_SIZE))

    def _current_items(self) -> list:
        if self._showing_accounts:
            return self.config.accounts
        if self._showing_account_folders is not None:
            return self._other_folders
        return self.folders

    def get_breadcrumb(self):
        verb = _("Copy to") if self.copy_only else _("Move to")
        if self._showing_accounts:
            return [verb, _("Other account")]
        if self._showing_account_folders is not None:
            acc = self.config.get_account(self._showing_account_folders)
            name = acc.get("name", "?") if acc else "?"
            return [verb, name]
        return [verb]

    def render(self):
        from tep.display import render_list_items, render_hint
        render_list_items(self._build_rows())
        render_hint(_("q:cancel j/k:scroll"))

    def _build_rows(self) -> list[str]:
        from tep.display import PAGE_SIZE, paginate
        from tep.utils import yellow

        if self._showing_accounts:
            items = [(acc.get("name", acc.get("login", "?")))
                     for acc in self.config.accounts]
            page_items, self.total_pages = paginate(items, self.page)
            return page_items

        if self._showing_account_folders is not None:
            names = [f.name for f in self._other_folders]
            page_items, self.total_pages = paginate(names, self.page)
            return page_items

        # Main view: [Other account] + folders
        combined = [None] + list(self.folders)  # None = sentinel for "other"
        page_items, self.total_pages = paginate(combined, self.page)
        rows = []
        for item in page_items:
            if item is None:
                rows.append(yellow(_("Other account")))
            else:
                rows.append(item.name)
        return rows

    def handle_key(self, key):
        if not key.isdigit():
            return ScreenResult.none()
        idx = int(key)
        from tep.display import PAGE_SIZE, paginate

        if self._showing_accounts:
            page_items, _ = paginate(self.config.accounts, self.page)
            if 0 <= idx < len(page_items):
                acc = page_items[idx]
                aid = acc.get("id", 0)
                self._show_account_folders(aid)
            return ScreenResult.none()

        if self._showing_account_folders is not None:
            page_items, _ = paginate(self._other_folders, self.page)
            if 0 <= idx < len(page_items):
                target = page_items[idx]
                path = folder_path(self.config,
                                   self._showing_account_folders, target.name)
                self._set_continuation(path)
                return ScreenResult.quit()
            return ScreenResult.none()

        # Main view
        combined = [None] + list(self.folders)
        page_items, _ = paginate(combined, self.page)
        if 0 <= idx < len(page_items):
            item = page_items[idx]
            if item is None:
                # "Other account"
                self._showing_accounts = True
                self.page = 0
                return ScreenResult.none()
            path = folder_path(self.config, self.account_id, item.name)
            self._set_continuation(path)
            return ScreenResult.quit()
        return ScreenResult.none()

    def _show_account_folders(self, aid: int):
        """Load folders for another account."""
        folders = []
        if self.cache:
            cached = self.cache.get_folders(aid)
            if cached:
                from tep.imap_client import FolderInfo
                folders = [FolderInfo(f["name"], f["raw_name"],
                                     f.get("unseen", 0), f.get("total", 0))
                           for f in cached]
        if not folders:
            client = self.connections.get(aid)
            if client:
                folders = client.get_folders()
        self._other_folders = folders
        self._showing_account_folders = aid
        self._showing_accounts = False
        self.page = 0

    def _set_continuation(self, path: str):
        if self.original_command:
            self._command_continuation = f"{self.original_command} {path}"
        else:
            verb = "copy" if self.copy_only else "move"
            self._command_continuation = f"{verb} {path}"


def cross_account_copy(src_client, src_folder: str, uid: str,
                       dst_client, dst_folder: str) -> str | None:
    """Copy a message between accounts via fetch + APPEND. Returns error or None."""
    try:
        msg = src_client.fetch_message(src_folder, uid)
        if not msg:
            return _("Failed to load message #{uid}").format(uid=uid)
        raw = msg.as_bytes()
        # APPEND to destination
        import imaplib
        dst_client.select_folder(dst_folder)
        status, resp = dst_client._conn.append(
            dst_folder.encode() if isinstance(dst_folder, str) else dst_folder,
            None, None, raw)
        if status != "OK":
            return _("APPEND error: {status}").format(status=status)
        return None
    except Exception as e:
        return _("Copy error: {error}").format(error=e)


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
        writeln(red(_("Specify message numbers, e.g.: {example}").format(example=cmd_example)))
        return None
    valid = [i for i in indices if 0 <= i < max_count]
    if not valid:
        writeln(red(_("No messages with these numbers")))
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
        writeln(red(_("Specify message numbers, e.g.: {example}").format(example=cmd_example)))
        return None, ""
    valid = [i for i in indices if 0 <= i < max_count]
    if not valid:
        writeln(red(_("No messages with these numbers")))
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
        writeln(red(_("Specify message numbers, e.g.: {example}").format(example=cmd_example)))
        return None, ""
    valid = [i for i in indices if 0 <= i < max_count]
    if not valid:
        writeln(red(_("No messages with these numbers")))
        return None, ""
    return valid, dest_dir


# --- Send result handling ---

def handle_send_result(err: str | None, success_msg: str = "",
                       on_success=None) -> ScreenResult:
    """Show send result with proper error handling (waits for Enter on error)."""
    if not success_msg:
        success_msg = _("Sent!")
    if err:
        writeln(red(err))
        from tep.input import confirm
        confirm(_("Press any key"))
    else:
        if on_success:
            on_success()
        writeln(success_msg)
    return ScreenResult.none()


# --- Send message from compose result ---

def send_from_result(acc: dict, imap_client, result: dict,
                     config=None) -> str | None:
    """Call send_message with all fields from compose result dict."""
    from tep.services.compose import send_message
    html_body = ""
    if result.get("html_compose") and config:
        from tep.services.html_compose import build_html_body
        html_body = build_html_body(
            config, result["body"], acc.get("signature", ""),
            result.get("original_html", ""),
            html_signature=acc.get("html_signature", ""))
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
        result.get("in_reply_to", ""),
        result.get("references", ""),
        html_body=html_body,
    )


# --- GPG defaults from account ---

def gpg_defaults(acc: dict) -> tuple[str, bool, bool]:
    """Return (gpg_key, gpg_sign_default, gpg_attach_key_default) from account."""
    gpg_key = acc.get("gpg_key", "")
    sign = bool(gpg_key and acc.get("gpg_sign_all"))
    attach = bool(gpg_key and acc.get("gpg_attach_key"))
    return gpg_key, sign, attach
