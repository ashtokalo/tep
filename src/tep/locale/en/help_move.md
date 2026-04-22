# move

Move messages to another folder (same or cross-account). Rename folders.
Quick key: m

Usage:
  move N [N...] [/path]         — move messages (picker if no path)
  move /1/INBOX/#123 /1/Archive — move message to folder
  move /1/OldName /1/NewName    — rename folder

Examples:
  move 1 3                      — move messages 1 and 3 (opens folder picker)
  move 0 /1/Archive             — move message 0 to Archive directly
  move /1/INBOX/#123 ../Spam    — move message using relative path
  move /1/Work /1/Projects      — rename folder "Work" to "Projects"

Without a target path, an interactive folder picker opens.
Cross-account moves copy the message and delete the original.