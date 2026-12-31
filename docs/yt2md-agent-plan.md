# yt2md 0.3: made for an AI harness, and for SurfSense

Status: **built.** Version 0.4 added making workspaces, moving and renaming whole folders, and pauses that hold from one run to the next. Where this
plan differs from the [README](../README.md), the README is right. Windows first, Linux too. Mac is no longer tested. The manual is the [README](../README.md);
`yt2md guide` prints the short version an AI needs.

## What an AI should be able to do with it

1. Take any text a person pasted, find the links in it, and say which ones work.
2. Save them, into folders and folders in folders that it names itself.
3. See what SurfSense already holds: its workspaces, its folders, its sources, and what is in them.
4. Put files into SurfSense's folders, new or old, and move sources that are in the wrong place.
5. Never ask twice where things are, and always know what is going on.

## How an outside tool may reach SurfSense's Sources

Read in the code of SurfSense 2.4.0.

| Way | What it is | Used for |
|---|---|---|
| **Its local service** | While SurfSense is open it answers on this computer only. The port changes with every start, and is written to the file `api-url` in the data folder, "for tools outside the app". It lists, makes and moves folders, takes files, and moves sources | **Everything that changes something** |
| **`surfsense.db`** | The database: every workspace, folder and source, with its text. Opened read-only, it also works while SurfSense is closed | **Looking and searching** |
| `data\workspaces\N\agent\threads\T\sources\Library` | Copies of the sources **ticked for one agent chat**, made when a message is sent. SurfSense deletes anything else that appears there | Read only when the database cannot be read |
| `data\workspaces\N\agent\text` | The same texts, one file for each version, shared by the chats | The same |
| `data\workspaces\N\documents\ID` | The uploaded file itself | Shown as the source's path |

So files are **never** put into SurfSense's folders on the disk: they would not show up in the panel, and some would be
deleted. If SurfSense is closed, yt2md says so, and adding is one command later.

Its rules, which yt2md follows: folders go 8 levels deep; two folders side by side cannot differ only in capitals; the same file
is not added twice to one folder.

## Commands

| Command | Does |
|---|---|
| `check TEXT` | Finds the links in any text, and asks YouTube's preview service whether each one works |
| `"LINK" --folder "A/B"` | Saves into folders of that name |
| `"LINK" --surfsense "A/B"` | Saves, then puts the files into that folder in SurfSense |
| `files`, `move`, `organize` | Lists saved files, files them in folders, does many at once from a plan |
| `remember`, `forget` | Names for folders, so nobody has to point to them again |
| `surfsense` | What was found, whether it is open, its workspaces |
| `surfsense find` | How to find the data folder |
| `surfsense tree`, `search`, `read` | Look into Sources |
| `surfsense mkdir`, `add`, `move`, `organize` | Change Sources |
| `guide` | The instructions for an AI |

## Feedback

- `--json` for every command. Each answer says what to do `next`, as commands that can be run as they are.
- While a run works: how many are done, how many are left, how long it takes. While it waits, a sign of life every minute.
- `yt2md status`, from another window or by the AI itself, tells what a running yt2md is doing right now.
- Every error has a `kind` that does not change, and a sentence for people.

## Safety

- The address in `api-url` is used only when it is this computer. Nothing is sent anywhere else.
- Nothing is ever deleted, not in SurfSense and not among the saved files.
- A file that SurfSense already holds in another folder is not added a second time. yt2md says where it is.
- A plan is checked completely before its first step.
