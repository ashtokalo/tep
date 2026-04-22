"""CLI commands: contacts-export, contacts-import, contacts-search, contacts-clear."""

import json
import sys

from tep.i18n import _


def _parse_vcard_stream(text: str) -> list[tuple[str, str]]:
    """Parse vCard stream into [(email, name)] pairs.
    Handles multiple vCards concatenated. Ignores all fields except
    FN, N, and EMAIL."""
    contacts = []
    name = ""
    emails = []
    in_card = False
    for line in text.splitlines():
        line = line.strip()
        upper = line.upper()
        if upper == "BEGIN:VCARD":
            in_card = True
            name = ""
            emails = []
            continue
        if upper == "END:VCARD":
            in_card = False
            for em in emails:
                contacts.append((em, name))
            continue
        if not in_card:
            continue
        if upper.startswith("FN:") or upper.startswith("FN;"):
            val = line.split(":", 1)[1].strip() if ":" in line else ""
            if val:
                name = val
            continue
        if (upper.startswith("N:") or upper.startswith("N;")) and not name:
            val = line.split(":", 1)[1].strip() if ":" in line else ""
            parts = val.split(";")
            last = parts[0].strip() if len(parts) > 0 else ""
            first = parts[1].strip() if len(parts) > 1 else ""
            if first and last:
                name = f"{first} {last}"
            elif last:
                name = last
            elif first:
                name = first
            continue
        if upper.startswith("EMAIL:") or upper.startswith("EMAIL;"):
            val = line.split(":", 1)[1].strip() if ":" in line else ""
            if val:
                emails.append(val.lower())
    return contacts


def _format_vcard(email: str, name: str) -> str:
    """Format a single contact as vCard 3.0."""
    lines = ["BEGIN:VCARD", "VERSION:3.0"]
    if name:
        lines.append(f"FN:{name}")
        parts = name.rsplit(None, 1)
        if len(parts) == 2:
            lines.append(f"N:{parts[1]};{parts[0]};;;")
        else:
            lines.append(f"N:{name};;;;")
    else:
        lines.append(f"FN:{email}")
        lines.append(f"N:{email};;;;")
    lines.append(f"EMAIL:{email}")
    lines.append("END:VCARD")
    return "\n".join(lines)


def run(cmd: str, args: list[str], fmt: str = "text") -> int:
    """Dispatch contacts-* commands."""
    from tep.cache import Cache

    if cmd == "contacts-export":
        dedup = any(a in ("--deduplicate", "-dd") for a in args)
        cache = Cache()
        cache.open()
        results = cache.all_contacts()
        cache.close()
        if dedup:
            seen = set()
            unique = []
            for email, name in results:
                if email not in seen:
                    seen.add(email)
                    unique.append((email, name))
            results = unique
        if fmt == "json":
            data = [{"email": e, "name": n} for e, n in results]
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            for email, name in results:
                print(_format_vcard(email, name))
                print()
        return 0

    if cmd == "contacts-import":
        if args:
            path = args[0]
            try:
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()
            except Exception as e:
                print(_("Read error: {e}").format(e=e), file=sys.stderr)
                return 1
        else:
            if sys.stdin.isatty():
                print(_("Usage: tep contacts-import <file>"),
                      file=sys.stderr)
                print("  " + _("or: cat contacts.vcf | tep contacts-import"),
                      file=sys.stderr)
                return 1
            content = sys.stdin.read()

        stripped = content.strip()
        if stripped.startswith("[") or stripped.startswith("{"):
            data = json.loads(stripped)
            if isinstance(data, dict):
                data = [data]
            contacts = [(d["email"], d.get("name", "")) for d in data
                        if "email" in d]
        else:
            contacts = _parse_vcard_stream(content)

        if not contacts:
            print(_("No contacts found in file."), file=sys.stderr)
            return 1

        cache = Cache()
        cache.open()
        cache.add_contacts(contacts)
        cache.close()
        print(_("Imported: {count} contacts").format(count=len(contacts)))
        return 0

    if cmd == "contacts-search":
        if not args:
            print(_("Usage: tep contacts-search <query>"), file=sys.stderr)
            return 1
        query = " ".join(args)
        cache = Cache()
        cache.open()
        results = cache.search_contacts(query, limit=50)
        cache.close()
        if fmt == "json":
            data = [{"email": e, "name": n} for e, n in results]
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            if not results:
                print(_("Nothing found."))
                return 0
            for email, name in results:
                print(_format_vcard(email, name))
                print()
        return 0

    if cmd == "contacts-clear":
        cache = Cache()
        cache.open()
        cache._conn.execute("DELETE FROM contacts")
        cache._conn.commit()
        count = cache._conn.execute("SELECT changes()").fetchone()[0]
        cache.close()
        print(_("Deleted: {count} contacts").format(count=count))
        return 0

    print(_("Unknown command: {cmd}").format(cmd=cmd), file=sys.stderr)
    return 1
