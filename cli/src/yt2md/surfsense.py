"""SurfSense's Sources, from outside.

Two ways in, as SurfSense 2.4.0 offers them. Its local service, whose address it writes to the file
`api-url` "for tools outside the app" while it is open: everything that changes something goes there.
And its database, read-only, for looking, also while SurfSense is closed."""

import contextlib
import difflib
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.parse
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from yt2md.problems import Problem

log = logging.getLogger("yt2md")
DATABASE, ADDRESS, MOVED = "surfsense.db", "api-url", "storage-location.json"
DEEPEST = 8  # levels of folders
AT_ONCE = 10  # files in one upload
PATIENT = 3  # so often a question is asked when there is no answer in time
MARKS = ".,:;!?\u0964\u0965\u3002\u3001\uff0c\uff1f\uff01\u00bf\u00a1()[]{}\u201c\u201d\u2018\u2019\u00ab\u00bb'\""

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

# What is read there. When a new SurfSense names something in another way, that shows at once and not halfway.
COLUMNS = {"workspaces": "id, name", "folders": "id, parent_id, name, workspace_id, state",
           "documents": "id, workspace_id, title, document_type, status, folder_id, dedup_key, error_message, content"}


class Shelf:
    def __init__(self, where: Place) -> None:
        self.place = where
        file = where.data / DATABASE
        # While SurfSense is open, what is new is in a second file beside the database. When there is none, or an empty
        # one, all is in the database, and saying so keeps SQLite from making a helper file in SurfSense's folder.
        # When SurfSense was closed without tidying up, SQLite does need its helper, surfsense.db-shm.
        try:
            closed = not (where.fixed / ADDRESS).exists() and not file.with_name(DATABASE + "-wal").stat().st_size
        except OSError:
            closed = True
        self.db = self._open(f"{file.as_uri()}?mode=ro{'&immutable=1' if closed else ''}")

    @staticmethod
    def _open(address: str) -> sqlite3.Connection:
        db = sqlite3.connect(address, uri=True, timeout=10)
        try:
            db.execute("SELECT 1 FROM workspaces LIMIT 1").fetchone()
            for table, columns in COLUMNS.items():
                db.execute(f"SELECT {columns} FROM {table} LIMIT 0")
        except sqlite3.Error:
            db.close()
            raise
        db.row_factory = sqlite3.Row
        return db

    def close(self) -> None:
        self.db.close()

    def workspaces(self) -> list[Workspace]:
        return [Workspace(r["id"], r["name"]) for r in self.db.execute("SELECT id, name FROM workspaces ORDER BY id")]

    def workspace(self, number: int, name: str = "", *, sizes: bool = False) -> Workspace:
        """With `sizes`, SQLite reads every text to count its letters."""
        folders = {r["id"]: Folder(r["id"], r["parent_id"], r["name"]) for r in self.db.execute(
            "SELECT id, parent_id, name FROM folders WHERE workspace_id = ? AND state IN ('ready', 'placeholder')", (number,))}
        sources = [Source(r["id"], r["title"], r["document_type"], r["status"], r["folder_id"], digest=r["dedup_key"], size=r["size"] or 0, error=r["error_message"])
                   for r in self.db.execute(f"SELECT id, title, document_type, status, folder_id, dedup_key, error_message, {'length(content)' if sizes else '0'} AS size "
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

    def workspace(self, number: int, name: str = "", *, sizes: bool = False) -> Workspace:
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


def words_of(said: str) -> list[str]:
    """What to look for. "In quotes" is one phrase; the marks around words, as in a question, say nothing."""
    terms = [key(phrase) if phrase else key(word).strip(MARKS) for phrase, word in re.findall(r'"([^"]+)"|(\S+)', said)]
    return list(dict.fromkeys(t for t in terms if t))


def search(books: Shelf | Copies, workspace: Workspace, terms: list[str], *, below: str = "", most: int = 20) -> tuple[list[dict], dict[str, int]]:
    """Sources that hold every word, the best first, each with the place where it says so. And for each word, how
    many sources hold it, so that the next try is no guess. A source where a word is only inside a longer one, as
    "logic" in "biological", comes last and says so. It is not left out: that would lose hits in many languages."""
    inside = key("/".join(split(below)))
    sources = {s.id: s for s in workspace.sources if not inside or key(s.path) == inside or key(s.path).startswith(inside + "/")}
    hits, found = [], dict.fromkeys(terms, 0)
    for number, text in books.texts(workspace.id):
        source = sources.get(number)
        if not source or not terms:
            continue
        title, low = key(source.title), key(text)
        here = [t for t in terms if t in low or t in title]
        for t in here:
            found[t] += 1
        if len(here) < len(terms):
            continue
        said, named = [Places(t, low) for t in terms], [Places(t, title) for t in terms]
        only = {t: a.longer or b.longer for t, a, b in zip(terms, said, named, strict=True) if not a.words and not b.words}
        times, in_title, whole = sum(len(a.best) for a in said), sum(bool(b.words) for b in named), sum(a.whole or b.whole for a, b in zip(said, named, strict=True))
        hits.append(((len(only), -in_title, -whole, -times, number), {"id": number, "title": source.title, "folder": source.path, "times": times, "in_title": in_title,
                                                                    "inside": only, "excerpt": _excerpt(text, low, [a.best[:50] for a in said])}))
    return [hit for _, hit in sorted(hits, key=lambda h: h[0])][:most], found


# Scripts that put no spaces between words: Thai, Lao, Burmese, Khmer, Chinese, Japanese. Any place may begin a word there.
UNSPACED = re.compile("[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u2e80-\u312f\u3190-\u9fff\uf900-\ufaff\uff66-\uff9f\U00020000-\U0003ffff]")


def _part(sign: str) -> bool:
    """Does it hold a word together? Vowel signs do, as in Hindi, which Python's own \\b does not know."""
    return (sign.isalnum() or sign in "\u200c\u200d" or unicodedata.category(sign)[0] == "M") and not UNSPACED.match(sign)


class Places:
    """Where a text has a term: as a word or the beginning of one ("gate" in "gates"), or only inside longer ones."""

    def __init__(self, term: str, low: str) -> None:
        self.words: list[int] = []
        self.whole, self.longer = False, ""
        others = []
        at = low.find(term)
        while at >= 0:
            end = at + len(term)
            if at and _part(low[at - 1]) and _part(term[0]):
                others.append(at)
            else:
                self.words.append(at)
                self.whole = self.whole or end == len(low) or not (_part(low[end]) and _part(term[-1]))
            at = low.find(term, end)
        if others and not self.words:
            start, end = others[0], others[0] + len(term)
            while start and _part(low[start - 1]) and others[0] - start < 30:
                start -= 1
            while end < len(low) and _part(low[end]) and end - others[0] < 60:
                end += 1
            self.longer = low[start:end]
        self.best = self.words or others


def _excerpt(text: str, low: str, places: list[list[int]]) -> str:
    """The stretch of 300 characters that holds the most different words asked for."""
    if len(low) != len(text):  # folding changed the length, so places in one are not places in the other
        text = low
    if not any(places):
        return ""
    best = max(sorted(p for some in places for p in some), key=lambda at: sum(any(at <= p < at + 220 for p in some) for some in places))
    start = max(0, best - 60)
    cut = " ".join(text[start:start + 300].split())
    return ("… " if start else "") + cut + (" …" if start + 300 < len(text) else "")


# --- changing: tried on paper first --------------------------------------------------------

@dataclass
class Step:
    what: str  # "make", or "put" for moving and renaming
    folder: int
    parent: int
    name: str


class Draft:
    """The folders of a workspace, to try changes on before SurfSense hears of them, by its own rules. So a plan with
    a mistake in it changes nothing. Folders that are still to be made have numbers below zero."""

    def __init__(self, known: Workspace) -> None:
        self.known = known
        self.folders = {f.id: Folder(f.id, f.parent, f.name) for f in known.folders.values()}
        self.top = next(f.id for f in known.folders.values() if f.parent is None)
        self.steps: list[Step] = []
        self.real: dict[int, int] = {}  # the numbers SurfSense gave to the new ones

    def path(self, number: int) -> str:
        folder = self.folders[number]
        return "" if folder.parent is None else "/".join(p for p in (self.path(folder.parent), folder.name) if p)

    def child(self, parent: int, name: str) -> Folder | None:
        return next((f for f in self.folders.values() if f.parent == parent and key(f.name) == key(name)), None)

    def find(self, path: str) -> Folder:
        """A folder that is there. Paths always mean the folders as they were before any change."""
        if found := self.known.folder(path):
            return found
        near = difflib.get_close_matches(key("/".join(split(path))), {key(f.path): f.path for f in self.known.folders.values() if f.path}, 3, 0.6)
        near = [f.path for n in near for f in self.known.folders.values() if key(f.path) == n]
        raise Problem(2, f'There is no folder "{path}" in SurfSense.' + (" Did you mean " + " or ".join(f'"{n}"' for n in near) + "?" if near else ""), "not_found",
                      [("See the folders", "yt2md surfsense tree")])

    def ensure(self, path: str) -> int:
        """The folder at this path. What is missing of it is planned."""
        parts, here = split(path), self.top
        if len(parts) > DEEPEST:
            raise too_deep(path, len(parts))
        for name in parts:
            found = self.child(here, name)
            if not found:
                number = min(0, *self.folders) - 1
                found = self.folders[number] = Folder(number, here, name)
                self.steps.append(Step("make", number, here, name))
            here = found.id
        return here

    def put(self, number: int, parent: int, name: str | None = None) -> bool:
        """Another place or name for a folder, with everything in it. False when that is how it is already."""
        folder = self.folders[number]
        name = name or folder.name
        if folder.parent is None:
            raise Problem(2, "The Library itself cannot be moved or renamed. Name a folder in it.", "input")
        if (parent, name) == (folder.parent, folder.name):
            return False
        if parent in self.below(number):
            raise Problem(2, f'"{self.path(number)}" cannot be moved into itself.', "into_itself")
        twin = self.child(parent, name)
        if twin and twin.id != number:
            raise Problem(2, f'"{self.path(parent) or "Library"}" already has a folder "{twin.name}". Rename one of them, or move what is in it.', "name_taken",
                          [("Rename it", f'yt2md surfsense rename "{self.path(number)}" "NEW NAME"')])
        deepest = max(self.depth(n) for n in self.below(number)) - self.depth(number) + self.depth(parent) + 1
        if deepest > DEEPEST:
            raise too_deep(f"{self.path(parent)}/{name}", deepest)
        folder.parent, folder.name = parent, name
        self.steps.append(Step("put", number, parent, name))
        return True

    def below(self, number: int) -> set[int]:
        """The folder and all that is in it."""
        result, new = set(), {number}
        while new:
            result |= new
            new = {f.id for f in self.folders.values() if f.parent in new} - result
        return result

    def depth(self, number: int) -> int:
        levels = 0
        while (parent := self.folders[number].parent) is not None:
            number, levels = parent, levels + 1
        return levels

    def carry_out(self, service: "Service") -> Iterator[Step]:
        """Now for real, in the same order. Gives each step once it is done."""
        base = f"/workspaces/{self.known.id}/folders"
        for step in self.steps:
            parent = self.real.get(step.parent, step.parent)
            if step.what == "make":
                self.real[step.folder] = service.call("POST", base, {"name": step.name, "parent_id": parent})["id"]
            else:
                service.call("PATCH", f"{base}/{self.number(step.folder)}", {"name": step.name, "parent_id": parent})
            yield step

    def number(self, folder: int) -> int:
        return self.real.get(folder, folder)


def too_deep(path: str, levels: int) -> Problem:
    return Problem(2, f"SurfSense's folders go {DEEPEST} levels deep, and {path} has {levels}.", "too_deep")


# --- changing: the local service -----------------------------------------------------------

class Service:
    def __init__(self, where: Place) -> None:
        import urllib.request  # here and not above: looking needs none of it, and starts faster
        self.address = self._address(where)
        # No proxy: this never leaves the computer.
        self._open, self._request = urllib.request.build_opener(urllib.request.ProxyHandler({})).open, urllib.request.Request
        try:
            self.call("GET", "/health", timeout=10)
        except Problem as problem:
            if problem.kind == "surfsense_busy":
                raise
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
        request = self._request(self.address + path, data=data, method=method, headers={"Content-Type": kind} if data is not None else {})
        # While it reads new files, it can be too busy to answer. A question may be asked again, a change may not:
        # it can have been made all the same.
        for again in reversed(range(PATIENT if method == "GET" else 1)):
            try:
                with self._open(request, timeout=timeout) as answer:
                    said = answer.read()
                    return json.loads(said) if said else None
            except (OSError, ValueError) as error:
                log.info("SurfSense, %s %s: %s", method, path, error)
                if hasattr(error, "code"):
                    raise self._refused(error) from None
                if not isinstance(getattr(error, "reason", error), TimeoutError):
                    raise self.closed() from None
                if not again:
                    raise Problem(5, f"SurfSense is open, but gave no answer for {timeout:g} seconds. It is probably busy with reading files. Wait a few minutes, and look "
                                  "what is there before you do it again.", "surfsense_busy", [("See what is there", "yt2md surfsense tree")]) from None

    @staticmethod
    def _refused(error) -> Problem:
        said = error.read().decode("utf-8", "replace")
        with contextlib.suppress(ValueError, AttributeError):
            said = json.loads(said).get("detail", said)
        said = said if isinstance(said, str) else json.dumps(said, ensure_ascii=False)
        log.info("SurfSense said %s: %s", error.code, said)
        return Problem(5, f"SurfSense refused: {said[:300]}", "surfsense_refused")

    def workspaces(self) -> list[Workspace]:
        return [Workspace(w["id"], w["name"]) for w in self.call("GET", "/workspaces")]

    def folders(self, workspace: int) -> Workspace:
        told = self.call("GET", f"/workspaces/{workspace}/folders")
        return Workspace(workspace, "", {f["id"]: Folder(f["id"], f["parent_id"], f["name"]) for f in told}).arrange()

    def new_workspace(self, name: str) -> Workspace:
        made = self.call("POST", "/workspaces", {"name": name})
        end = time.monotonic() + 10  # SurfSense answers a moment before it has saved it
        while made["id"] not in [w.id for w in self.workspaces()] and time.monotonic() < end:
            time.sleep(0.05)
        return Workspace(made["id"], made["name"])

    def upload(self, workspace: int, folder: int, files: list[Path]) -> dict:
        """{created, duplicates, rejected}, as SurfSense tells it."""
        edge, body = f"yt2md{os.urandom(12).hex()}", bytearray()
        body += f'--{edge}\r\nContent-Disposition: form-data; name="folder_id"\r\n\r\n{folder}\r\n'.encode()
        for file in files:
            name = file.name.replace("\\", "").replace('"', "%22").replace("\r", " ").replace("\n", " ")
            import mimetypes
            kind = "text/markdown" if file.suffix.lower() == ".md" else mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            body += f'--{edge}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\nContent-Type: {kind}\r\n\r\n'.encode()
            body += file.read_bytes() + b"\r\n"
        body += f"--{edge}--\r\n".encode()
        return self.call("POST", f"/workspaces/{workspace}/documents/upload", raw=bytes(body), kind=f"multipart/form-data; boundary={edge}", timeout=300)

    def move(self, workspace: int, folder: int, sources: list[int]) -> dict:
        """{moved, skipped}"""
        result: dict[str, list] = {"moved": [], "skipped": []}
        for start in range(0, len(sources), 1000):
            told = self.call("POST", f"/workspaces/{workspace}/documents/move", {"document_ids": sources[start:start + 1000], "folder_id": folder})
            result = {k: result[k] + told[k] for k in result}
        return result

    def state(self, workspace: int, folders: set[int]) -> dict[int, dict]:
        """What SurfSense is doing with the sources in these folders, by their number."""
        result: dict[int, dict] = {}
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
