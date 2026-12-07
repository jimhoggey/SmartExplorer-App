"""Is ProPresenter showing what Smart Explorer copied? The ProPresenter half of the pre-service check.

ProPresenter's smart playlists in its Media bin link Smart Explorer's local copies. Its network API
never says which folder a playlist links (there are no file paths in it), but it does say what each
playlist holds, by name, and a media item is named after its file's stem (12_close.png -> 12_close).
So a folder is linked by the media playlist whose names match its files.

Two things the API does that the check allows for:
- It lags. A new file can take minutes to show up (ProPresenter-CLI PROPRESENTER.md), so a file
  copied in the last 10 minutes counts as on its way, not missing.
- It pages. A media playlist answers 100 items at a time, through ?start=.

It only reads: nothing here changes ProPresenter. What the API returns was learned in Runsheet Pilot
(propresenter/media_bin.py, templates.py) and ProPresenter-CLI (core/resolve.py).
Design: docs/superpowers/specs/2026-12-04-local-copies-design.md
"""
import csv
import http.client
import itertools
import json
import os
import plistlib
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

HOST = "127.0.0.1"
TIMEOUT = 5  # seconds per request; ProPresenter on this computer answers in well under one
PAGE = 100  # ProPresenter answers a media playlist 100 items at a time
MAX_ITEMS = 10_000  # stops a playlist whose pages never end
MAX_BYTES = 16 * 1024 * 1024
NOT_OPEN = "ProPresenter isn't open"
NETWORK_OFF = "ProPresenter is open, but its network doesn't answer. Turn on Network in ProPresenter's settings"
CANT_FIND = "Can't find ProPresenter. Is it open, with Network turned on in its settings?"
ASK_TIMEOUT = 2  # seconds for GET /version: a port being tried may not be ProPresenter's API at all
PROGRAM = {"darwin": "ProPresenter", "win32": "ProPresenter.exe"}  # the app itself, not its helpers
UNNAMED = "Unnamed playlist"
SHOWN = 3  # file names spelled out in a line before "and 2 more"

MAC_PREFS = Path("Library") / "Preferences" / "com.renewedvision.propresenter.plist"
_PORT_RE = re.compile(r'networkPort"?\s*(?:[:=]|</key>\s*<(?:integer|string)>)\s*"?(\d{1,5})(?!\d)')
_OFF_RE = re.compile(r'networkEnabled"?\s*(?:[:=]\s*"?(?:false|0)\b|</key>\s*<false\s*/>)', re.IGNORECASE)

# ProPresenter is on this computer: a proxy set up for the internet must never sit in between.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Unavailable(Exception):
    """ProPresenter isn't open, its network API is off, or there's no port to ask. Not a failed check."""


class Unreadable(ValueError):
    """ProPresenter answered, but not in the shape the check knows."""


# ---- Where ProPresenter listens ----

def _as_port(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    return value if isinstance(value, int) and 1 <= value <= 65535 else None


def _from_text(text):
    """(port, enabled) from a preferences file's text: JSON, an XML plist, or key=value lines."""
    data = None
    try:
        data = json.loads(text)
    except ValueError:
        if "<plist" in text:
            try:
                data = plistlib.loads(text.encode("utf-8"))
            except Exception:
                data = None
    if isinstance(data, dict) and "networkPort" in data:
        enabled = data.get("networkEnabled")
        return _as_port(data.get("networkPort")), None if enabled is None else bool(enabled)
    m = _PORT_RE.search(text)
    if not m:
        return None, None
    # Only an explicit "off" counts: a file that doesn't say isn't taken to mean the API is off.
    return _as_port(m.group(1)), False if _OFF_RE.search(text) else None


def _mac_prefs(home):
    try:
        with (home / MAC_PREFS).open("rb") as fh:
            data = plistlib.load(fh)
    except Exception:
        return None, None
    if not isinstance(data, dict):
        return None, None
    enabled = data.get("networkEnabled")
    return _as_port(data.get("networkPort")), None if enabled is None else bool(enabled)


def _small_file(path):
    try:
        return path.is_file() and path.stat().st_size <= 1_000_000
    except OSError:
        return False


def _windows_prefs(env):
    """Windows ProPresenter keeps the same two keys in a file under %APPDATA%\\RenewedVision\\ProPresenter.
    Which file has moved between versions and couldn't be checked from a Mac, so the folder and the
    folders just inside it are searched for the keys, files with "pref" in their name first."""
    appdata = (env or {}).get("APPDATA") or ""
    if not appdata:
        return None, None
    root = Path(appdata) / "RenewedVision" / "ProPresenter"
    found = []
    try:
        top = list(itertools.islice(root.iterdir(), 200))
    except OSError:
        return None, None
    for p in top:
        found.append(p)
        try:
            if p.is_dir():
                found.extend(itertools.islice(p.iterdir(), 200))
        except OSError:
            continue
    files = [p for p in found if _small_file(p)]
    files.sort(key=lambda p: ("pref" not in str(p.relative_to(root)).lower(), len(p.parts), str(p).lower()))
    for p in files[:60]:
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "networkPort" in text:
            port, enabled = _from_text(text)
            if port:
                return port, enabled
    return None, None


def find_port(saved=None, platform=None, home=None, env=None):
    """The port ProPresenter's network API listens on, or None.

    A port saved in Smart Explorer's settings wins: someone typed it. Otherwise ProPresenter's own
    preferences on this computer say. None when neither does, or when the preferences say the network
    API is off (then nothing would answer). ProPresenter picks its own port, so there's no guessing.
    platform, home and env are for tests. Never raises."""
    try:
        port = _as_port(saved)
        if port:
            return port
        platform = platform or sys.platform
        if platform == "darwin":
            port, enabled = _mac_prefs(Path.home() if home is None else Path(home))
        elif platform == "win32":
            port, enabled = _windows_prefs(os.environ if env is None else env)
        else:
            return None
        return None if enabled is False else port
    except Exception:
        return None


def base_url(port):
    """The address to pass as `base`, or None without a port."""
    port = _as_port(port)
    return "http://%s:%d" % (HOST, port) if port else None


# ---- Finding ProPresenter by itself ----

_last_port = None  # where ProPresenter last answered: asked first next time


def _output(cmd, run):
    """A command's output as text, or None when it couldn't run. No console window on Windows."""
    try:
        r = run(cmd, capture_output=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    out = r.stdout or b""
    return out.decode("utf-8", "replace") if isinstance(out, bytes) else str(out)


def _pids(platform, run):
    """ProPresenter's process ids: [] when it isn't running, None when this computer can't tell."""
    program = PROGRAM.get(platform)
    if not program:
        return None
    if platform == "win32":
        out = _output(["tasklist", "/FI", "IMAGENAME eq " + program, "/FO", "CSV", "/NH"], run)
        if out is None:
            return None
        # "ProPresenter.exe","4321","Console","1","812,344 K"; nothing running: a line saying so
        return [int(row[1]) for row in csv.reader(out.splitlines())
                if len(row) > 1 and row[0].strip().lower() == program.lower() and row[1].strip().isdigit()]
    out = _output(["pgrep", "-x", program], run)  # -x: "ProPresenter Helper" doesn't count
    return None if out is None else [int(p) for p in out.split() if p.isdigit()]


def _listening(pids, platform, run):
    """The TCP ports these processes listen on, lowest first."""
    if not pids:
        return []
    ports = set()
    if platform == "win32":
        # "  TCP    0.0.0.0:55416    0.0.0.0:0    LISTENING    4321": the state word is translated on
        # Windows in other languages, so a listening line is told by its remote port 0 instead.
        for line in (_output(["netstat", "-ano", "-p", "TCP"], run) or "").splitlines() + \
                (_output(["netstat", "-ano", "-p", "TCPv6"], run) or "").splitlines():
            parts = line.split()
            if (len(parts) == 5 and parts[0].upper() == "TCP" and parts[2].endswith(":0")
                    and parts[4].isdigit() and int(parts[4]) in pids):
                ports.add(parts[1].rsplit(":", 1)[-1])
    else:
        out = _output(["lsof", "-nP", "-a", "-iTCP", "-sTCP:LISTEN", "-p", ",".join(map(str, pids)), "-Fn"], run)
        for line in (out or "").splitlines():
            if line.startswith("n"):  # n*:59558, n127.0.0.1:59558, n[::1]:59558
                ports.add(line.rsplit(":", 1)[-1])
    return sorted(p for p in (_as_port(x) for x in ports) if p)


def answers(port, get=None):
    """Does ProPresenter's network API answer on this port? Its GET /version names it."""
    base = base_url(port)
    if not base:
        return False
    try:
        data = (get or _get)(base + "/version", ASK_TIMEOUT)
    except Exception:
        return False
    return isinstance(data, dict) and (
        "propresenter" in str(data.get("host_description", "")).lower() or "api_version" in data)


def locate(saved=None, get=None, platform=None, home=None, env=None, run=None):
    """Where ProPresenter's network API answers on this computer, found by itself.

    Asks, in turn: the port typed in Settings, the port it answered on last time, the port in
    ProPresenter's own preferences, then every port the running ProPresenter listens on. Only a
    port where ProPresenter answers GET /version counts, so a wrong guess never sticks, and a
    typed port that has gone stale is overruled by the one that works.

    Returns {"port": int or None, "typed": the typed port answered, "open": ProPresenter is
    running (True/False, None when this computer can't tell), "text": what happened, for people}.
    get and run are for tests (run is subprocess.run). Never raises."""
    platform = platform or sys.platform
    saved = _as_port(saved)
    tried = set()

    def ask(port):
        if not port or port in tried:
            return False
        tried.add(port)
        return answers(port, get)

    def found(port, typed=False):
        global _last_port
        _last_port = port
        if typed:
            text = "ProPresenter answers on port %d" % port
        elif saved:
            text = "Found ProPresenter on port %d (port %d, typed in Settings, didn't answer)" % (port, saved)
        else:
            text = "Found ProPresenter on port %d" % port
        return {"port": port, "typed": typed, "open": True, "text": text}

    try:
        if ask(saved):
            return found(saved, typed=True)
        for port in (_last_port, find_port(None, platform, home, env)):
            if ask(port):
                return found(port)
        pids = _pids(platform, run or subprocess.run)
        for port in _listening(pids, platform, run or subprocess.run):
            if ask(port):
                return found(port)
    except Exception:
        pids = None
    is_open = None if pids is None else bool(pids)
    return {"port": None, "typed": False, "open": is_open,
            "text": {True: NETWORK_OFF, False: NOT_OPEN}.get(is_open, CANT_FIND)}


# ---- Reading ProPresenter ----

def _get(url, timeout):
    with _OPENER.open(url, timeout=timeout) as r:
        body = r.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise Unreadable("the answer was over %d MB" % (MAX_BYTES // 1024 // 1024))
    return json.loads(body.decode("utf-8"))


def _fetch(get, url):
    """One request. Can't connect: Unavailable. Answered with an error or not JSON: Unreadable."""
    try:
        return (get or _get)(url, TIMEOUT)
    except (Unavailable, Unreadable):
        raise
    except urllib.error.HTTPError as e:  # before OSError: it is one, but ProPresenter did answer
        raise Unreadable("ProPresenter answered %s to %s" % (e.code, _path(url))) from None
    except (OSError, http.client.HTTPException) as e:  # refused, timed out, reset, not HTTP at all
        raise Unavailable("%s: %s" % (type(e).__name__, e)) from None
    except ValueError as e:  # not JSON
        raise Unreadable("%s didn't answer with JSON: %s" % (_path(url), e)) from None


def _path(url):
    return "/" + url.split("/", 3)[-1] if url.count("/") >= 3 else url


def _base(base):
    base = str(base or "").strip().rstrip("/")
    if not base:
        raise Unavailable("no port for ProPresenter")
    return base


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _key(value):
    """How names are compared: trimmed, case ignored."""
    return _text(value).casefold()


def _id(node):
    ident = node.get("id")
    return ident if isinstance(ident, dict) else {}


def _playlists(tree):
    """(uuid, name) for every playlist in a sidebar, folders opened at any depth.
    /v1/media/playlists marks a folder with "type": "group", /v1/playlists with "field_type"."""
    if not isinstance(tree, list):
        raise Unreadable("the playlist list came back as %s" % type(tree).__name__)
    out, stack = [], list(reversed(tree))
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        kind = str(node.get("field_type") or node.get("type") or "").lower()
        uuid = _id(node).get("uuid")
        if kind != "group" and _text(uuid):
            out.append((uuid, _text(_id(node).get("name")) or UNNAMED))
        children = node.get("children")
        if isinstance(children, list):
            stack.extend(reversed(children))
    return out


def _items(get, url, plain_first):
    """Every item in one playlist, page by page. None when the answer has no items at all
    (something in the sidebar that isn't a playlist).

    plain_first: ask without ?start= first. Media playlists page (Runsheet Pilot reads them with
    ?start=0); presentation playlists aren't known to, so ?start= is only tried after a full page,
    and an error then means they don't page."""
    out, seen = [], set()
    for start in range(0, MAX_ITEMS, PAGE):
        page_url = url if plain_first and not start else "%s?start=%d" % (url, start)
        try:
            data = _fetch(get, page_url)
        except Unreadable:
            if start and plain_first:
                break
            raise
        if not isinstance(data, dict):
            raise Unreadable("%s came back as %s" % (_path(page_url), type(data).__name__))
        if "items" not in data:
            if start:
                break
            return None
        page = data.get("items") or []
        if not isinstance(page, list):
            raise Unreadable("%s has items that aren't a list" % _path(page_url))
        fresh = 0
        for item in page:
            if not isinstance(item, dict):
                continue
            ident = _id(item)
            k = (str(ident.get("uuid")), str(ident.get("name")), str(ident.get("index")))
            if k not in seen:
                seen.add(k)
                out.append(item)
                fresh += 1
        # A short page is the last one; a page with nothing new means ?start= was ignored.
        if len(page) < PAGE or not fresh:
            break
    return out


def _unique(name, taken):
    if name not in taken:
        return name
    n = 2
    while "%s (%d)" % (name, n) in taken:
        n += 1
    return "%s (%d)" % (name, n)


def media_bin(base, get=None):
    """{media playlist name: [item names]} for every playlist in ProPresenter's Media bin, inside
    folders at any depth, every page. Two playlists with one name become "Name" and "Name (2)".

    get(url, timeout) returns the parsed JSON; tests pass a fake. Raises Unavailable when
    ProPresenter can't be reached, Unreadable when its answer isn't what's expected."""
    base = _base(base)
    lists = _playlists(_fetch(get, base + "/v1/media/playlists"))
    out, readable = {}, 0
    for uuid, name in lists:
        items = _items(get, "%s/v1/media/playlist/%s" % (base, quote(str(uuid), safe="")), plain_first=False)
        if items is None:
            continue
        readable += 1
        out[_unique(name, out)] = [n for n in (_text(_id(it).get("name")) for it in items) if n]
    if lists and not readable:
        raise Unreadable("no media playlist came back with items")
    return out


def playlist_media(base, get=None):
    """[{"playlist", "item"}] for every media item in every presentation playlist (the run sheets),
    inside folders at any depth. Raises like media_bin."""
    base = _base(base)
    lists = _playlists(_fetch(get, base + "/v1/playlists"))
    out, readable = [], 0
    for uuid, name in lists:
        items = _items(get, "%s/v1/playlist/%s" % (base, quote(str(uuid), safe="")), plain_first=True)
        if items is None:
            continue
        readable += 1
        for it in items:
            kind = str(it.get("type") or it.get("field_type") or "").lower()
            item = _text(_id(it).get("name"))
            if kind == "media" and item:
                out.append({"playlist": name, "item": item})
    if lists and not readable:
        raise Unreadable("no playlist came back with items")
    return out


# ---- The check ----

def _plural(n, word):
    return "%d %s%s" % (n, word, "" if n == 1 else "s")


def _some(names):
    if len(names) <= SHOWN:
        return ", ".join(names)
    return "%s and %d more" % (", ".join(names[:SHOWN]), len(names) - SHOWN)


def _link(copy, bin_):
    """(ok, text, playlist) for one local copy: which media playlist shows its files.

    The playlist holding every settled file wins, the one with fewest other files first, so the
    folder's own smart playlist beats a bigger playlist that happens to hold the same files. With
    none holding them all, the one holding most is named with what it's missing. Files copied in
    the last 10 minutes may not be listed yet and never count against a playlist."""
    name = _text(copy.get("name")) or "A folder"
    files, keys = [], set()
    for f in copy.get("files") or []:
        if _key(f) and _key(f) not in keys:
            keys.add(_key(f))
            files.append(_text(f))
    if not files:
        return None, "%s: nothing to check yet, the local copy is empty" % name, None
    recent = {_key(r) for r in copy.get("recent") or []}
    settled = {k for k in keys if k not in recent}
    want = settled or keys
    best = best_score = best_have = None
    for playlist, items in bin_.items():
        have = {_key(n) for n in items}
        overlap = len(want & have)
        if not overlap:
            continue
        score = (overlap == len(want), overlap, -len(have - keys))
        if best_score is None or score > best_score:
            best, best_score, best_have = playlist, score, have
    if best is None:
        if not settled:
            return None, "%s: its files are new, and ProPresenter can take a few minutes to list them" % name, None
        return False, ("%s: no ProPresenter smart playlist shows these files. Link its local copy in ProPresenter"
                       % name), None
    missing = [f for f in files if _key(f) in settled and _key(f) not in best_have]
    if missing:
        return False, ("%s: %s is missing %s: %s. Check it links the local copy"
                       % (name, best, _plural(len(missing), "file"), _some(missing))), best
    pending = [f for f in files if _key(f) in recent and _key(f) not in best_have]
    text = "%s: linked by %s" % (name, best)
    if pending:
        text += ", %s still to show up" % _plural(len(pending), "new file")
    return True, text, best


def _broken(used, gone_keys, bin_):
    """Run sheet items named after a file Smart Explorer removed, and that no media playlist
    holds any more: ProPresenter shows those as "?"."""
    in_bin = {_key(n) for names in bin_.values() for n in names}
    out, seen = [], set()
    for u in used:
        k = _key(u.get("item"))
        if k in gone_keys and k not in in_bin and (u.get("playlist"), k) not in seen:
            seen.add((u.get("playlist"), k))
            out.append({"playlist": u.get("playlist"), "item": _text(u.get("item"))})
    return out


def check(copies, gone, base, get=None, now=None):
    """The ProPresenter lines of the pre-service check. Read-only, and never raises: a bug here must
    not stop the watcher.

    copies: [{"name": the folder's name, "files": [stems in its local copy],
              "recent": [stems copied in the last 10 minutes]}]
    gone: stems Smart Explorer removed or renamed away from local copies in the last 7 days.
    base: from base_url(find_port(...)); None means there's no port, so ProPresenter can't be asked.

    Returns {"open": bool, "lines": [{"ok": True/False/None, "text"}],
             "linked": {folder name: media playlist name or None},
             "broken": [{"playlist", "item"}],
             "at": now (or the clock), "error": why a line couldn't check, for the log, or None}.
    ok None means "couldn't tell", which is not a failure: ProPresenter closed, an empty folder,
    or an answer the check couldn't read."""
    result = {"open": False, "lines": [], "linked": {}, "broken": [],
              "at": time.time() if now is None else now, "error": None}

    def not_open(e):
        result.update(open=False, lines=[{"ok": None, "text": NOT_OPEN}], broken=[], error=str(e) or NOT_OPEN,
                      linked=dict.fromkeys(result["linked"]))
        return result

    try:
        copies = [c for c in copies or [] if isinstance(c, dict)]
        result["linked"] = {_text(c.get("name")) or "A folder": None for c in copies}
        try:
            bin_ = media_bin(base, get)
        except Unavailable as e:
            return not_open(e)
        except Exception as e:
            result.update(open=True, error="Media bin: %s: %s" % (type(e).__name__, e), lines=[
                {"ok": None, "text": "Couldn't read ProPresenter's media playlists, so they weren't checked"}])
            return result
        result["open"] = True
        for c in copies:
            ok, text, playlist = _link(c, bin_)
            result["linked"][_text(c.get("name")) or "A folder"] = playlist
            result["lines"].append({"ok": ok, "text": text})

        gone_keys = {_key(g) for g in gone or [] if _key(g)}
        used = []
        if gone_keys:  # nothing removed means nothing can point at a removed file: no need to ask
            try:
                used = playlist_media(base, get)
            except Unavailable as e:
                return not_open(e)
            except Exception as e:
                result["error"] = "Playlists: %s: %s" % (type(e).__name__, e)
                result["lines"].append({"ok": None, "text": "Couldn't read ProPresenter's playlists, "
                                                            "so removed screens weren't checked"})
                return result
        result["broken"] = _broken(used, gone_keys, bin_)
        for b in result["broken"]:
            result["lines"].append({"ok": False, "text": "%s still uses '%s' (removed): update it in Runsheet Pilot"
                                                        % (b["playlist"], b["item"])})
        if not result["broken"]:
            result["lines"].append({"ok": True, "text": "No playlist uses a removed screen"})
    except Exception as e:
        result.update(lines=[{"ok": None, "text": "Couldn't check ProPresenter"}], broken=[],
                      error="%s: %s" % (type(e).__name__, e))
    return result
