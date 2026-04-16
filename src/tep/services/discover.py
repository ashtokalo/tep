"""Email server auto-discovery via DNS SRV, Mozilla Autoconfig,
Microsoft Autodiscover, Thunderbird ISPDB, and MX records."""

import logging
import subprocess
import ssl
import urllib.request
import xml.etree.ElementTree as ET

logger = logging.getLogger(__name__)

_TIMEOUT = 5


def discover(email: str) -> dict:
    """Discover mail server settings for an email address.

    Returns dict with keys:
        imap_server, imap_port, smtp_server, smtp_port, mx_server
    Values are strings. Unknown values are empty strings.
    """
    domain = email.rsplit("@", 1)[-1].lower() if "@" in email else ""
    if not domain:
        return _empty_result()

    result = _empty_result()

    methods = [
        _discover_dns_srv,
        _discover_mozilla_autoconfig,
        _discover_thunderbird_ispdb,
        _discover_microsoft_autodiscover,
        _discover_mx,
    ]
    for method in methods:
        try:
            partial = method(domain)
        except Exception:
            logger.debug("discover: %s failed for %s", method.__name__, domain,
                         exc_info=True)
            continue
        _merge(result, partial)
        if (result["imap_server"] and result["smtp_server"]
                and result["mx_server"]):
            break

    return result


def _empty_result() -> dict:
    return {
        "imap_server": "",
        "imap_port": "",
        "smtp_server": "",
        "smtp_port": "",
        "mx_server": "",
    }


def _merge(target: dict, source: dict):
    for key in target:
        if not target[key] and source.get(key):
            target[key] = str(source[key])


# --- DNS SRV (RFC 6186) ---

def _discover_dns_srv(domain: str) -> dict:
    result = {}
    # IMAPS (port 993)
    srv = _resolve_srv(f"_imaps._tcp.{domain}")
    if srv:
        result["imap_server"] = srv[0]
        result["imap_port"] = str(srv[1])
    else:
        # Fallback to plain IMAP (port 143)
        srv = _resolve_srv(f"_imap._tcp.{domain}")
        if srv:
            result["imap_server"] = srv[0]
            result["imap_port"] = str(srv[1])
    # Submission (port 587)
    srv = _resolve_srv(f"_submission._tcp.{domain}")
    if srv:
        result["smtp_server"] = srv[0]
        result["smtp_port"] = str(srv[1])
    return result


def _resolve_srv(name: str) -> tuple[str, int] | None:
    try:
        out = subprocess.run(
            ["dig", "+short", "SRV", name],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )
        if out.returncode != 0 or not out.stdout.strip():
            return None
        # Lines: "priority weight port target"
        best = None
        for line in out.stdout.strip().splitlines():
            parts = line.split()
            if len(parts) < 4:
                continue
            # Skip "." target (explicitly no service)
            if parts[3].strip(".") == "":
                continue
            pri = int(parts[0])
            if best is None or pri < best[0]:
                best = (pri, int(parts[2]), parts[3].rstrip("."))
        if best:
            return (best[2], best[1])
    except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
        pass
    return None


# --- MX record ---

def _discover_mx(domain: str) -> dict:
    result = {}
    mx = _resolve_mx(domain)
    if mx:
        result["mx_server"] = mx
        # Heuristic: derive imap/smtp from MX base domain
        base = _mx_base_domain(mx)
        if base:
            result["imap_server"] = f"imap.{base}"
            result["smtp_server"] = f"smtp.{base}"
            result["imap_port"] = "993"
            result["smtp_port"] = "587"
    return result


def _resolve_mx(domain: str) -> str | None:
    try:
        out = subprocess.run(
            ["dig", "+short", "MX", domain],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )
        if out.returncode != 0 or not out.stdout.strip():
            return None
        # Lines: "priority exchange"
        best = None
        for line in out.stdout.strip().splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            pri = int(parts[0])
            if best is None or pri < best[0]:
                best = (pri, parts[1].rstrip("."))
        if best:
            return best[1]
    except (FileNotFoundError, subprocess.TimeoutExpired, Exception):
        pass
    return None


def _mx_base_domain(mx_host: str) -> str | None:
    """Extract base domain from MX hostname for imap/smtp guessing."""
    parts = mx_host.lower().split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return None


# --- Mozilla Autoconfig ---

def _discover_mozilla_autoconfig(domain: str) -> dict:
    urls = [
        f"https://autoconfig.{domain}/mail/config-v1.1.xml",
        f"https://{domain}/.well-known/autoconfig/mail/config-v1.1.xml",
    ]
    for url in urls:
        root = _fetch_xml(url)
        if root is not None:
            result = _parse_autoconfig_xml(root)
            if result:
                return result
    return {}


# --- Thunderbird ISPDB ---

def _discover_thunderbird_ispdb(domain: str) -> dict:
    url = f"https://autoconfig.thunderbird.net/v1.1/{domain}"
    root = _fetch_xml(url)
    if root is not None:
        return _parse_autoconfig_xml(root)
    return {}


def _parse_autoconfig_xml(root: ET.Element) -> dict:
    """Parse Mozilla/Thunderbird autoconfig XML."""
    result = {}
    ns = ""
    # Handle namespaced XML
    tag = root.tag
    if tag.startswith("{"):
        ns = tag[:tag.index("}") + 1]

    provider = root.find(f".//{ns}emailProvider")
    if provider is None:
        provider = root

    # IMAP — prefer SSL/993
    imap_entries = provider.findall(f".//{ns}incomingServer[@type='imap']")
    imap = _pick_server(imap_entries, ns, prefer_port=993)
    if imap:
        result["imap_server"] = imap[0]
        result["imap_port"] = str(imap[1])

    # SMTP — prefer STARTTLS/587
    smtp_entries = provider.findall(f".//{ns}outgoingServer[@type='smtp']")
    smtp = _pick_server(smtp_entries, ns, prefer_port=587)
    if smtp:
        result["smtp_server"] = smtp[0]
        result["smtp_port"] = str(smtp[1])

    return result


def _pick_server(entries: list, ns: str,
                 prefer_port: int) -> tuple[str, int] | None:
    """Pick best server entry from autoconfig XML, preferring given port."""
    candidates = []
    for entry in entries:
        host_el = entry.find(f"{ns}hostname")
        port_el = entry.find(f"{ns}port")
        if host_el is None or not host_el.text:
            continue
        host = host_el.text.strip()
        port = int(port_el.text.strip()) if port_el is not None and port_el.text else 0
        candidates.append((host, port))
    if not candidates:
        return None
    # Prefer entry with the desired port
    for host, port in candidates:
        if port == prefer_port:
            return (host, port)
    return candidates[0]


# --- Microsoft Autodiscover ---

def _discover_microsoft_autodiscover(domain: str) -> dict:
    urls = [
        f"https://autodiscover.{domain}/autodiscover/autodiscover.xml",
        f"https://{domain}/autodiscover/autodiscover.xml",
    ]
    for url in urls:
        root = _fetch_xml(url)
        if root is not None:
            result = _parse_autodiscover_xml(root)
            if result:
                return result
    return {}


def _parse_autodiscover_xml(root: ET.Element) -> dict:
    """Parse Microsoft Autodiscover XML."""
    result = {}
    # Handle namespace
    ns = ""
    tag = root.tag
    if tag.startswith("{"):
        ns = tag[:tag.index("}") + 1]

    for protocol in root.iter(f"{ns}Protocol"):
        ptype_el = protocol.find(f"{ns}Type")
        if ptype_el is None or not ptype_el.text:
            continue
        ptype = ptype_el.text.strip().upper()
        server_el = protocol.find(f"{ns}Server")
        port_el = protocol.find(f"{ns}Port")
        if server_el is None or not server_el.text:
            continue
        server = server_el.text.strip()
        port = port_el.text.strip() if port_el is not None and port_el.text else ""

        if ptype == "IMAP":
            result["imap_server"] = server
            if port:
                result["imap_port"] = port
        elif ptype == "SMTP":
            result["smtp_server"] = server
            if port:
                result["smtp_port"] = port
    return result


# --- HTTP helper ---

def _fetch_xml(url: str) -> ET.Element | None:
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(url, headers={"User-Agent": "tep/1.0"})
        with urllib.request.urlopen(req, timeout=_TIMEOUT, context=ctx) as resp:
            data = resp.read(64 * 1024)  # cap at 64KB
        return ET.fromstring(data)
    except Exception:
        logger.debug("fetch_xml failed: %s", url, exc_info=True)
        return None
