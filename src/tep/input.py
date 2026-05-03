"""Raw terminal input: key reading, escape sequence handling."""

import os
import select
import sys
import termios
import tty


# Key constants
KEY_ENTER = "enter"
KEY_ESCAPE = "escape"
KEY_BACKSPACE = "backspace"
KEY_SPACE = "space"
KEY_UP = "up"
KEY_DOWN = "down"
KEY_LEFT = "left"
KEY_RIGHT = "right"
KEY_PAGE_UP = "page_up"
KEY_PAGE_DOWN = "page_down"
KEY_HOME = "home"
KEY_END = "end"
KEY_DELETE = "delete"
KEY_CTRL_LEFT = "ctrl_left"
KEY_CTRL_RIGHT = "ctrl_right"
KEY_SHIFT_TAB = "shift_tab"

_fd = sys.stdin.fileno()


_CURSOR_HIDE = "\033[?25l"
_CURSOR_SHOW = "\033[?25h"


def hide_cursor():
    """Hide the terminal cursor."""
    sys.stdout.write(_CURSOR_HIDE)
    sys.stdout.flush()


def show_cursor():
    """Show the terminal cursor."""
    sys.stdout.write(_CURSOR_SHOW)
    sys.stdout.flush()


class RawTerminal:
    """Context manager for raw terminal mode."""

    def __init__(self):
        self._old_settings = None

    def __enter__(self):
        self._old_settings = termios.tcgetattr(_fd)
        tty.setraw(_fd)
        from tep.terminal import detect
        detect()
        hide_cursor()
        return self

    def __exit__(self, *args):
        show_cursor()
        if self._old_settings is not None:
            termios.tcsetattr(_fd, termios.TCSADRAIN, self._old_settings)
            self._old_settings = None


def _read_byte() -> int:
    """Read a single byte from stdin fd, bypassing Python's TextIOWrapper buffer."""
    return os.read(_fd, 1)[0]


def wait_for_key(timeout: float = 1.0, extra_fds: list | None = None) -> bool:
    """Wait up to timeout seconds for a keypress or extra_fds activity.
    Returns True if stdin has a key available."""
    fds = [_fd]
    if extra_fds:
        fds.extend(extra_fds)
    r, _, _ = select.select(fds, [], [], timeout)
    return _fd in r


def _has_byte(timeout: float = 0) -> bool:
    """Check if stdin fd has data available within timeout seconds."""
    r, _, _ = select.select([_fd], [], [], timeout)
    return bool(r)


def _read_utf8_char(first_byte: int) -> str:
    """Read a full UTF-8 character given its first byte."""
    if first_byte < 0x80:
        return chr(first_byte)
    if first_byte & 0xE0 == 0xC0:
        b2 = _read_byte()
        return bytes([first_byte, b2]).decode("utf-8", errors="replace")
    if first_byte & 0xF0 == 0xE0:
        b2 = _read_byte()
        b3 = _read_byte()
        return bytes([first_byte, b2, b3]).decode("utf-8", errors="replace")
    if first_byte & 0xF8 == 0xF0:
        b2 = _read_byte()
        b3 = _read_byte()
        b4 = _read_byte()
        return bytes([first_byte, b2, b3, b4]).decode("utf-8", errors="replace")
    return chr(first_byte)


def read_key() -> str:
    """Read a single keypress in raw mode. Must be called inside RawTerminal context.

    Uses os.read() to bypass Python's TextIOWrapper buffering,
    ensuring select() correctly detects escape sequences vs bare Escape.

    Returns a key constant (KEY_*) or a single character string.
    """
    b = _read_byte()

    if b == 0x0D or b == 0x0A:  # \r or \n
        return KEY_ENTER
    if b == 0x7F or b == 0x08:  # DEL or BS
        return KEY_BACKSPACE
    if b == 0x20:  # space
        return KEY_SPACE
    if b == 0x03:  # Ctrl+C
        return "\x03"

    if b == 0x1B:  # Escape
        if not _has_byte(0.05):
            return KEY_ESCAPE
        b2 = _read_byte()
        if b2 == 0x5B:  # [  — CSI sequence
            b3 = _read_byte()
            if b3 == 0x41:  # A
                return KEY_UP
            if b3 == 0x42:  # B
                return KEY_DOWN
            if b3 == 0x43:  # C
                return KEY_RIGHT
            if b3 == 0x44:  # D
                return KEY_LEFT
            if b3 == 0x48:  # H
                return KEY_HOME
            if b3 == 0x46:  # F
                return KEY_END
            if b3 == 0x5A:  # Z — Shift+Tab
                return KEY_SHIFT_TAB
            if b3 == 0x33:  # 3 — Delete: \x1b[3~
                _read_byte()  # consume ~
                return KEY_DELETE
            if b3 == 0x35:  # 5 — Page Up: \x1b[5~
                _read_byte()  # consume ~
                return KEY_PAGE_UP
            if b3 == 0x36:  # 6 — Page Down: \x1b[6~
                _read_byte()  # consume ~
                return KEY_PAGE_DOWN
            if b3 == 0x31:  # 1 — modified keys: \x1b[1;5C etc
                b4 = _read_byte()
                if b4 == 0x3B:  # ;
                    b5 = _read_byte()  # modifier (5=Ctrl)
                    b6 = _read_byte()  # direction
                    if b5 == 0x35:  # Ctrl
                        if b6 == 0x43:  # C — Ctrl+Right
                            return KEY_CTRL_RIGHT
                        if b6 == 0x44:  # D — Ctrl+Left
                            return KEY_CTRL_LEFT
                        if b6 == 0x41:  # A — Ctrl+Up (ignore, not Escape)
                            return KEY_UP
                        if b6 == 0x42:  # B — Ctrl+Down (ignore, not Escape)
                            return KEY_DOWN
                # Consume rest of unknown sequence
                while _has_byte(0.01):
                    _read_byte()
                return KEY_ESCAPE
            # Unknown CSI — consume remaining bytes
            while _has_byte(0.01):
                _read_byte()
            return KEY_ESCAPE
        if b2 == 0x4F:  # O — SS3 sequence
            b3 = _read_byte()
            if b3 == 0x48:
                return KEY_HOME
            if b3 == 0x46:
                return KEY_END
            return KEY_ESCAPE
        # Alt+key — treat as escape
        return KEY_ESCAPE

    # Regular character — decode UTF-8
    return _read_utf8_char(b)


def check_cancel() -> bool:
    """Non-blocking check if user pressed Escape, q/й, or Ctrl+C.
    Returns True if cancel was requested. Consumes the key."""
    if not _has_byte(0):
        return False
    key = read_key()
    if key == KEY_ESCAPE or key == "\x03":
        return True
    # q in any layout
    from tep.commands import translate_layout
    if translate_layout(key) == "q":
        return True
    return False


def read_line_raw(prompt: str = ":", prefill: str = "",
                   history=None) -> str | None:
    """Read a line with full editing. Returns None if cancelled.

    Supports: ←→ cursor, Home/End, Ctrl+←→ word jump, Backspace/Delete,
    Ctrl+U/K/W, ↑↓ history (if provided).
    """
    from tep.line_editor import LineEditor
    return LineEditor().read(prompt, prefill=prefill, history=history)


def confirm(message: str) -> bool:
    """Show y/n confirmation. Returns True if user pressed 'y'.
    Handles keyboard layouts via translate_layout."""
    from tep.commands import translate_layout
    sys.stdout.write(f"{message} ")
    sys.stdout.flush()
    key = read_key()
    translated = translate_layout(key)
    result = translated in ("y", "Y")
    sys.stdout.write("\r\n")
    sys.stdout.flush()
    return result


def read_input_cooked(prompt: str, prefill: str | None = None,
                      completer: "callable | None" = None,
                      multival: bool = True) -> str | None:
    """Read a line with full editing. Returns None if cancelled.
    completer: optional callback(text) -> list[str] for Tab completion.
    multival: split on comma (email fields) vs full text (file paths)."""
    from tep.line_editor import LineEditor
    return LineEditor().read(prompt, prefill=prefill or "",
                             completer=completer, multival=multival)


def path_completer(query: str) -> list[str]:
    """Tab-completion callback for file path input."""
    if not query:
        return ["~/"]

    expanded = os.path.expanduser(query)

    if os.path.isdir(expanded) and expanded.endswith("/"):
        parent = expanded
        name_prefix = ""
    else:
        parent = os.path.dirname(expanded) or "."
        name_prefix = os.path.basename(expanded)

    if not os.path.isdir(parent):
        return []

    try:
        entries = os.listdir(parent)
    except (PermissionError, OSError):
        return []

    # Skip hidden files unless prefix starts with dot
    if not name_prefix.startswith("."):
        entries = [e for e in entries if not e.startswith(".")]

    # Case-insensitive prefix filter
    if name_prefix:
        lp = name_prefix.lower()
        entries = [e for e in entries if e.lower().startswith(lp)]

    if not entries:
        return []

    # Directories first, then alphabetically
    entries.sort(key=lambda e: (not os.path.isdir(os.path.join(parent, e)),
                                e.lower()))

    home = os.path.expanduser("~")
    results = []
    for entry in entries:
        full = os.path.join(parent, entry)
        if query.startswith("~"):
            if full == home:
                display = "~"
            elif full.startswith(home + "/"):
                display = "~" + full[len(home):]
            else:
                display = full
        else:
            display = full
        if display.startswith("./"):
            display = display[2:]
        if os.path.isdir(full):
            display = display.rstrip("/") + "/"
        results.append(display)

    return results


def read_password(prompt: str = "") -> str | None:
    """Read password without echo. Returns None if cancelled."""
    from tep.line_editor import LineEditor
    if not prompt:
        from tep.i18n import _
        prompt = _("Password: ")
    return LineEditor().read(prompt, hidden=True)
