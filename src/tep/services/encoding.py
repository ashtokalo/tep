"""Charset decoding — single source of truth for all encoding fallback chains."""

import email.header


def decode_header(value: str | None) -> str:
    """Decode RFC 2047 encoded header to UTF-8 string."""
    if not value:
        return ""
    try:
        parts = email.header.decode_header(value)
    except Exception:
        return value
    result = []
    for data, charset in parts:
        if isinstance(data, bytes):
            result.append(decode_bytes(data, charset))
        else:
            result.append(data)
    return " ".join(result)


def decode_bytes(data: bytes, charset: str | None = None) -> str:
    """Decode bytes to string with smart charset fallback.

    Strategy:
    - If charset is UTF-8 (or None), decode with errors="replace"
      (one corrupted byte shouldn't invalidate the entire message)
    - Otherwise try declared charset first, then UTF-8 strict, then fallbacks
    - cp1251/koi8-r never raise errors (all 256 values valid),
      so they're only tried after UTF-8 strict fails
    """
    if not data:
        return ""

    charset = (charset or "utf-8").lower().replace("-", "").replace("_", "")

    # Declared UTF-8 — trust it, replace occasional corrupt bytes
    if charset in ("utf8",):
        return data.decode("utf-8", errors="replace")

    # Declared non-UTF-8: try it first
    charset_original = charset
    # Normalize common aliases
    charset_map = {
        "utf8": "utf-8", "ascii": "ascii", "usascii": "ascii",
        "cp1251": "cp1251", "windows1251": "cp1251",
        "koi8r": "koi8-r", "koi8u": "koi8-u",
        "iso88595": "iso-8859-5", "iso88591": "iso-8859-1",
        "latin1": "latin-1",
    }
    enc = charset_map.get(charset, charset.replace("_", "-"))

    try:
        return data.decode(enc)
    except (UnicodeDecodeError, LookupError):
        pass

    # Try UTF-8 strict — catches cases where charset is wrong
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        pass

    # Last resort — single-byte encodings (always succeed)
    for fallback in ("cp1251", "koi8-r", "iso-8859-5", "latin-1"):
        if fallback == enc:
            continue
        try:
            return data.decode(fallback)
        except (UnicodeDecodeError, LookupError):
            continue

    return data.decode("utf-8", errors="replace")


def decode_payload(payload: bytes | None, charset: str | None = None) -> str:
    """Decode email body payload. Handles None from get_payload(decode=True)."""
    if payload is None:
        return ""
    if isinstance(payload, str):
        return payload
    return decode_bytes(payload, charset)
