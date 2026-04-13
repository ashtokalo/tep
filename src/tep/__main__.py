"""Entry point for tep email client."""

import logging
import sys

from tep import __version__
from tep.config import Config, get_cache_dir

# CLI commands that trigger non-interactive mode
CLI_COMMANDS = {"ls", "cat", "rm", "mv", "cp", "export", "grep"}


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

    # Extract global options before command (json is default for CLI)
    fmt = "json"
    remaining = []
    i = 0
    while i < len(args):
        if args[i] in ("--format", "-f") and i + 1 < len(args):
            fmt = args[i + 1]
            i += 2
        else:
            remaining.append(args[i])
            i += 1

    if not remaining:
        return _interactive(None)

    if remaining[0] == "--version":
        print(f"tep {__version__}")
        return 0

    if remaining[0] in ("--help", "-h"):
        _print_help()
        return 0

    if remaining[0] in CLI_COMMANDS:
        return _cli(remaining, fmt)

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
        print("Нет настроенных аккаунтов.")
        print("Запустите tep и зайдите в настройки для создания аккаунта.")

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
    config = Config()
    if not config.load():
        print("Нет настроек. Сначала запустите tep для настройки аккаунтов.", file=sys.stderr)
        return 1
    if not config.accounts:
        print("Нет настроенных аккаунтов.", file=sys.stderr)
        return 1

    from tep.cli import run_cli
    return run_cli(args, config, fmt)


def _print_help():
    print(f"""tep {__version__} — TUI email client

Интерактивный режим (пути начинаются с /):
  tep                        запуск TUI
  tep /1                     сразу войти в аккаунт 1
  tep /1/Входящие            сразу войти во Входящие аккаунта 1
  tep /0                     сразу к новым письмам

Командная строка (# — IMAP UID письма; путь всегда с /):
  tep ls                        список аккаунтов
  tep ls /1                     список папок аккаунта 1
  tep ls /1/Входящие            список писем в папке
  tep ls /0                     новые письма со всех аккаунтов
  tep cat /1/#12345             показать письмо по UID
  tep cat /1/Входящие/0         показать первое письмо на странице
  tep rm /1/#12345 [...]        удалить письма по UID
  tep mv /1/#12345 /1/Архив     переместить письмо в папку
  tep cp /1/#12345 /1/Архив     скопировать письмо в папку
  tep export /1/#12345 [имя]    сохранить письмо как .eml
  tep export /1/#12345/* [путь] сохранить все вложения
  tep export /1/#12345/*.pdf .  сохранить вложения по маске
  tep grep "текст"              поиск по всем аккаунтам
  tep grep "текст" /1           поиск в аккаунте 1 (все папки)
  tep grep "текст" /1/Входящие  поиск в конкретной папке

Глобальные опции:
  -f, --format json|text    формат вывода (по умолчанию json)
  --version                 версия
  --help                    эта справка

Опции команд:
  --page N                  номер страницы (по умолчанию 1)
  --page-size N             размер страницы (по умолчанию 10)""")


if __name__ == "__main__":
    sys.exit(main() or 0)
