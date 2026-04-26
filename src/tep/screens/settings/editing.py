"""Editing settings screen — editor, HTML compose mode, HTML template."""

import os

from tep.config import Config, get_config_dir
from tep.display import render_hint, render_list_items, writeln
from tep.i18n import _
from tep.input import read_input_cooked
from tep.screens.base import Screen, ScreenResult
from tep.utils import green


_HTML_MODES = ["always", "reply", "manual"]
_HTML_LABELS = {"always": "always", "reply": "only in reply", "manual": "only manually"}


class EditingSettingsScreen(Screen):
    def __init__(self, config: Config):
        self.config = config
        self.page = 0
        self.total_pages = 0

    def get_breadcrumb(self):
        return [_("settings"), _("editing")]

    def render(self):
        html_label = _(_HTML_LABELS.get(self.config.html_compose, "only manually"))
        tpl_path = get_config_dir() / "html_template.html"
        tpl_status = green(_("custom")) if tpl_path.exists() else _("default")
        rows = [
            _("External editor: {editor}").format(editor=self.config.get_editor()),
            _("Create HTML version: {mode}").format(mode=html_label),
            _("HTML template: {status}").format(status=tpl_status),
        ]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key):
        if key == "0":
            return self._edit_editor()
        if key == "1":
            return self._cycle_html_compose()
        if key == "2":
            return self._edit_template()
        return ScreenResult.none()

    def _edit_editor(self) -> ScreenResult:
        editor = read_input_cooked(
            _("Editor [{editor}]: ").format(editor=self.config.get_editor()))
        if editor:
            self.config.editor = editor
            self.config.save()
            writeln(_("Saved."))
        return ScreenResult.none()

    def _cycle_html_compose(self) -> ScreenResult:
        try:
            idx = _HTML_MODES.index(self.config.html_compose)
        except ValueError:
            idx = 2
        self.config.html_compose = _HTML_MODES[(idx + 1) % len(_HTML_MODES)]
        self.config.save()
        return ScreenResult.none()

    def _edit_template(self) -> ScreenResult:
        from tep.services.html_compose import get_default_template
        tpl_path = get_config_dir() / "html_template.html"
        # Create file with default content if it doesn't exist
        if not tpl_path.exists():
            tpl_path.parent.mkdir(parents=True, exist_ok=True)
            tpl_path.write_text(get_default_template(), encoding="utf-8")
        editor = self.config.get_editor()
        os.system(f"{editor} {tpl_path}")
        # If content equals default, remove the file (use built-in)
        try:
            content = tpl_path.read_text(encoding="utf-8")
            if content.strip() == get_default_template().strip():
                tpl_path.unlink()
                writeln(_("Template reset to default."))
            else:
                writeln(_("Saved."))
        except Exception:
            pass
        return ScreenResult.none()

    def get_hint(self):
        return _("q:back h:help")
