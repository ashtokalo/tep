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
    ) -> tuple[str | None, bytes]:
        """Send an email. Returns (error_or_None, message_bytes).
        message_bytes can be used for IMAP APPEND to Sent folder."""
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
            msg.attach(MIMEText(body, "plain", "utf-8"))

            msg_bytes = msg.as_bytes()
            all_recipients = to_addrs + cc_addrs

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
                      subject: str, body: str) -> str | None:
        """Send email and save copy to Sent folder. Returns error or None."""
        err, msg_bytes = self.connect_and_send(
            config_account["smtp_server"],
            int(config_account.get("smtp_port", 587)),
            config_account["login"], config_account["password"],
            config_account["login"], to_addrs, cc_addrs, subject, body,
        )
        if err:
            return err
        # Save to Sent folder via IMAP
        if imap_client and msg_bytes:
            save_err = imap_client.append_to_sent(msg_bytes)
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
