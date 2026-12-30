"""The real reader, with yt-dlp's answers replaced by ones of the same shape."""

import io
import json

import pytest
import yt_dlp

from yt2md import youtube
from yt2md.youtube import Blocked, NetworkProblem, NoPlaylist, Unavailable, YouTube, choose_track, classify, parse_json3

VIDEO = "F9BZ5JsnjYM"


def formats(name, *, translated=False):
    url = "https://www.youtube.com/api/timedtext?v=x&lang=en" + ("&tlang=en" if translated else "")
    return [{"ext": e, "url": f"{url}&fmt={e}", "name": name} for e in ("vtt", "json3")]


@pytest.mark.parametrize("message, kind", [
    ("[youtube] x: Sign in to confirm you’re not a bot. Use --cookies-from-browser", "blocked"),
    ("Unable to download API page: HTTP Error 429: Too Many Requests", "blocked"),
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
        {"url": named[1]["url"], "kind": "person", "code": "en-eEY6OEpapPo", "language": "English"}
    assert choose_track({"subtitles": {"de": other}, "automatic_captions": automatic})["code"] == "en-orig"
    assert choose_track({"subtitles": {"de": other}})["language"] == "German"
    assert choose_track({"subtitles": {"de": other, "en": person}, "language": "en-US"})["code"] == "en"
    assert choose_track({"subtitles": {"de": other}, "automatic_captions": automatic}, "de")["code"] == "de"
    assert choose_track({"automatic_captions": {"hi": formats("Hindi", translated=True), **automatic}}, "hi")["code"] == "en-orig"  # never a translation
    assert choose_track({"subtitles": {"live_chat": [{"ext": "json"}]}, "automatic_captions": {}}) is None


@pytest.fixture
def ytdlp(monkeypatch, tmp_path):
    """yt-dlp that returns `state["info"]`, warns and raises as told."""
    state = {"info": {}, "warnings": [], "error": None, "comments": lambda: {"comments": []}, "options": None, "body": b""}

    class Fake:
        def __init__(self, options):
            state["options"] = self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def extract_info(self, url, **_):
            for w in state["warnings"]:
                self.options["logger"].warning(w)
            if state["error"]:
                raise yt_dlp.utils.DownloadError(state["error"])
            return state["info"]

        def post_extract(self, info):
            info.update(state["comments"]())

        def urlopen(self, url):
            return io.BytesIO(state["body"])
    monkeypatch.setattr(yt_dlp, "YoutubeDL", Fake)
    state["youtube"] = YouTube(tmp_path, comments=20)
    return state


INFO = {"title": "W1_L0", "channel": "IIT Madras", "timestamp": 1594080000, "duration": 203, "description": "About", "tags": ["a"], "live_status": "not_live",
        "chapters": [{"start_time": 0.0, "end_time": 9.0, "title": "Intro"}], "subtitles": {"en": formats("English")}, "automatic_captions": {}}


def test_details(ytdlp):
    ytdlp["info"] = dict(INFO)
    ytdlp["comments"] = lambda: {"comments": [
        {"id": "a", "text": "good", "author": "@somebody", "parent": "root", "like_count": 5, "author_id": "UC123", "author_url": "https://x"},
        {"id": "a.b", "text": "reply", "author": "@iit", "author_is_uploader": True, "parent": "a"}]}
    got = ytdlp["youtube"].details(VIDEO)
    assert got["upload_date"] == "2020-07-07" and got["chapters"] == [{"start": 0.0, "title": "Intro"}] and got["track"]["code"] == "en"
    assert got["comments"] == [{"id": "a", "parent": "root", "author": "@somebody", "owner": False, "text": "good"},
                               {"id": "a.b", "parent": "a", "author": "@iit", "owner": True, "text": "reply"}]  # and nothing else about people
    options = ytdlp["options"]
    assert options["skip_download"] and options["sleep_interval_requests"] == 0.75 and options["getcomments"]
    assert options["extractor_args"]["youtube"]["max_comments"] == ["all", "20", "all", "10"]


def test_refused_means_no_further_questions(ytdlp):
    ytdlp.update(info={"title": "W1_L0"}, warnings=["Sign in to confirm you’re not a bot."], comments=lambda: pytest.fail("asked for comments"))
    with pytest.raises(Blocked):
        ytdlp["youtube"].details(VIDEO)


def test_comments_that_fail_do_not_matter(ytdlp):
    def broken():
        raise yt_dlp.utils.ExtractorError("comments are odd")
    ytdlp.update(info=dict(INFO), comments=broken)
    assert ytdlp["youtube"].details(VIDEO)["comments_failed"]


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
    track = {"url": "https://x", "kind": "person", "language": "English"}
    for body in (b"", b"<html>", b'{"events": []}'):
        ytdlp["body"] = body
        with pytest.raises(NetworkProblem):
            ytdlp["youtube"].captions(track)
    ytdlp["body"] = json.dumps({"events": [{"tStartMs": 5, "dDurationMs": 10, "segs": [{"utf8": "नमस्ते"}]}]}).encode()
    assert ytdlp["youtube"].captions(track)["cues"] == [[5, 15, "नमस्ते"]]


def test_playlist(ytdlp):
    ytdlp["info"] = {"_type": "playlist", "title": "Maths", "uploader": "IIT", "playlist_count": 4, "entries": [
        {"id": VIDEO, "title": "One"}, {"id": "aaaaaaaaaaa", "title": "[Private video]"}, {"id": "bbbbbbbbbbb", "title": "[Deleted video]"}, None]}
    got = ytdlp["youtube"].playlist("PLx")
    assert (got["title"], got["channel"], got["claimed"]) == ("Maths", "IIT", 4)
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
    assert y.backup(VIDEO) == {"kind": "person", "language": "English", "source": "youtube-transcript-api", "cues": [[1500, 3500, "hello there"]]}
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


def test_the_real_ytdlp_accepts_our_options(tmp_path):
    y = YouTube(tmp_path)
    options = y._options(youtube._Listener(), ignore_no_formats_error=True, getcomments=True, writesubtitles=True, writeautomaticsub=True)
    with yt_dlp.YoutubeDL(options) as ydl:
        assert ydl._js_runtimes["deno"].info.supported  # the Deno installed with yt2md is found and new enough
