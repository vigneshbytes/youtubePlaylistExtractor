import re

from yt2md import render, text


def cues(*lines, step=3000):
    return [[i * step, i * step + step - 100, line] for i, line in enumerate(lines)]


def test_captions_are_cleaned_but_words_stay():
    result = text.clean_cues(cues("[Music]", ">> Hello &amp; welcome\nto the course", "(applause)", "to index [i] of a list [0, 1]",
                                  "♪ la la ♪", "[ __ ] happens", "\x1b[31mred\x1b[0m", "- Yes, 5 - 3 is 2"))
    assert [c[2] for c in result] == ["Hello & welcome to the course", "to index [i] of a list [0, 1]", "la la", "happens", "red", "Yes, 5 - 3 is 2"]


def test_rolling_captions_are_joined_once():
    result = text.clean_cues(cues("so today we will", "so today we will talk about graphs", "so today we will talk about graphs"))
    assert " ".join(c[2] for c in result) == "so today we will talk about graphs"


def test_paragraphs_end_at_sentences_and_keep_every_word():
    lines = [f"Sentence number {i} has exactly eight words here." for i in range(100)]
    result = text.paragraphs(text.clean_cues(cues(*lines)))
    assert " ".join(result) == " ".join(lines)
    assert all(p.endswith("here.") for p in result)
    assert all(80 <= len(p.split()) <= 180 for p in result)


def test_without_punctuation_breaks_at_pauses():
    said = [[0, 2000, "one two three four five six seven eight nine ten " * 9], [8000, 9000, "after the long silence something new " * 15]]
    assert [p[:5] for p in text.paragraphs(text.clean_cues(said))] == ["one t", "after"]


def test_never_longer_than_a_passage_even_without_any_break():
    result = text.paragraphs(text.clean_cues(cues(*[f"word{i} " * 7 for i in range(100)])))
    assert max(len(p.split()) for p in result) <= 180
    assert sum(len(p.split()) for p in result) == 700


def test_abbreviations_and_numbers_do_not_end_a_sentence():
    assert not any(text._ends_sentence(w) for w in ("Prof.", "Dr.", "e.g.", "3.", "A."))
    assert all(text._ends_sentence(w) for w in ("course.", "why?", 'done."', "है।", "結束。"))


def test_scripts_without_spaces_are_not_given_any():
    result = text.paragraphs(text.clean_cues(cues("今日は数学の授業を", "始めます。")))
    assert result == ["今日は数学の授業を始めます。"]


def test_description_loses_times_drawn_lines_and_hashtags():
    raw = "Welcome!\n\n0:00 Intro\n1:20 - Lines\n(12:05) Extra talk\n=======\n#Maths #Data\n#Maths rocks\nClass starts at 10:30 am\nhttps://x.org/a#b"
    assert text.description_lines(raw, ["Intro", "Lines"]) == ["Welcome!", "", "Extra talk", "Maths rocks", "Class starts at 10:30 am", "https://x.org/a#b"]
    assert text.hashtags(raw) == ["Maths", "Data"]


def test_adverts_are_found_once_most_videos_have_them():
    shared = text.SharedLines()
    for i in range(5):
        shared.add([f"About {i}", "Join our degree"])
        if i == 1:
            assert not shared.update()
    keys = shared.update()
    assert shared.lines == ["Join our degree"]
    assert text.without_shared(["About 1", "", "JOIN our degree!"], keys) == ["About 1"]


def said(text, id=None, parent="root", author="@someone", owner=False):
    return {"id": id, "parent": parent, "author": author, "owner": owner, "text": text}


def test_comments_without_links_times_or_noise():
    items = [said(t) for t in ("first", "Great explanation of vectors at 3:15, thank you", "https://spam.example buy now", "👍👍👍👍 👍 👍 👍",
                               "#1 lecture on this whole topic", "Great explanation of vectors at 9:59, thank you", "बहुत अच्छा समझाया सर धन्यवाद")]
    assert [c["text"] for c in text.comments(items, 100)] == ["Great explanation of vectors, thank you", "#1 lecture on this whole topic", "बहुत अच्छा समझाया सर धन्यवाद"]
    assert len(text.comments(items, 1)) == 1 and text.comments(items, 0) == []


def test_replies_stay_below_what_they_answer():
    made = render.video_file(raw(comments=[
        said("Why?", "a", author="@maria-k"), said("Because the determinant is zero", "a1", "a", "@OpenCollege", True), said("@OpenCollege thanks", "a2", "a", "@tom_l"),
        said("ah, so it has no inverse", "a3", "a1", "@maria-k"), said("It is 1/3.", "a4", "a", "@tom_l"),
        said("Nobody answered this long comment", "b", author=None), said("lost reply without its comment", "x1", "gone")]))
    assert made[made.index(render.COMMENTS_HEADING):made.index("## Video details")] == render.COMMENTS_HEADING + """

- @maria-k: Why?
  - @OpenCollege (channel owner), replying to @maria-k: Because the determinant is zero
    - @maria-k, replying to @OpenCollege: ah, so it has no inverse
  - @tom_l, replying to @maria-k: It is 1/3.

- someone: Nobody answered this long comment

"""
    assert text.replies(text.comments([said("Why?", "a"), said("Because of that", "b", "a"), said("oh I see now", "c", "b")], 5)) == 2


def raw(**more):
    return {"id": "F9BZ5JsnjYM", "title": "# W1: Intro", "channel": "Open College", "upload_date": "2020-07-07", "duration": 203,
            "description": "", "tags": [], "chapters": [], "comments": [],
            "captions": {"kind": "person", "language": "English", "source": "yt-dlp", "cues": cues("#hash starts this line.", "And 10:30 was spoken.")}, **more}


def test_a_bare_video_has_no_empty_parts():
    assert render.video_file(raw(), number=1, playlist="Maths") == """\
# W1: Intro

Video 1 in the playlist "Maths" by Open College.

Source: https://www.youtube.com/watch?v=F9BZ5JsnjYM

hash starts this line. And 10:30 was spoken.

## Video details

- Uploaded: 2020-07-07
- Length: 3 min 23 s
- Captions: English, written by a person
"""


def test_only_headings_start_with_a_hash_whatever_the_video_says():
    made = render.video_file(raw(description="## Fake heading\n# another\n#tag", comments=[said("# a comment that looks like a heading")],
                                 chapters=[{"start": 0, "title": "## 0:00 Lines"}, {"start": 3, "title": "More\nlines"}], tags=["a", "b"]))
    headings = [line for line in made.splitlines() if line.startswith("#")]
    assert headings == ["# W1: Intro", "## Lines", "## More lines", "## Description", f"## {render.COMMENTS_HEADING}", "## Video details"]
    assert not re.search(r"\n{3}|None|N/A", made)


def test_order_puts_the_transcript_before_everything_else():
    made = render.video_file(raw(description="About it", comments=[said("I really liked this lecture")]))
    places = [made.index(part) for part in ("Source: https://", "hash starts", "About it", "I really liked", "- Uploaded:")]
    assert places == sorted(places)


def test_untitled_chapters_get_no_heading():
    made = render.video_file(raw(chapters=[{"start": 0, "title": "<Untitled Chapter 1>"}, {"start": 3, "title": "Lines"}]))
    assert "Untitled" not in made and "## Lines" in made
    assert "##" not in render.video_file(raw(chapters=[{"start": 0, "title": "<Untitled Chapter 1>"}])).split("## Video details")[0]


def test_lengths():
    assert [render.length(s) for s in (9, 203, 3723)] == ["9 s", "3 min 23 s", "1 h 2 min"]
