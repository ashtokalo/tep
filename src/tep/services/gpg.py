"""GPG operations: sign, verify, encrypt, decrypt."""

import logging
import os
import shutil
import subprocess
import tempfile

logger = logging.getLogger(__name__)

_TIMEOUT = 30


def gpg_available() -> bool:
    """Check if gpg is installed."""
    return shutil.which("gpg") is not None


def list_secret_keys() -> list[dict]:
    """List GPG secret keys. Returns [{"keyid": str, "uid": str}]."""
    try:
        out = subprocess.run(
            ["gpg", "--list-secret-keys", "--with-colons"],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )
        if out.returncode != 0:
            return []
        keys = []
        current_keyid = ""
        for line in out.stdout.splitlines():
            fields = line.split(":")
            if fields[0] == "sec" and len(fields) > 4:
                current_keyid = fields[4]
            elif fields[0] == "uid" and len(fields) > 9 and current_keyid:
                keys.append({"keyid": current_keyid, "uid": fields[9]})
                current_keyid = ""
        return keys
    except Exception:
        return []


def get_fingerprint(key_id: str) -> str:
    """Return the full fingerprint for a key ID, or empty string."""
    try:
        out = subprocess.run(
            ["gpg", "--fingerprint", "--with-colons", key_id],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )
        if out.returncode != 0:
            return ""
        for line in out.stdout.splitlines():
            if line.startswith("fpr:"):
                return line.split(":")[9]
        return ""
    except Exception:
        return ""


def keys_for_email(email: str) -> list[dict]:
    """Find secret keys matching an email. Returns [{"keyid": str, "uid": str}]."""
    try:
        out = subprocess.run(
            ["gpg", "--list-secret-keys", "--with-colons", email],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )
        if out.returncode != 0:
            return []
        keys = []
        current_keyid = ""
        for line in out.stdout.splitlines():
            fields = line.split(":")
            if fields[0] == "sec" and len(fields) > 4:
                current_keyid = fields[4]
            elif fields[0] == "uid" and len(fields) > 9 and current_keyid:
                keys.append({"keyid": current_keyid, "uid": fields[9]})
                current_keyid = ""
        return keys
    except Exception:
        return []


def inspect_key_file(data: bytes) -> list[dict]:
    """Inspect key data without importing. Returns [{"keyid": str, "uid": str}]."""
    try:
        out = subprocess.run(
            ["gpg", "--with-colons", "--import-options", "show-only", "--import"],
            input=data, capture_output=True, timeout=_TIMEOUT,
        )
        if out.returncode != 0:
            return []
        stdout = out.stdout.decode("utf-8", errors="replace")
        keys = []
        current_keyid = ""
        for line in stdout.splitlines():
            fields = line.split(":")
            if fields[0] in ("pub", "sec") and len(fields) > 4:
                current_keyid = fields[4]
            elif fields[0] == "uid" and len(fields) > 9 and current_keyid:
                keys.append({"keyid": current_keyid, "uid": fields[9]})
                current_keyid = ""
        return keys
    except Exception:
        return []


def verify_inline(signed_text: str) -> dict:
    """Verify inline PGP signed text (-----BEGIN PGP SIGNED MESSAGE-----).

    Returns {"valid": bool, "key_id": str, "uid": str, "error": str,
             "plaintext": str}.
    """
    try:
        out = subprocess.run(
            ["gpg", "--verify", "--status-fd", "2", "--output", "-"],
            input=signed_text.encode("utf-8"),
            capture_output=True, timeout=_TIMEOUT,
        )
        result = {"valid": False, "key_id": "", "uid": "", "error": "",
                  "plaintext": ""}
        # plaintext is the content without signature wrapper
        if out.stdout:
            result["plaintext"] = out.stdout.decode("utf-8", errors="replace")
        for line in out.stderr.decode("utf-8", errors="replace").splitlines():
            if "GOODSIG" in line:
                result["valid"] = True
                tail = line.split("GOODSIG", 1)[1].strip()
                parts = tail.split(None, 1)
                result["key_id"] = parts[0] if parts else ""
                result["uid"] = parts[1] if len(parts) > 1 else ""
            elif "BADSIG" in line:
                result["error"] = "bad_signature"
            elif "NO_PUBKEY" in line:
                result["error"] = "no_key"
                tail = line.split("NO_PUBKEY", 1)[1].strip()
                result["key_id"] = tail.split()[0] if tail else ""
            elif "ERRSIG" in line:
                result["error"] = "no_key"
        return result
    except Exception as e:
        return {"valid": False, "key_id": "", "uid": "", "error": str(e),
                "plaintext": ""}


def decrypt_inline(encrypted_text: str) -> tuple[str | None, dict]:
    """Decrypt inline PGP message (-----BEGIN PGP MESSAGE-----).

    Returns (plaintext_or_None, info).
    info keys: signed (bool), valid (bool), key_id (str), uid (str).
    """
    try:
        out = subprocess.run(
            ["gpg", "--decrypt", "--status-fd", "2"],
            input=encrypted_text.encode("utf-8"),
            capture_output=True, timeout=_TIMEOUT,
        )
        info = {"signed": False, "valid": False, "key_id": "", "uid": ""}
        for line in out.stderr.decode("utf-8", errors="replace").splitlines():
            if "GOODSIG" in line:
                info["signed"] = True
                info["valid"] = True
                tail = line.split("GOODSIG", 1)[1].strip()
                parts = tail.split(None, 1)
                info["key_id"] = parts[0] if parts else ""
                info["uid"] = parts[1] if len(parts) > 1 else ""
            elif "BADSIG" in line:
                info["signed"] = True
                info["valid"] = False
        if out.returncode == 0 and out.stdout:
            return out.stdout.decode("utf-8", errors="replace"), info
        return None, info
    except Exception as e:
        logger.error("gpg inline decrypt error: %s", e)
        return None, {"signed": False, "valid": False, "key_id": "", "uid": ""}


def has_public_key(email: str) -> bool:
    """Check if we have a public key for this email."""
    try:
        out = subprocess.run(
            ["gpg", "--list-keys", "--with-colons", email],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )
        return out.returncode == 0 and "pub:" in out.stdout
    except Exception:
        return False


def sign_mime(content_bytes: bytes, key_id: str) -> bytes | None:
    """Create detached PGP signature. Returns ASCII-armored signature or None."""
    try:
        out = subprocess.run(
            ["gpg", "--detach-sign", "--armor", "--local-user", key_id,
             "--digest-algo", "SHA256"],
            input=content_bytes, capture_output=True, timeout=_TIMEOUT,
        )
        if out.returncode == 0 and out.stdout:
            return out.stdout
        logger.error("gpg sign failed: %s",
                     out.stderr.decode("utf-8", errors="replace"))
    except Exception as e:
        logger.error("gpg sign error: %s", e)
    return None


def verify_mime(content_bytes: bytes, signature_bytes: bytes) -> dict:
    """Verify detached PGP signature.

    Returns {"valid": bool, "key_id": str, "uid": str, "error": str}.
    error values: "" (ok), "bad_signature", "no_key".
    """
    sig_file = content_file = None
    try:
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(signature_bytes)
            sig_file = f.name
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(content_bytes)
            content_file = f.name

        out = subprocess.run(
            ["gpg", "--verify", "--status-fd", "2", sig_file, content_file],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )

        result = {"valid": False, "key_id": "", "uid": "", "error": ""}
        for line in out.stderr.splitlines():
            if "GOODSIG" in line:
                result["valid"] = True
                tail = line.split("GOODSIG", 1)[1].strip()
                parts = tail.split(None, 1)
                result["key_id"] = parts[0] if parts else ""
                result["uid"] = parts[1] if len(parts) > 1 else ""
            elif "BADSIG" in line:
                result["error"] = "bad_signature"
            elif "NO_PUBKEY" in line:
                result["error"] = "no_key"
                tail = line.split("NO_PUBKEY", 1)[1].strip()
                result["key_id"] = tail.split()[0] if tail else ""
            elif "ERRSIG" in line:
                result["error"] = "no_key"
        return result
    except Exception as e:
        return {"valid": False, "key_id": "", "uid": "", "error": str(e)}
    finally:
        if sig_file:
            os.unlink(sig_file)
        if content_file:
            os.unlink(content_file)


def encrypt_mime(content_bytes: bytes, recipients: list[str],
                 sign_key: str = "") -> bytes | None:
    """Encrypt (and optionally sign) content for recipients.
    Returns ASCII-armored data or None."""
    try:
        cmd = ["gpg", "--encrypt", "--armor", "--trust-model", "always"]
        if sign_key:
            cmd += ["--sign", "--local-user", sign_key]
        for r in recipients:
            addr = r
            if "<" in addr and ">" in addr:
                addr = addr.split("<")[1].rstrip(">").strip()
            cmd += ["--recipient", addr]

        out = subprocess.run(
            cmd, input=content_bytes, capture_output=True, timeout=_TIMEOUT,
        )
        if out.returncode == 0 and out.stdout:
            return out.stdout
        logger.error("gpg encrypt failed: %s",
                     out.stderr.decode("utf-8", errors="replace"))
    except Exception as e:
        logger.error("gpg encrypt error: %s", e)
    return None


def decrypt_mime(encrypted_bytes: bytes) -> tuple[bytes | None, dict]:
    """Decrypt PGP data. Returns (plaintext_bytes, info).

    info keys: signed (bool), valid (bool), key_id (str), uid (str).
    """
    try:
        out = subprocess.run(
            ["gpg", "--decrypt", "--status-fd", "2"],
            input=encrypted_bytes, capture_output=True, timeout=_TIMEOUT,
        )
        info = {"signed": False, "valid": False, "key_id": "", "uid": ""}
        for line in out.stderr.decode("utf-8", errors="replace").splitlines():
            if "GOODSIG" in line:
                info["signed"] = True
                info["valid"] = True
                tail = line.split("GOODSIG", 1)[1].strip()
                parts = tail.split(None, 1)
                info["key_id"] = parts[0] if parts else ""
                info["uid"] = parts[1] if len(parts) > 1 else ""
            elif "BADSIG" in line:
                info["signed"] = True
                info["valid"] = False

        if out.returncode == 0 and out.stdout:
            return out.stdout, info
        return None, info
    except Exception as e:
        logger.error("gpg decrypt error: %s", e)
        return None, {"signed": False, "valid": False, "key_id": "", "uid": ""}


def export_public_key(key_id: str) -> bytes | None:
    """Export public key as ASCII-armored data."""
    try:
        out = subprocess.run(
            ["gpg", "--export", "--armor", key_id],
            capture_output=True, timeout=_TIMEOUT,
        )
        if out.returncode == 0 and out.stdout:
            return out.stdout
    except Exception as e:
        logger.error("gpg export public failed: %s", e)
    return None


def export_secret_key(key_id: str) -> bytes | None:
    """Export secret + public key as ASCII-armored data."""
    try:
        pub = subprocess.run(
            ["gpg", "--export", "--armor", key_id],
            capture_output=True, timeout=_TIMEOUT,
        )
        sec = subprocess.run(
            ["gpg", "--export-secret-keys", "--armor", key_id],
            capture_output=True, timeout=_TIMEOUT,
        )
        if sec.returncode == 0 and sec.stdout:
            return sec.stdout + b"\n" + (pub.stdout or b"")
    except Exception as e:
        logger.error("gpg export secret failed: %s", e)
    return None


def import_key(data: bytes) -> tuple[bool, str]:
    """Import key(s) from ASCII-armored data. Returns (ok, message)."""
    try:
        out = subprocess.run(
            ["gpg", "--import"],
            input=data, capture_output=True, timeout=_TIMEOUT,
        )
        msg = out.stderr.decode("utf-8", errors="replace").strip() if out.stderr else ""
        return out.returncode == 0, msg
    except Exception as e:
        return False, str(e)


def send_to_keyserver(key_id: str,
                      server: str = "keys.openpgp.org") -> tuple[bool, str]:
    """Send public key to a keyserver. Returns (ok, message)."""
    try:
        out = subprocess.run(
            ["gpg", "--keyserver", server, "--send-keys", key_id],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )
        msg = out.stderr.strip() if out.stderr else ""
        return out.returncode == 0, msg
    except Exception as e:
        return False, str(e)


def recv_from_keyserver(key_id: str,
                        server: str = "keys.openpgp.org") -> tuple[bool, str]:
    """Try to fetch a key from keyserver (dry check). Returns (found, message)."""
    try:
        out = subprocess.run(
            ["gpg", "--keyserver", server, "--recv-keys", key_id],
            capture_output=True, text=True, timeout=_TIMEOUT,
        )
        msg = out.stderr.strip() if out.stderr else ""
        # returncode == 0 means gpg successfully fetched the key,
        # whether it was new ("imported") or already known ("not changed")
        return out.returncode == 0, msg
    except Exception as e:
        return False, str(e)
