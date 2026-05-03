"""View settings screen — message preview, linked check, prefetch."""

from tep.config import Config
from tep.display import render_hint, render_list_items
from tep.i18n import _
from tep.screens.base import Screen, ScreenResult
from tep.utils import green


_LINKED_MODES = ["none", "quick", "full"]
_LINKED_LABELS = {"none": "off", "quick": "quick", "full": "full"}


class ViewSettingsScreen(Screen):
    def __init__(self, config: Config):
        self.config = config
        self.page = 0
        self.total_pages = 0

    def get_breadcrumb(self):
        return [_("Settings"), _("View")]

    def render(self):
        preview = green(_("on")) if self.config.message_list_preview else _("off")
        linked = _(_LINKED_LABELS.get(self.config.linked_check, "quick"))
        prefetch = green(_("on")) if self.config.prefetch else _("off")
        rows = [
            _("Message preview: {status}").format(status=preview),
            _("Linked check: {mode}").format(mode=linked),
            _("Prefetch: {status}").format(status=prefetch),
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            self.config.message_list_preview = not self.config.message_list_preview
            self.config.save()
            return ScreenResult.none()
        if key == "1":
            try:
                idx = _LINKED_MODES.index(self.config.linked_check)
            except ValueError:
                idx = 1
            self.config.linked_check = _LINKED_MODES[(idx + 1) % len(_LINKED_MODES)]
            self.config.save()
            return ScreenResult.none()
        if key == "2":
            self.config.prefetch = not self.config.prefetch
            self.config.save()
            return ScreenResult.none()
        return ScreenResult.none()

    def get_hint(self):
        return _("q:back h:help")
