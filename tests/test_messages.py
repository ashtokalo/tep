"""Tests for tep.services.messages"""

import unittest
from unittest.mock import MagicMock

from tep.imap_client import MessageInfo
from tep.services.messages import fetch_page


class TestFetchPage(unittest.TestCase):
    def _make_client(self, messages=None):
        client = MagicMock()
        if messages is None:
            messages = [
                MessageInfo("100", "sender@t.com", "Subj 1", "date1", True, False),
                MessageInfo("101", "other@t.com", "Subj 2", "date2", False, False),
                MessageInfo("102", "third@t.com", "Subj 3", "date3", False, True),
            ]
        client.fetch_headers.return_value = messages
        client.fetch_extra_info.return_value = {
            "100": {"preview": "Hello", "has_attachments": True},
            "101": {"preview": "World", "has_attachments": False},
            "102": {"preview": "", "has_attachments": True},
        }
        return client

    def test_basic(self):
        uids = [b"100", b"101", b"102"]
        client = self._make_client()
        msgs, extra = fetch_page(client, "INBOX", uids, 1, 10, with_preview=True)
        self.assertEqual(len(msgs), 3)
        client.fetch_headers.assert_called_once()
        client.fetch_extra_info.assert_called_once()

    def test_populates_has_attachments(self):
        uids = [b"100", b"101", b"102"]
        client = self._make_client()
        msgs, _ = fetch_page(client, "INBOX", uids, 1, 10, with_preview=True)
        self.assertTrue(msgs[0].has_attachments)
        self.assertFalse(msgs[1].has_attachments)
        self.assertTrue(msgs[2].has_attachments)

    def test_populates_preview(self):
        uids = [b"100", b"101"]
        client = self._make_client([
            MessageInfo("100", "s@t.com", "S1", "d1"),
            MessageInfo("101", "s@t.com", "S2", "d2"),
        ])
        msgs, _ = fetch_page(client, "INBOX", uids, 1, 10, with_preview=True)
        self.assertEqual(msgs[0].preview, "Hello")

    def test_pagination(self):
        uids = [b"1", b"2", b"3", b"4", b"5"]
        client = self._make_client([
            MessageInfo("4", "s@t.com", "S4", "d4"),
            MessageInfo("5", "s@t.com", "S5", "d5"),
        ])
        client.fetch_extra_info.return_value = {}
        msgs, _ = fetch_page(client, "INBOX", uids, 2, 3)
        # Page 2 with page_size 3: uids[3:6] = [b"4", b"5"]
        client.fetch_headers.assert_called_once_with("INBOX", [b"4", b"5"])

    def test_empty_page(self):
        msgs, extra = fetch_page(MagicMock(), "INBOX", [], 1, 10)
        self.assertEqual(msgs, [])
        self.assertEqual(extra, {})

    def test_page_beyond_range(self):
        uids = [b"1", b"2"]
        client = MagicMock()
        client.fetch_headers.return_value = []
        client.fetch_extra_info.return_value = {}
        msgs, _ = fetch_page(client, "INBOX", uids, 5, 10)
        self.assertEqual(msgs, [])

    def test_without_preview(self):
        uids = [b"100"]
        client = self._make_client([MessageInfo("100", "s@t.com", "S", "d")])
        msgs, extra = fetch_page(client, "INBOX", uids, 1, 10, with_preview=False)
        client.fetch_extra_info.assert_called_once_with("INBOX", [b"100"], with_preview=False)


if __name__ == "__main__":
    unittest.main()
