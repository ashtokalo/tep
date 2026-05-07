"""Attachment action screen: view or save."""

import os

from tep.config import Config
from tep.i18n import _
from tep.display import render_hint, render_list_items, writeln
from tep.input import path_completer, read_input_cooked
from tep.mime_handler import Attachment, can_view, convert_for_viewing, save_attachment
from tep.screens.base import Screen, ScreenResult
from tep.utils import format_size, green, red, yellow


class AttachmentScreen(Screen):
    def __init__(self, config: Config, attachment: Attachment,
                 parent_crumbs: list[str]):
        self.config = config
        self.attachment = attachment
        self._crumbs = parent_crumbs
        self._actions: list[tuple[str, str]] = []  # (label, action_id)
        self._build_actions()

    def _build_actions(self):
        self._actions = []
        if can_view(self.attachment.content_type, self.attachment.filename):
            tool = ""
            from tep.mime_handler import _effective_type
            ct = _effective_type(self.attachment.content_type, self.attachment.filename)
            tools = {
                "text/html": "html2text",
                "application/pdf": "pdftotext",
                "application/json": "json",
                "text/xml": "xml",
                "text/csv": _("text"),
                "text/plain": _("text"),
                "text/markdown": "markdown",
            }
            from tep.mime_handler import _OFFICE_TYPES
            if ct.startswith("image/"):
                tool = "ascii-art"
            elif ct in _OFFICE_TYPES:
                tool = "libreoffice/pandoc"
            elif ct in ("message/rfc822", "application/mbox"):
                tool = "email"
            elif ct == "text/calendar":
                tool = "calendar"
            else:
                tool = tools.get(ct, _("text"))
            self._actions.append((_("View ({tool})").format(tool=tool), "view"))
        # GPG key import
        ct = self.attachment.content_type.lower()
        fn = self.attachment.filename.lower()
        if ct == "application/pgp-keys" or fn.endswith(".asc") and ct in (
                "application/pgp-keys", "application/octet-stream"):
            self._actions.append((_("Import GPG key"), "import_key"))
        self._actions.append((_("Save to file"), "save"))

    def get_breadcrumb(self) -> list[str]:
        return self._crumbs + [self.attachment.filename]

    def render(self):
        att = self.attachment
        writeln(f"{att.filename} ({format_size(att.size)}, {att.content_type})")

        rows = [label for label, _ in self._actions]
        render_list_items(rows)
        render_hint(self.get_hint())

    def handle_key(self, key: str) -> ScreenResult:
        if key.isdigit():
            idx = int(key)
            if 0 <= idx < len(self._actions):
                _, action_id = self._actions[idx]
                if action_id == "view":
                    return self._view()
                elif action_id == "import_key":
                    return self._import_gpg_key()
                elif action_id == "save":
                    return self._save()
        return ScreenResult.none()

    def _view(self) -> ScreenResult:
        from tep.display import render_status
        render_status(_("(loading...)"))
        text = convert_for_viewing(self.attachment)
        if text:
            from tep.screens.text_view import TextViewScreen
            return ScreenResult.push(TextViewScreen(
                self.attachment.filename, text, self._crumbs,
            ))
        writeln(red(_("Failed to convert for viewing")))
        return ScreenResult.none()

    def _import_gpg_key(self) -> ScreenResult:
        from tep.input import confirm
        from tep.services.gpg import (
            gpg_available, inspect_key_file, has_public_key, import_key,
        )
        if not gpg_available():
            writeln(red(_("GPG is not installed.")))
            confirm(_("Press any key"))
            return ScreenResult.none()

        data = self.attachment.data
        keys = inspect_key_file(data)
        if not keys:
            writeln(red(_("Failed to recognize key in file.")))
            confirm(_("Press any key"))
            return ScreenResult.none()

        writeln(_("Keys in file:"))
        all_exist = True
        for k in keys:
            email = ""
            uid = k["uid"]
            if "<" in uid and ">" in uid:
                email = uid.split("<")[1].rstrip(">").strip()
            exists = has_public_key(email) if email else False
            if exists:
                status = green(_("already exists"))
            else:
                status = yellow(_("new"))
                all_exist = False
            writeln(f"  {k['keyid'][-8:]} {uid} [{status}]")

        if all_exist:
            writeln(green(_("All keys already imported.")))
            confirm(_("Press any key"))
            return ScreenResult.none()

        if not confirm(_("Import? (y/n)")):
            return ScreenResult.none()

        ok, msg = import_key(data)
        if ok:
            writeln(green(_("Key imported.")))
        else:
            writeln(red(_("Import error: {error}").format(error=msg[:200])))
        confirm(_("Press any key"))
        return ScreenResult.none()

    def _save(self) -> ScreenResult:
        default_path = os.path.expanduser(
            f"{self.config.downloads_dir}/{self.attachment.filename}"
        )
        path = read_input_cooked(_("Save to: "), prefill=default_path,
                                 completer=path_completer, multival=False)
        if path is None:
            return ScreenResult.none()
        if not path:
            path = default_path

        expanded = os.path.expanduser(path)
        if os.path.exists(expanded):
            from tep.input import confirm
            if not confirm(_("File exists. Overwrite? (y/n)")):
                writeln(_("Cancelled."))
                return ScreenResult.none()

        os.makedirs(os.path.dirname(expanded) or ".", exist_ok=True)
        err = save_attachment(self.attachment, expanded)
        if err:
            writeln(red(err))
        else:
            writeln(_("Saved to {path}").format(path=path))

        return ScreenResult.none()

    def get_hint(self) -> str:
        return _("q:back h:help")
