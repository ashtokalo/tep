"""Scrollable text viewer for converted attachments."""

from tep.display import render_hint, writeln
from tep.i18n import _
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, get_terminal_height, get_terminal_width


class TextViewScreen(Screen):
    """Scrollable text viewer for converted attachments."""

    def __init__(self, title: str, text: str, parent_crumbs: list[str]):
        self._title = title
        self._lines = text.splitlines()
        self._crumbs = parent_crumbs
        self._scroll_offset = 0
        self.page = 0
        self.total_pages = 0

    def get_breadcrumb(self) -> list[str]:
        return self._crumbs + [self._title]

    @staticmethod
    def _screen_lines(text: str, width: int) -> int:
        import re
        clean = re.sub(r"\033\[[0-9;]*m", "", text)
        if not clean:
            return 1
        return max(1, (len(clean) + width - 1) // width)

    def _visible_line_count(self) -> int:
        term_height = get_terminal_height() - 3
        term_width = get_terminal_width()
        screen_rows = 0
        count = 0
        for i in range(self._scroll_offset, len(self._lines)):
            rows = self._screen_lines(self._lines[i], term_width)
            if screen_rows + rows > term_height:
                break
            screen_rows += rows
            count += 1
        return max(count, 1)

    def render(self):
        term_height = get_terminal_height() - 3
        term_width = get_terminal_width()
        screen_rows = 0
        lines_shown = 0
        for i in range(self._scroll_offset, len(self._lines)):
            line = self._lines[i]
            rows = self._screen_lines(line, term_width)
            if screen_rows + rows > term_height:
                break
            writeln(line)
            screen_rows += rows
            lines_shown += 1
        remaining = len(self._lines) - self._scroll_offset - lines_shown
        if remaining > 0:
            writeln(dim(_("-- {count} more lines (j/Down/Space) --").format(count=remaining)))
        render_hint(self.get_hint())

    def handle_key(self, key: str) -> ScreenResult:
        return ScreenResult.none()

    def scroll_down(self):
        count = self._visible_line_count()
        if self._scroll_offset + count < len(self._lines):
            self._scroll_offset += count

    def scroll_up(self):
        count = self._visible_line_count()
        self._scroll_offset = max(0, self._scroll_offset - count)

    def get_hint(self) -> str:
        return _("q:back j/k:scroll")
