"""Does a link work? Asks the service YouTube has for link previews, which needs one small request."""

import json
import logging
import time
import urllib.parse

from yt2md import net
from yt2md.links import Found, Link

log = logging.getLogger("yt2md")
SERVICE = "https://www.youtube.com/oembed"
PAUSE = 0.5
SILENT = 2  # so many questions without an answer, and no more are asked
WORKS, BROKEN, UNSURE = "works", "broken", "unsure"


def address(link: Link) -> str:
    if link.playlist:
        return f"https://www.youtube.com/playlist?list={link.playlist}"
    return f"https://www.youtube.com/watch?v={link.video}"


def ask(url: str) -> dict:
    """{state, title, channel, kind, message}"""
    query = f"{SERVICE}?{urllib.parse.urlencode({'format': 'json', 'url': url})}"
    try:
        told = json.loads(net.get(query, 15).decode("utf-8", "replace"))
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


def check(found: list[Found], *, online: bool = True):
    """Yields a verdict for each link, as soon as it is known."""
    asked = silent = 0
    for one in found:
        if not one.link:
            yield {"text": one.text, "state": BROKEN, "what": None, "url": None, "title": None, "channel": None, "kind": one.kind, "message": one.message}
            continue
        what = "video and playlist" if one.link.both else "playlist" if one.link.playlist else "video"
        verdict = _no(UNSURE, "not_checked", "Its form is right. It was not looked up.")
        for url in ([address(one.link.only("video"))] if one.link.video else []) + ([address(one.link.only("playlist"))] if one.link.playlist else []) if online else []:
            if silent >= SILENT:
                verdict = _no(UNSURE, "not_checked", "Not looked up, because YouTube did not answer for the links before it. Try the check again later.")
                break
            time.sleep(PAUSE if asked else 0)
            asked += 1
            verdict = ask(url)
            silent = silent + 1 if verdict["kind"] == "not_checked" else 0
            if verdict["state"] != WORKS:
                break
        yield {"text": one.text, "state": verdict["state"], "what": what, "url": address(one.link), "title": verdict["title"], "channel": verdict["channel"],
               "kind": verdict["kind"], "message": verdict["message"]}
