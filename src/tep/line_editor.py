"""Universal line editor with cursor navigation, word movement, and history.

Replaces read_line_raw, read_input_cooked, read_password with a single tool.
Works in raw terminal mode (os.read).

Usage:
    editor = LineEditor()
    result = editor.read("prompt: ")                     # basic input
    result = editor.read(":", prefill="delete ")         # pre-filled
    result = editor.read(":", history=cmd_history)        # with ↑↓ history
    result = editor.read("Password: ", hidden=True)      # no echo
    # Returns str on Enter, None on Esc/Ctrl+C
"""

import sys

from tep.input import (
    KEY_BACKSPACE,
    KEY_END,
    KEY_ENTER,
    KEY_ESCAPE,
    KEY_HOME,
    KEY_LEFT,
    KEY_RIGHT,
    KEY_UP,
    KEY_DOWN,
    KEY_SPACE,
    read_key,
)

# Additional key constants for Ctrl combos
KEY_CTRL_A = "\x01"
KEY_CTRL_C = "\x03"
KEY_CTRL_E = "\x05"
KEY_CTRL_K = "\x0b"
KEY_CTRL_U = "\x15"
KEY_CTRL_W = "\x17"
KEY_DELETE = "delete"     # \033[3~

# Ctrl+Left/Right send \033[1;5D / \033[1;5C — detected in read_key as special
KEY_CTRL_LEFT = "ctrl_left"
KEY_CTRL_RIGHT = "ctrl_right"


class InputHistory:
    """Stores command history for ↑↓ navigation. Persists to file."""

    def __init__(self, path: str | None = None, max_size: int = 500):
        self._items: list[str] = []
        self._max = max_size
        self._path = path
        if path:
            self._load()

    def _load(self):
        try:
            from pathlib import Path
            p = Path(self._path)
            if p.exists():
                lines = p.read_text(encoding="utf-8").splitlines()
                self._items = lines[-self._max:]
        except Exception:
            pass

    def save(self):
        if not self._path:
            return
        try:
            from pathlib import Path
            p = Path(self._path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("\n".join(self._items[-self._max:]) + "\n",
                        encoding="utf-8")
        except Exception:
            pass

    def add(self, line: str):
        if line and (not self._items or self._items[-1] != line):
            self._items.append(line)
            if len(self._items) > self._max:
                self._items.pop(0)
            self.save()

    @property
    def items(self) -> list[str]:
        return self._items


class LineEditor:
    """Universal line editor for raw terminal mode."""

    def read(self, prompt: str = "", prefill: str = "",
             history: InputHistory | None = None,
             hidden: bool = False) -> str | None:
        """Read a line with full editing support.

        Returns the entered string on Enter, or None on Esc/Ctrl+C.
        """
        buf = list(prefill)
        cursor = len(buf)       # cursor position in buf
        hist_idx = len(history.items) if history else 0
        saved_buf = ""          # saved current input when browsing history

        self._draw(prompt, buf, cursor, hidden)

        while True:
            key = read_key()

            if key == KEY_ENTER:
                sys.stdout.write("\r\n")
                sys.stdout.flush()
                result = "".join(buf)
                if history and result:
                    history.add(result)
                return result

            if key == KEY_ESCAPE or key == KEY_CTRL_C:
                # Erase the line
                self._erase(prompt, buf)
                return None

            # Cursor movement
            if key == KEY_LEFT:
                if cursor > 0:
                    cursor -= 1
                    self._move_cursor(prompt, cursor)
                continue

            if key == KEY_RIGHT:
                if cursor < len(buf):
                    cursor += 1
                    self._move_cursor(prompt, cursor)
                continue

            if key == KEY_HOME or key == KEY_CTRL_A:
                cursor = 0
                self._move_cursor(prompt, cursor)
                continue

            if key == KEY_END or key == KEY_CTRL_E:
                cursor = len(buf)
                self._move_cursor(prompt, cursor)
                continue

            if key == KEY_CTRL_LEFT:
                cursor = self._word_left(buf, cursor)
                self._move_cursor(prompt, cursor)
                continue

            if key == KEY_CTRL_RIGHT:
                cursor = self._word_right(buf, cursor)
                self._move_cursor(prompt, cursor)
                continue

            # Deletion
            if key == KEY_BACKSPACE:
                if cursor > 0:
                    buf.pop(cursor - 1)
                    cursor -= 1
                    self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_DELETE:
                if cursor < len(buf):
                    buf.pop(cursor)
                    self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_CTRL_U:
                # Clear entire line
                buf.clear()
                cursor = 0
                self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_CTRL_K:
                # Delete from cursor to end
                del buf[cursor:]
                self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_CTRL_W:
                # Delete word backward
                new_cursor = self._word_left(buf, cursor)
                del buf[new_cursor:cursor]
                cursor = new_cursor
                self._draw(prompt, buf, cursor, hidden)
                continue

            # History
            if key == KEY_UP and history:
                if hist_idx > 0:
                    if hist_idx == len(history.items):
                        saved_buf = "".join(buf)
                    hist_idx -= 1
                    buf = list(history.items[hist_idx])
                    cursor = len(buf)
                    self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_DOWN and history:
                if hist_idx < len(history.items):
                    hist_idx += 1
                    if hist_idx == len(history.items):
                        buf = list(saved_buf)
                    else:
                        buf = list(history.items[hist_idx])
                    cursor = len(buf)
                    self._draw(prompt, buf, cursor, hidden)
                continue

            # Character input
            if key == KEY_SPACE:
                key = " "
            if isinstance(key, str) and len(key) == 1 and ord(key) >= 32:
                buf.insert(cursor, key)
                cursor += 1
                if hidden:
                    self._draw(prompt, buf, cursor, hidden)
                elif cursor == len(buf):
                    # Append at end — just print the char
                    sys.stdout.write(key)
                    sys.stdout.flush()
                else:
                    # Insert in middle — redraw from cursor
                    self._draw(prompt, buf, cursor, hidden)

    @staticmethod
    def _visible_len(s: str) -> int:
        """Length of string without ANSI escape codes."""
        import re
        return len(re.sub(r"\033\[[0-9;]*[A-Za-z]", "", s))

    def _draw(self, prompt: str, buf: list[str], cursor: int, hidden: bool):
        """Redraw the entire line and position cursor."""
        text = "*" * len(buf) if hidden else "".join(buf)
        sys.stdout.write(f"\r{prompt}{text}\033[K")
        col = self._visible_len(prompt) + (cursor if not hidden else min(cursor, len(buf)))
        sys.stdout.write(f"\r\033[{col + 1}G")
        sys.stdout.flush()

    def _move_cursor(self, prompt: str, cursor: int):
        """Move cursor to position without redrawing."""
        col = self._visible_len(prompt) + cursor
        sys.stdout.write(f"\r\033[{col + 1}G")
        sys.stdout.flush()

    def _erase(self, prompt: str, buf: list[str]):
        """Erase the input line."""
        total = self._visible_len(prompt) + len(buf)
        sys.stdout.write("\r" + " " * total + "\r")
        sys.stdout.flush()

    @staticmethod
    def _word_left(buf: list[str], cursor: int) -> int:
        """Find position of previous word boundary."""
        pos = cursor
        # Skip spaces
        while pos > 0 and buf[pos - 1] == " ":
            pos -= 1
        # Skip word chars
        while pos > 0 and buf[pos - 1] != " ":
            pos -= 1
        return pos

    @staticmethod
    def _word_right(buf: list[str], cursor: int) -> int:
        """Find position of next word boundary."""
        pos = cursor
        # Skip word chars
        while pos < len(buf) and buf[pos] != " ":
            pos += 1
        # Skip spaces
        while pos < len(buf) and buf[pos] == " ":
            pos += 1
        return pos
