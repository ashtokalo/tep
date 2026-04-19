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
             hidden: bool = False,
             completer: "callable | None" = None) -> str | None:
        """Read a line with full editing support.

        completer: optional callback(text) -> list[str] for Tab completion.
        Returns the entered string on Enter, or None on Esc/Ctrl+C.
        """
        buf = list(prefill)
        cursor = len(buf)       # cursor position in buf
        hist_idx = len(history.items) if history else 0
        saved_buf = ""          # saved current input when browsing history
        _comp_items: list[str] = []
        _comp_idx = -1
        _comp_saved = ""  # original text before completion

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
                if key == KEY_ESCAPE and _comp_idx >= 0:
                    # Cancel completion — restore original text
                    buf = list(_comp_saved)
                    cursor = len(buf)
                    _comp_items = []
                    _comp_idx = -1
                    _comp_saved = ""
                    self._draw(prompt, buf, cursor, hidden)
                    continue
                # Erase the line
                self._erase(prompt, buf)
                return None

            # Cursor movement
            if key == KEY_LEFT:
                if cursor > 0:
                    cursor -= 1
                    self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_RIGHT:
                if cursor < len(buf):
                    cursor += 1
                    self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_HOME or key == KEY_CTRL_A:
                cursor = 0
                self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_END or key == KEY_CTRL_E:
                cursor = len(buf)
                self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_CTRL_LEFT:
                cursor = self._word_left(buf, cursor)
                self._draw(prompt, buf, cursor, hidden)
                continue

            if key == KEY_CTRL_RIGHT:
                cursor = self._word_right(buf, cursor)
                self._draw(prompt, buf, cursor, hidden)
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

            # Tab / Shift+Tab completion
            from tep.input import KEY_SHIFT_TAB
            if (key == "\t" or key == KEY_SHIFT_TAB) and completer and not hidden:
                text = "".join(buf)
                # Get the last token (after last comma for email fields)
                last_comma = text.rfind(",")
                if last_comma >= 0:
                    prefix = text[:last_comma + 1] + " "
                    query = text[last_comma + 1:].strip()
                else:
                    prefix = ""
                    query = text.strip()
                if query:
                    if _comp_idx >= 0 and _comp_items:
                        # Cycle through completions
                        if key == KEY_SHIFT_TAB:
                            _comp_idx = (_comp_idx - 1) % len(_comp_items)
                        else:
                            _comp_idx = (_comp_idx + 1) % len(_comp_items)
                    else:
                        _comp_saved = "".join(buf)
                        _comp_items = completer(query)
                        if key == KEY_SHIFT_TAB:
                            _comp_idx = len(_comp_items) - 1 if _comp_items else -1
                        else:
                            _comp_idx = 0 if _comp_items else -1
                    if _comp_idx >= 0 and _comp_items:
                        new_text = prefix + _comp_items[_comp_idx]
                        buf = list(new_text)
                        cursor = len(buf)
                        self._draw(prompt, buf, cursor, hidden)
                continue

            # Any other key resets completion state
            if key != "\t" and key != KEY_SHIFT_TAB:
                _comp_items = []
                _comp_idx = -1
                _comp_saved = ""

            # Character input
            if key == KEY_SPACE:
                key = " "
            if isinstance(key, str) and len(key) == 1 and ord(key) >= 32:
                buf.insert(cursor, key)
                cursor += 1
                self._draw(prompt, buf, cursor, hidden)

    @staticmethod
    def _visible_len(s: str) -> int:
        """Length of string without ANSI escape codes."""
        import re
        return len(re.sub(r"\033\[[0-9;]*[A-Za-z]", "", s))

    def _get_term_width(self) -> int:
        try:
            from tep.utils import get_terminal_width
            return get_terminal_width()
        except Exception:
            return 80

    def _draw(self, prompt: str, buf: list[str], cursor: int, hidden: bool):
        """Redraw the entire line and position cursor."""
        text = "*" * len(buf) if hidden else "".join(buf)
        full = prompt + text
        prompt_len = self._visible_len(prompt)
        width = self._get_term_width()

        # Move cursor up to the first line
        total_len = prompt_len + len(text)
        cur_row = getattr(self, "_prev_wrap_lines", 0)
        if cur_row > 0:
            sys.stdout.write(f"\033[{cur_row}A")

        # Write from start of first line
        sys.stdout.write(f"\r{full}")

        # How many lines the content occupies
        wrap_lines = max(0, (total_len - 1) // width) if width > 0 else 0

        # Clear remainder of last content line + any leftover lines below
        sys.stdout.write("\033[J")

        # Position cursor
        abs_pos = prompt_len + (cursor if not hidden else min(cursor, len(buf)))
        cursor_row = abs_pos // width if width > 0 else 0
        cursor_col = abs_pos % width if width > 0 else abs_pos
        # Move from end of content to cursor position
        lines_from_end = wrap_lines - cursor_row
        if lines_from_end > 0:
            sys.stdout.write(f"\033[{lines_from_end}A")
        elif lines_from_end < 0:
            sys.stdout.write(f"\033[{-lines_from_end}B")
        sys.stdout.write(f"\r\033[{cursor_col + 1}G")
        sys.stdout.flush()

        # Track cursor row (not wrap_lines!) — next _draw needs to go
        # up from cursor position, not from end of content
        self._prev_wrap_lines = cursor_row

    def _erase(self, prompt: str, buf: list[str]):
        """Erase the input line."""
        width = self._get_term_width()
        total = self._visible_len(prompt) + len(buf)
        prev_lines = getattr(self, "_prev_wrap_lines", 0)
        if prev_lines > 0:
            sys.stdout.write(f"\033[{prev_lines}A")
        sys.stdout.write("\r\033[J")
        self._prev_wrap_lines = 0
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
