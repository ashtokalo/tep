# forward

Forward a message with its attachments to a new recipient.
Quick key: f

Usage:
  forward [N]                   — forward message by index
  forward /1/INBOX/#123         — forward message by path

Examples:
  forward                       — forward current message (in reader)
  forward 2                     — forward message 2 from the list

Opens interactive compose with the original message body quoted
and attachments preserved. Enter recipient address, edit text
in $EDITOR if needed, then send or save as draft.