"""MIME parsing: body extraction, attachments, converters."""

import logging
import os
import shutil
import subprocess
import tempfile
from email.message import Message

from tep.i18n import _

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
        # PGP/MIME fields
        self.pgp_signed: bool = False
        self.pgp_encrypted: bool = False
        self.pgp_signed_data: bytes | None = None
        self.pgp_signature: bytes | None = None
        self.pgp_inline_blocks: list[tuple[str, str]] | None = None  # inline PGP
        self.signature_status: str = ""   # set by reader
        self.signature_info: str = ""     # key uid etc.


def _decode_payload(part: Message) -> str:
    """Decode a message part payload to string."""
    from tep.services.encoding import decode_payload
    payload = part.get_payload(decode=True)
    if payload is None:
        payload = part.get_payload()
        if isinstance(payload, str):
            return payload
        if not isinstance(payload, bytes):
            return ""
    return decode_payload(payload, part.get_content_charset())


def _decode_header(value: str | None) -> str:
    """Decode RFC 2047 header."""
    from tep.services.encoding import decode_header
    return decode_header(value)


def _handle_pgp(msg: Message, parsed: ParsedMessage) -> Message:
    """Detect and handle PGP/MIME. Returns inner message for further parsing."""
    ct = msg.get_content_type()

    # Encrypted (may contain signed inside)
    if ct == "multipart/encrypted":
        protocol = (msg.get_param("protocol") or "").lower()
        if protocol == "application/pgp-encrypted":
            parsed.pgp_encrypted = True
            inner = _decrypt_pgp_message(msg, parsed)
            if inner:
                return _handle_pgp(inner, parsed)
            return msg

    # Signed
    if ct == "multipart/signed":
        protocol = (msg.get_param("protocol") or "").lower()
        if protocol == "application/pgp-signature":
            parsed.pgp_signed = True
            parts = msg.get_payload()
            if isinstance(parts, list) and len(parts) >= 2:
                # Use CRLF bytes for verification (RFC 3156)
                import email.policy
                parsed.pgp_signed_data = parts[0].as_bytes(
                    policy=email.policy.SMTP)
                sig = parts[1].get_payload(decode=True)
                if not sig:
                    p = parts[1].get_payload()
                    sig = p.encode("ascii") if isinstance(p, str) else b""
                parsed.pgp_signature = sig
                return parts[0]

    return msg


def _decrypt_pgp_message(msg: Message, parsed: ParsedMessage) -> Message | None:
    """Try to decrypt PGP-encrypted message. Returns inner Message or None."""
    try:
        from tep.services.gpg import decrypt_mime, gpg_available
        if not gpg_available():
            return None

        parts = msg.get_payload()
        if not isinstance(parts, list) or len(parts) < 2:
            return None

        enc_data = parts[1].get_payload(decode=True)
        if not enc_data:
            p = parts[1].get_payload()
            enc_data = p.encode("ascii") if isinstance(p, str) else b""
        if not enc_data:
            return None

        plain, info = decrypt_mime(enc_data)
        if not plain:
            return None

        if info.get("signed"):
            parsed.pgp_signed = True
            if info["valid"]:
                parsed.signature_status = _("verified")
                if info.get("uid"):
                    parsed.signature_info = info["uid"]
            else:
                parsed.signature_status = _("invalid")

        import email
        return email.message_from_bytes(plain)
    except Exception as e:
        logger.error("PGP decrypt failed: %s", e)
        return None


import re

_INLINE_SIGNED_RE = re.compile(
    r"-----BEGIN PGP SIGNED MESSAGE-----.*?-----END PGP SIGNATURE-----",
    re.DOTALL,
)
_INLINE_ENCRYPTED_RE = re.compile(
    r"-----BEGIN PGP MESSAGE-----.*?-----END PGP MESSAGE-----",
    re.DOTALL,
)


def _handle_inline_pgp(text: str, parsed: ParsedMessage) -> str:
    """Process inline PGP blocks in text body. Modifies parsed in-place,
    returns text with PGP blocks replaced by their plaintext."""
    try:
        from tep.services.gpg import gpg_available
        if not gpg_available():
            return text
    except Exception:
        return text

    result = text

    # Process signed blocks
    for match in _INLINE_SIGNED_RE.finditer(text):
        block = match.group(0)
        parsed.pgp_signed = True
        # Store first block for manual verify via `v`
        if not parsed.pgp_inline_blocks:
            parsed.pgp_inline_blocks = []
        parsed.pgp_inline_blocks.append(("signed", block))

    # Process encrypted blocks
    for match in _INLINE_ENCRYPTED_RE.finditer(text):
        block = match.group(0)
        parsed.pgp_encrypted = True
        if not parsed.pgp_inline_blocks:
            parsed.pgp_inline_blocks = []
        parsed.pgp_inline_blocks.append(("encrypted", block))

        # Try to decrypt
        try:
            from tep.services.gpg import decrypt_inline
            plain, info = decrypt_inline(block)
            if plain:
                result = result.replace(block, plain)
                if info.get("signed"):
                    parsed.pgp_signed = True
                    if info["valid"]:
                        parsed.signature_status = _("verified")
                        if info.get("uid"):
                            parsed.signature_info = info["uid"]
                    else:
                        parsed.signature_status = _("invalid")
        except Exception:
            pass

    return result


def parse_raw_eml(raw: bytes) -> Message:
    """Parse raw email bytes, handling mbox/Thunderbird preamble.
    Some .eml files exported from Thunderbird/Evolution start with
    'X-Mozilla-Keys:' or 'From ...' lines before the real headers.
    This strips such preambles before parsing."""
    import email as _email
    # Detect mbox-style preamble: if the parsed message has no From/To/Subject
    # but body contains real headers, try to find the real start
    msg = _email.message_from_bytes(raw)
    if not msg.get("From") and not msg.get("Subject"):
        text = raw.decode("latin-1", errors="replace")
        # Look for first standard email header after preamble
        for header in ("Return-path:", "Return-Path:", "Received:",
                       "From:", "Date:", "MIME-Version:"):
            idx = text.find(f"\n{header}")
            if idx >= 0:
                msg = _email.message_from_bytes(raw[idx + 1:])
                break
    return msg


def parse_message(msg: Message) -> ParsedMessage:
    """Parse email.message.Message into structured ParsedMessage."""
    parsed = ParsedMessage()
    parsed.from_addr = _decode_header(msg.get("From", ""))
    parsed.to_addr = _decode_header(msg.get("To", ""))
    parsed.cc_addr = _decode_header(msg.get("Cc", ""))
    parsed.date = msg.get("Date", "")
    parsed.subject = _decode_header(msg.get("Subject", _("(no subject)")))

    # Handle PGP/MIME before normal parsing
    msg = _handle_pgp(msg, parsed)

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

    # Handle inline PGP in text body (not PGP/MIME)
    if parsed.text_body and not parsed.pgp_signed and not parsed.pgp_encrypted:
        parsed.text_body = _handle_inline_pgp(parsed.text_body, parsed)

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

    if parsed.text_body:
        from tep.utils import collapse_blank_lines
        parsed.text_body = collapse_blank_lines(parsed.text_body)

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


def _can_view_image() -> bool:
    """Check if we can convert images to ASCII art."""
    if _tool_available("chafa"):
        return True
    if _tool_available("jp2a"):
        return True
    try:
        from PIL import Image
        return True
    except ImportError:
        return False


def _image_to_ascii(data: bytes) -> str | None:
    """Convert image bytes to ASCII art for terminal viewing."""
    from tep.utils import get_terminal_width, get_terminal_height

    width = min(get_terminal_width() - 2, 120)
    height = get_terminal_height() - 5

    # Try chafa first (best quality — supports Unicode block chars + colors)
    if _tool_available("chafa"):
        try:
            with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as f:
                f.write(data)
                tmp = f.name
            result = subprocess.run(
                ["chafa", "--size", f"{width}x{height}", tmp],
                capture_output=True, timeout=10,
            )
            os.unlink(tmp)
            if result.returncode == 0 and result.stdout:
                return result.stdout.decode("utf-8", errors="replace")
        except Exception:
            pass

    # Try jp2a (JPEG only, pure ASCII)
    if _tool_available("jp2a"):
        try:
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as f:
                f.write(data)
                tmp = f.name
            result = subprocess.run(
                ["jp2a", "--width", str(width), tmp],
                capture_output=True, timeout=10,
            )
            os.unlink(tmp)
            if result.returncode == 0 and result.stdout:
                return result.stdout.decode("utf-8", errors="replace")
        except Exception:
            pass

    # Fallback: Pillow-based ASCII art
    try:
        return _pillow_ascii(data, width, height)
    except Exception:
        return None


def _pillow_ascii(data: bytes, width: int, height: int) -> str | None:
    """Convert image to ASCII art using Pillow."""
    try:
        from PIL import Image
    except ImportError:
        return None

    import io
    ASCII_CHARS = " .:-=+*#%@"

    try:
        img = Image.open(io.BytesIO(data))
        # Terminal chars are ~2x taller than wide, so double the width ratio
        aspect = img.height / img.width
        new_w = width
        new_h = int(new_w * aspect * 0.5)  # 0.5 compensates for char aspect ratio
        new_h = min(new_h, height)
        if new_h < 1:
            new_h = 1

        img = img.convert("L")  # grayscale
        img = img.resize((new_w, new_h))

        lines = []
        for y in range(new_h):
            line = ""
            for x in range(new_w):
                pixel = img.getpixel((x, y))
                idx = pixel * (len(ASCII_CHARS) - 1) // 255
                line += ASCII_CHARS[idx]
            lines.append(line)

        return "\n".join(lines)
    except Exception:
        return None


def _effective_type(content_type: str, filename: str) -> str:
    """Determine effective content type using both MIME type and file extension.
    Handles application/octet-stream with known extensions."""
    ct = content_type.lower()
    if ct not in ("application/octet-stream", "application/binary", ""):
        return ct
    # Guess from extension
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    ext_map = {
        "pdf": "application/pdf",
        "html": "text/html",
        "htm": "text/html",
        "csv": "text/csv",
        "txt": "text/plain",
        "md": "text/markdown",
        "xml": "text/xml",
        "json": "application/json",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "bmp": "image/bmp",
        "webp": "image/webp",
        "svg": "image/svg+xml",
        "ico": "image/x-icon",
    }
    return ext_map.get(ext, ct)


def can_view(content_type: str, filename: str = "") -> bool:
    """Check if we can convert this content type for terminal viewing."""
    ct = _effective_type(content_type, filename)
    if ct == "text/html":
        return True
    if ct == "application/pdf":
        return _tool_available("pdftotext") or _tool_available("mutool")
    if ct in ("text/csv", "text/plain", "text/xml", "text/markdown", "application/json"):
        return True
    if ct.startswith("image/"):
        return _can_view_image()
    return False


def convert_for_viewing(attachment: Attachment) -> str | None:
    """Convert attachment to text for viewing. Returns text or None."""
    from tep.utils import collapse_blank_lines

    ct = _effective_type(attachment.content_type, attachment.filename)

    if ct == "text/html":
        try:
            html = attachment.data.decode("utf-8", errors="replace")
            return collapse_blank_lines(convert_html_to_text(html))
        except Exception:
            return None

    if ct == "application/pdf":
        text = _convert_pdf_to_text(attachment.data)
        return collapse_blank_lines(text) if text else None

    if ct == "application/json":
        try:
            import json
            text = attachment.data.decode("utf-8", errors="replace")
            parsed = json.loads(text)
            return json.dumps(parsed, ensure_ascii=False, indent=2)
        except (json.JSONDecodeError, Exception):
            # Invalid JSON — show raw
            return attachment.data.decode("utf-8", errors="replace")

    if ct == "text/xml":
        try:
            import xml.dom.minidom
            text = attachment.data.decode("utf-8", errors="replace")
            dom = xml.dom.minidom.parseString(text)
            return dom.toprettyxml(indent="  ")
        except Exception:
            # Invalid XML — show raw
            return attachment.data.decode("utf-8", errors="replace")

    if ct in ("text/plain", "text/csv", "text/markdown"):
        try:
            return collapse_blank_lines(
                attachment.data.decode("utf-8", errors="replace"))
        except Exception:
            return None

    if ct.startswith("image/"):
        return _image_to_ascii(attachment.data)

    return None


def save_attachment(attachment: Attachment, path: str) -> str | None:
    """Save attachment to file. Returns error or None."""
    try:
        with open(path, "wb") as f:
            f.write(attachment.data)
        return None
    except Exception as e:
        return _("Save error: {e}").format(e=e)
