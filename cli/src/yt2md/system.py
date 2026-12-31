"""This computer: what it is, what is installed, and keeping it in order."""

import contextlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from yt2md import __version__, paths

DEFAULT_SOURCE = "https://github.com/vigneshbytes/youtubePlaylistExtractor/archive/refs/heads/main.zip#subdirectory=cli"
NEWS = "https://github.com/vigneshbytes/youtubePlaylistExtractor/blob/main/CHANGELOG.md"
PARTS = {"yt-dlp": "yt-dlp", "youtube-transcript-api": "youtube-transcript-api", "Rich": "rich"}
OWN_FOLDERS = ("bin", "uv", "tools", "python", "cache", "logs")  # what uninstall may delete


class Trouble(Exception):
    """Something on this computer is in the way. The message says what to do."""


def specs() -> dict:
    """Only what helps to solve problems. Never a name, serial number or address."""
    system = {"Darwin": "macOS"}.get(platform.system(), platform.system())
    if system == "macOS":
        version = platform.mac_ver()[0]
    elif system == "Linux":
        try:
            version = platform.freedesktop_os_release().get("PRETTY_NAME", platform.release())
        except OSError:
            version = platform.release()
    else:
        version = platform.release()
    return {"system": system, "version": version, "processor": platform.machine(), "cores": os.cpu_count(),
            "memory_gb": _memory(), "free_disk_gb": round(free_space(paths.tool_home()) / 1e9, 1),
            "python": platform.python_version(), "yt2md": __version__}


def _memory() -> int | None:
    try:
        if os.name == "nt":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            *((name, ctypes.c_ulonglong) for name in "abcdef")]
            status = Status(length=ctypes.sizeof(Status))
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            total = status.total
        else:
            total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")  # type: ignore[attr-defined]
        return round(total / 2**30) or 1
    except (OSError, ValueError, AttributeError):
        return None


def free_space(path: Path) -> int:
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 0


def versions() -> dict[str, str | None]:
    from importlib import metadata
    found: dict[str, str | None] = {}
    for name, package in PARTS.items():
        try:
            found[name] = metadata.version(package)
        except metadata.PackageNotFoundError:
            found[name] = None
    return found


def quiet() -> dict:
    """No console window flashing up on Windows."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


# --- installed by our installer, or not ---

def managed(home: Path) -> bool:
    return (home / paths.MARKER).is_file() and uv(home).is_file()


def uv(home: Path) -> Path:
    return home / "uv" / ("uv.exe" if os.name == "nt" else "uv")


def command(home: Path) -> Path:
    return home / "bin" / ("yt2md.exe" if os.name == "nt" else "yt2md")


def uv_environment(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")}
    return {**env, "UV_TOOL_DIR": str(home / "tools"), "UV_TOOL_BIN_DIR": str(home / "bin"),
            "UV_PYTHON_INSTALL_DIR": str(home / "python"), "UV_CACHE_DIR": str(home / "cache" / "uv"),
            "UV_NO_CONFIG": "1", "UV_LINK_MODE": "copy"}


def install_parts(home: Path, *, repair: bool = False) -> None:
    """Brings everything to the newest version, in place: a running yt2md cannot
    replace its own environment on Windows."""
    if not managed(home):
        raise Trouble("This copy was not set up by the yt2md installer. Update it the way it was installed.")
    source = DEFAULT_SOURCE
    with contextlib.suppress(OSError):
        source = (home / "source").read_text(encoding="utf-8").strip() or source
    line = [str(uv(home)), "pip", "install", "--python", sys.executable, "--upgrade",
            "--refresh-package", "yt2md", "--reinstall-package", "yt2md", f"yt2md @ {source}"]
    if repair:
        for package in PARTS.values():
            line += ["--reinstall-package", package]
    try:
        done = subprocess.run(line, env=uv_environment(home), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=900, **quiet())
    except (OSError, subprocess.SubprocessError) as error:
        raise Trouble(f"The update could not start: {error}") from error
    with contextlib.suppress(OSError):
        (home / "logs").mkdir(exist_ok=True)
        (home / "logs" / "update.log").write_text(done.stdout + done.stderr, encoding="utf-8")
    if done.returncode:
        raise Trouble(explain_uv(done.stderr))
    shutil.rmtree(home / "cache" / "uv", ignore_errors=True)


def explain_uv(output: str) -> str:
    low = output.lower()
    if "certificate" in low or "tls" in low:
        return "A secure connection was refused. A company network or antivirus may be in the way. Try another network."
    if any(word in low for word in ("dns", "connect", "timed out", "network", "error sending request")):
        return "The download did not get through. Check the internet connection and try again."
    if "no space" in low or "os error 112" in low:
        return "The disk is full. Free some space and try again."
    last = next((line for line in reversed(output.strip().splitlines()) if line.strip()), "no message")
    return f"The installation failed: {last.strip()}"


# --- the command and the shortcut ---

def on_path(home: Path) -> bool:
    return str(home / "bin") in _stored_path()


def _stored_path() -> str:
    """The PATH a new terminal will get, which this one may not have yet."""
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                return winreg.QueryValueEx(key, "Path")[0]
        except OSError:
            return ""
    text = ""
    for file in shell_files():
        with contextlib.suppress(OSError):
            text += file.read_text(encoding="utf-8", errors="surrogateescape")
    return text.replace("\\", "")


def shell_files() -> list[Path]:
    home, config = Path.home(), Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    zsh = Path(os.environ.get("ZDOTDIR") or home)
    return [home / ".profile", home / ".bash_profile", home / ".bash_login", home / ".bashrc", zsh / ".zshenv",
            config / "fish" / "conf.d" / "yt2md.fish"]


def add_to_path(home: Path) -> bool:
    """For new terminals. Every shell this computer has is told, whichever is in use now."""
    if on_path(home):
        return True
    folder = str(home / "bin")
    with contextlib.suppress(OSError):
        if os.name == "nt":
            _add_windows_path(folder)
            return on_path(home)
        profile, bash_profile, bash_login, bashrc, zshenv, fish = shell_files()
        quoted = re.sub(r'([\\"$`])', r"\\\1", folder)
        line = f'export PATH="{quoted}:$PATH"  # added by yt2md\n'
        # Bash reads only the first of these at login, so a new one must not hide an old one.
        login = next((f for f in (bash_profile, bash_login, profile) if f.exists()), profile)
        targets = [login, bashrc]
        if shutil.which("zsh") or zshenv.exists() or sys.platform == "darwin":
            targets.append(zshenv)
        for file in targets:
            with contextlib.suppress(OSError):
                before = file.read_text(encoding="utf-8", errors="surrogateescape") if file.exists() else ""
                gap = "" if not before or before.endswith("\n") else "\n"
                with open(file, "a", encoding="utf-8") as opened:
                    opened.write(gap + line)
        if shutil.which("fish") or fish.parent.parent.is_dir():
            fish.parent.mkdir(parents=True, exist_ok=True)
            fish.write_text(f'set -gx PATH "{quoted}" $PATH  # added by yt2md\n', encoding="utf-8")
    return on_path(home)


def _add_windows_path(folder: str) -> None:
    import ctypes
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            value, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            value, kind = "", winreg.REG_EXPAND_SZ
        winreg.SetValueEx(key, "Path", 0, kind, f"{folder};{value}" if value else folder)
    # Tells Explorer, so terminals opened from now on know it.
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 2, 5000, None)


def remove_from_path(home: Path) -> None:
    folder = str(home / "bin")
    if os.name == "nt":
        import winreg
        with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                                                          winreg.KEY_READ | winreg.KEY_WRITE) as key:
            value, kind = winreg.QueryValueEx(key, "Path")
            kept = ";".join(p for p in value.split(";") if p.rstrip("\\").lower() != folder.lower())
            if kept:
                winreg.SetValueEx(key, "Path", 0, kind, kept)
            else:
                winreg.DeleteValue(key, "Path")
        return
    for file in shell_files():
        try:
            lines = file.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
        except OSError:
            continue
        others = [line for line in lines if not (folder in line.replace("\\", "") and "added by yt2md" in line)]
        if others == lines:
            continue
        with contextlib.suppress(OSError):
            if others:
                file.write_text("".join(others), encoding="utf-8", errors="surrogateescape")
            else:
                file.unlink()  # it held nothing else


def shortcut_files() -> list[Path]:
    desk = paths.desktop()
    if os.name == "nt":
        menu = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"
        return [folder / "yt2md.lnk" for folder in (desk, menu) if folder and folder.is_dir()]
    if sys.platform == "darwin":
        return [desk / "yt2md.command"] if desk else []
    return [Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications" / "yt2md.desktop"]


def make_shortcuts(home: Path) -> bool:
    """True when every one of them is there."""
    target, files = command(home), shortcut_files()
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        if os.name == "nt":
            script = ("$shell = New-Object -ComObject WScript.Shell; foreach ($file in $env:YT2MD_LINKS -split '\\|') { "
                      "$s = $shell.CreateShortcut($file); $s.TargetPath = $env:YT2MD_TARGET; $s.WorkingDirectory = $env:USERPROFILE; "
                      "$s.Description = 'Save YouTube playlists as Markdown'; $s.Save() }")
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], timeout=240, capture_output=True,
                           env={**os.environ, "YT2MD_LINKS": "|".join(map(str, files)), "YT2MD_TARGET": str(target)}, **quiet())
        elif sys.platform == "darwin":
            for file in files:
                file.write_text(f'#!/bin/sh\nexec "{target}"\n', encoding="utf-8")
                file.chmod(0o755)
        else:
            for file in files:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text("[Desktop Entry]\nType=Application\nName=yt2md\nComment=Save YouTube playlists as Markdown\n"
                                f'Exec="{target}"\nTerminal=true\nCategories=Utility;\n', encoding="utf-8")
    return bool(files) and all(file.is_file() for file in files)


# --- the commands ---

def doctor(ui, home: Path, *, setup: bool = False, as_json: bool = False) -> int:
    ours, fixed = managed(home), []
    if ours and None in versions().values():
        ui.say("Repairing...")
        try:
            install_parts(home, repair=True)
            fixed.append("missing parts")
        except Trouble as error:
            ui.warn(str(error))
    system, parts, problems = specs(), versions(), []
    problems += [f"{name} is missing." for name, version in parts.items() if version is None]
    path = shortcut = None
    if ours:
        path = add_to_path(home)
        if setup:
            shortcut = make_shortcuts(home)
    try:
        home.mkdir(parents=True, exist_ok=True)
        probe = home / f".probe-{os.getpid()}"
        probe.write_text("")
        probe.unlink()
    except OSError:
        problems.append(f"yt2md cannot write to its own folder, {paths.short(home)}.")
    if system["free_disk_gb"] < 0.5:
        problems.append("Less than 0.5 GB of disk space is free.")
    age = ytdlp_age()
    other = [p for p in (shutil.which("yt-dlp"),) if p and str(home) not in p and Path(sys.prefix) not in Path(p).parents]
    if as_json:
        steps = [("yt-dlp is old, and old versions stop working", "yt2md update")] if age and age > 30 else []
        ui.done("doctor", ok=not problems, system=system, parts=parts, on_path=path, problems=problems, ytdlp_age_days=age, repaired=fixed, next=steps)
        return 5 if problems else 0

    good, bad, note = ui.signs["good"], ui.signs["bad"], ui.signs["backup"]
    memory = f", {system['memory_gb']} GB memory" if system["memory_gb"] else ""
    ui.say(f"  {good} {system['system']} {system['version']}, {system['processor']}, {system['cores']} cores{memory}, {system['free_disk_gb']:.0f} GB free")
    ui.say(f"  {good} yt2md {__version__} on Python {system['python']}")
    for name, version in parts.items():
        ui.say(f"  {good if version else bad} {name:<24}{version or 'missing'}")
    if age and age > 30:
        ui.say(f"  {note} yt-dlp is {age} days old. Update with: yt2md update")
    if other:
        ui.say(f"  {note} You also have your own yt-dlp. yt2md leaves it alone and uses its copy.")
    if path is False:
        ui.say(f"  {note} The yt2md command could not be added to your terminal. Use {paths.short(command(home))}")
    if setup:
        ui.say(f"  {good} Shortcut added" if shortcut else f"  {note} No shortcut could be made. Type yt2md in a terminal instead.")
    for line in problems:
        ui.say(f"  {bad} {line}")
    ui.say("")
    ui.say("Something still needs attention." if problems else f"Everything is in order.{' Repaired: ' + ', '.join(fixed) + '.' if fixed else ''}")
    return 5 if problems else 0


def ytdlp_age() -> int | None:
    try:
        year, month, day = (int(n) for n in (versions()["yt-dlp"] or "").split(".")[:3])
        return int((time.time() - time.mktime((year, month, day, 0, 0, 0, 0, 0, -1))) / 86400)
    except (ValueError, OverflowError):
        return None


def update(ui, home: Path) -> int:
    before = versions() | {"yt2md": __version__}
    ui.say("Updating. This can take a minute...")
    install_parts(home)
    fresh = subprocess.run([sys.executable, "-c", "import json; from yt2md import system, __version__ as v; print(json.dumps(system.versions() | {'yt2md': v}))"],
                           capture_output=True, text=True, **quiet())
    try:
        after = json.loads(fresh.stdout)
    except ValueError:
        raise Trouble("The update did not finish well. Run: yt2md doctor") from None
    changed = {name: version for name, version in after.items() if before.get(name) != version}
    ui.done("updated", "Updated: " + ", ".join(f"{name} {before.get(name)} to {version}" for name, version in changed.items()) + "." if changed else "Everything was up to date.", changed=changed, parts=after,
            next=[(f"What is new: {NEWS}", None)] if "yt2md" in changed else [])
    return 0


def removed(file: Path, seconds: float = 10) -> bool:
    """Windows refuses while something, often itself, is still reading a file."""
    end = time.monotonic() + seconds
    while True:
        try:
            file.unlink(missing_ok=True)
            return True
        except OSError:
            if time.monotonic() > end:
                return False
            time.sleep(0.25)


def uninstall(ui, home: Path, *, progress: bool) -> int:
    if not managed(home):
        raise Trouble("This copy was not set up by the yt2md installer. Remove it the way it was installed.")
    for file in shortcut_files():
        if not removed(file):
            ui.warn(f"{paths.short(file)} is in use. Delete it yourself when it is not.")
    remove_from_path(home)
    folders = [home / name for name in OWN_FOLDERS + (("runs", "raw") if progress else ())]
    files = [home / name for name in ("source", paths.MARKER, "settings.json", "memory.json", "now.json", "lock", "youtube.json", "refused")]
    if os.name == "nt":
        # The files in use can only go once this program has ended.
        # The folder's name goes in a variable: cmd misreads names like Zoë or गणित inside a script.
        # A slow computer may need more than one try.
        small = [*(f.name for f in files), ".*.tmp"]  # the last ones are of a yt2md that was killed while it wrote
        lines = ["@echo off", "if not defined YT2MD_GONE exit /b 1", "for /l %%i in (1,1,20) do (", "ping -n 3 127.0.0.1 >nul",
                 *(f'if exist "%YT2MD_GONE%\\{f.name}" rmdir /s /q "%YT2MD_GONE%\\{f.name}" 2>nul' for f in folders),
                 " ".join(f'if not exist "%YT2MD_GONE%\\{f.name}"' for f in folders) + " goto gone", ")", ":gone",
                 "for /l %%i in (1,1,20) do (", *(f'del /q "%YT2MD_GONE%\\{name}" 2>nul' for name in small),
                 " ".join(f'if not exist "%YT2MD_GONE%\\{name}"' for name in small) + " goto done", "ping -n 2 127.0.0.1 >nul", ")", ":done",
                 'rmdir "%YT2MD_GONE%\\runs" 2>nul', 'rmdir "%YT2MD_GONE%\\raw" 2>nul', 'rmdir "%YT2MD_GONE%" 2>nul', 'del "%~f0"']
        script = Path(os.environ.get("TEMP", str(home.parent))) / f"yt2md-remove-{os.getpid()}.cmd"
        script.write_text("\r\n".join(lines), encoding="ascii")
        subprocess.Popen(["cmd", "/c", str(script)], creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=os.environ.get("TEMP"),
                         env={**os.environ, "YT2MD_GONE": str(home)})
        ui.say("yt2md is removed. Its last files go in a few seconds.")
    else:
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)
        for file in [*files, *home.glob(".*.tmp")]:  # the last ones are of a yt2md that was killed while it wrote
            file.unlink(missing_ok=True)
        for folder in (home / "runs", home / "raw", home):
            with contextlib.suppress(OSError):
                folder.rmdir()  # only when empty
        ui.say("yt2md is removed.")
    ui.done("uninstalled", "Your .md files are untouched." + ("" if progress else " Saved progress was kept, in case you install it again."), progress_kept=not progress)
    return 0


@contextlib.contextmanager
def awake():
    """The computer does not fall asleep while this lasts. Closing a lid still does it."""
    command: list[str] = []
    helper = None
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        elif sys.platform == "darwin":
            command = ["caffeinate", "-i", "-w", str(os.getpid())]
        elif shutil.which("systemd-inhibit") and Path("/run/systemd/system").is_dir():
            command = ["systemd-inhibit", "--what=idle:sleep", "--who=yt2md", "--why=Saving a playlist", "--mode=block",
                       "tail", f"--pid={os.getpid()}", "-f", "/dev/null"]
        if command:
            helper = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, AttributeError):
        pass
    try:
        yield
    finally:
        if os.name == "nt":
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        elif helper:
            helper.terminate()


def breaks_letters() -> bool:
    """Windows PowerShell takes what a program says for the alphabet of the console, usually one of 1981, and not for
    UTF-8. So Hindi breaks when it catches the output or sends it to a file. Command Prompt passes it on as it is."""
    if os.name != "nt" or sys.stdout.isatty():
        return False
    import ctypes
    return ctypes.windll.kernel32.GetConsoleOutputCP() not in (0, 65001)  # 0: there is no console, so no PowerShell window


def open_folder(folder: Path) -> None:
    with contextlib.suppress(OSError):
        if os.name == "nt":
            os.startfile(folder)  # noqa: S606
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
