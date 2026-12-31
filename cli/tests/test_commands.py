"""Checking links, folders, remembering, and what an AI sees while it works."""

import io
import json
import os
import re
import signal
import subprocess
import sys
import time
from importlib import resources
from pathlib import Path

import pytest
from conftest import LINK, PL

from yt2md import check, cli, engine, links, net, store, system, text, ui
from yt2md.links import Link
from yt2md.youtube import Blocked

V = "F9BZ5JsnjYM"
REAL_LIST = "PL8dPuuaLjXtNlUrzyH5r6jN9ulIgZBpdo"


@pytest.mark.parametrize("text, found", [
    (f"Hi! Save https://www.youtube.com/playlist?list={REAL_LIST}, please.", [Link(playlist=REAL_LIST)]),
    (f"[lecture one](https://youtu.be/{V}) and **https://youtu.be/dQw4w9WgXcQ**", [Link(video=V), Link(video="dQw4w9WgXcQ")]),
    (f"<https://m.youtube.com/watch?v={V}&t=5s>; (www.youtube.com/watch?v={V})", [Link(video=V)]),
    (f"- {REAL_LIST}\n- youtube.com/shorts/{V}\n", [Link(playlist=REAL_LIST), Link(video=V)]),
    ("I love youtube videos, and Youtube.", []),
    ("mail me at a@b.com, see README.md", []),
])
def test_links_in_any_text(text, found):
    assert [f.link for f in links.scan(text)] == found


@pytest.mark.parametrize("text, kind", [
    ("https://youtu.be/F9BZ5Js", "cut_off"), ("https://www.youtube.com/watch?v=F9BZ5JsnjYM123", "cut_off"), ("https://www.youtube.com/@someone", "channel"),
    ("https://vimeo.com/12345", "not_youtube"), ("see www.example.org/a", "not_youtube"), ("https://www.youtube.com/results?search_query=x", "search"),
    ("https://www.youtube.com/clip/abc", "clip"), ("https://www.youtube.com/playlist?list=WL", "needs_sign_in"), ("https://www.youtube.com/", "names_nothing"),
    ("https://www.youtube.com/playlist?list=RDabcdefghijkl", "mix"),
])
def test_what_is_wrong_with_a_link(text, kind):
    assert [(f.link, f.kind) for f in links.scan(text)] == [(None, kind)]


def test_check_says_which_links_work(world, tmp_path):
    text = f"one {LINK} two https://youtu.be/gone0000000 three https://youtu.be/abc four https://youtu.be/{V}"
    done = world.run("check", text, "--json")
    assert done.code == 3 and [(e["state"], e["kind"]) for e in done.event("link")] == [("works", ""), ("broken", "not_there"), ("broken", "cut_off"), ("works", "")]
    end = done.event("checked")[0]
    assert (end["works"], end["broken"]) == (2, 2) and end["next"][0]["run"] == f'yt2md "{LINK}" "https://www.youtube.com/watch?v={V}" --yes --json'
    (tmp_path / "links.txt").write_bytes(b"\xef\xbb\xbf" + f"https://youtu.be/{V}\r\n".encode())  # as Notepad saves it
    assert world.run("check", "--file", str(tmp_path / "links.txt")).code == 0
    assert "BROKEN" in world.run("check", text).out
    offline = world.run("check", text, "--offline", "--json")
    assert [e["state"] for e in offline.event("link")] == ["unsure", "unsure", "broken", "unsure"]
    assert world.run("check", "nothing here", "--json").event("error")[0]["kind"] == "no_links"


def test_piped_text(world, monkeypatch):
    class Piped:
        buffer = io.BytesIO(f"https://youtu.be/{V}".encode())

        def isatty(self):
            return False
    monkeypatch.setattr("sys.stdin", Piped())
    assert world.run("check", "-", "--json").event("link")[0]["state"] == "works"



@pytest.mark.parametrize("answer, state, kind", [
    (b'{"title": "Maths", "author_name": "IIT"}', "works", ""), (400, "broken", "not_there"), (404, "broken", "not_there"), (401, "unsure", "restricted"),
    (429, "unsure", "not_checked"), (OSError("no network"), "unsure", "not_checked"), (b"<html>", "unsure", "not_checked"),
])
def test_the_question_to_youtube(answer, state, kind):
    asked = []

    def get(url):
        asked.append(url)
        if isinstance(answer, int):
            raise net.Answer(answer)
        if isinstance(answer, Exception):
            raise answer
        return answer
    got = check.ask(f"https://www.youtube.com/watch?v={V}", get)
    assert (got["state"], got["kind"]) == (state, kind) and asked[0].startswith("https://www.youtube.com/oembed?format=json&url=https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3D")


def test_youtube_is_not_asked_on_when_it_does_not_answer(world, monkeypatch):
    """Without the internet every question takes 15 seconds, and with too many YouTube only gets angrier."""
    asked, answers = [], iter(["not_checked", "", "not_checked", "restricted", "not_checked", "not_checked"])
    monkeypatch.setattr(check, "ask", lambda url, get: asked.append(url) or {"state": check.UNSURE, "title": None, "channel": None, "kind": next(answers), "message": "m"})
    done = world.run("check", " ".join(f"https://youtu.be/vid{n:08}" for n in range(20)), "--json")
    assert len(asked) == 6 and [e["kind"] for e in done.event("link")][6:] == ["not_checked"] * 14 and "did not answer" in done.event("link")[-1]["message"]


def test_a_picture_inside_a_text_takes_no_time():
    """One word of a million letters. With a pattern that tries every place in it, this took hours."""
    begun = time.time()
    for word in ("a" * 10**6, "ab/+PL" * 170_000, "x-" * 500_000 + "://", "a." * 500_000):
        assert [f.link for f in links.scan(f"![x](data:image/png;base64,{word}) https://youtu.be/{V}") if f.link] == [Link(video=V)]
    assert time.time() - begun < 5


@pytest.mark.skipif(os.name == "nt", reason="a console is needed to send it, see test_terminal.py")
def test_ctrl_c_stops_at_once_where_nothing_is_in_the_middle(tmp_path):
    code = ("import sys, time; from yt2md import check, cli\n"
            "check.ask = lambda url, get: time.sleep(30)\nsys.exit(cli.run(['check', 'https://youtu.be/vid00000001', '--json']))")
    process = subprocess.Popen([sys.executable, "-c", code], env={**os.environ, "YT2MD_HOME": str(tmp_path)}, stdout=subprocess.PIPE, text=True)
    time.sleep(1.5)
    process.send_signal(signal.SIGINT)
    begun = time.time()
    said = json.loads(process.communicate(timeout=20)[0])
    assert time.time() - begun < 5 and process.returncode == 130 and (said["event"], said["kind"], said["message"]) == ("error", "stopped", "Stopped.")


def test_a_wrong_option_is_said_in_json_too(world):
    for wrong in (["check", "x", "--colour", "--json"], [LINK, "--limit", "many", "--json"], [LINK, "--video", "--playlist", "--json"]):
        done = world.run(*wrong)
        assert done.code == 2 and done.event("error")[0]["kind"] == "input" and done.event("error")[0]["next"], done.out
    assert "Unrecognized arguments: --colour." in world.run("check", "x", "--colour").out


def test_broken_links_do_not_stop_the_good_ones(world):
    world.playlist("Lecture 1")
    done = world.run(f"{LINK} https://youtu.be/gone0000000 https://vimeo.com/1", "--yes", "--json")
    assert done.code == 3 and [e["state"] for e in done.event("link")] == ["unsure", "unsure", "broken"]  # only its form is looked at before its turn
    assert [e["saved"] for e in done.event("end")] == [1, 0] and done.event("end")[1]["missing"][0]["reason"] == "deleted"
    world.run("check", "https://youtu.be/gone0000000")
    assert world.run("https://youtu.be/gone0000000 https://vimeo.com/1", "--yes", "--json").event("error")[0]["kind"] == "no_links"


def test_a_link_is_looked_up_once(world, monkeypatch):
    """An assistant checks the links and then saves them. The second time, what was said the first time is still known."""
    asked, ask = [], check.ask
    monkeypatch.setattr(check, "ask", lambda url, get: asked.append(url) or ask(url, get))
    said = "https://youtu.be/vid00000001 https://youtu.be/vid00000002 https://youtu.be/gone0000000"
    assert world.run("check", said, "--json").code == 3 and len(asked) == 3
    done = world.run(said, "--yes", "--json")
    assert done.code == 3 and [e["state"] for e in done.event("link")] == ["works", "works", "broken"] and len(asked) == 3
    assert world.fetched() == ["vid00000001", "vid00000002"]  # the broken one is not asked for at all
    world.run("check", said, "--json")
    assert asked[3:] == ["https://www.youtube.com/watch?v=gone0000000"]  # somebody may have made it public meanwhile
    known = world.home / "cache/links.json"
    known.write_text(known.read_text().replace('"at": 1', '"at": 0'))  # long ago
    world.run("check", said, "--json")
    assert len(asked) == 7
    for damaged in ("", "[]", '{"a": 3}'):
        known.write_text(damaged)
        assert world.run("check", "https://youtu.be/vid00000001", "--json").code == 0


def test_nothing_is_checked_while_youtube_is_left_alone(world, monkeypatch):
    monkeypatch.setattr(check, "ask", lambda *_: pytest.fail("YouTube was asked"))
    monkeypatch.setattr(engine, "REFUSED_WAITS", (600, 1800, 3600))
    store.Store(world.home).note_manners(until=time.time() + 500)
    done = world.run("check", f"https://youtu.be/{V} https://youtu.be/x", "--json")
    assert [e["kind"] for e in done.event("link")] == ["not_checked", "cut_off"] and "another 8 min" in done.event("link")[0]["message"]


# --- folders ---

def test_saving_into_folders_of_ones_own(world):
    world.playlist("Lecture 1", "Lecture 2")
    done = world.run(LINK, "--yes", "--json", "--folder", "Maths/Week 1: Sets")
    assert done.code == 0 and sorted(p.name for p in (world.out / "Maths" / "Week 1： Sets").iterdir()) == ["Lecture 1.md", "Lecture 2.md"]
    world.run("https://youtu.be/vid00000009", "--yes", "--folder", "Maths/Extra", "--out", str(world.out / "Other"))
    assert (world.out / "Other/Maths/Extra/Lecture 9.md").is_file()
    world.youtube.calls.clear()
    world.run(LINK, "--yes", "--folder", "Elsewhere")  # again into another folder: from saved data
    assert len(list((world.out / "Elsewhere").iterdir())) == 2 and not world.fetched()
    assert world.run(LINK, "--yes", "--folder", "../..").code == 2


def test_moving_saved_files_and_still_knowing_them(world):
    world.playlist(*[f"Lecture {n}" for n in range(1, 5)])
    world.run(LINK, "--yes")
    base = world.out / "Maths： part 1"
    done = world.run("move", "vid00000001", "Lecture 2.md", "https://youtu.be/vid00000003", "--to", "Week 1/First", "--json")
    assert done.code == 0 and done.event("organized")[0]["moved"] == 3 and sorted(p.name for p in (base / "Week 1/First").iterdir()) == ["Lecture 1.md", "Lecture 2.md", "Lecture 3.md"]
    assert world.run("move", "vid00000001", "--to", "Week 1/First", "--json").event("file")[0]["result"] == "already_there"
    world.run("move", "vid00000004", "--to", str(world.out / "Far away"))
    listed = {f["title"]: Path(f["file"]) for f in world.run("files", "--json").event("file")}
    assert listed == {**{f"Lecture {n}": base / f"Week 1/First/Lecture {n}.md" for n in (1, 2, 3)}, "Lecture 4": world.out / "Far away/Lecture 4.md"}
    world.youtube.calls.clear()
    world.playlist(*[f"Lecture {n}" for n in range(1, 6)])
    assert world.run(LINK, "--yes").code == 0 and world.fetched() == ["vid00000005"]  # what was moved is not fetched again
    (base / "Week 1/First/Lecture 1.md").unlink()
    assert world.run("rebuild", str(base), "--yes").code == 0 and (base / "Week 1/First/Lecture 1.md").is_file()


def test_a_plan_is_checked_before_its_first_step(world, tmp_path):
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, "--yes")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"A/B": ["vid00000001"], "C": ["vid00000002", "vid99999999"]}))
    done = world.run("organize", str(plan), "--json")
    assert done.code == 2 and "Nothing was moved" in done.event("error")[0]["message"] and world.files() == ["Lecture 1.md", "Lecture 2.md"]
    plan.write_text(json.dumps({"A/B": ["vid00000001"], "C": "vid00000002"}), encoding="utf-8-sig")
    done = world.run("organize", str(plan), "--out", str(world.out / "Course"), "--json")
    assert done.code == 0 and (world.out / "Course/A/B/Lecture 1.md").is_file() and (world.out / "Course/C/Lecture 2.md").is_file()
    assert world.run("organize", '{"D": ["vid00000001"]}', "--json").code == 0  # typed instead of in a file
    for wrong in ("[1, 2]", "{", "{}", '{"A": 1.5}'):
        assert world.run("organize", "--file", str(tmp_path / "x.json"), "--json").event("error")[0]["kind"] == "file" and plan.write_text(wrong)
        assert world.run("organize", str(plan), "--json").event("error")[0]["kind"] == "bad_plan", wrong


def test_two_files_of_one_name_both_stay(world, tmp_path):
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "Notes.md").write_text(folder)
    world.run("move", str(tmp_path / "a/Notes.md"), "--to", str(tmp_path / "all"))
    world.run("move", str(tmp_path / "b/Notes.md"), "--to", str(tmp_path / "all"))
    assert {p.name: p.read_text() for p in (tmp_path / "all").iterdir()} == {"Notes.md": "a", "Notes (2).md": "b"}


def test_a_title_that_is_not_unique_is_asked_about(world):
    world.playlist("Lecture 1")
    world.playlist("Lecture 2", key="PLother000000", title="Other")
    world.run(LINK, "--yes")
    world.run(LINK.replace(PL, "PLother000000"), "--yes")
    (world.out / "Other/Lecture 2.md").rename(world.out / "Other/Lecture 1.md")
    run = json.loads((world.home / "runs/playlist-PLother000000.json").read_text(encoding="utf-8"))
    run["videos"]["vid00000002"]["file"] = "Lecture 1.md"
    (world.home / "runs/playlist-PLother000000.json").write_text(json.dumps(run))
    error = world.run("move", "Lecture 1", "--to", "X", "--json").event("error")[0]
    assert error["kind"] == "ambiguous" and "vid00000001" in error["message"] and "vid00000002" in error["message"]
    assert world.run("move", "r1", "--to", "X").code == 0 and world.run("move", "r9", "--to", "X").code == 2


def course(world):
    """A playlist of four, with two of its files in Week 1 and Week 1/Extra."""
    world.playlist(*[f"Lecture {n}" for n in range(1, 5)])
    world.run(LINK, "--yes")
    world.run("move", "vid00000001", "--to", "Week 1")
    world.run("move", "vid00000002", "--to", "Week 1/Extra")
    return world.out / "Maths： part 1"


def names(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_moving_a_folder_keeps_the_folders_in_it(world):
    base = course(world)
    (base / "Week 1/Extra/my own.pdf").write_text("mine")
    done = world.run("move", str(base / "Week 1"), "--to", "Archive/2025", "--json")
    assert done.code == 0 and done.event("organized")[0]["moved"] == 2 and done.event("folder")[0]["other_files_stayed"] is True
    assert names(base) == ["Archive/2025/Week 1/Extra/Lecture 2.md", "Archive/2025/Week 1/Lecture 1.md", "Lecture 3.md", "Lecture 4.md", "Week 1/Extra/my own.pdf"]
    (base / "Week 1/Extra/my own.pdf").unlink()
    world.run("move", str(base / "Archive"), "--to", str(world.out / "Else"))
    assert names(world.out / "Else") == ["Archive/2025/Week 1/Extra/Lecture 2.md", "Archive/2025/Week 1/Lecture 1.md"] and not (base / "Archive").exists()
    assert {Path(f["file"]).name for f in world.run("files", "--json").event("file")} == {f"Lecture {n}.md" for n in range(1, 5)}
    assert world.run(LINK, "--yes", "--json").event("end")[0]["left"] == 0 and len(world.fetched()) == 4
    for wrong, kind in ((["move", str(base), "--to", str(base / "In")], "into_itself"), (["move", str(world.home / "logs"), "--to", "X"], "not_found")):
        assert world.run(*wrong, "--json").event("error")[0]["kind"] == kind


def test_a_playlist_goes_on_where_its_folder_was_moved_to(world):
    base = course(world)
    done = world.run("rename", str(base), "Maths 1", "--json")
    new = world.out / "Maths 1"
    assert done.code == 0 and names(new) == ["Lecture 3.md", "Lecture 4.md", "Week 1/Extra/Lecture 2.md", "Week 1/Lecture 1.md"] and not base.exists()
    world.playlist(*[f"Lecture {n}" for n in range(1, 6)])
    world.run(LINK, "--yes")
    assert names(new)[0] == "Lecture 3.md" and (new / "Lecture 5.md").is_file() and not base.exists()
    (new / "Week 1/Lecture 1.md").unlink()
    assert world.run("rebuild", str(new), "--yes").code == 0 and (new / "Week 1/Lecture 1.md").is_file()
    assert world.run("rename", str(new / "Week 1"), "Week 01: Sets").code == 0 and (new / "Week 01： Sets/Extra/Lecture 2.md").is_file()
    (world.out / "Taken").mkdir()
    for wrong, kind in (([str(new), "Taken"], "name_taken"), ([str(new), "A/B"], "input"), ([str(new / "Lecture 3.md"), "New title"], "not_found"), ([str(new)], "input")):
        assert world.run("rename", *wrong, "--json").event("error")[0]["kind"] == kind and names(new)[0] == "Lecture 3.md"


def test_a_plan_with_folders_and_empty_ones(world, tmp_path):
    base, plan = course(world), tmp_path / "plan.json"
    plan.write_text(json.dumps({"Done": [str(base / "Week 1"), "vid00000003"], "Later": []}))
    assert world.run("organize", str(plan), "--json").event("error")[0]["kind"] == "no_folder" and (base / "Week 1").exists()  # where should Later be?
    assert world.run("organize", str(plan), "--out", str(world.out / "Course"), "--json").code == 0
    assert names(world.out / "Course") == ["Done/Lecture 3.md", "Done/Week 1/Extra/Lecture 2.md", "Done/Week 1/Lecture 1.md"] and (world.out / "Course/Later").is_dir()
    done = world.out / "Course/Done"
    plan.write_text(json.dumps({"A": [str(done)], "B": [str(done / "Week 1")]}))
    assert world.run("organize", str(plan), "--json").event("error")[0]["kind"] == "bad_plan" and done.exists()


def test_a_title_with_a_mistake_in_it(world):
    world.playlist("What is a neural network 1")
    world.run(LINK, "--yes")
    message = world.run("move", "What is a neural netwrk 1", "--to", "X", "--json").event("error")[0]["message"]
    assert 'Did you mean "What is a neural network 1" (vid00000001)?' in message


# --- remembering ---

def test_remembered_folders(world, tmp_path, monkeypatch):
    world.playlist("Lecture 1")
    assert "Nothing yet" in world.run("remember").out
    assert world.run("remember", "Lectures", str(tmp_path / "Study"), "--json").event("remembered")[0]["exists"] is False
    world.run(LINK, "--yes", "--out", "lectures/2026")
    assert (tmp_path / "Study/2026/Maths： part 1/Lecture 1.md").is_file()
    world.run("remember", "out", str(tmp_path / "Always"))
    world.run("https://youtu.be/vid00000002", "--yes")
    assert (tmp_path / "Always/Lecture 2.md").is_file()
    # A remembered name wins, also when a folder of that name could be meant, as from inside the folder above it.
    monkeypatch.chdir(tmp_path)
    world.run("remember", "here", str(tmp_path / "here"))
    world.run("move", "vid00000002", "--to", "here/2026")
    assert (tmp_path / "here/2026/Lecture 2.md").is_file()
    world.run("forget", "here")
    assert {e["name"] for e in world.run("remember", "--json").event("remembered")} == {"lectures", "out"}
    assert world.run("forget", "lectures").code == 0 and world.run("forget", "lectures").code == 2 and world.run("remember", "a b", "x").code == 2


# --- what an AI sees ---

def test_every_line_of_json_is_plain_ascii(world, tmp_path):
    """A Windows PowerShell reads it in the alphabet of its window, and would break any other letter."""
    world.playlist("गणित का परिचय: भाग 1", "What? | 2", title="गणित 👩‍🔬")
    for command in ([LINK, "--yes"], ["files"], ["status"], ["guide"], ["check", f"{LINK} гиперссылка"], ["move", "नहीं", "--to", "गणित"], ["move", "vid00000001", "--to", "गणित/भाग"], ["doctor"]):
        done = world.run(*command, "--json")
        assert done.out and done.out.isascii(), command
    assert Path(world.run("files", "vid00000001", "--json").event("file")[0]["file"]) == world.out / "गणित 👩‍🔬" / "गणित/भाग" / "गणित का परिचय： भाग 1.md"


@pytest.mark.parametrize("code", ["utf-8", "utf-8-sig", "utf-16", "utf-16-be"])
def test_plans_and_texts_in_every_alphabet_windows_writes(world, tmp_path, code):
    world.playlist("Lecture 1")
    world.run(LINK, "--yes")
    data = json.dumps({"गणित": ["vid00000001"]}, ensure_ascii=False).encode(code)
    (tmp_path / "plan.json").write_bytes(b"\xfe\xff" + data if code == "utf-16-be" else data)
    assert world.run("organize", str(tmp_path / "plan.json")).code == 0 and (world.out / "Maths： part 1/गणित/Lecture 1.md").is_file()
    assert text.decode("Führung".encode("cp1252")).startswith("F")  # an old program's own alphabet: at least no crash


def test_progress_in_every_line(world):
    world.playlist("Lecture 1", "Lecture 2", "Lecture 3", "Lecture 4")
    videos = world.run(LINK, "--yes", "--json").event("video")
    assert [(v["done"], v["to_do"], v["percent"]) for v in videos] == [(1, 4, 25), (2, 4, 50), (3, 4, 75), (4, 4, 100)] and videos[-1]["seconds_left"] == 0


def test_a_sign_of_life_while_waiting(world, monkeypatch):
    world.playlist("Lecture 1")
    monkeypatch.setattr(ui.Json, "ALIVE", 0.02)
    monkeypatch.setattr(engine, "REFUSED_WAITS", (0.3, 0.3, 0.3))
    counted, details, asked = ui.Json.countdown, world.youtube.details, []
    monkeypatch.setattr(ui.Json, "countdown", lambda self, left: counted(self, left + 60))  # only long waits need it

    def refuses_once(self, video):
        asked.append(video)
        if len(asked) == 1:
            raise Blocked("not a bot")
        return details(self, video)
    monkeypatch.setattr(world.youtube, "details", refuses_once)
    done = world.run(LINK, "--yes", "--json")
    alive = done.event("alive")
    assert done.code == 0 and alive and alive[0]["doing"] == "waiting" and alive[0]["seconds_left"] >= 60


def test_status_tells_what_runs_now(world):
    files = store.Store(world.home)
    assert files.now() is None
    files.lock()
    try:
        files.live({"run": "r1", "doing": "waiting: youtube_refusing", "done": 3, "to_do": 9, "seconds_left": 100, "until": 4e9})
        now = world.run("status", "--json").event("now")[0]
        assert (now["run"], now["doing"], now["done"], now["to_do"]) == ("r1", "waiting: youtube_refusing", 3, 9) and now["wait_left"] > 0
        assert "3 of 9 done" in world.run("status").out
    finally:
        files.unlock()
    assert world.run("status", "--json").event("now")[0]["doing"] is None  # what a crash left behind does not count


def test_limit_is_not_called_unfinished(world):
    world.playlist("Lecture 1", "Lecture 2", "Lecture 3")
    done = world.run(LINK, "--yes", "--limit", "2")
    assert "1 more in the playlist, not asked for this time" in done.out and "still to get" not in done.out and "yt2md resume r1" in done.out


def test_an_option_that_does_nothing_is_said(world):
    for args in (["check", LINK, "--to", "x"], [LINK, "--offline"], ["status", "--wait"], ["remember", "--folder", "x"]):
        done = world.run(*args, "--json")
        assert done.code == 2 and "does nothing" in done.event("error")[0]["message"], args


def test_the_guide_matches_the_program(world):
    guide = world.run("guide").out
    assert guide.strip() == resources.files("yt2md").joinpath("guide.md").read_text(encoding="utf-8").strip()
    assert guide.isascii()  # it is read in any terminal
    options = {s for a in cli.parser()._actions for s in a.option_strings}
    assert set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", guide)) <= options
    named = set(re.findall(r"yt2md ([a-z]+)", guide)) - {"saves", "keeps", "deletes", "is"}
    assert named <= set(cli.COMMANDS), named - set(cli.COMMANDS)
    from yt2md.sources import SURFSENSE
    assert set(re.findall(r"yt2md surfsense ([a-z]+)", guide)) - {"does"} == set(SURFSENSE)
    code = "".join(f.read_text(encoding="utf-8") for f in Path(cli.__file__).parent.glob("*.py"))
    for kind in re.findall(r"`([a-z]+_[a-z_]+)`", guide):
        assert f'"{kind}"' in code or f"{kind}=" in code, kind


def test_all_videos_of_a_playlist_are_not_saved_by_surprise(world):
    """"The first 2 videos of this course" once came back as a command that saves all 41."""
    steps = world.run("check", f"the first 2 videos of {LINK} and https://youtu.be/vid00000009 and youtu.be/abc12", "--json").event("checked")[0]["next"]
    assert "ALL videos of the playlist" in steps[0]["why"] and "--limit" not in steps[0]["run"]
    assert steps[1]["run"] == steps[0]["run"] + " --limit N" and "first N videos of it" in steps[1]["why"]
    steps = world.run("check", "https://youtu.be/vid00000009", "--json").event("checked")[0]["next"]
    assert len(steps) == 1 and steps[0]["why"] == "Save them"


def test_a_limit_counts_for_each_playlist(world):
    world.playlist("Lecture 1", "Lecture 2", "Lecture 3")
    world.playlist("Lecture 4", "Lecture 5", "Lecture 6", key="PLother000000", title="Other")
    both = f"{LINK} {LINK.replace(PL, 'PLother000000')} https://youtu.be/vid00000009"
    assert world.run(both, "--limit", "2", "--yes").code == 0
    assert world.files() == ["Lecture 1.md", "Lecture 2.md"] and world.files("Other") == ["Lecture 4.md", "Lecture 5.md"] and (world.out / "Lecture 9.md").is_file()
    world.run(LINK, "--limit", "2", "--yes")
    assert world.files() == ["Lecture 1.md", "Lecture 2.md", "Lecture 3.md"]


def test_folders_that_are_left_empty_are_named(world):
    base = course(world)
    done = world.run("organize", json.dumps({"Sorted/A": ["vid00000001", "vid00000002"]}), "--out", str(world.out), "--json")
    end = done.event("organized")[0]
    assert done.code == 0 and end["empty"] == [str(base / "Week 1")] and "Nothing is left in" in end["next"][0]["why"] and end["next"][0]["run"] is None
    assert (base / "Week 1/Extra").is_dir()  # said, not deleted
    end = world.run("move", "vid00000003", "--to", "B", "--json").event("organized")[0]
    assert end["empty"] == [] and len(end["next"]) == 1
    (world.out / "Sorted/A/notes.txt").write_text("mine")
    assert world.run("move", "vid00000001", "vid00000002", "--to", str(world.out / "C"), "--json").event("organized")[0]["empty"] == []
    assert world.run("move", str(base / "B"), "--to", str(world.out / "D"), "--json").event("organized")[0]["empty"] == []


def test_renaming_a_folder_says_so(world):
    base = course(world)
    done = world.run("rename", str(base / "Week 1"), "Week 01", "--json")
    end = done.event("organized")[0]
    assert done.event("folder")[0]["result"] == "renamed" and end["moved"] == 2 and end["empty"] == [] and [s["run"] for s in end["next"]] == ["yt2md files --json"]
    assert "Renamed, with 2 files in it." in world.run("rename", str(base / "Week 01"), "Week 1").out


def test_an_answer_goes_into_a_file(world, tmp_path):
    """For people in Windows PowerShell, whose > breaks every letter that English does not have."""
    saved = tmp_path / "गणित का परिचय？.md"
    saved.write_text("# गणित", encoding="utf-8")
    file = tmp_path / "list.txt"
    done = world.run("files", str(saved), "--write", str(file))
    assert done.code == 0 and done.out == "" and "Written to" in done.err
    assert file.read_bytes().startswith(b"\xef\xbb\xbf") == (os.name == "nt") and "गणित का परिचय？.md" in file.read_text(encoding="utf-8-sig")
    world.playlist("Lecture 1")
    world.run(LINK, "--yes")
    again = world.run("files", "--write", str(file), "--json")
    assert again.code == 2 and again.event("error")[0]["kind"] == "name_taken" and "गणित का परिचय？.md" in file.read_text(encoding="utf-8-sig")
    assert world.run("files", "--write", str(tmp_path / "no such folder/list.txt")).code == 5
    assert world.run("guide", "--write", str(tmp_path / "guide.md")).code == 0 and "Exit codes" in (tmp_path / "guide.md").read_text(encoding="utf-8")
    assert world.run("files", "--json", "--write", str(tmp_path / "list.json")).code == 0 and json.loads((tmp_path / "list.json").read_text(encoding="ascii").splitlines()[0])["video"] == "vid00000001"
    assert world.run(LINK, "--yes", "--write", str(tmp_path / "x.txt")).code == 2 and not (tmp_path / "x.txt").exists()
    mistake = world.run("files", "nothing like this", "--write", str(tmp_path / "y.txt"))
    assert mistake.code == 2 and "is no saved file" in mistake.out and not (tmp_path / "y.txt").exists() and "Written" not in mistake.err


def test_broken_letters_are_announced(world, monkeypatch, tmp_path):
    (tmp_path / "गणित.md").write_text("# गणित", encoding="utf-8")
    monkeypatch.setattr(system, "breaks_letters", lambda: True)
    assert "--write" in world.run("files", str(tmp_path / "गणित.md")).err
    for harmless in (["files", str(tmp_path / "गणित.md"), "--json"], ["files", str(tmp_path / "गणित.md"), "--write", str(tmp_path / "list.txt")], ["guide"]):
        assert "breaks" not in (said := world.run(*harmless)).err and "Note" not in said.err


def test_two_messages_in_one_are_two_sentences(world):
    error = world.run("organize", '{"A": ["one thing"], "B": ["other thing"]}', "--json").event("error")[0]["message"]
    assert error.count('"yt2md files".') == 2
