"""Reads YouTube: yt-dlp first, youtube-transcript-api as the backup for captions."""

import contextlib
import functools
import json
import logging
import re
from pathlib import Path
from typing import Any

from yt2md import net, store
from yt2md.languages import ANY, base, name_of

log = logging.getLogger("yt2md")


class Blocked(Exception):
    """YouTube is refusing this connection for now."""


class NetworkProblem(Exception):
    """The request did not get through."""


class Unavailable(Exception):
    """This video cannot be had. `reason` is one of render.REASONS."""

    def __init__(self, reason: str, message: str = "", *, instead: str | None = None) -> None:
        """`instead`: the language that is there in place of the wanted one."""
        super().__init__(message or reason)
        self.reason = reason
        self.instead = instead


class NoPlaylist(Exception):
    """YouTube does not say whether it is private, deleted or mistyped."""


_PATTERNS = [(name, re.compile(pattern, re.I)) for name, pattern in (
    ("blocked", r"not a bot|HTTP Error 429|too many requests|try again later|rate.?limit|unusual traffic|captcha|/sorry/|likely being blocked"),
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


_UNTRUSTED = re.compile("certificate.verify.failed", re.I)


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
    """One yt-dlp session for everything, as when yt-dlp works through a playlist by itself. And one visitor: what
    YouTube notes about a guest is kept for the next command, as a browser does, and given back. No account.

    Its settings are yt-dlp's own: the defaults, and `-t sleep`, the preset its authors made
    for taking many videos. They follow yt-dlp when it is updated. Only what is needed to
    get text and nothing else is added."""

    def __init__(self, home: Path, *, lang: str | None = None) -> None:
        self.home = home
        self.lang = lang
        self._session: Any = None
        self._listener = _Listener()
        self._backup_blocked = False
        self._computers_certificates = False
        self._guest = home / "cache" / "guest.txt"

    def pause(self) -> tuple[float, float]:
        """From one video to the next, in seconds. yt-dlp makes this pause itself only when it downloads videos."""
        settings = _preset()
        return settings["sleep_interval"], settings["max_sleep_interval"]

    def close(self) -> None:
        if self._session:
            with contextlib.suppress(OSError):
                self._session.close()  # yt-dlp also writes down the guest then
            self._session = None

    def another(self) -> None:
        """Another guest, for when this one was refused twice in a row, with a long wait in between."""
        self.close()
        with contextlib.suppress(OSError):
            self._guest.unlink(missing_ok=True)

    def _browser(self) -> dict[str, str]:
        """What yt-dlp says it is. It draws a version of Chrome at every start, but a guest who comes back has the same
        one, until yt-dlp is updated, as a browser is."""
        import yt_dlp
        file, version = self._guest.with_name("browser.json"), yt_dlp.version.__version__
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            told = json.loads(file.read_text(encoding="utf-8"))
            if told["yt-dlp"] == version and self._guest.is_file():
                return {"User-Agent": str(told["agent"])}
        try:
            from yt_dlp.utils.networking import std_headers
            agent = std_headers["User-Agent"]
        except (ImportError, KeyError):  # an update of yt-dlp does it in another way
            return {}
        with contextlib.suppress(OSError):
            store.write_file(file, json.dumps({"yt-dlp": version, "agent": agent}))
        return {"User-Agent": agent}

    def _remember(self) -> None:
        """After every video, because a program can be ended at any time."""
        with contextlib.suppress(OSError):
            self._session.save_cookies()

    def _ydl(self):
        import yt_dlp
        if not self._session:
            self._guest.parent.mkdir(parents=True, exist_ok=True)
            self._session = yt_dlp.YoutubeDL({
                **_preset(),
                # Its command line only writes errors down and goes on. Then a lost connection or "too many requests" would
                # look like a video that does not exist, and half a playlist like a whole one.
                "ignoreerrors": False,
                "logger": self._listener, "quiet": True, "noprogress": True, "color": "never",
                "cachedir": str(self.home / "cache" / "yt-dlp"), "cookiefile": str(self._guest), "http_headers": self._browser(),
                "compat_opts": {*(_preset().get("compat_opts") or ()), *(("no-certifi",) if self._computers_certificates else ())},
                "extract_flat": "in_playlist",  # a playlist is a list, its videos are asked for one by one
                # No part of a video itself: not the file, and none of the requests that prepare it.
                "skip_download": True, "ignore_no_formats_error": True, "js_runtimes": {},
                "writesubtitles": True, "writeautomaticsub": True,
                "extractor_args": {"youtube": {
                    "player_client": _clients(), "player_skip": ["js", "configs"], "skip": ["hls", "dash", "translated_subs"]}},
            })
            try:
                self._session.cookiejar  # noqa: B018 (it is read now)
            except Exception as error:  # the file is damaged: then it is a new guest
                log.info("the guest cannot be read: %s", error)
                self._session = None
                self._guest.unlink()  # raises when that is not the reason
                return self._ydl()
        self._listener.warnings.clear()
        return self._session

    def _run(self, work):
        """`work(yt-dlp)`, with its failures sorted into ours."""
        import yt_dlp
        try:
            return work(self._ydl())
        except (OSError, yt_dlp.utils.YoutubeDLError) as error:
            said = str(error) if isinstance(error, yt_dlp.utils.DownloadError) else f"{type(error).__name__}: {error}"
        if not self._computers_certificates and any(_UNTRUSTED.search(s) for s in (said, *self._listener.warnings)):
            # An antivirus or a company that looks into secure connections. yt-dlp trusts only its own list of
            # certificates at first, but can also use the list of the computer, as browsers do.
            log.info("the certificate was not accepted, trying again with those of this computer")
            self._computers_certificates = True
            self.close()
            return self._run(work)
        if classify(said) == "unknown":  # the reason may have come before, as a warning
            said = next((w for kind in ("blocked", "network") for w in self._listener.warnings if classify(w) == kind), said)
        raise_for(said)

    def get(self, url: str) -> bytes:
        """Any address of YouTube, as the same visitor. Raises OSError, with a `code` when that is the answer."""
        from yt_dlp.networking.exceptions import HTTPError

        def work(ydl) -> tuple[bytes, int]:
            try:
                return ydl.urlopen(url).read(), 0
            except HTTPError as error:
                return b"", error.status
        try:
            said, code = self._run(work)
        except (Blocked, NetworkProblem, Unavailable) as error:
            raise OSError(str(error)) from error
        if code:
            raise net.Answer(code)
        return said

    # --- a playlist ---

    def playlist(self, playlist_id: str) -> dict:
        """{title, claimed, videos: [{id, title, reason}]}"""
        url = f"https://www.youtube.com/playlist?list={playlist_id}"
        try:
            info = self._run(lambda ydl: ydl.extract_info(url, download=False))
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
            for warning in self._listener.warnings:
                if classify(warning) == "blocked":
                    raise Blocked(warning)
        return {"title": info.get("title") or playlist_id, "claimed": info.get("playlist_count"), "videos": videos}

    # --- a video ---

    def details(self, video_id: str) -> dict:
        """Everything but the captions' text. `track` says where that is, None when there are none in the wanted language,
        and `available` which ones there are."""
        info = self._run(lambda ydl: ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False, process=False))
        self._remember()
        if not info:
            raise Unavailable("unknown", "yt-dlp returned nothing")
        status = info.get("live_status")
        if status in ("is_live", "post_live"):
            raise Unavailable("live")
        if status == "is_upcoming":
            raise Unavailable("not_released")
        for warning in self._listener.warnings:
            # With no formats, the reason a video cannot be played arrives as a warning.
            kind = classify(warning)
            if kind == "blocked" or (kind not in ("unknown", "network") and not _has_captions(info)):
                raise_for(warning)
            if "HTTP Error 403" in warning and not _has_captions(info):
                raise Blocked(warning)
        # yt-dlp says so when YouTube has captions but would not hand them over.
        hidden = any("missing subtitles" in w for w in self._listener.warnings)
        if not (_has_captions(info) or hidden or info.get("formats")):
            # It cannot be played, for a reason nobody has met before. That is not the same as having no captions.
            for warning in self._listener.warnings:
                if "format" not in warning.lower():
                    raise Unavailable("unknown", warning)
        return {
            "id": video_id, "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"),
            "upload_date": _date(info), "duration": info.get("duration"),
            "description": info.get("description"), "tags": info.get("tags") or [],
            "chapters": [{"start": c.get("start_time"), "title": c.get("title")} for c in info.get("chapters") or []],
            "spoken": spoken(info),
            "track": choose_track(info, self.lang),
            "available": available(info),
            "captions_hidden": hidden,
        }

    def captions(self, track: dict) -> dict:
        """As yt-dlp saves subtitles: with its pause before, its own retries, and all it has said about how to get them."""
        file = self.home / "cache" / "captions.json3"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.unlink(missing_ok=True)
        try:
            self._run(lambda ydl: ydl.dl(str(file), {**track["given"], "id": "captions", "title": "captions"}, subtitle=True))
            cues = parse_json3(json.loads(file.read_text(encoding="utf-8", errors="replace")))
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise NetworkProblem(f"captions: {type(error).__name__}") from error
        finally:
            file.unlink(missing_ok=True)
        if not cues:
            raise NetworkProblem("YouTube returned empty captions")
        return {"kind": track["kind"], "language": track["language"], "code": base(track["code"]), "source": "yt-dlp", "cues": cues}

    def backup(self, video_id: str, title: str | None = None) -> dict:
        """The other tool, once. Its being blocked says nothing about yt-dlp."""
        if self._backup_blocked:
            raise NetworkProblem("the backup tool was refused earlier")
        import requests
        import youtube_transcript_api as yta
        session = _TimedSession()
        try:
            tracks = list(yta.YouTubeTranscriptApi(http_client=session).list(video_id))
            track = _choose_backup(tracks, self.lang, title)
            if not track:
                raise Unavailable("other_language", instead=", ".join(dict.fromkeys(language_name(t.language) for t in tracks))) if tracks else Unavailable("no_captions")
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
                "language": language_name(track.language), "code": base(track.language_code), "source": "youtube-transcript-api", "cues": cues}


def _TimedSession():
    import requests

    class Session(requests.Session):
        def request(self, *args, **kwargs):
            kwargs.setdefault("timeout", (10, 30))
            return super().request(*args, **kwargs)
    return Session()


_PAUSES = {"sleep_interval": 10.0, "max_sleep_interval": 20.0, "sleep_interval_requests": 0.75, "sleep_interval_subtitles": 5.0}


@functools.cache
def _preset() -> dict:
    """What `yt-dlp -t sleep` sets. The user's own yt-dlp settings are not read."""
    import yt_dlp
    try:
        told = yt_dlp.parse_options(["--ignore-config", "-t", "sleep"]).ydl_opts
        if told["sleep_interval"] and told["max_sleep_interval"]:
            return told
    except (Exception, SystemExit) as error:  # it ends the whole program over an option it does not know
        log.info("yt-dlp's preset: %s %s", type(error).__name__, error)
    return dict(_PAUSES)  # an update of yt-dlp has renamed it: the pauses are what matters


def _clients() -> list[str]:
    """yt-dlp's choice for a computer that cannot unlock video files. It gives captions with the fewest requests."""
    from yt_dlp.extractor.youtube import YoutubeIE
    return list(getattr(YoutubeIE, "_DEFAULT_JSLESS_CLIENTS", ()) or ("default",))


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


def _tracks(info: dict) -> tuple[list[dict], list[dict]]:
    """(captions by people, automatic ones), never a translation."""
    def track(code: str, formats: list[dict], kind: str) -> dict | None:
        found = next((f for f in formats if f.get("ext") == "json3" and "tlang=" not in f.get("url", "")), None)
        return found and {"given": found, "kind": kind, "code": code, "language": language_name(found.get("name")) or name_of(code)}

    people = [t for code, f in (info.get("subtitles") or {}).items() if code != "live_chat" and (t := track(code, f, "person"))]
    automatic = [t for code, f in (info.get("automatic_captions") or {}).items() if (t := track(code, f, "automatic"))]
    return people, sorted(automatic, key=lambda t: not t["code"].endswith("-orig"))


ORIGINAL = 10  # how yt-dlp marks the sound track that YouTube calls "original". The others are dubbed


def spoken(info: dict) -> str | None:
    """The language of the speaker, None when YouTube does not say. Of a dubbed video, YouTube names the original sound track.
    Of any other, it is what YouTube's own machine has heard, which can be wrong when somebody has a strong accent."""
    sound = [(f.get("language_preference") or 0, base(f["language"])) for f in info.get("formats") or [] if f.get("language") and not f["language"].endswith("-desc")]
    if original := [language for mark, language in sound if mark >= ORIGINAL]:
        return original[0]
    heard = {language for _, language in sound} or {base(t["code"]) for t in _tracks(info)[1]}
    if len(heard) == 1:
        return heard.pop()
    return base(info["language"]) if info.get("language") else None  # several, and none is called the original


def available(info: dict) -> list[str]:
    people, automatic = _tracks(info)
    return list(dict.fromkeys(t["language"] for t in people + automatic))


def choose_track(info: dict, lang: str | None = None) -> dict | None:
    """In this language, or None. Without one, in the spoken language. A person's captions before automatic ones."""
    people, automatic = _tracks(info)
    wanted = lang if lang and lang != ANY else spoken(info)
    if found := next((t for t in people + automatic if base(t["code"]) == wanted), None):
        return found
    if lang and lang != ANY:
        return None
    return _likeliest(automatic or people, info.get("title"))


def _likeliest(tracks: list, title: str | None, code=lambda t: t["code"]):
    """Captions in several languages, and YouTube does not say which one is spoken.
    The list is in alphabetical order, so the first means nothing."""
    latin = sum(c < "\u0250" for c in title or "" if c.isalpha()) * 2 >= sum(c.isalpha() for c in title or "")
    return next((t for t in tracks if (base(code(t)) == "en") == latin), tracks[0] if tracks else None)


def _choose_backup(tracks: list, lang: str | None, title: str | None = None):
    def first(wanted: str, among: list):
        return next((t for t in among if base(t.language_code) == wanted), None)
    people, automatic = [t for t in tracks if not t.is_generated], [t for t in tracks if t.is_generated]
    if lang and lang != ANY:
        return first(lang, people + automatic)
    if not automatic:
        return _likeliest(people, title, lambda t: t.language_code)
    heard = _likeliest(automatic, title, lambda t: t.language_code)
    return first(base(heard.language_code), people) or heard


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
