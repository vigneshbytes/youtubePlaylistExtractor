"""SurfSense's Sources from outside. Every test here runs against the stand-in, and those without a reason
not to also against the real one: see desk.py."""

import json
import os
import shutil
import signal
import sqlite3
import time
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
    assert back.code == 3 and back.event("source")[0]["result"] == "stayed"  # SurfSense keeps one of a kind in a folder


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
    assert done.code == 0 and {f["path"]: f["result"] for f in done.event("folder")} == dict.fromkeys(["A", 'A/B: 100% & "C"', 'A/B: 100% & "C"/ç', "A/D"], "made")
    assert done.event("mkdir")[0]["folders_made"] == 4
    assert world.run("surfsense", "mkdir", "A", "--json").event("folder")[0]["result"] == "already_there"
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
    assert [e["event"] for e in done.events] == ["start", "video", "video", "end", "folder", "folder", "source", "source", "added"]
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


@only_the_stand_in
@pytest.mark.parametrize("change", ["ALTER TABLE folders RENAME COLUMN parent_id TO above", "ALTER TABLE documents RENAME COLUMN dedup_key TO fingerprint"])
def test_a_database_with_another_column(world, desk, notes, change):
    """It is noticed at once, and the copies are read."""
    world.run("surfsense", "add", str(notes / "What is AI？ ｜ 1.md"))
    copies = desk.data / "data/workspaces" / str(desk.space) / "agent/threads/1/sources/Maths"
    copies.mkdir(parents=True)
    (copies / "Lecture [7].md").write_text("neural networks", encoding="utf-8")
    db = desk.db()
    db.execute(change)
    db.commit()
    db.close()
    assert [(s["id"], s["title"], s["folder"]) for s in world.run("surfsense", "tree", "--json").event("source")] == [(7, "Lecture", "Maths")]
    assert world.run("files", "--json").code == 0


@only_the_stand_in
def test_a_damaged_database_is_explained(world, desk, notes, monkeypatch):
    def broken(*_, **__):
        raise sqlite3.DatabaseError("database disk image is malformed")
    monkeypatch.setattr(surfsense.Shelf, "workspace", broken)
    done = world.run("surfsense", "tree", "--json")
    assert done.code == 5 and done.event("error")[0]["kind"] == "surfsense_unreadable" and world.run("files").code == 0


@only_the_stand_in
def test_a_busy_surfsense_is_not_called_closed(world, desk, notes, monkeypatch):
    """While it reads many files it can be slow. A question is asked again, a change is not."""
    call, asked = surfsense.Service.call, []
    monkeypatch.setattr(surfsense.Service, "call", lambda self, method, path, *a, **k: call(self, method, path, *a, **{**k, "timeout": 0.3}))
    serve, slow = desk.serve, {}

    def slowly(db, method, url, *rest):
        asked.append((method, url.path))
        if slow.get(method, 0) > 0:
            slow[method] -= 1
            time.sleep(0.6)
        return serve(db, method, url, *rest)
    monkeypatch.setattr(desk, "serve", slowly)
    slow["GET"] = 1
    assert world.run("surfsense", "mkdir", "A", "--json").code == 0 and asked[:2] == [("GET", "/health")] * 2
    slow["POST"] = 1
    asked.clear()
    done = world.run("surfsense", "mkdir", "B", "--json")
    error = done.event("error")[0]
    assert (done.code, error["kind"]) == (5, "surfsense_busy") and "look what is there" in error["message"] and len([a for a in asked if a[0] == "POST"]) == 1
    slow["GET"] = 99
    status = world.run("surfsense", "--json").event("surfsense")[0]
    assert status["open"] and status["busy"]
    slow.clear()
    time.sleep(1)


@only_the_stand_in
def test_ctrl_c_while_surfsense_reads(world, desk, notes, monkeypatch):
    """It can take an hour. What was added stays, and is said."""
    desk.reads = False
    monkeypatch.setattr(surfsense, "wait", lambda *_, **__: signal.raise_signal(signal.SIGINT))
    done = world.run("surfsense", "add", str(notes), "--wait", "--json")
    error = done.event("error")[0]
    assert done.code == 130 and error["kind"] == "stopped" and error["changed"] == 6 and "they stay" in error["message"]


def test_the_program_never_writes_into_its_folder():
    """Reading is all the database code can do."""
    code = Path(surfsense.__file__).read_text(encoding="utf-8")
    assert "mode=ro" in code and not any(word in code for word in ("INSERT ", "UPDATE ", "DELETE ", "write_text", "write_bytes", "unlink", "mkdir(", '"DELETE"'))


def test_a_refusal_is_passed_on(desk):
    if not REAL:
        service = surfsense.Service(surfsense.place(desk.data))
        with pytest.raises(Problem, match="SurfSense refused: Not Found"):
            service.call("GET", "/workspaces/1/nothing")


# --- workspaces, and folders with everything in them ---

def tree(world, *more):
    """{path: [titles]}"""
    done = world.run("surfsense", "tree", "--json", *more)
    found = {f["path"]: [] for f in done.event("folder")}
    for s in done.event("source"):
        found[s["folder"]].append(s["title"])
    return {k: sorted(v) for k, v in found.items() if k}


def test_a_new_workspace(world, desk, notes):
    name = f"Führung  गणित {desk.space}"
    made = world.run("surfsense", "workspace", name, "--json")
    one = made.event("workspace")[0]
    assert made.code == 0 and (one["name"], one["result"], one["restart_to_see_it"]) == (" ".join(name.split()), "made", True)
    assert one["next"][0]["run"] == f"yt2md remember workspace {one['id']}" and "closed and opened again" in one["next"][-1]["why"]
    again = world.run("surfsense", "workspace", name.upper(), "--json").event("workspace")[0]
    assert (again["id"], again["result"]) == (one["id"], "already_there")
    # It can be filled at once, by its name, without being remembered.
    done = world.run("surfsense", "add", str(notes), "--to", "Maths", "--workspace", one["name"], "--json")
    assert done.code == 0 and set(tree(world, "--workspace", str(one["id"]))) == {"Maths", "Maths/Week 1", "Maths/Week 1/Extra"} and not tree(world)
    missing = world.run("surfsense", "tree", "--workspace", "Physics", "--json").event("error")[0]
    assert missing["next"][0]["run"] == 'yt2md surfsense workspace "Physics"'
    assert world.run("surfsense", "workspace", "2026", "--json").code == 2 and world.run("surfsense", "workspace").code == 2 and world.run("surfsense", "workspace", " ").code == 2


def test_moving_and_renaming_whole_folders(world, desk, notes):
    world.run("surfsense", "add", str(notes), "--to", "Maths")
    done = world.run("surfsense", "move", "surfsense:maths/week 1", "--to", "surfsense:Archive/2025", "--json")
    assert done.code == 0 and tree(world) == {"Archive": [], "Archive/2025": [], "Archive/2025/Week 1": ["गणित.md"], "Archive/2025/Week 1/Extra": ["Sets 'a' & b.md"], "Maths": ["What is AI？ ｜ 1.md"]}
    assert {f["path"]: (f["result"], f["was"]) for f in done.event("folder")} == {"Archive": ("made", None), "Archive/2025": ("made", None), "Archive/2025/Week 1": ("moved", "Maths/Week 1")}
    done = world.run("surfsense", "rename", "Archive/2025/Week 1", "Week 01: Sets", "--json")
    assert done.code == 0 and "Archive/2025/Week 01: Sets/Extra" in tree(world)
    assert world.run("surfsense", "rename", "archive", "ARCHIVE").code == 0 and "ARCHIVE/2025" in tree(world)
    assert world.run("surfsense", "move", "ARCHIVE/2025/Week 01: Sets", "--to", "/", "--json").event("moved")[0]["empty"] == ["ARCHIVE"]
    assert "Week 01: Sets/Extra" in tree(world)
    again = world.run("surfsense", "move", "Week 01: Sets", "--to", "/", "--json")
    assert again.code == 0 and again.event("folder")[0]["result"] == "already_there" and again.event("moved")[0]["folders_moved"] == 0


@pytest.mark.parametrize("command, kind", [
    (["move", "A", "--to", "A/B"], "into_itself"), (["move", "A", "--to", "New/A/X", "--workspace", "77777"], "workspace_needed"), (["move", "A/B", "--to", "C"], "name_taken"),
    (["move", "Nowhere", "--to", "New"], "not_found"), (["move", "A", "--to", "1/2/3/4/5/6"], "too_deep"), (["move", "999999", "--to", "New"], "not_found"),
    (["rename", "A/B", "New/Name"], "input"), (["rename", "A", "c"], "name_taken"), (["rename", "/", "New"], "input"), (["rename", "New", "Newer"], "not_found"),
    (["mkdir", "New", "1/2/3/4/5/6/7/8/9"], "too_deep"),
])
def test_what_cannot_be_done_changes_nothing(world, desk, command, kind):
    """Also not the part that could be done: no folder that would only have been the way there."""
    world.run("surfsense", "mkdir", "A/B/D", "C/b")
    before = tree(world)
    done = world.run("surfsense", *command, "--json")
    error = done.event("error")[0]
    assert done.code == 2 and error["kind"] == kind and tree(world) == before, done.out
    assert "changed" not in error  # it did not come as far as SurfSense


def test_a_plan_rearranges_everything_at_once(world, desk, notes, tmp_path):
    world.playlist("Lecture 1", "Lecture 2", "Lecture 3")
    world.run(LINK, "--yes")
    world.run("surfsense", "add", str(notes), "--to", "Old")
    world.run("surfsense", "add", "vid00000001", "--to", "Inbox")
    number, plan = sources(world)["What is AI？ ｜ 1.md"]["id"], tmp_path / "plan.json"
    plan.write_text(json.dumps({"Course/Lectures": ["vid00000001", "Lecture 2", number], "Course": ["surfsense:Old/Week 1"], "Course/Later": [], "Old/Week 1/New": ["vid00000003"]}))
    done = world.run("surfsense", "organize", str(plan), "--json")
    end = done.event("organized")[0]
    assert done.code == 0, done.out + done.err
    # Paths mean the folders as they were: what goes into Old/Week 1 travels with it.
    assert tree(world) == {"Course": [], "Course/Later": [], "Course/Lectures": ["Lecture 1.md", "Lecture 2.md", "What is AI？ ｜ 1.md"], "Course/Week 1": ["गणित.md"],
                           "Course/Week 1/Extra": ["Sets 'a' & b.md"], "Course/Week 1/New": ["Lecture 3.md"], "Inbox": [], "Old": []}
    assert {k: end[k] for k in ("folders_made", "folders_moved", "moved", "added", "elsewhere", "refused")} == {"folders_made": 4, "folders_moved": 1, "moved": 2, "added": 2, "elsewhere": 0, "refused": 0}
    assert end["empty"] == ["Inbox", "Old"] and len(done.event("organized") + done.event("moved") + done.event("added")) == 1
    assert {s["title"]: s["was"] for s in done.event("source") if s["result"] == "moved"} == {"Lecture 1.md": "Inbox", "What is AI？ ｜ 1.md": "Old"}
    # The same plan once more finds everything in its place, but for the folder that is not there any more.
    plan.write_text(json.dumps({"Course/Lectures": ["vid00000001", "Lecture 2", number], "Course": ["surfsense:Course/Week 1"], "Course/Later": []}))
    again = world.run("surfsense", "organize", str(plan), "--json")
    assert again.code == 0 and {s["result"] for s in again.event("source") + again.event("folder")} == {"already_there"} and again.event("organized")[0]["moved"] == 0


def test_a_whole_course_from_nothing(world, desk, notes, tmp_path):
    """As an assistant would do it: a workspace, its folders, and files in them, with two commands."""
    space = world.run("surfsense", "workspace", f"Course {desk.space}", "--json").event("workspace")[0]
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"Week 1/Reading": [str(notes / "What is AI？ ｜ 1.md")], "Week 1/Notes": [str(notes / "Week 1")], "Week 2": [], "Week 3": []}, ensure_ascii=False), encoding="utf-8")
    assert world.run("surfsense", "organize", str(plan), "--workspace", str(space["id"]), "--json").code == 0
    assert tree(world, "--workspace", str(space["id"])) == {"Week 1": [], "Week 1/Notes": ["गणित.md"], "Week 1/Notes/Extra": ["Sets 'a' & b.md"], "Week 1/Reading": ["What is AI？ ｜ 1.md"], "Week 2": [], "Week 3": []}


def test_a_plan_with_a_mistake_changes_nothing(world, desk, notes, tmp_path):
    world.run("surfsense", "add", str(notes), "--to", "Old")
    there, before = sources(world), tree(world)
    number = there["गणित.md"]["id"]
    plan = tmp_path / "plan.json"
    for wrong, kind in (({"New/Good": [number], "1/2/3/4/5/6/7/8/9": [there["What is AI？ ｜ 1.md"]["id"]]}, "too_deep"), ({"New": [number], "Other": [str(number)]}, "bad_plan"),
                        ({"New": [number, 999999]}, "not_found"), ({"New": [number, "surfsense:Old/Week 9"]}, "not_found"), ({"New": [number], "Old/Week 1/X": ["surfsense:Old/Week 1"]}, "into_itself"),
                        ({"New": [str(notes / "Week 1/गणित.md")], "Newer": [str(notes / "Week 1/गणित.md")]}, "bad_plan")):
        plan.write_text(json.dumps(wrong), encoding="utf-8")
        done = world.run("surfsense", "organize", str(plan), "--json")
        assert done.code == 2 and done.event("error")[0]["kind"] == kind and "Nothing was changed" in done.event("error")[0]["message"], (wrong, done.out)
        assert tree(world) == before, wrong
    assert '"Old/Week 1"' in world.run("surfsense", "move", "Old/Wek 1", "--to", "X", "--json").event("error")[0]["message"]


@only_the_stand_in
def test_when_surfsense_refuses_in_the_middle(world, desk, notes, monkeypatch):
    """It changed between thinking and doing. What was done by then is said."""
    world.run("surfsense", "add", str(notes), "--to", "Old")
    monkeypatch.setattr(surfsense.Service, "move", lambda *_: (_ for _ in ()).throw(Problem(5, "SurfSense refused: no", "surfsense_refused")))
    done = world.run("surfsense", "move", str(sources(world)["गणित.md"]["id"]), "--to", "New/Folder", "--json")
    error = done.event("error")[0]
    assert done.code == 5 and error["changed"] == 2 and "2 changes had been made" in error["message"] and error["next"][-1]["run"] == "yt2md surfsense tree"


def test_a_source_of_another_workspace_is_not_shown(world, desk, notes):
    world.run("surfsense", "add", str(notes / "Week 1/गणित.md"))
    number = sources(world)["गणित.md"]["id"]
    if not REAL:
        desk.read()
    other = desk.add_workspace(f"Private {desk.space}")
    world.run("remember", "workspace", str(other))
    for command in (["read", str(number)], ["move", str(number), "--to", "X"]):
        done = world.run("surfsense", *command, "--json")
        assert done.code == 2 and "Vectors" not in done.out + done.err and "\\u0917" not in done.out
    error = world.run("surfsense", "read", str(number), "--json").event("error")[0]
    assert error["kind"] == "other_workspace" and error["next"][1]["run"] == f"yt2md surfsense read {number} --workspace {desk.space}"
    assert world.run("surfsense", "read", str(number), "--workspace", str(desk.space)).code == 0


def test_a_search_that_finds_nothing_says_how_to_go_on(world, desk, notes):
    world.run("surfsense", "add", str(notes))
    desk.read()
    done = world.run("surfsense", "search", "What does a neuron eat?", "--json")
    end = done.event("search")[0]
    assert done.code == 3 and end["words"]["neuron"] == 1 and end["words"]["eat"] == 0 and end["next"][0]["run"] == 'yt2md surfsense search "neuron"'
    assert world.run("surfsense", "search", "neuron?", "--json").event("hit")
    assert world.run("surfsense", "search", "numbers.", "a", "network", "--phrase", "--json").event("hit")
    assert not world.run("surfsense", "search", "network", "a", "--phrase", "--json").event("hit")
    assert world.run("surfsense", "search", "zebra", "--json").event("search")[0]["next"][0]["run"] is None


def put(world, desk, tmp_path, texts):
    folder = tmp_path / "texts"
    folder.mkdir()
    for name, text in texts.items():
        (folder / f"{name}.md").write_text(text, encoding="utf-8")
    assert world.run("surfsense", "add", str(folder), "--to", "Texts").code == 0
    desk.read()


def test_letters_inside_another_word_come_last_and_say_so(world, desk, tmp_path):
    """A search for "logic" once put a text with nothing but "biological" first."""
    put(world, desk, tmp_path, {"1 Brain": "Biological neurons. " * 9, "2 Course": "We come to logic later.", "3 Many": "Logic, logic and logic. Biological too.", "4 Title of logic": "Nothing else.",
                                "5 Adverb": "Logically so."})
    done = world.run("surfsense", "search", "logic", "--json")
    hits = done.event("hit")
    assert [h["title"][0] for h in hits] == ["4", "3", "2", "5", "1"]
    assert [h["inside"] for h in hits] == [{}, {}, {}, {}, {"logic": "biological"}] and [h["times"] for h in hits] == [0, 3, 1, 1, 9]
    assert "come to logic" in hits[2]["excerpt"] and done.event("search")[0]["next"][0]["run"].endswith(f"read {hits[0]['id']}")
    only = world.run("surfsense", "search", "ologic neuron", "--json")
    first = only.event("search")[0]["next"][0]
    assert only.code == 0 and first["run"] is None and '"ologic" is only inside longer words, such as "biological"' in first["why"]
    assert '"ologic" only inside "biological"' in world.run("surfsense", "search", "ologic").out


def test_word_edges_in_other_languages(world, desk, tmp_path):
    """Hindi's vowel signs belong to the word. Chinese has no spaces, so there is nothing to warn of."""
    put(world, desk, tmp_path, {"1 Art": "कला और कला और कला।", "2 Yesterday": "वह कल आया।", "3 Inside": "यह सकल है।", "4 Chinese": "我们学习数学和逻辑。", "5 Code": "The c++ language, and logic_gate(x)."})
    hits = world.run("surfsense", "search", "कल", "--json").event("hit")
    assert [(h["title"][0], bool(h["inside"])) for h in hits] == [("2", False), ("1", False), ("3", True)] and hits[2]["inside"] == {"कल": "सकल"}
    for words in ("数学", "c++", "gate", "logic"):
        (hit,) = world.run("surfsense", "search", words, "--json").event("hit")
        assert hit["inside"] == {} and hit["times"] == 1, words


def test_the_excerpt_shows_the_word_and_not_its_letters(world, desk, tmp_path):
    put(world, desk, tmp_path, {"Long": "biological " * 200 + "and then the logic gates. " + "biological " * 200})
    (hit,) = world.run("surfsense", "search", "logic", "--json").event("hit")
    assert "the logic gates" in hit["excerpt"] and hit["times"] == 1


def test_a_renamed_folder_is_called_renamed(world, desk):
    world.run("surfsense", "mkdir", "A/B")
    done = world.run("surfsense", "rename", "A/B", "C", "--json")
    assert [(f["result"], f["was"], f["path"]) for f in done.event("folder")] == [("renamed", "A/B", "A/C")]
    assert world.run("surfsense", "move", "A/C", "--to", "/", "--json").event("folder")[0]["result"] == "moved"


def test_the_top_and_paths_of_the_computer(world, desk, notes):
    """Git Bash turns "/" into "C:/Program Files/Git/", so the top is ".", and such a path makes no folder."""
    world.run("surfsense", "mkdir", "A/B")
    assert world.run("surfsense", "move", "A/B", "--to", ".", "--json").code == 0
    assert {f["path"] for f in world.run("surfsense", "tree", "--json").event("folder")} == {"", "A", "B"}
    file = str(notes / "What is AI？ ｜ 1.md")
    for wrong in (["move", "A", "--to", "C:/Program Files/Git/"], ["mkdir", "C:\\Study"], ["add", file, "--to", "D:/Maths"], ["organize", json.dumps({"C:/Program Files/Git/": [file]})]):
        error = world.run("surfsense", *wrong, "--json").event("error")[0]
        assert error["kind"] == "input" and 'the top is "."' in error["message"], error
    assert world.run("https://youtu.be/vid00000001", "--yes", "--surfsense", "C:/Program Files/Git/", "--json").code == 2 and not world.fetched()
    assert {f["path"] for f in world.run("surfsense", "tree", "--json").event("folder")} == {"", "A", "B"} and not sources(world)
    world.run("surfsense", "add", file, "--to", "A")
    elsewhere = world.run("surfsense", "add", file, "--to", ".", "--json")
    assert elsewhere.event("added")[0]["next"][0]["run"].endswith('--to "."')
