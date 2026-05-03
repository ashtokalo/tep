"""Command: verify — verify PGP signature on a message.

Usage: verify               — verify current message (reader)
       verify /1/INBOX/#123 — verify specific message
"""

from tep.display import render_status, writeln
from tep.i18n import _
from tep.screens.base import ScreenResult
from tep.utils import green, red, yellow


def run(ctx, cmd: str, args: str) -> ScreenResult:
    from tep.screens.commands._path import parse_message_paths

    refs, rest = parse_message_paths(ctx.config, ctx.connections, args)
    screen = ctx.screen

    # If reader has the message already parsed — use it directly
    if not refs and hasattr(screen, "_parsed") and screen._parsed:
        return _verify_on_screen(screen)

    # Otherwise load by path
    if not refs:
        writeln(red(_("Specify message to verify")))
        return ScreenResult.none()

    ref = refs[0]
    client = ctx.get_client(ref.account_id)
    if not client:
        writeln(red(_("No connection")))
        return ScreenResult.none()

    render_status(_("Loading message..."))
    msg = client.fetch_message(ref.folder_raw, ref.uid)
    if not msg:
        writeln(red(_("Failed to load message")))
        return ScreenResult.none()

    from tep.mime_handler import parse_message
    parsed = parse_message(msg)
    return _verify_parsed(parsed, msg)


def _verify_on_screen(screen) -> ScreenResult:
    """Verify using reader's already-parsed message."""
    parsed = screen._parsed
    raw_msg = getattr(screen, "_raw_msg", None)

    # Try re-detection if not detected as signed
    if not parsed.pgp_signed and raw_msg:
        from tep.mime_handler import _handle_pgp
        _handle_pgp(raw_msg, parsed)

    if not parsed.pgp_signed:
        ct = raw_msg.get_content_type() if raw_msg else "?"
        parsed.signature_status = _("none (Content-Type: {ct})").format(ct=ct)
        screen._build_lines()
        return ScreenResult.none()

    _do_verify(parsed)
    screen._build_lines()

    # Offer keyserver fetch if key not found
    result = getattr(screen, "_last_verify_result", None)
    if result and result.get("error") == "no_key" and result.get("key_id"):
        _offer_keyserver_fetch(screen, result["key_id"])

    return ScreenResult.none()


def _verify_parsed(parsed, raw_msg) -> ScreenResult:
    """Verify a standalone parsed message (not on reader screen)."""
    if not parsed.pgp_signed:
        ct = raw_msg.get_content_type() if raw_msg else "?"
        writeln(_("Message has no PGP signature (Content-Type: {ct})").format(ct=ct))
        return ScreenResult.none()

    _do_verify(parsed)

    sig = parsed.signature_status
    if sig == _("verified"):
        info = f" ({parsed.signature_info})" if parsed.signature_info else ""
        writeln(green(_("Signature: verified{info}").format(info=info)))
    elif _("key not found") in sig:
        writeln(yellow(_("Signature: {status}").format(status=sig)))
    else:
        writeln(red(_("Signature: {status}").format(status=sig)))

    from tep.input import confirm
    confirm(_("Press any key"))
    return ScreenResult.none()


def _do_verify(parsed):
    """Run GPG verification on parsed message."""
    if parsed.pgp_signed_data and parsed.pgp_signature:
        from tep.services.gpg import verify_mime
        result = verify_mime(parsed.pgp_signed_data, parsed.pgp_signature)
        _apply_result(parsed, result)
    elif parsed.pgp_inline_blocks:
        from tep.services.gpg import verify_inline
        for btype, block in parsed.pgp_inline_blocks:
            if btype == "signed":
                result = verify_inline(block)
                _apply_result(parsed, result)
                return


def _apply_result(parsed, result):
    if result["valid"]:
        parsed.signature_status = _("verified")
        if result.get("uid"):
            parsed.signature_info = result["uid"]
    elif result.get("error") == "no_key":
        key_id = result.get("key_id", "")
        parsed.signature_status = (_("key not found ({key_id})").format(key_id=key_id)
                                   if key_id else _("key not found"))
        parsed.signature_info = ""
    else:
        parsed.signature_status = _("invalid")
        parsed.signature_info = ""


def _offer_keyserver_fetch(screen, key_id: str):
    from tep.input import confirm
    if confirm(_("Download key {key_id} from keyserver? (y/n)").format(key_id=key_id)):
        from tep.services.gpg import recv_from_keyserver
        render_status(_("Searching key..."))
        found, msg = recv_from_keyserver(key_id)
        if found:
            writeln(green(_("Key downloaded. Re-verifying...")))
            _do_verify(screen._parsed)
            screen._build_lines()
        else:
            writeln(red(_("Key not found on keyserver.")))
