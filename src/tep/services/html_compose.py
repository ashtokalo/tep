"""Markdown → HTML conversion for outgoing emails.

Handles new messages (full HTML document from template) and replies
(original HTML body in styled blockquote, new text prepended).
"""

import re
from pathlib import Path


def markdown_to_html(text: str) -> str:
    """Convert Markdown text to HTML fragment with auto-linked URLs."""
    if not text.strip():
        return ""
    try:
        import markdown
        html = markdown.markdown(text, extensions=["extra"])
    except ImportError:
        html = _fallback_convert(text)
    return _autolink_urls(html)


def _autolink_urls(html: str) -> str:
    """Convert bare URLs in HTML text nodes to clickable <a href> links.
    Skips URLs already inside <a> tags."""
    parts = re.split(r"(<[^>]+>)", html)
    in_a = 0
    result = []
    for part in parts:
        if part.startswith("<"):
            lower = part.lower()
            if lower.startswith("<a ") or lower.startswith("<a>"):
                in_a += 1
            elif lower.startswith("</a"):
                in_a = max(0, in_a - 1)
            result.append(part)
        else:
            if in_a:
                result.append(part)
            else:
                part = re.sub(
                    r"(https?://[^\s<>\"')\]]+)",
                    r'<a href="\1">\1</a>',
                    part,
                )
                result.append(part)
    return "".join(result)


def split_body(body: str, signature: str = "") -> tuple[str, str]:
    """Split compose body into (new_text, quoted_section).

    new_text: user's reply without signature
    quoted_section: the header line + '> ' prefixed lines (raw text)
    """
    lines = body.splitlines()
    cut = len(lines)
    # Find quote start: a line ending with ':' followed by '> ' lines
    for i in range(len(lines) - 1):
        stripped = lines[i].rstrip()
        if stripped.endswith(":") and i + 1 < len(lines) and lines[i + 1].startswith("> "):
            cut = i
            break

    new_text = "\n".join(lines[:cut]).strip()
    quoted_section = "\n".join(lines[cut:]).strip()

    # Strip signature from end of new text
    if signature:
        sig = signature.strip()
        if new_text.endswith(sig):
            new_text = new_text[: -len(sig)].rstrip()

    return new_text, quoted_section


def _extract_html_body(html: str) -> str:
    """Extract content inside <body> tags from HTML.
    If no <body> tag found, return the HTML as-is."""
    m = re.search(r"<body[^>]*>(.*)</body>", html, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return html.strip()


def _plain_text_to_quote_html(quoted_section: str) -> str:
    """Convert a plain-text quoted section to HTML blockquote.
    Preserves the text as-is (no markdown conversion), just escapes HTML."""
    if not quoted_section.strip():
        return ""
    escaped = (quoted_section
               .replace("&", "&amp;")
               .replace("<", "&lt;")
               .replace(">", "&gt;"))
    return (
        '<div style="border-left:4px solid #ccc;'
        'margin:1em 0 0 0;padding:0 0 0 1em;color:#555">\n'
        '<pre style="white-space:pre-wrap;font-family:inherit;margin:0">'
        + escaped
        + "</pre>\n</div>"
    )


def get_default_template() -> str:
    """Load the built-in default HTML template from package data."""
    template_path = Path(__file__).parent.parent / "data" / "html_template.html"
    try:
        return template_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return (
            "<!DOCTYPE html>\n<html>\n"
            "<head><meta charset=\"utf-8\"></head>\n"
            "<body>\n{{ content }}\n{{ signature }}\n{{ quoted_email }}\n"
            "</body>\n</html>\n"
        )


def get_template(config) -> str:
    """Load user's custom template or fall back to the built-in default."""
    from tep.config import get_config_dir
    user_path = get_config_dir() / "html_template.html"
    if user_path.exists():
        content = user_path.read_text(encoding="utf-8").strip()
        if content:
            return content
    return get_default_template()


def _plain_signature_to_html(signature: str) -> str:
    """Convert a plain-text signature to HTML preserving line breaks.
    Each line becomes a line in HTML separated by <br>."""
    if not signature.strip():
        return ""
    lines = signature.strip().splitlines()
    escaped = [
        _autolink_urls(
            line.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        )
        for line in lines
    ]
    return "<br>\n".join(escaped)


def build_html_body(config, body: str, signature: str = "",
                    original_html: str = "",
                    html_signature: str = "") -> str:
    """Build complete HTML email body.

    For replies to HTML (original_html present):
      - Extract user's new text, convert to HTML
      - Wrap original HTML body content in styled quote div

    For replies to plain text (no original_html, but body has '> ' quotes):
      - Extract user's new text, convert to HTML
      - Wrap quoted text section as pre-formatted text in styled div

    For new messages:
      - Convert body (minus signature) to HTML
    """
    template = get_template(config)

    sig_html = ""
    if html_signature:
        sig_html = markdown_to_html(html_signature.strip())
    elif signature:
        sig_html = _plain_signature_to_html(signature)

    new_text, quoted_section = split_body(body, signature)
    content_html = markdown_to_html(new_text) if new_text else ""

    if original_html:
        # Reply to HTML: use original HTML for quote
        body_content = _extract_html_body(original_html)
        quoted_html = (
            '<div style="border-left:4px solid #ccc;'
            'margin:1em 0 0 0;padding:0 0 0 1em">\n'
            + body_content
            + "\n</div>"
        )
    elif quoted_section:
        # Reply to plain text: quote as pre-formatted text
        quoted_html = _plain_text_to_quote_html(quoted_section)
    else:
        # New message: no quote
        quoted_html = ""

    # Fill template placeholders
    result = template
    result = result.replace("{{ content }}", content_html)
    result = result.replace("{{ signature }}", sig_html)
    result = result.replace("{{ quoted_email }}", quoted_html)

    return result


def _fallback_convert(text: str) -> str:
    """Basic Markdown → HTML when markdown library is unavailable."""
    html = ""
    for line in text.splitlines():
        line = line.rstrip()
        if not line:
            html += "<br>\n"
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            level = len(m.group(1))
            html += f"<h{level}>{_escape(m.group(2))}</h{level}>\n"
            continue
        if line.startswith("> "):
            html += f"<blockquote>{_escape(line[2:])}</blockquote>\n"
            continue
        html += f"<p>{_inline(_escape(line))}</p>\n"
    return html


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _inline(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*(.+?)\*", r"<em>\1</em>", text)
    text = re.sub(r"`(.+?)`", r"<code>\1</code>", text)
    return text
