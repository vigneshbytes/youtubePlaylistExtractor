"""What only Windows does: files other programs hold, denied folders, full disks, unplugged drives."""

import ctypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

if os.name != "nt":
    pytest.skip("only for Windows", allow_module_level=True)

from conftest import LINK, PL
from test_terminal import Program
from yt2md import paths, render, system

ADMIN = bool(ctypes.windll.shell32.IsUserAnAdmin())
needs_admin = pytest.mark.skipif(not ADMIN, reason="this check itself needs an administrator")


def held(path: Path):
    """Opens a file as Excel does: nobody else may touch it."""
    create = ctypes.windll.kernel32.CreateFileW
    create.restype = ctypes.c_void_p
    handle = create(str(path), 0x80000000, 0, None, 3, 0, None)
    assert handle not in (None, ctypes.c_void_p(-1).value)
    return lambda: ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))


def test_an_overview_open_elsewhere_is_said_and_updated_next_time(world):
    world.playlist("Lecture 1")
    world.run(LINK, "--yes")
    world.playlist("Lecture 1", "Lecture 2")
    let_go = held(world.out / "Maths： part 1" / render.OVERVIEW)
    done = world.run(LINK, "--yes")
    let_go()
    assert done.code == 0 and "Close Playlist overview.md" in done.out and "Lecture 2.md" in world.files()
    assert not [f for f in world.files() if f.endswith(".tmp")]
    world.playlist("Lecture 1", "Lecture 2", "Lecture 3")
    world.run(LINK, "--yes")
    assert "3. Lecture 3" in world.read(render.OVERVIEW)


def test_a_file_in_use_is_removed_once_it_is_free(tmp_path):
    file = tmp_path / "yt2md.lnk"
    file.write_text("x")
    let_go = held(file)
    assert not system.removed(file, 0.5)
    threading.Timer(1, let_go).start()
    assert system.removed(file) and not file.exists() and system.removed(file)


def test_a_folder_windows_denies(world, tmp_path):
    world.playlist("Lecture 1")
    denied = tmp_path / "denied"
    denied.mkdir()
    everyone = "*S-1-1-0"
    subprocess.run(["icacls", denied, "/deny", f"{everyone}:(W)"], check=True, capture_output=True)
    try:
        done = world.run(LINK, "--yes", "--out", str(denied))
        assert done.code == 5 and "Cannot save to" in done.out + done.err
    finally:
        subprocess.run(["icacls", denied, "/remove:d", everyone], check=True, capture_output=True)


def test_a_path_too_long_for_windows(world, tmp_path):
    world.playlist("Lecture 1")
    deep = tmp_path / ("a" * 60) / ("b" * 60) / ("c" * 60)
    done = world.run(LINK, "--yes", "--out", str(deep))
    assert done.code == 5 and ("too long for Windows" in done.out + done.err or "Cannot save to" in done.out + done.err)


def test_the_folders_windows_names():
    assert paths.downloads().is_dir() and paths.desktop().is_dir()


def execution_state() -> int:
    state = ctypes.c_ulong()
    assert ctypes.windll.powrprof.CallNtPowerInformation(16, None, 0, ctypes.byref(state), 4) == 0
    return state.value


def test_the_computer_is_kept_awake_while_working():
    before = execution_state()
    with system.awake():
        during = execution_state()
        asked = subprocess.run(["powercfg", "/requests"], capture_output=True, text=True).stdout if ADMIN else Path(sys.executable).name
    assert during & 1 and Path(sys.executable).name.lower() in asked.lower(), (during, asked)
    assert execution_state() == before


@pytest.fixture
def small_disk(tmp_path):
    """A disk of 90 MB that can be filled and pulled out."""
    image = tmp_path / "disk.vhdx"

    def diskpart(*lines):
        script = tmp_path / "script.txt"
        script.write_text("\n".join(lines))
        done = subprocess.run(["diskpart", "/s", script], capture_output=True, text=True)
        assert done.returncode == 0, done.stdout
    diskpart(f'create vdisk file="{image}" maximum=90 type=expandable', f'select vdisk file="{image}"', "attach vdisk",
             "create partition primary", 'format fs=ntfs quick label="yt2md"', "assign letter=Y")

    def unplug():
        diskpart(f'select vdisk file="{image}"', "detach vdisk")

    def plug():
        diskpart(f'select vdisk file="{image}"', "attach vdisk")
        for _ in range(20):
            if Path("Y:/").exists():
                return
            time.sleep(0.5)
    yield unplug, plug
    subprocess.run(["diskpart"], input=f'select vdisk file="{image}"\ndetach vdisk\n', capture_output=True, text=True)


@needs_admin
def test_a_full_disk_then_a_drive_pulled_out(tmp_path, small_disk):
    unplug, plug = small_disk
    t = Program(tmp_path, LINK, "--out", "Y:\\", delay=0.2,  # long enough for Windows to let the drive go
                plan={PL: {"title": "Maths", "videos": [f"Lecture {n}" for n in range(1, 41)]}})
    t.expect("Now: 002")
    filler = open("Y:/filler", "wb")
    for size in (1 << 20, 1 << 12, 1 << 9):
        while True:
            try:
                filler.write(b"x" * size)
                filler.flush()
            except OSError:
                break
    t.expect("The disk is full", 30).expect("Fix it and press Enter")
    try:
        filler.close()
    except OSError:
        pass
    Path("Y:/filler").unlink()
    t.type().expect("Now: 006", 30)
    unplug()
    t.expect("Cannot write to", 30).expect("Fix it and press Enter")
    plug()
    t.type().expect("40 of 40 saved", 60).expect("Folder: Y:\\Maths")
    assert t.end() == 0
    assert sorted(p.name for p in Path("Y:/Maths").iterdir()) == [*(f"Lecture {n}.md" for n in sorted(range(1, 41), key=str)), render.OVERVIEW]
    assert all(p.stat().st_size > 200 for p in Path("Y:/Maths").iterdir())
