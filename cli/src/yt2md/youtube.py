"""Reads YouTube: yt-dlp first, youtube-transcript-api as the backup for captions."""

import json
import logging
import re
import sysconfig
from pathlib import Path

from yt2md.render import COMMENTS, REPLIES

log = logging.getLogger("yt2md")


class Blocked(Exception):
    """YouTube is refusing this connection for now."""


class NetworkProblem(Exception):
    """The request did not get through."""


class Unavailable(Exception):
    """This video cannot be had. `reason` is one of render.REASONS."""

    def __init__(self, reason: str, message: str = "") -> None:
        super().__init__(message or reason)
        self.reason = reason


class NoPlaylist(Exception):
    """YouTube does not say whether it is private, deleted or mistyped."""


_PATTERNS = [(name, re.compile(pattern, re.I)) for name, pattern in (
    ("blocked", r"not a bot|HTTP Error 429|too many requests|try again later|rate.?limit|unusual traffic|captcha|/sorry/"),
    ("age_restricted", r"confirm your age|age.restricted|inappropriate for some users"),
    ("members_only", r"members.only|join this channel|available to this channel's members"),
    ("paid", r"requires payment|\bpurchase|\brent(?:al|ed)?\b"),
    ("private", r"private video|video is private"),
    ("region_blocked", r"(?:in|from) your (?:country|location)|geo.?restrict"),
    ("not_released", r"premieres? in|live event will begin|will begin in|live stream.*offline"),
    ("deleted", r"video (?:is )?(?:unavailable|not available|no longer available)|has been (?:removed|terminated)|removed by the uploader|isn't available anymore|does not exist"),
    ("network", r"timed out|timeout|getaddrinfo|name resolution|connection|unable to connect|urlopen|network is unreachable|"
                r"remote end closed|ssl|certificate|incomplete ?read|HTTP Error 5\d\d|temporary failure|transport"),
)]


def classify(message: str) -> str:
    message = message.replace("’", "'")
    return next((name for name, pattern in _PATTERNS if pattern.search(message)), "unknown")


def raise_for(message: str) -> None:
    kind = classify(message)
    if kind == "blocked":
        raise Blocked(message)
    if kind == "network":
        raise NetworkProblem(message)
    raise Unavailable(kind, message)


class _Listener:
    """yt-dlp's messages: all to the log, warnings kept to understand what happened."""

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def debug(self, message: str) -> None:
        log.debug("yt-dlp: %s", message)

    info = debug

    def warning(self, message: str) -> None:
        self.warnings.append(message)
        log.info("yt-dlp warning: %s", message)

    def error(self, message: str) -> None:
        log.info("yt-dlp error: %s", message)


class YouTube:
    def __init__(self, home: Path, *, comments: int = COMMENTS, lang: str | None = None) -> None:
        self.home = home
        self.comments = comments
        self.lang = lang.lower() if lang else None
        self._backup_blocked = False

    def _options(self, listener: _Listener, **more) -> dict:
        runtime = _deno()
        return {
            "logger": listener, "quiet": True, "noprogress": True, "color": "never",
            "skip_download": True, "cachedir": str(self.home / "cache" / "yt-dlp"),
            "socket_timeout": 30,
            # The pauses of yt-dlp's own `-t sleep` preset.
            "sleep_interval_requests": 0.75,
            "retry_sleep_functions": {"extractor": lambda n: 2 ** (n + 1), "http": lambda n: 2 ** (n + 1)},
            "js_runtimes": {"deno": {"path": runtime} if runtime else {}},
            **more,
        }

    def _run(self, work, **options):
        """`work(yt-dlp, warnings so far)`. Returns its result and all the warnings."""
        import yt_dlp
        listener = _Listener()
        try:
            with yt_dlp.YoutubeDL(self._options(listener, **options)) as ydl:
                return work(ydl, listener.warnings), listener.warnings
        except yt_dlp.utils.DownloadError as error:
            raise_for(str(error))
        except (OSError, yt_dlp.utils.YoutubeDLError) as error:
            raise_for(f"{type(error).__name__}: {error}")

    # --- a playlist ---

    def playlist(self, playlist_id: str) -> dict:
        """{title, channel, claimed, videos: [{id, title, reason}]}"""
        url = f"https://www.youtube.com/playlist?list={playlist_id}"
        try:
            info, warnings = self._run(lambda ydl, _: ydl.extract_info(url, download=False),
                                       extract_flat="in_playlist", lazy_playlist=False)
        except Unavailable as error:
            log.info("playlist %s: %s", playlist_id, error)
            raise NoPlaylist from error
        if not info or info.get("_type") != "playlist":
            raise NoPlaylist
        videos = []
        for entry in info.get("entries") or []:
            if not entry or not re.fullmatch(r"[\w-]{11}", entry.get("id") or ""):
                continue
            title = entry.get("title")
            reason = {"[private video]": "private", "[deleted video]": "deleted"}.get((title or "").lower())
            videos.append({"id": entry["id"], "title": None if reason else title, "reason": reason})
        if not videos:
            for warning in warnings:
                if classify(warning) == "blocked":
                    raise Blocked(warning)
        return {"title": info.get("title") or playlist_id, "channel": info.get("channel") or info.get("uploader"),
                "claimed": info.get("playlist_count"), "videos": videos}

    # --- a video ---

    def details(self, video_id: str) -> dict:
        """Everything but the captions' text. `track` says where that is."""
        problem = {}

        def work(ydl, warnings):
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False, process=False)
            if any(classify(w) == "blocked" for w in warnings):
                return info  # refused already: asking for more would only make it worse
            if info and self.comments:
                try:
                    ydl.post_extract(info)
                except Exception as error:  # comments never decide what happens to a video
                    log.info("comments of %s: %s", video_id, error)
                    problem["comments"] = str(error)
            return info

        info, warnings = self._run(
            work, ignore_no_formats_error=True, getcomments=bool(self.comments),
            writesubtitles=True, writeautomaticsub=True,
            extractor_args={"youtube": {
                "skip": ["translated_subs"], "comment_sort": ["top"],
                # In all, comments, replies, replies to one comment.
                "max_comments": ["all", str(self.comments), "all", str(REPLIES)]}})
        if not info:
            raise Unavailable("unknown", "yt-dlp returned nothing")
        status = info.get("live_status")
        if status in ("is_live", "post_live"):
            raise Unavailable("live")
        if status == "is_upcoming":
            raise Unavailable("not_released")
        for warning in warnings:
            # With no formats, the reason a video cannot be played arrives as a warning.
            kind = classify(warning)
            if kind == "blocked" or (kind not in ("unknown", "network") and not _has_captions(info)):
                raise_for(warning)
        return {
            "id": video_id, "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"),
            "upload_date": _date(info), "duration": info.get("duration"),
            "description": info.get("description"), "tags": info.get("tags") or [],
            "chapters": [{"start": c.get("start_time"), "title": c.get("title")} for c in info.get("chapters") or []],
            "comments": [{"id": c.get("id"), "parent": c.get("parent") or "root", "author": c.get("author"),
                          "owner": bool(c.get("author_is_uploader")), "text": c.get("text")} for c in info.get("comments") or []],
            "comments_asked": self.comments, "comments_failed": bool(problem),
            "track": choose_track(info, self.lang),
            # yt-dlp says so when YouTube has captions but would not hand them over.
            "captions_hidden": any("missing subtitles" in w for w in warnings),
        }

    def captions(self, track: dict) -> dict:
        def work(ydl, _):
            return ydl.urlopen(track["url"]).read().decode("utf-8", "replace")
        body, _ = self._run(work)
        try:
            cues = parse_json3(json.loads(body))
        except (ValueError, KeyError, TypeError):
            cues = []
        if not cues:
            raise NetworkProblem("YouTube returned empty captions")
        return {"kind": track["kind"], "language": track["language"], "source": "yt-dlp", "cues": cues}

    def backup(self, video_id: str) -> dict:
        """The other tool, once. Its being blocked says nothing about yt-dlp."""
        if self._backup_blocked:
            raise NetworkProblem("the backup tool was refused earlier")
        import requests
        import youtube_transcript_api as yta
        session = _TimedSession()
        try:
            tracks = list(yta.YouTubeTranscriptApi(http_client=session).list(video_id))
            track = _choose_backup(tracks, self.lang)
            if not track:
                raise Unavailable("no_captions")
            lines = track.fetch()
        except (yta.TranscriptsDisabled, yta.NoTranscriptFound) as error:
            raise Unavailable("no_captions") from error
        except (yta.RequestBlocked, yta.PoTokenRequired) as error:
            self._backup_blocked = isinstance(error, yta.RequestBlocked)
            log.info("backup refused for %s: %s", video_id, type(error).__name__)
            raise NetworkProblem("the backup tool was refused") from error
        except (yta.CouldNotRetrieveTranscript, requests.RequestException, OSError) as error:
            log.info("backup failed for %s: %s", video_id, type(error).__name__)
            raise NetworkProblem(type(error).__name__) from error
        cues = [[int(s.start * 1000), int((s.start + s.duration) * 1000), s.text] for s in lines]
        return {"kind": "automatic" if track.is_generated else "person",
                "language": language_name(track.language), "source": "youtube-transcript-api", "cues": cues}


def _TimedSession():
    import requests

    class Session(requests.Session):
        def request(self, *args, **kwargs):
            kwargs.setdefault("timeout", (10, 30))
            return super().request(*args, **kwargs)
    return Session()


def _deno() -> str | None:
    """The Deno installed with yt2md. None lets yt-dlp look for the user's own."""
    try:
        from deno import find_deno_bin
        return find_deno_bin()
    except Exception:
        name = "deno.exe" if sysconfig.get_platform().startswith("win") else "deno"
        path = Path(sysconfig.get_path("scripts")) / name
        return str(path) if path.is_file() else None


def _date(info: dict) -> str | None:
    day = info.get("upload_date")
    if not day and info.get("timestamp"):
        from datetime import UTC, datetime
        day = datetime.fromtimestamp(info["timestamp"], UTC).strftime("%Y%m%d")
    return f"{day[:4]}-{day[4:6]}-{day[6:]}" if day and re.fullmatch(r"\d{8}", day) else None


def _has_captions(info: dict) -> bool:
    return any(k != "live_chat" for k in info.get("subtitles") or {}) or bool(info.get("automatic_captions"))


def language_name(name: str | None) -> str:
    """'English - IITM-OD' and 'English (auto-generated)' are both English."""
    return re.split(r" - | \(", name or "")[0].strip()


def _base(code: str) -> str:
    return code.lower().split("-")[0]


def choose_track(info: dict, lang: str | None = None) -> dict | None:
    """The spoken language, a person's captions before automatic ones, never a translation."""
    def track(code: str, formats: list[dict], kind: str) -> dict | None:
        found = next((f for f in formats if f.get("ext") == "json3" and "tlang=" not in f.get("url", "")), None)
        return found and {"url": found["url"], "kind": kind, "code": code,
                          "language": language_name(found.get("name")) or code}

    people = [t for code, f in (info.get("subtitles") or {}).items() if code != "live_chat" and (t := track(code, f, "person"))]
    automatic = [t for code, f in (info.get("automatic_captions") or {}).items() if (t := track(code, f, "automatic"))]
    automatic.sort(key=lambda t: not t["code"].endswith("-orig"))
    if lang:
        for t in people + automatic:
            if _base(t["code"]) == _base(lang):
                return t
    spoken = _base(automatic[0]["code"]) if automatic else _base(info.get("language") or "")
    return next((t for t in people if _base(t["code"]) == spoken), None) or \
        (automatic[0] if automatic else people[0] if people else None)


def _choose_backup(tracks: list, lang: str | None):
    if lang:
        for t in sorted(tracks, key=lambda t: t.is_generated):
            if _base(t.language_code) == _base(lang):
                return t
    automatic = next((t for t in tracks if t.is_generated), None)
    people = [t for t in tracks if not t.is_generated]
    if automatic is None:
        return people[0] if people else None
    return next((t for t in people if _base(t.language_code) == _base(automatic.language_code)), automatic)


def parse_json3(data: dict) -> list[list]:
    """[start, end of speech, text] in milliseconds."""
    cues = []
    for event in data.get("events") or []:
        parts = event.get("segs") or []
        said = "".join(p.get("utf8", "") for p in parts)
        if not said.strip():
            continue
        start = int(event.get("tStartMs") or 0)
        last = max((int(p.get("tOffsetMs") or 0) for p in parts), default=0)
        # Automatic captions stay on screen long after the last word was spoken.
        end = start + (last + 400 if last else int(event.get("dDurationMs") or 0))
        cues.append([start, end, said])
    return cues
