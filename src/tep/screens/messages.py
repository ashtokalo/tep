"""Message list screens: folder messages, new messages, search results."""

import logging
import math
import re
import time

from tep.config import Config
from tep.display import (
    PAGE_SIZE,
    format_message_row,
    render_hint,
    render_message_list,
    render_status,
    writeln,
)
from tep.imap_client import ImapClient, MessageInfo
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, red, yellow

logger = logging.getLogger(__name__)


class MessagesScreen(Screen):
    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int, folder_raw: str, folder_name: str,
                 cache=None):
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folder_raw = folder_raw
        self.folder_name = folder_name
        self.cache = cache
        self.page = 0
        self.total_pages = 0
        self._all_uids: list = []  # all UIDs, newest first
        self._uids_loaded = False  # True after first _load_uids call
        self._page_messages: list[MessageInfo] = []  # current page only
        self._cached_page: int = -1  # which page is cached
        self._page_loaded_at: float = 0  # timestamp of last page fetch
        self._account_name = ""

        acc = config.get_account(account_id)
        if acc:
            self._account_name = acc.get("name", acc.get("login", "?"))

    def _get_client(self) -> ImapClient | None:
        if self.account_id in self.connections:
            return self.connections[self.account_id]
        return None

    def get_breadcrumb(self) -> list[str]:
        return [self._account_name, self.folder_name]

    def _load_uids(self):
        """Load UIDs from cache first, then start background IMAP refresh."""
        self._uids_loaded = True

        # Try cached UIDs
        if self.cache:
            cached_uids = self.cache.get_folder_uids(
                self.account_id, self.folder_raw)
            if cached_uids:
                self._all_uids = cached_uids
                self.total_pages = max(1, math.ceil(
                    len(self._all_uids) / PAGE_SIZE))

        # Always start background refresh for fresh UIDs
        self._start_bg_uid_fetch()

    def _start_bg_uid_fetch(self):
        """Fetch UIDs from IMAP in background."""
        client = self._get_client()
        if not client:
            return
        from tep.bg_fetch import instance as bg
        if not bg:
            return
        key = ("uids", self.account_id, self.folder_raw)
        if bg.is_pending(key):
            return
        self._bg_loading = True
        bg.submit(key, self._fetch_uids_bg, client)

    def _fetch_uids_bg(self, client):
        """Runs in background thread."""
        return client.get_message_uids(self.folder_raw)

    def _load_page(self):
        """Show current page from cache, start bg fetch for missing headers."""
        if self._cached_page == self.page and self._page_messages:
            return
        start = self.page * PAGE_SIZE
        page_uids_b = self._all_uids[start : start + PAGE_SIZE]
        page_uids = [u.decode() if isinstance(u, bytes) else str(u)
                     for u in page_uids_b]

        # Fill from cache
        cached_by_uid = {}
        if self.cache:
            cached_by_uid = self.cache.get_messages_by_uids(
                self.account_id, self.folder_raw, page_uids)

        # Assemble what we have from cache
        result: list[MessageInfo] = []
        missing_uids_b = []
        for uid_b, uid_str in zip(page_uids_b, page_uids):
            if uid_str in cached_by_uid:
                m = cached_by_uid[uid_str]
                result.append(MessageInfo(
                    m["uid"], m["sender"], m["subject"], m["date"],
                    m["unread"], m.get("flagged", False),
                    m.get("has_attachments", False),
                    m["size"], preview=m.get("preview", ""),
                ))
            else:
                missing_uids_b.append(uid_b)

        self._page_messages = result
        self._cached_page = self.page
        self._page_loaded_at = time.monotonic()

        # Collect contacts
        if self.cache and result:
            from tep.cache import extract_addresses
            addrs = extract_addresses(*(m.sender for m in result))
            if addrs:
                self.cache.add_contacts(addrs)

        # Start background fetch for missing headers
        if missing_uids_b:
            client = self._get_client()
            if client:
                from tep.bg_fetch import instance as bg
                if bg:
                    key = ("page", self.account_id, self.folder_raw, self.page)
                    if not bg.is_pending(key):
                        self._bg_loading = True
                        bg.submit(key, self._fetch_page_bg, client,
                                  missing_uids_b)

    def _fetch_page_bg(self, client, missing_uids_b):
        """Fetch missing headers in background thread."""
        fetched = client.fetch_headers(self.folder_raw, missing_uids_b)
        extra = client.fetch_extra_info(
            self.folder_raw, missing_uids_b,
            with_preview=self.config.message_list_preview,
        )
        for msg in fetched:
            info = extra.get(msg.uid, {})
            msg.has_attachments = info.get("has_attachments", False)
            msg.preview = info.get("preview", "")
            if info.get("high_priority"):
                msg.flagged = True
        return fetched

    def on_bg_result(self, key, result, error) -> bool:
        """Handle completed background tasks."""
        if error or not result:
            self._bg_loading = False
            return True

        if key[0] == "uids" and key[1] == self.account_id:
            self._bg_loading = False
            self._all_uids = result
            self.total_pages = max(1, math.ceil(
                len(self._all_uids) / PAGE_SIZE))
            if self.page >= self.total_pages:
                self.page = max(0, self.total_pages - 1)
            # Cache the UID list
            if self.cache:
                self.cache.set_folder_uids(
                    self.account_id, self.folder_raw, result)
            # Reset page cache to force re-render with new UIDs
            self._cached_page = -1
            return True

        if key[0] == "page" and key[1] == self.account_id:
            self._bg_loading = False
            fetched = result
            if self.cache and fetched:
                self.cache.set_messages(self.account_id, self.folder_raw, [
                    {"uid": m.uid, "sender": m.sender, "subject": m.subject,
                     "date": m.date, "unread": m.unread,
                     "flagged": m.flagged, "has_attachments": m.has_attachments,
                     "size": m.size, "preview": m.preview}
                    for m in fetched
                ])
                # Collect contacts
                from tep.cache import extract_addresses
                addrs = extract_addresses(*(m.sender for m in fetched))
                if addrs:
                    self.cache.add_contacts(addrs)
            # Force page re-load from cache (now complete)
            self._cached_page = -1
            return True

        return False

    def invalidate(self):
        """Invalidate page cache (e.g. on flag change). Next render refetches
        the current page from IMAP, bypassing the per-UID SQLite cache."""
        self._cached_page = -1
        self._page_loaded_at = 0
        # Drop cached rows for the visible page so flags get refreshed
        if self.cache and self._all_uids:
            start = self.page * PAGE_SIZE
            page_uids = [u.decode() if isinstance(u, bytes) else u
                         for u in self._all_uids[start:start + PAGE_SIZE]]
            self.cache.delete_messages(self.account_id, self.folder_raw, page_uids)

    def invalidate_full(self):
        """Full reset — reload UIDs and headers (e.g. structural change)."""
        self._all_uids = []
        self._uids_loaded = False
        self._cached_page = -1
        self._page_messages = []
        self._page_loaded_at = 0

    def render(self):
        if not self._uids_loaded:
            self._load_uids()
        self._load_page()

        rows = []
        for msg in self._page_messages:
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                has_attachments=getattr(msg, "has_attachments", False),
                error=msg.error,
                preview=getattr(msg, "preview", ""),
            ))

        if not rows:
            writeln("(нет писем)")
        else:
            render_message_list(rows)

        render_hint(self.get_hint(), self.get_loading_text())

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            if 0 <= idx < len(self._page_messages):
                return self._open_message(idx)
        return ScreenResult.none()

    def handle_command(self, command: str) -> ScreenResult:
        from tep.screens._helpers import resolve_command
        cmd, args = resolve_command(command)

        if cmd == "delete" and args:
            return self._handle_bulk_delete(args)
        if cmd == "move" and args:
            return self._handle_bulk_move(args)
        if cmd == "copy" and args:
            return self._handle_bulk_copy(args)
        if cmd == "grep" and args:
            return self._handle_grep(args)
        if cmd == "search" and args:
            return self._handle_search(args)
        if cmd in ("reply", "reply-all", "forward") and args:
            return self._handle_reply_from_list(cmd, args)
        if cmd == "compose" and args:
            return self._handle_compose_from_draft(args)
        if cmd == "export" and args:
            return self._handle_bulk_export(args)
        if cmd in ("mark-read", "mark-unread") and args:
            return self._handle_bulk_set_seen(args, seen=(cmd == "mark-read"))
        if cmd in ("mark-important", "mark-not-important") and args:
            return self._handle_bulk_set_flagged(args, flagged=(cmd == "mark-important"))
        return ScreenResult.none()

    def _handle_bulk_set_seen(self, indices_str: str, seen: bool) -> ScreenResult:
        """Mark selected on-page messages as read/unread."""
        from tep.screens._helpers import parse_indices
        cmd = "mark-read" if seen else "mark-unread"
        valid = parse_indices(indices_str, len(self._page_messages),
                              f"{cmd} 1 3 5")
        if valid is None:
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        uids = [self._page_messages[i].uid for i in valid]
        changed, _ = client.set_seen_batch(self.folder_raw, uids, seen)

        # Update local state so list re-renders correctly without re-fetch
        for i in valid:
            self._page_messages[i].unread = not seen
        # SQLite cache will be refreshed on next page fetch (TTL/IDLE)
        verb = "прочитано" if seen else "непрочитано"
        writeln(f"Помечено как {verb}: {changed}")
        self.invalidate()
        return ScreenResult.none()

    def _handle_bulk_set_flagged(self, indices_str: str, flagged: bool) -> ScreenResult:
        """Mark selected on-page messages as important (\\Flagged) or not."""
        from tep.screens._helpers import parse_indices
        cmd = "mark-important" if flagged else "mark-not-important"
        valid = parse_indices(indices_str, len(self._page_messages),
                              f"{cmd} 1 3 5")
        if valid is None:
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        uids = [self._page_messages[i].uid for i in valid]
        changed, _ = client.set_flagged_batch(self.folder_raw, uids, flagged)

        for i in valid:
            self._page_messages[i].flagged = flagged

        verb = "важное" if flagged else "неважное"
        writeln(f"Помечено как {verb}: {changed}")
        self.invalidate()
        return ScreenResult.none()

    def _handle_bulk_export(self, args: str) -> ScreenResult:
        """Export selected messages from current page to .eml files.
        'export 0 1' → save into config.downloads_dir.
        'export 0 1 ~/path' → save into the given directory."""
        import os
        from tep.utils import message_eml_filename
        from tep.screens._helpers import parse_indices_with_dir

        valid, dest_dir = parse_indices_with_dir(
            args, len(self._page_messages), "export 0 1 [путь]")
        if valid is None:
            return ScreenResult.none()

        save_dir = os.path.expanduser(dest_dir or self.config.downloads_dir)
        try:
            os.makedirs(save_dir, exist_ok=True)
        except Exception as e:
            writeln(red(f"Ошибка создания каталога: {e}"))
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        saved = 0
        for i in valid:
            mi = self._page_messages[i]
            msg = client.fetch_message(self.folder_raw, mi.uid)
            if not msg:
                writeln(red(f"#{mi.uid}: не удалось загрузить"))
                continue
            filename = message_eml_filename(mi.uid, mi.subject)
            path = os.path.join(save_dir, filename)
            try:
                with open(path, "wb") as f:
                    f.write(msg.as_bytes())
                writeln(f"Сохранено: {path}")
                saved += 1
            except Exception as e:
                writeln(red(f"#{mi.uid}: {e}"))

        if saved > 1:
            writeln(f"Всего сохранено: {saved}")
        return ScreenResult.none()

    def _handle_compose_from_draft(self, args: str) -> ScreenResult:
        """Open compose with fields pre-filled from a draft message."""
        try:
            idx = int(args.strip())
        except ValueError:
            writeln(red("Укажите номер письма, например: compose 0"))
            return ScreenResult.none()

        if idx < 0 or idx >= len(self._page_messages):
            writeln(red("Нет письма с таким номером"))
            return ScreenResult.none()

        msg_info = self._page_messages[idx]
        client = self._get_client()
        if not client:
            return ScreenResult.none()

        from tep.mime_handler import parse_message
        render_status("Загрузка черновика...")
        msg = client.fetch_message(self.folder_raw, msg_info.uid)
        if not msg:
            writeln(red("Не удалось загрузить письмо"))
            return ScreenResult.none()

        parsed = parse_message(msg)

        # Extract attachments from parsed message
        att_list = [(a.filename, a.data) for a in parsed.attachments]

        # Check priority/read-receipt from original headers
        priority = False
        read_receipt = False
        raw_priority = msg.get("X-Priority", "") or msg.get("Importance", "")
        if "1" in raw_priority or "high" in raw_priority.lower():
            priority = True
        if msg.get("Disposition-Notification-To"):
            read_receipt = True

        # Restore GPG flags from draft headers
        gpg_sign = msg.get("X-Tep-GPG-Sign", "").lower() == "yes"
        gpg_encrypt = msg.get("X-Tep-GPG-Encrypt", "").lower() == "yes"
        gpg_attach_key_draft = msg.get("X-Tep-GPG-Attach-Key", "").lower() == "yes"

        from tep.services.compose import compose_interactive, send_message, save_draft
        acc = self.config.get_account(self.account_id)
        if not acc:
            return ScreenResult.none()

        gpg_key = acc.get("gpg_key", "")
        gpg_sign_default = gpg_sign or bool(gpg_key and acc.get("gpg_sign_all"))

        # Extract Bcc from raw message (parse_message doesn't store it)
        from tep.services.encoding import decode_header
        bcc_raw = decode_header(msg.get("Bcc", ""))

        result = compose_interactive(
            self.config,
            to=parsed.to_addr,
            cc=parsed.cc_addr,
            subject=parsed.subject,
            body=parsed.text_body or "",
            bcc=bcc_raw,
            attachments=att_list,
            priority=priority,
            read_receipt=read_receipt,
            skip_input=True,
            is_draft=True,
            gpg_key=gpg_key,
            gpg_sign_default=gpg_sign_default,
            gpg_encrypt_default=gpg_encrypt,
            gpg_attach_key_default=gpg_attach_key_draft or bool(gpg_key and acc.get("gpg_attach_key")),
        )
        if not result:
            return ScreenResult.none()

        imap = self._get_client()

        if result.get("draft"):
            err = save_draft(acc, imap, result)
            if err:
                writeln(red(err))
            else:
                # Delete old draft
                client.delete_message(self.folder_raw, msg_info.uid)
                self.modified = True
                writeln("Сохранено в черновики (старый черновик удалён).")
            return ScreenResult.none()

        from tep.screens._helpers import send_from_result, handle_send_result
        err = send_from_result(acc, imap, result)
        def _on_draft_sent():
            client.delete_message(self.folder_raw, msg_info.uid)
            self.modified = True
        return handle_send_result(err, "Отправлено! (черновик удалён)",
                                  on_success=_on_draft_sent)
        return ScreenResult.none()

    def _handle_reply_from_list(self, cmd: str, args: str) -> ScreenResult:
        """Handle reply/forward from message list.
        'reply 3' — interactive compose, 'reply 3 text' — quick send."""
        tokens = args.split(None, 1)
        try:
            idx = int(tokens[0])
        except (ValueError, IndexError):
            writeln(red("Укажите номер письма, например: reply 3"))
            return ScreenResult.none()

        quick_text = tokens[1] if len(tokens) > 1 else ""

        if idx < 0 or idx >= len(self._page_messages):
            writeln(red("Нет письма с таким номером"))
            return ScreenResult.none()

        msg_info = self._page_messages[idx]
        client = self._get_client()
        if not client:
            return ScreenResult.none()

        from tep.mime_handler import parse_message
        from tep.services.compose import build_reply, build_forward, compose_interactive, send_message
        render_status("Загрузка письма...")
        msg = client.fetch_message(self.folder_raw, msg_info.uid)
        if not msg:
            writeln(red("Не удалось загрузить письмо"))
            return ScreenResult.none()

        parsed = parse_message(msg)

        # Build reply/forward data
        if cmd == "forward":
            r = build_forward(parsed)
        else:
            r = build_reply(parsed, reply_all=(cmd == "reply-all"))

        acc = self.config.get_account(self.account_id)
        if not acc:
            return ScreenResult.none()

        gpg_key = acc.get("gpg_key", "")
        gpg_sign_all = bool(gpg_key and acc.get("gpg_sign_all"))

        if quick_text:
            # Quick reply — send immediately
            from tep.utils import format_date_full, green
            body = quick_text
            sig = acc.get("signature", "")
            if sig:
                body += f"\n\n{sig}"
            if cmd != "forward":
                quoted = "\n".join(f"> {line}" for line in (parsed.text_body or "").splitlines())
                body += f"\n\n{format_date_full(parsed.date)}, {parsed.from_addr}:\n{quoted}"

            from tep.input import confirm
            writeln(f"Кому: {r['to']}")
            writeln(f"Тема: {r['subject']}")
            if gpg_sign_all:
                writeln(f"Подпись: {green('GPG')}")
            writeln("Текст:")
            writeln(body)
            if not confirm("Отправить? (y/n)"):
                return ScreenResult.none()

            to_addrs = [a.strip() for a in r["to"].split(",") if a.strip()]
            cc_addrs = [a.strip() for a in r["cc"].split(",") if a.strip()]
            imap = self._get_client()
            from tep.screens._helpers import handle_send_result
            err = send_message(acc, imap, to_addrs, cc_addrs, r["subject"], body,
                               gpg_sign=gpg_sign_all,
                               gpg_attach_key=bool(gpg_key and acc.get("gpg_attach_key")))
            return handle_send_result(err)

        # Interactive compose with menu — for forward, carry over attachments
        result = compose_interactive(
            self.config,
            to=r["to"], cc=r["cc"], subject=r["subject"], body=r["body"],
            attachments=r.get("attachments"),
            signature=acc.get("signature", ""),
            gpg_key=gpg_key,
            gpg_sign_default=gpg_sign_all,
            gpg_attach_key_default=bool(gpg_key and acc.get("gpg_attach_key")),
        )
        if not result:
            return ScreenResult.none()

        if result.get("draft"):
            from tep.services.compose import save_draft
            imap = self._get_client()
            err = save_draft(acc, imap, result)
            writeln("Сохранено в черновики." if not err else red(err))
            return ScreenResult.none()

        imap = self._get_client()
        from tep.screens._helpers import send_from_result, handle_send_result
        err = send_from_result(acc, imap, result)
        return handle_send_result(err)
        return ScreenResult.none()

    def get_command_prefill(self, cmd: str) -> str:
        if cmd == "move":
            return "move "
        return cmd + " "

    def _handle_bulk_move(self, indices_str: str) -> ScreenResult:
        return self._handle_bulk_move_or_copy(indices_str, copy_only=False)

    def _handle_bulk_copy(self, indices_str: str) -> ScreenResult:
        return self._handle_bulk_move_or_copy(indices_str, copy_only=True)

    def _handle_bulk_move_or_copy(self, indices_str: str,
                                   copy_only: bool) -> ScreenResult:
        """Move/copy messages. Args: '1 3 5' → folder picker;
        '1 3 5 /1/Архив' or '1 3 ../Spam' → direct to that path."""
        from tep.screens._helpers import parse_indices_with_path
        verb_cmd = "copy" if copy_only else "move"
        valid, target_path = parse_indices_with_path(
            indices_str, len(self._page_messages),
            f"{verb_cmd} 1 3 5 [/путь]")
        if valid is None:
            return ScreenResult.none()

        if target_path:
            from tep.services.resolve import resolve_folder_path
            account_id, folder_raw, folder_name = resolve_folder_path(
                self.config, self.connections, target_path,
                cur_account_id=self.account_id,
                cur_folder_name=self.folder_name,
            )
            if account_id is None:
                writeln(red(folder_raw))
                return ScreenResult.none()
            if account_id != self.account_id:
                return self._do_cross_account_move_or_copy(
                    valid, account_id, folder_raw, folder_name, copy_only)
            return self._do_bulk_move_or_copy(valid, folder_raw, folder_name, copy_only)

        # Otherwise — show folder picker
        folders = None
        if self.cache:
            from tep.imap_client import FolderInfo
            cached = self.cache.get_folders(self.account_id)
            if cached:
                folders = [FolderInfo(f["name"], f["raw_name"], f.get("unseen", 0), f.get("total", 0))
                           for f in cached]
        if not folders:
            client = self._get_client()
            if not client:
                return ScreenResult.none()
            folders = client.get_folders()

        indices_str = " ".join(str(i) for i in valid)
        orig_cmd = f"{'copy' if copy_only else 'move'} {indices_str}"
        from tep.screens._helpers import FolderPicker
        return ScreenResult.push(FolderPicker(
            self.config, self.connections, self.account_id,
            folders, copy_only=copy_only,
            original_command=orig_cmd, cache=self.cache,
        ))

    def _do_bulk_move(self, valid_indices: list[int], target_folder_raw: str,
                      target_folder_name: str) -> ScreenResult:
        return self._do_bulk_move_or_copy(valid_indices, target_folder_raw,
                                          target_folder_name, copy_only=False)

    def _do_cross_account_move_or_copy(self, valid_indices: list[int],
                                        target_account_id: int,
                                        target_folder_raw: str,
                                        target_folder_name: str,
                                        copy_only: bool) -> ScreenResult:
        """Move/copy messages to another account via fetch+APPEND."""
        src_client = self._get_client()
        dst_client = self.connections.get(target_account_id)
        if not src_client or not dst_client:
            writeln(red("Нет подключения к одному из аккаунтов"))
            return ScreenResult.none()
        from tep.screens._helpers import cross_account_copy
        done = 0
        errors = 0
        items = [(self._page_messages[i], self.page * PAGE_SIZE + i) for i in valid_indices]
        items.sort(key=lambda x: x[1], reverse=True)
        for msg, abs_idx in items:
            err = cross_account_copy(src_client, self.folder_raw, msg.uid,
                                     dst_client, target_folder_raw)
            if err:
                writeln(red(f"#{msg.uid}: {err}"))
                errors += 1
                continue
            if not copy_only:
                src_client.delete_message(self.folder_raw, msg.uid)
                if 0 <= abs_idx < len(self._all_uids):
                    self._all_uids.pop(abs_idx)
            done += 1
        verb = "Скопировано" if copy_only else "Перемещено"
        writeln(f"{verb} в {target_folder_name}: {done}" +
                (f", ошибок: {errors}" if errors else ""))
        if not copy_only and done:
            self.modified = True
            self.invalidate_full()
        return ScreenResult.none()

    def _do_bulk_move_or_copy(self, valid_indices: list[int],
                               target_folder_raw: str,
                               target_folder_name: str,
                               copy_only: bool) -> ScreenResult:
        """Perform the actual move/copy of selected on-page messages."""
        client = self._get_client()
        if not client:
            return ScreenResult.none()

        items = [(self._page_messages[i], self.page * PAGE_SIZE + i) for i in valid_indices]
        items.sort(key=lambda x: x[1], reverse=True)
        uids = [m.uid for m, _ in items]

        if copy_only:
            n, _ = client.copy_batch(self.folder_raw, uids, target_folder_raw)
            writeln(f"Скопировано в {target_folder_name}: {n}")
        else:
            n, _ = client.move_batch(self.folder_raw, uids, target_folder_raw)
            for _, abs_idx in items:
                if 0 <= abs_idx < len(self._all_uids):
                    self._all_uids.pop(abs_idx)
            writeln(f"Перемещено в {target_folder_name}: {n}")
            self.modified = True
            self.invalidate_full()
        return ScreenResult.none()

    def _handle_grep(self, query: str) -> ScreenResult:
        """Client-side regex search in current folder."""
        return ScreenResult.push(SearchResultsScreen(
            self.config, self.connections,
            self.account_id, self.folder_raw, self.folder_name,
            query, imap_only=False,
        ))

    def _handle_search(self, query: str) -> ScreenResult:
        """Server-side IMAP TEXT search in current folder (fast)."""
        return ScreenResult.push(SearchResultsScreen(
            self.config, self.connections,
            self.account_id, self.folder_raw, self.folder_name,
            query, imap_only=True,
        ))

    def _handle_bulk_delete(self, indices_str: str) -> ScreenResult:
        """Delete messages by their on-page indices: 'delete 1 3 5' or 'delete 1,2,3'."""
        from tep.screens._helpers import parse_indices
        valid = parse_indices(indices_str, len(self._page_messages),
                              "delete 1 3 5")
        if valid is None:
            return ScreenResult.none()

        if len(valid) == 1:
            msg = f'Удалить "{self._page_messages[valid[0]].subject}"? (y/n)'
        else:
            msg = f"Удалить {len(valid)} писем? (y/n)"

        from tep.input import confirm
        if not confirm(msg):
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        uids_to_delete = [self._page_messages[i].uid for i in sorted(valid, reverse=True)]
        deleted, _ = client.delete_batch(self.folder_raw, uids_to_delete)
        # Remove deleted UIDs from local list
        for i in sorted(valid, reverse=True):
            abs_idx = self.page * PAGE_SIZE + i
            if 0 <= abs_idx < len(self._all_uids):
                self._all_uids.pop(abs_idx)

        writeln(f"Удалено: {deleted}")
        self.modified = True
        self._cached_page = -1  # force reload
        self.total_pages = max(1, math.ceil(len(self._all_uids) / PAGE_SIZE))
        if self.page >= self.total_pages:
            self.page = self.total_pages - 1
        return ScreenResult.none()

    def _open_message(self, index_on_page: int) -> ScreenResult:
        if 0 <= index_on_page < len(self._page_messages):
            msg_info = self._page_messages[index_on_page]
            absolute_idx = self.page * PAGE_SIZE + index_on_page
            from tep.screens.reader import ReaderScreen
            return ScreenResult.push(ReaderScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.folder_name,
                msg_info, self._all_uids, absolute_idx, self.cache,
            ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  j/k-листать  b/e-начало/конец  r-ответить  u-непроч  i-важно  x-экспорт  s-поиск  g-regex  h-помощь"


class NewMessagesScreen(Screen):
    """Aggregated new messages from all accounts."""

    def __init__(self, config: Config, connections: dict[int, ImapClient], cache=None):
        self.config = config
        self.connections = connections
        self.cache = cache
        self.page = 0
        self.total_pages = 0
        self._messages: list[tuple[MessageInfo, int, str, str]] = []
        self._loaded = False

    def get_breadcrumb(self) -> list[str]:
        return ["Новые письма"]

    def _load(self):
        render_status("Загрузка новых писем...")
        self._messages = []
        for acc in self.config.accounts:
            aid = acc.get("id", 0)
            aname = acc.get("name", acc.get("login", "?"))
            if aid in self.connections and self.connections[aid].connected:
                client = self.connections[aid]
                try:
                    uids = client.search_unseen("INBOX")
                    if uids:
                        msgs = client.fetch_headers("INBOX", uids)
                        for m in msgs:
                            self._messages.append((m, aid, "INBOX", aname))
                except Exception:
                    pass

        # Sort by date newest first
        self._messages.sort(key=lambda x: x[0].date, reverse=True)
        self.total_pages = max(1, math.ceil(len(self._messages) / PAGE_SIZE))
        self._loaded = True

    def render(self):
        if not self._loaded:
            self._load()

        start = self.page * PAGE_SIZE
        page_data = self._messages[start : start + PAGE_SIZE]

        rows = []
        for msg, aid, folder, aname in page_data:
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                account_name=aname, error=msg.error,
            ))

        if not rows:
            writeln("(нет новых писем)")
        else:
            render_message_list(rows)

        render_hint(self.get_hint(), self.get_loading_text())

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            start = self.page * PAGE_SIZE
            page_data = self._messages[start : start + PAGE_SIZE]
            if 0 <= idx < len(page_data):
                msg, account_id, folder_raw, aname = page_data[idx]
                abs_idx = start + idx
                all_msgs_info = [m[0] for m in self._messages]
                from tep.screens.reader import ReaderScreen
                return ScreenResult.push(ReaderScreen(
                    self.config, self.connections,
                    account_id, folder_raw, "Входящие",
                    msg, None, abs_idx,
                ))
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  j/k-листать  h-помощь"


class SearchResultsScreen(Screen):
    """Search results screen — messages matching a query."""

    def __init__(self, config: Config, connections: dict[int, ImapClient],
                 account_id: int, folder_raw: str | None, context_name: str,
                 query: str, imap_only: bool = False,
                 parent_messages: list[tuple] | None = None,
                 nesting_level: int = 0):
        """parent_messages: optional list of (MessageInfo, folder_raw) to narrow
        search to a specific subset (used for nested search-in-search).
        nesting_level: depth of nested searches (0 = top-level)."""
        self.config = config
        self.connections = connections
        self.account_id = account_id
        self.folder_raw = folder_raw  # None = search all folders
        self.context_name = context_name
        self.query = query
        self.imap_only = imap_only  # True: pure IMAP TEXT search; False: IMAP+regex
        self.parent_messages = parent_messages
        self.nesting_level = nesting_level
        self.page = 0
        self.total_pages = 0
        self._results: list[MessageInfo] = []
        self._result_folders: list[str] = []  # parallel: folder_raw per result
        self._loaded = False
        self._account_name = ""

        acc = config.get_account(account_id)
        if acc:
            self._account_name = acc.get("name", acc.get("login", "?"))

    def _get_client(self) -> ImapClient | None:
        if self.account_id in self.connections:
            return self.connections[self.account_id]
        return None

    def get_breadcrumb(self) -> list[str]:
        label = "search" if self.imap_only else "grep"
        crumb = f'{label}: {self.query}'
        if self.parent_messages is not None:
            crumb += f' (из {len(self.parent_messages)})'
        return [self._account_name, crumb]

    def _search(self):
        from tep.input import check_cancel

        render_status(f'Поиск "{self.query}"... (Esc/q — отмена)')
        client = self._get_client()
        if not client:
            self._loaded = True
            return

        self._results = []
        self._result_folders = []
        cancelled = False

        # Compile regex pattern up-front for grep mode
        pattern = None
        if not self.imap_only:
            try:
                pattern = re.compile(self.query, re.IGNORECASE)
            except re.error:
                pattern = re.compile(re.escape(self.query), re.IGNORECASE)

        # Mode A: nested search — narrow within parent's results
        if self.parent_messages is not None:
            self._search_within_parent(client, pattern, check_cancel)
        else:
            # Mode B: top-level search across folders
            if self.folder_raw:
                folders_to_search = [(self.folder_raw, self.context_name)]
            else:
                folders = client.get_folders()
                folders_to_search = [(f.raw_name, f.name) for f in folders]

            for folder_raw, folder_name in folders_to_search:
                if check_cancel():
                    cancelled = True
                    break

                found = len(self._results)
                render_status(f'Поиск в {folder_name}... (найдено: {found}, Esc/q — отмена)')
                if self.imap_only:
                    uids = client.search_text(folder_raw, self.query)
                else:
                    uids = client.search_messages(folder_raw, self.query)
                if not uids:
                    continue

                batch_size = 50
                for i in range(0, len(uids), batch_size):
                    if check_cancel():
                        cancelled = True
                        break

                    batch = uids[i:i + batch_size]
                    msgs = client.fetch_headers(folder_raw, batch)
                    for msg in msgs:
                        if self.imap_only:
                            self._results.append(msg)
                            self._result_folders.append(folder_raw)
                        else:
                            haystack = f"{msg.sender} {msg.subject}"
                            if not pattern.search(haystack):
                                continue
                            self._results.append(msg)
                            self._result_folders.append(folder_raw)

                if cancelled:
                    break

        self.total_pages = max(1, math.ceil(len(self._results) / PAGE_SIZE))
        self._loaded = True
        self._cancelled = cancelled

    def _search_within_parent(self, client, pattern, check_cancel):
        """Filter parent_messages: regex (grep) is local; IMAP search uses
        UID-constrained 'UID SEARCH UID <set> TEXT ...' to stay server-side."""
        if self.imap_only:
            # Group parent UIDs by folder, then IMAP-filter each group
            by_folder: dict[str, list] = {}
            for msg, folder_raw in self.parent_messages:
                by_folder.setdefault(folder_raw, []).append(msg)

            for folder_raw, msgs in by_folder.items():
                if check_cancel():
                    break
                render_status(f'Поиск в {folder_raw}... (Esc/q — отмена)')
                constraint = [m.uid.encode() if isinstance(m.uid, str) else m.uid
                              for m in msgs]
                matched_uids = client.search_text(folder_raw, self.query,
                                                  constraint_uids=constraint)
                # Preserve MessageInfo objects we already have (no re-fetch)
                matched_set = {u.decode() if isinstance(u, bytes) else u
                               for u in matched_uids}
                for m in msgs:
                    if m.uid in matched_set:
                        self._results.append(m)
                        self._result_folders.append(folder_raw)
        else:
            # grep — pure local regex on already-fetched headers
            for msg, folder_raw in self.parent_messages:
                haystack = f"{msg.sender} {msg.subject}"
                if pattern.search(haystack):
                    self._results.append(msg)
                    self._result_folders.append(folder_raw)

    def render(self):
        if not self._loaded:
            self._search()

        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        rows = []
        for msg in page_items:
            rows.append(format_message_row(
                msg.sender, msg.subject, msg.date, msg.unread,
                getattr(msg, "flagged", False),
                error=msg.error,
            ))

        status = f'Найдено: {len(self._results)}'
        if getattr(self, '_cancelled', False):
            status += yellow(' (поиск прерван)')

        if not rows:
            if getattr(self, '_cancelled', False):
                writeln(yellow(f'Поиск прерван. Найдено: {len(self._results)}'))
            else:
                writeln(f'Ничего не найдено по запросу "{self.query}"')
        else:
            writeln(dim(status))
            render_message_list(rows)

        render_hint(self.get_hint(), self.get_loading_text())

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            start = self.page * PAGE_SIZE
            page_items = self._results[start:start + PAGE_SIZE]
            if 0 <= idx < len(page_items):
                msg = page_items[idx]
                folder_raw = self._result_folders[start + idx]
                from tep.screens.reader import ReaderScreen
                return ScreenResult.push(ReaderScreen(
                    self.config, self.connections,
                    self.account_id, folder_raw,
                    f'поиск: {self.query}',
                    msg, None, start + idx,
                ))
        return ScreenResult.none()

    def _get_client(self) -> ImapClient | None:
        if self.account_id in self.connections:
            return self.connections[self.account_id]
        return None

    def handle_command(self, command: str) -> ScreenResult:
        from tep.screens._helpers import resolve_command
        cmd, args = resolve_command(command)

        if cmd == "delete":
            return self._handle_delete(args)
        if cmd == "move":
            return self._handle_move(args)
        if cmd == "copy":
            return self._handle_copy(args)
        if cmd == "export" and args:
            return self._handle_export(args)
        if cmd in ("mark-read", "mark-unread") and args:
            return self._handle_set_seen(args, seen=(cmd == "mark-read"))
        if cmd in ("mark-important", "mark-not-important") and args:
            return self._handle_set_flagged(args, flagged=(cmd == "mark-important"))
        if cmd in ("grep", "search") and args:
            # Nested search: narrow within current results.
            # Pop returns to the previous search level.
            parent_pairs = list(zip(self._results, self._result_folders))
            return ScreenResult.push(SearchResultsScreen(
                self.config, self.connections,
                self.account_id, self.folder_raw, self.context_name,
                args, imap_only=(cmd == "search"),
                parent_messages=parent_pairs,
                nesting_level=self.nesting_level + 1,
            ))
        return ScreenResult.none()

    def _handle_move(self, args: str) -> ScreenResult:
        return self._handle_move_or_copy(args, copy_only=False)

    def _handle_copy(self, args: str) -> ScreenResult:
        return self._handle_move_or_copy(args, copy_only=True)

    def _handle_move_or_copy(self, args: str, copy_only: bool) -> ScreenResult:
        """Move/copy search-result messages: 'move 1 3' → picker;
        'move 1 /1/Архив' → direct."""
        from tep.screens._helpers import parse_indices_with_path
        verb_cmd = "copy" if copy_only else "move"
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        valid, target_path = parse_indices_with_path(
            args, len(page_items), f"{verb_cmd} 1 3 [/путь]")
        if valid is None:
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        if target_path:
            from tep.services.resolve import resolve_folder_path
            first_folder_raw = self._result_folders[start + valid[0]]
            cur_folder_name = first_folder_raw
            for f in client.get_folders():
                if f.raw_name == first_folder_raw:
                    cur_folder_name = f.name
                    break
            account_id, folder_raw, folder_name = resolve_folder_path(
                self.config, self.connections, target_path,
                cur_account_id=self.account_id,
                cur_folder_name=cur_folder_name,
            )
            if account_id is None:
                writeln(red(folder_raw))
                return ScreenResult.none()
            return self._do_search_move_or_copy(
                    valid, account_id, folder_raw, folder_name, copy_only)

        indices_str = " ".join(str(i) for i in valid)
        orig_cmd = f"{'copy' if copy_only else 'move'} {indices_str}"
        folders = client.get_folders()
        from tep.screens._helpers import FolderPicker
        return ScreenResult.push(FolderPicker(
            self.config, self.connections, self.account_id,
            folders, copy_only=copy_only,
            original_command=orig_cmd, cache=self.cache if hasattr(self, 'cache') else None,
        ))

    def _do_search_move(self, client, valid_indices, target_folder_raw,
                        target_folder_name) -> ScreenResult:
        return self._do_search_move_or_copy(client, valid_indices,
                                            target_folder_raw, target_folder_name,
                                            copy_only=False)

    def _do_search_move_or_copy(self, valid_indices: list[int],
                                 target_account_id: int,
                                 target_folder_raw: str,
                                 target_folder_name: str,
                                 copy_only: bool) -> ScreenResult:
        """Move/copy selected on-page messages (possibly from different source folders)."""
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        src_client = self._get_client()
        if not src_client:
            return ScreenResult.none()

        cross_account = target_account_id != self.account_id
        dst_client = self.connections.get(target_account_id) if cross_account else None
        if cross_account and not dst_client:
            writeln(red("Нет подключения к целевому аккаунту"))
            return ScreenResult.none()

        by_folder: dict[str, list] = {}
        for i in valid_indices:
            src_folder = self._result_folders[start + i]
            by_folder.setdefault(src_folder, []).append((i, page_items[i].uid))

        total = 0
        if cross_account:
            from tep.screens._helpers import cross_account_copy
            for src_folder, items in by_folder.items():
                for i, uid in items:
                    err = cross_account_copy(src_client, src_folder, uid,
                                             dst_client, target_folder_raw)
                    if err:
                        writeln(red(f"#{uid}: {err}"))
                        continue
                    if not copy_only:
                        src_client.delete_message(src_folder, uid)
                    total += 1
        else:
            for src_folder, items in by_folder.items():
                uids = [uid for _, uid in items]
                if copy_only:
                    n, _ = src_client.copy_batch(src_folder, uids, target_folder_raw)
                else:
                    n, _ = src_client.move_batch(src_folder, uids, target_folder_raw)
                total += n

        if copy_only:
            writeln(f"Скопировано в {target_folder_name}: {total}")
            return ScreenResult.none()

        for i in sorted(valid_indices, reverse=True):
            abs_idx = start + i
            if 0 <= abs_idx < len(self._results):
                self._results.pop(abs_idx)
                self._result_folders.pop(abs_idx)

        writeln(f"Перемещено в {target_folder_name}: {total}")
        self.modified = True
        self.total_pages = max(1, math.ceil(len(self._results) / PAGE_SIZE))
        if self.page >= self.total_pages:
            self.page = max(0, self.total_pages - 1)
        return ScreenResult.none()

    def _handle_delete(self, args: str) -> ScreenResult:
        """Delete messages from search results by on-page indices."""
        from tep.screens._helpers import parse_indices
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        valid = parse_indices(args, len(page_items), "delete 1 3 5")
        if valid is None:
            return ScreenResult.none()

        if len(valid) == 1:
            msg = f'Удалить "{page_items[valid[0]].subject}"? (y/n)'
        else:
            msg = f"Удалить {len(valid)} писем? (y/n)"

        from tep.input import confirm
        if not confirm(msg):
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        deleted = 0
        for i in sorted(valid, reverse=True):
            mi = page_items[i]
            folder_raw = self._result_folders[start + i]
            err = client.delete_message(folder_raw, mi.uid)
            if not err:
                deleted += 1
                abs_idx = start + i
                self._results.pop(abs_idx)
                self._result_folders.pop(abs_idx)

        writeln(f"Удалено: {deleted}")
        self.modified = True
        self.total_pages = max(1, math.ceil(len(self._results) / PAGE_SIZE))
        if self.page >= self.total_pages:
            self.page = self.total_pages - 1
        return ScreenResult.none()

    def _handle_set_seen(self, args: str, seen: bool) -> ScreenResult:
        """Mark selected search-result messages as read/unread.
        Source folders may differ; we group UIDs by folder and call set_seen_batch."""
        from tep.screens._helpers import parse_indices
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        cmd = "mark-read" if seen else "mark-unread"
        valid = parse_indices(args, len(page_items), f"{cmd} 1 3")
        if valid is None:
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        # Group UIDs by source folder
        by_folder: dict[str, list] = {}
        for i in valid:
            src = self._result_folders[start + i]
            by_folder.setdefault(src, []).append((i, page_items[i].uid))

        total = 0
        for src, items in by_folder.items():
            uids = [uid for _, uid in items]
            n, _ = client.set_seen_batch(src, uids, seen)
            total += n

        # Update local state
        for i in valid:
            page_items[i].unread = not seen

        verb = "прочитано" if seen else "непрочитано"
        writeln(f"Помечено как {verb}: {total}")
        return ScreenResult.none()

    def _handle_set_flagged(self, args: str, flagged: bool) -> ScreenResult:
        """Mark selected search-result messages as important / not important."""
        from tep.screens._helpers import parse_indices
        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        cmd = "mark-important" if flagged else "mark-not-important"
        valid = parse_indices(args, len(page_items), f"{cmd} 1 3")
        if valid is None:
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        by_folder: dict[str, list] = {}
        for i in valid:
            src = self._result_folders[start + i]
            by_folder.setdefault(src, []).append((i, page_items[i].uid))

        total = 0
        for src, items in by_folder.items():
            uids = [uid for _, uid in items]
            n, _ = client.set_flagged_batch(src, uids, flagged)
            total += n

        for i in valid:
            page_items[i].flagged = flagged

        verb = "важное" if flagged else "неважное"
        writeln(f"Помечено как {verb}: {total}")
        return ScreenResult.none()

    def _handle_export(self, args: str) -> ScreenResult:
        """Export search-result messages to .eml files.
        'export 0 1' → save into config.downloads_dir.
        'export 0 1 ~/path' → save into the given directory."""
        import os
        from tep.utils import message_eml_filename
        from tep.screens._helpers import parse_indices_with_dir

        start = self.page * PAGE_SIZE
        page_items = self._results[start:start + PAGE_SIZE]

        valid, dest_dir = parse_indices_with_dir(
            args, len(page_items), "export 0 1 [путь]")
        if valid is None:
            return ScreenResult.none()

        save_dir = os.path.expanduser(dest_dir or self.config.downloads_dir)
        try:
            os.makedirs(save_dir, exist_ok=True)
        except Exception as e:
            writeln(red(f"Ошибка создания каталога: {e}"))
            return ScreenResult.none()

        client = self._get_client()
        if not client:
            return ScreenResult.none()

        saved = 0
        for i in valid:
            mi = page_items[i]
            folder_raw = self._result_folders[start + i]
            msg = client.fetch_message(folder_raw, mi.uid)
            if not msg:
                writeln(red(f"#{mi.uid}: не удалось загрузить"))
                continue
            filename = message_eml_filename(mi.uid, mi.subject)
            path = os.path.join(save_dir, filename)
            try:
                with open(path, "wb") as f:
                    f.write(msg.as_bytes())
                writeln(f"Сохранено: {path}")
                saved += 1
            except Exception as e:
                writeln(red(f"#{mi.uid}: {e}"))

        if saved > 1:
            writeln(f"Всего сохранено: {saved}")
        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  j/k-листать  d-удалить  m-переместить  u-непроч  i-важно  x-экспорт  s-новый поиск  g-regex  h-помощь"


    # _SearchMovePicker replaced by FolderPicker in _helpers.py
