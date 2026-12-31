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
    """The message is written for the person who pasted the link, `kind` for programs."""

    def __init__(self, message: str, kind: str = "not_a_link") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class Link:
    playlist: str | None = None
    video: str | None = None

    @property
    def both(self) -> bool:
        return bool(self.playlist and self.video)

    def only(self, what: str) -> "Link":
        return Link(playlist=self.playlist) if what == "playlist" else Link(video=self.video)


@dataclass(frozen=True)
class Found:
    """Something in a text that is, or was meant to be, a link."""
    text: str
    link: Link | None = None
    kind: str = ""  # what is wrong with it
    message: str = ""


# What is a link in a text of any kind: a mail, notes, Markdown, a list. Word by word, and with the full pattern only where
# it can fit: a picture inside a Markdown file is one word of a million letters, and would take it hours.
_WORD = re.compile(r"[^\s<>\"`|]+")
_HINT = re.compile(r"youtu\.?be|://", re.I)
_ID = r"(?<![\w/=-])(?:PL|UU|OL)[\w-]{16,}(?![\w-])"
_LINKS = re.compile(rf"(?:https?:|www\.|(?:[\w-]+\.)*youtu(?:be(?:-nocookie)?\.com|\.be)\b).*|{_ID}|.*(?:youtu\.?be|://).*", re.I)
_OTHERS = re.compile(rf"(?:https?:|www\.).*|{_ID}", re.I)


def scan(text: str) -> list[Found]:
    """Every link in the text, once, in its order, the ones that cannot be used included."""
    found: dict[object, Found] = {}
    words = _WORD.findall(re.sub(r"\]\(|[\[\]]", " ", text))  # Markdown: [words](link)
    for match in (m for word in words for m in (_LINKS if _HINT.search(word) else _OTHERS).findall(word)):
        said = _trimmed(match)
        if not re.search(r"[/.]|^(?:PL|UU|OL)", said):
            continue  # only the word youtube
        try:
            link = parse_link(said)
            found.setdefault(link, Found(said, link))
        except BadLink as problem:
            found.setdefault(said, Found(said, None, problem.kind, str(problem)))
    return list(found.values())


def _trimmed(link: str) -> str:
    """Without what belongs to the sentence around it."""
    link = link.strip("'*_").lstrip("([{")
    while link and (link[-1] in ".,;:!?'*]}" or link[-1] == ")" and link.count("(") < link.count(")")):
        link = link[:-1]
    return link


def parse_links(text: str) -> list[Link]:
    """The links that can be used. Raises BadLink when there is none."""
    found = scan(text)
    good = [f.link for f in found if f.link]
    if good:
        return good
    if found:
        raise BadLink(found[0].message, found[0].kind)
    if not text.strip():
        raise BadLink("Nothing was pasted.", "nothing")
    raise BadLink(f"That is not a YouTube link. It should look like {EXAMPLE}")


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
        raise BadLink(f"That link is damaged. It should look like {EXAMPLE}", "damaged") from None
    query = parse_qs(url.query)
    parts = [p for p in url.path.split("/") if p]
    video = None
    if host == "youtu.be":
        video = parts[0] if parts else None
    elif host in HOSTS:
        first = parts[0] if parts else ""
        if first.startswith("@") or first in ("channel", "c", "user"):
            raise BadLink("That is a channel. Open its Playlists tab on YouTube and copy a playlist's link.", "channel")
        if first in ("results", "hashtag", "feed"):
            raise BadLink("That is a YouTube search or feed page. Copy the link of one playlist or video.", "search")
        if first == "clip":
            raise BadLink("That is a clip. Copy the link of the full video instead.", "clip")
        if first in ("shorts", "embed", "live", "v", "e") and len(parts) > 1 and parts[1] != "videoseries":
            video = parts[1]
        else:
            video = query.get("v", [None])[0]
    else:
        raise BadLink(f"That is not a YouTube link. It should look like {EXAMPLE}", "not_youtube")

    code, video = video, video if video and VIDEO_ID.fullmatch(video) else None
    playlist = query.get("list", [None])[0]
    if playlist in ("WL", "LL", "LM"):
        if video:
            return Link(video=video)
        raise BadLink("Watch Later and Liked videos need a sign-in, which yt2md never does. "
                      "Add the videos to an unlisted playlist and paste that link.", "needs_sign_in")
    if playlist and playlist.startswith("RD"):
        if video:
            return Link(video=video)
        raise BadLink("That is a YouTube Mix. It is endless and different for everyone, so it cannot be saved.", "mix")
    if playlist and not re.fullmatch(r"[\w-]{12,}", playlist):
        playlist = None
    if not playlist and not video and code:
        raise BadLink(f"That link looks cut off or mistyped: a video's code has 11 characters, and this one, {code[:40]}, has {len(code)}.", "cut_off")
    if not playlist and not video:
        raise BadLink(f"That YouTube link names no playlist or video. It should look like {EXAMPLE}", "names_nothing")
    return Link(playlist=playlist, video=video)
