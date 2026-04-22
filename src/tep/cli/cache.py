"""CLI command: tep cache [clean]"""

import json

from tep.i18n import _


def run(args: list[str], fmt: str = "text") -> int:
    from tep.cache import Cache

    sub = args[0].lower() if args else ""

    cache = Cache()
    cache.open()

    if sub == "clean":
        cache.clear()
        cache.close()
        if fmt == "json":
            print(json.dumps({"status": "cleared"}, ensure_ascii=False))
        else:
            print(_("Cache cleared."))
        return 0

    # Stats
    stats = cache.get_stats()
    cache.close()

    if fmt == "json":
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    else:
        size_mb = stats["file_size_bytes"] / (1024 * 1024)
        print(f"{_('Size:')} {size_mb:.1f} MB")
        for table, count in stats["tables"].items():
            print(f"  {table}: {count}")
    return 0
