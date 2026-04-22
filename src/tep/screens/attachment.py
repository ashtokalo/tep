"""Attachment action screen: view or save."""

import os

from tep.config import Config
from tep.display import render_hint, render_list_items, writeln
from tep.input import read_input_cooked
from tep.mime_handler import Attachment, can_view, convert_for_viewing, save_attachment
from tep.screens.base import Screen, ScreenResult
from tep.utils import dim, format_size, green, red, yellow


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
                "text/csv": "текст",
                "text/plain": "текст",
                "text/markdown": "markdown",
            }
            if ct.startswith("image/"):
                tool = "ascii-art"
            else:
                tool = tools.get(ct, "текст")
            self._actions.append((f"Просмотреть ({tool})", "view"))
        # GPG key import
        ct = self.attachment.content_type.lower()
        fn = self.attachment.filename.lower()
        if ct == "application/pgp-keys" or fn.endswith(".asc") and ct in (
                "application/pgp-keys", "application/octet-stream"):
            self._actions.append(("Импортировать GPG-ключ", "import_key"))
        self._actions.append(("Сохранить в файл", "save"))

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
        text = convert_for_viewing(self.attachment)
        if text:
            from tep.screens.text_view import TextViewScreen
            return ScreenResult.push(TextViewScreen(
                self.attachment.filename, text, self._crumbs,
            ))
        writeln(red("Не удалось преобразовать для просмотра"))
        return ScreenResult.none()

    def _import_gpg_key(self) -> ScreenResult:
        from tep.input import confirm
        from tep.services.gpg import (
            gpg_available, inspect_key_file, has_public_key, import_key,
        )
        if not gpg_available():
            writeln(red("GPG не установлен."))
            confirm("Нажмите Enter")
            return ScreenResult.none()

        data = self.attachment.data
        keys = inspect_key_file(data)
        if not keys:
            writeln(red("Не удалось распознать ключ в файле."))
            confirm("Нажмите Enter")
            return ScreenResult.none()

        writeln("Ключи в файле:")
        all_exist = True
        for k in keys:
            email = ""
            uid = k["uid"]
            if "<" in uid and ">" in uid:
                email = uid.split("<")[1].rstrip(">").strip()
            exists = has_public_key(email) if email else False
            if exists:
                status = green("уже есть")
            else:
                status = yellow("новый")
                all_exist = False
            writeln(f"  {k['keyid'][-8:]} {uid} [{status}]")

        if all_exist:
            writeln(green("Все ключи уже импортированы."))
            confirm("Нажмите Enter")
            return ScreenResult.none()

        if not confirm("Импортировать? (y/n)"):
            return ScreenResult.none()

        ok, msg = import_key(data)
        if ok:
            writeln(green("Ключ импортирован."))
        else:
            writeln(red(f"Ошибка импорта: {msg[:200]}"))
        confirm("Нажмите Enter")
        return ScreenResult.none()

    def _save(self) -> ScreenResult:
        default_path = os.path.expanduser(
            f"{self.config.downloads_dir}/{self.attachment.filename}"
        )
        path = read_input_cooked(f"Сохранить в [{default_path}]: ")
        if path is None:
            return ScreenResult.none()
        if not path:
            path = default_path

        expanded = os.path.expanduser(path)
        if os.path.exists(expanded):
            from tep.input import confirm
            if not confirm("Файл существует. Перезаписать? (y/n)"):
                writeln("Отменено.")
                return ScreenResult.none()

        os.makedirs(os.path.dirname(expanded) or ".", exist_ok=True)
        err = save_attachment(self.attachment, expanded)
        if err:
            writeln(red(err))
        else:
            writeln(f"Сохранено в {path}")

        return ScreenResult.none()

    def get_hint(self) -> str:
        return "q-назад  h-помощь"
