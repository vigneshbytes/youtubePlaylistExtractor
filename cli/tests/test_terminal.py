"""The program as a person sees it: a real process in a real terminal."""

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

if os.name == "nt":
    pytest.skip("needs a Unix terminal", allow_module_level=True)

import pty
import select

from conftest import LINK, PL

HERE = Path(__file__).parent


class Terminal:
    def __init__(self, tmp_path, *args, columns=100, term="xterm-256color", **settings):
        self.home = tmp_path / "me"
        (self.home / "Downloads").mkdir(parents=True, exist_ok=True)
        plan = settings.pop("plan", {PL: {"title": "Maths", "videos": [f"Lecture {n}" for n in range(1, 7)]}})
        env = {**os.environ, "HOME": str(self.home), "YT2MD_HOME": str(tmp_path / "tool"), "TERM": term, "COLUMNS": str(columns), "LINES": "30",
               "LANG": "C.UTF-8", "YT2MD_FAKE": json.dumps({"plan": plan, **settings})}
        env.pop("XDG_CONFIG_HOME", None)
        env.pop("CI", None)
        self.screen = ""
        self.pid, self.fd = pty.fork()
        if not self.pid:
            os.execve(sys.executable, [sys.executable, str(HERE / "fake.py"), *args], env)

    def read(self, seconds):
        if select.select([self.fd], [], [], seconds)[0]:
            try:
                got = os.read(self.fd, 65536)  # at the end, Linux raises and macOS returns nothing
                self.screen += got.decode("utf-8", "replace")
                return bool(got)
            except OSError:
                return False
        return False

    def expect(self, words, seconds=10):
        """Waits for the words, and forgets everything up to them."""
        end = time.time() + seconds
        while time.time() < end:
            seen = plain(self.screen)
            if words in seen:
                self.screen = seen[seen.index(words) + len(words):]
                return self
            self.read(0.1)
        raise AssertionError(f"{words!r} did not appear. The screen:\n{plain(self.screen)}")

    def type(self, text="", enter=True):
        os.write(self.fd, (text + ("\n" if enter else "")).encode())
        return self

    def interrupt(self):
        os.kill(self.pid, signal.SIGINT)
        return self

    def end(self, seconds=10):
        deadline = time.time() + seconds
        while time.time() < deadline:
            self.read(0.05)
            pid, status = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                while self.read(0.05):
                    pass
                return os.waitstatus_to_exitcode(status)
        os.kill(self.pid, signal.SIGKILL)
        raise AssertionError(f"It did not end. The screen:\n{plain(self.screen)}")

    @property
    def files(self):
        return sorted(p.name for p in (self.home / "Downloads").rglob("*.md"))


def plain(text):
    return re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", text).replace("\r", "")


def test_first_time_start_to_end(tmp_path):
    t = Terminal(tmp_path)
    t.expect("Paste a YouTube playlist or video link").type(LINK)
    t.expect("Maths by Open College, 6 videos").expect("Save to ~/Downloads?").type()
    t.expect("✓ 006  Lecture 6").expect("Done in").expect("6 of 6 saved").expect("Folder: ~/Downloads/Maths")
    t.expect("Q = leave").type("q")
    assert t.end() == 0 and len(t.files) == 7


def test_bad_links_loop_and_then_help(tmp_path):
    t = Terminal(tmp_path)
    for wrong, says in (("hello", "not a YouTube link"), ("https://www.youtube.com/@someone", "channel"), ("https://youtube.com/playlist?list=PLgone0000000", "private, deleted or mistyped")):
        t.expect("video link:").type(wrong).expect(says)
    t.expect("press Share").expect("video link:").type("Q")
    assert t.end() == 0


def test_several_pasted_lines_answer_only_the_link_question(tmp_path):
    t = Terminal(tmp_path, plan={PL: {"title": "Maths", "videos": ["Lecture 1"]}, "PLother000000": {"title": "Physics", "videos": ["Lecture 2"]}})
    t.expect("video link:").type(f"{LINK}\nhttps://www.youtube.com/playlist?list=PLother000000")
    t.expect("2 links found").type("y")
    t.expect("Save to").type().expect("1 of 1" if False else "Saved.").expect("Q = leave").type("q")
    t.expect("Save to").type().expect("Q = leave").type("q")
    assert t.end() == 0
    assert {p.parent.name for p in (t.home / "Downloads").rglob("001*.md")} == {"Maths", "Physics"}


def test_folder_questions(tmp_path):
    t = Terminal(tmp_path)
    t.expect("video link:").type(LINK)
    (t.home / "file").write_text("")
    t.expect("Save to").type(str(t.home / "file")).expect("is a file, not a folder")
    t.expect("Save to").type(str(t.home / "New")).expect("Create it?").type("n")
    t.expect("Save to").type(f'"{t.home / "New"}"').expect("Create it?").type("y").expect("Q = leave").type("q")
    assert t.end() == 0 and (t.home / "New" / "Maths" / "001 - Lecture 1.md").exists()


def test_both_in_one_link_and_another_link_after(tmp_path):
    t = Terminal(tmp_path)
    t.expect("video link:").type(f"https://www.youtube.com/watch?v=vid00000002&list={PL}")
    t.expect("1 = just the video").type("1").expect("Save to").type().expect("Q = leave").type("n")
    t.expect("video link:").type(LINK).expect("Save to").type().expect("Q = leave").type("q")
    assert t.end() == 0 and "Lecture 2.md" in t.files


def test_ctrl_c_once_finishes_the_video_then_resume(tmp_path):
    t = Terminal(tmp_path, LINK, "--out", str(tmp_path / "me/Downloads"), delay=0.3)
    t.expect("Now: 002")
    t.interrupt().expect("Finishing this video first").expect("Paused. 2 of 6 saved").expect("yt2md resume")
    assert t.end() == 130 and t.files == ["000 - Playlist overview.md", "001 - Lecture 1.md", "002 - Lecture 2.md"]
    t = Terminal(tmp_path)
    t.expect('"Maths" is unfinished: 2 of 6 saved. Continue?').type().expect("6 of 6 saved").expect("Q = leave").type("q")
    assert t.end() == 0 and len(t.files) == 7


def test_ctrl_c_twice_stops_at_once(tmp_path):
    t = Terminal(tmp_path, LINK, "--yes", delay=3)
    t.expect("Lecture 1, reading", 15)
    begun = time.time()
    t.interrupt()
    time.sleep(0.3)
    t.interrupt()
    assert t.end() == 130 and time.time() - begun < 2.5


def test_ctrl_c_in_a_pause_stops_at_once(tmp_path):
    t = Terminal(tmp_path, LINK, "--yes", between=30)
    t.expect("short pause")
    begun = time.time()
    assert t.interrupt().end() == 130 and time.time() - begun < 2 and "001 - Lecture 1.md" in t.files


def test_killed_or_power_cut_loses_nothing_finished(tmp_path):
    t = Terminal(tmp_path, LINK, "--yes", delay=0.15)
    t.expect("Now: 004")
    os.kill(t.pid, signal.SIGKILL)
    os.waitpid(t.pid, 0)
    t = Terminal(tmp_path, "resume", "--yes")
    t.expect("3 of 6 videos to get").expect("6 of 6 saved")
    assert t.end() == 0 and len(t.files) == 7 and not list((t.home / "Downloads").rglob("*.tmp"))


def test_returning_with_new_and_failed(tmp_path):
    t = Terminal(tmp_path, LINK, "--yes", plan={PL: {"title": "Maths", "videos": ["Lecture 1", "FLAKY 2"]}})
    t.expect("1 of 2 saved")
    assert t.end() == 3
    t = Terminal(tmp_path, plan={PL: {"title": "Maths", "videos": ["Lecture 1", "Lecture 2", "Lecture 3"]}})
    t.expect("video link:").type(LINK).expect("saved this playlist before. There are 1 new and 1 that failed before")
    t.expect("3 of 3 saved").expect('Delete the old "000 - Playlist overview"').expect("Q = leave").type("q")
    assert t.end() == 0


def test_moved_folder(tmp_path):
    t = Terminal(tmp_path, LINK, "--yes")
    assert t.end() == 0
    (t.home / "Downloads" / "Maths").rename(t.home / "Moved")
    t = Terminal(tmp_path)
    t.expect("video link:").type(LINK).expect("Its folder is gone").type(str(t.home / "Moved")).expect("Up to date").expect("Q = leave").type("q")
    assert t.end() == 0 and not t.files


def test_retry_the_failed_ones_twice_at_most(tmp_path):
    t = Terminal(tmp_path, plan={PL: {"title": "Maths", "videos": ["Lecture 1", "FLAKY 2"]}})
    t.expect("video link:").type(LINK).expect("Save to").type()
    t.expect("R = try").type("r").expect("R = try").type("r").expect("Enter = open the folder, N = another").type("q")
    assert t.end() == 3


def test_large_playlist_offers_a_part(tmp_path):
    t = Terminal(tmp_path, plan={PL: {"title": "Maths", "videos": [f"Lecture {n}" for n in range(1, 251)]}})
    t.expect("video link:").type(LINK).expect("Save to").type().expect("250 videos, about 1.7 hours").type("3")
    assert t.end() == 0 and not t.files


def test_error_in_a_double_clicked_window_waits(tmp_path):
    t = Terminal(tmp_path, blocks=99)
    t.expect("video link:").type(LINK).expect("refusing requests").expect("Press Enter to close").type()
    assert t.end() == 4


def test_narrow_and_dumb_terminals(tmp_path):
    t = Terminal(tmp_path, LINK, "--yes", columns=40)
    assert t.end() == 0
    t = Terminal(tmp_path / "b", LINK, "--yes", term="dumb")
    code = t.end()
    assert code == 0 and "\x1b[" not in t.screen and "100%  + 006  Lecture 6  (person's captions)" in t.screen


def test_piped_output_is_plain_and_json_is_only_json(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "YT2MD_HOME": str(tmp_path / "tool"), "YT2MD_FAKE": json.dumps({"plan": {PL: {"title": "Maths", "videos": ["Lecture 1"]}}})}
    done = subprocess.run([sys.executable, HERE / "fake.py", LINK, "--json"], env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert done.returncode == 0 and [json.loads(line)["event"] for line in done.stdout.splitlines()] == ["start", "video", "end"]
    assert "Looking up" in done.stderr
