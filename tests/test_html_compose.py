"""Tests for services/html_compose.py

Unit tests for individual functions + scenario tests comparing
input fixtures to expected HTML output files.
"""

from pathlib import Path
from unittest.mock import patch

from tep.services.html_compose import (
    markdown_to_html,
    _autolink_urls,
    split_body,
    _extract_html_body,
    _plain_text_to_quote_html,
    _plain_signature_to_html,
    build_html_body,
    get_default_template,
)


FIXTURES = Path(__file__).parent / "fixtures" / "html_compose"


class TestMarkdownToHtml:
    def test_paragraph(self):
        html = markdown_to_html("Hello world")
        assert "<p>Hello world</p>" in html

    def test_bold(self):
        html = markdown_to_html("**bold**")
        assert "<strong>bold</strong>" in html

    def test_link_autolinked(self):
        html = markdown_to_html("see https://example.com here")
        assert 'href="https://example.com"' in html

    def test_empty(self):
        assert markdown_to_html("") == ""
        assert markdown_to_html("   ") == ""

    def test_heading(self):
        html = markdown_to_html("# Title")
        assert "<h1>Title</h1>" in html

    def test_ordered_list(self):
        html = markdown_to_html("1. First\n2. Second")
        assert "<li>First</li>" in html
        assert "<li>Second</li>" in html

    def test_code_block(self):
        html = markdown_to_html("```\nSELECT 1;\n```")
        assert "<code>" in html
        assert "SELECT 1;" in html


class TestAutolinkUrls:
    def test_bare_url(self):
        html = _autolink_urls("<p>visit https://example.com now</p>")
        assert '<a href="https://example.com">https://example.com</a>' in html

    def test_skip_existing_link(self):
        html = '<a href="https://example.com">click</a>'
        assert _autolink_urls(html) == html

    def test_skip_url_inside_a_tag(self):
        html = '<a href="https://a.com">https://a.com</a>'
        result = _autolink_urls(html)
        assert result.count("<a ") == 1

    def test_multiple_urls(self):
        html = "<p>https://a.com and https://b.com</p>"
        result = _autolink_urls(html)
        assert 'href="https://a.com"' in result
        assert 'href="https://b.com"' in result

    def test_no_urls(self):
        html = "<p>no links here</p>"
        assert _autolink_urls(html) == html

    def test_url_with_path(self):
        html = "<p>see https://example.com/path?q=1&x=2</p>"
        result = _autolink_urls(html)
        assert 'href="https://example.com/path?q=1&x=2"' in result

    def test_url_in_text_with_dash(self):
        html = "<p>Manticore doesn't have transactions - https://example.com/docs</p>"
        result = _autolink_urls(html)
        assert 'href="https://example.com/docs"' in result


class TestSplitBody:
    def test_reply_with_quote(self):
        body = "My reply\n\n25 апреля 2026, sender@test.com:\n> original\n> line 2"
        new_text, quoted = split_body(body)
        assert new_text == "My reply"
        assert "25 апреля 2026" in quoted
        assert "> original" in quoted

    def test_no_quote(self):
        body = "Just a plain message"
        new_text, quoted = split_body(body)
        assert new_text == "Just a plain message"
        assert quoted == ""

    def test_strip_signature(self):
        sig = "-- \nJohn Doe"
        body = "Reply text\n\n-- \nJohn Doe\n\n25.04.2026, x@y.com:\n> quoted"
        new_text, quoted = split_body(body, sig)
        assert new_text == "Reply text"
        assert "> quoted" in quoted

    def test_empty_reply(self):
        body = "\n\n25.04.2026, x@y.com:\n> quoted"
        new_text, quoted = split_body(body)
        assert new_text == ""
        assert "> quoted" in quoted

    def test_no_signature_no_quote(self):
        body = "Hello\n\nWorld"
        new_text, quoted = split_body(body)
        assert new_text == "Hello\n\nWorld"
        assert quoted == ""


class TestExtractHtmlBody:
    def test_with_body_tag(self):
        html = "<!DOCTYPE html><html><head></head><body><p>content</p></body></html>"
        assert _extract_html_body(html) == "<p>content</p>"

    def test_with_body_attrs(self):
        html = '<body style="color:red"><p>text</p></body>'
        assert _extract_html_body(html) == "<p>text</p>"

    def test_no_body_tag(self):
        html = "<p>just a fragment</p>"
        assert _extract_html_body(html) == "<p>just a fragment</p>"


class TestPlainSignatureToHtml:
    def test_lines_joined_with_br(self):
        sig = "-- \nJohn Doe\nAcme Corp"
        html = _plain_signature_to_html(sig)
        assert "-- " in html
        assert "<br>" in html
        assert "John Doe" in html
        assert "Acme Corp" in html

    def test_url_autolinked(self):
        sig = "John\nhttps://example.com"
        html = _plain_signature_to_html(sig)
        assert 'href="https://example.com"' in html

    def test_html_escaped(self):
        sig = "Name <admin@test.com>"
        html = _plain_signature_to_html(sig)
        assert "&lt;admin@test.com&gt;" in html

    def test_no_markdown_processing(self):
        sig = "**Bob Smith**"
        html = _plain_signature_to_html(sig)
        # Plain signature: asterisks preserved as-is, NOT converted to <strong>
        assert "**Bob Smith**" in html
        assert "<strong>" not in html

    def test_empty(self):
        assert _plain_signature_to_html("") == ""
        assert _plain_signature_to_html("  ") == ""


class TestPlainTextQuoteHtml:
    def test_basic_quote(self):
        text = "25.04.2026, user@test.com:\n> Hello\n> World"
        html = _plain_text_to_quote_html(text)
        assert "border-left:4px solid #ccc" in html
        assert "<pre" in html
        assert "&gt; Hello" in html  # escaped >

    def test_empty(self):
        assert _plain_text_to_quote_html("") == ""


# --- Scenario tests: fixture files in → expected HTML out ---


def _load_fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _fake_config():
    class FakeConfig:
        pass
    return FakeConfig()


class TestScenarioReplyToPlainText:
    """Scenario 1: HTML reply to a plain-text email.

    Input: markdown reply + signature + quoted plain text (> prefixed)
    Expected: reply converted to HTML, signature as HTML,
              original plain text quoted as pre-formatted text (not markdown-converted),
              all in a full HTML document from template.
    """

    def test_full_output_matches(self):
        reply_md = _load_fixture("reply_markdown.md")
        signature = _load_fixture("signature.md")
        original_plain = _load_fixture("original_plain.txt")
        expected = _load_fixture("expected_reply_to_plain.html")

        quoted = "\n".join(f"> {line}" for line in original_plain.splitlines())
        body = reply_md + "\n\n" + signature + "\n\n25 апреля 2026, alice@example.com:\n" + quoted

        config = _fake_config()
        tpl = get_default_template()
        with patch("tep.services.html_compose.get_template", return_value=tpl):
            result = build_html_body(config, body, signature, original_html="")

        assert result == expected

    def test_properties(self):
        reply_md = _load_fixture("reply_markdown.md")
        signature = _load_fixture("signature.md")
        original_plain = _load_fixture("original_plain.txt")

        quoted = "\n".join(f"> {line}" for line in original_plain.splitlines())
        body = reply_md + "\n\n" + signature + "\n\n25 апреля 2026, alice@example.com:\n" + quoted

        config = _fake_config()
        tpl = get_default_template()
        with patch("tep.services.html_compose.get_template", return_value=tpl):
            result = build_html_body(config, body, signature, original_html="")

        # Full HTML document
        assert "<!DOCTYPE html>" in result
        assert "<html>" in result
        # Reply converted to HTML
        assert "<strong>revenue growth</strong>" in result
        assert "<em>focus</em>" in result
        assert "<li>" in result
        # URLs auto-linked
        assert 'href="https://example.com/dashboard"' in result
        assert 'href="https://calendar.example.com/book"' in result
        # Signature as HTML (once)
        assert result.count("Bob Smith") == 1
        assert 'href="https://acme.example.com"' in result
        # Original plain text quoted as pre-formatted (not markdown)
        assert "<pre" in result
        assert "border-left:4px solid #ccc" in result
        assert "&gt; Hi team," in result  # escaped >


class TestScenarioReplyToHtml:
    """Scenario 2: HTML reply to an HTML email.

    Input: markdown reply + signature + quoted text (ignored),
           original_html = full HTML document
    Expected: reply converted to HTML, signature as HTML,
              original HTML body content preserved in styled div.
    """

    def test_full_output_matches(self):
        reply_md = _load_fixture("reply_markdown.md")
        signature = _load_fixture("signature.md")
        original_html = _load_fixture("original_html.html")
        expected = _load_fixture("expected_reply_to_html.html")

        body = (reply_md + "\n\n" + signature
                + "\n\n25 апреля 2026, alice@example.com:\n> Hi team,\n> Please review")

        config = _fake_config()
        tpl = get_default_template()
        with patch("tep.services.html_compose.get_template", return_value=tpl):
            result = build_html_body(config, body, signature, original_html=original_html)

        assert result == expected

    def test_properties(self):
        reply_md = _load_fixture("reply_markdown.md")
        signature = _load_fixture("signature.md")
        original_html = _load_fixture("original_html.html")

        body = (reply_md + "\n\n" + signature
                + "\n\n25 апреля 2026, alice@example.com:\n> Hi team,\n> Please review")

        config = _fake_config()
        tpl = get_default_template()
        with patch("tep.services.html_compose.get_template", return_value=tpl):
            result = build_html_body(config, body, signature, original_html=original_html)

        # Reply converted to HTML
        assert "<strong>revenue growth</strong>" in result
        # Original HTML preserved (not text version)
        assert '<span class="highlight">Q1 results</span>' in result
        assert '<a href="https://example.com/report">full report</a>' in result
        assert "<strong>15%</strong>" in result
        # Original wrapped in styled div
        assert "border-left:4px solid #ccc" in result
        # No plain-text quote marks in output
        assert "&gt; Hi team" not in result
        # Signature once
        assert result.count("Bob Smith") == 1


class TestScenarioNewMessage:
    """Scenario 3: New HTML message (no reply).

    Input: markdown body + signature
    Expected: body converted to HTML, signature as HTML,
              no quoted section, full HTML document from template.
    """

    def test_full_output_matches(self):
        reply_md = _load_fixture("reply_markdown.md")
        signature = _load_fixture("signature.md")
        expected = _load_fixture("expected_new_message.html")

        body = reply_md + "\n\n" + signature

        config = _fake_config()
        tpl = get_default_template()
        with patch("tep.services.html_compose.get_template", return_value=tpl):
            result = build_html_body(config, body, signature)

        assert result == expected

    def test_properties(self):
        reply_md = _load_fixture("reply_markdown.md")
        signature = _load_fixture("signature.md")

        body = reply_md + "\n\n" + signature

        config = _fake_config()
        tpl = get_default_template()
        with patch("tep.services.html_compose.get_template", return_value=tpl):
            result = build_html_body(config, body, signature)

        # Full HTML document
        assert "<!DOCTYPE html>" in result
        assert "<head><meta charset" in result
        # Body converted to HTML
        assert "<strong>revenue growth</strong>" in result
        assert "<em>focus</em>" in result
        assert "<ol>" in result
        assert "<code>" in result
        # URLs auto-linked
        assert 'href="https://example.com/dashboard"' in result
        assert 'href="https://calendar.example.com/book"' in result
        # Signature present (once), plain mode — no markdown, just <br>
        assert result.count("Bob Smith") == 1
        assert "<br>" in result
        # No quote section
        assert "border-left:4px solid #ccc" not in result
        # No template placeholders left
        assert "{{ content }}" not in result
        assert "{{ signature }}" not in result
        assert "{{ quoted_email }}" not in result


class TestScenarioHtmlSignature:
    """Scenario 4: New message with html_signature (markdown-based).

    When html_signature is set, it is treated as markdown and
    converted with full formatting (bold, italic, links, etc.).
    The regular signature field is ignored for HTML rendering.
    """

    def test_html_signature_as_markdown(self):
        config = _fake_config()
        tpl = get_default_template()
        body = "Hello world"
        signature = "-- \nPlain Bob"
        html_sig = "-- \n**Bob Smith** | [Acme](https://acme.example.com)"

        with patch("tep.services.html_compose.get_template", return_value=tpl):
            result = build_html_body(config, body, signature,
                                     html_signature=html_sig)

        # html_signature used (markdown-converted), not plain signature
        assert "<strong>Bob Smith</strong>" in result
        assert 'href="https://acme.example.com"' in result
        # Plain signature NOT used
        assert "Plain Bob" not in result

    def test_plain_fallback_when_no_html_signature(self):
        config = _fake_config()
        tpl = get_default_template()
        body = "Hello world"
        signature = "-- \n**Bob Smith**\nhttps://acme.example.com"

        with patch("tep.services.html_compose.get_template", return_value=tpl):
            result = build_html_body(config, body, signature,
                                     html_signature="")

        # Plain mode: asterisks NOT converted to bold
        assert "**Bob Smith**" in result
        assert "<strong>Bob Smith</strong>" not in result
        # But URL is auto-linked
        assert 'href="https://acme.example.com"' in result
        # Line breaks used
        assert "<br>" in result
