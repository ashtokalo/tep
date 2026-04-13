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

_fd = sys.stdin.fileno()


class RawTerminal:
    """Context manager for raw terminal mode."""

    def __init__(self):
        self._old_settings = None

    def __enter__(self):
        self._old_settings = termios.tcgetattr(_fd)
        tty.setraw(_fd)
        return self

    def __exit__(self, *args):
        if self._old_settings is not None:
            termios.tcsetattr(_fd, termios.TCSADRAIN, self._old_settings)
            self._old_settings = None


def _read_byte() -> int:
    """Read a single byte from stdin fd, bypassing Python's TextIOWrapper buffer."""
    return os.read(_fd, 1)[0]


def wait_for_key(timeout: float = 1.0) -> bool:
    """Wait up to timeout seconds for a keypress. Returns True if key is available."""
    r, _, _ = select.select([_fd], [], [], timeout)
    return bool(r)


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
            if b3 == 0x35:  # 5 — Page Up: \x1b[5~
                _read_byte()  # consume ~
                return KEY_PAGE_UP
            if b3 == 0x36:  # 6 — Page Down: \x1b[6~
                _read_byte()  # consume ~
                return KEY_PAGE_DOWN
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


def read_line_raw(prompt: str = ":", prefill: str = "") -> str | None:
    """Read a line in raw mode with echo. Returns None if cancelled with Escape.

    Prompt is assumed to already be on screen (via render_command_prompt).
    Only the editable buffer (prefill + user input) is managed here.
    Uses ANSI escape: \\033[K (erase to end of line) to avoid corrupting prompt.
    """
    sys.stdout.write(prompt + prefill)
    sys.stdout.flush()
    buf = prefill
    # Save cursor position after prompt using the length of what we just wrote
    # We'll redraw only the buffer portion using \b and \033[K
    while True:
        key = read_key()
        if key == KEY_ENTER:
            sys.stdout.write("\r\n")
            sys.stdout.flush()
            return buf
        if key == KEY_ESCAPE or key == "\x03":
            # Erase buffer: move back len(buf) chars, clear to end of line
            sys.stdout.write("\b" * len(buf) + "\033[K")
            sys.stdout.flush()
            return None
        if key == KEY_BACKSPACE:
            if buf:
                buf = buf[:-1]
                # Move back one char, erase to end of line, rewrite nothing
                sys.stdout.write("\b \b")
                sys.stdout.flush()
            continue
        if key == KEY_SPACE:
            buf += " "
            sys.stdout.write(" ")
            sys.stdout.flush()
        elif isinstance(key, str) and len(key) >= 1 and key not in (
            KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT,
            KEY_PAGE_UP, KEY_PAGE_DOWN, KEY_HOME, KEY_END,
        ):
            buf += key
            sys.stdout.write(key)
            sys.stdout.flush()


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


def read_input_cooked(prompt: str) -> str | None:
    """Read a line in raw mode with echo. Escape/Ctrl+C cancels and returns None."""
    sys.stdout.write(prompt)
    sys.stdout.flush()
    buf = ""
    while True:
        key = read_key()
        if key == KEY_ENTER:
            sys.stdout.write("\r\n")
            sys.stdout.flush()
            return buf
        if key == KEY_ESCAPE or key == "\x03":
            sys.stdout.write("\b" * len(buf) + "\033[K")
            sys.stdout.flush()
            return None
        if key == KEY_BACKSPACE:
            if buf:
                buf = buf[:-1]
                sys.stdout.write("\b \b")
                sys.stdout.flush()
            continue
        if key == KEY_SPACE:
            buf += " "
            sys.stdout.write(" ")
            sys.stdout.flush()
        elif isinstance(key, str) and len(key) >= 1 and key not in (
            KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT,
            KEY_PAGE_UP, KEY_PAGE_DOWN, KEY_HOME, KEY_END,
        ):
            buf += key
            sys.stdout.write(key)
            sys.stdout.flush()


def read_password(prompt: str = "Пароль: ") -> str | None:
    """Read password in raw mode without echo. Escape/Ctrl+C cancels and returns None."""
    sys.stdout.write(prompt)
    sys.stdout.flush()
    buf = ""
    while True:
        key = read_key()
        if key == KEY_ENTER:
            sys.stdout.write("\r\n")
            sys.stdout.flush()
            return buf
        if key == KEY_ESCAPE or key == "\x03":  # Escape or Ctrl+C
            sys.stdout.write("\r" + " " * (len(prompt) + len(buf) + 2) + "\r")
            sys.stdout.flush()
            return None
        if key == KEY_BACKSPACE:
            if buf:
                buf = buf[:-1]
            continue
        if key == KEY_SPACE:
            buf += " "
        elif isinstance(key, str) and len(key) >= 1 and key not in (
            KEY_UP, KEY_DOWN, KEY_LEFT, KEY_RIGHT,
            KEY_PAGE_UP, KEY_PAGE_DOWN, KEY_HOME, KEY_END,
        ):
            buf += key
