"""Turns captions, descriptions and comments into clean text. Words are never rewritten."""

import html
import re
import unicodedata
from collections import Counter

# A paragraph holds this many English words, or the same room in another script, so
# SurfSense's 480-token passages never cut one in the middle.
MIN_WORDS, MAX_WORDS = 80, 180

_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b.")
_SOUND = re.compile(r"(?:(?<=\s)|^)\[(?:[^\W\d_]|[ '.\u0900-\u097f]){4,40}\](?=[\s.,!?]|$)|\[\s*_+\s*\]")
_SOUND_WORDS = re.compile(
    r"\((?:upbeat |soft |gentle |dramatic )?(?:music|applause|laughter|laughing|laughs|cheering|cheers|silence)"
    r"(?: playing| continues)?\)", re.I)
_TIME = r"[(\[]?(?:\d{1,2}:)?\d{1,3}:[0-5]\d[)\]]?"
_ANY_TIME = re.compile(rf"(?<![\w:]){_TIME}(?![\w:])(?!\s*(?:am|pm|a\.m|p\.m)\b)", re.I)
_SAID_TIME = re.compile(rf"(?:\b(?:at|around|about|from|after|till|until|to|by)\s+|@\s*)?{_ANY_TIME.pattern}", re.I)
_LINE_TIME = re.compile(rf"^\s*[-*•▶►]*\s*{_TIME}(?:\s*[-–—]\s*{_TIME})?\s*[-–—:|.)]*\s*|\s*[-–—:|(]*\s*{_TIME}\s*$")
_HASHTAG = re.compile(r"(?<![\w&/#])#([^\W\d_][\w-]*)")
_URL = re.compile(r"https?://\S+|www\.\S+")
_RULE = re.compile(r"^[\W_]+$")
_SENTENCE_END = re.compile(r"[.!?।॥。！？؟…][\"'”’)\]]*$")
_ABBREVIATION = re.compile(r"^(?:\w|[A-Z][a-z]{0,3}|Prof|e\.g|i\.e|etc|vs|approx|\d+)\.$")
_NO_SPACES = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")


def plain(text: str | None) -> str:
    """Without terminal codes, control and invisible direction characters. Keeps joiners
    that Hindi, Arabic and emoji need."""
    text = _ESCAPES.sub("", unicodedata.normalize("NFC", text or ""))
    return "".join(c for c in text if c in "\n\t\u200c\u200d" or unicodedata.category(c)[0] != "C")


def one_line(text: str | None) -> str:
    return " ".join(plain(text).split())


def heading(text: str | None) -> str:
    return one_line(text).lstrip("# ").strip()


def no_hash(line: str) -> str:
    """SurfSense cuts a file wherever a line starts with '#', so only headings may."""
    line = line.lstrip()
    if re.match(r"#\s*\d", line):
        return "No. " + line.lstrip("# ")
    return line.lstrip("#").lstrip() if line.startswith("#") else line


# --- captions ---------------------------------------------------------------------------

def caption_text(text: str) -> str:
    text = html.unescape(plain(text)).replace("♪", " ").replace("♫", " ")
    # Marks for a new speaker, at the start of a line only: "5 - 3" and "x >> 2" stay.
    text = re.sub(r"^\s*(?:>>+|-(?=\s))|(?<=[.?!] )>>+", " ", text, flags=re.M)
    text = _SOUND_WORDS.sub(" ", _SOUND.sub(" ", " ".join(text.split())))
    return " ".join(text.split())


def clean_cues(cues: list) -> list[tuple[int, int, str]]:
    """(start, end, text) in milliseconds, without empty or rolling repeated lines."""
    result: list[tuple[int, int, str]] = []
    before = ""  # what the screen showed last
    for start, end, text in cues:
        shown = text = caption_text(text)
        if not text:
            continue
        if len(before.split()) >= 3:
            if text == before:
                continue
            # A rolling caption repeats the line before and adds to it.
            if text.startswith(before + " "):
                text = text[len(before):].strip()
        before = shown
        result.append((int(start), int(end), text))
    return result


def room(word: str) -> float:
    """How much of a passage a word fills, in English words."""
    dense = len(_NO_SPACES.findall(word))
    if dense:
        return dense * 0.75
    other = sum(1 for c in word if ord(c) > 0x24F and c.isalpha())
    return max(1.0, other * 0.55) if other else 1.0


def paragraphs(cues: list[tuple[int, int, str]]) -> list[str]:
    """Breaks at sentence ends, and at pauses where the captions have no punctuation."""
    words: list[tuple[str, float, float]] = []  # word, room, pause after it in seconds
    for i, (_, end, text) in enumerate(cues):
        pause = max(0.0, (cues[i + 1][0] - end) / 1000) if i + 1 < len(cues) else 0.0
        parts = text.split()
        words += [(w, room(w), 0.0) for w in parts[:-1]] + [(parts[-1], room(parts[-1]), pause)]
    ends = sum(1 for w, _, _ in words if _ends_sentence(w))
    punctuated = ends * 60 >= len(words)

    result, start, size = [], 0, 0.0
    for i, (word, weight, pause) in enumerate(words):
        size += weight
        if size < MIN_WORDS:
            continue
        cut = None
        if _ends_sentence(word) or (not punctuated and pause >= 1.0):
            cut = i + 1
        elif size + (words[i + 1][1] if i + 1 < len(words) else 0) > MAX_WORDS:
            cut = _best_cut(words, start, i + 1)
        if cut:
            result.append(_join(words[start:cut]))
            size = sum(w[1] for w in words[cut:i + 1])
            start = cut
    if start < len(words):
        rest = words[start:]
        # A few leftover words belong to the paragraph before, not alone.
        if result and sum(w[1] for w in rest) < 25:
            result[-1] += _glue(result[-1], rest[0][0]) + _join(rest)
        else:
            result.append(_join(rest))
    return [no_hash(p) for p in result if p]


def _ends_sentence(word: str) -> bool:
    return bool(_SENTENCE_END.search(word)) and not _ABBREVIATION.match(word)


def _best_cut(words: list, start: int, end: int) -> int:
    """The longest pause in the second half; the very end when there was none."""
    half = start + (end - start) // 2
    best = max(range(half, end), key=lambda i: (words[i][2], i))
    return best + 1


def _glue(before: str, after: str) -> str:
    return "" if before and after and _NO_SPACES.match(before[-1]) and _NO_SPACES.match(after[0]) else " "


def _join(words: list) -> str:
    text = ""
    for word, _, _ in words:
        text += (_glue(text, word) if text else "") + word
    return text


# --- descriptions -----------------------------------------------------------------------

def hashtags(*texts: str | None) -> list[str]:
    seen: dict[str, str] = {}
    for text in texts:
        for tag in _HASHTAG.findall(_URL.sub(" ", plain(text))):
            seen.setdefault(tag.lower(), tag)
    return list(seen.values())


def description_lines(text: str | None, chapters: list[str] = ()) -> list[str]:
    """Cleaned lines, '' between paragraphs. Chapter lists go: chapters are headings already."""
    known = {_key(c) for c in chapters}
    result: list[str] = []
    for raw in plain(text).split("\n"):
        line = " ".join(raw.split())
        timed = _LINE_TIME.sub("", line) if _LINE_TIME.search(line) else line
        if timed != line and (not timed or _key(timed) in known):
            continue
        line = timed.strip()
        if line and not _HASHTAG.sub("", line).strip(" ,|·•"):
            continue  # only hashtags: they are listed with the details
        if line and _RULE.match(line) and not _URL.search(line):
            continue  # a drawn line, such as ------
        line = no_hash(line)
        if line or (result and result[-1]):
            result.append(line)
    while result and not result[-1]:
        result.pop()
    return result


def without_shared(lines: list[str], shared: set[str]) -> list[str]:
    result: list[str] = []
    for line in lines:
        if line and _key(line) in shared:
            continue
        if line or (result and result[-1]):
            result.append(line)
    while result and not result[-1]:
        result.pop()
    return result


class SharedLines:
    """Description lines that most of a playlist repeats, such as adverts."""

    def __init__(self, known: list[str] = ()) -> None:
        self.lines = list(known)  # as written, in order
        self.keys = {_key(line) for line in known}
        self._counts: Counter[str] = Counter()
        self._first: dict[str, str] = {}
        self._videos = 0

    def add(self, lines: list[str]) -> None:
        self._videos += 1
        for key, line in {_key(line): line for line in lines if line}.items():
            self._counts[key] += 1
            self._first.setdefault(key, line)

    def update(self) -> set[str]:
        for key, line in self._first.items():
            if key not in self.keys and self._counts[key] >= max(3, self._videos / 2):
                self.keys.add(key)
                self.lines.append(line)
        return self.keys


def _key(line: str) -> str:
    return re.sub(r"[\W_]+", " ", line.lower()).strip() or line


# --- comments ---------------------------------------------------------------------------

def comments(items: list[dict], limit: int) -> list[dict]:
    """The top comments, each with its replies below it: {who, owner, text, replies}.
    Leaves out links, repeats and very short ones, unless somebody answered them."""
    below: dict[str, list[dict]] = {}
    for item in items if limit else ():
        below.setdefault(item.get("parent") or "root", []).append(item)

    def thread(item: dict, *, reply: bool = False) -> dict | None:
        replies = [r for i in below.get(item.get("id") or "", ()) if (r := thread(i, reply=True))]
        said = _comment_text(item.get("text"))
        if not said or not (replies or _says_something(said, reply=reply)):
            return None
        return {"who": one_line(item.get("author")) or "someone", "owner": bool(item.get("owner")), "text": said, "replies": replies}

    result, seen = [], set()
    for item in below.get("root", ()):
        made = thread(item)
        if made and (made["replies"] or _key(made["text"]) not in seen):
            seen.add(_key(made["text"]))
            result.append(made)
        if len(result) >= limit:
            break
    return result


def replies(threads: list[dict]) -> int:
    return sum(1 + replies([t]) for thread in threads for t in thread["replies"])


def _comment_text(text: str | None) -> str:
    text = _SAID_TIME.sub(" ", one_line(html.unescape(text or "")))
    text = re.sub(r"\s+([,.!?])", r"\1", " ".join(text.split()))
    return text[:1500].rsplit(" ", 1)[0] + " …" if len(text) > 1500 else text


def _says_something(text: str, *, reply: bool) -> bool:
    """An answer may be shorter than a comment that stands alone."""
    text = _URL.sub(" ", text)
    words, letters = len(text.split()), sum(c.isalpha() for c in text)
    if reply:
        text = re.sub(r"(?<!\S)@\S+", " ", text)
        words, letters = len(text.split()), sum(c.isalnum() for c in text)
    dense = len(_NO_SPACES.findall(text))
    return (words >= 3 and letters >= 6 or dense >= 4) if reply else (words >= 4 or dense >= 8) and letters >= 12
