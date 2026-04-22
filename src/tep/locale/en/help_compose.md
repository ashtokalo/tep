# compose

Write a new message or continue editing a draft.
Quick key: c

Usage:
  compose                       — start blank message
  compose N                     — edit draft by index (in Drafts folder)
  compose /1/Drafts/#123        — edit draft by path

Examples:
  compose                       — new message from scratch
  compose 0                     — open draft 0 for editing

New message flow: enter To, Cc, Subject, then edit body in $EDITOR.
Preview menu: send, edit text, edit fields, add/remove attachments,
toggle priority, toggle read receipt, save draft.

Editing a draft goes straight to the preview menu.
After send or re-save, the old draft is automatically deleted.