"""Works through the videos one at a time, and always leaves saved progress behind."""

import logging
import random
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path

from yt2md import paths, render, store, text
from yt2md.youtube import Blocked, NetworkProblem, Unavailable

log = logging.getLogger("yt2md")

# Exit codes, as the README lists them.
OK, BROKEN, BAD_INPUT, INCOMPLETE, BLOCKED, COMPUTER, STOPPED = 0, 1, 2, 3, 4, 5, 130

SECONDS_PER_VIDEO = 40  # until there are real ones to go by
BETWEEN_VIDEOS = (10, 20)  # as yt-dlp's `-t sleep` preset
BEFORE_CAPTIONS = 5
BLOCK_WAIT = 600
OFFLINE_CHECK, OFFLINE_LIMIT = 15, 1800
SAME_FAILURES = 5
HOLD = 5  # files wait for this many videos, so repeated description text is recognised


class Interrupted(Exception):
    """Ctrl+C a second time, or while nothing was being fetched."""


class StorageProblem(Exception):
    """The files cannot be written. The message says why."""


class Stop:
    """Ctrl+C once finishes the current video, twice stops at once."""

    def __init__(self) -> None:
        self.pressed = 0

    def __call__(self, *_) -> None:
        self.pressed += 1


def online() -> bool:
    try:
        urllib.request.urlopen("https://www.youtube.com/generate_204", timeout=10).close()
    except urllib.error.HTTPError:
        return True  # an answer is an answer
    except (OSError, ValueError):
        return False
    return True


class Engine:
    def __init__(self, files: store.Store, youtube, ui, stop: Stop, *, comments: int = render.COMMENTS, lang: str | None = None) -> None:
        self.store, self.youtube, self.ui, self.stop = files, youtube, ui, stop
        self.comments, self.lang = comments, lang
        self.block_waited = False
        self.told = False
        self.last_problem = ""

    # --- waiting, with the screen alive and Ctrl+C heard ---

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
        while (left := end - time.monotonic()) > 0:
            if self.stop.pressed:
                raise Interrupted
            if reason:
                self.ui.countdown(left)
            self.ui.tick()
            time.sleep(min(0.1, left))

    def patiently(self, work, *args):
        """Outside the video loop: one long wait when refused, a longer one when offline."""
        while True:
            try:
                return self.call(work, *args)
            except NetworkProblem:
                if self.call(online):
                    raise
                self.wait_for_internet()

    def wait_for_internet(self) -> None:
        """Returns when it is back. Raises NetworkProblem after half an hour."""
        self.ui.waiting("no_internet", OFFLINE_LIMIT)
        end = time.monotonic() + OFFLINE_LIMIT
        while time.monotonic() < end:
            self.pause(OFFLINE_CHECK)
            if self.call(online):
                self.ui.say("The internet is back.")
                return
        raise NetworkProblem("offline")

    # --- one video ---

    def fetch(self, video: dict) -> dict:
        saved = self.store.load_raw(video["id"])
        if saved and saved.get("comments_asked", 0) >= self.comments and saved.get("lang") == self.lang:
            return saved
        self.ui.now(video, "reading details" + (" and comments" if self.comments else ""))
        raw = self.call(self.youtube.details, video["id"])
        video["title"] = raw["title"] or video.get("title")
        track, hidden = raw.pop("track"), raw.pop("captions_hidden", False)
        self.ui.now(video, "reading captions")
        captions = None
        if track:
            self.pause_softly(BEFORE_CAPTIONS)
            try:
                captions = self.call(self.youtube.captions, track)
            except (NetworkProblem, Unavailable) as error:
                log.info("captions of %s: %s", video["id"], error)
        if not captions:
            self.ui.now(video, "trying the backup tool")
            try:
                captions = self.call(self.youtube.backup, video["id"])
            except Unavailable:
                raise
            except Exception as error:
                log.info("backup for %s: %s", video["id"], error)
                if track or hidden:
                    raise NetworkProblem("captions could not be read") from error
                raise Unavailable("no_captions") from error
        raw.update(captions=captions, lang=self.lang, fetched=time.strftime("%Y-%m-%d"))
        self.store.save_raw(raw)
        return raw

    def pause_softly(self, seconds: float) -> None:
        """A pause in the middle of a video: only a second Ctrl+C ends it."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self.heard()
            time.sleep(min(0.1, left))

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
                write_video(run, video, raw, keys, self.comments)
            else:
                video["status"] = store.WAITING
            self.store.save(run)

    def write_overview(self, run: dict) -> None:
        if run["kind"] != "playlist" or not any(v["status"] == store.SAVED for v in run["videos"].values()):
            return
        path = Path(run["folder"]) / render.OVERVIEW
        for attempt in range(3):
            try:
                store.write_file(path, render.overview_file(run))
                return
            except OSError as error:
                log.info("overview: %s", error)
                time.sleep(0.5 * attempt)
        self.ui.warn(f"The overview could not be updated. Close {render.OVERVIEW} if it is open, then run yt2md again.")

    def settle(self, run: dict, shared: text.SharedLines, *, everything: bool) -> bool:
        """Writes what is waiting. When the folder is the problem, asks what to do."""
        while True:
            try:
                self.write_ready(run, shared, everything=everything)
                if everything:
                    self.write_overview(run)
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
        shared = text.SharedLines(run.get("shared") or [])
        for video in run["videos"].values():
            if video["status"] in (store.SAVED, store.FETCHED) and (raw := self.store.load_raw(video["id"])):
                shared.add(describe(raw))
        run["finished"] = False
        self.store.save(run)

        pace = Pace(len(queue))
        code, missing, stuck, failures = OK, 0, False, deque(maxlen=SAME_FAILURES)
        self.ui.begin(run, len(queue), pace)
        try:
            i = 0
            while i < len(queue):
                if self.stop.pressed:
                    raise Interrupted
                video = queue[i]
                pace.start()
                fetched_before = self.store.load_raw(video["id"]) is not None
                result, reason = store.FAILED, None
                try:
                    raw = self.fetch(video)
                    result = store.FETCHED
                except Blocked:
                    if self.block_waited:
                        code = BLOCKED
                        break
                    self.block_waited = True
                    self.pause(BLOCK_WAIT, "youtube_refusing")
                    continue
                except Unavailable as error:
                    reason = error.reason
                    result = {"no_captions": store.LISTED, "live": store.LATER, "not_released": store.LATER,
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
                    said = text.comments(raw["comments"], self.comments)
                    video.update(title=raw["title"] or video.get("title"), reason=None, captions=raw["captions"]["kind"],
                                 source=raw["captions"]["source"], comments=len(said), replies=text.replies(said))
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

                failures.append(signature(self.last_problem) if result == store.FAILED and reason == "unknown" else None)
                if len(failures) == SAME_FAILURES and None not in failures and len(set(failures)) == 1:
                    code = BROKEN
                    break
                if i < len(queue) and not fetched_before:
                    self.ui.now(queue[i], "short pause, so YouTube stays friendly")
                    self.pause(random.uniform(*BETWEEN_VIDEOS))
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
            run["finished"] = code in (OK, INCOMPLETE) and not store.counts(run)["left"]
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
    taken = {render.OVERVIEW.lower(), *((v.get("file") or "").lower() for v in run["videos"].values())}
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


def write_video(run: dict, video: dict, raw: dict, shared: set[str], comments: int) -> None:
    content = render.video_file(raw, number=video["position"], playlist=run["title"] if run["kind"] == "playlist" else None,
                                shared=shared, comments=comments)
    folder = Path(run["folder"])
    try:
        folder.mkdir(parents=True, exist_ok=True)
        store.write_file(folder / video["file"], content)
    except OSError as error:
        raise unwritable(folder, error) from error
    video.update(status=store.SAVED, hash=store.fingerprint(content))


def move(run: dict, folder: Path) -> None:
    """To another folder: files are written there from saved data, the old ones stay."""
    run["folder"] = str(folder)
    for video in run["videos"].values():
        if video["status"] == store.SAVED:
            video["status"] = store.FETCHED
