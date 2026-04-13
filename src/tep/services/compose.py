"""Compose and send emails — unified logic for all send paths."""

import os
import tempfile

from tep.config import Config


def open_editor_and_parse(config: Config, to: str = "", cc: str = "",
                          subject: str = "", body: str = "") -> dict | None:
    """Open $EDITOR with pre-filled email, return parsed result or None if cancelled.

    Returns dict: {"to": [str], "cc": [str], "subject": str, "body": str}
    or None if editor produced empty/no recipients.
    """
    content = f"To: {to}\nCc: {cc}\nSubject: {subject}\n\n{body}"

    with tempfile.NamedTemporaryFile(mode="w", suffix=".eml", delete=False,
                                     encoding="utf-8") as f:
        f.write(content)
        tmp = f.name

    editor = config.get_editor()
    os.system(f"{editor} {tmp}")

    try:
        with open(tmp, "r", encoding="utf-8") as f:
            edited = f.read()
        os.unlink(tmp)
    except Exception:
        return None

    return parse_email_content(edited, subject)


def parse_email_content(content: str, default_subject: str = "") -> dict | None:
    """Parse edited email content into components.

    Returns dict: {"to": [str], "cc": [str], "subject": str, "body": str}
    or None if no recipients.
    """
    header_part, _, body_part = content.partition("\n\n")
    headers = {}
    for line in header_part.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip()] = v.strip()

    to_addrs = [a.strip() for a in headers.get("To", "").split(",") if a.strip()]
    cc_addrs = [a.strip() for a in headers.get("Cc", "").split(",") if a.strip()]
    subject = headers.get("Subject", default_subject)

    if not to_addrs:
        return None

    return {
        "to": to_addrs,
        "cc": cc_addrs,
        "subject": subject,
        "body": body_part,
    }


def send_message(config_account: dict, imap_client,
                 to_addrs: list[str], cc_addrs: list[str],
                 subject: str, body: str) -> str | None:
    """Send email and save to Sent folder. Returns error or None."""
    from tep.smtp_client import SmtpClient
    smtp = SmtpClient()
    return smtp.send_and_save(config_account, imap_client,
                              to_addrs, cc_addrs, subject, body)


def build_reply(parsed_message, reply_all: bool = False) -> dict:
    """Build reply headers and quoted body.

    Returns dict: {"to": str, "cc": str, "subject": str, "body": str}
    """
    from tep.utils import format_date_full
    p = parsed_message

    to = p.from_addr
    cc = p.cc_addr if reply_all else ""

    subject = p.subject
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    quoted = "\n".join(f"> {line}" for line in (p.text_body or "").splitlines())
    body = f"\n\n{format_date_full(p.date)}, {p.from_addr}:\n{quoted}"

    return {"to": to, "cc": cc, "subject": subject, "body": body}


def build_forward(parsed_message) -> dict:
    """Build forward headers and body.

    Returns dict: {"to": str, "cc": str, "subject": str, "body": str}
    """
    from tep.utils import format_date_full
    p = parsed_message

    subject = p.subject
    if not subject.lower().startswith("fwd:"):
        subject = f"Fwd: {subject}"

    body = (
        f"\n\n---------- Пересланное сообщение ----------\n"
        f"От: {p.from_addr}\nДата: {format_date_full(p.date)}\n"
        f"Тема: {p.subject}\nКому: {p.to_addr}\n\n"
        f"{p.text_body or ''}"
    )

    return {"to": "", "cc": "", "subject": subject, "body": body}
