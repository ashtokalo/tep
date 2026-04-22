"""Command: cd — navigate between screens.

Usage: cd /           — main screen (accounts)
       cd /1          — account 1 folders
       cd /1/Входящие — folder
       cd ..          — up one level
       cd ../spam     — up one, then enter 'spam'
"""

from tep.screens.base import Action, ScreenResult


def run(ctx, cmd: str, args: str) -> ScreenResult:
    if not args.strip():
        return None

    path = args.strip()

    # Return a ScreenResult with navigation data for app to process
    result = ScreenResult(Action.NONE)
    result.data = {"cd": path}
    return result
