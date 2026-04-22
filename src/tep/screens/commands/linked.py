"""Command: linked — show messages linked to current message (thread).

Quick key: l (in reader)
Shows related messages found via Message-ID, In-Reply-To, References headers.
Searches across current folder, Sent, and INBOX.
"""

from tep.display import writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import dim


def run(ctx, cmd: str, args: str) -> ScreenResult:
    screen = ctx.screen

    linked_by_folder = getattr(screen, "_linked_by_folder", {})
    if not linked_by_folder:
        writeln(dim(_("No linked messages.")))
        return ScreenResult.none()

    # Merge all UIDs across folders into a flat list,
    # keeping track of which folder each UID belongs to
    all_uids = []
    uid_to_folder = {}  # uid_bytes → folder_raw
    for folder_raw, uids in linked_by_folder.items():
        for uid in uids:
            if uid not in uid_to_folder:
                all_uids.append(uid)
                uid_to_folder[uid] = folder_raw

    if not all_uids:
        writeln(dim(_("No linked messages.")))
        return ScreenResult.none()

    from tep.screens.messages import MessagesScreen

    account_id = ctx.account_id
    # Use current folder as primary (for header loading)
    folder_raw = getattr(screen, "folder_raw", "INBOX")

    linked_screen = MessagesScreen(
        ctx.config, ctx.connections,
        account_id, folder_raw,
        _("Linked: {subject}").format(
            subject=getattr(screen, "msg_info", None).subject[:30]
            if getattr(screen, "msg_info", None) else ""),
        cache=ctx.cache,
    )
    linked_screen._all_uids = all_uids
    linked_screen._uids_loaded = True
    linked_screen._static_uids = True
    linked_screen._uid_folders = uid_to_folder
    linked_screen.total_pages = max(1, (len(all_uids) + 9) // 10)

    return ScreenResult.push(linked_screen)
