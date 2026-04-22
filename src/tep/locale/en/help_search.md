# search

Server-side IMAP TEXT search. Searches the full message text
including body, headers, and attachments (fast, done by server).
Quick key: s

Usage:
  search query                  — search in current folder
  search query                  — from folder list: search all folders

Examples:
  search invoice                — find messages containing "invoice"
  search meeting tomorrow       — search for phrase

Context-dependent behavior:
  - In message list: search within current folder
  - In search results: nested search within results
  - In folder list: search across all folders in account

Results open in a separate screen with full navigation.
Nested searches narrow the parent result set.