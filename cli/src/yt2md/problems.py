"""Why a command could not go on."""

KINDS = {1: "unexpected", 2: "input", 4: "youtube_refusing", 5: "computer", 6: "surfsense_closed"}


class Problem(Exception):
    """Ends the command with this code. `kind` is for programs and stays the same, the message is for people.
    `next` holds what to do about it: (why, command) pairs."""

    def __init__(self, code: int, message: str, kind: str | None = None, next: list[tuple[str, str]] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.kind = kind or KINDS.get(code, "unexpected")
        self.next = list(next)
