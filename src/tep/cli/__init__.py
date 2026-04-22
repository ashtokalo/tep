"""Command-line interface for non-interactive one-shot operations.

All paths are absolute and start with '/'.

Usage:
  tep ls                           -- list accounts
  tep ls /1                        -- list folders of account 1
  tep ls /1/Inbox                  -- list messages in Inbox
  tep ls /0                        -- new messages from all accounts
  tep cat /1/Inbox/0               -- show first message (by page index)
  tep cat /1/#12345                -- show message by IMAP UID
  tep rm /1/#12345                 -- delete message by UID
  tep rm /1/#12345 /1/#12346       -- delete multiple
  tep export /1/#12345 out.eml     -- save message as .eml
  tep export /1/#12345/* ./dir     -- save all attachments
  tep export /1/#12345/*.pdf ./dir -- save matching attachments
  tep discover user@example.com    -- auto-discover mail servers
  tep contacts-export              -- export contacts (json/vcard)
  tep contacts-import file         -- import contacts (json/vcard)
  tep contacts-search "query"      -- search contacts
  tep contacts-clear               -- clear contacts cache

Options:
  --page N         page number (default: 1)
  --page-size N    items per page (default: 10)
  --output text|json  output format (default: text)
"""

import sys

from tep.config import Config
from tep.i18n import _


def run_cli(args: list[str], config: Config, fmt: str = "text"):
    """Entry point for CLI mode (commands requiring accounts)."""
    from tep.cli._helpers import error, connect_all

    if not args:
        error(_("Usage: tep ls|cat|rm|mv|cp|export|search|grep [path] [options]"))
        return 1

    cmd = args[0]
    rest = args[1:]

    # Parse command-specific options
    page = 1
    page_size = 10
    preview = False
    output = fmt
    positional = []

    i = 0
    while i < len(rest):
        if rest[i] == "--page" and i + 1 < len(rest):
            page = int(rest[i + 1])
            i += 2
        elif rest[i] == "--page-size" and i + 1 < len(rest):
            page_size = int(rest[i + 1])
            i += 2
        elif rest[i] == "--preview":
            preview = True
            i += 1
        elif rest[i].startswith("--"):
            error(_("Unknown option: {opt}").format(opt=rest[i]))
            return 1
        else:
            positional.append(rest[i])
            i += 1

    connections = connect_all(config)
    try:
        if cmd == "ls":
            from tep.cli.ls import run
            return run(config, connections, positional, page, page_size, output, preview)
        elif cmd == "cat":
            from tep.cli.cat import run
            return run(config, connections, positional, output)
        elif cmd == "rm":
            from tep.cli.rm import run
            return run(config, connections, positional, output)
        elif cmd == "mv":
            from tep.cli.mv import run
            return run(config, connections, positional, output)
        elif cmd == "cp":
            from tep.cli.cp import run
            return run(config, connections, positional, output)
        elif cmd == "export":
            from tep.cli.export import run
            return run(config, connections, positional)
        elif cmd == "grep":
            from tep.cli.grep import run
            return run(config, connections, positional, page, page_size, output, preview)
        elif cmd == "search":
            from tep.cli.search import run
            return run(config, connections, positional, page, page_size, output, preview)
        elif cmd in ("mark-read", "mr"):
            from tep.cli.mark import run_seen
            return run_seen(config, connections, positional, output, seen=True)
        elif cmd in ("mark-unread", "mur"):
            from tep.cli.mark import run_seen
            return run_seen(config, connections, positional, output, seen=False)
        elif cmd in ("mark-important", "mi"):
            from tep.cli.mark import run_flagged
            return run_flagged(config, connections, positional, output, flagged=True)
        elif cmd in ("mark-not-important", "mni"):
            from tep.cli.mark import run_flagged
            return run_flagged(config, connections, positional, output, flagged=False)
        elif cmd == "mkdir":
            from tep.cli.mkdir import run
            return run(config, connections, positional, output)
        else:
            error(_("Unknown command: {cmd}").format(cmd=cmd))
            return 1
    finally:
        for c in connections.values():
            c.disconnect()


def run_cli_discover(args: list[str], fmt: str = "text") -> int:
    """Run discover command."""
    from tep.cli.discover import run
    return run(args, fmt)


def run_cli_contacts(cmd: str, args: list[str], fmt: str = "text") -> int:
    """Run contacts-* commands."""
    from tep.cli.contacts import run
    return run(cmd, args, fmt)
