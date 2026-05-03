"""Per-machine password encryption: PBKDF2(machine-id + salt) → Fernet.

The derived key is bound to /etc/machine-id (or fallback) of the current host.
A config moved to a different machine cannot decrypt its passwords — by design.
This is *obfuscation*, not strong protection: anyone with read access to both
machine-id and the config can recover passwords.
"""

import base64
import logging
import os
import secrets
import subprocess
from hashlib import pbkdf2_hmac
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


logger = logging.getLogger(__name__)


_MACHINE_ID_PATHS = ("/etc/machine-id", "/var/lib/dbus/machine-id")
_KDF_ITERATIONS = 200_000
_SALT_BYTES = 16


def generate_salt() -> str:
    """Fresh random salt encoded as base64 for storing in settings.json."""
    return base64.b64encode(secrets.token_bytes(_SALT_BYTES)).decode("ascii")


def _machine_id() -> bytes:
    """Read /etc/machine-id (with fallback). Falls back to hostname if absent."""
    for path in _MACHINE_ID_PATHS:
        if Path(path).exists():
            return Path(path).read_bytes().strip()
    import socket
    return socket.gethostname().encode("utf-8")


def _derive_key(salt_b64: str) -> bytes:
    """PBKDF2-HMAC-SHA256 → 32 raw bytes → urlsafe-base64 (Fernet format)."""
    salt = base64.b64decode(salt_b64)
    raw = pbkdf2_hmac("sha256", _machine_id(), salt,
                      _KDF_ITERATIONS, dklen=32)
    return base64.urlsafe_b64encode(raw)


def encrypt(plain: str, salt_b64: str) -> str:
    """Encrypt a password for storage. Returns base64 token string."""
    return Fernet(_derive_key(salt_b64)).encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt(token: str, salt_b64: str) -> str | None:
    """Decrypt a stored password. Returns None on any failure (corruption,
    machine-id changed, salt lost, wrong machine, etc.)."""
    try:
        return Fernet(_derive_key(salt_b64)).decrypt(
            token.encode("ascii")
        ).decode("utf-8")
    except (InvalidToken, ValueError, Exception) as e:
        logger.debug("decrypt failed: %s", e)
        return None


def encrypt_bytes(data: bytes, salt_b64: str) -> bytes:
    """Encrypt binary data. Returns Fernet token as bytes."""
    return Fernet(_derive_key(salt_b64)).encrypt(data)


def decrypt_bytes(token: bytes, salt_b64: str) -> bytes | None:
    """Decrypt binary data. Returns None on failure."""
    try:
        return Fernet(_derive_key(salt_b64)).decrypt(token)
    except (InvalidToken, ValueError, Exception):
        return None


def run_password_cmd(cmd: str, timeout: float = 10.0) -> str | None:
    """Resolve a password by running a shell command (mutt-style passwordeval).
    If cmd starts with 'tep ', resolves to the actual tep executable path.
    Returns stdout stripped, or None on failure. Runs silently (bg mode)."""
    if not cmd:
        return None
    result = run_password_cmd_ex(cmd, timeout)
    return result[0]


def run_password_cmd_ex(cmd: str, timeout: float = 10.0
                        ) -> tuple[str | None, str]:
    """Like run_password_cmd but returns (token_or_None, error_detail).
    error_detail: first line of stderr or stdout on failure."""
    if not cmd:
        return None, ""
    cmd = _resolve_tep_cmd(cmd)
    import os as _os
    env = _os.environ.copy()
    env["TEP_SUBPROCESS"] = "1"
    try:
        result = subprocess.run(
            cmd, shell=True, timeout=timeout, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=env,
        )
        stdout = result.stdout.strip()
        stderr = result.stderr.strip()
        if result.returncode == 0 and stdout:
            return stdout, ""
        # Error: pick first line from stderr, then stdout
        detail = ""
        for src in (stderr, stdout):
            if src:
                detail = src.splitlines()[0]
                break
        if not detail:
            detail = f"exit code {result.returncode}" if result.returncode else ""
        logger.warning("password_cmd failed (%s): %s", cmd, detail)
        return None, detail
    except Exception as e:
        logger.warning("password_cmd failed (%s): %s", cmd, e)
        return None, str(e)


def run_token_cmd_interactive(cmd: str) -> tuple[str | None, str]:
    """Run OAuth2 token command interactively.

    Fast path (< 2s): command returns token quickly, no screen output.
    Slow path (>= 2s): clears screen, restores normal terminal,
    restarts command with full terminal access. Ctrl+C kills it.

    Returns (token_or_None, error_message)."""
    if not cmd:
        return None, ""
    cmd = _resolve_tep_cmd(cmd)
    import sys, os, signal, termios

    fd = sys.stdin.fileno()
    try:
        old_attrs = termios.tcgetattr(fd)
    except Exception:
        old_attrs = None

    env = os.environ.copy()
    env["TEP_OAUTH_INTERACTIVE"] = "1"

    def _kill_proc(proc):
        """Kill process and all children."""
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    def _restore_terminal():
        if old_attrs:
            try:
                termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
            except Exception:
                pass

    def _set_cooked():
        """Restore normal terminal mode (echo, line editing, \r\n)."""
        if not old_attrs:
            return
        try:
            cooked = termios.tcgetattr(fd)
            # Enable echo, canonical mode, signals (Ctrl+C), output CR-NL
            cooked[3] |= termios.ECHO | termios.ICANON | termios.ISIG
            cooked[1] |= termios.OPOST | termios.ONLCR
            termios.tcsetattr(fd, termios.TCSADRAIN, cooked)
        except Exception:
            pass

    # --- Full terminal access ---
    _set_cooked()
    sys.stdout.write("\033[?25h\033[2J\033[H")  # show cursor, clear screen
    sys.stdout.flush()

    try:
        proc = subprocess.Popen(
            cmd, shell=True, text=True,
            stdout=None,   # → terminal (readline works)
            stderr=None,   # → terminal (user sees output)
            stdin=None,    # → terminal (user can interact)
            env=env,
            start_new_session=True,
        )
        try:
            proc.wait()
        except KeyboardInterrupt:
            _kill_proc(proc)
            return None, "Interrupted"

        if proc.returncode != 0:
            return None, f"exit code {proc.returncode}"
        # Token is saved to file by oauth2 module — read it back
        # by running the command silently (fast path: just refresh)
        token = run_password_cmd(cmd)
        return (token, "") if token else (None, "Token not obtained")
    except Exception as e:
        return None, str(e)
    finally:
        _restore_terminal()
        sys.stdout.write("\033[?25l")  # hide cursor back
        sys.stdout.flush()


def _resolve_tep_cmd(cmd: str) -> str:
    """If cmd starts with 'tep ', replace with full path to tep executable."""
    if not cmd.startswith("tep "):
        return cmd
    import sys as _sys
    import os as _os
    import shutil as _shutil
    rest = cmd[3:]  # " oauth gmail ..."
    # Try sys.argv[0] (how tep was invoked: ./tep, /usr/bin/tep, etc.)
    tep_path = _sys.argv[0] if _sys.argv else ""
    if tep_path and _os.path.isfile(tep_path):
        abspath = _os.path.abspath(tep_path)
        if _os.access(abspath, _os.X_OK):
            return abspath + rest
        # Not executable (e.g. __main__.py) — run via python
        return f"{_sys.executable} {abspath}" + rest
    # Try PATH lookup
    found = _shutil.which("tep")
    if found:
        return found + rest
    # Fallback: python -m tep
    return f"{_sys.executable} -m tep" + rest
