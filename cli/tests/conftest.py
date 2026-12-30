import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import fake  # noqa: E402
from yt2md import cli, engine, paths, system  # noqa: E402

PL = "PLtest0000000"
LINK = f"https://www.youtube.com/playlist?list={PL}"


class Result:
    def __init__(self, code, out, err):
        self.code, self.out, self.err = code, out, err

    @property
    def events(self):
        return [json.loads(line) for line in self.out.splitlines()]

    def event(self, name):
        return [e for e in self.events if e["event"] == name]


@pytest.fixture
def world(tmp_path, monkeypatch, capsys):
    """yt2md on a clean computer, talking to the stand-in."""

    class World:
        out = tmp_path / "Downloads"
        home = tmp_path / "tool"
        youtube = fake.FakeYouTube

        def playlist(self, *titles, key=PL, title="Maths: part 1", **more):
            fake.FakeYouTube.plan = {**fake.FakeYouTube.plan, key: {"title": title, "videos": list(titles), **more}}

        def run(self, *args):
            capsys.readouterr()
            code = cli.run(list(args), make_youtube=fake.FakeYouTube)
            got = capsys.readouterr()
            return Result(code, got.out, got.err)

        def files(self, folder="Maths： part 1"):
            return sorted(p.name for p in (self.out / folder).iterdir()) if (self.out / folder).exists() else []

        def read(self, name, folder="Maths： part 1"):
            return (self.out / folder / name).read_text(encoding="utf-8")

        def fetched(self):
            return [c[1] for c in fake.FakeYouTube.calls if c[0] == "details"]

    (tmp_path / "Downloads").mkdir()
    monkeypatch.setenv("YT2MD_HOME", str(tmp_path / "tool"))
    monkeypatch.setattr(paths, "downloads", lambda: tmp_path / "Downloads")
    for name, value in (("REFUSED_WAITS", (0.02,) * 3), ("REST", 0), ("OFFLINE_CHECK", 0.01), ("OFFLINE_LIMIT", 0.1)):
        monkeypatch.setattr(engine, name, value)
    monkeypatch.setattr(engine, "online", lambda: True)
    monkeypatch.setattr(system, "awake", __import__("contextlib").nullcontext)
    monkeypatch.setattr(fake.FakeYouTube, "plan", {})
    monkeypatch.setattr(fake.FakeYouTube, "calls", [])
    monkeypatch.setattr(fake.FakeYouTube, "blocks", 0)
    monkeypatch.setattr(fake.FakeYouTube, "between", (0, 0))
    monkeypatch.setattr(fake.FakeYouTube, "offline", 0)
    return World()
