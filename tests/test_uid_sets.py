"""Check the UID sets sent to the IMAP server."""

import unittest
from unittest.mock import Mock

from tep.imap_client import ImapClient


class TestUidSets(unittest.TestCase):
    def setUp(self):
        self.client = ImapClient()
        self.client.select_folder = Mock()
        self.client._conn = Mock()
        self.client._conn.uid.return_value = ("OK", [None])

    def test_large_header_fetch_fits_command_limit(self):
        uids = [str(n).encode() for n in range(1010000, 1000000, -1)]
        self.client.fetch_headers("INBOX", uids)
        sent = self.client._conn.uid.call_args.args[1]
        self.assertLess(len(sent), 65536)
        self.assertEqual(sent, b"1000001:1010000")
        self.assertEqual(uids[0], b"1010000")

    def test_search_preserves_gaps_and_ignores_duplicates(self):
        self.client.search_text("INBOX", "hello", [b"9", b"2", b"1", b"9", b"3"])
        args = self.client._conn.uid.call_args.args
        self.assertEqual(args[args.index("UID") + 1], "1:3,9")

    def test_extra_info_accepts_text_uids(self):
        self.client._conn.uid.return_value = ("OK", [])
        self.client.fetch_extra_info("INBOX", ["10", "11", "14"])
        self.assertEqual(self.client._conn.uid.call_args.args[1], b"10:11,14")
