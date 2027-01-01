# What is new in yt2md

Get the newest version with `yt2md update`. How everything works: [README](README.md).

## 0.7.1

- **English captions that are only a translation are not saved without asking,** whether a person wrote them for a speaker of another language or they belong to a dubbed
  voice. Such a video is named (`other_speaker`), and your assistant asks you. To take them all the same: `--spoken any`, or `yt2md remember spoken any` for always.
  Version 0.7.0 saved them, and only noted which language is spoken. YouTube's machine translations were never taken, and are not now.
- Whoever names another language, as with `--lang hi`, gets the captions in it, whoever speaks.
- A video that has no English captions at all always says so (`other_language`), also when another language is spoken.

## 0.7.0

**Languages.** yt2md now knows two things about a video: which language is spoken in it, and which captions it has.

- **English, unless you say otherwise.** Until now it took the language that was spoken, and of some dubbed videos the first one in the alphabet, such as Arabic.
  `--lang hi` or `--lang any` (whatever is spoken) for one command, `yt2md remember lang hi` from then on.
- **Never silently another language.** A video without captions in the wanted one is not saved, but named, with the language that is there (`other_language`).
- **Only videos in which English is spoken:** `--spoken en`, or `yt2md remember spoken en`. Then a Hindi speaker with English captions is left out, and named
  (`other_speaker`). YouTube is not asked anything more for this.
- Every file, and the output, says which language is spoken, when YouTube knows it.
- Videos that are saved already stay as they are.

**When it breaks off** in the middle of a command with many links, because YouTube refuses or the power goes, the rest waits in line, and `yt2md resume` goes on
with all of them. Until now the links that it had not begun were forgotten. `yt2md forget line` drops what is still in line.

**For assistants**

- What to ask the person before saving, what never to ask, and when to come back to them. SurfSense only has to be opened when something is put into it.
- Another way to install, for an app that does not allow `irm ... | iex`.
- Saving many links only names those that are left out, and no longer all of them.

## 0.6.1

- `--dry-run` really saves nothing. When links from an earlier, interrupted run were still in line, it went on with those.
- The computer also stays awake while yt2md waits for YouTube before it can look up a playlist. Until now only while videos were being saved.
- Links that had joined a running yt2md and could not be saved at all, such as a private playlist: `status` tells them for a day, as `not_done`, with the reason.
  Until now only the running one had said so, where nobody may have looked.
- How to go back to an earlier version is in the README.

## 0.6.0

**One visit to YouTube, however many commands.** Until now every command was a new visitor, link checks were yet another one, and after a refusal yt2md
came back as somebody new. Now yt-dlp does its work as when you give it everything at once:

- The next command is the **same guest** as the last one, as with a browser. No account, no sign-in. The note for it is in yt2md's own folder.
- **Links given while others are being saved join them.** A second command ends at once with `joined`, and the running one does its links next. Until now it was
  sent away as `busy`.
- Links are **checked once**, slowly, by yt-dlp too, and not at all while YouTube is left alone. Saving right after a check asks nothing again.
- yt-dlp gets back **all it has said** about how to fetch the captions, not only their address.

**Refusals**

- The waits **count on**: 10 minutes, then 30, then an hour, also when a video was saved in between, and also in the next command. Ten good videos in a row, and
  all is forgiven.
- As long as videos get through, it goes on and does not give up.
- A playlist that is refused while it is looked up is waited for, too.

**Small things**

- `status` says when it waits for the internet, names the playlist that was worked on last, and says how many links are waiting in line.
- A move that failed leaves no empty folder behind.
- For assistants: on Windows, look for a private copy of the folder *before* installing. The guide explains a lost connection, and two peculiarities of PowerShell.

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
