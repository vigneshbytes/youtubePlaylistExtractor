"""A person's whole life with yt2md on a real Windows computer: the line from the README pasted into a
terminal, questions answered, the shortcut double-clicked, real videos, an update, and removal.
Leaves the computer as it was, and says so only after looking.

    python pc.py ADDRESS_OF_THE_INSTALLERS SOURCE [--videos N]

It takes no pictures, moves no mouse, touches no clipboard, and prints no names from this computer."""

import argparse
import contextlib
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import winreg
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

HOME = Path(os.environ["LOCALAPPDATA"]) / "yt2md"
COMMAND = HOME / "bin" / "yt2md.exe"
PLAYLIST = "https://www.youtube.com/playlist?list=PLZHQObOWTQDNU6R1_67000Dx_ZCJB-3pi"
results, skipped = [], []


def masked(said) -> str:
    said = str(said)
    for private in (str(Path.home()), os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", "")):
        if len(private) > 2:
            said = re.sub(re.escape(private), "~", said, flags=re.I)
    return said


@contextlib.contextmanager
def step(name: str):
    begun, notes = time.time(), []
    print(f"...  {name}", flush=True)
    try:
        yield notes.append
        good = True
    except Exception as error:
        good = False
        notes.append(f"{type(error).__name__}: {error}"[-1500:])
    results.append((good, name))
    print(f"{'ok  ' if good else 'FAIL'} {name}  ({time.time() - begun:.0f} s)", *(f"\n       {masked(n)}" for n in notes), flush=True)


# --- looking at this computer ---

def powershell(line: str) -> str:
    done = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + line],
                          capture_output=True, encoding="utf-8", errors="replace", timeout=120, env=new_terminal())
    return done.stdout.strip()


def user_path() -> tuple:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        try:
            return winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            return ("", None)


def new_terminal() -> dict[str, str]:
    """The surroundings Windows gives a terminal opened now, not those of this process."""
    token, block = wintypes.HANDLE(), ctypes.c_void_p()
    ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    ctypes.windll.advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    assert ctypes.windll.advapi32.OpenProcessToken(ctypes.windll.kernel32.GetCurrentProcess(), 0xF, ctypes.byref(token))
    ctypes.windll.userenv.CreateEnvironmentBlock.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.BOOL]
    assert ctypes.windll.userenv.CreateEnvironmentBlock(ctypes.byref(block), token, False)
    env, at = {}, block.value
    while line := ctypes.wstring_at(at):
        at += 2 * (len(line) + 1)
        name, _, value = line[1:].partition("=")
        env[line[0] + name] = value
    return env


def running(*folders: Path) -> list[int]:
    """Programs running from these folders, and only those."""
    where = " -or ".join(f"$_.ExecutablePath -like '{str(f).replace(chr(39), chr(39) * 2)}\\*'" for f in folders)
    return [int(n) for n in powershell(f"Get-CimInstance Win32_Process | Where-Object {{ {where} }} | ForEach-Object ProcessId").split()]


def places() -> dict[Path, set[str]]:
    """Where programs leave things. Kept in memory: only what is new and ours is ever printed."""
    roots = [Path.home(), Path(os.environ["LOCALAPPDATA"]), Path(os.environ["APPDATA"]), Path(tempfile.gettempdir()), Path.home() / ".cache", Path.home() / ".local",
             *shortcuts_in()]
    return {r: {p.name for p in r.iterdir()} if r.is_dir() else set() for r in roots}


def shortcuts_in() -> list[Path]:
    desk = powershell("[Environment]::GetFolderPath('Desktop')")
    return [Path(desk), Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs"]


OURS = re.compile(r"yt2md|yt-dlp|ytdl|\buv\b|\.uv|astral|deno|python|pip\b", re.I)


# --- the window a double click opens ---

def window(pid: int, keys: str = "") -> str:
    """Reads the text of another program's window, or types into it, without touching the mouse or the focus."""
    done = subprocess.run([sys.executable, __file__, "window", str(pid), keys], capture_output=True, encoding="utf-8", errors="replace",
                          creationflags=subprocess.CREATE_NO_WINDOW, env={**os.environ, "PYTHONUTF8": "1"}, timeout=30)
    return done.stdout


def in_window(pid: int, keys: str) -> None:
    k = ctypes.windll.kernel32
    k.CreateFileW.restype = wintypes.HANDLE
    k.FreeConsole()
    if not k.AttachConsole(pid):
        raise SystemExit(f"cannot attach: {ctypes.GetLastError()}")
    if keys:
        class Key(ctypes.Structure):
            _fields_ = [("type", wintypes.WORD), ("pad", wintypes.WORD), ("down", wintypes.BOOL), ("repeat", wintypes.WORD), ("code", wintypes.WORD),
                        ("scan", wintypes.WORD), ("char", wintypes.WCHAR), ("state", wintypes.DWORD)]
        source, count = wintypes.HANDLE(k.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)), wintypes.DWORD()
        for char in keys.replace("\n", "\r"):
            for down in (1, 0):
                k.WriteConsoleInputW(source, ctypes.byref(Key(1, 0, down, 1, 13 if char == "\r" else 0, 0, char, 0)), 1, ctypes.byref(count))
        return

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes._COORD), ("cursor", wintypes._COORD), ("colour", wintypes.WORD), ("shown", wintypes.SMALL_RECT), ("most", wintypes._COORD)]
    screen, info, count = wintypes.HANDLE(k.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)), Info(), wintypes.DWORD()
    k.GetConsoleScreenBufferInfo(screen, ctypes.byref(info))
    line = ctypes.create_unicode_buffer(info.size.X + 1)
    for y in range(info.cursor.Y + 1):
        k.ReadConsoleOutputCharacterW(screen, line, info.size.X, wintypes._COORD(0, y), ctypes.byref(count))
        print(line[:count.value].rstrip())


def checked(file: Path) -> str:
    """The form the README promises, in a file made from a real video."""
    said = file.read_text(encoding="utf-8")
    lines = said.splitlines()
    assert lines[0].startswith("# ")
    title = lines[0][2:]
    twins = str.maketrans('<>:"/\\|?*', "＜＞：＂⧸⧹｜？＊")
    assert file.stem == title.translate(twins), f"{file.name} is not {title}"
    assert re.fullmatch(r"Source: https://www[.]youtube[.]com/watch[?]v=[\w-]{11}", lines[4]), lines[:6]
    assert "## Viewer comments" not in said and "in the playlist" not in lines[2]
    words = len(re.split(r"\n## (?:Description|Video details)", said)[0].split())
    return f"{file.name}: {file.stat().st_size / 1000:.0f} KB, {words} words spoken, {said.count(chr(10) + '## ') - 1 - ('## Description' in said)} chapters"


def until(check, seconds: float = 30):
    end = time.time() + seconds
    while time.time() < end:
        if got := check():
            return got
        time.sleep(0.5)
    raise AssertionError("waited in vain")


# --- the journey ---

def main(address: str, source: str, videos: int, work: Path) -> None:
    from terminal import Terminal, plain
    assert not HOME.exists(), "yt2md is already on this computer. Nothing was changed."
    path_before, before = user_path(), places()
    env = {**new_terminal(), "YT2MD_SOURCE": source}
    line = f'powershell -ExecutionPolicy Bypass -c "irm {address}/install.ps1 | iex"'
    out = work / "my notes ü गणित"

    def shell(name: str, **more):
        return Terminal([name, *(["-NoLogo"] if name != "cmd.exe" else [])], {**new_terminal(), "YT2MD_SOURCE": source, **more}, cwd=work, columns=160)

    def tool(*args, **more):
        return subprocess.run([COMMAND, *args], capture_output=True, encoding="utf-8", errors="replace", env={**new_terminal(), **more}, timeout=1500, cwd=work)

    with step("What this computer is") as note:
        note(powershell("$o = Get-CimInstance Win32_OperatingSystem; \"$($o.Caption) $($o.Version) $env:PROCESSOR_ARCHITECTURE\""))
        note(f"administrator: {bool(ctypes.windll.shell32.IsUserAnAdmin())}, scripts allowed: {powershell('Get-ExecutionPolicy')}")
        note("antivirus: " + powershell("$d = Get-MpComputerStatus -ErrorAction SilentlyContinue; \"Defender watching: $($d.RealTimeProtectionEnabled), Smart App Control: $($d.SmartAppControlState), other: $((Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction SilentlyContinue).displayName -join ', '), folders it skips: $((Get-MpPreference -ErrorAction SilentlyContinue).ExclusionPath -join ', ')\""))
        note(f"Python before: {powershell('(Get-Command python -ErrorAction SilentlyContinue).Source') or 'none'}")

    with step("Installing and removing where the folder's name has ë and Hindi, as some user names do"):
        other = work / "Zoë गणित" / "yt2md"
        t = shell("cmd.exe", YT2MD_HOME=str(other), YT2MD_NO_START="1").type(line)
        t.expect("Everything is in order", 300).expect("Next time:", 30).expect(f"{work.name}>", 30).type("exit").end(30)
        assert subprocess.run([other / "bin/yt2md.exe", "doctor"], capture_output=True, env=new_terminal(), timeout=120).returncode == 0
        assert subprocess.run([other / "bin/yt2md.exe", "uninstall", "--yes"], capture_output=True, env=new_terminal(), timeout=120).returncode == 0
        until(lambda: not other.exists(), 60)
        assert user_path() == path_before, "PATH is not as it was"

    try:
        with step("Pasting the README's line into Command Prompt, then the first questions") as note:
            t = Terminal(["cmd.exe"], env, cwd=work, columns=160)
            t.type(line).expect("Checking your computer", 90).expect("Everything is in order", 600).expect("Start now?", 30).type()
            t.expect("Paste a YouTube playlist or video link", 60).type("https://vimeo.com/1").expect("not a YouTube link").expect("video link:").type("q")
            t.expect(f"{work.name}>", 30).type("exit").end(30)
            size = sum(p.stat().st_size for p in HOME.rglob("*") if p.is_file())
            note(f"uses {size / 1e6:.0f} MB")

        for name in ("cmd.exe", "powershell.exe", "pwsh.exe"):
            if name == "pwsh.exe" and not powershell("(Get-Command pwsh -ErrorAction SilentlyContinue).Source"):
                continue
            with step(f"A new {name} window knows the command, and a quoted link works"):
                t = shell(name)
                t.type("yt2md --version").expect("yt2md 0.7.1", 60)
                t.type('yt2md "https://www.youtube.com/watch?v=abc&list=x" --yes').expect("yt2md", 5)
                t.type("yt2md doctor").expect("Everything is in order", 90)
                t.type("exit").end(30)

        with step("What an AI assistant types: guide, check, folders, remembering, SurfSense") as note:
            assert "instructions for an AI assistant" in tool("guide").stdout
            done = tool("check", "a [link](https://youtu.be/aircAruvnKk), https://youtu.be/aaaaaaaaaaa and youtu.be/abc", "--json")
            found = [json.loads(line) for line in done.stdout.splitlines()]
            note(f"links: {[(f['state'], f['kind']) for f in found if f['event'] == 'link']}")
            assert done.returncode == 3 and found[2]["kind"] == "cut_off"
            (work / "Notes é.md").write_text("# Notes", encoding="utf-8")
            done = tool("move", work / "Notes é.md", "--to", r"Maths\Week 1: Sets", "--json")
            assert done.returncode == 0 and (work / "Maths" / "Week 1： Sets" / "Notes é.md").is_file(), done.stdout + done.stderr
            assert tool("remember", "study", work).returncode == 0 and tool("forget", "study").returncode == 0
            done = tool("surfsense", "--json", USERPROFILE=str(work))
            assert done.returncode == 5 and "surfsense_not_found" in done.stdout and "Your data > Open folder" in tool("surfsense", "find").stdout

        with step("Double-clicking the shortcut on the desktop") as note:
            links = [f / "yt2md.lnk" for f in shortcuts_in()]
            assert all(link.is_file() for link in links), "a shortcut is missing"
            os.startfile(links[0])
            pid = until(lambda: next(iter(running(HOME)), None))
            until(lambda: "Paste a YouTube playlist or video link" in window(pid), 60)
            window(pid, "https://vimeo.com/1\n")
            until(lambda: "not a YouTube link" in window(pid))
            window(pid, "q\n")
            until(lambda: not running(HOME))
            note("it opened, understood what was typed, and closed again")

        refused, words = False, ""
        with step(f"{videos} real videos from YouTube, in a folder with spaces, ü and Hindi") as note:
            out.mkdir()
            t = Terminal([COMMAND, PLAYLIST, "--limit", str(videos), "--out", out], new_terminal(), cwd=work, columns=160)
            end = time.time() + 240 * videos
            while time.time() < end and "saved." not in plain(t.screen):
                t.read(0.5)
                if "slow down" in plain(t.screen):
                    refused = True
                    t.interrupt()
                    break
            seen = plain(t.screen)
            t.expect("saved.", 60)
            t.expect("Next:", 10)
            if not refused:
                with contextlib.suppress(AssertionError):
                    t.expect("Q = leave", 5).type("q")
            code = t.end(60)
            files = sorted(p for p in out.rglob("*.md"))
            if refused:
                log = sorted((HOME / "logs").glob("run-*.log"))[-1].read_text(encoding="utf-8", errors="replace")
                words = next((line for line in log.splitlines() if "refused at" in line), "not in the log")
                note(f"NOT SEEN: YouTube refused. {len(files)} files. Its words: {words[:400]}")
            note(f"exit code {code}, {len(files)} files")
            assert refused or len(files) == videos, seen[-1200:]
            for file in files:
                note(checked(file))

        if not refused:
            with step("Automatic captions and the backup tool, with the real YouTube") as note:
                python = HOME / "tools/yt2md/Scripts/python.exe"
                done = subprocess.run([python, "-X", "utf8", Path(__file__).with_name("captions.py"), work / "cache"], capture_output=True, encoding="utf-8", timeout=300)
                note(done.stdout.strip())
                assert done.returncode == 0, done.stderr[-1200:]

            with step("Ctrl+C in the middle, then going on where it stopped") as note:
                t = Terminal([COMMAND, PLAYLIST, "--limit", "2", "--out", out], new_terminal(), cwd=work, columns=160)
                t.expect("reading", 60).interrupt().expect("Finishing this video first", 30).expect("Paused.", 240)
                note(f"exit code {t.end(60)}")
                done = tool("status", "--json")
                note(done.stdout.strip()[-400:])
                assert next(e for e in map(json.loads, done.stdout.splitlines()) if e["event"] == "run")["saved"] == videos + 1

        else:
            skipped.extend(["Automatic captions and the backup tool, with the real YouTube", "Ctrl+C in the middle, then going on where it stopped"])
            print("SKIP the two other steps with the real YouTube, because it refused", flush=True)

        with step("Installing or updating while a window is open changes nothing, and says why") as note:
            t = Terminal([COMMAND], new_terminal(), cwd=work, columns=160).expect("Type Q at any question", 60)
            try:
                again = shell("cmd.exe").type(line).expect("Checking your computer", 90).expect("yt2md is open. Close its window", 60)
                again.expect(f"{work.name}>").type("exit").end(30)
                for name in (["update"], ["uninstall", "--yes"]):
                    done = tool(*name)
                    note(f"{name[0]}: exit code {done.returncode}, {(done.stdout + done.stderr).strip().splitlines()[-1]}")
                    assert done.returncode and "already" in done.stdout + done.stderr, name[0]
            finally:
                t.kill()
            until(lambda: not running(HOME))
            done = tool("doctor")
            assert done.returncode == 0, done.stdout + done.stderr

        with step("Installing over it, after closing the window"):
            t = shell("powershell.exe", YT2MD_NO_START="1").type(line)
            t.expect("Everything is in order", 300).expect("Next time:", 30).expect(f"{work.name}>", 30).type("exit").end(60)

        with step("yt2md update"):
            done = tool("update")
            assert done.returncode == 0, done.stdout + done.stderr
            assert tool("doctor").returncode == 0
    finally:
        with step("Removing it, and looking for anything left behind") as note:
            files = {p: p.stat().st_size for p in out.rglob("*.md")} if out.exists() else {}
            if COMMAND.exists():
                t = Terminal([COMMAND, "uninstall"], new_terminal(), cwd=work, columns=160)
                t.expect("Remove yt2md", 60).type("y").expect("Also delete saved progress", 30).type("y").expect("untouched", 90)
                t.end(60)
            until(lambda: not HOME.exists(), 90)
            assert files == ({p: p.stat().st_size for p in out.rglob("*.md")} if out.exists() else {}), "the user's files changed"
            assert user_path() == path_before, "PATH is not as it was"
            assert not running(HOME), "something is still running"
            left = {root: sorted(n for n in names - before[root] if OURS.search(n)) for root, names in places().items()}
            left = {str(root): names for root, names in left.items() if names}
            assert not left, f"left behind: {left}"
            note("the tool's folder, both shortcuts and the PATH entry are gone, nothing is running, the saved files are untouched")


if __name__ == "__main__":
    if sys.argv[1] == "window":
        sys.exit(in_window(int(sys.argv[2]), sys.argv[3]))
    p = argparse.ArgumentParser()
    p.add_argument("address")
    p.add_argument("source")
    p.add_argument("--videos", type=int, default=3)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(dir=Path.cwd(), prefix="work-", ignore_cleanup_errors=True) as folder:
        main(a.address, a.source, a.videos, Path(folder))
    print(f"\n{sum(good for good, _ in results)} of {len(results)} steps passed." + (f" {len(skipped)} SKIPPED: YouTube refused this connection." if skipped else ""))
    sys.exit(not all(good for good, _ in results))
