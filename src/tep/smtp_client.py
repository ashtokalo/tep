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
    ) -> str | None:
        """Send an email. Returns error message or None on success."""
        try:
            msg = MIMEMultipart()
            msg["From"] = from_addr
            msg["To"] = ", ".join(to_addrs)
            if cc_addrs:
                msg["Cc"] = ", ".join(cc_addrs)
            msg["Subject"] = subject
            msg.attach(MIMEText(body, "plain", "utf-8"))

            all_recipients = to_addrs + cc_addrs

            if port == 465:
                ctx = ssl.create_default_context()
                with smtplib.SMTP_SSL(server, port, context=ctx, timeout=30) as smtp:
                    smtp.login(login, password)
                    smtp.sendmail(from_addr, all_recipients, msg.as_string())
            else:
                with smtplib.SMTP(server, port, timeout=30) as smtp:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.login(login, password)
                    smtp.sendmail(from_addr, all_recipients, msg.as_string())

            return None
        except smtplib.SMTPAuthenticationError:
            return "Ошибка аутентификации SMTP"
        except smtplib.SMTPException as e:
            return f"Ошибка SMTP: {e}"
        except Exception as e:
            return f"Ошибка отправки: {e}"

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
