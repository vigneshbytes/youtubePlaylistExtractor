"""The Markdown files. The order puts what matters most first; empty parts are left out."""

import re

from yt2md import text

COMMENTS = 100  # the most YouTube comments a file holds, replies not counted
REPLIES = 10  # for each comment: as many as YouTube sends at once

COMMENTS_HEADING = "Viewer comments (opinions, not checked)"
OVERVIEW = "Playlist overview.md"
REASONS = {
    "private": "private",
    "deleted": "deleted or unavailable",
    "members_only": "for channel members only",
    "paid": "must be bought or rented",
    "age_restricted": "age-restricted, needs a sign-in",
    "region_blocked": "not available in your country",
    "no_captions": "has no captions",
    "live": "live right now",
    "not_released": "not released yet",
    "network": "the connection failed",
    "unknown": "an unexpected error",
}


def video_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def video_file(raw: dict, *, number: int | None = None, playlist: str | None = None,
               shared: set[str] = frozenset(), comments: int = COMMENTS) -> str:
    title = text.heading(raw.get("title")) or raw["id"]
    channel = text.one_line(raw.get("channel"))
    by = f" by {channel}" if channel else ""
    if playlist:
        context = f'Video {number} in the playlist "{text.one_line(playlist)}"{by}.'
    else:
        context = f"A YouTube video{by}."
    chapters = usable_chapters(raw.get("chapters"))
    blocks = [f"# {title}", context, f"Source: {video_url(raw['id'])}", *transcript(raw["captions"]["cues"], chapters)]

    lines = text.description_lines(raw.get("description"), [c["title"] for c in chapters])
    lines = text.without_shared(lines, shared)
    if lines:
        blocks += ["## Description", "\n".join(lines)]

    said = text.comments(raw.get("comments") or [], comments)
    if said:
        blocks += [f"## {COMMENTS_HEADING}", *("\n".join(comment_lines(c)) for c in said)]

    blocks += ["## Video details", "\n".join(details(raw))]
    return "\n\n".join(blocks) + "\n"


def usable_chapters(chapters: list[dict] | None) -> list[dict]:
    """Real names only. yt-dlp invents '<Untitled Chapter 1>' for a missing first one."""
    result = []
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


def comment_lines(comment: dict, depth: int = 0, above: str | None = None) -> list[str]:
    """A reply is indented and names whom it answers, so it is clear even when an app cuts between them."""
    who = comment["who"] + (" (channel owner)" if comment["owner"] else "") + (f", replying to {above}" if above else "")
    lines = [f"{'  ' * depth}- {who}: {comment['text']}"]
    for reply in comment["replies"]:
        lines += comment_lines(reply, depth + 1, comment["who"])
    return lines


def details(raw: dict) -> list[str]:
    captions = raw["captions"]
    kind = "written by a person" if captions["kind"] == "person" else "automatic"
    lines = []
    if raw.get("upload_date"):
        lines.append(f"- Uploaded: {raw['upload_date']}")
    if raw.get("duration"):
        lines.append(f"- Length: {length(raw['duration'])}")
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


def overview_file(run: dict) -> str:
    videos = sorted(run["videos"].values(), key=lambda v: v["position"])
    present = [v for v in videos if not v.get("removed")]
    title = text.heading(run["title"])
    by = f" by {text.one_line(run['channel'])}" if run.get("channel") else ""
    blocks = [f"# {title}: playlist overview",
              f"A YouTube playlist{by} with {len(present)} videos.\n"
              f"Link: https://www.youtube.com/playlist?list={run['id']}",
              "## Videos in order",
              "\n".join(f"{v['position']}. {_name(v)}: {video_url(v['id'])}" for v in present)]
    missing = [v for v in present if v["status"] in ("skipped", "listed", "later", "failed")]
    if missing:
        blocks += ["## Not saved", "\n".join(
            f"- {_name(v)} (video {v['position']}): {REASONS.get(v.get('reason'), v.get('reason'))}" for v in missing)]
    gone = [v for v in videos if v.get("removed") and v["status"] == "saved"]
    if gone:
        blocks += ["## Saved earlier, no longer in the playlist",
                   "\n".join(f"- {_name(v)}: {video_url(v['id'])}" for v in gone)]
    if run.get("shared"):
        blocks += ["## Text repeated in the video descriptions", "\n".join(run["shared"])]
    return "\n\n".join(blocks) + "\n"


def _name(video: dict) -> str:
    return text.heading(video.get("title")) or "Untitled video"
