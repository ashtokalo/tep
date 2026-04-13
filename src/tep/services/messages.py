"""Message list service — fetch page with headers, extra info, preview."""

from tep.imap_client import ImapClient, MessageInfo


def fetch_page(client: ImapClient, folder_raw: str, uids: list[bytes],
               page: int, page_size: int,
               with_preview: bool = False) -> tuple[list[MessageInfo], dict]:
    """Fetch one page of message headers + extra info.

    Returns (messages, extra_dict) where extra_dict is {uid: {"preview": str, "has_attachments": bool}}.
    """
    start = (page - 1) * page_size
    page_uids = uids[start:start + page_size]

    if not page_uids:
        return [], {}

    messages = client.fetch_headers(folder_raw, page_uids)
    extra = {}
    if messages:
        extra = client.fetch_extra_info(folder_raw, page_uids, with_preview=with_preview)
        for msg in messages:
            info = extra.get(msg.uid, {})
            msg.has_attachments = info.get("has_attachments", False)
            msg.preview = info.get("preview", "")

    return messages, extra
