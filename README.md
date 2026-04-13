# tep

A dialog-based TUI email client for the terminal. No curses, no fullscreen — just numbered menus with instant key response.

## Features

- **IMAP/SMTP** — read, send, reply, reply-all, forward, delete, move messages
- **Dialog interface** — numbered lists, single-key navigation, no mouse needed
- **Instant keys** — digits select items, `j`/`k` page through lists, `q` goes back
- **Command mode** — action keys pre-fill the `:` prompt; `Enter` opens blank prompt for full commands
- **Bulk operations** — `delete 1,3,5` or `move 2 4` to act on multiple messages at once
- **Search** — `/` to search by sender/subject with regex support, interruptible with `Esc`
- **IMAP IDLE** — real-time notifications for new messages and flag changes from other clients
- **Auto-reconnect** — transparent reconnection on IMAP connection loss
- **SQLite cache** — instant startup, folders and message headers cached locally
- **Keyboard layout aware** — all hotkeys work on Russian (ЙЦУКЕН) and Ukrainian layouts
- **Two-line message list** — subject (bold, cyan if unread, `!` if flagged) on first line, date + sender on second
- **Attachments** — view HTML (lynx/w3m/html2text), PDF (pdftotext), CSV; save any attachment
- **Multi-account** — aggregated "New messages" view across all accounts
- **Secure config** — settings stored with `600` permissions

## Installation

Requires Python 3.10+. No mandatory dependencies beyond the standard library.

```sh
git clone <repo-url>
cd mail
./tep
```

Optional dependencies for better HTML/PDF conversion:

```sh
# HTML (first available is used, in priority order)
sudo apt install lynx            # best results
sudo apt install w3m             # alternative
sudo apt install links           # alternative
pip install html2text            # Python library fallback
# Without any of these, a built-in regex fallback is used

# PDF
sudo apt install poppler-utils   # pdftotext
sudo apt install mupdf-tools     # mutool (alternative)
```

## Usage

### Navigation

| Key | Action |
|-----|--------|
| `0`-`9` | Select item |
| `j` / `↓` / `Space` | Next page |
| `k` / `↑` | Previous page |
| `PgDn` / `PgUp` | Jump 10 pages |
| `b` / `e` | First / last page |
| `→` / `←` | Next / previous message (in reader) |
| `q` / `Esc` | Go back |
| `m` | Go to main menu |
| `h` / `?` | Help |

### Actions

| Key | Action |
|-----|--------|
| `d` | Delete — pre-fills `:delete `, add message numbers in list view |
| `a` | Reply — pre-fills `:answer ` |
| `f` | Forward — pre-fills `:forward ` |
| `s` | Save — pre-fills `:save <path>` with default path |
| `c` | Compose — pre-fills `:compose ` |
| `v` | Move — in reader: immediate folder picker; in list: pre-fills `:move ` |
| `/` | Search — pre-fills `:find ` |

All action keys open the command line with the command pre-filled. Edit the text, press `Enter` to execute or `Esc` to cancel.

### Command mode

Press `Enter` to open the `:` prompt, then type a command:

- `answer-all` / `aa` / `всем` — reply all
- `move 1 3 5` / `mv 2,4` — move messages to folder (then pick folder)
- `delete 1 3 5` / `delete 1,2,3` — bulk delete by number
- `find <query>` / `поиск <запрос>` — search (regex supported)

Russian aliases work: `удалить`, `ответить`, `переслать`, `переместить`, `поиск`, `написать`.

### Message list format

```
[0]*!Договор на подпись
     2025-04-10 14:32  Иван Петров <ivan@example.com>
[1]  Отчёт за неделю
     2025-04-09 09:15  maria@company.ru
```

- `*` — unread, `!` — flagged (important), bold cyan — unread, bold — read
- Subject on first line, date + sender on second

### Real-time updates

tep uses IMAP IDLE to receive notifications from the server:
- **New messages** — yellow notification, message list refreshed automatically
- **Flag changes** (read/unread/flagged by another client) — list refreshed within 2 seconds
- **Deletions/moves by another client** — full list refresh with updated UIDs

### First run

```
$ ./tep
```

No accounts configured — go to Settings and create one. Server settings are auto-detected for Gmail, Yandex, Mail.ru, Outlook.

## Configuration

Settings are stored in `~/.config/tep/settings.json` (permissions `600`).

```json
{
  "editor": null,
  "downloads_dir": "~/Downloads",
  "accounts": [
    {
      "name": "Personal",
      "imap_server": "imap.gmail.com",
      "imap_port": 993,
      "smtp_server": "smtp.gmail.com",
      "smtp_port": 587,
      "login": "user@gmail.com",
      "password": "app-password"
    }
  ],
  "aliases": { ... }
}
```

- Config: `~/.config/tep/settings.json`
- Cache: `~/.cache/tep/cache.db` (SQLite — folders, message headers, flags)
- Logs: `~/.cache/tep/error.log`

## Project structure

```
src/
├── __main__.py       # Entry point, CLI args
├── app.py            # Main loop, screen stack, key dispatch
├── input.py          # Raw terminal input via os.read(), key reading
├── display.py        # List rendering, pagination, ANSI colors
├── commands.py       # Command registry, aliases, keyboard layout translation
├── config.py         # Settings management, server auto-detection
├── cache.py          # SQLite cache with migrations
├── idle.py           # IMAP IDLE watcher (background threads)
├── imap_client.py    # IMAP wrapper with auto-reconnect
├── smtp_client.py    # SMTP wrapper (STARTTLS/SSL)
├── mime_handler.py   # MIME parsing, system tool converters (lynx, pdftotext...)
├── utils.py          # String/date formatting, ANSI colors
└── screens/
    ├── base.py       # Screen base class, Action/ScreenResult
    ├── accounts.py   # Account list (main screen)
    ├── folders.py    # Folder list with cache
    ├── messages.py   # Message list, search results, new messages, bulk operations
    ├── reader.py     # Message reader with scrolling, move picker
    ├── attachment.py # Attachment viewer/saver, text view screen
    └── settings.py   # Settings, account CRUD
```

## License

MIT
