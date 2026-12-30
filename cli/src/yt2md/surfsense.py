"""SurfSense's Sources, from outside.

Two ways in, as SurfSense 2.4.0 offers them. Its local service, whose address it writes to the file
`api-url` "for tools outside the app" while it is open: everything that changes something goes there.
And its database, read-only, for looking, also while SurfSense is closed. Nothing is ever written into
its folders."""

import hashlib
import json
import logging
import mimetypes
import os
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from yt2md.problems import Problem

log = logging.getLogger("yt2md")
DATABASE, ADDRESS, MOVED = "surfsense.db", "api-url", "storage-location.json"
DEEPEST = 8  # levels of folders
AT_ONCE = 10  # files in one upload

FIND = """\
How to find SurfSense's data folder

  In SurfSense:  Settings > About > Your data > Open folder
                 The folder that opens is the one. Copy its address from the top of the window.

  Usually it is  Windows   C:\\Users\\YOUR NAME\\.surfsense
                 Linux     ~/.surfsense
                 Snap      ~/snap/surfsense-local/common/.surfsense

  To look yourself, type one of these:
    PowerShell       Get-ChildItem $HOME -Force -Filter .surfsense
    Command Prompt   dir /a %USERPROFILE%\\.surfsense
    Linux            ls -d ~/.surfsense

  The right folder has a file named surfsense.db in it. If you moved your data to another drive
  (Settings > Storage), the folder is named SurfSense-Data, and yt2md finds it from the usual one.

  Then tell yt2md once:
    yt2md remember surfsense "THE FOLDER"
"""


# --- where it is -----------------------------------------------------------------------

@dataclass(frozen=True)
class Place:
    data: Path  # holds surfsense.db
    fixed: Path  # holds api-url; the same folder, unless the data was moved to another drive

    def workspace(self, number: int) -> Path:
        return self.data / "data" / "workspaces" / str(number)


def usual_places() -> list[Path]:
    home = Path.home()
    return [home / ".surfsense", *([home / "snap/surfsense-local/common/.surfsense"] if sys.platform == "linux" else [])]


def place(folder: Path) -> Place | None:
    """From the data folder, or any folder inside it."""
    for candidate in (folder, *folder.parents):
        moved = _moved_to(candidate)
        for data in (moved, candidate):
            if data and (data / DATABASE).is_file():
                fixed = candidate if moved or (candidate / "electron").is_dir() or (candidate / ADDRESS).is_file() else None
                return Place(data, fixed or next((p for p in usual_places() if _moved_to(p) == data), candidate))
    return None


def _moved_to(fixed: Path) -> Path | None:
    try:
        told = json.loads((fixed / MOVED).read_text(encoding="utf-8")).get("dataRoot")
        return Path(told) if isinstance(told, str) and Path(told).is_absolute() else None
    except (OSError, ValueError, AttributeError):
        return None


def locate(remembered: str | None) -> Place:
    if remembered:
        if found := place(Path(remembered)):
            return found
        raise Problem(5, f"SurfSense's data is not in {remembered} any more. If it is on another drive, connect it.", "surfsense_not_found",
                      [("See how to find the folder", "yt2md surfsense find")])
    for usual in usual_places():
        if found := place(usual):
            return found
    raise Problem(5, "SurfSense's data folder was not found in the usual place. Is SurfSense installed, and was it opened once?", "surfsense_not_found",
                  [("See how to find the folder", "yt2md surfsense find")])


def workspace_in(path: str) -> int | None:
    """The workspace a path inside the data folder belongs to."""
    found = re.search(r"[\\/]workspaces[\\/](\d+)(?:[\\/]|$)", path)
    return int(found[1]) if found else None


# --- folders by name -------------------------------------------------------------------

def key(name: str) -> str:
    """SurfSense's own rule for when two names are the same."""
    return unicodedata.normalize("NFC", name).casefold()


def split(path: str) -> list[str]:
    parts = [p.strip()[:255] for p in re.split(r"[\\/]", path)]
    return [p for p in parts if p and p not in (".", "..")]


@dataclass
class Folder:
    id: int
    parent: int | None
    name: str
    path: str = ""  # below the Library, "" for the Library itself


@dataclass
class Source:
    id: int
    title: str
    type: str
    status: str
    folder: int | None
    path: str = ""  # the path of its folder
    digest: str | None = None
    size: int = 0
    error: str | None = None


@dataclass
class Workspace:
    id: int
    name: str
    folders: dict[int, Folder] = field(default_factory=dict)
    sources: list[Source] = field(default_factory=list)

    def arrange(self) -> "Workspace":
        def path(folder: Folder) -> str:
            above = self.folders.get(folder.parent)
            return "" if folder.parent is None or not above else "/".join(p for p in (path(above), folder.name) if p)
        for folder in self.folders.values():
            folder.path = path(folder)
        for source in self.sources:
            source.path = self.folders[source.folder].path if source.folder in self.folders else ""
        return self

    def folder(self, path: str) -> Folder | None:
        wanted = key("/".join(split(path)))
        return next((f for f in self.folders.values() if key(f.path) == wanted), None)

    def holds(self, digest: str) -> list[Source]:
        return [s for s in self.sources if s.digest == digest]


# --- looking: the database, read-only ----------------------------------------------------

class Shelf:
    def __init__(self, where: Place) -> None:
        self.place = where
        file = where.data / DATABASE
        # While SurfSense is open, what is new is in a second file beside the database. When there is none, it is
        # closed, and saying so keeps SQLite from making helper files of its own in SurfSense's folder.
        closed = not file.with_name(DATABASE + "-wal").exists()
        self.db = self._open(f"{file.as_uri()}?mode=ro{'&immutable=1' if closed else ''}")

    @staticmethod
    def _open(address: str) -> sqlite3.Connection:
        db = sqlite3.connect(address, uri=True, timeout=10)
        try:
            db.execute("SELECT 1 FROM workspaces LIMIT 1")
        except sqlite3.Error:
            db.close()
            raise
        db.row_factory = sqlite3.Row
        return db

    def close(self) -> None:
        self.db.close()

    def workspaces(self) -> list[Workspace]:
        return [Workspace(r["id"], r["name"]) for r in self.db.execute("SELECT id, name FROM workspaces ORDER BY id")]

    def workspace(self, number: int, name: str = "") -> Workspace:
        folders = {r["id"]: Folder(r["id"], r["parent_id"], r["name"]) for r in self.db.execute(
            "SELECT id, parent_id, name FROM folders WHERE workspace_id = ? AND state IN ('ready', 'placeholder')", (number,))}
        sources = [Source(r["id"], r["title"], r["document_type"], r["status"], r["folder_id"], digest=r["dedup_key"], size=r["size"] or 0, error=r["error_message"])
                   for r in self.db.execute("SELECT id, title, document_type, status, folder_id, dedup_key, error_message, length(content) AS size "
                                            "FROM documents WHERE workspace_id = ? ORDER BY title COLLATE NOCASE, id", (number,))]
        return Workspace(number, name, folders, sources).arrange()

    def text(self, source: int) -> tuple[int, str, str] | None:
        """(workspace, title, text)"""
        row = self.db.execute("SELECT workspace_id, title, content FROM documents WHERE id = ?", (source,)).fetchone()
        return (row["workspace_id"], row["title"], row["content"] or "") if row else None

    def texts(self, workspace: int) -> Iterator[tuple[int, str]]:
        for row in self.db.execute("SELECT id, content FROM documents WHERE workspace_id = ? AND content IS NOT NULL", (workspace,)):
            yield row["id"], row["content"]


class Copies:
    """When the database cannot be read, as after a change in a new version: the texts SurfSense keeps for
    its agent, in `agent/threads/*/sources` and `agent/text`. Only what was ticked in an agent chat is there."""

    def __init__(self, where: Place) -> None:
        self.place = where

    def close(self) -> None:
        pass

    def workspaces(self) -> list[Workspace]:
        root = self.place.data / "data" / "workspaces"
        return [Workspace(int(p.name), f"Workspace {p.name}") for p in sorted(root.glob("*")) if p.name.isdigit()]

    def _files(self, workspace: int) -> dict[int, tuple[str, str, Path]]:
        found: dict[int, tuple[str, str, Path]] = {}
        agent = self.place.workspace(workspace) / "agent"
        for sources in sorted(agent.glob("threads/*/sources")):
            for file in sources.rglob("*.md"):
                if named := re.fullmatch(r"(.*) \[(\d+)\]\.md", file.name):
                    found[int(named[2])] = (named[1], file.parent.relative_to(sources).as_posix().removeprefix("."), file)
        for file in sorted(agent.glob("text/*.md")):
            if named := re.fullmatch(r"(\d+)-[0-9a-f]+\.md", file.name):
                found.setdefault(int(named[1]), (f"Source {named[1]}", "", file))
        return found

    def workspace(self, number: int, name: str = "") -> Workspace:
        result = Workspace(number, name)
        for i, (title, path, file) in self._files(number).items():
            result.sources.append(Source(i, title, "FILE", "ready", None, path=path, size=file.stat().st_size))
        return result

    def text(self, source: int) -> tuple[int, str, str] | None:
        for workspace in self.workspaces():
            if found := self._files(workspace.id).get(source):
                return workspace.id, found[0], found[2].read_text(encoding="utf-8", errors="replace")
        return None

    def texts(self, workspace: int) -> Iterator[tuple[int, str]]:
        for i, (_, _, file) in self._files(workspace).items():
            yield i, file.read_text(encoding="utf-8", errors="replace")


def shelf(where: Place) -> Shelf | Copies:
    try:
        return Shelf(where)
    except sqlite3.Error as error:
        log.info("SurfSense's database cannot be read: %s", error)
        return Copies(where)


def original(where: Place, workspace: int, source: int) -> Path | None:
    """The file that was added, as SurfSense keeps it."""
    folder = where.workspace(workspace) / "documents" / str(source)
    try:
        files = [f for f in folder.iterdir() if f.is_file() and not f.name.startswith(".") and f.name != "extracted.md"]
    except OSError:
        return None
    return files[0] if len(files) == 1 else None


def search(books: Shelf | Copies, workspace: Workspace, words: str, *, below: str = "", most: int = 20) -> list[dict]:
    """Sources that hold every word, the best first, each with the place where it says so. "In quotes" is one phrase."""
    terms = [key(a or b) for a, b in re.findall(r'"([^"]+)"|(\S+)', words)]
    inside = key("/".join(split(below)))
    sources = {s.id: s for s in workspace.sources if not inside or key(s.path) == inside or key(s.path).startswith(inside + "/")}
    hits = []
    for number, text in books.texts(workspace.id):
        source = sources.get(number)
        if not source or not terms:
            continue
        title, low = key(source.title), key(text)
        if not all(t in low or t in title for t in terms):
            continue
        times = sum(low.count(t) for t in terms)
        hits.append({"id": number, "title": source.title, "folder": source.path, "times": times, "in_title": sum(t in title for t in terms), "excerpt": _excerpt(text, low, terms)})
    hits.sort(key=lambda h: (-h["in_title"], -h["times"], h["id"]))
    return hits[:most]


def _excerpt(text: str, low: str, terms: list[str]) -> str:
    """The stretch of 300 characters that holds the most different words asked for."""
    if len(low) != len(text):  # folding changed the length, so places in one are not places in the other
        text = low
    places = [m.start() for t in terms for m in list(re.finditer(re.escape(t), low))[:50]]
    if not places:
        return ""
    best = max(sorted(places), key=lambda at: sum(t in low[at:at + 240] for t in terms))
    start = max(0, best - 60)
    cut = " ".join(text[start:start + 300].split())
    return ("… " if start else "") + cut + (" …" if start + 300 < len(text) else "")


# --- changing: the local service -----------------------------------------------------------

class Service:
    def __init__(self, where: Place) -> None:
        self.address = self._address(where)
        # No proxy: this never leaves the computer.
        self._open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        try:
            self.call("GET", "/health")
        except Problem:
            raise self.closed() from None

    @staticmethod
    def closed() -> Problem:
        return Problem(6, "SurfSense is not open. Open it, wait until its window is ready, then do this again. Looking and searching work without it.")

    @classmethod
    def _address(cls, where: Place) -> str:
        try:
            said = (where.fixed / ADDRESS).read_text(encoding="utf-8").strip().rstrip("/")
        except OSError:
            raise cls.closed() from None
        parts = urllib.parse.urlsplit(said)
        if parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise Problem(5, f"The address in {where.fixed / ADDRESS} is not on this computer, so nothing is sent there.", "surfsense_strange_address")
        return said

    def call(self, method: str, path: str, body: dict | None = None, *, raw: bytes | None = None, kind: str = "application/json", timeout: float = 30):
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.address + path, data=data, method=method, headers={"Content-Type": kind} if data is not None else {})
        try:
            with self._open(request, timeout=timeout) as answer:
                said = answer.read()
                return json.loads(said) if said else None
        except urllib.error.HTTPError as error:
            said = error.read().decode("utf-8", "replace")
            try:
                said = json.loads(said).get("detail", said)
            except (ValueError, AttributeError):
                pass
            log.info("SurfSense said %s to %s %s: %s", error.code, method, path, said)
            said = said if isinstance(said, str) else json.dumps(said, ensure_ascii=False)
            raise Problem(5, f"SurfSense refused: {said[:300]}", "surfsense_refused") from None
        except (OSError, ValueError) as error:
            log.info("SurfSense at %s: %s", self.address, error)
            raise self.closed() from None

    def workspaces(self) -> list[Workspace]:
        return [Workspace(w["id"], w["name"]) for w in self.call("GET", "/workspaces")]

    def folders(self, workspace: int) -> Workspace:
        told = self.call("GET", f"/workspaces/{workspace}/folders")
        return Workspace(workspace, "", {f["id"]: Folder(f["id"], f["parent_id"], f["name"]) for f in told}).arrange()

    def ensure(self, workspace: int, path: str) -> tuple[Folder, list[str]]:
        """The folder at this path, and the paths of those that had to be made."""
        parts, made = split(path), []
        if len(parts) > DEEPEST:
            raise Problem(2, f"SurfSense's folders go {DEEPEST} levels deep, and {path} has {len(parts)}.", "too_deep")
        known = self.folders(workspace)
        folder = known.folder("")
        for depth in range(1, len(parts) + 1):
            here = "/".join(parts[:depth])
            if found := known.folder(here):
                folder = found
                continue
            new = self.call("POST", f"/workspaces/{workspace}/folders", {"name": parts[depth - 1], "parent_id": folder.id})
            folder = known.folders[new["id"]] = Folder(new["id"], new["parent_id"], new["name"], "/".join(p for p in (folder.path, new["name"]) if p))
            made.append(folder.path)
        return folder, made

    def upload(self, workspace: int, folder: int, files: list[Path]) -> dict:
        """{created, duplicates, rejected}, as SurfSense tells it."""
        edge, body = f"yt2md{os.urandom(12).hex()}", bytearray()
        body += f'--{edge}\r\nContent-Disposition: form-data; name="folder_id"\r\n\r\n{folder}\r\n'.encode()
        for file in files:
            name = file.name.replace("\\", "").replace('"', "%22").replace("\r", " ").replace("\n", " ")
            kind = "text/markdown" if file.suffix.lower() == ".md" else mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            body += f'--{edge}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\nContent-Type: {kind}\r\n\r\n'.encode()
            body += file.read_bytes() + b"\r\n"
        body += f"--{edge}--\r\n".encode()
        return self.call("POST", f"/workspaces/{workspace}/documents/upload", raw=bytes(body), kind=f"multipart/form-data; boundary={edge}", timeout=300)

    def move(self, workspace: int, folder: int, sources: list[int]) -> dict:
        """{moved, skipped}"""
        result = {"moved": [], "skipped": []}
        for start in range(0, len(sources), 1000):
            told = self.call("POST", f"/workspaces/{workspace}/documents/move", {"document_ids": sources[start:start + 1000], "folder_id": folder})
            result = {k: result[k] + told[k] for k in result}
        return result

    def state(self, workspace: int, folders: set[int]) -> dict[int, dict]:
        """What SurfSense is doing with the sources in these folders, by their number."""
        result = {}
        for folder in folders:
            offset = 0
            while True:
                page = self.call("GET", f"/workspaces/{workspace}/documents?folder_id={folder}&limit=200&offset={offset}")
                result |= {d["id"]: d for d in page}
                offset += 200
                if len(page) < 200:
                    break
        return result


def digest(file: Path) -> str:
    return hashlib.sha256(file.read_bytes()).hexdigest()


def batches(files: list[Path]) -> Iterator[list[Path]]:
    """Not too many at once, and never two of one name, so the answer can be read."""
    batch: list[Path] = []
    for file in files:
        if len(batch) == AT_ONCE or any(f.name == file.name for f in batch):
            yield batch
            batch = []
        batch.append(file)
    if batch:
        yield batch


def wait(service: Service, workspace: int, sources: dict[int, int], told, *, patience: float = 3600, every: float = 2) -> dict[int, dict]:
    """Until SurfSense has read them all. `sources` is {source: folder}. `told` hears of each one that is done."""
    done: dict[int, dict] = {}
    end = time.monotonic() + patience
    while len(done) < len(sources) and time.monotonic() < end:
        now = service.state(workspace, set(sources.values()))
        for number in sources:
            if number not in done and (one := now.get(number, {"status": "gone", "title": "", "error_message": None}))["status"] not in ("pending", "processing"):
                done[number] = one
                told(number, one, len(done), len(sources))
        if len(done) < len(sources):
            time.sleep(every)
    return done
