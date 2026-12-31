"""Why a command could not go on."""

from collections.abc import Sequence

Steps = Sequence[tuple[str, str | None]]  # what can be done now: (why, command), or (what a person can do, None)
KINDS = {1: "unexpected", 2: "input", 4: "youtube_refusing", 5: "computer", 6: "surfsense_closed", 130: "stopped"}


class Problem(Exception):
    """Ends the command with this code. `kind` is for programs and stays the same, the message is for people.
    `next` holds what to do about it: (why, command) pairs. `more` are further facts for programs."""

    def __init__(self, code: int, message: str, kind: str | None = None, next: Steps = (), **more) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.kind = kind or KINDS.get(code, "unexpected")
        self.next = list(next)
        self.more = more

    def __str__(self) -> str:
        return self.message
