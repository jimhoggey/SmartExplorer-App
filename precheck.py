"""The pre-service check: one list of ✅/❌ lines on the start screen, made after the
start-up sync and on Check now. Read-only: it looks, it never changes anything, and
ProPresenter is only asked (propresenter.check).

A line's "ok" is True (✅), False (❌: something to fix) or None (➖: can't tell, or
not done yet, which is not a failure).
Design: docs/superpowers/specs/2026-12-04-local-copies-design.md, "The pre-service check".
"""
from __future__ import annotations

import time
from typing import Callable

NEARLY = 0.8  # of the monthly limit: said as "nearly reached"


def _drive(drive_up: bool | None) -> list[dict]:
    if drive_up is None:
        return []  # no folder is in Google Drive, or it can't tell: nothing to say
    if drive_up:
        return [{"ok": True, "text": "Google Drive is running"}]
    return [{"ok": False, "text": "Google Drive isn't running: open it, then click Check now"}]


def _copy(c: dict) -> dict:
    name = c["name"]
    if c["state"] == "ok":
        return {"ok": True, "text": "%s: %s" % (name, c["text"])}
    if c["state"] == "work":
        return {"ok": None, "text": "%s: %s" % (name, c["text"])}
    return {"ok": False, "text": "%s: %s" % (name, c["text"])}


def _loop(l: dict) -> dict:
    name = l.get("name") or "Loop video"
    state, text = l.get("state"), l.get("text") or ""
    if state == "ok":
        return {"ok": True, "text": "%s: %s" % (name, text or "up to date")}
    if state in ("failed", "missing"):
        return {"ok": False, "text": "%s: %s" % (name, text)}
    if state == "empty":
        return {"ok": False, "text": "%s: its folder is empty, so there's no video" % name}
    return {"ok": None, "text": "%s: %s" % (name, text or "not made yet")}


def _money(problems: set[str], spent: float, limit: float) -> dict:
    if "credit" in problems:
        return {"ok": False, "text": "OpenRouter is out of credit: new files can't be named. Add credit at openrouter.ai"}
    if problems & {"key", "nokey"}:
        return {"ok": False, "text": "OpenRouter's key is missing or wasn't accepted: fix it in Settings"}
    if spent >= limit:
        return {"ok": False, "text": "This month's AI limit ($%.2f) is reached: raise it in Settings" % limit}
    if spent >= NEARLY * limit:
        return {"ok": None, "text": "This month's AI limit is nearly reached ($%.2f of $%.2f)" % (spent, limit)}
    return {"ok": True, "text": "AI credit and this month's limit have room"}


def run(*, drive_up: bool | None, copies: list[dict], loops: list[dict], problems: set[str], spent: float,
        limit: float, ask_propresenter: Callable[[], dict], now: float | None = None) -> dict:
    """The check, once. Never raises for ProPresenter: propresenter.check doesn't.

    Args:
        drive_up: whether Google Drive is running (None: can't tell, or no folder is in Drive).
        copies: copywatch.Copies.status().
        loops: [{"name", "state", "text"}], one per loop video.
        problems: the watcher's problem kinds ("credit", "key", …).
        spent, limit: this month's AI spending and limit, in dollars.
        ask_propresenter: runs propresenter.check for the local copies.

    Returns {"at", "lines": [{"ok", "text"}], "bad": how many ❌, "propresenter": its result}.
    """
    lines = _drive(drive_up) + [_copy(c) for c in copies] + [_loop(l) for l in loops]
    pp = ask_propresenter()
    lines += pp.get("lines") or []
    lines.append(_money(problems, spent, limit))
    return {"at": time.time() if now is None else now, "lines": lines,
            "bad": sum(line["ok"] is False for line in lines), "propresenter": pp}
