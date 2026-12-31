"""The whole program on the real yt-dlp. Only YouTube's answers are made up, in the form yt-dlp expects.
The other tests replace yt-dlp, so they cannot see how it says that something went wrong."""

import io
import json

import pytest
from yt2md import cli, engine, youtube
from yt_dlp import YoutubeDL
from yt_dlp.networking.common import Response
from yt_dlp.networking.exceptions import HTTPError, TransportError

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

    site = Site()
    site.asked = []
    owner = {"videoSecondaryInfoRenderer": {"owner": {"videoOwnerRenderer": {"title": {"runs": [{"text": "IIT"}]}}}}}
    around = {"contents": {"twoColumnWatchNextResults": {"results": {"results": {"contents": [{"videoPrimaryInfoRenderer": {}}, owner]}}}}}

    def urlopen(self, request):
        url = request if isinstance(request, str) else request.url
        what = url.split("?")[0].rsplit("/", 1)[1]
        video = url.split("v=")[1][:11] if "v=" in url else json.loads(request.data)["videoId"]
        site.asked.append((what, video))
        said = player(video, site.trouble(what, video))
        body = {"watch": f"<script>var ytInitialPlayerResponse = {json.dumps(said)};</script><script>var ytInitialData = {json.dumps(around)};</script>", "player": json.dumps(said),
                "next": json.dumps(around), "timedtext": json.dumps({"events": [{"tStartMs": 0, "dDurationMs": 900, "segs": [{"utf8": f"Hello from {video}. "}]}]})}[what].encode()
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
