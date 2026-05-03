"""Data storage settings screen."""

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
from tep.input import confirm, path_completer, read_input_cooked
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, green, red, yellow


class StorageSettingsScreen(Screen):
    def __init__(self, config: Config, cache=None):
        self.config = config
        self.cache = cache
        self.page = 0
        self.total_pages = 0

    def get_breadcrumb(self):
        return [_("Settings"), _("Data storage")]

    def render(self):
        # Current cache size
        size_str = "?"
        if self.cache:
            stats = self.cache.get_stats()
            size_mb = stats["file_size_bytes"] / (1024 * 1024)
            size_str = f"{size_mb:.1f} MB"

        limit = self.config.cache_max_mb
        limit_str = f"{limit} MB" if limit > 0 else _("unlimited")

        bodies = green(_("yes")) if self.config.cache_bodies else _("no")
        encrypted = green(_("yes")) if self.config.cache_encrypted else _("no")

        rows = [
            _("Downloads folder: {path}").format(path=self.config.downloads_dir),
            _("Size limit: {limit} (current: {size})").format(
                limit=limit_str, size=size_str),
            _("Cache message bodies: {value}").format(value=bodies),
            _("Encrypt cache: {value}").format(value=encrypted),
            _("View cache statistics"),
            red(_("Clear all cache")),
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return self._edit_downloads()
        if key == "1":
            return self._edit_limit()
        if key == "2":
            return self._toggle_bodies()
        if key == "3":
            return self._toggle_encrypted()
        if key == "4":
            return self._show_stats()
        if key == "5":
            return self._clear_cache()
        return ScreenResult.none()

    def _edit_downloads(self) -> ScreenResult:
        path = read_input_cooked(_("Downloads folder: "),
                                 prefill=self.config.downloads_dir,
                                 completer=path_completer, multival=False)
        if path:
            self.config.downloads_dir = path
            self.config.save()
            writeln(_("Saved."))
        return ScreenResult.none()

    def _edit_limit(self) -> ScreenResult:
        v = read_input_cooked(
            _("Size limit, MB (0 = unlimited): "),
            prefill=str(self.config.cache_max_mb))
        if v is None:
            return ScreenResult.none()
        v = v.strip()
        if not v:
            return ScreenResult.none()
        try:
            self.config.cache_max_mb = max(0, int(v))
        except ValueError:
            writeln(red(_("Invalid value: {value}").format(value=v)))
            return ScreenResult.none()
        self.config.save()
        writeln(_("Saved."))
        return ScreenResult.none()

    def _toggle_bodies(self) -> ScreenResult:
        self.config.cache_bodies = not self.config.cache_bodies
        self.config.save()
        status = _("enabled") if self.config.cache_bodies else _("disabled")
        writeln(_("Cache message bodies: {status}").format(status=status))
        return ScreenResult.none()

    def _toggle_encrypted(self) -> ScreenResult:
        self.config.cache_encrypted = not self.config.cache_encrypted
        self.config.save()
        status = _("enabled") if self.config.cache_encrypted else _("disabled")
        writeln(_("Encrypt cache: {status}").format(status=status))
        if self.config.cache_encrypted:
            writeln(dim(_("New data will be encrypted. Existing data stays as-is.")))
        confirm(_("Press any key"))
        return ScreenResult.none()

    def _show_stats(self) -> ScreenResult:
        return self.handle_command("cache")

    def _clear_cache(self) -> ScreenResult:
        return self.handle_command("cache clean")

    def get_hint(self):
        return _("q:back h:help")
