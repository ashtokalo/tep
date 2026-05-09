# Changelog

All notable changes to tep are documented in this file.

## [0.3.2] - 2026-05-09

### Theme system
- **`theme.py`** — centralized color definitions with logical names
  (`error`, `success`, `warning`, `accent`, `muted`, `text`, etc.).
  All list rendering, reader headers, breadcrumb, borders use theme
  instead of direct `red()`/`green()`/`bold()` calls. Palette uses
  fixed 256-color codes (16–255) that don't depend on terminal theme.
- **Underlined emails** — `format_email_addr()` underlines the address
  part while keeping the display name unstyled. Applied in message list
  sender and reader From/To/Cc headers.

### Visual improvements
- **Zebra-striped lists** — alternating row backgrounds (255/253) for
  all list and message list rendering. 1-char left/right padding.
- **Border lines** — `▁` (top) and `▔` (bottom) block characters on
  list edges, ASCII fallback `_` / (none).
- **Message body area** — reader body displayed on white background
  (248;5;255) between `▁`/`▔` borders. Fixed header (From/To/Subject)
  stays above, attachments below. Body scrolls independently.
- **Italic preview** — message preview text rendered in italic.
- **Removed bold from subjects** — less contrast, color-only
  differentiation (cyan=unread, yellow=important, red=error).
- **Preview truncation** — flush with content width, no extra margin.
- **Application header** — envelope icon removed from side borders,
  color scheme: blue frame, red flap on white background.

### Horizontal scroll in reader
- **←/→ arrows** scroll body horizontally (1 column per press).
- **Ctrl+←/→** scroll half-screen horizontally.
- **n/p keys** navigate between messages (previously ←/→).
- **Scroll limits** — horizontal scroll stops when no more content;
  vertical scroll stops when last line reaches bottom.
- Help files updated with new key bindings.

### Office document & file preview
- **Office documents** (doc/docx/xls/xlsx/ppt/pptx/odt/ods/odp):
  pandoc for docx/odt, LibreOffice headless for all others. Isolated
  user profile (`-env:UserInstallation`) avoids conflicts.
- **Spreadsheet CSV formatting** — `_format_csv_table()` with `│`
  separators, empty column/row removal, full-width columns.
- **ICS (iCalendar)** preview — parses VEVENT fields.
- **EML/MBOX** preview — headers + body via `parse_message()`.
- **CLI `tep preview <file>`** — preview any supported file type.
- **JSON** pretty-printed with indent=2.
- **XML** — `application/xml` now recognized alongside `text/xml`.

### Text viewer improvements
- **Horizontal scroll** — ←/→ (column), Ctrl+←/→ (half-screen).
  Lines wider than terminal show `>` indicator.
- **Line-by-line vertical scroll** — j/k/↑/↓ scroll one line,
  PgDn/PgUp/Ctrl+J/K scroll one page.

### Emoji & character width
- **`_char_width()`** — correct terminal width for emoji (U+1F000+),
  combining marks, variation selectors, ZWJ.
- **`_visible_len()`** — accounts for FE0F (VS16) context: 0 after
  wide char, 1 after narrow char.
- **Runtime emoji probe** — `_probe_emoji_width()` in `terminal.py`
  measures actual emoji width via DSR at startup.
- **`_truncate_ansi()`** — ANSI-aware truncation respecting char width.
  Safety truncation in `_pad_row()` prevents overflow.

### HTML-in-plaintext detection
- If `text/plain` part contains `<div`, `<table`, or `<br` tags,
  automatically converted via `convert_html_to_text()`.

### Attachment indicator fix
- **`has_attachments` always populated** — `fetch_extra_info()` called
  unconditionally (was conditional on preview setting).
- **Batched IMAP FETCH** — single request for BODYSTRUCTURE + priority
  headers. Preview fetches grouped by MIME part number.
- **Cache UID normalization** — `str` UIDs from cache converted to
  `bytes` before IMAP operations (fixed `"expected bytes"` error).

### IMAP thread safety & reliability
- **`threading.RLock`** in `ImapClient` — `fetch_message`,
  `get_message_uids`, `fetch_headers`, `fetch_extra_info` are
  thread-safe. Prevents concurrent access from main + bg threads.
- **Auto-reconnect in `select_folder`** — retries once on timeout/
  connection loss. Fixes intermittent reply/forward failures.

### Performance
- **Busy loop fix** — `drain_notify()` added in wake-up branch
  of main loop. Prevents 100% CPU spin.
- **Compose clean screen** — `render_status()` before
  `compose_interactive()` for consistent UX with reply/forward.

### Terminal title
- Window title updated via OSC escape: `tep (N) /account/folder`
  showing unseen count and current location. Reset on exit.

### UX improvements
- **`confirm()` → "Press any key"** — avoids entering command mode.
- **Clean exit** — screen cleared, cursor restored, title reset.
- **Breadcrumb capitalization** — all segments capitalized.
- **Spinner** — Braille dots (UTF-8) / `\|/-` (ASCII), 1s animation.
- **Prompt markers** — `?` in browse, `❯`/`>` in command mode.
- **Ellipsis** — `…` (UTF-8) / `...` (ASCII) in truncation.

## [0.3.1] - 2026-05-07

### File path completion
- **`path_completer`** — shared Tab-completion for file paths, used in all file
  input dialogs: attachments, save attachment, GPG key import/export, downloads
  folder setting. Moved to `input.py` for reuse across modules.
- **Empty field → `~/`**: pressing Tab on empty input inserts `~/` as starting
  point, next Tab lists home directory contents.
- **Case-insensitive prefix filter**: typing partial name and pressing Tab
  filters directory entries by prefix (case-insensitive).
- **Directory attachment**: selecting a directory prompts to attach all files
  from it (non-recursive). Two options: compress into zip archive, or attach
  each file individually.
- **Hidden files**: dotfiles excluded from completion unless prefix starts
  with `.`. Directories sorted before files in completion list.
- **`multival` parameter** for `LineEditor`/`read_input_cooked`: disables
  comma-based token splitting (designed for email fields) so file paths
  containing commas work correctly.
- **Completion state reset fix**: editing keys (Backspace, Delete, Ctrl+U, etc.)
  now properly reset completion state, so Tab after editing re-queries the
  completer with updated text.

### Blank line collapsing
- **`collapse_blank_lines()`** — post-processing that replaces multiple
  consecutive blank lines with a single blank line. Whitespace-only lines
  treated as blank.
- Applied to **message bodies** (plain text and HTML-converted) in
  `parse_message()` and to **attachment viewing** (HTML, PDF, plain text,
  CSV, Markdown) in `convert_for_viewing()`. JSON/XML/image output unchanged.

### Terminal capabilities
- **`terminal.py`** — new module for terminal capability detection.
  `detect()` runs on startup (in raw mode), `supports_utf8()` available
  everywhere. Two-phase detection: cursor probe (DSR `\033[6n`) for ground
  truth, then locale/env fallback (`sys.stdout.encoding`, `LC_CTYPE`, `LANG`).
- **Cursor visibility**: hidden during screen display, shown for text input
  (command mode, line editor, external editor, OAuth2 setup). Restored on exit.

### Screen-specific help
- **`help_id`** class attribute on Screen: `h` key and `:help` load
  `help_screen_{id}.md` first, fall back to `help_screen.md`.
- Per-screen help files: `help_screen_messages.md` (message list / search /
  new messages), `help_screen_reader.md`, `help_screen_folders.md`.
- Renamed `help.md` → `help_screen.md` (base fallback).
- **Simplified hint line**: all screens show only `q:back h:help` (or
  `q:quit h:help` on main screen). Detailed key listings moved to help files.

### File preview (`tep preview`)
- **`preview_file()`** in `mime_handler.py` — convert any local file to text.
- **CLI command** `tep preview <file>` — preview PDF, DOCX, XLSX, HTML, JSON,
  XML, EML, MBOX, ICS, images, CSV and plain text from the command line.
- **Office documents** (doc/docx/xls/xlsx/ppt/pptx/odt/ods/odp): pandoc for
  docx/odt, LibreOffice headless for all others. Isolated user profile
  (`-env:UserInstallation`) avoids conflicts with running LibreOffice.
- **ICS (iCalendar)**: parses VEVENT fields (summary, date/time, location,
  organizer, attendees, description, URL, status). Multiple events supported.
- **EML/MBOX**: parses via `parse_message()`, shows headers + text body.
  MBOX files show multiple messages with separator lines.
- **CSV**: formatted as aligned table with `│` column separators, empty
  columns/rows removed. Also applied to XLSX/XLS/ODS converted via LibreOffice.
- **JSON**: pretty-printed with `indent=2`.
- **XML**: pretty-printed via `xml.dom.minidom` (`application/xml` now
  recognized alongside `text/xml`).
- **TextViewScreen**: horizontal scroll support (←/→ by column, Ctrl+←/→ by
  half-screen). Lines longer than terminal show `>` indicator. Vertical scroll
  now line-by-line (j/k/↑/↓), page scroll via PgDn/PgUp/Ctrl+J/K.

### UI improvements
- **Application header** on main screen: envelope icon (box-drawing, colored
  blue/red/white), title "Текстовая электронная почта" (Cyrillic on UTF-8,
  Latin transliteration on ASCII), version and executable path.
- **Command prompt**: `?` in browse mode, `❯`/`>` in command mode.
- **Spinner**: Braille dots `⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏` on UTF-8, `\|/-` on ASCII.
  Animates every second when background tasks are pending.
- **Hint merged into breadcrumb line**: saves one screen line. Hint hidden
  in command mode.
- **Breadcrumb capitalization**: all breadcrumb segments now capitalized
  (Settings, Account management, etc.).
- **Preview truncation**: `truncate_word()` breaks at word boundary. Ellipsis
  `…` on UTF-8, `...` on ASCII. Adaptive margins (20 for wide, 10 for narrow).
- **`confirm()` prompts** changed from "Press Enter" to "Press any key" —
  avoids accidentally entering command mode.
- **Compose**: `render_status()` before `compose_interactive()` — compose
  starts on a clean screen, consistent with reply/forward.
- **Clean exit**: screen cleared (`\033[2J\033[H`) before `os._exit()`.

### Attachment indicator fix
- **`fetch_extra_info()` batched**: single IMAP FETCH for all UIDs instead of
  one per UID. Preview fetches grouped by MIME part number (typically 1–2
  requests instead of 10).
- **Two-phase loading**: headers fetched first (instant render), then
  BODYSTRUCTURE + preview in background (indicators appear on re-render).
  Stale extra/prefetch tasks cancelled on page change.
- **`has_attachments`** now always populated — was missing when preview disabled.

### Performance fix
- **Busy loop eliminated**: `drain_notify()` was missing in the wake-up branch
  of the main loop. Notify pipe stayed readable → `select()` returned
  instantly → 100% CPU spin with continuous `_render_current()`. Now pipe is
  always drained before processing results.

### Settings reorganization
- **Downloads folder** moved from main settings screen to Settings → Data
  storage (first item). Input now supports Tab path completion.

### HTML compose (Markdown → HTML)
- **HTML version toggle** in compose preview menu — creates `multipart/alternative`
  (text/plain + text/html) email. Toggle default controlled by settings.
- **Markdown → HTML conversion** via `markdown` library with `extra` extension.
  Code blocks, lists, bold/italic, headings, blockquotes all converted.
- **URL auto-linking**: bare URLs in text (e.g., `https://example.com`) automatically
  become clickable `<a href>` links in the HTML version. Existing markdown links
  preserved (no double-linking).
- **Reply to HTML email**: original HTML `<body>` content preserved as-is in a
  styled `<div>` with 4px gray left border. New reply text converted from
  Markdown and prepended before the quoted block.
- **Reply to plain-text email**: quoted section (`> ` prefixed lines) rendered
  as pre-formatted text in a styled `<div>` (not converted through Markdown).
  Only the user's new reply text is Markdown-converted.
- **New message**: full HTML document with `<!DOCTYPE html>`, `<html>`,
  `<head>`, `<meta charset>`, `<body>`.
- **HTML template system**: customizable template with placeholders
  `{{ content }}`, `{{ signature }}`, `{{ quoted_email }}`.
  - Built-in default template in `src/tep/data/html_template.html`
  - User template at `~/.config/tep/html_template.html`
  - Editable via Settings → Editing → HTML template (opens $EDITOR)
  - Auto-reset: if edited template equals default, file removed
- **HTML signature** (`html_signature` per-account field): when set, treated
  as Markdown and fully converted (bold, links, etc.). When not set, plain
  `signature` converted line-by-line with `<br>` (URLs auto-linked, no
  Markdown processing). Editable via account settings (.md suffix in editor).
- **Compose setting**: Settings → Editing → "Create HTML version" with
  three modes: always / only in reply / only manually (default).
- **Draft support**: `X-Tep-HTML-Compose` header preserves toggle state.
- **`_preview_loop` fix**: `in_reply_to`, `references`, `original_html` passed
  as explicit parameters (were undefined — NameError on reply).

### Debian package
- **`python3-html2text`** moved from Suggests to Depends (runtime requirement).
- **`python3-markdown`** added to Depends (new dependency for HTML compose).
- **`qrencode`** added to Suggests (for OAuth2 QR codes).
- **Description** updated with OAuth2, GPG, HTML compose, auto-discovery.
- **Version** synced to 0.3.1.

### Tests
- 37 new tests (total: 320): `test_html_compose.py` — unit tests for
  `markdown_to_html`, `_autolink_urls`, `split_body`, `_extract_html_body`,
  `_plain_signature_to_html`, `_plain_text_to_quote_html`. Three scenario
  tests with fixture files: reply to plain text, reply to HTML, new message.
  HTML signature vs plain signature fallback tests.

## [0.3.0] - 2026-04-24

### OAuth2 authentication
- **`tep oauth <provider> <email> <secret>`** — standalone OAuth2 token helper.
  Authorization code flow with PKCE (RFC 7636), localhost redirect or manual
  code entry, QR code for remote/headless servers, URL shortening for smaller
  QR, SSH port forwarding hint, interactive URL/code input with readline.
- **8 providers** configured via JSON files in `oauth2_providers/`:
  - **Gmail** — built-in (Thunderbird's client_id), localhost redirect
  - **Yandex** — built-in (registered), verification code page
  - **Mail.ru** — built-in (registered), localhost redirect (ports 8423-8523)
  - **Yahoo** — built-in (Thunderbird's client_id), manual URL paste
  - **AOL** — built-in (Thunderbird's client_id), manual URL paste
  - **FastMail** — built-in (Thunderbird's client_id), localhost redirect
  - **Zoho** — built-in (registered), verification code page
  - **Microsoft** — user registers app at Azure Portal
- **Provider auto-detection**: IMAP server → provider mapping from JSON configs.
  Token command auto-filled when creating/editing account with known provider.
- **Encrypted token storage**: tokens encrypted with per-account secret
  (XOR + SHA-256 + base64) in `~/.config/tep/oauth2/`.
- **User-provided credentials**: providers without built-in client_id prompt
  for app registration (Client ID / Client Secret) on first use. Credentials
  stored in `~/.config/tep/oauth2/<provider>_creds.json`.
- **XOAUTH2 SASL**: `ImapClient._xoauth2_login()` and `SmtpClient._smtp_auth()`
  support XOAUTH2 mechanism for both IMAP and SMTP.
- **Interactive setup from settings**: test connection triggers OAuth2 setup
  if token missing. Full terminal handoff to subprocess (clear screen, cooked
  mode, readline input). Falls back gracefully if HTTP server can't bind port.
- **Background safety**: non-interactive calls (from `run_password_cmd`) skip
  browser/setup, return error. `TEP_SUBPROCESS` / `TEP_OAUTH_INTERACTIVE`
  env vars prevent terminal corruption.
- **Account creation flow**: empty password → OAuth2 mode. Auto-suggests
  token command for known IMAP servers with random secret.
- **`tep oauth --help`**: localized help from `locale/{lang}/help_oauth.md`
  with dynamic provider list.
- **Terminal safety**: `_reset_terminal()` on exit (only direct terminal runs),
  `_find_free_port()` with 5 retry attempts, `SO_REUSEADDR` on HTTP server.

### Bulk operations with `*` wildcard
- **`delete *`**, **`move *`**, **`copy *`**, **`mark-read *`** etc. — apply
  command to ALL messages in the list (all pages, not just current).
  Works in messages list, search results, new messages.
- **Chunked execution**: batch IMAP commands with uid sets (`UID STORE
  uid1,uid2,...`). Chunk size: `max(10, total/100)` — min 10 UIDs per
  chunk, max 100 chunks. Single IMAP round-trip per chunk.
- **Progress indicator**: `Перемещение: 47/335 (14%)` updated between chunks.
- **Cancel support**: press q/Esc/Ctrl+C during operation → "Cancel? (y/n)".
  Already processed messages are kept.
- **Confirmation**: always asked for `delete *`. For mark/move/copy — when >10.
- **"Press any key"** after bulk operations (>10) so result is visible.

### Batch IMAP optimization
- **`batch_delete`**: finds Trash folder once, then batch `UID COPY uid_set`
  + `UID STORE uid_set +FLAGS (\Deleted)` + single `EXPUNGE`. Was: per-UID
  `get_folders` + `select` + `copy` + `store` + `expunge` (5-6 round-trips
  per message).
- **`batch_set_seen/flagged`**: batch `UID STORE uid_set +/-FLAGS`. Was:
  per-UID STORE (N round-trips).
- **`move_or_copy_same_account`**: batch `UID COPY uid_set` + `UID STORE
  uid_set`. Was: delegated to per-UID `move_batch`.
- **Path parsing**: `_parse_one` uses folder name as-is from path (no IMAP
  `get_folders` resolve). `resolve_folder_path` uses SQLite cache first.
  Eliminates all IMAP round-trips from main thread during command parsing.

### IMAP modified UTF-7 decoding
- `_decode_imap_utf7()` — proper RFC 3501 §5.1.3 decoding for folder names.
  Handles `&` shift character, `,` → `/` base64 alphabet conversion, `&-`
  literal ampersand. Fixes garbled folder names on Gmail/Google Workspace.

### IMAP connection optimization
- **TCP_NODELAY** on IMAP socket — disables Nagle's algorithm for lower
  latency on small IMAP commands. ~60% speedup for Gmail OAuth2.
- **256KB receive buffer** (`SO_RCVBUF`) — faster large FETCH responses.
- **Noop skip within 30s** — `_check_connection()` skips NOOP if last
  successful operation was < 30 seconds ago. Was: NOOP before every
  `select_folder` (5-15s timeout if connection broken).
- **Noop timeout 5s** instead of 15s — faster broken connection detection.
- **`fetch_extra_info` skipped without preview** — was: 10 per-UID
  BODYSTRUCTURE fetches per page even with preview disabled. Now page
  fetch = 1 batch round-trip (headers only).

### Background task architecture improvements
- **Sync/prune in daemon threads** — no longer occupy ThreadPoolExecutor
  workers. 4 account syncs + prune = 5 tasks that were blocking 3 workers.
  Now: user-facing IMAP tasks (page fetch, message fetch) always have
  workers available.
- **Sync all accounts sequentially** in one daemon thread (periodic sync).
  Initial sync per-account in separate daemon threads (after connect).
- **submit_imap dedup** — if task with same key already running, skip
  (don't cancel running task + re-add). Eliminates queue pollution when
  user navigates rapidly.
- **Linked search throttle** — don't start new linked search if another
  for same account is already running/queued. Eliminates cancel/re-add
  thrashing during ←/→ navigation.
- **No prefetch cascade** — prefetch next page only from `_load_page`,
  not from `on_bg_result` completion chain.
- **Light invalidate** — `invalidate()` resets `_cached_page` without
  deleting SQLite cache entries. Was: sync → invalidate → delete cache →
  "loading" on next render. Now: sync → invalidate → re-read from cache
  (instant).
- **AccountsScreen always refreshes** unseen counts from cache on render.
  Was: loaded once, never updated.
- **Folder counts invalidated** after mark/delete/move — `unseen` adjusted
  in-place (delta) for immediate display, TTL reset for bg refresh.
- **Queue debug log** (`~/.cache/tep/queue.log`) — tracks submit, start,
  end, cancel, skip for all background tasks.

### Bug fixes (0.3.0)
- **`resolve_index` used display name** (`Входящие`) instead of raw name
  (`INBOX`) in message paths → IMAP commands silently failed. Fixed in
  MessagesScreen and ReaderScreen.
- **Concurrent IMAP from main thread**: `_resolve_folder`, `get_folders`
  called from main thread during command parsing while bg tasks running →
  protocol corruption. Eliminated by using SQLite cache and as-is folder names.
- **Terminal corruption from OAuth2 subprocess**: `_reset_terminal()` in
  oauth2.py modified parent tep's terminal via inherited stdin fd. Fixed
  with `TEP_SUBPROCESS` / `TEP_OAUTH_INTERACTIVE` env guards.
- **OAuth2 accounts skipped by sync**: `_sync_account` checked `password`
  → OAuth2 accounts (empty password) never synced → stale folder counts.
- **Infinite page fetch loop**: `_cached_page` guard + empty `_page_messages`
  → re-submit → bg result → `_cached_page = -1` → repeat. Fixed guard
  to `_cached_page == page` without checking `_page_messages`.
- **Cache not updated after bulk ops**: delete/mark/move didn't call
  `cache.delete_messages` → stale headers after restart.
- **`mark-read` didn't set `modified`**: parent screen not invalidated
  on pop → stale counts in FoldersScreen.

## [0.2.8] - 2026-04-22

### Linked messages (threading)
- **Thread detection**: `search_thread()` in `imap_client.py`. Uses IMAP
  THREAD REFERENCES (RFC 5256) when available, falls back to single OR
  HEADER query per folder, then individual HEADER queries as last resort.
- **Cross-folder search**: searches INBOX → Sent → Archive → current folder
  (quick mode) or all folders (full mode). Results aggregated across folders.
- **Three search modes** (`config.linked_check`): `"none"` (cache only),
  `"quick"` (4 priority folders), `"full"` (all folders with progress).
  Configurable in Settings → View.
- **Commands**: `linked` (smart: search or show), `search-linked` (quick),
  `search-linked-full` (all folders), `show-linked` (open list).
  `l` instant key dispatches to the right action based on state.
- **Reader indicator** with live progress: "Связанные: проверка 25%" →
  "Связанные: 5 писем (l для просмотра)" → "Связанные: нет".
- **Linked UIDs cache**: `linked_messages` table in SQLite, JSON multi-folder
  format `{folder: [uids]}`. Reverse mappings for all thread members.
  Negative caching (empty result stored to avoid re-scanning).
  Cache invalidated on move/delete via `cache.invalidate_linked()`.
- **Multi-folder linked list**: shows messages from all folders with folder
  path in message row. Headers fetched on demand.
- **Skip redundant search**: `skip_linked=True` from linked list → reader.
- **Static UIDs protection**: `MessagesScreen._static_uids` flag.

### Threading headers in outgoing mail (RFC 2822)
- `In-Reply-To` and `References` headers added to all replies and forwards.
  `build_reply()` / `build_forward()` extract `Message-ID` from original.
  Headers threaded through `compose_interactive` → `send_message` →
  `SmtpClient.connect_and_send` (both GPG-signed and plain paths).

### Per-account IMAP task queue (`bg_fetch.py`)
- **`submit_imap(key, account_id, fn, urgent=False)`** — per-account FIFO
  queue. Only one IMAP task per account runs at a time. Others wait in
  deque, not in thread pool (workers never blocked).
- **Priority**: `urgent=True` puts task at front of queue. Used for current
  page fetch, message body load, UIDs fetch. Prefetch and linked search
  use normal priority.
- **Stale task cleanup**: `cancel_prefix()` removes queued tasks on page
  change — prevents queue buildup when scrolling fast.
- **Graceful exit**: `os._exit(0)` after cleanup — bg threads stuck in
  IMAP socket I/O don't block process shutdown.

### View settings (Settings → View)
- New sub-screen with view-related preferences:
  - **Message preview**: on/off (moved from main settings)
  - **Linked check mode**: off / quick / full
  - **Prefetch**: on/off — preloads new messages and next page in background

### New messages screen (/0) improvements
- **Cache-first rendering**: shows cached unread messages instantly, bg fetch
  updates per-account. No blocking "Загрузка..." on entry.
- **Per-account bg tasks**: each account fetched via `submit_imap` — parallel
  across accounts, serialized per account.
- **Correct date sorting**: `parsedate_to_datetime` for cross-account
  chronological order (was string sort — grouped by account).
- **Folder display**: shows `/folder` path in message rows.
- **Commands**: `resolve_index` + `on_messages_deleted/moved` — delete, move,
  mark commands now work from new messages screen.

### Folder display in message lists
- `format_message_row(folder=...)` — shows folder path after sender email
  in default (white) color. Used in linked list, search results, new messages.
  Folder names translated via `_translate_folder_name()`.

### Loading indicator redesign
- **`[N|M%]` in breadcrumb prompt**: `N` = bg task queue depth, `M%` =
  screen-specific progress. `[]` when idle.
- Screens override `get_loading_progress()` for accurate reporting:
  MessagesScreen checks actual pending tasks, ReaderScreen reports linked
  search progress, NewMessagesScreen tracks per-account completion.

### Preview cleanup improvements
- Extended invisible Unicode character removal in `_clean_preview()`:
  covers combining grapheme joiner (U+034F), braille blank (U+2800),
  bidi marks, CJK spaces, tag characters — used by marketing emails.
- Multiple spaces collapsed to one after cleanup.

### Bug fixes
- **`salt, _` / `refs, _` shadowing `_()` i18n function** — systematic fix
  across 12 files. AST-based static analysis to find all instances.
- **`SearchResultsScreen` / `NewMessagesScreen` missing `cache=`** — reader
  opened from these screens had no cache → no linked cache, no body cache.
- **Folder path resolution cache** (`_path.py`) — `_folder_cache` dict
  prevents repeated `get_folders()` IMAP calls during batch operations.
- **Infinite page fetch loop** — guard `_cached_page == page` without
  checking `_page_messages` emptiness; empty bg result no longer triggers
  re-fetch cycle.

### Unified command system (`screens/commands/`)
- All TUI commands extracted from screen classes into standalone modules
  under `screens/commands/`. Each command in its own file, dispatched via
  `dispatch_command()` in the base `Screen.handle_command()`.
- Commands work with full message paths (`/1/INBOX/#12345`) instead of
  page indices. `resolve_index()` on each screen translates indices to
  paths before dispatch.
- Screens notify about state changes via callbacks: `on_messages_deleted`,
  `on_messages_moved`, `on_messages_marked`.
- Commands: `delete`, `mark_read`, `mark_unread`, `mark_important`,
  `mark_not_important`, `move`, `copy`, `export`, `reply`, `reply_all`,
  `forward`, `compose`, `search` (grep+search), `verify`, `mkdir`, `cd`.
- Shared logic in `_mark_common.py`, `_move_common.py`, `_reply_common.py`,
  `_path.py` (message path parser).
- Screen sizes reduced: messages.py 761→303, search_results.py 438→266,
  reader.py 697→461. No screen overrides `handle_command` except base.

### Folder management
- **mkdir**: create folders. Relative name from folder list = top-level,
  from message list = subfolder. Absolute path `/1/Name`. Nested via `/`.
  IMAP delimiter auto-detected (`.`, `/`, `|`).
- **delete** (folders): `delete /1/FolderName` or `delete 5` from folder
  list. Checks folder is empty, confirms before deletion.
- **move** (rename): `move /1/Old /1/New` renames folder via IMAP RENAME.
- `imap_client`: `create_folder()`, `delete_folder()`, `rename_folder()`,
  `delimiter` property. Auto-subscribe/unsubscribe on create/delete/rename.
- `FoldersScreen.resolve_index()` for index-based folder operations.
- `ctx.invalidate_folders()` clears folder cache after modifications.
- All folder operation errors shown with `confirm("Нажмите Enter")`.

### One class per file refactoring
- `screens/messages.py` (1344 LoC, 3 classes) split into:
  `messages.py` (MessagesScreen), `new_messages.py` (NewMessagesScreen),
  `search_results.py` (SearchResultsScreen)
- `screens/settings.py` (1067 LoC, 9 classes) converted to `settings/`
  package: `main.py`, `contacts.py`, `accounts.py`, `security.py`,
  `protocol.py` — with `__init__.py` re-exporting `SettingsScreen`
  for backward compatibility

### Move/copy improvements
- **Confirmation before move/copy**: folder picker no longer executes
  immediately. Instead, it returns the selected folder as a command
  continuation — user sees the full command (e.g., `move 1 3 /1/Архив`)
  and presses Enter to confirm, or Esc to cancel.
- **"Другой аккаунт"** option at index 0 in folder picker — navigate to
  another account's folders for cross-account operations.
- **Cross-account move/copy**: fetch raw bytes from source → IMAP APPEND
  to target account → delete from source (for move). Works for single
  messages (reader), bulk (message list), and search results.
- **Unified FolderPicker** in `screens/_helpers.py` — replaces three
  duplicate picker classes (`_MovePicker`, `_BulkMovePicker`,
  `_SearchMovePicker`).

### CLI folder operations
- New command `tep mkdir /1/FolderName` — create IMAP folder. Supports
  nested paths (`/1/Parent/Child`, `/` converted to IMAP delimiter).
- `tep rm` now supports folder deletion: `tep rm /1/FolderName` (deletes
  empty folder). Distinguishes folders from messages by absence of `#`.
- `tep mv` now supports folder rename: `tep mv /1/Old /1/New`. Also
  supports cross-account message move via fetch+APPEND+delete.

### Internationalization (i18n)
- **`src/tep/i18n.py`**: `_()` translation function, `load_text()` for
  .md files, `list_languages()`, `list_help_topics()`.
- **Base language is English** — all string keys in code are English.
  Russian translations in `locale/ru/strings.json` (477 keys).
- **Locale directory restructured**: `locale/{lang}/` subdirectories —
  `strings.json`, `help.md`, `usage.md`, `help_{command}.md`.
- **Language selection** in Settings — auto-detect from `$LANG` or
  explicit choice saved to `config.language`.
- **`--no-locale`** global CLI flag — forces English for both
  interactive and CLI modes.
- **No Russian text remains in source code** (except keyboard layout
  data in `commands.py` and two docstrings).

### Help system
- **`help` command** unified: `h` key, `:help`, `:help delete`,
  `:help topics` — all go through single `_show_help()` in app.py
  and `commands/help.py`.
- **Per-command help**: 15 help topic files in `locale/en/` and
  `locale/ru/` — `help_delete.md`, `help_move.md`, etc.
- **`tep help [topic]`** CLI command: `tep help` (general),
  `tep help delete` (per-command), `tep help topics` (list).
- **`tep version`** command (alias for `--version`).
- **Markdown rendering** in help output: `# headings` (bold+cyan),
  `**bold**`, `*italic*`, `` `code` `` (cyan), `---` (horizontal rule).
  Applied in both TUI and CLI help. Respects `NO_COLOR`.

### Tests
- 140 new tests (total: 283): `test_command_path.py` (14),
  `test_resolve_indices.py` (11), `test_cache_extended.py` (27),
  `test_gpg.py` (16), `test_mime_pgp.py` (13), `test_discover.py` (17),
  `test_bg_fetch.py` (7), `test_vcard.py` (14).

### Cache management
- **`cache` command** (TUI + CLI): `cache` shows stats (file, size, limit,
  row counts per table), `cache clean` clears all data + VACUUM.
- **Auto-prune**: background cleanup when cache exceeds `cache_max_mb`
  (default 100 MB). Deletes oldest message bodies first, then old headers,
  frees 10% below limit. Runs at startup + every hour.
- **Settings → Data storage** screen:
  - Size limit (MB, 0 = unlimited)
  - Cache message bodies (on/off) — disables body caching in reader
  - Encrypt cache (on/off) — Fernet encryption for bodies and previews
  - View statistics / Clear cache — delegates to `cache` command
- **Cache encryption** (Fernet for BLOB):
  - Encrypted: `message_bodies.raw_bytes`, `messages.preview`
  - Not encrypted: sender, subject, date (needed for display from cache)
  - `encrypted` column flag per row — mixed encrypted/plain data supported
  - Uses existing `crypto.py` (PBKDF2 + machine-id + salt)
  - Toggling: new data follows setting, existing data stays as-is
  - Search unaffected (uses IMAP, not cache)

### CLI fixes
- `tep ls /` now works as `tep ls` (was returning empty).
- `tep ls` JSON output now includes `/0` pseudo-account with aggregated
  unseen count (was missing from JSON, present in text).

## [0.2.7] - 2026-04-19

### Non-blocking network architecture
- **Background fetch manager** (`bg_fetch.py`): `BgFetchManager` with
  `ThreadPoolExecutor`, per-account IMAP locks, self-pipe notification
  for instant main loop wake-up. Module-level `instance` for screen access.
- **Non-blocking startup**: IMAP connections run in background threads.
  UI shows immediately from cache, updates as connections complete.
- **Proactive sync**: after each connection, automatically syncs folders +
  INBOX UIDs + first page headers via a separate IMAP connection (avoids
  IDLE conflicts). Periodic re-sync every 60 seconds.
- **Cache-first rendering**: all screens (accounts, folders, messages, reader)
  render from SQLite cache instantly, background fetches fill in missing data.
- **Loading indicator** in breadcrumb prompt: `(загрузка...)` shown before `?`
  while background operations are in progress.
- IMAP `connect()` timeout: 15 seconds (socket + connection).
- IMAP `disconnect()`: instant socket close instead of blocking LOGOUT.
- `wait_for_key(extra_fds=...)`: wakes on both keypresses and bg completions.

### New cache tables
- `folder_uids`: cached UID list per folder — opening a folder no longer
  requires IMAP even on first render.
- `message_bodies`: cached raw message bytes — navigating between messages
  (←/→) is instant for previously viewed messages.

### Contacts autocomplete
- **Passive contact collection**: addresses from From, To, Cc, Bcc, Reply-To
  headers are cached automatically when browsing messages or viewing emails.
  Also collected on send. Noreply/mailer-daemon addresses filtered out.
- **Tab autocomplete** in To/Cc/Bcc fields: type partial name/email + Tab
  to cycle suggestions. Shift+Tab for reverse. Esc to cancel completion.
  Supports comma-separated lists (completes last address).
- **Cyrillic search**: case-insensitive matching in Python (SQLite `LOWER()`
  only handles ASCII).
- **Use count prioritization**: frequently-emailed contacts appear first
  in suggestions. Counter incremented on every send.
- **Contacts screen** in Settings: browse all contacts sorted by priority,
  delete with `d` + indices.
- **CLI commands**: `contacts-export` (json/vcard, `--deduplicate`/`-dd`),
  `contacts-import` (file or stdin, auto-detect json/vcard),
  `contacts-search`, `contacts-clear`.
- vCard 3.0 support: parse FN/N/EMAIL fields, ignore others. Multiple
  vCards in one stream supported.

### Line editor improvements
- **Multi-line wrapping**: proper cursor positioning and redraw when input
  text wraps past terminal width (long email addresses, etc.).
- **Shift+Tab**: reverse Tab completion cycling.
- **Esc during completion**: cancels completion, restores original text.

### Mbox/Thunderbird .eml support
- `parse_raw_eml()`: detects and skips `X-Mozilla-Keys` / mbox `>From`
  preamble before parsing. Used in both `imap_client.fetch_message()` and
  standalone .eml file loading.

### CLI refactoring
- Monolithic `cli.py` (1233 LoC) split into `cli/` package:
  `__init__.py` (router), `_helpers.py`, `ls.py`, `cat.py`, `rm.py`,
  `mv.py`, `cp.py`, `export.py`, `grep.py`, `search.py`, `mark.py`,
  `contacts.py`, `discover.py` — one file per command.

### Screen code deduplication
- `screens/_helpers.py`: shared `COMMAND_ALIASES`, `resolve_command()`,
  `parse_indices()`, `parse_indices_with_path()`, `parse_indices_with_dir()`,
  `handle_send_result()`, `send_from_result()`, `gpg_defaults()`.
- `_ProtocolSettingsBase`: shared base class for IMAP/SMTP settings screens.
- Eliminated ~10 copies of index parsing, 4 copies of send error handling,
  3 copies of alias maps, duplicate IMAP/SMTP settings methods.

### GPG bugfixes
- **PGP/MIME signing**: CRLF canonicalization + raw byte construction for
  valid signatures (fixes Evolution/Thunderbird "BAD signature").
- **Inline PGP**: detection and verification of `-----BEGIN PGP SIGNED
  MESSAGE-----` / `-----BEGIN PGP MESSAGE-----` blocks in text body.
  Multiple blocks per message supported.
- **Key generation passphrase**: optional password with confirmation.
- **Send errors visible**: all send error paths wait for Enter confirmation.
- `inspect_key_file` / `import_key`: fixed `text=True` + bytes input crash.
- `recv_from_keyserver`: fixed false negative when key already in local keyring.

### Minor
- Inline PGP: `verify_inline()`, `decrypt_inline()` in `services/gpg.py`.
- GPG key passphrase on generation: prompt + confirmation.
- Account creation: "Добавить аккаунт" at index 0 in accounts list.
- IDLE: `start_one(acc)` for per-account startup after background connect.
- `render_hint(loading=)` parameter (kept for API compat, indicator moved
  to breadcrumb).

## [0.2.6] - 2026-04-16

### Account management
- Account name renamed: «Имя аккаунта» → «Название аккаунта»
- New fields: «Имя отправителя» (`from_name`) and «Email» (`email`) —
  separate from IMAP login, used in From header as `Name <email>`
- `config.get_from_address(account)` — builds From header from
  from_name/email/login with proper `"Name <email>"` formatting
- Account signature (`signature` field) — multiline, edited via $EDITOR,
  injected into compose body before editor opens
- Account creation: "Добавить аккаунт" moved to index 0 in accounts list;
  IMAP/SMTP fields use `prefill` instead of `[default]` bracket notation
- Quick reply shows full body (text + signature + quoted) in confirmation

### Email server auto-discovery
- New service `services/discover.py` — chain of discovery methods:
  1. DNS SRV (RFC 6186): `_imaps._tcp`, `_submission._tcp`
  2. Mozilla Autoconfig: `autoconfig.{domain}`, `.well-known`
  3. Thunderbird ISPDB: `autoconfig.thunderbird.net` (crowdsourced DB)
  4. Microsoft Autodiscover: `autodiscover.{domain}`
  5. MX heuristic: MX record → derive `imap.`/`smtp.` from base domain
- `config.guess_servers()` uses discovery as fallback after `KNOWN_PROVIDERS`
- New CLI command `tep discover user@example.com` — returns IMAP/SMTP/MX
  servers in JSON (default) or text format; works without configured accounts

### GPG/PGP-MIME support (RFC 3156)
- New service `services/gpg.py` — GPG wrapper via subprocess:
  - `sign_mime()` — detached signature (CRLF-canonical, RFC 3156)
  - `verify_mime()` — verify with GOODSIG/BADSIG/NO_PUBKEY status parsing
  - `encrypt_mime()` — encrypt for multiple recipients + optional signing
  - `decrypt_mime()` — decrypt with inline signature detection
  - `list_secret_keys()`, `get_fingerprint()`, `keys_for_email()`
  - `export_public_key()`, `export_secret_key()`, `import_key()`
  - `inspect_key_file()` — preview key contents without importing
  - `send_to_keyserver()`, `recv_from_keyserver()`

#### Security settings (per-account)
- New **SecuritySettingsScreen** in account settings:
  - GPG signing key selection, fingerprint display
  - "Sign all outgoing" toggle (default: off)
  - "Verify all incoming" toggle (default: off)
  - "Always attach public key" toggle (default: off)
- **GpgKeyScreen** — full key management:
  - Generate new RSA-4096 key (warns if email already has a key)
  - Import key from file (preview + confirm)
  - Export public key / Export private+public key
  - Send to keyserver (with email confirmation hint for keys.openpgp.org)
  - Check key on keyserver
  - Manual Key ID input
  - Select from existing keys in keyring

#### Signing outgoing
- Compose preview menu: "Подписать GPG: да/нет" toggle (when key configured)
- PGP/MIME `multipart/signed` built as raw CRLF bytes to preserve exact
  signed content (fixes signature validation in Evolution/Thunderbird)
- Signing errors abort send with user-visible message
- Quick reply: auto-sign if `gpg_sign_all` enabled, shown in confirmation

#### Encryption outgoing
- Compose preview menu: "Шифровать GPG: да/нет" toggle
- Pre-send recipient key check: missing keys → offer keyserver search →
  if still missing → "send unencrypted?" / cancel
- PGP/MIME `multipart/encrypted` with `application/pgp-encrypted` protocol

#### Public key attachment
- Compose preview menu: "Вложить открытый ключ: да/нет" toggle
- Attached as `application/pgp-keys` (`public_key.asc`)
- Key attached before signing — included in signed content

#### Signature verification (incoming)
- `parse_message()` detects `multipart/signed` and `multipart/encrypted`
  (PGP/MIME, RFC 3156); extracts signed data + signature for verification
- Automatic decryption of `multipart/encrypted` with inline signature
  detection from gpg status output
- Reader always shows "Подпись:" status line:
  - `нет` — no PGP signature
  - `подтверждена (User Name <email>)` — valid signature
  - `недействительна` — bad signature
  - `ключ не найден (KEYID)` — missing public key (shows Key ID)
  - `есть, не проверялась` — signature present, auto-verify off
- "Шифрование: зашифровано" indicator for encrypted messages (persists
  after decryption)
- `v` instant key / `:verify` / `:проверить` — manual signature verification
- When key not found: offers to fetch from keyserver, auto-retries verify

#### Draft GPG flags
- GPG sign/encrypt/attach-key flags saved to drafts via `X-Tep-GPG-Sign`,
  `X-Tep-GPG-Encrypt`, `X-Tep-GPG-Attach-Key` headers
- Flags restored when opening draft for editing

#### GPG key import from attachments
- Attachment screen shows "Импортировать GPG-ключ" for `application/pgp-keys`
- Preview: shows all keys in file with status (new / already exists)
- Confirmation before import

## [0.2.5] - 2026-04-13

### Message flag commands
- New commands `mark-read` / `mark-unread` (alias `mr`/`mur`,
  rus. `прочитано`/`непрочитано`) — toggle `\Seen` IMAP flag for one or
  many messages
- New commands `mark-important` / `mark-not-important` (alias `mi`/`mni`,
  rus. `важное`/`неважное`) — toggle `\Flagged` IMAP flag
- Quick keys: `u` (mark-unread), `i` (mark-important)
  - In list/search screens: prefill `:mark-unread `/`:mark-important `
  - In reader: immediate toggle on current message
- All four commands available in CLI:
  `tep mr /1/#123`, `tep mi /1/#456 /1/#789`, etc.
- IMAP layer: `mark_unseen()`, `set_seen_batch()`, `mark_flagged()`,
  `mark_unflagged()`, `set_flagged_batch()`

### Server-side search (`search` / `s`)
- New command `search` — pure server-side IMAP `TEXT` search, distinct
  from `grep` (which is now strictly client-side regex)
- Quick key `s` → prefill `:search `
- Non-ASCII queries via `CHARSET UTF-8 TEXT` (RFC 3501 §6.4.4)
- CLI: `tep search "текст" [/1/Входящие]` with `-f text` / `-f json`
- `imap_client.search_text(folder, query, constraint_uids=None)` —
  optional UID-set narrowing for nested searches

### Nested search-in-search
- Both `search` and `grep` from results screen now **push** a new
  results screen instead of replacing — `q` returns to the previous
  level
- Sub-search is constrained to parent's UIDs:
  - `grep` over results — local regex on already-fetched headers (instant)
  - `search` over results — IMAP `UID SEARCH UID <set> TEXT "..."`
- Breadcrumb shows narrowing depth: `search: запрос (из 1000)`
- Any combination works: `search → grep → search → grep → ...`,
  `q` walks back through the stack

### Forward preserves attachments
- `forward` (and `:forward N`) now carries over all attachments of the
  original message into the preview menu
- User can drop unwanted attachments via «Удалить вложение» before send
- `services/compose.build_forward()` returns `attachments` field

### Per-UID message cache
- `cache.set_messages()` no longer wipes the entire folder — uses
  per-UID upsert, preserving headers from other pages
- New `cache.get_messages_by_uids(account_id, folder, uids) → dict`
- New `cache.delete_messages(account_id, folder, uids)` for targeted
  invalidation
- `MessagesScreen._load_page()` rewritten:
  - First serves from cache by UID
  - IMAP-fetches only the UIDs missing from cache
  - "Загрузка..." shown only on actual misses
- Going back to a previously-visited page is now instant
- `invalidate()` also drops cache entries for the current page so flag
  changes from IDLE refresh correctly

### Folder unseen counts
- `imap_client.get_folder_status(raw_name)` — STATUS first, with
  EXAMINE + `UID SEARCH UNSEEN` fallback for servers that refuse
  STATUS on currently-selected mailbox (Dovecot quirk that hid INBOX
  unseen counts)
- `imap_client.refresh_folder_counts(folders)` — bulk refresh of
  unseen/total without re-listing
- `cache.folders` schema: new column `counts_updated_at` (with migration)
- `FoldersScreen._load_folders()` — refreshes counts from IMAP only if
  cache is older than 5 minutes; switching between accounts no longer
  triggers a STATUS storm

### Connection error display
- `App.connection_errors: dict[id → str]` populated by `_connect_all()`
- `AccountsScreen` shows per-account error in red parens next to the
  account name (instead of the old "blink and disappear" status line)
- Empty password yields explicit «пароль не указан» status
- `display.format_account_row(name, unseen, error=None)`

### Password storage (Fernet + machine-id, mutt-style passwordeval)
- New `tep.crypto` module: `encrypt`/`decrypt`/`generate_salt`/`run_password_cmd`
- Stored passwords are encrypted with Fernet (AES-128-CBC + HMAC-SHA256),
  key derived via PBKDF2-HMAC-SHA256 (200 000 iter) from
  `/etc/machine-id` + per-config salt
- Field rename: `password` (plaintext) → `password_encrypted`
- Optional `password_cmd: "shell command"` per account — resolved via
  subprocess on every load (mutt/`PassCmd` style). Takes priority over
  stored password
- `cryptography>=41.0` added to `pyproject.toml` and
  `python3-cryptography` to `debian/control`
- No migration: old plaintext passwords are silently dropped → user
  re-enters once via Settings UI

### Optional SMTP-only credentials
- `smtp_login` / `smtp_password` / `smtp_password_cmd` per account
  (all optional) — when set, override IMAP credentials for SMTP only.
  Useful for sending via relay (SendGrid, Mailgun, corporate SMTP)
  while keeping IMAP at the receiving provider
- `config.get_smtp_credentials(account) → (login, password)` — single
  resolution helper used by `smtp_client` and settings test
- `From:` always remains the main account login

### Account settings UI restructured
- `AccountEditScreen` reduced to a 3-item dispatcher:
  «Настройки IMAP», «Настройки SMTP», «Удалить аккаунт»
- New `ImapSettingsScreen`: server, port, login, password command,
  password, test connection
- New `SmtpSettingsScreen`: server, port + optional login/cmd/password
  override, isolated SMTP test
- All inputs use `read_input_cooked(prompt, prefill=current)` — current
  value is in the buffer for editing, empty value clears (for optional
  fields)
- Hint of currently-active fields: «(используется общий)» / «(не задана)»
  / «задан» — at-a-glance status
- Account renaming via `:rename имя` command (10-slot menu was full)

### Bulk export from list / search results
- `:export 0 1 [dir]` from message list — saves selected messages as
  `.eml` to `config.downloads_dir` (or given dir)
- `:export 0 1 [dir]` from search results — handles per-message source
  folders correctly
- New helper `tep.utils.message_eml_filename(uid, subject)` — UID-prefixed
  safe filename, prevents identical-subject overwrite

### Other
- `ReaderScreen.get_breadcrumb()` shows `#<UID>` instead of subject
- Breadcrumb path always begins with `/`; root screen shows `/`
  (was `tep`)
- `AccountsScreen.get_breadcrumb()` returns `[]`
- 143 unit tests, all passing

## [0.2.4] - 2026-04-13

### Command refactoring (single-letter keys)
- `r` → reply (was `a`/answer), `a` → reply-all (was `aa`)
- `x` → export (was `s`/save) — applied to TUI and CLI
- `m` → move (was `v`), `t` → top/main screen (was `m`)
- `g` → grep (was `/`); search command renamed `find` → `grep` (regex-aware)
- Removed `?` as alias for help (only `h` now)
- `Home`/`End` keys added as alternatives to `b`/`e` for begin/end
- New `copy`/`cp` command (IMAP COPY) — same syntax as `move` for single
  message in reader and bulk in list/search results

### Path syntax (absolute paths with `/`)
- All paths must start with `/`: `/1`, `/1/Входящие`, `/1/#12345`, `/0`
- Relative paths support `..`: `cd ..`, `cd ../spam`, `cd ../../1/Inbox`
- Direct TUI launch: `tep /1/Входящие` (no more bare `tep 1`)
- CLI commands consistently use absolute paths
- `move`/`copy` accept path as last token: `move 1 3 ../Архив`,
  `copy 0 /1/Backup` — direct operation without picker
- `services/resolve.py:resolve_folder_path()` — single resolver for both
  absolute and relative paths

### CLI: JSON default + `path` field
- Default output format is now `json` (use `-f text` for human-readable)
- Every entity (account, folder, message, attachment) includes a `path`
  field that can be reused with any other command
- `export /1/Inbox/#UID/dogovor.pdf` — exact filename selector for
  attachments (in addition to wildcards `*.pdf`)
- `export 0 1 [dir]` from message list / search results — bulk export
  with optional destination directory; default = `config.downloads_dir`
- Exported `.eml` filenames now prefixed with UID
  (`<uid>-<safe-subject>.eml`) so identical-subject messages don't
  overwrite each other

### Compose menu improvements
- Preview menu has new "Редактировать поля" item — re-runs To/Cc/Bcc/
  Subject inputs with current values prefilled
- `compose N` (open draft) now jumps straight to preview menu instead of
  re-asking each field; user can edit anything via the menu
- When editing a draft, the save option is labeled "Сохранить" instead
  of "Сохранить в черновики" (old draft is replaced, not duplicated)
- New `skip_input`/`is_draft` parameters in `compose_interactive`

### Priority / Importance
- Outgoing high-priority mail now sets all standard headers:
  `X-Priority: 1 (Highest)`, `X-MSMail-Priority: High`,
  `Importance: High`, `Priority: urgent`
- Sent/Drafts copies of high-priority messages get IMAP `\Flagged` flag
  → tep displays `!` in the local list view
- Incoming messages: `fetch_headers` and `fetch_extra_info` parse
  X-Priority/Importance/Priority headers and treat the message as flagged
  in the list (yellow `!`)
- `imap_client._is_high_priority(msg)` — central detection helper

### Move/copy from search results
- `move`/`copy` now work in search results screen (was missing — only
  delete worked previously)
- Per-message source folder is preserved; bulk operations group selected
  messages by source folder before COPY/MOVE/EXPUNGE
- New picker `_SearchMovePicker` for folder selection
- New `_BulkMovePicker(copy_only=...)` parameter to share UI

### Other
- `_handle_compose_from_draft` extracts BCC/priority/read-receipt from
  raw message before reopening for edit
- Hint lines updated across screens for new key bindings
- 143 unit tests, all passing

## [0.2.3] - 2026-04-12

### Interactive compose (replaces editor-only flow)
- Inline header input via LineEditor: To, Cc, Bcc, Subject — with email validation
- $EDITOR opens only for message body, not headers
- Preview menu after editing: send, edit text, add/remove attachments, toggle priority/read-receipt, save draft
- Email validation: regex check per address, multiple via comma, re-prompt on error with current value for editing
- BCC (blind carbon copy) support — saved in drafts, used in SMTP send, not visible to recipients
- Priority flag — toggleable, adds `X-Priority: 1` + `Importance: high` headers
- Read receipt — toggleable, adds `Disposition-Notification-To` header
- Attachments in outgoing mail — MIME multipart with base64, any file type
- `compose N` from message list — loads draft by number, pre-fills all fields including attachments/BCC/priority
- After send from draft — old draft auto-deleted
- After re-save draft — old draft replaced
- `answer N` / `forward N` from message list — uses interactive compose (not old editor flow)
- `answer N quick text` — still sends immediately without editor

### IMAP Drafts
- `append_to_drafts()` — saves to Drafts/Черновики folder with `\Draft` flag
- `save_draft()` in compose service — builds full MIME message with all fields and attachments
- Round-trip: compose → save draft → open draft → edit → send (BCC, priority, attachments preserved)

### LineEditor
- Universal line editor replacing `read_line_raw`, `read_input_cooked`, `read_password`
- Cursor: ←→, Home/End, Ctrl+A/E
- Word navigation: Ctrl+←→
- Deletion: Backspace, Delete, Ctrl+U (clear), Ctrl+K (kill to end), Ctrl+W (kill word)
- History: ↑↓ with current input preserved, persisted to `~/.cache/tep/history`
- Hidden mode for passwords
- ANSI-aware prompt: `_visible_len()` strips escape codes for cursor positioning
- Ctrl+Up/Down no longer trigger Escape (mapped to Up/Down)

### Navigation
- `cd` command in TUI: `cd 1/Входящие`, `cd ..`, `cd ~`, `cd 0`
- Direct launch: `tep 1/Входящие` opens TUI at specified path (replaces `--account`)
- Delete key support (`\033[3~`)

### Additional tests
- `test_bodystructure.py` — 19 tests: _find_text_part, _calc_part_number, _has_attachments
- `test_sanitize.py` — 36 tests: sanitize() and _clean_preview()
- `test_compose.py` — 17 new tests: _validate_email, _validate_email_list
- Total: 143 tests (was 126)

## [0.2.0] - 2026-04-12

### Service layer
- New `tep/services/` package — UI-independent business logic
- `encoding.py` — unified charset decoding: `decode_bytes()`, `decode_header()`, `decode_payload()`, replaces 4 duplicate fallback chains across imap_client and mime_handler
- `compose.py` — email composition: `open_editor_and_parse()`, `send_message()`, `build_reply()`, `build_forward()`, `parse_email_content()`, replaces 3 duplicate editor+parse+send blocks
- `resolve.py` — path resolution: `resolve_account()`, `resolve_folder()`, `find_message_folder()`, shared by CLI and TUI
- `folders.py` — folder cache management: `dicts_to_folders()`, `folders_to_dicts()`, `get_folders_cached()`, replaces 3 duplicate dict↔FolderInfo conversions
- `messages.py` — message list service: `fetch_page()` with headers + extra info, replaces duplicated fetch pattern

### ImapClient batch operations
- `delete_batch(folder, uids)` — batch delete with single EXPUNGE
- `move_batch(folder, uids, target)` — batch move with single EXPUNGE
- `search_unseen(folder)` — search UNSEEN messages
- Eliminates all direct `client._conn` access from screens and CLI (7 occurrences removed)

### Unit tests
- 71 tests across 5 test modules, all passing
- `tests/test_encoding.py` — 17 tests: charset decoding, corrupted bytes, RFC 2047, fallback chains
- `tests/test_compose.py` — 15 tests: email parsing, reply/forward building, edge cases
- `tests/test_resolve.py` — 15 tests: account/folder resolution by index/name/case
- `tests/test_folders.py` — 9 tests: cache roundtrip, IMAP fallback, no-client scenarios
- `tests/test_messages.py` — 15 tests: pagination, preview, attachments, empty pages
- `make test` target added to Makefile

### CLI interface (non-interactive mode)
- New command `tep ls` — list accounts, folders, messages with pagination
- New command `tep cat` — display message by UID or page index
- New command `tep rm` — delete messages by UID (multiple at once)
- New command `tep mv` — move messages between folders
- New command `tep save` — save message as .eml or attachments by glob mask
- New command `tep grep` — search with regex, cached pagination for subsequent pages
- Global option `-f, --format text|json` for all commands
- Command options `--page N`, `--page-size N`, `--preview`
- UID syntax with `#` prefix: `1/#12345` unambiguously identifies messages vs folders
- Path syntax: `account/folder/message` with names, indices, or UIDs
- Auto-detection of accounts/folders by name (case-insensitive, trimmed)
- Direct interactive launch: `tep 1/Входящие` opens TUI at specified path

### Message list improvements
- Attachment marker `@` on second line before date (dim, shifted left)
- BODYSTRUCTURE-based attachment detection (APPLICATION, IMAGE, AUDIO, VIDEO types)
- `has_attachments` field in SQLite cache and JSON output

### Message preview improvements
- BODYSTRUCTURE parser for finding correct text/plain part number
- Full MIME part fetch (no size limit) with proper base64/QP decoding
- UTF-8 priority with `errors="replace"` for corrupted bytes (fixes entire-message-as-koi8r bug)
- HTML-to-text via lynx/w3m for preview (same converter as full view)
- Preview cleanup: strips email quotes, citation lines, HTML tags, entities, markdown artifacts, image references, URLs, all `[...]` and `{...}` constructs

### Attachment viewing
- Content type detection by file extension for `application/octet-stream`
- Case-insensitive extension matching (.PDF, .Json, .MD)
- JSON pretty-print with `json.dumps(indent=2)`
- XML formatting via `xml.dom.minidom.toprettyxml`
- Markdown (.md) viewing as-is
- Image ASCII art: chafa > jp2a > Pillow grayscale (` .:-=+*#%@`)
- Supported image formats: PNG, JPEG, GIF, BMP, WebP, SVG, ICO

### Send & save
- IMAP APPEND to Sent folder after every successful send
- `send_and_save()` helper — unified send+save for all send paths
- Date and Message-ID headers on outgoing messages

### Reply from message list
- `answer N` — open editor for reply to message N
- `answer N quick text` — send quick reply without editor
- `answer-all N` / `forward N` — reply-all and forward from list
- Confirmation prompt before sending

### Security
- `sanitize()` function: strips ANSI CSI/OSC injection, control chars, bidi overrides, zero-width chars
- Applied to subject, sender, recipient in message list, preview, and reader view

### Display
- Buffered screen rendering: `screen_begin/screen_flush` with cursor-home + erase-tail
- Per-line `\033[K` erase — no old content showing through
- Screen-aware line wrapping in reader (accounts for terminal width)
- `render_status()` pauses buffer for transient loading messages

### Bug fixes
- Fixed exit hang: IDLE socket force-close instead of blocking `logout()`
- Fixed French AZERTY layout corrupting `q` key (now only non-ASCII chars mapped)
- Fixed `messages.py` IndentationError from removed `clear_screen()` call
- Fixed `get_terminal_width` missing import in reader and attachment screens
- Fixed `_decode_payload` falling through to koi8-r for valid UTF-8 with one corrupted byte
- Fixed cache corruption on startup (auto-delete + recreate)
- Fixed folder order mismatch between navigation and move picker (sort_order in cache)
- Fixed stale message list after delete/move in search results

### Package
- Makefile with `make deb` target
- debian/ directory with control, copyright, postinst
- CHANGELOG.md with full history
- Package renamed: `src/` → `src/tep/` (fixes pyproject.toml mismatch)
- `pip install .` now works correctly

## [0.1.0] - 2026-04-12

### Core
- Initial implementation of dialog-based TUI email client
- IMAP/SMTP support via Python standard library (imaplib, smtplib)
- Screen stack architecture: accounts, folders, messages, reader, attachment, settings
- Raw terminal input via `os.read()` on stdin fd (not curses, not sys.stdin)
- Escape sequence handling with 50ms timeout to distinguish Esc from arrow keys

### Navigation
- Instant single-key navigation: digits 0-9 select items, j/k page, q/Esc back
- Page jumping: PgDn/PgUp skip 10 pages, b/e go to first/last page
- Arrow keys: right/left navigate between messages in reader
- Command mode via Enter: `:` prompt for full-text commands with aliases

### Command prefill system
- Action keys (d/a/f/s/c/v/) pre-fill the command line instead of executing instantly
- Delete from list: `d` -> `:delete 1,3,5` -> Enter -> confirmation
- Quick reply from list: `a` -> `:answer 3 Thanks!` -> sends without editor
- Move from reader: `v` -> immediate folder picker
- Search: `/` -> `:find query` with regex support

### Message list
- Two-line format: subject (bold, cyan if unread) + date/sender
- Markers: `*` unread, `!` flagged (yellow), `@` has attachments (dim, on line 2)
- Extended preview mode (3 lines): configurable body text preview
- Lazy loading: UIDs fetched once, headers per-page with SQLite cache
- IMAP SORT by reverse date (with fallback to UID order)
- Bulk delete: `delete 1,3,5` or `delete 1 2 3`
- Bulk move: `move 1,3` then pick target folder

### Message preview (extended mode)
- BODYSTRUCTURE parsing to find text/plain part number
- Proper Content-Transfer-Encoding decoding (base64, quoted-printable)
- Charset handling: UTF-8 first (with errors=replace for corrupted bytes), then declared charset, then fallbacks
- HTML-to-text conversion via system tools (lynx/w3m) for HTML-only messages
- Preview cleanup: strips quotes, citation lines, HTML tags, markdown artifacts, image references, URLs, bracket/brace constructs, zero-width chars

### Message reader
- Scrollable view with screen-aware line counting (wrapping accounted for)
- Reply, reply-all, forward via $EDITOR with pre-filled headers
- Delete with confirmation, auto-advance to next message
- Move to folder with paginated folder picker
- Save as .eml with pre-filled path
- Attachment list with digit selection

### Attachments
- View HTML (lynx > w3m > links > elinks > html2text > regex fallback)
- View PDF (pdftotext > mutool)
- View JSON (pretty-printed with indent=2)
- View XML (formatted via minidom)
- View CSV, TXT, Markdown as-is
- View images as ASCII art (chafa > jp2a > Pillow grayscale)
- Content type detection by extension for application/octet-stream
- Case-insensitive extension matching
- Scrollable text viewer for converted content

### Search
- `/` key or `:find` command with regex support
- Search in current folder or across all folders (from account level)
- IMAP SEARCH TEXT for ASCII queries, client-side regex for non-ASCII
- Interruptible with Esc/q/Ctrl+C between batches
- Results screen with standard navigation, delete support

### IMAP features
- Auto-reconnect: NOOP check before operations, transparent reconnect with stored credentials
- IMAP IDLE: background thread per account, listens for EXISTS/RECENT/EXPUNGE/FETCH
- Dual invalidation: `invalidate()` for flag changes, `invalidate_full()` for structural changes
- Real-time updates: screen refreshes within 2 seconds of IDLE notification
- Main loop uses `select()` with 2s timeout for responsive IDLE handling

### Caching
- SQLite cache (~/.cache/tep/cache.db) with WAL journal mode
- Cached: folders (with sort order), message headers (with flags, preview, attachment marker)
- Instant startup from cache, IMAP only if cache empty
- TTL-based page refresh (60 seconds) as safety net
- Automatic cache corruption recovery (delete + recreate)
- Schema migrations via ALTER TABLE for new columns

### Accounts & settings
- Multi-account support with per-account IMAP/SMTP settings
- Aggregated "New messages" pseudo-account across all inboxes
- Server auto-detection for Gmail, Yandex, Mail.ru, Outlook
- Step-by-step account creation wizard with connection test
- Settings: downloads dir, external editor, preview mode toggle
- Config stored in ~/.config/tep/settings.json with chmod 600

### Keyboard layout support
- Russian (ЙЦУКЕН) and Ukrainian layout translation
- Non-ASCII chars (ord > 127) mapped to QWERTY equivalents via str.maketrans
- Confirmation prompts (y/n) respect layouts
- AZERTY/QWERTZ excluded to avoid ASCII key conflicts

### Send & save
- SMTP send via STARTTLS (port 587) or SSL (port 465)
- Automatic IMAP APPEND to Sent folder after successful send
- Date and Message-ID headers added to outgoing messages

### Display
- Buffered screen rendering (screen_begin/screen_flush) — no flicker
- Cursor home + content + erase tail instead of clear screen
- Per-line erase-to-EOL (\033[K) prevents old content showing through
- ANSI colors with NO_COLOR environment variable support
- Loading status messages during IMAP operations
- Breadcrumb prompt showing current location

### Security
- Input sanitization: control chars, ANSI escape injection, bidi overrides, zero-width chars replaced with spaces in email headers and preview
- Passwords stored in plain text (chmod 600 protection)

### Error handling
- Per-message error handling: broken headers shown in red, don't crash the page
- Charset fallback chain with UTF-8 priority (errors=replace for declared UTF-8)
- Corrupted SQLite cache auto-recovery
- IMAP errors logged to ~/.cache/tep/error.log, user sees friendly messages
- IDLE thread socket force-close on exit (prevents hanging)

### Known limitations
- Compose: plain text only, no attachment support for outgoing messages
- Flat folder list (IMAP hierarchy delimiter not parsed)
- IDLE watches INBOX only (other folders rely on TTL refresh)
- No OAuth2 (app passwords required for Gmail)
- Passwords not encrypted in config
- Screen flicker on help screen (uses traditional clear)
