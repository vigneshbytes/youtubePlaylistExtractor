"""The files yt2md has saved, found by any name somebody uses for them, and filed in folders."""

import contextlib
import difflib
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from yt2md import links, paths, store
from yt2md.problems import Problem

RUN = re.compile(r"r\d+", re.I)


@dataclass
class File:
    path: Path
    run: dict | None = None
    video: dict | None = None
    record: dict | None = None  # where the run notes this file: the video itself, or one of its earlier files

    @property
    def title(self) -> str:
        return (self.video or {}).get("title") or self.path.stem

    @property
    def earlier(self) -> bool:
        """The video was saved again since, in another folder or language."""
        return self.record is not self.video


def everything(files: store.Store) -> list[File]:
    """Newest run first. A file that is not there any more is left out."""
    found = []
    for run in files.all():
        for video in sorted(run["videos"].values(), key=lambda v: v["position"]):
            seen = set()
            for record in ([video] if video["status"] == store.SAVED else []) + list(reversed(video.get("earlier") or [])):
                if not record.get("file"):
                    continue
                path = Path(run["folder"]) / record["file"]
                if os.path.normcase(path) not in seen and path.is_file():
                    seen.add(os.path.normcase(path))
                    found.append(File(path, run, video, record))
    return found


def pick(item: str, known: list[File]) -> list[File]:
    """What somebody means: a file, a folder, a run such as r3, a video's code or link, or a title.
    Of a video that was saved more than once, that is the newest file; the others go by their path."""
    said = item.strip()
    newest = list({(f.run["run"], f.video["id"]): f for f in reversed(known)}.values())[::-1]
    if RUN.fullmatch(said):
        if found := [f for f in newest if f.run["run"] == said.lower()]:
            return found
        raise Problem(2, f'No saved files belong to run {said}. See the runs with "yt2md status".', "not_found")
    try:
        path = Path(said).expanduser()
        if path.is_file():
            return _known([path], known)
        if path.is_dir():
            return _known(inside(path), known)
    except OSError:
        pass  # not a path this system could have
    code = said if links.VIDEO_ID.fullmatch(said) else next((f.link.video for f in links.scan(said) if f.link and f.link.video), None)
    if code and (found := [f for f in newest if f.video["id"] == code]):
        return found[:1]
    wanted = said.casefold().removesuffix(".md")
    found = [f for f in newest if wanted in (f.path.stem.casefold(), f.title.casefold())]
    if len({f.path for f in found}) > 1:
        raise Problem(2, f'Several files are called "{said}". Use the path or the video\'s code: ' + ", ".join(f.video["id"] for f in found[:5]), "ambiguous")
    if found:
        return found[:1]
    alike = difflib.get_close_matches(wanted, {f.title.casefold(): f for f in newest}, 3, 0.6)
    near = [f for title in alike for f in newest if f.title.casefold() == title][:3]
    raise Problem(2, f'"{said[:120]}" is no saved file.' + (" Did you mean " + " or ".join(f'"{f.title}" ({f.video["id"]})' for f in near) + "?" if near else "")
                  + ' See what there is with "yt2md files".', "not_found", [("See every saved file", "yt2md files --json")])


def inside(folder: Path) -> list[Path]:
    if found := sorted(folder.rglob("*.md")):
        return found
    raise Problem(2, f"There are no .md files in {folder}.", "not_found")


def as_folder(item: str) -> Path | None:
    """When somebody means a whole folder on this computer."""
    try:
        path = Path(item.strip()).expanduser().absolute()
        return path if not RUN.fullmatch(item.strip()) and path.is_dir() else None
    except OSError:
        return None


def emptied(folders: list[Path]) -> list[Path]:
    """Of the folders that files were taken from, those with no file left in them or in the folders in them."""
    def bare(folder: Path) -> bool:
        try:
            return folder.is_dir() and all(p.is_dir() for p in folder.rglob("*"))
        except OSError:
            return False
    empty = [f for f in folders if bare(f)]
    return sorted(f for f in empty if not any(other in f.parents for other in empty))


def _known(given: list[Path], known: list[File]) -> list[File]:
    """These files, with what yt2md knows about them."""
    by_path = {os.path.normcase(f.path): f for f in reversed(known)}
    return [by_path.get(os.path.normcase(path)) or File(path) for path in (p.absolute() for p in given)]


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
    new = [p for p in (folder, *folder.parents) if not p.exists()]
    folder.mkdir(parents=True, exist_ok=True)
    name = file.path.name
    if os.name == "nt" and len(str(folder / name)) > 255:
        name = paths.video_name(file.path.stem, folder)
    target, extra = folder / name, 2
    while target.exists():
        target, extra = folder / f"{Path(name).stem} ({extra}).md", extra + 1
    try:
        store.carry(file.path, target)
    except OSError:
        for made in new:
            with contextlib.suppress(OSError):
                made.rmdir()
        raise
    file.path = target
    if file.run:
        file.record["file"] = _below(target, file.run["folder"])
        files.save(file.run)
    return target


def _below(path: Path, folder: str | Path) -> str:
    try:
        return path.relative_to(folder).as_posix()
    except ValueError:
        return str(path)


def check_folder(folder: Path, target: Path) -> None:
    """Before anything moves: can this folder become that one?"""
    inside(folder)
    if folder == target or folder in target.parents:
        raise Problem(2, f"{paths.short(folder)} cannot be moved into itself.", "into_itself")
    if target.exists() and not target.is_dir():
        raise Problem(2, f"{paths.short(target)} is a file.", "name_taken")


def move_folder(folder: Path, target: Path, known: list[File], files: store.Store) -> Iterator[tuple[Path, File]]:
    """A folder with the folders in it, as far as they hold .md files: other things in there are not yt2md's, and
    stay where they are. A playlist whose folder this is goes on in the new place. Gives (path before, file)."""
    paths_before = sorted(folder.rglob("*.md"))
    for path, file in zip(paths_before, _known(paths_before, known), strict=True):
        move(file, target / path.parent.relative_to(folder), files)
        yield path, file
    for run in {id(f.run): f.run for f in known if f.run}.values():
        home = Path(run["folder"])
        if home != folder and folder not in home.parents:
            continue
        after = target / home.relative_to(folder)
        for record in [r for v in run["videos"].values() for r in (v, *(v.get("earlier") or [])) if r.get("file")]:
            record["file"] = _below(home / record["file"], after)
        run["folder"] = str(after)
        files.save(run)
    for empty in sorted((p for p in folder.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)) + [folder]:
        with contextlib.suppress(OSError):
            empty.rmdir()  # only when nothing is left in it
