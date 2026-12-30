"""When does YouTube refuse yt2md on this computer? Saves the same real videos with more and more
requests, notes every request and YouTube's own words, and writes report.txt. Changes nothing in yt2md.

    <yt2md's own python> experiment.py FOLDER

A  10 videos without comments              about 5 requests for each video
E  automatic captions and the backup tool  one video
B  3 videos with 100 comments, no replies  about 7 more for each video
C  3 videos with 100 comments and replies  up to 100 more for each video, as yt2md does today
D  1 other video without comments          only after a refusal in E, B or C: is everything refused, or only a lot?

A refusal ends the experiment, after D. yt2md itself waits 10 minutes once and then tries again."""

import collections
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

PLAYLIST = "https://www.youtube.com/playlist?list=PLZHQObOWTQDNU6R1_67000Dx_ZCJB-3pi"
OTHER = "https://www.youtube.com/watch?v=F9BZ5JsnjYM"
STAGES = {
    "A": ("10 videos, no comments", [PLAYLIST, "--limit", "10", "--comments", "0"], {}),
    "B": ("3 videos, 100 comments each, no replies", [PLAYLIST, "--limit", "3"], {"NO_REPLIES": "1"}),
    "C": ("3 videos, 100 comments each, up to 10 replies to each", [PLAYLIST, "--limit", "3"], {}),
    "D": ("control: 1 other video, no comments", [OTHER, "--comments", "0"], {}),
}


def watch() -> None:
    """yt2md itself, with every request to YouTube written down."""
    screen = sys.stdout = sys.stderr = open(os.environ["SCREEN"], "w", encoding="utf-8", buffering=1)
    import yt_dlp
    from yt2md import cli, engine, youtube
    began, seen = time.time(), []
    if os.environ.get("NO_REPLIES"):
        youtube.REPLIES = 0
    if os.environ.get("REHEARSAL"):
        engine.BLOCK_WAIT = 5
    real_open, real_raise = yt_dlp.YoutubeDL.urlopen, youtube.raise_for

    def note(line: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')} +{time.time() - began:.0f}s] {line}", file=screen)

    def urlopen(self, request, *rest, **more):
        parts = urlsplit(request if isinstance(request, str) else request.url)
        path = re.sub(r"(/s/player|/api/manifest).*", r"\1/...", parts.path)
        start, status = time.time() - began, "?"
        try:
            answer = real_open(self, request, *rest, **more)
            status = str(getattr(answer, "status", 200))
            return answer
        except Exception as error:
            status = str(getattr(error, "status", None) or f"{type(error).__name__}: {str(error)[:100]}")
            if "/sorry" in str(getattr(getattr(error, "response", None), "url", "")):
                status += " (sent to google.com/sorry)"
            raise
        finally:
            seen.append((start, path, status))
            if status != "200":
                note(f"request {len(seen)}: {path} -> {status}")

    def raise_for(message: str) -> None:
        try:
            real_raise(message)
        except youtube.Blocked:
            note(f"REFUSED at request {len(seen)}. YouTube's words: {message[:900]}")
            for start, path, status in seen[-15:]:
                note(f"   before that, at +{start:.0f}s: {path} -> {status}")
            raise

    yt_dlp.YoutubeDL.urlopen, youtube.raise_for = urlopen, raise_for
    code = "?"
    try:
        code = cli.run(sys.argv[2:])
    finally:
        note(f"END exit code {code}, {len(seen)} requests")
        for (path, status), count in collections.Counter((p, s) for _, p, s in seen).most_common():
            note(f"   {count:4} x {path} -> {status}")
    sys.exit(code)


def about_file(path: Path) -> str:
    said = path.read_text(encoding="utf-8")
    captions = re.search(r"^- Captions: (.*)$", said, re.M)
    comments = said.rpartition("## Video details")[0].partition("## Viewer comments")[2]
    return (f"{path.stat().st_size / 1000:.0f} KB, {len(re.findall(r'^- ', comments, re.M))} comments, {len(re.findall(r'^ +- .*?, replying to ', comments, re.M))} replies, "
            f"captions: {captions[1] if captions else '-'}")


def main(folder: Path) -> None:
    report = open(folder / "report.txt", "w", encoding="utf-8", buffering=1)

    def say(line: str = "") -> None:
        print(line, flush=True)
        print(line, file=report)

    def stage(name: str) -> bool:
        title, arguments, more = STAGES[name]
        home = folder / name
        home.mkdir(exist_ok=True)
        begun = time.time()
        say(f"\n=== {name}: {title}. Started {time.strftime('%H:%M:%S')}")
        environment = {**os.environ, **more, "YT2MD_HOME": str(home), "SCREEN": str(home / "screen.txt"), "PYTHONUTF8": "1"}
        try:
            subprocess.run([sys.executable, __file__, "watch", *arguments, "--yes", "--plain", "--out", str(home / "files")],
                           env=environment, stdin=subprocess.DEVNULL, timeout=3600)
        except subprocess.TimeoutExpired:
            say("stopped after an hour")
        screen = (home / "screen.txt").read_text(encoding="utf-8", errors="replace")
        for line in screen.splitlines():
            if line.startswith("[") or re.match(r" *\d+%  ", line):
                say(line[:1100])
        files = [p for p in sorted(home.glob("files/**/*.md")) if p.name != "Playlist overview.md"]
        for path in files:
            say(f"file: {about_file(path)}")
        refused = screen.count("REFUSED")
        say(f"=== {name} ended {time.strftime('%H:%M:%S')}: {time.time() - begun:.0f} s, {len(files)} files, refused {refused} times")
        if refused:
            logs = sorted((home / "logs").glob("run-*.log"))
            say(f"--- {name}, the last lines of yt2md's log:")
            for line in logs[-1].read_text(encoding="utf-8", errors="replace").splitlines()[-40:] if logs else ():
                say(line[:300])
        return bool(refused)

    pause = 5 if os.environ.get("REHEARSAL") else 60
    say(f"yt2md experiment, {time.strftime('%Y-%m-%d %H:%M:%S')}")
    result = {"A": stage("A")}
    if not result["A"]:
        time.sleep(pause)
        say(f"\n=== E: automatic captions and the backup tool. Started {time.strftime('%H:%M:%S')}")
        done = subprocess.run([sys.executable, "-X", "utf8", Path(__file__).with_name("captions.py"), folder / "E"], capture_output=True,
                              encoding="utf-8", errors="replace", timeout=900)
        say("\n".join((done.stdout + done.stderr).strip().splitlines()[-12:]))
        result["E"] = done.returncode != 0
        if "Blocked" in done.stderr:
            result["D"] = stage("D")
        for name in "BC" if "D" not in result else "":
            time.sleep(pause)
            result[name] = stage(name)
            if result[name]:
                result["D"] = stage("D")
                break
    say("\nSUMMARY: " + ", ".join(f"{name} {'REFUSED or failed' if bad else 'fine'}" for name, bad in result.items())
        + "".join(f", {name} not run" for name in "ABCDE" if name not in result))


if __name__ == "__main__":
    if sys.argv[1] == "watch":
        watch()
    else:
        main(Path(sys.argv[1]).absolute())
