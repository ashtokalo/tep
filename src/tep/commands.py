"""Command registry: resolve aliases, dispatch by context."""

from tep.config import Config


# Layout mappings: each entry is (native_chars, qwerty_chars)
# Characters at the same position occupy the same physical key.
# To add a new layout: append a tuple ("name", "native_chars", "qwerty_chars")
LAYOUT_MAPS: list[tuple[str, str, str]] = [
    (
        "ru",  # Russian ЙЦУКЕН (letters + punctuation on same physical keys)
        "йцукенгшщзхъфывапролджэячсмитьбю."
        "ЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮ,",
        "qwertyuiop[]asdfghjkl;'zxcvbnm,./"
        "QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>?",
    ),
    (
        "ua",  # Ukrainian
        "йцукенгшщзхїфівапролджєячсмитьбю."
        "ЙЦУКЕНГШЩЗХЇФІВАПРОЛДЖЄЯЧСМИТЬБЮ,",
        "qwertyuiop[]asdfghjkl;'zxcvbnm,./"
        "QWERTYUIOP{}ASDFGHJKL:\"ZXCVBNM<>?",
    ),
    # German QWERTZ and French AZERTY disabled by default —
    # they remap ASCII letters (z↔y, a↔q) which conflicts with QWERTY users.
    # Users with these layouts should configure aliases in settings.json instead.
]

# Build translation table: only map non-ASCII characters to QWERTY equivalents.
# ASCII letters/symbols are never remapped — they already mean what they mean on QWERTY.
_translate_table: dict[int, int] = {}
for _name, _native, _qwerty in LAYOUT_MAPS:
    for _n, _q in zip(_native, _qwerty):
        if _n != _q and ord(_n) > 127:
            _translate_table[ord(_n)] = ord(_q)


def translate_layout(key: str) -> str:
    """Translate a single character from any known layout to QWERTY equivalent.
    Only translates non-QWERTY characters (e.g. Cyrillic й→q).
    Never remaps characters that already exist on a QWERTY keyboard."""
    if len(key) == 1 and ord(key) in _translate_table:
        return chr(_translate_table[ord(key)])
    return key


# Instant keys mapped to command names (mode ?)
INSTANT_KEYS = {
    "d": "delete",
    "r": "reply",
    "a": "reply-all",
    "f": "forward",
    "x": "export",
    "c": "compose",
    "m": "move",
    "t": "top",
    "n": "next_msg",
    "p": "prev_msg",
    "h": "help",
    "i": "mark-important",
    "s": "search",
    "u": "mark-unread",
    "q": "quit",
    "j": "page_down",
    "k": "page_up",
    "b": "begin",
    "e": "end",
    "g": "grep",
    "v": "verify",
    "l": "linked",
}


class CommandRegistry:
    def __init__(self, config: Config):
        self.config = config
        self._alias_map: dict[str, str] = {}
        self._build_alias_map()

    def _build_alias_map(self):
        """Build reverse alias -> command map."""
        self._alias_map.clear()
        for cmd, aliases in self.config.aliases.items():
            self._alias_map[cmd] = cmd
            for alias in aliases:
                self._alias_map[alias.lower()] = cmd

    def resolve_instant(self, key: str) -> str | None:
        """Resolve a single keypress to a command name in ? mode.
        Handles alternative keyboard layouts transparently."""
        result = INSTANT_KEYS.get(key)
        if result:
            return result
        translated = translate_layout(key)
        if translated != key:
            return INSTANT_KEYS.get(translated)
        return None

    def resolve_text(self, text: str) -> str | None:
        """Resolve a text input to a command name in : mode."""
        text = text.strip().lower()
        if not text:
            return None
        if text in self._alias_map:
            return self._alias_map[text]
        return None
