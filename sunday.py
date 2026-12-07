"""The Sunday check on the start screen: is everything ready for the service?

One headline (Google Drive is catching up, Working on it, Ready, or the problems to fix),
one line per folder with a word or two (In sync, Naming 3, Waits for the service, Drive
folder empty, Folder missing, Loop up to date, Making video…), what changed in the last 7
days by day under the names ProPresenter shows, the start-up note ("Since Friday: …") and
the pre-service check's list. It shows what the background watcher reports and never more:
when the watcher isn't running or checking in, it says it can't tell.
Design: docs/superpowers/specs/2026-12-04-local-copies-design.md
"""
from __future__ import annotations

import time

import config
import mirror

STALE = 90  # seconds without a look from the watcher before the check can't tell
BAD = ("failed", "missing")
PAUSED = {"nokey": "no OpenRouter key", "key": "OpenRouter didn't accept the key",
          "credit": "out of OpenRouter credit", "limit": "this month's AI limit is reached",
          "connection": "can't reach OpenRouter"}
KINDS = {"new": "New", "updated": "Updated", "removed": "Removed", "renamed": "Renamed"}


def _clock(t: float) -> str:
    lt = time.localtime(t)
    return "%d:%02d%s" % (lt.tm_hour % 12 or 12, lt.tm_min, "am" if lt.tm_hour < 12 else "pm")


def _when(t: float, now: float) -> str:
    same_day = time.localtime(t)[:3] == time.localtime(now)[:3]
    return _clock(t) if same_day else "%s %s" % (time.strftime("%a", time.localtime(t)), _clock(t))


def _plural(n: int, word: str) -> str:
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _day(t: float, now: float) -> str:
    """"Today", "Yesterday" or "Friday 5 Dec"."""
    d, today = time.localtime(t), time.localtime(now)
    if d[:3] == today[:3]:
        return "Today"
    if d[:3] == time.localtime(now - 86400)[:3]:
        return "Yesterday"
    return "%s %d %s" % (config.DAYS[d.tm_wday], d.tm_mday, time.strftime("%b", d))


def changes_by_day(now: float) -> list[dict]:
    """What reached ProPresenter's copies in the last 7 days, newest day first:
    [{"day", "items": [{"kind", "label", "name", "old"?, "folder", "when"}]}]."""
    days: dict[str, list[dict]] = {}
    for c in reversed(mirror.changes(now)):
        item = {"kind": c["kind"], "label": KINDS.get(c["kind"], c["kind"]), "name": c["name"],
                "folder": c.get("folder", ""), "when": _clock(c["t"])}
        if c.get("old"):
            item["old"] = c["old"]
        days.setdefault(_day(c["t"], now), []).append(item)
    return [{"day": d, "items": items} for d, items in days.items()]


def _copy_row(r: dict, live: dict | None, note: dict | None, problems: set[str]) -> dict:
    """A slides or as-is folder: what its local copy is doing, from the watcher's report."""
    row = {"name": r["name"], "path": r["path"], "copy_to": r["copy_to"]}
    if not live:
        return dict(row, state="work", short="Checking", text="Not looked at yet")
    out = dict(row, state=live["state"], short=live["short"], text=live["text"], clear=live.get("clear", False),
               unnamed=live.get("unnamed", []))
    paused = next((PAUSED[p] for p in PAUSED if p in problems), None)
    if live["short"].startswith("Naming") and paused:
        out.update(state="bad", short="Paused", text="%s: %s" % (live["text"], paused))
    if note and note.get("state") == "stuck" and out["state"] in ("ok", "work"):
        out.update(state="warn", short="Can't rename", text=note["text"])
    parts = [note["text"]] if note and note.get("text") and note["text"] != out["text"] else []
    parts.append("ProPresenter links " + r["copy_to"])
    out["detail"] = " · ".join(parts)
    return out


def _naming_row(r: dict, note: dict | None) -> dict:
    """A folder named but not copied (also made into a loop): only the naming to report."""
    if not note:
        return {"name": r["name"], "state": "work", "short": "Checking", "text": "Not looked at yet"}
    state = {"watching": "ok", "missing": "bad", "paused": "bad", "stuck": "warn"}.get(note["state"], "work")
    short = {"ok": "Named", "bad": "Folder missing" if note["state"] == "missing" else "Paused",
             "warn": "Can't rename"}.get(state, "Naming")
    return {"name": r["name"], "state": state, "short": short, "text": note["text"]}


def _loop(r: dict, line: dict | None, rec: dict | None, now: float) -> dict:
    name = r["name"] + ".mp4"
    state, text = (line or {}).get("state", "none"), (line or {}).get("text", "Not made yet")
    if state in BAD:
        return {"name": name, "state": "bad", "text": text,
                "short": "Folder missing" if state == "missing" else "Video failed"}
    if state == "empty":
        return {"name": name, "state": "warn", "text": "Its folder is empty, so there's no video", "short": "Empty"}
    if state != "ok":
        short = {"rendering": "Making video…", "held": "Waits for the service", "none": "Not made yet"}.get(state, "Waiting")
        return {"name": name, "state": "work", "text": text if state != "none" else "Not made yet", "short": short}
    made = (rec or {}).get("made") or 0
    return {"name": name, "state": "ok", "short": "Loop up to date",
            "text": "Video made %s, %s" % (_when(made, now), _plural((rec or {}).get("screens", 0), "screen"))}


def _headline(rows: list[dict]) -> tuple[str, str]:
    count = {s: sum(r["state"] == s for r in rows) for s in ("bad", "warn", "work")}
    if count["bad"]:
        return "bad", "A problem to fix" if count["bad"] == 1 else "%d problems to fix" % count["bad"]
    if count["warn"]:
        return "warn", "One thing to check" if count["warn"] == 1 else "%d things to check" % count["warn"]
    if count["work"]:
        return "work", "Working on it"
    return "ok", "Ready for the service"


def check(settings: dict, status: dict | None, running: bool, starting: bool, lines: dict, recs: dict,
          now: float, has_key: bool = True) -> dict:
    """{"state": ok/warn/work/bad/unknown/off, "headline", "rows": [{"name", "state", "short",
    "text", "detail"?, "clear"?, "unnamed"?, "path"?, "copy_to"?}], "changes": changes_by_day(),
    "banner": the start-up note or None, "check": the pre-service check or None}.
    lines: loopwatch.lines(); recs: loopwatch.records(); has_key: an OpenRouter key is saved."""
    if not settings["enabled"] or not settings["rows"]:
        return {"state": "off"}
    status = status or {}
    live = running and now - (status.get("heartbeat") or 0) <= STALE
    problems = {p.split("|")[0] for p in status.get("problems") or []} if live else set()
    copies = {config.folder_key(c.get("path", "")): c for c in status.get("copies") or []
              if isinstance(c, dict)} if live else {}
    notes = {config.folder_key(k): v for k, v in (status.get("folder_states") or {}).items()
             if isinstance(v, dict)} if live else {}
    rows = []
    if not has_key and any(r["rename"] for r in settings["rows"]):  # not only once a file waits for it
        rows.append({"name": "AI naming", "state": "bad", "short": "No key",
                     "text": "There's no OpenRouter key, so new files can't be named. Add one in Settings"})
    if "drive" in problems:
        rows.append({"name": "Google Drive", "state": "bad", "text": "Isn't running, so new files can't arrive",
                     "short": "Not running"})
    for r in settings["rows"]:
        key = config.folder_key(r["path"])
        if r["copy_to"]:
            rows.append(_copy_row(r, copies.get(key), notes.get(key), problems))
        elif r["rename"]:
            rows.append(_naming_row(r, notes.get(key)))
        if r["render"]:
            rows.append(_loop(r, lines.get(key), recs.get(key), now))
    state, headline = _headline(rows)
    if not running and not starting:
        state, headline = "bad", "Smart Explorer isn't watching"
        for r in rows:
            if r["short"] == "Checking":
                r.update(short="Not watching", text="Smart Explorer isn't watching, so nothing is looked at")
    elif running and not live:
        quiet = now - (status.get("heartbeat") or 0)
        state = "unknown"
        headline = "Can't tell right now: Smart Explorer hasn't checked in for %d min" % max(1, round(quiet / 60))
    elif live and not status.get("caught_up") and state != "bad":
        state, headline = "work", "Google Drive is catching up"
    summary = status.get("summary") if live else None
    return {"state": state, "headline": headline, "rows": rows, "changes": changes_by_day(now),
            "banner": summary.get("text") if isinstance(summary, dict) else None,
            "check": status.get("check") if live and isinstance(status.get("check"), dict) else None}
