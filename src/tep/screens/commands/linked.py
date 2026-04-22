"""Command: linked — show messages linked to current message (thread).

Quick key: l (in reader)
Shows related messages found via Message-ID, In-Reply-To, References headers.
"""

from tep.display import writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import dim


def run(ctx, cmd: str, args: str) -> ScreenResult:
    screen = ctx.screen

    # Only works in reader
    linked_uids = getattr(screen, "_linked_uids", [])
    if not linked_uids:
        writeln(dim(_("No linked messages.")))
        return ScreenResult.none()

    from tep.screens.messages import MessagesScreen

    folder_raw = getattr(screen, "folder_raw", "INBOX")
    account_id = ctx.account_id

    linked_screen = MessagesScreen(
        ctx.config, ctx.connections,
        account_id, folder_raw,
        _("Linked: {subject}").format(
            subject=getattr(screen, "msg_info", None).subject[:30]
            if getattr(screen, "msg_info", None) else ""),
        cache=ctx.cache,
    )
    # Pre-set UIDs, prevent bg refresh from overwriting them
    linked_screen._all_uids = linked_uids
    linked_screen._uids_loaded = True
    linked_screen._static_uids = True
    linked_screen.total_pages = max(1, (len(linked_uids) + 9) // 10)

    return ScreenResult.push(linked_screen)
