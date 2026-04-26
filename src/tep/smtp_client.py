"""SMTP client wrapper: sending emails."""

import logging
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from tep.i18n import _

logger = logging.getLogger(__name__)


class SmtpClient:
    def connect_and_send(
        self,
        server: str,
        port: int,
        login: str,
        password: str,
        from_addr: str,
        to_addrs: list[str],
        cc_addrs: list[str],
        subject: str,
        body: str,
        attachments: list[tuple[str, bytes]] | None = None,
        bcc_addrs: list[str] | None = None,
        priority: bool = False,
        read_receipt: bool = False,
        gpg_sign: bool = False,
        gpg_encrypt: bool = False,
        gpg_key: str = "",
        gpg_attach_key: bool = False,
        in_reply_to: str = "",
        references: str = "",
        auth_method: str = "password",
        oauth2_token_cmd: str = "",
        html_body: str = "",
    ) -> tuple[str | None, bytes]:
        """Send an email with optional attachments, BCC, priority, read receipt,
        GPG signing/encryption. Returns (error_or_None, message_bytes)."""
        try:
            import mimetypes
            from email import encoders
            from email.mime.base import MIMEBase
            from email.utils import formatdate, make_msgid, parseaddr

            # 1. Build content (body + attachments)
            body_plain = MIMEText(body, "plain", "utf-8")
            if html_body:
                body_part = MIMEMultipart("alternative")
                body_part.attach(body_plain)
                body_part.attach(MIMEText(html_body, "html", "utf-8"))
            else:
                body_part = body_plain
            if attachments:
                content = MIMEMultipart("mixed")
                content.attach(body_part)
                for filename, data in attachments:
                    ctype, enc = mimetypes.guess_type(filename)
                    maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
                    part = MIMEBase(maintype, subtype)
                    part.set_payload(data)
                    encoders.encode_base64(part)
                    part.add_header("Content-Disposition", "attachment",
                                    filename=filename)
                    content.attach(part)
            else:
                content = body_part

            # 1b. Attach public GPG key if requested
            if gpg_attach_key and gpg_key:
                from tep.services.gpg import export_public_key
                pub_data = export_public_key(gpg_key)
                if pub_data:
                    if not isinstance(content, MIMEMultipart):
                        mixed = MIMEMultipart("mixed")
                        mixed.attach(content)
                        content = mixed
                    key_part = MIMEBase("application", "pgp-keys",
                                        name="public_key.asc")
                    key_part.set_payload(pub_data.decode("ascii"))
                    key_part.add_header("Content-Disposition", "attachment",
                                        filename="public_key.asc")
                    content.attach(key_part)

            # 2. GPG signing — use CRLF for signing (RFC 3156)
            if gpg_sign and gpg_key:
                from tep.services.gpg import sign_mime
                import email as _email
                content_crlf = content.as_bytes(
                    policy=_email.policy.SMTP)
                sig = sign_mime(content_crlf, gpg_key)
                if not sig:
                    return _("Failed to sign message (GPG)"), b""
                # Build multipart/signed manually to preserve exact
                # signed bytes (MIMEMultipart.attach re-serializes)
                boundary = make_msgid().strip("<>").replace("@", ".")
                sig_text = sig.decode("ascii")
                # Store raw signed MIME for later — headers added below
                self._raw_signed = (
                    content_crlf, sig_text, boundary
                )

            # 3. GPG encryption
            if gpg_encrypt and gpg_key:
                from tep.services.gpg import encrypt_mime
                recipients = to_addrs + cc_addrs + (bcc_addrs or [])
                enc = encrypt_mime(content.as_bytes(), recipients, gpg_key)
                if not enc:
                    return _("Failed to encrypt message (GPG)"), b""
                encrypted = MIMEMultipart(
                    _subtype="encrypted",
                    protocol="application/pgp-encrypted",
                )
                ver = MIMEBase("application", "pgp-encrypted")
                ver.set_payload("Version: 1\n")
                encrypted.attach(ver)
                data_part = MIMEBase("application", "octet-stream",
                                     name="encrypted.asc")
                data_part.set_payload(enc.decode("ascii"))
                encrypted.attach(data_part)
                content = encrypted

            # 4. Build final message
            raw_signed = getattr(self, "_raw_signed", None)
            self._raw_signed = None

            if raw_signed:
                # GPG-signed: build raw CRLF message to preserve
                # exact signed bytes (no re-serialization)
                content_crlf, sig_text, boundary = raw_signed
                hdrs = f"From: {from_addr}\r\n"
                hdrs += f"To: {', '.join(to_addrs)}\r\n"
                if cc_addrs:
                    hdrs += f"Cc: {', '.join(cc_addrs)}\r\n"
                hdrs += f"Subject: {subject}\r\n"
                hdrs += f"Date: {formatdate(localtime=True)}\r\n"
                hdrs += f"Message-ID: {make_msgid()}\r\n"
                if in_reply_to:
                    hdrs += f"In-Reply-To: {in_reply_to}\r\n"
                if references:
                    hdrs += f"References: {references}\r\n"
                if priority:
                    hdrs += "X-Priority: 1 (Highest)\r\n"
                    hdrs += "X-MSMail-Priority: High\r\n"
                    hdrs += "Importance: High\r\n"
                    hdrs += "Priority: urgent\r\n"
                if read_receipt:
                    hdrs += f"Disposition-Notification-To: {from_addr}\r\n"
                hdrs += (
                    f"MIME-Version: 1.0\r\n"
                    f"Content-Type: multipart/signed;"
                    f' protocol="application/pgp-signature";'
                    f" micalg=pgp-sha256;"
                    f' boundary="{boundary}"\r\n'
                )
                msg_bytes = (
                    hdrs.encode() +
                    b"\r\n"
                    b"--" + boundary.encode() + b"\r\n" +
                    content_crlf +
                    b"\r\n--" + boundary.encode() + b"\r\n"
                    b"Content-Type: application/pgp-signature;"
                    b' name="signature.asc"\r\n'
                    b"\r\n" +
                    sig_text.encode() +
                    b"\r\n--" + boundary.encode() + b"--\r\n"
                )
            else:
                msg = content
                msg["From"] = from_addr
                msg["To"] = ", ".join(to_addrs)
                if cc_addrs:
                    msg["Cc"] = ", ".join(cc_addrs)
                msg["Subject"] = subject
                msg["Date"] = formatdate(localtime=True)
                msg["Message-ID"] = make_msgid()
                if in_reply_to:
                    msg["In-Reply-To"] = in_reply_to
                if references:
                    msg["References"] = references
                if priority:
                    msg["X-Priority"] = "1 (Highest)"
                    msg["X-MSMail-Priority"] = "High"
                    msg["Importance"] = "High"
                    msg["Priority"] = "urgent"
                if read_receipt:
                    msg["Disposition-Notification-To"] = from_addr
                msg_bytes = msg.as_bytes()
            all_recipients = to_addrs + cc_addrs + (bcc_addrs or [])

            # SMTP envelope needs bare email, not "Name <email>"
            name_part, envelope_from = parseaddr(from_addr)
            envelope_from = envelope_from or from_addr

            if port == 465:
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(server, port, context=ctx, timeout=30) as smtp:
                    self._smtp_auth(smtp, login, password,
                                    auth_method, oauth2_token_cmd)
                    smtp.sendmail(envelope_from, all_recipients, msg_bytes)
            else:
                with smtplib.SMTP(server, port, timeout=30) as smtp:
                    smtp.starttls(context=ssl.create_default_context())
                    self._smtp_auth(smtp, login, password,
                                    auth_method, oauth2_token_cmd)
                    smtp.sendmail(envelope_from, all_recipients, msg_bytes)

            return None, msg_bytes
        except smtplib.SMTPAuthenticationError:
            return _("SMTP authentication error"), b""
        except smtplib.SMTPException as e:
            return _("SMTP error: {e}").format(e=e), b""
        except Exception as e:
            return _("Send error: {e}").format(e=e), b""

    @staticmethod
    def _smtp_auth(smtp, login, password, auth_method, oauth2_token_cmd):
        """Authenticate with SMTP using password or XOAUTH2."""
        if auth_method == "oauth2" and oauth2_token_cmd:
            import base64
            from tep.crypto import run_password_cmd
            token = run_password_cmd(oauth2_token_cmd)
            if not token:
                raise smtplib.SMTPAuthenticationError(
                    535, b"OAuth2 token command returned empty")
            auth_string = f"user={login}\x01auth=Bearer {token}\x01\x01"
            encoded = base64.b64encode(auth_string.encode()).decode()
            code, resp = smtp.docmd("AUTH", "XOAUTH2 " + encoded)
            if code not in (235, 334):
                raise smtplib.SMTPAuthenticationError(code, resp)
        else:
            smtp.login(login, password)

    def send_and_save(self, config_account: dict, imap_client,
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
        """Send email and save copy to Sent folder. Returns error or None.
        SMTP credentials are taken from optional smtp_login/smtp_password,
        falling back to the main login/password (see config.get_smtp_credentials).
        The From address uses from_name/email fields (see config.get_from_address)."""
        from tep.config import get_from_address, get_smtp_credentials
        smtp_login, smtp_password = get_smtp_credentials(config_account)
        from_addr = get_from_address(config_account)
        needs_gpg = gpg_sign or gpg_encrypt or gpg_attach_key
        gpg_key = config_account.get("gpg_key", "") if needs_gpg else ""
        err, msg_bytes = self.connect_and_send(
            config_account["smtp_server"],
            int(config_account.get("smtp_port", 587)),
            smtp_login, smtp_password,
            from_addr, to_addrs, cc_addrs, subject, body,
            attachments=attachments, bcc_addrs=bcc_addrs,
            priority=priority, read_receipt=read_receipt,
            gpg_sign=gpg_sign, gpg_encrypt=gpg_encrypt, gpg_key=gpg_key,
            gpg_attach_key=gpg_attach_key,
            in_reply_to=in_reply_to, references=references,
            auth_method=config_account.get("auth_method", "password"),
            oauth2_token_cmd=config_account.get("oauth2_token_cmd", ""),
            html_body=html_body,
        )
        if err:
            return err
        # Save to Sent folder via IMAP (mark as flagged when high-priority)
        if imap_client and msg_bytes:
            save_err = imap_client.append_to_sent(msg_bytes, flagged=priority)
            if save_err:
                logger.warning("Sent but failed to save: %s", save_err)
        return None

    def test_connection(self, server: str, port: int, login: str, password: str,
                        auth_method: str = "password",
                        oauth2_token_cmd: str = "") -> str | None:
        """Test SMTP connection. Returns error or None."""
        try:
            if port == 465:
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(server, port, context=ctx, timeout=30) as smtp:
                    self._smtp_auth(smtp, login, password,
                                    auth_method, oauth2_token_cmd)
            else:
                with smtplib.SMTP(server, port, timeout=30) as smtp:
                    smtp.starttls(context=ssl.create_default_context())
                    self._smtp_auth(smtp, login, password,
                                    auth_method, oauth2_token_cmd)
            return None
        except Exception as e:
            return _("SMTP error: {e}").format(e=e)
