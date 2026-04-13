"""Tests for tep.services.compose"""

import unittest
from unittest.mock import MagicMock

from tep.services.compose import (
    _validate_email,
    _validate_email_list,
    build_forward,
    build_reply,
    parse_email_content,
)


class TestParseEmailContent(unittest.TestCase):
    def test_basic(self):
        content = "To: alice@test.com\nCc: bob@test.com\nSubject: Hi\n\nHello!"
        result = parse_email_content(content)
        self.assertIsNotNone(result)
        self.assertEqual(result["to"], ["alice@test.com"])
        self.assertEqual(result["cc"], ["bob@test.com"])
        self.assertEqual(result["subject"], "Hi")
        self.assertEqual(result["body"], "Hello!")

    def test_multiple_recipients(self):
        content = "To: a@t.com, b@t.com\nCc: \nSubject: Test\n\nBody"
        result = parse_email_content(content)
        self.assertEqual(result["to"], ["a@t.com", "b@t.com"])
        self.assertEqual(result["cc"], [])

    def test_no_recipients(self):
        content = "To: \nSubject: Test\n\nBody"
        result = parse_email_content(content)
        self.assertIsNone(result)

    def test_empty_body(self):
        content = "To: a@t.com\nSubject: Hi\n\n"
        result = parse_email_content(content)
        self.assertIsNotNone(result)
        self.assertEqual(result["body"], "")

    def test_multiline_body(self):
        content = "To: a@t.com\nSubject: Hi\n\nLine 1\nLine 2\nLine 3"
        result = parse_email_content(content)
        self.assertEqual(result["body"], "Line 1\nLine 2\nLine 3")

    def test_default_subject(self):
        content = "To: a@t.com\n\nBody"
        result = parse_email_content(content, "Default Subject")
        self.assertEqual(result["subject"], "Default Subject")

    def test_colon_in_subject(self):
        content = "To: a@t.com\nSubject: Re: Hello: World\n\nBody"
        result = parse_email_content(content)
        self.assertEqual(result["subject"], "Re: Hello: World")


class TestBuildReply(unittest.TestCase):
    def _make_parsed(self, **kwargs):
        msg = MagicMock()
        msg.from_addr = kwargs.get("from_addr", "sender@test.com")
        msg.to_addr = kwargs.get("to_addr", "me@test.com")
        msg.cc_addr = kwargs.get("cc_addr", "")
        msg.subject = kwargs.get("subject", "Hello")
        msg.text_body = kwargs.get("text_body", "Original text")
        msg.date = kwargs.get("date", "Mon, 1 Jan 2025 12:00:00 +0000")
        return msg

    def test_reply_basic(self):
        r = build_reply(self._make_parsed())
        self.assertEqual(r["to"], "sender@test.com")
        self.assertEqual(r["cc"], "")
        self.assertEqual(r["subject"], "Re: Hello")
        self.assertIn("> Original text", r["body"])

    def test_reply_already_has_re(self):
        r = build_reply(self._make_parsed(subject="Re: Hello"))
        self.assertEqual(r["subject"], "Re: Hello")

    def test_reply_all(self):
        r = build_reply(self._make_parsed(cc_addr="other@test.com"), reply_all=True)
        self.assertEqual(r["cc"], "other@test.com")

    def test_reply_all_no_cc(self):
        r = build_reply(self._make_parsed(cc_addr=""), reply_all=True)
        self.assertEqual(r["cc"], "")

    def test_quoted_body(self):
        r = build_reply(self._make_parsed(text_body="Line 1\nLine 2"))
        self.assertIn("> Line 1", r["body"])
        self.assertIn("> Line 2", r["body"])

    def test_empty_body(self):
        r = build_reply(self._make_parsed(text_body=""))
        # Empty body produces no quoted lines, just attribution
        self.assertIn("sender@test.com", r["body"])


class TestBuildForward(unittest.TestCase):
    def test_forward_basic(self):
        msg = MagicMock()
        msg.from_addr = "sender@test.com"
        msg.to_addr = "me@test.com"
        msg.subject = "Hello"
        msg.text_body = "Original text"
        msg.date = "Mon, 1 Jan 2025 12:00:00 +0000"

        r = build_forward(msg)
        self.assertEqual(r["to"], "")
        self.assertEqual(r["subject"], "Fwd: Hello")
        self.assertIn("Пересланное сообщение", r["body"])
        self.assertIn("sender@test.com", r["body"])
        self.assertIn("Original text", r["body"])

    def test_forward_already_has_fwd(self):
        msg = MagicMock()
        msg.from_addr = "s@t.com"
        msg.to_addr = "m@t.com"
        msg.subject = "Fwd: Hello"
        msg.text_body = ""
        msg.date = ""

        r = build_forward(msg)
        self.assertEqual(r["subject"], "Fwd: Hello")


class TestValidateEmail(unittest.TestCase):
    def test_simple(self):
        self.assertTrue(_validate_email("user@example.com"))

    def test_with_name(self):
        self.assertTrue(_validate_email("John Doe <john@example.com>"))

    def test_with_quotes(self):
        self.assertTrue(_validate_email('"John" <john@example.com>'))

    def test_subdomain(self):
        self.assertTrue(_validate_email("user@mail.example.co.uk"))

    def test_plus_addressing(self):
        self.assertTrue(_validate_email("user+tag@example.com"))

    def test_no_at(self):
        self.assertFalse(_validate_email("not-an-email"))

    def test_no_domain(self):
        self.assertFalse(_validate_email("user@"))

    def test_no_tld(self):
        self.assertFalse(_validate_email("user@localhost"))

    def test_empty(self):
        self.assertFalse(_validate_email(""))

    def test_spaces(self):
        self.assertFalse(_validate_email("user @example.com"))

    def test_double_at(self):
        self.assertFalse(_validate_email("user@@example.com"))


class TestValidateEmailList(unittest.TestCase):
    def test_single_valid(self):
        ok, bad = _validate_email_list("user@example.com")
        self.assertTrue(ok)
        self.assertEqual(bad, [])

    def test_multiple_valid(self):
        ok, bad = _validate_email_list("a@b.com, c@d.com, e@f.org")
        self.assertTrue(ok)

    def test_one_invalid(self):
        ok, bad = _validate_email_list("a@b.com, bad-email, c@d.com")
        self.assertFalse(ok)
        self.assertEqual(bad, ["bad-email"])

    def test_all_invalid(self):
        ok, bad = _validate_email_list("nope, also-nope")
        self.assertFalse(ok)
        self.assertEqual(len(bad), 2)

    def test_empty(self):
        ok, bad = _validate_email_list("")
        self.assertTrue(ok)

    def test_with_name_format(self):
        ok, bad = _validate_email_list("Alice <alice@x.com>, bob@y.com")
        self.assertTrue(ok)


if __name__ == "__main__":
    unittest.main()
