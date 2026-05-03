Message list keys:
  0-9         Select message
  j/Down/Space  Next page
  k/Up        Previous page
  PgDn        +10 pages
  PgUp        -10 pages
  b/Home      First page (begin)
  e/End       Last page (end)
  d           Delete
  r           Reply
  a           Reply all
  f           Forward
  c           Compose new message
  m           Move to folder
  u           Mark unread (prefills command)
  i           Mark important (prefills command)
  x           Export/save
  s           Search — server-side IMAP text search
  g           Grep — client-side regex (sender, subject)
  l           Check linked messages
  q/Escape    Back
  h           This help

Command mode (:):
  delete 1 3 5        Delete messages
  move 1 3 5          Move to folder (opens picker)
  move 1 3 ../Archive Move to folder (direct)
  copy 1 3 /1/Backup  Copy messages
  mark-read 1 3       Mark as read
  mark-unread 1 3     Mark as unread
  mark-important 1 3  Mark as important
  search text         Server-side IMAP search
  grep text           Client-side regex search
  compose             Compose new message
  cd /1/Folder        Navigate to folder