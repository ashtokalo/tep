"""Centralized color theme for the TUI.

All colors are defined here as ANSI escape code strings.
Uses 256-color palette (codes 16-255) for fixed colors that don't depend
on terminal theme. Codes 0-15 are avoided as they vary per terminal theme.

Usage:
    from tep.theme import theme as T
    _out(f"{T.list_subject} text {T.reset}")
"""

from tep.utils import _no_color


def _fg(n: int) -> str:
    return f"\033[38;5;{n}m"


def _bg(n: int) -> str:
    return f"\033[48;5;{n}m"


def _style(code: str) -> str:
    return f"\033[{code}m"


class Theme:
    """Color theme with logical names for all UI elements."""

    reset = "\033[0m"

    # --- Styles ---
    bold = "\033[1m"
    dim = "\033[2m"
    italic = "\033[3m"
    underline = "\033[4m"
    no_italic = "\033[23m"

    # --- Semantic colors (foreground only) ---
    error = _fg(160)          # red — errors, failed operations
    success = _fg(34)         # green — success messages, confirmations
    warning = _fg(178)        # yellow — warnings, important flags
    accent = _fg(37)          # cyan — unread, active elements, links
    muted = _fg(245)          # grey — secondary info, disabled, hints
    text = _fg(235)           # dark — primary text

    # --- List: zebra stripe backgrounds ---
    list_bg_even = _bg(255) + _fg(235)     # white bg, dark text
    list_bg_odd = _bg(253) + _fg(235)      # light grey bg, dark text
    list_dim_even = _bg(255) + _fg(245)    # white bg, grey text (date/sender)
    list_dim_odd = _bg(253) + _fg(245)     # grey bg, grey text
    list_preview_even = _bg(255) + _fg(240)  # white bg, mid-grey (preview)
    list_preview_odd = _bg(253) + _fg(240)   # grey bg, mid-grey

    # --- List: borders ---
    border_top = _fg(248)     # ▁ line above list
    border_bottom = _fg(248)  # ▔ line below list
    border = _fg(245)         # general border/separator

    # --- Reader: body area ---
    reader_body = _bg(255) + _fg(235)  # body text on white bg

    # --- Header: envelope icon ---
    envelope_frame = "\033[34;47m"   # blue on white
    envelope_flap = "\033[31;47m"    # red on white

    # --- Breadcrumb / prompt ---
    prompt_marker = _fg(37)          # cyan — ? and ❯
    spinner = _fg(178)               # yellow — activity spinner


# Singleton — if NO_COLOR, all values become empty strings
theme = Theme()

if _no_color:
    for attr in dir(theme):
        if not attr.startswith("_"):
            setattr(theme, attr, "")
