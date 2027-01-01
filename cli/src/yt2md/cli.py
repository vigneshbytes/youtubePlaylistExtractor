"""The command line: what the user asked for, the questions, and the exit code."""

import argparse
import contextlib
import functools
import json
import logging
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
import traceback
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn, TextIO

from yt2md import __version__, check, engine, languages, links, memory, paths, saved, store, system, text, ui
from yt2md.commands import Commands
from yt2md.problems import Problem
from yt2md.sources import folder_there
from yt2md.youtube import Blocked, NetworkProblem, NoPlaylist, YouTube

COMMANDS = ("check", "resume", "status", "files", "move", "rename", "organize", "remember", "forget", "surfsense", "guide", "rebuild", "doctor", "update", "uninstall")
# Options that belong to some commands only, so a mistake is said and not silently ignored. "" is saving.
ONLY = {"file": ("", "check", "organize", "surfsense"), "folder": ("", "surfsense"), "to": ("move", "surfsense"), "surfsense": ("",), "workspace": ("", "surfsense"),
        "wait": ("", "surfsense"), "offline": ("check",), "again": ("", "surfsense"), "phrase": ("surfsense",), "out": ("", "move", "organize"), "lang": ("", "resume"), "spoken": ("", "resume"),
        "limit": ("", "resume", "surfsense", "status"),
        "write": ("check", "status", "files", "surfsense", "remember", "guide", "doctor")}
MANY = 200
LOGS = 30  # saving runs whose logs are kept
log = logging.getLogger("yt2md")

HELP = """\
Saves YouTube playlists and videos as clean Markdown files, files them in folders, and puts them into SurfSense.

  yt2md                              asks for a link and a folder
  yt2md "LINK" [options]             saves a playlist or a video; any text with links in it will do
  yt2md check "TEXT"                 finds the links in a text and says which ones work
  yt2md status [RUN]                 what is running now, and how far each playlist got
  yt2md resume [RUN]                 continues an unfinished run
  yt2md files [ITEM ...]             lists the saved files
  yt2md move ITEM ... --to "A/B"     files saved files in a folder, made when needed
  yt2md rename FOLDER "NAME"         gives a folder another name
  yt2md organize PLAN.json           does many moves at once
  yt2md remember [NAME "FOLDER"]     gives a folder a name; surfsense, workspace and out are special
  yt2md forget NAME                  forgets it
  yt2md surfsense                    what SurfSense holds, and whether it is open
    find, tree, search "WORDS", read NUMBER            look
    workspace "NAME"                                   makes a workspace
    mkdir "A/B" ..., rename "A/B" "NAME"               makes and renames folders
    add ITEM ..., move NUMBER-OR-FOLDER ... --to "A/B" adds files, moves sources and whole folders
    organize PLAN.json                                 all of that at once
  yt2md guide                        the instructions for an AI assistant
  yt2md rebuild FOLDER, doctor, update, uninstall

An ITEM is a file, a folder, a run such as r3, a video's code or link, or a title.
Every command takes --json, and then answers with one JSON object per line.
"""


WORST = [0, 3, 6, 2, 5, 1, 4, 130]  # exit codes, from the least to the most important
ENOUGH = (1, 4, 5, 130)  # after these, the next link would fare no better
PATIENCE = 3  # seconds, until it is clear what another yt2md is doing
TRIES = 3  # for links in line that end with a problem of this computer
PASSED_ON = ("out", "folder", "surfsense", "workspace", "wait", "again", "lang", "spoken", "limit", "all", "video", "playlist", "retry_skipped", "dry_run")  # with links that join


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise Problem(2, f"{message[:1].upper()}{message[1:]}.", "input", [("See every option", "yt2md --help"), ("The instructions for an AI assistant", "yt2md guide")])


def parser() -> argparse.ArgumentParser:
    p = Parser(prog="yt2md", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter, usage="yt2md [LINK or command] [options]",
                                epilog=f"Exit codes: 0 all saved, 1 unexpected, 2 link or option, 3 some missing, 4 YouTube refuses, 5 this computer, 6 SurfSense is not open, 130 stopped.\nGuide: {ui.ISSUES.removesuffix('/issues')}",
                                allow_abbrev=False)
    p.add_argument("what", nargs="*", help=argparse.SUPPRESS)
    p.add_argument("--out", metavar="FOLDER", help="where to save: a folder, or a remembered name (default: the one remembered as out, or Downloads)")
    p.add_argument("--folder", metavar='"A/B"', help="save into folders of this name in --out, instead of one named after the playlist; for surfsense tree and search: only in there")
    p.add_argument("--surfsense", metavar='"A/B"', help="afterwards put the files into this folder in SurfSense")
    p.add_argument("--workspace", metavar="NUMBER", help="the workspace in SurfSense (default: the remembered or only one)")
    p.add_argument("--to", metavar='"A/B"', help="for move and add: the folder, made when needed")
    p.add_argument("--wait", action="store_true", help="for adding to SurfSense: until it has read the files")
    p.add_argument("--again", action="store_true", help="for adding to SurfSense: also files it already holds in another folder")
    p.add_argument("--phrase", action="store_true", help="for surfsense search: the words exactly in this order")
    p.add_argument("--file", metavar="FILE", help="read the text, or the plan, from this file")
    p.add_argument("--offline", action="store_true", help="for check: only looks at the form of the links")
    p.add_argument("--lang", metavar="CODE", help="the language of the captions, such as hi. Without it: English. any: whatever is spoken")
    p.add_argument("--spoken", metavar="CODE", help="only videos in which this language is spoken. Without it: English, when the captions are to be in English. any: also translations")
    p.add_argument("--limit", metavar="N", type=int, help="only the first N videos not saved yet, of each playlist; for surfsense search: at most N results; for status: the newest N playlists")
    p.add_argument("--all", action="store_true", help=f"confirms a run of more than {MANY} videos")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--video", action="store_true", help="when a link names both: only the video")
    which.add_argument("--playlist", action="store_true", help="when a link names both: the whole playlist")
    p.add_argument("--retry-skipped", action="store_true", help="also tries private, deleted and other skipped videos again")
    p.add_argument("--dry-run", action="store_true", help="shows what would be fetched, saves nothing")
    p.add_argument("--yes", action="store_true", help="asks nothing and takes the safe answer")
    p.add_argument("--json", action="store_true", help="one JSON object per line on standard output")
    p.add_argument("--write", metavar="FILE", help="writes the answer into this new file instead of showing it. In Windows PowerShell, > breaks Hindi and other letters, this does not")
    p.add_argument("--plain", action="store_true", help="no colours, symbols or moving bar")
    p.add_argument("--verbose", action="store_true", help="adds technical detail")
    p.add_argument("--version", action="version", version=f"yt2md {__version__}")
    p.add_argument("--setup", action="store_true", help=argparse.SUPPRESS)  # used by the installers
    return p


class App(Commands):
    def __init__(self, args: argparse.Namespace, make_youtube=YouTube) -> None:
        self.args = args
        self.home = paths.tool_home()
        self.ui = ui.choose(as_json=args.json, plain=args.plain or bool(args.write), yes=args.yes)
        self.store = store.Store(self.home)
        self.memory = memory.Memory(self.home)
        self.stop = engine.Stop()
        self.make_youtube = make_youtube
        self.youtube: YouTube | None = None
        self.failures: deque[str | None] = deque(maxlen=engine.SAME_FAILURES)
        self.log_file: Path | None = None
        self.guided = False
        self.saving = False
        self.done: set[Path] = set()  # those links in line that were done here

    # --- start ---

    def main(self) -> int:
        a = self.args
        name, rest = (a.what[0], a.what[1:]) if a.what and a.what[0] in COMMANDS else ("", a.what)
        if a.limit is not None and a.limit < 1:
            raise Problem(2, "--limit takes a number from 1.")
        a.lang, a.spoken = self.language(a.lang, "--lang CODE"), self.language(a.spoken, "--spoken CODE")
        for option, commands in ONLY.items():
            if getattr(a, option) not in (None, False) and name not in commands:
                raise Problem(2, f"--{option} does nothing with {'yt2md ' + name if name else 'saving'}. See: yt2md --help")
        if name in ("doctor", "update", "uninstall", "guide") and rest:
            raise Problem(2, f'"yt2md {name}" takes nothing after it.')
        if a.write:
            sys.stdout = self.new_file(a.write)
        if name in ("status", "guide"):  # these never wait for anything, not even for the log
            return self.status(rest) if name == "status" else self.do_guide()
        self.start_log(name)
        if name in ("check", "files", "remember", "forget", "surfsense"):  # these work while something is being saved
            return getattr(self, f"do_{name}")(rest)
        if name in ("move", "rename", "organize"):
            with self.alone():
                return getattr(self, f"do_{name}")(rest)
        if name == "doctor":
            with self.stop.careful():  # it may be repairing
                return system.doctor(self.ui, self.home, setup=a.setup, as_json=a.json)
        if name == "update":
            with self.alone():
                return self.update()
        if name == "uninstall":
            with self.alone():
                pass  # Windows would leave half of an open yt2md behind
            return self.uninstall()
        if name == "rebuild":
            with self.alone():
                return self.rebuild(rest)
        self.saving = True
        if name == "resume":
            return self.in_turn(lambda: self.resume(rest))
        if rest or a.file:
            wanted, flagged = self.usable(self.given(rest))
            if a.surfsense is not None:
                a.surfsense = folder_there(a.surfsense)
                self.surfsense_ready()
            try:
                code = self.in_turn(lambda: self.do_links(wanted))
            except Problem as problem:
                if problem.kind != "busy" or a.dry_run or not self.can_join():
                    raise
                code = self.join(wanted)
            return max(code, 3 if flagged else 0, key=WORST.index)
        if not self.ui.interactive:
            raise Problem(2, f'Give a link: yt2md "{links.EXAMPLE}"')
        self.guided = True
        with self.alone():
            return self.guide()

    # --- one visit to YouTube, however many commands ---

    def in_turn(self, first: Callable[[], int]) -> int:
        """`first`, and then the links that were given to other yt2mds meanwhile. YouTube sees one visitor who takes
        one video after another, and not several who come and go."""
        if self.args.dry_run:  # it saves nothing, so nothing of what is in line either
            with self.alone():
                return first()
        code, begun, failed = 0, False, None
        left: list[Path] = []
        while True:
            try:
                with self.alone():
                    self.store.into_line()
                    self.store.joins = True
                    self.store.live(None)
                    try:
                        if not begun:
                            begun = True
                            try:
                                code = first()
                            except Problem as problem:
                                code, failed = problem.code, problem
                        while code not in ENOUGH and (job := self.store.first_in_line()):
                            if failed:
                                self.ui.problem(failed)
                                failed = None
                            code = max(code, self.do_job(*job), key=WORST.index)
                    finally:
                        self.store.joins = False
                        self.store.live(None)
            except Problem as problem:
                if not begun or problem.kind != "busy":
                    raise
                break  # another one has taken over, and with it whatever is in the line
            before, left = left, self.store.line()  # something may have been given at the very last moment
            if code in ENOUGH or not left or left == before:
                break
        if failed:
            raise failed
        return code

    def can_join(self) -> bool:
        """Whether whoever is working takes more links. That is written down a moment after it has begun, and Windows may
        not let it be read at once, so it is looked at a little longer."""
        end = time.monotonic() + PATIENCE
        while (now := self.store.now()) and now.get("doing") == store.STARTING and time.monotonic() < end:
            time.sleep(0.05)
        return not now or bool(now.get("joins"))  # nobody: it has ended meanwhile, and `join` does it itself

    def join(self, wanted: list[links.Link]) -> int:
        """For the yt2md that is saving right now. Mistakes are said here, where somebody reads them."""
        wanted = [self.one_of_both(link) for link in wanted]
        a = self.args
        if a.folder:
            self.named()
        if a.out:
            folder = self.memory.folder(a.out)
            if problem := folder_problem(folder, create=True):
                raise Problem(5, problem)
            a.out = str(folder)
        mine = self.store.join(self.job(wanted))
        place = len(self.store.line())
        try:
            code = self.in_turn(lambda: 0)  # it may have ended in this very moment
            if mine in self.done:
                return code
        except Problem as problem:
            if problem.kind != "busy":
                raise
        self.ui.done("joined", f"Another yt2md is saving right now, and does {'this' if len(wanted) == 1 else 'these'} next, in the same visit to YouTube. Nothing more to do here.",
                     links=len(wanted), place=place, next=[("See how far it is", "yt2md status --limit 1 --json")])
        return 0

    def job(self, wanted: list[links.Link]) -> dict:
        """These links, with what was said about them, for whoever does them later and perhaps from another folder."""
        options = {name: getattr(self.args, name) for name in PASSED_ON}
        if options["out"]:
            options["out"] = str(self.memory.folder(options["out"]))
        return {"links": [[link.playlist, link.video] for link in wanted], "options": options}

    def do_job(self, file: Path, job: dict) -> int:
        """What `join` has written down. It stays in the line when it could not be done now, but not for ever: its folder
        may be on a disk that never comes back."""
        self.done.add(file)
        mine, asks = self.args, self.ui.interactive
        wanted: list[links.Link] = []
        not_done: list[tuple[links.Link, Problem]] = []
        try:
            wanted = [links.Link(*link) for link in job["links"]]
            self.args = argparse.Namespace(**{**vars(mine), **{k: v for k, v in job["options"].items() if k in PASSED_ON}})
            self.ui.interactive = False  # whoever sits here has not given these
            code = self.do_links(wanted, not_done)
        except Problem as problem:
            self.ui.problem(problem)
            code = problem.code
        except Exception as error:
            file.unlink(missing_ok=True)  # or it would end every yt2md from now on
            self.store.note_not_done([(check.address(link), "unexpected", f"Something unexpected went wrong ({type(error).__name__}).") for link in wanted])
            raise
        finally:
            self.args, self.ui.interactive = mine, asks
        if code in (4, 130):  # refused, or stopped by a person
            return code
        job["tried"] = job.get("tried", 0) + 1
        if code not in ENOUGH or job["tried"] >= TRIES:
            file.unlink(missing_ok=True)
            # Whoever gave them has gone, and does not see what is said here.
            self.store.note_not_done([(check.address(link), problem.kind, str(problem)) for link, problem in not_done])
            if code in ENOUGH:
                self.ui.warn("This was tried several times and is given up: " + " ".join(map(check.address, wanted)))
        else:
            store.write_file(file, json.dumps(job, ensure_ascii=False))
        return code

    def new_file(self, name: str) -> TextIO:
        """For --write. Never over something that is there: a slip of the hand must not cost anybody a file."""
        path = self.memory.folder(name)
        try:
            # Windows' own programs know by the mark at its beginning that a file is UTF-8. JSON is plain ASCII.
            return open(path, "x", encoding="utf-8-sig" if os.name == "nt" and not self.args.json else "utf-8")
        except FileExistsError:
            raise Problem(2, f"{paths.short(path)} is there already. Give another name, or delete it first. Nothing was written.", "name_taken") from None
        except OSError as error:
            raise Problem(5, f"{paths.short(path)} cannot be written: {error.strerror or error}.", "file") from None

    def usable(self, said: str) -> tuple[list[links.Link], int]:
        """The links to work on, and how many had to be left out: those that cannot be right, and those that a check has
        just found broken. The others are not looked up before their turn: that would be one more question for each."""
        found = links.scan(said)
        good = [f.link for f in found if f.link]
        if not good:
            try:
                links.parse_links(said)
            except links.BadLink as error:
                raise Problem(2, str(error), error.kind) from None
        if len(found) == 1:
            return good, 0
        verdicts = []
        for v, f in zip(check.check(found, check.Known(self.home), why_not="It is looked up when it is its turn."), found, strict=True):
            verdicts.append((v, f))
            if v["state"] == check.BROKEN:
                self.ui.tell("link", f"  BROKEN, left out: {v['title'] or v['text'][:90]}" + (f"  ({v['message']})" if v["message"] else ""), number=len(verdicts), **v)
        good = [f.link for v, f in verdicts if v["state"] != check.BROKEN]
        if not good:
            raise Problem(2, "None of these links works.", "no_links")
        return good, len(found) - len(good)

    def surfsense_ready(self) -> None:
        """Said before hours of work, not after."""
        try:
            self._change()
        except Problem as problem:
            self.ui.warn(f"{problem} The files are saved all the same, and can be added later.")

    def start_log(self, name: str) -> None:
        """Each saving run has a log of its own. All other commands share one: there can be hundreds of them while
        a playlist is being saved, and they must neither delete its log nor stumble over it."""
        folder = self.home / "logs"
        saving = name in ("", "resume")
        handler: logging.Handler
        for before in log.handlers:  # Windows neither renames nor deletes a file that is open
            before.close()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if saving:
                for old in sorted(folder.glob("run-*.log"))[:1 - LOGS]:
                    with contextlib.suppress(OSError):  # Windows keeps a file that is still open
                        old.unlink(missing_ok=True)
                self.log_file = folder / time.strftime(f"run-%Y%m%d-%H%M%S-{os.getpid()}.log")
            else:
                self.log_file = folder / "commands.log"
                with contextlib.suppress(OSError):
                    if self.log_file.stat().st_size > 1e6:
                        os.replace(self.log_file, folder / "commands.old.log")
            handler = logging.FileHandler(self.log_file, encoding="utf-8")
        except OSError as error:
            if saving:
                raise Problem(5, f"yt2md cannot write to its own folder, {paths.short(self.home)}: {error.strerror or error}.") from error
            self.log_file, handler = None, logging.NullHandler()
        handler.setFormatter(Private("%(asctime)s %(message)s"))
        log.handlers[:] = [handler]
        log.setLevel(logging.DEBUG)
        log.propagate = False
        if self.args.verbose:
            shown = logging.StreamHandler(sys.stderr)
            shown.setFormatter(Private("%(message)s"))
            shown.setLevel(logging.INFO)
            log.addHandler(shown)
        if saving:
            log.info("yt2md %s, %s, %s", __version__, system.versions(), {k: v for k, v in system.specs().items() if k != "yt2md"})
        else:
            log.info("yt2md %s %s", __version__, name)

    def alone(self):
        return _Alone(self.store)

    def reader(self, lang: str | None = None) -> YouTube:
        """One session for all links of a command, as yt-dlp keeps one for everything it is given."""
        self.youtube = self.youtube or self.make_youtube(self.home)
        self.youtube.lang = lang
        return self.youtube

    # --- commands ---

    def one_run(self, said: str, runs: list[dict]) -> dict:
        if found := next((r for r in runs if r["run"] == said.strip().lower()), None):
            return found
        raise Problem(2, f'There is no run "{said}". See them with: yt2md status', next=[("See every run", "yt2md status")])

    def status(self, rest: list[str]) -> int:
        runs = self.store.all()
        if rest:
            runs = [self.one_run(said, runs) for said in rest]
        shown = runs[:self.args.limit] if self.args.limit else runs
        now, wait = self.store.now(), engine.resting(self.store)
        if now:
            left = max(0, now["until"] - time.time()) if now.get("until") else None
            words = " ".join(filter(None, [f"Working now on {now['run']}:" if now.get("run") else "Working now:", f"{now['done']} of {now['to_do']} done," if "done" in now else "",
                                           now["doing"], f"{text.one_line(now.get('title'))[:60]}" if now.get("title") else "", f"({ui.about(left)} left)" if left else ""]))
            self.ui.tell("now", words, **{k: v for k, v in now.items() if k not in ("until", "since", "joins")}, **({"wait_left": round(left)} if left is not None else {}), quiet_for=round(time.time() - now.get("since", time.time())))
        elif wait or self.args.json:
            self.ui.tell("now", f"YouTube refused a short while ago. It is asked nothing for another {ui.about(wait)}.", doing=None, **({"rest_left": round(wait)} if wait else {}))
        for run in shown:
            n = store.counts(run)
            if self.args.json:
                self.ui.emit("run", run=run["run"], title=run["title"], folder=run["folder"], finished=run["finished"], **n)
            else:
                state = "finished" if run["finished"] else f"{n['left']} left"
                self.ui.say(f"{run['run']:<5}{n['saved']:>4} of {n['total']:<4} {state:<10} {text.one_line(run['title'])[:50]}   {paths.short(run['folder'])}")
                for video in ui.unsaved(run):
                    self.ui.say(f"          not saved: {ui.missing(video)}")
        for one in [] if rest else self.store.not_done():
            self.ui.tell("not_done", f"  not saved: {one['url']}\n             {one['message']}", **{k: one[k] for k in ("url", "kind", "message")})
        waiting, line = [r for r in runs if not r["finished"]], len(self.store.line()) + (0 if now else len(self.store.left_behind()))
        more = f"  and {len(runs) - len(shown)} more" if len(runs) > len(shown) else "" if runs else "No runs yet."
        more = "\n".join(filter(None, [more, f"  {line} more {'was' if line == 1 else 'were'} given meanwhile, and come next." if line else ""]))
        steps = [("Do what was given and not done yet", "yt2md resume")] if line else []
        if now:
            steps = [("Look again in some minutes. It goes on by itself", "yt2md status --limit 1")]
        elif waiting:
            steps = [("Continue", f"yt2md resume {waiting[0]['run']}")]
        self.ui.done("status", more, runs=len(runs), unfinished=len(waiting), in_line=line, next=steps)
        return 0

    def resume(self, rest: list[str]) -> int:
        runs = self.store.all()
        if rest:
            run = self.one_run(rest[0], runs)
        else:
            run = next((r for r in runs if not r["finished"]), None) or \
                next((r for r in runs if any(v["status"] == store.FAILED for v in r["videos"].values())), None)
            if not run:
                if not self.store.line():
                    self.ui.done("nothing_to_do", "Nothing to continue.")
                return 0
        return self.go(run)

    def rebuild(self, rest: list[str]) -> int:
        if len(rest) != 1:
            raise Problem(2, "Say which folder: yt2md rebuild FOLDER")
        folder = self.memory.folder(rest[0])
        runs = [r for r in self.store.all() if _same(Path(r["folder"]), folder)]
        if not runs:
            raise Problem(2, f"yt2md has no saved data for {paths.short(folder)}. See the folders it knows with: yt2md status")
        if not self.args.yes:
            if not self.ui.interactive:
                raise Problem(2, "Rebuilding changes files. Add --yes to confirm.")
            self.ui.say("This writes the files again. SurfSense would add the changed ones as second copies,")
            self.ui.say("so delete the old ones there before you upload the folder again.")
            if not self.ui.yes("Go on?", False):
                return 0
        written = kept = lost = 0
        overwrite = None
        for run in runs:
            raws = {i: self.store.load_raw(i) for i, v in run["videos"].items() if v["status"] in (store.SAVED, store.FETCHED) and v.get("file")}
            shared = text.SharedLines()
            for raw in filter(None, raws.values()):
                shared.add(engine.describe(raw))
            keys = shared.update()
            run["shared"] = shared.lines
            try:
                for video_id, raw in raws.items():
                    video = run["videos"][video_id]
                    path = folder / video["file"]
                    if not raw:
                        lost += 1
                        continue
                    if path.exists() and store.fingerprint(path.read_text(encoding="utf-8", errors="replace")) != video.get("hash"):
                        if overwrite is None:
                            overwrite = self.ui.yes("Some files were edited by you. Overwrite those too?", False)
                        if not overwrite:
                            kept += 1
                            continue
                    with self.stop.careful() as stop:
                        engine.write_video(run, video, raw, keys)
                        stop.here()
                    written += 1
            except engine.StorageProblem as error:
                raise Problem(5, str(error)) from error
            finally:  # or the files written so far would look as if somebody had edited them
                self.store.save(run)
        self.ui.done("rebuild", f"Rebuilt {written} files." + (f" Kept {kept} that you edited." if kept else "")
                     + (f" {lost} could not be rebuilt: their saved data is gone." if lost else ""), written=written, kept=kept, lost=lost, folder=str(folder))
        return 3 if lost else 0

    def uninstall(self) -> int:
        progress = False
        if not self.args.yes:
            if not self.ui.interactive:
                raise Problem(2, "Add --yes to confirm.")
            if not self.ui.yes("Remove yt2md from this computer? Your .md files stay.", False):
                return 0
            progress = self.ui.yes("Also delete saved progress and raw data?", False)
        logging.shutdown()
        log.handlers.clear()
        with self.stop.careful():
            return system.uninstall(self.ui, self.home, progress=progress)

    # --- links ---

    def do_links(self, wanted: list[links.Link], not_done: list[tuple[links.Link, Problem]] | None = None) -> int:
        """Several links one after another. The worst result is the one returned. In `not_done` come those that could
        not be saved at all, and why."""
        # A person is asked about each link, and is there when it breaks off. Others find the rest in the line.
        kept = self.store.keep(self.job(wanted)) if not_done is None and len(wanted) > 1 and not self.ui.interactive and not self.args.dry_run else None
        worst = 0
        for i, link in enumerate(wanted):
            if kept and i:
                self.store.keep(self.job(wanted[i:]), kept)
            if not self.args.dry_run:
                self.store.forget_not_done(check.address(link))  # it is tried again now
            try:
                code = self.do_link(link)
            except Problem as problem:
                if not_done is not None:
                    not_done.append((link, problem))
                if len(wanted) == 1:
                    raise
                self.ui.problem(problem)
                code = problem.code
            worst = max(worst, code, key=WORST.index)
            if code in ENOUGH:
                if kept:
                    self.store.into_line()
                break
        else:
            if kept:
                kept.unlink(missing_ok=True)
        return worst

    def one_of_both(self, link: links.Link) -> links.Link:
        if not link.both:
            return link
        if self.args.video or self.args.playlist:
            return link.only("video" if self.args.video else "playlist")
        if self.ui.interactive:
            answer = self.ui.ask("This link has a video and a playlist. 1 = just the video, 2 = the whole playlist [2]: ", "2")
            return link.only("video" if answer == "1" else "playlist")
        raise Problem(2, "This link has a video and a playlist. Add --video or --playlist.")

    def do_link(self, link: links.Link) -> int:
        link = self.one_of_both(link)
        return self.go(self.look_up_playlist(link.playlist) if link.playlist else self.single_video(link.video))

    def look_up_playlist(self, playlist_id: str) -> dict:
        self.ui.say("Looking up the playlist...")
        self.store.live({"doing": "looking up the playlist"})
        listing = self.ask_youtube(lambda yt: yt.playlist(playlist_id))
        found = listing["videos"]
        if not found:
            raise Problem(2, "This playlist is empty.")
        run = self.store.find("playlist", playlist_id)
        if self.ui.interactive:
            self.ui.say(f"  {text.one_line(listing['title'])}, {len(found)} videos")
        if (listing["claimed"] or 0) > len(found):
            self.ui.say(f"  YouTube counts {listing['claimed']}, but lists {len(found)}. The others are usually private or deleted.")
        if run:
            before = set(run["videos"])
            merge(run, listing)
            if not (self.args.out or self.args.folder) and not self.args.dry_run:
                self.returning(run, len(set(run["videos"]) - before))
        else:
            self.refuse_many(sum(not v["reason"] for v in found))  # before a folder is made
            folder = Path("") if self.args.dry_run else self.playlist_folder(listing["title"], {v["id"] for v in found})
            run = self.store.new("playlist", playlist_id, listing["title"], folder)
            merge(run, listing)
            adopt(run, self.store)
        if (self.args.out or self.args.folder) and not self.args.dry_run:
            self.relocate(run)
        return run

    def single_video(self, video_id: str) -> dict:
        run = self.store.find("video", video_id)
        if run and (self.args.out or self.args.folder) and not self.args.dry_run:
            self.relocate(run)
        if not run:
            folder = Path("") if self.args.dry_run else self.base_folder() / self.named()
            run = self.store.new("video", video_id, "One video", folder)
            run["videos"][video_id] = store.new_video(video_id, None, 1)
        self.folder_gone(run)
        return run

    def ask_youtube(self, work):
        youtube = self.reader()
        worker = engine.Engine(self.store, youtube, self.ui, self.stop)
        try:
            with system.awake():  # a refusal is waited for here, too, for up to an hour
                worker.rest()
                return worker.patiently(work, youtube)
        except Blocked:
            raise Problem(4, "YouTube is refusing requests from your connection right now. Try again in a few hours.") from None
        except NoPlaylist:
            raise Problem(2, "YouTube would not open this playlist. It may be private, deleted or mistyped.") from None
        except NetworkProblem as error:
            log.info("lookup: %s", error)
            raise Problem(5, "YouTube could not be reached. Check your internet connection, and turn off a VPN if you use one.") from None

    def returning(self, run: dict, new: int) -> None:
        failed = sum(v["status"] == store.FAILED for v in run["videos"].values())
        parts = [f"{new} new"] if new else []
        if failed:
            parts.append(f"{failed} that failed before")
        if parts or self.ui.interactive:
            self.ui.say("  You have saved this playlist before." + (f" There are {' and '.join(parts)}." if parts else ""))
        self.folder_gone(run)

    def folder_gone(self, run: dict) -> None:
        """Files are written again from saved data, or found where they were moved to."""
        if Path(run["folder"]).is_dir() or not any(v["status"] == store.SAVED for v in run["videos"].values()):
            return
        if self.ui.interactive:
            self.ui.say(f"  Its folder is gone: {paths.short(run['folder'])}")
            moved = self.ui.ask("  Press Enter to write the files again, or type where it is now: ").strip("\"'")
            if moved and Path(moved).expanduser().is_dir():
                run["folder"] = str(Path(moved).expanduser().absolute())
                return
        engine.move(run, Path(run["folder"]))

    # --- folders ---

    def base_folder(self) -> Path:
        """Where to save. Asks only a person, and only once per link."""
        if self.args.out:
            folder = self.memory.folder(self.args.out)
            if problem := folder_problem(folder, create=True):
                raise Problem(5, problem)
            return folder
        remembered = self.memory.get(memory.OUT)
        default = Path(remembered) if remembered else paths.downloads()
        while self.ui.interactive:
            answer = self.ui.ask(f"Save to {paths.short(default)}? Press Enter, or type another folder: ").strip("\"'")
            folder = self.memory.folder(answer) if answer else default
            if not folder.exists() and not self.ui.yes(f"  {paths.short(folder)} does not exist. Create it?"):
                continue
            if not (problem := folder_problem(folder, create=True)):
                return folder
            self.ui.warn(problem)
        if problem := folder_problem(default, create=True):
            raise Problem(5, f"{problem} Choose another with --out.")
        return default

    def playlist_folder(self, title: str, videos: set[str]) -> Path:
        base = self.base_folder()
        if self.args.folder:
            return base / self.named()
        name, extra = paths.folder_name(title), 1
        while True:
            folder = base / (name if extra == 1 else f"{name} ({extra})")
            if not folder.exists() or (folder.is_dir() and (not any(folder.iterdir()) or belongs(folder, videos))):
                break
            extra += 1
        try:
            paths.video_name("x" * 40, folder)
        except ValueError as error:
            raise Problem(5, str(error)) from None
        return folder

    def named(self) -> Path:
        """The folders of --folder, below where things are saved."""
        return saved.subfolder(self.args.folder) if self.args.folder else Path()

    def relocate(self, run: dict) -> None:
        base = self.base_folder()
        target = base / self.named() if self.args.folder or run["kind"] == "video" else base / Path(run["folder"]).name
        if not _same(target, Path(run["folder"])):
            engine.move(run, target)

    # --- working ---

    def go(self, run: dict, *, again: int = 0) -> int:
        a = self.args
        run["lang"], run["spoken"] = a.lang or run.get("lang"), a.spoken or run.get("spoken")  # what was said for this playlist
        lang = run["lang"] or languages.code_of(self.memory.get(memory.LANG)) or languages.DEFAULT
        # English captions of somebody who speaks another language are a translation, by a person or of a dubbed voice. Nobody gets that without being
        # asked. Whoever names another language wants the captions in it, whoever speaks.
        spoken = run["spoken"] or languages.code_of(self.memory.get(memory.SPOKEN)) or (languages.DEFAULT if lang == languages.DEFAULT else languages.ANY)
        for video in run["videos"].values():
            if a.lang not in (None, languages.ANY) and video["status"] in (store.SAVED, store.FETCHED) and languages.code_of(video.get("language")) != a.lang:
                # In another language than before: a new file for each, and the old ones stay.
                engine.set_aside(run, video)
                video["status"] = store.WAITING
                video.pop("file", None)
            elif video.get("wish") and video["wish"] != {"other_language": lang, "other_speaker": spoken}.get(video.get("reason")):
                video.update(status=store.WAITING, reason=None, instead=None, wish=None)  # something else is wanted now
        queue = store.to_do(run, skipped=a.retry_skipped)
        if len(queue) > MANY and not a.limit and not a.all and not a.dry_run and run.get("confirmed") != "all":
            self.refuse_many(len(queue))
            time_needed = ui.about(len(queue) * engine.SECONDS_PER_VIDEO)
            answer = self.ui.ask(f"{len(queue)} videos, about {time_needed}. 1 = all now, 2 = {MANY} now and the rest later, 3 = cancel [2]: ", "2")
            if answer == "3":
                return 0
            if answer == "1":
                run["confirmed"] = "all"
            else:
                queue = queue[:MANY]
        elif a.all:
            run["confirmed"] = "all"
        if a.limit:
            queue = queue[:a.limit]
        if a.dry_run:
            return self.dry_run(run, queue)

        worker = engine.Engine(self.store, self.reader(lang), self.ui, self.stop, lang=lang, spoken=spoken, failures=self.failures)
        with system.awake():
            code = worker.work(run, queue)
        if run["kind"] == "video" and (title := next(iter(run["videos"].values())).get("title")):
            run["title"] = title
            self.store.save(run)
        log.info("ended with %s: %s", code, worker.last_problem)
        self.ui.end(run, code, queue, worker.last_problem, self.log_file)
        if a.surfsense is not None:
            code = max(code, self.also_into_surfsense(run), key=WORST.index)
        if code == 1 and self.ui.interactive and not os.environ.get("YT2MD_UPDATED") and system.managed(self.home) \
                and self.ui.yes("Update now and continue?"):
            return self.update_and_continue(run)
        if self.guided and code in (0, 3):
            return self.after(run, code, queue, again)
        return code

    def also_into_surfsense(self, run: dict) -> int:
        files = [f for f in saved.everything(self.store) if f.run["run"] == run["run"] and not f.earlier]
        if not files:
            return 0
        try:
            return self.into_surfsense([(f, self.args.surfsense) for f in files])
        except Problem as problem:
            problem.next = [("The files are saved. Add them later", f'yt2md surfsense add {run["run"]} --to "{self.args.surfsense}"')]
            self.ui.problem(problem)
            return problem.code

    def refuse_many(self, amount: int) -> None:
        """Hours of work never start on a guess. A person is asked instead."""
        a = self.args
        if amount > MANY and not (self.ui.interactive or a.limit or a.all or a.dry_run):
            time_needed = ui.about(amount * engine.SECONDS_PER_VIDEO)
            raise Problem(2, f"{amount} videos take about {time_needed}. Add --all, or --limit {MANY} to do a part.")

    def dry_run(self, run: dict, queue: list[dict]) -> int:
        if self.args.json:
            self.ui.begin(run, len(queue), engine.Pace(len(queue)))
            for v in queue:
                self.ui.emit("video", number=v["position"], id=v["id"], title=v.get("title"), result="to_do")
        else:
            for v in queue:
                self.ui.say(f"  {v['position']:03}  {text.one_line(v.get('title')) or v['id']}")
            self.ui.say(f"{len(queue)} to get, about {ui.about(len(queue) * engine.SECONDS_PER_VIDEO)}. Nothing was saved.")
        return 0

    def update(self) -> int:
        with self.stop.careful():  # half an update is a broken yt2md
            return system.update(self.ui, self.home)

    def update_and_continue(self, run: dict) -> int:
        self.update()
        self.store.unlock()
        with self.stop.careful():  # Ctrl+C reaches the new one, too, which knows where it can stop
            return subprocess.run([sys.executable, "-m", "yt2md", "resume", run["run"]], env={**os.environ, "YT2MD_UPDATED": "1"}).returncode

    # --- the guided start ---

    def guide(self) -> int:
        self.ui.say("yt2md saves YouTube playlists as clean text files for SurfSense and other AI apps.")
        self.ui.say("Type Q at any question to leave.")
        self.ui.say()
        self.offer_update()
        code = self.offer_unfinished()
        misses = 0
        while code is None:
            pasted = self.ui.ask("Paste a YouTube playlist or video link:\n> ", more=True)
            try:
                wanted, _ = self.usable(pasted)
                if len(wanted) > 1 and not self.ui.yes(f"{len(wanted)} links found. Do them one after another?"):
                    continue
                code = self.do_links(wanted)
            except Problem as error:
                misses += 1
                self.ui.warn(str(error))
                if misses == 3:
                    self.ui.say("To find a link: open the playlist on YouTube, press Share, then Copy.")
                if error.code != 2:
                    return error.code
                self.ui.say()
        return code

    def offer_update(self) -> None:
        age = system.ytdlp_age()
        asked = self.home / "settings.json"
        recently = asked.exists() and time.time() - asked.stat().st_mtime < 7 * 86400
        if age and age > 30 and not recently and system.managed(self.home):
            if self.ui.yes(f"yt-dlp is {age} days old, and old versions stop working. Update now?"):
                try:
                    self.update()
                except system.Trouble as error:
                    self.ui.warn(f"{error} Going on with the old version.")
            else:
                asked.write_text("{}\n")

    def offer_unfinished(self) -> int | None:
        open_runs = [r for r in self.store.all() if not r["finished"]]
        if not open_runs:
            return None
        if len(open_runs) == 1:
            run, n = open_runs[0], store.counts(open_runs[0])
            if self.ui.yes(f'"{text.one_line(run["title"])}" is unfinished: {n["saved"]} of {n["total"]} saved. Continue?'):
                return self.go(run)
            return None
        self.ui.say("Unfinished:")
        for i, run in enumerate(open_runs[:9], 1):
            n = store.counts(run)
            self.ui.say(f"  {i}  {text.one_line(run['title'])[:50]}, {n['saved']} of {n['total']} saved")
        answer = self.ui.ask("Type a number to continue one, or press Enter for a new link: ")
        if answer.isdigit() and 1 <= int(answer) <= len(open_runs[:9]):
            return self.go(open_runs[int(answer) - 1])
        return None

    def after(self, run: dict, code: int, queue: list[dict], again: int) -> int:
        failed = any(v["status"] == store.FAILED for v in queue) and again < 2
        while True:
            answer = self.ui.ask(f"Enter = open the folder, {'R = try the failed ones again, ' if failed else ''}N = another link, Q = leave: ", "open", quits=False).lower()
            if answer == "open":
                system.open_folder(Path(run["folder"]))
            elif answer == "r" and failed:
                return self.go(run, again=again + 1)
            elif answer == "n":
                return self.guide_again()
            elif answer in ("q", "quit", "exit"):
                return code

    def guide_again(self) -> int:
        self.ui.say()
        self.offer_unfinished = lambda: None
        self.offer_update = lambda: None
        return self.guide()


class _Alone:
    def __init__(self, files: store.Store) -> None:
        self.files = files

    def __enter__(self):
        try:
            self.files.lock(patience=1)
        except store.Busy:
            raise Problem(5, "yt2md is already working in another window. One at a time keeps YouTube friendly. Looking, checking links and everything "
                             "with SurfSense works meanwhile.", "busy", [("See what it is doing", "yt2md status --json")]) from None
        except OSError as error:
            raise Problem(5, f"yt2md cannot write to its own folder: {error.strerror or error}.") from None
        self.files.live(None)  # what a crash has left behind would be taken for what is done now

    def __exit__(self, *_):
        self.files.unlock()


class Private(logging.Formatter):
    """Keeps the user's folder name and internet address out of the log."""

    def format(self, record: logging.LogRecord) -> str:
        line = _home_in(str(Path.home())).sub("~", super().format(record))
        return re.sub(r"\b(ip(?:bits)?=)[^&\s]+", r"\1...", line)


@functools.cache
def _home_in(home: str) -> re.Pattern:
    """Python doubles each \\ of a Windows path in an error message, others write /, and capitals make no difference."""
    if not re.match(r"[A-Za-z]:", home):
        return re.compile(re.escape(home))
    return re.compile(r"[\\/]+".join(re.escape(part) for part in re.split(r"[\\/]+", home) if part), re.I)


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def folder_problem(folder: Path, *, create: bool) -> str | None:
    """None when files can be saved there."""
    shown = paths.short(folder)
    if folder.exists() and not folder.is_dir():
        return f"{shown} is a file, not a folder."
    try:
        if create:
            folder.mkdir(parents=True, exist_ok=True)
        probe = folder / f".yt2md-{os.getpid()}.tmp"
        probe.write_text("")
        probe.unlink()
    except OSError as error:
        return f"Cannot save to {shown}: {error.strerror or error}."
    if system.free_space(folder) < 50e6:
        return f"The disk of {shown} is almost full. At least 50 MB must be free."
    return None


def source_of(file: Path) -> str | None:
    """The video a file was made from, when yt2md made it."""
    try:
        found = re.search(r"^Source: \S+[?&]v=([\w-]{11})$", file.read_text(encoding="utf-8"), re.M)
    except (OSError, UnicodeDecodeError):
        return None
    return found[1] if found else None


def belongs(folder: Path, videos: set[str]) -> bool:
    return any(source_of(file) in videos for file in folder.rglob("*.md"))


def merge(run: dict, listing: dict) -> None:
    """Today's playlist into what is known. Saved files keep their names."""
    run["title"] = listing["title"]
    known, seen = run["videos"], set()
    for position, found in enumerate(listing["videos"], 1):
        if found["id"] in seen:
            continue
        seen.add(found["id"])
        video = known.setdefault(found["id"], store.new_video(found["id"], found["title"], position))
        video["position"] = position
        video.pop("removed", None)
        if video["status"] in (store.SAVED, store.FETCHED):
            continue
        video["title"] = found["title"] or video.get("title")
        if found["reason"]:
            video.update(status=store.SKIPPED, reason=found["reason"])
        elif video["status"] == store.SKIPPED and video.get("reason") in ("private", "deleted"):
            video.update(status=store.WAITING, reason=None)  # it is back
    for video_id in list(known):
        if video_id not in seen:
            if known[video_id]["status"] in (store.SAVED, store.FETCHED):
                known[video_id]["removed"] = True
            else:
                del known[video_id]


def adopt(run: dict, files: store.Store) -> None:
    """A folder yt2md made earlier, after its progress was lost: keeps the files there."""
    folder = Path(run["folder"])
    if run["folder"] == "." or not folder.is_dir():
        return
    for path in sorted(folder.rglob("*.md")):
        if video := run["videos"].get(source_of(path)):
            content = path.read_text(encoding="utf-8")
            video.update(status=store.SAVED, reason=None, file=path.relative_to(folder).as_posix(), hash=store.fingerprint(content))
            if heading := re.match(r"# (.+)", content):
                video["title"] = heading[1]


def run(argv: list[str] | None = None, make_youtube=YouTube) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding=None if stream.isatty() else "utf-8", errors="replace")
    said = sys.argv[1:] if argv is None else argv
    try:
        args = parser().parse_args(said)
    except Problem as error:
        ui.choose(as_json="--json" in said, plain=True, yes=True).problem(error)
        return error.code
    app = App(args, make_youtube)
    screen = sys.stdout
    old = signal.signal(signal.SIGINT, app.stop)
    for name in ("SIGTERM", "SIGBREAK"):  # the second is Windows': Ctrl+Break, or a program that ends those it started
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), app.stop.now)
    # At a question, Ctrl+C simply leaves.
    ask = app.ui.ask

    def question(*a, **k):
        signal.signal(signal.SIGINT, signal.default_int_handler)
        try:
            answer = ask(*a, **k)
        finally:
            signal.signal(signal.SIGINT, app.stop)
        return answer
    app.ui.ask = question

    code, problem = 0, None
    try:
        code = app.main()
    except Problem as error:
        problem = error
    except system.Trouble as trouble:
        problem = Problem(5, str(trouble))
    except ui.Quit:
        pass
    except (KeyboardInterrupt, EOFError, engine.Interrupted):
        app.ui.close()
        app.ui.say()
        problem = Problem(130, "Stopped." + (" Finished videos are saved." if app.saving else ""))
    except BrokenPipeError:  # whatever read the output has gone; progress is saved
        code = 130
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    except sqlite3.Error as error:
        log.error("%s", traceback.format_exc())
        problem = Problem(5, f"SurfSense's database cannot be read: {error}. Try it again. If it stays like that, SurfSense may have changed: update yt2md.", "surfsense_unreadable",
                          [("Get the newest yt2md", "yt2md update")])
    except OSError as error:  # YouTube's connection problems never come this far: this is a folder or a disk
        log.error("%s", traceback.format_exc())
        what = paths.short(error.filename) if isinstance(error.filename, (str, Path)) else "A folder or file"
        problem = Problem(5, f"{what} cannot be used: {error.strerror or error}. Check that its disk is connected, then run yt2md again.", "file")
    except Exception as error:
        log.error("%s", traceback.format_exc())
        where = f" Details are in {paths.short(app.log_file)}." if app.log_file else ""
        problem = Problem(1, f"Something unexpected went wrong ({type(error).__name__}). Your progress is safe.{where}",
                          next=[("Get the newest version, then do it again", "yt2md update"), (f"If it stays like that, report it at {ui.ISSUES}", None)])
        if args.verbose:
            traceback.print_exc()
    finally:
        app.ui.close()
        signal.signal(signal.SIGINT, old)
        if app.youtube and code != 130 and not problem:
            app.youtube.close()
        if args.write and sys.stdout is not screen:
            file, sys.stdout = sys.stdout, screen
            with contextlib.suppress(OSError):
                file.close()
            made = Path(file.name)
            if problem and made.is_file() and made.stat().st_size <= 3:  # nothing in it but the mark at its beginning
                made.unlink()
            else:
                print(f"Written to {paths.short(made)}", file=sys.stderr)
    if app.ui.foreign and not args.write and not args.json and system.breaks_letters():
        print('Note: when PowerShell catches or redirects this, Hindi and other letters break. For a file, use --write "FILE.txt" instead of >. For a program, use --json.', file=sys.stderr)
    if problem:
        code = problem.code
        app.ui.problem(problem)
    if app.guided and code not in (0, 3, 130):
        hold()
    return code


def hold() -> None:
    """A window opened by a double click must not vanish with the message in it."""
    with contextlib.suppress(EOFError, KeyboardInterrupt):
        input("Press Enter to close. ")


def entry() -> None:
    sys.exit(run())
