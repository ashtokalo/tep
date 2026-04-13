"""SMTP client wrapper: sending emails."""

import logging
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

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
    ) -> tuple[str | None, bytes]:
        """Send an email with optional attachments, BCC, priority, read receipt.
        Returns (error_or_None, message_bytes)."""
        try:
            from email.utils import formatdate, make_msgid

            msg = MIMEMultipart()
            msg["From"] = from_addr
            msg["To"] = ", ".join(to_addrs)
            if cc_addrs:
                msg["Cc"] = ", ".join(cc_addrs)
            msg["Subject"] = subject
            msg["Date"] = formatdate(localtime=True)
            msg["Message-ID"] = make_msgid()
            if priority:
                msg["X-Priority"] = "1 (Highest)"
                msg["X-MSMail-Priority"] = "High"
                msg["Importance"] = "High"
                msg["Priority"] = "urgent"
            if read_receipt:
                msg["Disposition-Notification-To"] = from_addr
            msg.attach(MIMEText(body, "plain", "utf-8"))

            if attachments:
                import mimetypes
                from email.mime.base import MIMEBase
                from email import encoders
                for filename, data in attachments:
                    ctype, _ = mimetypes.guess_type(filename)
                    maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
                    part = MIMEBase(maintype, subtype)
                    part.set_payload(data)
                    encoders.encode_base64(part)
                    part.add_header("Content-Disposition", "attachment", filename=filename)
                    msg.attach(part)

            msg_bytes = msg.as_bytes()
            all_recipients = to_addrs + cc_addrs + (bcc_addrs or [])

            if port == 465:
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(server, port, context=ctx, timeout=30) as smtp:
                    smtp.login(login, password)
                    smtp.sendmail(from_addr, all_recipients, msg_bytes)
            else:
                with smtplib.SMTP(server, port, timeout=30) as smtp:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.login(login, password)
                    smtp.sendmail(from_addr, all_recipients, msg_bytes)

            return None, msg_bytes
        except smtplib.SMTPAuthenticationError:
            return "Ошибка аутентификации SMTP", b""
        except smtplib.SMTPException as e:
            return f"Ошибка SMTP: {e}", b""
        except Exception as e:
            return f"Ошибка отправки: {e}", b""

    def send_and_save(self, config_account: dict, imap_client,
                      to_addrs: list[str], cc_addrs: list[str],
                      subject: str, body: str,
                      attachments: list[tuple[str, bytes]] | None = None,
                      bcc_addrs: list[str] | None = None,
                      priority: bool = False,
                      read_receipt: bool = False) -> str | None:
        """Send email and save copy to Sent folder. Returns error or None.
        SMTP credentials are taken from optional smtp_login/smtp_password,
        falling back to the main login/password (see config.get_smtp_credentials).
        The From address is always the main login (the user's own address)."""
        from tep.config import get_smtp_credentials
        smtp_login, smtp_password = get_smtp_credentials(config_account)
        from_addr = config_account.get("login", smtp_login)
        err, msg_bytes = self.connect_and_send(
            config_account["smtp_server"],
            int(config_account.get("smtp_port", 587)),
            smtp_login, smtp_password,
            from_addr, to_addrs, cc_addrs, subject, body,
            attachments=attachments, bcc_addrs=bcc_addrs,
            priority=priority, read_receipt=read_receipt,
        )
        if err:
            return err
        # Save to Sent folder via IMAP (mark as flagged when high-priority)
        if imap_client and msg_bytes:
            save_err = imap_client.append_to_sent(msg_bytes, flagged=priority)
            if save_err:
                logger.warning("Sent but failed to save: %s", save_err)
        return None

    def test_connection(self, server: str, port: int, login: str, password: str) -> str | None:
        """Test SMTP connection. Returns error or None."""
        try:
            if port == 465:
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(server, port, context=ctx, timeout=30) as smtp:
                    smtp.login(login, password)
            else:
                with smtplib.SMTP(server, port, timeout=30) as smtp:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.login(login, password)
            return None
        except Exception as e:
            return f"Ошибка SMTP: {e}"
