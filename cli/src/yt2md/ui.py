"""Three ways to show the same run: a live screen, plain lines, and JSON."""

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from yt2md import paths, render, store
from yt2md.problems import Problem, Steps

ISSUES = "https://github.com/vigneshbytes/youtubePlaylistExtractor/issues"
WAITS = {"youtube_refusing": "YouTube asked us to slow down. Trying again in", "no_internet": "Waiting for the internet, at most"}


def clock(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02}:{rest % 60:02}" if hours else f"{rest // 60}:{rest % 60:02}"


def about(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes / 60
    return f"{hours:.0f} hours" if hours >= 3 else f"{hours:.1f} hours"


def outcome(video: dict) -> tuple[str, str]:
    """(kind, words) for a finished video."""
    if video["status"] in (store.FETCHED, store.SAVED):
        if video.get("source") == "youtube-transcript-api":
            return "backup", "saved with the backup tool"
        return "good", "person's captions" if video.get("captions") == "person" else "automatic captions"
    reason = render.REASONS.get(video.get("reason"), "failed") + (f" ({video['instead']})" if video.get("instead") else "")
    if video["status"] == store.FAILED:
        return "bad", f"failed: {reason}"
    return "skip", f"{'later' if video['status'] == store.LATER else 'skipped'}: {reason}"


class Quit(Exception):
    """Q at a question."""


class Plain:
    """Lines only: for logs, pipes, screen readers and old terminals."""

    interactive = False
    signs = {"good": "+", "backup": "!", "skip": "-", "bad": "x"}

    def __init__(self, *, interactive: bool = False) -> None:
        self.interactive = interactive
        self.pace: Any = None  # engine.Pace, once a run begins
        self.to_do = 0
        self.last_sign = 0.0
        self.foreign = False  # whether letters outside of ASCII were shown

    def print(self, line: str = "") -> None:
        self.foreign = self.foreign or not line.isascii()
        print(line, flush=True)

    def say(self, line: str = "") -> None:
        self.print(line)

    def emit(self, event: str, **fields) -> None:
        """For programs only: see Json."""

    def tell(self, event: str, line: str, **fields) -> None:
        """One finding: the line for a person, the fields for a program."""
        self.print(line)

    def done(self, event: str, line: str = "", *, next: Steps = (), **fields) -> None:
        """The end of a command, and what can be done now: (why, command) pairs."""
        if line:
            self.print(line)
        self.steps(next)

    def steps(self, steps: Steps) -> None:
        for i, (why, command) in enumerate(steps):
            self.print(f"  {'Next:' if i == 0 else '     '} {why}{': ' + command if command else '.'}")

    def warn(self, line: str) -> None:
        self.print(f"Note: {line}")

    def error(self, line: str) -> None:
        self.print(line)

    def ask(self, question: str, default: str = "", *, more: bool = False, quits: bool = True) -> str:
        """Q raises Quit, unless `quits` is off. `more` keeps further lines of a paste.
        Otherwise they are dropped, so they cannot answer the questions that follow."""
        if not self.interactive:
            return default
        answer = input(question)
        rest = _pasted_rest()
        answer = (f"{answer} {rest}" if more else answer).strip()
        if quits and answer.lower() in ("q", "quit", "exit"):
            raise Quit
        return answer or default

    def yes(self, question: str, default: bool = True) -> bool:
        answer = self.ask(f"{question} [{'Y/n' if default else 'y/N'}] ", "y" if default else "n").lower()
        return answer[:1] == "y" if answer[:1] in ("y", "n") else default

    def begin(self, run: dict, to_do: int, pace) -> None:
        self.pace, self.to_do = pace, to_do
        what = f"   {to_do} of {len(run['videos'])} videos to get" if run["kind"] == "playlist" else ""
        self.print(f"yt2md   {render.text.one_line(run['title'])}{what}   about {about(pace.left)}")
        self.print(f"Saving to {paths.short(run['folder'])}")
        if self.interactive:
            self.print("Press Ctrl+C to pause safely.")
        self.print()

    def now(self, video: dict, doing: str) -> None:
        pass

    def tick(self) -> None:
        if self.pace:
            self.pace.tick()

    def waiting(self, reason: str, seconds: float) -> None:
        self.last_sign = time.monotonic()
        self.print(f"{WAITS[reason]} {about(seconds)}.")

    ALIVE = 120  # seconds between two signs of life while waiting

    def countdown(self, left: float) -> None:
        if time.monotonic() - self.last_sign >= self.ALIVE and left > 30:
            self.last_sign = time.monotonic()
            self.alive(left)

    def alive(self, left: float) -> None:
        self.print(f"  Still waiting, {about(left)} left. This is on purpose.")

    def video(self, video: dict) -> None:
        kind, words = outcome(video)
        done = self.pace.finished
        percent = f"{done * 100 // max(1, self.to_do):3}%"
        self.print(f"{percent}  {self.signs[kind]} {video['position']:03}  {_title(video)}  ({words})  left {clock(self.pace.left)}")

    def end(self, run: dict, code: int, tried: list[dict], problem: str, log: Path | None) -> None:
        self.close()
        for line in report(run, code, tried, problem, self.pace.elapsed if self.pace else 0):
            self.print(line)
        self.steps(next_steps(run, code))

    def problem(self, problem: Problem) -> None:
        self.error(str(problem))
        self.steps(problem.next)

    def close(self) -> None:
        pass


def _title(video: dict) -> str:
    return render.text.one_line(video.get("title")) or "Untitled video"


def unsaved(run: dict) -> list[dict]:
    """Every video that was tried or known to be out of reach, with its reason."""
    return sorted((v for v in run["videos"].values() if not v.get("removed") and v["status"] in
                   (store.SKIPPED, store.LISTED, store.LATER, store.FAILED)), key=lambda v: v["position"])


def missing(video: dict) -> str:
    return f"{video['position']:03}  {_title(video)[:50]}  ({outcome(video)[1]})"


def report(run: dict, code: int, tried: list[dict], problem: str, seconds: float) -> list[str]:
    numbers = store.counts(run)
    saved, total = numbers["saved"], numbers["total"]
    of = f"{saved} of {total} saved." if total > 1 or not saved else "Saved."
    if not tried and code == 0:
        head = f"Up to date. {of}"
    elif code == 4:
        head = f"YouTube asked us to slow down. {of}"
    elif code == 130:
        head = f"Paused. {of}"
    elif code == 5:
        head = f"Stopped. {problem} {of}"
    elif code == 1:
        head = f"Stopped: the last videos all failed the same way. {of}"
    elif not saved:
        head = "Nothing could be saved."
    else:
        head = f"Done in {about(seconds)}. {of}"
    lines = ["", head, ""]

    good = [v for v in run["videos"].values() if v["status"] == store.SAVED and not v.get("removed")]
    if good:
        person = sum(v.get("captions") == "person" for v in good)
        rows = [("Written by a person", person), ("Automatic captions", len(good) - person),
                ("With the backup tool", sum(v.get("source") == "youtube-transcript-api" for v in good))]
        lines += [f"  {name:<22}{count:>6,}" for name, count in rows if count]
    lost = unsaved(run)
    if lost:
        lines += ["", "  Not saved:", *(f"  {missing(video)}" for video in lost[:15])]
        if len(lost) > 15:
            lines.append(f"  and {len(lost) - 15} more. See them all with: yt2md status")
    if numbers["left"]:
        lines += ["", f"  {numbers['left']} more in the playlist, not asked for this time." if code == 0 else f"  {numbers['left']} still to get. Progress is saved."]
    if good:
        lines += ["", f"  Folder: {paths.short(run['folder'])}"]

    return [*lines, ""]


def next_steps(run: dict, code: int) -> Steps:
    left = store.counts(run)["left"]
    failed = any(v["status"] == store.FAILED for v in unsaved(run))
    good = any(v["status"] == store.SAVED for v in run["videos"].values())
    steps: list[tuple[str, str | None]] = []
    if code == 4:
        steps.append(("Try again in a few hours", "yt2md resume"))
    elif code == 1:
        steps += [("YouTube probably changed something", "yt2md update"), ("Then go on", "yt2md resume"), ("If it keeps failing, report it at " + ISSUES, None)]
    elif left:
        steps.append(("Get the rest" if code == 0 else "Continue any time", f"yt2md resume {run['run']}"))
    elif failed:
        steps.append(("Try the failed ones again", f"yt2md resume {run['run']}"))
    reasons = {v.get("reason") for v in unsaved(run)}
    if "other_language" in reasons:
        steps.append(("Ask the person about those without captions in the wanted language. To take what there is, in the language that is spoken", f"yt2md resume {run['run']} --lang any"))
    if "other_speaker" in reasons:
        steps.append(("Ask the person about those in which another language is spoken: their captions are a translation. To save them all the same", f"yt2md resume {run['run']} --spoken any"))
    if good and code in (0, 3):
        steps.append(("Put the files into SurfSense, while it is open", f'yt2md surfsense add {run["run"]} --to "FOLDER/FOLDER"'))
    return steps


class Live(Plain):
    """Finished videos scroll by; the bar stays at the bottom."""

    def __init__(self, *, interactive: bool = True) -> None:
        super().__init__(interactive=interactive)
        from rich.console import Console
        self.console = Console(highlight=False)
        fancy = not self.console.legacy_windows and "utf" in (self.console.encoding or "").lower()
        self.signs = {"good": "✓", "backup": "!", "skip": "–", "bad": "✗"} if fancy else Plain.signs
        self.live: Any = None
        self.current = ""
        self.wait_until: float | None = None

    def print(self, line: str = "", style: str | None = None) -> None:
        self.console.print(line, style=style, markup=False, emoji=False, soft_wrap=not self.live)

    def warn(self, line: str) -> None:
        self.print(f"! {line}", "yellow")

    def error(self, line: str) -> None:
        self.print(line, "red")

    def ask(self, question: str, default: str = "", *, more: bool = False, quits: bool = True) -> str:
        live, self.live = self.live, None
        if live:
            live.stop()
        try:
            return super().ask(question, default, more=more, quits=quits)
        finally:
            if live:
                live.start(refresh=True)
                self.live = live

    def begin(self, run: dict, to_do: int, pace) -> None:
        super().begin(run, to_do, pace)
        from rich.live import Live as Screen
        from rich.progress_bar import ProgressBar
        from rich.table import Table
        from rich.text import Text

        def draw():
            grid = Table.grid()
            grid.add_row("")
            if self.wait_until is not None:
                grid.add_row(Text(f"  {self.current} {clock(self.wait_until - time.monotonic())}", "yellow", overflow="ellipsis", no_wrap=True))
            else:
                grid.add_row(Text(f"  {self.current}", overflow="ellipsis", no_wrap=True))
            done, share = pace.finished, pace.finished / max(1, to_do)
            row = Table.grid(padding=(0, 1))
            row.add_row(" ", ProgressBar(total=max(1, to_do), completed=done, width=max(10, min(40, self.console.width - 48))),
                        Text(f"{share:4.0%}", "bold"), f"{done}/{to_do}",
                        Text(f"elapsed {clock(pace.elapsed)}   left {clock(pace.left)}", "dim"))
            grid.add_row(row)
            grid.add_row(Text("  Ctrl+C to pause safely", "dim"))
            return grid

        self.live = Screen(get_renderable=draw, console=self.console, refresh_per_second=4, transient=True)
        self.live.start(refresh=True)

    def now(self, video: dict, doing: str) -> None:
        self.wait_until = None
        self.current = f"Now: {video['position']:03}  {_title(video)[:60]}, {doing}"

    def waiting(self, reason: str, seconds: float) -> None:
        self.current, self.wait_until = WAITS[reason], time.monotonic() + seconds

    def video(self, video: dict) -> None:
        from rich.text import Text
        kind, words = outcome(video)
        style = {"good": "green", "backup": "yellow", "skip": "dim", "bad": "red"}[kind]
        room = max(20, self.console.width - len(words) - 13)
        title = _title(video)
        line = Text.assemble((f"  {self.signs[kind]} ", style), (f"{video['position']:03}  ", "dim"),
                             title if len(title) <= room else title[:room - 1] + "…" if self.signs is not Plain.signs else title[:room],
                             (f"  {words}", "dim" if kind in ("good", "skip") else style))
        self.console.print(line, no_wrap=True, overflow="ellipsis")

    def close(self) -> None:
        if self.live:
            self.live.stop()
            self.live = None


class Json(Plain):
    """One JSON object per line on standard output. Everything else goes to standard error."""

    ALIVE = 60

    def print(self, line: str = "") -> None:
        if line:
            print(line, file=sys.stderr, flush=True)

    def tell(self, event: str, line: str, **fields) -> None:
        self.emit(event, **fields)

    def done(self, event: str, line: str = "", *, next: Steps = (), **fields) -> None:
        self.emit(event, **fields, next=_steps(next))

    def emit(self, event: str, **fields) -> None:
        # Other letters as \u0917: the same to every JSON reader, and safe in a Windows PowerShell, which reads
        # what a program says in an alphabet of 1981 and would hand on broken titles and paths.
        print(json.dumps({"event": event, **fields}), flush=True)

    def begin(self, run: dict, to_do: int, pace) -> None:
        self.pace, self.to_do = pace, to_do
        self.emit("start", run=run["run"], title=run["title"], total=len(run["videos"]), to_do=to_do,
                  folder=run["folder"] if run["folder"] != "." else None, seconds_estimate=round(pace.left))

    def waiting(self, reason: str, seconds: float) -> None:
        self.last_sign = time.monotonic()
        self.emit("wait", reason=reason, seconds=round(seconds))

    def alive(self, left: float) -> None:
        self.emit("alive", doing="waiting", seconds_left=round(left))

    def video(self, video: dict) -> None:
        saved = video["status"] in (store.FETCHED, store.SAVED)
        extra = {k: video.get(k) for k in (("captions", "language", "spoken", "source", "file") if saved else ("reason", "instead"))}
        self.emit("video", number=video["position"], id=video["id"], title=video.get("title"),
                  result="saved" if saved else video["status"], **extra, done=self.pace.finished, to_do=self.to_do,
                  percent=self.pace.finished * 100 // max(1, self.to_do), seconds_left=round(self.pace.left))

    def end(self, run: dict, code: int, tried: list[dict], problem: str, log: Path | None) -> None:
        missing = [{"number": v["position"], "id": v["id"], "title": v.get("title"), "result": v["status"], "reason": v.get("reason"), "instead": v.get("instead")}
                   for v in unsaved(run)]
        self.emit("end", run=run["run"], code=code, **store.counts(run), missing=missing, folder=run["folder"],
                  **({"message": problem} if code in (1, 4, 5) and problem else {}), log=str(log) if log else None, next=_steps(next_steps(run, code)))

    def problem(self, problem: Problem) -> None:
        self.emit("error", code=problem.code, kind=problem.kind, message=str(problem), **problem.more, next=_steps(problem.next))


def _steps(steps: Steps) -> list[dict]:
    return [{"why": why, "run": command} for why, command in steps]


def _pasted_rest() -> str:
    """What was pasted after the first line and is still waiting to be read."""
    rest = ""
    try:
        if os.name == "nt":
            import msvcrt
            time.sleep(0.03)
            while msvcrt.kbhit():
                rest += msvcrt.getwch()
        elif sys.stdin.isatty():
            import select
            while select.select([sys.stdin], [], [], 0.05)[0]:
                chunk = os.read(sys.stdin.fileno(), 4096)
                if not chunk:
                    break
                rest += chunk.decode("utf-8", "replace")
    except (ImportError, OSError, ValueError):
        pass
    return " ".join(rest.split())


def choose(*, as_json: bool, plain: bool, yes: bool) -> Plain:
    if as_json:
        return Json()
    person = not yes and sys.stdin.isatty() and sys.stdout.isatty()
    # Rich itself follows NO_COLOR. A "dumb" terminal cannot redraw a line.
    if plain or not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return Plain(interactive=person)
    return Live(interactive=person)
