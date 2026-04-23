"""Commands: linked, search-linked, search-linked-full, show-linked.

Quick key: l (in reader) → dispatches to search or show depending on state.
"""

from tep.display import writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import dim


def run(ctx, cmd: str, args: str) -> ScreenResult:
    """Dispatcher — routes to the right sub-command."""
    screen = ctx.screen

    if cmd == "show-linked":
        return _show_linked(screen, ctx)

    if cmd == "search-linked-full":
        return _search(screen, "full")

    if cmd == "search-linked":
        return _search(screen, "quick")

    # cmd == "linked" — smart dispatch via l key
    # Has results → show them
    if getattr(screen, "_linked_by_folder", {}):
        return _show_linked(screen, ctx)
    # Search in progress → do nothing (progress visible on screen)
    if getattr(screen, "_linked_searching", False):
        return ScreenResult.none()
    # No data yet → start search
    return _search(screen, "quick")


def _search(screen, mode: str) -> ScreenResult:
    """Start linked search in background."""
    if not hasattr(screen, "_do_start_linked_search"):
        return ScreenResult.none()
    if getattr(screen, "_linked_searching", False):
        return ScreenResult.none()
    screen._linked_loaded = False
    screen._do_start_linked_search(mode)
    return ScreenResult.none()


def _show_linked(screen, ctx) -> ScreenResult:
    """Open the linked messages list.
    Fetches headers synchronously for the small number of linked messages."""
    linked_by_folder = getattr(screen, "_linked_by_folder", {})
    if not linked_by_folder:
        writeln(dim(_("No linked messages.")))
        return ScreenResult.none()

    # Collect (folder, uid_bytes) pairs
    items = []
    for folder_raw, uids in linked_by_folder.items():
        for uid in uids:
            items.append((folder_raw, uid))

    if not items:
        writeln(dim(_("No linked messages.")))
        return ScreenResult.none()

    # Fetch headers for all linked messages (typically 2-10, fast)
    from tep.imap_client import MessageInfo
    from tep.display import render_status
    render_status(_("Loading linked messages..."))

    messages: list[tuple[MessageInfo, str]] = []  # (msg, folder_raw)
    client = ctx.connections.get(ctx.account_id)
    if client:
        # Group by folder for efficient fetch
        by_folder: dict[str, list[bytes]] = {}
        for folder, uid in items:
            by_folder.setdefault(folder, []).append(uid)
        for folder, uids in by_folder.items():
            try:
                fetched = client.fetch_headers(folder, uids)
                for m in fetched:
                    messages.append((m, folder))
            except Exception:
                pass

    if not messages:
        writeln(dim(_("No linked messages.")))
        return ScreenResult.none()

    # Sort by date
    messages.sort(key=lambda x: x[0].date, reverse=True)

    # Build a simple MessagesScreen with pre-loaded data
    from tep.screens.messages import MessagesScreen
    from tep.display import PAGE_SIZE
    import math

    all_uids = []
    uid_to_folder = {}
    for msg, folder in messages:
        uid_b = msg.uid.encode() if isinstance(msg.uid, str) else msg.uid
        all_uids.append(uid_b)
        uid_to_folder[uid_b] = folder

    linked_screen = MessagesScreen(
        ctx.config, ctx.connections,
        ctx.account_id,
        getattr(screen, "folder_raw", "INBOX"),
        _("Linked: {subject}").format(
            subject=getattr(screen, "msg_info", None).subject[:30]
            if getattr(screen, "msg_info", None) else ""),
        cache=ctx.cache,
    )
    linked_screen._all_uids = all_uids
    linked_screen._uids_loaded = True
    linked_screen._static_uids = True
    linked_screen._uid_folders = uid_to_folder
    linked_screen.total_pages = max(1, math.ceil(len(all_uids) / PAGE_SIZE))

    # Pre-populate page messages so no bg fetch needed
    page_msgs = [msg for msg, folder in messages[:PAGE_SIZE]]
    linked_screen._page_messages = page_msgs
    linked_screen._cached_page = 0

    # Cache headers for future visits
    if ctx.cache:
        from tep.cache import _crypto_params
        salt, enc = _crypto_params(ctx.config)
        for msg, folder in messages:
            ctx.cache.set_messages(ctx.account_id, folder, [
                {"uid": msg.uid, "sender": msg.sender,
                 "subject": msg.subject, "date": msg.date,
                 "unread": msg.unread, "flagged": msg.flagged,
                 "has_attachments": getattr(msg, "has_attachments", False),
                 "size": msg.size, "preview": getattr(msg, "preview", "")}
            ], salt=salt, encrypt=enc)

    return ScreenResult.push(linked_screen)
