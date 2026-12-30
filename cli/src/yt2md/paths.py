"""Where things live, and file names every system accepts."""

import os
import re
import sys
from pathlib import Path

from yt2md import text

MARKER = "yt2md-home"  # written by the installer, so nothing else is ever deleted
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", re.I)


def tool_home() -> Path:
    """The tool's own folder: YT2MD_HOME, the one it is installed in, or the default."""
    if named := os.environ.get("YT2MD_HOME"):
        return Path(named).expanduser().absolute()
    installed = Path(sys.prefix).parent.parent  # <home>/tools/yt2md
    if (installed / MARKER).is_file():
        return installed
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "yt2md"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/yt2md"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "yt2md"


def downloads() -> Path:
    """The real Downloads folder: people move it, and OneDrive does too."""
    found = _windows_folder("{374DE290-123F-4565-9164-39C4925E467B}") if os.name == "nt" else _xdg("DOWNLOAD")
    found = found or Path.home() / "Downloads"
    return found if found.is_dir() else Path.home()


def desktop() -> Path | None:
    found = _windows_folder("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}") if os.name == "nt" else _xdg("DESKTOP")
    found = found or Path.home() / "Desktop"
    return found if found.is_dir() else None


def _windows_folder(guid: str) -> Path | None:
    try:
        import ctypes
        import uuid
        raw = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(guid).bytes_le)
        where = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(raw), 0, None, ctypes.byref(where)):
            return None
        path = where.value
        ctypes.windll.ole32.CoTaskMemFree(where)
        return Path(path) if path else None
    except (OSError, AttributeError, ValueError):
        return None


def _xdg(name: str) -> Path | None:
    if sys.platform == "darwin":
        return None
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
    try:
        match = re.search(rf'^XDG_{name}_DIR="(.+)"', config.read_text(encoding="utf-8"), re.M)
    except (OSError, UnicodeDecodeError):
        return None
    return Path(match[1].replace("$HOME", str(Path.home()))) if match else None


def short(path: Path | str) -> str:
    """With ~ for the home folder, so nothing shown names the user."""
    try:
        return str(Path("~") / Path(path).relative_to(Path.home()))
    except ValueError:
        return str(path)


# Windows forbids these in names. Their wide twins look the same, so a name still reads like the title.
_TWINS = str.maketrans({"<": "＜", ">": "＞", ":": "：", '"': "＂", "/": "⧸", "\\": "⧹", "|": "｜", "?": "？", "*": "＊"})


def safe_name(title: str | None, limit: int = 100) -> str:
    """The title itself, as a name Windows, macOS and Linux all accept."""
    name = text.one_line(title).translate(_TWINS)
    if name.startswith("."):
        name = "．" + name[1:]  # a dot in front would hide the file on macOS and Linux
    while len(name.encode("utf-16-le")) > 2 * limit or (os.name != "nt" and len(name.encode("utf-8")) > 240):
        name = name[:-1]  # Windows counts characters up to 260 for a whole path, the others bytes up to 255
    name = name.strip(" \u200c\u200d")
    if _RESERVED.match(name):
        name = "_" + name
    return name or "Untitled"


def folder_name(title: str | None) -> str:
    return safe_name(title, 80).rstrip(". ") or "Untitled"  # Windows drops dots at the end of a folder's name


def video_name(title: str | None, folder: Path) -> str:
    limit = 200
    if os.name == "nt":
        limit = min(limit, 255 - len(str(folder)) - 16)
        if limit < 15:
            raise ValueError("That folder's path is too long for Windows. Choose one closer to the drive, such as D:\\Study.")
    return f"{safe_name(title, limit)}.md"
