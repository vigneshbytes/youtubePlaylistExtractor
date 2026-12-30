"""A stand-in for YouTube. Each video's title says what it does."""

import json
import os
import time
from pathlib import Path

from yt2md import engine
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

    def __init__(self, home, *, comments=100, lang=None):
        self.comments, self.lang = comments, lang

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
        return {"title": entry["title"], "channel": "Open College", "claimed": len(videos) + entry.get("hidden", 0), "videos": videos}

    def details(self, vid):
        self._gate(("details", vid))
        n = int(vid[3:])
        title = next((t for p in self.plan.values() for t in p["videos"] if int(t.split()[-1]) == n), f"Lecture {n}")
        for word, reason in (("MEMBERS", "members_only"), ("DELETED", "deleted"), ("LIVE", "live"), ("BROKEN", "unknown")):
            if word in title:
                raise Unavailable(reason, f"ERROR: [youtube] {vid}: something odd happened")
        if "FLAKY" in title:
            raise NetworkProblem("timed out")
        chapters = [{"start": 0, "title": "Start"}, {"start": 80, "title": "Second part"}] if "CHAPTERS" in title else []
        track = None if "SILENT" in title or "HIDDEN" in title else {"kind": "automatic" if "AUTO" in title else "person", "n": n, "language": "English"}
        return {"id": vid, "title": title, "channel": "Open College", "upload_date": "2024-05-01", "duration": 203,
                "description": f"What lecture {n} is about.\n0:00 Start\n1:20 Second part\n\n{ADVERT}", "tags": ["maths"], "chapters": chapters,
                "comments": [
                    *({"id": f"c{i}", "parent": "root", "author": f"@viewer{i}", "owner": False,
                       "text": f"The part about topic {i} at 1:0{i} finally made sense to me"} for i in range(min(5, self.comments))),
                    {"id": "c0.a", "parent": "c0", "author": "@OpenCollege", "owner": True, "text": "Glad it helped you"},
                    {"id": "c9", "parent": "root", "author": "@fast", "owner": False, "text": "first!"}],
                "comments_asked": self.comments, "comments_failed": False, "track": track, "captions_hidden": "HIDDEN" in title}

    def captions(self, track):
        self._gate(("captions", track["n"]))
        title = next((t for p in self.plan.values() for t in p["videos"] if int(t.split()[-1]) == track["n"]), "")
        if "BACKUP" in title or "NOCAPS" in title:
            raise NetworkProblem("empty")
        return {"kind": track["kind"], "language": "English", "source": "yt-dlp", "cues": speech(track["n"])}

    def backup(self, vid):
        self._gate(("backup", vid))
        n = int(vid[3:])
        title = next((t for p in self.plan.values() for t in p["videos"] if int(t.split()[-1]) == n), "")
        if "SILENT" in title:
            raise Unavailable("no_captions")
        if "BACKUP" in title:
            return {"kind": "person", "language": "English", "source": "youtube-transcript-api", "cues": speech(n)}
        raise NetworkProblem("refused")


def fast(online: bool = True) -> None:
    """No real waiting."""
    engine.BETWEEN_VIDEOS, engine.BEFORE_CAPTIONS, engine.BLOCK_WAIT = (0, 0), 0, 0.05
    engine.OFFLINE_CHECK, engine.OFFLINE_LIMIT = 0.02, 0.2
    engine.online = lambda: online


if __name__ == "__main__":  # the real program with the stand-in, for tests that need a process
    from yt2md.cli import run
    settings = json.loads(os.environ["YT2MD_FAKE"])
    for key in ("plan", "blocks", "offline", "delay"):
        if key in settings:
            setattr(FakeYouTube, key, settings[key])
    if "downloads" in settings:  # Windows does not ask the environment where it is
        from yt2md import paths
        paths.downloads = lambda: Path(settings["downloads"])
    fast(settings.get("online", True))
    if "between" in settings:
        engine.BETWEEN_VIDEOS = (settings["between"],) * 2
    raise SystemExit(run(make_youtube=FakeYouTube))
