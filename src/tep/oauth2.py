"""Standalone OAuth2 token helper for IMAP/SMTP XOAUTH2 authentication.

Usage:
    tep oauth gmail user@gmail.com       — initial setup + print access token
    tep oauth gmail user@gmail.com       — print access token (after setup)

Token files stored in ~/.config/tep/oauth2/<provider>_<email>.json
Fully autonomous — does not use tep config or cache.

Can be used as oauth2_token_cmd in tep account settings:
    oauth2_token_cmd: "tep oauth gmail user@gmail.com"
"""

import json
import os
import sys
import hashlib
import subprocess
import time
import urllib.request
import urllib.parse
import http.server
import threading
from pathlib import Path

def _load_providers() -> dict[str, dict]:
    """Load provider configs from oauth2_providers/*.json."""
    providers = {}
    providers_dir = Path(__file__).parent / "oauth2_providers"
    if providers_dir.is_dir():
        for f in sorted(providers_dir.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                providers[f.stem] = data
            except Exception:
                pass
    return providers


# IMAP server → provider name mapping (built from provider configs)
def _build_imap_server_map(providers: dict) -> dict[str, str]:
    result = {}
    for name, p in providers.items():
        for server in p.get("imap_servers", []):
            result[server.lower()] = name
    return result


PROVIDERS = _load_providers()
IMAP_SERVER_MAP = _build_imap_server_map(PROVIDERS)


def _reset_terminal():
    """Restore terminal to sane state on exit.
    Only when running directly from terminal, not as subprocess from tep."""
    # TEP_SUBPROCESS is set by run_password_cmd (silent background)
    # TEP_OAUTH_INTERACTIVE is set by run_token_cmd_interactive
    # Both mean: launched from tep, don't touch parent's terminal
    if os.environ.get("TEP_SUBPROCESS") or os.environ.get("TEP_OAUTH_INTERACTIVE"):
        return
    try:
        import termios
        fd = sys.stdin.fileno()
        attrs = termios.tcgetattr(fd)
        attrs[3] |= termios.ECHO | termios.ICANON | termios.ISIG
        attrs[1] |= termios.OPOST | termios.ONLCR
        termios.tcsetattr(fd, termios.TCSADRAIN, attrs)
    except Exception:
        pass


def main(args: list[str]) -> int:
    """Entry point: tep oauth <provider> <email> <secret>"""
    try:
        return _main(args)
    finally:
        _reset_terminal()


def _main(args: list[str]) -> int:
    from tep.i18n import _
    if not args or args[0] in ("-h", "--help"):
        _print_usage()
        return 0

    provider_name = args[0].lower()
    if provider_name not in PROVIDERS:
        print(_("Error: unknown provider '{name}'").format(name=provider_name),
              file=sys.stderr)
        print(f"\n{_('Available')}: {', '.join(PROVIDERS.keys())}",
              file=sys.stderr)
        return 1

    if len(args) < 3:
        print(_("Error: secret is required to encrypt stored tokens"),
              file=sys.stderr)
        print(f"\n{_('Usage')}: tep oauth {provider_name} <email> <secret>",
              file=sys.stderr)
        return 1

    email = args[1]
    secret = args[2]
    provider = dict(PROVIDERS[provider_name])  # copy, may be modified
    token_path = _token_path(provider_name, email)
    creds_path = _creds_path(provider_name)

    # Load user-registered credentials if provider has no built-in ones
    if not provider["client_id"]:
        creds = _load_creds(creds_path)
        if creds:
            provider["client_id"] = creds.get("client_id", "")
            provider["client_secret"] = creds.get("client_secret", "")

    # If still no client_id — need interactive setup
    if not provider["client_id"]:
        if not sys.stderr.isatty() and not os.environ.get("TEP_OAUTH_INTERACTIVE"):
            print(_("Error: OAuth2 app credentials not configured for {name}").format(
                name=provider["name"]), file=sys.stderr)
            register = provider.get("register_url", "")
            if register:
                print(f"\n{_('Register app at')}: {register}", file=sys.stderr)
            return 1
        # Interactive: ask user for credentials
        if not _setup_provider_creds(provider, creds_path):
            return 1

    # Try to load existing tokens and refresh
    if token_path.exists():
        try:
            tokens = _load_tokens(token_path, secret)
            if tokens:
                access_token = _refresh_token(provider, tokens)
                if access_token:
                    tokens["access_token"] = access_token
                    tokens["obtained_at"] = int(time.time())
                    _save_tokens(token_path, tokens, secret)
                    print(access_token)
                    return 0
                else:
                    print(_("Error: token refresh failed"),
                          file=sys.stderr)
            else:
                print(_("Error: cannot decrypt tokens (wrong secret?)"),
                      file=sys.stderr)
        except Exception as e:
            print(f"{_('Error')}: {e}", file=sys.stderr)
        # Fall through to initial auth

    # Initial authorization flow — only interactive
    if not sys.stderr.isatty() and not os.environ.get("TEP_OAUTH_INTERACTIVE"):
        print(_("Error: OAuth2 setup required (run interactively)"),
              file=sys.stderr)
        print(f"\n{_('Run')}: tep oauth {provider_name} {email} <secret>",
              file=sys.stderr)
        return 1

    print(_("OAuth2 setup for {name}: {email}").format(
        name=provider['name'], email=email), file=sys.stderr)
    tokens = _authorize(provider, email)
    if not tokens:
        print(_("Error: authorization failed"), file=sys.stderr)
        return 1

    _save_tokens(token_path, tokens, secret)
    print(tokens["access_token"])
    return 0


def _print_usage():
    from tep.i18n import load_text
    from tep.utils import render_markdown
    providers_list = "\n".join(
        f"- **{name}** — {p.get('name', name)}"
        + (" ✓" if p.get("client_id") else " (требуется регистрация)")
        for name, p in sorted(PROVIDERS.items()))
    text = load_text("help_oauth")
    if text:
        text = text.replace("{providers}", providers_list)
        rendered = render_markdown(text)
        for line in rendered.splitlines():
            print(line)
    else:
        # Fallback
        providers = ", ".join(sorted(PROVIDERS.keys()))
        print(f"Usage: tep oauth <provider> <email> <secret>")
        print(f"Providers: {providers}")


def _creds_path(provider: str) -> Path:
    """Credentials file: ~/.config/tep/oauth2/<provider>_creds.json"""
    creds_dir = Path.home() / ".config" / "tep" / "oauth2"
    creds_dir.mkdir(parents=True, exist_ok=True)
    return creds_dir / f"{provider}_creds.json"


def _load_creds(path: Path) -> dict | None:
    """Load provider credentials (client_id/client_secret)."""
    try:
        if path.exists():
            return json.loads(path.read_text())
    except Exception:
        pass
    return None


def _save_creds(path: Path, creds: dict):
    """Save provider credentials."""
    path.write_text(json.dumps(creds, indent=2))
    os.chmod(path, 0o600)


def _setup_provider_creds(provider: dict, creds_path: Path) -> bool:
    """Interactive: ask user for OAuth2 app credentials."""
    from tep.i18n import _

    name = provider["name"]
    register_url = provider.get("register_url", "")

    print(f"\n{_('OAuth2 app registration required for {name}').format(name=name)}",
          file=sys.stderr)
    if register_url:
        print(f"{_('Register app at')}: {register_url}", file=sys.stderr)
    print(f"\n{_('Set redirect URI to')}: http://localhost:{provider['redirect_port']}",
          file=sys.stderr)
    print(f"{_('Required scopes')}: {provider['scope']}\n", file=sys.stderr)

    try:
        client_id = input(_("Client ID") + ": ").strip()
        if not client_id:
            print(_("Error: Client ID is required"), file=sys.stderr)
            return False
        client_secret = input(_("Client Secret (Enter to skip for public apps)") + ": ").strip()
    except (EOFError, KeyboardInterrupt):
        return False

    provider["client_id"] = client_id
    provider["client_secret"] = client_secret or ""
    _save_creds(creds_path, {
        "client_id": client_id,
        "client_secret": client_secret,
    })
    print(_("Credentials saved."), file=sys.stderr)
    return True


def _token_path(provider: str, email: str) -> Path:
    """Token file path: ~/.config/tep/oauth2/<provider>_<email>.json"""
    safe_email = email.replace("@", "_at_").replace(".", "_")
    token_dir = Path.home() / ".config" / "tep" / "oauth2"
    token_dir.mkdir(parents=True, exist_ok=True)
    return token_dir / f"{provider}_{safe_email}.json"


def _encrypt(data: str, secret: str) -> str:
    """Encrypt data with secret using XOR + base64. Simple symmetric cipher."""
    import base64
    key = hashlib.sha256(secret.encode()).digest()
    data_bytes = data.encode()
    encrypted = bytes(b ^ key[i % len(key)] for i, b in enumerate(data_bytes))
    return base64.b64encode(encrypted).decode()


def _decrypt(data: str, secret: str) -> str:
    """Decrypt data encrypted with _encrypt."""
    import base64
    key = hashlib.sha256(secret.encode()).digest()
    encrypted = base64.b64decode(data)
    decrypted = bytes(b ^ key[i % len(key)] for i, b in enumerate(encrypted))
    return decrypted.decode()


def _save_tokens(path: Path, tokens: dict, secret: str):
    """Save tokens encrypted with secret, restricted permissions."""
    plaintext = json.dumps(tokens)
    encrypted = _encrypt(plaintext, secret)
    path.write_text(encrypted)
    os.chmod(path, 0o600)


def _load_tokens(path: Path, secret: str) -> dict | None:
    """Load and decrypt tokens. Returns None on failure."""
    try:
        encrypted = path.read_text().strip()
        plaintext = _decrypt(encrypted, secret)
        return json.loads(plaintext)
    except Exception:
        return None


def _find_free_port(base_port: int, attempts: int = 5) -> int:
    """Find a free port starting from base_port.
    Tries base_port, then random offsets +10..+100."""
    import socket, random
    port = base_port
    for i in range(attempts):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("localhost", port))
                return port
        except OSError:
            port = base_port + random.randint(10, 100)
    return port  # last attempt, may still fail


def _authorize(provider: dict, email: str) -> dict | None:
    """Run initial OAuth2 authorization flow."""
    from tep.i18n import _

    # Determine redirect mode: localhost server or manual code entry
    use_localhost = provider.get("redirect_port", 0) > 0
    if use_localhost:
        port = _find_free_port(provider["redirect_port"])
        redirect_uri = f"http://localhost:{port}"
    else:
        port = 0
        redirect_uri = provider.get("redirect_uri", "")

    # Generate PKCE code verifier + challenge (RFC 7636)
    import secrets, base64
    code_verifier = secrets.token_urlsafe(64)
    code_challenge = base64.urlsafe_b64encode(
        hashlib.sha256(code_verifier.encode()).digest()
    ).rstrip(b"=").decode()

    # Build authorization URL
    import secrets as _secrets
    state = _secrets.token_urlsafe(16)
    params = {
        "client_id": provider["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": provider["scope"],
        "state": state,
        "login_hint": email,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    params.update(provider.get("extra_params", {}))
    auth_url = provider["auth_url"] + "?" + urllib.parse.urlencode(params)

    # Try to shorten URL for smaller QR code
    short_url = _shorten_url(auth_url)
    qr_url = short_url or auth_url

    print(f"\n{_('Open this URL in your browser:')}\n", file=sys.stderr)
    print(auth_url, file=sys.stderr)
    if short_url:
        print(f"\n{_('Short link')}: {short_url}", file=sys.stderr)

    _print_qr(qr_url)

    # Try to open browser automatically
    browser_ok = False
    try:
        import webbrowser
        browser_ok = webbrowser.open(auth_url)
    except Exception:
        pass

    if use_localhost:
        if not browser_ok:
            print(f"\n{_('No browser detected. You can:')}", file=sys.stderr)
            print(f"  1. {_('Copy the URL above and open it on another device')}",
                  file=sys.stderr)
            print(f"  2. {_('Use SSH port forwarding')}: "
                  f"ssh -L {port}:localhost:{port} <this-server>",
                  file=sys.stderr)

        print(f"\n{_('After authorization, the browser will redirect to localhost:{port}.').format(port=port)}",
              file=sys.stderr)
        print(_("If redirect fails, copy the URL from browser address bar and paste it here."),
              file=sys.stderr)
        print(f"\n{_('Waiting for redirect on port {port}...').format(port=port)}",
              file=sys.stderr)
        print(f"{_('Ctrl+C to cancel. Or paste the redirect URL below.')}\n",
              file=sys.stderr)
        auth_code = _wait_for_redirect_or_input(port)
    else:
        # Manual code entry (provider shows code on their page)
        print(f"\n{_('After authorization, the provider will show a code.')}",
              file=sys.stderr)
        print(f"{_('Copy and paste it below.')}\n", file=sys.stderr)
        auth_code = _wait_for_code_input()

    if not auth_code:
        return None

    print(_("Authorization code received, exchanging for tokens..."),
          file=sys.stderr)

    # Exchange code for tokens
    token_params = {
        "client_id": provider["client_id"],
        "code": auth_code,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": code_verifier,
    }
    if provider.get("client_secret"):
        token_params["client_secret"] = provider["client_secret"]
    data = urllib.parse.urlencode(token_params).encode()

    req = urllib.request.Request(provider["token_url"], data=data,
                                 method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read())
    except Exception as e:
        print(f"{_('Error')}: {_('token exchange failed')}: {e}",
              file=sys.stderr)
        return None

    if "access_token" not in result:
        print(f"{_('Error')}: {_('token exchange failed')}: {result}",
              file=sys.stderr)
        return None

    result["obtained_at"] = int(time.time())
    return result


def _refresh_token(provider: dict, tokens: dict) -> str | None:
    """Refresh access token using stored refresh_token."""
    refresh = tokens.get("refresh_token")
    if not refresh:
        return None

    refresh_params = {
        "client_id": provider["client_id"],
        "refresh_token": refresh,
        "grant_type": "refresh_token",
    }
    if provider.get("client_secret"):
        refresh_params["client_secret"] = provider["client_secret"]
    data = urllib.parse.urlencode(refresh_params).encode()

    req = urllib.request.Request(provider["token_url"], data=data,
                                 method="POST")
    req.add_header("Content-Type", "application/x-www-form-urlencoded")

    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            result = json.loads(resp.read())
        return result.get("access_token")
    except Exception:
        return None


def _wait_for_code_input(timeout: int = 600) -> str | None:
    """Wait for user to paste authorization code (no HTTP server)."""
    try:
        import readline  # noqa: F401
    except ImportError:
        pass
    from tep.i18n import _
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            try:
                line = input(_("Code") + ": ")
            except EOFError:
                return None
            line = line.strip()
            if line:
                return line
    except KeyboardInterrupt:
        print(f"\n{_('Interrupted.')}", file=sys.stderr)
    return None


def _wait_for_redirect_or_input(port: int, timeout: int = 600) -> str | None:
    """Wait for OAuth2 redirect via HTTP server OR manual code input.
    HTTP server runs in a background thread. Main thread polls stdin
    non-blocking so it can react to HTTP redirect immediately."""
    import select

    auth_code = None
    server_ok = False

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            nonlocal auth_code
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            auth_code = params.get("code", [None])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            if auth_code:
                self.wfile.write(
                    b"<html><body><h2>Authorization successful!</h2>"
                    b"<p>You can close this tab and return to the terminal.</p>"
                    b"</body></html>")
            else:
                error = params.get("error", ["unknown"])[0]
                self.wfile.write(
                    f"<html><body><h2>Authorization failed: {error}</h2>"
                    f"</body></html>".encode())

        def log_message(self, fmt, *args):
            pass

    # Try to start HTTP server (may fail due to policy/permissions)
    server = None
    try:
        server = http.server.HTTPServer(("localhost", port), Handler)
        server.socket.setsockopt(__import__("socket").SOL_SOCKET,
                                 __import__("socket").SO_REUSEADDR, 1)
        server.timeout = 1
        server_ok = True
    except Exception as e:
        from tep.i18n import _
        print(f"\n{_('Could not start local server on port {port}: {error}').format(port=port, error=e)}",
              file=sys.stderr)
        print(_("Automatic redirect will not work. "
                "Paste the redirect URL manually after authorization."),
              file=sys.stderr)

    def _serve():
        if not server:
            return
        while not auth_code and time.monotonic() < deadline:
            try:
                server.handle_request()
            except Exception:
                break
        server.server_close()

    deadline = time.monotonic() + timeout
    srv_thread = threading.Thread(target=_serve, daemon=True)
    srv_thread.start()

    # Main thread: input() with readline in a bg thread,
    # main loop checks auth_code from HTTP every 0.5s
    try:
        import readline  # noqa: F401 — enables arrow keys in input()
    except ImportError:
        pass
    from tep.i18n import _

    input_done = False

    def _input_thread():
        nonlocal auth_code, input_done
        try:
            while auth_code is None and time.monotonic() < deadline:
                try:
                    line = input(_("URL/code") + ": ")
                except EOFError:
                    break
                if auth_code:
                    break
                line = line.strip()
                if not line:
                    continue
                code = _extract_code_flexible(line, port)
                if code:
                    auth_code = code
                    print(_("Code received."), file=sys.stderr)
                    break
                else:
                    print(_("Could not extract code. Try again."),
                          file=sys.stderr)
        except (KeyboardInterrupt, OSError):
            pass
        finally:
            input_done = True

    inp_thread = threading.Thread(target=_input_thread, daemon=True)
    inp_thread.start()

    try:
        while auth_code is None and not input_done \
                and time.monotonic() < deadline:
            time.sleep(0.5)
        if auth_code:
            print(f"\n{_('Code received.')}", file=sys.stderr)
        elif time.monotonic() >= deadline:
            print(f"\n{_('Timeout.')}", file=sys.stderr)
    except KeyboardInterrupt:
        print(f"\n{_('Interrupted.')}", file=sys.stderr)

    if server:
        server.server_close()
    srv_thread.join(timeout=2)

    return auth_code


def _extract_code_flexible(text: str, port: int = 8420) -> str | None:
    """Extract auth code from various user inputs — very tolerant:
    - Full URL: http://localhost:8420?code=xxx
    - URL without protocol: localhost:8420?code=xxx
    - Query string: ?code=xxx
    - Just the code parameter: code=xxx
    - Raw code: 4/0AXyz..."""
    text = text.strip()
    if not text:
        return None

    # Add protocol if missing
    if text.startswith("localhost"):
        text = "http://" + text

    # Add base URL if starts with ? or /
    if text.startswith("?") or text.startswith("/"):
        text = f"http://localhost:{port}" + text

    # Try URL parsing
    if "code=" in text:
        try:
            parsed = urllib.parse.urlparse(text)
            params = urllib.parse.parse_qs(parsed.query)
            code = params.get("code", [None])[0]
            if code:
                return code
        except Exception:
            pass
        # Fallback: regex-like extraction
        for part in text.split("&"):
            if "code=" in part:
                val = part.split("code=", 1)[-1].split("&")[0]
                if val:
                    return val

    # Raw code — Google codes start with 4/, generally long strings
    if len(text) > 10 and "/" in text[:5]:
        return text

    return None




def _shorten_url(url: str) -> str | None:
    """Try to shorten URL via free services. Returns short URL or None.
    Tries multiple services with 3s timeout each."""

    shorteners = [
        # (api_url, build_request, parse_response)
        ("clck.ru",
         lambda u: urllib.request.Request(
             "https://clck.ru/--?url=" + urllib.parse.quote(u, safe="")),
         lambda resp: resp.read().decode().strip()),
        ("is.gd",
         lambda u: urllib.request.Request(
             "https://is.gd/create.php?format=simple&url="
             + urllib.parse.quote(u, safe="")),
         lambda resp: resp.read().decode().strip()),
        ("da.gd",
         lambda u: urllib.request.Request(
             "https://da.gd/s?url=" + urllib.parse.quote(u, safe="")),
         lambda resp: resp.read().decode().strip()),
        ("tinyurl.com",
         lambda u: urllib.request.Request(
             "https://tinyurl.com/api-create.php?url="
             + urllib.parse.quote(u, safe="")),
         lambda resp: resp.read().decode().strip()),
    ]

    for name, build_req, parse_resp in shorteners:
        try:
            req = build_req(url)
            with urllib.request.urlopen(req, timeout=3) as resp:
                short = parse_resp(resp)
                if short and short.startswith("http") and len(short) < len(url):
                    return short
        except Exception:
            continue
    return None


def _render_matrix(matrix: list[list[bool]]):
    """Render a QR matrix to stderr using Unicode half-blocks with ANSI colors.
    White-on-black for reliable scanning on any terminal theme."""
    # Process two rows at a time using half-block characters
    rows = len(matrix)
    cols = len(matrix[0]) if matrix else 0
    # ANSI: white fg, black bg, bold
    START = "\033[40;37;1m"
    RESET = "\033[0m"
    print(file=sys.stderr)
    for y in range(0, rows, 2):
        line = []
        for x in range(cols):
            top = matrix[y][x]           # True = dark module
            bot = matrix[y + 1][x] if y + 1 < rows else False
            if top and bot:
                line.append(" ")       # both dark → black (bg)
            elif top and not bot:
                line.append("▄")       # top dark, bottom light → lower half white
            elif not top and bot:
                line.append("▀")       # top light, bottom dark → upper half white
            else:
                line.append("█")       # both light → full white
        print(f"{START}{''.join(line)}{RESET}", file=sys.stderr)


def _print_qr(url: str):
    """Print QR code to stderr using qrencode (if available) or pure Python."""
    # Try qrencode CLI (common on Linux: apt install qrencode)
    # ANSIUTF8: forces white-on-black (works on any terminal theme)
    # margin=2: quiet zone for reliable scanning
    try:
        result = subprocess.run(
            ["qrencode", "-t", "ANSIUTF8", "-m", "2", url],
            capture_output=True, text=True, timeout=5)
        if result.returncode == 0 and result.stdout.strip():
            print(file=sys.stderr)
            for line in result.stdout.splitlines():
                print(line, file=sys.stderr)
            return
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # Fallback: try python qrcode module
    try:
        import qrcode  # type: ignore
        qr = qrcode.QRCode(border=2, box_size=1)
        qr.add_data(url)
        qr.make()
        matrix = qr.get_matrix()
        _render_matrix(matrix)
        return
    except ImportError:
        pass

    # Fallback: try segno module
    try:
        import segno  # type: ignore
        qr = segno.make(url)
        matrix = [list(row) for row in qr.matrix]
        # Add border
        w = len(matrix[0]) if matrix else 0
        border_row = [False] * (w + 4)
        padded = [[False, False] + row + [False, False] for row in matrix]
        matrix = [border_row, border_row] + padded + [border_row, border_row]
        _render_matrix(matrix)
        return
    except ImportError:
        pass
