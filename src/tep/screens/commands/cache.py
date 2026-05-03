"""Command: cache — view cache stats or clean.

Usage: cache        — show cache statistics
       cache clean  — clear all cache data
"""

from tep.display import writeln
from tep.i18n import _
from tep.input import confirm
from tep.screens.base import ScreenResult
from tep.utils import bold, dim, green, red


def run(ctx, cmd: str, args: str) -> ScreenResult:
    sub = args.strip().lower()

    if sub == "clean":
        return _clean(ctx)

    return _stats(ctx)


def _stats(ctx) -> ScreenResult:
    if not ctx.cache:
        writeln(red(_("No cache")))
        return ScreenResult.none()
    stats = ctx.cache.get_stats()
    size_mb = stats["file_size_bytes"] / (1024 * 1024)
    writeln(bold(_("Cache statistics:")))
    writeln(f"  {_('File:')} {ctx.cache._db_path}")
    writeln(f"  {_('Size:')} {size_mb:.1f} MB")
    writeln(f"  {_('Limit:')} {ctx.config.cache_max_mb} MB")
    for table, count in stats["tables"].items():
        writeln(f"  {table}: {count}")
    confirm(_("Press any key"))
    return ScreenResult.none()


def _clean(ctx) -> ScreenResult:
    if not ctx.cache:
        writeln(red(_("No cache")))
        return ScreenResult.none()
    if not confirm(_("Clear all cache? (y/n)")):
        return ScreenResult.none()
    ctx.cache.clear()
    writeln(green(_("Cache cleared.")))
    confirm(_("Press any key"))
    return ScreenResult.none()
