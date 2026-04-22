# grep

Client-side regex search over From and Subject fields.
Slower than search but supports regular expressions.
Quick key: g

Usage:
  grep pattern                  — search in current folder
  grep pattern                  — from folder list: search all folders

Examples:
  grep john@example             — find messages from john
  grep ^Re:                     — find replies (subject starts with Re:)
  grep invoice|receipt          — find invoices or receipts

Context-dependent behavior:
  - In message list: grep within current folder
  - In search results: nested grep within results
  - In folder list: grep across all folders in account

Results open in a separate screen with full navigation.
Pattern is matched against From and Subject (case-insensitive).