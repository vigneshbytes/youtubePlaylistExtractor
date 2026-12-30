import pytest

from yt2md.links import BadLink, Link, parse_links

PL, V = "PLUl4u3cNGP63WbdFxL8giv4yhgdMGaZNA", "F9BZ5JsnjYM"


@pytest.mark.parametrize("text, expected", [
    (f"https://www.youtube.com/playlist?list={PL}", Link(PL)),
    (PL, Link(PL)),
    (f'  "https://youtube.com/playlist?list={PL}&si=abc"  ', Link(PL)),
    (f"<https://m.youtube.com/playlist?list={PL}>", Link(PL)),
    (f"https://music.youtube.com/playlist?list=OLAK5uy_{PL[2:20]}", Link(f"OLAK5uy_{PL[2:20]}")),
    (f"https://www.youtube.com/embed/videoseries?list={PL}", Link(PL)),
    (f"https://www.youtube.com/watch?v={V}", Link(video=V)),
    (f"youtu.be/{V}?t=30", Link(video=V)),
    (f"https://www.youtube.com/shorts/{V}", Link(video=V)),
    (f"https://www.youtube.com/live/{V}?feature=share", Link(video=V)),
    (f"https://www.youtube-nocookie.com/embed/{V}", Link(video=V)),
    (f"https://www.youtube.com/watch?v={V}&list={PL}&index=4", Link(PL, V)),
    (f"https://www.youtube.com/watch?v={V}&amp;list={PL}", Link(PL, V)),
    (f"https://www.youtube.com/watch\\?v\\={V}", Link(video=V)),
    (f"https://www.youtube.com/watch?v={V}&list=RD{V}&start_radio=1", Link(video=V)),
    (f"https://www.youtube.com/watch?v={V}&list=WL", Link(video=V)),
])
def test_accepts(text, expected):
    assert parse_links(text) == [expected]


@pytest.mark.parametrize("text, says", [
    ("", "Nothing"), ("   ", "Nothing"), ("hello there", "not a YouTube link"), ("mathematics", "not a YouTube link"),
    ("https://vimeo.com/123", "not a YouTube link"), ("https://www.youtube.com/@IITMadras", "channel"),
    ("https://www.youtube.com/channel/UCabc", "channel"), ("https://www.youtube.com/results?search_query=x", "search"),
    ("https://www.youtube.com/playlist?list=WL", "sign-in"), ("https://www.youtube.com/playlist?list=LL", "sign-in"),
    ("https://www.youtube.com/playlist?list=RDCLAK5uy_abcdefghij", "Mix"), ("https://www.youtube.com/clip/Ugkx", "clip"),
    ("https://www.youtube.com/", "names no playlist"), ("https://evil.example/?u=youtube.com/watch?v=" + V, "not a YouTube link"),
    ("https://[broken", "not a YouTube link"), ("https://youtu.be/F9BZ5Jsn", "cut off or mistyped"),
])
def test_refuses_with_a_reason(text, says):
    with pytest.raises(BadLink, match=says):
        parse_links(text)


def test_several_links_each_once():
    text = f"https://youtu.be/{V}\nhttps://www.youtube.com/playlist?list={PL}, https://youtu.be/{V}"
    assert parse_links(text) == [Link(video=V), Link(PL)]
