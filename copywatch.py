"""Local copies in the background: on every look, each slides or as-is folder's local copy
is brought in step with its Google Drive folder (mirror.sync), with the rules around it.

- A file is copied once it has stopped changing for SETTLE seconds, and a slide only once
  it is named (or has waited 30 minutes: the watcher then passes it through unnamed).
- Nothing is removed until Google Drive has caught up after the computer starts: Drive
  running and no folder changing for QUIET seconds, or CATCH_UP_LIMIT whatever happens.
  Nor while Drive isn't running, nor when a Drive folder is completely empty.
- During a service time, only new files are copied.
- Removed copies older than 30 days are deleted, once an hour.

What it did goes to the start screen (status()), "What changed" (mirror.note_changes) and
the start-up note ("Since Friday: …", summary()).
Design: docs/superpowers/specs/2026-12-04-local-copies-design.md
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Iterable

import config
import known
import mirror

SETTLE = 10  # seconds a file's size and modified time must hold before it is copied
QUIET = 180  # Drive has caught up once no watched folder has changed for this long
CATCH_UP_LIMIT = 1200  # … or this long after start-up, whatever happens
SYNC_LIMIT = 600  # after catching up, the start-up note and check wait this long at most for everything in step
MISSING_GRACE = 120  # a Drive folder may be missing this long (Drive restarting) before it is said
TIDY_EVERY = 3600
RECENT = 600  # files copied this recently may not be listed by ProPresenter yet

# (row) -> (names still being named, names passed through without a name)
Hold = Callable[[dict], "tuple[Iterable[str], Iterable[str]]"]


def _plural(n: int, word: str) -> str:
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _clock(t: float) -> str:
    lt = time.localtime(t)
    return "%d:%02d%s" % (lt.tm_hour % 12 or 12, lt.tm_min, "am" if lt.tm_hour < 12 else "pm")


def _list(names: list[str], shown: int = 3) -> str:
    if len(names) <= shown:
        return ", ".join(names)
    return "%s and %d more" % (", ".join(names[:shown]), len(names) - shown)


def _clear_path() -> Path:
    return config.CONFIG_DIR / "watch" / "clear.json"


def request_clear(path: str) -> None:
    """Clear them (the start screen's button, after the office emptied a Drive folder on
    purpose): the watcher sets aside that folder's copies at its next look."""
    try:
        data = json.loads(_clear_path().read_text("utf-8"))
    except (OSError, ValueError):
        data = []
    data = [p for p in data if isinstance(p, str)] if isinstance(data, list) else []
    config.write_json(_clear_path(), data + [path])


def _take_clears() -> list[str]:
    try:
        data = json.loads(_clear_path().read_text("utf-8"))
        _clear_path().unlink()
    except (OSError, ValueError):
        return []
    return [p for p in data if isinstance(p, str)] if isinstance(data, list) else []


def since_text(since: float, now: float) -> str:
    """"Since Friday", or "Since 9:12am" the same day."""
    if time.localtime(since)[:3] == time.localtime(now)[:3]:
        return "Since " + _clock(since)
    return "Since " + config.DAYS[time.localtime(since).tm_wday]


class Copies:
    """The local copies of every slides and as-is folder, kept by the watcher's looks.

    Args:
        say: shows a notification.
        log: writes a line to watch.log.
        started: when the watcher started.
        startup: started with the computer, so Google Drive may still be catching up.
    """

    def __init__(self, say: Callable[[str], None], log: Callable[[str], None], started: float, startup: bool):
        self.say, self.log = say, log
        self.started = started
        self.caught_up_at = None if startup else started
        self.prints: dict[str, dict[str, tuple[str, float]]] = {}  # folder key -> {name: (print, since)}
        self.activity = started  # when a file in a watched Drive folder last appeared or changed
        self.rows: dict[str, dict] = {}  # folder key -> what the last sync did, for status()
        self.missing_since: dict[str, float] = {}
        self.said: dict[str, str] = {}  # folder key -> the trouble last said about it
        self.next_tidy = 0.0
        self.passes = 0  # looks since Drive caught up

    def settled(self, now: float) -> bool:
        """Whether the start-up sync is done: Drive has caught up and every copy is in step
        (or SYNC_LIMIT has passed since, a service holding changes, say). Then the start-up
        note is said and the pre-service check runs."""
        if self.caught_up_at is None or not self.passes:
            return False
        return self.in_sync() or now - self.caught_up_at >= SYNC_LIMIT

    def caught_up(self, now: float, drive_up: bool | None, wait: float) -> bool:
        """Whether Google Drive has caught up since start-up (it stays so)."""
        if self.caught_up_at is None:
            settled = now - self.started >= wait and drive_up is not False and now - self.activity >= QUIET
            if settled or now - self.started >= CATCH_UP_LIMIT:
                self.caught_up_at = now
                self.log("Google Drive has caught up: copies may now be removed")
        return self.caught_up_at is not None

    def _settling(self, key: str, src: Path, now: float) -> set[str]:
        """Names of files in a Drive folder still changing (downloading): copied once they hold."""
        old, new, out = self.prints.get(key, {}), {}, set()
        try:
            files = known.visible(src)
        except OSError:
            return out
        for p in files:
            try:
                f = known.fingerprint(p)
            except OSError:
                continue
            was = old.get(p.name)
            new[p.name] = was if was and was[0] == f else (f, now)
            if new[p.name][1] == now and key in self.prints:
                self.activity = now  # not on the first look: everything is new to it then
            if now - new[p.name][1] < SETTLE:
                out.add(p.name)
        if key in self.prints and set(old) - set(new):
            self.activity = now
        self.prints[key] = new
        return out

    def tick(self, s: dict, now: float, *, hold: Hold, drive_up: bool | None, wait: float,
             beat: Callable[[], None] = lambda: None) -> None:
        """Sync every local copy once."""
        rows = s.get("copies") or []
        keys = {known.key(r["path"]) for r in rows}
        for k in [k for k in self.rows if k not in keys]:
            self.rows.pop(k)
            self.prints.pop(k, None)
        for path in _take_clears():
            self._clear(path, rows, now)
        service_end = config.service_until(s.get("service_times") or [], now)
        up = self.caught_up(now, drive_up, wait)
        may_remove = up and drive_up is not False
        for r in rows:
            k = known.key(r["path"])
            src = Path(r["path"])
            settling = self._settling(k, src, now) if src.is_dir() else set()
            naming, unnamed = hold(r) if r["rename"] else ((), ())
            naming = set(naming)
            res = mirror.sync(src, r["copy_to"], hold=naming | settling, unnamed=unnamed,
                              service=service_end is not None, may_remove=may_remove, now=now, beat=beat)
            if res["filled"]:  # a new copy filled with what was already in Drive: not news
                self.log("Filled %s's copy: %s" % (r["name"], _plural(len(res["filled"]), "file")))
            if any(res[x] for x in ("added", "updated", "removed", "renamed")):
                try:
                    mirror.note_changes(r["name"], res, now)
                except OSError as e:
                    self.log("Could not note what changed: %s" % e)
                self._log_changes(r, res)
            self.rows[k] = {"row": r, "result": res, "naming": len(naming), "settling": bool(settling - naming),
                            "service_end": service_end}
            self._trouble(r, k, res, now, wait)
        if up:
            self.passes += 1
        if now >= self.next_tidy:
            self.next_tidy = now + TIDY_EVERY
            gone = mirror.tidy_removed(now)
            if gone:
                self.log("Deleted removed copies older than %d days (%s)" % (mirror.REMOVED_DAYS, _plural(gone, "day")))

    def _log_changes(self, r: dict, res: dict) -> None:
        for kind in ("added", "updated", "removed"):
            if res[kind]:
                self.log("%s %s: %s" % (kind.capitalize(), r["name"], ", ".join(res[kind])))
        for old, new in res["renamed"]:
            self.log("Renamed in %s's copy: %s -> %s" % (r["name"], old, new))

    def _trouble(self, r: dict, k: str, res: dict, now: float, wait: float) -> None:
        """Say once what stops a local copy (a Drive folder gone, a copy that can't be
        written, files that couldn't be copied), and again only after it cleared."""
        state = res["state"]
        if state in ("missing", "unreadable"):
            since = self.missing_since.setdefault(k, now)
            # a folder being named has the renamer's own notice; an as-is folder gets this one
            if r["rename"] or now - self.started < wait + MISSING_GRACE or now - since < MISSING_GRACE:
                return
            what = "can't find" if state == "missing" else "can't open"
            text = ("Smart Explorer %s %s in Google Drive. ProPresenter keeps what it has; check Google Drive "
                    "is running and signed in." % (what, r["name"]))
        else:
            self.missing_since.pop(k, None)
            if state == "nocopy":
                text = ("Smart Explorer can't write to %s, ProPresenter's copy of %s: %s."
                        % (r["copy_to"], r["name"], res.get("why", "")))
            elif res["failed"]:
                names = [f["name"] for f in res["failed"] if f["name"]]
                text = "Couldn't copy %s to ProPresenter's copy of %s: %s. Smart Explorer tries again by itself." % (
                    _list(names) or "the list of copied files", r["name"], res["failed"][0]["why"])
            else:
                if self.said.pop(k, None):
                    self.log("Cleared: %s's copy" % r["name"])
                return
        if self.said.get(k) != text:
            self.said[k] = text
            self.log(text)
            self.say(text)

    def _clear(self, path: str, rows: list[dict], now: float) -> None:
        r = next((r for r in rows if known.key(r["path"]) == known.key(path)), None)
        if not r:
            return
        try:
            n = mirror.clear(r["copy_to"], now)
        except OSError as e:
            self.log("Could not clear %s's copy: %s" % (r["name"], e))
            return
        self.log("Cleared %s's copy: %s set aside" % (r["name"], _plural(n, "file")))

    def status(self, now: float | None = None) -> list[dict]:
        """One entry per local copy for the start screen: {"name", "path", "copy_to",
        "state" (ok/warn/work/bad), "short" (a word or two), "text", "count", "unnamed",
        "clear" (the Drive folder is empty: offer Clear them), "in_sync"}."""
        out = []
        for e in self.rows.values():
            r, res = e["row"], e["result"]
            held, n = res["held"], res["count"]
            unnamed = mirror.unnamed_copies(r["copy_to"]) if res["state"] == "ok" else []
            base = {"name": r["name"], "path": r["path"], "copy_to": r["copy_to"], "count": n,
                    "unnamed": unnamed, "clear": False, "in_sync": res["in_sync"]}
            out.append(dict(base, **self._words(e, res, held, n, unnamed)))
        return out

    @staticmethod
    def _words(e: dict, res: dict, held: dict, n: int, unnamed: list[str]) -> dict:
        state = res["state"]
        if state == "missing":
            return {"state": "bad", "short": "Folder missing",
                    "text": "Can't find the folder in Google Drive. ProPresenter keeps what it has"}
        if state == "unreadable":
            return {"state": "bad", "short": "Can't open", "text": "Can't open the folder in Google Drive"}
        if state == "nocopy":
            return {"state": "bad", "short": "Can't copy", "text": "Can't write to the local copy: %s" % res.get("why", "")}
        if res["failed"]:
            return {"state": "bad", "short": "Copy failed", "text": "%s couldn't be copied: %s" % (
                _plural(len(res["failed"]), "file"), res["failed"][0]["why"])}
        if held["empty"]:
            return {"state": "warn", "short": "Drive folder empty", "clear": True,
                    "text": "The Drive folder is empty. ProPresenter keeps its %s until you clear them"
                            % _plural(held["empty"], "file")}
        if e["naming"]:
            return {"state": "work", "short": "Naming %d" % e["naming"],
                    "text": "%s being named, then copied" % _plural(e["naming"], "new file")}
        if e["settling"] or held["naming"]:
            return {"state": "work", "short": "Copying", "text": "Waiting for files to finish downloading"}
        if held["service"]:
            end = e.get("service_end")
            return {"state": "work", "short": "Waits for the service",
                    "text": "%s wait%s until the service ends%s" % (
                        _plural(held["service"], "change"), "s" if held["service"] == 1 else "",
                        " at " + _clock(end) if end else "")}
        if held["drive"]:
            return {"state": "work", "short": "Drive catching up",
                    "text": "%s removed from Drive: removed here once Google Drive has caught up"
                            % _plural(held["drive"], "file")}
        if unnamed:
            return {"state": "warn", "short": "%d unnamed" % len(unnamed),
                    "text": "%s copied without a name: %s. Name %s in Drive and the copy follows" % (
                        _plural(len(unnamed), "file"), _list(unnamed), "it" if len(unnamed) == 1 else "them")}
        return {"state": "ok", "short": "In sync", "text": "%s, in step with Google Drive" % _plural(n, "file")}

    def in_sync(self) -> bool:
        """Whether every local copy is in step, nothing waiting and nothing failed."""
        return all(e["result"]["in_sync"] for e in self.rows.values())

    def files(self, now: float) -> list[dict]:
        """For the ProPresenter check: [{"name", "files": [stems], "recent": [stems copied lately]}]."""
        out = []
        for e in self.rows.values():
            rec = mirror.record(e["row"]["copy_to"]).values()
            out.append({"name": e["row"]["name"], "files": [Path(x["name"]).stem for x in rec],
                        "recent": [Path(x["name"]).stem for x in rec if now - (x.get("at") or 0) < RECENT]})
        return out

    @staticmethod
    def summary(since: float, now: float) -> str | None:
        """The start-up note: "Since Friday: 1 new screen (Announcement - Camp), 1 updated.
        If you've already built the playlist in Runsheet Pilot, update it." None when nothing changed."""
        got = mirror.changes(now, since=since)
        if not got:
            return None
        by = {k: [c for c in got if c["kind"] == k] for k in ("new", "updated", "removed", "renamed")}
        parts = []
        if by["new"]:
            names = [c["name"] for c in by["new"]]
            parts.append("%s (%s)" % (_plural(len(names), "new screen"), _list(names)))
        for kind in ("updated", "removed", "renamed"):
            if by[kind]:
                parts.append("%d %s" % (len(by[kind]), kind))
        text = "%s: %s." % (since_text(since, now), ", ".join(parts))
        return text + " If you've already built the playlist in Runsheet Pilot, update it."
