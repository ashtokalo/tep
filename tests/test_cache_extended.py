"""Tests for extended cache tables: folder_uids, message_bodies, contacts."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tep.cache import Cache


class CacheTestBase(unittest.TestCase):
    """Base class with temp-directory-backed Cache."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        cache_dir = Path(self._tmpdir.name)
        with patch("tep.cache.get_cache_dir", return_value=cache_dir):
            self.cache = Cache()
            self.cache.open()

    def tearDown(self):
        self.cache.close()
        self._tmpdir.cleanup()


class TestFolderUids(CacheTestBase):
    """Tests for set_folder_uids / get_folder_uids."""

    def test_round_trip(self):
        uids = ["100", "99", "98", "50"]
        self.cache.set_folder_uids(1, "INBOX", uids)
        result = self.cache.get_folder_uids(1, "INBOX")
        self.assertEqual(result, uids)

    def test_not_cached_returns_none(self):
        result = self.cache.get_folder_uids(1, "INBOX")
        self.assertIsNone(result)

    def test_different_folder_returns_none(self):
        self.cache.set_folder_uids(1, "INBOX", ["1", "2"])
        result = self.cache.get_folder_uids(1, "Sent")
        self.assertIsNone(result)

    def test_bytes_uids(self):
        """UIDs as bytes should be stored and retrieved as strings."""
        uids = [b"100", b"99", b"50"]
        self.cache.set_folder_uids(1, "INBOX", uids)
        result = self.cache.get_folder_uids(1, "INBOX")
        self.assertEqual(result, ["100", "99", "50"])

    def test_overwrite(self):
        self.cache.set_folder_uids(1, "INBOX", ["1", "2", "3"])
        self.cache.set_folder_uids(1, "INBOX", ["10", "20"])
        result = self.cache.get_folder_uids(1, "INBOX")
        self.assertEqual(result, ["10", "20"])

    def test_different_accounts(self):
        self.cache.set_folder_uids(1, "INBOX", ["1", "2"])
        self.cache.set_folder_uids(2, "INBOX", ["10", "20"])
        self.assertEqual(self.cache.get_folder_uids(1, "INBOX"), ["1", "2"])
        self.assertEqual(self.cache.get_folder_uids(2, "INBOX"), ["10", "20"])


class TestMessageBodies(CacheTestBase):
    """Tests for set_message_body / get_message_body."""

    def test_round_trip(self):
        raw = b"From: test@example.com\r\nSubject: Hello\r\n\r\nBody"
        self.cache.set_message_body(1, "INBOX", "123", raw)
        result = self.cache.get_message_body(1, "INBOX", "123")
        self.assertEqual(result, raw)

    def test_not_cached_returns_none(self):
        result = self.cache.get_message_body(1, "INBOX", "999")
        self.assertIsNone(result)

    def test_binary_content(self):
        raw = bytes(range(256))  # all byte values
        self.cache.set_message_body(1, "INBOX", "1", raw)
        result = self.cache.get_message_body(1, "INBOX", "1")
        self.assertEqual(result, raw)

    def test_overwrite(self):
        self.cache.set_message_body(1, "INBOX", "1", b"old")
        self.cache.set_message_body(1, "INBOX", "1", b"new")
        result = self.cache.get_message_body(1, "INBOX", "1")
        self.assertEqual(result, b"new")

    def test_different_folders(self):
        self.cache.set_message_body(1, "INBOX", "1", b"inbox-body")
        self.cache.set_message_body(1, "Sent", "1", b"sent-body")
        self.assertEqual(
            self.cache.get_message_body(1, "INBOX", "1"), b"inbox-body")
        self.assertEqual(
            self.cache.get_message_body(1, "Sent", "1"), b"sent-body")


class TestContacts(CacheTestBase):
    """Tests for contacts: add_contacts, search_contacts, bump_contacts, all_contacts."""

    def test_add_and_retrieve(self):
        self.cache.add_contacts([
            ("user@example.com", "Test User"),
            ("another@example.com", "Another"),
        ])
        all_c = self.cache.all_contacts()
        emails = [e for e, n in all_c]
        self.assertIn("user@example.com", emails)
        self.assertIn("another@example.com", emails)

    def test_noreply_filtering(self):
        """No-reply addresses should be filtered out."""
        self.cache.add_contacts([
            ("no-reply@example.com", "No Reply"),
            ("noreply@example.com", "No Reply"),
            ("no_reply_fns@example.com", "No Reply FNS"),
            ("donotreply@example.com", "Do Not Reply"),
            ("mailer-daemon@example.com", "Daemon"),
            ("real@example.com", "Real User"),
        ])
        all_c = self.cache.all_contacts()
        emails = [e for e, n in all_c]
        self.assertNotIn("no-reply@example.com", emails)
        self.assertNotIn("noreply@example.com", emails)
        self.assertNotIn("donotreply@example.com", emails)
        self.assertNotIn("mailer-daemon@example.com", emails)
        self.assertIn("real@example.com", emails)

    def test_noreply_prefix_variants(self):
        """Noreply with various separators like _, -, . should be filtered."""
        self.cache.add_contacts([
            ("no-reply_test@example.com", ""),
            ("noreply-service@example.com", ""),
            ("noreply.bot@example.com", ""),
        ])
        all_c = self.cache.all_contacts()
        emails = [e for e, n in all_c]
        self.assertEqual(len(emails), 0)

    def test_same_email_different_names(self):
        self.cache.add_contacts([
            ("user@example.com", "Name One"),
            ("user@example.com", "Name Two"),
        ])
        all_c = self.cache.all_contacts()
        # Both name variants should be stored (PK is email+name)
        pairs = [(e, n) for e, n in all_c if e == "user@example.com"]
        self.assertEqual(len(pairs), 2)

    def test_search_case_insensitive(self):
        self.cache.add_contacts([
            ("john@example.com", "John Doe"),
            ("jane@test.org", "Jane Smith"),
        ])
        results = self.cache.search_contacts("JOHN")
        emails = [e for e, n in results]
        self.assertIn("john@example.com", emails)
        self.assertNotIn("jane@test.org", emails)

    def test_search_cyrillic(self):
        self.cache.add_contacts([
            ("ivan@example.com", "Иван Петров"),
            ("anna@example.com", "Анна Сидорова"),
        ])
        results = self.cache.search_contacts("Иван")
        emails = [e for e, n in results]
        self.assertIn("ivan@example.com", emails)
        self.assertNotIn("anna@example.com", emails)

    def test_search_cyrillic_case_insensitive(self):
        self.cache.add_contacts([
            ("ivan@example.com", "Иван Петров"),
        ])
        results = self.cache.search_contacts("иван")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0][0], "ivan@example.com")

    def test_bump_contacts(self):
        self.cache.add_contacts([
            ("user@example.com", "User"),
            ("other@example.com", "Other"),
        ])
        self.cache.bump_contacts(["user@example.com"])
        self.cache.bump_contacts(["user@example.com"])
        all_c = self.cache.all_contacts()
        # user@example.com should be first (higher use_count)
        self.assertEqual(all_c[0][0], "user@example.com")

    def test_bump_with_angle_brackets(self):
        self.cache.add_contacts([("test@example.com", "Test")])
        self.cache.bump_contacts(["Test <test@example.com>"])
        # Verify it still works after bump
        all_c = self.cache.all_contacts()
        self.assertTrue(any(e == "test@example.com" for e, n in all_c))

    def test_all_contacts_sorted_by_use_count(self):
        self.cache.add_contacts([
            ("alpha@example.com", ""),
            ("beta@example.com", ""),
            ("gamma@example.com", ""),
        ])
        self.cache.bump_contacts(["gamma@example.com"])
        self.cache.bump_contacts(["gamma@example.com"])
        self.cache.bump_contacts(["beta@example.com"])
        all_c = self.cache.all_contacts()
        emails = [e for e, n in all_c]
        self.assertEqual(emails[0], "gamma@example.com")
        self.assertEqual(emails[1], "beta@example.com")

    def test_search_returns_by_use_count(self):
        self.cache.add_contacts([
            ("a@example.com", "A User"),
            ("b@example.com", "B User"),
        ])
        self.cache.bump_contacts(["b@example.com"])
        results = self.cache.search_contacts("example.com")
        self.assertEqual(results[0][0], "b@example.com")

    def test_search_empty_query(self):
        self.cache.add_contacts([("user@example.com", "User")])
        results = self.cache.search_contacts("")
        self.assertEqual(results, [])

    def test_add_invalid_email(self):
        """Emails without @ should be skipped."""
        self.cache.add_contacts([("noemail", "Test")])
        all_c = self.cache.all_contacts()
        self.assertEqual(len(all_c), 0)

    def test_add_empty_email(self):
        self.cache.add_contacts([("", "Test")])
        all_c = self.cache.all_contacts()
        self.assertEqual(len(all_c), 0)


if __name__ == "__main__":
    unittest.main()
