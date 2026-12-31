"""How does yt2md get on with the real YouTube from this computer? Saves real videos, notes every request,
every refusal in YouTube's own words and every wait, looks at the files, and writes report.txt.

    <yt2md's own python> experiment.py FOLDER [NUMBER OF VIDEOS]

1  One video in several languages: are the English captions chosen, and is every part of the file there?
2  Automatic captions and the backup tool, on one video.
3  A playlist of many videos, as a person would start it. yt2md waits by itself when YouTube refuses."""

import collections
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

SEVERAL_LANGUAGES = "https://www.youtube.com/watch?v=iv-5mZ_9CPY"
PLAYLIST = "https://www.youtube.com/playlist?list=PL8dPuuaLjXtNlUrzyH5r6jN9ulIgZBpdo"
NEEDED = {"/playlist", "/watch", "/youtubei/v1/browse", "/youtubei/v1/player", "/api/timedtext"}


def watch() -> None:
    """yt2md itself, with every request to YouTube written down. Nothing in it is changed."""
    screen = sys.stdout = sys.stderr = open(os.environ["SCREEN"], "w", encoding="utf-8", buffering=1)
    import yt_dlp
    from yt2md import cli, engine
    began, seen = time.time(), []
    real_open, real_pause = yt_dlp.YoutubeDL.urlopen, engine.Engine.pause

    def note(line: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')} +{time.time() - began:.0f}s] {line}", file=screen)

    def urlopen(self, request, *rest, **more):
        parts, status = urlsplit(request if isinstance(request, str) else request.url), "?"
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
            seen.append((parts.path, status))
            if status != "200" or parts.path not in NEEDED:
                note(f"request {len(seen)}: {parts.path[:60]} -> {status}")

    def pause(self, seconds, reason=None):
        if reason:
            note(f"WAITING {seconds / 60:.0f} min ({reason}) after request {len(seen)}")
        real_pause(self, seconds, reason)

    yt_dlp.YoutubeDL.urlopen, engine.Engine.pause = urlopen, pause
    code = "?"
    try:
        code = cli.run(sys.argv[2:])
    finally:
        note(f"END exit code {code}, {len(seen)} requests")
        for (path, status), count in collections.Counter(seen).most_common():
            note(f"   {count:4} x {path[:60]} -> {status}")
    sys.exit(code)


def about_file(path: Path) -> str:
    """What is in a file, without its text. Says so when something is there that should not be."""
    said = path.read_text(encoding="utf-8")
    lines, body = said.splitlines(), re.split(r"\n## (?:Description|Video details)\n", said)[0]
    captions = re.search(r"^- Captions: (.*)$", said, re.M)
    wrong = [name for name, bad in {
        "no title": not lines[0].startswith("# "), "no link": not lines[4].startswith("Source: https://www.youtube.com/watch?v="),
        "comments": "comments (" in said, "playlist name": "in the playlist" in lines[2], "times": bool(re.search(r"^\W*\d+:\d\d", body, re.M)),
        "name is not the title": path.stem[:40] != lines[0][2:42].translate(str.maketrans('<>:"/\\|?*', "＜＞：＂⧸⧹｜？＊"))}.items() if bad]
    parts = [name for name, there in {"date": "- Uploaded:" in said, "length": "- Length:" in said, "tags": "- Tags:" in said, "description": "\n## Description\n" in said}.items() if there]
    return (f"{path.stat().st_size / 1000:.0f} KB, {len(body.split())} words, {body.count(chr(10) + '## ')} chapters, has {', '.join(parts) or 'no details'}, "
            f"captions: {captions[1] if captions else '-'}" + (f"  WRONG: {', '.join(wrong)}" if wrong else ""))


def main(folder: Path, videos: int) -> None:
    report = open(folder / "report.txt", "w", encoding="utf-8", buffering=1)

    def say(line: str = "") -> None:
        print(line, flush=True)
        print(line, file=report)

    def part(name: str, title: str, *arguments: str) -> tuple[int, int, int]:
        home = folder / name
        home.mkdir(exist_ok=True)
        begun = time.time()
        say(f"\n=== {name}: {title}. Started {time.strftime('%H:%M:%S')}")
        code = subprocess.run([sys.executable, __file__, "watch", *arguments, "--yes", "--plain", "--out", str(home / "files")], stdin=subprocess.DEVNULL,
                              env={**os.environ, "YT2MD_HOME": str(home), "SCREEN": str(home / "screen.txt"), "PYTHONUTF8": "1"}).returncode
        screen = (home / "screen.txt").read_text(encoding="utf-8", errors="replace")
        for line in screen.splitlines():
            if line.startswith("[") or re.match(r" *\d+%  ", line):
                say(line[:300])
        for log in sorted((home / "logs").glob("run-*.log")):
            for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
                if " refused at " in line or "missing subtitles" in line or "ended with" in line:
                    say(f"log: {line[:700]}")
        files = sorted(home.glob("files/**/*"))
        texts = [p for p in files if p.suffix == ".md"]
        for path in texts:
            say(f"file: {about_file(path)}")
        others = [p.name for p in files if p.is_file() and p.suffix != ".md"]
        waits = screen.count("WAITING")
        say(f"=== {name} ended {time.strftime('%H:%M:%S')}: {(time.time() - begun) / 60:.1f} min, exit code {code}, {len(texts)} files, waited {waits} times" + (f", OTHER FILES: {others}" if others else ""))
        return code, len(texts), waits

    say(f"yt2md with the real YouTube, {time.strftime('%Y-%m-%d %H:%M:%S')}")
    one = part("1", "one video in several languages", SEVERAL_LANGUAGES)
    two = "not run"
    if one[0] == 0:
        say(f"\n=== 2: automatic captions and the backup tool. Started {time.strftime('%H:%M:%S')}")
        time.sleep(20)
        done = subprocess.run([sys.executable, "-X", "utf8", Path(__file__).with_name("captions.py"), folder / "2"], capture_output=True, encoding="utf-8", errors="replace", timeout=900)
        say("\n".join((done.stdout + done.stderr).strip().splitlines()[-12:]))
        two = "fine" if done.returncode == 0 else "FAILED"
        time.sleep(20)
    three = part("3", f"{videos} videos of a playlist", PLAYLIST, "--limit", str(videos))
    say(f"\nSUMMARY: 1: exit code {one[0]}. 2: {two}. 3: exit code {three[0]}, {three[1]} of {videos} saved, waited {three[2]} times.")


if __name__ == "__main__":
    if sys.argv[1] == "watch":
        watch()
    else:
        main(Path(sys.argv[1]).absolute(), int(sys.argv[2]) if len(sys.argv) > 2 else 40)
