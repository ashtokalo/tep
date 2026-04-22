# delete

Delete messages by index or path. Delete empty IMAP folders.
Quick key: d

Usage:
  delete N [N...]               — delete messages by page index
  delete /1/INBOX/#123          — delete message by path
  delete /1/OldFolder           — delete empty folder

Examples:
  delete 0 3                    — delete messages 0 and 3 from current page
  delete /1/INBOX/#123 /1/INBOX/#456 — delete two messages by UID
  delete /1/Trash               — delete the empty "Trash" folder

Confirmation is always requested before deletion.