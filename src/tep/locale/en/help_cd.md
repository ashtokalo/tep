# cd

Navigate between screens: accounts, folders, messages.

Usage:
  cd /                          — main screen (account list)
  cd /N                         — account N (folders)
  cd /N/Folder                  — open folder by name
  cd /0                         — new messages from all accounts
  cd ..                         — go up one level
  cd ../Folder                  — up one level, then into folder

Examples:
  cd /                          — go to main screen
  cd /1                         — go to account 1 folders
  cd /1/INBOX                   — open INBOX of account 1
  cd ..                         — back to parent (folder list or accounts)
  cd ../Spam                    — go up one level, then enter Spam
  cd ../../1/INBOX              — go up two levels, then to /1/INBOX

All absolute paths start with /. Account numbers are 1-based.
Account 0 is the special "new messages" pseudo-account.