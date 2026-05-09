"""Main application: screen stack, main loop, key dispatch."""

import logging
import sys

from tep.commands import CommandRegistry, translate_layout
from tep.config import Config
from tep.i18n import _, load_text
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
    KEY_CTRL_LEFT,
    KEY_CTRL_RIGHT,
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
from tep.screens.base import Action, Screen, ScreenResult
from tep.screens.reader import ReaderScreen
from tep.utils import clear_screen, dim, red, yellow

logger = logging.getLogger(__name__)

def _get_help_text(screen=None) -> str:
    help_id = getattr(screen, "help_id", "")
    if help_id:
        text = load_text(f"help_screen_{help_id}")
        if text:
            return text
    return load_text("help_screen")


class App:
    def __init__(self, config: Config, start_path: str | None = None):
        self.config = config
        self._start_path = start_path
        self.commands = CommandRegistry(config)
        self.connections: dict[int, ImapClient] = {}
        self._stack: list[Screen] = []
        self._new_mail_accounts: dict[int, str] = {}  # account_id -> change_type
        self._exit_requested = False
        self._pending_command = ""  # command continuation from picker
        self.connection_errors: dict[int, str] = {}  # account_id -> error message
        # Command history (persisted to ~/.cache/tep/history)
        from tep.input_history import InputHistory
        from tep.config import get_cache_dir
        self._cmd_history = InputHistory(str(get_cache_dir() / "history"))
        # SQLite cache
        from tep.cache import Cache
        self.cache = Cache()
        self.cache.open()
        # IMAP IDLE watcher
        from tep.idle import IdleWatcher
        self._idle = IdleWatcher()
        # Background fetch manager
        from tep import bg_fetch
        self.bg = bg_fetch.BgFetchManager()
        bg_fetch.instance = self.bg
        # Periodic sync timer
        import time as _time
        self._last_sync_time: float = 0
        self._sync_interval: float = 60  # seconds
        # Cache prune timer
        self._last_prune_time: float = 0
        self._prune_interval: float = 3600  # every hour

    def _start_connections(self):
        """Start connecting to all accounts in background threads."""
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            if aid in self.connections:
                continue
            if acc.get("auth_method") != "oauth2" and not acc.get("password"):
                self.connection_errors[aid] = _("password not set")
                continue
            if acc.get("auth_method") == "oauth2" and not acc.get("oauth2_token_cmd"):
                self.connection_errors[aid] = _("OAuth2 token command not set")
                continue
            key = ("connect", aid)
            self.bg.submit(key, self._connect_one, acc)

    def _connect_one(self, acc: dict) -> dict:
        """Connect to one account (runs in background thread)."""
        aid = acc.get("id", 0)
        client = ImapClient()
        err = client.connect(
            acc["imap_server"], int(acc.get("imap_port", 993)),
            acc["login"], acc["password"],
            auth_method=acc.get("auth_method", "password"),
            oauth2_token_cmd=acc.get("oauth2_token_cmd", ""),
        )
        return {"account_id": aid, "client": client if not err else None,
                "error": err, "name": acc.get("name", "?")}

    def _handle_bg_results(self):
        """Process completed background tasks."""
        items = self.bg.poll()
        if not items:
            return False
        changed = False
        for key, result, error in items:
            if key[0] == "connect":
                self._on_connect_done(result, error)
                changed = True
            elif key[0] == "sync":
                if not error and result:
                    self._on_sync_done(result)
                changed = True
            else:
                # Notify screens about completed fetch tasks
                changed |= self._deliver_to_screen(key, result, error)
        return changed

    def _on_connect_done(self, result, error):
        """Handle completed connection task."""
        if error or not result:
            return
        aid = result["account_id"]
        client = result["client"]
        err = result["error"]
        if err or not client:
            self.connection_errors[aid] = err or _("unknown error")
            logger.error("Failed to connect to %s: %s", result["name"], err)
        else:
            self.connections[aid] = client
            self.connection_errors.pop(aid, None)
            # Start IDLE for this account
            acc = self.config.get_account(aid)
            if acc:
                self._idle.start_one(acc, self._on_new_mail)
            # Proactive sync in daemon thread (doesn't block worker pool)
            import threading as _t
            _t.Thread(target=self._sync_one_thread, args=(aid, acc),
                      daemon=True).start()
            # Invalidate screens that were waiting for this connection
            for screen in self._stack:
                if getattr(screen, "account_id", None) == aid:
                    if hasattr(screen, "invalidate_full"):
                        screen.invalidate_full()
                    elif hasattr(screen, "invalidate"):
                        screen.invalidate()
                # AccountsScreen shows all accounts
                if hasattr(screen, "_unseen_counts"):
                    if hasattr(screen, "invalidate"):
                        screen.invalidate()

    def _sync_one_thread(self, aid, acc):
        """Sync single account in daemon thread (not pool)."""
        try:
            result = self._sync_account_bg(aid, acc)
            if result:
                with self.bg._lock:
                    self.bg._completed.append((("sync", aid), result, None))
                try:
                    import os as _os
                    _os.write(self.bg._notify_w, b"\x01")
                except (BlockingIOError, OSError):
                    pass
        except Exception as e:
            logger.error("sync %d failed: %s", aid, e)

    def _sync_all_thread(self):
        """Sync all accounts in a dedicated daemon thread (not pool)."""
        try:
            for acc in self.config.accounts:
                aid = acc.get("id", 0)
                if aid not in self.connections:
                    continue
                if acc.get("auth_method") == "oauth2":
                    if not acc.get("oauth2_token_cmd"):
                        continue
                elif not acc.get("password"):
                    continue
                result = self._sync_account_bg(aid, acc)
                if result:
                    # Store result for main thread to pick up
                    with self.bg._lock:
                        self.bg._completed.append(
                            (("sync", aid), result, None))
                    # Wake main loop
                    try:
                        import os as _os
                        _os.write(self.bg._notify_w, b"\x01")
                    except (BlockingIOError, OSError):
                        pass
        except Exception as e:
            logger.error("sync_all failed: %s", e)
        finally:
            self._sync_running = False

    def _sync_account_bg(self, aid, acc):
        """Runs in background thread with its own IMAP connection."""
        client = ImapClient()
        err = client.connect(
            acc["imap_server"], int(acc.get("imap_port", 993)),
            acc["login"], acc["password"],
            auth_method=acc.get("auth_method", "password"),
            oauth2_token_cmd=acc.get("oauth2_token_cmd", ""),
        )
        if err:
            logger.error("sync connect failed for %s: %s", acc.get("name"), err)
            return None
        try:
            # Refresh folders
            folders = client.get_folders()
            client.refresh_folder_counts(folders)

            # Find INBOX
            inbox_uids = []
            inbox_headers = []
            inbox_raw = None
            for f in folders:
                if f.raw_name.upper() == "INBOX" or f.name.upper() in (
                        "INBOX", _("INBOX").upper()):
                    inbox_raw = f.raw_name
                    break
            if inbox_raw:
                inbox_uids = client.get_message_uids(inbox_raw)
                from tep.display import PAGE_SIZE
                page_uids = inbox_uids[:PAGE_SIZE]
                if page_uids:
                    inbox_headers = client.fetch_headers(inbox_raw, page_uids)
                    if self.config.message_list_preview and self.config.prefetch:
                        extra = client.fetch_extra_info(
                            inbox_raw, page_uids, with_preview=True)
                        for m in inbox_headers:
                            info = extra.get(m.uid, {})
                            m.has_attachments = info.get("has_attachments", False)
                            m.preview = info.get("preview", "")
                            if info.get("high_priority"):
                                m.flagged = True

            # Prefetch: load unseen messages for /0 screen
            unseen_headers = []
            if self.config.prefetch and inbox_raw:
                try:
                    unseen_uids = client.search_unseen(inbox_raw)
                    if unseen_uids:
                        unseen_headers = client.fetch_headers(
                            inbox_raw, unseen_uids)
                        if self.config.message_list_preview:
                            extra = client.fetch_extra_info(
                                inbox_raw, unseen_uids, with_preview=True)
                            for m in unseen_headers:
                                info = extra.get(m.uid, {})
                                m.has_attachments = info.get(
                                    "has_attachments", False)
                                m.preview = info.get("preview", "")
                                if info.get("high_priority"):
                                    m.flagged = True
                except Exception:
                    pass

            return {
                "account_id": aid,
                "folders": folders,
                "inbox_raw": inbox_raw,
                "inbox_uids": inbox_uids,
                "inbox_headers": inbox_headers,
                "unseen_headers": unseen_headers,
            }
        except Exception as e:
            logger.error("sync failed for %s: %s", acc.get("name"), e)
            return None
        finally:
            client.disconnect()

    def _on_sync_done(self, result):
        """Process completed account sync."""
        if not result:
            return
        aid = result["account_id"]
        folders = result["folders"]
        inbox_raw = result["inbox_raw"]
        inbox_uids = result["inbox_uids"]
        inbox_headers = result["inbox_headers"]

        # Update folders cache
        if folders and self.cache:
            self.cache.set_folders(aid, [
                {"name": f.name, "raw_name": f.raw_name,
                 "unseen": f.unseen, "total": f.total}
                for f in folders
            ])

        # Update INBOX UIDs cache
        if inbox_raw and inbox_uids and self.cache:
            self.cache.set_folder_uids(aid, inbox_raw, inbox_uids)

        # Update INBOX headers cache
        if inbox_raw and inbox_headers and self.cache:
            from tep.cache import _crypto_params
            salt, enc = _crypto_params(self.config)
            self.cache.set_messages(aid, inbox_raw, [
                {"uid": m.uid, "sender": m.sender, "subject": m.subject,
                 "date": m.date, "unread": m.unread,
                 "flagged": m.flagged, "has_attachments": getattr(m, "has_attachments", False),
                 "size": m.size, "preview": getattr(m, "preview", "")}
                for m in inbox_headers
            ], salt=salt, encrypt=enc)
            # Collect contacts
            from tep.cache import extract_addresses
            addrs = extract_addresses(*(m.sender for m in inbox_headers))
            if addrs:
                self.cache.add_contacts(addrs)

        # Cache prefetched unseen headers (for /0 new messages screen)
        unseen_headers = result.get("unseen_headers", [])
        if inbox_raw and unseen_headers and self.cache:
            from tep.cache import _crypto_params
            salt, enc = _crypto_params(self.config)
            self.cache.set_messages(aid, inbox_raw, [
                {"uid": m.uid, "sender": m.sender, "subject": m.subject,
                 "date": m.date, "unread": m.unread,
                 "flagged": m.flagged,
                 "has_attachments": getattr(m, "has_attachments", False),
                 "size": m.size, "preview": getattr(m, "preview", "")}
                for m in unseen_headers
            ], salt=salt, encrypt=enc)

        # Invalidate visible screens (light — keep UIDs, just refresh page)
        for screen in self._stack:
            if hasattr(screen, "invalidate"):
                screen.invalidate()

    def _periodic_sync(self):
        """Start sync for all connected accounts if interval elapsed."""
        import time as _time
        now = _time.time()
        if now - self._last_sync_time < self._sync_interval:
            return
        self._last_sync_time = now
        if getattr(self, "_sync_running", False):
            return
        self._sync_running = True
        import threading
        t = threading.Thread(target=self._sync_all_thread, daemon=True)
        t.start()

    def _periodic_prune(self):
        """Prune cache in background if over size limit."""
        import time as _time
        now = _time.time()
        if now - self._last_prune_time < self._prune_interval:
            return
        self._last_prune_time = now
        max_mb = self.config.cache_max_mb
        if max_mb <= 0:
            return
        if getattr(self, "_prune_running", False):
            return
        self._prune_running = True
        import threading as _t
        _t.Thread(target=self._prune_thread, args=(max_mb,), daemon=True).start()

    def _prune_thread(self, max_mb: int):
        """Run cache prune in dedicated daemon thread."""
        try:
            from tep.cache import Cache
            cache = Cache()
            cache.open()
            cache.prune(max_mb * 1024 * 1024)
            cache.close()
        except Exception:
            pass
        finally:
            self._prune_running = False

    def _deliver_to_screen(self, key, result, error) -> bool:
        """Deliver a background task result to the screen that requested it."""
        screen = self._current_screen()
        if not screen or not hasattr(screen, "on_bg_result"):
            return False
        return screen.on_bg_result(key, result, error)

    def _on_new_mail(self, account_id: int, change_type: str = "structure"):
        """Callback from IDLE watcher (runs in background thread).
        Only sets flags — actual work done in main thread on next iteration.
        change_type: 'structure' (new/deleted msgs) or 'flags' (read/unread/star)."""
        self._new_mail_accounts[account_id] = change_type

    def _disconnect_all(self):
        self.bg.shutdown()
        self._idle.stop()
        for client in self.connections.values():
            client.disconnect()
        self.connections.clear()
        self.cache.close()
        # Clear screen, restore cursor and terminal title before force exit
        import os as _os
        from tep.input import show_cursor
        sys.stdout.write("\033]0;\007\033[2J\033[H")  # reset title + clear screen
        show_cursor()
        sys.stdout.flush()
        # Force exit — bg threads may be stuck in IMAP socket I/O
        _os._exit(0)

    def _current_screen(self) -> Screen | None:
        return self._stack[-1] if self._stack else None

    def _push(self, screen: Screen):
        self._stack.append(screen)

    def _pop(self) -> Screen | None:
        if self._stack:
            popped = self._stack.pop()
            # Check for command continuation (from folder pickers)
            continuation = getattr(popped, "_command_continuation", "")
            if continuation:
                self._pending_command = continuation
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
            writeln(yellow(_("New mail: {names}").format(names=", ".join(names))))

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
        "linked": None,  # reader: immediate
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
        # Move up to blank separator, clear it and prompt line, re-add separator
        sys.stdout.write("\033[A\r\033[J\033[K\r\n")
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
            writeln(yellow(_("Unknown command: {cmd}").format(cmd=cmd_name)))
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
        # Pass to screen (unified command system handles everything)
        result = screen.handle_command(cmd)

        # Check for special data in result
        if result and isinstance(getattr(result, "data", None), dict):
            cd_path = result.data.get("cd")
            if cd_path:
                self._handle_cd(cd_path)
                return
            help_text = result.data.get("help_text")
            if help_text:
                self._show_help(help_text)
                return

        self._handle_result(result)

    def _render_current(self):
        """Render current screen with breadcrumb. No flicker — buffered output."""
        screen = self._current_screen()
        if not screen:
            return
        # Check for pending command continuation (from folder picker)
        if self._pending_command:
            cmd = self._pending_command
            self._pending_command = ""
            self._enter_command_mode(screen, cmd)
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
            screen.get_loading_progress(),
        )
        self._update_terminal_title(screen)

    def _update_terminal_title(self, screen):
        """Update terminal window title based on current state."""
        from tep.display import set_terminal_title

        # Count total unseen across all accounts
        total_unseen = 0
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            if self.cache:
                cached_folders = self.cache.get_folders(aid)
                if cached_folders:
                    for folder in cached_folders:
                        if folder.get("raw_name", "").upper() == "INBOX":
                            total_unseen += folder.get("unseen", 0)
                            break

        crumbs = screen.get_breadcrumb()
        # Build title: path (shallow — max 2 levels)
        path = "/" + "/".join(crumbs[:2]) if crumbs else ""

        if total_unseen > 0:
            set_terminal_title(f"tep ({total_unseen}) {path}")
        elif path:
            set_terminal_title(f"tep {path}")
        else:
            set_terminal_title("tep")

    def _refresh_spinner(self):
        """Update just the breadcrumb/spinner line without full screen re-render."""
        screen = self._current_screen()
        if not screen:
            return
        # Move up to blank separator line, clear it and the prompt line below
        sys.stdout.write("\033[A\r\033[J")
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

    def _show_help(self, text: str = ""):
        """Show help text in full screen. Single implementation for h key and :help."""
        import os, time
        from tep.input import _has_byte
        if not text:
            screen = self._stack[-1] if self._stack else None
            text = _get_help_text(screen)
        self.bg.drain_notify()
        clear_screen()
        from tep.utils import render_markdown
        rendered = render_markdown(text or _("No help available."))
        for line in rendered.splitlines():
            writeln(line)
        writeln("")
        writeln(dim(_("(press any key)")))
        # Drain autorepeat and bg pipe
        time.sleep(0.2)
        while _has_byte(0):
            os.read(0, 64)
        self.bg.drain_notify()
        # Wait for a fresh keypress
        while not _has_byte(2.0):
            self.bg.drain_notify()
        os.read(0, 16)

    def _handle_navigation(self, key: str, screen: Screen) -> bool:
        """Handle navigation keys. Returns True if handled."""
        # Resolve through command registry (handles layout translation)
        cmd = self.commands.resolve_instant(key)

        # Also check raw special keys that aren't in INSTANT_KEYS
        if key in (KEY_DOWN, KEY_SPACE):
            cmd = "page_down"
        elif key == KEY_UP:
            cmd = "page_up"
        elif key == KEY_PAGE_DOWN or key == "\x0a":
            cmd = "page_jump_down"  # PgDn or Ctrl+J
        elif key == KEY_PAGE_UP or key == "\x0b":
            cmd = "page_jump_up"    # PgUp or Ctrl+K
        elif key == KEY_CTRL_RIGHT:
            cmd = "page_right"
        elif key == KEY_CTRL_LEFT:
            cmd = "page_left"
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

        # Scroll / page down (j, Down, Space)
        if cmd == "page_down":
            if hasattr(screen, "scroll_down"):
                screen.scroll_down()
                return True
            elif hasattr(screen, "page") and hasattr(screen, "total_pages"):
                if screen.page < screen.total_pages - 1:
                    screen.page += 1
                    return True
            return False

        # Scroll / page up (k, Up)
        if cmd == "page_up":
            if hasattr(screen, "scroll_up"):
                screen.scroll_up()
                return True
            elif hasattr(screen, "page") and hasattr(screen, "total_pages"):
                if screen.page > 0:
                    screen.page -= 1
                    return True
            return False

        # Page jump down (PgDn)
        if cmd == "page_jump_down":
            if hasattr(screen, "page_down"):
                screen.page_down()
                return True
            elif hasattr(screen, "page") and hasattr(screen, "total_pages"):
                screen.page = min(screen.page + 10, screen.total_pages - 1)
                return True
            return False

        # Page jump up (PgUp)
        if cmd == "page_jump_up":
            if hasattr(screen, "page_up"):
                screen.page_up()
                return True
            elif hasattr(screen, "page") and hasattr(screen, "total_pages"):
                screen.page = max(screen.page - 10, 0)
                return True
            return False

        # Page scroll right (Ctrl+Right)
        if cmd == "page_right":
            if hasattr(screen, "page_right"):
                screen.page_right()
                return True
            return False

        # Page scroll left (Ctrl+Left)
        if cmd == "page_left":
            if hasattr(screen, "page_left"):
                screen.page_left()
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

        # Scroll right (arrow key)
        if cmd == "next":
            if hasattr(screen, "scroll_right"):
                screen.scroll_right()
                return True
            return False

        # Scroll left (arrow key)
        if cmd == "prev":
            if hasattr(screen, "scroll_left"):
                screen.scroll_left()
                return True
            return False

        # Next message (n key)
        if cmd == "next_msg":
            if isinstance(screen, ReaderScreen):
                result = screen.go_next()
                self._handle_result(result)
                return True
            return False

        # Prev message (p key)
        if cmd == "prev_msg":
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

        # Help — handled directly in main loop via _show_help()
        if cmd == "help":
            self._show_help()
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
            writeln(red(_("No configured accounts")))
            return

        acc = self.config.get_account(account_id)
        if not acc:
            return

        from tep.screens._helpers import gpg_defaults, send_from_result, handle_send_result
        gpg_key, gpg_sign, gpg_attach = gpg_defaults(acc)
        result = compose_interactive(self.config,
                                     signature=acc.get("signature", ""),
                                     gpg_key=gpg_key,
                                     gpg_sign_default=gpg_sign,
                                     gpg_attach_key_default=gpg_attach)
        if not result:
            return

        if result.get("draft"):
            from tep.services.compose import save_draft
            imap = self.connections.get(account_id)
            err = save_draft(acc, imap, result)
            if err:
                writeln(red(err))
            else:
                writeln(_("Saved to drafts."))
            return

        imap = self.connections.get(account_id)
        err = send_from_result(acc, imap, result, config=self.config)
        handle_send_result(err)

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
        from tep.screens.messages import MessagesScreen
        from tep.screens.new_messages import NewMessagesScreen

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
        from tep.screens.new_messages import NewMessagesScreen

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

        # Push screens FIRST (from cache), then start connections in background
        self._push(AccountsScreen(self.config, self.connections, self.cache,
                                  self.connection_errors))
        self._navigate_to_start_path()
        self._start_connections()

        with RawTerminal():
            self._render_current()

            while True:
                try:
                    # Wait for keypress with timeout — also wakes on bg task completion
                    # Shorter timeout when bg tasks pending (spinner animation)
                    timeout = 1.0 if self.bg.pending_count() > 0 else 2.0
                    if not wait_for_key(timeout, extra_fds=[self.bg.notify_fd]):
                        # No keypress — check for background updates
                        self.bg.drain_notify()
                        self._periodic_sync()
                        self._periodic_prune()
                        changed = self._handle_bg_results()
                        if self._new_mail_accounts:
                            self._handle_new_mail_notification()
                            changed = True
                        if changed:
                            self._render_current()
                        else:
                            screen = self._current_screen()
                            if screen and getattr(screen, "_linked_searching", False):
                                self._render_current()
                            elif self.bg.pending_count() > 0:
                                self._refresh_spinner()
                        continue

                    # Process bg results and drain notify pipe
                    self.bg.drain_notify()
                    self._handle_bg_results()

                    # Check if it was just a bg wake-up, not a real keypress
                    from tep.input import _has_byte
                    if not _has_byte(0):
                        # No keypress — just re-render if bg changed something
                        self._render_current()
                        continue

                    key = read_key()
                    screen = self._current_screen()
                    if not screen or self._exit_requested:
                        break

                    # Check for new mail notifications from IDLE
                    if self._new_mail_accounts:
                        self._handle_new_mail_notification()

                    # Help — must be before prefill check
                    if self.commands.resolve_instant(key) == "help":
                        self._show_help()
                        self._render_current()
                        continue

                    # Action keys that prefill command line
                    prefill = self._get_command_prefill(key, screen)
                    if prefill is self._IMMEDIATE:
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
                        sys.stdout.write("\r\n")
                        result = screen.handle_key(key)
                        self._handle_result(result)
                        self._render_current()
                        continue

                except KeyboardInterrupt:
                    break
                except Exception as e:
                    logger.error("Error in main loop: %s", e, exc_info=True)
                    writeln(red(_("Error: {e}").format(e=e)))
                    self._render_current()

        self._disconnect_all()
