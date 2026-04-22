"""Tests for tep.services.discover — email server auto-discovery."""

import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch, MagicMock

from tep.services.discover import (
    discover, _parse_autoconfig_xml, _parse_autodiscover_xml,
    _resolve_srv, _resolve_mx, _empty_result,
)


class TestParseAutoconfigXml(unittest.TestCase):
    """Test _parse_autoconfig_xml with sample Mozilla autoconfig XML."""

    def test_basic_autoconfig(self):
        xml_str = """<?xml version="1.0"?>
        <clientConfig version="1.1">
          <emailProvider id="example.com">
            <domain>example.com</domain>
            <incomingServer type="imap">
              <hostname>imap.example.com</hostname>
              <port>993</port>
              <socketType>SSL</socketType>
            </incomingServer>
            <outgoingServer type="smtp">
              <hostname>smtp.example.com</hostname>
              <port>587</port>
              <socketType>STARTTLS</socketType>
            </outgoingServer>
          </emailProvider>
        </clientConfig>"""
        root = ET.fromstring(xml_str)
        result = _parse_autoconfig_xml(root)
        self.assertEqual(result["imap_server"], "imap.example.com")
        self.assertEqual(result["imap_port"], "993")
        self.assertEqual(result["smtp_server"], "smtp.example.com")
        self.assertEqual(result["smtp_port"], "587")

    def test_multiple_servers_prefer_port(self):
        """When multiple IMAP servers exist, prefer port 993."""
        xml_str = """<?xml version="1.0"?>
        <clientConfig version="1.1">
          <emailProvider id="test.org">
            <incomingServer type="imap">
              <hostname>imap-plain.test.org</hostname>
              <port>143</port>
            </incomingServer>
            <incomingServer type="imap">
              <hostname>imap-ssl.test.org</hostname>
              <port>993</port>
            </incomingServer>
            <outgoingServer type="smtp">
              <hostname>smtp.test.org</hostname>
              <port>587</port>
            </outgoingServer>
          </emailProvider>
        </clientConfig>"""
        root = ET.fromstring(xml_str)
        result = _parse_autoconfig_xml(root)
        self.assertEqual(result["imap_server"], "imap-ssl.test.org")
        self.assertEqual(result["imap_port"], "993")

    def test_namespaced_xml(self):
        xml_str = """<?xml version="1.0"?>
        <clientConfig xmlns="http://client.thunderbird.net/ns/1.0" version="1.1">
          <emailProvider id="ns.com">
            <incomingServer type="imap">
              <hostname>imap.ns.com</hostname>
              <port>993</port>
            </incomingServer>
            <outgoingServer type="smtp">
              <hostname>smtp.ns.com</hostname>
              <port>587</port>
            </outgoingServer>
          </emailProvider>
        </clientConfig>"""
        root = ET.fromstring(xml_str)
        result = _parse_autoconfig_xml(root)
        self.assertEqual(result["imap_server"], "imap.ns.com")
        self.assertEqual(result["smtp_server"], "smtp.ns.com")

    def test_empty_xml(self):
        root = ET.fromstring("<clientConfig/>")
        result = _parse_autoconfig_xml(root)
        self.assertEqual(result, {})


class TestParseAutodiscoverXml(unittest.TestCase):
    """Test _parse_autodiscover_xml with sample Microsoft XML."""

    def test_basic_autodiscover(self):
        xml_str = """<?xml version="1.0"?>
        <Autodiscover>
          <Response>
            <Account>
              <Protocol>
                <Type>IMAP</Type>
                <Server>imap.outlook.com</Server>
                <Port>993</Port>
              </Protocol>
              <Protocol>
                <Type>SMTP</Type>
                <Server>smtp.outlook.com</Server>
                <Port>587</Port>
              </Protocol>
            </Account>
          </Response>
        </Autodiscover>"""
        root = ET.fromstring(xml_str)
        result = _parse_autodiscover_xml(root)
        self.assertEqual(result["imap_server"], "imap.outlook.com")
        self.assertEqual(result["imap_port"], "993")
        self.assertEqual(result["smtp_server"], "smtp.outlook.com")
        self.assertEqual(result["smtp_port"], "587")

    def test_namespaced_autodiscover(self):
        xml_str = """<?xml version="1.0"?>
        <Autodiscover xmlns="http://schemas.microsoft.com/exchange/autodiscover/outlook/responseschema/2006a">
          <Response>
            <Account>
              <Protocol>
                <Type>IMAP</Type>
                <Server>imap.ms.com</Server>
                <Port>993</Port>
              </Protocol>
            </Account>
          </Response>
        </Autodiscover>"""
        root = ET.fromstring(xml_str)
        result = _parse_autodiscover_xml(root)
        self.assertEqual(result["imap_server"], "imap.ms.com")

    def test_no_port(self):
        xml_str = """<?xml version="1.0"?>
        <Autodiscover>
          <Response>
            <Account>
              <Protocol>
                <Type>SMTP</Type>
                <Server>smtp.noport.com</Server>
              </Protocol>
            </Account>
          </Response>
        </Autodiscover>"""
        root = ET.fromstring(xml_str)
        result = _parse_autodiscover_xml(root)
        self.assertEqual(result["smtp_server"], "smtp.noport.com")
        self.assertNotIn("smtp_port", result)

    def test_empty_autodiscover(self):
        root = ET.fromstring("<Autodiscover/>")
        result = _parse_autodiscover_xml(root)
        self.assertEqual(result, {})


class TestResolveSrv(unittest.TestCase):

    @patch("subprocess.run")
    def test_parse_srv_record(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="10 1 993 imap.example.com.\n",
        )
        result = _resolve_srv("_imaps._tcp.example.com")
        self.assertEqual(result, ("imap.example.com", 993))

    @patch("subprocess.run")
    def test_multiple_srv_pick_lowest_priority(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="20 1 993 backup.example.com.\n10 1 993 primary.example.com.\n",
        )
        result = _resolve_srv("_imaps._tcp.example.com")
        self.assertEqual(result, ("primary.example.com", 993))

    @patch("subprocess.run")
    def test_no_srv_record(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="")
        result = _resolve_srv("_imaps._tcp.noexist.com")
        self.assertIsNone(result)

    @patch("subprocess.run")
    def test_dig_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="")
        result = _resolve_srv("_imaps._tcp.fail.com")
        self.assertIsNone(result)

    @patch("subprocess.run", side_effect=FileNotFoundError("no dig"))
    def test_dig_not_installed(self, mock_run):
        result = _resolve_srv("_imaps._tcp.nodig.com")
        self.assertIsNone(result)

    @patch("subprocess.run")
    def test_dot_target_skipped(self, mock_run):
        """Target '.' means explicitly no service."""
        mock_run.return_value = MagicMock(
            returncode=0, stdout="0 0 0 .\n")
        result = _resolve_srv("_imaps._tcp.example.com")
        self.assertIsNone(result)


class TestResolveMx(unittest.TestCase):

    @patch("subprocess.run")
    def test_parse_mx_record(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="10 mail.example.com.\n",
        )
        result = _resolve_mx("example.com")
        self.assertEqual(result, "mail.example.com")

    @patch("subprocess.run")
    def test_multiple_mx_pick_lowest(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="20 backup.example.com.\n5 primary.example.com.\n",
        )
        result = _resolve_mx("example.com")
        self.assertEqual(result, "primary.example.com")

    @patch("subprocess.run")
    def test_no_mx(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="")
        result = _resolve_mx("noexist.com")
        self.assertIsNone(result)


class TestDiscover(unittest.TestCase):

    @patch("tep.services.discover._discover_mx")
    @patch("tep.services.discover._discover_microsoft_autodiscover")
    @patch("tep.services.discover._discover_thunderbird_ispdb")
    @patch("tep.services.discover._discover_mozilla_autoconfig")
    @patch("tep.services.discover._discover_dns_srv")
    def test_srv_fills_result(self, m_srv, m_moz, m_tb, m_ms, m_mx):
        m_srv.return_value = {
            "imap_server": "imap.example.com",
            "imap_port": "993",
            "smtp_server": "smtp.example.com",
            "smtp_port": "587",
        }
        m_moz.return_value = {}
        m_tb.return_value = {}
        m_ms.return_value = {}
        m_mx.return_value = {"mx_server": "mx.example.com"}

        result = discover("user@example.com")
        self.assertEqual(result["imap_server"], "imap.example.com")
        self.assertEqual(result["smtp_server"], "smtp.example.com")
        self.assertEqual(result["mx_server"], "mx.example.com")

    @patch("tep.services.discover._discover_mx")
    @patch("tep.services.discover._discover_microsoft_autodiscover")
    @patch("tep.services.discover._discover_thunderbird_ispdb")
    @patch("tep.services.discover._discover_mozilla_autoconfig")
    @patch("tep.services.discover._discover_dns_srv")
    def test_merge_logic(self, m_srv, m_moz, m_tb, m_ms, m_mx):
        """SRV provides IMAP only, mozilla provides SMTP — both merge."""
        m_srv.return_value = {
            "imap_server": "imap.srv.com",
            "imap_port": "993",
        }
        m_moz.return_value = {
            "smtp_server": "smtp.moz.com",
            "smtp_port": "587",
        }
        m_tb.return_value = {}
        m_ms.return_value = {}
        m_mx.return_value = {"mx_server": "mx.merge.com"}

        result = discover("user@merge.com")
        self.assertEqual(result["imap_server"], "imap.srv.com")
        self.assertEqual(result["smtp_server"], "smtp.moz.com")
        self.assertEqual(result["mx_server"], "mx.merge.com")

    def test_empty_domain(self):
        result = discover("")
        self.assertEqual(result, _empty_result())

    def test_no_at_sign(self):
        result = discover("nodomain")
        self.assertEqual(result, _empty_result())

    @patch("tep.services.discover._discover_mx")
    @patch("tep.services.discover._discover_microsoft_autodiscover")
    @patch("tep.services.discover._discover_thunderbird_ispdb")
    @patch("tep.services.discover._discover_mozilla_autoconfig")
    @patch("tep.services.discover._discover_dns_srv")
    def test_all_methods_fail(self, m_srv, m_moz, m_tb, m_ms, m_mx):
        # Set __name__ on mocks so logger.debug("%s", method.__name__) works
        m_srv.__name__ = "_discover_dns_srv"
        m_moz.__name__ = "_discover_mozilla_autoconfig"
        m_tb.__name__ = "_discover_thunderbird_ispdb"
        m_ms.__name__ = "_discover_microsoft_autodiscover"
        m_mx.__name__ = "_discover_mx"
        m_srv.side_effect = Exception("fail")
        m_moz.side_effect = Exception("fail")
        m_tb.side_effect = Exception("fail")
        m_ms.side_effect = Exception("fail")
        m_mx.side_effect = Exception("fail")
        result = discover("user@fail.com")
        self.assertEqual(result, _empty_result())

    @patch("tep.services.discover._discover_mx")
    @patch("tep.services.discover._discover_microsoft_autodiscover")
    @patch("tep.services.discover._discover_thunderbird_ispdb")
    @patch("tep.services.discover._discover_mozilla_autoconfig")
    @patch("tep.services.discover._discover_dns_srv")
    def test_early_exit_when_complete(self, m_srv, m_moz, m_tb, m_ms, m_mx):
        """Once all fields are filled, remaining methods are not called."""
        m_srv.return_value = {
            "imap_server": "imap.x.com", "imap_port": "993",
            "smtp_server": "smtp.x.com", "smtp_port": "587",
            "mx_server": "mx.x.com",
        }
        result = discover("user@x.com")
        self.assertEqual(result["imap_server"], "imap.x.com")
        # Mozilla should not have been called since SRV filled everything
        m_moz.assert_not_called()


if __name__ == "__main__":
    unittest.main()
