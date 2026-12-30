"""Runs inside the installed tool: automatic captions and the backup tool, on one real lecture that also has a person's."""

import sys
import time
from pathlib import Path

from yt2md import render, text, youtube

VIDEO = "aircAruvnKk"


def look(captions: dict) -> str:
    cues = text.clean_cues(captions["cues"])
    said = text.paragraphs(cues)
    words = sum(len(p.split()) for p in said)
    assert words > 2500 and "neuron" in " ".join(said) and max(len(p.split()) for p in said) <= text.MAX_WORDS + 25
    return f"{captions['kind']}, {captions['language']}, {len(captions['cues'])} lines -> {words} words in {len(said)} paragraphs"


reader = youtube.YouTube(Path(sys.argv[1]), comments=0)
choose = youtube.choose_track
youtube.choose_track = lambda info, lang=None: choose({**info, "subtitles": {}}, lang)
raw = reader.details(VIDEO)
time.sleep(5)
captions = reader.captions(raw["track"])
assert captions["kind"] == "automatic"
print("yt-dlp:", look(captions))
print("  begins:", render.transcript(captions["cues"], [])[0][:200])
time.sleep(5)
print("backup:", look(reader.backup(VIDEO)))
