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


def set_terminal_title(title: str):
    """Set terminal window title via OSC escape sequence."""
    sys.stdout.write(f"\033]0;{title}\007")
    sys.stdout.flush()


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
        prompt = f"{_T.spinner}{frame} {str(queue)}{_E} {_T.bold}{path} {_T.prompt_marker}?{_E}"
    else:
        prompt = f"{_T.bold}{path} {_T.prompt_marker}?{_E}"

    hint = f" {_T.muted}{_hint_text}{_E}" if _hint_text else ""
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
    return f"{_T.bold}{path} {_T.prompt_marker}{marker}{_E} "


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
    info = f"{_T.muted}{_('version')} {__version__}, {tep_path}{_E}"

    from tep.terminal import supports_utf8
    B = _T.envelope_frame
    R = _T.envelope_flap
    E = _E

    if supports_utf8():
        title = "Текстовая электронная почта"
        _out(f"{B}╭───────╮{E}  {_T.bold}{title}{E}\033[K\r\n")
        _out(f"{B}│{R}╲_____╱{B}│{E}\033[K\r\n")
        _out(f"{B}╰───────╯{E}  {info}\033[K\r\n")
    else:
        title = "Tekstovaya elektronnaya pochta"
        _out(f"{B}+-------+{E}  {_T.bold}{title}{E}\033[K\r\n")
        _out(f"{B}|{R}\\_____/{B}|{E}\033[K\r\n")
        _out(f"{B}+-------+{E}  {info}\033[K\r\n")
    _out("\033[K\r\n")


import re as _re

_ANSI_RE = _re.compile(r"\033\[[0-9;]*[A-Za-z]")

# Import theme colors (aliased for brevity in rendering code)
from tep.theme import theme as _T

_BG_EVEN = _T.list_bg_even
_BG_ODD = _T.list_bg_odd
_DIM_EVEN = _T.list_dim_even
_DIM_ODD = _T.list_dim_odd
_PRV_EVEN = _T.list_preview_even
_PRV_ODD = _T.list_preview_odd
_BD = _T.border
_BD_TOP = _T.border_top
_BD_BOT = _T.border_bottom
_E = _T.reset


def _char_width(ch: str) -> int:
    """Terminal display width of a single character (context-free).
    For FE0F see _visible_len which handles it in context."""
    import unicodedata
    cp = ord(ch)
    cat = unicodedata.category(ch)
    # Zero-width: combining marks, format chars, ZWJ, text VS (FE0E)
    if cat.startswith("M") or cp == 0x200D or cp == 0xFE0E:
        return 0
    # Format chars (Cf) except FE0F which is handled in _visible_len
    if cat == "Cf" and cp != 0xFE0F:
        return 0
    eaw = unicodedata.east_asian_width(ch)
    if eaw in ("W", "F"):
        return 2
    # Emoji in supplementary planes (U+1F000+) — width probed at startup
    if cp >= 0x1F000:
        from tep.terminal import emoji_extra_width
        return 2 + emoji_extra_width()
    return 1


def _visible_len(text: str) -> int:
    """Display width of text: strips ANSI, accounts for wide/zero-width chars.
    FE0F (emoji VS16) after a wide char adds 0, otherwise adds 1."""
    clean = _ANSI_RE.sub("", text)
    width = 0
    prev_wide = False
    for ch in clean:
        cp = ord(ch)
        if cp == 0xFE0F:
            # VS16 after wide char: already emoji-width, add 0
            # VS16 after narrow char: forces emoji presentation, add 1
            if not prev_wide:
                width += 1
            prev_wide = False
            continue
        cw = _char_width(ch)
        width += cw
        prev_wide = cw >= 2
    return width


def _truncate_ansi(text: str, max_width: int) -> str:
    """Truncate text with ANSI codes to fit max_width visible columns."""
    from tep.utils import _ellipsis
    e = _ellipsis()
    e_len = len(e)
    result = []
    vis = 0
    prev_wide = False
    i = 0
    while i < len(text):
        # Skip ANSI sequences
        m = _ANSI_RE.match(text, i)
        if m:
            result.append(m.group())
            i = m.end()
            continue
        ch = text[i]
        cp = ord(ch)
        if cp == 0xFE0F:
            cw = 0 if prev_wide else 1
            prev_wide = False
        else:
            cw = _char_width(ch)
            prev_wide = cw >= 2
        if cw > 0 and vis + cw > max_width - e_len:
            result.append(e)
            break
        result.append(ch)
        vis += cw
        i += 1
    else:
        # No truncation needed
        return text
    # Close any open ANSI with reset
    return "".join(result) + _E


def _pad_row(text: str, width: int, bg: str) -> str:
    """Wrap text in background color, pad to width with 1-char margins.
    Replaces \\033[0m inside text with bg restore so background persists."""
    inner = width - 2  # 1 space left + 1 space right
    # Safety: truncate if text exceeds inner width
    text = _truncate_ansi(text, inner)
    # Replace resets inside text to keep row background
    text = text.replace("\033[0m", f"\033[0m{bg}")
    vlen = _visible_len(text)
    pad = max(0, inner - vlen)
    return f"{bg} {text}{' ' * pad} {_E}"



def _border_top(width: int, utf8: bool) -> str:
    if utf8:
        return f"{_BD_TOP}{'▁' * width}{_E}"
    return f"{_BD_TOP}{'_' * width}{_E}"


def _border_bottom(width: int, utf8: bool) -> str:
    if utf8:
        return f"{_BD_BOT}{'▔' * width}{_E}"
    return ""


def render_list_items(items: list[str], start_index: int = 0):
    """Render numbered list items [0] .. [9] with border and zebra stripes."""
    from tep.terminal import supports_utf8
    from tep.utils import _no_color

    if _no_color:
        for i, item in enumerate(items):
            idx = (start_index + i) % 10
            _out(f"[{idx}] {item}\033[K\r\n")
        return

    utf8 = supports_utf8()
    width = get_terminal_width()

    _out(_border_top(width, utf8) + "\033[K\r\n")
    for i, item in enumerate(items):
        idx = (start_index + i) % 10
        bg = _BG_EVEN if i % 2 == 0 else _BG_ODD
        _out(_pad_row(f"[{idx}] {item}", width, bg) + "\033[K\r\n")
    _out(_border_bottom(width, utf8) + "\033[K\r\n")


def render_message_list(items: list[tuple], start_index: int = 0):
    """Render numbered message items with border and zebra stripes."""
    from tep.terminal import supports_utf8
    from tep.utils import _no_color

    if _no_color:
        for i, item in enumerate(items):
            idx = (start_index + i) % 10
            _out(f"[{idx}] {item[0]}\033[K\r\n")
            _out(f"   {item[1]}\033[K\r\n")
            if len(item) > 2 and item[2]:
                _out(f"     {dim(item[2])}\033[K\r\n")
        return

    utf8 = supports_utf8()
    width = get_terminal_width()

    _out(_border_top(width, utf8) + "\033[K\r\n")
    for i, item in enumerate(items):
        idx = (start_index + i) % 10
        bg = _BG_EVEN if i % 2 == 0 else _BG_ODD
        bg_dim = _DIM_EVEN if i % 2 == 0 else _DIM_ODD
        _out(_pad_row(f"[{idx}] {item[0]}", width, bg) + "\033[K\r\n")
        _out(_pad_row(f"   {item[1]}", width, bg_dim) + "\033[K\r\n")
        if len(item) > 2 and item[2]:
            bg_prv = _PRV_EVEN if i % 2 == 0 else _PRV_ODD
            _out(_pad_row(f"     \033[3m{item[2]}\033[23m", width, bg_prv) + "\033[K\r\n")
    _out(_border_bottom(width, utf8) + "\033[K\r\n")


def render_status(text: str):
    """Show a transient status message. Works both inside and outside screen buffer."""
    global _screen_buf
    was_buffering = _screen_buf is not None
    if was_buffering:
        _screen_buf = None  # pause buffering
    sys.stdout.write(f"\033[H{_T.muted}{text}{_E}\033[K\r\n\033[J")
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
        sys.stdout.write(f"\r\n{_T.muted}{text}{_E}\033[K\r\n")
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
        line1 = f"{mark}{_T.error}{subject_s}{_E}"
    elif flagged and unread:
        line1 = f"{mark}{_T.warning}!{_E}{_T.accent}{subject_s}{_E}"
    elif flagged:
        line1 = f"{mark}{_T.warning}!{_E}{subject_s}"
    elif unread:
        line1 = f"{mark}{_T.accent}{subject_s}{_E}"
    else:
        line1 = f"{mark}{subject_s}"

    # Line 2: date sender (account)
    date_s = format_date_list(date_str)
    _dim_fn = (lambda t: f"{_T.error}{t}{_E}") if error else (lambda t: f"{_T.muted}{t}{_E}")
    sender_display = _format_sender_with_email(sender, _dim_fn)

    extra_parts = ""
    if folder:
        from tep.imap_client import _translate_folder_name
        fname = _translate_folder_name(folder)
        if account_name:
            extra_parts += f"  /{truncate(account_name, 10)}/{truncate(fname, 15)}"
        else:
            extra_parts += f"  /{truncate(fname, 20)}"
    elif account_name:
        extra_parts += f"  {_T.muted}{truncate(account_name, 10)}{_E}"

    # @ prefix: 2 chars before date column, so date aligns with subject
    if has_attachments:
        line2 = f"{_T.muted}@{_E} {date_s}  {sender_display}{extra_parts}"
    else:
        line2 = f"  {date_s}  {sender_display}{extra_parts}"

    if preview:
        return line1, line2, sanitize(preview)
    return line1, line2


def _format_sender_with_email(sender: str, dim_fn) -> str:
    """Format sender: keep name normal, make <email> dim + underlined."""
    ul = _T.underline
    ul_e = _E
    if "<" in sender and ">" in sender:
        name_part = sender.split("<")[0].strip().strip('"')
        email_addr = sender.split("<")[1].rstrip(">").strip()
        if name_part:
            return f"{name_part} {dim_fn('<' + ul + email_addr + ul_e + '>')}"
        return f"<{ul}{email_addr}{ul_e}>"
    # Bare email or just a name
    if "@" in sender:
        return dim_fn(f"{ul}{sender}{ul_e}")
    return sender


def format_folder_row(name: str, unseen: int = 0) -> str:
    """Format a folder row."""
    if unseen > 0:
        return f"{name} - {_T.success}{unseen} {_('new')}{_E}"
    return name


def format_account_row(name: str, unseen: int = 0, error: str | None = None) -> str:
    """Format an account row. Connection error is shown in red parens."""
    if error:
        return f"{name} ({_T.error}{error}{_E})"
    if unseen > 0:
        return f"{name} - {_T.warning}{unseen} {_('new')}{_E}"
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
