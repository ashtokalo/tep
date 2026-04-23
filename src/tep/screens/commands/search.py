"""Commands: grep, search — find messages.

grep: client-side regex over From/Subject
search: server-side IMAP TEXT search (fast)

Context-aware:
- From MessagesScreen: search within current folder
- From SearchResultsScreen: nested search within results
- From FoldersScreen: search across all folders in account
"""

from tep.screens.base import ScreenResult


def run(ctx, cmd: str, args: str) -> ScreenResult:
    if not args:
        return None  # no query — fall through

    screen = ctx.screen
    imap_only = cmd == "search"

    cache = getattr(screen, "cache", ctx.cache)

    # Nested search from SearchResultsScreen
    from tep.screens.search_results import SearchResultsScreen
    if isinstance(screen, SearchResultsScreen):
        parent_pairs = list(zip(screen._results, screen._result_folders))
        return ScreenResult.push(SearchResultsScreen(
            screen.config, screen.connections,
            screen.account_id, screen.folder_raw, screen.context_name,
            args, imap_only=imap_only,
            parent_messages=parent_pairs,
            nesting_level=screen.nesting_level + 1,
            cache=cache,
        ))

    # Search from MessagesScreen (within folder)
    from tep.screens.messages import MessagesScreen
    if isinstance(screen, MessagesScreen):
        return ScreenResult.push(SearchResultsScreen(
            screen.config, screen.connections,
            screen.account_id, screen.folder_raw, screen.folder_name,
            args, imap_only=imap_only,
            cache=cache,
        ))

    # Search from FoldersScreen (all folders in account)
    from tep.screens.folders import FoldersScreen
    if isinstance(screen, FoldersScreen):
        return ScreenResult.push(SearchResultsScreen(
            screen.config, screen.connections,
            screen.account_id, None, screen._account_name,
            args, imap_only=imap_only,
            cache=cache,
        ))

    return None  # unknown screen — fall through
