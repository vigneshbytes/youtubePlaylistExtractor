import errno
import json
import os
import re
import signal
import time
from pathlib import Path

import pytest
from conftest import LINK, PL

from yt2md import cli, engine, store, system
from yt2md.youtube import Blocked, NetworkProblem

NOW = ("--yes", "--json")


def test_a_playlist_becomes_a_folder(world):
    world.playlist(*[f"Lecture {n}" for n in range(1, 8)])
    done = world.run(LINK, *NOW)
    assert done.code == 0, done.err
    assert world.files() == [f"Lecture {n}.md" for n in range(1, 8)]
    first = world.read("Lecture 1.md")
    assert first.startswith("# Lecture 1\n\nA YouTube video by Open College.\n\nSource: https://www.youtube.com/watch?v=vid00000001\n\nThis is sentence 1 of lecture 1, and it")
    assert "What lecture 1 is about." in first and "Join our degree" in first  # text every description repeats is kept once
    second = world.read("Lecture 2.md")
    assert "What lecture 2 is about." in second and "Join our degree" not in second
    assert not any(word in world.read(name) for name in world.files() for word in ("Maths: part 1", "playlist", "omment"))
    start, end = done.event("start")[0], done.event("end")[0]
    assert (start["total"], start["to_do"], end["code"], end["saved"], end["left"]) == (7, 7, 0, 7, 0)
    video = done.event("video")[0]
    assert (video["result"], video["captions"], video["source"], video["file"]) == ("saved", "person", "yt-dlp", "Lecture 1.md")


def test_no_timestamps_reach_the_files(world):
    world.playlist("Lecture CHAPTERS 1", "Lecture 2")
    world.run(LINK, *NOW)
    for name in world.files():
        assert not re.search(r"\d:\d\d", world.read(name)), name
    assert "\n## Second part\n" in world.read("Lecture CHAPTERS 1.md")


def test_every_way_a_video_can_be_missing(world):
    world.playlist("Lecture 1", "PRIVATE 2", "MEMBERS 3", "DELETED 4", "LIVE 5", "SILENT 6", "FLAKY 7", "BACKUP 8", "HIDDEN 9", "AUTO 10", "NOCAPS 11", hidden=2)
    done = world.run(LINK, *NOW)
    assert done.code == 3
    results = {v["number"]: (v["result"], v.get("reason") or v.get("source")) for v in done.event("video")}
    assert results == {1: ("saved", "yt-dlp"), 3: ("skipped", "members_only"), 4: ("skipped", "deleted"), 5: ("later", "live"),
                       6: ("listed", "no_captions"), 7: ("failed", "network"), 8: ("saved", "youtube-transcript-api"),
                       9: ("failed", "network"), 10: ("saved", "yt-dlp"), 11: ("failed", "network")}
    end = done.event("end")[0]
    assert {k: end[k] for k in ("saved", "skipped", "listed", "later", "failed", "left", "total")} == \
        {"saved": 3, "skipped": 3, "listed": 1, "later": 1, "failed": 3, "left": 0, "total": 11}
    assert [(m["number"], m["reason"]) for m in end["missing"]][:3] == [(2, "private"), (3, "members_only"), (4, "deleted")]
    assert "vid00000002" not in world.fetched()  # known to be private, so not asked for
    status = world.run("status").out
    assert "not saved: 002  Untitled video  (skipped: private)" in status and "SILENT 6  (skipped: has no captions)" in status
    assert not [c for c in world.youtube.calls if c == ("backup", "vid00000006")]  # there are none, so nobody else is asked
    assert "written by a person" in world.read("BACKUP 8.md") and "automatic" in world.read("AUTO 10.md")
    assert "counts 13, but lists 11" in done.err


def test_only_what_makes_sense_is_tried_again(world):
    world.playlist("Lecture 1", "MEMBERS 2", "LIVE 3", "SILENT 4", "FLAKY 5")
    world.run(LINK, *NOW)
    world.youtube.calls.clear()
    world.run(LINK, *NOW)
    assert world.fetched() == ["vid00000003", "vid00000005"]
    world.youtube.calls.clear()
    world.run(LINK, *NOW, "--retry-skipped")
    assert world.fetched() == ["vid00000002", "vid00000003", "vid00000004", "vid00000005"]


def test_a_grown_playlist_adds_files_and_changes_none(world):
    world.playlist(*[f"Lecture {n}" for n in range(1, 7)])
    world.run(LINK, *NOW)
    before = {n: world.read(n) for n in world.files()}
    world.youtube.calls.clear()
    world.playlist("Lecture 9", *[f"Lecture {n}" for n in range(1, 6)], "Lecture 7")  # one added in front, 6 removed
    done = world.run(LINK, *NOW)
    assert done.code == 0 and world.fetched() == ["vid00000009", "vid00000007"]
    after = {n: world.read(n) for n in world.files()}
    assert {n: after[n] for n in before} == before
    assert {"Lecture 9.md", "Lecture 7.md"} <= set(after)


def test_nothing_new(world):
    world.playlist("Lecture 1")
    world.run(LINK, *NOW)
    world.youtube.calls.clear()
    done = world.run(LINK, "--yes")
    assert done.code == 0 and "Up to date. Saved." in done.out and not world.fetched()


def test_refused_waits_and_goes_on_every_time(world):
    """As long as something is saved in between, it is worth going on."""
    world.playlist(*[f"Lecture {n}" for n in range(1, 7)])
    details = world.youtube.details
    tries = {}

    def sometimes(self, video):
        tries[video] = tries.get(video, 0) + 1
        if tries[video] == 1:
            raise Blocked("Sign in to confirm you're not a bot")
        return details(self, video)
    world.youtube.details = sometimes
    try:
        done = world.run(LINK, *NOW)
    finally:
        world.youtube.details = details
    assert done.code == 0 and done.event("end")[0]["saved"] == 6 and len(done.event("wait")) == 6
    assert ("another", None) not in world.youtube.calls  # and as the same visitor


def test_a_refusal_is_not_forgiven_by_one_video(world, monkeypatch):
    """On a real computer, ten minutes were enough for exactly one video. Then it has to be longer."""
    monkeypatch.setattr(engine, "REFUSED_WAITS", (600, 1800, 3600))
    monkeypatch.setattr(engine, "CALM", 3)
    monkeypatch.setattr(world.youtube, "between", (10, 10))
    waits, pauses, details = [], [], world.youtube.details
    monkeypatch.setattr(engine.Engine, "pause", lambda self, s, why=None: (waits if why else pauses).append(s))
    refuse = {"vid00000002", "vid00000003", "vid00000004", "vid00000005", "vid00000010"}

    def refuses_once(self, video):
        if video in refuse:
            refuse.remove(video)
            raise Blocked("not a bot")
        return details(self, video)
    monkeypatch.setattr(world.youtube, "details", refuses_once)
    world.playlist(*[f"Lecture {n}" for n in range(1, 12)])
    assert world.run(LINK, *NOW, "--limit", "3").code == 0
    assert waits == [600, 1800]
    known = store.Store(world.home).manners()
    assert (known["times"], known["calm"]) == (2, 1)
    store.Store(world.home).note_manners(until=0)
    assert world.run("resume", *NOW).code == 0
    assert waits == [600, 1800, 3600, 3600, 600]  # it counts on in the next command. After three good videos in a row all is forgiven


def test_refused_again_and_again_waits_longer_then_stops_and_rests(world, monkeypatch):
    world.playlist(*[f"Lecture {n}" for n in range(1, 5)])
    monkeypatch.setattr(engine, "REFUSED_WAITS", (0.01, 0.02, 0.03))
    waits = []
    pause = engine.Engine.pause
    monkeypatch.setattr(engine.Engine, "pause", lambda self, s, why=None: (waits.append((s, why)), pause(self, 0, None))[1])
    world.run(LINK, *NOW, "--limit", "2")
    waits.clear()
    world.youtube.blocks = 99
    world.youtube.calls.clear()
    monkeypatch.setattr(engine, "REST", 3600)
    done = world.run("resume", *NOW)
    assert done.code == 4 and waits == [(0.01, "youtube_refusing"), (0.02, "youtube_refusing"), (0.03, "youtube_refusing")]
    assert world.fetched() == ["vid00000003", "vid00000003", "vid00000004", "vid00000003"]  # four questions, then silence
    assert done.event("end")[0]["saved"] == 2 and done.event("end")[0]["left"] == 2 and world.files() == ["Lecture 1.md", "Lecture 2.md"]
    # Started again at once, by hand or by a script, it rests before it asks anything.
    world.youtube.blocks = 0
    waits.clear()
    done = world.run("resume", "--yes")
    assert 3500 < waits[0][0] <= 3600 and "Resting 60 min" in done.out
    assert done.code == 0 and "4 of 4 saved" in done.out
    assert world.run("resume", "--yes").out == "Nothing to continue.\n"


def test_an_hour_when_youtube_says_an_hour(world, monkeypatch):
    world.playlist("Lecture 1")
    waits = []
    monkeypatch.setattr(engine.Engine, "pause", lambda self, s, why=None: waits.append(s))
    monkeypatch.setattr(engine, "REFUSED_WAITS", (600, 1800, 3600))
    details = world.youtube.details
    monkeypatch.setattr(world.youtube, "details", lambda self, v: details(self, v) if waits else (_ for _ in ()).throw(
        Blocked("This content isn't available, try again later. Your session has been rate-limited by YouTube for up to an hour.")))
    assert world.run(LINK, *NOW).code == 0 and waits == [3600]


def test_slower_after_every_refusal(world, monkeypatch):
    world.playlist(*[f"Lecture {n}" for n in range(1, 8)])
    pauses, details, seen = [], world.youtube.details, set()
    monkeypatch.setattr(world.youtube, "between", (10, 10))
    monkeypatch.setattr(engine.Engine, "pause", lambda self, s, why=None: why or pauses.append(s))

    def refuses_even_ones(self, video):
        if int(video[-1]) % 2 == 0 and video not in seen:
            seen.add(video)
            raise Blocked("not a bot")
        return details(self, video)
    monkeypatch.setattr(world.youtube, "details", refuses_even_ones)
    assert world.run(LINK, *NOW).code == 0
    assert pauses == [10, 20, 20, 40, 40, 80]


def pauses_of(world, monkeypatch, *between):
    """Records the pauses instead of making them, to the nearest 5 s: a slow computer spends some of it elsewhere."""
    pauses = []
    monkeypatch.setattr(world.youtube, "between", between)
    monkeypatch.setattr(engine.Engine, "pause", lambda self, s, why=None: pauses.append((5 * round(s / 5), why)))
    return pauses


def test_the_pause_also_counts_from_one_run_to_the_next(world, monkeypatch):
    """An assistant saves links one by one, or gives several at once: each is a run, but YouTube sees one visitor."""
    pauses = pauses_of(world, monkeypatch, 15, 15)
    for n in (1, 2, 3):
        assert world.run(f"https://youtu.be/vid0000000{n}", *NOW).code == 0
    assert pauses == [(15, None), (15, None)]
    world.run("https://youtu.be/vid00000004 https://youtu.be/vid00000005", *NOW)
    assert pauses == [(15, None)] * 4
    world.run("https://youtu.be/vid00000004", *NOW)  # already saved, so nobody is asked
    assert pauses == [(15, None)] * 4
    world.run("https://youtu.be/vid00000004", *NOW, "--lang", "hi")  # asked again
    assert pauses == [(15, None)] * 5
    store.Store(world.home).note_manners(last=time.time() - 10)
    world.run("https://youtu.be/vid00000006", *NOW)
    assert pauses[-1] == (5, None)
    store.Store(world.home).note_manners(last=time.time() - 60)
    world.run("https://youtu.be/vid00000007", *NOW)
    store.Store(world.home).note_manners(last=time.time() + 9999)  # the clock was set back
    world.run("https://youtu.be/vid00000008", *NOW)
    assert len(pauses) == 6


def test_starting_again_does_not_shorten_the_wait(world, monkeypatch):
    """yt2md is stopped while it waits, and an assistant tries again at once."""
    monkeypatch.setattr(engine, "REFUSED_WAITS", (600, 1800, 3600))
    monkeypatch.setattr(world.youtube, "between", (10, 10))
    world.playlist("Lecture 1", "Lecture 2")
    waits = []

    def closed(self, seconds, why=None):
        waits.append((round(seconds, -1), why))
        if why:
            raise engine.Interrupted
    monkeypatch.setattr(engine.Engine, "pause", closed)
    world.youtube.blocks = 1
    assert world.run(LINK, *NOW).code == 130 and waits == [(600, "youtube_refusing")]  # refused at the list already
    waits.clear()
    store.Store(world.home).note_manners(until=0, refused=0)
    details, asked = world.youtube.details, []
    monkeypatch.setattr(world.youtube, "details", lambda self, v: (_ for _ in ()).throw(Blocked("not a bot")) if not asked and not asked.append(v) else details(self, v))
    assert world.run(LINK, *NOW).code == 130 and waits == [(600, "youtube_refusing")]
    assert world.run(LINK, *NOW).code == 130 and waits == [(600, "youtube_refusing")] * 2 and len(world.fetched()) == 0  # the rest of the ten minutes comes first
    store.Store(world.home).note_manners(until=time.time() - 1)
    waits.clear()
    assert world.run(LINK, *NOW).code == 0
    assert waits == [(20, None), (20, None)]  # twice as slow as before it was refused
    known = store.Store(world.home).manners()
    store.Store(world.home).note_manners(refused=known["refused"] - engine.SLOW_FOR, last=time.time())
    waits.clear()
    world.run("https://youtu.be/vid00000009", *NOW)
    assert waits == [(10, None)]


def test_a_damaged_note_about_youtube_is_no_problem(world):
    world.home.mkdir(exist_ok=True)
    for n, damaged in enumerate(("", "[]", '{"last": "x"}', '{"until": null}'), 1):
        (world.home / "youtube.json").write_text(damaged)
        assert world.run(f"https://youtu.be/vid0000000{n}", *NOW).code == 0 and "last" in store.Store(world.home).manners()


def test_refused_before_it_starts(world):
    world.playlist("Lecture 1")
    world.youtube.blocks = 99
    done = world.run(LINK, *NOW)
    assert done.code == 4 and done.event("error")[0]["code"] == 4 and not (world.out / "Maths： part 1").exists()


def test_internet_lost_and_back(world, monkeypatch):
    world.playlist("Lecture 1", "Lecture 2")
    answers = iter([False, False, True])
    monkeypatch.setattr(engine, "online", lambda: next(answers, True))
    world.youtube.offline = 1
    done = world.run(LINK, *NOW)
    assert done.code == 0 and done.event("wait")[0]["reason"] == "no_internet" and done.event("end")[0]["saved"] == 2


def test_internet_lost_for_good(world, monkeypatch):
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW, "--limit", "1")
    monkeypatch.setattr(engine, "online", lambda: False)
    world.youtube.offline = 99
    done = world.run("resume", *NOW)
    assert done.code == 5 and done.event("end")[0]["message"] == "There is no internet connection."
    assert done.event("end")[0]["left"] == 1


def test_stops_when_youtube_changed_something(world):
    world.playlist("Lecture 0", *[f"BROKEN {n}" for n in range(1, 12)])
    done = world.run(LINK, "--yes")
    assert done.code == 1 and len(world.fetched()) == 6 and "yt2md update" in done.out
    assert "Lecture 0.md" in world.files()


def test_stops_also_when_the_links_were_given_one_by_one(world):
    world.playlist(*[f"BROKEN {n}" for n in range(1, 12)])
    done = world.run(" ".join(f"https://youtu.be/vid{n:08}" for n in range(1, 12)), *NOW)
    assert done.code == 1 and len(world.fetched()) == 5 and done.event("end")[-1]["next"][0]["run"] == "yt2md update"


def test_disk_problem_stops_and_loses_nothing(world, monkeypatch):
    world.playlist(*[f"Lecture {n}" for n in range(1, 8)])
    real = store.write_file

    def full(path, content):
        if path.suffix == ".md":
            raise OSError(28, "No space left on device")
        real(path, content)
    monkeypatch.setattr(store, "write_file", full)
    done = world.run(LINK, *NOW)
    assert done.code == 5 and "disk is full" in done.event("end")[0]["message"]
    monkeypatch.setattr(store, "write_file", real)
    world.youtube.calls.clear()
    done = world.run("resume", *NOW)
    assert done.code == 0 and len(world.files()) == 7
    assert world.fetched() == ["vid00000006", "vid00000007"]  # the first five were kept as raw data


def test_an_unexpected_error_keeps_what_was_done(world, monkeypatch):
    world.playlist(*[f"Lecture {n}" for n in range(1, 4)])
    real = world.youtube.details

    def odd(self, vid):
        if vid.endswith("3"):
            raise ZeroDivisionError("surprise")
        return real(self, vid)
    monkeypatch.setattr(world.youtube, "details", odd)
    done = world.run(LINK, *NOW)
    assert done.code == 1 and "ZeroDivisionError" in done.event("error")[0]["message"]
    assert world.files() == ["Lecture 1.md", "Lecture 2.md"]
    assert "surprise" in next((world.home / "logs").glob("*.log")).read_text()


@pytest.mark.parametrize("damage", ["", "{", '{"videos": 3}'])
def test_damaged_progress_uses_the_copy(world, damage):
    world.playlist(*[f"Lecture {n}" for n in range(1, 4)])
    world.run(LINK, *NOW)
    next((world.home / "runs").glob("*.json")).write_text(damage)
    world.youtube.calls.clear()
    assert world.run(LINK, *NOW).code == 0 and not world.fetched()


def test_lost_progress_is_worked_out_from_the_files(world):
    world.playlist(*[f"Lecture {n}" for n in range(1, 4)])
    world.run(LINK, *NOW)
    for file in (world.home / "runs").iterdir():
        file.unlink()
    for file in (world.home / "raw").iterdir():
        file.unlink()
    world.youtube.calls.clear()
    done = world.run(LINK, *NOW)
    assert done.code == 0 and not world.fetched() and len(world.files()) == 3


def test_someone_elses_folder_is_left_alone(world):
    (world.out / "Maths： part 1").mkdir()
    (world.out / "Maths： part 1" / "notes.txt").write_text("mine")
    world.playlist("Lecture 1")
    world.run(LINK, *NOW)
    assert world.files() == ["notes.txt"] and "Lecture 1.md" in world.files("Maths： part 1 (2)")


def test_a_deleted_file_stays_deleted_and_a_deleted_folder_comes_back(world):
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW)
    (world.out / "Maths： part 1" / "Lecture 1.md").unlink()
    world.youtube.calls.clear()
    world.run(LINK, *NOW)
    assert "Lecture 1.md" not in world.files()
    __import__("shutil").rmtree(world.out / "Maths： part 1")
    world.run(LINK, *NOW)
    assert len(world.files()) == 2 and not world.fetched()


def test_another_folder_gets_every_file_without_youtube(world, tmp_path):
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW)
    world.youtube.calls.clear()
    done = world.run(LINK, *NOW, "--out", str(tmp_path / "Study"))
    assert done.code == 0 and not world.fetched()
    assert len(list((tmp_path / "Study" / "Maths： part 1").iterdir())) == 2 == len(world.files())


def test_rebuild(world):
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW)
    folder = world.out / "Maths： part 1"
    (folder / "Lecture 1.md").write_text("my own notes")
    (folder / "Lecture 2.md").unlink()
    world.youtube.calls.clear()
    assert world.run("rebuild", str(folder)).code == 2
    done = world.run("rebuild", str(folder), "--yes")
    assert done.code == 0 and "Rebuilt 1 files. Kept 1 that you edited." in done.out and not world.youtube.calls
    assert world.read("Lecture 1.md") == "my own notes" and "sentence 1 of lecture 2" in world.read("Lecture 2.md")
    assert world.run("rebuild", "/nowhere", "--yes").code == 2


def test_large_runs_need_a_clear_yes(world):
    world.playlist(*[f"Lecture {n}" for n in range(1, 206)])
    done = world.run(LINK, *NOW)
    assert done.code == 2 and "--all" in done.event("error")[0]["message"] and not world.fetched()
    assert not list(world.out.iterdir())  # not even a folder is left
    done = world.run(LINK, *NOW, "--limit", "2")
    assert done.code == 0 and done.event("end")[0]["left"] == 203
    assert world.run(LINK, *NOW, "--all").event("end")[0]["saved"] == 205


def test_dry_run_saves_nothing(world, tmp_path):
    world.playlist("Lecture 1", "PRIVATE 2", "Lecture 3")
    done = world.run(LINK, *NOW, "--dry-run", "--out", str(tmp_path / "New"))
    assert done.code == 0 and [v["number"] for v in done.event("video")] == [1, 3] and done.event("video")[0]["result"] == "to_do"
    assert done.event("start")[0]["seconds_estimate"] == 50 and done.event("start")[0]["folder"] is None
    assert not (tmp_path / "New").exists() and not world.files() and not list((world.home / "runs").glob("*"))


def test_one_video(world):
    world.playlist("Lecture 5")
    link = "https://youtu.be/vid00000005"
    done = world.run(link, *NOW)
    assert done.code == 0 and [p.name for p in world.out.iterdir()] == ["Lecture 5.md"]
    assert (world.out / "Lecture 5.md").read_text().startswith("# Lecture 5\n\nA YouTube video by Open College.\n")
    both = f"https://www.youtube.com/watch?v=vid00000005&list={PL}"
    assert world.run(both, *NOW).code == 2
    assert world.run(both, *NOW, "--video").code == 0
    world.youtube.calls.clear()
    world.run(both, *NOW, "--playlist")
    assert world.files() == ["Lecture 5.md"] and not world.fetched()  # saved data is shared


def test_several_links_and_the_worst_result(world):
    world.playlist("Lecture 1")
    world.playlist("SILENT 2", key="PLother000000", title="Other")
    done = world.run(LINK, LINK.replace(PL, "PLother000000"), LINK.replace(PL, "PLmissing00000"), *NOW)
    assert done.code == 2 and len(done.event("end")) == 2 and "private, deleted or mistyped" in done.event("error")[0]["message"]


@pytest.mark.parametrize("args, code, says", [
    (["https://vimeo.com/1"], 2, "not a YouTube link"), ([], 2, "Give a link"), ([LINK, "--limit", "0"], 2, "from 1"),
    ([LINK, "--limit", "0"], 2, "from 1"), (["resume", "r99"], 2, 'no run "r99"'), (["status", "x"], 2, 'no run "x"'), (["guide", "x"], 2, "nothing after it"),
    (["rebuild"], 2, "Say which folder"), (["update"], 5, "not set up by the yt2md installer"), (["uninstall", "--yes"], 5, "not set up by"),
])
def test_wrong_use_says_what_to_do(world, args, code, says):
    done = world.run(*args)
    assert done.code == code and says in done.out
    done = world.run(*args, "--json")
    assert done.code == code and (says in done.event("error")[0]["message"])


def test_folder_that_cannot_be_used(world):
    world.playlist("Lecture 1")
    (world.out / "file").write_text("")
    done = world.run(LINK, *NOW, "--out", str(world.out / "file"))
    assert done.code == 5 and "is a file, not a folder" in done.event("error")[0]["message"]


def test_one_at_a_time(world):
    world.playlist("Lecture 1")
    other = store.Store(world.home)
    other.lock()
    done = world.run(LINK, *NOW)
    assert done.code == 5 and "another window" in done.event("error")[0]["message"]
    other.unlock()
    assert world.run(LINK, *NOW).code == 0


def test_looking_whether_it_runs_does_not_stop_it_from_starting(world):
    """`status` takes the lock for a moment. Whoever wants to work then waits that moment."""
    import threading
    other = store.Store(world.home)
    other.lock()
    threading.Timer(0.2, other.unlock).start()
    world.playlist("Lecture 1")
    assert world.run(LINK, *NOW).code == 0


def test_hundreds_of_commands_do_not_touch_the_log_of_a_run(world, monkeypatch):
    world.playlist("Lecture 1")
    world.run(LINK, *NOW)
    logs = world.home / "logs"
    first = next(logs.glob("run-*.log"))
    for _ in range(50):
        assert world.run("files", "--json").code == 0
    assert first.is_file() and sorted(p.name for p in logs.iterdir()) == ["commands.log", first.name]
    (logs / "commands.log").write_text("x" * 1_100_000)
    world.run("files")
    assert (logs / "commands.log").stat().st_size < 1000 and (logs / "commands.old.log").exists()
    # A log another yt2md has open cannot be deleted on Windows. That is no reason to stop.
    for n in range(40):
        (logs / f"run-20200101-0000{n:02}-1.log").write_text("old")
    unlink = Path.unlink
    monkeypatch.setattr(Path, "unlink", lambda self, **more: (_ for _ in ()).throw(PermissionError(13, "in use")) if self.name == "run-20200101-000000-1.log" else unlink(self, **more))
    assert world.run("https://youtu.be/vid00000002", *NOW).code == 0
    kept = sorted(p.name for p in logs.glob("run-*.log"))
    assert kept[0] == "run-20200101-000000-1.log" and len(kept) in (cli.LOGS, cli.LOGS + 1) and first.is_file()


def test_progress_is_saved_while_others_read_it(world):
    """On Windows a file somebody reads cannot be replaced at that moment. Here three other programs never stop reading."""
    import subprocess
    import sys
    files, stop = store.Store(world.home), world.home / "stop"
    run = files.new("playlist", PL, "Maths", world.out)
    run["videos"] = {f"vid{n:08}": store.new_video(f"vid{n:08}", "x" * 200, n) for n in range(300)}
    files.save(run)

    code = ("import sys; from pathlib import Path; from yt2md.store import Store\n"
            "home, seen = Path(sys.argv[1]), []\nprint('reading', flush=True)\n"
            "while not (home / 'stop').exists(): seen.append(len(Store(home).all()))\nprint(len(seen), seen.count(1))")
    readers = [subprocess.Popen([sys.executable, "-c", code, str(world.home)], stdout=subprocess.PIPE, text=True) for _ in range(3)]
    try:
        assert all(reader.stdout.readline() == "reading\n" for reader in readers)
        for n in range(40):
            run["title"] = f"Maths {n}"
            files.save(run)
    finally:
        stop.touch()
        told = [reader.communicate(timeout=20)[0].split() for reader in readers]
    assert files.all()[0]["title"] == "Maths 39"
    assert all(int(right) > int(looks) * 0.9 for looks, right in told), told


def test_other_commands_work_while_something_is_saved(world, tmp_path):
    other = store.Store(world.home)
    other.lock()
    try:
        assert world.run("remember", "study", str(tmp_path), "--json").code == 0 and world.run("forget", "study").code == 0 and world.run("files").code == 0
        error = world.run("organize", '{"A": ["x"]}', "--json").event("error")[0]
        assert error["kind"] == "busy" and error["next"][0]["run"] == "yt2md status --json"
    finally:
        other.unlock()


def test_status(world):
    assert world.run("status").out == "No runs yet.\n"
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW, "--limit", "1")
    line = world.run("status").out
    assert line.startswith("r1") and "1 of 2" in line and "1 left" in line
    seen = world.run("status", "--json")
    assert seen.events[0] == {"event": "now", "doing": None} and seen.event("run")[0]["left"] == 1
    assert seen.events[-1] == {"event": "status", "runs": 1, "unfinished": 1, "in_line": 0, "next": [{"why": "Continue", "run": "yt2md resume r1"}]}


def test_status_of_one_playlist_or_the_newest(world):
    """Somebody who saved hundreds of single videos does not want all of them again each time."""
    for n in range(1, 5):
        world.run(f"https://youtu.be/vid{n:08}", *NOW)
    assert [r["run"] for r in world.run("status", "--json").event("run")] == ["r4", "r3", "r2", "r1"]
    newest = world.run("status", "--limit", "1", "--json")
    assert [r["run"] for r in newest.event("run")] == ["r4"] and newest.event("status")[0]["runs"] == 4
    assert "and 3 more" in world.run("status", "--limit", "1").out
    assert [r["run"] for r in world.run("status", "R2", "r3", "--json").event("run")] == ["r2", "r3"]
    other = store.Store(world.home)
    other.lock()
    other.live({"run": "r4", "doing": "reading details"})
    try:
        said = world.run("status", "--limit", "1", "--json")
        assert said.events[0]["doing"] == "reading details" and said.events[-1]["next"][0]["run"] == "yt2md status --limit 1"
    finally:
        other.unlock()


def test_status_says_how_long_youtube_is_left_alone(world, monkeypatch):
    monkeypatch.setattr(engine, "REFUSED_WAITS", (600, 1800, 3600))
    store.Store(world.home).note_manners(until=time.time() + 1200)
    assert 1190 < world.run("status", "--json").events[0]["rest_left"] <= 1200
    assert "another 20 min" in world.run("status").out


def test_all_links_of_a_command_share_one_session(world, monkeypatch):
    """As when yt-dlp is given several links. A new visitor for every link is what looks odd."""
    made, init = [], world.youtube.__init__
    monkeypatch.setattr(world.youtube, "__init__", lambda self, *a, **k: (made.append(self), init(self, *a, **k))[1])
    world.playlist("Lecture 1", "Lecture 2")
    assert world.run(f"{LINK} https://youtu.be/vid00000003 https://youtu.be/vid00000004", *NOW).code == 0
    assert len(made) == 1 and world.youtube.calls.count(("close", None)) == 1  # at the end
    world.run(LINK, *NOW, "--lang", "hi")
    assert "Hindi" in world.read("Lecture 1 (2).md")


def test_nothing_to_continue_is_an_answer_too(world):
    assert world.run("resume", "--json").event("nothing_to_do")


def test_an_open_file_is_moved_whole_or_not_at_all(world, tmp_path, monkeypatch):
    """A plain move makes a copy when Windows refuses, and leaves it behind."""
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW)
    monkeypatch.setattr(store, "PATIENCE", 0)
    rename, unlink = os.rename, os.unlink

    def open_elsewhere(old, *_, **__):
        raise PermissionError(13, "in use", str(old))
    monkeypatch.setattr(os, "rename", open_elsewhere)
    done = world.run("move", "vid00000001", "--to", "Week 1", "--json")
    assert done.code == 5 and done.event("error")[0]["changed"] == 0 and not list(world.out.rglob("Week 1/*.md")) and "Lecture 1.md" in world.files()

    def other_drive(old, new):
        raise OSError(errno.EXDEV, "another drive")
    monkeypatch.setattr(os, "rename", other_drive)
    monkeypatch.setattr(os, "unlink", lambda path, **more: open_elsewhere(path) if str(path).endswith("Maths： part 1/Lecture 1.md".replace("/", os.sep)) else unlink(path, **more))
    assert world.run("move", "vid00000001", "--to", "Week 1").code == 5 and not list(world.out.rglob("Week 1/*.md")) and "Lecture 1.md" in world.files()
    monkeypatch.setattr(os, "unlink", unlink)
    assert world.run("move", "vid00000001", "--to", "Week 1").code == 0 and [p.name for p in world.out.rglob("Week 1/*.md")] == ["Lecture 1.md"]
    monkeypatch.setattr(os, "rename", rename)
    assert world.run("move", "vid00000001", "--to", "Week 2").code == 0 and "Lecture 1.md" not in world.files()


def test_ctrl_c_between_two_files(world, monkeypatch):
    """Moving stops where every file is known to be, and says how far it came."""
    from yt2md import saved
    world.playlist(*[f"Lecture {n}" for n in range(1, 7)])
    world.run(LINK, *NOW)
    move, moved = saved.move, []

    def pressed(file, folder, files):
        moved.append(file)
        if len(moved) == 2:
            signal.raise_signal(signal.SIGINT)
        return move(file, folder, files)
    monkeypatch.setattr(saved, "move", pressed)
    done = world.run("move", *[f"vid{n:08}" for n in range(1, 7)], "--to", "Week 1", "--json")
    error = done.event("error")[0]
    assert done.code == 130 and (error["kind"], error["changed"]) == ("stopped", 2) and "2 files were moved" in error["message"]
    monkeypatch.setattr(saved, "move", move)
    assert {Path(f["file"]).name: Path(f["folder"]).name for f in world.run("files", "--json").event("file")} == {
        f"Lecture {n}.md": "Week 1" if n < 3 else "Maths： part 1" for n in range(1, 7)}


@pytest.mark.parametrize("how", ["the command", "the question at the start", "after everything failed"])
def test_ctrl_c_never_cuts_an_update_in_two(world, monkeypatch, how):
    """uv would be ended together with yt2md, and leave a program with half its parts."""
    done = []

    def update(ui, home):
        signal.raise_signal(signal.SIGINT)
        done.append(1)
        return 0
    monkeypatch.setattr(system, "update", update)
    monkeypatch.setattr(system, "managed", lambda home: True)
    monkeypatch.setattr(system, "ytdlp_age", lambda: 99)
    if how == "the command":
        assert world.run("update").code == 0 and done
        return
    app = cli.App(cli.parser().parse_args([]), world.youtube)
    monkeypatch.setattr(app.ui, "yes", lambda *_: True)
    monkeypatch.setattr("subprocess.run", lambda *_, **__: signal.raise_signal(signal.SIGINT) or type("Ended", (), {"returncode": 0}))
    before = signal.signal(signal.SIGINT, app.stop)
    try:
        app.offer_update() if "start" in how else app.update_and_continue({"run": "r1"})
    finally:
        signal.signal(signal.SIGINT, before)
    assert done


def test_a_rebuild_that_stops_halfway_goes_on_the_next_time(world, monkeypatch):
    """What it wrote before it stopped must not look as if a person had edited it."""
    from yt2md import render
    world.playlist("Lecture 1", "Lecture 2", "Lecture 3")
    world.run(LINK, *NOW)
    folder, details = str(world.out / "Maths： part 1"), render.details
    monkeypatch.setattr(render, "details", lambda raw: [*details(raw), "- New: yes"])
    write = store.write_file

    def full(path, content):
        if path.name == "Lecture 3.md":
            raise OSError(28, "No space left on device")
        write(path, content)
    monkeypatch.setattr(store, "write_file", full)
    assert world.run("rebuild", folder, "--yes").code == 5
    monkeypatch.setattr(store, "write_file", write)
    monkeypatch.setattr(render, "details", lambda raw: [*details(raw), "- New: very"])
    done = world.run("rebuild", folder, "--yes", "--json").event("rebuild")[0]
    assert (done["written"], done["kept"]) == (3, 0) and all("- New: very" in world.read(name) for name in world.files())


def test_the_language_is_remembered_by_resume(world):
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW, "--limit", "1", "--lang", "hi")
    world.run("resume", *NOW)
    assert {json.loads(f.read_text(encoding="utf-8"))["lang"] for f in world.home.glob("raw/*.json")} == {"hi"}


def test_another_language_later_makes_a_second_file(world):
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW)
    before = world.read("Lecture 1.md")
    done = world.run(LINK, *NOW, "--lang", "hi")
    assert done.code == 0 and world.files() == ["Lecture 1 (2).md", "Lecture 1.md", "Lecture 2 (2).md", "Lecture 2.md"]
    assert "Captions: Hindi" in world.read("Lecture 1 (2).md") and world.read("Lecture 1.md") == before
    world.youtube.calls.clear()
    world.run(LINK, *NOW, "--lang", "hi")
    world.run(LINK, *NOW)
    assert not world.fetched() and len(world.files()) == 4
    listed = world.run("files", "--json").event("file")
    assert sorted((Path(f["file"]).name, f["language"]) for f in listed) == [("Lecture 1 (2).md", "Hindi"), ("Lecture 1.md", "English"), ("Lecture 2 (2).md", "Hindi"), ("Lecture 2.md", "English")]
    # By its code or title the newest is meant, by its path the other one.
    world.run("move", "vid00000001", "--to", "Hindi")
    world.run("move", str(world.out / "Maths： part 1/Lecture 1.md"), "--to", "English")
    assert {Path(f["file"]).relative_to(world.out / "Maths： part 1").as_posix(): f["language"] for f in world.run("files", "--json").event("file")} == {
        "Hindi/Lecture 1 (2).md": "Hindi", "English/Lecture 1.md": "English", "Lecture 2 (2).md": "Hindi", "Lecture 2.md": "English"}


def test_doctor(world):
    done = world.run("doctor", "--json")
    seen = done.events[0]
    assert seen["event"] == "doctor" and set(seen["parts"]) == {"yt-dlp", "youtube-transcript-api", "Rich"}
    text = json.dumps(seen) + world.run("doctor").out
    import getpass
    import socket
    assert socket.gethostname() not in text and str(Path.home()) not in text
    assert getpass.getuser() == "root" or getpass.getuser() not in text


def test_the_log_names_no_one():
    import logging

    from yt2md.cli import Private
    line = Private("%(message)s").format(logging.LogRecord("x", 10, "", 1, f"{Path.home()}/a https://x/?ip=1.2.3.4&b=1", (), None))
    assert line == "~/a https://x/?ip=...&b=1"


def test_the_log_names_no_one_on_windows(monkeypatch):
    """There, one folder is written in many ways: Python doubles every \\ in its error messages."""
    import logging
    from pathlib import PureWindowsPath

    from yt2md.cli import Private
    home = PureWindowsPath(r"C:\Users\Vera Name")
    monkeypatch.setattr(cli, "Path", type("P", (), {"home": staticmethod(lambda: home)}))
    for said in (str(home / "a.md"), str(PermissionError(13, "denied", str(home / "a.md"))), "c:/users/vera name/a.md", repr(str(home / "a.md"))):
        line = Private("%(message)s").format(logging.LogRecord("x", 10, "", 1, said, (), None))
        assert "vera" not in line.lower() and "~" in line and "a.md" in line, line


def test_same_failure_is_recognised_across_videos():
    assert engine.signature("ERROR: [youtube] vid00000001: odd") == engine.signature("ERROR: [youtube] abcdefghijk: odd")


def test_backup_refused_is_not_youtube_refusing_us(world, monkeypatch):
    world.playlist("NOCAPS 1", "Lecture 2")

    def refused(self, vid):
        raise NetworkProblem("the backup tool was refused")
    monkeypatch.setattr(world.youtube, "backup", refused)
    done = world.run(LINK, *NOW)
    assert done.code == 3 and not done.event("wait") and done.event("end")[0]["saved"] == 1


def test_uv_messages_are_explained():
    assert "secure connection" in system.explain_uv("error: invalid peer certificate")
    assert "internet" in system.explain_uv("error sending request for url")
    assert "disk is full" in system.explain_uv("No space left on device (os error 28)")


def test_the_file_name_is_the_title(world):
    """Whatever the title holds, on the real disk of this system."""
    titles = ["What is AI? | Lecture: 1", "C:\\temp \"quoted\" <b>*</b> 50/50 2", ".NET basics 3", "गणित का परिचय: भाग 4", "ما هو الذكاء؟ 5", "👩‍🔬 Science… 6",
              "Same title 7", "x" * 97 + " 8", "Playlist overview 9", "Ends with dots... 10"]
    world.playlist(*titles, *titles[6:7])
    done = world.run(LINK, "--yes", "--json")
    assert done.code == 0 and done.event("end")[0]["saved"] == 10
    assert set(world.files()) == {"What is AI？ ｜ Lecture： 1.md", "C：⧹temp ＂quoted＂ ＜b＞＊＜⧸b＞ 50⧸50 2.md", "．NET basics 3.md", "गणित का परिचय： भाग 4.md", "ما هو الذكاء؟ 5.md",
                                  "👩‍🔬 Science… 6.md", "Same title 7.md", "x" * 97 + " 8.md", "Playlist overview 9.md", "Ends with dots... 10.md"}
    for title in titles:
        name = next(v["file"] for v in done.event("video") if v["title"] == title)
        assert world.read(name).startswith(f"# {title}\n\n")


def test_two_videos_with_one_title_both_get_a_file(world, monkeypatch):
    world.playlist("Lecture 1", "Lecture 2", "Lecture 3")
    details = world.youtube.details
    monkeypatch.setattr(world.youtube, "details", lambda self, v: {**details(self, v), "title": "lecture" if v.endswith("2") else "Other" if v.endswith("3") else "Lecture"})
    world.run(LINK, "--yes")
    assert world.files() == ["Lecture.md", "Other.md", "lecture (2).md"]


def test_hundreds_of_videos_in_one_go(world):
    world.playlist(*(f"Lecture {n}" for n in range(1, 401)))
    done = world.run(LINK, "--yes", "--all", "--json")
    assert done.code == 0 and done.event("end")[0]["saved"] == 400 and len(world.files()) == 400


def test_a_drive_that_goes_away_while_a_name_is_chosen(world, monkeypatch):
    """Windows fails even the question whether a file exists, when its drive was just pulled out."""
    world.playlist(*(f"Lecture {n}" for n in range(1, 8)))
    exists, gone = Path.exists, []

    def asked(path, **more):
        if path.name == "Lecture 3.md" or gone and world.out in path.parents:
            gone.append(path)
            raise OSError(1167, "The device is not connected")
        return exists(path, **more)
    monkeypatch.setattr(Path, "exists", asked)
    done = world.run(LINK, "--yes", "--json")
    monkeypatch.setattr(Path, "exists", exists)
    assert done.code == 5 and "Cannot write to" in done.event("end")[0]["message"], done.out + done.err
    done = world.run("resume", "--yes", "--json")
    assert done.code == 0 and done.event("end")[0]["saved"] == 7 and len(world.files()) == 7
    assert len(world.fetched()) == 7  # what was fetched before is not fetched again


def test_a_drive_that_goes_away_at_any_moment(world, monkeypatch):
    """Every time the folder is touched, once each, is the moment the drive disappears."""
    import builtins
    import logging
    import os
    import shutil
    titles = [f"Lecture {n}" for n in range(1, 8)]
    touched, gone_at = 0, 0

    def may_go(real, *, which=0):
        def wrapped(*args, **more):
            nonlocal touched
            if world.out in Path(str(args[which])).parents and str(args[which]) != str(world.out):
                touched += 1
                if gone_at and touched >= gone_at:
                    raise OSError(1167, "The device is not connected")
            return real(*args, **more)
        return wrapped

    def run(*args):
        with monkeypatch.context() as patch:
            patch.setattr(Path, "exists", may_go(Path.exists))
            patch.setattr(Path, "mkdir", may_go(Path.mkdir))
            patch.setattr(Path, "unlink", may_go(Path.unlink))
            patch.setattr(os, "replace", may_go(os.replace, which=1))
            patch.setattr(builtins, "open", may_go(open))
            return world.run(*args)

    world.playlist(*titles)
    run(LINK, "--yes", "--json")
    moments = touched
    assert moments >= 30
    codes = set()
    for gone_at in range(1, moments + 1):
        shutil.rmtree(world.out)
        world.out.mkdir()
        for handler in logging.getLogger("yt2md").handlers:
            handler.close()  # Windows does not delete an open log
        shutil.rmtree(world.home)
        touched = 0
        codes.add((done := run(LINK, "--yes", "--json")).code)
        assert done.code in (0, 5), (gone_at, done.out, done.err)
        done = world.run(LINK, "--yes", "--json")
        assert done.code == 0, (gone_at, done.out, done.err)
        assert world.files() == [f"{t}.md" for t in titles], gone_at
    assert 5 in codes


def test_what_a_killed_yt2md_was_writing_is_cleaned_up(world):
    """Pulling the plug in the middle of writing leaves a temporary file. The next write of the same file removes it."""
    import os
    folder = world.out / "Course"
    folder.mkdir()
    old, fresh, other, mine = (folder / name for name in (".Lecture [1].md.123.tmp", ".Lecture [1].md.456.tmp", ".Lecture 2.md.123.tmp", ".Lecture [1].md.mine.tmp"))
    for file in (old, fresh, other, mine):
        file.write_text("half")
    for file in (old, other, mine):
        os.utime(file, (time.time() - 100,) * 2)
    store.write_file(folder / "Lecture [1].md", "whole")
    assert sorted(p.name for p in folder.iterdir()) == sorted([fresh.name, other.name, mine.name, "Lecture [1].md"])


def test_uninstalling_after_a_kill_leaves_nothing(world, monkeypatch):
    monkeypatch.setattr(system, "managed", lambda home: True)
    monkeypatch.setattr(system, "shortcut_files", lambda: [])
    monkeypatch.setattr(system, "remove_from_path", lambda home: None)
    if system.os.name == "nt":
        pytest.skip("a helper does it on Windows, see windows/pc.py and full.py")
    world.run("remember", "study", str(world.out))
    (world.home / ".now.json.123.tmp").write_text("{")
    assert world.run("uninstall", "--yes").code == 0 and not world.home.exists()


# --- links that are given while others are being saved ---

def test_links_given_meanwhile_join_the_running_visit(tmp_path):
    """Two commands of an assistant, a moment apart. YouTube sees one visitor, and nobody is told to come back later."""
    import subprocess
    import sys
    down = tmp_path / "Downloads"
    down.mkdir()
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "YT2MD_HOME": str(tmp_path / "tool"),
           "YT2MD_FAKE": json.dumps({"plan": {PL: {"title": "Maths", "videos": [f"Lecture {n}" for n in range(1, 5)]}}, "downloads": str(down), "company": 2})}

    def yt2md(*args):
        return subprocess.Popen([sys.executable, Path(__file__).with_name("fake.py"), *args, "--yes", "--json"], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    first = yt2md(LINK)
    said = [json.loads(first.stdout.readline()) for _ in range(2)]
    assert [e["event"] for e in said] == ["start", "video"]
    wrong = yt2md(f"https://www.youtube.com/watch?v=vid00000007&list={PL}")  # a mistake is said at once, to whoever made it
    assert json.loads(wrong.communicate(timeout=40)[0])["kind"] == "input" and wrong.returncode == 2
    joined = [yt2md(f"https://youtu.be/vid0000000{n}", "--out", str(tmp_path / "Other"), "--folder", f"Week {n}") for n in (7, 8)]
    for n, process in enumerate(joined, 1):
        told = json.loads(process.communicate(timeout=40)[0])
        assert process.returncode == 0 and (told["event"], told["links"]) == ("joined", 1) and told["place"] in (1, 2), told
    said += [json.loads(line) for line in first.communicate(timeout=60)[0].splitlines()]
    assert first.returncode == 0 and [e["saved"] for e in said if e["event"] == "end"] == [4, 1, 1]
    assert sorted(p.relative_to(tmp_path / "Other").as_posix() for p in (tmp_path / "Other").rglob("*.md")) == ["Week 7/Lecture 7.md", "Week 8/Lecture 8.md"]
    assert not list((tmp_path / "tool/runs").glob("*.job")) and not (tmp_path / "tool/now.json").exists()


def waiting_line(world, *links, **options):
    files = store.Store(world.home)
    files.join({"links": [[None, link] for link in links], "options": options})
    return files


def given_meanwhile(world, *wanted, **more):
    """As `join` writes it down, with every option."""
    from yt2md import cli
    files = store.Store(world.home)
    files.prepare()
    blank = vars(cli.parser().parse_args([]))
    files.join({"links": [list(w) for w in wanted], "options": {**{k: blank[k] for k in cli.PASSED_ON}, "out": str(world.out), **more}})
    return files


def test_a_dry_run_saves_nothing_of_what_is_in_line(world):
    files = given_meanwhile(world, (None, "vid00000002"))
    done = world.run("https://youtu.be/vid00000001", "--dry-run", *NOW)
    assert done.code == 0 and [v["result"] for v in done.event("video")] == ["to_do"]
    assert not world.fetched() and len(files.line()) == 1 and not list(world.out.rglob("*.md"))
    world.run("https://youtu.be/vid00000001", *NOW)
    assert world.fetched() == ["vid00000001", "vid00000002"] and not files.line()


def test_the_computer_stays_awake_while_a_playlist_is_waited_for(world, monkeypatch):
    import contextlib
    from yt2md import system
    awake, waits = [], []

    @contextlib.contextmanager
    def stays():
        awake.append(1)
        try:
            yield
        finally:
            awake.pop()
    monkeypatch.setattr(system, "awake", stays)
    monkeypatch.setattr(engine, "REST", 3600)
    monkeypatch.setattr(engine.Engine, "pause", lambda self, seconds, reason=None: waits.append((reason, len(awake))) if reason else None)
    files = store.Store(world.home)
    files.note_manners(refused=time.time(), until=time.time() + 600, times=1, slower=2, calm=0)
    world.playlist("Lecture 1")
    world.run(LINK, *NOW)
    assert waits and set(waits) == {("youtube_refusing", 1)} and not awake


def test_status_tells_which_joined_links_could_not_be_saved(world, monkeypatch):
    """The command that gave them ended long ago, and only the running one has said why."""
    files = given_meanwhile(world, ("PLdoesnotexist000", None), (None, "vid00000002"))
    given_meanwhile(world, ("PLneitherthisone0", None))
    world.run("https://youtu.be/vid00000001", *NOW)
    told = world.run("status", "--json")
    assert [e["url"][-17:] for e in told.event("not_done")] == ["PLdoesnotexist000", "PLneitherthisone0"] and world.fetched() == ["vid00000001", "vid00000002"]
    assert all("private, deleted or mistyped" in e["message"] and set(e) == {"event", "url", "kind", "message"} for e in told.event("not_done"))
    assert "not saved: https://www.youtube.com/playlist?list=PLdoesnotexist000" in world.run("status").out
    assert not world.run("status", "r1", "--json").event("not_done")
    world.run("https://www.youtube.com/playlist?list=PLdoesnotexist000", "--dry-run", *NOW)
    assert len(files.not_done()) == 2
    world.run("https://www.youtube.com/playlist?list=PLdoesnotexist000", *NOW)  # who tries it again sees the answer
    assert [e["url"][-17:] for e in files.not_done()] == ["PLneitherthisone0"]
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 2 * 86400)
    assert not files.not_done()


def test_what_was_given_at_the_very_last_moment_is_done_too(world, monkeypatch):
    unlock, given = store.Store.unlock, []

    def at_the_end(self):
        unlock(self)
        if not given:
            given.append(waiting_line(world, "vid00000002"))
    monkeypatch.setattr(store.Store, "unlock", at_the_end)
    done = world.run("https://youtu.be/vid00000001", *NOW)
    assert done.code == 0 and world.fetched() == ["vid00000001", "vid00000002"] and not given[0].line()


def test_what_the_other_one_has_done_already_is_said_too(world, monkeypatch):
    """The running one can be faster than the command that joined it takes to look again. Then there is nothing left to do, but an answer to give."""
    other = store.Store(world.home)
    other.lock()
    other.joins = True
    other.live(None)
    join = store.Store.join

    def done_at_once(self, job):
        file = join(self, job)
        file.unlink()
        other.unlock()
        return file
    monkeypatch.setattr(store.Store, "join", done_at_once)
    done = world.run("https://youtu.be/vid00000001", *NOW)
    assert done.code == 0 and [e["event"] for e in done.events] == ["joined"] and not world.fetched()


def test_the_line_goes_on_after_a_link_that_does_not_exist(world):
    files = waiting_line(world, "vid00000002")
    done = world.run("https://www.youtube.com/playlist?list=PLmissing00000", *NOW)
    assert done.code == 2 and done.event("error") and world.fetched() == ["vid00000002"] and not files.line()


def test_what_could_not_be_done_stays_in_the_line(world):
    """Stopped, or refused for good: `status` says so, and `resume` goes on with it."""
    files = waiting_line(world, "vid00000002", folder="Later")
    world.youtube.blocks = 99
    assert world.run("https://youtu.be/vid00000001", *NOW).code == 4 and len(files.line()) == 1
    assert world.run("status", "--json").event("status")[0]["in_line"] == 1 and "1 more was given" in world.run("status").out
    world.youtube.blocks = 0
    done = world.run("resume", *NOW)
    assert done.code == 0 and not files.line() and world.fetched()[-2:] == ["vid00000001", "vid00000002"] and (world.out / "Later/Lecture 2.md").is_file()
    files = waiting_line(world, "vid00000003")
    assert world.run("resume", *NOW).code == 0 and not files.line() and world.fetched()[-1] == "vid00000003"  # also when no run is unfinished


def test_joining_somebody_who_has_only_just_begun(world):
    """It has the lock, but has not yet said that it takes more links. Nobody is sent away for that."""
    import threading
    other = store.Store(world.home)
    other.lock()

    def a_moment_later():
        time.sleep(1.5)  # longer than `alone` waits for the lock
        other.joins = True
        other.live(None)
    begins = threading.Thread(target=a_moment_later)
    begins.start()
    done = world.run("https://youtu.be/vid00000001", *NOW)
    begins.join()
    other.unlock()
    assert done.code == 0 and [e["event"] for e in done.events] == ["joined"] and len(other.line()) == 1


def test_what_a_crash_left_behind_takes_no_links(world, monkeypatch):
    """A saver was killed, and now files are being moved: that is not somebody to give links to."""
    from yt2md import cli
    monkeypatch.setattr(cli, "PATIENCE", 0.2)
    crashed = store.Store(world.home)
    crashed.prepare()
    crashed.joins = True
    crashed.live({"doing": "asking YouTube"})
    with cli._Alone(store.Store(world.home)):
        done = world.run("https://youtu.be/vid00000001", *NOW)
    assert done.code == 5 and done.event("error")[0]["kind"] == "busy" and not crashed.line()


def test_no_link_in_line_is_ever_lost(world, monkeypatch):
    """Two commands in the same moment, and a note that cannot be read just now, as on Windows while an antivirus looks at it."""
    monkeypatch.setattr(time, "time_ns", lambda: 1)
    pids = iter([11, 12])
    with monkeypatch.context() as patch:
        patch.setattr(store.os, "getpid", lambda: next(pids, 13))
        files = store.Store(world.home)
        for n in (2, 3):
            files.prepare()
            files.join({"links": [[None, f"vid0000000{n}"]], "options": {}})
    assert len(files.line()) == 2
    read = Path.read_bytes
    monkeypatch.setattr(store, "PATIENCE", 0)
    monkeypatch.setattr(Path, "read_bytes", lambda self: (_ for _ in ()).throw(PermissionError(13, "in use")) if self.suffix == ".job" else read(self))
    assert world.run("https://youtu.be/vid00000001", *NOW).code == 0 and world.fetched() == ["vid00000001"] and len(files.line()) == 2
    monkeypatch.setattr(Path, "read_bytes", read)
    assert world.run("resume", *NOW).code == 0 and world.fetched() == ["vid00000001", "vid00000002", "vid00000003"] and not files.line()


def test_a_damaged_line_ends_nobody(world, monkeypatch):
    files = waiting_line(world, "vid00000002")
    files.line()[0].write_text("{")
    assert world.run("https://youtu.be/vid00000001", *NOW).code == 0 and not files.line()
    (files.runs / "next-1.job").write_text('{"links": [["a", "b", "c"]], "options": {}}')
    assert world.run("https://youtu.be/vid00000003", *NOW).code == 1 and not files.line()  # once, and not every time from now on
    assert world.run("https://youtu.be/vid00000004", *NOW).code == 0


def test_only_somebody_who_saves_can_be_joined(world, monkeypatch):
    """Not somebody who is updating, or a window that waits for an answer."""
    monkeypatch.setattr("yt2md.cli.PATIENCE", 0.2)
    other = store.Store(world.home)
    other.lock()
    try:
        done = world.run("https://youtu.be/vid00000001", *NOW)
        assert done.code == 5 and done.event("error")[0]["kind"] == "busy" and not other.line()
        other.joins = True
        other.live(None)
        assert world.run("https://youtu.be/vid00000001", *NOW, "--dry-run").event("error")[0]["kind"] == "busy"
        (world.out / "file").write_text("")
        assert world.run("https://youtu.be/vid00000001", *NOW, "--out", str(world.out / "file")).code == 5 and not other.line()
        done = world.run("https://youtu.be/vid00000001 https://vimeo.com/1", *NOW)
        assert done.code == 3 and done.event("joined")[0]["links"] == 1 and len(other.line()) == 1
        assert "does this next" in world.run("https://youtu.be/vid00000002", "--yes").out
    finally:
        other.unlock()


def test_a_failed_move_leaves_no_empty_folder(world, monkeypatch):
    world.playlist("Lecture 1")
    world.run(LINK, *NOW)
    monkeypatch.setattr(store, "carry", lambda *_: (_ for _ in ()).throw(PermissionError(13, "in use")))
    assert world.run("move", "vid00000001", "--to", "A/B/C").code == 5 and not (world.out / "Maths： part 1/A").exists()


def test_status_names_the_run_that_was_worked_on_last(world):
    """Moving files of another run does not make that one the newest."""
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW, "--limit", "1")
    world.youtube.blocks = 99
    world.run("https://youtu.be/vid00000007", *NOW)
    world.run("move", "vid00000001", "--to", "Week 1")
    seen = world.run("status", "--json")
    assert [r["run"] for r in seen.event("run")] == ["r2", "r1"] and seen.event("status")[0]["next"][0]["run"] == "yt2md resume r2"


def test_status_says_that_it_waits_for_the_internet(world, monkeypatch):
    seen = []
    monkeypatch.setattr(engine.Engine, "pause", lambda self, s, why=None: seen.append(json.loads((world.home / "now.json").read_text())["doing"]))
    answers = iter([False, True])
    monkeypatch.setattr(engine, "online", lambda: next(answers, True))
    world.youtube.offline = 1
    assert world.run("https://youtu.be/vid00000001", *NOW).code == 0 and "waiting: no_internet" in seen


def test_a_line_that_can_never_be_done_is_given_up(world):
    (world.out / "file").write_text("")
    files = waiting_line(world, "vid00000002", out=str(world.out / "file"))
    codes = [world.run(f"https://youtu.be/vid0000000{n}", *NOW).code for n in (3, 4, 5, 6)]
    assert codes == [5, 5, 5, 0] and not files.line() and "vid00000002" not in world.fetched()


def test_the_other_one_ends_while_it_is_asked(world, monkeypatch):
    """It was busy a moment ago, and is not any more."""
    enter, first = cli._Alone.__enter__, []

    def busy_once(self):
        if not first:
            first.append(1)
            raise cli.Problem(5, "busy", "busy")
        return enter(self)
    monkeypatch.setattr(cli._Alone, "__enter__", busy_once)
    done = world.run("https://youtu.be/vid00000001", *NOW)
    assert done.code == 0 and world.fetched() == ["vid00000001"] and done.event("end") and not done.event("joined")


@pytest.mark.parametrize("round_", range(3))
def test_eight_commands_in_the_same_moment(tmp_path, round_):
    """Real programs, on the real disk of this system: every link is done exactly once, and every command gives an answer."""
    import subprocess
    import sys
    (tmp_path / "Downloads").mkdir()
    env = {**os.environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "YT2MD_HOME": str(tmp_path / "tool"),
           "YT2MD_FAKE": json.dumps({"plan": {}, "downloads": str(tmp_path / "Downloads"), "delay": 0.05})}
    all_of_them = [subprocess.Popen([sys.executable, Path(__file__).with_name("fake.py"), f"https://youtu.be/vid000000{n}", "--yes", "--json"], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) for n in range(10, 18)]
    said = [[json.loads(line) for line in process.communicate(timeout=120)[0].splitlines()] for process in all_of_them]
    assert all(process.returncode == 0 for process in all_of_them) and all(said), said
    assert sorted(e["id"] for lines in said for e in lines if e["event"] == "video") == [f"vid000000{n}" for n in range(10, 18)]
    assert len(list((tmp_path / "Downloads").glob("*.md"))) == 8 and not list((tmp_path / "tool/runs").glob("*.job"))


def test_english_unless_somebody_says_otherwise(world):
    """And never silently another language: what has no English is named, with the language that is there."""
    world.playlist("Lecture 1", "Lecture NOENGLISH 2", "Lecture HINDI 3")
    done = world.run(LINK, *NOW)
    assert done.code == 3 and [(v["result"], v.get("language"), v.get("spoken"), v.get("reason"), v.get("instead")) for v in done.event("video")] == [
        ("saved", "English", "English", None, None), ("listed", None, None, "other_language", "Hindi"), ("skipped", None, None, "other_speaker", "Hindi")]
    end = done.event("end")[0]
    assert end["missing"] == [{"number": 2, "id": "vid00000002", "title": "Lecture NOENGLISH 2", "result": "listed", "reason": "other_language", "instead": "Hindi"},
                              {"number": 3, "id": "vid00000003", "title": "Lecture HINDI 3", "result": "skipped", "reason": "other_speaker", "instead": "Hindi"}]
    assert [c[1] for c in world.youtube.calls if c[0] == "captions"] == [1] and not [c for c in world.youtube.calls if c[0] == "backup"]
    said = world.run("status").out
    assert "has no captions in the wanted language (Hindi)" in said and "so its captions are a translation (Hindi)" in said
    step = next(s["run"] for s in end["next"] if "--spoken any" in s["run"])  # the person wants the translation all the same
    world.youtube.calls = []
    assert [(v["result"], v.get("language"), v.get("spoken")) for v in world.run(*step.split()[1:], *NOW).event("video")] == [("saved", "English", "Hindi")]
    assert world.fetched() == ["vid00000003"] and "- Spoken: Hindi\n- Captions: English, written by a person" in world.read("Lecture HINDI 3.md")
    step = next(s["run"] for s in end["next"] if "--lang any" in s["run"])
    world.youtube.calls = []
    done = world.run(*step.split()[1:], *NOW)  # what `next` says
    assert done.code == 0 and world.fetched() == ["vid00000002"] and [v["language"] for v in done.event("video")] == ["Hindi"]


def test_only_videos_whose_speaker_speaks_english(world):
    """Not a Hindi speaker with captions in English."""
    world.playlist("Lecture 1", "Lecture HINDI 2", "Lecture NOENGLISH 3")
    done = world.run(LINK, "--spoken", "English", *NOW)
    assert done.code == 3 and [(v["result"], v.get("reason"), v.get("instead")) for v in done.event("video")] == [
        ("saved", None, None), ("skipped", "other_speaker", "Hindi"), ("listed", "other_language", "Hindi")]
    assert [c[1] for c in world.youtube.calls if c[0] == "captions"] == [1]  # nobody asks for captions that are not wanted
    assert "another language is spoken, so its captions are a translation (Hindi)" in world.run("status").out
    world.youtube.calls = []
    assert world.run(LINK, *NOW).code == 0 and not world.fetched()  # it stays so for this playlist
    done = world.run("resume", "r1", "--spoken", "any", *NOW)
    assert done.code == 0 and world.fetched() == ["vid00000002"] and [(v["result"], v.get("reason")) for v in done.event("video")] == [("saved", None)]
    world.youtube.calls = []  # who names another language wants the captions in it, whoever speaks
    assert [(v["language"], v["spoken"]) for v in world.run("https://youtu.be/vid00000009", "--lang", "hi", *NOW).event("video")] == [("Hindi", "English")]


def test_language_and_speaker_are_remembered(world, monkeypatch):
    monkeypatch.chdir(world.out)
    assert world.run("remember", "spoken", "english", "--json").event("remembered")[0]["value"] == "en"
    assert world.run("remember", "lang", "Hindi", "--json").event("remembered")[0]["value"] == "hi"
    world.playlist("Lecture 1", "Lecture HINDI 2")
    done = world.run(LINK, *NOW)
    assert [(v.get("language"), v.get("reason")) for v in done.event("video")] == [("Hindi", None), (None, "other_speaker")]
    assert world.run("https://youtu.be/vid00000005", "--lang", "en", "--spoken", "any", *NOW).event("video")[0]["language"] == "English"
    wrong = world.run("remember", "lang", "gibberish", "--json")
    assert wrong.code == 2 and "is no language" in wrong.event("error")[0]["message"] and world.run(LINK, "--lang", "1", *NOW).code == 2
    assert world.run("https://youtu.be/vid00000006", "--out", "lang", *NOW).event("end")[0]["folder"].endswith("lang")  # no name of a folder
    assert world.run("forget", "lang").code == 0 and world.run("https://youtu.be/vid00000007", *NOW).event("video")[0]["language"] == "English"


def test_what_was_saved_before_languages_were_noted(world):
    """By version 0.6: no code, no speaker. Saying English now makes no second file and asks YouTube nothing."""
    world.playlist("Lecture 1", "Lecture 2")
    world.run(LINK, *NOW)
    for file in world.home.glob("raw/*.json"):
        raw = json.loads(file.read_text(encoding="utf-8"))
        del raw["spoken"], raw["captions"]["code"]
        file.write_text(json.dumps({**raw, "lang": None}), encoding="utf-8")
    world.youtube.calls = []
    assert world.run(LINK, "--lang", "en", *NOW).code == 0 and not world.fetched() and len(world.files()) == 2
    other = world.run("https://youtu.be/vid00000001", "--folder", "Other", "--spoken", "any", *NOW)
    assert other.event("video")[0]["spoken"] is None and not world.fetched()
    world.run("https://youtu.be/vid00000002", "--folder", "Other", *NOW)  # here it matters who speaks, so it is asked
    assert world.fetched() == ["vid00000002"]


def test_the_rest_of_a_long_command_is_not_forgotten(world, monkeypatch):
    """Seen in a rehearsal: YouTube refused in the middle of many single links, and resume got one of five."""
    asked = []
    real = world.youtube.details

    def refusing(self, vid):
        asked.append(vid)
        if len(asked) > 2 and len(asked) < 9:
            from yt2md.youtube import Blocked
            raise Blocked("Sign in to confirm you're not a bot")
        return real(self, vid)
    monkeypatch.setattr(world.youtube, "details", refusing)
    links = [f"https://youtu.be/vid0000000{n}" for n in range(1, 6)]
    done = world.run(*links, "--folder", "Week 1", *NOW)
    files = given_meanwhile(world, (None, "vid00000009"))
    assert done.code == 4 and len(files.line()) == 2 and not files.left_behind()
    assert world.run("status", "--json").event("status")[0]["in_line"] == 2
    asked[:] = [""] * 9
    assert world.run("resume", *NOW).code == 0 and not files.line()
    assert world.files("Week 1") == [f"Lecture {n}.md" for n in range(1, 6)] and asked[9:] == ["vid00000003", "vid00000004", "vid00000005", "vid00000009"]  # those before come first


def test_a_killed_command_leaves_its_links(world):
    files = store.Store(world.home)
    files.keep({"links": [[None, "vid00000002"]], "options": {}})  # as it is when the power goes
    assert world.run("status", "--json").event("status")[0]["in_line"] == 1
    assert world.run("https://youtu.be/vid00000001", *NOW).code == 0 and world.fetched() == ["vid00000001", "vid00000002"] and not files.left_behind()
    files.keep({"links": [[None, "vid00000003"]], "options": {}})
    given_meanwhile(world, (None, "vid00000004"))
    told = world.run("forget", "line", "--json").event("forgotten")[0]
    assert told["count"] == 2 and world.run("resume", *NOW).event("nothing_to_do") and world.fetched() == ["vid00000001", "vid00000002"]
    assert world.run("remember", "line", str(world.out), "--json").code == 2


def test_several_translations_are_allowed_afterwards_in_one_command(world):
    """Single videos from two folders, left out, and then the person says yes to some of them."""
    world.playlist("Lecture HINDI 1", "Lecture HINDI 2", "Lecture HINDI 3", "Lecture 4")
    first = world.run("https://youtu.be/vid00000001", "https://youtu.be/vid00000004", "--folder", "Week 1", *NOW)
    second = world.run("https://youtu.be/vid00000002", "https://youtu.be/vid00000003", "--folder", "Week 2", *NOW)
    assert first.code == second.code == 3 and world.files("Week 1") == ["Lecture 4.md"] and not world.files("Week 2")
    world.youtube.calls = []
    done = world.run("https://youtu.be/vid00000001", "https://youtu.be/vid00000003", "--spoken", "any", *NOW)
    assert done.code == 0 and world.fetched() == ["vid00000001", "vid00000003"]
    assert world.files("Week 1") == ["Lecture 4.md", "Lecture HINDI 1.md"] and world.files("Week 2") == ["Lecture HINDI 3.md"]
    assert world.run("https://youtu.be/vid00000002", *NOW).code == 0 and world.fetched() == ["vid00000001", "vid00000003"]  # the one without a yes stays out
