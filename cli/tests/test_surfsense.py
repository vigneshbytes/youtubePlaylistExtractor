"""SurfSense's Sources from outside. Every test here runs against the stand-in, and those without a reason
not to also against the real one: see desk.py."""

import json
import os
import shutil
import sqlite3
from pathlib import Path

import pytest
from conftest import LINK
from desk import Desk, Real

from yt2md import surfsense
from yt2md.problems import Problem

REAL = os.environ.get("YT2MD_REAL_SURFSENSE")
only_the_stand_in = pytest.mark.skipif(bool(REAL), reason="closes, breaks or waits for SurfSense")


@pytest.fixture
def desk(tmp_path, monkeypatch, world):
    """An open SurfSense with an empty workspace, which yt2md remembers."""
    if REAL:
        made = Real(Path(REAL))
        monkeypatch.setattr(surfsense, "usual_places", lambda: [made.data])
    else:
        made = Desk(tmp_path / "surfsense")
    made.space = made.add_workspace(f"Test {tmp_path.name}")
    assert world.run("remember", "workspace", str(made.space)).code == 0
    yield made
    if not REAL:
        made.close()


@pytest.fixture
def notes(tmp_path):
    folder = tmp_path / "notes"
    (folder / "Week 1" / "Extra").mkdir(parents=True)
    for name, text in {"What is AI？ ｜ 1.md": "# What is AI?\n\nNeural networks learn from examples. A neuron holds a number.", "Week 1/गणित.md": "# गणित\n\nयह गणित का परिचय है। Vectors and matrices.",
                       "Week 1/Extra/Sets \"a\" & b.md".replace('"', "'"): "# Sets\n\nA set holds things, such as numbers. A network of sets."}.items():
        (folder / name).write_text(text, encoding="utf-8")
    return folder


def sources(world):
    return {s["title"]: s for s in world.run("surfsense", "tree", "--json").event("source")}


def test_a_folder_goes_in_with_the_folders_in_it(world, desk, notes):
    done = world.run("surfsense", "add", str(notes), "--to", "Maths/2026", "--json")
    assert done.code == 0, done.out + done.err
    assert {s["title"]: (s["result"], s["folder"]) for s in done.event("source")} == {
        "What is AI？ ｜ 1.md": ("added", "Maths/2026"), "गणित.md": ("added", "Maths/2026/Week 1"), "Sets 'a' & b.md": ("added", "Maths/2026/Week 1/Extra")}
    there = sources(world)
    assert there["गणित.md"]["folder"] == "Maths/2026/Week 1" and there["गणित.md"]["status"] == "pending"
    assert Path(there["गणित.md"]["file"]).read_text(encoding="utf-8").startswith("# गणित")
    assert [f["path"] for f in world.run("surfsense", "tree", "--json").event("folder")] == ["", "Maths", "Maths/2026", "Maths/2026/Week 1", "Maths/2026/Week 1/Extra"]
    assert world.run("surfsense", "tree", "--json").event("tree")[0]["folders"] == 4
    again = world.run("surfsense", "add", str(notes), "--to", "maths/2026", "--json")  # capitals make no difference
    assert again.code == 0 and {s["result"] for s in again.event("source")} == {"already_there"} and again.event("added")[0]["added"] == 0


def test_what_is_elsewhere_is_not_added_twice(world, desk, notes):
    file = notes / "What is AI？ ｜ 1.md"
    world.run("surfsense", "add", str(file), "--to", "A")
    done = world.run("surfsense", "add", str(file), "--to", "B/C", "--json")
    one = done.event("source")[0]
    assert done.code == 3 and (one["result"], one["is_in"]) == ("elsewhere", "A") and not [f for f in world.run("surfsense", "tree", "--json").event("folder") if f["path"] == "B"]
    moved = world.run("surfsense", "move", f"#{one['id']}", "--to", "B/C", "--json")
    assert moved.code == 0 and sources(world)["What is AI？ ｜ 1.md"]["folder"] == "B/C"
    assert world.run("surfsense", "add", str(file), "--to", "A", "--again", "--json").event("source")[0]["result"] == "added"
    back = world.run("surfsense", "move", str(one["id"]), "--to", "A", "--json")
    assert back.code == 3 and back.event("source")[0]["result"] == "already_there"  # SurfSense keeps one of a kind in a folder


def test_search_and_read(world, desk, notes):
    world.run("surfsense", "add", str(notes), "--to", "Maths")
    assert world.run("surfsense", "search", "neural", "--json").event("search")[0]["unread"] == 3
    desk.read()
    hits = world.run("surfsense", "search", "NETWORK numbers", "--json").event("hit")
    assert [h["title"] for h in hits] == ["Sets 'a' & b.md"] and "holds things" in hits[0]["excerpt"] and hits[0]["folder"] == "Maths/Week 1/Extra"
    assert [h["title"] for h in world.run("surfsense", "search", "गणित", "--json").event("hit")] == ["गणित.md"]
    assert {h["title"] for h in world.run("surfsense", "search", "network", "--json").event("hit")} == {"What is AI？ ｜ 1.md", "Sets 'a' & b.md"}
    assert {h["title"] for h in world.run("surfsense", "search", "network", "--folder", "maths/week 1", "--json").event("hit")} == {"Sets 'a' & b.md"}
    assert not world.run("surfsense", "search", '"numbers a network"', "--json").event("hit") and world.run("surfsense", "search", '"numbers. a network"', "--json").event("hit")
    nothing = world.run("surfsense", "search", "zebra")
    assert nothing.code == 3 and "Nothing found" in nothing.out
    number = hits[0]["id"]
    assert world.run("surfsense", "read", str(number)).out == "# Sets\n\nA set holds things, such as numbers. A network of sets.\n"
    assert world.run("surfsense", "read", f"#{number}", "--json").event("text")[0]["title"] == "Sets 'a' & b.md"
    assert world.run("surfsense", "read", "999999").code == 2


def test_folders_in_folders(world, desk):
    done = world.run("surfsense", "mkdir", "A/B: 100% & \"C\"/ç", r"a\D", "--json")
    assert done.code == 0 and [f["made"] for f in done.event("folder")] == [["A", 'A/B: 100% & "C"', 'A/B: 100% & "C"/ç'], ["A/D"]]
    assert world.run("surfsense", "mkdir", "A", "--json").event("folder")[0]["made"] == []
    assert world.run("surfsense", "mkdir", "1/2/3/4/5/6/7/8").code == 0
    deep = world.run("surfsense", "mkdir", "1/2/3/4/5/6/7/8/9", "--json")
    assert deep.code == 2 and deep.event("error")[0]["kind"] == "too_deep"


def test_a_plan_for_everything(world, desk, notes, tmp_path):
    world.playlist("Lecture 1", "Lecture 2", "Lecture 3")
    world.run(LINK, "--yes")
    number = world.run("surfsense", "add", str(notes / "Week 1/गणित.md"), "--json").event("source")[0]["id"]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"Course/Week 1": ["vid00000001", "Lecture 2.md", number], "Course/Week 2": ["https://youtu.be/vid00000003", str(notes / "What is AI？ ｜ 1.md")]}), encoding="utf-8")
    done = world.run("surfsense", "organize", str(plan), "--json")
    assert done.code == 0, done.out + done.err
    assert {t: s["folder"] for t, s in sources(world).items()} == {"Lecture 1.md": "Course/Week 1", "Lecture 2.md": "Course/Week 1", "गणित.md": "Course/Week 1",
                                                                    "Lecture 3.md": "Course/Week 2", "What is AI？ ｜ 1.md": "Course/Week 2"}
    assert {f["title"]: f["surfsense"]["folder"] for f in world.run("files", "--json").event("file")} == {"Lecture 1": "Course/Week 1", "Lecture 2": "Course/Week 1", "Lecture 3": "Course/Week 2"}
    plan.write_text('{"X": ["vid00000001", "no such file"], "Y": [99999]}')
    wrong = world.run("surfsense", "organize", str(plan), "--json")
    assert wrong.code == 2 and "Nothing was changed" in wrong.event("error")[0]["message"] and "X" not in {f["path"] for f in world.run("surfsense", "tree", "--json").event("folder")}


def test_saving_and_adding_in_one_go(world, desk):
    world.playlist("Lecture 1", "Lecture 2")
    done = world.run(LINK, "--yes", "--json", "--surfsense", "Lectures/Maths")
    assert done.code == 0 and {t: s["folder"] for t, s in sources(world).items()} == {"Lecture 1.md": "Lectures/Maths", "Lecture 2.md": "Lectures/Maths"}
    assert [e["event"] for e in done.events] == ["start", "video", "video", "end", "folder", "source", "source", "added"]
    whole = world.run("surfsense", "add", "r1", "--again", "--json")  # a playlist brings its name
    assert {s["folder"] for s in whole.event("source")} == {"Maths： part 1"}


def test_several_workspaces(world, desk, notes):
    name = f"Führerschein {desk.space}"
    other = desk.add_workspace(name)
    world.run("forget", "workspace")
    asked = world.run("surfsense", "tree", "--json")
    assert asked.code == 2 and asked.event("error")[0]["kind"] == "workspace_needed" and f'{other} "{name}"' in asked.event("error")[0]["message"]
    assert world.run("surfsense", "add", str(notes / "Week 1/गणित.md"), "--workspace", name.upper()).code == 0
    assert world.run("remember", "workspace", name, "--json").event("remembered")[0]["value"] == str(other)
    assert list(sources(world)) == ["गणित.md"]
    assert world.run("surfsense", "tree", "--workspace", "77777").code == 2
    twin = desk.add_workspace(name)
    error = world.run("surfsense", "tree", "--workspace", name, "--json").event("error")[0]
    assert error["kind"] == "workspace_needed" and "Several" in error["message"] and f"{twin} " in error["message"] and "My Workspace" not in error["message"]


# --- closed, moved, broken ---

@only_the_stand_in
def test_closed(world, desk, notes):
    world.run("surfsense", "add", str(notes), "--to", "Maths")
    desk.read()
    desk.close()
    assert not list(desk.data.glob("surfsense.db-*"))
    before = sorted(p.name for p in desk.data.iterdir())
    assert len(sources(world)) == 3 and world.run("surfsense", "search", "network", "--json").event("hit") and world.run("surfsense", "--json").event("surfsense")[0]["open"] is False
    assert sorted(p.name for p in desk.data.iterdir()) == before  # looking leaves nothing behind
    for command in (["mkdir", "X"], ["add", str(notes)], ["move", "1", "--to", "X"]):
        done = world.run("surfsense", *command, "--json")
        assert done.code == 6 and done.event("error")[0]["kind"] == "surfsense_closed"
    world.playlist("Lecture 1")
    done = world.run(LINK, "--yes", "--json", "--surfsense", "A")
    assert done.code == 6 and done.event("end")[0]["saved"] == 1 and done.event("error")[0]["next"][0]["run"] == 'yt2md surfsense add r1 --to "A"' and "SurfSense is not open" in done.err
    (desk.data / "api-url").write_text("http://127.0.0.1:1")  # crashed, so the address is still there
    assert world.run("surfsense", "mkdir", "X").code == 6


@only_the_stand_in
def test_an_address_somewhere_else_gets_nothing(world, desk, notes):
    for address in ("http://example.org:80", "https://127.0.0.1.example.org", "file:///etc/passwd"):
        (desk.data / "api-url").write_text(address)
        done = world.run("surfsense", "add", str(notes), "--json")
        assert done.code == 5 and done.event("error")[0]["kind"] == "surfsense_strange_address"


@only_the_stand_in
def test_waiting_until_it_is_read(world, desk, notes, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)
    (notes / "bad.md").write_text("UNREADABLE")
    done = world.run("surfsense", "add", str(notes), "--wait", "--json")
    assert done.code == 3 and sorted(r["status"] for r in done.event("read")) == ["failed", "ready", "ready", "ready"] and done.event("added")[0]["not_ready"] == 1


@only_the_stand_in
def test_many_files_and_two_of_one_name(world, desk, tmp_path):
    for i in range(23):
        (tmp_path / f"many/{i % 2}").mkdir(parents=True, exist_ok=True)
        (tmp_path / f"many/{i % 2}/{i // 2}.md").write_text(f"text {i}")
    everything = [str(p) for p in (tmp_path / "many").rglob("*.md")]
    done = world.run("surfsense", "add", *everything, "--to", "All", "--json")
    assert done.code == 0 and done.event("added")[0]["added"] == 23 and len({s["id"] for s in done.event("source")}) == 23
    assert {Path(s["file"]).read_text() for s in done.event("source")} == {f"text {i}" for i in range(23)}


@only_the_stand_in
def test_finding_the_folder(world, desk, tmp_path):
    inside = desk.data / "data/workspaces/2/agent/threads/1/sources/Library"
    inside.mkdir(parents=True)
    done = world.run("remember", "surfsense", str(inside), "--json").event("remembered")[0]
    assert done["value"] == str(desk.data) and done["workspace_in_path"] == 2 and done["next"][0]["run"] == "yt2md remember workspace 2"
    assert surfsense.workspace_in(r"C:\Users\Example\.surfsense\data\workspaces\12\agent\text") == 12
    wrong = world.run("remember", "surfsense", str(tmp_path), "--json")
    assert wrong.code == 2 and wrong.event("error")[0]["kind"] == "surfsense_not_found"
    found = world.run("surfsense", "find")
    assert found.code == 0 and "Settings > About > Your data > Open folder" in found.out and str(desk.data) in found.out
    # Settings > Storage moved the data to another drive: the usual folder keeps a note, and the address.
    moved = tmp_path / "Drive D/SurfSense-Data"
    desk.close()
    moved.mkdir(parents=True)
    for name in ("surfsense.db", "data"):
        shutil.move(desk.data / name, moved / name)
    (desk.data / "storage-location.json").write_text(json.dumps({"dataRoot": str(moved)}))
    (desk.data / "api-url").write_text("http://127.0.0.1:1")
    for start in (desk.data, moved, moved / "data/workspaces"):
        assert surfsense.place(start) == surfsense.Place(moved, desk.data)
    assert world.run("surfsense", "--json").event("surfsense")[0]["folder"] == str(moved)
    shutil.rmtree(moved)
    gone = world.run("surfsense", "--json")
    assert gone.code == 5 and gone.event("error")[0]["kind"] == "surfsense_not_found"


@only_the_stand_in
def test_a_database_of_the_future(world, desk, notes):
    """When its tables have changed, the copies SurfSense makes for its agent are still there to look at."""
    desk.close()
    db = sqlite3.connect(desk.data / "surfsense.db")
    db.execute("ALTER TABLE workspaces RENAME TO spaces")
    db.commit()
    db.close()
    agent = desk.data / "data/workspaces/2/agent"
    (agent / "threads/1/sources/Library/Maths").mkdir(parents=True)
    (agent / "text").mkdir()
    (agent / "threads/1/sources/Library/Maths/Sets [7].md").write_text("A set holds numbers.")
    (agent / "text/7-0123456789abcdef.md").write_text("A set holds numbers.")
    (agent / "text/9-0123456789abcdef.md").write_text("Another text about numbers.")
    done = world.run("surfsense", "search", "numbers", "--workspace", "2", "--json")
    assert done.code == 0 and {(h["id"], h["title"], h["folder"]) for h in done.event("hit")} == {(7, "Sets", "Library/Maths"), (9, "Source 9", "")}
    assert world.run("surfsense", "read", "9").out == "Another text about numbers.\n"
    told = world.run("surfsense")
    assert "database could not be read" in told.out and "closed" in told.out


def test_the_program_never_writes_into_its_folder():
    """Reading is all the database code can do."""
    code = Path(surfsense.__file__).read_text(encoding="utf-8")
    assert "mode=ro" in code and not any(word in code for word in ("INSERT ", "UPDATE ", "DELETE ", "write_text", "write_bytes", "unlink", "mkdir(", '"DELETE"'))


def test_a_refusal_is_passed_on(desk):
    if not REAL:
        service = surfsense.Service(surfsense.place(desk.data))
        with pytest.raises(Problem, match="SurfSense refused: Not Found"):
            service.call("GET", "/workspaces/1/nothing")
