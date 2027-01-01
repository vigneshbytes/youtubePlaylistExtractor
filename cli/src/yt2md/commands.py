"""The commands around the files: checking links, folders, and remembering."""

import json
import sqlite3
import sys
import time
from importlib import resources
from pathlib import Path
from typing import Any

from yt2md import check, engine, languages, links, memory, paths, saved, surfsense, text, ui
from yt2md.problems import Problem
from yt2md.sources import WHERE, SourceCommands


class Commands(SourceCommands):
    """Part of the program in cli.py."""

    # --- links ---

    @staticmethod
    def language(said: str | None, how: str) -> str | None:
        """As a code. None when nothing was said."""
        if said is None:
            return None
        if code := languages.code_of(said):
            return code
        raise Problem(2, f'"{said}" is no language. Give its name or code, such as English, en or hi, or "{languages.ANY}" for whatever is spoken: {how}', "input")

    def given(self, rest: list[str]) -> str:
        """The text of a command: its words, a file, or - for what is piped in."""
        if self.args.file:
            try:
                return " ".join(rest) + "\n" + text.decode(self.memory.folder(self.args.file).read_bytes())
            except OSError as error:
                raise Problem(2, f"{self.args.file} cannot be read: {error.strerror or error}.", "file") from None
        if rest == ["-"]:
            return text.decode(sys.stdin.buffer.read())
        return " ".join(rest)

    def do_check(self, rest: list[str]) -> int:
        found = links.scan(self.given(rest))
        if not found:
            raise Problem(2, f"There is no link in that text. A link looks like {links.EXAMPLE}", "no_links")
        verdicts, known, why_not, get = [], check.Known(self.home), "Its form is right. It was not looked up.", None
        if wait := engine.resting(self.store):
            why_not = f"Not looked up, because YouTube refused a short while ago. It is asked nothing for another {ui.about(wait)}."
        elif not self.args.offline:
            get = self.reader().get
        if self.args.offline:
            known.told.clear()
        if len(found) > 1 and get:
            self.ui.say(f"Checking {len(found)} links...")
        try:
            for v in check.check(found, known, get, why_not=why_not):
                verdicts.append(v)
                self.ui.tell("link", _link_line(v), number=len(verdicts), **v)
        finally:
            if get:
                known.save()
                if not self.store.now():  # the first video after it keeps its distance, too
                    self.store.note_manners(last=time.time())
        count = {s: sum(v["state"] == s for v in verdicts) for s in (check.WORKS, check.BROKEN, check.UNSURE)}
        good = [v["url"] for v in verdicts if v["state"] != check.BROKEN]
        steps = []
        if good:
            command = "yt2md " + " ".join(f'"{u}"' for u in good) + " --yes --json"
            lists = sum(v["state"] != check.BROKEN and "playlist" in v["what"] for v in verdicts)
            steps.append((("Save the ones that work" if count[check.BROKEN] else "Save them") + (f", with ALL videos of the {'playlist' if lists == 1 else f'{lists} playlists'}" if lists else ""), command))
            if lists:
                steps.append((f"When only the first N videos of {'it' if lists == 1 else 'each playlist'} are wanted", command + " --limit N"))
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
                         video=(f.video or {}).get("id"), title=f.title, language=(f.record or {}).get("language"), file=str(f.path), folder=str(f.path.parent),
                         run=(f.run or {}).get("run"), surfsense=held)
        steps: list[tuple[str, str | None]] = [("Save something", f'yt2md "{links.EXAMPLE}"')]
        if chosen:
            steps = [("File some in a folder", f"yt2md move ITEM ITEM {WHERE}"), ("Put some into SurfSense", f"yt2md surfsense add ITEM ITEM {WHERE}")]
        self.ui.done("files", f"\n{len(chosen)} files.", count=len(chosen), next=steps)
        return 0

    def _in_surfsense(self):
        """Says where SurfSense holds a file, when it can be found at all."""
        try:
            books = surfsense.shelf(surfsense.locate(self.memory.get(memory.SURFSENSE)))
            spaces = [books.workspace(w.id, w.name) for w in books.workspaces()]
            books.close()
        except (Problem, sqlite3.Error):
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

    def do_rename(self, rest: list[str]) -> int:
        """A folder on this computer. Files keep the names of their videos."""
        if len(rest) != 2:
            raise Problem(2, 'Say which folder, and its new name: yt2md rename "D:\\Maths\\Week 1" "Week 01"', "input")
        folder = saved.as_folder(rest[0]) or self.memory.folder(rest[0])
        if not folder.is_dir():
            raise Problem(2, f"There is no folder {rest[0]}. Only folders are renamed: files keep the title of their video.", "not_found")
        if len(new := saved.subfolder(rest[1]).parts) != 1:
            raise Problem(2, f'"{rest[1]}" is more than a name. To put it into another folder: yt2md move "{rest[0]}" --to "FOLDER"', "input")
        target = folder.parent / new[0]
        if target.exists():
            raise Problem(2, f"There already is a {paths.short(target)}. Nothing was renamed.", "name_taken")
        saved.check_folder(folder, target)
        return self._carry_out([], [(folder, target)], 1, renamed=True)

    def plan(self, rest: list[str]) -> dict[str, list[str]]:
        """{folder: [items]} from a file, from what is piped in, or typed. A folder without items is only made."""
        said = self.given(rest)
        if len(rest) == 1 and not self.args.file and rest != ["-"] and not said.lstrip().startswith("{"):
            self.args.file = rest[0]
            said = self.given([])
        try:
            told = json.loads(said)
            plan = {str(folder): [str(i) for i in ([items] if isinstance(items, (str, int)) else items)] for folder, items in told.items()}
        except (ValueError, AttributeError, TypeError):
            raise Problem(2, 'A plan is JSON, each folder with its items: {"Maths/Week 1": ["VIDEO CODE", "a file.md"], "Maths/Week 2": ["r3"]}', "bad_plan") from None
        if not plan:
            raise Problem(2, "The plan is empty.", "bad_plan")
        return plan

    def _file_away(self, plan: dict[str, list[str]]) -> int:
        """Everything is looked up first, so a mistake in the plan changes nothing."""
        known, wrong = saved.everything(self.store), []
        files: list[tuple[saved.File | None, Path]] = []
        folders: list[tuple[Path, Path]] = []
        for to, items in plan.items():
            given = self.memory.folder(to) if saved.is_full_path(to) or self.memory.named(to) is not None else None
            try:
                if not items and not given and not self.args.out:
                    raise Problem(2, f'Where should the empty folder "{to}" be made? Add --out FOLDER, or give its full path.', "no_folder")
                if not items:
                    files.append((None, given or self.memory.folder(self.args.out) / saved.subfolder(to)))
                for item in items:
                    if folder := saved.as_folder(item):
                        base = self.memory.folder(self.args.out) if self.args.out else folder.parent
                        target = (given or base / saved.subfolder(to)) / folder.name
                        saved.check_folder(folder, target)
                        folders.append((folder, target))
                        continue
                    for f in saved.pick(item, known):
                        base = self.memory.folder(self.args.out) if self.args.out else Path(f.run["folder"]) if f.run else f.path.parent
                        files.append((f, given or base / saved.subfolder(to)))
            except Problem as problem:
                wrong.append(problem)
        for i, (a, _) in enumerate(folders):
            if twice := next((b for j, (b, _) in enumerate(folders) if i != j and (a == b or b in a.parents)), None):
                wrong.append(Problem(2, f"{paths.short(a)} is in the plan twice, by itself or inside {paths.short(twice)}.", "bad_plan"))
        if wrong:
            raise Problem(2, "Nothing was moved. " + " ".join(str(p) for p in wrong[:10]), wrong[0].kind, wrong[0].next)
        return self._carry_out(files, folders, len(plan), known)

    def _carry_out(self, files: list[tuple[saved.File | None, Path]], folders: list[tuple[Path, Path]], count: int, known: list[saved.File] | None = None, *, renamed: bool = False) -> int:
        known = saved.everything(self.store) if known is None else known
        left = dict.fromkeys([*(f.path.parent for f, _ in files if f), *(folder.parent for folder, _ in folders)])
        moved, now = 0, Path()

        def tell(f: saved.File, before: Path) -> None:
            nonlocal moved
            moved += f.path != before
            self.ui.tell("file", f"{paths.short(f.path)}" + ("" if f.path != before else "   (was there already)"), video=(f.video or {}).get("id"), title=f.title,
                         file=str(f.path), folder=str(f.path.parent), was=str(before), result="moved" if f.path != before else "already_there")
        try:
            with self.stop.careful():
                for f, folder in files:
                    self.stop.here()
                    now = f.path if f else folder
                    if not f:
                        folder.mkdir(parents=True, exist_ok=True)
                        self.ui.tell("folder", f"{paths.short(folder)}   (made)", path=str(folder))
                        continue
                    before = f.path
                    saved.move(f, folder, self.store)
                    tell(f, before)
                for folder, target in folders:
                    now = folder
                    for before, f in saved.move_folder(folder, target, known, self.store):
                        tell(f, before)
                        self.stop.here()
                    self.ui.tell("folder", f"{paths.short(target)}/" + (f"   ({paths.short(folder)} still holds other files)" if folder.exists() else ""),
                                 path=str(target), was=str(folder), result="renamed" if renamed else "moved", other_files_stayed=folder.exists())
        except (OSError, engine.Interrupted) as error:
            why = f"{paths.short(now)} cannot be moved: {error.strerror or error}." if isinstance(error, OSError) else "Stopped."
            raise Problem(5 if isinstance(error, OSError) else 130, f"{why} {moved} files were moved before that.", "file" if isinstance(error, OSError) else None,
                          [("See where every file is now", "yt2md files --json")], changed=moved) from None
        empty = saved.emptied(list(left)) if moved else []
        steps: list[tuple[str, str | None]] = [(f"Nothing is left in {', '.join(map(paths.short, empty[:10]))}. yt2md does not delete the folder: the person can" if len(empty) == 1 else
                  f"Nothing is left in these folders: {', '.join(map(paths.short, empty[:10]))}. yt2md does not delete them: the person can", None)] if empty else []
        steps.append(("See where every file is now", "yt2md files --json") if renamed else ("Put them into SurfSense too", "yt2md surfsense organize PLAN.json"))
        self.ui.done("organized", f"\nRenamed, with {moved} files in it." if renamed else f"\n{moved} files moved into {count} folders.", moved=moved, folders=count, empty=list(map(str, empty)), next=steps)
        return 0

    # --- remembering ---

    def do_remember(self, rest: list[str]) -> int:
        if not rest:
            known = self.memory.all()
            for name, value in known.items():
                called = self._workspace_name(value) if name == memory.WORKSPACE else None
                self.ui.tell("remembered", f"{name:<12} {value}" + (f'   "{called}"' if called else ""), name=name, value=value, **({"workspace_name": called} if name == memory.WORKSPACE else {}))
            if not known:
                self.ui.say("Nothing yet. Some names have a meaning:\n" + "\n".join(f"  {n:<12} {what}" for n, what in memory.SPECIAL.items())
                            + '\nAny other name is a folder of your own:\n  yt2md remember lectures "D:\\Lectures"\n  yt2md "LINK" --out lectures')
            self.ui.done("remember", count=len(known))
            return 0
        if len(rest) != 2:
            raise Problem(2, 'Give a name and a folder: yt2md remember surfsense "C:\\Users\\YOU\\.surfsense"', "input")
        name, value = memory.name_of(rest[0]), rest[1].strip().strip("\"'")
        steps: list[tuple[str, str | None]] = []
        more: dict[str, Any] = {}
        if name == memory.WORKSPACE:
            books = surfsense.shelf(self.surfsense_place())
            chosen = self.choose_workspace(books.workspaces(), value)
            books.close()
            value, said, more["workspace_name"] = str(chosen.id), f'Remembered: workspace {chosen.id}, "{chosen.name}".', chosen.name
        elif name in (memory.LANG, memory.SPOKEN):
            value = self.language(value, f"yt2md remember {name} CODE") or ""
            if name == memory.LANG:
                said = f"Remembered: captions in {'the language that is spoken' if value == languages.ANY else languages.name_of(value)}."
            else:
                said = "Remembered: videos in any language, also when their captions are a translation." if value == languages.ANY else f"Remembered: only videos in which the speaker speaks {languages.name_of(value)}."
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
        if rest[0].strip().lower() == memory.LINE:
            count = self.store.drop_line()
            self.ui.tell("forgotten", f"Forgotten: what was still in line, {count} {'command' if count == 1 else 'commands'}. What is saved stays.", name=memory.LINE, count=count)
            return 0
        if not self.memory.forget(rest[0]):
            raise Problem(2, f'"{rest[0]}" was not remembered. See the names with: yt2md remember', "not_found")
        self.ui.tell("forgotten", f"Forgotten: {rest[0].lower()}. The folder itself is as it was.", name=rest[0].lower())
        return 0

    def do_guide(self) -> int:
        text = resources.files("yt2md").joinpath("guide.md").read_text(encoding="utf-8")
        if self.args.json:
            self.ui.emit("guide", text=text)
        else:
            self.ui.say(text)
        return 0


def _link_line(v: dict) -> str:
    if v["state"] == check.WORKS:
        by = f" by {v['channel']}" if v["channel"] else ""
        return f"works     {v['what']}: {v['title']}{by}\n          {v['url']}"
    return f"{'BROKEN' if v['state'] == check.BROKEN else 'not sure':<9} {v['text'][:100]}\n          {v['message']}"
