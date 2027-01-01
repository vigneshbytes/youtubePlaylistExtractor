"""The real reader, with yt-dlp's answers replaced by ones of the same shape."""

import io
import json
from pathlib import Path

import pytest
import yt_dlp

from yt2md import youtube
from yt2md.youtube import Blocked, NetworkProblem, NoPlaylist, Unavailable, YouTube, choose_track, classify, parse_json3

VIDEO = "F9BZ5JsnjYM"


def formats(name, *, translated=False):
    url = "https://www.youtube.com/api/timedtext?v=x&lang=en" + ("&tlang=en" if translated else "")
    return [{"ext": e, "url": f"{url}&fmt={e}", "name": name, "impersonate": True} for e in ("vtt", "json3")]


@pytest.mark.parametrize("message, kind", [
    ("[youtube] x: Sign in to confirm you’re not a bot. Use --cookies-from-browser", "blocked"),
    ("Unable to download API page: HTTP Error 429: Too Many Requests", "blocked"), ("All player responses are invalid. Your IP is likely being blocked by Youtube", "blocked"),
    ("This content isn't available, try again later. Your account has been rate-limited by YouTube", "blocked"),
    ("Sign in to confirm your age. This video may be inappropriate for some users.", "age_restricted"),
    ("Join this channel to get access to members-only content like this video", "members_only"),
    ("This video requires payment to watch", "paid"),
    ("Private video. Sign in if you've been granted access to this video", "private"),
    ("Video unavailable. This video is no longer available because the YouTube account has been terminated.", "deleted"),
    ("Video unavailable", "deleted"), ("This video has been removed by the uploader", "deleted"),
    ("The uploader has not made this video available in your country", "region_blocked"),
    ("Premieres in 3 hours", "not_released"), ("This live event will begin in 2 days.", "not_released"),
    ("Unable to download webpage: <urlopen error [Errno -3] Temporary failure in name resolution>", "network"),
    ("Read timed out. (read timeout=30.0)", "network"), ("HTTP Error 503: Service Unavailable", "network"),
    ("Failed to extract any player response; please report this issue", "unknown"), ("Watching the current video is odd", "unknown"),
])
def test_what_youtube_says_is_understood(message, kind):
    assert classify(message) == kind


def test_automatic_captions_as_youtube_sends_them():
    data = {"wireMagic": "pb3", "events": [
        {"tStartMs": 0, "dDurationMs": 203000, "id": 1, "wpWinPosId": 1},
        {"tStartMs": 160, "dDurationMs": 4000, "wWinId": 1, "segs": [{"utf8": "so"}, {"utf8": " today", "tOffsetMs": 240}, {"utf8": " we", "tOffsetMs": 600}]},
        {"tStartMs": 2150, "dDurationMs": 2010, "wWinId": 1, "aAppend": 1, "segs": [{"utf8": "\n"}]},
        {"tStartMs": 2160, "dDurationMs": 3000, "wWinId": 1, "segs": [{"utf8": "begin", "acAsrConf": 0}]}]}
    assert parse_json3(data) == [[160, 1160, "so today we"], [2160, 5160, "begin"]]


def test_track_choice():
    person, named, other = formats("English"), formats("English - IITM-OD"), formats("German")
    automatic = {"en-orig": formats("English (Original)"), "en": formats("English")}
    assert choose_track({"subtitles": {"de": other, "en-eEY6OEpapPo": named, "live_chat": [{"ext": "json"}]}, "automatic_captions": automatic}) == \
        {"given": named[1], "kind": "person", "code": "en-eEY6OEpapPo", "language": "English"}
    assert choose_track({"subtitles": {"de": other}, "automatic_captions": automatic})["code"] == "en-orig"
    assert choose_track({"subtitles": {"de": other}})["language"] == "German"
    several = {"ar": other, "de": other, "en": person, "hi": other}  # no automatic ones, so the spoken language is not known
    assert choose_track({"subtitles": several, "title": "But how do AI images work? | Guest video"})["code"] == "en"
    assert choose_track({"subtitles": {"en": person, "hi": other}, "title": "न्यूरल नेटवर्क क्या है? Part 1"})["code"] == "hi"
    assert choose_track({"subtitles": {"de": other, "en": person}, "language": "en-US"})["code"] == "en"
    assert choose_track({"subtitles": {"de": other}, "automatic_captions": automatic}, "de")["code"] == "de"
    assert choose_track({"automatic_captions": {"hi": formats("Hindi", translated=True), **automatic}}, "hi") is None  # never a translation, and never another language
    assert choose_track({"automatic_captions": {"hi": formats("Hindi", translated=True), **automatic}}, "any")["code"] == "en-orig"
    assert choose_track({"subtitles": {"live_chat": [{"ext": "json"}]}, "automatic_captions": {}}) is None


def sound(*tracks):
    """Formats as yt-dlp gives them: 10 is the sound track that YouTube calls the original, -1 any other."""
    return [{"acodec": "none"}, *({"language": language, "language_preference": mark} for language, mark in tracks)]


def test_who_speaks_and_which_captions():
    """Seen on a real list: a dubbed video came in Arabic, the first in the alphabet, though its speaker speaks English."""
    heard = {f"{code}{mark}": formats(name) for code, name in (("ar", "Arabic"), ("en", "English"), ("hi", "Hindi")) for mark in ("-orig", "")}
    dubbed = {"automatic_captions": heard, "formats": sound(("ar", -1), ("en-US", 10), ("hi", -1)), "title": "How might LLMs store facts"}
    assert youtube.spoken(dubbed) == "en" and youtube.available(dubbed) == ["Arabic", "English", "Hindi"]
    assert choose_track(dubbed, "any")["language"] == choose_track(dubbed)["language"] == choose_track(dubbed, "en")["language"] == "English"
    by_people = {**dubbed, "subtitles": {"ar": formats("Arabic"), "en": formats("English")}}
    assert choose_track(by_people, "any")["kind"] == "person" and choose_track(by_people, "any")["language"] == "English"
    # The other way round: a Hindi speaker, with captions in English by a person. YouTube says what it has heard.
    hindi = {"subtitles": {"en": formats("English")}, "automatic_captions": {"hi-orig": formats("Hindi (Original)"), "hi": formats("Hindi")}, "formats": sound(("hi", -1))}
    assert youtube.spoken(hindi) == "hi" and choose_track(hindi, "en")["kind"] == "person" and choose_track(hindi, "any")["language"] == "Hindi"
    assert youtube.spoken({**hindi, "formats": []}) == "hi"  # also without any sound track
    only = {"automatic_captions": hindi["automatic_captions"], "formats": sound(("hi", -1))}
    assert choose_track(only, "en") is None and youtube.available(only) == ["Hindi"]
    # Nobody says it: then the title decides about the captions, and nothing is claimed about the speaker.
    unsure = {"automatic_captions": heard, "title": "Sets and functions"}
    assert youtube.spoken(unsure) is None and choose_track(unsure, "any")["language"] == "English"
    assert youtube.spoken({"formats": sound(("en-desc", -10), ("en", 10))}) == "en" and youtube.spoken({}) is None


def test_languages_by_any_name():
    from yt2md import languages
    assert [languages.code_of(said) for said in ("English", "en", "EN-gb", "hindi", "any", "iw", "Bangla", "yue")] == ["en", "en", "en", "hi", "any", "he", "bn", "yue"]
    assert [languages.code_of(said) for said in (None, "", "english please", "e", "12")] == [None] * 5
    assert languages.name_of("en-US") == "English" and languages.name_of("yue") == "yue" and languages.name_of(None) is None
    assert all(languages.code_of(name) == code for code, name in languages.NAMES.items())


@pytest.fixture
def ytdlp(monkeypatch, tmp_path):
    """yt-dlp that returns `state["info"]`, warns and raises as told."""
    state = {"info": {}, "warnings": [], "error": None, "options": None, "body": b"", "sessions": 0}

    class Fake:
        def __init__(self, options):
            state["options"] = self.options = options

        cookiejar = ()

        def save_cookies(self):
            state["saved"] = state.get("saved", 0) + 1

        def close(self):
            state["sessions"] += 1

        def extract_info(self, url, **_):
            for w in state["warnings"]:
                self.options["logger"].warning(w)
            if state["error"]:
                raise yt_dlp.utils.DownloadError(state["error"])
            return state["info"]

        def dl(self, name, info, subtitle=False):
            assert subtitle and info["url"].startswith("https://") and info["impersonate"] is True and info["ext"] == "json3"  # all that yt-dlp had said
            Path(name).write_bytes(state["body"])
            return True, True
    youtube._preset()  # needs the real one, once
    monkeypatch.setattr(yt_dlp, "YoutubeDL", Fake)
    state["youtube"] = YouTube(tmp_path)
    return state


INFO = {"title": "W1_L0", "channel": "IIT Madras", "timestamp": 1594080000, "duration": 203, "description": "About", "tags": ["a"], "live_status": "not_live",
        "chapters": [{"start_time": 0.0, "end_time": 9.0, "title": "Intro"}], "subtitles": {"en": formats("English")}, "automatic_captions": {}}


def test_details(ytdlp):
    ytdlp["info"] = dict(INFO)
    got = ytdlp["youtube"].details(VIDEO)
    assert got["upload_date"] == "2020-07-07" and got["chapters"] == [{"start": 0.0, "title": "Intro"}] and got["track"]["code"] == "en"
    assert set(got) == {"id", "title", "channel", "upload_date", "duration", "description", "tags", "chapters", "track", "captions_hidden", "spoken", "available"}


def test_refused(ytdlp):
    ytdlp.update(info={"title": "W1_L0"}, warnings=["Sign in to confirm you’re not a bot."])
    with pytest.raises(Blocked):
        ytdlp["youtube"].details(VIDEO)
    ytdlp.update(warnings=["Unable to download API page: HTTP Error 403: Forbidden"])
    with pytest.raises(Blocked):
        ytdlp["youtube"].details(VIDEO)
    ytdlp.update(info=dict(INFO))  # one of several requests: the captions are there all the same
    assert ytdlp["youtube"].details(VIDEO)["track"]


def test_one_session_until_it_is_closed(ytdlp):
    ytdlp["info"] = dict(INFO)
    y = ytdlp["youtube"]
    y.details(VIDEO)
    first = y._session
    y.details(VIDEO)
    assert y._session is first and ytdlp["sessions"] == 0
    y.close()
    y.details(VIDEO)
    assert y._session is not first and ytdlp["sessions"] == 1


@pytest.mark.parametrize("change, warnings, error, reason", [
    ({"live_status": "is_live"}, [], None, "live"), ({"live_status": "is_upcoming"}, [], None, "not_released"),
    ({"subtitles": {}}, ["Private video. Sign in if you've been granted access"], None, "private"),
    ({}, [], "ERROR: [youtube] x: Video unavailable", "deleted"), ({}, [], "ERROR: [youtube] x: Something new", "unknown"),
])
def test_videos_that_cannot_be_had(ytdlp, change, warnings, error, reason):
    ytdlp.update(info={**INFO, **change}, warnings=warnings, error=error)
    with pytest.raises(Unavailable) as caught:
        ytdlp["youtube"].details(VIDEO)
    assert caught.value.reason == reason


def test_a_warning_about_something_else_is_no_reason_to_give_up(ytdlp):
    ytdlp.update(info=dict(INFO), warnings=["Some web client https formats have been skipped as they are missing a url", "No video formats found!"])
    assert ytdlp["youtube"].details(VIDEO)["title"] == "W1_L0"
    ytdlp.update(info={**INFO, "subtitles": {}}, warnings=["x: There are missing subtitles languages because a PO token was not provided."])
    got = ytdlp["youtube"].details(VIDEO)
    assert got["track"] is None and got["captions_hidden"]


def test_network_trouble_is_told_apart(ytdlp):
    ytdlp["error"] = "Unable to download webpage: timed out"
    with pytest.raises(NetworkProblem):
        ytdlp["youtube"].details(VIDEO)
    with pytest.raises(NetworkProblem):
        ytdlp["youtube"].playlist("PLx")


def test_empty_captions_are_a_failure_not_an_empty_file(ytdlp):
    track = {"given": {"url": "https://x", "ext": "json3", "impersonate": True}, "kind": "person", "code": "en", "language": "English"}
    for body in (b"", b"<html>", b'{"events": []}'):
        ytdlp["body"] = body
        with pytest.raises(NetworkProblem):
            ytdlp["youtube"].captions(track)
    ytdlp["body"] = json.dumps({"events": [{"tStartMs": 5, "dDurationMs": 10, "segs": [{"utf8": "नमस्ते"}]}]}).encode()
    assert ytdlp["youtube"].captions(track)["cues"] == [[5, 15, "नमस्ते"]]


def test_a_certificate_only_the_computer_knows(ytdlp, monkeypatch):
    """Where an antivirus or a company looks into secure connections. A browser accepts it, and yt-dlp when it is told to."""
    seen, extract = [], yt_dlp.YoutubeDL.extract_info

    def answer(self, url, **more):
        seen.append(self.options.get("compat_opts"))
        if not seen[-1]:
            self.options["logger"].warning("Unable to download webpage: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate")
            raise yt_dlp.utils.DownloadError("ERROR: [youtube] x: Failed to extract any player response")
        return extract(self, url, **more)
    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", answer)
    ytdlp["info"] = dict(INFO)
    assert ytdlp["youtube"].details(VIDEO)["title"] == "W1_L0" and seen == [set(), {"no-certifi"}]
    ytdlp["youtube"].close()
    assert ytdlp["youtube"].details(VIDEO) and seen == [set(), {"no-certifi"}, {"no-certifi"}]  # it is remembered
    ytdlp["error"] = "certificate verify failed: the clock of this computer is wrong"
    with pytest.raises(NetworkProblem):
        ytdlp["youtube"].details(VIDEO)
    assert len(seen) == 4


def test_a_ytdlp_that_has_renamed_its_preset(monkeypatch):
    """`yt2md update` always gets the newest yt-dlp, which may be newer than anything tested here."""
    real = dict(youtube._preset())
    assert {k: real[k] for k in youtube._PAUSES} == youtube._PAUSES
    for changed in (lambda _: (_ for _ in ()).throw(SystemExit(2)), lambda _: type("Told", (), {"ydl_opts": {}})):
        youtube._preset.cache_clear()
        monkeypatch.setattr(yt_dlp, "parse_options", changed)
        assert YouTube(Path("x")).pause() == (10, 20)
    youtube._preset.cache_clear()


def test_playlist(ytdlp):
    ytdlp["info"] = {"_type": "playlist", "title": "Maths", "uploader": "IIT", "playlist_count": 4, "entries": [
        {"id": VIDEO, "title": "One"}, {"id": "aaaaaaaaaaa", "title": "[Private video]"}, {"id": "bbbbbbbbbbb", "title": "[Deleted video]"}, None]}
    got = ytdlp["youtube"].playlist("PLx")
    assert (got["title"], got["claimed"]) == ("Maths", 4)
    assert [(v["title"], v["reason"]) for v in got["videos"]] == [("One", None), (None, "private"), (None, "deleted")]
    for error in ("ERROR: [youtube:tab] PLx: YouTube said: The playlist does not exist.", "This playlist is private"):
        ytdlp["error"] = error
        with pytest.raises(NoPlaylist):
            ytdlp["youtube"].playlist("PLx")


def test_backup_tool(monkeypatch, tmp_path):
    import youtube_transcript_api as yta

    class Track:
        def __init__(self, language, code, generated):
            self.language, self.language_code, self.is_generated = language, code, generated

        def fetch(self):
            return [yta.FetchedTranscriptSnippet(text="hello there", start=1.5, duration=2.0)]
    answer = {}

    class Api:
        def __init__(self, http_client):
            assert http_client

        def list(self, _):
            if "error" in answer:
                raise answer["error"]
            return answer["tracks"]
    monkeypatch.setattr(yta, "YouTubeTranscriptApi", Api)
    y = YouTube(tmp_path)
    answer["tracks"] = [Track("German", "de", False), Track("English - IITM-OD", "en-GB", False), Track("English (auto-generated)", "en", True)]
    assert y.backup(VIDEO) == {"kind": "person", "language": "English", "code": "en", "source": "youtube-transcript-api", "cues": [[1500, 3500, "hello there"]]}
    answer["tracks"] = [Track("Arabic (auto-generated)", "ar", True), Track("English (auto-generated)", "en", True)]
    assert y.backup(VIDEO, "How plants make food")["language"] == "English"
    y.lang = "hi"
    with pytest.raises(Unavailable, match="other_language") as none:
        y.backup(VIDEO)
    assert none.value.instead == "Arabic, English"
    y.lang = None
    answer["tracks"] = []
    with pytest.raises(Unavailable, match="no_captions"):
        y.backup(VIDEO)
    answer["error"] = yta.TranscriptsDisabled(VIDEO)
    with pytest.raises(Unavailable, match="no_captions"):
        y.backup(VIDEO)
    answer["error"] = yta.IpBlocked(VIDEO)
    with pytest.raises(NetworkProblem):
        y.backup(VIDEO)
    del answer["error"]
    with pytest.raises(NetworkProblem, match="refused earlier"):  # not asked again in this run
        y.backup(VIDEO)


def test_only_three_requests_for_a_video_and_none_for_its_files(tmp_path, monkeypatch):
    """The real yt-dlp, with YouTube's answers in the form it expects."""
    from yt_dlp.networking.common import Response
    asked, slept = [], []
    details = {"videoId": VIDEO, "title": "Lecture 1", "lengthSeconds": "203", "author": "IIT", "channelId": "UCaaaaaaaaaaaaaaaaaaaaaa", "shortDescription": "About it",
               "keywords": ["maths"], "isLiveContent": False}
    track = {"baseUrl": "https://www.youtube.com/api/timedtext?v=x", "languageCode": "en", "vssId": ".en", "name": {"simpleText": "English"}, "isTranslatable": True}
    player = {"videoDetails": details, "playabilityStatus": {"status": "OK"},
              "microformat": {"playerMicroformatRenderer": {"uploadDate": "2020-07-07", "lengthSeconds": "203"}},
              "captions": {"playerCaptionsTracklistRenderer": {"captionTracks": [track], "translationLanguages": [{"languageCode": "de", "languageName": {"simpleText": "German"}}]}},
              "streamingData": {"hlsManifestUrl": "https://manifest.googlevideo.com/x.m3u8", "dashManifestUrl": "https://manifest.googlevideo.com/x.mpd",
                                "adaptiveFormats": [{"itag": 140, "url": "https://r1.googlevideo.com/videoplayback?n=abc", "mimeType": 'audio/mp4; codecs="mp4a.40.2"', "bitrate": 1}]}}
    owner = {"videoSecondaryInfoRenderer": {"owner": {"videoOwnerRenderer": {"title": {"runs": [{"text": "IIT"}]}}}}}
    more = {"contents": {"twoColumnWatchNextResults": {"results": {"results": {"contents": [{"videoPrimaryInfoRenderer": {}}, owner]}}}}}
    page = f"<html><script>var ytInitialPlayerResponse = {json.dumps(player)};</script><script>var ytInitialData = {json.dumps(more)};</script></html>"

    def urlopen(self, request):
        url = request if isinstance(request, str) else request.url
        asked.append(url.split("?")[0].replace("https://www.youtube.com", ""))
        body = {"/watch": page, "/youtubei/v1/player": json.dumps(player),
                "/api/timedtext": json.dumps({"events": [{"tStartMs": 0, "dDurationMs": 900, "segs": [{"utf8": "Hello there"}]}]})}[asked[-1]].encode()
        return Response(io.BytesIO(body), url, {"Content-Type": "text/html" if asked[-1] == "/watch" else "application/json", "Content-length": str(len(body))})
    monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", urlopen)
    monkeypatch.setattr("time.sleep", slept.append)
    y = YouTube(tmp_path)
    for _ in range(2):
        got = y.details(VIDEO)
        assert (got["title"], got["channel"], got["upload_date"], got["duration"], got["tags"], got["description"]) == \
            ("Lecture 1", "IIT", "2020-07-07", 203, ["maths"], "About it")
        assert y.captions(got["track"]) == {"kind": "person", "language": "English", "code": "en", "source": "yt-dlp", "cues": [[0, 900, "Hello there"]]}
    assert asked == ["/watch", "/youtubei/v1/player", "/api/timedtext"] * 2
    assert slept.count(5.0) == 2 and 0.75 in slept  # yt-dlp's own pauses
    assert not list(tmp_path.rglob("captions*"))


@pytest.mark.parametrize("status, expected", [(None, NetworkProblem), (429, Blocked), (503, NetworkProblem)])
def test_the_real_ytdlp_tells_what_went_wrong(tmp_path, monkeypatch, status, expected):
    """Not a stand-in for it: whether it raises its errors, or only writes them down, is one of its settings."""
    from yt_dlp.networking.common import Response
    from yt_dlp.networking.exceptions import HTTPError, TransportError

    def urlopen(self, request):
        if not status:
            raise TransportError("[Errno 11001] getaddrinfo failed")
        raise HTTPError(Response(io.BytesIO(b""), request if isinstance(request, str) else request.url, {}, status=status, reason="No"))
    monkeypatch.setattr(yt_dlp.YoutubeDL, "urlopen", urlopen)
    monkeypatch.setattr("time.sleep", lambda _: None)
    y = YouTube(tmp_path)
    for ask in (lambda: y.details(VIDEO), lambda: y.playlist("PLZHQObOWTQDPD3MizzM2xVFitgF8hE_ab"),
                lambda: y.captions({"given": {"url": "https://www.youtube.com/api/timedtext?v=x&fmt=json3", "ext": "json3"}, "kind": "person", "code": "en", "language": "English"})):
        with pytest.raises(expected):
            ask()


def test_the_settings_are_ytdlps_own():
    """Its defaults, and the preset its authors made for many videos. An update that changes them changes ours."""
    own = yt_dlp.parse_options(["--ignore-config"]).ydl_opts
    ours = youtube._preset()
    assert {k for k in ours if ours[k] != own.get(k) and k != "outtmpl"} == {"sleep_interval", "max_sleep_interval", "sleep_interval_requests", "sleep_interval_subtitles"}
    assert YouTube(Path("x")).pause() == (10, 20)
    assert youtube._clients() and all(c in yt_dlp.extractor.youtube._base.INNERTUBE_CLIENTS for c in youtube._clients())
