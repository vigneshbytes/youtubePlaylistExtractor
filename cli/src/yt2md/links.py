"""What a pasted link points to. Nothing here contacts YouTube."""

import html
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

VIDEO_ID = re.compile(r"[\w-]{11}")
PLAYLIST_ID = re.compile(r"(?:PL|UU|FL|OL|EC|EL)[\w-]{10,}")
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
         "youtube-nocookie.com", "www.youtube-nocookie.com"}
EXAMPLE = "https://www.youtube.com/playlist?list=PL..."


class BadLink(Exception):
    """The message is written for the person who pasted the link."""


@dataclass(frozen=True)
class Link:
    playlist: str | None = None
    video: str | None = None

    @property
    def both(self) -> bool:
        return bool(self.playlist and self.video)

    def only(self, what: str) -> "Link":
        return Link(playlist=self.playlist) if what == "playlist" else Link(video=self.video)


def parse_links(text: str) -> list[Link]:
    """Every link in the text, each once. Raises BadLink when one cannot be used."""
    words = [w for w in re.split(r"[\s,]+", text.strip()) if w.strip("\"'<>")]
    if not words:
        raise BadLink("Nothing was pasted.")
    found = [w for w in words if "/" in w or PLAYLIST_ID.fullmatch(w.strip("\"'<>"))]
    if not found:
        raise BadLink(f"That is not a YouTube link. It should look like {EXAMPLE}")
    return list(dict.fromkeys(parse_link(w) for w in found))


def parse_link(text: str) -> Link:
    text = html.unescape(text.strip().strip("\"'<>()[]").replace("\\", "")).rstrip(".,;")
    if PLAYLIST_ID.fullmatch(text):
        return Link(playlist=text)
    if "://" not in text:
        text = "https://" + text
    try:
        url = urlsplit(text)
        host = (url.hostname or "").lower()
    except ValueError:
        raise BadLink(f"That link is damaged. It should look like {EXAMPLE}") from None
    query = parse_qs(url.query)
    parts = [p for p in url.path.split("/") if p]
    video = None
    if host == "youtu.be":
        video = parts[0] if parts else None
    elif host in HOSTS:
        first = parts[0] if parts else ""
        if first.startswith("@") or first in ("channel", "c", "user"):
            raise BadLink("That is a channel. Open its Playlists tab on YouTube and copy a playlist's link.")
        if first in ("results", "hashtag", "feed"):
            raise BadLink("That is a YouTube search or feed page. Copy the link of one playlist or video.")
        if first == "clip":
            raise BadLink("That is a clip. Copy the link of the full video instead.")
        if first in ("shorts", "embed", "live", "v", "e") and len(parts) > 1 and parts[1] != "videoseries":
            video = parts[1]
        else:
            video = query.get("v", [None])[0]
    else:
        raise BadLink(f"That is not a YouTube link. It should look like {EXAMPLE}")

    video = video if video and VIDEO_ID.fullmatch(video) else None
    playlist = query.get("list", [None])[0]
    if playlist in ("WL", "LL", "LM"):
        if video:
            return Link(video=video)
        raise BadLink("Watch Later and Liked videos need a sign-in, which yt2md never does. "
                      "Add the videos to an unlisted playlist and paste that link.")
    if playlist and playlist.startswith("RD"):
        if video:
            return Link(video=video)
        raise BadLink("That is a YouTube Mix. It is endless and different for everyone, so it cannot be saved.")
    if playlist and not re.fullmatch(r"[\w-]{12,}", playlist):
        playlist = None
    if not playlist and not video:
        raise BadLink(f"That YouTube link names no playlist or video. It should look like {EXAMPLE}")
    return Link(playlist=playlist, video=video)
