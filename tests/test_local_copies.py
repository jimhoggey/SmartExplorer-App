"""Local copies end to end: the watcher names files in Google Drive (once, where the office
sees them) and keeps the folder ProPresenter links in step (copywatch.py, precheck.py).
Design: docs/superpowers/specs/2026-12-04-local-copies-design.md"""
import json
import time
from pathlib import Path

import pytest

import config
import copywatch
import drive
import known
import mirror
import precheck
import watch
from test_app import client, watcher  # noqa: F401  (fixtures)
from test_watch import Clock, Fake, png


class PP:
    """Stands in for ProPresenter's read-only check."""

    def __init__(self, lines=()):
        self.calls, self.lines = [], list(lines)

    def __call__(self, copies, gone):
        self.calls.append({"copies": copies, "gone": gone})
        return {"open": True, "lines": self.lines, "linked": {}, "broken": [], "at": 0, "error": None}


def names(folder):
    return sorted(p.name for p in Path(folder).iterdir()) if Path(folder).is_dir() else []


def setup(tmp_path, rows, **kw):
    config.save(key="sk-test", watch=dict({"enabled": True, "rows": rows, "startup_wait_min": 3}, **kw))
    for r in config.watch_settings()["rows"]:
        Path(r["path"]).mkdir(parents=True, exist_ok=True)
        known.record_folder(r["path"])
    return config.watch_settings()


def watcher_for(fake, pp=None, startup=False, clock=None):
    return watch.Watcher(clock=clock or Clock(), say=fake.say, read=fake.read, name=fake.name, check=fake.check,
                         startup=startup, propresenter=pp or PP())


def run(w, seconds, each=None):
    for _ in range(int(seconds // watch.POLL)):
        w.tick()
        if each:
            each()
        w.clock.t += watch.POLL


@pytest.fixture
def slides(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Announcements")}])
    return Path(s["rows"][0]["path"]), Path(s["rows"][0]["copy_to"])


def test_a_new_slide_is_named_in_drive_and_reaches_propresenter_only_under_its_new_name(slides):
    drive_dir, local = slides
    png(drive_dir / "IMG_1.png")
    w = watcher_for(Fake())
    seen = []
    run(w, 150, lambda: seen.extend(names(local)))
    assert names(drive_dir) == ["Name IMG_1.png"]  # the office sees the name, in its own folder
    assert names(local) == ["Name IMG_1.png"]
    assert "IMG_1.png" not in seen  # ProPresenter never saw the old name
    assert [(c["kind"], c["name"]) for c in mirror.changes(w.clock.t)] == [("new", "Name IMG_1")]


def test_a_file_already_named_category_title_skips_the_ai(slides):
    drive_dir, local = slides
    png(drive_dir / "Announcement - Camp.png")
    png(drive_dir / "02 Giving - Christmas.png")
    fake = Fake()
    run(watcher_for(fake), 120)
    assert fake.reads == [] and names(local) == ["02 Giving - Christmas.png", "Announcement - Camp.png"]


def test_an_as_is_folder_is_copied_without_naming(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Countdown"), "rename": False}])
    png(Path(s["rows"][0]["path"]) / "IMG_7.png")
    fake = Fake()
    run(watcher_for(fake), 60)
    assert fake.reads == [] and names(s["rows"][0]["copy_to"]) == ["IMG_7.png"]


def test_a_file_that_cant_be_named_in_30_minutes_goes_as_it_is_and_is_never_renamed_after(slides):
    drive_dir, local = slides
    png(drive_dir / "IMG_1.png")
    fake = Fake(check="credit")  # out of credit: naming is paused
    w = watcher_for(fake)
    run(w, 1700)
    assert names(local) == []
    run(w, 200)
    assert names(local) == ["IMG_1.png"] and mirror.unnamed_copies(local) == ["IMG_1.png"]
    assert "1 file couldn't be named in time, so it was copied for ProPresenter as it is: IMG_1." in fake.said
    fake.check_result = None  # credit added
    run(w, 300)
    assert names(drive_dir) == ["IMG_1.png"] and fake.reads == []
    copy = next(c for c in watch.read_status()["copies"])
    assert copy["short"] == "1 unnamed" and "IMG_1.png" in copy["text"]


def test_during_a_service_new_files_arrive_but_removals_wait_until_it_ends(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Countdown"), "rename": False}])
    src, local = Path(s["rows"][0]["path"]), Path(s["rows"][0]["copy_to"])
    png(src / "Old.png")
    w = watcher_for(Fake())
    run(w, 30)
    assert names(local) == ["Old.png"]
    day = time.localtime(w.clock.t).tm_wday
    config.save(watch=dict(config.load()["watch"], service_times=[{"day": day, "from": "00:00", "to": "23:59"}]))
    (src / "Old.png").unlink()
    png(src / "New.png")
    run(w, 30)
    assert names(local) == ["New.png", "Old.png"]
    assert watch.read_status()["copies"][0]["short"] == "Waits for the service"
    config.save(watch=dict(config.load()["watch"], service_times=[]))
    run(w, 10)
    assert names(local) == ["New.png"]
    kept = mirror.removed_dir() / time.strftime("%Y-%m-%d", time.localtime(w.clock.t)) / local.name
    assert names(kept) == ["Old.png"]  # set aside for 30 days, never deleted outright


def test_nothing_is_removed_until_google_drive_has_caught_up_after_start_up(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Countdown"), "rename": False}])
    src, local = Path(s["rows"][0]["path"]), Path(s["rows"][0]["copy_to"])
    for n in ("a.png", "b.png"):
        png(src / n)
    mirror.sync(src, local)
    (src / "a.png").unlink()  # while the computer was off
    w = watcher_for(Fake(), startup=True)
    run(w, 100)
    png(src / "c.png")  # Drive still bringing files down: quiet starts again
    run(w, 150)
    st = watch.read_status()
    assert names(local) == ["a.png", "b.png", "c.png"] and not st["caught_up"]
    assert st["copies"][0]["short"] == "Drive catching up"
    run(w, 120)
    assert watch.read_status()["caught_up"] and names(local) == ["b.png", "c.png"]


def test_after_start_up_it_says_what_changed_since_the_computer_was_last_on(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Announcements"), "rename": False}])
    src = Path(s["rows"][0]["path"])
    clock = Clock(time.mktime((2026, 12, 6, 8, 0, 0, 0, 0, -1)))  # Sunday 8am
    config.write_json(watch.watch_dir() / "status.json", {"heartbeat": clock.t - 2 * 86400 + 3600})  # Friday
    mirror.sync(src, s["rows"][0]["copy_to"], now=clock.t - 2 * 86400)  # the copy was there on Friday
    png(src / "Announcement - Camp.png")
    fake = Fake()
    run(watcher_for(fake, clock=clock), 60)
    note = ("Since Friday: 1 new screen (Announcement - Camp). "
            "If you've already built the playlist in Runsheet Pilot, update it.")
    assert fake.said.count(note) == 1 and watch.read_status()["summary"]["text"] == note


def test_a_new_copy_filled_with_what_was_already_in_drive_is_not_news(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Sermon"), "rename": False}])
    src = Path(s["rows"][0]["path"])
    for n in ("Sermon - Week 1.png", "Sermon - Week 2.png"):
        png(src / n)
    fake = Fake()
    w = watcher_for(fake)
    run(w, 30)
    assert names(s["rows"][0]["copy_to"]) == ["Sermon - Week 1.png", "Sermon - Week 2.png"]
    assert mirror.changes(w.clock.t) == [] and watch.read_status()["summary"] is None
    png(src / "Sermon - Week 3.png")
    run(w, 30)
    assert [c["name"] for c in mirror.changes(w.clock.t)] == ["Sermon - Week 3"]


def test_the_pre_service_check_runs_after_the_start_up_sync_and_on_check_now(slides):
    drive_dir, local = slides
    png(drive_dir / "Announcement - Camp.png")
    pp = PP([{"ok": False, "text": "Announcements: no ProPresenter smart playlist shows these files. "
                                   "Link its local copy in ProPresenter"}])
    fake = Fake()
    w = watcher_for(fake, pp)
    run(w, 60)
    assert len(pp.calls) == 1 and pp.calls[0]["copies"][0]["files"] == ["Announcement - Camp"]
    check = watch.read_status()["check"]
    assert check["bad"] == 1 and any(line["text"].startswith("Announcements: 1 file") for line in check["lines"])
    assert fake.said[-1] == "Before the service: 1 thing to fix. Open Smart Explorer to see it."
    run(w, 60)
    assert len(pp.calls) == 1  # once per start-up…
    watch.request_check()
    run(w, 5)
    assert len(pp.calls) == 2  # …and on Check now


def test_the_check_runs_again_quietly_when_a_folder_changes(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Countdown"), "rename": False}])
    src = Path(s["rows"][0]["path"])
    png(src / "a.png")
    pp, fake = PP(), Fake()
    w = watcher_for(fake, pp)
    run(w, 30)
    assert len(pp.calls) == 1
    run(w, 120)
    assert len(pp.calls) == 1  # nothing changed: not again
    (src / "a.png").unlink()  # emptied: ProPresenter keeps its copy until Clear them
    run(w, 90)
    assert len(pp.calls) == 2
    line = next(x for x in watch.read_status()["check"]["lines"] if x["text"].startswith("Countdown"))
    assert line["ok"] is not True
    png(src / "b.png")
    run(w, 120)
    assert len(pp.calls) == 3
    assert not any(t.startswith("Before the service") for t in fake.said)  # the screen updates, no notice


def test_the_start_up_check_waits_for_a_loop_video_being_made(slides):
    pp = PP()
    w = watcher_for(Fake(), pp)
    loop = {"path": "Loops", "key": "loops", "state": "rendering", "text": "Making the video", "progress": 0.5}
    w.loops.status = lambda: [loop]
    run(w, 60)
    assert pp.calls == []  # its check line would only say "Making the video"
    loop["state"] = "ok"
    run(w, 10)
    assert len(pp.calls) == 1


def test_the_pre_service_check_says_a_missing_key_before_any_file_needs_naming(slides):
    config.set_api_key("")
    run(watcher_for(Fake()), 30)
    lines = [line for line in watch.read_status()["check"]["lines"] if "OpenRouter" in line["text"]]
    assert lines and lines[0]["ok"] is False


def test_a_missing_as_is_folder_is_said_once(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Countdown"), "rename": False}])
    Path(s["rows"][0]["path"]).rmdir()
    fake = Fake()
    run(watcher_for(fake, startup=True), 600)
    said = "Smart Explorer can't find Countdown in Google Drive. ProPresenter keeps what it has; " \
           "check Google Drive is running and signed in."
    assert fake.said.count(said) == 1


def test_clear_them_after_the_office_emptied_a_folder(tmp_path):
    s = setup(tmp_path, [{"path": str(tmp_path / "Drive" / "Countdown"), "rename": False}])
    src, local = Path(s["rows"][0]["path"]), Path(s["rows"][0]["copy_to"])
    png(src / "a.png")
    w = watcher_for(Fake())
    run(w, 30)
    (src / "a.png").unlink()
    run(w, 10)
    assert names(local) == ["a.png"] and watch.read_status()["copies"][0]["clear"] is True
    copywatch.request_clear(str(src))
    run(w, 10)
    assert names(local) == [] and watch.read_status()["copies"][0]["short"] == "In sync"


# The window: where a local copy may go, Clear them, Check now, start-up, the key.

def test_save_fills_in_a_local_copy_and_makes_it(client, watcher, tmp_path):  # noqa: F811
    src = tmp_path / "Announcements"
    src.mkdir()
    r = client.post("/api/watch", json={"enabled": True, "rows": [{"path": str(src)}]})
    copy = r.get_json()["settings"]["rows"][0]["copy_to"]
    assert r.status_code == 200 and copy == str(Path.home() / "ProPresenter Media" / "Announcements")
    assert Path(copy).is_dir() and config.load()["watch"]["rows"][0]["copy_to"] == copy  # kept: renaming the row keeps it


@pytest.mark.parametrize("where, message", [
    ("drive", "out of Google Drive, OneDrive, Dropbox and iCloud"),
    ("inside", "outside the folders Smart Explorer watches"),
    ("same", "would share a local copy"),
    ("relative", "a full folder path"),
])
def test_save_refuses_a_local_copy_that_isnt_safe(client, watcher, tmp_path, where, message):  # noqa: F811
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    copy = {"drive": str(tmp_path / "My Drive" / "copy"), "inside": str(a / "copy"),
            "same": str(tmp_path / "copy"), "relative": "copy"}[where]
    rows = [{"path": str(a), "copy_to": copy}, {"path": str(b), "copy_to": str(tmp_path / ("copy" if where == "same" else "b"))}]
    r = client.post("/api/watch", json={"enabled": True, "rows": rows})
    assert r.status_code == 400 and message in r.get_json()["error"]


def test_turning_watching_on_also_starts_it_with_the_computer(client, watcher, tmp_path, monkeypatch):  # noqa: F811
    import autostart
    monkeypatch.setattr(autostart, "enabled", lambda: watcher["auto"][-1:] == ["on"])
    src = tmp_path / "Announcements"
    src.mkdir()
    w = client.post("/api/watch", json={"enabled": True, "rows": [str(src)], "autostart": False}).get_json()
    assert w["autostart_turned_on"] is True and watcher["auto"] == ["on"]
    w = client.post("/api/watch", json={"autostart": False}).get_json()  # unticked later: stays off
    assert "autostart_turned_on" not in w and watcher["auto"][-1] == "off"


def test_clear_them_without_a_watcher_is_done_by_the_window(client, watcher, tmp_path):  # noqa: F811
    s = setup(tmp_path, [{"path": str(tmp_path / "Countdown"), "rename": False}], enabled=False)
    src, local = s["rows"][0]["path"], s["rows"][0]["copy_to"]
    png(Path(src) / "a.png")
    mirror.sync(src, local)
    assert client.post("/api/watch/clear", json={"path": str(tmp_path / "Other")}).status_code == 400
    assert client.post("/api/watch/clear", json={"path": src}).status_code == 200 and names(local) == []
    watcher["running"] = True
    mirror.sync(src, local)
    client.post("/api/watch/clear", json={"path": src})
    assert names(local) == ["a.png"] and json.loads((watch.watch_dir() / "clear.json").read_text()) == [src]


def test_check_now_asks_the_watcher(client, watcher):  # noqa: F811
    assert client.post("/api/watch/check").status_code == 400  # not watching
    watcher["running"] = True
    assert client.post("/api/watch/check").status_code == 200 and (watch.watch_dir() / "check").exists()


def test_0_8_drop_folders_list_what_was_left_there(client, watcher, tmp_path):  # noqa: F811
    old = tmp_path / "Preach ready"
    old.mkdir()
    png(old / "Sermon - Hope.png")
    config.save(watch={"enabled": False, "rows": [{"path": str(tmp_path / "PREACH"), "move_to": str(old)}]})
    w = client.get("/api/watch").get_json()
    assert w["old_moves"] == {str(tmp_path / "PREACH"): {"folder": str(old), "count": 1, "files": ["Sermon - Hope.png"]}}


class FakeKeyring:
    def __init__(self):
        self.store = {}

    def get_password(self, service, user):
        return self.store.get((service, user))

    def set_password(self, service, user, value):
        self.store[(service, user)] = value

    def delete_password(self, service, user):
        del self.store[(service, user)]


def test_on_windows_the_key_lives_in_credential_manager(monkeypatch):
    kr = FakeKeyring()
    monkeypatch.setattr(config, "_keyring", lambda: kr)
    config.save(key="sk-old")  # saved by 0.8
    assert config.api_key() == "sk-old" and "key" not in config.load()  # moved, once
    assert kr.store == {(config.KEY_SERVICE, config.KEY_USER): "sk-old"}
    config.set_api_key("sk-new")
    assert config.api_key() == "sk-new" and "key" not in config.load()
    config.set_api_key("")
    assert config.api_key() == "" and kr.store == {}


def test_elsewhere_the_key_stays_in_the_settings_file(monkeypatch):
    monkeypatch.setattr(config, "_keyring", lambda: None)
    config.set_api_key("sk-mac")
    assert config.load()["key"] == "sk-mac" and config.api_key() == "sk-mac"


def test_the_folder_picker_opens_in_google_drive(tmp_path):
    assert drive.root("win32", isdir=lambda p: p == "H:\\My Drive") == "H:\\My Drive"
    assert drive.root("win32", isdir=lambda p: False) is None
    acct = tmp_path / "Library" / "CloudStorage" / "GoogleDrive-a@example.com" / "My Drive"
    acct.mkdir(parents=True)
    assert drive.root("darwin", home=tmp_path) == str(acct)
    assert drive.root("darwin", home=tmp_path / "none") is None


def test_the_pre_service_check_lines():
    copies = [{"name": "Announcements", "state": "ok", "text": "3 files, in step with Google Drive"},
              {"name": "Preach", "state": "work", "text": "2 new files being named, then copied"},
              {"name": "Countdown", "state": "bad", "text": "Can't find the folder in Google Drive"}]
    loops = [{"name": "PreServiceLoop.mp4", "state": "ok", "text": "made 8:12am"}]
    pp = lambda: {"lines": [{"ok": None, "text": "ProPresenter isn't open"}]}
    res = precheck.run(drive_up=False, copies=copies, loops=loops, problems=set(), spent=4.5, limit=5.0,
                       ask_propresenter=pp, now=1.0)
    assert [(line["ok"], line["text"]) for line in res["lines"]] == [
        (False, "Google Drive isn't running: open it, then click Check now"),
        (True, "Announcements: 3 files, in step with Google Drive"),
        (None, "Preach: 2 new files being named, then copied"),
        (False, "Countdown: Can't find the folder in Google Drive"),
        (True, "PreServiceLoop.mp4: made 8:12am"),
        (None, "ProPresenter isn't open"),
        (None, "This month's AI limit is nearly reached ($4.50 of $5.00)")]
    assert res["bad"] == 2
    res = precheck.run(drive_up=None, copies=[], loops=[], problems={"credit"}, spent=0, limit=5,
                       ask_propresenter=lambda: {"lines": []})
    assert res["lines"] == [{"ok": False, "text": "OpenRouter is out of credit: new files can't be named. "
                                                  "Add credit at openrouter.ai"}]


def test_the_check_says_why_propresenter_couldn_t_be_asked(monkeypatch):
    import propresenter
    asked = []
    monkeypatch.setattr(propresenter, "locate", lambda saved: asked.append(saved) or {
        "port": None, "typed": False, "open": True, "text": propresenter.NETWORK_OFF})
    config.save(watch={"propresenter_port": 50123})
    res = watch._ask_propresenter([{"name": "Preach", "files": ["Preach - Week 1"], "recent": []}], [])
    assert asked == [50123]  # the typed port is asked first
    assert res["open"] is False and res["lines"] == [{"ok": None, "text": propresenter.NETWORK_OFF}]
