"""The Markdown files. The order puts what matters most first; empty parts are left out."""

import re
from collections.abc import Set

from yt2md import text
from yt2md.languages import name_of

REASONS = {
    "private": "private",
    "deleted": "deleted or unavailable",
    "members_only": "for channel members only",
    "paid": "must be bought or rented",
    "age_restricted": "age-restricted, needs a sign-in",
    "region_blocked": "not available in your country",
    "no_captions": "has no captions",
    "other_language": "has no captions in the wanted language",
    "other_speaker": "another language is spoken, so its captions are a translation",
    "live": "live right now",
    "not_released": "not released yet",
    "network": "the connection failed",
    "unknown": "an unexpected error",
}


def video_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def video_file(raw: dict, *, shared: Set[str] = frozenset()) -> str:
    title = text.heading(raw.get("title")) or raw["id"]
    channel = text.one_line(raw.get("channel"))
    context = f"A YouTube video{f' by {channel}' if channel else ''}."
    chapters = usable_chapters(raw.get("chapters"))
    blocks = [f"# {title}", context, f"Source: {video_url(raw['id'])}", *transcript(raw["captions"]["cues"], chapters)]

    lines = text.description_lines(raw.get("description"), [c["title"] for c in chapters])
    lines = text.without_shared(lines, shared)
    if lines:
        blocks += ["## Description", "\n".join(lines)]

    blocks += ["## Video details", "\n".join(details(raw))]
    return "\n\n".join(blocks) + "\n"


def usable_chapters(chapters: list[dict] | None) -> list[dict]:
    """Real names only. yt-dlp invents '<Untitled Chapter 1>' for a missing first one."""
    result: list[dict] = []
    for chapter in chapters or []:
        name = text.heading(text._LINE_TIME.sub("", text.heading(chapter.get("title"))))
        if re.fullmatch(r"<Untitled Chapter \d+>", name) or not re.search(r"\w", name):
            name = ""
        result.append({"start": float(chapter.get("start") or 0), "title": name})
    result.sort(key=lambda c: c["start"])
    return result if any(c["title"] for c in result) else []


def transcript(cues: list, chapters: list[dict]) -> list[str]:
    cues = text.clean_cues(cues)
    if not chapters:
        return text.paragraphs(cues)
    blocks: list[str] = []
    edges = [c["start"] * 1000 for c in chapters] + [float("inf")]
    blocks += text.paragraphs([c for c in cues if c[0] < edges[0]])
    for i, chapter in enumerate(chapters):
        said = text.paragraphs([c for c in cues if edges[i] <= c[0] < edges[i + 1]])
        if said:
            blocks += ([f"## {chapter['title']}"] if chapter["title"] else []) + said
    return blocks


def details(raw: dict) -> list[str]:
    captions = raw["captions"]
    kind = "written by a person" if captions["kind"] == "person" else "automatic"
    lines = []
    if raw.get("upload_date"):
        lines.append(f"- Uploaded: {raw['upload_date']}")
    if raw.get("duration"):
        lines.append(f"- Length: {length(raw['duration'])}")
    if raw.get("spoken"):
        lines.append(f"- Spoken: {name_of(raw['spoken'])}")
    lines.append(f"- Captions: {text.one_line(captions.get('language')) or 'unknown language'}, {kind}")
    tags = [t for t in dict.fromkeys(text.one_line(t) for t in raw.get("tags") or []) if t]
    if tags:
        lines.append(f"- Tags: {', '.join(tags[:30])}")
    marks = text.hashtags(raw.get("title"), raw.get("description"))
    if marks:
        lines.append(f"- Hashtags: {', '.join(marks[:30])}")
    return lines


def length(seconds: float) -> str:
    seconds = int(seconds)
    hours, minutes, rest = seconds // 3600, seconds % 3600 // 60, seconds % 60
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min {rest} s" if minutes else f"{rest} s"
