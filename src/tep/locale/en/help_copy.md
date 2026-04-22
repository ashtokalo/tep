# copy

Copy messages to another folder (same or cross-account).
Originals are kept in place.

Usage:
  copy N [N...] [/path]         — copy messages (picker if no path)
  copy /1/INBOX/#123 /1/Backup  — copy message to folder

Examples:
  copy 0 3                      — copy messages 0 and 3 (opens folder picker)
  copy 1 /1/Archive             — copy message 1 to Archive directly
  copy /1/INBOX/#123 /2/INBOX   — copy message to another account

Without a target path, an interactive folder picker opens.