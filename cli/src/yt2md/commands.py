"""The commands around the files: checking links, folders, remembering, and SurfSense."""

import json
import sys
from importlib import resources
from pathlib import Path

from yt2md import check, links, memory, paths, saved, surfsense
from yt2md.problems import Problem

SURFSENSE = ("find", "tree", "search", "read", "mkdir", "add", "move", "organize")
WHERE = '--to "Maths/Week 1"'


class Commands:
    """Part of the program in cli.py, which brings args, ui, home, store and memory."""

    # --- links ---

    def given(self, rest: list[str]) -> str:
        """The text of a command: its words, a file, or - for what is piped in."""
        if self.args.file:
            try:
                return " ".join(rest) + "\n" + self.memory.folder(self.args.file).read_text(encoding="utf-8-sig", errors="replace")
            except OSError as error:
                raise Problem(2, f"{self.args.file} cannot be read: {error.strerror or error}.", "file") from None
        if rest == ["-"]:
            return sys.stdin.buffer.read().decode("utf-8-sig", "replace")
        return " ".join(rest)

    def do_check(self, rest: list[str]) -> int:
        found = links.scan(self.given(rest))
        if not found:
            raise Problem(2, f"There is no link in that text. A link looks like {links.EXAMPLE}", "no_links")
        verdicts = []
        for v in check.check(found, online=not self.args.offline):
            verdicts.append(v)
            self.ui.tell("link", _link_line(v), number=len(verdicts), **v)
        count = {s: sum(v["state"] == s for v in verdicts) for s in (check.WORKS, check.BROKEN, check.UNSURE)}
        good = [v["url"] for v in verdicts if v["state"] != check.BROKEN]
        steps = []
        if good:
            steps.append(("Save the ones that work" if count[check.BROKEN] else "Save them", "yt2md " + " ".join(f'"{u}"' for u in good) + " --yes --json"))
        if count[check.BROKEN]:
            steps.append(("Ask for the right links in place of the broken ones", None))
        self.ui.done("checked", f"\n{count['works']} work, {count['broken']} broken, {count['unsure']} not sure.", **count, next=steps)
        return 0 if count[check.WORKS] == len(verdicts) else 3

    # --- saved files and folders ---

    def do_files(self, rest: list[str]) -> int:
        known = saved.everything(self.store)
        chosen = [f for item in rest for f in saved.pick(item, known)] if rest else known
        there = self._in_surfsense()
        for f in chosen:
            held = there(f)
            self.ui.tell("file", f"{(f.video or {}).get('id', '-'):<12} {paths.short(f.path)}" + (f"   (in SurfSense: {held['folder'] or 'Library'})" if held else ""),
                         video=(f.video or {}).get("id"), title=f.title, file=str(f.path), folder=str(f.path.parent), run=(f.run or {}).get("run"), surfsense=held)
        self.ui.done("files", f"\n{len(chosen)} files.", count=len(chosen), next=[("File some in a folder", f"yt2md move ITEM ITEM {WHERE}"), ("Put some into SurfSense", f"yt2md surfsense add ITEM ITEM {WHERE}")] if chosen else [("Save something", f'yt2md "{links.EXAMPLE}"')])
        return 0

    def _in_surfsense(self):
        """Says where SurfSense holds a file, when it can be found at all."""
        try:
            books = surfsense.shelf(surfsense.locate(self.memory.get(memory.SURFSENSE)))
            spaces = [books.workspace(w.id, w.name) for w in books.workspaces()]
            books.close()
        except Problem:
            spaces = []
        held = {s.digest: {"workspace": w.id, "folder": s.path, "source": s.id} for w in spaces for s in w.sources if s.digest}

        def there(file: saved.File) -> dict | None:
            try:
                return held.get(surfsense.digest(file.path)) if held else None
            except OSError:
                return None
        return there

    def do_move(self, rest: list[str]) -> int:
        if not rest or not self.args.to:
            raise Problem(2, f"Say what to move and where: yt2md move ITEM ITEM {WHERE}", "input")
        return self._file_away({self.args.to: rest})

    def do_organize(self, rest: list[str]) -> int:
        return self._file_away(self.plan(rest))

    def plan(self, rest: list[str]) -> dict[str, list[str]]:
        """{folder: [items]} from a file, from what is piped in, or typed."""
        text = self.given(rest)
        if len(rest) == 1 and not self.args.file and rest != ["-"] and not text.lstrip().startswith("{"):
            self.args.file, text = rest[0], None
            text = self.given([])
        try:
            told = json.loads(text)
            plan = {str(folder): [str(i) for i in ([items] if isinstance(items, (str, int)) else items)] for folder, items in told.items()}
        except (ValueError, AttributeError, TypeError):
            raise Problem(2, 'A plan is JSON, each folder with its items: {"Maths/Week 1": ["VIDEO CODE", "a file.md"], "Maths/Week 2": ["r3"]}', "bad_plan") from None
        if not plan:
            raise Problem(2, "The plan is empty.", "bad_plan")
        return plan

    def _file_away(self, plan: dict[str, list[str]]) -> int:
        """Everything is looked up first, so a mistake in the plan changes nothing."""
        known, wanted, wrong = saved.everything(self.store), [], []
        for to, items in plan.items():
            for item in items:
                try:
                    wanted += [(f, to) for f in saved.pick(item, known)]
                except Problem as problem:
                    wrong.append(problem)
        if wrong:
            raise Problem(2, "Nothing was moved. " + " ".join(str(p) for p in wrong[:10]), wrong[0].kind, wrong[0].next)
        moved = 0
        for f, to in wanted:
            full = saved.is_full_path(to) or self.memory.folder(to) != Path(to).expanduser().absolute()
            base = self.memory.folder(self.args.out) if self.args.out else Path(f.run["folder"]) if f.run else f.path.parent
            folder = self.memory.folder(to) if full else base / saved.subfolder(to)
            before = f.path
            try:
                after = saved.move(f, folder, self.store)
            except OSError as error:
                raise Problem(5, f"{paths.short(before)} cannot be moved: {error.strerror or error}. {moved} were moved before it.", "file") from None
            moved += after != before
            self.ui.tell("file", f"{paths.short(after)}" + ("" if after != before else "   (was there already)"), video=(f.video or {}).get("id"), title=f.title,
                         file=str(after), folder=str(after.parent), was=str(before), result="moved" if after != before else "already_there")
        self.ui.done("organized", f"\n{moved} files moved into {len(plan)} folders.", moved=moved, folders=len(plan),
                     next=[("Put them into SurfSense too", "yt2md surfsense organize PLAN.json")])
        return 0

    # --- remembering ---

    def do_remember(self, rest: list[str]) -> int:
        if not rest:
            known = self.memory.all()
            for name, value in known.items():
                self.ui.tell("remembered", f"{name:<12} {value}", name=name, value=value)
            if not known:
                self.ui.say("Nothing yet. Some names have a meaning:\n" + "\n".join(f"  {n:<12} {what}" for n, what in memory.SPECIAL.items())
                            + '\nAny other name is a folder of your own:\n  yt2md remember lectures "D:\\Lectures"\n  yt2md "LINK" --out lectures')
            self.ui.done("remember", count=len(known))
            return 0
        if len(rest) != 2:
            raise Problem(2, 'Give a name and a folder: yt2md remember surfsense "C:\\Users\\YOU\\.surfsense"', "input")
        name, value = memory.name_of(rest[0]), rest[1].strip().strip("\"'")
        steps, more = [], {}
        if name == memory.WORKSPACE:
            books = surfsense.shelf(self.surfsense_place())
            chosen = self.choose_workspace(books.workspaces(), value)
            books.close()
            value, said = str(chosen.id), f'Remembered: workspace {chosen.id}, "{chosen.name}".'
        else:
            folder = self.memory.folder(value)
            if name == memory.SURFSENSE:
                found = surfsense.place(folder)
                if not found:
                    raise Problem(2, f"{value} is not SurfSense's data folder, and is not inside it: there is no {surfsense.DATABASE}.", "surfsense_not_found",
                                  [("See how to find the folder", "yt2md surfsense find")])
                if number := surfsense.workspace_in(str(folder)):
                    more["workspace_in_path"] = number
                    steps.append((f"That folder belongs to workspace {number}. To always use that one", f"yt2md remember workspace {number}"))
                folder = found.fixed
                steps.append(("See what is in it", "yt2md surfsense"))
            elif folder.exists() and not folder.is_dir():
                raise Problem(2, f"{folder} is a file, not a folder.", "input")
            else:
                more["exists"] = folder.is_dir()
                steps.append(("Save there", f'yt2md "LINK" --out {name}' if name != memory.OUT else 'yt2md "LINK"'))
            value = str(folder)
            said = f"Remembered: {name} is {value}" + ("" if more.get("exists", True) else "  (it is made when it is first needed)")
        self.memory.set(name, value)
        self.ui.done("remembered", said, name=name, value=value, **more, next=steps)
        return 0

    def do_forget(self, rest: list[str]) -> int:
        if len(rest) != 1:
            raise Problem(2, "Say which name: yt2md forget lectures", "input")
        if not self.memory.forget(rest[0]):
            raise Problem(2, f'"{rest[0]}" was not remembered. See the names with: yt2md remember', "not_found")
        self.ui.tell("forgotten", f"Forgotten: {rest[0].lower()}. The folder itself is as it was.", name=rest[0].lower())
        return 0

    def do_guide(self) -> int:
        text = resources.files("yt2md").joinpath("guide.md").read_text(encoding="utf-8")
        if self.args.json:
            self.ui.emit("guide", text=text)
        else:
            print(text)
        return 0

    # --- SurfSense ---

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
        names = ", ".join(f'{w.id} "{w.name}"' for w in spaces)
        first = "Which workspace?" if not wanted else f'Several workspaces are called "{wanted}".' if spaces and surfsense.key(spaces[0].name) == surfsense.key(wanted) else f'SurfSense has no workspace "{wanted}".'
        raise Problem(2, f"{first} There are: {names}. Add --workspace NUMBER, or let yt2md remember one.", "workspace_needed",
                      [(f'Always use "{w.name}"', f"yt2md remember workspace {w.id}") for w in spaces[:5]])

    def do_surfsense(self, rest: list[str]) -> int:
        what, rest = (rest[0], rest[1:]) if rest else ("", [])
        if what and what not in SURFSENSE:
            raise Problem(2, f'"yt2md surfsense {what}" does not exist. There are: {", ".join(SURFSENSE)}.', "input", [("See the instructions", "yt2md guide")])
        return getattr(self, f"_ss_{what or 'status'}")(rest)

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
        try:
            surfsense.Service(place)
            is_open = True
        except Problem as problem:
            if problem.code != 6:
                raise
            is_open = False
        whole = isinstance(books, surfsense.Shelf)
        self.ui.say(f"Data folder   {place.data}")
        self.ui.say("SurfSense is  " + ("open: looking and adding work" if is_open else "closed: looking works, adding needs it open"))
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
        if not is_open:
            steps.append(("Open SurfSense before adding or moving anything", None))
        self.ui.done("surfsense", folder=str(place.data), open=is_open, reads="database" if whole else "copies", workspaces=told, next=steps)
        return 0

    def _look(self) -> tuple[surfsense.Place, surfsense.Shelf | surfsense.Copies, surfsense.Workspace]:
        place = self.surfsense_place()
        books = surfsense.shelf(place)
        chosen = self.choose_workspace(books.workspaces())
        return place, books, books.workspace(chosen.id, chosen.name)

    def _below(self, workspace: surfsense.Workspace) -> str:
        """The folder of --folder, which must exist."""
        said = "/".join(surfsense.split(self.args.folder or ""))
        if said and workspace.folders and not workspace.folder(said):
            raise Problem(2, f'There is no folder "{said}" in workspace {workspace.id}.', "not_found", [("See the folders", "yt2md surfsense tree")])
        return said

    def _ss_tree(self, _rest) -> int:
        place, books, w = self._look()
        below = surfsense.key(self._below(w))
        books.close()

        def inside(path: str) -> bool:
            return not below or surfsense.key(path) == below or surfsense.key(path).startswith(below + "/")
        sources: dict[str, list] = {}
        for s in w.sources:
            if inside(s.path):
                sources.setdefault(s.path, []).append(s)
        folders = sorted({f.path: f.id for f in w.folders.values() if inside(f.path)}.items() or {p: None for p in sources}.items(), key=lambda f: surfsense.key(f[0]).split("/"))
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
        self.ui.done("tree", f"\n{amount} folders, {count} sources.", workspace=w.id, folders=amount, sources=count, next=[
            ("Search in them", 'yt2md surfsense search "WORDS"'), ("Read one", "yt2md surfsense read NUMBER"),
            ("Add files", f"yt2md surfsense add ITEM {WHERE}"), ("Move sources", f"yt2md surfsense move NUMBER {WHERE}")])
        return 0

    def _ss_search(self, rest: list[str]) -> int:
        if not rest:
            raise Problem(2, 'Say what to look for: yt2md surfsense search "neural network"', "input")
        _, books, w = self._look()
        # Words given apart are separate, one argument with a space in it is as its author wrote it.
        hits = surfsense.search(books, w, " ".join(rest), below=self._below(w), most=self.args.limit or 20)
        books.close()
        for hit in hits:
            self.ui.tell("hit", f"#{hit['id']}  {hit['title']}   in {hit['folder'] or 'Library'}, {hit['times']} times\n    {hit['excerpt']}\n", **hit)
        unread = sum(s.status in ("pending", "processing") for s in w.sources)
        self.ui.done("search", (f"{len(hits)} sources hold {' and '.join(rest)!r}." if hits else "Nothing found. Try fewer or other words: every word must be in a source.")
                     + (f" SurfSense is still reading {unread} sources, which are not searched yet." if unread else ""), found=len(hits), unread=unread, workspace=w.id, next=[("Read one", f"yt2md surfsense read {hits[0]['id']}")] if hits else [("See everything there is", "yt2md surfsense tree")])
        return 0 if hits else 3

    def _ss_read(self, rest: list[str]) -> int:
        numbers = _numbers(rest)
        books = surfsense.shelf(self.surfsense_place())
        texts = {n: books.text(n) for n in numbers}
        books.close()
        if missing := [n for n, t in texts.items() if not t]:
            raise Problem(2, f"SurfSense has no source {missing[0]}.", "not_found", [("See the sources and their numbers", "yt2md surfsense tree")])
        for n, (space, title, text) in texts.items():
            if self.args.json:
                self.ui.emit("text", id=n, title=title, workspace=space, text=text)
            else:
                print(text or f"({title} has no text yet)")
        return 0

    def _change(self) -> tuple[surfsense.Service, surfsense.Place, surfsense.Workspace]:
        place = self.surfsense_place()
        service = surfsense.Service(place)
        return service, place, self.choose_workspace(service.workspaces())

    def _ss_mkdir(self, rest: list[str]) -> int:
        if not rest:
            raise Problem(2, 'Name the folder: yt2md surfsense mkdir "Maths/Week 1"', "input")
        service, _, w = self._change()
        for path in rest:
            folder, made = service.ensure(w.id, path)
            self.ui.tell("folder", f"{folder.path or 'Library'}" + ("   (made)" if made else "   (was there already)"), id=folder.id, path=folder.path, made=made, workspace=w.id)
        self.ui.done("mkdir", workspace=w.id, next=[("Put files into it", f'yt2md surfsense add ITEM --to "{rest[-1]}"')])
        return 0

    def _ss_add(self, rest: list[str]) -> int:
        if not rest:
            raise Problem(2, f"Say what to add: yt2md surfsense add ITEM ITEM {WHERE}", "input")
        known, wanted = saved.everything(self.store), []
        for item in rest:
            wanted += self._with_folders(item, saved.pick(item, known))
        return self.into_surfsense(wanted)

    def _with_folders(self, item: str, files: list[saved.File]) -> list[tuple[saved.File, str]]:
        """A folder keeps the folders in it. Without --to, a folder or a playlist brings its own name."""
        path = Path(item).expanduser()
        if path.is_dir():
            top = self.args.to if self.args.to is not None else path.absolute().name
            return [(f, "/".join([top, *f.path.relative_to(path.absolute()).parts[:-1]])) for f in files]
        if self.args.to is None and files and files[0].run and files[0].run["kind"] == "playlist" and files[0].run["run"] == item.strip().lower():
            return [(f, Path(f.run["folder"]).name) for f in files]
        return [(f, self.args.to or "") for f in files]

    def into_surfsense(self, wanted: list[tuple[saved.File, str]]) -> int:
        """Files into folders. Says for each what became of it."""
        service, place, w = self._change()
        books = surfsense.shelf(place)
        held = books.workspace(w.id, w.name)
        books.close()
        for _, path in wanted:
            if len(surfsense.split(path)) > surfsense.DEEPEST:
                raise Problem(2, f"SurfSense's folders go {surfsense.DEEPEST} levels deep, and {path} has {len(surfsense.split(path))}.", "too_deep")
        count = {"added": 0, "already_there": 0, "elsewhere": 0, "refused": 0}
        new: dict[int, int] = {}

        def verdict(file: Path, result: str, folder: str, number: int | None = None, message: str = "") -> None:
            count[result] += 1
            words = {"added": "added", "already_there": "was there already", "elsewhere": f"NOT added: it is already in {message or 'Library'}", "refused": f"REFUSED: {message}"}[result]
            self.ui.tell("source", f"{'#' + str(number) if number else '-':<6} {file.name}   {words}", result=result, id=number, title=file.name, folder=folder, file=str(file), workspace=w.id,
                         **({"is_in": message} if result == "elsewhere" else {"message": message} if message else {}))
        places: dict[str, list[Path]] = {}
        for f, path in wanted:
            path = "/".join(surfsense.split(path))
            twins = [] if self.args.again else [s for s in held.holds(surfsense.digest(f.path)) if surfsense.key(s.path) != surfsense.key(path)]
            if twins:
                verdict(f.path, "elsewhere", path, twins[0].id, twins[0].path)
            elif f.path not in places.setdefault(path, []):
                places[path].append(f.path)
        for path, files in places.items():
            if not files:
                continue
            folder, made = service.ensure(w.id, path)
            self.ui.tell("folder", f"{folder.path or 'Library'}/" + ("   (new folder)" if made else ""), id=folder.id, path=folder.path, made=made, workspace=w.id)
            for batch in surfsense.batches(files):
                told = service.upload(w.id, folder.id, batch)
                by_name = {f.name: f for f in batch}
                for one in told["created"]:
                    new[one["id"]] = folder.id
                    verdict(by_name.get(one["title"], batch[0]), "added", folder.path, one["id"])
                for one in told["duplicates"]:
                    verdict(by_name.get(one["filename"], batch[0]), "already_there", folder.path, one["document_id"])
                for one in told["rejected"]:
                    verdict(by_name.get(one["filename"], batch[0]), "refused", folder.path, None, one["reason"])
        failed = 0
        if self.args.wait and new:
            self.ui.say(f"SurfSense is reading {len(new)} files...")

            def told_of(number: int, one: dict, done: int, total: int) -> None:
                nonlocal failed
                failed += one["status"] != "ready"
                self.ui.tell("read", f"{done:>4} of {total}  #{number}  {one['title']}   {one['status']}" + (f": {one['error_message']}" if one.get("error_message") else ""),
                             id=number, title=one["title"], status=one["status"], error=one.get("error_message"), done=done, total=total)
            finished = surfsense.wait(service, w.id, new, told_of)
            failed += len(new) - len(finished)
        steps = []
        if new and not self.args.wait:
            steps.append(("SurfSense is reading them now. See when they are ready", "yt2md surfsense tree --json"))
        if count["elsewhere"]:
            steps.append(("Move the ones that are elsewhere", f"yt2md surfsense move NUMBER {WHERE}"))
        self.ui.done("added", f"\n{count['added']} added to workspace {w.id}, {count['already_there']} were there already, {count['elsewhere']} are in another folder, {count['refused']} refused.",
                     **count, not_ready=failed if self.args.wait else None, workspace=w.id, next=steps)
        return 3 if count["elsewhere"] or count["refused"] or failed else 0

    def _ss_move(self, rest: list[str]) -> int:
        if not rest or self.args.to is None:
            raise Problem(2, f"Say which sources, by their numbers, and where: yt2md surfsense move 12 15 {WHERE}", "input")
        return self._refile({self.args.to: _numbers(rest)})

    def _refile(self, plan: dict[str, list[int]]) -> int:
        service, place, w = self._change()
        books = surfsense.shelf(place)
        titles = {s.id: s.title for s in books.workspace(w.id).sources}
        books.close()
        if missing := [n for numbers in plan.values() for n in numbers if n not in titles]:
            raise Problem(2, f"Nothing was moved. Workspace {w.id} has no source {missing[0]}.", "not_found", [("See the sources and their numbers", "yt2md surfsense tree")])
        moved = skipped = 0
        for path, numbers in plan.items():
            folder, made = service.ensure(w.id, path)
            told = service.move(w.id, folder.id, numbers)
            twins = {s["document_id"]: s["duplicate_of"] for s in told["skipped"]}
            for n in numbers:
                moved, skipped = moved + (n not in twins), skipped + (n in twins)
                self.ui.tell("source", f"#{n}  {titles[n]}   " + (f"stays: {folder.path or 'Library'} already holds the same file, #{twins[n]}" if n in twins else f"-> {folder.path or 'Library'}"),
                             id=n, title=titles[n], folder=folder.path, result="already_there" if n in twins else "moved", workspace=w.id)
        self.ui.done("moved", f"\n{moved} moved, {skipped} stayed.", moved=moved, stayed=skipped, workspace=w.id, next=[("See the result", "yt2md surfsense tree")])
        return 3 if skipped else 0

    def _ss_organize(self, rest: list[str]) -> int:
        """A plan of saved files to add and sources to move, looked up completely before the first step."""
        known, add, refile, wrong = saved.everything(self.store), [], {}, []
        for to, items in self.plan(rest).items():
            for item in items:
                if item.strip().lstrip("#").isdigit():
                    refile.setdefault(to, []).append(int(item.strip().lstrip("#")))
                    continue
                try:
                    add += [(f, to) for f in saved.pick(item, known)]
                except Problem as problem:
                    wrong.append(problem)
        if wrong:
            raise Problem(2, "Nothing was changed. " + " ".join(str(p) for p in wrong[:10]), wrong[0].kind, wrong[0].next)
        codes = [self._refile(refile)] if refile else []
        if add:
            codes.append(self.into_surfsense(add))
        return max(codes)


def _numbers(rest: list[str]) -> list[int]:
    numbers = [r.strip().lstrip("#") for word in rest for r in word.replace(",", " ").split()]
    if not numbers or not all(n.isdigit() for n in numbers):
        raise Problem(2, "Give the numbers of the sources, as yt2md surfsense tree shows them, such as 12 15.", "input")
    return [int(n) for n in dict.fromkeys(numbers)]


def _link_line(v: dict) -> str:
    if v["state"] == check.WORKS:
        by = f" by {v['channel']}" if v["channel"] else ""
        return f"works     {v['what']}: {v['title']}{by}\n          {v['url']}"
    return f"{'BROKEN' if v['state'] == check.BROKEN else 'not sure':<9} {v['text'][:100]}\n          {v['message']}"
