# reply

Reply to a message. Opens interactive compose with prefilled fields.
Quick key: r (reply), a (reply-all)

Usage:
  reply [N]                     — reply to message by index
  reply /1/INBOX/#123           — reply to message by path
  reply 0 Thanks!               — quick reply with inline text
  reply-all [N]                 — reply to all recipients

Examples:
  reply                         — reply to current message (in reader)
  reply 2                       — reply to message 2 from the list
  reply 0 Got it, thanks        — send quick reply without opening editor
  reply-all 0                   — reply to all recipients

Quick reply skips the editor: text is sent with signature and quoted
original. Full reply opens $EDITOR for body, then shows preview menu.