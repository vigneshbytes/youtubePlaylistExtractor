"""The program as a person sees it: a real process in a real terminal."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from conftest import LINK, PL
from terminal import Terminal, plain

HERE = Path(__file__).parent
DOWNLOADS = str(Path("~/Downloads"))  # as this system writes it


class Program(Terminal):
    def __init__(self, tmp_path, *args, columns=100, term="xterm-256color", **settings):
        self.home = tmp_path / "me"
        (self.home / "Downloads").mkdir(parents=True, exist_ok=True)
        plan = settings.pop("plan", {PL: {"title": "Maths", "videos": [f"Lecture {n}" for n in range(1, 7)]}})
        env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "YT2MD_HOME": str(tmp_path / "tool"), "TERM": term, "LANG": "C.UTF-8",
               "YT2MD_FAKE": json.dumps({"plan": plan, "downloads": str(self.home / "Downloads"), **settings})}
        for name in ("XDG_CONFIG_HOME", "CI", "COLUMNS", "LINES"):
            env.pop(name, None)
        super().__init__([sys.executable, HERE / "fake.py", *args], env, columns=columns)

    @property
    def files(self):
        return sorted(p.name for p in (self.home / "Downloads").rglob("*.md"))


def test_first_time_start_to_end(tmp_path):
    t = Program(tmp_path)
    t.expect("Paste a YouTube playlist or video link").type(LINK)
    t.expect("Maths by Open College, 6 videos").expect(f"Save to {DOWNLOADS}?").type()
    t.expect("✓ 006  Lecture 6").expect("Done in").expect("6 of 6 saved").expect(f"Folder: {Path(DOWNLOADS, 'Maths')}")
    t.expect("Q = leave").type("q")
    assert t.end() == 0 and len(t.files) == 7


def test_bad_links_loop_and_then_help(tmp_path):
    t = Program(tmp_path)
    for wrong, says in (("hello", "not a YouTube link"), ("https://www.youtube.com/@someone", "channel"), ("https://youtube.com/playlist?list=PLgone0000000", "private, deleted or mistyped")):
        t.expect("video link:").type(wrong).expect(says)
    t.expect("press Share").expect("video link:").type("Q")
    assert t.end() == 0


def test_several_pasted_lines_answer_only_the_link_question(tmp_path):
    t = Program(tmp_path, plan={PL: {"title": "Maths", "videos": ["Lecture 1"]}, "PLother000000": {"title": "Physics", "videos": ["Lecture 2"]}})
    t.expect("video link:").type(f"{LINK}\nhttps://www.youtube.com/playlist?list=PLother000000")
    t.expect("2 links found").type("y")
    t.expect("Save to").type().expect("Saved.").expect("Q = leave").type("q")
    t.expect("Save to").type().expect("Q = leave").type("q")
    assert t.end() == 0
    assert {p.parent.name for p in (t.home / "Downloads").rglob("Lecture*.md")} == {"Maths", "Physics"}


def test_folder_questions(tmp_path):
    t = Program(tmp_path)
    t.expect("video link:").type(LINK)
    (t.home / "file").write_text("")
    t.expect("Save to").type(str(t.home / "file")).expect("is a file, not a folder")
    t.expect("Save to").type(str(t.home / "New")).expect("Create it?").type("n")
    t.expect("Save to").type(f'"{t.home / "New"}"').expect("Create it?").type("y").expect("Q = leave").type("q")
    assert t.end() == 0 and (t.home / "New" / "Maths" / "Lecture 1.md").exists()


def test_both_in_one_link_and_another_link_after(tmp_path):
    t = Program(tmp_path)
    t.expect("video link:").type(f"https://www.youtube.com/watch?v=vid00000002&list={PL}")
    t.expect("1 = just the video").type("1").expect("Save to").type().expect("Q = leave").type("n")
    t.expect("video link:").type(LINK).expect("Save to").type().expect("Q = leave").type("q")
    assert t.end() == 0 and "Lecture 2.md" in t.files


def test_ctrl_c_once_finishes_the_video_then_resume(tmp_path):
    t = Program(tmp_path, LINK, "--out", str(tmp_path / "me/Downloads"), delay=0.3)
    t.expect("Now: 002")
    t.interrupt().expect("Finishing this video first").expect("Paused. 2 of 6 saved").expect("yt2md resume")
    assert t.end() == 130 and t.files == ["Lecture 1.md", "Lecture 2.md", "Playlist overview.md"]
    t = Program(tmp_path)
    t.expect('"Maths" is unfinished: 2 of 6 saved. Continue?').type().expect("6 of 6 saved").expect("Q = leave").type("q")
    assert t.end() == 0 and len(t.files) == 7


def test_ctrl_c_twice_stops_at_once(tmp_path):
    t = Program(tmp_path, LINK, "--yes", delay=3)
    t.expect("Lecture 1, reading", 15)
    begun = time.time()
    t.interrupt()
    time.sleep(0.3)
    t.interrupt()
    assert t.end() == 130 and time.time() - begun < 2.5


def test_ctrl_c_in_a_pause_stops_at_once(tmp_path):
    t = Program(tmp_path, LINK, "--yes", between=30)
    t.expect("short pause")
    begun = time.time()
    assert t.interrupt().end() == 130 and time.time() - begun < 2 and "Lecture 1.md" in t.files


def test_killed_or_power_cut_loses_nothing_finished(tmp_path):
    t = Program(tmp_path, LINK, "--yes", delay=0.15)
    t.expect("Now: 004")
    t.kill()
    t.end()
    t = Program(tmp_path, "resume", "--yes")
    t.expect(" of 6 videos to get").expect("6 of 6 saved")  # how many depends on how fast it was killed
    assert t.end() == 0 and len(t.files) == 7 and not list((t.home / "Downloads").rglob("*.tmp"))


def test_returning_with_new_and_failed(tmp_path):
    t = Program(tmp_path, LINK, "--yes", plan={PL: {"title": "Maths", "videos": ["Lecture 1", "FLAKY 2"]}})
    t.expect("1 of 2 saved")
    assert t.end() == 3
    t = Program(tmp_path, plan={PL: {"title": "Maths", "videos": ["Lecture 1", "Lecture 2", "Lecture 3"]}})
    t.expect("video link:").type(LINK).expect("saved this playlist before. There are 1 new and 1 that failed before")
    t.expect("3 of 3 saved").expect('Delete the old "Playlist overview"').expect("Q = leave").type("q")
    assert t.end() == 0


def test_moved_folder(tmp_path):
    t = Program(tmp_path, LINK, "--yes")
    assert t.end() == 0
    (t.home / "Downloads" / "Maths").rename(t.home / "Moved")
    t = Program(tmp_path)
    t.expect("video link:").type(LINK).expect("Its folder is gone").type(str(t.home / "Moved")).expect("Up to date").expect("Q = leave").type("q")
    assert t.end() == 0 and not t.files


def test_retry_the_failed_ones_twice_at_most(tmp_path):
    t = Program(tmp_path, plan={PL: {"title": "Maths", "videos": ["Lecture 1", "FLAKY 2"]}})
    t.expect("video link:").type(LINK).expect("Save to").type()
    t.expect("R = try").type("r").expect("R = try").type("r").expect("Enter = open the folder, N = another").type("q")
    assert t.end() == 3


def test_large_playlist_offers_a_part(tmp_path):
    t = Program(tmp_path, plan={PL: {"title": "Maths", "videos": [f"Lecture {n}" for n in range(1, 251)]}})
    t.expect("video link:").type(LINK).expect("Save to").type().expect("250 videos, about 2.8 hours").type("3")
    assert t.end() == 0 and not t.files


def test_error_in_a_double_clicked_window_waits(tmp_path):
    t = Program(tmp_path, blocks=99)
    t.expect("video link:").type(LINK).expect("refusing requests").expect("Press Enter to close").type()
    assert t.end() == 4


def test_narrow_and_dumb_terminals(tmp_path):
    t = Program(tmp_path, LINK, "--yes", columns=40)
    assert t.end() == 0
    t = Program(tmp_path / "b", LINK, "--yes", term="dumb")
    code = t.end()
    assert code == 0 and "100%  + 006  Lecture 6  (person's captions)" in plain(t.screen)
    assert os.name == "nt" or "\x1b[" not in t.screen  # a Windows console adds its own


def test_piped_output_is_plain_and_json_is_only_json(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "YT2MD_HOME": str(tmp_path / "tool"), "YT2MD_FAKE": json.dumps({"plan": {PL: {"title": "Maths", "videos": ["Lecture 1 गणित 👩‍🔬 1"]}}, "downloads": str(tmp_path)})}
    done = subprocess.run([sys.executable, HERE / "fake.py", LINK, "--json"], env=env, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL)
    assert done.returncode == 0 and [json.loads(line)["event"] for line in done.stdout.splitlines()] == ["start", "video", "end"]
    assert "Looking up" in done.stderr and "गणित 👩‍🔬" in done.stdout
    status = subprocess.run([sys.executable, HERE / "fake.py", "status"], env=env, capture_output=True, stdin=subprocess.DEVNULL)
    assert status.returncode == 0 and b"1 of 1" in status.stdout
