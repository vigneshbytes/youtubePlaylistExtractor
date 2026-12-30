"""The files yt2md has saved, found by any name somebody uses for them, and filed in folders."""

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from yt2md import links, paths, store
from yt2md.problems import Problem


@dataclass
class File:
    path: Path
    run: dict | None = None
    video: dict | None = None

    @property
    def title(self) -> str:
        return (self.video or {}).get("title") or self.path.stem


def everything(files: store.Store) -> list[File]:
    """Newest run first. A file that is not there any more is left out."""
    return [File(path, run, video) for run in files.all() for video in sorted(run["videos"].values(), key=lambda v: v["position"])
            if video["status"] == store.SAVED and video.get("file") and (path := Path(run["folder"]) / video["file"]).is_file()]


def pick(item: str, known: list[File]) -> list[File]:
    """What somebody means: a file, a folder, a run such as r3, a video's code or link, or a title."""
    said = item.strip()
    if re.fullmatch(r"r\d+", said, re.I):
        if found := [f for f in known if f.run["run"] == said.lower()]:
            return found
        raise Problem(2, f"No saved files belong to run {said}. See the runs with: yt2md status", "not_found")
    try:
        path = Path(said).expanduser()
        if path.is_file():
            return [_known(path, known)]
        if path.is_dir():
            if found := sorted(path.rglob("*.md")):
                return [_known(p, known) for p in found]
            raise Problem(2, f"There are no .md files in {said}.", "not_found")
    except OSError:
        pass  # not a path this system could have
    code = said if links.VIDEO_ID.fullmatch(said) else next((f.link.video for f in links.scan(said) if f.link and f.link.video), None)
    if code and (found := [f for f in known if f.video["id"] == code]):
        return found[:1]
    wanted = said.casefold().removesuffix(".md")
    found = [f for f in known if wanted in (f.path.stem.casefold(), f.title.casefold())]
    if len({f.path for f in found}) > 1:
        raise Problem(2, f'Several files are called "{said}". Use the path or the video\'s code: ' + ", ".join(f.video["id"] for f in found[:5]), "ambiguous")
    if found:
        return found[:1]
    raise Problem(2, f'"{said[:120]}" is no saved file. See what there is with: yt2md files', "not_found", [("See every saved file", "yt2md files --json")])


def _known(path: Path, known: list[File]) -> File:
    path = path.absolute()
    return next((f for f in known if os.path.normcase(f.path) == os.path.normcase(path)), File(path))


def subfolder(said: str) -> Path:
    """Folders in folders, such as Maths/Week 1, with names every system accepts."""
    parts = [p for p in re.split(r"[\\/]", said) if p.strip() and p.strip() not in (".", "..")]
    if not parts:
        raise Problem(2, "Give the folder a name, such as --to \"Maths/Week 1\".", "no_folder")
    return Path(*map(paths.folder_name, parts))


def is_full_path(said: str) -> bool:
    return bool(re.match(r"[A-Za-z]:[\\/]|[\\/~]", said.strip()))


def move(file: File, folder: Path, files: store.Store) -> Path:
    """Into the folder, which is made when it is not there. Never over another file."""
    if os.path.normcase(file.path.parent) == os.path.normcase(folder):
        return file.path
    folder.mkdir(parents=True, exist_ok=True)
    name = file.path.name
    if os.name == "nt" and len(str(folder / name)) > 255:
        name = paths.video_name(file.path.stem, folder)
    target, extra = folder / name, 2
    while target.exists():
        target, extra = folder / f"{Path(name).stem} ({extra}).md", extra + 1
    shutil.move(file.path, target)
    file.path = target
    if file.run:
        try:
            file.video["file"] = target.relative_to(file.run["folder"]).as_posix()
        except ValueError:
            file.video["file"] = str(target)
        files.save(file.run)
    return target
