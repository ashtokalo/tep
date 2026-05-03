"""Display helpers: list rendering, pagination, breadcrumb.

All rendering goes through a screen buffer. Call screen_begin() to start
collecting output, then screen_flush() to write it all at once with
cursor-home + erase-tail — no flicker.
"""

import math
import sys

from tep.i18n import _
from tep.utils import (
    bold,
    cyan,
    dim,
    format_date_list,
    get_terminal_width,
    green,
    red,
    sanitize,
    truncate,
    yellow,
)

# Screen buffer: when active, write/writeln append here instead of stdout
_screen_buf: list[str] | None = None


def screen_begin():
    """Start buffering screen output."""
    global _screen_buf
    _screen_buf = []


def screen_flush():
    """Flush buffer to terminal: cursor home, content, erase remainder."""
    global _screen_buf
    if _screen_buf is None:
        return
    content = "".join(_screen_buf)
    _screen_buf = None
    # \033[H = cursor to (1,1), \033[J = erase from cursor to end of screen
    sys.stdout.write(f"\033[H{content}\033[J")
    sys.stdout.flush()


def screen_active() -> bool:
    return _screen_buf is not None

PAGE_SIZE = 10  # items 0-9


def render_breadcrumb(parts: list[str], page: int = 0, total_pages: int = 0,
                      loading_pct: int = 0):
    """Print the breadcrumb prompt line. Always direct to stdout (interactive).
    loading_pct: 0 = idle, 1-100 = screen-specific progress."""
    from tep.bg_fetch import instance as bg
    queue = bg.pending_count() if bg else 0

    if queue > 0 and loading_pct > 0:
        indicator = yellow(f"[{queue}|{loading_pct}%]")
    elif queue > 0:
        indicator = yellow(f"[{queue}]")
    elif loading_pct > 0:
        indicator = yellow(f"[{loading_pct}%]")
    else:
        indicator = dim("[]")
    path = "/" + "/".join(parts) if parts else "/"
    if total_pages > 1:
        path += "  " + _("p. {current} of {total}").format(current=page + 1, total=total_pages)
    prompt = f"{indicator} {bold(path)} {bold(cyan('?'))} "
    sys.stdout.write(prompt)
    sys.stdout.flush()


def render_command_prompt(parts: list[str]):
    """Print the command mode prompt. Always direct to stdout."""
    prompt = build_command_prompt(parts)
    sys.stdout.write(prompt)
    sys.stdout.flush()


def build_command_prompt(parts: list[str]) -> str:
    """Build command prompt string (with ANSI codes)."""
    from tep.terminal import supports_utf8
    path = "/" + "/".join(parts) if parts else "/"
    marker = "❯" if supports_utf8() else ">"
    return f"{bold(path)} {bold(cyan(marker))} "


def paginate(items: list, page: int) -> tuple[list, int]:
    """Return (page_items, total_pages) for given page number."""
    if not items:
        return [], 0
    total_pages = math.ceil(len(items) / PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))
    start = page * PAGE_SIZE
    return items[start : start + PAGE_SIZE], total_pages


def render_list_items(items: list[str], start_index: int = 0):
    """Render numbered list items [0] .. [9]."""
    for i, item in enumerate(items):
        idx = (start_index + i) % 10
        _out(f"[{idx}] {item}\033[K\r\n")


def render_message_list(items: list[tuple], start_index: int = 0):
    """Render numbered message items. Each item is (line1, line2) or (line1, line2, line3)."""
    for i, item in enumerate(items):
        idx = (start_index + i) % 10
        _out(f"[{idx}] {item[0]}\033[K\r\n")
        _out(f"   {item[1]}\033[K\r\n")  # 3 spaces: @ occupies 2 chars inside line2
        if len(item) > 2 and item[2]:
            _out(f"     {dim(item[2])}\033[K\r\n")  # 5 spaces: aligned with date column


def render_status(text: str):
    """Show a transient status message. Works both inside and outside screen buffer."""
    global _screen_buf
    was_buffering = _screen_buf is not None
    if was_buffering:
        _screen_buf = None  # pause buffering
    sys.stdout.write(f"\033[H{dim(text)}\033[K\r\n\033[J")
    sys.stdout.flush()
    if was_buffering:
        _screen_buf = []  # restart fresh buffer for actual content


def render_hint(text: str, loading: str = ""):
    """Render hint line left-aligned in dim, with a blank line above.
    loading parameter kept for API compatibility but indicator is now
    in the breadcrumb prompt."""
    _out("\033[K\r\n")  # blank line separator
    _out(dim(text) + "\033[K\r\n")


def format_message_row(
    sender: str,
    subject: str,
    date_str: str,
    unread: bool = False,
    flagged: bool = False,
    has_attachments: bool = False,
    account_name: str = "",
    error: bool = False,
    preview: str = "",
    folder: str = "",
) -> tuple:
    """Format a message as two or three lines.

    Line 1: [N]*!subject
    Line 2:      @ YYYY-MM-DD HH:MM  Name <email>  (account)
    Line 3:      preview text (if provided)
    """
    width = get_terminal_width()
    mark = "*" if unread else " "
    flag = "!" if flagged else ""

    subject_s = truncate(sanitize(subject) or _("(no subject)"), width - 5 - len(flag))
    sender = sanitize(sender)

    if error:
        line1 = f"{mark}{bold(red(subject_s))}"
    elif flagged and unread:
        line1 = f"{mark}{yellow('!')}{bold(cyan(subject_s))}"
    elif flagged:
        line1 = f"{mark}{yellow('!')}{bold(subject_s)}"
    elif unread:
        line1 = f"{mark}{bold(cyan(subject_s))}"
    else:
        line1 = f"{mark}{bold(subject_s)}"

    # Line 2: date sender (account)
    date_s = format_date_list(date_str)
    sender_display = _format_sender_with_email(sender, red if error else dim)

    extra_parts = ""
    if folder:
        from tep.imap_client import _translate_folder_name
        fname = _translate_folder_name(folder)
        if account_name:
            extra_parts += f"  /{truncate(account_name, 10)}/{truncate(fname, 15)}"
        else:
            extra_parts += f"  /{truncate(fname, 20)}"
    elif account_name:
        extra_parts += f"  {dim(truncate(account_name, 10))}"

    # @ prefix: 2 chars before date column, so date aligns with subject
    if has_attachments:
        line2 = f"{dim('@')} {date_s}  {sender_display}{extra_parts}"
    else:
        line2 = f"  {date_s}  {sender_display}{extra_parts}"

    if preview:
        preview_s = truncate(sanitize(preview), width - 5)
        return line1, line2, preview_s
    return line1, line2


def _format_sender_with_email(sender: str, dim_fn) -> str:
    """Format sender: keep name normal, make <email> dim."""
    if "<" in sender and ">" in sender:
        name_part = sender.split("<")[0].strip().strip('"')
        email_part = "<" + sender.split("<")[1]
        if name_part:
            return f"{name_part} {dim_fn(email_part)}"
        return sender
    # Bare email or just a name
    if "@" in sender:
        return dim_fn(sender)
    return sender


def format_folder_row(name: str, unseen: int = 0) -> str:
    """Format a folder row."""
    if unseen > 0:
        return name + " - " + green(str(unseen) + " " + _("new"))
    return name


def format_account_row(name: str, unseen: int = 0, error: str | None = None) -> str:
    """Format an account row. Connection error is shown in red parens."""
    if error:
        return f"{name} ({red(error)})"
    if unseen > 0:
        return name + " - " + yellow(str(unseen) + " " + _("new"))
    return name


def _out(text: str):
    """Write to screen buffer or directly to stdout."""
    if _screen_buf is not None:
        _screen_buf.append(text)
    else:
        sys.stdout.write(text)
        sys.stdout.flush()


def write(text: str):
    _out(text)


def writeln(text: str = ""):
    # In raw terminal mode, bare \n doesn't return carriage — need \r\n
    # \033[K clears rest of line (prevents old content showing through)
    text = text.replace("\r\n", "\n").replace("\n", "\033[K\r\n")
    _out(text + "\033[K\r\n")
