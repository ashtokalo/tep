"""CLI command: tep discover <email>"""

import json
import sys


def run(args: list[str], fmt: str = "text") -> int:
    """Auto-discover mail server settings for an email address."""
    if not args or "@" not in args[0]:
        from tep.i18n import _
        print(_("Usage: tep discover <email>"), file=sys.stderr)
        return 1

    email = args[0]
    from tep.services.discover import discover
    result = discover(email)

    if fmt == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"IMAP:  {result['imap_server'] or ''}:{result['imap_port'] or ''}")
        print(f"SMTP:  {result['smtp_server'] or ''}:{result['smtp_port'] or ''}")
        print(f"MX:    {result['mx_server'] or ''}")
    return 0
