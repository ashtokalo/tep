"""Tests for resolve_indices() in tep.screens.commands.__init__."""

import unittest
from unittest.mock import MagicMock

from tep.screens.commands import resolve_indices


class TestResolveIndices(unittest.TestCase):
    """Tests for resolve_indices()."""

    def _make_screen(self, has_resolve=True, is_single=False):
        """Create a mock screen with resolve_index returning /1/INBOX/#{i+100}."""
        screen = MagicMock()
        if has_resolve:
            screen.resolve_index = MagicMock(
                side_effect=lambda i: f"/1/INBOX/#{i + 100}")
        else:
            # Remove attribute to simulate screen without resolve_index
            del screen.resolve_index
        if is_single:
            screen._is_single_message = True
        else:
            screen._is_single_message = False
        return screen

    def test_resolve_three_indices(self):
        screen = self._make_screen()
        result = resolve_indices(screen, "0 3 5")
        self.assertEqual(result, "/1/INBOX/#100 /1/INBOX/#103 /1/INBOX/#105")

    def test_empty_args_single_message(self):
        """Empty args with _is_single_message → resolve index 0."""
        screen = self._make_screen(is_single=True)
        result = resolve_indices(screen, "")
        self.assertEqual(result, "/1/INBOX/#100")

    def test_empty_args_not_single_message(self):
        """Empty args without _is_single_message → empty string."""
        screen = self._make_screen(is_single=False)
        result = resolve_indices(screen, "")
        self.assertEqual(result, "")

    def test_mixed_indices_and_paths(self):
        """Mix of numeric indices and literal paths."""
        screen = self._make_screen()
        result = resolve_indices(screen, "0 /2/Sent/#999 3")
        self.assertEqual(result, "/1/INBOX/#100 /2/Sent/#999 /1/INBOX/#103")

    def test_path_only(self):
        """Already-resolved paths are passed through unchanged."""
        screen = self._make_screen()
        result = resolve_indices(screen, "/1/INBOX/#123")
        self.assertEqual(result, "/1/INBOX/#123")

    def test_screen_without_resolve_index(self):
        """Screen without resolve_index — args returned as-is."""
        screen = self._make_screen(has_resolve=False)
        result = resolve_indices(screen, "0 3 5")
        self.assertEqual(result, "0 3 5")

    def test_comma_separated(self):
        """Commas are treated as separators."""
        screen = self._make_screen()
        result = resolve_indices(screen, "0,3,5")
        self.assertEqual(result, "/1/INBOX/#100 /1/INBOX/#103 /1/INBOX/#105")

    def test_negative_index(self):
        """Negative indices are treated as numeric and resolved."""
        screen = self._make_screen()
        screen.resolve_index = MagicMock(
            side_effect=lambda i: f"/1/INBOX/#{i}" if i >= 0 else None)
        result = resolve_indices(screen, "-1 0")
        # -1 resolve_index returns None, so -1 token stays
        # Actually: the code checks token.lstrip("-").isdigit() and calls resolve_index
        # resolve_index(-1) returns None, so the token stays as is? No:
        # Looking at source: if path is None from resolve_index, it doesn't append
        # it falls through and appends token. Let me re-check...
        # The code: path = screen.resolve_index(idx); if path: resolved.append(path); continue
        # else: falls through to resolved.append(token)
        # So -1 returns None → appended as "-1"
        self.assertIn("-1", result)
        self.assertIn("/1/INBOX/#0", result)

    def test_multiple_paths_no_indices(self):
        screen = self._make_screen()
        result = resolve_indices(screen, "/1/INBOX/#100 /1/INBOX/#200")
        self.assertEqual(result, "/1/INBOX/#100 /1/INBOX/#200")

    def test_single_index(self):
        screen = self._make_screen()
        result = resolve_indices(screen, "7")
        self.assertEqual(result, "/1/INBOX/#107")

    def test_resolve_index_raises(self):
        """If resolve_index raises, the token is kept as-is."""
        screen = self._make_screen()
        screen.resolve_index = MagicMock(side_effect=IndexError("oops"))
        result = resolve_indices(screen, "0")
        self.assertEqual(result, "0")


if __name__ == "__main__":
    unittest.main()
