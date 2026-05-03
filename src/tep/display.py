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


_SPINNER_UTF8 = '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'
_SPINNER_ASCII = r'\|/-'


def render_breadcrumb(parts: list[str], page: int = 0, total_pages: int = 0,
                      loading_pct: int = 0):
    """Print the breadcrumb + hint line. Always direct to stdout (interactive).
    loading_pct: kept for API compatibility."""
    import time
    from tep.bg_fetch import instance as bg
    queue = bg.pending_count() if bg else 0

    path = "/" + "/".join(parts) if parts else "/"
    if total_pages > 1:
        path += "  " + _("p. {current} of {total}").format(current=page + 1, total=total_pages)

    if queue > 0:
        from tep.terminal import supports_utf8
        spinner = _SPINNER_UTF8 if supports_utf8() else _SPINNER_ASCII
        frame = spinner[int(time.time()) % len(spinner)]
        prompt = f"{yellow(frame)} {yellow(str(queue))} {bold(path)} {bold(cyan('?'))}"
    else:
        prompt = f"{bold(path)} {bold(cyan('?'))}"

    hint = f" {dim(_hint_text)}" if _hint_text else ""
    sys.stdout.write(f"\033[K\r\n{prompt}{hint} ")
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


def render_header():
    """Render application header with envelope icon and title."""
    import os, sys as _sys
    from tep import __version__

    tep_path = os.path.abspath(_sys.argv[0]) if _sys.argv else "tep"
    info = f"{dim(_('version'))} {dim(__version__)}, {dim(tep_path)}"

    # Envelope: white background, blue frame, red flap
    from tep.terminal import supports_utf8
    from tep.utils import _no_color
    # \033[47m = white bg, \033[34m = blue fg, \033[31m = red fg, \033[0m = reset
    B = "\033[34;47m"  # blue on white
    R = "\033[31;47m"  # red on white
    E = "\033[0m"      # reset

    if _no_color:
        B = R = E = ""

    if supports_utf8():
        title = "Текстовая электронная почта"
        _out(f"{B}╭───────╮{E}  {bold(title)}\033[K\r\n")
        _out(f"{B}│{R}╲_____╱{B}│{E}\033[K\r\n")
        _out(f"{B}╰───────╯{E}  {info}\033[K\r\n")
    else:
        title = "Tekstovaya elektronnaya pochta"
        _out(f"{B}+-------+{E}  {bold(title)}\033[K\r\n")
        _out(f"{B}|{R}\\_____/{B}|{E}\033[K\r\n")
        _out(f"{B}+-------+{E}  {info}\033[K\r\n")
    _out("\033[K\r\n")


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


_hint_text: str = ""


def render_hint(text: str, loading: str = ""):
    """In screen mode: save hint for breadcrumb line.
    Outside screen mode (compose preview etc.): render directly."""
    global _hint_text
    _hint_text = text
    if _screen_buf is None:
        # Not in buffered screen mode — render inline
        sys.stdout.write(f"\r\n{dim(text)}\033[K\r\n")
        sys.stdout.flush()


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
        from tep.utils import truncate_word
        margin = 20 if width > 80 else 10
        preview_s = truncate_word(sanitize(preview), width - margin)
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
