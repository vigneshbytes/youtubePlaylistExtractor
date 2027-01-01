"""The complete test of yt2md on somebody's own Windows computer, with the real YouTube and the real SurfSense.
Started by full.ps1, which says how. Four parts, each a command of its own:

    prepare   looks for an earlier yt2md, keeps its data safe, removes it, installs the new one
    test      uses every feature, with real links, and in a new workspace of SurfSense
    closed    asks for SurfSense to be closed and opened again, tests what works then, and deletes that workspace
    finish    removes everything, looks for leftovers, writes the report

In SurfSense it changes nothing but the workspace it made itself, which it knows by number and by a random name.
Of the others it counts folders and sources, and compares a fingerprint before and after: numbers, places, sizes and
lengths. Their names and texts are not read."""

import collections
import contextlib
import hashlib
import itertools
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path

FOLDER = Path(os.environ["YT2MD_TEST_FOLDER"])  # everything of the test is in here
FILES, STATE, RECORD = FOLDER / "files", FOLDER / "state.json", FOLDER / "record.jsonl"
WINDOWS = os.name == "nt"
HOME = Path(os.environ["LOCALAPPDATA"]) / "yt2md" if WINDOWS else FOLDER / "home"
COMMAND = [str(HOME / "bin" / "yt2md.exe")] if WINDOWS else json.loads(os.environ["YT2MD_TEST_COMMAND"])
# How long YouTube may make us wait: once, and in "visit" and "daily" twice, to see whether the longer wait helps.
PATIENCE = float(os.environ.get("YT2MD_TEST_PATIENCE", 2460 if os.environ.get("YT2MD_TEST_ONLY") in ("visit", "daily") else 660))

NETWORKS = "https://www.youtube.com/playlist?list=PLZHQObOWTQDNU6R1_67000Dx_ZCJB-3pi"
LANGUAGES = "iv-5mZ_9CPY"  # an English lecture with captions in many languages, and none made by YouTube
MATHS = "F9BZ5JsnjYM"
FIRST = "aircAruvnKk"  # the first video of NETWORKS
# These have no video in common with each other, nor with the ones above. A video that was saved before is not asked for again, and shows nothing.
ALGEBRA = "https://www.youtube.com/playlist?list=PLZHQObOWTQDPD3MizzM2xVFitgF8hE_ab"  # 16 videos
CALCULUS = ("WUvTyaaNkzM", "9vKqVkMQHKk", "S0_qX4VJhMQ", "m2MIpDrF7Es")
NEW = "YG15m2VwSjA"

LINKS = f"""Hi, my notes. Lectures: {NETWORKS}, and [this one](https://youtu.be/{MATHS}).
A short: https://www.youtube.com/shorts/{FIRST} and on the phone <https://m.youtube.com/watch?v={LANGUAGES}&t=30s>.
Cut off: https://youtu.be/F9BZ5Js. Gone: https://www.youtube.com/watch?v=aaaaaaaaaaa and https://www.youtube.com/playlist?list=PLzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz
Wrong kind: https://vimeo.com/76979871 https://www.youtube.com/@3blue1brown https://www.youtube.com/results?search_query=maths
https://www.youtube.com/playlist?list=WL https://www.youtube.com/playlist?list=RDaircAruvnKk https://www.youtube.com/clip/Ugkxabc
I like youtube videos."""
EXPECTED = ["works"] * 4 + ["cut_off", "not_there", "not_there", "not_youtube", "channel", "search", "needs_sign_in", "mix", "clip"]


class NotSeen(Exception):
    """Nothing is wrong with yt2md, but this could not be tried."""


# --- what is kept between the parts -------------------------------------------------------

def state(**new) -> dict:
    known = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    if new:
        known |= new
        STATE.write_text(json.dumps(known, ensure_ascii=False), encoding="utf-8")
    return known


def masked(said) -> str:
    said = str(said)
    for private in (str(Path.home()), str(Path.home()).replace("\\", "\\\\"), Path.home().as_posix(), os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", "")):
        if len(private) > 2:
            said = re.sub(re.escape(private), "~", said, flags=re.I)
    return said


def attempt(group: str, name: str, work, *, needs: str = "") -> None:
    """One thing to try. `needs` names a reason in the state that makes it pointless."""
    result, notes, begun, ran = "PASS", [], time.time(), len(Ran.all)
    if needs and state().get(needs):
        result, notes = "SKIPPED", [state()[needs]]
    else:
        print(f"...      {name}", flush=True)
        try:
            work(notes.append)
        except NotSeen as why:
            result = "NOT SEEN"
            notes.append(str(why))
        except Exception as error:
            result = "FAIL"
            at = [t for t in traceback.extract_tb(error.__traceback__) if t.filename == __file__][-1]
            notes.append(f"{type(error).__name__}: {error}"[:1500] + f"   [full.py, line {at.lineno}: {at.line}]")
    said = {"result": result, "group": group, "name": name, "seconds": round(time.time() - begun, 1), "notes": [masked(n) for n in notes], "commands": [masked(c) for c in Ran.all[ran:]]}
    with open(RECORD, "a", encoding="utf-8") as record:
        record.write(json.dumps(said, ensure_ascii=False) + "\n")
    print(f"{result:<8} {name}  ({said['seconds']:.0f} s)", *(f"\n         {n}" for n in said["notes"]), flush=True)


# --- running yt2md ------------------------------------------------------------------------

def surroundings(**more) -> dict[str, str]:
    if WINDOWS:
        from pc import new_terminal
        return {**new_terminal(), **more}
    return {**os.environ, "YT2MD_HOME": str(HOME), **more}


class Ran:
    all: list[str] = []

    def __init__(self, arguments, code, out, err, seconds):
        self.code, self.out, self.err, self.seconds = code, out, err, seconds
        shown = " ".join(f'"{a}"' if re.search(r"[\s&?{}]", a) else a for a in arguments)
        Ran.all.append(f"yt2md {shown[:300]}   -> code {code}, {seconds:.1f} s")

    @property
    def events(self) -> list[dict]:
        return [json.loads(line) for line in self.out.splitlines() if line.startswith("{")]

    def event(self, name: str) -> list[dict]:
        return [e for e in self.events if e["event"] == name]

    def is_code(self, *wanted: int) -> "Ran":
        assert self.code in wanted, f"exit code {self.code} instead of {wanted[0]}. It said: {(self.out + self.err)[-900:]}"
        return self


def yt2md(*arguments, timeout: float = 300, given: str | None = None, **more) -> Ran:
    arguments, begun = [str(a) for a in arguments], time.time()
    done = subprocess.run([*COMMAND, *arguments], capture_output=True, timeout=timeout, env=surroundings(**more), cwd=FILES, input=given and given.encode("utf-8"),
                          **({} if given else {"stdin": subprocess.DEVNULL}))
    return Ran(arguments, done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace"), time.time() - begun)


def stop(process: subprocess.Popen) -> None:
    if WINDOWS:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        process.kill()
    process.wait(30)


def save(*arguments, watch=None, timeout: float = 1500) -> Ran:
    """A run that asks YouTube. `watch` sees each line as it comes, and may return "stop" to pull the plug.
    One refusal is waited for; after another one, YouTube is left alone for the rest of the test."""
    arguments, begun, out = [*map(str, arguments), "--yes", "--json"], time.time(), []
    errors = open(FOLDER / "errors.txt", "w+b")
    process = subprocess.Popen([*COMMAND, *arguments], stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL, env=surroundings(), cwd=FILES)
    code, refused, resting = None, False, None

    def rested() -> None:
        nonlocal resting
        if resting:
            state(waited=round(state().get("waited", 0) + time.time() - resting))
            resting = None
    for line in process.stdout:
        line = line.decode("utf-8", "replace")
        out.append(line)
        event = json.loads(line) if line.startswith("{") else {}
        if event.get("event") != "alive":
            rested()
        if event.get("event") == "wait" and event["reason"] == "youtube_refusing":
            state(refusals=state().get("refusals", 0) + 1)
            if state().get("waited", 0) + event["seconds"] > PATIENCE:
                refused = True
                stop(process)
                break
            resting = time.time()
            print(f"         YouTube refuses. yt2md waits {event['seconds'] / 60:.0f} minutes by itself, and so does this test.", flush=True)
        if watch and watch(event) == "stop" or time.time() - begun > timeout:
            stop(process)
            code = "stopped by the test"
            break
    rested()
    code = code if code is not None else process.wait(60)
    errors.seek(0)
    done = Ran(arguments, code, "".join(out), errors.read().decode("utf-8", "replace"), time.time() - begun)
    errors.close()
    if refused or done.code == 4:
        state(youtube="YouTube refused this connection again, so it is left alone.")
        raise NotSeen(f"YouTube refused. {len(done.event('video'))} videos were done before it.")
    return done


def about(file: Path) -> dict:
    """What a file made from a real video holds. Fails when something is not as the README promises."""
    said = file.read_text(encoding="utf-8")
    lines, body = said.splitlines(), re.split(r"\n## (?:Description|Video details)\n", said)[0]
    twins = str.maketrans('<>:"/\\|?*', "＜＞：＂⧸⧹｜？＊")
    assert lines[0].startswith("# ") and re.sub(r" \(\d+\)$", "", file.stem)[:60] == lines[0][2:].translate(twins)[:60], f"{file.name} does not have the title of the video"
    assert re.fullmatch(r"Source: https://www\.youtube\.com/watch\?v=[\w-]{11}", lines[4]), f"no link in line 5: {lines[:6]}"
    assert "comments (" not in said and "in the playlist" not in lines[2] and not re.search(r"^\W*\d+:\d\d", body, re.M), "comments, playlist data or times are in the file"
    captions = re.search(r"^- Captions: (.*), (.*)$", said, re.M)
    found = {"words": len(body.split()), "chapters": body.count("\n## "), "language": captions[1], "captions": captions[2], "date": "- Uploaded: " in said, "length": "- Length: " in said}
    assert found["words"] > 100 and found["date"] and found["length"], found
    return found


def describe(file: Path) -> str:
    a = about(file)
    return f"{file.name}: {a['words']} words, {a['chapters']} chapters, captions {a['language']}, {a['captions']}"


# --- test: links, saving, files ---------------------------------------------------------------

def test_basics() -> None:
    def guide(note):
        done = yt2md("guide").is_code(0)
        assert "instructions for an AI assistant" in done.out and len(done.out) > 5000
        assert "surfsense" in yt2md("--help").is_code(0).out
        note(yt2md("--version").is_code(0).out.strip())
    attempt("The tool", "The guide, the help and the version", guide)

    def doctor(note):
        told = yt2md("doctor", "--json").is_code(0).events[0]
        assert told["ok"], told
        note(json.dumps({**told["system"], **told["parts"]}))
    attempt("The tool", "The self-check", doctor)

    def mistakes(note):
        for arguments, code, kind in ((["nonsense"], 2, "not_a_link"), (["status", "--to", "x"], 2, "input"), (["surfsense", "dance"], 2, "input"), (["resume", "r99"], 2, "input"),
                                      (["move", "nothing like this", "--to", "x"], 2, "not_found"), (["organize", "{broken"], 2, "bad_plan"), (["--limit", "0", NETWORKS], 2, "input")):
            error = yt2md(*arguments, "--json").is_code(code).event("error")[0]
            assert error["kind"] == kind and len(error["message"]) > 20, (arguments, error)
        note("7 mistakes, each with the right code, kind and explanation")
    attempt("The tool", "Mistakes are explained, not crashed on", mistakes)


def test_links() -> None:
    (FILES / "notes.txt").write_bytes(b"\xef\xbb\xbf" + LINKS.replace("\n", "\r\n").encode("utf-8"))  # as Notepad saves it

    def real(note):
        done = yt2md("check", "--file", "notes.txt", "--json").is_code(3)
        found = done.event("link")
        if any(f["kind"] == "not_checked" for f in found):
            raise NotSeen("YouTube's preview service did not answer: " + found[0]["message"])
        for f in found:
            note(f"{f['state']:<7} {f['kind'] or f['what']:<14} {f['text'][:75]}" + (f"  = {f['title'][:60]}" if f["title"] else ""))
        assert [f["kind"] or f["state"] for f in found] == EXPECTED
        steps = done.event("checked")[0]["next"]
        assert steps[0]["run"].count("https://") == 4 and "ALL videos" in steps[0]["why"] and steps[1]["run"].endswith("--limit N"), steps
    attempt("Links", "13 real links in a messy text: which work, which do not, and why", real)

    def ways(note):
        assert [e["state"] for e in yt2md("check", "-", "--json", given=f"piped https://youtu.be/{MATHS}").is_code(0, 3).event("link")] in (["works"], ["unsure"])
        assert yt2md("check", LINKS, "--offline", "--json").is_code(3).event("checked")[0]["broken"] == 7
        assert yt2md("check", "no link in here", "--json").is_code(2).event("error")[0]["kind"] == "no_links"
        note("typed, piped and from a file; also without asking YouTube")
    attempt("Links", "The other ways to give a text", ways)


def test_saving() -> None:
    def one(note):
        save(f"https://youtu.be/{LANGUAGES}", "--out", FILES, "--folder", "Videos/One: a test").is_code(0)
        file = next((FILES / "Videos" / "One： a test").glob("*.md"))
        note(describe(file))
        assert about(file)["language"] == "English", "the wrong language was chosen"
    attempt("YouTube", "One video, into folders of our own, with captions in the spoken language", one, needs="youtube")

    def language(note):
        save(f"https://youtu.be/{LANGUAGES}", "--out", FILES, "--folder", "Videos/Arabic", "--lang", "ar").is_code(0)
        file = next((FILES / "Videos/Arabic").glob("*.md"))
        note(describe(file))
        assert about(file)["language"] == "Arabic" and len(list((FILES / "Videos" / "One： a test").glob("*.md"))) == 1
        both = {f["language"]: Path(f["file"]).is_file() for f in yt2md("files", "--json").event("file") if f["video"] == LANGUAGES}
        assert both == {"English": True, "Arabic": True}, both
    attempt("YouTube", "The same video again in another language", language, needs="youtube")

    def interrupted(note):
        seen = {}

        def watch(event):
            if event.get("event") == "video" and event["done"] == 1:
                now = yt2md("status", "--json").event("now")[0]
                seen["now"] = {k: now.get(k) for k in ("doing", "done", "to_do", "seconds_left")}
                seen["second"] = [(e["event"], e.get("place")) for e in yt2md(f"https://youtu.be/{MATHS}", "--out", FILES, "--yes", "--json").is_code(0).events]
                seen["others"] = [yt2md("files", "--json").code for _ in range(25)]
                seen["log"] = len(list((HOME / "logs").glob("run-*.log")))
            return "stop" if event.get("event") == "video" and event["done"] == 2 else None
        manners = json.loads((HOME / "youtube.json").read_text(encoding="utf-8"))
        note(f"the video before this was asked for {time.time() - manners['last']:.0f} s ago, so yt2md first keeps its distance")
        done = save(NETWORKS, "--limit", "4", "--out", FILES, "--folder", "Courses/Neural networks", watch=watch)
        assert done.code == "stopped by the test", done.out[-500:]
        note(f"while it ran, status said {json.dumps(seen['now'])}, and a second yt2md joined it: {seen['second']}")
        assert seen["now"]["doing"] and seen["now"]["to_do"] == 4 and seen["second"] == [("joined", 1)]
        assert set(seen["others"]) == {0} and seen["log"], f"25 other commands while it ran: {seen}"
        note("25 other commands worked while it ran, and its log is still there")
        assert yt2md("status", "--json").event("now")[0]["doing"] is None, "a stopped run still counts as running"
        number = next(r for r in yt2md("status", "--json").event("run") if r["title"] == "Neural networks")
        done = save("resume", number["run"], "--limit", "2").is_code(0)
        files = sorted((FILES / "Courses/Neural networks").glob("*"))
        note(f"after it was killed at the second video, resume got {len(done.event('video'))} more in {done.seconds:.0f} s, with the one that had joined")
        assert MATHS in [f["video"] for f in yt2md("files", "--json").event("file")] and not list((HOME / "runs").glob("*.job")), "the link that had joined was forgotten"
        for file in files:
            note(describe(file))
        assert 4 <= len(files) <= 6 and all(f.suffix == ".md" for f in files), [f.name for f in files]  # a video or two may finish while the 25 commands run
        assert all(v["seconds_left"] >= 0 and v["percent"] for v in done.event("video")) and done.event("end")[0]["next"]
    attempt("YouTube", "A playlist into nested folders: watched, killed in the middle, continued", interrupted, needs="youtube")

    def mixed(note):
        done = save(f"Get https://youtu.be/{MATHS} and https://www.youtube.com/watch?v=aaaaaaaaaaa and https://vimeo.com/1", "--out", FILES, "--folder", "Videos").is_code(3)
        note(f"links: {[(e['state'], e['kind']) for e in done.event('link')]}")
        note(describe(next((FILES / "Videos").glob("*.md"))))
    attempt("YouTube", "Several links at once: the broken ones are left out and named", mixed, needs="youtube")

    def impossible(note):
        both = yt2md(f"https://www.youtube.com/watch?v={FIRST}&list={NETWORKS.split('=')[1]}", "--yes", "--json").is_code(2).event("error")[0]
        gone = save("https://www.youtube.com/playlist?list=PLzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz").is_code(2).event("error")[0]
        note(f"both in one link: {both['message']}")
        note(f"no such playlist: {gone['message']}")
        many = yt2md("https://www.youtube.com/@3blue1brown", "--yes", "--json").is_code(2).event("error")[0]
        assert many["kind"] == "channel"
    attempt("YouTube", "Links that cannot be saved", impossible, needs="youtube")

    def automatic(note):
        if not WINDOWS:
            raise NotSeen("only with the installed tool")
        done = subprocess.run([HOME / "tools/yt2md/Scripts/python.exe", "-X", "utf8", Path(__file__).with_name("captions.py"), FOLDER / "cache"], capture_output=True, encoding="utf-8", errors="replace", timeout=600)
        if "Blocked" in done.stderr:
            state(youtube="YouTube refused this connection again, so it is left alone.")
            raise NotSeen("YouTube refused.")
        note(done.stdout.strip())
        assert done.returncode == 0, done.stderr[-900:]
    attempt("YouTube", "Automatic captions, and the backup tool", automatic, needs="youtube")


def guest() -> str | None:
    """A fingerprint of who yt2md is to YouTube. The number itself is not shown."""
    with contextlib.suppress(OSError):
        if found := re.search(r"\tVISITOR_INFO1_LIVE\t(\S+)", (HOME / "cache/guest.txt").read_text(encoding="utf-8")):
            return hashlib.sha256(found[1].encode()).hexdigest()[:8]
    return None


def asked() -> list[tuple[float, str]]:
    """Each time YouTube was really asked for a video, and when. From yt2md's own logs: what it says about itself could be from a video it had already."""
    found = []
    for file in (HOME / "logs").glob("run-*.log"):
        for when, more, video in re.findall(r"^(\S+ \S+),(\d+) yt-dlp: \[youtube\] Extracting URL: \S+v=([\w-]{11})", file.read_text(encoding="utf-8", errors="replace"), re.M):
            found.append((time.mktime(time.strptime(when, "%Y-%m-%d %H:%M:%S")) + int(more) / 1000, video))
    return sorted(found)


def refusals(done: Ran) -> list[int]:
    return [w["seconds"] // 60 for w in done.event("wait") if w["reason"] == "youtube_refusing"]


def test_visit() -> None:
    """YouTube as in daily use: a look at the links, some single videos in commands of their own, and a playlist in one go."""
    def checking(note):
        found = yt2md("check", f"My lectures: {ALGEBRA} and https://youtu.be/{MATHS}", "--json").is_code(0, 3)
        note(f"checked: {[(e['state'], e['kind']) for e in found.event('link')]} in {found.seconds:.0f} s")
    attempt("YouTube", "Looking at two links before saving", checking)

    def single(note, video):
        before, known = guest(), len(asked())
        done = save(f"https://youtu.be/{video}", "--out", FILES, "--folder", "Single")
        now = [v for _, v in asked()[known:]]
        note(f"{video}: YouTube was asked {now.count(video)} times, {done.event('video')[0]['result']}, captions {done.event('video')[0].get('language')}, spoken {done.event('video')[0].get('spoken')}, refused {len(refusals(done))} times, {done.seconds:.0f} s, guest {before} -> {guest()}")
        assert video in now, "YouTube was not asked for this video, so this shows nothing"
        done.is_code(0)
        assert guest(), "nothing was written down about the guest"
        assert before in (None, guest()) or len(refusals(done)) > 1, "it did not stay the same guest"  # another one only after two refusals in a row

    def first(note):
        single(note, CALCULUS[0])
    attempt("YouTube", "The first video, by a guest who has not saved any yet", first, needs="youtube")

    def back(note):
        for video in CALCULUS[1:]:
            single(note, video)
    attempt("YouTube", "Three more videos, each by a command of its own: the guest comes back", back, needs="youtube")

    def playlist(note):
        known, before, seen, waits = len(asked()), guest(), {}, []

        def watch(event):
            if event.get("event") == "video" and event["done"] == 3:
                seen["joined"] = [(e["event"], e.get("place")) for e in yt2md(f"https://youtu.be/{MATHS}", "--out", FILES, "--folder", "Joined", "--yes", "--json").is_code(0).events]
            return "stop" if event.get("event") == "video" and event["done"] == 8 else None
        done = save(ALGEBRA, "--out", FILES, "--folder", "Algebra", watch=watch, timeout=9000)
        waits += refusals(done)
        assert done.code == "stopped by the test" and seen["joined"] == [("joined", 1)], (done.code, seen, done.out[-600:])
        status = yt2md("status", "--json")
        assert status.event("now")[0]["doing"] is None and status.event("status")[0]["in_line"] == 1, status.out[-600:]
        note(f"a link joined at the third video, and yt2md was killed at the eighth, after {done.seconds:.0f} s. The link was still in line")
        done = save("resume", timeout=9000)
        waits += refusals(done)
        now = [v for _, v in asked()[known:]]
        note(f"after resume: YouTube was asked {len(now)} times for {len(set(now))} different videos, refused {len(waits)} times, waits in minutes: {waits}, guest {before} -> {guest()}")
        done.is_code(0)
        note(f"captions and speakers: {dict(collections.Counter((v.get('language'), v.get('spoken')) for v in done.event('video')))}")
        assert len(set(now)) == 17 and MATHS in now, "not every video was asked for"
        assert waits or len(now) <= 18, f"some were asked for twice: {sorted(v for v in set(now) if now.count(v) > 1)}"  # one may have been cut off
        assert waits or guest() == before, "it did not stay the same guest"
        assert len(list((FILES / "Algebra").glob("*.md"))) == 16 and len(list((FILES / "Joined").glob("*.md"))) == 1 and not list((HOME / "runs").glob("*.job"))
        for file in (*sorted((FILES / "Algebra").glob("*.md")), *(FILES / "Joined").glob("*.md")):
            about(file)
        note("17 files are there, each with its title, link, text and details. The last one: " + describe(next((FILES / "Joined").glob("*.md"))))
    attempt("YouTube", "A playlist of 16 in one go: a link joins, the plug is pulled, and it goes on", playlist, needs="youtube")


def test_numbers() -> None:
    def numbers(note):
        times = asked()
        if len(times) < 2:
            raise NotSeen(f"YouTube was asked for {len(times)} videos only")
        gaps = sorted(b - a for (a, _), (b, _) in itertools.pairwise(times))
        said = "\n".join(file.read_text(encoding="utf-8", errors="replace") for file in sorted((HOME / "logs").glob("run-*.log"), key=lambda f: f.stat().st_mtime))
        note(f"YouTube was asked {len(times)} times for {len({v for _, v in times})} different videos, from {time.strftime('%H:%M:%S', time.localtime(times[0][0]))} to {time.strftime('%H:%M:%S', time.localtime(times[-1][0]))}")
        note(f"from one to the next: {gaps[0]:.0f} to {gaps[-1]:.0f} s, in the middle {gaps[len(gaps) // 2]:.0f} s")
        stops = re.findall(r"^(\S+ \S+),\d+ refused at (\S+): (.{0,110})", said, re.M)
        for when, video, words in stops:
            at = time.mktime(time.strptime(when, "%Y-%m-%d %H:%M:%S")) + 1
            note(f"refused at {when[11:]}, at request {sum(t <= at for t, _ in times)}, {video} {words}")
        if not stops:
            note("never refused")
        note(f"youtube.json in the end: {(HOME / 'youtube.json').read_text(encoding='utf-8')}, guest {guest()}")
    attempt("YouTube", "All of it in numbers", numbers)


def samples(name: str = "Samples") -> Path:
    """Files of our own, so folders and SurfSense can be tested whatever YouTube does."""
    folder = FILES / name
    if not folder.exists():
        (folder / "Week 1" / "Extra").mkdir(parents=True)
        for name, said in {"Plants.md": "# How plants make food\n\nA plant needs light, water and air. The work happens in the leaf, in tiny green parts called chloroplasts.",
                           "Week 1/गणित का परिचय.md": "# गणित का परिचय\n\nगणित संख्याओं और आकृतियों का अध्ययन है। यह विज्ञान की भाषा है।",
                           "Week 1/Extra/What is a set？ ｜ Part 1 & 2.md": "# What is a set? | Part 1 & 2\n\nA set holds things, such as numbers. The empty set holds nothing at all."}.items():
            (folder / name).write_text(said + "\n", encoding="utf-8")
    return folder


def test_files() -> None:
    folder = samples()

    def moving(note):
        done = yt2md("move", folder / "Plants.md", "--to", "Biology/Leaves: basics", "--json").is_code(0)
        file = Path(done.event("file")[0]["file"])
        assert file == folder / "Biology" / "Leaves： basics" / "Plants.md" and file.is_file(), file
        plan = FILES / "plan.json"
        plan.write_text(json.dumps({"All/Hindi": [str(folder / "Week 1/गणित का परिचय.md")], "All/Leaves": [str(file)]}, ensure_ascii=False), encoding="utf-8-sig")
        done = yt2md("organize", "plan.json", "--out", FILES / "Sorted", "--json").is_code(0)
        assert done.event("organized")[0]["empty"] == [str(file.parent)], done.event("organized")
        assert (FILES / "Sorted/All/Hindi/गणित का परिचय.md").is_file() and (FILES / "Sorted/All/Leaves/Plants.md").is_file()
        plan.write_text(json.dumps({"Other": [str(FILES / "Sorted/All/Leaves/Plants.md"), "no such thing"]}), encoding="utf-8")
        wrong = yt2md("organize", "plan.json", "--json").is_code(2).event("error")[0]
        assert "Nothing was moved" in wrong["message"] and (FILES / "Sorted/All/Leaves/Plants.md").is_file()
        note("one by one and with a plan, with Hindi names and a colon; a plan with a mistake changed nothing")
    attempt("Folders", "Filing files in nested folders", moving)

    def whole(note):
        samples("Whole")
        yt2md("move", FILES / "Whole/Week 1", "--to", "Archive/2025", "--json").is_code(0)
        assert (FILES / "Whole/Archive/2025/Week 1/Extra/What is a set？ ｜ Part 1 & 2.md").is_file() and not (FILES / "Whole/Week 1").exists()
        yt2md("rename", FILES / "Whole/Archive", "Old: things", "--json").is_code(0)
        assert (FILES / "Whole/Old： things/2025/Week 1/गणित का परिचय.md").is_file()
        assert yt2md("rename", FILES / "Whole/Old： things", "a/b", "--json").is_code(2).event("error")[0]["kind"] == "input"
        note("a folder was moved with the folders in it, and renamed")
    attempt("Folders", "Moving and renaming whole folders", whole)

    def known(note):
        listed = {f["video"]: f for f in yt2md("files", "--json").is_code(0).event("file")}
        if FIRST not in listed:
            raise NotSeen("no video of the playlist was saved")
        yt2md("move", FIRST, "--to", "Week 1/First", "--json").is_code(0)
        after = {f["video"]: f for f in yt2md("files", "--json").event("file")}
        assert Path(after[FIRST]["file"]).parent == FILES / "Courses/Neural networks/Week 1/First", after[FIRST]
        note(f"{len(after)} saved files are known; the moved one is found in its new folder")
        assert Path(after[FIRST]["file"]).is_relative_to(FILES)
        Path(after[FIRST]["file"]).unlink()
        yt2md("rebuild", FILES / "Courses/Neural networks", "--yes").is_code(0)
        assert Path(after[FIRST]["file"]).is_file(), "rebuild did not bring the deleted file back"
        note("a file deleted by hand came back from saved data, in the right folder, without YouTube")
    attempt("Folders", "What was saved stays known after moving, and can be made again", known)

    def remembering(note):
        yt2md("remember", "study", FILES / "Study", "--json").is_code(0)
        yt2md("move", FILES / "Sorted/All/Leaves/Plants.md", "--to", "study/2026", "--json").is_code(0)
        assert (FILES / "Study/2026/Plants.md").is_file()
        assert "study" in [e["name"] for e in yt2md("remember", "--json").event("remembered")]
        yt2md("forget", "study").is_code(0)
        assert yt2md("remember", "--json").event("remember")[0]["count"] == 0
        note("a name was remembered, used with a folder in it, and forgotten")
    attempt("Folders", "Remembering a folder by a name", remembering)


# --- test: SurfSense -----------------------------------------------------------------------------

def surfsense_address() -> str | None:
    place = state().get("surfsense")
    try:
        address = (Path(place or Path.home() / ".surfsense") / "api-url").read_text(encoding="utf-8").strip()
        ask("GET", "/health", address=address)
        return address
    except Exception:
        return None


def ask(method: str, path: str, body: dict | None = None, *, address: str | None = None):
    """SurfSense's own service, only for the workspace of this test and to list the others."""
    address = address or surfsense_address()
    assert address and re.match(r"http://(127\.0\.0\.1|localhost):\d+$", address), "SurfSense is not open"
    request = urllib.request.Request(address + path, data=json.dumps(body).encode() if body else None, method=method, headers={"Content-Type": "application/json"} if body else {})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=60) as answer:
        said = answer.read()
        return json.loads(said) if said else None


def others() -> dict:
    """A fingerprint of every workspace but ours: how much is in it, and whether anything changed."""
    from_status = yt2md("surfsense", "--json").is_code(0).event("surfsense")[0]
    data, mine, result = Path(from_status["folder"]) / "surfsense.db", (state().get("workspace") or {}).get("id"), {}
    beside = data.with_name("surfsense.db-wal")
    closed = not surfsense_address() and (not beside.exists() or not beside.stat().st_size)
    db = sqlite3.connect(f"{data.as_uri()}?mode=ro{'&immutable=1' if closed else ''}", uri=True)
    for (number,) in db.execute("SELECT id FROM workspaces ORDER BY id").fetchall():
        if number != mine:
            folders = db.execute("SELECT id, parent_id, length(name) FROM folders WHERE workspace_id = ? AND state IN ('ready', 'placeholder') ORDER BY id", (number,)).fetchall()
            sources = db.execute("SELECT id, length(title), folder_id, dedup_key, length(content) FROM documents WHERE workspace_id = ? ORDER BY id", (number,)).fetchall()
            result[str(number)] = {"folders": len(folders), "sources": len(sources), "print": hashlib.sha256(repr((folders, sources)).encode()).hexdigest()[:16]}
    db.close()
    return result


def test_surfsense() -> None:
    def found(note):
        told = yt2md("surfsense", "--json")
        if told.code == 5:
            state(no_surfsense="SurfSense's data folder was not found.")
            raise NotSeen(told.event("error")[0]["message"])
        told = told.is_code(0).event("surfsense")[0]
        state(surfsense=str(_fixed(Path(told["folder"]))))
        note(f"found without being told: {told['folder']}, open: {told['open']}, reads the {told['reads']}")
        assert told["reads"] == "database", "the database of this version of SurfSense cannot be read"
        note(f"{len(told['workspaces'])} workspaces, with {sum(w['sources'] for w in told['workspaces'])} sources in {sum(w['folders'] for w in told['workspaces'])} folders")
        assert "Your data > Open folder" in yt2md("surfsense", "find").is_code(0).out
        inside = next((p for w in told["workspaces"] for p in (Path(w["path"]) / "agent/text", Path(w["path"]) / "agent", Path(w["path"])) if p.is_dir()), None)
        if inside:
            kept = yt2md("remember", "surfsense", inside, "--json").is_code(0).event("remembered")[0]
            assert kept["workspace_in_path"] and Path(kept["value"]) == Path(state()["surfsense"]), kept
            yt2md("forget", "surfsense").is_code(0)
            note(f"also found from a folder deep inside: ...{str(inside)[len(told['folder']):]}")
    attempt("SurfSense", "Finding it, and reading its database", found)
    if state().get("surfsense") and not surfsense_address():
        print("\n>>> PLEASE OPEN SURFSENSE NOW, and leave it open. Waiting up to 5 minutes. <<<\n", flush=True)
        end = time.time() + 300
        while not surfsense_address() and time.time() < end:
            time.sleep(1)
        if not surfsense_address():
            state(surfsense_closed="SurfSense was not opened.")

    def workspace(note):
        name = f"yt2md test {secrets.token_hex(3)}"
        made = yt2md("surfsense", "workspace", name, "--json").is_code(0).event("workspace")[0]
        assert made["result"] == "made" and made["name"] == name, made
        state(workspace={"id": made["id"], "name": name})
        state(others=others())
        note(f'the test made its own workspace, "{name}", number {made["id"]}. Fingerprints of {len(state()["others"])} others were taken')
        yt2md("remember", "workspace", name, "--json").is_code(0)
        assert yt2md("surfsense", "tree", "--json").is_code(0).event("tree")[0] | {"next": 0} == {"event": "tree", "workspace": made["id"], "name": name, "folders": 0, "sources": 0, "next": 0}
        assert yt2md("surfsense", "workspace", name.upper(), "--json").is_code(0).event("workspace")[0] | {"next": 0} == {**made, "result": "already_there", "restart_to_see_it": False, "next": 0}
        assert yt2md("remember", "--json").event("remembered")[0]["workspace_name"] == name
    needs = "no_surfsense" if state().get("no_surfsense") else "surfsense_closed"
    attempt("SurfSense", "Making a workspace, only for this test, and remembering it", workspace, needs=needs)
    if not state().get(needs) and not state().get("workspace"):
        state(surfsense_closed="The test workspace could not be made.")

    def folders(note):
        done = yt2md("surfsense", "mkdir", "Course/Week 1/गणित: भाग १", "course/WEEK 2", "--json").is_code(0)
        assert done.event("mkdir")[0]["folders_made"] == 4 and {f["result"] for f in done.event("folder")} == {"made"}, done.out
        deep = yt2md("surfsense", "mkdir", "1/2/3/4/5/6/7/8/9", "--json").is_code(2).event("error")[0]
        assert deep["kind"] == "too_deep"
        note("folders in folders, Hindi, capitals that make no difference, and the limit of 8 levels")
    attempt("SurfSense", "Making nested folders", folders, needs=needs)

    def adding(note):
        done = yt2md("surfsense", "add", samples("For SurfSense"), "--to", "Samples", "--wait", "--json", timeout=1200)
        states = [(r["status"], r["error"]) for r in done.event("read")]
        note(f"SurfSense read {len(states)} files in {done.seconds:.0f} s: {states}")
        done.is_code(0)
        assert done.event("added")[0]["added"] == 3 and {s for s, _ in states} == {"ready"}
        again = yt2md("surfsense", "add", samples("For SurfSense"), "--to", "samples", "--json").is_code(0)
        assert {s["result"] for s in again.event("source")} == {"already_there"}
        one = next(samples("For SurfSense").rglob("*.md"))
        elsewhere = yt2md("surfsense", "add", one, "--to", "Somewhere else", "--json").is_code(3).event("source")[0]
        assert elsewhere["result"] == "elsewhere", elsewhere
        note("a folder went in with the folders in it; a second time nothing was added twice, not even into another folder")
        (FILES / "strange.xyz").write_text("x")
        refused = yt2md("surfsense", "add", FILES / "strange.xyz", "--json").is_code(3).event("source")[0]
        note(f"a file it cannot read was refused: {refused.get('message')}")
        assert refused["result"] == "refused"
    attempt("SurfSense", "Adding a folder, waiting until it is read, and no duplicates", adding, needs=needs)

    def rearranging(note):
        def paths():
            return {f["path"] for f in yt2md("surfsense", "tree", "--json").event("folder")}
        yt2md("surfsense", "add", samples("For SurfSense") / "Plants.md", "--to", "Messy/Things/Deep", "--again", "--json").is_code(0)
        yt2md("surfsense", "move", "Messy/Things", "--to", "Tidy/2026", "--json").is_code(0)
        yt2md("surfsense", "rename", "tidy/2026/things", "Biology: leaves", "--json").is_code(0)
        assert "Tidy/2026/Biology: leaves/Deep" in paths() and "Messy/Things" not in paths(), paths()
        before = paths()
        for wrong, kind in ((["move", "Tidy", "--to", "Tidy/2026"], "into_itself"), (["rename", "Tidy", "messy"], "name_taken"), (["move", "Tidy/2025", "--to", "New"], "not_found")):
            error = yt2md("surfsense", *wrong, "--json").is_code(2).event("error")[0]
            assert error["kind"] == kind and "Nothing was changed" in error["message"], error
        assert paths() == before
        note("a folder was moved with a source in it, and renamed; three mistakes changed nothing")
    attempt("SurfSense", "Rearranging: moving and renaming whole folders", rearranging, needs=needs)

    def hindi(note):
        if not WINDOWS:
            raise NotSeen("only on Windows")
        out = FILES / "titles.txt"
        said = subprocess.run(["powershell", "-NoProfile", "-Command", f"$lines = & '{COMMAND[0]}' surfsense tree --json; "
                               f"[IO.File]::WriteAllText('{out}', (($lines | ForEach-Object {{ ($_ | ConvertFrom-Json).title }}) -join \"`n\"))"], capture_output=True, env=surroundings(), timeout=60)
        titles = out.read_text(encoding="utf-8").split("\n") if out.exists() else said.stderr
        assert "गणित का परिचय.md" in titles and "What is a set？ ｜ Part 1 & 2.md" in titles, titles
        plain = FILES / "tree.txt"
        caught = subprocess.run(["powershell", "-NoProfile", "-Command", f"& '{COMMAND[0]}' surfsense tree --write '{plain}'"], capture_output=True, env=surroundings(), timeout=60)
        assert caught.returncode == 0 and "गणित का परिचय.md" in plain.read_text(encoding="utf-8-sig"), caught
        note("a normal Windows PowerShell reads Hindi and special signs without breaking them, with --json and with --write")
    attempt("SurfSense", "Hindi titles in a normal PowerShell", hindi, needs=needs)

    def looking(note):
        tree = yt2md("surfsense", "tree", "--json").is_code(0)
        there = {s["title"]: s for s in tree.event("source")}
        title = "What is a set？ ｜ Part 1 & 2.md"
        assert title in there and Path(there[title]["file"]).is_file(), list(there)
        nothing = yt2md("surfsense", "search", "What does chloroplasts eat?", "--json").is_code(3).event("search")[0]
        assert nothing["words"]["chloroplasts"] and "search" in nothing["next"][0]["run"], nothing
        assert yt2md("surfsense", "search", "holds nothing at all", "--phrase", "--json").is_code(0).event("hit")
        for words, extra, hits in (("empty NUMBERS", [], 1), ('"holds nothing"', [], 1), ("नothing like this", [], 0), ("empty", ["--folder", "Course"], 0), ("empty", ["--folder", "samples"], 1), ("गणित विज्ञान", [], 1)):
            found = yt2md("surfsense", "search", words, *extra, "--json").is_code(0 if hits else 3).event("hit")
            assert len(found) == hits, (words, extra, found)
        hits = yt2md("surfsense", "search", "all", "--folder", "samples", "--json").is_code(0).event("hit")  # "nothing at all", and "called"
        assert [(h["title"], h["inside"]) for h in hits] == [(title, {}), ("Plants.md", {"all": "called"})], hits
        text = yt2md("surfsense", "read", there[title]["id"], "--json").is_code(0).event("text")[0]["text"]
        assert "The empty set holds nothing at all." in text
        note(f"tree: {len(there)} sources; search by words, by phrase and by folder, whole words before letters inside other words; the text of a source")
    attempt("SurfSense", "Looking: tree, search, read", looking, needs=needs)

    def everything(note):
        there = {s["title"]: s for s in yt2md("surfsense", "tree", "--json").is_code(0).event("source")}
        number = there["What is a set？ ｜ Part 1 & 2.md"]["id"]
        plan = {"Course/Week 2": [str(number)], "Archive": ["surfsense:Tidy/2026"], "Archive/Empty": []}
        real = [f for f in yt2md("files", "--json").event("file") if f["run"]][:8]  # SurfSense needs time for each
        for i, f in enumerate(real):
            plan.setdefault(f"Course/Week {i % 2 + 1}/Lectures", []).append(f["video"] if [g["video"] for g in real].count(f["video"]) == 1 else f["file"])
        (FILES / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        done = yt2md("surfsense", "organize", "plan.json", "--wait", "--json", timeout=2400)
        note(f"plan: {json.dumps({k: len(v) for k, v in plan.items()})}; SurfSense read {len(done.event('read'))} files in {done.seconds:.0f} s")
        end = done.is_code(0).event("organized")[0]
        assert end["folders_moved"] == 1 and "Tidy" in end["empty"], end
        assert {"Archive/2026/Biology: leaves/Deep", "Archive/Empty"} <= {f["path"] for f in yt2md("surfsense", "tree", "--json").event("folder")}
        folder = {s["title"]: s["folder"] for s in yt2md("surfsense", "tree", "--json").event("source")}
        assert folder["What is a set？ ｜ Part 1 & 2.md"].lower() == "course/week 2", folder
        for f in real:
            assert "Lectures" in folder[Path(f["file"]).name], (f["title"], folder)
        if real:
            assert all(f["surfsense"] for f in yt2md("files", "--json").event("file") if f["file"] in [r["file"] for r in real]), "files does not say where SurfSense has them"
            hit = yt2md("surfsense", "search", "the", "--folder", "Course", "--limit", "5", "--json").event("hit")
            note(f"{len(real)} real videos are in SurfSense, and searching them finds {len(hit)} of at most 5")
        else:
            note("NOT SEEN with real videos: none were saved")
        moved = yt2md("surfsense", "move", number, "--to", "Course", "--json").is_code(0).event("source")[0]
        assert moved["result"] == "moved"
    attempt("SurfSense", "One plan that adds real videos and moves a source, in nested folders", everything, needs=needs)

    def one_go(note):
        assert NEW not in {f["video"] for f in yt2md("files", "--json").event("file")}
        done = save(f"https://youtu.be/{NEW}", "--out", FILES, "--folder", "Videos", "--surfsense", "One go/Networks", "--wait").is_code(0)
        assert [s["result"] for s in done.event("source")] == ["added"] and [r["status"] for r in done.event("read")] == ["ready"], done.out[-900:]
        note(f"a new video was saved, added and read by SurfSense in {done.seconds:.0f} s: " + describe(next(f for f in (FILES / "Videos").glob("*.md") if NEW in f.read_text(encoding="utf-8")[:900])))
    attempt("SurfSense", "Saving a new video and adding it, in one command", one_go, needs="youtube" if state().get("youtube") else needs)

    def untouched(note):
        now = others()
        assert now == state()["others"], f"before {state()['others']}, now {now}"
        note(f"the {len(now)} other workspaces are exactly as before: {[(o['folders'], o['sources']) for o in now.values()]} folders and sources")
    attempt("SurfSense", "Your own workspaces were not touched", untouched, needs=needs)


def _fixed(data: Path) -> Path:
    return data if (data / "electron").is_dir() or (data / "api-url").exists() else Path.home() / ".surfsense"


def delete_workspace(note) -> None:
    """Only the one this test made: its number and its random name must both be right."""
    mine = state().get("workspace")
    if not mine:
        return note("the test had not made one")
    if not surfsense_address():
        raise RuntimeError(f'SurfSense is closed, so the workspace "{mine["name"]}" is still there. Open SurfSense and run finish again, or delete that workspace by hand.')
    now = next((w for w in ask("GET", "/workspaces") if w["id"] == mine["id"]), None)
    if now:
        assert now["name"] == mine["name"], f"workspace {mine['id']} has another name now, so it was left alone"
        ask("DELETE", f"/workspaces/{mine['id']}")
        assert mine["id"] not in [w["id"] for w in ask("GET", "/workspaces")]
    before = state().get("others")
    state(workspace=None)
    assert others() == before, "another workspace is not as before"
    note(f'"{mine["name"]}" is gone, with its files. The {len(before)} others are exactly as before')


def closed() -> None:
    mine = state().get("workspace")
    if not mine:
        print("The test has no workspace in SurfSense, so there is nothing to do here.")
        return

    def wait_for(it: str, done) -> bool:
        print(f"\n>>> {it} Waiting up to 5 minutes. <<<\n", flush=True)
        end = time.time() + 300
        while not done() and time.time() < end:
            time.sleep(1)
        return done()
    if os.environ.get("YT2MD_TEST_SIGNAL"):
        Path(os.environ["YT2MD_TEST_SIGNAL"]).write_text("close")
    is_closed = wait_for("PLEASE CLOSE SURFSENSE NOW (its window, and its symbol near the clock).", lambda: not surfsense_address())

    def while_closed(note):
        if not is_closed:
            raise NotSeen("SurfSense was not closed.")
        time.sleep(5)
        told = yt2md("surfsense", "--json").is_code(0).event("surfsense")[0]
        assert told["open"] is False and told["reads"] == "database" and others() == state()["others"], told
        tree = yt2md("surfsense", "tree", "--workspace", mine["id"], "--json").is_code(0).event("tree")[0]
        note(f"looking works: the test workspace has {tree['sources']} sources in {tree['folders']} folders")
        for command in (["mkdir", "X"], ["workspace", mine["name"]], ["move", "Course", "--to", "Archive"]):  # even if it is opened just now, nothing new is made that would stay
            refused = yt2md("surfsense", *command, "--workspace", mine["id"], "--json").is_code(6).event("error")[0]
            assert refused["kind"] == "surfsense_closed"
        note(f"changing does not: {refused['message']}")
    attempt("SurfSense", "While it is closed: looking works, changing says why not", while_closed)
    if os.environ.get("YT2MD_TEST_SIGNAL"):
        Path(os.environ["YT2MD_TEST_SIGNAL"]).unlink(missing_ok=True)
    if wait_for(f'PLEASE OPEN SURFSENSE AGAIN. It now lists the workspace "{mine["name"]}": have a look at its folders.', lambda: bool(surfsense_address())):
        if WINDOWS and not os.environ.get("CI"):
            print("There is one minute to look at it. Then it is deleted.", flush=True)
            time.sleep(60)
        attempt("SurfSense", "The test workspace is deleted again", delete_workspace)
    else:
        print("SurfSense was not opened. finish will delete the test workspace, and needs it open.")


# --- prepare and finish: this computer ---------------------------------------------------------------

# All that yt2md ever makes in its folder, yt2md in %LOCALAPPDATA%. Only these are deleted, one by one, and only in there.
# "python" is the private copy the yt2md installer downloads. The computer's own Python is somewhere else, and is never touched.
FOLDERS = ("bin", "uv", "tools", "python", "cache", "logs", "runs", "raw")
SINGLE = ("source", "yt2md-home", "settings.json", "memory.json", "now.json", "lock", "refused", "youtube.json", "uv-installer.ps1")


def strangers() -> list[str]:
    """What is in yt2md's folder, but was not put there by yt2md. Then nothing is removed at all."""
    if not HOME.exists():
        return []
    odd = [p.name for p in HOME.iterdir() if p.name not in FOLDERS + SINGLE and not re.fullmatch(r"\..+\.tmp", p.name)]
    for folder, ours in {"bin": r"yt2md\.exe", "uv": r"uv[xw]?\.exe", "tools": r"yt2md|\..*", "python": r"cpython-3.*|\..*"}.items():
        odd += [f"{folder}\\{p.name}" for p in ((HOME / folder).iterdir() if (HOME / folder).is_dir() else []) if not re.fullmatch(ours, p.name)]
    return odd + [f"{p.name} (a link to another place)" for p in (HOME, *(HOME / n for n in FOLDERS)) if p.is_junction() or p.is_symlink()]


def looks_like_older() -> dict:
    """An earlier yt2md, wherever it left something."""
    from pc import powershell, running
    command = HOME / "bin/yt2md.exe"
    version = None
    if command.is_file():
        done = subprocess.run([command, "--version"], capture_output=True, encoding="utf-8", errors="replace", env=surroundings(), timeout=120)
        version = done.stdout.strip() if done.returncode == 0 else "broken"
    elsewhere = [p for p in powershell("Get-Command yt2md -All -ErrorAction SilentlyContinue | ForEach-Object Source").splitlines() if p.strip() and not p.lower().startswith(f"{HOME}\\".lower())]
    return {"folder": HOME.exists(), "version": version, "shortcuts": shortcuts(), "in PATH": in_path(), "running": running(HOME), "elsewhere": elsewhere}


def shortcuts() -> list[str]:
    """yt2md.lnk on the desktop and in the Start menu, if it opens something in yt2md's folder."""
    from pc import powershell, shortcuts_in
    there = [f / "yt2md.lnk" for f in shortcuts_in() if (f / "yt2md.lnk").exists()]
    return [str(f) for f in there if powershell(f"(New-Object -ComObject WScript.Shell).CreateShortcut('{str(f).replace(chr(39), chr(39) * 2)}').TargetPath").lower().startswith(f"{HOME}\\".lower())]


def in_path() -> bool:
    from pc import user_path
    return any(p.rstrip("\\").lower() == str(HOME / "bin").lower() for p in user_path()[0].split(";"))


def keep_old_data(note) -> None:
    """Progress and settings of somebody's own runs are copied out before the old version goes."""
    kept = [HOME / n for n in ("runs", "raw", "memory.json", "settings.json") if (HOME / n).exists() and (not (HOME / n).is_dir() or any((HOME / n).iterdir()))]
    if not any(k.name != "settings.json" for k in kept):
        return note("it had no saved progress")
    target = Path.home() / f"yt2md-old-data-{time.strftime('%Y%m%d-%H%M%S')}"
    target.mkdir()
    for item in kept:
        shutil.copytree(item, target / item.name) if item.is_dir() else shutil.copy2(item, target / item.name)

    def content(folder: Path) -> list:
        return sorted((str(p.relative_to(folder)), hashlib.sha256(p.read_bytes()).hexdigest()) for p in folder.rglob("*") if p.is_file())
    for item in kept:
        assert content(item) == content(target / item.name) if item.is_dir() else item.read_bytes() == (target / item.name).read_bytes(), f"{item.name} was not copied completely"
    state(old_data=str(target))
    note(f"its progress and settings were copied to {target}, {sum(p.stat().st_size for p in target.rglob('*') if p.is_file()) / 1e6:.1f} MB, and stay there")


def take_away() -> None:
    """Removes yt2md itself: its two shortcuts, its one entry in PATH, and its folder, item by item. Nothing else."""
    from pc import user_path
    from yt2md import system
    assert not strangers(), f"there are things in yt2md's folder that yt2md did not make, so nothing was removed: {strangers()}"
    for file in shortcuts():
        system.removed(Path(file))
    value, kind = user_path()
    if in_path():
        system.remove_from_path(HOME)
        kept = ";".join(p for p in value.split(";") if p.rstrip("\\").lower() != str(HOME / "bin").lower())
        assert user_path() == ((kept, kind) if kept else ("", None)), "PATH has changed in another way than expected"
    for _ in range(15):  # antivirus programs may hold a file for a moment
        for name in FOLDERS:
            shutil.rmtree(HOME / name, ignore_errors=True)
        with contextlib.suppress(OSError):
            for file in [HOME / n for n in SINGLE] + list(HOME.glob(".*.tmp")):
                file.unlink(missing_ok=True)
            HOME.rmdir()  # only when empty
        if not HOME.exists():
            break
        time.sleep(1)
    left = looks_like_older()
    assert not left["folder"] and not left["shortcuts"] and not left["in PATH"] and not left["running"], f"something is left: {left}"


def neighbours() -> dict[str, str]:
    """The other programs and settings of this computer, to prove at the end that they are as before.
    Only looked at. Contents of settings are kept as fingerprints, and the report shows numbers, or what differs."""
    import winreg
    from pc import places, powershell
    found = {}
    for line in powershell("foreach ($n in 'python','python3','py','pip','uv','uvx','node','npm','git','gh','ffmpeg','yt-dlp','deno','java','dotnet') "
                           "{ Get-Command $n -All -CommandType Application -ErrorAction SilentlyContinue | ForEach-Object { $f = Get-Item -LiteralPath $_.Source -Force -ErrorAction SilentlyContinue; "
                           "\"program|$($_.Source)|$($f.Length) $($f.LastWriteTimeUtc.Ticks)\" } }; "
                           "Get-ChildItem HKCU:\\Software\\Python, HKLM:\\Software\\Python -Recurse -ErrorAction SilentlyContinue | ForEach-Object { \"registered Python|$($_.Name)|\" }; "
                           "Get-ItemProperty HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*, HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*, "
                           "HKLM:\\Software\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\* -ErrorAction SilentlyContinue | Where-Object DisplayName | "
                           "ForEach-Object { \"installed|$($_.DisplayName)|$($_.DisplayVersion)\" }").splitlines():
        kind, name, detail = line.split("|", 1)[0], line.split("|", 1)[1].rsplit("|", 1)[0], line.rsplit("|", 1)[1]
        if not name.lower().startswith(f"{HOME}\\".lower()):
            found[f"{kind}: {name}"] = detail
    pythons = {Path(k[9:]).parent for k in found if re.search(r"\\python3?\.exe$", k, re.I)} | set((Path(os.environ["APPDATA"]) / "Python").glob("Python3*"))
    for python in pythons:
        for packages in (python / "Lib/site-packages", python / "site-packages"):
            if packages.is_dir():
                found[f"Python packages: {packages}"] = " ".join(sorted(p.name for p in packages.iterdir() if p.name != "__pycache__"))
    for where, key in ((winreg.HKEY_CURRENT_USER, "Environment"), (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
        with winreg.OpenKey(where, key) as opened:
            for i in range(winreg.QueryInfoKey(opened)[1]):
                name, value, _ = winreg.EnumValue(opened, i)
                if (where, name.lower()) != (winreg.HKEY_CURRENT_USER, "path"):  # that one is compared by itself
                    found[f"setting: {'yours' if where == winreg.HKEY_CURRENT_USER else 'computer'}, {name}"] = hashlib.sha256(str(value).encode()).hexdigest()[:16]
    from pc import OURS
    for root, names in places().items():
        if root != FOLDER / "temp":
            found |= {f"item: {root}\\{n}": "" for n in names if OURS.search(n) and not n.lower().startswith("yt2md")}
    return found


def compare(before: dict[str, str], now: dict[str, str], note) -> None:
    kinds = {}
    for name in before:
        kinds[name.split(":")[0]] = kinds.get(name.split(":")[0], 0) + 1
    note("looked at " + ", ".join(f"{n} x {k}" for k, n in kinds.items()))
    gone, new = [n for n in before if n not in now], [n for n in now if n not in before]
    changed = [n for n in before if n in now and now[n] != before[n]]
    # Other programs may update themselves meanwhile. That is told, but only what matters here counts as a failure.
    other = [n for n in gone + new + changed if n.startswith("installed")]
    if other:
        note(f"installed, updated or removed by something else meanwhile: {other}")
    wrong = {k: [n for n in v if n not in other] for k, v in (("gone", gone), ("new", new), ("changed", changed))}
    assert not any(wrong.values()), f"not as before: { {k: v for k, v in wrong.items() if v} }"
    note("all of them are there, and exactly as before")


def prepare(address: str, source: str) -> None:
    from pc import places, powershell, user_path
    from terminal import Terminal
    FILES.mkdir(exist_ok=True)
    state(began=time.strftime("%Y-%m-%d %H:%M:%S"), source=source, free=shutil.disk_usage(Path.home()).free)

    def computer(note):
        note(powershell("$o = Get-CimInstance Win32_OperatingSystem; \"$($o.Caption) $($o.Version), $env:PROCESSOR_ARCHITECTURE\""))
        note(powershell("$d = Get-MpComputerStatus -ErrorAction SilentlyContinue; \"Defender watching: $($d.RealTimeProtectionEnabled), Smart App Control: $($d.SmartAppControlState), "
                        "antivirus: $((Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction SilentlyContinue).displayName -join ', ')\""))
        note(f"scripts allowed: {powershell('Get-ExecutionPolicy')}, free space: {state()['free'] / 1e9:.1f} GB")
    attempt("Preparing", "What this computer is", computer)

    old = looks_like_older()
    if old["running"]:
        raise SystemExit("STOPPED: yt2md is running right now. Let it finish or close it. Nothing was changed.")
    if odd := strangers():
        raise SystemExit(masked(f"STOPPED: in {HOME} there are things yt2md did not put there: {odd}. Move them somewhere else. Nothing was changed."))
    if any(name.upper() == "YT2MD_HOME" for name in surroundings()):
        raise SystemExit("STOPPED: the setting YT2MD_HOME of this account puts yt2md into another folder, which this test does not know. Nothing was changed.")
    state(neighbours=neighbours())

    def earlier(note):
        note(f"found: {json.dumps(old)}")
        assert not strangers()
        if not any((old["folder"], old["shortcuts"], old["in PATH"])):
            note("no earlier version")
        else:
            keep_old_data(note)
            take_away()
            note(f"removed: its own folder {HOME}, its {len(old['shortcuts'])} shortcuts and its entry in PATH")
        for other in old["elsewhere"]:
            note(f"NOT removed, because the yt2md installer did not put it there: {other}")
        path = user_path()
        assert not HOME.exists()
        state(path=[path[0], path[1]], places={str(k): sorted(v) for k, v in places().items()}, installed=True)  # from here on, a yt2md in that folder is ours
    attempt("Preparing", "Looking for an earlier version, and removing it", earlier)
    if "path" not in state():
        raise SystemExit("The earlier version could not be removed completely, so nothing new was installed. See above.")

    def install(note):
        t = Terminal(["cmd.exe"], {**surroundings(), "YT2MD_SOURCE": source, "YT2MD_NO_START": "1"}, cwd=FILES, columns=160)
        t.type(f'powershell -ExecutionPolicy Bypass -c "irm {address}/install.ps1 | iex"').expect("Checking your computer", 90).expect("Everything is in order", 900).expect("Next time:", 30)
        t.expect("files>", 30).type("exit").end(60)
        note(f"{yt2md('--version').is_code(0).out.strip()}, {sum(p.stat().st_size for p in HOME.rglob('*') if p.is_file()) / 1e6:.0f} MB")
        now = looks_like_older()
        assert len(now["shortcuts"]) == 2 and now["in PATH"], now
        for shell in ("cmd.exe", "powershell.exe"):
            t = Terminal([shell, *(["-NoLogo", "-NoProfile"] if shell != "cmd.exe" else [])], surroundings(), cwd=FILES, columns=160)
            t.type("yt2md --version").expect(yt2md("--version").out.strip(), 60).type("exit").end(30)
        note("a new Command Prompt and a new PowerShell know the command; both shortcuts are there")
    attempt("Preparing", "Installing the new version with the line from the README", install)
    if not Path(COMMAND[0]).is_file():
        raise SystemExit("yt2md could not be installed. Run finish, and pass the report on.")


def finish() -> None:
    from pc import OURS, places, running, until, user_path
    (FOLDER / "complete").unlink(missing_ok=True)

    if state().get("workspace"):
        attempt("Clearing up", "The test workspace is deleted again", delete_workspace)

    def update(note):
        yt2md("update", timeout=900).is_code(0)
        yt2md("doctor").is_code(0)
        note("update and self-check")

    def removed(note):
        for number in running(HOME):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(number)], capture_output=True)
            note("a yt2md that was still running was stopped")
        if Path(COMMAND[0]).is_file():
            (HOME / ".now.json.1234.tmp").write_text("{")  # what a yt2md leaves that is killed while it writes
            temp = Path(surroundings()["TEMP"])
            before = set(temp.glob("yt2md-remove-*.cmd"))
            said = yt2md("uninstall", "--yes").is_code(0).out.strip()
            note(f"yt2md uninstall said: {said}")
            # Its last files are deleted by a helper after it has ended. While that works, nothing else should.
            until(lambda: not set(temp.glob("yt2md-remove-*.cmd")) - before, 120)
            left = sorted(p.name for p in HOME.glob("*") if p.name not in ("runs", "raw"))
            assert not shortcuts() and not in_path() and not left, f"uninstall left {left}, {looks_like_older()}"
        take_away()  # the saved progress of the test, which uninstall keeps
        state(installed=False)
        path = user_path()
        assert [path[0], path[1]] == state()["path"], "PATH is not as it was"
        before = {k: set(v) for k, v in state()["places"].items()}
        left = {k: sorted(n for n in names - before.get(k, set()) if OURS.search(n) and not n.startswith(("yt2md-old-data", "yt2md-test"))) for k, names in ((str(k), v) for k, v in places().items())}
        left = {k: v for k, v in left.items() if v}
        assert not left, f"left behind: {left}"
        note("the tool, its folder, both shortcuts and the PATH entry are gone, nothing of it is running, and no other traces were found")

    if state().get("installed"):
        if Path(COMMAND[0]).is_file():
            attempt("The tool", "yt2md update", update)
        attempt("Clearing up", "Removing yt2md, and looking for anything left behind", removed)
    else:
        print("This test has no yt2md installed. If there is one, it is not of this test, and stays exactly as it is.")
    if state().get("neighbours"):
        attempt("Clearing up", "Your own Python, other programs and settings are as before", lambda note: compare(state()["neighbours"], neighbours(), note))
    left = [f'the test workspace "{state()["workspace"]["name"]}" is still in SurfSense. Open SurfSense'] if state().get("workspace") else []
    left += ["yt2md could not be removed completely. Close its windows"] if state().get("installed") else []
    (FOLDER / ("unfinished" if left else "complete")).write_text("; ".join(left), encoding="ascii", errors="replace")
    report()


def report() -> None:
    known, notes = state(), [json.loads(line) for line in RECORD.read_text(encoding="utf-8").splitlines()] if RECORD.exists() else []
    count = {r: sum(n["result"] == r for n in notes) for r in ("PASS", "FAIL", "NOT SEEN", "SKIPPED")}
    lines = ["# yt2md: report of the complete test", "",
             f"- Result: **{'FAILED' if count['FAIL'] else 'passed'}**. " + ", ".join(f"{v} {k.lower()}" for k, v in count.items()),
             f"- Began {known.get('began')}, ended {time.strftime('%Y-%m-%d %H:%M:%S')}", f"- Version tested: {known.get('source', '').split('/archive/')[-1].split('.zip')[0]}",
             f"- YouTube refused {known.get('refusals', 0)} times, and yt2md waited {known.get('waited', 0) / 60:.0f} minutes for it", f"- Free space before and after: {known.get('free', 0) / 1e9:.2f} GB, {shutil.disk_usage(Path.home()).free / 1e9:.2f} GB (the test's own folder goes last)"]
    if known.get("old_data"):
        lines.append(f"- Kept from the earlier version: {masked(known['old_data'])}")
    lines += ["", "| Result | Area | What was tried | Seconds |", "|---|---|---|---|"]
    lines += [f"| {n['result']} | {n['group']} | {n['name']} | {n['seconds']:.0f} |" for n in notes]
    lines += ["", "## What was seen"]
    for n in notes:
        lines += ["", f"### {n['result']}: {n['name']}", *(f"- {line}" for note in n["notes"] for line in [note.replace("\n", "\n  ")])]
        if n["commands"]:
            lines += ["", "```", *n["commands"], "```"]
    own = FOLDER / "agent-notes.md"
    lines += ["", "## What the AI assistant tried by itself", "", masked(own.read_text(encoding="utf-8", errors="replace")) if own.exists() else "Nothing was written down."]
    (FOLDER / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\n{', '.join(f'{v} {k}' for k, v in count.items())}")
    sys.exit(bool(count["FAIL"]))


def test() -> None:
    FILES.mkdir(exist_ok=True)
    only = os.environ.get("YT2MD_TEST_ONLY", "all")
    parts = {"all": (test_basics, test_links, test_saving, test_files, test_surfsense), "youtube": (test_basics, test_saving), "surfsense": (test_basics, test_files, test_surfsense),
             "visit": (test_basics, test_visit, test_numbers), "daily": (test_basics, test_visit, test_surfsense, test_numbers)}
    for part in parts[only]:
        part()


if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent), str(Path(__file__).parents[2] / "src")]
    part = sys.argv[1]
    if part == "prepare":
        prepare(*sys.argv[2:4])
    else:
        {"test": test, "closed": closed, "finish": finish, "report": report}[part]()
