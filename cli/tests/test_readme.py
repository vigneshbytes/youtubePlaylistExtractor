"""The README is the full manual. It and the code must not drift apart."""

import re
from pathlib import Path

from yt2md import cli, render, ui

README = (Path(__file__).parents[2] / "README.md").read_text(encoding="utf-8")
MANUAL = README[README.index("# yt2md"):README.index("# Playlist page")]
REFERENCE = MANUAL[MANUAL.index("## 6."):]


def rows(title: str) -> list[str]:
    """The first cells of the table under a heading."""
    part = REFERENCE[REFERENCE.index(title):]
    table = re.search(r"\|---.*\n((?:\|.*\n)+)", part)
    return [line.split("|")[1] for line in table[1].splitlines()]


def options() -> set[str]:
    return {s for a in cli.parser()._actions for s in a.option_strings if s.startswith("--") and s != "--setup"}


def test_every_option_is_documented_and_exists():
    assert set(re.findall(r"--[a-z][a-z-]+", " ".join(rows("### Options")))) == options()
    used = set(re.findall(r"(?<![\w-])--[a-z][a-z-]+", re.sub(r"curl .*|wget .*", "", MANUAL)))
    assert used <= options(), used - options()


def test_every_command_is_documented_and_exists():
    documented = set(re.findall(r"`yt2md ([a-z]+)", " ".join(rows("### Commands"))))
    assert documented == set(cli.COMMANDS)
    assert set(re.findall(r"`yt2md ([a-z]+)", MANUAL)) <= set(cli.COMMANDS)


def test_exit_codes():
    assert [int(c) for c in rows("### Exit codes")] == [0, 1, 2, 3, 4, 5, 6, 130]


def test_reasons_waits_and_results():
    for reason in render.REASONS:
        assert f"`{reason}`" in REFERENCE, reason
    for wait in ui.WAITS:
        assert f"`{wait}`" in REFERENCE, wait
    from yt2md import store
    from yt2md.sources import SURFSENSE
    assert set(re.findall(r"`yt2md surfsense ([a-z]+)", MANUAL)) | {"organize"} == set(SURFSENSE)
    for result in (store.SAVED, store.SKIPPED, store.LISTED, store.LATER, store.FAILED, "to_do"):
        assert f"`{result}`" in REFERENCE, result


def test_the_json_examples_have_the_real_fields(world):
    import json

    from conftest import LINK
    examples = {}
    for line in re.search(r"```json\n(.*?)```", REFERENCE, re.S)[1].splitlines():
        event = json.loads(line)
        examples.setdefault((event["event"], event.get("result")), set(event))
    world.playlist("Lecture 1", "MEMBERS 2")
    world.youtube.blocks = 0
    real = {(e["event"], e.get("result")): set(e) for e in world.run(LINK, "--yes", "--json").events}
    real |= {(e["event"], e.get("result")): set(e) for e in world.run("https://vimeo.com/1", "--yes", "--json").events}
    for key, fields in real.items():
        assert examples[key] == fields, key


def test_numbers_in_the_text_are_the_real_ones():
    from yt2md import engine, store, text, youtube
    own = youtube._preset()
    assert f"{own['sleep_interval_requests']} s between requests, {own['sleep_interval_subtitles']:.0f} s before captions, and {own['sleep_interval']:.0f} to {own['max_sleep_interval']:.0f} s" in REFERENCE
    assert [w // 60 for w in engine.REFUSED_WAITS] == [10, 30, 60] and "waits 10 minutes and goes on" in REFERENCE and "waits 30 minutes, then an hour" in REFERENCE
    assert f"up to {own['sleep_interval'] * engine.SLOWEST:.0f} to {own['max_sleep_interval'] * engine.SLOWEST:.0f} s" in REFERENCE and engine.REST == 3600
    assert f"up to {engine.OFFLINE_LIMIT // 60} minutes" in REFERENCE
    assert f"{engine.SAME_FAILURES} videos in a row" in REFERENCE and f"about {engine.SECONDS_PER_VIDEO} seconds per video" in REFERENCE
    assert f"more than {cli.MANY} videos" in REFERENCE and f"after {store.LISTED_AGAIN_AFTER // 86400} days" in REFERENCE
    assert f"{text.MIN_WORDS} to {text.MAX_WORDS} words" in REFERENCE


def test_install_lines_match_the_installers():
    root = Path(__file__).parents[2]
    page = "https://vigneshbytes.github.io/youtubePlaylistExtractor"
    windows = f'powershell -ExecutionPolicy Bypass -c "irm {page}/install.ps1 | iex"'
    unix = f"curl -LsSf {page}/install.sh | sh"
    assert windows in README and windows in (root / "install.ps1").read_text(encoding="utf-8")
    assert unix in README and unix in (root / "install.sh").read_text(encoding="utf-8")
    assert not (root / "install.ps1").read_bytes().startswith(b"\xef\xbb\xbf") and (root / "install.ps1").read_text(encoding="utf-8").isascii()


# An invented lecture, so the README can show a whole file.
EXAMPLE = {
    "id": "abcdefghijk", "title": "How plants make food", "channel": "Open College",
    "upload_date": "2026-05-01", "duration": 372, "spoken": "en", "tags": ["biology", "photosynthesis"],
    "description": "The first lecture on plants.\n0:00 What a plant needs\n2:10 Inside the leaf\n\nNotes: https://example.org/plants\n#Biology",
    "chapters": [{"start": 0, "title": "What a plant needs"}, {"start": 130, "title": "Inside the leaf"}],
    "captions": {"kind": "person", "language": "English", "source": "yt-dlp", "cues": [
        [0, 1500, "[Music]"], [2000, 6000, "A plant makes its own food."], [6100, 11000, "It needs only three things:\nlight, water and air."],
        [131000, 136000, "The work happens in the leaf,"], [136100, 142000, "in tiny green parts called chloroplasts."]]},
}


def test_the_example_file_is_what_yt2md_writes():
    shown = re.search(r"```markdown\n(.*?)```", MANUAL, re.S)[1]
    assert shown == render.video_file(EXAMPLE)


def test_everything_collected_is_listed(world):
    """The tool keeps nothing the README does not name."""
    import json

    from conftest import LINK
    world.playlist("Lecture 1")
    world.run(LINK, "--yes")
    raw = json.loads(next(world.home.glob("raw/*.json")).read_text(encoding="utf-8"))
    names = {"id": "link", "title": "title", "channel": "channel", "upload_date": "upload date", "duration": "length",
             "description": "description", "tags": "tags", "chapters": "chapters", "captions": "transcript", "spoken": "spoken language"}
    own = {"lang", "fetched"}  # the tool's notes for itself
    assert set(raw) == set(names) | own and set(EXAMPLE) == set(names)
    listed = MANUAL[MANUAL.index("## What it saves"):MANUAL.index("## 1.")].lower()
    assert [w for w in names.values() if w not in listed] == []


def test_the_setup_file_for_assistants():
    """AGENTS.md is followed to the letter by programs, so what it names must exist, and its install lines must be those of the README."""
    root = Path(__file__).parents[2]
    said = (root / "AGENTS.md").read_text(encoding="utf-8")
    own = re.sub(r"```(bat|sh)\n.*?```", "", said, flags=re.S)
    assert set(re.findall(r"(?<![\w-])--[a-z][a-z-]+", own)) <= options()
    assert set(re.findall(r"`yt2md ([a-z]+)|^yt2md ([a-z]+)", own, re.M)) <= {(c, "") for c in cli.COMMANDS} | {("", c) for c in (*cli.COMMANDS, "saves")}
    for script in ("install.ps1", "install.sh"):
        address = f"https://vigneshbytes.github.io/youtubePlaylistExtractor/{script}"
        assert address in said and address in README and (root / script).is_file()
        assert "YT2MD_NO_START" in (root / script).read_text(encoding="utf-8")
    assert "youtubePlaylistExtractor/AGENTS.md" in README
    for path in re.findall(r"\]\((?!http|#)([^)#]+)", said) + [p for p in re.findall(r"^\| `([a-z./]+)`", said[said.index("## If you change"):], re.M)]:
        assert (root / path).exists(), path
    anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+)$", README, re.M)}
    assert set(re.findall(r"README\.md#([\w-]+)", said)) <= anchors and set(re.findall(r"\]\(#([\w-]+)\)", README)) <= anchors


def test_the_second_tab_of_the_page_says_the_same():
    """People read the page first. Its lines are copied, so they must be those of the README, and its commands must exist."""
    import html
    root = Path(__file__).parents[2]
    page = (root / "index.html").read_text(encoding="utf-8")
    tab = html.unescape(re.search(r'<article id="yt2md">.*?</article>', page, re.S)[0])
    copied = re.findall(r"data-copy><code>(.*?)</code>", tab)
    assert len(copied) == 3 and all(line in README.splitlines() for line in copied)
    typed = "; ".join(code for code in re.findall(r"<code>(.*?)</code>", tab) if code.startswith("yt2md"))
    assert set(re.findall(r"yt2md ([a-z]+)", typed)) <= set(cli.COMMANDS) and set(re.findall(r"--[a-z-]+", typed)) <= options()
    from yt2md.sources import SURFSENSE
    assert set(re.findall(r"yt2md surfsense ([a-z]+)", typed)) <= set(SURFSENSE)
    shown = re.search(r"<pre>(.*?)</pre>", tab, re.S)[1]
    assert render.video_file(EXAMPLE).startswith(shown)
    sure = dict(re.findall(r'<td>([\w ]+)</td><td class="sure">(\d+%)</td>', tab))
    assert len(sure) == 5 and sure == dict(re.findall(r"^\| \*\*([\w ]+)\*\* \| \*\*(\d+%)\*\* \|", README, re.M))
    anchors = {re.sub(r"[^\w -]", "", h.lower()).replace(" ", "-") for h in re.findall(r"^#+ (.+)$", README, re.M)}
    assert set(re.findall(r"youtubePlaylistExtractor#([\w-]+)", tab)) <= anchors
    for path in re.findall(r"/blob/main/([\w./-]+)", tab):
        assert (root / path).is_file(), path


def test_the_changelog_begins_with_this_version():
    from yt2md import __version__
    said = (Path(__file__).parents[2] / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## (.+)$", said, re.M)[1] == __version__ and f"yt2md {__version__} on Python" in README
    assert set(re.findall(r"`yt2md ([a-z]+)", said)) <= set(cli.COMMANDS) and set(re.findall(r"`(--[a-z-]+)", said)) <= options()
