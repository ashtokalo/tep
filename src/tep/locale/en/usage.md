╭───────╮  Tekstovaya elektronnaya pochta
│╲_____╱│
╰───────╯  version {version}

Interactive mode (paths start with /):
  tep                        launch TUI
  tep /1                     open account 1
  tep /1/Inbox               open Inbox of account 1
  tep /0                     go to new messages

Command line (# — IMAP UID; path always starts with /):
  tep ls                        list accounts
  tep ls /1                     list folders of account 1
  tep ls /1/Inbox               list messages in folder
  tep ls /0                     new messages from all accounts
  tep cat /1/#12345             show message by UID
  tep cat /1/Inbox/0            show first message on page
  tep rm /1/#12345 [...]        delete messages by UID
  tep mv /1/#12345 /1/Archive   move message to folder
  tep cp /1/#12345 /1/Archive   copy message to folder
  tep mr /1/#12345 [...]        mark as read (mark-read)
  tep mur /1/#12345 [...]       mark as unread (mark-unread)
  tep mi /1/#12345 [...]        mark as important (mark-important)
  tep mni /1/#12345 [...]       unmark important (mark-not-important)
  tep export /1/#12345 [name]   save message as .eml
  tep export /1/#12345/* [path] save all attachments
  tep export /1/#12345/*.pdf .  save attachments by mask
  tep search "text"             server-side IMAP search (fast) across all accounts
  tep search "text" /1          server search in account 1 (all folders)
  tep search "text" /1/Inbox    server search in specific folder
  tep grep "regex"              client-side regex search by From/Subject
  tep grep "regex" /1/Inbox     same in specific folder
  tep mkdir /1/NewFolder        create folder
  tep discover user@example.com auto-detect servers for email
  tep contacts-export           export address book (json/vcard)
  tep contacts-import file      import address book (json/vcard)
  tep contacts-search "query"   search address book
  tep preview file.pdf          preview file as text (pdf/docx/xlsx/html/eml/ics/...)

Global options:
  -f, --format json|text    output format (default json)
  --version                 version
  --help                    this help

Command options:
  --page N                  page number (default 1)
  --page-size N             page size (default 10)