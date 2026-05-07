"""Scrollable text viewer with vertical and horizontal scroll."""

from tep.display import render_hint, writeln
from tep.i18n import _
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, get_terminal_height, get_terminal_width


class TextViewScreen(Screen):
    """Scrollable text viewer with horizontal scroll support.

    Line scroll: scroll_down/up (1 line), scroll_right/left (1 col).
    Page scroll: page_down/up (screen height), page_right/left (half width).
    """

    def __init__(self, title: str, text: str, parent_crumbs: list[str]):
        self._title = title
        self._lines = text.splitlines()
        self._crumbs = parent_crumbs
        self._scroll_y = 0
        self._scroll_x = 0
        self.page = 0
        self.total_pages = 0

    def get_breadcrumb(self) -> list[str]:
        return self._crumbs + [self._title]

    def _visible_rows(self) -> int:
        return max(1, get_terminal_height() - 3)

    def render(self):
        rows = self._visible_rows()
        width = get_terminal_width()

        lines_shown = 0
        for i in range(self._scroll_y, min(self._scroll_y + rows, len(self._lines))):
            line = self._lines[i]
            if self._scroll_x > 0:
                line = line[self._scroll_x:]
            if len(line) > width - 1:
                line = line[:width - 1] + ">"
            writeln(line)
            lines_shown += 1

        remaining = len(self._lines) - self._scroll_y - lines_shown
        if remaining > 0:
            writeln(dim(_("-- {count} more lines (j/Down/Space) --").format(
                count=remaining)))
        render_hint(self.get_hint())

    def handle_key(self, key: str) -> ScreenResult:
        return ScreenResult.none()

    # --- Line-by-line scroll (j/k, arrows) ---

    def scroll_down(self):
        if self._scroll_y < len(self._lines) - 1:
            self._scroll_y += 1

    def scroll_up(self):
        if self._scroll_y > 0:
            self._scroll_y -= 1

    def scroll_right(self):
        self._scroll_x += 1

    def scroll_left(self):
        if self._scroll_x > 0:
            self._scroll_x -= 1

    # --- Page scroll (PgDn/PgUp, Ctrl+j/k, Ctrl+arrows) ---

    def page_down(self):
        rows = self._visible_rows()
        self._scroll_y = min(self._scroll_y + rows,
                             max(0, len(self._lines) - 1))

    def page_up(self):
        rows = self._visible_rows()
        self._scroll_y = max(0, self._scroll_y - rows)

    def page_right(self):
        self._scroll_x += get_terminal_width() // 2

    def page_left(self):
        half = get_terminal_width() // 2
        self._scroll_x = max(0, self._scroll_x - half)

    def get_hint(self) -> str:
        return _("q:back h:help")
