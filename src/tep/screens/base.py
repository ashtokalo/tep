"""Base screen class and common types."""

from enum import Enum, auto

from tep.i18n import _


class Action(Enum):
    """Screen action results."""
    NONE = auto()         # No action, stay on current screen
    QUIT = auto()         # Go up one level
    MENU = auto()         # Go to main menu
    PUSH = auto()         # Push a new screen
    REPLACE = auto()      # Replace current screen
    EXIT = auto()         # Exit the application


class ScreenResult:
    """Result from screen handle_key or run."""
    __slots__ = ("action", "screen", "data")

    def __init__(self, action: Action = Action.NONE, screen=None, data=None):
        self.action = action
        self.screen = screen
        self.data = data

    @staticmethod
    def none():
        return ScreenResult(Action.NONE)

    @staticmethod
    def quit():
        return ScreenResult(Action.QUIT)

    @staticmethod
    def menu():
        return ScreenResult(Action.MENU)

    @staticmethod
    def push(screen):
        return ScreenResult(Action.PUSH, screen=screen)

    @staticmethod
    def replace(screen):
        return ScreenResult(Action.REPLACE, screen=screen)

    @staticmethod
    def exit_app():
        return ScreenResult(Action.EXIT)


class Screen:
    """Base class for all screens."""

    modified = False  # Set to True when screen made changes (delete/move)
    _bg_loading = False  # True while background fetch in progress
    help_id = ""  # Override for screen-specific help (help_screen_{id}.md)

    def get_breadcrumb(self) -> list[str]:
        """Return breadcrumb path parts."""
        return ["tep"]

    def render(self):
        """Render the screen content (without prompt)."""
        pass

    def handle_key(self, key: str) -> ScreenResult:
        """Handle a keypress. Returns a ScreenResult."""
        return ScreenResult.none()

    def handle_command(self, command: str) -> ScreenResult:
        """Handle a text command from : mode.
        Dispatches to unified commands first, subclasses can override
        for screen-specific handling."""
        from tep.screens.commands import dispatch_command
        result = dispatch_command(self, command)
        if result is not None:
            return result
        return ScreenResult.none()

    def get_hint(self) -> str:
        """Return hint text for the bottom line."""
        return _("q:back h:help")

    def resolve_index(self, idx: int) -> str | None:
        """Resolve on-screen index to a full message path (/account/folder/#uid).
        Override in screens that display message lists."""
        return None

    def resolve_all(self) -> list[str]:
        """Resolve all messages (all pages) to full paths.
        Override in screens with _all_uids for * wildcard support."""
        return []

    def on_messages_deleted(self, deleted: set):
        """Called after delete command removes messages.
        deleted: set of (account_id, folder_raw, uid) tuples.
        Override to update local state."""
        pass

    def on_messages_moved(self, moved: set):
        """Called after move command moves messages.
        moved: set of (account_id, folder_raw, uid) tuples.
        Override to update local state."""
        pass

    def on_messages_marked(self, refs: set, field: str, value):
        """Called after mark command changes a message field.
        refs: set of (account_id, folder_raw, uid).
        field: 'unread' or 'flagged'. value: new value.
        Override to update local state."""
        pass

    def on_bg_result(self, key: tuple, result, error: str | None) -> bool:
        """Handle a background task result. Returns True if screen changed."""
        return False

    def get_loading_text(self) -> str:
        """Deprecated — use get_loading_progress()."""
        return _("(loading...)") if self._bg_loading else ""

    def get_loading_progress(self) -> int:
        """Return loading progress: 0 = idle, 1-100 = in progress."""
        return 50 if self._bg_loading else 0
