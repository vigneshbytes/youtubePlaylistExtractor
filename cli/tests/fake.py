"""A stand-in for YouTube. Each video's title says what it does."""

import json
import os
import time
from pathlib import Path

from yt2md import engine, languages
from yt2md.youtube import Blocked, NetworkProblem, NoPlaylist, Unavailable

ADVERT = "Join our degree at https://example.org/degree\n- No limit on seats\n#Learning #Maths"


def video_id(n: int) -> str:
    return f"vid{n:08d}"


def speech(n: int, sentences: int = 40) -> list:
    cues = []
    for i in range(sentences):
        start = i * 4000
        cues.append([start, start + 3500, f"This is sentence {i + 1} of lecture {n},\nand it explains topic {i % 5} in plain words."])
    return cues


class FakeYouTube:
    """`plan` maps a playlist id to its titles. Special words in a title decide the outcome."""

    plan: dict = {}
    calls: list = []
    blocks: int = 0      # how many requests are refused before YouTube relents
    offline: int = 0     # how many requests fail with no internet
    delay: float = 0.0
    between: tuple = (0, 0)
    company: int = 0     # does not finish the third video before so many other commands have joined

    def __init__(self, home, *, lang=None):
        self.home, self.lang = home, lang

    def pause(self):
        return type(self).between

    def close(self):
        type(self).calls.append(("close", None))

    def another(self):
        type(self).calls.append(("another", None))

    def get(self, url):
        raise AssertionError("the tests replace check.ask")

    def _gate(self, what):
        type(self).calls.append(what)
        time.sleep(type(self).delay)
        if type(self).offline > 0:
            type(self).offline -= 1
            raise NetworkProblem("getaddrinfo failed")
        if type(self).blocks > 0:
            type(self).blocks -= 1
            raise Blocked("Sign in to confirm you're not a bot")

    def playlist(self, playlist_id):
        self._gate(("playlist", playlist_id))
        if playlist_id not in self.plan:
            raise NoPlaylist
        entry = self.plan[playlist_id]
        videos = []
        for title in entry["videos"]:
            n = int(title.split()[-1])
            reason = "private" if "PRIVATE" in title else None
            videos.append({"id": video_id(n), "title": None if reason else title, "reason": reason})
        return {"title": entry["title"], "claimed": len(videos) + entry.get("hidden", 0), "videos": videos}

    def details(self, vid):
        self._gate(("details", vid))
        end = time.time() + 40
        while vid == video_id(3) and len(list(self.home.glob("runs/next-*.job"))) < type(self).company and time.time() < end:
            time.sleep(0.05)
        if "gone" in vid:
            raise Unavailable("deleted")
        n = int(vid[3:])
        title = next((t for p in self.plan.values() for t in p["videos"] if int(t.split()[-1]) == n), f"Lecture {n}")
        for word, reason in (("MEMBERS", "members_only"), ("DELETED", "deleted"), ("LIVE", "live"), ("BROKEN", "unknown")):
            if word in title:
                raise Unavailable(reason, f"ERROR: [youtube] {vid}: something odd happened")
        if "FLAKY" in title:
            raise NetworkProblem("timed out")
        chapters = [{"start": 0, "title": "Start"}, {"start": 80, "title": "Second part"}] if "CHAPTERS" in title else []
        # Every video has captions in English and Hindi, but NOENGLISH. In those with HINDI in the title, the speaker speaks Hindi.
        spoken = "hi" if "HINDI" in title or "NOENGLISH" in title else "en"
        there = [] if "SILENT" in title or "HIDDEN" in title else ["hi"] if "NOENGLISH" in title else ["en", "hi"]
        wanted = spoken if self.lang in (None, "any") else self.lang
        track = {"kind": "automatic" if "AUTO" in title else "person", "n": n, "code": wanted, "language": languages.name_of(wanted)} if wanted in there else None
        return {"id": vid, "title": title, "channel": "Open College", "upload_date": "2024-05-01", "duration": 203,
                "description": f"What lecture {n} is about.\n0:00 Start\n1:20 Second part\n\n{ADVERT}", "tags": ["maths"], "chapters": chapters,
                "spoken": spoken, "track": track, "available": [languages.name_of(c) for c in there], "captions_hidden": "HIDDEN" in title}

    def captions(self, track):
        self._gate(("captions", track["n"]))
        title = next((t for p in self.plan.values() for t in p["videos"] if int(t.split()[-1]) == track["n"]), "")
        if "BACKUP" in title or "NOCAPS" in title:
            raise NetworkProblem("empty")
        return {"kind": track["kind"], "language": track["language"], "code": track["code"], "source": "yt-dlp", "cues": speech(track["n"])}

    def backup(self, vid, title=None):
        self._gate(("backup", vid))
        n = int(vid[3:])
        title = next((t for p in self.plan.values() for t in p["videos"] if int(t.split()[-1]) == n), "")
        if "SILENT" in title:
            raise Unavailable("no_captions")
        if "BACKUP" in title:
            return {"kind": "person", "language": "English", "code": "en", "source": "youtube-transcript-api", "cues": speech(n)}
        raise NetworkProblem("refused")


def fast(online: bool = True) -> None:
    """No real waiting."""
    engine.REFUSED_WAITS, engine.REST = (0.05,) * 3, 0
    engine.OFFLINE_CHECK, engine.OFFLINE_LIMIT = 0.02, 0.2
    engine.online = lambda: online


if __name__ == "__main__":  # the real program with the stand-in, for tests that need a process
    from yt2md.cli import run
    settings = json.loads(os.environ["YT2MD_FAKE"])
    for key in ("plan", "blocks", "offline", "delay", "company"):
        if key in settings:
            setattr(FakeYouTube, key, settings[key])
    if "downloads" in settings:  # Windows does not ask the environment where it is
        from yt2md import paths
        paths.downloads = lambda: Path(settings["downloads"])
    fast(settings.get("online", True))
    from yt2md import check
    check.ask = lambda url, get: time.sleep(settings.get("check_delay", 0)) or {"state": check.WORKS, "title": url, "channel": None, "kind": "", "message": ""}
    if "between" in settings:
        FakeYouTube.between = (settings["between"],) * 2
    raise SystemExit(run(make_youtube=FakeYouTube))
