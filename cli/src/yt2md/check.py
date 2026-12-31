"""Does a link work? Asks the service YouTube has for link previews, which needs one small request.

It is asked as the same visitor who saves the videos, slowly, and once: what it said is kept for an hour, so that saving
right after a check asks nothing again."""

import json
import logging
import time
import urllib.parse
from collections.abc import Callable, Iterator
from pathlib import Path

from yt2md import store
from yt2md.links import Found, Link

log = logging.getLogger("yt2md")
SERVICE = "https://www.youtube.com/oembed"
PAUSE = 2
FRESH = 3600  # so long an answer is good
SILENT = 2  # so many questions without an answer, and no more are asked
WORKS, BROKEN, UNSURE = "works", "broken", "unsure"


def address(link: Link) -> str:
    if link.playlist:
        return f"https://www.youtube.com/playlist?list={link.playlist}"
    return f"https://www.youtube.com/watch?v={link.video}"


class Known:
    """What was said about links in the last hour."""

    def __init__(self, home: Path) -> None:
        self.file = home / "cache" / "links.json"
        try:
            told = json.loads(self.file.read_text(encoding="utf-8"))
            self.told = {k: v for k, v in told.items() if 0 <= time.time() - v["at"] < FRESH}
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            self.told = {}

    @staticmethod
    def _key(link: Link) -> str:
        return f"{link.playlist or ''} {link.video or ''}"

    def get(self, link: Link) -> dict | None:
        return self.told.get(self._key(link))

    def add(self, link: Link, verdict: dict) -> None:
        self.told[self._key(link)] = {**verdict, "at": time.time()}

    def save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        store.write_file(self.file, json.dumps(self.told, ensure_ascii=False))


def ask(url: str, get: Callable[[str], bytes]) -> dict:
    """{state, title, channel, kind, message}"""
    query = f"{SERVICE}?{urllib.parse.urlencode({'format': 'json', 'url': url})}"
    try:
        told = json.loads(get(query).decode("utf-8", "replace"))
        return {"state": WORKS, "title": told.get("title"), "channel": told.get("author_name"), "kind": "", "message": ""}
    except (OSError, ValueError, AttributeError) as error:
        log.info("link check of %s: %s", url, error)
        code = getattr(error, "code", None)
    if code in (400, 404):
        return _no(BROKEN, "not_there", "YouTube has nothing at this link. It was deleted or mistyped, or it is a private playlist.")
    if code in (401, 403):
        return _no(UNSURE, "restricted", "It exists, but is private or may not be shown on other sites. Saving it will show which.")
    if code:
        return _no(UNSURE, "not_checked", f"YouTube did not answer the question (HTTP {code}). Try the check again later.")
    return _no(UNSURE, "not_checked", "YouTube could not be reached. Check the internet connection.")


def _no(state: str, kind: str, message: str) -> dict:
    return {"state": state, "title": None, "channel": None, "kind": kind, "message": message}


def check(found: list[Found], known: Known, get: Callable[[str], bytes] | None = None, *, why_not: str = "Its form is right. It was not looked up.") -> Iterator[dict]:
    """Yields a verdict for each link, as soon as it is known. Without `get` nobody is asked."""
    asked = silent = 0
    for one in found:
        if not one.link:
            yield {"text": one.text, "state": BROKEN, "what": None, "url": None, "title": None, "channel": None, "kind": one.kind, "message": one.message}
            continue
        what = "video and playlist" if one.link.both else "playlist" if one.link.playlist else "video"
        verdict = known.get(one.link) or _no(UNSURE, "not_checked", why_not)
        # Whoever checks a broken link again has probably done something about it.
        addresses = [address(one.link.only(w)) for w, there in (("video", one.link.video), ("playlist", one.link.playlist)) if there] if get and verdict["state"] != WORKS else []
        for url in addresses:
            if silent >= SILENT:
                verdict = _no(UNSURE, "not_checked", "Not looked up, because YouTube did not answer for the links before it. Try the check again later.")
                break
            time.sleep(PAUSE if asked else 0)
            asked += 1
            verdict = ask(url, get)
            silent = silent + 1 if verdict["kind"] == "not_checked" else 0
            if verdict["state"] != WORKS:
                break
        if addresses and verdict["kind"] != "not_checked":
            known.add(one.link, verdict)
        yield {"text": one.text, "state": verdict["state"], "what": what, "url": address(one.link), "title": verdict["title"], "channel": verdict["channel"],
               "kind": verdict["kind"], "message": verdict["message"]}
