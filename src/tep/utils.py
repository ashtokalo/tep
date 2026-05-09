"""Utility functions: string truncation, date formatting, terminal size."""

import os
import shutil
from datetime import datetime
from email.utils import parsedate_to_datetime

from tep.i18n import _


def get_terminal_width() -> int:
    return shutil.get_terminal_size((80, 24)).columns


def get_terminal_height() -> int:
    return shutil.get_terminal_size((80, 24)).lines


def clear_screen():
    os.system("clear" if os.name == "posix" else "cls")


def _open_editor(path: str, config=None):
    """Open a file in the user's editor with cursor visible."""
    import sys
    if config:
        editor = config.get_editor()
    else:
        editor = os.environ.get("EDITOR", os.environ.get("VISUAL", "nano"))
    sys.stdout.write("\033[?25h")  # show cursor
    sys.stdout.flush()
    os.system(f"{editor} {path}")
    sys.stdout.write("\033[?25l")  # hide cursor
    sys.stdout.flush()


def run_editor(config=None, text: str = "", suffix: str = ".txt") -> str | None:
    """Edit text in external editor. Returns edited content or None.

    Creates a temp file with text, opens editor, reads result, cleans up."""
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w", suffix=suffix, delete=False,
                                     encoding="utf-8") as f:
        f.write(text)
        tmp = f.name
    _open_editor(tmp, config)
    try:
        with open(tmp, "r", encoding="utf-8") as f:
            result = f.read()
        os.unlink(tmp)
        return result
    except Exception:
        return None


def open_editor(path: str, config=None):
    """Open existing file in editor with cursor visible.

    For editing persistent files in-place (no temp file lifecycle)."""
    _open_editor(path, config)


import re as _re

# All control chars (C0, DEL), ESC sequences, zero-width, bidi overrides
_UNSAFE_RE = _re.compile(
    r'\x1b\[[0-9;]*[A-Za-z]'          # CSI sequences: ESC [ params letter
    r'|\x1b\][^\x07]*\x07'            # OSC sequences: ESC ] ... BEL
    r'|\x1b\][^\x1b]*\x1b\\'          # OSC sequences: ESC ] ... ESC \
    r'|\x1b[^\[\]].?'                  # other 2-char ESC sequences
    r'|\x1b'                           # bare ESC
    r'|[\x00-\x1f\x7f]'               # all C0 control chars + DEL
    r'|[\u200b\u200c\u200d\u2060\ufeff]'  # zero-width chars
    r'|[\u202a-\u202e\u2066-\u2069]'   # bidi overrides
)


def collapse_blank_lines(text: str) -> str:
    """Replace multiple consecutive blank lines with a single blank line."""
    # Normalize lines containing only whitespace or invisible chars to empty
    text = _BLANK_LINE_RE.sub('', text)
    # Collapse 3+ newlines into 2 (one blank line)
    return _re.sub(r'\n{3,}', '\n\n', text)


# Line consisting entirely of whitespace / invisible Unicode characters
_BLANK_LINE_RE = _re.compile(
    r'^['
    r'\t '                              # tab, space
    r'\xa0'                             # NBSP
    r'\u200b\u200c\u200d\u2060\ufeff'   # zero-width chars
    r'\u202a-\u202e\u2066-\u2069'       # bidi overrides
    r'\u2000-\u200a'                    # Unicode spaces (en/em/thin/etc.)
    r'\u205f\u3000'                     # medium math space, ideographic space
    r'\u2800'                           # Braille Pattern Blank
    r'\u00ad'                           # soft hyphen
    r'\u180e'                           # Mongolian vowel separator
    r'\u2028\u2029'                     # line/paragraph separator
    r'\ufff9-\ufffb'                    # interlinear annotation anchors
    r'\U000e0001\U000e0020-\U000e007f'  # tag characters
    r']+$', flags=_re.MULTILINE
)


def sanitize(text: str) -> str:
    """Replace control characters, escape sequences, and invisible chars with spaces.
    Applied to email data (subject, sender) BEFORE our ANSI formatting.
    Prevents line breaks and terminal escape injection."""
    return _UNSAFE_RE.sub(' ', text)


def _ellipsis() -> str:
    from tep.terminal import supports_utf8
    return "…" if supports_utf8() else "..."


def truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    if width <= 1:
        return text[:width]
    e = _ellipsis()
    return text[: width - len(e)] + e


def truncate_word(text: str, width: int) -> str:
    """Truncate text at word boundary to fit within width."""
    if len(text) <= width:
        return text
    if width <= 1:
        return text[:width]
    e = _ellipsis()
    # Find last space within limit
    cut = text.rfind(" ", 0, width - len(e) + 1)
    if cut > 0:
        return text[:cut] + e
    return text[: width - len(e)] + e


def message_eml_filename(uid: str, subject: str) -> str:
    """Build a safe filename for exporting a message as .eml.
    Always prefixed with UID so messages with identical subjects don't overwrite."""
    safe = "".join(c if c.isalnum() or c in " -_." else "_"
                   for c in (subject or "message"))[:50].strip() or "message"
    uid_prefix = (uid or "").strip() or "msg"
    return f"{uid_prefix}-{safe}.eml"


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    if size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.0f} Kb"
    return f"{size_bytes / (1024 * 1024):.1f} Mb"


def format_date(date_value) -> str:
    """Format date for message list display. Accepts datetime, string, or None."""
    months_short = [
        _("Jan"), _("Feb"), _("Mar"), _("Apr"), _("May"), _("Jun"),
        _("Jul"), _("Aug"), _("Sep"), _("Oct"), _("Nov"), _("Dec"),
    ]
    if date_value is None:
        return ""
    if isinstance(date_value, str):
        try:
            date_value = parsedate_to_datetime(date_value)
        except Exception:
            return date_value[:10]
    if isinstance(date_value, datetime):
        now = datetime.now(date_value.tzinfo)
        if date_value.date() == now.date():
            return date_value.strftime("%H:%M")
        if date_value.year == now.year:
            return f"{date_value.day:02d} {months_short[date_value.month - 1]}"
        return f"{date_value.day:02d} {months_short[date_value.month - 1]} {date_value.year}"
    return str(date_value)


def format_date_list(date_value) -> str:
    """Format date as YYYY-MM-DD HH:MM for message list."""
    if date_value is None:
        return ""
    if isinstance(date_value, str):
        try:
            date_value = parsedate_to_datetime(date_value)
        except Exception:
            return date_value[:16]
    if isinstance(date_value, datetime):
        return date_value.strftime("%Y-%m-%d %H:%M")
    return str(date_value)


def format_date_full(date_value) -> str:
    """Format date for message reader header."""
    from tep.i18n import _
    months = [
        _("January"), _("February"), _("March"), _("April"),
        _("May"), _("June"), _("July"), _("August"),
        _("September"), _("October"), _("November"), _("December"),
    ]
    if date_value is None:
        return ""
    if isinstance(date_value, str):
        try:
            date_value = parsedate_to_datetime(date_value)
        except Exception:
            return date_value
    if isinstance(date_value, datetime):
        return (
            f"{date_value.day} {months[date_value.month - 1]} "
            f"{date_value.year}, {date_value.strftime('%H:%M')}"
        )
    return str(date_value)


# ANSI color helpers

_no_color = os.environ.get("NO_COLOR") is not None


def _wrap(code: str, text: str) -> str:
    if _no_color:
        return text
    return f"\033[{code}m{text}\033[0m"


def bold(text: str) -> str:
    return _wrap("1", text)


def dim(text: str) -> str:
    return _wrap("2", text)


def green(text: str) -> str:
    return _wrap("32", text)


def yellow(text: str) -> str:
    return _wrap("33", text)


def red(text: str) -> str:
    return _wrap("31", text)


def cyan(text: str) -> str:
    return _wrap("36", text)


def blue(text: str) -> str:
    return _wrap("34", text)


def white(text: str) -> str:
    return _wrap("97", text)


def underline(text: str) -> str:
    return _wrap("4", text)


def format_email_addr(text: str) -> str:
    """Format email address string: underline the email part, keep name as-is.
    Handles 'Name <email>', bare 'email', and comma-separated lists."""
    import re
    if not text:
        return text

    def _fmt_single(addr: str) -> str:
        addr = addr.strip()
        if not addr:
            return addr
        # Name <email> format
        m = re.match(r'^(.*?)\s*<([^>]+)>(.*)$', addr)
        if m:
            name, email, rest = m.group(1), m.group(2), m.group(3)
            name = name.strip().strip('"')
            if name:
                return f"{name} <{underline(email)}>{rest}"
            return f"<{underline(email)}>{rest}"
        # Bare email
        if "@" in addr:
            return underline(addr)
        return addr

    # Handle comma-separated lists
    parts = text.split(",")
    return ", ".join(_fmt_single(p) for p in parts)


def render_markdown(text: str) -> str:
    """Render basic Markdown to ANSI terminal output.
    Supports: # headings, **bold**, *italic*, `code`, --- separator."""
    import re
    lines = []
    for line in text.splitlines():
        # Headings
        if line.startswith("### "):
            lines.append(bold(line[4:]))
            continue
        if line.startswith("## "):
            lines.append(bold(cyan(line[3:])))
            continue
        if line.startswith("# "):
            lines.append(bold(cyan(line[2:])))
            continue
        # Horizontal rule
        if re.match(r'^-{3,}\s*$', line):
            lines.append(dim("─" * 40))
            continue
        # Inline formatting
        line = re.sub(r'\*\*(.+?)\*\*', lambda m: bold(m.group(1)), line)
        line = re.sub(r'(?<!\*)\*([^*]+?)\*(?!\*)', lambda m: _wrap("3", m.group(1)), line)  # italic
        line = re.sub(r'`([^`]+?)`', lambda m: cyan(m.group(1)), line)
        lines.append(line)
    return "\n".join(lines)
