"""Tests for vCard parsing in tep.cli.contacts."""

import unittest

from tep.cli.contacts import _parse_vcard_stream, _format_vcard


class TestParseVcardStream(unittest.TestCase):

    def test_single_vcard(self):
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:John Doe\n"
            "EMAIL:john@example.com\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0], ("john@example.com", "John Doe"))

    def test_multiple_concatenated(self):
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Alice\n"
            "EMAIL:alice@example.com\n"
            "END:VCARD\n"
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Bob\n"
            "EMAIL:bob@example.com\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(len(contacts), 2)
        self.assertEqual(contacts[0][0], "alice@example.com")
        self.assertEqual(contacts[1][0], "bob@example.com")

    def test_fn_and_n_extraction(self):
        """FN takes precedence; N is used only if FN is absent."""
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Display Name\n"
            "N:Last;First;;;\n"
            "EMAIL:user@example.com\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(contacts[0][1], "Display Name")

    def test_n_only_no_fn(self):
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "N:Smith;Jane;;;\n"
            "EMAIL:jane@example.com\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(contacts[0][1], "Jane Smith")

    def test_n_last_only(self):
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "N:OnlyLast;;;;\n"
            "EMAIL:last@example.com\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(contacts[0][1], "OnlyLast")

    def test_multiple_emails_in_one_card(self):
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Multi Email\n"
            "EMAIL:first@example.com\n"
            "EMAIL:second@example.com\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(len(contacts), 2)
        self.assertEqual(contacts[0][0], "first@example.com")
        self.assertEqual(contacts[1][0], "second@example.com")
        # Both share the same name
        self.assertEqual(contacts[0][1], "Multi Email")
        self.assertEqual(contacts[1][1], "Multi Email")

    def test_ignore_tel_adr_org(self):
        """TEL, ADR, ORG fields should be ignored."""
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Worker\n"
            "TEL:+1234567890\n"
            "ADR:;;123 Main St;City;ST;12345;US\n"
            "ORG:Acme Corp\n"
            "EMAIL:worker@example.com\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0], ("worker@example.com", "Worker"))

    def test_empty_input(self):
        contacts = _parse_vcard_stream("")
        self.assertEqual(contacts, [])

    def test_no_vcard_markers(self):
        contacts = _parse_vcard_stream("just some random text")
        self.assertEqual(contacts, [])

    def test_email_with_type_parameter(self):
        """EMAIL;TYPE=INTERNET:user@example.com should parse correctly."""
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Typed Email\n"
            "EMAIL;TYPE=INTERNET:typed@example.com\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0][0], "typed@example.com")

    def test_email_lowercased(self):
        text = (
            "BEGIN:VCARD\n"
            "VERSION:3.0\n"
            "FN:Case Test\n"
            "EMAIL:UPPER@EXAMPLE.COM\n"
            "END:VCARD\n"
        )
        contacts = _parse_vcard_stream(text)
        self.assertEqual(contacts[0][0], "upper@example.com")


class TestFormatVcard(unittest.TestCase):

    def test_with_name(self):
        vcard = _format_vcard("user@example.com", "John Doe")
        self.assertIn("BEGIN:VCARD", vcard)
        self.assertIn("VERSION:3.0", vcard)
        self.assertIn("FN:John Doe", vcard)
        self.assertIn("EMAIL:user@example.com", vcard)
        self.assertIn("END:VCARD", vcard)
        # N field with last;first
        self.assertIn("N:Doe;John;;;", vcard)

    def test_email_only(self):
        """No name → FN is the email address."""
        vcard = _format_vcard("bare@example.com", "")
        self.assertIn("FN:bare@example.com", vcard)
        self.assertIn("EMAIL:bare@example.com", vcard)

    def test_single_name(self):
        """Single-word name → N:name;;;;"""
        vcard = _format_vcard("mono@example.com", "Mononym")
        self.assertIn("N:Mononym;;;;", vcard)

    def test_valid_vcard_structure(self):
        vcard = _format_vcard("test@example.com", "Test User")
        lines = vcard.split("\n")
        self.assertEqual(lines[0], "BEGIN:VCARD")
        self.assertEqual(lines[-1], "END:VCARD")


class TestRoundTrip(unittest.TestCase):

    def test_format_then_parse(self):
        """format → parse should recover the same data."""
        vcard_text = _format_vcard("alice@example.com", "Alice Wonder")
        contacts = _parse_vcard_stream(vcard_text)
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0][0], "alice@example.com")
        self.assertEqual(contacts[0][1], "Alice Wonder")

    def test_round_trip_multiple(self):
        cards = [
            ("bob@example.com", "Bob Builder"),
            ("eve@example.com", "Eve"),
        ]
        text = "\n".join(_format_vcard(e, n) for e, n in cards)
        parsed = _parse_vcard_stream(text)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(parsed[0][0], "bob@example.com")
        self.assertEqual(parsed[1][0], "eve@example.com")

    def test_round_trip_no_name(self):
        vcard_text = _format_vcard("noname@example.com", "")
        contacts = _parse_vcard_stream(vcard_text)
        self.assertEqual(len(contacts), 1)
        self.assertEqual(contacts[0][0], "noname@example.com")
        # FN is set to email when name is empty
        self.assertEqual(contacts[0][1], "noname@example.com")


if __name__ == "__main__":
    unittest.main()
