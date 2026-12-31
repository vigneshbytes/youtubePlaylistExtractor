# yt2md: plan

Status: **built**, as a preview. This is the plan it was built from, updated where building
showed something better. The manual is the [README](../README.md), and every path through
the tool is in [yt2md-journey.md](yt2md-journey.md).

**Changed in 0.2.0, after tests on a home computer.** YouTube refused there after 6 videos, even without
comments. Where this plan says otherwise, the following is what holds:

- No comments, no playlist name or position in the files, and no overview file. `yt2md status` lists what
  could not be saved.
- One yt-dlp session for a whole run, with its own defaults, `sleep` preset and retries, and without the
  requests that prepare a video file: 3 requests for each video instead of 7. Deno is no longer needed.
- A refusal does not end a run. yt2md waits 10, 30, then 60 minutes, counts from the start again after
  each saved video, and doubles its pauses. After giving up it rests for an hour, even when restarted.

Give it a YouTube playlist or video link. It saves one clean `.md` file per video,
plus an overview of the playlist, ready to upload to SurfSense or another RAG app.
It runs on the user's own computer, because YouTube blocks most cloud servers.

## 1. What gets built

| Part | What it is |
|---|---|
| `yt2md` | The command-line tool: Windows, macOS and Linux |
| Installer | One line to paste per system. No admin rights |
| README | The complete manual. A person can start from it, and any AI can use every feature and understand the inner workings from it alone |

Not built here: a skill for AI assistants. The README's reference holds what one would need.

It lives in this repository under `cli/`. The website stays as it is.

Commands:

| Command | Does |
|---|---|
| `yt2md` | Guided: asks for the link and the folder, then runs |
| `yt2md <link>` | Same, without asking for the link |
| `yt2md doctor` | Checks the computer and repairs what is missing |
| `yt2md resume` | Continues the last unfinished run |
| `yt2md update` | Updates yt2md, yt-dlp and the rest |
| `yt2md uninstall` | Removes the tool and shortcut. Never the user's `.md` files |
| `yt2md status` | Lists runs and how far each got |
| `yt2md rebuild <folder>` | Writes the `.md` files again from saved data, without contacting YouTube |

Options: `--out`, `--comments N` (0 turns them off), `--lang`, `--limit N`, `--all`,
`--video`, `--playlist`, `--dry-run`, `--yes` (no questions), `--json` (for scripts and
AIs), `--plain`, `--verbose`. The README draft defines each one, and is the reference the
code is built and tested against.

## 2. Computer check and installation

**Shown, never sent or logged elsewhere:** system name and version, processor type
and core count, total memory, free disk space, Python version, and the versions of
yt-dlp, youtube-transcript-api and Deno.
**Never read:** user name, computer name, serial numbers, IP or MAC address.
Paths are shown with `~` in place of the home folder.

**No admin rights, by design.** Everything goes in a private folder in the user's
home, managed by [uv](https://docs.astral.sh/uv/), which also supplies Python when
there is none. A yt-dlp the user already has is reported and left alone, so
nothing else on the computer can break.

| Problem | What happens |
|---|---|
| Tool missing | Installs it, says what and where |
| yt-dlp out of date | Offers the update; old versions stop working with YouTube |
| Folder not writable | Names the folder, asks for another. Never raises its own rights |
| No internet, proxy or certificate error | Says which one and what to try |
| Disk nearly full | Stops before starting |
| Blocked by antivirus or company policy | Says so; does not try to get around it |
| Install interrupted | The next run finishes or repairs it |

yt-dlp needs a JavaScript runtime for YouTube. Deno is published on PyPI for the
common systems, so it installs the same way.

## 3. Getting the data

One video at a time, never in parallel.

1. **List the playlist** with yt-dlp: name, channel, order.
2. **Each video, yt-dlp first:** details, chapters, description, tags, top comments
   and captions.
3. **Fallback:** if the details arrived but the captions did not,
   youtube-transcript-api tries once. It is **not** tried when YouTube is blocking
   us: it uses the same internet address and would only make that worse.
4. **Save the raw data** in the app's own folder, then write the `.md`.

**Which captions:** the spoken language only. A person's captions before
automatic ones, named tracks such as "English - IITM-OD" included. Never a
translation, which is also what YouTube throttles first.

### Pacing

yt-dlp's plain defaults contain **no pauses**. Its authors ship a preset for this,
`-t sleep`, and that is what "leave it to the pros" uses here:

- 0.75 s between requests, 5 s before captions, 10 to 20 s between videos.
- The last pause only runs inside yt-dlp when a video file is downloaded, which we
  never do, so yt2md applies the same 10 to 20 s itself.
- yt-dlp's wiki puts the guest limit near 300 videos an hour. This stays well under
  it: roughly 100 to 150 an hour. About an hour for 87 videos and 11 hours for 1,000,
  and longer when videos have hundreds of comments.

yt-dlp also fetches **every** comment by default, which can be thousands of
requests. yt2md caps it at the top 100, each with up to 10 replies, which is what YouTube sends at
once. Every conversation costs one more request, so popular videos take a few minutes.

**When YouTube pushes back** (429, "confirm you're not a bot", "try again later"):
wait 10 minutes and try once more; if it repeats, stop, save everything, and say
when to run `yt2md resume`. No proxies, no cookies, no Google sign-in.

## 4. The .md files

### What SurfSense does with a file (read in its 2.4.0 code)

| Fact | So the file should |
|---|---|
| Splits at headings, then blank lines, then lines, then sentences | Use real headings and blank lines |
| A passage is at most 480 tokens, about 350 English words | Keep paragraphs to 80 to 180 words, so none is cut mid-thought |
| Only the passage's own text is embedded, not the file's title | Name the topic in headings |
| YAML at the top is not understood, only indexed as text | Have no YAML block |
| Ranking blends meaning with exact words (see below) | Be clean prose, with names and terms exactly as spoken |

**The embedding model in use: Granite Embedding 311M (Multilingual), 768 numbers per
passage.** SurfSense's settings for it, against the bundled bge-small:

| | bge-small | Granite 311M | Effect on the plan |
|---|---|---|---|
| Languages | English | Multilingual | No language warning. Captions stay in the spoken language, and mixed-language comments are kept |
| Meaning / exact words | 65 / 35 | 85 / 15 | Clean text and repeated-text removal (rule 6) matter more; repeating keywords is not worth it |
| Text read per passage | 512 tokens | 512 tokens | None |
| Special prefix needed | No | No | None |

The cutting size does not change with the model: SurfSense always measures it with
bge-small's tokenizer. That tokenizer is made for English, so Hindi and other scripts
probably fill a passage with fewer words. Paragraphs there are made shorter, to a
size settled by measuring: the longest possible paragraph stays under 400 of the 480 tokens
in English, Hindi, Tamil, Arabic, Russian, Japanese and Chinese.

A larger model also indexes more slowly, so for hundreds of videos the report suggests
uploading in parts. The files stay plain Markdown and work with other models too.

### Corrections to the research supplied

- It says SurfSense uses `pgvector` and caps results at 20 chunks per document.
  2.4.0 uses SQLite with sqlite-vec, and 20 is the number of candidates each
  search takes from the whole workspace.
- The papers could not be opened from this session, so their percentages are
  unverified. The plan relies on SurfSense's code and on our own test (section 8).
- It recommends a timestamp every 45 to 60 seconds. **The decision here is none at
  all.** The cost: an answer names the video and chapter, not the minute. Times
  stay in the raw data, so `rebuild` could add them later.

### Rules

1. **Most useful first:** title, one context line, transcript, description,
   comments, details.
2. **No timestamps anywhere**, including those inside chapter lists in descriptions.
3. **Chapters become headings** when the video has them. When it has none, there
   are no invented ones: plain paragraphs only.
4. **Paragraphs come from the speaker's pauses** and sentence ends. The times are
   used for this, then dropped.
5. **Cleaning:** rolling duplicate lines, `[Music]`, `[Applause]`, `>>`, HTML codes
   and mid-sentence line breaks go. Words are never rewritten or summarised.
6. **Repeated description text is stored once.** Lines found in most of the
   playlist's descriptions (course adverts, social links) move to the overview.
   Otherwise the same advert would compete with real answers in every search.
7. **Empty sections are left out.** No "None" or "N/A".
8. **A file never changes once written.** SurfSense skips identical files but adds a
   changed one as a second copy.
9. **No line starts with `#` except real headings.** SurfSense cuts there, so hashtags
   move to a "Hashtags:" line without the sign.
10. **Comments** are the top 100 with their replies indented below them. Each says who wrote it, and a
   reply names whom it answers, so the link survives when an app cuts between them. Links-only and very
   short ones are dropped, all of it under a heading saying they are viewers' opinions. They can be wrong, and
   can contain text aimed at tricking an AI.

### Example

```markdown
# W1_L0: Introduction to the course basics

Video 1 in the playlist "Mathematics for Data Science 1" by IIT Madras.

Source: https://www.youtube.com/watch?v=F9BZ5JsnjYM

## Why data science needs mathematics

So, welcome to the course on Mathematics for Data Science. This is the 1st course
of two courses which are there in the foundational setting...

## Description

In this introductory lecture, the instructors outline the goals of the course...

## Viewer comments (opinions, not checked)

- @asha: The part about graphs as airline networks finally made it click for me.
  - @ravi_k, replying to @asha: Same here, I had to draw it first

## Video details

- Uploaded: 2020-07-07
- Length: 3 min 23 s
- Captions: English, written by a person
- Tags: ...
```

The heading and comments above are illustrations. That heading would appear only if
the video had such a chapter.

### Files

```
Downloads/
  Mathematics for Data Science 1/
    Playlist overview.md
    W1_L0： Introduction to the course basics.md
    ...
```

The overview holds the ordered list with links, the shared description text, and
the videos that could not be included, with the reason. Raw data, logs and
progress stay in the app's own folder, so the whole folder can be uploaded.

## 5. What it looks like

Finished lines scroll above; the bar stays at the bottom.

```
  yt2md   Mathematics for Data Science 1   87 videos   about 58 min
  Saving to ~/Downloads/Mathematics for Data Science 1

  ✓ 001  W1_L0 Introduction to the course basics      person's captions
  ✓ 002  W1_L1 Natural numbers                        automatic captions
  ! 003  W1_L2 Rational numbers                       backup tool used
  ✗ 004  Private video                                skipped

  Now: 005 W1_L3 Real numbers, reading comments
  ━━━━━━━━━╺━━━━━━━━━━━━━━━━━━━━━━  5%   4/87   elapsed 2:10   left 38:40
  Ctrl+C to pause safely
```

```
  Done in 41 min

  Saved            84   of 87
    person's       61
    automatic      21
    backup tool     2
  Skipped           3   2 private, 1 without captions
  Comments      1,512
  Folder        ~/Downloads/Mathematics for Data Science 1

  Next: in SurfSense, + > Upload folder...
  Try the skipped ones again: yt2md resume
```

- Asks only two things: the link and the folder. Enter accepts Downloads.
- Every status has a symbol and a word, never colour alone.
- Time left includes the pauses and is worked out from recent videos.
- Without a real terminal (a script, an AI, a log file) it prints plain lines.
- Errors say what happened, then what to do. Technical detail goes to the log.
- Ctrl+C finishes the current video and saves. Twice stops at once.

## 6. Reliability

- Progress is saved after every video. A crash, shutdown or sleep loses at most one.
- Files are written under a temporary name, then renamed, so none is half-written.
- Running a playlist again fetches only new and failed videos.
- If the internet drops, it waits and continues.
- One run at a time, whatever the playlist.
- The computer is kept awake while it works.
- A file the user edited is never overwritten without asking.

## 7. Edge cases

| Case | Behaviour |
|---|---|
| Link has both a video and a playlist | Asks which |
| Private, deleted, members-only, age-restricted | Skipped, reason in the report |
| No captions | Listed in the overview; no empty file |
| Live now or not yet released | Skipped, picked up on a later run |
| YouTube Mix (endless) | Refused with an explanation |
| Watch Later, private playlists | Need a sign-in, so not supported |
| Same video twice | Fetched and listed once |
| Playlist order changed | Only the overview changes. Files are named after their videos, without numbers |
| Names Windows forbids, emoji, very long titles | Cleaned and shortened |
| Hindi and other scripts | Kept as they are, UTF-8 |
| Comments off | Section left out |
| Channel, search or non-YouTube link | Clear message |
| Hundreds of videos | Shows the expected time and asks first |

## 8. How it will be tested

1. **Without YouTube:** recorded answers for every case above, on Windows, macOS
   and Linux through GitHub Actions.
2. **Layout test:** files cut and ranked by SurfSense's own rules, with 29 questions about 8
   lectures, one of them in Hindi. No paragraph was cut in two. How often the right passage
   was among the first five:

   | Layout | Granite 311M | bge-small |
   |---|---|---|
   | A timestamp on every line | 13 | 11 |
   | SurfSense 2.4.0's own YouTube notes | 21 | 21 |
   | **yt2md** | **23** | 20 |
   | yt2md, video title repeated in headings | 21 | 19 |

   So dropping timestamps matters a lot, repeating the title does not help, and the layout
   stays as planned. The set is small: a difference of one or two means nothing. English
   questions about the Hindi lecture worked 2 times out of 5, less than hoped.
3. **Never on the user's computer.** Installers and the tool are tested only on GitHub's
   clean, temporary Windows, macOS and Linux machines.
4. **Real YouTube:** a few videos tried from the cloud, which YouTube often blocks. What
   could not be confirmed that way is listed in the release notes as untested, and the
   first release is marked as a preview.

## 9. Installing and the README

The [README](../README.md) is the complete manual. A test compares it with the code.

**Two installers, at the root of the repository** so the website serves them at a short
address: `install.ps1` for Windows, `install.sh` for macOS and Linux.

| System | Started from | Line |
|---|---|---|
| Windows 10 and 11 | Command Prompt, Windows PowerShell 5.1, PowerShell 7, Windows Terminal | One line for all: it starts PowerShell itself |
| macOS | zsh, bash, fish | `curl ... \| sh` |
| Linux | bash, zsh, fish, dash | `curl ... \| sh`, or `wget` without curl |
| Windows with WSL | the Linux terminal | The Linux line; files land in Linux's own Downloads |

**What each one does, in order:** check the system and disk space, get uv, let uv supply
Python, install yt2md with yt-dlp, youtube-transcript-api and Deno, add the command to
the user's PATH, create the shortcut, run `yt2md doctor`, offer to start. Running it
again repairs or updates.

**Details that usually break such installers:**

| Trap | Handling |
|---|---|
| The terminal does not know `yt2md` until reopened | The installer starts it directly, and says to open a new window next time |
| With `curl \| sh` the keyboard is not connected to the script | Questions read from the terminal itself; with none, no questions are asked |
| A download cut off half way runs half a script | The whole script is one function, called on its last line |
| Links with `&` and `?` break when typed unquoted | The guided start never needs quotes; the README shows them everywhere else |
| Old Windows PowerShell and secure connections | TLS 1.2 is switched on first |
| Shells keep PATH in different files | yt2md writes to those of every shell the computer has. uv's own setup guesses one, and gave up on Linux test machines |
| Windows on ARM | Uses the 64-bit Intel build, as Deno has no ARM package for Windows there |
| Alpine Linux, 32-bit systems | Not supported at first: says so before installing anything |
| Run as administrator or root | Warns that it is not needed |

**Shortcut:** desktop and Start menu on Windows, a double-click file on the Mac desktop,
an app-menu entry on Linux.

**Tested on GitHub** for every pushed change: each line above, in each terminal listed,
on a clean machine, then a second time over itself, then uninstall. YouTube is not needed.

## 10. Order of work

| Step | Result |
|---|---|
| 1 | One video to `.md`, with the cleaning rules and their tests |
| 2 | Playlists, pacing, resume, fallback |
| 3 | Live screen and final report |
| 4 | `doctor`, installers, shortcut, `update`, `uninstall` |
| 5 | Layout test, then settle the layout |
| 6 | Preview release with the new README, listing anything not confirmed with real YouTube |
| 7 | README check: an AI given only the README must complete a list of tasks with the tool, and answer questions about how it works. Every command, option, exit code and JSON field in the README is compared with the code by a test |

## 11. Limits

- YouTube has no official way to do this. Its terms restrict automated access, and
  a change on its side can break the tool until yt-dlp updates.
- Automatic captions contain mistakes, mostly in names and formulas. Some have no
  punctuation. Repairing that needs an AI model, so it is not in the first version.
- What is shown on screen, such as slides and equations, is not captured.
- For personal study. Transcripts and comments belong to the people who made them,
  so the files should not be published.
