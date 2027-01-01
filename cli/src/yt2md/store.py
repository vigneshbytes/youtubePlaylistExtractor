"""Progress and raw data on disk. Every write is complete or not there at all."""

import contextlib
import errno
import glob
import hashlib
import json
import logging
import os
import re
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

log = logging.getLogger("yt2md")
STARTING = "starting"
WAITING, FETCHED, SAVED = "waiting", "fetched", "saved"
SKIPPED, LISTED, LATER, FAILED = "skipped", "listed", "later", "failed"
NOT_DONE_FOR, NOT_DONE_MOST = 86400, 20  # links that could not be saved are told for a day
LISTED_AGAIN_AFTER = 7 * 86400  # automatic captions can arrive days after a video
PATIENCE = 5  # seconds, for a file that somebody else is reading


def write_file(path: Path, content: str) -> None:
    """Under a temporary name first, so no half-written file can exist."""
    temporary = path.with_name(f".{path.name[:40]}.{os.getpid()}.tmp")
    for old in path.parent.glob(f".{glob.escape(path.name[:40])}.*.tmp"):  # of a yt2md that was killed at this very moment
        with contextlib.suppress(OSError):
            if re.fullmatch(r"\d+", old.name.split(".")[-2]) and time.time() - old.stat().st_mtime > 60:
                old.unlink()
    try:
        with open(temporary, "w", encoding="utf-8", newline="\n") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        patiently(os.replace, temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def patiently(change: Callable, *files: Path) -> Any:
    """Windows refuses for as long as another program reads the file, such as `yt2md status` in another window.
    Reading takes a moment, so it is tried often: whoever waits longer each time can miss every gap."""
    end = time.monotonic() + PATIENCE
    while True:
        try:
            return change(*files)
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= end:
                raise
            time.sleep(0.01)


def carry(old: Path, new: Path) -> None:
    """A file to another place: whole, or not at all. A plain move makes a copy when it is refused, and leaves it
    behind when the file is open in another program and cannot be deleted."""
    try:
        return patiently(os.rename, old, new)
    except OSError as error:
        if error.errno != errno.EXDEV:  # another drive: there it does take a copy
            raise
    try:
        shutil.copy2(old, new)
        patiently(os.unlink, old)
    except OSError:
        new.unlink(missing_ok=True)
        raise


def fingerprint(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


class Busy(Exception):
    """Another yt2md is already working."""


class Store:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.runs = home / "runs"
        self.raw = home / "raw"
        self._lock: IO | None = None
        self.joins = False  # whether links that are given meanwhile are taken over

    def prepare(self) -> None:
        for folder in (self.runs, self.raw):
            folder.mkdir(parents=True, exist_ok=True)

    # --- one yt2md at a time ---

    def lock(self, patience: float = 0) -> None:
        """Held by the system, so a crash releases it. `yt2md status` takes it for a moment, to see whether it is
        free, so whoever wants to work tries a little longer before saying that somebody else does."""
        end = time.monotonic() + patience
        while True:
            try:
                return self._lock_now()
            except Busy:
                if time.monotonic() >= end:
                    raise
                time.sleep(0.05)

    def _lock_now(self) -> None:
        self.prepare()
        file = open(self.home / "lock", "a+")
        try:
            if os.name == "nt":
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[attr-defined]
        except OSError:
            file.close()
            raise Busy from None
        self._lock = file

    def unlock(self) -> None:
        if self._lock:
            self._lock.close()
            self._lock = None

    # --- what is going on right now, for another yt2md to read ---

    def live(self, what: dict | None) -> None:
        file = self.home / "now.json"
        if self.joins:
            what = {**(what or {"doing": "between two links"}), "joins": True}
        try:
            if what is None:
                file.unlink(missing_ok=True)
            else:
                write_file(file, json.dumps({**what, "since": round(time.time())}, ensure_ascii=False))
        except OSError:
            pass  # nobody's work depends on it

    def now(self) -> dict | None:
        """None when no yt2md is working. What a crash left behind does not count."""
        try:
            self.lock()
            self.unlock()
            return None
        except Busy:
            pass
        except OSError:
            return None
        try:
            return json.loads((self.home / "now.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):  # not written yet, or being written right now
            return {"doing": STARTING}

    # --- how YouTube took the last questions: for the next run, which may start a second later ---

    def manners(self) -> dict[str, float]:
        """`last`: when a video was last asked for. `refused`: when YouTube last refused. `until`: ask nothing
        before then. `slower`: what the pauses were multiplied by. `times`: refusals that are not forgiven yet, and
        `calm`: videos since the last one."""
        try:
            told = json.loads((self.home / "youtube.json").read_text(encoding="utf-8"))
            return {str(k): float(v) for k, v in told.items()}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def note_manners(self, **new: float) -> None:
        self.prepare()
        write_file(self.home / "youtube.json", json.dumps({**self.manners(), **new}))

    # --- links that were given while others were being saved ---

    def join(self, job: dict) -> Path:
        self.prepare()
        # Two commands can come in the same moment: the clock of Windows only moves on 64 times a second.
        file = self.runs / f"next-{time.time_ns()}-{os.getpid()}.job"
        write_file(file, json.dumps(job, ensure_ascii=False))
        return file

    def keep(self, job: dict, file: Path | None = None) -> Path:
        """The links of the command that is at work, as long as they are not done: so none is forgotten when it breaks off."""
        self.prepare()
        file = file or self.runs / f"now-{time.time_ns()}-{os.getpid()}.job"
        write_file(file, json.dumps(job, ensure_ascii=False))
        return file

    def left_behind(self) -> list[Path]:
        return sorted(self.runs.glob("now-*.job"))

    def into_line(self) -> None:
        """What `keep` has noted goes before whatever was given later. Only for the one who holds the lock."""
        for file in self.left_behind():
            with contextlib.suppress(OSError):
                patiently(os.replace, file, file.with_name("next-" + file.name.removeprefix("now-")))

    def drop_line(self) -> int:
        files = [*self.line(), *([] if self.now() else self.left_behind())]
        for file in files:
            file.unlink(missing_ok=True)
        return len(files)

    def line(self) -> list[Path]:
        return sorted(self.runs.glob("next-*.job"))

    def first_in_line(self) -> tuple[Path, dict] | None:
        for file in self.line():
            try:
                return file, json.loads(patiently(Path.read_bytes, file))
            except ValueError:  # damaged
                file.unlink(missing_ok=True)
            except OSError as error:  # still there, but not to be read now: it is not lost
                log.info("%s cannot be read: %s", file.name, error)
        return None

    def not_done(self) -> list[dict]:
        """{url, kind, message, at}: links that had joined and could not be saved at all. Whoever gave them was gone by then."""
        try:
            told = json.loads((self.runs / "not-done.list").read_text(encoding="utf-8"))
            return [{"url": str(t["url"]), "kind": t["kind"], "message": str(t["message"]), "at": t["at"]} for t in told if 0 <= time.time() - t["at"] < NOT_DONE_FOR]
        except (OSError, ValueError, KeyError, TypeError):
            return []

    def note_not_done(self, more: list[tuple[str, str | None, str]]) -> None:
        if more:
            new = [{"url": url, "kind": kind, "message": message, "at": time.time()} for url, kind, message in more]
            before = [t for t in self.not_done() if t["url"] not in [n["url"] for n in new]]
            write_file(self.runs / "not-done.list", json.dumps((before + new)[-NOT_DONE_MOST:], ensure_ascii=False))

    def forget_not_done(self, url: str) -> None:
        known = self.not_done()
        if (left := [t for t in known if t["url"] != url]) != known:
            write_file(self.runs / "not-done.list", json.dumps(left, ensure_ascii=False))

    # --- runs ---

    def _path(self, kind: str, key: str) -> Path:
        return self.runs / f"{kind}-{key}.json"

    def all(self) -> list[dict]:
        """Those that were worked on last come first. Moving their files does not count."""
        found = {}
        for path in self.runs.glob("*.json*"):
            name = path.name.removesuffix(".bak")
            if name.endswith(".json") and name not in found and (run := self._read(self.runs / name)):
                found[name] = run
        return sorted(found.values(), key=lambda r: r.get("worked") or r["updated"], reverse=True)

    def find(self, kind: str, key: str) -> dict | None:
        return self._read(self._path(kind, key))

    def _read(self, path: Path) -> dict | None:
        for candidate in (path, path.with_name(path.name + ".bak")):
            try:
                run = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(run, dict) and isinstance(run["videos"], dict) and run["folder"]:
                    return run
            except (OSError, ValueError, KeyError):
                continue
        return None

    def new(self, kind: str, key: str, title: str, folder: Path) -> dict:
        numbers = [int(r["run"][1:]) for r in self.all() if re.fullmatch(r"r\d+", r["run"])]
        return {"version": 1, "run": f"r{max(numbers, default=0) + 1}", "kind": kind, "id": key,
                "title": title, "folder": str(folder), "finished": False,
                "shared": [], "videos": {}, "updated": time.time()}

    def save(self, run: dict) -> None:
        self.prepare()
        run["updated"] = time.time()
        path = self._path(run["kind"], run["id"])
        if path.exists():
            patiently(os.replace, path, path.with_name(path.name + ".bak"))
        write_file(path, json.dumps(run, ensure_ascii=False, indent=1))

    # --- what YouTube returned ---

    def save_raw(self, raw: dict) -> None:
        self.prepare()
        write_file(self.raw / f"{raw['id']}.json", json.dumps(raw, ensure_ascii=False))

    def load_raw(self, video_id: str) -> dict | None:
        try:
            raw = json.loads((self.raw / f"{video_id}.json").read_text(encoding="utf-8"))
            return raw if raw["id"] == video_id and raw["captions"]["cues"] else None
        except (OSError, ValueError, KeyError, TypeError):
            return None


def new_video(video_id: str, title: str | None, position: int) -> dict:
    return {"id": video_id, "title": title, "position": position, "status": WAITING}


def to_do(run: dict, *, skipped: bool = False) -> list[dict]:
    """What a run would fetch now, in playlist order."""
    again = {WAITING, LATER, FAILED} | ({SKIPPED} if skipped else set())

    def wanted(video: dict) -> bool:
        if video.get("removed"):
            return False
        if video["status"] == LISTED:
            return skipped or time.time() - video.get("tried", 0) > LISTED_AGAIN_AFTER
        return video["status"] in again

    return sorted((v for v in run["videos"].values() if wanted(v)), key=lambda v: v["position"])


def counts(run: dict) -> dict[str, int]:
    videos = [v for v in run["videos"].values() if not v.get("removed")]
    result = {name: sum(v["status"] == name for v in videos) for name in (SAVED, SKIPPED, LISTED, LATER, FAILED)}
    result["left"] = sum(v["status"] in (WAITING, FETCHED) for v in videos)
    result["total"] = len(videos)
    return result
