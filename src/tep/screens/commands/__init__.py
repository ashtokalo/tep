"""Unified command handlers for TUI screens.

Each command is a module with a `run(ctx, args)` function.
`ctx` is a CommandContext providing screen-independent access to
connections, config, cache, and message resolution.

Screens call `dispatch_command(screen, command)` which:
1. Resolves aliases
2. Replaces numeric indices with full message paths (/account/#uid)
3. Dispatches to the appropriate command module
"""

from tep.screens.base import ScreenResult
from tep.screens._helpers import resolve_command


class CommandContext:
    """Screen-independent context for command execution."""

    def __init__(self, screen):
        self.screen = screen
        self.config = screen.config
        self.connections = getattr(screen, "connections", {})
        self.cache = getattr(screen, "cache", None)
        self.account_id = getattr(screen, "account_id", None)

    def get_client(self, account_id=None):
        aid = account_id or self.account_id
        if aid is None:
            return None
        c = self.connections.get(aid)
        return c if c and c.connected else None

    def invalidate_folders(self, account_id=None):
        """Invalidate folder caches after folder create/delete/rename."""
        aid = account_id or self.account_id
        # Clear cached folder list so it reloads from IMAP
        if self.cache and aid:
            try:
                self.cache._conn.execute(
                    "DELETE FROM folders WHERE account_id=?", (aid,))
                self.cache._conn.commit()
            except Exception:
                pass
        # Invalidate current screen
        if hasattr(self.screen, "invalidate"):
            self.screen.invalidate()


def resolve_indices(screen, args: str) -> str:
    """Replace numeric indices in args with full message paths.
    E.g., 'delete 0 3' → 'delete /1/INBOX/#12345 /1/INBOX/#12346'.
    '*' resolves to all messages across all pages.
    If args is empty and screen has resolve_index, substitutes current item (index 0).
    Non-numeric tokens are passed through unchanged."""
    if not hasattr(screen, "resolve_index"):
        return args
    tokens = args.replace(",", " ").split()
    if not tokens:
        # No args — resolve current item only if screen is a single-message view
        if getattr(screen, "_is_single_message", False):
            path = screen.resolve_index(0)
            return path or ""
        return ""
    # * = all messages across all pages
    if "*" in tokens:
        rest = [t for t in tokens if t != "*"]
        all_paths = screen.resolve_all()
        if all_paths:
            return " ".join(all_paths + rest)
        return " ".join(rest)
    resolved = []
    for token in tokens:
        if token.lstrip("-").isdigit() and not token.startswith("/"):
            try:
                idx = int(token)
                path = screen.resolve_index(idx)
                if path:
                    resolved.append(path)
                    continue
            except (ValueError, IndexError):
                pass
        resolved.append(token)
    return " ".join(resolved)


# Command registry — lazy imports
_COMMANDS = {
    "delete": "tep.screens.commands.delete",
    "mark-read": "tep.screens.commands.mark_read",
    "mark-unread": "tep.screens.commands.mark_unread",
    "mark-important": "tep.screens.commands.mark_important",
    "mark-not-important": "tep.screens.commands.mark_not_important",
    "move": "tep.screens.commands.move",
    "copy": "tep.screens.commands.copy",
    "export": "tep.screens.commands.export",
    "grep": "tep.screens.commands.search",
    "search": "tep.screens.commands.search",
    "reply": "tep.screens.commands.reply",
    "reply-all": "tep.screens.commands.reply_all",
    "forward": "tep.screens.commands.forward",
    "compose": "tep.screens.commands.compose",
    "verify": "tep.screens.commands.verify",
    "mkdir": "tep.screens.commands.mkdir",
    "cd": "tep.screens.commands.cd",
    "help": "tep.screens.commands.help",
    "cache": "tep.screens.commands.cache",
    "linked": "tep.screens.commands.linked",
    "search-linked": "tep.screens.commands.linked",
    "search-linked-full": "tep.screens.commands.linked",
    "show-linked": "tep.screens.commands.linked",
}


def dispatch_command(screen, command: str) -> ScreenResult | None:
    """Dispatch a command string to the appropriate handler.
    Returns ScreenResult if handled, None if command not recognized
    (screen should handle it itself)."""
    cmd, args = resolve_command(command)
    if cmd not in _COMMANDS:
        return None

    # Resolve numeric indices to full paths
    args = resolve_indices(screen, args)

    # Import and call the command module
    import importlib
    module = importlib.import_module(_COMMANDS[cmd])
    ctx = CommandContext(screen)
    return module.run(ctx, cmd, args)
