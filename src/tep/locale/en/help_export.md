# export

Save messages as .eml files to disk.
Quick key: x

Usage:
  export                        — current message to downloads dir (reader)
  export N [N...]               — messages by index to downloads dir
  export /1/INBOX/#123          — message by path to downloads dir
  export /1/INBOX/#123 ~/m.eml  — message to specific file
  export ~/mail.eml             — current message to specific file (reader)

Examples:
  export                        — save current message to ~/Downloads/
  export 0 3 5                  — save three messages to downloads dir
  export /1/INBOX/#123 ~/backup.eml — save to a specific path

Files are named <UID>-<subject>.eml to avoid overwrites.
Default download directory is configured in settings.