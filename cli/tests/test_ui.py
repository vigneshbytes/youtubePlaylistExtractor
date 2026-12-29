import functools
import io

import pytest
import rich.console

from yt2md import engine, store, ui


def videos():
    return [{"id": "a" * 11, "position": 1, "title": "गणित का परिचय " * 12, "status": store.SAVED, "captions": "person", "source": "yt-dlp", "comments": 3},
            {"id": "b" * 11, "position": 2, "title": "[bold]Not markup[/bold]", "status": store.SAVED, "captions": "person", "source": "youtube-transcript-api"},
            {"id": "c" * 11, "position": 3, "title": None, "status": store.SKIPPED, "reason": "private"},
            {"id": "d" * 11, "position": 4, "title": "Odd", "status": store.FAILED, "reason": "unknown"}]


@pytest.mark.parametrize("width", [30, 60, 120])
@pytest.mark.parametrize("encoding, old_windows", [("utf-8", False), ("cp1252", False), ("utf-8", None)])  # None: as this computer is
def test_the_live_screen_draws_everywhere(monkeypatch, tmp_path, width, encoding, old_windows):
    """On every system, in narrow windows, and where the terminal knows few characters."""
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding=encoding, errors="replace", write_through=True)
    monkeypatch.setattr(rich.console, "Console", functools.partial(rich.console.Console, file=out, force_terminal=True, width=width, legacy_windows=old_windows))
    screen = ui.Live(interactive=False)
    run = {"run": "r1", "kind": "playlist", "id": "PL", "title": "Maths", "folder": str(tmp_path), "videos": {v["id"]: v for v in videos()}}
    pace = engine.Pace(4)
    screen.begin(run, 4, pace)
    for video in videos():
        pace.start()
        screen.now(video, "reading details")
        screen.live.refresh()
        pace.done()
        screen.video(video)
    screen.waiting("youtube_refusing", 600)
    screen.live.refresh()
    screen.warn("careful")
    screen.end(run, 3, videos(), "", None)
    shown = raw.getvalue().decode(encoding)
    assert "Not markup[/bold]" in shown or width == 30
    assert "2 of 4 saved" in shown and "YouTube asked us" in shown and ("✓" in shown) == (encoding == "utf-8" and not screen.console.legacy_windows)


def test_time_left_uses_recent_videos_and_ignores_sleep(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(engine.time, "time", lambda: now[0])
    pace = engine.Pace(10)
    assert pace.left == 10 * engine.SECONDS_PER_VIDEO
    for _ in range(5):
        pace.start()
        for _ in range(10):
            now[0] += 1
            pace.tick()
        pace.done()
        now[0] += 3 * 3600  # the lid was closed
        pace.tick()
        pace.paused()
    assert pace.elapsed == 50 and pace.left == 50


@pytest.mark.parametrize("seconds, words", [(20, "1 min"), (130, "2 min"), (3600, "1.0 hours"), (6250, "1.7 hours"), (25000, "7 hours")])
def test_expected_times(seconds, words):
    assert ui.about(seconds) == words
