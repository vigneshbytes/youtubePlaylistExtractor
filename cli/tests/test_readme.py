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
    assert [int(c) for c in rows("### Exit codes")] == [0, 1, 2, 3, 4, 5, 130]


def test_reasons_waits_and_results():
    for reason in render.REASONS:
        assert f"`{reason}`" in REFERENCE, reason
    for wait in ui.WAITS:
        assert f"`{wait}`" in REFERENCE, wait
    from yt2md import store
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
    from yt2md import engine, store, text
    assert f"{engine.BETWEEN_VIDEOS[0]} to {engine.BETWEEN_VIDEOS[1]} s" in REFERENCE
    assert f"Waits {engine.BLOCK_WAIT // 60} minutes once per run" in REFERENCE and f"up to {engine.OFFLINE_LIMIT // 60} minutes" in REFERENCE
    assert f"{engine.SAME_FAILURES} videos in a row" in REFERENCE and f"about {engine.SECONDS_PER_VIDEO} seconds per video" in REFERENCE
    assert f"more than {cli.MANY} videos" in REFERENCE and f"after {store.LISTED_AGAIN_AFTER // 86400} days" in REFERENCE
    assert f"{text.MIN_WORDS} to {text.MAX_WORDS} words" in REFERENCE and render.OVERVIEW in REFERENCE and render.COMMENTS_HEADING in REFERENCE


def test_install_lines_match_the_installers():
    root = Path(__file__).parents[2]
    page = "https://vigneshbytes.github.io/youtubePlaylistExtractor"
    windows = f'powershell -ExecutionPolicy Bypass -c "irm {page}/install.ps1 | iex"'
    unix = f"curl -LsSf {page}/install.sh | sh"
    assert windows in README and windows in (root / "install.ps1").read_text(encoding="utf-8")
    assert unix in README and unix in (root / "install.sh").read_text(encoding="utf-8")
    assert not (root / "install.ps1").read_bytes().startswith(b"\xef\xbb\xbf") and (root / "install.ps1").read_text(encoding="utf-8").isascii()
