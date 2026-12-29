> **Draft for review.** This is how the README will read once yt2md exists. The
> commands below do not work yet.

# youtubePlaylistExtractor

Two free tools for YouTube playlists:

| | What it gives you | Where it runs |
|---|---|---|
| **[Playlist page](https://vigneshbytes.github.io/youtubePlaylistExtractor/)** | Every video link, copied all at once or in sets of 20 | In your browser, nothing to install |
| **yt2md** | One clean `.md` file per video, with transcript, chapters, description and top comments, ready for SurfSense and other AI apps | On your Windows, Mac or Linux computer |

# yt2md

## 1. Install (once)

You need an internet connection. You do **not** need Python, an admin password or a
YouTube account. The installer adds whatever is missing, in its own folder.

### Windows

1. Press the **Windows key**, type `cmd` or `powershell`, and press **Enter**.
2. Copy this line, right-click in the window to paste it, and press **Enter**. It is
   the same line for Command Prompt, PowerShell and Windows Terminal.

```bat
powershell -ExecutionPolicy Bypass -c "irm https://vigneshbytes.github.io/youtubePlaylistExtractor/install.ps1 | iex"
```

### Mac

1. Press **Cmd + Space**, type `terminal`, and press **Enter**.
2. Copy this line, press **Cmd + V** to paste it, and press **Enter**.

```sh
curl -LsSf https://vigneshbytes.github.io/youtubePlaylistExtractor/install.sh | sh
```

### Linux

Open your terminal (often **Ctrl + Alt + T**), paste with **Ctrl + Shift + V**, and
press **Enter**. It works from bash, zsh and fish.

```sh
curl -LsSf https://vigneshbytes.github.io/youtubePlaylistExtractor/install.sh | sh
```

If it says `curl` was not found:

```sh
wget -qO- https://vigneshbytes.github.io/youtubePlaylistExtractor/install.sh | sh
```

### What you will see

```
  Checking your computer
  ✓ Windows 11, 64-bit, 8 cores, 16 GB memory, 120 GB free
  ✓ Python                    installed for yt2md
  ✓ yt-dlp                    installed
  ✓ youtube-transcript-api    installed
  ✓ Deno                      installed
  ✓ yt2md shortcut            added to your desktop

  Ready. Start now? Press Enter, or N to finish.
```

Want to read the installer before running it?
[Windows](https://vigneshbytes.github.io/youtubePlaylistExtractor/install.ps1) ·
[Mac and Linux](https://vigneshbytes.github.io/youtubePlaylistExtractor/install.sh)

## 2. Use it for the first time

Start small, with a playlist of about 5 videos.

1. **Open yt2md.** Double-click **yt2md** on your desktop, or open a **new** terminal
   window, type `yt2md` and press Enter.
2. **Paste the link** of a playlist or a video and press Enter.
3. **Choose where to save.** Press Enter for Downloads, or type another folder.
4. **Wait.** The bar shows how far it is and how long is left. It pauses between videos
   on purpose, so YouTube does not block you: about 40 minutes for 87 videos.
   Keep the computer awake.
5. **Read the report.** It lists what was saved, what was skipped, and why.

You get a folder like this:

```
Downloads/
  Mathematics for Data Science 1/
    000 - Playlist overview.md
    001 - W1_L0 Introduction to the course basics.md
    002 - ...
```

**Add it to SurfSense:** in the Sources panel, choose **+ › Upload folder…** and pick
that folder. For hundreds of videos, add them in parts.

## 3. Use it any time

| I want to | Type |
|---|---|
| Start, with questions | `yt2md` |
| Start with a link | `yt2md "https://www.youtube.com/playlist?list=..."` |
| Continue after stopping | `yt2md resume` |
| Save somewhere else | `yt2md "LINK" --out "D:\Study"` |
| Leave out comments | `yt2md "LINK" --comments 0` |
| Try only the first 5 videos | `yt2md "LINK" --limit 5` |
| Check and repair the tool | `yt2md doctor` |
| Update everything | `yt2md update` |
| Remove it | `yt2md uninstall` |

**Always put quotes around a link you type after `yt2md`.** Links contain `&` and `?`,
which terminals treat as commands. Links pasted when yt2md asks need no quotes.

**To stop,** press **Ctrl + C** once: it finishes the current video and saves its place.

**Playlist got new videos?** Run it again with the same link. Only the new ones are fetched.
Then upload the folder to SurfSense again: it skips files it already has. Delete the old
"Playlist overview" there first, because that one file changes.

## 4. If something goes wrong

Run `yt2md doctor` first. It fixes most problems.

| You see | Do this |
|---|---|
| `curl` or `irm` errors straight after pasting | Check you used the line for your system: Windows, or Mac and Linux |
| `yt2md` is not recognized / command not found | Close the terminal and open a new one, or use the desktop shortcut |
| YouTube is asking us to slow down | Wait until the time shown, then `yt2md resume` |
| Many videos fail at once | `yt2md update`. YouTube changed something and yt-dlp has a fix |
| Cannot write to this folder | Choose another folder, such as Downloads |
| No captions | The video has none, so there is nothing to save. It is listed in the overview |
| The installer is blocked | Your antivirus or workplace blocks it. Ask whoever manages the computer |
| No internet, but the browser works | Turn off the VPN, or try another network |

Still stuck? [Open an issue](https://github.com/vigneshbytes/youtubePlaylistExtractor/issues)
and paste what `yt2md doctor` shows. It contains no personal information.

## 5. Good to know

- **Private.** Everything stays on your computer. Only YouTube is contacted while it works,
  and the download sites when installing or updating.
- **Personal study only.** Transcripts and comments belong to their authors. YouTube's
  terms restrict automated access, so using this is your own decision.
- **Not captured:** slides, equations on screen, and anything not spoken.
- **Private playlists** are not supported, because yt2md never signs in.

# Playlist page

*(The current README continues here unchanged: how it works, copying, API key, hosting,
developing, license. The "Planned: SurfSense plugin" note is replaced by yt2md.)*
