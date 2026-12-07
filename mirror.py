"""Local copies: the folders ProPresenter reads, kept in step with the Google Drive
folders the office uses.

Only Smart Explorer writes to a local copy. So Drive's quirks (online-only files, a
folder that looks empty while Drive restarts, a change made on the web arriving as
delete-and-add) never reach ProPresenter, a file reaches it only under its final name,
and nothing it reads is removed, replaced or renamed during a service. New files may
still arrive then: adding is safe.

What was copied is kept in ~/.smart-explorer/watch/copies.json, one entry per local
copy: each file's name and the print (size and modified time) of the Drive file it
came from. Only files in that record are ever removed. What changed is kept in
watch/changes.json for the start screen's "What changed" list.

Design: docs/superpowers/specs/2026-12-04-local-copies-design.md
"""
from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path
from typing import Callable, Iterable

import config
import drive
import known

REMOVED_DAYS = 30  # removed copies are kept this long, outside anything ProPresenter links
CHANGE_DAYS = 7  # the start screen's "What changed" goes back this far
CHUNK = 8 * 1024 * 1024  # bytes copied between heartbeats: a big video from Drive can take minutes
CLOUD = ("onedrive", "dropbox", "icloud drive", "mobile documents", "cloudstorage", "box sync")


def default_folder(name: str) -> Path:
    """Where a folder's local copy goes unless it is changed (see config.default_copy_folder)."""
    return config.default_copy_folder(name)


def in_cloud(path: str | Path) -> bool:
    """Whether a folder is synced by Google Drive, OneDrive, Dropbox or iCloud: a local
    copy there would be uploaded, and the office would see every file twice."""
    if drive.is_drive_folder(path):
        return True
    parts = [p.lower() for p in re.split(r"[\\/]", str(path or "")) if p]
    return any(p.startswith(c) for p in parts for c in CLOUD)


def removed_dir() -> Path:
    """Where removed copies wait REMOVED_DAYS: Smart Explorer's own folder, so no smart
    playlist can ever pick them up again."""
    return config.CONFIG_DIR / "removed"


def _record_path() -> Path:
    return config.CONFIG_DIR / "watch" / "copies.json"


def _changes_path() -> Path:
    return config.CONFIG_DIR / "watch" / "changes.json"


def _read(path: Path) -> object:
    import json

    try:
        return json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None


def _records() -> dict:
    data = _read(_record_path())
    return data if isinstance(data, dict) else {}


def record(dst: str | Path) -> dict[str, dict]:
    """The files Smart Explorer copied into a local copy: lower-case name -> {"name",
    "print", "at", "unnamed"?}."""
    e = _records().get(known.key(dst))
    files = e.get("files") if isinstance(e, dict) else None
    return {k: v for k, v in (files or {}).items() if isinstance(v, dict) and isinstance(v.get("name"), str)}


def _save_record(dst: Path, files: dict[str, dict], base: Iterable[str] = ()) -> None:
    data = _records()
    data[known.key(dst)] = dict({"files": files}, **({"base": sorted(base)} if base else {}))
    config.write_json(_record_path(), data)


def _copy(src: Path, part: Path, beat: Callable[[], None]) -> None:
    """Copy in chunks, calling beat between them, so a long copy from Drive doesn't look
    like a watcher that stopped. Keeps the modified time, as Finder and Explorer do."""
    last = time.monotonic()
    with open(src, "rb") as fin, open(part, "wb") as fout:
        while True:
            buf = fin.read(CHUNK)
            if not buf:
                break
            fout.write(buf)
            if time.monotonic() - last > 10:
                beat()
                last = time.monotonic()
    shutil.copystat(src, part)


def _put(src: Path, final: Path, replace: bool, beat: Callable[[], None]) -> None:
    """Copy src to final through `<name>.part`, a name ProPresenter doesn't import, so it
    never sees half a file. A new file never replaces one that appeared meanwhile.

    Replacing an existing copy (the office changed a file) swaps the new one in with one
    os.replace, as loop videos are. Whether ProPresenter's playlists keep an entry through
    that is rig test 1 in the design; this is the one place to change if they don't."""
    part = final.with_name(final.name + ".part")
    try:
        _copy(src, part, beat)
        if replace:
            os.replace(part, final)
        elif final.exists():
            raise FileExistsError("a file with this name appeared in the local copy")
        else:
            os.rename(part, final)
    except OSError:
        try:
            part.unlink()
        except OSError:
            pass
        raise


def _set_aside(path: Path, folder_name: str, now: float) -> None:
    """Move a removed copy out of ProPresenter's sight, into removed/<date>/<folder>."""
    day = time.strftime("%Y-%m-%d", time.localtime(now))
    target = removed_dir() / day / folder_name
    target.mkdir(parents=True, exist_ok=True)
    dest, n = target / path.name, 2
    while dest.exists():
        dest, n = target / ("%s (%d)%s" % (path.stem, n, path.suffix)), n + 1
    try:
        os.rename(path, dest)
    except OSError:  # another disk: copy, then delete
        shutil.copy2(path, dest)
        os.remove(path)


def _same(a: Path, b: Path, edge: int = 1024 * 1024) -> bool:
    """Whether two files hold the same content, judged by size and their first and last
    megabyte: enough to tell a renamed file from a new one that happens to share a print."""
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        with open(a, "rb") as fa, open(b, "rb") as fb:
            if fa.read(edge) != fb.read(edge):
                return False
            size = a.stat().st_size
            if size > edge:
                fa.seek(max(size - edge, 0))
                fb.seek(max(size - edge, 0))
                return fa.read() == fb.read()
        return True
    except OSError:
        return False


def _why(e: OSError) -> str:
    if isinstance(e, PermissionError):
        return "it's open in another program, or Smart Explorer isn't allowed to change it"
    if isinstance(e, FileExistsError):
        return "a different file with this name is already in the local copy"
    return e.strerror or str(e)


def sync(src: str | Path, dst: str | Path, *, hold: Iterable[str] = (), unnamed: Iterable[str] = (),
         service: bool = False, may_remove: bool = True, now: float | None = None,
         beat: Callable[[], None] = lambda: None) -> dict:
    """Bring a local copy in step with its Drive folder, once.

    Args:
        src: the Drive folder the office uses.
        dst: its local copy, the folder ProPresenter's smart playlist links.
        hold: names of files not ready to copy yet: still being named, or still changing
            (downloading). A held file is never copied or swapped in, and a copy it was
            renamed from is kept until it is ready.
        unnamed: names that pass through without a proper name (naming failed for 30 min).
        service: a service is on: only new files are copied.
        may_remove: False until Google Drive has caught up, or while it isn't running.

    Returns a dict: "state" ("ok", "missing", "unreadable" or "nocopy"), the file names
    "added", "updated", "removed" and "renamed" ([old, new]), "failed" ([{"name", "why"}]),
    "filled" (copied, but already in Drive when the copy was set up: not news),
    "held" (counts by reason: naming, service, empty, drive), "count" (files in Drive),
    and "in_sync" (nothing waiting, nothing failed).
    """
    now = time.time() if now is None else now
    src, dst = Path(src), Path(dst)
    held = {"naming": 0, "service": 0, "empty": 0, "drive": 0}
    out = {"state": "ok", "added": [], "filled": [], "updated": [], "removed": [], "renamed": [], "failed": [],
           "held": held, "count": 0, "in_sync": False}
    if not src.is_dir():
        return dict(out, state="missing")
    try:
        files = known.visible(src)
    except OSError:
        return dict(out, state="unreadable")
    try:
        dst.mkdir(parents=True, exist_ok=True)
        here = {p.name.lower(): p for p in dst.iterdir() if p.is_file() and not p.name.endswith(".part")}
    except OSError as e:
        return dict(out, state="nocopy", why=_why(e))
    source: dict[str, tuple[Path, str]] = {}
    for p in files:
        try:
            source[p.name.lower()] = (p, known.fingerprint(p))
        except OSError:  # gone since the folder was listed
            pass
    out["count"] = len(source)
    hold = {n.lower() for n in hold} & set(source)
    unnamed = {n.lower() for n in unnamed}
    rec = record(dst)
    entry = _records().get(known.key(dst))
    # what Drive held when the copy was set up: copied as the first fill, not as news
    base = set(source) if entry is None else set(entry.get("base") or []) if isinstance(entry, dict) else set()
    base_before = set(base)
    before = {k: dict(v) for k, v in rec.items()}
    held["naming"] = len(hold - set(rec))

    def fail(name: str, e: OSError) -> None:
        out["failed"].append({"name": name, "why": _why(e)})

    # Renamed in Drive (by hand, or only its case): the same print under another name.
    # A rename keeps ProPresenter's media item (tested 1 Dec 2026), unlike remove-and-add.
    fresh = {n: f for n, (_, f) in source.items() if n not in rec}
    by_print = {f: n for n, f in fresh.items()}
    left, taken = set(), set()  # old names dealt with (not removes), new names dealt with (not adds)
    for old in list(rec):
        if old in source and rec[old]["name"] == source[old][0].name:
            continue  # still there under the same name
        new = old if old in source else by_print.get(rec[old].get("print"))
        if not new or new in taken or old not in here or (new != old and not _same(source[new][0], here[old])):
            continue  # really gone (removed below), or its copy is missing (copied again below)
        left.add(old)
        taken.add(new)
        if new in hold:
            continue  # renamed, but not settled yet: the copy waits under its old name
        if service:
            held["service"] += 1
            continue
        name, was = source[new][0].name, rec[old]["name"]
        try:
            os.rename(here.pop(old), dst / name)
        except OSError as e:
            fail(was, e)
            continue
        entry = dict(rec.pop(old), name=name)
        entry.pop("unnamed", None)  # given a name by hand: no longer "copied without a name"
        rec[new], here[new] = entry, dst / name
        out["renamed"].append([was, name])

    # Deleted in Drive. Never while Drive isn't settled, during a service, or when the
    # Drive folder is completely empty: that is far more often Drive restarting than
    # the office clearing a folder, and then ProPresenter keeps its copy.
    gone = [n for n in rec if n not in source and n not in left]
    if gone:
        if not source:
            held["empty"] = len(gone)
        elif not may_remove:
            held["drive"] = len(gone)
        elif service:
            held["service"] += len(gone)
        else:
            for n in gone:
                try:
                    if n in here:
                        _set_aside(here[n], dst.name, now)
                    out["removed"].append(rec.pop(n)["name"])
                except OSError as e:
                    fail(rec[n]["name"], e)

    # Changed in Drive under the same name.
    for n, (p, f) in source.items():
        if n in taken or n not in rec or n not in here or rec[n].get("print") == f:
            continue
        if n in hold:  # still changing (downloading): swapped in once it has settled
            held["naming"] += 1
            continue
        if service:
            held["service"] += 1
            continue
        try:
            _put(p, here[n], True, beat)
            rec[n] = dict(rec[n], print=f, at=now)
            out["updated"].append(p.name)
        except OSError as e:
            fail(p.name, e)

    # New in Drive, or a copy someone deleted from the local copy. Adding is safe during a service.
    for n, (p, f) in source.items():
        if n in hold or n in taken or (n in rec and n in here):
            continue
        try:
            if n in here:  # already there, not copied by Smart Explorer (0.8's drop folders, by hand)
                if here[n].stat().st_size != p.stat().st_size:
                    raise FileExistsError("a different file with this name is already in the local copy")
            else:
                _put(p, dst / p.name, False, beat)
                if n not in rec:  # a copy put back is not news
                    out["filled" if n in base else "added"].append(p.name)
            rec[n] = dict(rec.get(n, {}), name=p.name, print=f, at=now)
            base.discard(n)
            if n in unnamed:
                rec[n]["unnamed"] = True
        except OSError as e:
            fail(p.name, e)
    base &= set(source)  # gone from Drive before it was copied
    try:
        if rec != before or base != base_before or entry is None:  # synced every few seconds
            _save_record(dst, rec, base)
    except OSError as e:
        out["failed"].append({"name": "", "why": "the record of copied files couldn't be saved: %s" % _why(e)})
    out["in_sync"] = not out["failed"] and not any(held.values())
    return out


def unnamed_copies(dst: str | Path) -> list[str]:
    """Files copied across without a proper name (naming failed for 30 minutes)."""
    return sorted((e["name"] for e in record(dst).values() if e.get("unnamed")), key=str.lower)


def clear(dst: str | Path, now: float | None = None) -> int:
    """Clear them: remove every copied file from a local copy, after the office emptied its
    Drive folder on purpose. Returns how many were set aside."""
    now = time.time() if now is None else now
    dst = Path(dst)
    rec, n = record(dst), 0
    for k in list(rec):
        path = dst / rec[k]["name"]
        if path.is_file():
            _set_aside(path, dst.name, now)
            n += 1
        del rec[k]
    _save_record(dst, rec)
    return n


def forget(dst: str | Path) -> None:
    """Drop the record of a local copy no longer used (its folder was removed from Smart Explorer)."""
    data = _records()
    if data.pop(known.key(dst), None) is not None:
        config.write_json(_record_path(), data)


def tidy_removed(now: float | None = None) -> int:
    """Delete removed copies older than REMOVED_DAYS. Returns how many days' folders went."""
    now = time.time() if now is None else now
    cutoff = time.strftime("%Y-%m-%d", time.localtime(now - REMOVED_DAYS * 86400))
    gone = 0
    try:
        days = [d for d in removed_dir().iterdir() if d.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.name)]
    except OSError:
        return 0
    for d in days:
        if d.name < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            gone += 1
    return gone


# What changed: the start screen's list, by day.

def note_changes(folder: str, result: dict, now: float) -> int:
    """Keep what a sync changed in ProPresenter's copy, for the "What changed" list.
    Returns how many changes were noted."""
    stem = lambda name: Path(name).stem
    new = ([{"kind": "new", "name": stem(n)} for n in result.get("added", [])]
           + [{"kind": "updated", "name": stem(n)} for n in result.get("updated", [])]
           + [{"kind": "removed", "name": stem(n)} for n in result.get("removed", [])]
           + [{"kind": "renamed", "name": stem(b), "old": stem(a)} for a, b in result.get("renamed", [])])
    if not new:
        return 0
    keep = changes(now, days=CHANGE_DAYS + 1)
    keep += [dict(c, t=now, folder=folder) for c in new]
    config.write_json(_changes_path(), keep)
    return len(new)


def changes(now: float | None = None, days: int = CHANGE_DAYS, since: float | None = None) -> list[dict]:
    """The changes of the last `days` days (or since a moment), oldest first:
    [{"t", "folder", "kind": "new"|"updated"|"removed"|"renamed", "name", "old"?}]."""
    now = time.time() if now is None else now
    start = now - days * 86400 if since is None else since
    data = _read(_changes_path())
    out = [c for c in data if isinstance(c, dict) and isinstance(c.get("t"), (int, float))
           and isinstance(c.get("name"), str)] if isinstance(data, list) else []
    return sorted((c for c in out if c["t"] > start), key=lambda c: c["t"])
