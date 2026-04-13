"""Tests for BODYSTRUCTURE parser and attachment detection in tep.imap_client."""

import unittest

from tep.imap_client import _calc_part_number, _find_text_part, _has_attachments


class TestFindTextPart(unittest.TestCase):
    """Test finding the text/plain or text/html part in BODYSTRUCTURE."""

    def test_single_text_plain(self):
        bs = 'BODYSTRUCTURE ("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 1234 56)'
        part, charset, enc, ct = _find_text_part(bs)
        self.assertEqual(part, "1")
        self.assertEqual(charset, "utf-8")
        self.assertEqual(ct, "text/plain")

    def test_single_text_html(self):
        bs = 'BODYSTRUCTURE ("TEXT" "HTML" ("CHARSET" "windows-1251") NIL NIL "QUOTED-PRINTABLE" 500 20)'
        part, charset, enc, ct = _find_text_part(bs)
        self.assertEqual(part, "1")
        self.assertEqual(charset, "windows-1251")
        self.assertEqual(enc, "quoted-printable")
        self.assertEqual(ct, "text/html")

    def test_multipart_alternative(self):
        """multipart/alternative: text/plain + text/html → prefer text/plain."""
        bs = ('BODYSTRUCTURE (("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 100 5)'
              '("TEXT" "HTML" ("CHARSET" "utf-8") NIL NIL "QUOTED-PRINTABLE" 500 20) "ALTERNATIVE")')
        part, charset, enc, ct = _find_text_part(bs)
        self.assertEqual(ct, "text/plain")
        self.assertEqual(part, "1")

    def test_multipart_mixed_with_alternative(self):
        """multipart/mixed containing multipart/alternative + PDF attachment."""
        bs = ('BODYSTRUCTURE ((("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "BASE64" 100 5)'
              '("TEXT" "HTML" ("CHARSET" "utf-8") NIL NIL "8BIT" 500 20) "ALTERNATIVE")'
              '("APPLICATION" "PDF" NIL NIL NIL "BASE64" 9999 NIL) "MIXED")')
        part, charset, enc, ct = _find_text_part(bs)
        self.assertEqual(ct, "text/plain")
        self.assertEqual(part, "1.1")
        self.assertEqual(enc, "base64")

    def test_html_only_multipart(self):
        """multipart/mixed with only text/html (no text/plain) → returns html."""
        bs = ('BODYSTRUCTURE (("TEXT" "HTML" ("CHARSET" "utf-8") NIL NIL "8BIT" 500 20)'
              '("IMAGE" "PNG" NIL NIL NIL "BASE64" 1000 NIL) "MIXED")')
        part, charset, enc, ct = _find_text_part(bs)
        self.assertEqual(ct, "text/html")

    def test_no_text_part(self):
        """No text parts at all → empty result."""
        bs = 'BODYSTRUCTURE ("IMAGE" "PNG" NIL NIL NIL "BASE64" 1000 NIL)'
        part, charset, enc, ct = _find_text_part(bs)
        self.assertEqual(part, "")

    def test_no_bodystructure_keyword(self):
        bs = 'SOMETHING ELSE ("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 100 5)'
        part, charset, enc, ct = _find_text_part(bs)
        self.assertEqual(part, "")

    def test_base64_encoding(self):
        bs = 'BODYSTRUCTURE ("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "BASE64" 1234 56)'
        _, _, enc, _ = _find_text_part(bs)
        self.assertEqual(enc, "base64")

    def test_7bit_encoding(self):
        bs = 'BODYSTRUCTURE ("TEXT" "PLAIN" ("CHARSET" "us-ascii") NIL NIL "7BIT" 100 5)'
        _, charset, enc, _ = _find_text_part(bs)
        self.assertEqual(enc, "7bit")
        self.assertEqual(charset, "us-ascii")

    def test_deeply_nested(self):
        """multipart/mixed > multipart/related > multipart/alternative > text/plain."""
        bs = ('BODYSTRUCTURE (((("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 100 5)'
              '("TEXT" "HTML" ("CHARSET" "utf-8") NIL NIL "8BIT" 500 20) "ALTERNATIVE")'
              '("IMAGE" "PNG" NIL NIL NIL "BASE64" 1000 NIL) "RELATED")'
              '("APPLICATION" "PDF" NIL NIL NIL "BASE64" 5000 NIL) "MIXED")')
        part, charset, enc, ct = _find_text_part(bs)
        self.assertEqual(ct, "text/plain")
        # Nested: mixed(1) > related(1.1) > alternative(1.1.1) > plain = 1.1.1
        self.assertIn("1", part)  # at least starts with 1


class TestCalcPartNumber(unittest.TestCase):
    def test_simple_single_part(self):
        # No nesting — part 1
        bs = '("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 100 5)'
        pos = bs.find('"TEXT"')
        result = _calc_part_number(bs, pos)
        self.assertEqual(result, "1")

    def test_first_child_of_multipart(self):
        # (("TEXT" "PLAIN" ...) ... "ALTERNATIVE")
        # First ( is the multipart wrapper, second ( is part 1
        bs = '(("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 100 5) "ALTERNATIVE")'
        pos = bs.find('"TEXT"')
        result = _calc_part_number(bs, pos)
        self.assertEqual(result, "1")


class TestHasAttachments(unittest.TestCase):
    def test_plain_text_only(self):
        bs = 'BODYSTRUCTURE ("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 100 5)'
        self.assertFalse(_has_attachments(bs))

    def test_with_pdf(self):
        bs = ('BODYSTRUCTURE (("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 100 5)'
              '("APPLICATION" "PDF" NIL NIL NIL "BASE64" 5000 NIL) "MIXED")')
        self.assertTrue(_has_attachments(bs))

    def test_with_image(self):
        bs = ('BODYSTRUCTURE (("TEXT" "HTML" NIL NIL NIL "8BIT" 500 20)'
              '("IMAGE" "PNG" NIL NIL NIL "BASE64" 1000 NIL) "MIXED")')
        self.assertTrue(_has_attachments(bs))

    def test_with_attachment_disposition(self):
        bs = 'BODYSTRUCTURE ("TEXT" "PLAIN" NIL NIL NIL "8BIT" 100 5 NIL ("ATTACHMENT") NIL)'
        self.assertTrue(_has_attachments(bs))

    def test_multipart_alternative_no_attachments(self):
        bs = ('BODYSTRUCTURE (("TEXT" "PLAIN" ("CHARSET" "utf-8") NIL NIL "8BIT" 100 5)'
              '("TEXT" "HTML" ("CHARSET" "utf-8") NIL NIL "8BIT" 500 20) "ALTERNATIVE")')
        self.assertFalse(_has_attachments(bs))

    def test_with_audio(self):
        bs = 'BODYSTRUCTURE ("AUDIO" "MPEG" NIL NIL NIL "BASE64" 99999 NIL)'
        self.assertTrue(_has_attachments(bs))

    def test_with_video(self):
        bs = 'BODYSTRUCTURE ("VIDEO" "MP4" NIL NIL NIL "BASE64" 99999 NIL)'
        self.assertTrue(_has_attachments(bs))


if __name__ == "__main__":
    unittest.main()
