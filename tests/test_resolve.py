"""Tests for tep.services.resolve"""

import unittest
from unittest.mock import MagicMock

from tep.imap_client import FolderInfo
from tep.services.resolve import resolve_account, resolve_folder


class TestResolveAccount(unittest.TestCase):
    def _make_config(self, accounts=None):
        config = MagicMock()
        config.accounts = accounts or [
            {"id": 1, "name": "Личный", "login": "user@test.com"},
            {"id": 2, "name": "Рабочий", "login": "work@test.com"},
        ]
        return config

    def test_by_index(self):
        config = self._make_config()
        self.assertEqual(resolve_account(config, "1"), 1)
        self.assertEqual(resolve_account(config, "2"), 2)

    def test_zero_pseudo(self):
        self.assertEqual(resolve_account(self._make_config(), "0"), 0)

    def test_out_of_range(self):
        self.assertIsNone(resolve_account(self._make_config(), "3"))
        self.assertIsNone(resolve_account(self._make_config(), "99"))

    def test_by_name(self):
        config = self._make_config()
        self.assertEqual(resolve_account(config, "Личный"), 1)
        self.assertEqual(resolve_account(config, "Рабочий"), 2)

    def test_by_name_case_insensitive(self):
        config = self._make_config()
        self.assertEqual(resolve_account(config, "личный"), 1)
        self.assertEqual(resolve_account(config, "РАБОЧИЙ"), 2)

    def test_by_name_trimmed(self):
        config = self._make_config()
        self.assertEqual(resolve_account(config, "  Личный  "), 1)

    def test_not_found(self):
        self.assertIsNone(resolve_account(self._make_config(), "Unknown"))

    def test_zero_always_works(self):
        """Pseudo-account 0 works even with empty accounts list."""
        config = self._make_config([])
        self.assertEqual(resolve_account(config, "0"), 0)


class TestResolveFolder(unittest.TestCase):
    def _make_client(self, folders=None):
        client = MagicMock()
        if folders is None:
            folders = [
                FolderInfo("Входящие", "INBOX", 5, 100),
                FolderInfo("Отправленные", "Sent", 0, 50),
                FolderInfo("Архив", "Archive", 0, 200),
            ]
        client.get_folders.return_value = folders
        return client

    def test_by_index(self):
        client = self._make_client()
        self.assertEqual(resolve_folder(client, "0"), "INBOX")
        self.assertEqual(resolve_folder(client, "1"), "Sent")
        self.assertEqual(resolve_folder(client, "2"), "Archive")

    def test_index_out_of_range(self):
        self.assertIsNone(resolve_folder(self._make_client(), "5"))

    def test_by_display_name(self):
        client = self._make_client()
        self.assertEqual(resolve_folder(client, "Входящие"), "INBOX")
        self.assertEqual(resolve_folder(client, "Архив"), "Archive")

    def test_by_raw_name(self):
        client = self._make_client()
        self.assertEqual(resolve_folder(client, "INBOX"), "INBOX")
        self.assertEqual(resolve_folder(client, "Sent"), "Sent")

    def test_case_insensitive(self):
        client = self._make_client()
        self.assertEqual(resolve_folder(client, "входящие"), "INBOX")
        self.assertEqual(resolve_folder(client, "inbox"), "INBOX")

    def test_trimmed(self):
        client = self._make_client()
        self.assertEqual(resolve_folder(client, "  INBOX  "), "INBOX")

    def test_not_found(self):
        self.assertIsNone(resolve_folder(self._make_client(), "Unknown"))

    def test_empty_folders(self):
        client = self._make_client([])
        self.assertIsNone(resolve_folder(client, "0"))


if __name__ == "__main__":
    unittest.main()
