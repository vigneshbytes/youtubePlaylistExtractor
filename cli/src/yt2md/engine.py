"""Works through the videos one at a time, and always leaves saved progress behind."""

import logging
import random
import re
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from yt2md import languages, net, paths, render, store, text
from yt2md.youtube import Blocked, NetworkProblem, Unavailable

log = logging.getLogger("yt2md")

# Exit codes, as the README lists them.
OK, BROKEN, INCOMPLETE, BLOCKED, COMPUTER, STOPPED = 0, 1, 3, 4, 5, 130

SECONDS_PER_VIDEO = 25  # until there are real ones to go by
# yt-dlp repeats failed requests itself, but gives up at once when YouTube asks for proof of not being
# a robot. So this part is ours: wait longer each time, and go on slower.
REFUSED_WAITS = (600, 1800, 3600)  # after the first refusal, the second and the third
REST = 3600  # after giving up, no request for this long
SLOWER, SLOWEST = 2, 8  # the pause between videos, times this after every refusal, up to that
CALM = 10  # after so many videos without a refusal, the earlier ones are forgiven, and the pauses halve
# All of this also holds for the next run. An assistant that saves ten links one by one starts ten runs, and to
# YouTube they are one visitor.
SLOW_FOR = 6 * 3600  # so long after a refusal, a new run goes on where the last one was
OFFLINE_CHECK, OFFLINE_LIMIT = 15, 1800
SAME_FAILURES = 5
HOLD = 5  # files wait for this many videos, so repeated description text is recognised


class Interrupted(Exception):
    """Ctrl+C a second time, or while nothing was being fetched."""


class StorageProblem(Exception):
    """The files cannot be written. The message says why."""


class Stop:
    """What Ctrl+C does: it stops at once, except in a part that must not be left in the middle. Such a part looks
    at `pressed` where it can stop. While videos are saved, once finishes the current one, twice stops at once."""

    def __init__(self) -> None:
        self.pressed = 0
        self._careful = False

    def __call__(self, *_) -> None:
        self.pressed += 1
        if not self._careful:
            raise KeyboardInterrupt

    def now(self, *_) -> None:
        """The computer, or whatever started yt2md, wants it to end."""
        self.pressed += 1
        self()

    @contextmanager
    def careful(self) -> Iterator["Stop"]:
        before, self._careful = self._careful, True
        try:
            yield self
        finally:
            self._careful = before

    def here(self) -> None:
        """In a careful part: this is a good place."""
        if self.pressed:
            raise Interrupted


def online() -> bool:
    try:
        net.get("https://www.youtube.com/generate_204", 10)
    except (OSError, ValueError) as error:
        return hasattr(error, "code")  # an answer is an answer
    return True


def resting(files: store.Store) -> float:
    """How many seconds YouTube is still left alone after a refusal."""
    left = files.manners().get("until", 0) - time.time()
    return left if 0 < left <= max(REST, *REFUSED_WAITS) else 0  # more than that, and the computer's clock was changed


class Engine:
    def __init__(self, files: store.Store, youtube, ui, stop: Stop, *, lang: str = languages.DEFAULT, spoken: str = languages.ANY,
                 failures: deque[str | None] | None = None) -> None:
        """`lang`: of the captions. `spoken`: of the speaker. `failures` are those of the last videos, also of the links before this one."""
        self.store, self.youtube, self.ui, self.stop = files, youtube, ui, stop
        self.lang, self.spoken = lang, spoken
        self.failures = deque(maxlen=SAME_FAILURES) if failures is None else failures
        before = files.manners()
        if not 0 <= time.time() - before.get("refused", 0) < SLOW_FOR:
            before = {}
        self.slower = min(SLOWEST, max(1, before.get("slower", 1)))
        self.times = int(before.get("times", 0))  # refusals that are not forgiven yet
        self.calm = int(before.get("calm", 0))  # videos since the last one
        self.run: dict | None = None
        self.pace: Pace | None = None
        self.told = False
        self.last_problem = ""

    # --- waiting, with the screen alive and Ctrl+C heard ---

    def rest(self) -> None:
        """Knocking again and again is what would make YouTube refuse for longer."""
        if left := resting(self.store):
            self.ui.say(f"YouTube refused a short while ago. Resting {max(1, round(left / 60))} min before asking anything. Ctrl+C stops.")
            self.pause(left, "youtube_refusing")

    def refused(self, error: Blocked) -> tuple[float | None, bool]:
        """How long to wait now, or None when it is enough, and whether nothing was saved since the last refusal.
        Written down before the wait, so stopping yt2md and starting it again does not make it knock sooner."""
        again = self.times > 0 and not self.calm
        enough = again and self.times >= len(REFUSED_WAITS)  # as long as videos get through, it is worth going on
        if "up to an hour" in str(error):  # YouTube says so itself when there were too many requests
            self.times = max(self.times, len(REFUSED_WAITS) - 1)
        wait = REST if enough else REFUSED_WAITS[min(self.times, len(REFUSED_WAITS) - 1)]
        self.times, self.calm, self.slower = min(self.times + 1, len(REFUSED_WAITS)), 0, min(self.slower * SLOWER, SLOWEST)
        self.store.note_manners(refused=time.time(), until=time.time() + wait, slower=self.slower, times=self.times, calm=0)
        if again:
            self.youtube.another()
        return None if enough else wait, again

    def went_well(self) -> None:
        if not self.times and self.slower == 1:
            return
        self.calm += 1
        if self.calm >= CALM:
            self.times, self.calm, self.slower = 0, 0, max(1, self.slower / SLOWER)
        self.store.note_manners(slower=self.slower, times=self.times, calm=self.calm)

    def keep_distance(self, video: dict) -> None:
        """The pause from one video to the next also counts from one run to the next."""
        gap = random.uniform(*self.youtube.pause()) * self.slower
        left = self.store.manners().get("last", 0) + gap - time.time()
        if 0 < left <= gap:
            self.doing(video, "short pause, so YouTube stays friendly")
            self.pause(left)

    def call(self, work, *args):
        """Runs `work` beside the screen, so the clock moves and Ctrl+C is heard."""
        box: dict = {}

        def run() -> None:
            try:
                box["value"] = work(*args)
            except BaseException as error:
                box["error"] = error

        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        while thread.is_alive():
            thread.join(0.1)
            self.heard()
        if "error" in box:
            raise box["error"]
        return box["value"]

    def heard(self) -> None:
        self.ui.tick()
        if self.stop.pressed >= 2:
            raise Interrupted
        if self.stop.pressed and not self.told:
            self.told = True
            self.ui.say("Finishing this video first. Press Ctrl+C again to stop at once.")

    def pause(self, seconds: float, reason: str | None = None) -> None:
        end = time.monotonic() + seconds
        if reason:
            self.ui.waiting(reason, seconds)
            self.live(doing=f"waiting: {reason}", until=round(time.time() + seconds))
        while (left := end - time.monotonic()) > 0:
            if self.stop.pressed:
                raise Interrupted
            if reason:
                self.ui.countdown(left)
            self.ui.tick()
            time.sleep(min(0.1, left))

    def patiently(self, work, *args):
        """Outside the video loop, with the same waits as in it."""
        while True:
            try:
                return self.call(work, *args)
            except Blocked as error:
                log.info("refused: %s", error)
                wait, _ = self.refused(error)
                if wait is None:
                    raise
                self.pause(wait, "youtube_refusing")
            except NetworkProblem:
                if self.call(online):
                    raise
                self.wait_for_internet()

    def wait_for_internet(self) -> None:
        """Returns when it is back. Raises NetworkProblem after half an hour."""
        self.ui.waiting("no_internet", OFFLINE_LIMIT)
        self.live(doing="waiting: no_internet", until=round(time.time() + OFFLINE_LIMIT))
        end = time.monotonic() + OFFLINE_LIMIT
        while time.monotonic() < end:
            self.pause(OFFLINE_CHECK)
            if self.call(online):
                self.ui.say("The internet is back.")
                return
        raise NetworkProblem("offline")

    def doing(self, video: dict, what: str) -> None:
        self.ui.now(video, what)
        self.live(doing=what, video=video["id"], number=video["position"], title=video.get("title"))

    def live(self, **what) -> None:
        """For `yt2md status` in another window."""
        pace = self.pace
        self.store.live({**what, "run": self.run and self.run["run"], **({"done": pace.finished, "to_do": pace.total, "seconds_left": round(pace.left)} if pace else {})})

    # --- one video ---

    def known(self, video: dict) -> dict | None:
        """What YouTube said about it before, when that will do."""
        saved = self.store.load_raw(video["id"])
        if not saved or (self.spoken != languages.ANY and saved.get("spoken", "?") not in (None, self.spoken)):
            return None
        captions = saved["captions"]
        language = captions.get("code") or languages.code_of(captions.get("language"))
        if self.lang == languages.ANY:
            return saved if language == saved.get("spoken") or saved.get("lang") in (None, languages.ANY) else None
        return saved if language == self.lang else None

    def fetch(self, video: dict) -> dict:
        self.doing(video, "reading details")
        raw = self.call(self.youtube.details, video["id"])
        video["title"] = raw["title"] or video.get("title")
        track, hidden, there = raw.pop("track"), raw.pop("captions_hidden", False), raw.pop("available", [])
        if self.spoken != languages.ANY and raw.get("spoken") not in (None, self.spoken):
            raise Unavailable("other_speaker", instead=languages.name_of(raw["spoken"]))  # its captions are not even asked for
        self.doing(video, "reading captions")
        captions = None
        if track:
            try:
                captions = self.call(self.youtube.captions, track)
            except (NetworkProblem, Unavailable) as error:
                log.info("captions of %s: %s", video["id"], error)
        if not captions:
            if not track and not hidden:  # there are none, so nobody else is asked for them
                raise Unavailable("other_language", instead=", ".join(there)) if there else Unavailable("no_captions")
            self.doing(video, "trying the backup tool")
            try:
                captions = self.call(self.youtube.backup, video["id"], raw["title"])
            except Unavailable:
                raise
            except Exception as error:
                log.info("backup for %s: %s", video["id"], error)
                raise NetworkProblem("captions could not be read") from error
        raw.update(captions=captions, lang=self.lang, fetched=time.strftime("%Y-%m-%d"))
        self.store.save_raw(raw)
        return raw

    # --- the files ---

    def write_ready(self, run: dict, shared: text.SharedLines, *, everything: bool) -> None:
        ready = [v for v in run["videos"].values() if v["status"] == store.FETCHED]
        for video in ready:
            # Here, not while fetching: the folder may be out of reach, and this is where a person is asked.
            if not video.get("file"):
                video["file"] = file_name(run, video)
        have = sum(v["status"] in (store.FETCHED, store.SAVED) for v in run["videos"].values())
        if not ready or (not everything and have < HOLD):
            return
        keys = shared.update()
        run["shared"] = shared.lines
        for video in sorted(ready, key=lambda v: v["position"]):
            raw = self.store.load_raw(video["id"])
            if raw:
                write_video(run, video, raw, keys)
            else:
                video["status"] = store.WAITING
            self.store.save(run)

    def settle(self, run: dict, shared: text.SharedLines, *, everything: bool) -> bool:
        """Writes what is waiting. When the folder is the problem, asks what to do."""
        while True:
            try:
                self.write_ready(run, shared, everything=everything)
                return True
            except StorageProblem as error:
                self.last_problem = str(error)
                self.ui.warn(str(error))
                answer = self.ui.ask("Fix it and press Enter, type another folder, or Q to stop: ",
                                     "" if self.ui.interactive else "q", quits=False).strip()
                if answer.lower() == "q":
                    return False
                if answer:
                    move(run, Path(answer.strip("\"'")).expanduser().absolute())
                    self.store.save(run)

    # --- the run ---

    def work(self, run: dict, queue: list[dict]) -> int:
        """Fetches the queue. Returns an exit code; progress is saved whatever happens."""
        with self.stop.careful():
            return self._work(run, queue)

    def _work(self, run: dict, queue: list[dict]) -> int:
        shared = text.SharedLines(run.get("shared") or [])
        for video in run["videos"].values():
            if video["status"] in (store.SAVED, store.FETCHED) and (raw := self.store.load_raw(video["id"])):
                shared.add(describe(raw))
        run["finished"], run["worked"] = False, time.time()
        self.store.save(run)

        pace = self.pace = Pace(len(queue))
        self.run = run
        code, missing, stuck, asked = OK, 0, False, False
        self.ui.begin(run, len(queue), pace)
        try:
            self.rest()
            i = 0
            while i < len(queue):
                if self.stop.pressed:
                    raise Interrupted
                video = queue[i]
                raw = self.known(video)
                fetched_before = raw is not None
                if not fetched_before and not asked:
                    asked = True
                    self.keep_distance(video)
                pace.start()
                result, reason = store.FAILED, None
                try:
                    if raw is None:
                        try:
                            raw = self.fetch(video)
                        finally:
                            self.store.note_manners(last=time.time())
                        self.went_well()
                    result = store.FETCHED
                except Blocked as error:
                    log.info("refused at %s: %s", video["id"], error)
                    wait, again = self.refused(error)
                    if wait is None:
                        code = BLOCKED
                        break
                    if not self.settle(run, shared, everything=True):  # what is done is safe before a long wait
                        code, stuck = COMPUTER, True
                        break
                    self.pause(wait, "youtube_refusing")
                    self.ui.say("Going on, more slowly from now on.")
                    if again:
                        queue.append(queue.pop(i))  # perhaps it is only this video
                    continue
                except Unavailable as error:
                    reason = error.reason
                    video.update(instead=error.instead, wish={"other_language": self.lang, "other_speaker": self.spoken}.get(reason))
                    result = {"no_captions": store.LISTED, "other_language": store.LISTED, "live": store.LATER, "not_released": store.LATER,
                              "unknown": store.FAILED}.get(reason, store.SKIPPED)
                    self.last_problem = str(error)
                except NetworkProblem as error:
                    if not self.call(online):
                        self.wait_for_internet()
                        continue
                    reason, self.last_problem = "network", str(error)
                except OSError as error:
                    raise StorageProblem(f"yt2md's own folder cannot be written: {error.strerror or error}") from error

                video.update(status=result, reason=reason, tried=time.time())
                if result == store.FETCHED:
                    video.update(title=raw["title"] or video.get("title"), reason=None, instead=None, spoken=languages.name_of(raw.get("spoken")), captions=raw["captions"]["kind"],
                                 language=raw["captions"]["language"], source=raw["captions"]["source"])
                    shared.add(describe(raw))
                else:
                    missing += 1
                self.store.save(run)
                pace.done()
                i += 1
                if not self.settle(run, shared, everything=False):
                    code, stuck = COMPUTER, True
                    break
                self.ui.video(video)

                self.failures.append(signature(self.last_problem) if result == store.FAILED and reason == "unknown" else None)
                if len(self.failures) == SAME_FAILURES and None not in self.failures and len(set(self.failures)) == 1:
                    code = BROKEN
                    break
                if i < len(queue) and not fetched_before:
                    self.doing(queue[i], "short pause, so YouTube stays friendly")
                    self.pause(random.uniform(*self.youtube.pause()) * self.slower)
                    pace.paused()
        except Interrupted:
            code = STOPPED
        except NetworkProblem:
            code, self.last_problem = COMPUTER, "There is no internet connection."
        except StorageProblem as error:
            code, self.last_problem = COMPUTER, str(error)
        finally:
            if not stuck and not self.settle(run, shared, everything=True):
                code = COMPUTER
            self.store.live(None)
            run["finished"], run["worked"] = code in (OK, INCOMPLETE) and not store.counts(run)["left"], time.time()
            self.store.save(run)
        if code == OK and missing:
            code = INCOMPLETE
        return code


class Pace:
    """Expected time left, from the last ten videos. A sleeping computer does not count."""

    def __init__(self, total: int) -> None:
        self.total, self.finished = total, 0
        self.recent: deque[float] = deque(maxlen=10)
        self._begun, self._working = 0.0, False
        self._last = time.time()
        self.elapsed = 0.0

    def tick(self) -> None:
        now = time.time()
        passed = now - self._last
        self._last = now
        if 0 < passed < 30:
            self.elapsed += passed

    def start(self) -> None:
        self.tick()
        self._begun, self._working = self.elapsed, True

    def done(self) -> None:
        self.tick()
        self.finished += 1
        self._working = False
        self.recent.append(self.elapsed - self._begun)

    def paused(self) -> None:
        self.tick()
        self.recent[-1] = self.elapsed - self._begun

    @property
    def left(self) -> float:
        each = sum(self.recent) / len(self.recent) if self.recent else SECONDS_PER_VIDEO
        if len(self.recent) < 3:
            each = (each * len(self.recent) + SECONDS_PER_VIDEO * (3 - len(self.recent))) / 3
        current = self.elapsed - self._begun if self._working else 0
        return max(0.0, each * (self.total - self.finished) - min(current, each))


def signature(problem: str) -> str:
    """An error without the parts that differ from video to video."""
    return re.sub(r"ERROR: |\[[\w:]+\] |[\w-]{11}: ", "", problem)[:60]


def describe(raw: dict) -> list[str]:
    return text.description_lines(raw.get("description"), [c["title"] for c in render.usable_chapters(raw.get("chapters"))])


def file_name(run: dict, video: dict) -> str:
    """The video's title. Decided once: a file keeps its first name."""
    folder = Path(run["folder"])
    taken = {(v.get("file") or "").lower() for v in run["videos"].values()}
    try:
        name = paths.video_name(video.get("title") or video["id"], folder)
        stem, extra = name.removesuffix(".md"), 2
        while name.lower() in taken or (folder / name).exists():
            name, extra = f"{stem} ({extra}).md", extra + 1
    except ValueError as error:
        raise StorageProblem(str(error)) from error
    except OSError as error:
        raise unwritable(folder, error) from error
    return name


def unwritable(folder: Path, error: OSError) -> StorageProblem:
    full = error.errno == 28 or getattr(error, "winerror", None) == 112
    return StorageProblem("The disk is full. Free some space first." if full else
                          f"Cannot write to {paths.short(folder)}: {error.strerror or error}.")


def write_video(run: dict, video: dict, raw: dict, shared: set[str]) -> None:
    # Text that most descriptions repeat is kept once, in the first file.
    first = run.setdefault("shared_in", video["id"]) == video["id"]
    content = render.video_file(raw, shared=frozenset() if first else shared)
    folder = Path(run["folder"])
    try:
        file = folder / video["file"]
        file.parent.mkdir(parents=True, exist_ok=True)
        store.write_file(file, content)
    except OSError as error:
        raise unwritable(folder, error) from error
    video.update(status=store.SAVED, hash=store.fingerprint(content))


def set_aside(run: dict, video: dict) -> None:
    """A file that stays where it is while its video gets another one. It is still known, by its full path."""
    if video["status"] == store.SAVED and video.get("file"):
        video.setdefault("earlier", []).append({"file": str(Path(run["folder"]) / video["file"]), "language": video.get("language")})


def move(run: dict, folder: Path) -> None:
    """To another folder: files are written there from saved data, the old ones stay."""
    if str(folder) != run["folder"]:
        for video in run["videos"].values():
            set_aside(run, video)
    run["folder"] = str(folder)
    for video in run["videos"].values():
        if video["status"] == store.SAVED:
            video["status"] = store.FETCHED
            if Path(video["file"]).is_absolute():
                video["file"] = Path(video["file"]).name
