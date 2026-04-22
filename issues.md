# Known Issues

## Architecture

- **IDLE watcher uses imaplib internals** — `_new_tag()`, `readline()`, `send()` are private API and may break with Python updates.

## Functionality

- **No folder hierarchy** — IMAP folder delimiter is parsed for operations (create/rename) but folder list is flat. Nested folders display as full paths.
- **No sorting options** — messages always sorted newest-first by UID order.
- **No OAuth2** — Gmail/Office365 app passwords may be deprecated. OAuth2 needed for long-term support.
- **HTML compose** — outgoing mail is plain text only. Cannot reply in HTML format.

## UX

- **No progress indicator for page loading** — "Загрузка..." shown but no progress percentage for large folders.

## Robustness

- **No graceful handling of disk full** — SQLite cache and config writes will crash if disk is full.
- **Editor temp files** — compose creates temp `.eml` files that may persist if app crashes.

## Security

- **`/etc/machine-id` world-readable** — password encryption is binding to machine but any local user with same UID can decrypt. This is by design (protection against config leak, not local attack).
- **No OAuth2** — see Functionality section.
- **Editor temp files** — see Robustness section.
