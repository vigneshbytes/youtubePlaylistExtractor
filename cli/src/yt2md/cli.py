"""The command line: what the user asked for, the questions, and the exit code."""

import argparse
import logging
import os
import re
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path

from yt2md import __version__, engine, links, paths, render, store, system, text, ui
from yt2md.youtube import Blocked, NetworkProblem, NoPlaylist, YouTube

COMMANDS = ("resume", "status", "rebuild", "doctor", "update", "uninstall")
MANY = 200
log = logging.getLogger("yt2md")

HELP = """\
Save a YouTube playlist as clean Markdown files, one per video.

  yt2md                       asks for a link and a folder
  yt2md "LINK" [options]      saves a playlist or a video; always quote the link
  yt2md resume [RUN]          continues an unfinished run
  yt2md status                lists runs and how far they got
  yt2md rebuild FOLDER        writes the files again from saved data
  yt2md doctor                checks and repairs the installation
  yt2md update                updates yt2md and yt-dlp
  yt2md uninstall             removes yt2md, never your .md files
"""


class Problem(Exception):
    """Ends the command with this code and message."""

    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="yt2md", description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter, usage="yt2md [LINK or command] [options]",
                                epilog=f"Exit codes: 0 all saved, 1 unexpected, 2 link or option, 3 some missing, 4 YouTube refuses, 5 this computer, 130 stopped.\nGuide: {ui.ISSUES.removesuffix('/issues')}",
                                allow_abbrev=False)
    p.add_argument("what", nargs="*", help=argparse.SUPPRESS)
    p.add_argument("--out", metavar="FOLDER", help="where the playlist's folder is created (default: Downloads)")
    p.add_argument("--comments", metavar="N", type=int, help=f"top comments per video with their replies, 0 to 100 (default: {render.COMMENTS})")
    p.add_argument("--lang", metavar="CODE", help="another caption language, such as hi, if the video has it")
    p.add_argument("--limit", metavar="N", type=int, help="only the first N videos not saved yet")
    p.add_argument("--all", action="store_true", help=f"confirms a run of more than {MANY} videos")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--video", action="store_true", help="when a link names both: only the video")
    which.add_argument("--playlist", action="store_true", help="when a link names both: the whole playlist")
    p.add_argument("--retry-skipped", action="store_true", help="also tries private, deleted and other skipped videos again")
    p.add_argument("--dry-run", action="store_true", help="shows what would be fetched, saves nothing")
    p.add_argument("--yes", action="store_true", help="asks nothing and takes the safe answer")
    p.add_argument("--json", action="store_true", help="one JSON object per line on standard output")
    p.add_argument("--plain", action="store_true", help="no colours, symbols or moving bar")
    p.add_argument("--verbose", action="store_true", help="adds technical detail")
    p.add_argument("--version", action="version", version=f"yt2md {__version__}")
    p.add_argument("--setup", action="store_true", help=argparse.SUPPRESS)  # used by the installers
    return p


class App:
    def __init__(self, args: argparse.Namespace, make_youtube=YouTube) -> None:
        self.args = args
        self.home = paths.tool_home()
        self.ui = ui.choose(as_json=args.json, plain=args.plain, yes=args.yes)
        self.store = store.Store(self.home)
        self.stop = engine.Stop()
        self.make_youtube = make_youtube
        self.log_file: Path | None = None
        self.guided = False
        self.base: Path | None = None

    # --- start ---

    def main(self) -> int:
        a = self.args
        name, rest = (a.what[0], a.what[1:]) if a.what and a.what[0] in COMMANDS else ("", a.what)
        if a.comments is not None and not 0 <= a.comments <= 100:
            raise Problem(2, "--comments takes a number from 0 to 100.")
        if a.limit is not None and a.limit < 1:
            raise Problem(2, "--limit takes a number from 1.")
        if name in ("status", "doctor", "update", "uninstall") and rest:
            raise Problem(2, f'"yt2md {name}" takes nothing after it.')
        if name == "status":
            return self.status()
        self.start_log()
        if name == "doctor":
            return system.doctor(self.ui, self.home, setup=a.setup, as_json=a.json)
        if name == "update":
            with self.alone():
                return system.update(self.ui, self.home)
        if name == "uninstall":
            with self.alone():
                pass  # Windows would leave half of an open yt2md behind
            return self.uninstall()
        if name == "rebuild":
            with self.alone():
                return self.rebuild(rest)
        with self.alone():
            if name == "resume":
                return self.resume(rest)
            if rest:
                try:
                    wanted = links.parse_links(" ".join(rest))
                except links.BadLink as error:
                    raise Problem(2, str(error)) from None
                return self.do_links(wanted)
            if not self.ui.interactive:
                raise Problem(2, f'Give a link: yt2md "{links.EXAMPLE}"')
            self.guided = True
            return self.guide()

    def start_log(self) -> None:
        folder = self.home / "logs"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for old in sorted(folder.glob("run-*.log"))[:-19]:
                old.unlink(missing_ok=True)
            self.log_file = folder / time.strftime(f"run-%Y%m%d-%H%M%S-{os.getpid()}.log")
            handler = logging.FileHandler(self.log_file, encoding="utf-8")
        except OSError as error:
            raise Problem(5, f"yt2md cannot write to its own folder, {paths.short(self.home)}: {error.strerror or error}.") from error
        handler.setFormatter(Private("%(asctime)s %(message)s"))
        log.handlers[:] = [handler]
        log.setLevel(logging.DEBUG)
        log.propagate = False
        if self.args.verbose:
            shown = logging.StreamHandler(sys.stderr)
            shown.setFormatter(Private("%(message)s"))
            shown.setLevel(logging.INFO)
            log.addHandler(shown)
        log.info("yt2md %s, %s, %s", __version__, system.versions(), {k: v for k, v in system.specs().items() if k != "yt2md"})

    def alone(self):
        return _Alone(self.store)

    # --- commands ---

    def status(self) -> int:
        runs = self.store.all()
        for run in runs:
            n = store.counts(run)
            if self.args.json:
                self.ui.emit("run", run=run["run"], title=run["title"], folder=run["folder"], finished=run["finished"], **n)
            else:
                state = "finished" if run["finished"] else f"{n['left']} left"
                self.ui.say(f"{run['run']:<5}{n['saved']:>4} of {n['total']:<4} {state:<10} {text.one_line(run['title'])[:50]}   {paths.short(run['folder'])}")
        if not runs and not self.args.json:
            self.ui.say("No runs yet.")
        return 0

    def resume(self, rest: list[str]) -> int:
        runs = self.store.all()
        if rest:
            run = next((r for r in runs if r["run"] == rest[0].lower()), None)
            if not run:
                raise Problem(2, f'There is no run "{rest[0]}". See them with: yt2md status')
        else:
            run = next((r for r in runs if not r["finished"]), None) or \
                next((r for r in runs if any(v["status"] == store.FAILED for v in r["videos"].values())), None)
            if not run:
                self.ui.say("Nothing to continue.")
                return 0
        return self.go(run)

    def rebuild(self, rest: list[str]) -> int:
        if len(rest) != 1:
            raise Problem(2, "Say which folder: yt2md rebuild FOLDER")
        folder = Path(rest[0]).expanduser().absolute()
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
            if self.args.comments is not None:
                run["comments"] = self.args.comments
            raws = {i: self.store.load_raw(i) for i, v in run["videos"].items() if v["status"] in (store.SAVED, store.FETCHED) and v.get("file")}
            shared = text.SharedLines()
            for raw in filter(None, raws.values()):
                shared.add(engine.describe(raw))
            keys = shared.update()
            run["shared"] = shared.lines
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
                amount = run.get("comments", render.COMMENTS)
                try:
                    engine.write_video(run, video, raw, keys, amount)
                except engine.StorageProblem as error:
                    raise Problem(5, str(error)) from error
                written += 1
            engine.Engine(self.store, None, self.ui, self.stop).write_overview(run)
            self.store.save(run)
        self.ui.say(f"Rebuilt {written} files." + (f" Kept {kept} that you edited." if kept else "")
                    + (f" {lost} could not be rebuilt: their saved data is gone." if lost else ""))
        if self.args.json:
            self.ui.emit("rebuild", written=written, kept=kept, lost=lost, folder=str(folder))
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
        return system.uninstall(self.ui, self.home, progress=progress)

    # --- links ---

    def do_links(self, wanted: list[links.Link]) -> int:
        """Several links one after another. The worst result is the one returned."""
        order = [0, 3, 2, 5, 1, 4, 130]
        worst = 0
        for link in wanted:
            try:
                code = self.do_link(link)
            except Problem as problem:
                if len(wanted) == 1:
                    raise
                self.ui.problem(problem.code, str(problem))
                code = problem.code
            worst = max(worst, code, key=order.index)
            if code in (1, 4, 5, 130):
                break
        return worst

    def do_link(self, link: links.Link) -> int:
        if link.both:
            if self.args.video or self.args.playlist:
                link = link.only("video" if self.args.video else "playlist")
            elif self.ui.interactive:
                answer = self.ui.ask("This link has a video and a playlist. 1 = just the video, 2 = the whole playlist [2]: ", "2")
                link = link.only("video" if answer == "1" else "playlist")
            else:
                raise Problem(2, "This link has a video and a playlist. Add --video or --playlist.")
        return self.go(self.look_up_playlist(link.playlist) if link.playlist else self.single_video(link.video))

    def look_up_playlist(self, playlist_id: str) -> dict:
        self.ui.say("Looking up the playlist...")
        listing = self.ask_youtube(lambda yt: yt.playlist(playlist_id))
        found = listing["videos"]
        if not found:
            raise Problem(2, "This playlist is empty.")
        run = self.store.find("playlist", playlist_id)
        if self.ui.interactive:
            by = f" by {listing['channel']}" if listing["channel"] else ""
            self.ui.say(f"  {text.one_line(listing['title'])}{text.one_line(by) and ' ' + text.one_line(by)}, {len(found)} videos")
        if (listing["claimed"] or 0) > len(found):
            self.ui.say(f"  YouTube counts {listing['claimed']}, but lists {len(found)}. The others are usually private or deleted.")
        if run:
            run["uploaded_before"] = run["finished"]
            before = set(run["videos"])
            merge(run, listing)
            if not self.args.out and not self.args.dry_run:
                self.returning(run, len(set(run["videos"]) - before))
        else:
            self.refuse_many(sum(not v["reason"] for v in found))  # before a folder is made
            folder = Path("") if self.args.dry_run else self.playlist_folder(listing["title"], playlist_id)
            run = self.store.new("playlist", playlist_id, listing["title"], listing["channel"], folder)
            merge(run, listing)
            adopt(run, self.store)
        if self.args.out and not self.args.dry_run:
            self.relocate(run)
        return run

    def single_video(self, video_id: str) -> dict:
        run = self.store.find("video", video_id)
        if run and self.args.out and not self.args.dry_run:
            self.relocate(run)
        if not run:
            folder = Path("") if self.args.dry_run else self.base_folder()
            run = self.store.new("video", video_id, "One video", None, folder)
            run["videos"][video_id] = store.new_video(video_id, None, 1)
        self.folder_gone(run)
        return run

    def ask_youtube(self, work):
        youtube = self.make_youtube(self.home, comments=0)
        worker = engine.Engine(self.store, youtube, self.ui, self.stop)
        try:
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
            folder = Path(self.args.out).expanduser().absolute()
            if problem := folder_problem(folder, create=True):
                raise Problem(5, problem)
            return folder
        default = paths.downloads()
        while self.ui.interactive:
            answer = self.ui.ask(f"Save to {paths.short(default)}? Press Enter, or type another folder: ").strip("\"'")
            folder = Path(answer).expanduser().absolute() if answer else default
            if not folder.exists() and not self.ui.yes(f"  {paths.short(folder)} does not exist. Create it?"):
                continue
            if not (problem := folder_problem(folder, create=True)):
                return folder
            self.ui.warn(problem)
        if problem := folder_problem(default, create=True):
            raise Problem(5, f"{problem} Choose another with --out.")
        return default

    def playlist_folder(self, title: str, playlist_id: str) -> Path:
        base = self.base_folder()
        name, extra = paths.folder_name(title), 1
        while True:
            folder = base / (name if extra == 1 else f"{name} ({extra})")
            if not folder.exists() or (folder.is_dir() and (not any(folder.iterdir()) or belongs(folder, playlist_id))):
                break
            extra += 1
        try:
            paths.video_name("x" * 40, folder)
        except ValueError as error:
            raise Problem(5, str(error)) from None
        return folder

    def relocate(self, run: dict) -> None:
        base = self.base_folder()
        target = base / Path(run["folder"]).name if run["kind"] == "playlist" else base
        if not _same(target, Path(run["folder"])):
            engine.move(run, target)

    # --- working ---

    def go(self, run: dict, *, again: int = 0) -> int:
        a = self.args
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

        comments = a.comments if a.comments is not None else run.get("comments", render.COMMENTS)
        lang = a.lang or run.get("lang")
        run.update(comments=comments, lang=lang)
        youtube = self.make_youtube(self.home, comments=comments, lang=lang)
        worker = engine.Engine(self.store, youtube, self.ui, self.stop, comments=comments, lang=lang)
        with system.awake():
            code = worker.work(run, queue)
        if run["kind"] == "video" and (title := next(iter(run["videos"].values())).get("title")):
            run["title"] = title
            self.store.save(run)
        log.info("ended with %s: %s", code, worker.last_problem)
        self.ui.end(run, code, queue, worker.last_problem, self.log_file)
        if code == 1 and self.ui.interactive and not os.environ.get("YT2MD_UPDATED") and system.managed(self.home) \
                and self.ui.yes("Update now and continue?"):
            return self.update_and_continue(run)
        if self.guided and code in (0, 3):
            return self.after(run, code, queue, again)
        return code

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

    def update_and_continue(self, run: dict) -> int:
        system.update(self.ui, self.home)
        self.store.unlock()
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
                wanted = links.parse_links(pasted)
                if len(wanted) > 1 and not self.ui.yes(f"{len(wanted)} links found. Do them one after another?"):
                    continue
                code = self.do_links(wanted)
            except (links.BadLink, Problem) as error:
                misses += 1
                self.ui.warn(str(error))
                if misses == 3:
                    self.ui.say("To find a link: open the playlist on YouTube, press Share, then Copy.")
                if isinstance(error, Problem) and error.code != 2:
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
                    system.update(self.ui, self.home)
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
            self.files.lock()
        except store.Busy:
            raise Problem(5, "yt2md is already working in another window. One at a time keeps YouTube friendly.") from None
        except OSError as error:
            raise Problem(5, f"yt2md cannot write to its own folder: {error.strerror or error}.") from None

    def __exit__(self, *_):
        self.files.unlock()


class Private(logging.Formatter):
    """Keeps the user's folder name and internet address out of the log."""

    def format(self, record: logging.LogRecord) -> str:
        line = super().format(record).replace(str(Path.home()), "~")
        return re.sub(r"\b(ip(?:bits)?=)[^&\s]+", r"\1...", line)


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


def belongs(folder: Path, playlist_id: str) -> bool:
    try:
        return f"list={playlist_id}" in (folder / render.OVERVIEW).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False


def merge(run: dict, listing: dict) -> None:
    """Today's playlist into what is known. Saved files keep their names."""
    run["title"], run["channel"] = listing["title"], listing["channel"]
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
    for path in sorted(folder.glob("*.md")):
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found = re.search(r"^Source: \S+[?&]v=([\w-]{11})$", content, re.M)
        if path.name != render.OVERVIEW and found and (video := run["videos"].get(found[1])):
            video.update(status=store.SAVED, reason=None, file=path.name, hash=store.fingerprint(content))
            if heading := re.match(r"# (.+)", content):
                video["title"] = heading[1]


def run(argv: list[str] | None = None, make_youtube=YouTube) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding=None if stream.isatty() else "utf-8", errors="replace")
    args = parser().parse_args(argv)
    app = App(args, make_youtube)
    old = signal.signal(signal.SIGINT, app.stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: setattr(app.stop, "pressed", 2))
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

    code, message = 0, None
    try:
        code = app.main()
    except Problem as problem:
        code, message = problem.code, str(problem)
    except system.Trouble as trouble:
        code, message = 5, str(trouble)
    except ui.Quit:
        pass
    except (KeyboardInterrupt, EOFError, engine.Interrupted):
        code = 130
        app.ui.close()
        app.ui.say("\nStopped. Finished videos are saved.")
    except BrokenPipeError:  # whatever read the output has gone; progress is saved
        code = 130
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    except OSError as error:  # YouTube's connection problems never come this far: this is a folder or a disk
        log.error("%s", traceback.format_exc())
        what = paths.short(error.filename) if isinstance(error.filename, (str, Path)) else "A folder or file"
        code, message = 5, f"{what} cannot be used: {error.strerror or error}. Check that its disk is connected, then run yt2md again."
    except Exception as error:
        log.error("%s", traceback.format_exc())
        where = f" Details are in {paths.short(app.log_file)}." if app.log_file else ""
        code, message = 1, f"Something unexpected went wrong ({type(error).__name__}). Your progress is safe.{where}"
        if args.verbose:
            traceback.print_exc()
    finally:
        app.ui.close()
        signal.signal(signal.SIGINT, old)
    if message:
        app.ui.problem(code, message)
    if app.guided and code not in (0, 3, 130):
        hold()
    return code


def hold() -> None:
    """A window opened by a double click must not vanish with the message in it."""
    try:
        input("Press Enter to close. ")
    except (EOFError, KeyboardInterrupt):
        pass


def entry() -> None:
    sys.exit(run())
