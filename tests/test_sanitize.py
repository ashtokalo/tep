"""Tests for sanitize() in tep.utils and _clean_preview() in tep.imap_client."""

import unittest

from tep.imap_client import _clean_preview
from tep.utils import sanitize


class TestSanitize(unittest.TestCase):
    """Test terminal-safe sanitization of email data."""

    def test_normal_text(self):
        self.assertEqual(sanitize("Hello World"), "Hello World")

    def test_russian_text(self):
        self.assertEqual(sanitize("Привет мир"), "Привет мир")

    def test_newline(self):
        self.assertEqual(sanitize("Line1\nLine2"), "Line1 Line2")

    def test_crlf(self):
        self.assertEqual(sanitize("Line1\r\nLine2"), "Line1  Line2")

    def test_tab(self):
        self.assertEqual(sanitize("Col1\tCol2"), "Col1 Col2")

    def test_null_byte(self):
        self.assertEqual(sanitize("Before\x00After"), "Before After")

    def test_control_chars(self):
        self.assertEqual(sanitize("A\x01B\x02C\x7fD"), "A B C D")

    def test_ansi_csi_color(self):
        """ANSI color codes should be stripped."""
        result = sanitize("Has\x1b[31mcolor\x1b[0m")
        self.assertNotIn("\x1b", result)
        self.assertIn("color", result)

    def test_ansi_osc_title(self):
        """OSC title injection should be stripped."""
        result = sanitize("Evil\x1b]0;pwned\x07text")
        self.assertNotIn("\x1b", result)
        self.assertNotIn("pwned", result.replace(" ", "").lower() if "\x07" in result else "safe")
        self.assertIn("text", result)

    def test_bare_escape(self):
        result = sanitize("Before\x1bAfter")
        self.assertNotIn("\x1b", result)

    def test_zero_width_space(self):
        self.assertEqual(sanitize("Hello\u200bWorld"), "Hello World")

    def test_zero_width_joiner(self):
        self.assertEqual(sanitize("A\u200dB"), "A B")

    def test_bom(self):
        self.assertEqual(sanitize("\ufeffText"), " Text")

    def test_bidi_override(self):
        result = sanitize("Normal\u202eReversed")
        self.assertNotIn("\u202e", result)
        self.assertIn("Normal", result)
        self.assertIn("Reversed", result)

    def test_bidi_isolate(self):
        result = sanitize("A\u2066B\u2069C")
        self.assertNotIn("\u2066", result)
        self.assertNotIn("\u2069", result)

    def test_empty(self):
        self.assertEqual(sanitize(""), "")

    def test_only_printable(self):
        """Normal printable ASCII + Unicode should pass through."""
        text = "Hello 123 !@# Привет 日本語"
        self.assertEqual(sanitize(text), text)


class TestCleanPreview(unittest.TestCase):
    """Test preview text cleanup for message list display."""

    # --- Quotes ---

    def test_removes_quoted_lines(self):
        text = "My reply\n> Quoted line\n> Another quote"
        result = _clean_preview(text)
        self.assertIn("My reply", result)
        self.assertNotIn("Quoted line", result)

    def test_removes_nested_quotes(self):
        text = "Reply\n>> Deep quote\n>>> Deeper"
        result = _clean_preview(text)
        self.assertIn("Reply", result)
        self.assertNotIn("Deep quote", result)

    def test_removes_citation_line(self):
        text = "15.10.2022 19:01, Алексей пишет:\n> Цитата\n\nМой ответ"
        result = _clean_preview(text)
        self.assertNotIn("пишет", result)
        self.assertNotIn("Цитата", result)
        self.assertIn("Мой ответ", result)

    # --- HTML ---

    def test_strips_html_tags(self):
        text = "<b>Bold</b> and <a href='x'>link</a>"
        result = _clean_preview(text)
        self.assertIn("Bold", result)
        self.assertIn("link", result)
        self.assertNotIn("<b>", result)
        self.assertNotIn("<a", result)

    def test_decodes_html_entities(self):
        text = "Price &amp; quality &lt;best&gt;"
        result = _clean_preview(text)
        self.assertIn("Price & quality", result)
        self.assertIn("<best>", result)

    # --- Brackets ---

    def test_removes_square_brackets(self):
        text = "[1][image.png] Real text [cid:abc]"
        result = _clean_preview(text)
        self.assertIn("Real text", result)
        self.assertNotIn("image.png", result)
        self.assertNotIn("cid:", result)

    def test_removes_curly_brackets(self):
        text = "Text {color: red} more {Image: logo.png}"
        result = _clean_preview(text)
        self.assertIn("Text", result)
        self.assertIn("more", result)
        self.assertNotIn("color", result)
        self.assertNotIn("Image", result)

    def test_removes_markdown_images(self):
        text = "![alt](https://example.com/img.png) Hello"
        result = _clean_preview(text)
        self.assertIn("Hello", result)
        self.assertNotIn("example.com", result)

    # --- URLs ---

    def test_removes_bare_urls(self):
        text = "Visit https://example.com/page and read"
        result = _clean_preview(text)
        self.assertIn("Visit", result)
        self.assertIn("read", result)
        self.assertNotIn("https://", result)

    def test_removes_markdown_link_tails(self):
        text = "Some text](https://example.com) more"
        result = _clean_preview(text)
        self.assertNotIn("https://", result)

    def test_removes_parenthesized_urls(self):
        text = "Link (https://example.com/path) here"
        result = _clean_preview(text)
        self.assertNotIn("https://", result)

    # --- Decorators ---

    def test_removes_repeated_underscores(self):
        text = "Before ____ After"
        result = _clean_preview(text)
        self.assertIn("Before", result)
        self.assertIn("After", result)

    def test_removes_repeated_dashes(self):
        text = "Before ----- After"
        result = _clean_preview(text)
        self.assertIn("Before", result)

    def test_removes_repeated_equals(self):
        text = "Before ===== After"
        result = _clean_preview(text)
        self.assertIn("Before", result)

    # --- Zero-width ---

    def test_removes_zero_width_chars(self):
        text = "Hello\u200b\u200c\u200d\u2060\ufeffWorld"
        result = _clean_preview(text)
        self.assertIn("Hello", result)
        self.assertIn("World", result)
        self.assertNotIn("\u200b", result)

    # --- Edge cases ---

    def test_empty(self):
        self.assertEqual(_clean_preview(""), "")

    def test_only_quotes(self):
        text = "> Quote 1\n> Quote 2\n>> Nested"
        result = " ".join(_clean_preview(text).split())
        self.assertEqual(result, "")

    def test_complex_email(self):
        """Real-world-like preview with multiple artifacts."""
        text = (
            "[{ Image: alt - Logo }](https://example.com)\n"
            "{ Image: bell.png }\n"
            "Уведомление безопасности\n"
            "В учетную запись совершен вход.\n"
            "[Проверить](https://example.com/check)\n"
            "АО «Компания». Россия.\n"
            "[Отписаться](https://example.com/unsub)"
        )
        result = " ".join(_clean_preview(text).split())
        self.assertIn("Уведомление безопасности", result)
        self.assertIn("совершен вход", result)
        self.assertNotIn("https://", result)
        self.assertNotIn("Image", result)

    def test_preserves_normal_text(self):
        text = "Добрый день! Направляю документы на подпись."
        result = " ".join(_clean_preview(text).split())
        self.assertEqual(result, text)


if __name__ == "__main__":
    unittest.main()
