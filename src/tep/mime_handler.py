"""MIME parsing: body extraction, attachments, converters."""

import logging
import os
import shutil
import subprocess
import tempfile
from email.message import Message

logger = logging.getLogger(__name__)


class Attachment:
    __slots__ = ("filename", "content_type", "data", "size")

    def __init__(self, filename: str, content_type: str, data: bytes, size: int):
        self.filename = filename
        self.content_type = content_type
        self.data = data
        self.size = size


class ParsedMessage:
    """Parsed email message."""

    def __init__(self):
        self.from_addr: str = ""
        self.to_addr: str = ""
        self.cc_addr: str = ""
        self.date: str = ""
        self.subject: str = ""
        self.text_body: str = ""
        self.html_body: str = ""
        self.attachments: list[Attachment] = []


def _decode_payload(part: Message) -> str:
    """Decode a message part payload to string."""
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    charset = part.get_content_charset() or "utf-8"
    # Try declared charset, then common Russian encodings
    for enc in (charset, "utf-8", "cp1251", "koi8-r", "iso-8859-5", "latin-1"):
        try:
            return payload.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return payload.decode("utf-8", errors="replace")


def _decode_header(value: str | None) -> str:
    """Decode RFC 2047 header."""
    if not value:
        return ""
    import email.header
    try:
        parts = email.header.decode_header(value)
    except Exception:
        return value
    result = []
    for data, charset in parts:
        if isinstance(data, bytes):
            for enc in (charset, "utf-8", "cp1251", "koi8-r", "latin-1"):
                if enc is None:
                    continue
                try:
                    result.append(data.decode(enc))
                    break
                except (UnicodeDecodeError, LookupError):
                    continue
            else:
                result.append(data.decode("utf-8", errors="replace"))
        else:
            result.append(data)
    return " ".join(result)


def parse_message(msg: Message) -> ParsedMessage:
    """Parse email.message.Message into structured ParsedMessage."""
    parsed = ParsedMessage()
    parsed.from_addr = _decode_header(msg.get("From", ""))
    parsed.to_addr = _decode_header(msg.get("To", ""))
    parsed.cc_addr = _decode_header(msg.get("Cc", ""))
    parsed.date = msg.get("Date", "")
    parsed.subject = _decode_header(msg.get("Subject", "(без темы)"))

    if not msg.is_multipart():
        ct = msg.get_content_type()
        if ct == "text/plain":
            parsed.text_body = _decode_payload(msg)
        elif ct == "text/html":
            parsed.html_body = _decode_payload(msg)
    else:
        for part in msg.walk():
            ct = part.get_content_type()
            cd = str(part.get("Content-Disposition", ""))
            filename = part.get_filename()
            if filename:
                filename = _decode_header(filename)

            # Attachment
            if cd.startswith("attachment") or (filename and ct not in ("text/plain", "text/html")):
                data = part.get_payload(decode=True) or b""
                parsed.attachments.append(Attachment(
                    filename=filename or f"unnamed.{ct.split('/')[-1]}",
                    content_type=ct,
                    data=data,
                    size=len(data),
                ))
                continue

            # Body parts
            if ct == "text/plain" and not parsed.text_body:
                parsed.text_body = _decode_payload(part)
            elif ct == "text/html" and not parsed.html_body:
                parsed.html_body = _decode_payload(part)

    # If we have HTML but no plain text, and there's an HTML body,
    # add it as a viewable attachment for the user
    if parsed.html_body and parsed.text_body:
        parsed.attachments.insert(0, Attachment(
            filename="message.html",
            content_type="text/html",
            data=parsed.html_body.encode("utf-8"),
            size=len(parsed.html_body.encode("utf-8")),
        ))

    # If only HTML, convert to text for display
    if parsed.html_body and not parsed.text_body:
        parsed.text_body = convert_html_to_text(parsed.html_body)

    return parsed


def _run_pipe(cmd: list[str], input_data: str | bytes, timeout: int = 30) -> str | None:
    """Run a command, pipe input, return stdout as string. None on failure."""
    try:
        stdin_data = input_data.encode("utf-8") if isinstance(input_data, str) else input_data
        result = subprocess.run(
            cmd, input=stdin_data, capture_output=True, timeout=timeout,
        )
        if result.returncode == 0 and result.stdout:
            return result.stdout.decode("utf-8", errors="replace")
    except Exception:
        pass
    return None


# Converters ordered by priority: first available wins.
# Each entry: (tool_name, command_template)
# {input} is replaced with temp file path, or stdin is used if no {input}.
_HTML_CONVERTERS = [
    ("lynx", ["lynx", "-dump", "-stdin", "-assume_charset=utf-8", "-display_charset=utf-8"]),
    ("w3m", ["w3m", "-dump", "-T", "text/html"]),
    ("links", ["links", "-dump", "/dev/stdin"]),
    ("elinks", ["elinks", "-dump"]),
    ("html2text", None),  # Python library, handled specially
]

_PDF_CONVERTERS = [
    ("pdftotext", None),  # needs temp file, handled specially
    ("mutool", None),     # needs temp file, handled specially
]

# Cache: tool_name -> bool (available)
_tool_cache: dict[str, bool] = {}


def _tool_available(name: str) -> bool:
    """Check if a system tool is available (cached)."""
    if name not in _tool_cache:
        if name == "html2text":
            try:
                import html2text
                _tool_cache[name] = True
            except ImportError:
                _tool_cache[name] = False
        else:
            _tool_cache[name] = shutil.which(name) is not None
    return _tool_cache[name]


def convert_html_to_text(html: str) -> str:
    """Convert HTML to plain text. Tries system tools, then Python libs, then regex."""
    # Try system tools in priority order
    for name, cmd in _HTML_CONVERTERS:
        if not _tool_available(name):
            continue
        if name == "html2text":
            import html2text
            h = html2text.HTML2Text()
            h.ignore_links = False
            h.ignore_images = True
            h.body_width = 78
            return h.handle(html)
        result = _run_pipe(cmd, html)
        if result:
            return result

    # Final fallback: regex strip
    return _html_fallback(html)


def _html_fallback(html: str) -> str:
    """Last resort HTML to text: regex-based tag stripping."""
    import re
    from html import unescape
    text = re.sub(r"<style[^>]*>.*?</style>", "", html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<head[^>]*>.*?</head>", "", html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|tr|li|h[1-6])>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<(p|div|tr|h[1-6])[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<li[^>]*>", "\n• ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    result = []
    prev_blank = False
    for line in lines:
        if not line:
            if not prev_blank:
                result.append("")
            prev_blank = True
        else:
            result.append(line)
            prev_blank = False
    return "\n".join(result).strip()


def _convert_pdf_to_text(data: bytes) -> str | None:
    """Convert PDF bytes to text using system tools."""
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(data)
            tmp = f.name

        if _tool_available("pdftotext"):
            result = subprocess.run(
                ["pdftotext", "-layout", tmp, "-"],
                capture_output=True, timeout=30,
            )
            if result.returncode == 0 and result.stdout:
                return result.stdout.decode("utf-8", errors="replace")

        if _tool_available("mutool"):
            result = subprocess.run(
                ["mutool", "draw", "-F", "text", tmp],
                capture_output=True, timeout=30,
            )
            if result.returncode == 0 and result.stdout:
                return result.stdout.decode("utf-8", errors="replace")
    except Exception:
        pass
    finally:
        if tmp:
            os.unlink(tmp)
    return None


def can_view(content_type: str) -> bool:
    """Check if we can convert this content type for terminal viewing."""
    ct = content_type.lower()
    if ct == "text/html":
        return True  # always have at least regex fallback
    if ct == "application/pdf":
        return _tool_available("pdftotext") or _tool_available("mutool")
    if ct == "text/csv":
        return True
    return False


def convert_for_viewing(attachment: Attachment) -> str | None:
    """Convert attachment to text for viewing. Returns text or None."""
    ct = attachment.content_type.lower()

    if ct == "text/html":
        try:
            html = attachment.data.decode("utf-8", errors="replace")
            return convert_html_to_text(html)
        except Exception:
            return None

    if ct == "application/pdf":
        return _convert_pdf_to_text(attachment.data)

    if ct == "text/csv":
        try:
            text = attachment.data.decode("utf-8", errors="replace")
            return text
        except Exception:
            return None

    return None


def save_attachment(attachment: Attachment, path: str) -> str | None:
    """Save attachment to file. Returns error or None."""
    try:
        with open(path, "wb") as f:
            f.write(attachment.data)
        return None
    except Exception as e:
        return f"Ошибка сохранения: {e}"
