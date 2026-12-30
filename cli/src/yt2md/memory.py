"""Folders that have a name, so nobody has to point to them twice."""

import json
import re
from pathlib import Path

from yt2md import store
from yt2md.problems import Problem

SURFSENSE, WORKSPACE, OUT = "surfsense", "workspace", "out"
SPECIAL = {SURFSENSE: "SurfSense's data folder", WORKSPACE: "the workspace in SurfSense to use", OUT: "where to save when --out is not given"}


class Memory:
    def __init__(self, home: Path) -> None:
        self.file = home / "memory.json"

    def all(self) -> dict[str, str]:
        try:
            known = json.loads(self.file.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in known.items()}
        except (OSError, ValueError, AttributeError):
            return {}

    def get(self, name: str) -> str | None:
        return self.all().get(name)

    def set(self, name: str, value: str) -> None:
        self._write({**self.all(), name: value})

    def forget(self, name: str) -> bool:
        known = self.all()
        found = known.pop(name.lower(), None) is not None
        if found:
            self._write(known)
        return found

    def _write(self, known: dict[str, str]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        store.write_file(self.file, json.dumps(known, ensure_ascii=False, indent=1))

    def folder(self, said: str) -> Path:
        """A folder as somebody wrote it: a path, a remembered name, or a name and folders in it, such as lectures/2026."""
        first, _, rest = said.replace("\\", "/").partition("/")
        known = {k: v for k, v in self.all().items() if k != WORKSPACE}
        if first.lower() in known and not re.match(r"[A-Za-z]:", said):
            return Path(known[first.lower()], *[p for p in rest.split("/") if p])
        return Path(said).expanduser().absolute()


def name_of(said: str) -> str:
    name = said.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise Problem(2, f'"{said}" cannot be a name. Use letters, digits, - and _, such as lectures.')
    return name
