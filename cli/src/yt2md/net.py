"""The few small requests yt2md makes itself. What they need is loaded here and not before: most commands ask
nobody, and start faster without it."""

import contextlib
import functools


@functools.cache
def _trusted():
    """The certificates this computer trusts, and those that come with yt-dlp. A new Windows does not have all the usual
    ones yet. And where an antivirus or a company looks into secure connections, only the computer knows its certificate."""
    import ssl
    try:
        context = ssl.create_default_context()
    except ssl.SSLError:  # one damaged certificate in Windows' list is enough for this
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    with contextlib.suppress(ImportError, OSError):
        import certifi
        context.load_verify_locations(certifi.where())
    return context


class Answer(OSError):
    """An answer, but not a good one."""

    def __init__(self, code: int) -> None:
        super().__init__(f"HTTP {code}")
        self.code = code


def get(url: str, timeout: float) -> bytes:
    """Raises OSError. When there was an answer, but not a good one, that is an HTTPError with its `code`."""
    import urllib.request
    with urllib.request.urlopen(url, timeout=timeout, context=_trusted()) as answer:
        return answer.read()
