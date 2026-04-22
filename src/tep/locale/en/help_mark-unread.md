# mark-unread

Mark messages as unread (removes the IMAP \Seen flag).
Quick key: u  |  Alias: mur

Usage:
  mark-unread N [N...]          — mark messages by page index
  mark-unread /1/INBOX/#123     — mark message by path

Examples:
  mark-unread 2                 — mark message 2 as unread
  mark-unread 0 1 3             — mark several messages as unread

Quick key u: in reader — immediate toggle; in list — prefills command.
Works in message lists and search results.