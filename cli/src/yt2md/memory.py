"""Folders that have a name, so nobody has to point to them twice."""

import json
import re
from pathlib import Path

from yt2md import store
from yt2md.problems import Problem

SURFSENSE, WORKSPACE, OUT, LANG, SPOKEN, LINE = "surfsense", "workspace", "out", "lang", "spoken", "line"
SPECIAL = {SURFSENSE: "SurfSense's data folder", WORKSPACE: "the workspace in SurfSense to use", OUT: "where to save when --out is not given",
           LANG: "the language of the captions when --lang is not given", SPOKEN: "which language must be spoken, when --spoken is not given. any: also translations"}
NO_FOLDERS = (WORKSPACE, LANG, SPOKEN)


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

    def named(self, said: str) -> Path | None:
        """The folder when it is said by a remembered name, such as lectures, or lectures/2026 for a folder in it."""
        first, _, rest = said.strip().replace("\\", "/").partition("/")
        known = {k: v for k, v in self.all().items() if k not in NO_FOLDERS}
        return Path(known[first.lower()], *[p for p in rest.split("/") if p]) if first.lower() in known else None

    def folder(self, said: str) -> Path:
        """A folder as somebody wrote it: a path or a remembered name."""
        return self.named(said) or Path(said).expanduser().absolute()


def name_of(said: str) -> str:
    name = said.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise Problem(2, f'"{said}" cannot be a name. Use letters, digits, - and _, such as lectures.')
    if name == LINE:
        raise Problem(2, '"line" has a meaning of its own: yt2md forget line', "input")
    return name
