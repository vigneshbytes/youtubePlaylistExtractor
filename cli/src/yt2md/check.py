"""Does a link work? Asks the service YouTube has for link previews, which needs one small request."""

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from yt2md.links import Found, Link

log = logging.getLogger("yt2md")
SERVICE = "https://www.youtube.com/oembed"
PAUSE = 0.5
WORKS, BROKEN, UNSURE = "works", "broken", "unsure"


def address(link: Link) -> str:
    if link.playlist:
        return f"https://www.youtube.com/playlist?list={link.playlist}"
    return f"https://www.youtube.com/watch?v={link.video}"


def ask(url: str) -> dict:
    """{state, title, channel, kind, message}"""
    query = f"{SERVICE}?{urllib.parse.urlencode({'format': 'json', 'url': url})}"
    try:
        with urllib.request.urlopen(query, timeout=15) as answer:
            told = json.loads(answer.read().decode("utf-8", "replace"))
            return {"state": WORKS, "title": told.get("title"), "channel": told.get("author_name"), "kind": "", "message": ""}
    except urllib.error.HTTPError as error:
        log.info("link check of %s: HTTP %s", url, error.code)
        if error.code in (400, 404):
            return _no(BROKEN, "not_there", "YouTube has nothing at this link. It was deleted or mistyped, or it is a private playlist.")
        if error.code in (401, 403):
            return _no(UNSURE, "restricted", "It exists, but is private or may not be shown on other sites. Saving it will show which.")
        return _no(UNSURE, "not_checked", f"YouTube did not answer the question (HTTP {error.code}). Try the check again later.")
    except (OSError, ValueError) as error:
        log.info("link check of %s: %s", url, error)
        return _no(UNSURE, "not_checked", "YouTube could not be reached. Check the internet connection.")


def _no(state: str, kind: str, message: str) -> dict:
    return {"state": state, "title": None, "channel": None, "kind": kind, "message": message}


def check(found: list[Found], *, online: bool = True):
    """Yields a verdict for each link, as soon as it is known."""
    asked = 0
    for one in found:
        if not one.link:
            yield {"text": one.text, "state": BROKEN, "what": None, "url": None, "title": None, "channel": None, "kind": one.kind, "message": one.message}
            continue
        what = "video and playlist" if one.link.both else "playlist" if one.link.playlist else "video"
        verdict = _no(UNSURE, "not_checked", "Its form is right. It was not looked up.")
        for url in ([address(one.link.only("video"))] if one.link.video else []) + ([address(one.link.only("playlist"))] if one.link.playlist else []) if online else []:
            time.sleep(PAUSE if asked else 0)
            asked += 1
            verdict = ask(url)
            if verdict["state"] != WORKS:
                break
        yield {"text": one.text, "state": verdict["state"], "what": what, "url": address(one.link), "title": verdict["title"], "channel": verdict["channel"],
               "kind": verdict["kind"], "message": verdict["message"]}
