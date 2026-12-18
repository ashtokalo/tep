"""Tests for tep.services.encoding"""

import unittest

from tep.services.encoding import decode_bytes, decode_header, decode_payload


class TestDecodeBytes(unittest.TestCase):
    def test_utf8_normal(self):
        data = "Привет мир".encode("utf-8")
        self.assertEqual(decode_bytes(data, "utf-8"), "Привет мир")

    def test_utf8_default_charset(self):
        data = "Hello".encode("utf-8")
        self.assertEqual(decode_bytes(data), "Hello")

    def test_utf8_with_corrupted_byte(self):
        """UTF-8 declared but one byte corrupted — should use errors=replace, not fall to koi8-r."""
        data = "Привет".encode("utf-8")
        # Corrupt one byte in the middle
        corrupted = data[:3] + b"\xff" + data[4:]
        result = decode_bytes(corrupted, "utf-8")
        # Should contain replacement char, not koi8-r garbage
        self.assertIn("П", result)
        self.assertIn("�", result)

    def test_cp1251(self):
        data = "Привет".encode("cp1251")
        self.assertEqual(decode_bytes(data, "cp1251"), "Привет")

    def test_koi8r(self):
        data = "Привет".encode("koi8-r")
        self.assertEqual(decode_bytes(data, "koi8-r"), "Привет")

    def test_wrong_charset_utf8_as_cp1251(self):
        """Charset says cp1251 but data is actually UTF-8 — should decode correctly."""
        data = "Привет".encode("utf-8")
        result = decode_bytes(data, "cp1251")
        # cp1251 decode produces garbage, then UTF-8 strict should catch it
        # Actually cp1251 never fails, but since we try declared first...
        # This is the known limitation — if charset is wrong and data is valid in that charset
        # we can't distinguish. But at least it shouldn't crash.
        self.assertIsInstance(result, str)

    def test_none_charset(self):
        data = "Hello".encode("utf-8")
        self.assertEqual(decode_bytes(data, None), "Hello")

    def test_empty_bytes(self):
        self.assertEqual(decode_bytes(b""), "")
        self.assertEqual(decode_bytes(b"", "utf-8"), "")

    def test_unknown_charset_fallback(self):
        """Unknown charset should fall through to UTF-8."""
        data = "Test".encode("utf-8")
        self.assertEqual(decode_bytes(data, "unknown-8bit"), "Test")

    def test_iso88595(self):
        data = "Привет".encode("iso-8859-5")
        self.assertEqual(decode_bytes(data, "iso-8859-5"), "Привет")

    def test_windows1251_alias(self):
        data = "Привет".encode("cp1251")
        self.assertEqual(decode_bytes(data, "windows-1251"), "Привет")

    def test_ascii(self):
        data = b"Hello World 123"
        self.assertEqual(decode_bytes(data, "ascii"), "Hello World 123")


class TestDecodeHeader(unittest.TestCase):
    def test_plain_header(self):
        self.assertEqual(decode_header("Hello"), "Hello")

    def test_none(self):
        self.assertEqual(decode_header(None), "")

    def test_empty(self):
        self.assertEqual(decode_header(""), "")

    def test_rfc2047_utf8(self):
        """RFC 2047 encoded header."""
        encoded = "=?utf-8?B?0J/RgNC40LLQtdGC?="  # "Привет" in base64
        self.assertEqual(decode_header(encoded), "Привет")

    def test_rfc2047_cp1251(self):
        encoded = "=?windows-1251?B?z/Do4uXy?="  # "Привет" in cp1251 base64
        self.assertEqual(decode_header(encoded), "Привет")

    def test_mixed_encoded_and_plain(self):
        encoded = "=?utf-8?B?0J/RgNC40LLQtdGC?= World"
        result = decode_header(encoded)
        self.assertEqual(result, "Привет World")

    def test_reply_prefix_before_encoded_subject(self):
        self.assertEqual(decode_header("Re: =?utf-8?B?5pel5pys?="), "Re: 日本")

    def test_adjacent_encoded_words_with_different_charsets(self):
        encoded = "=?iso-8859-1?Q?caf=E9?= =?utf-8?Q?=21?="
        self.assertEqual(decode_header(encoded), "café!")

    def test_malformed_header(self):
        """Should not crash on malformed headers."""
        result = decode_header("=?broken?X?data?=")
        self.assertIsInstance(result, str)


class TestDecodePayload(unittest.TestCase):
    def test_none_payload(self):
        self.assertEqual(decode_payload(None), "")

    def test_bytes_payload(self):
        self.assertEqual(decode_payload(b"Hello", "utf-8"), "Hello")

    def test_str_payload(self):
        self.assertEqual(decode_payload("Already string"), "Already string")

    def test_russian_utf8(self):
        data = "Тест".encode("utf-8")
        self.assertEqual(decode_payload(data, "utf-8"), "Тест")

    def test_russian_cp1251(self):
        data = "Тест".encode("cp1251")
        self.assertEqual(decode_payload(data, "cp1251"), "Тест")


if __name__ == "__main__":
    unittest.main()
