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
    Returns stdout stripped, or None on failure."""
    if not cmd:
        return None
    try:
        out = subprocess.check_output(
            cmd, shell=True, timeout=timeout, text=True,
            stderr=subprocess.DEVNULL,
        )
        return out.strip()
    except Exception as e:
        logger.warning("password_cmd failed (%s): %s", cmd, e)
        return None
