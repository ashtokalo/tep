# verify

Verify PGP signature on a message. If the signing key is missing,
offers to download it from a keyserver.

Usage:
  verify                        — verify current message (in reader)
  verify /1/INBOX/#123          — verify message by path

Examples:
  verify                        — check PGP signature on open message
  verify /1/INBOX/#500          — verify specific message

Supports both MIME (multipart/signed) and inline PGP signatures.
If the key is not in your keyring, tep offers to fetch it from
a public keyserver and re-verify automatically.