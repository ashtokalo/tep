"""Internationalization: _() translation function with JSON locale files.

Usage:
    from tep.i18n import _
    print(_("Deleted: {count}").format(count=5))

Directory structure:
    locale/en/strings.json, help.md, usage.md, help_delete.md, ...
    locale/ru/strings.json, help.md, usage.md, help_delete.md, ...

Language detection: $LANG / $LC_ALL → config → fallback to 'en'.
Base language is English — if no translation found, the key (English) is returned.
"""

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

_translations: dict[str, str] = {}
_lang: str = "en"
_locale_dir: Path = Path(__file__).parent / "locale"


def _detect_language() -> str:
    """Detect language from environment."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = os.environ.get(var, "")
        if val:
            lang = val.split("_")[0].split(".")[0].lower()
            if lang and lang not in ("c", "posix"):
                return lang
    return "en"


def init(lang: str | None = None):
    """Initialize translations. Call once at startup."""
    global _translations, _lang
    _lang = lang or _detect_language()
    _translations = {}
    if _lang == "en":
        return
    path = _locale_dir / _lang / "strings.json"
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                _translations = json.load(f)
            logger.debug("Loaded %d translations for %s", len(_translations), _lang)
        except Exception as e:
            logger.warning("Failed to load locale %s: %s", _lang, e)


def _(text: str) -> str:
    """Translate a string. Returns the original if no translation found."""
    if not _translations:
        return text
    return _translations.get(text, text)


def get_lang() -> str:
    """Return current language code."""
    return _lang


def load_text(name: str) -> str:
    """Load a text file from locale directory.
    Tries locale/{lang}/{name}.md, then locale/en/{name}.md."""
    for lang in (_lang, "en"):
        path = _locale_dir / lang / f"{name}.md"
        if path.exists():
            try:
                return path.read_text(encoding="utf-8").strip()
            except Exception:
                pass
    return ""


def list_languages() -> list[str]:
    """List available language codes (directories under locale/)."""
    langs = []
    if _locale_dir.is_dir():
        for d in sorted(_locale_dir.iterdir()):
            if d.is_dir() and not d.name.startswith("_"):
                langs.append(d.name)
    return langs


def list_help_topics() -> list[str]:
    """List available help topics (files named help_*.md in current locale)."""
    topics = set()
    for lang in (_lang, "en"):
        lang_dir = _locale_dir / lang
        if lang_dir.is_dir():
            for f in lang_dir.iterdir():
                if f.name.startswith("help_") and f.name.endswith(".md"):
                    topic = f.name[5:-3]  # strip "help_" and ".md"
                    topics.add(topic)
    return sorted(topics)
