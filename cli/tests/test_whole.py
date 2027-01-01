"""The whole program on the real yt-dlp. Only YouTube's answers are made up, in the form yt-dlp expects.
The other tests replace yt-dlp, so they cannot see how it says that something went wrong."""

import io
import json
import time
from http.cookiejar import Cookie

import pytest
from yt2md import check, cli, engine, net, store, youtube
from yt_dlp import YoutubeDL, version
from yt_dlp.networking.common import Response
from yt_dlp.networking.exceptions import HTTPError, TransportError
from yt_dlp.utils import networking

LINKS = " ".join(f"https://youtu.be/aaaaaaaaaa{n}" for n in range(1, 7))
THIRD = "aaaaaaaaaa3"


def player(video, status=None):
    track = {"baseUrl": f"https://www.youtube.com/api/timedtext?v={video}", "languageCode": "en", "vssId": ".en", "name": {"simpleText": "English"}, "isTranslatable": True}
    return {"videoDetails": {"videoId": video, "title": f"Lecture {video[-1]}", "lengthSeconds": "203", "author": "IIT", "channelId": "UCaaaaaaaaaaaaaaaaaaaaaa", "shortDescription": "About it",
                             "isLiveContent": False}, "playabilityStatus": status or {"status": "OK"}, "microformat": {"playerMicroformatRenderer": {"uploadDate": "2020-07-07"}},
            **({} if status else {"captions": {"playerCaptionsTracklistRenderer": {"captionTracks": [track]}}})}


@pytest.fixture
def site(world, monkeypatch):
    """YouTube, with a `trouble(what, video)` that may raise, or return another state for a video."""
    class Site:
        asked: list = []
        trouble = staticmethod(lambda what, video: None)

        def run(self, *args):
            monkeypatch.setattr("time.sleep", lambda _: None)
            return world.run(*args)

        def guest(self, n):
            return next((c.value for c in self.seen[n][0] if c.name == "VISITOR_INFO1_LIVE"), None)

    site = Site()
    site.asked, site.seen, site.guests = [], [], 0
    owner = {"videoSecondaryInfoRenderer": {"owner": {"videoOwnerRenderer": {"title": {"runs": [{"text": "IIT"}]}}}}}
    around = {"contents": {"twoColumnWatchNextResults": {"results": {"results": {"contents": [{"videoPrimaryInfoRenderer": {}}, owner]}}}}}

    def urlopen(self, request):
        url = request if isinstance(request, str) else request.url
        what = url.split("?")[0].rsplit("/", 1)[1]
        if what == "oembed":
            video = url[-11:]
            site.trouble(what, video)
        else:
            video = url.split("v=")[1][:11] if "v=" in url else json.loads(request.data)["videoId"]
        site.asked.append((what, video))
        site.seen.append((self.cookiejar.get_cookies_for_url("https://www.youtube.com/"), self.params["http_headers"]["User-Agent"]))
        if not any(c.name == "VISITOR_INFO1_LIVE" for c in site.seen[-1][0]):  # somebody new gets a number, as from the real one
            site.guests += 1
            self.cookiejar.set_cookie(Cookie(0, "VISITOR_INFO1_LIVE", f"guest{site.guests}", None, False, ".youtube.com", True, True, "/", True, True, time.time() + 9e6, False, None, None, {}))
        said = player(video, site.trouble(what, video))
        body = {"watch": f"<script>var ytInitialPlayerResponse = {json.dumps(said)};</script><script>var ytInitialData = {json.dumps(around)};</script>", "player": json.dumps(said),
                "next": json.dumps(around), "oembed": json.dumps({"title": "A title", "author_name": "IIT"}), "timedtext": json.dumps({"events": [{"tStartMs": 0, "dDurationMs": 900, "segs": [{"utf8": f"Hello from {video}. "}]}]})}[what].encode()
        return Response(io.BytesIO(body), url, {"Content-Type": "text/html" if what == "watch" else "application/json", "Content-length": str(len(body))})
    monkeypatch.setattr(YoutubeDL, "urlopen", urlopen)
    monkeypatch.setattr(youtube.YouTube, "pause", lambda self: (0, 0))
    monkeypatch.setattr(youtube.YouTube, "backup", lambda *_: (_ for _ in ()).throw(youtube.NetworkProblem("not here")))
    monkeypatch.setattr(cli.App.__init__, "__defaults__", (youtube.YouTube,))
    real = cli.run
    monkeypatch.setattr(cli, "run", lambda argv, make_youtube=None: real(argv, make_youtube=youtube.YouTube))
    return site


def saved(done):
    return [e["id"][-1] for e in done.event("video") if e["result"] == "saved"]


def no(status):
    return HTTPError(Response(io.BytesIO(b""), "https://www.youtube.com/", {}, status=status, reason="No"))


def test_six_links(site):
    done = site.run(LINKS, "--yes", "--json")
    assert done.code == 0 and saved(done) == list("123456") and len(site.asked) == 18


def test_the_internet_goes_away_and_comes_back(site, monkeypatch):
    """It waits, and no video is counted as failed."""
    gone = [True]

    def trouble(what, video):
        if video == THIRD and gone[0]:
            raise TransportError("[Errno 11001] getaddrinfo failed")
    site.trouble = trouble
    looks = iter([False, False, True])

    def online():
        here = next(looks, True)
        gone[0] = not here
        return here
    monkeypatch.setattr(engine, "online", online)
    done = site.run(LINKS, "--yes", "--json")
    assert done.code == 0 and saved(done) == list("123456") and [w["reason"] for w in done.event("wait")] == ["no_internet"]


@pytest.mark.parametrize("how", ["429 for the page and the data", "429 for the captions", "not a robot"])
def test_every_way_youtube_refuses_is_a_refusal(site, monkeypatch, how):
    """Then nothing more is asked until the wait is over. The next video would only be the next question."""
    waited, refused = [], engine.Engine.refused
    monkeypatch.setattr(engine.Engine, "refused", lambda self, wait: waited.append(wait) or refused(self, wait))

    def trouble(what, video):
        if video != THIRD or len(waited) == 2:
            return None
        if how == "not a robot":
            return {"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm you’re not a bot"}
        if how == "429 for the page and the data" or what == "timedtext":
            raise no(429)
    site.trouble = trouble
    done = site.run(LINKS, "--yes", "--json")
    assert [w["reason"] for w in done.event("wait")] == ["youtube_refusing"] * 2, done.out
    assert done.code == 0 and saved(done) == list("123456")
    first, last = (f([i for i, (_, v) in enumerate(site.asked) if v == THIRD]) for f in (min, max))
    assert {v for _, v in site.asked[first:last]} == {THIRD}  # nobody else was asked for in between


@pytest.mark.parametrize("status, reason", [
    ({"status": "LOGIN_REQUIRED", "reason": "Private video", "messages": ["This is a private video."]}, "private"),
    ({"status": "ERROR", "reason": "Video unavailable"}, "deleted"),
    ({"status": "UNPLAYABLE", "reason": "Join this channel to get access to members-only content like this video, and other exclusive perks."}, "members_only"),
    ({"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm your age", "desktopLegacyAgeGateReason": 1}, "age_restricted"),
])
def test_a_video_that_cannot_be_had_is_named_and_the_rest_is_saved(site, status, reason):
    site.trouble = lambda what, video: status if video == THIRD else None
    done = site.run(LINKS, "--yes", "--json")
    assert done.code == 3 and saved(done) == list("12456") and not done.event("wait")
    assert [e["reason"] for e in done.event("video") if e["result"] != "saved"] == [reason]


def test_youtube_has_changed_everything(site):
    """Five in a row fail in the same way, so the rest is not asked for."""
    site.trouble = lambda what, video: {"status": "ERROR", "reason": "Something nobody has seen before"}
    done = site.run(LINKS, "--yes", "--json")
    assert done.code == 1 and len({v for _, v in site.asked}) == 5


def test_every_command_is_the_same_guest(site, world, monkeypatch):
    """As a browser is. yt-dlp alone would be somebody new at every start, with another version of Chrome."""
    monkeypatch.setattr(check, "ask", REAL_ASK)
    for n, agent in enumerate(("Chrome/153", "Chrome/157", "Chrome/159"), 1):
        monkeypatch.setitem(networking.std_headers, "User-Agent", agent)
        assert site.run("check", f"https://youtu.be/aaaaaaaaaa{n}", "--json").code == 0
        assert site.run(f"https://youtu.be/aaaaaaaaaa{n}", "--yes", "--json").code == 0
    assert len(site.seen) == 12 and site.guests == 1 and {site.guest(n) for n in range(1, 12)} == {"guest1"}
    assert {agent for _, agent in site.seen} == {"Chrome/153"}
    monkeypatch.setattr(version, "__version__", "2027.01.01")  # updated, as a browser is
    site.run("https://youtu.be/aaaaaaaaaa4", "--yes", "--json")
    assert site.seen[-1][1] == "Chrome/159" and site.guest(-1) == "guest1"
    for n, damaged in enumerate((b"\xff\xfe\x00", b"[{", b"no cookies\n"), 5):
        (world.home / "cache/guest.txt").write_bytes(damaged)
        (world.home / "cache/browser.json").write_bytes(damaged)
        store.Store(world.home).note_manners(last=0)
        assert site.run(f"https://youtu.be/aaaaaaaaaa{n}", "--yes", "--json").code == 0


def test_a_guest_who_is_refused_twice_in_a_row_is_given_up(site):
    """After the first refusal it waits and comes back as the same one. Only when that does not help, as somebody new."""
    def trouble(what, video):
        return {"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm you’re not a bot"} if video == THIRD and site.guest(-1) == "guest1" else None
    site.trouble = trouble
    done = site.run(LINKS, "--yes", "--json")
    assert done.code == 0 and saved(done) == list("123456") and len(done.event("wait")) == 2 and site.guests == 2


REAL_ASK = check.ask


@pytest.mark.parametrize("status, state, kind", [(None, "works", ""), (404, "broken", "not_there"), (401, "unsure", "restricted"), (429, "unsure", "not_checked"), (0, "unsure", "not_checked")])
def test_links_are_checked_through_ytdlp_too(site, tmp_path, status, state, kind):
    def trouble(what, video):
        if status is not None:
            raise no(status) if status else TransportError("[Errno 11001] getaddrinfo failed")
    site.trouble = trouble
    told = REAL_ASK("https://www.youtube.com/watch?v=aaaaaaaaaa1", youtube.YouTube(tmp_path).get)
    assert (told["state"], told["kind"]) == (state, kind) and isinstance(net.Answer(404), OSError)


PLAIN = player


def says(tracks, sounds=()):
    """What YouTube tells about languages, in the form seen in January 2027. tracks: (code, automatic), sounds: (id, name, default)."""
    def changed(video, status=None):
        told = PLAIN(video, status)
        told["captions"] = {"playerCaptionsTracklistRenderer": {"captionTracks": [
            {"baseUrl": f"https://www.youtube.com/api/timedtext?v={video}&lang={code}{'&kind=asr' if heard else ''}", "languageCode": code, "vssId": f"{'a' if heard else ''}.{code}",
             "name": {"simpleText": {"ar": "Arabic", "en": "English", "hi": "Hindi"}[code] + (" (auto-generated)" if heard else "")}, "isTranslatable": True, **({"kind": "asr"} if heard else {})}
            for code, heard in tracks], "translationLanguages": [{"languageCode": c, "languageName": {"simpleText": n}} for c, n in (("ar", "Arabic"), ("en", "English"), ("hi", "Hindi"))]}}
        told["streamingData"] = {"expiresInSeconds": "21540", "adaptiveFormats": [
            {"itag": 140, "url": f"https://x.googlevideo.com/videoplayback?itag=140&xtags={i}", "mimeType": 'audio/mp4; codecs="mp4a.40.2"', "bitrate": 130000, "contentLength": "1000", "approxDurationMs": "203000",
             "quality": "tiny", "audioQuality": "AUDIO_QUALITY_MEDIUM", "audioSampleRate": "44100", "audioChannels": 2, **({"audioTrack": {"id": i, "displayName": name, "audioIsDefault": default}} if name else {})}
            for i, name, default in sounds or (("", "", False),)]}
        return told
    return changed


@pytest.mark.parametrize("name, tracks, sounds, options, wanted", [
    # A dubbed video. Arabic comes first in the list, and was taken until version 0.6.1.
    ("dubbed", (("ar", True), ("en", True), ("hi", True)), (("ar.3", "Arabic", False), ("en-US.4", "English (US) original", True), ("hi.3", "Hindi", False)), ("--lang", "any"), ("saved", "English", "English")),
    ("dubbed, for a visitor from India", (("en", True), ("hi", True)), (("en-US.4", "English (US) original", False), ("hi.3", "Hindi", True)), ("--spoken", "en"), ("saved", "English", "English")),
    ("English", (("en", True),), (), ("--spoken", "en"), ("saved", "English", "English")),
    ("a Hindi speaker, captions in English by a person", (("en", False), ("hi", True)), (), ("--spoken", "en"), ("skipped", "other_speaker", "Hindi")),
    ("the same, and nobody said anything about speakers", (("en", False), ("hi", True)), (), (), ("skipped", "other_speaker", "Hindi")),
    ("the same, and English was named, as an assistant may do", (("en", False), ("hi", True)), (), ("--lang", "en"), ("skipped", "other_speaker", "Hindi")),
    ("the same, when a translation is fine", (("en", False), ("hi", True)), (), ("--spoken", "any"), ("saved", "English", "Hindi")),
    ("an English speaker, and captions in Hindi are wanted", (("en", True), ("hi", False)), (), ("--lang", "hi"), ("saved", "Hindi", "English")),
    ("a Hindi speaker, dubbed into English", (("en", True), ("hi", True)), (("en.3", "English", True), ("hi.4", "Hindi original", False)), (), ("skipped", "other_speaker", "Hindi")),
    ("only Hindi", (("hi", True),), (), (), ("listed", "other_language", "Hindi")),
    ("only Hindi, and that is fine", (("hi", True),), (), ("--lang", "any"), ("saved", "Hindi", "Hindi")),
    ("captions by people only: nobody says who speaks", (("en", False), ("hi", False)), (), ("--spoken", "en"), ("saved", "English", None)),
])
def test_who_speaks(site, monkeypatch, name, tracks, sounds, options, wanted):
    monkeypatch.setitem(globals(), "player", says(tracks, sounds))
    done = site.run("https://youtu.be/aaaaaaaaaa1", *options, "--yes", "--json")
    video = done.event("video")[0]
    assert (video["result"], *((video["language"], video["spoken"]) if video["result"] == "saved" else (video["reason"], video["instead"]))) == wanted, name
    assert [what for what, _ in site.asked] == ["watch", "player"] + ["timedtext"] * (wanted[0] == "saved")  # and not one question more
