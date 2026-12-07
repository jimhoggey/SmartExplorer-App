"""Background renaming: watch folders that Google Drive keeps in sync and rename
every new file in them with the normal naming, with nobody at the computer.

`Smart Explorer --watch` runs it; Windows starts it at sign-in when Settings says so.
The window sets it up (Settings, Folders), shows what it is doing from status.json
and stops it with the stop file. It also keeps loop videos up to date (loopwatch.py).
Design: docs/superpowers/specs/2026-10-08-background-renaming-design.md (one folder),
docs/superpowers/specs/2026-10-23-multiple-folders-design.md (several),
docs/superpowers/specs/2026-11-06-loop-builder-design.md (loop videos) and
docs/superpowers/specs/2026-12-04-local-copies-design.md (the copies ProPresenter reads,
copywatch.py, and the pre-service check, precheck.py).
"""
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import autostart
import config
import conventions
import copywatch
import drive as gdrive
import known
import loopwatch
import mirror
import namer
import notify
import precheck
import prep
import propresenter
import renamer
import scanner

POLL = 5  # seconds between looks at the folders
SETTLE = 10  # a file is ready once its size and modified time have held this long
FIRST_GAP, GAP = 60, 20  # quiet seconds before a folder's first batch after start-up, and before later ones
MAX_BATCH = 200
# A file that failed is tried again after 5 minutes, then after 15: the last try comes before
# PASS_THROUGH, when it goes to ProPresenter as it is.
RETRY = (300, 900)
PAID_TRIES = 2  # paid attempts per file per start-up
CHECK_AGAIN = {"connection": 300, "key": 900, "credit": 900}  # seconds before the free check runs again
FOLDER_GRACE = 120  # how long a folder may be missing or unreadable (a Drive restart) before it is said
FORGET = 600  # a known file's name is forgotten once it has been gone from the folder this long
LOCK_TRIES = 8  # a quarter of a second apart: the window's running() check holds the lock for a moment
DRIVE_EVERY = 30  # seconds between looks at whether Google Drive is running
RENAME_AGAIN = 60  # seconds between tries at renaming a file that was in use (free: its name is kept)
LOG_LIMIT = 1_000_000  # bytes; then the log starts again, keeping one old file
# Looks in a row that fail (two minutes): the watcher stops and says so rather than run on broken,
# say when its own files were replaced under it. It starts again once, as a new process (which
# loads the files as they are now); if that one breaks too, the window offers Start.
BROKEN_LOOKS = 24
RESTARTED = "SMART_EXPLORER_RESTARTED"  # set in the environment of the watcher started again
# A new file that can't be named in this long (no credit, the AI failing) is copied for
# ProPresenter as it is, flagged, and never renamed after: its name in ProPresenter then stays.
PASS_THROUGH = 1800
LOOP_BUSY = ("changed", "turn", "rendering")  # a loop video on its way: the start-up check waits
CHECK_REFRESH = 60  # seconds: the pre-service check runs again at most this often when a folder changed

PROBLEMS = {  # each is said once, and again only after it cleared and came back
    "folder": "Smart Explorer can't find {folder}. Check Google Drive is running and signed in.",
    "listing": "Smart Explorer can't open {folder}. Check Google Drive is running and signed in.",
    "drive": "Google Drive isn't running on this computer, so new files can't arrive in {folder}. "
             "Open Google Drive; Smart Explorer carries on by itself.",
    "nokey": "Smart Explorer has no OpenRouter key. Open Smart Explorer → Settings to add one.",
    "connection": "Smart Explorer can't reach the internet, so new files aren't renamed yet. It will try again by itself.",
    "key": "OpenRouter didn't accept the key. Open Smart Explorer → Settings to fix it.",
    "credit": "OpenRouter is out of credit. Add credit at openrouter.ai; Smart Explorer will try again by itself.",
    "limit": "Background renaming has reached this month's {limit} limit. Raise it in Settings to carry on.",
}
PAUSED = {  # the window's status bar: "Paused: …"
    "folder": "can't find {folder}",
    "listing": "can't open {folder}",
    "nokey": "no OpenRouter key",
    "connection": "can't reach OpenRouter",
    "key": "OpenRouter didn't accept the key",
    "credit": "out of OpenRouter credit",
    "limit": "this month's {limit} limit is reached",
}


def watch_dir():
    return config.CONFIG_DIR / "watch"


def log(line):
    path = watch_dir() / "watch.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_LIMIT:
            os.replace(path, path.with_name("watch.log.1"))
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), line))
    except OSError:
        pass


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_status():
    return _read_json(watch_dir() / "status.json")


def spending():
    """What background renaming has cost, per month ("2026-10": 0.12). Only the watcher writes it."""
    return {m: v for m, v in _read_json(watch_dir() / "spend.json").items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)}


def spent_month():
    return spending().get(time.strftime("%Y-%m"), 0.0)


def record_spend(usd):
    if usd:
        spend = spending()
        month = time.strftime("%Y-%m")
        spend[month] = round(spend.get(month, 0.0) + usd, 6)
        config.write_json(watch_dir() / "spend.json", spend)


def _spend(usd):
    """record_spend that cannot stop a batch: a full disk must not turn paid work into a retry."""
    try:
        record_spend(usd)
    except OSError as e:
        log("Could not record US$%.4f spent: %s" % (usd, e))


def free_check(key):
    """Whether OpenRouter can be used now, found out without paying: None when it can,
    else "connection", "key" or "credit"."""
    r = namer.check_key(key)
    if not r["ok"]:
        return {401: "key", 403: "key", 402: "credit"}.get(r.get("status"), "connection")
    if r.get("left") is not None and r["left"] <= 0:
        return "credit"
    left = namer.credits_left(key)
    return "credit" if left is not None and left <= 0 else None


def _mock():
    return os.environ.get("SMART_EXPLORER_MOCK") == "1"


def _say(text):
    log("Said: " + text)
    why = notify.notify(text)
    if why:
        log("Notification not shown: " + why)


def _read(key, model, items, profile):
    if not key:  # test mode (SMART_EXPLORER_MOCK): no OpenRouter
        return [{"subject": Path(it["name"]).stem} for it in items], 0.0
    return namer.read_all(key, model, items, prep.encode, profile=profile)


def _name(key, model, items, descs, profile, existing):
    if not key:
        return dict(namer.mock_run(items), name_error=None)
    return namer.name_described(key, model, items, descs, profile=profile, existing=existing)


def _opens(path):
    try:
        with open(path, "rb") as f:
            f.read(1)
        return True
    except OSError:
        return False


def _categories(profile):
    """The naming style's categories, lower case: "Announcement", "Giving", …"""
    text = conventions.get(conventions.resolve(profile)).get("categories") or ""  # with the user's edits
    return {c.split("(")[0].strip().lower() for c in text.split("·") if c.strip()}


def named_already(stem, categories):
    """Whether a file name is already "Category - Title" (with an order number or not):
    such a file is left as it is, without asking the AI."""
    m = re.match(r"^(?:\d+\s+)?(.+?)\s+-\s+\S", stem)
    return bool(m) and m.group(1).strip().lower() in categories


def _ask_propresenter(copies, gone):
    """The ProPresenter lines of the pre-service check: read-only, never raises. ProPresenter's
    port is found by itself; one typed in Settings is tried first."""
    found = propresenter.locate(config.watch_settings()["propresenter_port"])
    res = propresenter.check(copies, gone, propresenter.base_url(found["port"]))
    if found["port"] is None:  # why it couldn't be asked: closed, or open with its network off
        res["lines"] = [{"ok": None, "text": found["text"]}]
    return res


def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _list(names, show=3):
    more = len(names) - show
    return ", ".join(names[:show]) + (" and %d more" % more if more > 0 else "")


def _dollars(usd):
    return "US$" + ("%.2f" % usd).replace(".00", "")


def _clock_text(t):
    lt = time.localtime(t)
    return "%d:%02d%s" % (lt.tm_hour % 12 or 12, lt.tm_min, "am" if lt.tm_hour < 12 else "pm")


def _done_text(ready, later, where=""):
    """where: " in Youth Media" when several folders are watched, else empty."""
    if not ready:
        return "%s couldn't be named yet%s: %s" % (_plural(len(later), "file"), where, _list(later))
    text = "%s renamed and ready for ProPresenter%s" % (_plural(len(ready), "file"), where)
    if later:
        return "%s. %d couldn't be named yet: %s" % (text, len(later), _list(later))
    return "%s: %s." % (text, _list(ready))


def _names(folders):
    """How a message names folders: "Sunday Media", "Sunday Media and Youth Media", "3 folders"."""
    names = [f.name for f in folders]
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return "%s and %s" % tuple(names)
    return "%d folders" % len(names)


class FolderWatch:
    """What background renaming keeps for one watched folder: its new files, their quiet
    minute, paid descriptions, retries and record. A file is known by its id,
    (path, print): by print alone, duplicates in one batch would share everything."""

    def __init__(self, path, now):
        self.path = Path(path)
        self.name = self.path.name or str(self.path)
        self.seen = {}  # path -> {"print", "since", "first"}: each new file, when it last changed and first appeared
        self.unnamed = set()  # names passed through to the local copy without a name (PASS_THROUGH)
        self.activity = now  # when a new file last appeared or changed
        self.descs = {}  # id -> description already paid for
        self.failures = {}  # id -> {"count", "paid", "next"}
        self.given_up = set()  # ids left alone until the next start-up
        self.handled = set()  # ids renamed or left alone this run, even if known.json could not record them
        self.absent = {}  # known name -> when it was first missing from the folder
        self.unavailable_since = None  # when the folder went missing or unreadable
        self.batches = 0
        # id -> {"to", "why", "in_use", "next"}: named already, but the rename failed (the file
        # was open in another program, say). Renamed again with that name: the AI is not asked twice.
        self.stuck = {}

    def id(self, p):
        return (str(p), self.seen[p]["print"])

    def look(self):
        """(the folder's files, its new files {path: print}, None), or (None, None, a
        PROBLEMS key) when it is missing or cannot be listed. A folder with no record,
        because known.json was deleted or damaged, is recorded first: its files are
        left as they are, never renamed all at once."""
        if not self.path.is_dir():
            return None, None, "folder"
        try:
            if not known.has_record(self.path):
                count = known.record_folder(self.path)
                log("No record of %s: its %s left as they are" % (self.path, _plural(count, "file")))
            return known.visible(self.path), dict(known.new_files(self.path)), None
        except OSError as e:
            log("Can't open %s: %s" % (self.path, e))
            return None, None, "listing"

    def remember(self, entries):
        """Know these (path, print) pairs from now on, in known.json and, should that
        fail, at least for this run."""
        entries = list(entries)
        self.handled.update((str(p), f) for p, f in entries)
        try:
            known.add(self.path, [(Path(p).name, f) for p, f in entries])
        except OSError as e:
            log("Could not record %s: %s" % (", ".join(Path(p).name for p, _ in entries), e))

    def track(self, now, current):
        gone = {e["print"]: p for p, e in self.seen.items() if p not in current}
        for p, f in current.items():
            if (str(p), f) in self.handled:
                continue
            e = self.seen.get(p)
            if e and e["print"] == f:
                continue
            if not e and f in gone:  # the same file under another name: someone renamed it by hand
                old = gone.pop(f)
                self.remember([(p, f)])
                log("Renamed by hand: %s -> %s, left as it is" % (old.name, p.name))
                continue
            self.seen[p] = {"print": f, "since": now, "first": e["first"] if e else now}
            self.activity = now
        for p in [p for p in self.seen if p not in current]:
            del self.seen[p]

    def forget_absent(self, now, listing):
        """Forget the names of known files gone from the folder for FORGET seconds, so a
        new file with the same name (Canva's "1.png" next week) counts as new. A file
        back within that time (Drive replacing it) keeps its name known."""
        present = {p.name.lower() for p in listing}
        names = known.names(self.path)
        for n in [n for n in self.absent if n in present or n not in names]:
            del self.absent[n]
        for n in names - present:
            self.absent.setdefault(n, now)
        stale = {n for n, t in self.absent.items() if now - t >= FORGET}
        if stale:
            try:
                known.forget_names(self.path, stale)
            except OSError as e:
                log("Could not forget names: %s" % e)
                return
            log("Forgot names no longer in %s: %s" % (self.name, ", ".join(sorted(stale))))
            for n in stale:
                del self.absent[n]

    def later(self, fid, now):
        fail = self.failures.get(fid)
        return bool(fail and fail["next"] > now)

    def waiting(self, fid, now):
        """Left out of batches for now: given up, waiting to be tried again, or named
        already and only waiting to be renamed (stuck)."""
        return fid in self.given_up or fid in self.stuck or self.later(fid, now)

    def ready(self, now):
        out = [p for p, e in self.seen.items()
               if not self.waiting(self.id(p), now) and now - e["since"] >= SETTLE and _opens(p)]
        return sorted(out, key=scanner.natural_key)

    def settling(self, ready, now):
        """New files not ready yet: still downloading (not those left out for now)."""
        return [p for p in self.seen if p not in ready and not self.waiting(self.id(p), now)]

    def failed(self, fid, paid, now):
        """Count a failure. Returns True when the file is now left alone until the next start-up."""
        e = self.failures.setdefault(fid, {"count": 0, "paid": 0, "next": 0.0})
        e["count"] += 1
        e["paid"] += bool(paid)
        if e["paid"] >= PAID_TRIES or e["count"] > len(RETRY):
            self.given_up.add(fid)
            self.descs.pop(fid, None)
            return True
        e["next"] = now + RETRY[e["count"] - 1]
        return False


class Watcher:
    """tick() looks at every watched folder once and does whatever is due. Each folder
    keeps its own FolderWatch; the start-up wait, the free key check, the monthly limit
    and the Google Drive check are shared. The clock, the two naming steps, the free
    check, the Drive check and notifications can be passed in, so tests run it without
    waiting or OpenRouter."""

    def __init__(self, clock=time.time, say=None, read=None, name=None, check=None, startup=True, drive=None,
                 render=None, propresenter=None):
        # When the watcher last checked in before this start: "Since Friday: …" counts from it.
        beat = read_status().get("heartbeat")
        self.since = beat if isinstance(beat, (int, float)) and not isinstance(beat, bool) else None
        self.clock = clock
        self.startup = startup  # started with the computer: wait for Google Drive first
        self.drive = drive or gdrive.running  # True, False, or None when it can't tell
        self.drive_up, self.drive_asked, self.drive_down_since = None, float("-inf"), None
        self.say = say or _say
        self.read = read or _read
        self.name = name or _name
        self.check = check or free_check
        self.started = clock()
        self.folders = {}  # known.key(path) -> FolderWatch, in the settings' order
        self.problems = set()  # PROBLEMS keys; one about a single folder is "kind|path"
        self.next_check = 0.0
        self.announced = self.checked = False
        self.last_batch = None
        self.last_key = None  # the folder batched last: the next look starts with the one after it
        self.loops = loopwatch.Loops(lambda text: self.say(text), log, render)
        self.loop_note = (0, "")  # (rank, text) the loops add to the status line
        self.folder_notes = {}  # path -> {"state", "text"}: what each folder is waiting on (the Sunday check)
        self.copies = copywatch.Copies(lambda text: self.say(text), log, self.started, startup)
        self.ask_propresenter = propresenter or _ask_propresenter
        self.summary = None  # {"at", "text"}: the start-up note, "Since Friday: …"
        self.summarised = False
        self.check_result = None  # the pre-service check's last result
        self.check_sig = None  # what its lines depended on (_check_sig), to run it again when that changes
        self.last_data = None  # what status.json last said: a long copy rewrites it to keep the heartbeat

    @property
    def failures(self):
        """Every folder's failures, together."""
        out = {}
        for fw in self.folders.values():
            out.update(fw.failures)
        return out

    def _where(self, fw):
        """" in Youth Media" when several folders are watched: one folder's texts stay as they were."""
        return " in %s" % fw.name if len(self.folders) > 1 else ""

    def _sync(self, now, paths):
        """Follow the settings: a new folder gets its FolderWatch, a removed one is dropped."""
        folders = {}
        for path in paths:
            k = known.key(path)
            folders[k] = self.folders.get(k) or FolderWatch(path, now)
        for k, fw in self.folders.items():
            if k not in folders:
                self._clear("folder", fw)
                self._clear("listing", fw)
                log("No longer watching %s" % fw.path)
        self.folders = folders

    def tick(self):
        """Look once. Returns False when watching is off, so the watcher should stop."""
        s = config.watch_settings()
        if not s["enabled"] or not s["rows"]:
            self.loops.stop_all()
            return self._status("stopped", "Background renaming is off")
        now = self.clock()
        self._sync(now, s["folders"])
        wait = s["startup_wait_min"] * 60 if self.startup else 0
        try:  # loops first: no AI, so no key, no credit, a long batch or a renaming problem holds them up
            self.loop_note = self.loops.tick(s, now, self.started + wait, self._renaming)
        except Exception as e:  # a loop's trouble must not stop renaming
            log("Loop error: %r" % (e,))
        if self.folders and not self.announced:
            self.announced = True
            when = "in %s" % _plural(s["startup_wait_min"], "minute") if wait else "as they arrive"
            self.say("Smart Explorer is watching %s. New files will be renamed %s." % (_names(self.folders.values()), when))
        looked, troubled = self._look(s, now, wait)
        self._check_drive(s, now, wait)
        self._pass_through(s, looked, now)
        self._copy(s, now, wait)
        if not self.folders:  # only copies and loops: their lines are the status
            return self._status("watching", "")
        left = self.started + wait - now
        self._note_folders(looked, troubled, now, left)
        if not looked:  # no folder to look at: say why, as for one folder
            fw, trouble = troubled[0]
            if self._key(trouble, fw) in self.problems:
                return self._status("paused", "Paused: " + self._paused(trouble, s, fw))
            return self._status("waiting", "Waiting for %s to appear" % fw.name)
        if left > 0:
            return self._status("waiting", "Waiting for Google Drive, %d min left" % math.ceil(left / 60))
        if not self.checked:
            self.checked = True
            if not any(fw.seen for fw in looked) and self.drive_up is not False:  # Drive off: "no new files" would mislead
                self.say("Checked %s: no new files." % _names(looked))
        again = _take_retry()  # Try again in the window: rename stuck files now
        for fw in looked:
            self._retry_stuck(fw, now, force=again)
        # At most one batch per look, and folders take turns: a batch can take minutes, and
        # judging another folder on a look taken before it would split a deck still arriving.
        keys = [known.key(fw.path) for fw in looked]
        first = keys.index(self.last_key) + 1 if self.last_key in keys else 0
        busy = None  # what the first folder still waiting on downloads or its quiet minute shows
        for fw in looked[first:] + looked[:first]:
            ready = fw.ready(now)
            settling = fw.settling(ready, now)
            where = self._where(fw)
            downloading = ("downloading", "Waiting for %s to finish downloading%s" % (_plural(len(settling), "file"), where))
            if not ready:
                busy = busy or (downloading if settling else None)
                continue
            quiet = GAP if fw.batches else FIRST_GAP
            if now - fw.activity < quiet:
                busy = busy or (downloading if settling else (
                    "downloading", "Found %s%s. Renaming in %d s, in case more are on the way." % (
                        _plural(len(ready), "new file"), where, math.ceil(quiet - (now - fw.activity)))))
                continue
            problem = self._blocked(s, now)
            if problem:
                return self._status("paused", "Paused: " + self._paused(problem, s))
            self._batch(s, fw, ready[:MAX_BATCH], now)
            self.last_key = known.key(fw.path)
            return self._status("watching", self._watching(troubled))
        if busy:
            return self._status(*busy)
        return self._status("watching", self._watching(troubled))

    def _look(self, s, now, wait):
        """Look at every folder being named once. Returns (folders looked at, [(folder,
        PROBLEMS key)] for those that couldn't be)."""
        looked, troubled = [], []
        for fw in self.folders.values():
            listing, current, trouble = fw.look()
            if trouble:
                if fw.unavailable_since is None:
                    fw.unavailable_since = now
                if now - self.started >= wait + FOLDER_GRACE and now - fw.unavailable_since >= FOLDER_GRACE:
                    self._problem(trouble, s, fw)
                troubled.append((fw, trouble))
                continue
            fw.unavailable_since = None
            self._clear("folder", fw)
            self._clear("listing", fw)
            fw.track(now, current)
            fw.forget_absent(now, listing)
            looked.append(fw)
        return looked, troubled

    def _pass_through(self, s, looked, now):
        """Files that need no AI, or can't wait for it any longer. A file already named
        "Category - Title" is left as it is. A file that couldn't be named in PASS_THROUGH
        (or was given up on) is left under its own name and copied for ProPresenter as it
        is, flagged as unnamed: renaming it later would change its name in ProPresenter."""
        cats = _categories(s["profile"])
        for fw in looked:
            passed = []  # said here; one given up on was said when it was
            for p, e in list(fw.seen.items()):
                fid = fw.id(p)
                if named_already(p.stem, cats):
                    log("Already named, left as it is: %s" % p.name)
                elif now - e["since"] >= SETTLE and (fid in fw.given_up or now - e["first"] >= PASS_THROUGH):
                    log("Couldn't be named in time, copied as it is: %s" % p.name)
                    fw.unnamed.add(p.name)
                    if fid not in fw.given_up:
                        passed.append(p.stem)
                else:
                    continue
                fw.remember([(p, e["print"])])
                del fw.seen[p]
                fw.descs.pop(fid, None)
                fw.stuck.pop(fid, None)
            if passed:
                self.say("%s couldn't be named in time%s, so %s copied for ProPresenter as %s: %s." % (
                    _plural(len(passed), "file"), self._where(fw), "it was" if len(passed) == 1 else "they were",
                    "it is" if len(passed) == 1 else "they are", _list(passed)))

    def _hold(self, r):
        """For the local copy: (names still being named, names passed through unnamed)."""
        fw = self.folders.get(known.key(r["path"]))
        return ([p.name for p in fw.seen], set(fw.unnamed)) if fw else ((), ())

    def _copy(self, s, now, wait):
        """Keep the local copies in step, then (once Google Drive has caught up) say what
        changed since the computer was last on and run the pre-service check."""
        ready = False  # no local copies: no start-up sync, so the check runs only on Check now
        if s["copies"]:
            try:
                self.copies.tick(s, now, hold=self._hold, drive_up=self.drive_up, wait=wait, beat=self._beat)
            except Exception as e:  # a copy's trouble must not stop renaming
                log("Copy error: %r" % (e,))
            ready = self.copies.settled(now)
        if ready and not self.summarised:
            self.summarised = True
            text = copywatch.Copies.summary(self.since, now) if self.since else None
            if text:
                self.summary = {"at": now, "text": text}
                self.say(text)
        # the start-up check waits for loop videos being made, as long as the copies may take
        busy = any(l["state"] in LOOP_BUSY for l in self.loops.status())
        late = now - (self.copies.caught_up_at or self.started) >= copywatch.SYNC_LIMIT
        if _take_check() or (ready and self.check_result is None and (not busy or late)):
            self._precheck(s, now)
        elif self.check_result and now - self.check_result["at"] >= CHECK_REFRESH and not busy:
            # a folder settled into another state since (emptied, a file added): the list mustn't go stale
            copies = self.copies.status(now) if s["copies"] else []
            if not any(c["state"] == "work" for c in copies) and self._check_sig(copies) != self.check_sig:
                self._precheck(s, now, quiet=True)  # each problem already has its own notice

    def _check_sig(self, copies):
        """What the check's lines depend on that changes as files come and go."""
        return (tuple((c["name"], c["short"], c["count"]) for c in copies),
                tuple((l["key"], l["state"]) for l in self.loops.status()))

    def _precheck(self, s, now, quiet=False):
        """Run the read-only pre-service check (precheck.run) and keep its lines for the
        start screen. Says how many things to fix, unless quiet (a refresh after a change)."""
        names = {known.key(r["path"]): r["name"] + ".mp4" for r in s["loops"]}
        loops = [{"name": names.get(l["key"], Path(l["path"]).name), "state": l["state"], "text": l["text"]}
                 for l in self.loops.status()]
        recent = mirror.changes(now)
        gone = [c["name"] for c in recent if c["kind"] == "removed"] + \
               [c["old"] for c in recent if c["kind"] == "renamed" and c.get("old")]
        files = self.copies.files(now)
        problems = {p.split("|")[0] for p in self.problems}
        if s["folders"] and not config.api_key() and not _mock():
            problems.add("nokey")  # said before a batch is due, not only once one is
        copies = self.copies.status(now) if s["copies"] else []
        res = precheck.run(drive_up=self.drive_up, copies=copies, loops=loops,
                           problems=problems, spent=spent_month(),
                           limit=s["monthly_limit_usd"], ask_propresenter=lambda: self.ask_propresenter(files, gone),
                           now=now)
        self.check_result = {"at": res["at"], "lines": res["lines"], "bad": res["bad"]}
        self.check_sig = self._check_sig(copies)
        log("Pre-service check: %s to fix" % (res["bad"] or "nothing"))
        for line in res["lines"]:
            if line["ok"] is False:
                log("  ✗ " + line["text"])
        if res["propresenter"].get("error"):
            log("  ProPresenter: %s" % res["propresenter"]["error"])
        if res["bad"] and not quiet:
            self.say("Before the service: %s to fix. Open Smart Explorer to see %s." % (
                _plural(res["bad"], "thing"), "it" if res["bad"] == 1 else "them"))

    def _beat(self):
        """A long copy is still going: keep the heartbeat fresh, so the window doesn't think
        the watcher stopped."""
        if self.last_data:
            try:
                config.write_json(watch_dir() / "status.json", dict(self.last_data, heartbeat=time.time()))
            except OSError:
                pass

    def _note_folders(self, looked, troubled, now, wait_left):
        """What each folder is waiting on, in a few words, for the start screen."""
        notes = {}
        paused = bool(self.problems & {"nokey", "limit", "connection", "key", "credit"})
        for fw, trouble in troubled:
            notes[str(fw.path)] = {"state": "missing", "text": "Can't find it" if trouble == "folder" else "Can't open it"}
        for fw in looked:
            ready = fw.ready(now)
            settling = fw.settling(ready, now)
            quiet = (GAP if fw.batches else FIRST_GAP) - (now - fw.activity)
            later = [f for f in fw.failures if fw.later(f, now) and f not in fw.given_up]
            if wait_left > 0:
                note = ("waiting", "Waiting for Google Drive, %d min left" % math.ceil(wait_left / 60))
            elif settling:
                note = ("downloading", "Waiting for %s to finish downloading" % _plural(len(settling), "file"))
            elif ready and paused:
                note = ("paused", "%s waiting: renaming is paused" % _plural(len(ready), "new file"))
            elif ready and quiet > 0:
                note = ("waiting", "%s found: renaming in %d s, in case more are on the way"
                        % (_plural(len(ready), "new file"), math.ceil(quiet)))
            elif ready:
                note = ("waiting", "Renaming %s next" % _plural(len(ready), "new file"))
            elif fw.stuck:
                note = ("stuck", "%s named but not renamed yet: open in another program?" % _plural(len(fw.stuck), "file"))
            elif later:
                note = ("waiting", "%s couldn't be named yet: trying again soon" % _plural(len(later), "file"))
            elif fw.given_up:
                note = ("stuck", "%s couldn't be named: left under the old name" % _plural(len(fw.given_up), "file"))
            else:
                note = ("watching", "Watching, nothing waiting")
            notes[str(fw.path)] = {"state": note[0], "text": note[1]}
        self.folder_notes = notes

    def mark_stopped(self):
        self.loops.stop_all()
        self._status("stopped", "Background renaming stopped")

    def _renaming(self, path):
        """Whether renaming still has new files in this folder: a loop renders after them.
        Not while renaming is paused (no key, no credit, the limit), which can last days."""
        if self.problems & {"nokey", "limit", "connection", "key", "credit"}:
            return False
        fw = self.folders.get(known.key(path))
        now = self.clock()
        return bool(fw) and any(not fw.waiting(fw.id(p), now) for p in fw.seen)

    def _check_drive(self, s, now, wait):
        """When folders are in Google Drive, look every DRIVE_EVERY seconds whether Drive
        is running, and say once if it isn't: after the start-up wait plus FOLDER_GRACE,
        and once it has been off for FOLDER_GRACE. Renaming carries on: files already here
        can be renamed, and Drive syncs the names when it is back."""
        in_drive = [Path(r["path"]) for r in s["rows"] if gdrive.is_drive_folder(r["path"])]
        if not in_drive:
            self.drive_up, self.drive_down_since = None, None
            self._clear("drive")
            return
        if now - self.drive_asked >= DRIVE_EVERY:
            self.drive_asked = now
            self.drive_up = self.drive()
        if self.drive_up is not False:
            self.drive_down_since = None
            self._clear("drive")
            return
        if self.drive_down_since is None:
            self.drive_down_since = now
            log("Google Drive isn't running")
        if now - self.started >= wait + FOLDER_GRACE and now - self.drive_down_since >= FOLDER_GRACE:
            self._problem("drive", s, folder=_names(in_drive))

    def _stuck(self):
        return [e for fw in self.folders.values() for e in fw.stuck.values()]

    def _status(self, state, message):
        # One line for renaming and loops: a problem first, then work, then all good.
        rank, text = self.loop_note if state != "stopped" else (0, "")
        own = 3 if state in ("paused", "warning") else 2 if state in ("renaming", "downloading", "waiting") else 1
        if text and (rank > own or not message):
            message = text
            if rank == 3:
                state = "warning"
        elif text and rank == own == 1:
            message += " · " + text
        if state == "watching" and (any(p == "drive" or "|" in p for p in self.problems) or self._stuck()):
            state = "warning"  # watching, but a folder is missing, nothing new can arrive, or a file is stuck
        paths = [str(fw.path) for fw in self.folders.values()]
        data = {"state": state, "message": message, "folder": paths[0] if paths else "", "folders": paths,
                "heartbeat": time.time(), "last_batch": self.last_batch, "problems": sorted(self.problems),
                "stuck": len(self._stuck()),  # files named but not renamed yet: the window offers Try again
                "loops": self.loops.status(), "folder_states": self.folder_notes,
                # the local copies ProPresenter reads, and the start screen's notes about them
                "copies": self.copies.status() if state != "stopped" else [],
                "caught_up": self.copies.caught_up_at is not None, "started": self.started,
                "summary": self.summary, "check": self.check_result}
        self.last_data = data
        try:
            config.write_json(watch_dir() / "status.json", data)
        except OSError:
            pass
        return state != "stopped"

    def _watching(self, troubled):
        fws = list(self.folders.values())
        text = "Watching %s" % (fws[0].name if len(fws) == 1 else "%d folders" % len(fws))
        missing = [self._paused(kind, None, fw) for fw, kind in troubled if self._key(kind, fw) in self.problems]
        if missing:
            return text + " · " + "; ".join(missing)
        if "drive" in self.problems:
            return text + " · Google Drive isn't running"
        stuck = self._stuck()
        if stuck:
            reason = ": it's open in another program" if len(stuck) == 1 and stuck[0]["in_use"] else \
                ": they're open in another program" if any(e["in_use"] for e in stuck) else ""
            return text + " · %s couldn't be renamed%s" % (_plural(len(stuck), "file"), reason)
        if self.last_batch and self.last_batch.get("key") in self.folders:  # not a folder no longer watched
            text += " · last batch %s, %s" % (_clock_text(self.last_batch["at"]), _plural(self.last_batch["count"], "file"))
            if len(fws) > 1:
                text += " in %s" % self.last_batch["folder"]
        return text

    @staticmethod
    def _key(kind, fw=None):
        return kind if fw is None else "%s|%s" % (kind, fw.path)

    def _problem(self, kind, s, fw=None, folder=None):
        k = self._key(kind, fw)
        if k not in self.problems:
            self.problems.add(k)
            self.say(PROBLEMS[kind].format(folder=folder or (fw.name if fw else ""),
                                           limit=_dollars(s["monthly_limit_usd"])))

    def _clear(self, kind, fw=None):
        k = self._key(kind, fw)
        if k in self.problems:
            self.problems.discard(k)
            log("Cleared: " + k)

    def _paused(self, kind, s, fw=None):
        return PAUSED[kind].format(folder=fw.name if fw else "", limit=_dollars(s["monthly_limit_usd"]) if s else "")

    def _blocked(self, s, now):
        """Why no batch may be sent now (a PROBLEMS key), or None. Asks OpenRouter's free
        check before every batch, and after a problem only when it is due again."""
        key = config.api_key()
        for kind, bad in (("nokey", not key and not _mock()), ("limit", spent_month() >= s["monthly_limit_usd"])):
            if bad:
                self._problem(kind, s)
                return kind
            self._clear(kind)
        if not key:
            return None  # test mode: names without OpenRouter
        active = next((k for k in ("connection", "key", "credit") if k in self.problems), None)
        if active and now < self.next_check:
            return active
        found = self.check(key)
        for kind in ("connection", "key", "credit"):
            if kind != found:
                self._clear(kind)
        if found:
            self._problem(found, s)
            self.next_check = now + CHECK_AGAIN[found]
        return found

    def _batch(self, s, fw, paths, now):
        """Name and rename one folder's ready files. A batch never mixes folders: names fit
        that folder's existing files, and Keep order numbers that folder's set."""
        key, model = config.api_key(), config.model()
        profile = conventions.resolve(s["profile"])
        ids = [fw.id(p) for p in paths]
        items = [{"id": i, "path": str(p), "name": p.name, "kind": scanner.kind(p)} for i, p in enumerate(paths)]
        where = self._where(fw)
        self.say("Renaming %s%s…" % (_plural(len(items), "new file"), where))
        self.folder_notes[str(fw.path)] = {"state": "renaming", "text": "Renaming %s now" % _plural(len(items), "file")}
        self._status("renaming", "Renaming %s%s…" % (_plural(len(items), "file"), where))
        log("Batch in %s: %s" % (fw.name, ", ".join(p.name for p in paths)))
        failed, done = {}, {}  # failed: id -> whether a paid request failed for it; done: id -> final name
        try:
            refused = self._name_and_rename(fw, key, model, profile, items, ids, failed, done, now)
        except Exception as e:  # a full disk, say: counted, so it cannot repeat (and pay) every look
            log("Batch failed: %r" % (e,))
            refused = None
            failed.update((f, True) for f in ids if f not in done and f not in failed)
        if refused:
            kind = "credit" if refused == 402 else "key"
            self._problem(kind, s)
            self.next_check = now + CHECK_AGAIN[kind]
        names = {f: it["name"] for it, f in zip(items, ids)}
        gave_up = [names[f] for f, paid in failed.items() if fw.failed(f, paid, now)]
        later = [names[f] for f in failed if f not in fw.given_up]
        fw.batches += 1
        if done:
            self.last_batch = {"at": now, "count": len(done), "folder": fw.name, "key": known.key(fw.path)}
        if done or later:
            self.say(_done_text(list(done.values()), later, where))
        self._say_stuck(fw)
        if gave_up:
            log("Left alone until the next start-up: " + ", ".join(gave_up))
            if len(gave_up) == 1:
                self.say("Couldn't name %s. It's still in %s under its old name." % (gave_up[0], fw.name))
            else:
                self.say("Couldn't name %s. They're still in %s under their old names." % (_list(gave_up), fw.name))

    def _name_and_rename(self, fw, key, model, profile, items, ids, failed, done, now):
        """Read what is not yet described, name the batch and rename it, filling failed
        and done. Returns OpenRouter's refusal status (402, say) or None. Descriptions are
        kept before anything else can go wrong, so paid work is never thrown away."""
        refused = None
        todo = [(it, f) for it, f in zip(items, ids) if f not in fw.descs]
        if todo:
            descs, cost = self.read(key, model, [it for it, _ in todo], profile)
            for (it, f), d in zip(todo, descs):
                if "error" not in d:
                    fw.descs[f] = d
                elif d.get("status") in namer.NO_RETRY:
                    refused = d["status"]  # OpenRouter charges nothing for a request it refuses
                else:
                    failed[f] = not d.get("local")
                    log("Could not read %s: %s" % (it["name"], d["error"]))
            _spend(cost)
        described = [(it, f) for it, f in zip(items, ids) if f in fw.descs]
        if not described or refused:
            return refused
        its = [it for it, _ in described]
        out = self.name(key, model, its, [fw.descs[f] for _, f in described], profile, scanner.siblings(its))
        _spend(out["cost"])
        if out["name_error"]:
            log(out["name_error"])
            if out.get("name_status") in namer.NO_RETRY:
                return out["name_status"]  # refused, not charged: the descriptions wait for the next try
            failed.update((f, True) for _, f in described)  # never rename with the fallback words
            return None
        done.update(self._rename(fw, items, described, out["results"], failed, now))
        return None

    def _say_stuck(self, fw):
        """Say once which files couldn't be renamed, and that it will try again by itself."""
        new = [(fid, e) for fid, e in fw.stuck.items() if not e["said"]]
        if not new:
            return
        for _, e in new:
            e["said"] = True
        names = [Path(fid[0]).name for fid, _ in new]
        first = new[0][1]
        close = ("Close it there; " if len(new) == 1 else "Close them there; ") if first["in_use"] else ""
        self.say("Couldn't rename %s%s: %s. %sSmart Explorer tries again every minute, or click Try again in "
                 "Smart Explorer." % (_list(names), self._where(fw), first["why"], close))

    def _retry_stuck(self, fw, now, force=False):
        """Rename again the files that were named but couldn't be renamed (in use, say),
        with the name they were given: the AI is not asked again, so it costs nothing and
        is tried every RENAME_AGAIN seconds, or at once after Try again."""
        due = [(fid, e) for fid, e in fw.stuck.items() if force or e["next"] <= now]
        wanted, ids = [], {}
        for fid, e in due:
            try:
                same = known.fingerprint(fid[0]) == fid[1]
            except OSError:
                same = False
            if not same:  # gone, or changed since it was named (then it is a new file again)
                del fw.stuck[fid]
                continue
            wanted.append({"path": fid[0], "new_name": Path(e["to"]).stem, "dir": str(Path(e["to"]).parent)})
            ids[fid[0]] = fid
        if not wanted:
            return
        pairs = renamer.plan(wanted)
        res = renamer.apply(pairs)
        for old, new in res["moved"]:
            fid = ids[old]
            del fw.stuck[fid]
            fw.descs.pop(fid, None)
            fw.remember([(new, fid[1])])
            log("Renamed %s -> %s (after it couldn't be renamed)" % (Path(old).name, Path(new).name))
            self.say("Renamed %s to %s%s: ready for ProPresenter." % (Path(old).name, Path(new).stem, self._where(fw)))
        for x in res["failed"]:
            fw.stuck[ids[x["path"]]].update(why=x["why"], in_use=x["in_use"], next=now + RENAME_AGAIN)
        planned = {old for old, _ in pairs}
        for path, fid in ids.items():
            if path not in planned and fid in fw.stuck:  # nothing to do: it has that name already
                del fw.stuck[fid]
                fw.remember([(path, fid[1])])

    def _rename(self, fw, items, described, results, failed, now):
        """Rename the named files. Returns {id: final name} for each file now ready. A file
        that can't be renamed (open in another program, say) keeps the name it was given in
        fw.stuck, to be renamed again later without asking the AI again."""
        nums = scanner.order_numbers(items) if scanner.looks_numbered(items) else None
        planned, wanted = {}, []
        for (it, f), r in zip(described, results):
            try:
                changed = known.fingerprint(it["path"]) != f[1]
            except OSError:
                continue  # gone since it was read
            if changed:
                fw.descs.pop(f, None)  # changed since it was read: it is read again as a new file
                continue
            name = "%s %s" % (nums[it["id"]], r["proposed"]) if nums else r["proposed"]
            wanted.append({"path": it["path"], "new_name": name})  # named where it is, in Drive, once
            planned[it["path"]] = f
        pairs = renamer.plan(wanted)
        res = renamer.apply(pairs)
        moved = dict(res["moved"])
        stuck = {x["path"]: x for x in res["failed"]}
        for old, new in moved.items():
            log("Renamed %s -> %s" % (Path(old).name, Path(new).name))
        if res.get("error"):
            log(res["error"])
        done = {}
        for path, f in planned.items():
            if path in stuck:
                if Path(path).is_file():  # still there: keep its name, rename it later (free: no AI)
                    x = stuck[path]
                    fw.stuck[f] = {"to": x["to"], "why": x["why"], "in_use": x["in_use"],
                                   "next": now + RENAME_AGAIN, "said": False}
                continue
            final = Path(moved.get(path, path))
            if final.is_file():
                done[f] = final.stem
        fw.remember((moved.get(p, p), f[1]) for p, f in planned.items() if f in done)
        for f in done:
            fw.descs.pop(f, None)
            fw.failures.pop(f, None)
        return done


def _lock(f):
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def take_lock():
    """The one-watcher lock, held until release() or the process ends (a crash leaves
    no stale lock), or None when another watcher holds it."""
    path = watch_dir() / "lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        _lock(f)
    except OSError:
        f.close()
        return None
    return f


def release(f):
    if os.name == "nt":
        import msvcrt
        try:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    f.close()


def running():
    f = take_lock()
    if f is None:
        return True
    release(f)
    return False


def _stop_file():
    return watch_dir() / "stop"


def request_stop():
    _stop_file().parent.mkdir(parents=True, exist_ok=True)
    _stop_file().write_text("stop")


def _take_stop():
    try:
        _stop_file().unlink()
        return True
    except FileNotFoundError:
        return False


def request_retry():
    """Try again (the window's button): rename the stuck files at the next look."""
    path = watch_dir() / "retry"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("retry")


def _take_retry():
    try:
        (watch_dir() / "retry").unlink()
        return True
    except FileNotFoundError:
        return False


def request_check():
    """Check now (the start screen's button): run the pre-service check at the next look."""
    path = watch_dir() / "check"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("check")


def _take_check():
    try:
        (watch_dir() / "check").unlink()
        return True
    except FileNotFoundError:
        return False


def stop_and_wait(timeout=10.0, sleep=time.sleep):
    """Ask a running watcher to stop and wait for it. Returns True once none is running."""
    if not running():
        return True
    request_stop()
    for _ in range(int(timeout / 0.25)):
        sleep(0.25)
        if not running():
            return True
    return False


def spawn(popen=subprocess.Popen, env=None):
    """Start a watcher that outlives the window. env: its environment (default: this one's)."""
    _take_stop()  # a stop asked of an earlier watcher must not stop this one
    if sys.platform == "win32":
        kw = {"creationflags": getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    else:
        kw = {"start_new_session": True}
    if env is not None:
        kw["env"] = env
    popen(autostart.watch_command(now=True), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
          stderr=subprocess.DEVNULL, close_fds=True, **kw)


def _broken(w, e):
    """Every look failed. The first time, returns True: start again once, as a new process.
    A watcher started again that breaks too stops for good, and says so: the status bar
    and the start screen then show it isn't watching, with Start, instead of a watcher
    that does nothing."""
    if not os.environ.get(RESTARTED):
        log("Starting again once, as a new process")
        return True
    try:
        if hasattr(w, "mark_stopped"):
            w.mark_stopped()
        else:
            config.write_json(watch_dir() / "status.json", {"state": "stopped", "message": "Background renaming stopped",
                                                             "heartbeat": time.time()})
    except Exception:
        pass
    _say("Smart Explorer stopped watching: it kept failing (%s). Open Smart Explorer and click Start." % e)
    return False


def main(sleep=time.sleep, watcher=None, now=False, start_again=None):
    """Watch until stopped or switched off. Returns at once when another watcher runs.
    start_again(env): starts a new watcher when this one breaks (default: spawn)."""
    lock = take_lock()
    for _ in range(LOCK_TRIES - 1):  # the window may be checking running() at this very moment
        if lock is not None:
            break
        sleep(0.25)
        lock = take_lock()
    if lock is None:
        return 0
    _take_stop()
    w = watcher or Watcher(startup=not now)  # now: started from the window, the computer is already up
    log("Started")
    failed = 0  # looks in a row that failed
    again = False
    try:
        while True:
            if _take_stop():
                if hasattr(w, "mark_stopped"):
                    w.mark_stopped()
                log("Stopped")
                break
            try:
                if not w.tick():
                    log("Watching is off: stopped")
                    break
                failed = 0
            except Exception as e:  # one bad look must not end the watching; every look failing does
                log("Error: %r" % (e,))
                failed += 1
                if failed >= BROKEN_LOOKS:
                    log("Every look failed %d times in a row: stopped" % failed)
                    again = _broken(w, e)
                    break
            sleep(POLL)
    finally:
        if isinstance(getattr(w, "loops", None), loopwatch.Loops):
            w.loops.stop_all()  # never leave ffmpeg running behind
        release(lock)
    if again:  # after the lock is released, so the new watcher can take it
        try:
            (start_again or (lambda env: spawn(env=env)))(dict(os.environ, **{RESTARTED: "1"}))
        except Exception as e:
            log("Could not start again: %r" % (e,))
            _say("Smart Explorer stopped watching: it kept failing. Open Smart Explorer and click Start.")
    return 0
