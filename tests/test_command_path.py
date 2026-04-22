"""Tests for tep.screens.commands._path — message path parsing."""

import unittest
from unittest.mock import MagicMock, patch

from tep.screens.commands._path import (
    MessageRef, parse_message_paths, _parse_one,
)


class TestParseMessagePaths(unittest.TestCase):
    """Tests for parse_message_paths()."""

    def _make_config(self, accounts=None):
        config = MagicMock()
        config.accounts = accounts or [
            {"id": 1, "name": "Test"},
            {"id": 2, "name": "Work"},
        ]
        return config

    def _make_connections(self, folders=None):
        """Create mock connections dict with a mock client per account."""
        connections = {}
        client = MagicMock()
        connections[1] = client
        connections[2] = client
        return connections

    @patch("tep.screens.commands._path._resolve_folder")
    def test_single_valid_path(self, mock_resolve):
        mock_resolve.return_value = "INBOX"
        config = self._make_config()
        conns = self._make_connections()
        refs, remaining = parse_message_paths(config, conns, "/1/INBOX/#123")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].account_id, 1)
        self.assertEqual(refs[0].folder_raw, "INBOX")
        self.assertEqual(refs[0].uid, "123")
        self.assertEqual(refs[0].path, "/1/INBOX/#123")
        self.assertEqual(remaining, "")

    @patch("tep.screens.commands._path._resolve_folder")
    def test_multiple_paths(self, mock_resolve):
        mock_resolve.return_value = "INBOX"
        config = self._make_config()
        conns = self._make_connections()
        refs, remaining = parse_message_paths(
            config, conns, "/1/INBOX/#100 /1/INBOX/#200 /2/INBOX/#300")
        self.assertEqual(len(refs), 3)
        self.assertEqual(refs[0].uid, "100")
        self.assertEqual(refs[1].uid, "200")
        self.assertEqual(refs[2].uid, "300")
        self.assertEqual(remaining, "")

    @patch("tep.screens.commands._path._resolve_folder")
    def test_path_with_remaining_text(self, mock_resolve):
        mock_resolve.return_value = "INBOX"
        config = self._make_config()
        conns = self._make_connections()
        refs, remaining = parse_message_paths(
            config, conns, "/1/INBOX/#123 someflag extra")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].uid, "123")
        self.assertEqual(remaining, "someflag extra")

    def test_empty_string(self):
        config = self._make_config()
        refs, remaining = parse_message_paths(config, {}, "")
        self.assertEqual(refs, [])
        self.assertEqual(remaining, "")

    def test_no_hash_in_path(self):
        """Paths without # are not message paths."""
        config = self._make_config()
        refs, remaining = parse_message_paths(config, {}, "/1/INBOX/123")
        self.assertEqual(refs, [])
        self.assertEqual(remaining, "/1/INBOX/123")

    def test_non_path_tokens_pass_through(self):
        config = self._make_config()
        refs, remaining = parse_message_paths(config, {}, "hello world")
        self.assertEqual(refs, [])
        self.assertEqual(remaining, "hello world")

    @patch("tep.screens.commands._path._resolve_folder")
    def test_bad_account_index(self, mock_resolve):
        """Account index out of range should not produce a ref,
        and the failed token should appear in remaining."""
        mock_resolve.return_value = "INBOX"
        config = self._make_config()
        conns = self._make_connections()
        refs, remaining = parse_message_paths(
            config, conns, "/99/INBOX/#123")
        self.assertEqual(refs, [])
        self.assertEqual(remaining, "/99/INBOX/#123")

    @patch("tep.screens.commands._path._resolve_folder")
    def test_mixed_paths_and_text(self, mock_resolve):
        mock_resolve.return_value = "Sent"
        config = self._make_config()
        conns = self._make_connections()
        refs, remaining = parse_message_paths(
            config, conns, "prefix /2/Sent/#456 suffix")
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].account_id, 2)
        self.assertEqual(refs[0].uid, "456")
        self.assertEqual(remaining, "prefix suffix")


class TestParseOne(unittest.TestCase):
    """Tests for _parse_one()."""

    def _make_config(self, accounts=None):
        config = MagicMock()
        config.accounts = accounts or [
            {"id": 1, "name": "Test"},
        ]
        return config

    @patch("tep.screens.commands._path._resolve_folder")
    def test_three_segments(self, mock_resolve):
        """Standard /1/INBOX/#123 path."""
        mock_resolve.return_value = "INBOX"
        config = self._make_config()
        ref = _parse_one(config, {1: MagicMock()}, "/1/INBOX/#123")
        self.assertIsNotNone(ref)
        self.assertEqual(ref.account_id, 1)
        self.assertEqual(ref.folder_raw, "INBOX")
        self.assertEqual(ref.uid, "123")

    @patch("tep.screens.commands._path._find_folder")
    def test_two_segments_folder_lookup(self, mock_find):
        """/1/#123 — folder auto-detected via _find_folder."""
        mock_find.return_value = "INBOX"
        config = self._make_config()
        ref = _parse_one(config, {1: MagicMock()}, "/1/#123")
        self.assertIsNotNone(ref)
        self.assertEqual(ref.account_id, 1)
        self.assertEqual(ref.folder_raw, "INBOX")
        self.assertEqual(ref.uid, "123")

    @patch("tep.screens.commands._path._find_folder")
    def test_two_segments_folder_not_found(self, mock_find):
        """If folder can't be found, return None."""
        mock_find.return_value = None
        config = self._make_config()
        ref = _parse_one(config, {1: MagicMock()}, "/1/#999")
        self.assertIsNone(ref)

    def test_non_numeric_account(self):
        config = self._make_config()
        ref = _parse_one(config, {}, "/abc/INBOX/#123")
        self.assertIsNone(ref)

    def test_account_zero(self):
        config = self._make_config()
        ref = _parse_one(config, {}, "/0/INBOX/#123")
        self.assertIsNone(ref)

    def test_account_out_of_range(self):
        config = self._make_config()
        ref = _parse_one(config, {}, "/5/INBOX/#123")
        self.assertIsNone(ref)

    def test_empty_path(self):
        config = self._make_config()
        ref = _parse_one(config, {}, "/")
        self.assertIsNone(ref)

    @patch("tep.screens.commands._path._resolve_folder")
    def test_resolve_folder_returns_none(self, mock_resolve):
        """If folder resolution fails, return None."""
        mock_resolve.return_value = None
        config = self._make_config()
        ref = _parse_one(config, {1: MagicMock()}, "/1/BadFolder/#123")
        self.assertIsNone(ref)

    @patch("tep.screens.commands._path._resolve_folder")
    def test_cyrillic_folder(self, mock_resolve):
        mock_resolve.return_value = "&BBIEEMAQ0BDQFg-"
        config = self._make_config()
        ref = _parse_one(config, {1: MagicMock()}, "/1/Входящие/#42")
        self.assertIsNotNone(ref)
        self.assertEqual(ref.folder_raw, "&BBIEEMAQ0BDQFg-")
        self.assertEqual(ref.uid, "42")


if __name__ == "__main__":
    unittest.main()
