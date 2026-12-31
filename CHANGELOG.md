# What is new in yt2md

Get the newest version with `yt2md update`. How everything works: [README](README.md).

## 0.5.0

From an audit of the whole program.

**Bad days end better**

- When the **internet goes away**, yt2md waits for it and goes on. Until now it counted the videos as failed and, after five of them, stopped with "YouTube
  probably changed something".
- **"Too many requests"** from YouTube, also for captions only, is treated as the refusal it is: yt2md waits, and loses no video. Until now it asked for the next one.
- A video that cannot be had for an unknown reason is called failed, and no longer "has no captions". Five in a row stop yt2md, also when they are single links.
- It works where an **antivirus or a company looks into secure connections**.
- Checking links stops asking when YouTube does not answer, and no longer takes 15 seconds for every link without the internet.

**SurfSense**

- When it is **busy**, yt2md says so and asks again. Until now it said that SurfSense is not open.
- A new SurfSense that has changed its database is noticed before anything is read.
- `files`, `add`, `move` and `search` no longer read every text only to count its letters.

**On your computer**

- **Ctrl+C stops at once** while links are checked, SurfSense reads, or a playlist is looked up. While videos are saved or files are moved, it stops at the next good place.
- A file that another program has open is moved whole or not at all. Until now a second copy could be left.
- Looking for links in a text with a picture inside it no longer takes hours.
- A rebuild that stopped halfway goes on, and does not take its own files for edited ones.
- The log on Windows no longer names your user folder in error messages.
- The Windows installer gets its helper directly, and uses it only when its fingerprint is right.

**For assistants**

- `yt2md status r3` and `yt2md status --limit 1` show one playlist or the newest, not all of them. `rest_left` says how long YouTube is still left alone.
- A wrong option, `resume` with nothing to do, `update` and `uninstall` answer in JSON, too. After Ctrl+C there is an `error` line with the kind `stopped`.
- All links of a command share one YouTube session.
- Commands start faster.

**For whoever changes the code:** ruff and mypy check it, tests run the whole program on the real yt-dlp, and once a week they run with the newest one.

## 0.4.1

- Installing by an AI assistant: [AGENTS.md](AGENTS.md).
- `surfsense search` puts real words first. Letters inside a longer word come last and say so.
- `check` says when a link would save a whole playlist, and how to save only a part.
- `--write FILE` saves an answer without breaking Hindi letters in Windows PowerShell.
- The top of SurfSense is written `"."`, because Git Bash turns `/` into a folder of the computer.
- Saving progress no longer fails when another window looks at that moment, and uninstalling leaves nothing after a crash.

## 0.4.0

- Makes workspaces in SurfSense, moves and renames whole folders, and does many changes at once from a plan that is checked first.
- The pause between videos also holds from one command to the next.

## 0.3.0

- Finds links in any text and says which ones are broken.
- Files saved videos in folders, remembers folders by a name, and adds, moves, searches and reads in SurfSense.
- `yt2md guide`: instructions for AI assistants.

## 0.2.0

- Asks YouTube for much less, with yt-dlp's own pauses, and waits after every refusal.
- No comments any more, and no overview file.

## 0.1.0

- The first version: a playlist as Markdown files, on Windows, Linux and macOS.
