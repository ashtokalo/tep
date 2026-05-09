"""Shared logic for reply, reply-all, forward."""

from tep.display import render_status, writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import red


def run_reply(ctx, cmd: str, args: str) -> ScreenResult:
    from tep.screens.commands._path import parse_message_paths

    refs, remaining = parse_message_paths(ctx.config, ctx.connections, args)
    quick_text = remaining.strip()

    if not refs:
        writeln(red(_("Specify message: account/#UID or account/folder/index")))
        return ScreenResult.none()

    ref = refs[0]  # reply/forward works on one message
    client = ctx.get_client(ref.account_id)
    if not client:
        writeln(red(_("No connection")))
        return ScreenResult.none()

    acc = ctx.config.get_account(ref.account_id)
    if not acc:
        return ScreenResult.none()

    # Fetch and parse
    render_status(_("Loading message..."))
    msg = client.fetch_message(ref.folder_raw, ref.uid)
    if not msg:
        writeln(red(_("Failed to load message")))
        return ScreenResult.none()

    from tep.mime_handler import parse_message
    parsed = parse_message(msg)

    # Build reply/forward data (pass raw msg for threading headers)
    from tep.services.compose import build_reply, build_forward
    if cmd == "forward":
        r = build_forward(parsed, raw_msg=msg)
    else:
        r = build_reply(parsed, raw_msg=msg, reply_all=(cmd == "reply-all"))

    from tep.screens._helpers import gpg_defaults
    gpg_key, gpg_sign, gpg_attach = gpg_defaults(acc)

    # Quick send (reply 0 Thanks)
    if quick_text and cmd != "forward":
        return _quick_send(ctx, acc, client, r, quick_text, parsed,
                           gpg_key, gpg_sign, gpg_attach)

    # Interactive compose
    return _interactive_compose(ctx, acc, client, r, gpg_key, gpg_sign, gpg_attach)


def _quick_send(ctx, acc, client, r, quick_text, parsed,
                gpg_key, gpg_sign, gpg_attach) -> ScreenResult:
    from tep.services.compose import send_message
    from tep.screens._helpers import handle_send_result
    from tep.utils import format_date_full, green
    from tep.input import confirm

    body = quick_text
    sig = acc.get("signature", "")
    if sig:
        body += f"\n\n{sig}"
    quoted = "\n".join(f"> {line}" for line in (parsed.text_body or "").splitlines())
    body += f"\n\n{format_date_full(parsed.date)}, {parsed.from_addr}:\n{quoted}"

    writeln(_("To: {value}").format(value=r['to']))
    writeln(_("Subject: {value}").format(value=r['subject']))
    if gpg_sign:
        writeln(_("Signature: {value}").format(value=green('GPG')))
    writeln(_("Text:"))
    writeln(body)
    if not confirm(_("Send? (y/n)")):
        return ScreenResult.none()

    to_addrs = [a.strip() for a in r["to"].split(",") if a.strip()]
    cc_addrs = [a.strip() for a in r["cc"].split(",") if a.strip()]
    html_body = ""
    if ctx.config.html_compose in ("always", "reply"):
        from tep.services.html_compose import build_html_body
        html_body = build_html_body(
            ctx.config, body, acc.get("signature", ""),
            parsed.html_body or "",
            html_signature=acc.get("html_signature", ""))
    err = send_message(acc, client, to_addrs, cc_addrs, r["subject"], body,
                       gpg_sign=gpg_sign, gpg_attach_key=gpg_attach,
                       in_reply_to=r.get("in_reply_to", ""),
                       references=r.get("references", ""),
                       html_body=html_body)
    return handle_send_result(err)


def _interactive_compose(ctx, acc, client, r, gpg_key, gpg_sign,
                         gpg_attach) -> ScreenResult:
    from tep.services.compose import compose_interactive, save_draft
    from tep.screens._helpers import send_from_result, handle_send_result

    result = compose_interactive(
        ctx.config,
        to=r["to"], cc=r["cc"], subject=r["subject"], body=r["body"],
        attachments=r.get("attachments"),
        signature=acc.get("signature", ""),
        gpg_key=gpg_key,
        gpg_sign_default=gpg_sign,
        gpg_attach_key_default=gpg_attach,
        in_reply_to=r.get("in_reply_to", ""),
        references=r.get("references", ""),
        original_html=r.get("html_body", ""),
    )
    if not result:
        return ScreenResult.none()

    if result.get("draft"):
        imap = ctx.get_client(acc.get("id", 0))
        err = save_draft(acc, imap, result)
        writeln(_("Saved to drafts.") if not err else red(err))
        return ScreenResult.none()

    imap = ctx.get_client(acc.get("id", 0))
    err = send_from_result(acc, imap, result, config=ctx.config)
    return handle_send_result(err)
