Navigation (instant keys):
  0-9         Select list item
  j/Down/Space  Next page / scroll down
  k/Up        Previous page / scroll up
  PgDn        +10 pages
  PgUp        -10 pages
  b/Home      First page (begin)
  e/End       Last page (end)
  Right/n     Next message
  Left/p      Previous message
  q/Escape    Back / quit
  t           Main screen (top)
  h           This help

Actions (enter command mode with prefill):
  d           delete — delete (in list: delete 1 3 5)
  r           reply — reply
  a           reply-all — reply to all
  f           forward — forward
  x           export — save (path prefilled)
  c           compose — write new message
  m           move — move (in reader: folder picker immediately)
  u           mark-unread — mark as unread (reader: immediate, list: prefill)
  i           mark-important — mark as important (reader: immediate, list: prefill)
  s           search — server-side IMAP text search (fast)
  g           grep — client-side regex search (sender, subject)

Command mode (Enter -> : -> text -> Enter):
  reply-all                   Reply to all
  move 1 3 5                  Move several messages to folder
  copy 1 3 /1/Archive         Copy messages (like move, but keep originals)
  mark-read 1 3 5             Mark messages as read
  mark-unread 1 3 5           Mark messages as unread
  mark-important 1 3          Mark messages as important (\Flagged)
  mark-not-important 1 3      Unmark important
  delete 1 3 5                Delete several messages
  search text                 Server-side IMAP search (fast, full message text)
  grep text                   Client-side regex search by sender and subject
  cd /1/Inbox                 Go to folder (absolute path starts with /)
  cd ..  /  cd ../spam        Go up one level / up one level + enter spam
  cd /                        Main screen (account list)
  cd /0                       New messages from all accounts
  (Esc — cancel, Left/Right cursor, Ctrl+Left/Right by word, Up/Down history)