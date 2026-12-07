# Drive is the inbox, ProPresenter reads a local copy (0.9.0)

Date: 4 Dec 2026 · Status: built in 0.9.0 (8 Dec 2026); "As built" below records where it differs · Replaces the drop folders of 10 Nov
([2026-11-10-drop-folders-design.md](2026-11-10-drop-folders-design.md)).

## Why

A review of 0.8.0 on the production PC (3 Dec 2026), with tests on ProPresenter 21.3.1 (1 Dec), found:
- **What the test showed:** renaming a file in place keeps ProPresenter's media item, and a playlist entry follows it. Copying to a new name and deleting the original breaks playlist entries ("?").
- **Moving named files out of a drop folder breaks the office's view.** A file dropped in `Sunday Sync\PREACH` was renamed, then moved out of Drive, so it vanished from the office's folder. A move to another drive is a copy and delete (`renamer._move_across`).

Fynn's call (3 Dec): even a small chance of a rename upsetting ProPresenter is too much. ProPresenter should read a local folder that only Smart Explorer writes to, kept in step with the Drive folder the office uses. The aim is that it's as bulletproof as possible.

## The rules

1. **The office sees in Google Drive exactly what ProPresenter loads,** names included.
2. **Only Smart Explorer writes to the folders ProPresenter reads.** They live outside Google Drive.
3. **Nothing ProPresenter reads is deleted, replaced, renamed or remade during a service.** New files may still arrive.
4. **A missing slide is worse than a badly named one.**

## The PC's week

- The production PC is off Monday to Thursday.
- It's on Friday from about 5pm, for youth (6–9pm).
- It's on Sunday from about 8am, for the service (9:20am–3pm).
- The playlists are built in Runsheet Pilot on Friday or Sunday morning, after the sync.

So start-up is the main event. When the PC turns on, Google Drive brings in a week of changes at once, and Smart Explorer has about an hour to finish before the service. Youth folders work the same way as Sunday's: they're simply more folders.

**Service times** default to Sunday 9:20am–3pm and Friday 6–9pm, pre-filled when the first folder is added. They apply to every folder.

## How a folder works

Every Drive folder Smart Explorer looks after has a **local copy**, and ProPresenter's smart playlist links that copy, never the Drive folder. Each folder does one of three things:

| Folder | In Drive | In the local copy |
|---|---|---|
| **Slides** (Announcements, Preach) | New files are named in place | The named files |
| **As is** (ServiceCountdown) | Nothing changes | Every file, as named |
| **Loop** (PreServiceLoop, EndServiceLoop) | Nothing changes | One video made from the folder (unchanged from 0.8.0) |

The "As is" type replaces the review's idea of a "Linked as is" row on the map: ProPresenter never links Drive directly.

**The local copy's location:**
- Smart Explorer makes it: `Documents\ProPresenter\Smart Explorer\<folder name>`. The map shows it with "Link this folder in ProPresenter".
- It can be changed, but never to a folder inside Google Drive (checked on Save). If it were in Drive, Drive would upload the copies and the office would see everything twice.

### What reaches the local copy

| The office… | Smart Explorer… | During a service |
|---|---|---|
| adds a file | names it in Drive if it isn't named "Category - Title" yet, then copies it across | Yes |
| adds a file that can't be named in 30 min (no internet, no credit) | copies it across with the office's name, flags it, and never renames it afterwards | Yes |
| deletes a file | removes the copy (see the guards) | Waits |
| replaces a file (same name, new content) | updates the copy (how: rig test 1) | Waits |
| renames a file | renames the copy (safe in the 1 Dec test) | Waits |

- **Naming:** a file is named once, in Drive, with a true rename (`os.rename`), so Drive keeps one file. The local copy only ever gets the final name.
- **Office names:** files already named "Category - Title" (e.g. `Announcement - Young Adults Service.png`) are left as the office named them and skip the AI.
- **Copying:** a file is copied to `<name>.part` first (ProPresenter ignores it), then renamed to its name within the local folder, so ProPresenter never sees half a file.
- **Files there when a folder is added** are copied across as they are, not named, as today.

### Guards on removing

Removing is the dangerous direction: one day Drive will show an empty folder while it restarts or signs out.
- **Drive not running, or the folder missing or unreadable:** nothing is removed.
- **The Drive folder is completely empty:** nothing is removed. The screen says "The Drive folder is empty. ProPresenter still has 6 screens." and offers **Clear them**, for when the office meant it.
- **Only files Smart Explorer copied there** are ever removed. It keeps a record.
- **Removed copies go to `…\Smart Explorer\Removed\<date>`,** outside ProPresenter's view, and are deleted after 30 days.
- **Never during a service.**

The office deleting last week's slides is normal and isn't held back. An earlier idea, holding when "more than a few files vanish at once", was dropped: it would have gone off every Friday.

## Start-up

1. **Google Drive is catching up.** Drive gives no "finished syncing" signal, so Smart Explorer waits until Drive is running and its folders have been quiet for 3 minutes (up to a limit). The screen says this until then, never Ready.
2. **The sync, in this order:** name new files, copy, remove, update and rename, then remake loops whose folders changed. Anything a service holds waits for it to end or for the next start-up.
3. **The pre-service check** (below).
4. **If anything changed since the PC was last on,** a notification and a banner: "Since Friday: 1 new screen, 1 removed. If you've already built the playlist in Runsheet Pilot, update it."

## The start screen

This replaces the Sunday check's week logic and the *Changes every week* tick, which are both removed.

- **Headline:** Google Drive is catching up / Working on it / Ready / A problem to fix.
- **One line per folder:** an icon, the folder's name and a pill, e.g. In sync, Naming 1, Copying 2, Waits for the service, Drive folder empty, Folder missing, Loop up to date, Making video.
- **What changed, by day, for the last 7 days.** These are the final names, so they match ProPresenter and can be checked against the run sheet:

  > **Sunday 8:04am** · New: Announcement - Summit Registration
  > **Friday 5:10pm** · New: Giving - Christmas Offering · Removed: Announcement - Easter Services · Updated: Preach - Title

  A folder with no changes says nothing. If the office forgets this week's preach slides, the operator spots it against the run sheet; no warning is guessed.
- The sentences stay under **Details**, as in 0.8.0.

## The pre-service check

It's read-only. It runs after the start-up sync, and again on **Check now**. The result is one ✅/❌ list on the start screen, plus a notification if anything is ❌.

- ✅ Google Drive is running and signed in.
- ✅ Every folder is in sync: the same files in Drive and in the local copy, nothing waiting to be named, nothing on hold. Names that were copied unnamed are listed.
- ✅ Every local copy is linked by a ProPresenter smart playlist, and that playlist holds the same files. This uses ProPresenter's API on `localhost:59607`, which can lag minutes behind a new file (ProPresenter-CLI `PROPRESENTER.md`), so a recent file counts as pending, not missing.
- ✅ No item in any ProPresenter playlist points at a file that isn't there (the "?").
- ✅ Each loop video is newer than the last change in its folder.
- ✅ OpenRouter credit and this month's limit have room.

When ProPresenter isn't open, its two lines say "ProPresenter isn't open", not ❌.

## Other changes from the review

- **Start with Windows** comes on when watching is turned on, and the confirmation says so.
- **The folder picker** opens in Google Drive.
- **The OpenRouter key** moves to Windows Credential Manager or the macOS Keychain (`keyring`), and falls back to the config file where neither works.
- **A watched folder that disappears** sends a notification once.
- **A watcher that keeps failing** restarts itself once, then stops and notifies. This replaces "stop after 2 minutes", because Smart Explorer is now the only way new slides reach ProPresenter.

## Moving from 0.8.0

- **A folder with a drop folder** (`move_to`) becomes a Slides folder with a new local copy. The old `move_to` folder isn't used again.
- **Files already moved there** are listed once on the map, so a tech can decide what to do with them. Nothing moves them back.
- `weekly` is dropped from saved folders.
- **ProPresenter's smart playlists must be re-pointed** at the new local copies, which the map shows.

## Who needs to know what

- **The office:** "Put this week's screens in the folders by Thursday night and delete last week's. To change a screen, add the new one and delete the old one. Your files get their proper names on Friday evening, when the church PC is on."
- **The volunteer:** "Turn on the PC first. Wait for Smart Explorer's green tick before building the playlist in Runsheet Pilot."
- **A tech, once:** add the folders, then link each local copy in ProPresenter.

## As built (0.9.0)

Where the build differs from the design above, or settles what it left open:

- **The local copy's default location** is `~/ProPresenter Media/<folder name>`, the home folder itself rather than Documents, because Windows may move Documents into OneDrive. Save refuses a local copy inside Google Drive, OneDrive, Dropbox or iCloud, inside a watched folder, or shared with another folder.
- **The "As is" type** is a folder with **Name new files** unticked on the map.
- **Removed copies** go to `~/.smart-explorer/removed/<date>/<folder>`, outside anything ProPresenter links, and are deleted after 30 days.
- **Files already in Drive when a local copy is set up** (the first fill) are copied as they are and aren't listed as news, so upgrade day doesn't flood "What changed" or the "Since Friday" note.
- **Naming that fails** is tried again after 5 and 15 minutes (two paid tries per start-up), then the file passes through unnamed at 30 minutes.
- **Start-up:** caught up once the folders have been quiet for 3 minutes after the start-up wait, or after 20 minutes whatever happens. The "Since Friday" note and the pre-service check then wait up to 10 minutes for every folder to be in step, and the check waits for a loop video being made.
- **The pre-service check** runs again by itself, without a notification, at most once a minute when a folder or loop changes, so it never shows a stale list. With a slides folder and no OpenRouter key it is ❌ before any file waits.
- **ProPresenter's port** isn't fixed (`59607` above was one PC's). Smart Explorer finds it by itself, asking in turn: the port typed in *Settings → Folders → ProPresenter's port*, the one that answered last time, ProPresenter's preferences file, then every port the running ProPresenter listens on (`tasklist` and `netstat` on Windows, `pgrep -x` and `lsof` on a Mac). Only a port where `GET /version` answers as ProPresenter counts. When nothing answers it says whether ProPresenter is closed or open with its network off.
- **The OpenRouter key** moves to Windows Credential Manager only. A Mac keeps it in the config file: an app that isn't signed would ask for the Keychain password after every update.
- **The start screen** fills the window with the check; **Rename a folder** is a button next to Settings.

## Rig tests before release

Run on the production PC with ProPresenter open and a test smart playlist, outside service times. The step-by-step sheet, written for Claude on that PC, is `docs/rig-test-0.9.md`: it updates to 0.9.0 through **Update now**, re-points the smart playlists, then runs `Smart Explorer --copy-test new|overwrite|swap|look`, which writes the test screens with the very code that writes the copies.
1. **Updating a file:** does the playlist entry keep working if (a) the file's contents are overwritten in place, or (b) a new file is swapped in under the same name (`.part` plus `os.replace`)? 0.9.0 uses (b), as loop videos do. If only (a) works, `mirror._put` changes to it.
2. **`.part` to its name:** does a file copied as `.part` and renamed show up as a normal new item? Expected to, like a new file.
3. **Finding ProPresenter:** does it find the port by itself on Windows? The preferences-file lookup has never been checked there; the listening-ports lookup is the fallback.

## Testing

Fake Drive and local folders, and a fake clock:
- start-up catching up;
- service-time holds;
- every remove guard;
- the empty-folder hold;
- naming, then copying;
- the 30-minute pass-through;
- updates and renames;
- the change list by day;
- moving from 0.8.0;
- the pre-service check against a fake ProPresenter API;
- finding ProPresenter's port from faked `tasklist`, `netstat`, `pgrep` and `lsof` output.

CI smoke tests as before, plus `scripts/smoke_copy_test.py` on the built Windows and Mac apps.
