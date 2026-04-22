"""Input history for line editor: stores command history with persistence."""


class InputHistory:
    """Stores command history for up/down navigation. Persists to file."""

    def __init__(self, path: str | None = None, max_size: int = 500):
        self._items: list[str] = []
        self._max = max_size
        self._path = path
        if path:
            self._load()

    def _load(self):
        try:
            from pathlib import Path
            p = Path(self._path)
            if p.exists():
                lines = p.read_text(encoding="utf-8").splitlines()
                self._items = lines[-self._max:]
        except Exception:
            pass

    def save(self):
        if not self._path:
            return
        try:
            from pathlib import Path
            p = Path(self._path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("\n".join(self._items[-self._max:]) + "\n",
                        encoding="utf-8")
        except Exception:
            pass

    def add(self, line: str):
        if line and (not self._items or self._items[-1] != line):
            self._items.append(line)
            if len(self._items) > self._max:
                self._items.pop(0)
            self.save()

    @property
    def items(self) -> list[str]:
        return self._items
