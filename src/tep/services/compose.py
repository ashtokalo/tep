"""Compose and send emails — unified logic for all send paths.

Interactive flow:
1. Input headers inline (To, Cc, Subject) via LineEditor
2. Open $EDITOR for body only
3. Show preview with menu: send / add attachment / remove attachment
"""

import os
import tempfile

from tep.config import Config
from tep.i18n import _


import re

_EMAIL_RE = re.compile(
    r'^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$'
)


def _validate_email(addr: str) -> bool:
    """Check if string looks like a valid email address."""
    addr = addr.strip()
    # Allow "Name <email>" format
    if "<" in addr and ">" in addr:
        addr = addr.split("<")[1].rstrip(">").strip()
    return bool(_EMAIL_RE.match(addr))


def _validate_email_list(text: str) -> tuple[bool, list[str]]:
    """Validate comma-separated email list. Returns (ok, list_of_bad_addresses)."""
    if not text.strip():
        return True, []
    addrs = [a.strip() for a in text.split(",") if a.strip()]
    bad = [a for a in addrs if not _validate_email(a)]
    return len(bad) == 0, bad


def _contact_completer(query: str) -> list[str]:
    """Tab-completion callback for email fields using contacts cache."""
    if not query:
        return []
    try:
        from tep.cache import Cache
        cache = Cache()
        cache.open()
        results = cache.search_contacts(query, limit=10)
        cache.close()
        completions = []
        for email, name in results:
            if name:
                completions.append(f"{name} <{email}>")
            else:
                completions.append(email)
        return completions
    except Exception:
        return []


def _path_completer(query: str) -> list[str]:
    """Tab-completion callback for file path input."""
    if not query:
        return ["~/"]

    expanded = os.path.expanduser(query)

    if os.path.isdir(expanded) and expanded.endswith("/"):
        parent = expanded
        name_prefix = ""
    else:
        parent = os.path.dirname(expanded) or "."
        name_prefix = os.path.basename(expanded)

    if not os.path.isdir(parent):
        return []

    try:
        entries = os.listdir(parent)
    except (PermissionError, OSError):
        return []

    # Skip hidden files unless prefix starts with dot
    if not name_prefix.startswith("."):
        entries = [e for e in entries if not e.startswith(".")]

    # Case-insensitive prefix filter
    if name_prefix:
        lp = name_prefix.lower()
        entries = [e for e in entries if e.lower().startswith(lp)]

    if not entries:
        return []

    # Directories first, then alphabetically
    entries.sort(key=lambda e: (not os.path.isdir(os.path.join(parent, e)),
                                e.lower()))

    home = os.path.expanduser("~")
    results = []
    for entry in entries:
        full = os.path.join(parent, entry)
        if query.startswith("~"):
            if full == home:
                display = "~"
            elif full.startswith(home + "/"):
                display = "~" + full[len(home):]
            else:
                display = full
        else:
            display = full
        if display.startswith("./"):
            display = display[2:]
        if os.path.isdir(full):
            display = display.rstrip("/") + "/"
        results.append(display)

    return results


def _input_emails(prompt: str, prefill: str, required: bool) -> str | None:
    """Input email addresses with validation loop. Returns string or None on cancel."""
    from tep.input import read_input_cooked
    from tep.display import writeln
    from tep.utils import red

    value = prefill or ""
    while True:
        result = read_input_cooked(prompt, value if value else None,
                                   completer=_contact_completer)
        if result is None:
            return None

        if result:
            value = result

        if not value.strip():
            if required:
                writeln(red(_("Field is required. Enter recipient email.")))
                continue
            return ""

        ok, bad = _validate_email_list(value)
        if ok:
            return value

        writeln(red(_("Invalid format: {addrs}").format(addrs=", ".join(bad))))
        # Re-show input with current value for editing
        continue


def _resolve_encrypt_keys(recipients: list[str]) -> str:
    """Check that all recipients have public keys.
    Returns: "ok", "no_encrypt", or "cancel"."""
    from tep.display import writeln
    from tep.input import confirm
    from tep.utils import green, red, yellow
    from tep.services.gpg import has_public_key, recv_from_keyserver

    missing = []
    for addr in recipients:
        email = addr
        if "<" in email and ">" in email:
            email = email.split("<")[1].rstrip(">").strip()
        if not has_public_key(email):
            missing.append(email)

    if not missing:
        return "ok"

    writeln(red(_("No public key for: {addrs}").format(addrs=", ".join(missing))))
    if confirm(_("Search on keyserver? (y/n)")):
        still_missing = []
        for email in missing:
            writeln(_("Searching key for {email}...").format(email=email))
            found, msg = recv_from_keyserver(email)
            if found:
                writeln(green("  " + _("Key found and imported.")))
            else:
                writeln(yellow("  " + _("Key not found.")))
                still_missing.append(email)
        missing = still_missing

    if not missing:
        return "ok"

    writeln(red(_("Key not found for: {addrs}").format(addrs=", ".join(missing))))
    if confirm(_("Send without encryption? (y/n)")):
        return "no_encrypt"
    return "cancel"


def compose_interactive(config: Config, to: str = "", cc: str = "",
                        subject: str = "", body: str = "",
                        bcc: str = "",
                        attachments: list[tuple[str, bytes]] | None = None,
                        priority: bool = False,
                        read_receipt: bool = False,
                        skip_input: bool = False,
                        is_draft: bool = False,
                        signature: str = "",
                        gpg_key: str = "",
                        gpg_sign_default: bool = False,
                        gpg_encrypt_default: bool = False,
                        gpg_attach_key_default: bool = False,
                        in_reply_to: str = "",
                        references: str = "",
                        original_html: str = "",
                        html_compose_default: bool | None = None,
                        ) -> dict | None:
    """Full interactive compose flow.

    skip_input=True: skip header/body input, jump straight to preview menu
                     (use existing values; user can edit via menu).
    is_draft=True:   menu shows "Сохранить" instead of "Сохранить в черновики".

    Returns: {"to": [str], "cc": [str], "bcc": [str], "subject": str,
              "body": str, "attachments": [(filename, bytes), ...],
              "priority": bool, "read_receipt": bool, "draft": bool}
    or None on cancel.
    """
    from tep.display import writeln
    from tep.utils import bold

    if attachments is None:
        attachments = []

    if skip_input:
        # Use values as-is; user can edit anything via preview menu
        to_addrs = _split_addrs(to)
        cc_addrs = _split_addrs(cc)
        bcc_addrs = _split_addrs(bcc)
        body_text = body
    else:
        # Step 1: input headers
        writeln(bold("--- " + _("New message") + " ---"))
        fields = _input_fields(to, cc, bcc, subject)
        if fields is None:
            return None
        to_addrs = fields["to"]
        cc_addrs = fields["cc"]
        bcc_addrs = fields["bcc"]
        subject = fields["subject"]

        # Step 2: edit body (inject signature before editor)
        if signature:
            body = f"\n\n{signature}" + body
        body_text = _edit_body(config, body)
        if body_text is None:
            return None

    # Determine HTML compose toggle default
    if html_compose_default is not None:
        html_compose = html_compose_default
    elif config.html_compose == "always":
        html_compose = True
    elif config.html_compose == "reply":
        html_compose = bool(in_reply_to)
    else:
        html_compose = False

    # Step 3: preview + menu
    return _preview_loop(config, to_addrs, cc_addrs, bcc_addrs, subject,
                         body_text, attachments, priority, read_receipt,
                         is_draft=is_draft,
                         gpg_key=gpg_key, gpg_sign=gpg_sign_default,
                         gpg_encrypt=gpg_encrypt_default,
                         gpg_attach_key=gpg_attach_key_default,
                         html_compose=html_compose,
                         in_reply_to=in_reply_to,
                         references=references,
                         original_html=original_html)


def _split_addrs(text: str) -> list[str]:
    return [a.strip() for a in (text or "").split(",") if a.strip()]


def _input_fields(to: str = "", cc: str = "", bcc: str = "",
                  subject: str = "") -> dict | None:
    """Run the To/Cc/Bcc/Subject input pass. Returns dict with parsed fields
    (to/cc/bcc as list[str], subject as str) or None on cancel."""
    from tep.input import read_input_cooked

    to = _input_emails(_("To: "), to, required=True)
    if to is None:
        return None

    cc = _input_emails(_("Cc: "), cc, required=False)
    if cc is None:
        return None

    bcc = _input_emails(_("Bcc: "), bcc, required=False)
    if bcc is None:
        return None

    subj_input = read_input_cooked(_("Subject: "), subject if subject else None)
    if subj_input is None:
        return None
    if subj_input:
        subject = subj_input

    return {
        "to": _split_addrs(to),
        "cc": _split_addrs(cc),
        "bcc": _split_addrs(bcc),
        "subject": subject,
    }


def _edit_body(config: Config, prefill: str = "") -> str | None:
    """Open $EDITOR for message body."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False,
                                     encoding="utf-8") as f:
        f.write(prefill)
        tmp = f.name

    editor = config.get_editor()
    os.system(f"{editor} {tmp}")

    try:
        with open(tmp, "r", encoding="utf-8") as f:
            body = f.read()
        os.unlink(tmp)
        return body
    except Exception:
        return None


def _preview_loop(config, to_addrs, cc_addrs, bcc_addrs, subject, body,
                  attachments, priority, read_receipt,
                  is_draft: bool = False,
                  gpg_key: str = "", gpg_sign: bool = False,
                  gpg_encrypt: bool = False,
                  gpg_attach_key: bool = False,
                  html_compose: bool = False,
                  in_reply_to: str = "",
                  references: str = "",
                  original_html: str = "") -> dict | None:
    """Show message preview with action menu."""
    from tep.input import read_key
    from tep.display import writeln, render_list_items, render_hint
    from tep.utils import bold, dim, format_size, green, red, yellow

    while True:
        writeln("")
        writeln(bold("--- " + _("Preview") + " ---"))
        writeln(f"{bold(_('To:'))} {', '.join(to_addrs)}")
        if cc_addrs:
            writeln(f"{bold(_('Cc:'))} {', '.join(cc_addrs)}")
        if bcc_addrs:
            writeln(f"{bold(_('Bcc:'))} {', '.join(bcc_addrs)}")
        writeln(f"{bold(_('Subject:'))} {subject}")
        flags = []
        if priority:
            flags.append(yellow(_("Important")))
        if read_receipt:
            flags.append(_("Read receipt"))
        if flags:
            writeln(f"{bold(_('Flags:'))} {', '.join(flags)}")
        if attachments:
            writeln(f"{bold(_('Attachments:'))} {len(attachments)}")
            for fn, data in attachments:
                writeln(f"  {fn} ({format_size(len(data))})")
        writeln("")
        lines = body.strip().splitlines()
        for line in lines[:5]:
            writeln(dim(f"  {line}"))
        if len(lines) > 5:
            writeln(dim("  " + _("... {count} more lines").format(count=len(lines) - 5)))
        writeln("")

        # Build menu
        idx = 0
        items = []

        _yes = green(_("yes"))
        _no = _("no")
        items.append(_("Send")); send_idx = idx; idx += 1
        items.append(_("Edit text")); edit_idx = idx; idx += 1
        items.append(_("Edit fields")); edit_fields_idx = idx; idx += 1
        items.append(_("Add attachment")); add_att_idx = idx; idx += 1
        if attachments:
            items.append(_("Remove attachment")); rm_att_idx = idx; idx += 1
        else:
            rm_att_idx = -1
        items.append(_("Important: {val}").format(val=_yes if priority else _no)); prio_idx = idx; idx += 1
        items.append(_("Read receipt: {val}").format(val=_yes if read_receipt else _no)); rcpt_idx = idx; idx += 1
        items.append(_("HTML version: {val}").format(val=_yes if html_compose else _no)); html_idx = idx; idx += 1
        sign_idx = encrypt_idx = attach_key_idx = -1
        if gpg_key:
            items.append(_("Sign GPG: {val}").format(val=_yes if gpg_sign else _no))
            sign_idx = idx; idx += 1
            items.append(_("Encrypt GPG: {val}").format(val=_yes if gpg_encrypt else _no))
            encrypt_idx = idx; idx += 1
            items.append(_("Attach public key: {val}").format(val=_yes if gpg_attach_key else _no))
            attach_key_idx = idx; idx += 1
        items.append(_("Save") if is_draft else _("Save as draft"))
        draft_idx = idx; idx += 1

        render_list_items(items)
        render_hint(_("q:cancel"))

        key = read_key()

        from tep.commands import translate_layout
        from tep.input import KEY_ESCAPE
        tkey = translate_layout(key)
        if tkey == "q" or key == KEY_ESCAPE or key == "\x03":
            return None

        if not key.isdigit():
            continue
        choice = int(key)

        if choice == send_idx:
            # Check GPG encryption keys before sending
            if gpg_encrypt and gpg_key:
                resolved = _resolve_encrypt_keys(
                    to_addrs + cc_addrs + bcc_addrs)
                if resolved == "cancel":
                    continue
                if resolved == "no_encrypt":
                    gpg_encrypt = False
            return {
                "to": to_addrs, "cc": cc_addrs, "bcc": bcc_addrs,
                "subject": subject, "body": body,
                "attachments": attachments,
                "priority": priority, "read_receipt": read_receipt,
                "gpg_sign": gpg_sign, "gpg_encrypt": gpg_encrypt, "gpg_attach_key": gpg_attach_key,
                "in_reply_to": in_reply_to, "references": references,
                "html_compose": html_compose, "original_html": original_html,
                "draft": False,
            }

        if choice == edit_idx:
            new_body = _edit_body(config, body)
            if new_body is not None:
                body = new_body
            continue

        if choice == edit_fields_idx:
            fields = _input_fields(
                ", ".join(to_addrs),
                ", ".join(cc_addrs),
                ", ".join(bcc_addrs),
                subject,
            )
            if fields is not None:
                to_addrs = fields["to"]
                cc_addrs = fields["cc"]
                bcc_addrs = fields["bcc"]
                subject = fields["subject"]
            continue

        if choice == add_att_idx:
            from tep.input import read_input_cooked, confirm
            path = read_input_cooked(_("File path: "),
                                     completer=_path_completer,
                                     multival=False)
            if path:
                path = os.path.expanduser(path.strip())
                norm = os.path.normpath(path)
                if os.path.isdir(norm):
                    writeln(_("'{path}' is a directory.").format(
                        path=os.path.basename(norm)))
                    if not confirm(_("Attach all files from directory? (y/n)")):
                        continue
                    files = sorted(e for e in os.listdir(norm)
                                   if os.path.isfile(os.path.join(norm, e)))
                    if not files:
                        writeln(red(_("No files in directory.")))
                        continue
                    if confirm(_("Compress into zip? (y/n)")):
                        import zipfile
                        import tempfile as _tf
                        with _tf.NamedTemporaryFile(
                                suffix=".zip", delete=False) as tmp:
                            tmp_path = tmp.name
                        with zipfile.ZipFile(tmp_path, "w",
                                             zipfile.ZIP_DEFLATED) as zf:
                            for fn in files:
                                zf.write(os.path.join(norm, fn), fn)
                        with open(tmp_path, "rb") as f:
                            data = f.read()
                        os.unlink(tmp_path)
                        arc = os.path.basename(norm) + ".zip"
                        attachments.append((arc, data))
                        writeln(_("Added: {name} ({size})").format(
                            name=arc, size=format_size(len(data))))
                    else:
                        count = 0
                        for fn in files:
                            with open(os.path.join(norm, fn), "rb") as f:
                                data = f.read()
                            attachments.append((fn, data))
                            count += 1
                        writeln(_("Added files: {count}").format(count=count))
                elif os.path.isfile(path):
                    with open(path, "rb") as f:
                        data = f.read()
                    attachments.append((os.path.basename(path), data))
                    writeln(_("Added: {name} ({size})").format(name=os.path.basename(path), size=format_size(len(data))))
                else:
                    writeln(red(_("File not found: {path}").format(path=path)))
            continue

        if choice == rm_att_idx and attachments:
            writeln(_("Remove attachment:"))
            for i, (fn, data) in enumerate(attachments):
                writeln(f"[{i}] {fn} ({format_size(len(data))})")
            rm_key = read_key()
            if rm_key.isdigit():
                ri = int(rm_key)
                if 0 <= ri < len(attachments):
                    removed = attachments.pop(ri)
                    writeln(_("Removed: {name}").format(name=removed[0]))
            continue

        if choice == prio_idx:
            priority = not priority
            continue

        if choice == rcpt_idx:
            read_receipt = not read_receipt
            continue

        if choice == html_idx:
            html_compose = not html_compose
            continue

        if choice == sign_idx and sign_idx >= 0:
            gpg_sign = not gpg_sign
            continue

        if choice == encrypt_idx and encrypt_idx >= 0:
            gpg_encrypt = not gpg_encrypt
            continue

        if choice == attach_key_idx and attach_key_idx >= 0:
            gpg_attach_key = not gpg_attach_key
            continue

        if choice == draft_idx:
            return {
                "to": to_addrs, "cc": cc_addrs, "bcc": bcc_addrs,
                "subject": subject, "body": body,
                "attachments": attachments,
                "priority": priority, "read_receipt": read_receipt,
                "gpg_sign": gpg_sign, "gpg_encrypt": gpg_encrypt, "gpg_attach_key": gpg_attach_key,
                "in_reply_to": in_reply_to, "references": references,
                "html_compose": html_compose,
                "draft": True,
            }



# Legacy API — still used by quick reply from message list
def open_editor_and_parse(config: Config, to: str = "", cc: str = "",
                          subject: str = "", body: str = "") -> dict | None:
    """Open $EDITOR with pre-filled email, return parsed result or None."""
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
    """Parse edited email content into components."""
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

    return {"to": to_addrs, "cc": cc_addrs, "subject": subject, "body": body_part}


def save_draft(config_account: dict, imap_client, result: dict) -> str | None:
    """Save compose result as draft to IMAP Drafts folder. Returns error or None."""
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.utils import formatdate, make_msgid

    from tep.config import get_from_address
    from_addr = get_from_address(config_account)

    msg = MIMEMultipart()
    msg["From"] = from_addr
    msg["To"] = ", ".join(result["to"])
    if result.get("cc"):
        msg["Cc"] = ", ".join(result["cc"])
    if result.get("bcc"):
        msg["Bcc"] = ", ".join(result["bcc"])
    msg["Subject"] = result.get("subject", "")
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    if result.get("priority"):
        msg["X-Priority"] = "1 (Highest)"
        msg["X-MSMail-Priority"] = "High"
        msg["Importance"] = "High"
        msg["Priority"] = "urgent"
    if result.get("read_receipt"):
        msg["Disposition-Notification-To"] = from_addr
    if result.get("gpg_sign"):
        msg["X-Tep-GPG-Sign"] = "yes"
    if result.get("gpg_encrypt"):
        msg["X-Tep-GPG-Encrypt"] = "yes"
    if result.get("gpg_attach_key"):
        msg["X-Tep-GPG-Attach-Key"] = "yes"
    if result.get("html_compose"):
        msg["X-Tep-HTML-Compose"] = "yes"
    msg.attach(MIMEText(result.get("body", ""), "plain", "utf-8"))

    if result.get("attachments"):
        import mimetypes
        from email.mime.base import MIMEBase
        from email import encoders
        for filename, data in result["attachments"]:
            ctype, enc = mimetypes.guess_type(filename)
            maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
            part = MIMEBase(maintype, subtype)
            part.set_payload(data)
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename=filename)
            msg.attach(part)

    if not imap_client:
        return _("No IMAP connection")

    return imap_client.append_to_drafts(msg.as_bytes(),
                                         flagged=bool(result.get("priority")))


def send_message(config_account: dict, imap_client,
                 to_addrs: list[str], cc_addrs: list[str],
                 subject: str, body: str,
                 attachments: list[tuple[str, bytes]] | None = None,
                 bcc_addrs: list[str] | None = None,
                 priority: bool = False,
                 read_receipt: bool = False,
                 gpg_sign: bool = False,
                 gpg_encrypt: bool = False,
                 gpg_attach_key: bool = False,
                 in_reply_to: str = "",
                 references: str = "",
                 html_body: str = "") -> str | None:
    """Send email and save to Sent folder. Returns error or None."""
    # Collect recipient contacts and bump use counts
    try:
        from tep.cache import Cache, extract_addresses
        cache = Cache()
        cache.open()
        all_recipients = to_addrs + cc_addrs + (bcc_addrs or [])
        all_addrs = ", ".join(all_recipients)
        cache.add_contacts(extract_addresses(all_addrs))
        cache.bump_contacts(all_recipients)
        cache.close()
    except Exception:
        pass
    from tep.smtp_client import SmtpClient
    smtp = SmtpClient()
    return smtp.send_and_save(config_account, imap_client,
                              to_addrs, cc_addrs, subject, body,
                              attachments=attachments, bcc_addrs=bcc_addrs,
                              priority=priority, read_receipt=read_receipt,
                              gpg_sign=gpg_sign, gpg_encrypt=gpg_encrypt,
                              gpg_attach_key=gpg_attach_key,
                              in_reply_to=in_reply_to,
                              references=references,
                              html_body=html_body)


def build_reply(parsed_message, raw_msg=None, reply_all: bool = False) -> dict:
    """Build reply headers and quoted body.
    Includes in_reply_to and references for threading (RFC 2822)."""
    from tep.utils import format_date_full
    p = parsed_message

    to = p.from_addr
    cc = p.cc_addr if reply_all else ""

    subject = p.subject
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    quoted = "\n".join(f"> {line}" for line in (p.text_body or "").splitlines())
    body = f"\n\n{format_date_full(p.date)}, {p.from_addr}:\n{quoted}"

    # Threading headers (RFC 2822 §3.6.4)
    in_reply_to = ""
    references = ""
    if raw_msg:
        orig_id = raw_msg.get("Message-ID", "").strip()
        in_reply_to = orig_id
        orig_refs = raw_msg.get("References", "").strip()
        references = f"{orig_refs} {orig_id}".strip() if orig_refs else orig_id

    return {"to": to, "cc": cc, "subject": subject, "body": body,
            "in_reply_to": in_reply_to, "references": references,
            "html_body": p.html_body or ""}


def build_forward(parsed_message, raw_msg=None) -> dict:
    """Build forward headers, body, and carry over original attachments.
    Returns dict with 'attachments' so the user can drop them via preview menu."""
    from tep.utils import format_date_full
    p = parsed_message

    subject = p.subject
    if not subject.lower().startswith("fwd:"):
        subject = f"Fwd: {subject}"

    body = (
        "\n\n---------- " + _("Forwarded message") + " ----------\n"
        + _("From:") + f" {p.from_addr}\n" + _("Date:") + f" {format_date_full(p.date)}\n"
        + _("Subject:") + f" {p.subject}\n" + _("To:") + f" {p.to_addr}\n\n"
        f"{p.text_body or ''}"
    )

    # Threading headers
    in_reply_to = ""
    references = ""
    if raw_msg:
        orig_id = raw_msg.get("Message-ID", "").strip()
        in_reply_to = orig_id
        orig_refs = raw_msg.get("References", "").strip()
        references = f"{orig_refs} {orig_id}".strip() if orig_refs else orig_id

    attachments = [(a.filename, a.data) for a in (p.attachments or [])]

    return {"to": "", "cc": "", "subject": subject, "body": body,
            "in_reply_to": in_reply_to, "references": references,
            "attachments": attachments}
