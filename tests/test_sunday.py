"""The start screen's Sunday check (sunday.py): only what the watcher reports, never more."""
import time

import config
import mirror
import sunday
import watch
from test_watch import Fake, folder, png, run, start  # noqa: F401  (folder is a fixture)

DAY = 86400


def table(*rows, times=(), enabled=True):
    return {"enabled": enabled, "rows": config.rows(list(rows)), "service_times": list(times)}


def copy(path, state="ok", short="In sync", text="3 files, in step with Google Drive", **kw):
    return dict({"path": str(path), "state": state, "short": short, "text": text, "unnamed": [], "clear": False}, **kw)


def check(s, problems=(), running=True, copies=(), states=None, heartbeat=0, caught_up=True, lines=None, recs=None,
          has_key=True, **status):
    now = time.time()
    st = dict({"heartbeat": now - heartbeat, "problems": list(problems), "folder_states": states or {},
               "copies": list(copies), "caught_up": caught_up}, **status)
    return sunday.check(s, st, running, False, lines or {}, recs or {}, now, has_key=has_key)


def row(out, name):
    return next(r for r in out["rows"] if r["name"] == name)


def test_nothing_to_show_while_watching_is_off(tmp_path):
    assert check(table(str(tmp_path), enabled=False)) == {"state": "off"}


def test_each_folder_shows_what_its_local_copy_is_doing(tmp_path):
    s = table(str(tmp_path / "Announcements"))
    out = check(s, copies=[copy(tmp_path / "Announcements")])
    r = row(out, "Announcements")
    assert (r["state"], r["short"]) == ("ok", "In sync") and out["headline"] == "Ready for the service"
    assert r["detail"].endswith("ProPresenter links " + s["rows"][0]["copy_to"])
    out = check(s, copies=[copy(tmp_path / "Announcements", "work", "Naming 2", "2 new files being named, then copied")])
    assert row(out, "Announcements")["short"] == "Naming 2" and out["headline"] == "Working on it"


def test_naming_held_up_by_credit_is_a_problem(tmp_path):
    s = table(str(tmp_path / "Announcements"))
    naming = copy(tmp_path / "Announcements", "work", "Naming 1", "1 new file being named, then copied")
    r = row(check(s, problems=["credit"], copies=[naming]), "Announcements")
    assert (r["state"], r["short"]) == ("bad", "Paused") and r["text"].endswith(": out of OpenRouter credit")


def test_no_key_is_a_problem_before_any_file_waits_but_only_with_a_slides_folder(tmp_path):
    slides = table(str(tmp_path / "Announcements"))
    out = check(slides, copies=[copy(tmp_path / "Announcements")], has_key=False)
    assert (row(out, "AI naming")["short"], out["headline"]) == ("No key", "A problem to fix")
    as_is = table({"path": str(tmp_path / "Countdown"), "rename": False})
    out = check(as_is, copies=[copy(tmp_path / "Countdown")], has_key=False)
    assert out["headline"] == "Ready for the service"  # nothing there needs naming


def test_an_empty_drive_folder_offers_clear_them(tmp_path):
    s = table(str(tmp_path / "Countdown"))
    empty = copy(tmp_path / "Countdown", "warn", "Drive folder empty",
                 "The Drive folder is empty. ProPresenter keeps its 4 files until you clear them", clear=True)
    out = check(s, copies=[empty])
    assert row(out, "Countdown")["clear"] is True and out["headline"] == "One thing to check"


def test_google_drive_catching_up_is_the_headline_until_it_has(tmp_path):
    s = table(str(tmp_path / "Announcements"))
    assert check(s, copies=[copy(tmp_path / "Announcements")], caught_up=False)["headline"] == "Google Drive is catching up"
    out = check(s, problems=["drive"], caught_up=False, copies=[copy(tmp_path / "Announcements")])
    assert out["state"] == "bad" and row(out, "Google Drive")["short"] == "Not running"


def test_a_loop_is_ready_once_its_video_is_made(tmp_path):
    src = tmp_path / "PreServiceLoop"
    r = {"path": str(src), "name": "Pre-service loop", "rename": False, "render": True, "output": str(tmp_path)}
    key = config.folder_key(str(src))
    ok = {key: {"state": "ok", "text": "made"}}
    out = check(table(r), lines=ok, recs={key: {"made": time.time() - 10 * DAY, "screens": 9}})
    loop = row(out, "Pre-service loop.mp4")
    assert (loop["state"], loop["short"]) == ("ok", "Loop up to date")  # an old video is fine: not every week changes
    for state, want, short in (("rendering", "work", "Making video…"), ("held", "work", "Waits for the service"),
                               ("failed", "bad", "Video failed"), ("missing", "bad", "Folder missing"),
                               ("empty", "warn", "Empty")):
        loop = row(check(table(r), lines={key: {"state": state, "text": "what loopwatch says"}}), "Pre-service loop.mp4")
        assert (loop["state"], loop["short"]) == (want, short), state


def test_it_cant_tell_when_the_watcher_isnt_running_or_reporting(tmp_path):
    s = table(str(tmp_path / "Announcements"))
    out = check(s, running=False)
    assert out["state"] == "bad" and out["headline"] == "Smart Explorer isn't watching"
    out = check(s, heartbeat=5 * 60, copies=[copy(tmp_path / "Announcements")])
    assert out["state"] == "unknown" and out["headline"] == "Can't tell right now: Smart Explorer hasn't checked in for 5 min"
    assert row(out, "Announcements")["short"] == "Checking"  # a stale report isn't shown as fact


def test_what_changed_is_listed_by_day_newest_first(tmp_path):
    now = time.time()
    mirror.note_changes("Announcements", {"added": ["Announcement - Camp.png"]}, now - 2 * DAY)
    mirror.note_changes("Announcements", {"removed": ["Announcement - Easter.png"],
                                          "renamed": [["IMG_1.png", "Giving - Christmas.png"]]}, now - 60)
    days = check(table(str(tmp_path / "Announcements")))["changes"]
    assert [d["day"] for d in days][0] == "Today"
    assert sorted((i["label"], i["name"], i.get("old")) for i in days[0]["items"]) == [
        ("Removed", "Announcement - Easter", None), ("Renamed", "Giving - Christmas", "IMG_1")]
    assert [(i["label"], i["name"]) for i in days[1]["items"]] == [("New", "Announcement - Camp")]


def test_the_start_up_note_and_the_check_are_shown(tmp_path):
    s = table(str(tmp_path / "Announcements"))
    note = {"at": time.time(), "text": "Since Friday: 1 new screen (Announcement - Camp)."}
    pre = {"at": time.time(), "lines": [{"ok": True, "text": "Google Drive is running"}], "bad": 0}
    out = check(s, summary=note, check=pre)
    assert out["banner"] == note["text"] and out["check"] == pre


def test_the_watcher_says_what_each_folder_is_doing(folder):
    w, clock = start(Fake())
    state = lambda: watch.read_status()["folder_states"][str(folder)]
    run(w, clock, 10)
    assert state() == {"state": "waiting", "text": "Waiting for Google Drive, 3 min left"}
    run(w, clock, 180)
    assert state() == {"state": "watching", "text": "Watching, nothing waiting"}
    png(folder / "welcome.png")
    run(w, clock, 5)
    assert state() == {"state": "downloading", "text": "Waiting for 1 file to finish downloading"}
    run(w, clock, 15)
    assert state() == {"state": "waiting", "text": "1 new file found: renaming in 45 s, in case more are on the way"}
    run(w, clock, 60)
    assert state() == {"state": "watching", "text": "Watching, nothing waiting"}
