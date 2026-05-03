"""Command: compose — new message or edit draft.

Usage: compose              — blank new message
       compose /1/Drafts/#123  — open draft for editing
"""

from tep.display import render_status, writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import red


def run(ctx, cmd: str, args: str) -> ScreenResult:
    from tep.screens.commands._path import parse_message_paths

    refs, rest = parse_message_paths(ctx.config, ctx.connections, args)

    if refs:
        # Compose from draft
        return _compose_from_draft(ctx, refs[0])

    # Blank compose (no path) — needs account context
    acc = ctx.config.get_account(ctx.account_id) if ctx.account_id else None
    if not acc and ctx.config.accounts:
        acc = ctx.config.accounts[0]
    if not acc:
        writeln(red(_("No configured accounts")))
        return ScreenResult.none()

    return _compose_blank(ctx, acc)


def _compose_blank(ctx, acc) -> ScreenResult:
    from tep.services.compose import compose_interactive, save_draft
    from tep.screens._helpers import gpg_defaults, send_from_result, handle_send_result

    render_status(_("New message"))
    gpg_key, gpg_sign, gpg_attach = gpg_defaults(acc)
    result = compose_interactive(
        ctx.config,
        signature=acc.get("signature", ""),
        gpg_key=gpg_key,
        gpg_sign_default=gpg_sign,
        gpg_attach_key_default=gpg_attach,
    )
    if not result:
        return ScreenResult.none()

    aid = acc.get("id", 0)
    imap = ctx.get_client(aid)

    if result.get("draft"):
        err = save_draft(acc, imap, result)
        writeln(_("Saved to drafts.") if not err else red(err))
        return ScreenResult.none()

    err = send_from_result(acc, imap, result, config=ctx.config)
    return handle_send_result(err)


def _compose_from_draft(ctx, ref) -> ScreenResult:
    """Open compose with fields from a draft message."""
    client = ctx.get_client(ref.account_id)
    if not client:
        writeln(red(_("No connection")))
        return ScreenResult.none()

    acc = ctx.config.get_account(ref.account_id)
    if not acc:
        return ScreenResult.none()

    render_status(_("Loading draft..."))
    msg = client.fetch_message(ref.folder_raw, ref.uid)
    if not msg:
        writeln(red(_("Failed to load message")))
        return ScreenResult.none()

    from tep.mime_handler import parse_message
    parsed = parse_message(msg)
    att_list = [(a.filename, a.data) for a in parsed.attachments]

    # Extract flags from headers
    priority = False
    raw_priority = msg.get("X-Priority", "") or msg.get("Importance", "")
    if "1" in raw_priority or "high" in raw_priority.lower():
        priority = True
    read_receipt = bool(msg.get("Disposition-Notification-To"))

    gpg_sign = msg.get("X-Tep-GPG-Sign", "").lower() == "yes"
    gpg_encrypt = msg.get("X-Tep-GPG-Encrypt", "").lower() == "yes"
    gpg_attach_draft = msg.get("X-Tep-GPG-Attach-Key", "").lower() == "yes"
    html_compose_draft = msg.get("X-Tep-HTML-Compose", "").lower() == "yes"

    from tep.screens._helpers import gpg_defaults
    gpg_key, gpg_sign_acc, gpg_attach_acc = gpg_defaults(acc)
    gpg_sign_default = gpg_sign or gpg_sign_acc

    from tep.services.encoding import decode_header
    bcc_raw = decode_header(msg.get("Bcc", ""))

    from tep.services.compose import compose_interactive, save_draft
    result = compose_interactive(
        ctx.config,
        to=parsed.to_addr, cc=parsed.cc_addr,
        subject=parsed.subject, body=parsed.text_body or "",
        bcc=bcc_raw, attachments=att_list,
        priority=priority, read_receipt=read_receipt,
        skip_input=True, is_draft=True,
        gpg_key=gpg_key,
        gpg_sign_default=gpg_sign_default,
        gpg_encrypt_default=gpg_encrypt,
        gpg_attach_key_default=gpg_attach_draft or gpg_attach_acc,
        html_compose_default=html_compose_draft,
    )
    if not result:
        return ScreenResult.none()

    imap = ctx.get_client(ref.account_id)

    if result.get("draft"):
        err = save_draft(acc, imap, result)
        if err:
            writeln(red(err))
        else:
            client.delete_message(ref.folder_raw, ref.uid)
            ctx.screen.modified = True
            writeln(_("Saved to drafts (old draft deleted)."))
        return ScreenResult.none()

    from tep.screens._helpers import send_from_result, handle_send_result
    err = send_from_result(acc, imap, result, config=ctx.config)

    def _on_sent():
        client.delete_message(ref.folder_raw, ref.uid)
        ctx.screen.modified = True

    return handle_send_result(err, _("Sent! (draft deleted)"),
                              on_success=_on_sent)
