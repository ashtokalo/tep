"""Entry point for tep email client."""

import argparse
import logging
import sys

from tep import __version__
from tep.config import Config, get_cache_dir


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
    parser = argparse.ArgumentParser(
        prog="tep",
        description="TUI email client with dialog-based interface",
    )
    parser.add_argument("--version", action="version", version=f"tep {__version__}")
    parser.add_argument("--account", type=int, default=None,
                        help="Open account N directly")
    args = parser.parse_args()

    setup_logging()

    config = Config()
    existed = config.load()

    if not existed:
        config.save()

    if not config.accounts:
        print("Нет настроенных аккаунтов.")
        print("Запустите tep и зайдите в настройки для создания аккаунта.")
        # Still launch the app — user can go to settings

    from tep.app import App
    app = App(config)

    try:
        app.run()
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\r\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
