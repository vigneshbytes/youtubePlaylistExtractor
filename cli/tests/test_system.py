import os
import sys
from pathlib import Path

import pytest

from yt2md import paths, system


@pytest.mark.skipif(os.name == "nt", reason="Windows keeps PATH in the registry")
@pytest.mark.parametrize("folder", ["tool", "Application Support/it's $5 `x`"])
def test_path_is_added_once_and_removed_without_a_trace(tmp_path, monkeypatch, folder):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("ZDOTDIR", raising=False)
    monkeypatch.setenv("SHELL", "/bin/sh")  # says nothing useful, as on some systems
    (tmp_path / ".bashrc").write_text("alias ll='ls -l'")
    (tmp_path / ".bash_login").write_text("# mine\n")
    (tmp_path / ".config/fish").mkdir(parents=True)
    home = tmp_path / folder
    assert system.add_to_path(home) and system.add_to_path(home)
    assert (tmp_path / ".bashrc").read_text().count("added by yt2md") == 1
    assert "added by yt2md" in (tmp_path / ".bash_login").read_text() and not (tmp_path / ".profile").exists()
    import subprocess
    seen = subprocess.run(["bash", "-c", f'. "{tmp_path}/.bashrc"; echo "$PATH"'], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}).stdout
    assert seen.startswith(f"{home}/bin:")
    system.remove_from_path(home)
    assert (tmp_path / ".bashrc").read_text() == "alias ll='ls -l'\n" and (tmp_path / ".bash_login").read_text() == "# mine\n"
    assert not (tmp_path / ".config/fish/conf.d/yt2md.fish").exists()


@pytest.mark.parametrize("title, name", [
    ("W1_L0: Maths | intro", "W1_L0： Maths ｜ intro"), ("a/b\\c:d", "a⧸b⧹c：d"), ('What? "Yes" <now>*', "What？ ＂Yes＂ ＜now＞＊"), ("CON", "_CON"), ("nul.txt", "_nul.txt"),
    (".NET in 5 minutes", "．NET in 5 minutes"), ("", "Untitled"), (None, "Untitled"), ("ends with dots...", "ends with dots..."), ("\x1b[31mred\x07", "red"), ("tab\tnew\nline", "tab new line"),
    ("गणित का परिचय", "गणित का परिचय"), ("👩‍🔬 Lab", "👩‍🔬 Lab"), ("ما هو الذكاء؟", "ما هو الذكاء؟"), ("100% of C# & more; [2024] {x} ~ `$HOME` 'q'!", "100% of C# & more; [2024] {x} ~ `$HOME` 'q'!"),
])
def test_names_every_system_accepts(tmp_path, title, name):
    assert paths.safe_name(title) == name
    (tmp_path / f"{name}.md").write_text("x")
    assert [p.name for p in tmp_path.iterdir()] == [f"{name}.md"]  # the system kept the name as it is
    folder = paths.folder_name(title)
    (tmp_path / folder).mkdir()
    assert folder in [p.name for p in tmp_path.iterdir()]


def test_long_names_fit(tmp_path):
    longest = "Lecture " * 12 + "last"  # YouTube allows 100 characters
    assert paths.video_name(longest, Path("C:/x")) == f"{longest}.md"
    for title in ("word " * 100, "गणित " * 100, "👩‍🔬" * 100):
        file = tmp_path / paths.video_name(title, tmp_path)
        assert len(file.name.encode()) < 255 or os.name == "nt"
        file.write_text("x")


def test_downloads_follows_the_system(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    if sys.platform.startswith("linux"):
        monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
        assert paths.downloads() == tmp_path  # none yet: the home folder
        (tmp_path / ".config").mkdir()
        (tmp_path / ".config/user-dirs.dirs").write_text('XDG_DOWNLOAD_DIR="$HOME/Téléchargements"\n')
        (tmp_path / "Téléchargements").mkdir()
        assert paths.downloads() == tmp_path / "Téléchargements"
    assert paths.downloads().is_dir()


def test_specs_have_real_values():
    specs = system.specs()
    assert specs["cores"] >= 1 and specs["memory_gb"] >= 1 and specs["free_disk_gb"] > 0 and specs["system"] in ("Linux", "Windows", "macOS")
    assert system.deno_works() and None not in system.versions().values() and system.ytdlp_age() is not None


def test_staying_awake_ends_with_the_run():
    with system.awake():
        pass
