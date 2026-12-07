# Smart Explorer

Renames files by what is in them, using a vision model via OpenRouter. Built for ProPresenter media (a Canva export of `1.png … 24.png` becomes `Giving - Love Offering.png`, `Sermon - Anchored Wk 3 - Hebrews 6.19.png`), and just as happy naming photos, screenshots and PDFs on disk. You review and edit every name before anything is renamed, and there is an Undo.

Reads pictures (`png jpg webp gif bmp tiff avif psd`), iPhone photos (`heic`), PDFs (first page plus its text) and videos (`mp4 mov m4v avi wmv mkv webm mpg mts 3gp`: one early frame, past any fade from black, plus the file name and length; only the first seconds are decoded, so a long or 4K video is as quick as a short one). A file it can't open (an unusual video codec, say) is still named, from its file name.

## Install

Download the latest version from the [releases page](../../releases/latest).

**Mac** (macOS 13 Ventura or later)

1. Download the `.dmg` for your Mac: `mac-apple-silicon` for Macs with an M1 or later chip, `mac-intel` for older Intel Macs (Apple menu → *About This Mac* shows which).
2. Open it and drag **Smart Explorer** onto **Applications**.
3. The first time you open it, macOS will say it can't verify the app, because it isn't signed with a paid Apple developer certificate. Click *Done*, then open *System Settings → Privacy & Security*, scroll down and click **Open Anyway** next to Smart Explorer. Or, in Terminal: `xattr -dr com.apple.quarantine "/Applications/Smart Explorer.app"`. You only do this once: updates installed from inside the app open without it.

**Windows** (10 or 11)

1. Download `SmartExplorer-…-windows-setup.exe` and run it. It installs for your user account, so no administrator password is needed.
2. If Windows shows "Windows protected your PC", click *More info → Run anyway* (the installer isn't signed with a paid certificate).
3. Start Smart Explorer from the Start menu.

## Updates

When Smart Explorer opens, it checks GitHub for a newer release. If there is one, a bar at the top offers **Update now**: the app downloads the installer for your computer, checks it matches the release (size and SHA-256), installs it and reopens. On a Mac the app must be in Applications; on Windows an install for all users asks for an administrator. *Settings → Check for updates* checks again. Run from source, the bar just links to the release (update with `git pull`). Versions before 0.4.0 can't update themselves, so install 0.4.0 by hand once.

## Get an OpenRouter key

1. Sign up at [openrouter.ai](https://openrouter.ai) and add a few dollars of credit.
2. Create a key under *Keys*.
3. In Smart Explorer click **Settings**, paste the key, *Test key*, *Save*.

On Windows the key is kept in Credential Manager (a key saved by an older version moves there the first time it is read); on a Mac, in `~/.smart-explorer/config.json`. Nothing is sent anywhere except OpenRouter.

## Choosing a model

| Model | Per file (rough) | Pick it when |
|---|---|---|
| **Claude Sonnet 5** (default) | ~0.5c | You want names you rarely need to fix. Best text reading of the three. |
| Gemini 3.8 Flash | ~0.2c | Big batches where speed matters. Price doubles on 1 Jan 2027. |
| Gemini 3.1 Flash Lite | <0.1c | Very large batches of simple files. |

Any other OpenRouter model that accepts images can be entered under *Custom…*. The app shows what each batch actually cost when it finishes.

To choose on evidence rather than benchmarks, run the same folder through several models and compare the names side by side in a report that opens in your browser. Nothing is renamed, and it asks before spending. From the project folder, after `./run.sh` has set up `.venv` (on Windows use `.venv\Scripts\python`):

```
.venv/bin/python scripts/compare_models.py ~/Desktop/Sunday-Slides
.venv/bin/python scripts/compare_models.py ~/Pictures/Camp --profile general --context "Youth camp, Sep 2026"
```

## Use

The three steps are shown above the files, and the coloured button is always the next one.

1. **Load files:** drop files or a folder onto the window, click **Choose folder**, or paste a path. Choose **ProPresenter** (slides and media for ProPresenter) or **Photos & files** (everyday files, date first) and optionally type context for this batch ("Sun 12 Oct · Anchored series wk 3 · Ps Dave"). **Keep order** puts `01 `, `02 `… in front of the names so a deck stays in sequence; it turns itself on when the files are numbered in sequence (`1.png`, `2.png`… or `Slide1`, `Slide2`…) and can be ticked or unticked at any time, even after naming.
2. **Name with AI:** suggests a name for every file and shows what the batch cost on OpenRouter. Nothing on disk changes yet.
3. **Check, then rename:** click any name to change it (Escape undoes an edit), then **Rename N files**. **Undo** puts the old names back and keeps the suggestions, so one wrong name doesn't mean naming the batch again. After renaming, **Rename more files** empties the list, the context and Keep order for the next set (files on disk are not touched); before that, the same button is **Clear**.

Settings shows what naming has cost this month and in all; *Test key* shows what has been spent on the key as a whole.

The full naming convention, with examples, is in [docs/naming-convention.md](docs/naming-convention.md). To change it for good (say, Offering instead of Giving), open *Settings → Naming prompts → View and edit*. Each style has three parts you can read and change: how to name the files, the categories, and what to look for in each file. *Show full prompt* shows exactly what the AI is sent. Edits are saved on this computer, in `~/.smart-explorer/config.json`, and *Reset to default* puts the original back. The defaults live in `conventions.py`.

Names are sanitised for Windows, capped at 100 characters, and get ` (2)`, ` (3)` on collisions. Existing files are never overwritten. Undo journals live in `~/.smart-explorer/journal/`.

A file that can't be renamed (on Windows, usually because it is open in another program such as ProPresenter) doesn't stop the others. Smart Explorer says which file and why, keeps the name it chose, and offers **Try again**, which renames it with that name without asking the AI again. Background renaming does the same by itself every minute, says so once, and the status bar has the same **Try again**.

## Background renaming (watch folders)

Smart Explorer can look after one or more Google Drive folders by itself, with no window open: made for the folders ProPresenter's smart playlists show. **Google Drive is the office's inbox; ProPresenter reads a local copy.** Each folder gets a local copy outside Google Drive (`ProPresenter Media/<name>` in your user folder, or a folder you choose, never one inside Google Drive), and ProPresenter's smart playlist links that copy, never the Drive folder. Only Smart Explorer writes to it, so Google Drive restarting, a half-downloaded file or an emptied folder never reaches ProPresenter.

Set it up on the **folders map** (**Set up folders** on the start screen, or *Settings → Folders → Open*): **+ Add a folder** in the top row for slide folders or the bottom row for loop folders (made into videos), give each folder a name (it needn't match the folder's own; a loop's name is its video's name), untick **Name new files** for a folder whose files are already named (a countdown, say: they're copied as they are), **×** takes one off (up to 10), tick *Watch these folders by itself* and **Save**. Then, once, link each local copy in ProPresenter: the map's ProPresenter column shows **Link this folder** and its path. The naming style (one for all folders), service times and a monthly AI limit for background naming (default US$5, shared) are in *Settings → Folders*. Turned on there, it starts watching straight away and keeps running after you close the window. Each folder is handled on its own: its new files are named together as one batch (never mixed with another folder's), and a folder that goes missing doesn't stop the others. Subfolders are not watched.

What reaches ProPresenter's copy:
- **A new file** is named in Google Drive with a true rename, so the office sees the same name, then copied across as `<name>.part` and renamed, so ProPresenter never sees half a file. A file already named "Category - Title" (`Announcement - Young Adults.png`) keeps its name and skips the AI. A file that can't be named within 30 minutes (no internet, no credit) is copied with the office's name, said once, and never renamed after. Files already in a folder when it is added are copied as they are, and don't count as news.
- **A file removed, changed or renamed in Drive:** the copy follows. Removed copies are set aside in `~/.smart-explorer/removed/<date>/` for 30 days, never deleted straight away, and only files Smart Explorer copied are ever removed.
- **Guards:** nothing is removed while Google Drive isn't running or a folder is missing or unreadable. A Drive folder that is completely empty removes nothing: the start screen says ProPresenter keeps its files and offers **Clear them**, for when the office meant it.
- **Service times** (default Sunday 9:20am–3pm and Friday 6–9pm): new files still arrive; removals, changes, renames and loop videos wait until it ends.
- **Start-up:** Google Drive gives no "finished" signal, so Smart Explorer waits until Drive is running and the folders have been quiet for 3 minutes (20 at most), and says "Google Drive is catching up" until then, never Ready.

Turning watching on also ticks **Start by itself when the computer starts** (untick it and Save to keep it off): Smart Explorer adds itself to the computer's start-up items, reads the entry back, and only then shows "✓ Smart Explorer is in this computer's start-up items". You don't add it yourself. **Show** opens where it is listed: the Startup folder on Windows (`Smart Explorer (background)`), *System Settings → General → Login Items → Allow in the Background* on a Mac. Only with start-up ticked does **Wait after the computer starts** apply (default 3 minutes). A watcher that keeps failing starts itself again once, then stops and says so.

When a watched folder is in Google Drive (its path has `My Drive`, `Shared drives` or `Google Drive` in it), Smart Explorer also checks every 30 seconds that Google Drive for desktop is running (`GoogleDriveFS.exe` on Windows, "Google Drive" on a Mac). If it isn't, a notification says so once and the status bar turns red; renaming carries on, and the warning clears by itself when Drive starts. It can tell whether Drive runs, not how far its sync has got.

It works while the computer is awake: a sleeping computer renames nothing until it wakes, so set the ProPresenter computer not to sleep while it is in use.

- A file is new when Smart Explorer knows neither its name nor its size and modified time: a file you rename by hand, or an updated slide uploaded under the same name, is not renamed again.
- It waits for each download to finish and for a quiet minute, names files that arrive together as one batch (with Keep order numbering when they are numbered in sequence), and never renames with a guess: if naming fails, files keep their names and are tried again after 5 and 15 minutes, at most twice per start-up, so a problem cannot keep spending.
- Before each batch it checks the key and credit with OpenRouter, which costs nothing. A rejected key or no credit pauses it until fixed.
- Notifications say when it starts, what it renamed and any problem. The window shows a status bar while watching is on. The log is `~/.smart-explorer/watch/watch.log` (*Settings → Open log*).
- From source, `.venv/bin/python desktop.py --watch` runs it in the terminal.

For the people at the ProPresenter computer: [docs/background-renaming.md](docs/background-renaming.md).

**Is it ready for the service?** While watching is on, the start screen is a check a volunteer can read at a glance:
- a big headline: Google Drive is catching up, Working on it, **Ready for the service**, or the problems to fix;
- one line per folder with a word or two (In sync, Naming 3, Waits for the service, Drive folder empty, Loop up to date…);
- **Before the service**, a read-only check after the start-up sync and on **Check now**: Google Drive is running, every folder is in sync, each local copy is linked by a ProPresenter smart playlist holding the same files, no ProPresenter playlist still uses a removed screen (the "?"), loop videos are up to date, and the OpenRouter key, credit and monthly limit have room. It runs again by itself when a folder changes, and a notification says when something is ❌;
- what reached ProPresenter in the last 7 days, by day, under the names ProPresenter shows;
- after a start-up with changes, a note: "Since Friday: 1 new screen (…). If you've already built the playlist in Runsheet Pilot, update it."

**Rename a folder** (next to Settings) names a folder's files by hand, as above.

The check asks ProPresenter's network API, which must be on in ProPresenter's settings, and only reads. Smart Explorer finds its port by itself: from ProPresenter's preferences, or from the ports the running ProPresenter listens on, each checked by asking ProPresenter. *Settings → Folders → ProPresenter's port* shows what it found (**Find** looks again) and takes a port typed in if it can't. When ProPresenter is closed, that line says so with a "?", not a ❌. Design: [docs/superpowers/specs/2026-12-04-local-copies-design.md](docs/superpowers/specs/2026-12-04-local-copies-design.md).

The folders map draws all of this as one flow from your own folders (dashed examples where a row has none yet), with a file moving through it: the office drops files in Google Drive, Smart Explorer names them and copies them to ProPresenter's folder or makes a video, ProPresenter's smart playlists show them and RunsheetPilot builds the service from them. Its buttons show what the office does and the set-up steps. *Settings → Folders* lists the folders, with each loop's video and **Render now**. Design: [docs/superpowers/specs/2026-11-09-how-it-works-guide-design.md](docs/superpowers/specs/2026-11-09-how-it-works-guide-design.md).

**Moving from 0.8:** a folder that had a drop folder gets a new local copy, and the drop folder isn't used again (the map lists what was left in it; nothing moves it back). Point each of ProPresenter's smart playlists at the new local copy the map shows.

## Loop videos (pre-service and post-service loops)

ProPresenter imports a new picture with no duration and no next cue, so new screens in a loop don't cycle; a new video imports as Loop. So Smart Explorer turns a loop folder into **one video**, and keeps it up to date by itself. On the folders map, add the loop folder in the bottom row, give it a name (it becomes the video's name: `Pre-service loop.mp4`) and **Choose** in the ProPresenter column where the video goes: the folder ProPresenter's smart playlist watches, which must not be one of the watched folders. A new loop starts with the folder the other videos already go to. Runsheet Pilot can find the video by its name, as it never changes.

- **What goes in:** every picture and video in the folder (not its subfolders), in file-name order as File Explorer sorts it. Pictures show for 10 s, fitted inside 1920×1080 with black bars, never cropped (transparency shows black). An animated GIF, WebP or PNG plays, repeated to fill 10 s or once if longer. Videos play at full length without their sound. 1 s crossfades between screens, and from the last screen into the first, so the loop wraps with no jump. H.264, 1920×1080, 30 fps, no sound track.
- **When:** whenever a file in the folder is added, deleted, renamed or changed, once the folder has been quiet for 30 s (so a batch of uploads makes one video), and when the video is missing. **Render now** on the row renders it at once. If the row also has Rename ticked, the video waits for the new files to be renamed. Loops take turns, and ffmpeg (bundled; nothing to install) runs at low priority. Loops don't use the AI: they carry on with no key, no credit or no internet.
- **Service times** (the same as above): no video is rendered or swapped in during them, and a render running when one starts is stopped. Changes are rendered when it ends. Render now during a service time asks first, then swaps the video in as soon as it's ready.
- **The swap:** the video is rendered in `~/.smart-explorer/loops/`, copied next to the old one as `Pre-service loop.mp4.part` (ProPresenter doesn't import that) and swapped over it in one step, so ProPresenter never sees a half-written file. While ProPresenter has the old video open (playing it), Windows refuses: Smart Explorer tries again every minute and says so once after 10 minutes.
- **When something goes wrong:** the old video stays. A file that can't be read is left out and named; a failed render is said once and tried again after 5, then 30 minutes, or straight after the next change; an empty folder keeps the old video. The row in Settings and the status bar say how each loop stands ("Pre-service loop.mp4 · 9 screens · 2 min 05 s · made 8:14am"), and the log has the details.

`Smart Explorer --loop-test "<folder>"` renders a short test video into a folder ("Loop test, Version N"), the next version each run, using the same swap: point a smart playlist at that folder to see how ProPresenter takes a video replaced under the same name. Design: [docs/superpowers/specs/2026-11-06-loop-builder-design.md](docs/superpowers/specs/2026-11-06-loop-builder-design.md).

`Smart Explorer --copy-test new|overwrite|swap|look [folder]` does the same for the local copies, with the code that writes them: `new` puts in a test screen "Copy test.png" (A) through a `.part` file, `overwrite` writes B over it in place, `swap` swaps C in under the same name, and `look` says where ProPresenter answers and which playlists show the screen. The folder defaults to `ProPresenter Media/Copy test`. The church PC's test sheet: [docs/rig-test-0.9.md](docs/rig-test-0.9.md).

## How it keeps cost down

OpenRouter charges per token, not per request, so running requests in parallel costs nothing extra and is simply faster. The app sends each image at full resolution but groups 8 files per request, so the instructions are paid for once per 8 files, and asks for short descriptions because output tokens cost several times more than input. A second, text-only request names the whole batch together, which is what keeps similar files consistent and distinct. Packing several slides into one grid image would save a little more, but only by shrinking each slide, which loses the small text (bank details, dates, links) that tells near-duplicates apart.

## Run from source

Requires Python 3.9+.

- Mac/Linux: `./run.sh`
- Windows: double-click `run.bat`

Both create `.venv`, install `requirements.txt`, and start `desktop.py`. The first run downloads about 40 MB of libraries and takes a few minutes; after that `run.sh` starts straight away, and reinstalls only when `requirements.txt` changes. Apple's built-in Python 3.9 works: `run.sh` updates its old pip and uses ready-made packages, so nothing needs compiling. `SMART_EXPLORER_HEADLESS=1 python desktop.py` prints a URL to open in a browser instead of a window (drag and drop needs the window); `SMART_EXPLORER_MOCK=1` names files without a key, for testing.

Tests: `python -m pytest -q`. Build locally: `pip install pyinstaller && pyinstaller smart_explorer.spec` → `dist/Smart Explorer/` (and `dist/Smart Explorer.app` on a Mac).

## Releasing a new version

1. Set the new number in `version.py` (e.g. `0.2.1`) and merge it to `main`.
2. Tag that commit and push the tag: `git tag v0.2.1 && git push origin v0.2.1`.
3. GitHub Actions builds the Apple Silicon and Intel `.dmg` files and the Windows installer, checks each one (the app starts and reads PNG, HEIC and PDF; the Windows installer installs, starts and uninstalls), and publishes them as a release, in about five minutes. Point people at [releases/latest](../../releases/latest).

The tag must match `version.py` or nothing is published. *Actions → build → Run workflow* builds the same files without publishing, for testing; download them from the run's *Artifacts*.

---

Made by [Fynn Projects](https://www.fynnprojects.com.au), custom apps for church production teams, trades and small businesses.
