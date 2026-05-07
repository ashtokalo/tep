"""CLI command: preview — convert a local file to text.

Usage: tep preview file.docx
       tep preview file.pdf
       tep preview file.html
"""

import os
import sys

from tep.i18n import _


def run(args: list[str]) -> int:
    if not args:
        print(f"{_('Usage')}: tep preview <file>", file=sys.stderr)
        return 1

    path = args[0]
    if not os.path.isfile(path):
        print(_("File not found: {path}").format(path=path), file=sys.stderr)
        return 1

    from tep.mime_handler import preview_file, can_view, _effective_type
    import mimetypes

    filename = os.path.basename(path)
    ct, _enc = mimetypes.guess_type(filename)
    ct = _effective_type(ct or "", filename)

    if not can_view(ct, filename):
        print(_("Could not determine file contents."), file=sys.stderr)
        return 1

    text = preview_file(path)
    if text:
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")
        return 0

    print(_("Failed to convert for viewing"), file=sys.stderr)
    return 1
