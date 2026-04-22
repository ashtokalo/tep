# mark-read

Mark messages as read (sets the IMAP \Seen flag).
Alias: mr

Usage:
  mark-read N [N...]            — mark messages by page index
  mark-read /1/INBOX/#123       — mark message by path

Examples:
  mark-read 0 1 3               — mark messages 0, 1, 3 as read
  mark-read /1/INBOX/#123 /1/INBOX/#456 — mark by path

Works in message lists and search results.