# mark-important

Mark messages as important (sets the IMAP \Flagged flag).
Quick key: i  |  Alias: mi

Usage:
  mark-important N [N...]       — mark messages by page index
  mark-important /1/INBOX/#123  — mark message by path

Examples:
  mark-important 0 2            — mark messages 0 and 2 as important
  mark-important /1/INBOX/#123  — mark by path

To remove the flag, use mark-not-important (alias: mni).
Quick key i: in reader — immediate toggle; in list — prefills command.