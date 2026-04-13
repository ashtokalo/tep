"""Tests for tep.services.folders"""

import unittest
from unittest.mock import MagicMock

from tep.imap_client import FolderInfo
from tep.services.folders import dicts_to_folders, folders_to_dicts, get_folders_cached


class TestDictsToFolders(unittest.TestCase):
    def test_basic(self):
        dicts = [
            {"name": "Входящие", "raw_name": "INBOX", "unseen": 5, "total": 100},
            {"name": "Архив", "raw_name": "Archive", "unseen": 0, "total": 50},
        ]
        folders = dicts_to_folders(dicts)
        self.assertEqual(len(folders), 2)
        self.assertEqual(folders[0].name, "Входящие")
        self.assertEqual(folders[0].raw_name, "INBOX")
        self.assertEqual(folders[0].unseen, 5)
        self.assertEqual(folders[1].total, 50)

    def test_missing_optional(self):
        dicts = [{"name": "Test", "raw_name": "test"}]
        folders = dicts_to_folders(dicts)
        self.assertEqual(folders[0].unseen, 0)
        self.assertEqual(folders[0].total, 0)

    def test_empty(self):
        self.assertEqual(dicts_to_folders([]), [])


class TestFoldersToDicts(unittest.TestCase):
    def test_basic(self):
        folders = [
            FolderInfo("Входящие", "INBOX", 5, 100),
            FolderInfo("Архив", "Archive", 0, 50),
        ]
        dicts = folders_to_dicts(folders)
        self.assertEqual(len(dicts), 2)
        self.assertEqual(dicts[0]["name"], "Входящие")
        self.assertEqual(dicts[0]["raw_name"], "INBOX")
        self.assertEqual(dicts[0]["unseen"], 5)
        self.assertEqual(dicts[1]["total"], 50)

    def test_roundtrip(self):
        original = [
            FolderInfo("Входящие", "INBOX", 3, 200),
            FolderInfo("Спам", "Junk", 10, 50),
        ]
        roundtripped = dicts_to_folders(folders_to_dicts(original))
        self.assertEqual(len(roundtripped), 2)
        self.assertEqual(roundtripped[0].name, original[0].name)
        self.assertEqual(roundtripped[0].unseen, original[0].unseen)
        self.assertEqual(roundtripped[1].raw_name, original[1].raw_name)


class TestGetFoldersCached(unittest.TestCase):
    def test_from_cache(self):
        cache = MagicMock()
        cache.get_folders.return_value = [
            {"name": "Входящие", "raw_name": "INBOX", "unseen": 1, "total": 10},
        ]
        client = MagicMock()
        folders = get_folders_cached(client, cache, 1)
        self.assertEqual(len(folders), 1)
        self.assertEqual(folders[0].name, "Входящие")
        client.get_folders.assert_not_called()

    def test_from_imap(self):
        cache = MagicMock()
        cache.get_folders.return_value = []
        client = MagicMock()
        client.get_folders.return_value = [
            FolderInfo("Входящие", "INBOX", 2, 20),
        ]
        folders = get_folders_cached(client, cache, 1)
        self.assertEqual(len(folders), 1)
        client.get_folders.assert_called_once()
        cache.set_folders.assert_called_once()

    def test_no_client_no_cache(self):
        cache = MagicMock()
        cache.get_folders.return_value = []
        folders = get_folders_cached(None, cache, 1)
        self.assertEqual(folders, [])

    def test_no_client_with_cache(self):
        cache = MagicMock()
        cache.get_folders.return_value = [
            {"name": "Входящие", "raw_name": "INBOX", "unseen": 0, "total": 5},
        ]
        folders = get_folders_cached(None, cache, 1)
        self.assertEqual(len(folders), 1)


if __name__ == "__main__":
    unittest.main()
