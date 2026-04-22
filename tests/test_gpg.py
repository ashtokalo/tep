"""Tests for tep.services.gpg — GPG operations with subprocess mocked."""

import unittest
from unittest.mock import patch, MagicMock

from tep.services import gpg


def _mock_run(returncode=0, stdout="", stderr="", stdout_bytes=None):
    """Create a mock subprocess.CompletedProcess."""
    result = MagicMock()
    result.returncode = returncode
    if stdout_bytes is not None:
        result.stdout = stdout_bytes
    else:
        result.stdout = stdout
    result.stderr = stderr
    return result


class TestListSecretKeys(unittest.TestCase):

    @patch("subprocess.run")
    def test_parse_with_colons(self, mock_run):
        # gpg --with-colons format: field[0]=type, field[4]=keyid, field[9]=uid
        mock_run.return_value = _mock_run(stdout=(
            "sec:u:4096:1:AABBCCDD11223344:1600000000:::::::::\n"
            "fpr:::::::::AABBCCDD11223344AABBCCDD11223344AABBCCDD:\n"
            "uid:u::::::::John Doe <john@example.com>:::::::::\n"
            "ssb:u:4096:1:5566778899AABB:1600000001:::::::::\n"
        ))
        keys = gpg.list_secret_keys()
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0]["keyid"], "AABBCCDD11223344")
        self.assertEqual(keys[0]["uid"], "John Doe <john@example.com>")

    @patch("subprocess.run")
    def test_multiple_keys(self, mock_run):
        mock_run.return_value = _mock_run(stdout=(
            "sec:u:4096:1:KEY1111111111111:1600000000:::::::::\n"
            "uid:u::::::::User One <one@example.com>:::::::::\n"
            "sec:u:2048:1:KEY2222222222222:1600000000:::::::::\n"
            "uid:u::::::::User Two <two@example.com>:::::::::\n"
        ))
        keys = gpg.list_secret_keys()
        self.assertEqual(len(keys), 2)
        self.assertEqual(keys[0]["keyid"], "KEY1111111111111")
        self.assertEqual(keys[1]["keyid"], "KEY2222222222222")

    @patch("subprocess.run")
    def test_empty_output(self, mock_run):
        mock_run.return_value = _mock_run(returncode=0, stdout="")
        keys = gpg.list_secret_keys()
        self.assertEqual(keys, [])

    @patch("subprocess.run")
    def test_error_returncode(self, mock_run):
        mock_run.return_value = _mock_run(returncode=2, stdout="")
        keys = gpg.list_secret_keys()
        self.assertEqual(keys, [])

    @patch("subprocess.run", side_effect=Exception("gpg not found"))
    def test_exception(self, mock_run):
        keys = gpg.list_secret_keys()
        self.assertEqual(keys, [])


class TestGetFingerprint(unittest.TestCase):

    @patch("subprocess.run")
    def test_parse_fpr(self, mock_run):
        mock_run.return_value = _mock_run(stdout=(
            "pub:u:4096:1:AABBCCDD11223344:1600000000:::::::::\n"
            "fpr:::::::::DEADBEEF1234567890ABCDEF1234567890ABCDEF:\n"
            "uid:u::::::::Test User <test@example.com>:::::::::\n"
        ))
        fpr = gpg.get_fingerprint("AABBCCDD11223344")
        self.assertEqual(fpr, "DEADBEEF1234567890ABCDEF1234567890ABCDEF")

    @patch("subprocess.run")
    def test_no_fpr_line(self, mock_run):
        mock_run.return_value = _mock_run(stdout="pub::4096:1:KEY::::::\n")
        fpr = gpg.get_fingerprint("KEY")
        self.assertEqual(fpr, "")

    @patch("subprocess.run")
    def test_error(self, mock_run):
        mock_run.return_value = _mock_run(returncode=2)
        fpr = gpg.get_fingerprint("BADKEY")
        self.assertEqual(fpr, "")


class TestInspectKeyFile(unittest.TestCase):

    @patch("subprocess.run")
    def test_parse_show_only(self, mock_run):
        mock_run.return_value = _mock_run(
            stdout_bytes=(
                b"pub:u:4096:1:AABBCCDDEE112233:1600000000:::::::::\n"
                b"uid:u::::::::Imported User <import@example.com>:::::::::\n"
            ))
        keys = gpg.inspect_key_file(b"-----BEGIN PGP PUBLIC KEY BLOCK-----\n...")
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0]["keyid"], "AABBCCDDEE112233")
        self.assertEqual(keys[0]["uid"], "Imported User <import@example.com>")

    @patch("subprocess.run")
    def test_error_returns_empty(self, mock_run):
        mock_run.return_value = _mock_run(returncode=2, stdout_bytes=b"")
        keys = gpg.inspect_key_file(b"bad data")
        self.assertEqual(keys, [])


class TestVerifyMime(unittest.TestCase):

    @patch("subprocess.run")
    def test_goodsig(self, mock_run):
        mock_run.return_value = _mock_run(
            stderr=(
                "[GNUPG:] GOODSIG AABBCCDD11223344 Test User <test@example.com>\n"
            ))
        result = gpg.verify_mime(b"content", b"signature")
        self.assertTrue(result["valid"])
        self.assertEqual(result["key_id"], "AABBCCDD11223344")
        self.assertEqual(result["uid"], "Test User <test@example.com>")
        self.assertEqual(result["error"], "")

    @patch("subprocess.run")
    def test_badsig(self, mock_run):
        mock_run.return_value = _mock_run(
            stderr="[GNUPG:] BADSIG AABBCCDD11223344 Test User\n")
        result = gpg.verify_mime(b"content", b"signature")
        self.assertFalse(result["valid"])
        self.assertEqual(result["error"], "bad_signature")

    @patch("subprocess.run")
    def test_no_pubkey(self, mock_run):
        mock_run.return_value = _mock_run(
            stderr=(
                "[GNUPG:] ERRSIG AABBCCDD11223344 1 10 00 1600000000 9\n"
                "[GNUPG:] NO_PUBKEY AABBCCDD11223344\n"
            ))
        result = gpg.verify_mime(b"content", b"signature")
        self.assertFalse(result["valid"])
        self.assertEqual(result["error"], "no_key")
        self.assertEqual(result["key_id"], "AABBCCDD11223344")

    @patch("subprocess.run", side_effect=Exception("boom"))
    def test_exception(self, mock_run):
        result = gpg.verify_mime(b"content", b"signature")
        self.assertFalse(result["valid"])
        self.assertIn("boom", result["error"])


class TestSignMime(unittest.TestCase):

    @patch("subprocess.run")
    def test_success(self, mock_run):
        sig_data = b"-----BEGIN PGP SIGNATURE-----\ndata\n-----END PGP SIGNATURE-----"
        mock_run.return_value = _mock_run(
            returncode=0, stdout_bytes=sig_data)
        # sign_mime checks out.stdout which is bytes
        mock_run.return_value.stdout = sig_data
        result = gpg.sign_mime(b"content", "KEYID")
        self.assertEqual(result, sig_data)

    @patch("subprocess.run")
    def test_failure(self, mock_run):
        mock_run.return_value = MagicMock()
        mock_run.return_value.returncode = 2
        mock_run.return_value.stdout = b""
        mock_run.return_value.stderr = b"error"
        result = gpg.sign_mime(b"content", "BADKEY")
        self.assertIsNone(result)


class TestHasPublicKey(unittest.TestCase):

    @patch("subprocess.run")
    def test_has_key(self, mock_run):
        mock_run.return_value = _mock_run(
            stdout="pub:u:4096:1:AABB:1600000000:::::::::\nuid:u::::::::Test:::::::::\n")
        self.assertTrue(gpg.has_public_key("test@example.com"))

    @patch("subprocess.run")
    def test_no_key(self, mock_run):
        mock_run.return_value = _mock_run(returncode=2, stdout="")
        self.assertFalse(gpg.has_public_key("nobody@example.com"))

    @patch("subprocess.run")
    def test_returncode_ok_but_no_pub(self, mock_run):
        mock_run.return_value = _mock_run(returncode=0, stdout="uid::::::::")
        self.assertFalse(gpg.has_public_key("test@example.com"))


class TestKeysForEmail(unittest.TestCase):

    @patch("subprocess.run")
    def test_parse_filtered(self, mock_run):
        mock_run.return_value = _mock_run(stdout=(
            "sec:u:4096:1:EMAILKEY111111:1600000000:::::::::\n"
            "uid:u::::::::Work <work@example.com>:::::::::\n"
        ))
        keys = gpg.keys_for_email("work@example.com")
        self.assertEqual(len(keys), 1)
        self.assertEqual(keys[0]["keyid"], "EMAILKEY111111")

    @patch("subprocess.run")
    def test_no_match(self, mock_run):
        mock_run.return_value = _mock_run(returncode=2)
        keys = gpg.keys_for_email("unknown@example.com")
        self.assertEqual(keys, [])


if __name__ == "__main__":
    unittest.main()
