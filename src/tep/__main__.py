"""Entry point for tep email client."""

import logging
import sys

from tep import __version__
from tep.config import Config, get_cache_dir
from tep.i18n import _, load_text

# CLI commands that trigger non-interactive mode
CLI_COMMANDS = {
    "ls", "cat", "rm", "mv", "cp", "export", "grep", "search",
    "mark-read", "mr",
    "mark-unread", "mur",
    "mark-important", "mi",
    "mark-not-important", "mni",
    "discover",
    "contacts-export", "contacts-import", "contacts-search", "contacts-clear",
    "mkdir",
    "help", "version", "cache",
}


def setup_logging():
    log_dir = get_cache_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "error.log"
    logging.basicConfig(
        filename=str(log_file),
        level=logging.ERROR,
        format="%(asctime)s %(name)s %(levelname)s: %(message)s",
    )


def main():
    setup_logging()

    args = sys.argv[1:]

    # Extract global options before command
    fmt = "json"
    no_locale = False
    remaining = []
    i = 0
    while i < len(args):
        if args[i] in ("--format", "-f") and i + 1 < len(args):
            fmt = args[i + 1]
            i += 2
        elif args[i] == "--no-locale":
            no_locale = True
            i += 1
        else:
            remaining.append(args[i])
            i += 1

    # Init i18n: --no-locale forces English, otherwise config.language or auto
    from tep.i18n import init as i18n_init
    if no_locale:
        i18n_init("en")
    else:
        lang = None
        try:
            import json as _json
            from tep.config import get_config_dir
            cfg_path = get_config_dir() / "settings.json"
            if cfg_path.exists():
                with open(cfg_path, "r", encoding="utf-8") as f:
                    lang = _json.load(f).get("language") or None
        except Exception:
            pass
        i18n_init(lang)

    if not remaining:
        return _interactive(None)

    if remaining[0] in ("--version", "version"):
        print(f"tep {__version__}")
        return 0

    if remaining[0] in ("--help", "-h"):
        _print_help()
        return 0

    if remaining[0] == "help":
        return _cli_help(remaining[1:])

    if remaining[0] in CLI_COMMANDS:
        return _cli(remaining, fmt)

    if remaining[0] == "preview":
        from tep.cli.preview import run as preview_run
        return preview_run(remaining[1:])

    if remaining[0] == "oauth":
        from tep.oauth2 import main as oauth_main
        return oauth_main(remaining[1:])

    # Not a CLI command — treat as path for interactive mode: tep /1, tep /1/Входящие
    if remaining[0].startswith("/"):
        return _interactive(remaining[0])

    _print_help()
    return 1


def _interactive(start_path: str | None = None):
    """Launch interactive TUI mode. Optional start_path: '1', '1/Входящие', '0'."""
    config = Config()
    existed = config.load()
    if not existed:
        config.save()

    if not config.accounts:
        print(_("No configured accounts."))
        print(_("Run tep and go to settings to create an account."))

    from tep.app import App
    app = App(config, start_path=start_path)
    try:
        app.run()
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\r\n")
        sys.stdout.flush()
    return 0


def _cli(args, fmt="text"):
    """Run a single CLI command."""
    if args and args[0] == "discover":
        from tep.cli.discover import run as run_discover
        return run_discover(args[1:], fmt)

    if args and args[0].startswith("contacts-"):
        from tep.cli.contacts import run as run_contacts
        return run_contacts(args[0], args[1:], fmt)

    if args and args[0] == "cache":
        from tep.cli.cache import run as run_cache
        return run_cache(args[1:], fmt)

    config = Config()
    if not config.load():
        print(_("No settings. Run tep first to configure accounts."), file=sys.stderr)
        return 1
    if not config.accounts:
        print(_("No configured accounts."), file=sys.stderr)
        return 1

    from tep.cli import run_cli
    return run_cli(args, config, fmt)



def _print_help():
    from tep.utils import render_markdown
    text = load_text("usage").format(version=__version__)
    print(render_markdown(text))


def _cli_help(args: list[str]) -> int:
    """CLI help command: tep help [topic]"""
    from tep.utils import render_markdown
    if not args:
        _print_help()
        return 0
    topic = args[0]
    if topic == "topics":
        from tep.i18n import list_help_topics
        topics = list_help_topics()
        if topics:
            print(_("Available help topics:"))
            for t in topics:
                print(f"  tep help {t}")
        else:
            print(_("No help topics available."))
        return 0
    text = load_text(f"help_{topic}")
    if not text:
        print(_("Unknown topic: {topic}").format(topic=topic), file=sys.stderr)
        print(_("Type 'help topics' for available topics."), file=sys.stderr)
        return 1
    print(render_markdown(text))
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
