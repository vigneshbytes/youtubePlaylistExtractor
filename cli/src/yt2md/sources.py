"""The commands for SurfSense's Sources: looking, workspaces, folders, and filing sources and files in them."""

import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path

from yt2md import engine, memory, saved, store, surfsense, ui
from yt2md.problems import Problem
from yt2md.youtube import YouTube

SURFSENSE = ("find", "tree", "search", "read", "workspace", "mkdir", "add", "move", "rename", "organize")
WHERE = '--to "Maths/Week 1"'
THERE = "surfsense:"  # in a plan, in front of a folder that is in SurfSense and not on this computer


@dataclass
class Wishes:
    """What should be where. Paths of folders in SurfSense mean the folders as they are before anything changes."""
    folders: list[str] = field(default_factory=list)  # should exist
    files: list[tuple[saved.File, str]] = field(default_factory=list)  # (file on this computer, folder)
    sources: list[tuple[int, str]] = field(default_factory=list)  # (number, folder)
    carry: list[tuple[str, str]] = field(default_factory=list)  # (folder, the folder it goes into)
    rename: list[tuple[str, str]] = field(default_factory=list)  # (folder, new name)
    fetch: bool = False  # a file SurfSense has in another folder is moved from there


class SourceCommands:
    """Part of the program in cli.py, which brings these."""
    args: argparse.Namespace
    ui: ui.Plain
    store: store.Store
    memory: memory.Memory
    stop: engine.Stop
    home: Path

    def reader(self, lang: str | None = None) -> YouTube:
        raise NotImplementedError

    def given(self, rest: list[str]) -> str:
        raise NotImplementedError

    def plan(self, rest: list[str]) -> dict[str, list[str]]:
        raise NotImplementedError

    def surfsense_place(self) -> surfsense.Place:
        return surfsense.locate(self.memory.get(memory.SURFSENSE))

    def choose_workspace(self, spaces: list[surfsense.Workspace], said: str | None = None) -> surfsense.Workspace:
        remembered = self.memory.get(memory.WORKSPACE)
        wanted = said or self.args.workspace or remembered
        if wanted:
            wanted = str(wanted).strip()
            found = [w for w in spaces if str(w.id) == wanted] or [w for w in spaces if surfsense.key(w.name) == surfsense.key(wanted)]
            if len(found) == 1:
                return found[0]
            if found:
                spaces = found
        if len(spaces) == 1 and not wanted:
            return spaces[0]
        several = bool(wanted and spaces and surfsense.key(spaces[0].name) == surfsense.key(wanted))
        steps = [(f'Always use "{w.name}"', f"yt2md remember workspace {w.id}") for w in spaces[:5]]
        if wanted and not several and not wanted.isdigit():
            steps.insert(0, ("Make it, if it should be a new one", f'yt2md surfsense workspace "{wanted}"'))
        names = ", ".join(f'{w.id} "{w.name}"' for w in spaces)
        first = "Which workspace?" if not wanted else f'Several workspaces are called "{wanted}".' if several else f'SurfSense has no workspace "{wanted}".'
        raise Problem(2, f"{first} There are: {names}. Add --workspace NUMBER, or let yt2md remember one.", "workspace_needed", steps)

    def _workspace_name(self, number: str) -> str | None:
        try:
            books = surfsense.shelf(self.surfsense_place())
            found = next((w.name for w in books.workspaces() if str(w.id) == number), None)
            books.close()
            return found
        except Problem:
            return None

    def _at(self) -> str:
        """For the commands proposed next: in the same workspace as this one."""
        return f' --workspace "{self.args.workspace}"' if self.args.workspace else ""

    def do_surfsense(self, rest: list[str]) -> int:
        what, rest = (rest[0], rest[1:]) if rest else ("", [])
        if what and what not in SURFSENSE:
            raise Problem(2, f'"yt2md surfsense {what}" does not exist. There are: {", ".join(SURFSENSE)}.', "input", [("See the instructions", "yt2md guide")])
        if self.args.to:
            self.args.to = folder_there(self.args.to)
        return getattr(self, f"_ss_{what or 'status'}")(rest)

    # --- looking ---

    def _ss_find(self, _rest) -> int:
        try:
            place = self.surfsense_place()
            self.ui.tell("surfsense_folder", f"Found: {place.data}\nYou need not do anything. The rest is only for when that is the wrong one.\n\n{surfsense.FIND}",
                         folder=str(place.data), guide=surfsense.FIND)
            return 0
        except Problem as problem:
            self.ui.tell("surfsense_folder", f"{problem}\n\n{surfsense.FIND}", folder=None, guide=surfsense.FIND)
            return 5

    def _ss_status(self, _rest) -> int:
        place = self.surfsense_place()
        books = surfsense.shelf(place)
        is_open, busy = True, False
        try:
            surfsense.Service(place)
        except Problem as problem:
            busy = problem.kind == "surfsense_busy"
            if problem.code != 6 and not busy:
                raise
            is_open = busy
        whole = isinstance(books, surfsense.Shelf)
        self.ui.say(f"Data folder   {place.data}")
        self.ui.say("SurfSense is  " + ("open, but busy: wait a little before changing something" if busy else "open: looking and changing work" if is_open else "closed: looking works, changing needs it open"))
        if not whole:
            self.ui.warn("Its database could not be read, so only sources that were ticked in an agent chat are seen. Update yt2md: yt2md update")
        spaces = [books.workspace(w.id, w.name) for w in books.workspaces()]
        remembered = self.memory.get(memory.WORKSPACE)
        self.ui.say("Workspaces")
        told = []
        for w in spaces:
            told.append({"id": w.id, "name": w.name, "folders": max(0, len(w.folders) - 1), "sources": len(w.sources), "used": str(w.id) == remembered or len(spaces) == 1,
                         "path": str(place.workspace(w.id))})
            self.ui.say(f"  {w.id:<4} {w.name}   {len(w.sources)} sources, {told[-1]['folders']} folders" + ("   <- used" if told[-1]["used"] else ""))
        books.close()
        steps = [("See the folders and sources", "yt2md surfsense tree")]
        if len(spaces) > 1 and not any(t["used"] for t in told):
            steps.insert(0, ("Choose the workspace to use from now on", f"yt2md remember workspace {spaces[0].id}"))
        steps.append(("Make another workspace", 'yt2md surfsense workspace "NAME"') if is_open else ("Open SurfSense before changing anything", None))
        self.ui.done("surfsense", folder=str(place.data), open=is_open, busy=busy, reads="database" if whole else "copies", workspaces=told, next=steps)
        return 0

    def _look(self, *, sizes: bool = False) -> tuple[surfsense.Place, surfsense.Shelf | surfsense.Copies, surfsense.Workspace]:
        place = self.surfsense_place()
        books = surfsense.shelf(place)
        chosen = self.choose_workspace(books.workspaces())
        return place, books, books.workspace(chosen.id, chosen.name, sizes=sizes)

    def _below(self, workspace: surfsense.Workspace) -> str:
        """The folder of --folder, which must exist."""
        said = "/".join(surfsense.split(self.args.folder or ""))
        if said and workspace.folders and not workspace.folder(said):
            raise Problem(2, f'There is no folder "{said}" in workspace {workspace.id}.', "not_found", [("See the folders", "yt2md surfsense tree" + self._at())])
        return said

    def _ss_tree(self, _rest) -> int:
        place, books, w = self._look(sizes=True)
        below = surfsense.key(self._below(w))
        books.close()

        def inside(path: str) -> bool:
            return not below or surfsense.key(path) == below or surfsense.key(path).startswith(below + "/")
        sources: dict[str, list] = {}
        for s in w.sources:
            if inside(s.path):
                sources.setdefault(s.path, []).append(s)
        folders = sorted({f.path: f.id for f in w.folders.values() if inside(f.path)}.items() or dict.fromkeys(sources).items(), key=lambda f: surfsense.key(f[0]).split("/"))
        self.ui.say(f'Workspace {w.id}, "{w.name}"')
        for path, number in folders:
            here, depth = sources.get(path, []), path.count("/") + 1 if path else 0
            self.ui.tell("folder", f"{'  ' * depth}{path.rsplit('/', 1)[-1] or 'Library'}/", id=number, path=path, sources=len(here), workspace=w.id)
            for s in here:
                state = "" if s.status == "ready" else f"   ({s.status}{': ' + s.error if s.error else ''})"
                file = surfsense.original(place, w.id, s.id)
                self.ui.tell("source", f"{'  ' * (depth + 1)}#{s.id}  {s.title}{state}", id=s.id, title=s.title, folder=s.path, status=s.status, type=s.type.lower(),
                             characters=s.size, error=s.error, file=str(file) if file else None)
        count = sum(map(len, sources.values()))
        amount = sum(bool(path) for path, _ in folders)  # the Library itself is none
        self.ui.done("tree", f"\n{amount} folders, {count} sources.", workspace=w.id, name=w.name, folders=amount, sources=count, next=[
            ("Search in them", 'yt2md surfsense search "WORDS"' + self._at()), ("Read one", "yt2md surfsense read NUMBER" + self._at()),
            ("Add files", f"yt2md surfsense add ITEM {WHERE}{self._at()}"), ("Move sources or whole folders", f'yt2md surfsense move NUMBER "FOLDER" {WHERE}{self._at()}'),
            ("Rearrange much at once", "yt2md surfsense organize PLAN.json" + self._at())])
        return 0

    def _ss_search(self, rest: list[str]) -> int:
        if not rest:
            raise Problem(2, 'Say what to look for: yt2md surfsense search "neural network"', "input")
        said = " ".join(rest)
        terms = [surfsense.key(" ".join(said.replace('"', " ").split()))] if self.args.phrase else surfsense.words_of(said)
        _, books, w = self._look()
        hits, found = surfsense.search(books, w, terms, below=self._below(w), most=self.args.limit or 20)
        books.close()
        for hit in hits:
            only = "".join(f', "{t}" only inside "{longer}"' for t, longer in hit["inside"].items())
            self.ui.tell("hit", f"#{hit['id']}  {hit['title']}   in {hit['folder'] or 'Library'}, {hit['times']} times{only}\n    {hit['excerpt']}\n", **hit)
        unread = sum(s.status in ("pending", "processing") for s in w.sources)
        steps = [("Read one", f"yt2md surfsense read {hits[0]['id']}{self._at()}")] if hits else []
        if hits and hits[0]["inside"]:
            steps.insert(0, ("Probably not what is meant: " + ", ".join(f'"{t}" is only inside longer words, such as "{longer}"' for t, longer in hits[0]["inside"].items())
                             + ". Try another word", None))
        rare = sorted((t for t, n in found.items() if n), key=lambda t: (found[t], -len(t)))
        if not hits and rare:
            steps.append(("No source holds all of these words. Fewer words find more, and this one is the rarest that is there", f'yt2md surfsense search "{rare[0]}"{self._at()}'))
        elif not hits:
            steps.append(("None of this is in any source. Try other words, in the language of the source", None))
        if not hits:
            steps.append(("See everything there is", "yt2md surfsense tree" + self._at()))
        self.ui.done("search", (f"{len(hits)} sources hold {said!r}." if hits else "Nothing found: every word must be in a source.")
                     + (f" SurfSense is still reading {unread} sources, which are not searched yet." if unread else ""),
                     found=len(hits), words=found, unread=unread, workspace=w.id, next=steps)
        return 0 if hits else 3

    def _ss_read(self, rest: list[str]) -> int:
        numbers = _numbers(rest)
        _, books, w = self._look()
        texts = {n: books.text(n) for n in numbers}
        books.close()
        for n, told in texts.items():
            if not told:
                raise Problem(2, f"SurfSense has no source {n}.", "not_found", [("See the sources and their numbers", "yt2md surfsense tree" + self._at())])
            if told[0] != w.id:  # a wrong number must not show a text somebody keeps apart
                raise Problem(2, f'Source {n} is not in workspace {w.id}, "{w.name}". It belongs to workspace {told[0]}.', "other_workspace",
                              [("See the sources and their numbers", "yt2md surfsense tree" + self._at()), ("If that one is meant", f"yt2md surfsense read {n} --workspace {told[0]}")])
        for n, (space, title, said) in texts.items():
            if self.args.json:
                self.ui.emit("text", id=n, title=title, workspace=space, text=said)
            else:
                self.ui.say(said or f"({title} has no text yet)")
        return 0

    # --- changing ---

    def _change(self) -> tuple[surfsense.Service, surfsense.Place, surfsense.Workspace]:
        place = self.surfsense_place()
        service = surfsense.Service(place)
        return service, place, self.choose_workspace(service.workspaces())

    def _ss_workspace(self, rest: list[str]) -> int:
        """Makes one, unless there is one of that name."""
        name = " ".join(" ".join(rest).split())
        if not 0 < len(name) <= 200:
            raise Problem(2, 'Give the new workspace a name of at most 200 letters: yt2md surfsense workspace "Maths 2026"', "input")
        if name.isdigit():
            raise Problem(2, "A name of digits only would be taken for a workspace's number. Add a word to it.", "input")
        service = surfsense.Service(self.surfsense_place())
        found = [w for w in service.workspaces() if surfsense.key(w.name) == surfsense.key(name)]
        w = found[0] if found else service.new_workspace(name)
        steps = [("Use it from now on", f"yt2md remember workspace {w.id}"), ("Make folders in it", f'yt2md surfsense mkdir "Week 1" "Week 2" --workspace {w.id}'),
                 ("Or make folders and fill them, all at once", f"yt2md surfsense organize PLAN.json --workspace {w.id}")]
        if not found:
            steps.append(("Its window lists a new workspace only after SurfSense was closed and opened again. Ask the person to do that when you are done. Everything can be put into it now", None))
        self.ui.done("workspace", f'Workspace {w.id}, "{w.name}"' + (", was there already." if found else " is made."), id=w.id, name=w.name,
                     result="already_there" if found else "made", restart_to_see_it=not found, next=steps)
        return 0

    def _ss_mkdir(self, rest: list[str]) -> int:
        if not rest:
            raise Problem(2, 'Name the folders: yt2md surfsense mkdir "Maths/Week 1" "Maths/Week 2"', "input")
        return self._arrange(Wishes(folders=[folder_there(r) for r in rest]), "mkdir")

    def _ss_rename(self, rest: list[str]) -> int:
        if len(rest) != 2:
            raise Problem(2, 'Say which folder, and its new name: yt2md surfsense rename "Maths/Week 1" "Week 01"', "input")
        if len(surfsense.split(rest[1])) != 1:
            raise Problem(2, f'"{rest[1]}" is more than a name. To put it into another folder: yt2md surfsense move "{rest[0]}" --to "FOLDER"', "input")
        return self._arrange(Wishes(rename=[(folder_there(rest[0]), rest[1])]), "renamed")

    def _ss_add(self, rest: list[str]) -> int:
        if not rest:
            raise Problem(2, f"Say what to add: yt2md surfsense add ITEM ITEM {WHERE}", "input")
        known, wanted = saved.everything(self.store), []
        for item in rest:
            wanted += self._with_folders(item, saved.pick(item, known), self.args.to)
        return self.into_surfsense(wanted)

    def _with_folders(self, item: str, files: list[saved.File], to: str | None) -> list[tuple[saved.File, str]]:
        """A folder keeps the folders in it. Without --to, a folder or a playlist brings its own name."""
        if path := saved.as_folder(item):
            return [(f, "/".join([path.name if to is None else to, *f.path.relative_to(path).parts[:-1]])) for f in files]
        if to is None and files and files[0].run and files[0].run["kind"] == "playlist" and files[0].run["run"] == item.strip().lower():
            return [(f, Path(f.run["folder"]).name) for f in files]
        return [(f, to or "") for f in files]

    def into_surfsense(self, wanted: list[tuple[saved.File, str]]) -> int:
        return self._arrange(Wishes(files=wanted), "added")

    def _ss_move(self, rest: list[str]) -> int:
        if not rest or self.args.to is None:
            raise Problem(2, f'Say which sources, by their numbers, or which folders, and where: yt2md surfsense move 12 15 "Maths/Old" {WHERE}. The top is --to ".".', "input")
        wishes = Wishes(folders=[self.args.to])
        for item in rest:
            if re.fullmatch(r"[#\d,\s]+", item):
                wishes.sources += [(n, self.args.to) for n in _numbers([item])]
            else:
                wishes.carry.append((folder_there(item), self.args.to))
        return self._arrange(wishes, "moved")

    def _ss_organize(self, rest: list[str]) -> int:
        """What should be where: files of this computer, sources by number, and SurfSense's folders."""
        wishes, wrong, known = Wishes(fetch=not self.args.again), [], saved.everything(self.store)
        for to, items in self.plan(rest).items():
            to = folder_there(to)
            wishes.folders.append(to)
            for item in items:
                if re.fullmatch(r"#?\d+", item.strip()):
                    wishes.sources.append((int(item.strip().lstrip("#")), to))
                elif item.strip().lower().startswith(THERE):
                    wishes.carry.append((folder_there(item), to))
                else:
                    try:
                        wishes.files += self._with_folders(item, saved.pick(item, known), to)
                    except Problem as problem:
                        problem.message += f' A folder in SurfSense is written "{THERE}{item.strip()[:80]}".' if problem.kind == "not_found" else ""
                        wrong.append(problem)
        if wrong:
            raise Problem(2, "Nothing was changed. " + " ".join(str(p) for p in wrong[:10]), wrong[0].kind, wrong[0].next)
        return self._arrange(wishes, "organized")

    def _arrange(self, wishes: Wishes, event: str) -> int:
        """Everything that changes something in SurfSense: first thought through to the end, then done."""
        service, place, w = self._change()
        books = surfsense.shelf(place)
        held = books.workspace(w.id, w.name)
        books.close()
        draft = surfsense.Draft(service.folders(w.id))
        try:
            uploads, moves, verdicts, elsewhere = self._think(wishes, draft, held)
        except Problem as problem:
            problem.message = f"Nothing was changed. {problem.message}"
            raise
        except OSError as error:
            raise Problem(5, f"Nothing was changed. {error.filename} cannot be read: {error.strerror or error}.", "file") from None

        count = dict.fromkeys(("folders_made", "folders_moved", "moved", "added", "already_there", "elsewhere", "stayed", "refused"), 0)
        new: dict[int, int] = {}
        failed = 0
        try:
            self._do_folders(service, draft, w, count, wishes)
            for number, folder, title in verdicts:
                count["already_there"] += 1
                self.ui.tell("source", f"#{number}  {title}   was there already", result="already_there", id=number, title=title, folder=draft.path(folder), workspace=w.id)
            self._do_moves(service, draft, w, count, moves, held)
            self._do_uploads(service, draft, w, count, uploads, elsewhere, new)
            if self.args.wait and new:
                failed = self._wait(service, w, new)
        except (Problem, KeyboardInterrupt) as error:
            end = error if isinstance(error, Problem) else Problem(130, "Stopped.")
            changed = sum(count[k] for k in ("folders_made", "folders_moved", "moved", "added"))
            if changed:
                end.message += f" Before that, {changed} changes had been made, and they stay."
                end.next = [*end.next, ("See what is there now", "yt2md surfsense tree" + self._at())]
            end.more["changed"] = changed
            raise end from None
        empty = self._emptied(draft, held, moves, new, wishes)

        waiting: dict[str, list[str]] = {}
        for _, path, twin in elsewhere:
            waiting.setdefault(path, []).append(str(twin.id))
        steps = [(f"SurfSense has them in another folder. Move them to {path or 'the top'}", f'yt2md surfsense move {" ".join(numbers)} --to "{path or "."}"{self._at()}')
                 for path, numbers in list(waiting.items())[:10]]
        if new and not self.args.wait:
            steps.append(("SurfSense is reading the new ones now. See when they are ready", "yt2md surfsense tree --json" + self._at()))
        if empty:
            steps.append((f"Nothing is left in {', '.join(empty[:10])}. yt2md deletes nothing in SurfSense: the person can delete empty folders there", None))
        steps.append(("Put files into it", f'yt2md surfsense add ITEM --to "{wishes.folders[-1]}"{self._at()}') if event == "mkdir" else ("See the result", "yt2md surfsense tree" + self._at()))
        words = {"folders_made": "folders made", "folders_moved": "folders moved or renamed", "moved": "sources moved", "added": "files added", "already_there": "were there already",
                 "elsewhere": "are in another folder", "stayed": "stayed, because the folder has the same file", "refused": "refused"}
        told = [f"{n} {words[k]}" for k, n in count.items() if n]
        self.ui.done(event, "\n" + (", ".join(told) or "Everything was like that already") + f'. Workspace {w.id}, "{w.name}".', **count,
                     not_ready=failed if self.args.wait else None, empty=empty, workspace=w.id, next=steps)
        return 3 if count["elsewhere"] or count["stayed"] or count["refused"] or failed else 0

    def _think(self, wishes: Wishes, draft: surfsense.Draft, held: surfsense.Workspace):
        """Tries all of it on the draft. Nobody has been asked to change anything when this finds a mistake."""
        by_number = {s.id: s for s in held.sources}
        targets = {path: draft.ensure(path) for path in dict.fromkeys([*wishes.folders, *(p for _, p in wishes.sources), *(p for _, p in wishes.carry)])}
        moves: dict[int, int] = {}  # source -> folder
        verdicts: list[tuple[int, int, str]] = []  # those that are where they should be
        for number, path in wishes.sources:
            if number not in by_number:
                raise Problem(2, f"Workspace {held.id} has no source {number}.", "not_found", [("See the sources and their numbers", "yt2md surfsense tree" + self._at())])
            if moves.get(number, targets[path]) != targets[path]:
                raise Problem(2, f"Source {number} should go into two folders.", "bad_plan")
            moves[number] = targets[path]
        uploads: dict[int, list[Path]] = {}  # folder -> files
        elsewhere: list[tuple[Path, str, surfsense.Source]] = []  # (file, the folder it should go into, where SurfSense has it)
        given: dict[Path, str] = {}
        for f, path in wishes.files:
            path = "/".join(surfsense.split(path))
            before = given.setdefault(f.path, path)
            if surfsense.key(before) != surfsense.key(path) and not self.args.again:
                raise Problem(2, f"{f.path.name} should go into two folders. Add --again if SurfSense should have it twice.", "bad_plan")
            twins, there = held.holds(surfsense.digest(f.path)), draft.known.folder(path)
            if here := next((s for s in twins if there and s.folder == there.id), None):
                if here.id not in moves:
                    verdicts.append((here.id, here.folder, here.title))
            elif twins and wishes.fetch and len(twins) == 1 and moves.get(twins[0].id, folder := draft.ensure(path)) == folder:
                moves[twins[0].id] = folder
            elif twins and not self.args.again:
                elsewhere.append((f.path, path, twins[0]))
            elif f.path not in uploads.setdefault(folder := draft.ensure(path), []):
                uploads[folder].append(f.path)
        for number in [n for n, folder in moves.items() if by_number[n].folder == folder]:
            verdicts.append((number, moves.pop(number), by_number[number].title))  # noqa: PERF401
        for path, into in wishes.carry:
            draft.put(draft.find(path).id, targets[into])
        for path, name in wishes.rename:
            renamed = draft.find(path)
            draft.put(renamed.id, renamed.parent, surfsense.split(name)[0])
        return uploads, moves, list(dict.fromkeys(verdicts)), elsewhere

    def _do_folders(self, service, draft: surfsense.Draft, w, count: dict, wishes: Wishes) -> None:
        changed = set()
        for step in draft.carry_out(service):
            changed.add(step.folder)
            count["folders_made" if step.what == "make" else "folders_moved"] += 1
        for number in sorted(changed, key=lambda n: surfsense.key(draft.path(n))):
            path, was = draft.path(number), draft.known.folders[number].path if number in draft.known.folders else None
            result = "made" if was is None else "renamed" if draft.known.folders[number].parent == draft.folders[number].parent else "moved"
            self.ui.tell("folder", f"{path}/   " + ("(new folder)" if was is None else f"(was {was})"), id=draft.number(number), path=path, was=was, result=result, workspace=w.id)
        for path in wishes.folders if not wishes.files and not wishes.sources else []:
            if (folder := draft.known.folder(path)) and folder.path and folder.id not in changed and not wishes.carry:
                self.ui.tell("folder", f"{folder.path}/   (was there already)", id=folder.id, path=folder.path, was=folder.path, result="already_there", workspace=w.id)
        for path, _ in wishes.carry + wishes.rename:
            if (folder := draft.known.folder(path)).id not in changed:
                self.ui.tell("folder", f"{folder.path}/   (was like that already)", id=folder.id, path=folder.path, was=folder.path, result="already_there", workspace=w.id)

    def _do_moves(self, service, draft: surfsense.Draft, w, count: dict, moves: dict[int, int], held: surfsense.Workspace) -> None:
        sources = {s.id: s for s in held.sources}
        for folder in dict.fromkeys(moves.values()):
            numbers, path = [n for n, f in moves.items() if f == folder], draft.path(folder)
            told = service.move(w.id, draft.number(folder), numbers)
            twins = {s["document_id"]: s["duplicate_of"] for s in told["skipped"]}
            for n in numbers:
                stays = n in twins
                count["stayed" if stays else "moved"] += 1
                more = {"same_as": twins[n]} if stays else {}
                self.ui.tell("source", f"#{n}  {sources[n].title}   " + (f"stays: {path or 'Library'} has the same file already, #{twins[n]}" if stays else f"-> {path or 'Library'}"),
                             result="stayed" if stays else "moved", id=n, title=sources[n].title, folder=sources[n].path if stays else path, was=sources[n].path, workspace=w.id, **more)
                if stays:
                    moves.pop(n)

    def _do_uploads(self, service, draft: surfsense.Draft, w, count: dict, uploads: dict[int, list[Path]], elsewhere: list, new: dict[int, int]) -> None:
        def verdict(file: Path, result: str, folder: str, number: int | None, words: str, **more) -> None:
            count[result] += 1
            self.ui.tell("source", f"{'#' + str(number) if number else '-':<6} {file.name}   {words}", result=result, id=number, title=file.name, folder=folder, file=str(file), workspace=w.id, **more)
        for file, path, twin in elsewhere:
            verdict(file, "elsewhere", path, twin.id, f"NOT added: it is already in {twin.path or 'Library'}", is_in=twin.path)
        for folder, files in uploads.items():
            number, path = draft.number(folder), draft.path(folder)
            for batch in surfsense.batches(files):
                told = service.upload(w.id, number, batch)
                by_name = {f.name: f for f in batch}
                for one in told["created"]:
                    new[one["id"]] = number
                    verdict(by_name.get(one["title"], batch[0]), "added", path, one["id"], "added")
                for one in told["duplicates"]:
                    verdict(by_name.get(one["filename"], batch[0]), "already_there", path, one["document_id"], "was there already")
                for one in told["rejected"]:
                    verdict(by_name.get(one["filename"], batch[0]), "refused", path, None, f"REFUSED: {one['reason']}", message=one["reason"])

    def _wait(self, service, w, new: dict[int, int]) -> int:
        """Until SurfSense has read the new ones. How many it could not read."""
        failed = 0
        self.ui.say(f"SurfSense is reading {len(new)} files...")

        def told_of(number: int, one: dict, done: int, total: int) -> None:
            nonlocal failed
            failed += one["status"] != "ready"
            self.ui.tell("read", f"{done:>4} of {total}  #{number}  {one['title']}   {one['status']}" + (f": {one['error_message']}" if one.get("error_message") else ""),
                         id=number, title=one["title"], status=one["status"], error=one.get("error_message"), done=done, total=total)
        finished = surfsense.wait(service, w.id, new, told_of)
        return failed + len(new) - len(finished)

    @staticmethod
    def _emptied(draft: surfsense.Draft, held: surfsense.Workspace, moves: dict[int, int], new: dict[int, int], wishes: Wishes) -> list[str]:
        """Folders that this has emptied. Those that were empty before, or were asked for, are not worth a word."""
        def full(folders, sources: set) -> set:
            """Folders that hold a source, or a folder that does."""
            result = set()
            for number in sources & set(folders):
                while number is not None and number not in result:
                    result.add(number)
                    number = folders[number].parent
            return result
        asked = {draft.known.folder(p).id for p in wishes.folders if draft.known.folder(p)}
        before = full(draft.known.folders, {s.folder for s in held.sources})
        now = full(draft.folders, {moves.get(s.id, s.folder) for s in held.sources} | {n for n in draft.folders if draft.number(n) in new.values()})
        lost = before - now - asked - {draft.top}
        return sorted((draft.path(n) for n in lost if draft.folders[n].parent not in lost), key=surfsense.key)


def folder_there(said: str) -> str:
    """A folder in SurfSense, as somebody wrote it. A path of this computer is a mistake, and often nobody's: Git Bash,
    which assistants use on Windows, turns "/" into "C:/Program Files/Git/" before yt2md sees it."""
    path = said.strip()[len(THERE):] if said.strip().lower().startswith(THERE) else said
    if re.match(r"\s*[A-Za-z]:[\\/]", path):
        raise Problem(2, f'"{path}" is a folder of this computer, not of SurfSense. There, folders are written "Maths/Week 1", and the top is ".".', "input",
                      [("See the folders", "yt2md surfsense tree")])
    return path


def _numbers(rest: list[str]) -> list[int]:
    numbers = [r.strip().lstrip("#") for word in rest for r in word.replace(",", " ").split()]
    if not numbers or not all(n.isdigit() for n in numbers):
        raise Problem(2, "Give the numbers of the sources, as yt2md surfsense tree shows them, such as 12 15.", "input")
    return [int(n) for n in dict.fromkeys(numbers)]
