"""Command: help — show help text.

Usage: help           — general help
       help delete     — help for delete command
       help topics     — list available topics
"""

from tep.display import writeln
from tep.i18n import _, load_text, list_help_topics
from tep.screens.base import ScreenResult
from tep.utils import dim, red, yellow


def run(ctx, cmd: str, args: str) -> ScreenResult:
    topic = args.strip()

    if topic == "topics":
        topics = list_help_topics()
        if topics:
            writeln(_("Available help topics:"))
            for t in topics:
                writeln(f"  help {t}")
        else:
            writeln(dim(_("No help topics available.")))
        return ScreenResult.none()

    if topic:
        text = load_text(f"help_{topic}")
        if not text:
            writeln(red(_("Unknown topic: {topic}").format(topic=topic)))
            writeln(dim(_("Type 'help topics' for available topics.")))
            return ScreenResult.none()
    else:
        # Screen-specific help, fallback to base
        help_id = getattr(ctx, "help_id", "")
        text = ""
        if help_id:
            text = load_text(f"help_screen_{help_id}")
        if not text:
            text = load_text("help_screen")

    if not text:
        writeln(red(_("No help available.")))
        return ScreenResult.none()

    # Return text for the app to display in full-screen mode
    result = ScreenResult.none()
    result.data = {"help_text": text}
    return result
