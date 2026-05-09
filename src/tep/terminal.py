"""Terminal capability detection.

Detects whether the terminal supports UTF-8 by probing cursor position
after writing a known multibyte character. Falls back to locale/env checks.

Usage:
    from tep.terminal import supports_utf8, detect
    detect()           # call once after entering raw mode
    if supports_utf8():
        ...
"""

import locale
import os
import select
import sys

_utf8: bool | None = None  # None = not yet detected
_emoji_extra: int = 0  # extra columns emoji takes beyond 2 (0 or 1)


def supports_utf8() -> bool:
    """Return True if terminal supports UTF-8. Must call detect() first."""
    return _utf8 if _utf8 is not None else _check_env()


def emoji_extra_width() -> int:
    """Extra columns an emoji occupies beyond expected 2. Usually 0 or 1."""
    return _emoji_extra


def detect():
    """Detect terminal capabilities. Call once after entering raw mode."""
    global _utf8, _emoji_extra
    _utf8 = _probe_utf8()
    if _utf8 is None:
        _utf8 = _check_env()
    if _utf8:
        _emoji_extra = _probe_emoji_width()


def _probe_utf8() -> bool | None:
    """Write a UTF-8 char, measure cursor movement via DSR.

    Returns True (UTF-8), False (not UTF-8), or None (probe failed)."""
    fd = sys.stdin.fileno()
    try:
        # Query current cursor position: ESC[6n → ESC[row;colR
        sys.stdout.write("\033[6n")
        sys.stdout.flush()

        col_before = _read_cpr(fd)
        if col_before is None:
            return None

        # Write a 3-byte UTF-8 character (U+2500 BOX DRAWINGS LIGHT HORIZONTAL)
        # In UTF-8 terminal: occupies 1 column
        # In non-UTF-8: occupies 3 columns (raw bytes displayed)
        sys.stdout.write("─")
        sys.stdout.flush()

        sys.stdout.write("\033[6n")
        sys.stdout.flush()

        col_after = _read_cpr(fd)
        if col_after is None:
            # Clean up: erase the test character
            sys.stdout.write("\b \b")
            sys.stdout.flush()
            return None

        # Erase test character
        sys.stdout.write("\b \b")
        sys.stdout.flush()

        delta = col_after - col_before
        if delta == 1:
            return True   # single-width = UTF-8
        elif delta > 1:
            return False  # multi-byte rendered as separate chars
        return None       # unexpected
    except Exception:
        return None


def _probe_emoji_width() -> int:
    """Probe how many columns an emoji takes. Returns extra beyond 2 (0 or 1)."""
    fd = sys.stdin.fileno()
    try:
        sys.stdout.write("\033[6n")
        sys.stdout.flush()
        col_before = _read_cpr(fd)
        if col_before is None:
            return 0

        # Write emoji with VS16: 🛠️ (U+1F6E0 + U+FE0F)
        sys.stdout.write("\U0001F6E0\uFE0F")
        sys.stdout.flush()

        sys.stdout.write("\033[6n")
        sys.stdout.flush()
        col_after = _read_cpr(fd)

        # Erase: move back and clear
        sys.stdout.write("\r\033[K")
        sys.stdout.flush()

        if col_after is None:
            return 0

        actual = col_after - col_before  # typically 2 or 3
        return max(0, actual - 2)
    except Exception:
        return 0


def _read_cpr(fd: int, timeout: float = 0.5) -> int | None:
    """Read Cursor Position Report: ESC [ row ; col R. Returns col."""
    buf = []
    # Wait for response
    r, _, _ = select.select([fd], [], [], timeout)
    if not r:
        return None

    # Read until 'R'
    for _ in range(32):
        r, _, _ = select.select([fd], [], [], 0.1)
        if not r:
            break
        ch = os.read(fd, 1)
        if not ch:
            break
        buf.append(ch[0])
        if ch == b'R':
            break

    # Parse ESC [ row ; col R
    resp = bytes(buf)
    try:
        # Find ESC[
        idx = resp.index(0x1b)
        body = resp[idx + 2:-1]  # skip ESC[ and trailing R
        parts = body.split(b';')
        if len(parts) == 2:
            return int(parts[1])
    except (ValueError, IndexError):
        pass
    return None


def _check_env() -> bool:
    """Check locale environment for UTF-8 support."""
    # Python's detected encoding
    enc = getattr(sys.stdout, 'encoding', '') or ''
    if 'utf' in enc.lower():
        return True

    # Preferred encoding
    try:
        enc = locale.getpreferredencoding(False)
        if 'utf' in enc.lower():
            return True
    except Exception:
        pass

    # Locale env vars
    for var in ('LC_ALL', 'LC_CTYPE', 'LANG'):
        val = os.environ.get(var, '')
        if 'utf' in val.lower():
            return True

    return False
