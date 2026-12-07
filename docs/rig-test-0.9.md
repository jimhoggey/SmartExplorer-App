# Update the church PC to Smart Explorer 0.9.0 and test it with ProPresenter

Instructions for Claude on the church's Windows PC. The person with you clicks in ProPresenter and
Smart Explorer; you run the commands below, read the results, and write them up. About 45 minutes.

## Rules for this session

- Only outside service times (Friday 6–9pm, Sunday 9:20am–3pm). Best: Sunday after 3pm. Before
  starting, ask the person to confirm the service is over, the livestream is off, and nobody needs
  ProPresenter for the next hour.
- Never change ProPresenter yourself. Tell the person what to click; you only run the commands here.
- Show each command before you run it. Keep a list of what you ran for the results file.
- Smart Explorer's `config.json` may hold an OpenRouter key. Never print, copy or quote it: read only
  the parts the commands below read.
- Don't delete anything except the two test folders at the end, and only after the person has
  removed the test playlists from ProPresenter.
- Don't uninstall Smart Explorer or go back to 0.8.0. If something looks wrong, stop, describe what
  you see, and ask.

## Setup (PowerShell)

```powershell
$se = "$env:LOCALAPPDATA\Programs\Smart Explorer\Smart Explorer.exe"
if (-not (Test-Path $se)) { $se = "C:\Program Files\Smart Explorer\Smart Explorer.exe" }
$cfg = "$HOME\.smart-explorer"
function Run-Step($step) {  # runs one copy test step and shows what it said
  $p = Start-Process -FilePath $se -ArgumentList "--copy-test", $step -Wait -PassThru
  "exit $($p.ExitCode)"; Get-Content "$cfg\copy-test.log" -Tail 1
}
```

## Part 1: before the update

1. Note the version and what Smart Explorer watches now (this reads only the folder settings):
   ```powershell
   Get-ItemProperty HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*, HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\* -ErrorAction SilentlyContinue | Where-Object DisplayName -like "Smart Explorer*" | Select-Object DisplayName, DisplayVersion
   (Get-Content "$cfg\config.json" -Raw | ConvertFrom-Json).watch | ConvertTo-Json -Depth 6
   ```
2. Ask the person to write down which folder each of ProPresenter's smart playlists links (in
   ProPresenter's Media bin: the smart playlist's settings show its folder).

## Part 2: the update

1. The person opens Smart Explorer and clicks **Update now** (or Settings → Check for updates). It
   downloads 0.9.0, installs it and opens again. Settings shows "Smart Explorer 0.9.0" at the bottom.
2. From now on ProPresenter must link Smart Explorer's **local copies**, not the Google Drive folders
   or 0.8's drop folders. Settings → Folders → Folders map → Open shows, in the ProPresenter column,
   "Link this folder:" and the full path for each slides folder (by default
   `ProPresenter Media\<folder name>` in the user folder). Click Save on the map if it says the folder
   is made when you save. For each slides folder (e.g. Announcements, Preach), the person changes the
   matching smart playlist in ProPresenter to link that path. Loop video folders stay as they were.
3. Wait until Smart Explorer's start screen says **Ready for the service** (Google Drive catching up
   can take up to 20 minutes after the update).

## Part 3: the tests

**Test 1. Does Smart Explorer find ProPresenter by itself?**
```powershell
Run-Step look
```
Expect "Found ProPresenter on port …" (the rest of the line about "Copy test" doesn't matter yet).
Also Settings → Folders → ProPresenter's port should show "✓ Found ProPresenter on port …".
If it says ProPresenter isn't open while it is, ask the person for the port in ProPresenter's
Network settings, have them type it in that box and click Find, and note it.

**Test 2. A new screen arriving.**
```powershell
New-Item -ItemType Directory -Force "$HOME\ProPresenter Media\Copy test"
```
The person adds a smart playlist in ProPresenter's Media bin linked to that folder. Then:
```powershell
Run-Step new
```
Expect: the smart playlist shows one item, **Copy test** (blue, letter A), and no ".part" item.
The person drags it into a new playlist called "Rig test" (not Sunday's). Then `Run-Step look`
should name the smart playlist and "Rig test".

**Test 3. A screen the office changes.**
```powershell
Run-Step overwrite
```
Ask: in "Rig test", does the entry still work (no "?") and show green **B**?
```powershell
Run-Step swap
```
Ask: does the entry still work and show orange **C**? (Each screen shows the time it was made.)

**Test 4. A loop video made again.**
```powershell
New-Item -ItemType Directory -Force "$HOME\ProPresenter Media\Loop test"
$loop = '"' + "$HOME\ProPresenter Media\Loop test" + '"'
Start-Process -FilePath $se -ArgumentList "--loop-test", $loop -Wait; Get-Content "$cfg\loop-test.log" -Tail 1
```
The person links a second smart playlist to `ProPresenter Media\Loop test` and adds the video to
"Rig test". Run the same `Start-Process` line again. Ask: does the entry still work, and does it
play "Version 2"?

**Test 5. The check before the service.** The person clicks **Check now** on Smart Explorer's start
screen. Expect each folder "linked by" its smart playlist, and "No playlist uses a removed screen".

## Part 4: clean up

The person deletes the two test smart playlists and the "Rig test" playlist in ProPresenter. Then:
```powershell
Remove-Item -Recurse "$HOME\ProPresenter Media\Copy test", "$HOME\ProPresenter Media\Loop test"
```

## Results

Write `Smart Explorer rig test results.md` on the Desktop: the date, the version before and after,
each test with what was expected and what happened (exact words the person reported, any "?"), the
commands you ran, and the end of both logs:
```powershell
Get-Content "$cfg\copy-test.log", "$cfg\loop-test.log" -Tail 20
```
Then tell the person to send that file to whoever looks after Smart Explorer.
