# mkdir

Create a new IMAP folder on the server.

Usage:
  mkdir Name                    — create folder in current account
  mkdir /1/Name                 — create folder by absolute path
  mkdir Parent/Child            — create nested folder

Examples:
  mkdir Archive                 — create "Archive" in current account
  mkdir /2/Work                 — create "Work" in account 2
  mkdir Projects/2024           — create "2024" inside "Projects"

When used inside a message list (folder), the new folder is
created as a subfolder of the current folder.
Slash in the name creates nested folders using the server's delimiter.