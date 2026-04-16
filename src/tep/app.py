"""Main application: screen stack, main loop, key dispatch."""

import logging
import sys

from tep.commands import CommandRegistry, translate_layout
from tep.config import Config
from tep.display import (
    PAGE_SIZE,
    paginate,
    render_breadcrumb,
    render_command_prompt,
    screen_begin,
    screen_flush,
    writeln,
)
from tep.imap_client import ImapClient
from tep.input import (
    KEY_DOWN,
    KEY_END,
    KEY_ESCAPE,
    KEY_HOME,
    KEY_LEFT,
    KEY_PAGE_DOWN,
    KEY_PAGE_UP,
    KEY_ENTER,
    KEY_RIGHT,
    KEY_SPACE,
    KEY_UP,
    RawTerminal,
    read_key,
    read_line_raw,
    wait_for_key,
)
from tep.screens.attachment import TextViewScreen
from tep.screens.base import Action, Screen, ScreenResult
from tep.screens.reader import ReaderScreen
from tep.utils import clear_screen, dim, red, yellow

logger = logging.getLogger(__name__)

HELP_TEXT = """
Навигация (мгновенные клавиши):
  0-9         Выбор элемента списка
  j/↓/Space   Следующая страница / прокрутка вниз
  k/↑         Предыдущая страница / прокрутка вверх
  PgDn        +10 страниц
  PgUp        -10 страниц
  b/Home      Первая страница (begin)
  e/End       Последняя страница (end)
  →/n         Следующее письмо
  ←/p         Предыдущее письмо
  q/Escape    Назад / выход
  t           Главный экран (top)
  h           Эта справка

Действия (переход в режим команды с предзаполнением):
  d           delete — удалить (в списке: delete 1 3 5)
  r           reply — ответить
  a           reply-all — ответить всем
  f           forward — переслать
  x           export — сохранить (путь предзаполнен)
  c           compose — написать новое письмо
  m           move — переместить (в reader: сразу выбор папки)
  u           mark-unread — пометить непрочитанным (в reader: сразу, в списке: предзаполнение)
  i           mark-important — пометить важным (в reader: сразу, в списке: предзаполнение)
  s           search — серверный IMAP-поиск по тексту (быстро)
  g           grep — клиентский поиск по regex (отправитель, тема)

Режим команд (Enter → : → текст → Enter):
  reply-all / всем          Ответить всем
  move 1 3 5                Переместить несколько писем в папку
  copy 1 3 /1/Архив         Скопировать письма (как move, но без удаления исходных)
  mark-read 1 3 5           Пометить письма как прочитанные
  mark-unread 1 3 5         Пометить письма как непрочитанные
  mark-important 1 3        Пометить письма как важные (\\Flagged)
  mark-not-important 1 3    Снять отметку важного
  delete 1 3 5              Удалить несколько писем
  search текст              Серверный IMAP-поиск (быстро, по полному тексту письма)
  grep текст                Клиентский regex-поиск по отправителю и теме
  cd /1/Входящие            Перейти в папку (абсолютный путь начинается с /)
  cd ..  /  cd ../spam      Подняться на уровень / на уровень + перейти в spam
  cd /                      Главный экран (список аккаунтов)
  cd /0                     Новые письма со всех аккаунтов
  (Esc — отмена, ←→ курсор, Ctrl+←→ по словам, ↑↓ история)
""".strip()


class App:
    def __init__(self, config: Config, start_path: str | None = None):
        self.config = config
        self._start_path = start_path
        self.commands = CommandRegistry(config)
        self.connections: dict[int, ImapClient] = {}
        self._stack: list[Screen] = []
        self._new_mail_accounts: dict[int, str] = {}  # account_id -> change_type
        self._exit_requested = False
        self.connection_errors: dict[int, str] = {}  # account_id -> error message
        # Command history (persisted to ~/.cache/tep/history)
        from tep.line_editor import InputHistory
        from tep.config import get_cache_dir
        self._cmd_history = InputHistory(str(get_cache_dir() / "history"))
        # SQLite cache
        from tep.cache import Cache
        self.cache = Cache()
        self.cache.open()
        # IMAP IDLE watcher
        from tep.idle import IdleWatcher
        self._idle = IdleWatcher()

    def _connect_all(self):
        """Connect to all configured accounts. Per-account errors are stored
        in self.connection_errors and shown in the accounts screen."""
        if not hasattr(self, "connection_errors"):
            self.connection_errors: dict[int, str] = {}
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            if aid not in self.connections:
                if not acc.get("password"):
                    self.connection_errors[aid] = "пароль не указан"
                    logger.warning("No password for account %s", acc.get("name"))
                    continue
                client = ImapClient()
                err = client.connect(
                    acc["imap_server"], int(acc.get("imap_port", 993)),
                    acc["login"], acc["password"],
                )
                if err:
                    self.connection_errors[aid] = err
                    logger.error("Failed to connect to %s: %s", acc.get("name"), err)
                else:
                    self.connections[aid] = client
                    self.connection_errors.pop(aid, None)

    def _on_new_mail(self, account_id: int, change_type: str = "structure"):
        """Callback from IDLE watcher (runs in background thread).
        Only sets flags — actual work done in main thread on next iteration.
        change_type: 'structure' (new/deleted msgs) or 'flags' (read/unread/star)."""
        self._new_mail_accounts[account_id] = change_type

    def _disconnect_all(self):
        self._idle.stop()
        for client in self.connections.values():
            client.disconnect()
        self.connections.clear()
        self.cache.close()

    def _current_screen(self) -> Screen | None:
        return self._stack[-1] if self._stack else None

    def _push(self, screen: Screen):
        self._stack.append(screen)

    def _pop(self) -> Screen | None:
        if self._stack:
            popped = self._stack.pop()
            if popped.modified:
                # Propagate modified flag up the stack
                parent = self._current_screen()
                if parent:
                    parent.modified = True
                    # Full invalidate — UIDs may have changed (delete/move)
                    if hasattr(parent, "invalidate_full"):
                        parent.invalidate_full()
                    elif hasattr(parent, "invalidate"):
                        parent.invalidate()
            return popped
        return None

    def _handle_new_mail_notification(self):
        """Process pending IDLE notifications in main thread."""
        changes = dict(self._new_mail_accounts)
        self._new_mail_accounts.clear()

        for aid, change_type in changes.items():
            for screen in self._stack:
                if getattr(screen, "account_id", None) == aid:
                    if change_type == "structure" and hasattr(screen, "invalidate_full"):
                        screen.invalidate_full()
                    elif hasattr(screen, "invalidate"):
                        screen.invalidate()

        # Show notification only for structural changes (new/deleted messages)
        names = []
        for aid, change_type in changes.items():
            if change_type == "structure":
                acc = self.config.get_account(aid)
                if acc:
                    names.append(acc.get("name", "?"))
        if names:
            writeln(yellow(f"Новая почта: {', '.join(names)}"))

    def _invalidate_messages(self, account_id: int | None = None):
        """Invalidate message list caches in the stack (after delete/move/new mail)."""
        for screen in self._stack:
            if hasattr(screen, "invalidate"):
                if account_id is None or getattr(screen, "account_id", None) == account_id:
                    screen.invalidate()

    def _go_to_menu(self):
        """Pop all screens except the first one."""
        while len(self._stack) > 1:
            self._stack.pop()

    # Map of instant keys to command prefill strings
    _PREFILL_KEYS = {
        "delete": "delete ",
        "export": None,    # screen provides the prefill with path
        "reply": "reply ",
        "reply-all": "reply-all ",
        "forward": "forward ",
        "compose": "compose ",
        "grep": "grep ",
        "search": "search ",
        "move": None,    # reader: immediate picker, list: "move " prefill
        "mark-unread": None,   # reader: immediate, list: "mark-unread " prefill
        "mark-important": None,  # reader: immediate, list: "mark-important " prefill
        "verify": None,  # reader: immediate
    }

    # Sentinel: screen wants to handle the command immediately, no : mode
    _IMMEDIATE = object()

    def _get_command_prefill(self, key: str, screen: Screen):
        """Check if key should prefill command mode.
        Returns prefill string, _IMMEDIATE (screen handles it), or None (not a prefill key)."""
        cmd = self.commands.resolve_instant(key)
        if cmd not in self._PREFILL_KEYS:
            return None
        prefill = self._PREFILL_KEYS[cmd]
        if prefill is None:
            if hasattr(screen, "get_command_prefill"):
                prefill = screen.get_command_prefill(cmd)
                if prefill == "":
                    return self._IMMEDIATE
            else:
                prefill = cmd + " "
        return prefill

    def _enter_command_mode(self, screen: Screen, prefill: str):
        """Enter : command mode with optional prefill."""
        from tep.display import build_command_prompt
        sys.stdout.write("\r\033[K")
        sys.stdout.flush()
        prompt = build_command_prompt(screen.get_breadcrumb())
        cmd = read_line_raw(prompt, prefill, history=self._cmd_history)
        if not cmd:
            return

        # Parse command name and arguments
        parts = cmd.strip().split(None, 1)
        cmd_name = parts[0] if parts else ""
        cmd_args = parts[1] if len(parts) > 1 else ""

        resolved = self.commands.resolve_text(cmd_name)
        if not resolved:
            writeln(yellow(f"Неизвестная команда: {cmd_name}"))
            return

        # Navigation commands
        if resolved == "quit":
            if len(self._stack) <= 1:
                self._exit_requested = True
            else:
                self._pop()
            return
        if resolved == "top":
            self._go_to_menu()
            return
        if resolved == "help":
            clear_screen()
            writeln(HELP_TEXT)
            writeln("")
            writeln(dim("(нажмите любую клавишу)"))
            read_key()
            return

        # cd — navigate to path
        if resolved == "cd" and cmd_args:
            self._handle_cd(cmd_args)
            return

        # Compose — global if no args, delegated to screen if has args (e.g. compose 0)
        if resolved == "compose":
            if cmd_args:
                result = screen.handle_command(cmd)
                self._handle_result(result)
            else:
                self._handle_compose()
            return

        # Grep / search — delegate to screen, which knows the context
        if resolved in ("grep", "search"):
            result = screen.handle_command(cmd)
            self._handle_result(result)
            return

        # Pass full command string to screen
        result = screen.handle_command(cmd)
        self._handle_result(result)

    def _render_current(self):
        """Render current screen with breadcrumb. No flicker — buffered output."""
        screen = self._current_screen()
        if not screen:
            return
        screen_begin()
        try:
            screen.render()
        finally:
            screen_flush()
        render_breadcrumb(
            screen.get_breadcrumb(),
            getattr(screen, "page", 0),
            getattr(screen, "total_pages", 0),
        )

    def _handle_result(self, result: ScreenResult):
        """Process a screen result."""
        if result.action == Action.NONE:
            return
        if result.action == Action.QUIT:
            self._pop()
            if not self._stack:
                self._exit_requested = True
        elif result.action == Action.MENU:
            self._go_to_menu()
        elif result.action == Action.PUSH:
            self._push(result.screen)
        elif result.action == Action.REPLACE:
            self._pop()
            self._push(result.screen)
        elif result.action == Action.EXIT:
            self._exit_requested = True

    def _handle_navigation(self, key: str, screen: Screen) -> bool:
        """Handle navigation keys. Returns True if handled."""
        # Resolve through command registry (handles layout translation)
        cmd = self.commands.resolve_instant(key)

        # Also check raw special keys that aren't in INSTANT_KEYS
        if key in (KEY_DOWN, KEY_SPACE):
            cmd = "page_down"
        elif key == KEY_UP:
            cmd = "page_up"
        elif key == KEY_PAGE_DOWN:
            cmd = "page_jump_down"
        elif key == KEY_PAGE_UP:
            cmd = "page_jump_up"
        elif key == KEY_RIGHT:
            cmd = "next"
        elif key == KEY_LEFT:
            cmd = "prev"
        elif key == KEY_HOME:
            cmd = "begin"
        elif key == KEY_END:
            cmd = "end"
        elif key == KEY_ESCAPE:
            cmd = "quit"

        if not cmd:
            return False

        # Page down
        if cmd == "page_down":
            if hasattr(screen, "scroll_down"):
                screen.scroll_down()
                return True
            elif hasattr(screen, "page") and hasattr(screen, "total_pages"):
                if screen.page < screen.total_pages - 1:
                    screen.page += 1
                    return True
            return False

        # Page up
        if cmd == "page_up":
            if hasattr(screen, "scroll_up"):
                screen.scroll_up()
                return True
            elif hasattr(screen, "page") and hasattr(screen, "total_pages"):
                if screen.page > 0:
                    screen.page -= 1
                    return True
            return False

        # Page jump down (PgDn — 10 pages at a time)
        if cmd == "page_jump_down":
            if hasattr(screen, "scroll_down"):
                for _ in range(10):
                    screen.scroll_down()
                return True
            elif hasattr(screen, "page") and hasattr(screen, "total_pages"):
                screen.page = min(screen.page + 10, screen.total_pages - 1)
                return True
            return False

        # Page jump up (PgUp — 10 pages at a time)
        if cmd == "page_jump_up":
            if hasattr(screen, "scroll_up"):
                for _ in range(10):
                    screen.scroll_up()
                return True
            elif hasattr(screen, "page") and hasattr(screen, "total_pages"):
                screen.page = max(screen.page - 10, 0)
                return True
            return False

        # Begin (first page)
        if cmd == "begin":
            if hasattr(screen, "page"):
                screen.page = 0
                return True
            return False

        # End (last page)
        if cmd == "end":
            if hasattr(screen, "page") and hasattr(screen, "total_pages"):
                screen.page = screen.total_pages - 1
                return True
            return False

        # Next message
        if cmd == "next":
            if isinstance(screen, ReaderScreen):
                result = screen.go_next()
                self._handle_result(result)
                return True
            return False

        # Prev message
        if cmd == "prev":
            if isinstance(screen, ReaderScreen):
                result = screen.go_prev()
                self._handle_result(result)
                return True
            return False

        # Quit / back
        if cmd == "quit":
            if len(self._stack) <= 1:
                self._exit_requested = True
            else:
                self._pop()
            return True

        # Top (main menu)
        if cmd == "top":
            self._go_to_menu()
            return True

        # Help
        if cmd == "help":
            clear_screen()
            writeln(HELP_TEXT)
            writeln("")
            writeln(dim("(нажмите любую клавишу)"))
            read_key()
            return True

        return False

    def _handle_compose(self):
        """Handle compose from any context — find the active account."""
        from tep.services.compose import compose_interactive, send_message

        account_id = None
        for screen in reversed(self._stack):
            if hasattr(screen, "account_id"):
                account_id = screen.account_id
                break
        if account_id is None and self.config.accounts:
            account_id = self.config.accounts[0].get("id")
        if account_id is None:
            writeln(red("Нет настроенных аккаунтов"))
            return

        acc = self.config.get_account(account_id)
        if not acc:
            return

        gpg_key = acc.get("gpg_key", "")
        result = compose_interactive(self.config,
                                     signature=acc.get("signature", ""),
                                     gpg_key=gpg_key,
                                     gpg_sign_default=bool(gpg_key and acc.get("gpg_sign_all")),
                                     gpg_attach_key_default=bool(gpg_key and acc.get("gpg_attach_key")))
        if not result:
            return

        if result.get("draft"):
            from tep.services.compose import save_draft
            imap = self.connections.get(account_id)
            err = save_draft(acc, imap, result)
            if err:
                writeln(red(err))
            else:
                writeln("Сохранено в черновики.")
            return

        imap = self.connections.get(account_id)
        err = send_message(acc, imap, result["to"], result["cc"],
                         result["subject"], result["body"],
                         result.get("attachments"), result.get("bcc"),
                         result.get("priority", False),
                         result.get("read_receipt", False),
                         result.get("gpg_sign", False),
                         result.get("gpg_encrypt", False),
                         result.get("gpg_attach_key", False))
        if err:
            writeln(red(err))
        else:
            writeln("Отправлено!")

    def _handle_cd(self, path: str):
        """Navigate to path. Absolute paths start with /:
          cd /                — main screen
          cd /1               — account 1
          cd /1/Входящие      — folder of account 1
          cd /1/#12345        — message UID 12345
        Relative paths use ..:
          cd ..               — up one level
          cd ../spam          — up one, then enter 'spam'
        """
        path = path.strip()
        if not path:
            return

        # Absolute path
        if path.startswith("/"):
            self._go_to_menu()
            rest = path.lstrip("/")
            if rest:
                self._navigate_path_parts(rest.split("/"))
            return

        # Relative — must start with .. (one or more)
        parts = path.split("/")
        while parts and parts[0] == "..":
            if len(self._stack) > 1:
                self._pop()
            parts.pop(0)
        if parts:
            self._navigate_path_parts(parts)

    def _navigate_path_parts(self, parts: list[str]):
        """Push screens for each path component based on the current stack top."""
        from tep.screens.accounts import AccountsScreen
        from tep.screens.folders import FoldersScreen
        from tep.screens.messages import MessagesScreen, NewMessagesScreen

        for part in parts:
            part = part.strip()
            if not part:
                continue
            top = self._current_screen()
            if isinstance(top, AccountsScreen):
                if not self._push_account(part):
                    return
            elif isinstance(top, FoldersScreen):
                if not self._push_folder(top.account_id, part):
                    return
            elif isinstance(top, (MessagesScreen, NewMessagesScreen)):
                # Could push a reader screen by #UID — not implemented for cd
                return
            else:
                return

    def _push_account(self, name_or_idx: str) -> bool:
        """Push folders screen (or new-mail) for the named account. Returns True on success."""
        from tep.screens.folders import FoldersScreen
        from tep.screens.messages import NewMessagesScreen

        name_or_idx = name_or_idx.strip()
        # Numeric index
        try:
            acc_idx = int(name_or_idx)
        except ValueError:
            acc_idx = None
            for i, acc in enumerate(self.config.accounts):
                if acc.get("name", "").strip().lower() == name_or_idx.lower():
                    acc_idx = i + 1
                    break
            if acc_idx is None:
                return False

        if acc_idx == 0:
            self._push(NewMessagesScreen(self.config, self.connections))
            return True

        if acc_idx < 1 or acc_idx > len(self.config.accounts):
            return False

        acc = self.config.accounts[acc_idx - 1]
        self._push(FoldersScreen(self.config, self.connections,
                                 acc.get("id", 0), self.cache))
        return True

    def _push_folder(self, account_id: int, name_or_idx: str) -> bool:
        """Push messages screen for named folder of account. Returns True on success."""
        from tep.screens.messages import MessagesScreen

        client = self.connections.get(account_id)
        if not client:
            return False
        folders = client.get_folders()

        target = None
        # By index
        try:
            idx = int(name_or_idx)
            if 0 <= idx < len(folders):
                target = folders[idx]
        except ValueError:
            pass
        # By name (case-insensitive)
        if not target:
            lower = name_or_idx.lower()
            for f in folders:
                if f.name.strip().lower() == lower or f.raw_name.strip().lower() == lower:
                    target = f
                    break
        if not target:
            return False

        self._push(MessagesScreen(
            self.config, self.connections,
            account_id, target.raw_name, target.name,
            cache=self.cache,
        ))
        return True

    def _navigate_to_start_path(self):
        """Auto-navigate to start_path if provided. Path must be absolute (e.g. '/1/Входящие')."""
        if not self._start_path:
            return
        path = self._start_path.strip()
        if not path.startswith("/"):
            return
        rest = path.lstrip("/")
        if rest:
            self._navigate_path_parts(rest.split("/"))

    def run(self):
        """Main application loop."""
        from tep.screens.accounts import AccountsScreen

        self._connect_all()
        self._push(AccountsScreen(self.config, self.connections, self.cache,
                                  self.connection_errors))
        self._navigate_to_start_path()
        # IDLE started after first render to not block startup
        self._idle.start(self.config.accounts, self._on_new_mail)

        with RawTerminal():
            self._render_current()

            while True:
                try:
                    # Wait for keypress with timeout — allows checking IDLE notifications
                    if not wait_for_key(2.0):
                        # No keypress — check for background updates
                        if self._new_mail_accounts:
                            self._handle_new_mail_notification()
                            self._render_current()
                        continue

                    key = read_key()
                    screen = self._current_screen()
                    if not screen or self._exit_requested:
                        break

                    # Check for new mail notifications from IDLE
                    if self._new_mail_accounts:
                        self._handle_new_mail_notification()

                    # Action keys that prefill command line
                    prefill = self._get_command_prefill(key, screen)
                    if prefill is self._IMMEDIATE:
                        # Screen handles it directly (e.g. move in reader)
                        cmd_name = self.commands.resolve_instant(key)
                        result = screen.handle_command(cmd_name)
                        self._handle_result(result)
                        self._render_current()
                        continue
                    if prefill is not None or key == KEY_ENTER:
                        self._enter_command_mode(screen, prefill or "")
                        if self._exit_requested:
                            break
                        self._render_current()
                        continue

                    # Navigation and instant commands
                    if self._handle_navigation(key, screen):
                        if self._exit_requested:
                            break
                        self._render_current()
                        continue

                    # Digit selection
                    if key.isdigit():
                        result = screen.handle_key(key)
                        self._handle_result(result)
                        self._render_current()
                        continue

                except KeyboardInterrupt:
                    break
                except Exception as e:
                    logger.error("Error in main loop: %s", e, exc_info=True)
                    writeln(red(f"Ошибка: {e}"))
                    self._render_current()

        self._disconnect_all()
