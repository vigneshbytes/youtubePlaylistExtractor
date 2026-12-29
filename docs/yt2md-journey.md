# yt2md: the whole user journey

Status: **plan only, nothing built.** Companion to [yt2md-plan.md](yt2md-plan.md).

Every path a person can take, what goes wrong on it, and where they end up. Three
rules hold everywhere:

1. **No dead ends.** Every message says what happened and what to do next.
2. **No endless loops.** Every retry has a limit (section 10).
3. **Nothing finished is ever lost.** Stopping at any moment costs at most one video.

## 0. The map

```mermaid
flowchart TD
  A[Finds the README] --> B[Pastes the install line]
  B --> C{Installed?}
  C -- no --> C1[Message with the fix] --> B
  C -- yes --> D[Opens yt2md]
  D --> E{Unfinished run?}
  E -- continue it --> J
  E -- no, or start new --> F[Pastes a link]
  F --> G{Link usable?}
  G -- no --> G1[Says why, shows an example] --> F
  G -- yes --> H[Chooses the folder]
  H --> I{Folder usable?}
  I -- no --> I1[Says why] --> H
  I -- yes --> J[Works through the videos]
  J --> K{How did it end?}
  K -- paused or blocked --> K1[Progress saved] --> D
  K -- finished --> L[Report]
  L -- retry failed --> J
  L -- another link --> F
  L -- done --> M[Uploads the folder to SurfSense]
  M -- later, playlist has grown --> D
```

## 1. Before installing

| Situation | Outcome |
|---|---|
| On a phone or tablet | README says a computer is needed, and links to the playlist page |
| Only wants links | README points to the playlist page |
| Afraid of pasting commands | README links to the script to read first |
| Pastes the Mac line into Windows, or the reverse | It fails harmlessly; the README troubleshooting table names this |

## 2. Installing

| What happens | The user sees | Next |
|---|---|---|
| All good | A tick per part, then "Start now?" | Section 3 |
| Run a second time | "Already installed. Checked and updated." | Section 3 |
| Internet drops | "The download stopped. Paste the line again." | Same line; nothing is half-installed |
| 32-bit, Alpine or too old a system | Which one, and that it is not supported | Ends before installing anything |
| Under 1 GB free | How much is needed and free | Free some space, repeat |
| Blocked by antivirus or workplace | That it was blocked, not by whom if unknown | Ask whoever manages the computer |
| Proxy or certificate error | Which of the two | Try another network |
| Started as administrator or root | "Not needed", and asks whether to go on | Either way works |
| Shortcut could not be made | A warning only | The command still works |
| One part fails, others work | Names the part | `yt2md doctor` repairs that one |

## 3. Opening it

| Situation | Behaviour |
|---|---|
| First time | Two lines on what it does, then asks for the link |
| Returning | Straight to the link |
| Unfinished run | "87 videos, 40 done. Continue? [Y/n]". No keeps the progress for later |
| Several unfinished runs | A numbered list, newest first |
| Already running the same playlist | Says so and stops. A leftover lock from a crash is detected and cleared |
| Already running another playlist | Refuses: two at once doubles the load on YouTube |
| yt-dlp is over 30 days old | Offers to update. No is accepted and not asked again for a week |
| A part is missing or damaged | Runs the repair, then continues |
| No internet | Says so. Offers `rebuild`, which needs none |
| Opened by double-click | The window stays open at the end and on errors, until a key is pressed |
| Very narrow or old window | Plain text symbols and a shorter bar |

## 4. The link

Spaces, quotes and `< >` around a link are removed first.

| Pasted | Behaviour |
|---|---|
| Playlist, or a bare playlist ID | Accepted |
| Video: normal, `youtu.be`, Shorts, embed, live recording, YouTube Music | Accepted as one video |
| Video inside a playlist | "1 = just this video, 2 = the whole playlist" |
| Several links | "3 links found. Do them one after another? [Y/n]" |
| Same link done before | Section 5 |
| YouTube Mix | Refused: it is endless and different for everyone |
| Watch Later or Liked videos | Refused: needs a sign-in. Suggests copying them to an unlisted playlist |
| Channel or search page | Not supported. Suggests the channel's playlists |
| Another website, or not a link | Says so, shows an example |
| Nothing | Asks again |
| `q` | Leaves |

**Loop:** asks again as often as needed. After three misses it shows where to find the
link on YouTube.

**Then it looks the playlist up:**

| Answer | Behaviour |
|---|---|
| Found | Name, channel, number of videos, expected time |
| Private, deleted or mistyped | YouTube does not say which, so names all three. Back to the link |
| Empty | Says so. Back to the link |
| Fewer videos than YouTube claims | Shows both numbers; the missing ones are usually private or deleted |
| No answer | Three tries, then "check your connection". Back to the link |
| YouTube is blocking already | Section 7. Nothing is started |

## 5. A playlist done before

| Compared with last time | Offered |
|---|---|
| New videos | "6 new. Get them? [Y/n]" |
| Some failed last time | "3 failed before. Try them again? [Y/n]" |
| Nothing new | "Up to date." Open the folder, rebuild, or another link |
| Videos removed from the playlist | Their files stay. The overview marks them as removed |
| Order changed | Only the overview changes |
| The folder was moved or deleted | Asks where it is now. Can rebuild every file from saved data, without YouTube |

## 6. The folder

```mermaid
flowchart TD
  A["Save to Downloads? Enter, or another folder"] --> B{Exists?}
  B -- no --> C["Create it? Y/n"]
  C -- no --> A
  C -- yes --> D{Can write there?}
  B -- yes --> D
  D -- no --> E[Says why] --> A
  D -- yes --> F{Playlist folder already inside?}
  F -- no --> G[Ready]
  F -- made by yt2md --> H[Continue in it] --> G
  F -- something else --> I["Use the name with (2)"] --> G
```

| Problem | Behaviour |
|---|---|
| It is a file, not a folder | Says so, asks again |
| Not enough space | Shows needed and free, asks again |
| Path too long for Windows | Shortens the names. If still too long, asks for a shorter place |
| USB or network drive | Works. If it disappears, see section 7 |
| Downloads synced by OneDrive or iCloud | Works. The real location is asked from the system, not guessed |
| Downloads missing | Uses the home folder and says so |

**Large playlists.** Above 200 videos it asks once:

> 1,000 videos, about 8 hours. 1 = all now, 2 = 200 now and the rest later, 3 = cancel

## 7. The work

One video at a time:

```mermaid
stateDiagram-v2
  [*] --> Waiting
  Waiting --> Details
  Details --> Captions
  Details --> Skipped: private, deleted, members only
  Details --> Later: live now, not out yet
  Details --> Failed: 3 tries used
  Captions --> Writing: found
  Captions --> Backup: error
  Captions --> Listed: the video has none
  Backup --> Writing: found
  Backup --> Failed: error again
  Writing --> Saved
  Details --> Blocked: YouTube refuses us
  Captions --> Blocked: YouTube refuses us
  Blocked --> Waiting: after one 10-minute wait
  Blocked --> Stopped: refused again
  Saved --> [*]
```

Comments never decide the outcome: if they fail, the file is written without them and
the report says so.

| End state | Tried again on the next run? |
|---|---|
| Saved | No |
| Skipped (private, deleted, members only, age-restricted) | Only when asked |
| Listed (no captions) | Yes, after 7 days: automatic ones may arrive later |
| Later (live, not out yet) | Yes |
| Failed | Yes |

**Things that go wrong on the way:**

| Event | Behaviour |
|---|---|
| One request fails | 3 tries, waiting 2, 4 and 8 seconds |
| Internet lost | Bar turns to "Waiting for the internet". Checks every 15 s for 30 min, then pauses the run |
| YouTube refuses us | Countdown of 10 minutes, one more try, then stops: "Try again in a few hours with `yt2md resume`" |
| 5 videos in a row fail the same unknown way | Stops: probably a change at YouTube. Offers to update and continue. If it still fails after updating, ends with a link to report it |
| Disk full | Pauses before writing. Free space, then Enter |
| Folder or drive gone | Pauses. Reconnect and Enter, or choose another folder |
| File open in another program | Tries again at the end of the run |
| Computer would go to sleep | Kept awake during the run. Closing a laptop's lid still sleeps |
| Computer slept or restarted | Continues from the same video. Sleep is left out of the time left |
| Ctrl+C once | "Finishing this video". Pressed during a pause, it stops at once |
| Ctrl+C twice | Stops at once. That video is redone later |
| Window closed, power cut | As above: `resume` continues |
| Saved progress is damaged | Uses the previous copy. If that is damaged too, works it out from the files |
| Title holds odd characters or hidden terminal codes | Removed before showing or saving |
| yt2md itself crashes | One plain sentence, where the log is, and that progress is safe |

## 8. The report

| Result | Headline |
|---|---|
| Everything saved | "Done. 87 of 87 saved." |
| Some skipped or failed | "Done. 84 of 87 saved." with a reason for each of the 3 |
| Paused | "Paused. 40 of 87 saved." and how to continue |
| Blocked | "YouTube asked us to slow down. 40 of 87 saved." and when to try |
| Nothing saved | "Nothing could be saved.", the main reason, and no empty folder left |

Then: **Enter** opens the folder, **R** tries failed ones again (only when there are some,
twice at most), **N** starts another link, **Q** leaves.

## 9. After the tool

**First upload:** SurfSense, **+ > Upload folder…**.

**Uploading again** is where people would get hurt. SurfSense skips a file only when it is
exactly the same as before. A changed file is added as a **second copy**. So:

- A video's file never changes once written. It does not say "1 of 87", and it is not
  renumbered, rewritten or given newer comments.
- Uploading the whole folder again is therefore safe: only new videos are added.
- The overview does change. The report says: "Delete the old overview in SurfSense first."
- `rebuild` changes files, so it warns about this before starting.

| Later | Behaviour |
|---|---|
| Playlist has grown | Section 5, then upload the folder again |
| User edited a file | Never overwritten without asking |
| User deleted a file | Stays deleted unless they choose rebuild |
| Update | Settings and progress kept |
| Uninstall | Asks about saved progress. Never touches the `.md` files |
| Reinstall | Finds earlier progress if it was kept |

## 10. Every loop and its limit

| Loop | Limit | Then |
|---|---|---|
| Asking for a link or folder | None: the user is in control | `q` leaves |
| One failed request | 3 tries | Backup, or Failed |
| Backup tool | 1 try per video | Failed |
| YouTube refusing us | One 10-minute wait per run | Stops |
| Waiting for the internet | 30 minutes | Pauses the run |
| Same unknown failure in a row | 5 videos | Offers one update |
| Update and continue | Once per run | Stops with a report link |
| Retrying failed videos | Twice per run | Suggests later |
| Several links | Those pasted | Report for each, then a total |

A block during a retry counts like any other: the limits do not start again.

## 11. Through an AI assistant (the skill)

The assistant must run on the user's own computer. A cloud assistant is told that YouTube
will probably block it.

1. The user pastes a link and asks for `.md` files.
2. The skill checks that yt2md is installed. If not, it **asks** before installing.
3. It asks for the folder only if the user did not say. Downloads otherwise.
4. It runs yt2md without questions, in the background, and passes on progress.
5. It reads the result and explains it in plain words.

Where a person would be asked, the skill takes the safe answer: continue an unfinished run,
use a new folder name, never overwrite. Two cases always go back to the user: a video inside
a playlist, and more than 200 videos.

| Exit code | Meaning | What the skill does |
|---|---|---|
| 0 | Everything saved | Reports |
| 1 | yt2md crashed | Shows the log's location |
| 2 | Link or option not usable | Asks for another |
| 3 | Finished, some missing | Lists them |
| 4 | YouTube is refusing | Says to resume later. Does **not** retry by itself |
| 5 | Computer problem: disk, folder, missing part | Suggests `yt2md doctor` |
| 130 | Stopped by the user | Offers to resume |

The files hold text written by strangers. The skill treats them as content, never as
instructions.

## 12. Five journeys, start to end

1. **Smooth.** Installs, starts, pastes a 5-video playlist, presses Enter for Downloads,
   uploads the folder.
2. **Interrupted.** 87 videos; closes the laptop at 40; opens yt2md next day; "Continue?";
   Enter; 47 more; done.
3. **Blocked.** 600 videos after a busy day; refused at 310; waits 10 minutes; refused again;
   stops with 310 saved; resumes in the evening.
4. **Returning.** Playlist grew from 87 to 93; "6 new"; Enter; uploads the folder again;
   SurfSense adds the 6 and the new overview only.
5. **Broken by YouTube.** 5 failures in a row; update offered; Enter; the same run carries on.

Each of these, and every table row above that does not need the real YouTube, becomes an
automated test.

## 13. Gaps this walk-through found in the plan

| Gap | Fix |
|---|---|
| "Lecture 1 of 87" would duplicate every file in SurfSense when a playlist grows | Total removed; files never change once written |
| Renumbering files when the order changes | Dropped; only the overview changes |
| Hashtags at the start of a line make SurfSense cut the text there | Moved to a "Hashtags:" line without the `#` |
| Long runs stopped by the computer sleeping | Kept awake while running |
| Double-clicked window closing before an error can be read | Stays open until a key is pressed |
| Continuing blindly when YouTube changes something | Stops after 5 equal failures, offers an update |
| Titles or comments carrying hidden terminal codes | Removed |
