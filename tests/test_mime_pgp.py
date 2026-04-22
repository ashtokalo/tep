"""Tests for PGP/MIME and inline PGP handling in tep.mime_handler."""

import email
import re
import unittest
from unittest.mock import patch, MagicMock
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase

from tep.mime_handler import (
    parse_raw_eml, _handle_pgp, ParsedMessage,
    _INLINE_SIGNED_RE, _INLINE_ENCRYPTED_RE,
    _handle_inline_pgp,
)


class TestParseRawEml(unittest.TestCase):

    def test_normal_email(self):
        raw = (
            b"From: sender@example.com\r\n"
            b"To: recipient@example.com\r\n"
            b"Subject: Test\r\n"
            b"Date: Mon, 01 Jan 2024 12:00:00 +0000\r\n"
            b"\r\n"
            b"Hello World\r\n"
        )
        msg = parse_raw_eml(raw)
        self.assertEqual(msg["From"], "sender@example.com")
        self.assertEqual(msg["Subject"], "Test")

    def test_mbox_with_mozilla_keys(self):
        """Thunderbird .eml with X-Mozilla-Keys: preamble."""
        raw = (
            b"X-Mozilla-Keys:                                                \r\n"
            b"From: real@example.com\r\n"
            b"To: other@example.com\r\n"
            b"Subject: Real Subject\r\n"
            b"\r\n"
            b"Body text\r\n"
        )
        msg = parse_raw_eml(raw)
        self.assertEqual(msg["From"], "real@example.com")
        self.assertEqual(msg["Subject"], "Real Subject")

    def test_mbox_with_from_line(self):
        """Mbox file with 'From ' envelope line before real headers."""
        raw = (
            b"From someone@example.com Mon Jan 01 12:00:00 2024\r\n"
            b"Return-Path: <sender@example.com>\r\n"
            b"From: sender@example.com\r\n"
            b"To: recipient@example.com\r\n"
            b"Subject: Mbox Test\r\n"
            b"\r\n"
            b"Body content\r\n"
        )
        msg = parse_raw_eml(raw)
        self.assertIsNotNone(msg["From"])
        self.assertIn("sender@example.com", msg["From"])

    def test_already_good_email(self):
        """Normal email with From header — no stripping needed."""
        raw = (
            b"From: normal@example.com\r\n"
            b"Subject: Normal\r\n"
            b"\r\n"
            b"Body\r\n"
        )
        msg = parse_raw_eml(raw)
        self.assertEqual(msg["From"], "normal@example.com")


class TestHandlePgpSigned(unittest.TestCase):
    """Test _handle_pgp with multipart/signed; protocol=application/pgp-signature."""

    def _build_signed_message(self):
        """Build a real multipart/signed message."""
        outer = MIMEMultipart("signed", protocol="application/pgp-signature",
                              micalg="pgp-sha256")

        body_part = MIMEText("Hello, signed world!", "plain", "utf-8")
        outer.attach(body_part)

        sig_part = MIMEBase("application", "pgp-signature",
                            name="signature.asc")
        sig_part.set_payload(b"-----BEGIN PGP SIGNATURE-----\nfakesig\n-----END PGP SIGNATURE-----")
        sig_part.add_header("Content-Disposition", "attachment",
                            filename="signature.asc")
        outer.attach(sig_part)

        return outer

    def test_pgp_signed_detected(self):
        msg = self._build_signed_message()
        parsed = ParsedMessage()
        inner = _handle_pgp(msg, parsed)
        self.assertTrue(parsed.pgp_signed)
        self.assertIsNotNone(parsed.pgp_signed_data)
        self.assertIsNotNone(parsed.pgp_signature)

    def test_pgp_signed_data_content(self):
        msg = self._build_signed_message()
        parsed = ParsedMessage()
        inner = _handle_pgp(msg, parsed)
        # pgp_signed_data should be SMTP-policy bytes of the first part
        # (may be base64-encoded)
        self.assertIsInstance(parsed.pgp_signed_data, bytes)
        self.assertIn(b"Content-Type: text/plain", parsed.pgp_signed_data)
        self.assertGreater(len(parsed.pgp_signed_data), 0)

    def test_pgp_signature_extracted(self):
        msg = self._build_signed_message()
        parsed = ParsedMessage()
        _handle_pgp(msg, parsed)
        self.assertIn(b"BEGIN PGP SIGNATURE", parsed.pgp_signature)

    def test_inner_is_body_part(self):
        msg = self._build_signed_message()
        parsed = ParsedMessage()
        inner = _handle_pgp(msg, parsed)
        # inner should be the signed body part (text/plain)
        self.assertEqual(inner.get_content_type(), "text/plain")

    def test_non_pgp_multipart_passthrough(self):
        """Regular multipart/mixed should pass through unchanged."""
        msg = MIMEMultipart("mixed")
        msg.attach(MIMEText("Body", "plain"))
        parsed = ParsedMessage()
        result = _handle_pgp(msg, parsed)
        self.assertFalse(parsed.pgp_signed)
        self.assertIs(result, msg)


class TestInlineSignedRegex(unittest.TestCase):

    def test_signed_block_matches(self):
        text = (
            "Before\n"
            "-----BEGIN PGP SIGNED MESSAGE-----\n"
            "Hash: SHA256\n"
            "\n"
            "Signed content here\n"
            "-----BEGIN PGP SIGNATURE-----\n"
            "iQEzBAABCAAdFiEE...\n"
            "-----END PGP SIGNATURE-----\n"
            "After\n"
        )
        matches = _INLINE_SIGNED_RE.findall(text)
        self.assertEqual(len(matches), 1)
        self.assertIn("Signed content here", matches[0])

    def test_no_signed_block(self):
        text = "Just normal text, nothing to see here."
        matches = _INLINE_SIGNED_RE.findall(text)
        self.assertEqual(len(matches), 0)


class TestInlineEncryptedRegex(unittest.TestCase):

    def test_encrypted_block_matches(self):
        text = (
            "Prefix\n"
            "-----BEGIN PGP MESSAGE-----\n"
            "hQEMA7q0a...\n"
            "encrypted data\n"
            "-----END PGP MESSAGE-----\n"
            "Suffix\n"
        )
        matches = _INLINE_ENCRYPTED_RE.findall(text)
        self.assertEqual(len(matches), 1)
        self.assertIn("encrypted data", matches[0])

    def test_no_encrypted_block(self):
        text = "Normal email body"
        matches = _INLINE_ENCRYPTED_RE.findall(text)
        self.assertEqual(len(matches), 0)

    def test_multiple_blocks(self):
        text = (
            "-----BEGIN PGP MESSAGE-----\ndata1\n-----END PGP MESSAGE-----\n"
            "between\n"
            "-----BEGIN PGP MESSAGE-----\ndata2\n-----END PGP MESSAGE-----\n"
        )
        matches = _INLINE_ENCRYPTED_RE.findall(text)
        self.assertEqual(len(matches), 2)


class TestHandleInlinePgp(unittest.TestCase):

    @patch("tep.services.gpg.gpg_available", return_value=True)
    def test_signed_block_sets_pgp_signed(self, mock_avail):
        text = (
            "-----BEGIN PGP SIGNED MESSAGE-----\n"
            "Hash: SHA256\n"
            "\n"
            "This is signed\n"
            "-----BEGIN PGP SIGNATURE-----\n"
            "fakesig\n"
            "-----END PGP SIGNATURE-----\n"
        )
        parsed = ParsedMessage()
        result = _handle_inline_pgp(text, parsed)
        self.assertTrue(parsed.pgp_signed)
        self.assertIsNotNone(parsed.pgp_inline_blocks)
        self.assertEqual(len(parsed.pgp_inline_blocks), 1)
        self.assertEqual(parsed.pgp_inline_blocks[0][0], "signed")

    @patch("tep.services.gpg.decrypt_inline")
    @patch("tep.services.gpg.gpg_available", return_value=True)
    def test_encrypted_block_decrypted(self, mock_avail, mock_decrypt):
        mock_decrypt.return_value = (
            "Decrypted text here",
            {"signed": False, "valid": False, "key_id": "", "uid": ""},
        )
        text = (
            "Before\n"
            "-----BEGIN PGP MESSAGE-----\n"
            "encrypted\n"
            "-----END PGP MESSAGE-----\n"
            "After\n"
        )
        parsed = ParsedMessage()
        result = _handle_inline_pgp(text, parsed)
        self.assertTrue(parsed.pgp_encrypted)
        self.assertIn("Decrypted text here", result)
        # The encrypted block should be replaced
        self.assertNotIn("BEGIN PGP MESSAGE", result)

    @patch("tep.services.gpg.decrypt_inline")
    @patch("tep.services.gpg.gpg_available", return_value=True)
    def test_encrypted_signed_sets_signature_status(self, mock_avail, mock_decrypt):
        mock_decrypt.return_value = (
            "Plaintext",
            {"signed": True, "valid": True, "key_id": "AABB",
             "uid": "Test <test@example.com>"},
        )
        text = (
            "-----BEGIN PGP MESSAGE-----\n"
            "enc\n"
            "-----END PGP MESSAGE-----\n"
        )
        parsed = ParsedMessage()
        _handle_inline_pgp(text, parsed)
        self.assertTrue(parsed.pgp_signed)

    @patch("tep.services.gpg.gpg_available", return_value=False)
    def test_gpg_not_available(self, mock_avail):
        """When gpg is not available, text should pass through unchanged."""
        text = (
            "-----BEGIN PGP SIGNED MESSAGE-----\n"
            "Hash: SHA256\n"
            "content\n"
            "-----BEGIN PGP SIGNATURE-----\n"
            "sig\n"
            "-----END PGP SIGNATURE-----\n"
        )
        parsed = ParsedMessage()
        result = _handle_inline_pgp(text, parsed)
        self.assertFalse(parsed.pgp_signed)
        self.assertEqual(result, text)


if __name__ == "__main__":
    unittest.main()
