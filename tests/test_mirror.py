"""Local copies (mirror.py): what reaches the folder ProPresenter reads, and what never does."""
import os
import time
from pathlib import Path

import pytest

import mirror

NOW = 1_765_000_000.0


@pytest.fixture
def drive(tmp_path):
    d = tmp_path / "My Drive" / "Announcements"
    d.mkdir(parents=True)
    return d


@pytest.fixture
def local(tmp_path):
    return tmp_path / "ProPresenter Media" / "Announcements"


def put(folder, name, data=None, mtime=None):
    """A file with its own content (by default its name), as real slides have."""
    p = Path(folder) / name
    p.write_bytes(name.encode() if data is None else data)
    if mtime:
        os.utime(p, (mtime, mtime))
    return p


def names(folder):
    return sorted(p.name for p in Path(folder).iterdir())


def test_new_files_are_copied_under_their_names_and_nothing_else(drive, local):
    put(drive, "Announcement - Camp.png")
    put(drive, "Giving.JPG")
    put(drive, "notes.docx")  # not a picture, video or PDF: ProPresenter can't use it
    put(drive, "~$temp.png")  # Office's temporary file
    r = mirror.sync(drive, local, now=NOW)
    assert r["state"] == "ok" and r["in_sync"]
    assert sorted(r["filled"]) == ["Announcement - Camp.png", "Giving.JPG"] and r["added"] == []  # not news
    assert names(local) == ["Announcement - Camp.png", "Giving.JPG"]  # no .part left behind
    r = mirror.sync(drive, local, now=NOW)
    assert r["added"] == r["filled"] == []  # once
    put(drive, "Event - Carols.png")
    assert mirror.sync(drive, local, now=NOW)["added"] == ["Event - Carols.png"]  # arrived later: news


def test_a_file_being_named_waits_and_says_so(drive, local):
    put(drive, "IMG_4471.png")
    r = mirror.sync(drive, local, hold=["IMG_4471.png"], now=NOW)
    assert names(local) == [] and r["held"]["naming"] == 1 and not r["in_sync"]


def test_a_file_the_office_deletes_is_set_aside_not_deleted(drive, local):
    old = put(drive, "Announcement - Easter.png")
    mirror.sync(drive, local, now=NOW)
    put(drive, "Announcement - Camp.png")
    old.unlink()
    r = mirror.sync(drive, local, now=NOW)
    assert r["removed"] == ["Announcement - Easter.png"] and names(local) == ["Announcement - Camp.png"]
    kept = mirror.removed_dir() / time.strftime("%Y-%m-%d", time.localtime(NOW)) / "Announcements"
    assert names(kept) == ["Announcement - Easter.png"]


def test_only_files_smart_explorer_copied_are_ever_removed(drive, local):
    local.mkdir(parents=True)
    put(local, "Put here by hand.png")
    put(drive, "a.png")
    mirror.sync(drive, local, now=NOW)
    (drive / "a.png").unlink()
    put(drive, "b.png")
    mirror.sync(drive, local, now=NOW)
    assert names(local) == ["Put here by hand.png", "b.png"]


def test_an_empty_drive_folder_removes_nothing_until_cleared(drive, local):
    """Drive restarting can show an empty folder: ProPresenter keeps its copy until someone says so."""
    for n in ("a.png", "b.png"):
        put(drive, n)
    mirror.sync(drive, local, now=NOW)
    for p in drive.iterdir():
        p.unlink()
    r = mirror.sync(drive, local, now=NOW)
    assert names(local) == ["a.png", "b.png"] and r["held"]["empty"] == 2 and not r["in_sync"]
    assert mirror.clear(local, now=NOW) == 2 and names(local) == []
    assert mirror.sync(drive, local, now=NOW)["in_sync"]


def test_nothing_is_removed_while_drive_is_catching_up(drive, local):
    put(drive, "a.png")
    put(drive, "b.png")
    mirror.sync(drive, local, now=NOW)
    (drive / "a.png").unlink()
    r = mirror.sync(drive, local, may_remove=False, now=NOW)
    assert names(local) == ["a.png", "b.png"] and r["held"]["drive"] == 1


def test_a_missing_drive_folder_touches_nothing(drive, local):
    put(drive, "a.png")
    mirror.sync(drive, local, now=NOW)
    drive.rename(drive.with_name("Gone"))
    r = mirror.sync(drive, local, now=NOW)
    assert r["state"] == "missing" and names(local) == ["a.png"]


def test_during_a_service_new_files_arrive_but_nothing_else_changes(drive, local):
    keep = put(drive, "Giving.png", b"old", mtime=NOW - 100)
    gone = put(drive, "Old.png")
    hand = put(drive, "IMG_1.png", b"photo")
    mirror.sync(drive, local, now=NOW)
    put(drive, "New.png")
    keep.write_bytes(b"newer content")
    gone.unlink()
    hand.rename(drive / "Photo - Team.png")
    r = mirror.sync(drive, local, service=True, now=NOW)
    assert r["added"] == ["New.png"] and not r["removed"] and not r["updated"] and not r["renamed"]
    assert r["held"]["service"] == 3 and not r["in_sync"]
    assert names(local) == ["Giving.png", "IMG_1.png", "New.png", "Old.png"]
    assert (local / "Giving.png").read_bytes() == b"old"
    r = mirror.sync(drive, local, now=NOW)  # after the service
    assert r["removed"] == ["Old.png"] and r["updated"] == ["Giving.png"]
    assert r["renamed"] == [["IMG_1.png", "Photo - Team.png"]] and r["in_sync"]
    assert (local / "Giving.png").read_bytes() == b"newer content"


def test_a_file_renamed_in_drive_is_renamed_in_the_copy_not_copied_again(drive, local):
    put(drive, "IMG_1.png", b"photo")
    mirror.sync(drive, local, now=NOW)
    before = os.stat(local / "IMG_1.png").st_ino
    (drive / "IMG_1.png").rename(drive / "Photo - Team.png")
    r = mirror.sync(drive, local, now=NOW)
    assert r["renamed"] == [["IMG_1.png", "Photo - Team.png"]] and not r["added"] and not r["removed"]
    assert os.stat(local / "Photo - Team.png").st_ino == before  # the same file: ProPresenter keeps its item


def test_a_new_file_that_shares_a_print_with_a_deleted_one_is_not_a_rename(drive, local):
    """Same size and second as a deleted file, different content: a new slide, not the old one renamed."""
    put(drive, "Old.png", b"aaaa", mtime=NOW - 50)
    mirror.sync(drive, local, now=NOW)
    (drive / "Old.png").unlink()
    put(drive, "New.png", b"bbbb", mtime=NOW - 50)
    r = mirror.sync(drive, local, now=NOW)
    assert r["added"] == ["New.png"] and r["removed"] == ["Old.png"] and not r["renamed"]
    assert (local / "New.png").read_bytes() == b"bbbb"


def test_a_renamed_file_still_settling_keeps_its_old_copy_until_it_is_ready(drive, local):
    """Removing the old copy and adding the new one later would break ProPresenter's playlist entry."""
    put(drive, "IMG_1.png", b"photo")
    mirror.sync(drive, local, now=NOW)
    (drive / "IMG_1.png").rename(drive / "Photo - Team.png")
    r = mirror.sync(drive, local, hold=["Photo - Team.png"], now=NOW)
    assert names(local) == ["IMG_1.png"] and not r["removed"] and not r["added"]
    r = mirror.sync(drive, local, now=NOW)
    assert r["renamed"] == [["IMG_1.png", "Photo - Team.png"]] and names(local) == ["Photo - Team.png"]


def test_a_changed_file_still_downloading_is_not_swapped_in_yet(drive, local):
    p = put(drive, "Giving.png", b"old", mtime=NOW - 100)
    mirror.sync(drive, local, now=NOW)
    p.write_bytes(b"half of the n")
    r = mirror.sync(drive, local, hold=["Giving.png"], now=NOW)
    assert (local / "Giving.png").read_bytes() == b"old" and not r["updated"] and not r["in_sync"]


def test_the_record_is_written_only_when_something_changed(drive, local, monkeypatch):
    put(drive, "a.png")
    mirror.sync(drive, local, now=NOW)
    writes = []
    monkeypatch.setattr(mirror, "_save_record", lambda dst, files: writes.append(files))
    mirror.sync(drive, local, now=NOW)
    assert writes == []  # the watcher syncs every five seconds


def test_a_change_of_case_only_follows_too(drive, local):
    put(drive, "giving.png")
    mirror.sync(drive, local, now=NOW)
    os.rename(drive / "giving.png", drive / "Giving.png")
    r = mirror.sync(drive, local, now=NOW)
    assert r["renamed"] == [["giving.png", "Giving.png"]] and names(local) == ["Giving.png"]


def test_files_already_in_the_local_copy_are_adopted_not_copied_again(drive, local):
    """0.8's drop folders left named files where ProPresenter reads them: same file, no new copy."""
    local.mkdir(parents=True)
    put(drive, "Giving.png", b"same")
    put(local, "Giving.png", b"same")
    r = mirror.sync(drive, local, now=NOW)
    assert r["added"] == [] and r["in_sync"] and "giving.png" in mirror.record(local)


def test_a_different_file_with_the_same_name_is_never_overwritten(drive, local):
    local.mkdir(parents=True)
    put(drive, "Giving.png", b"from the office")
    put(local, "Giving.png", b"someone else's")
    r = mirror.sync(drive, local, now=NOW)
    assert r["failed"][0]["name"] == "Giving.png" and not r["in_sync"]
    assert (local / "Giving.png").read_bytes() == b"someone else's"


def test_a_copy_deleted_from_the_local_copy_is_put_back_quietly(drive, local):
    put(drive, "a.png")
    mirror.sync(drive, local, now=NOW)
    (local / "a.png").unlink()
    r = mirror.sync(drive, local, now=NOW)
    assert names(local) == ["a.png"] and r["added"] == []


def test_a_failed_copy_leaves_no_part_file_and_is_tried_again(drive, local, monkeypatch):
    put(drive, "a.png")
    real = mirror._copy

    def broken(src, part, beat):
        part.write_bytes(b"half")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(mirror, "_copy", broken)
    r = mirror.sync(drive, local, now=NOW)
    assert r["failed"] == [{"name": "a.png", "why": "No space left on device"}] and names(local) == []
    monkeypatch.setattr(mirror, "_copy", real)
    assert mirror.sync(drive, local, now=NOW)["filled"] == ["a.png"]  # in Drive when the copy was set up


def test_a_long_copy_keeps_the_heartbeat_going(drive, local, monkeypatch):
    put(drive, "big.mp4", b"x" * 64)
    monkeypatch.setattr(mirror, "CHUNK", 8)
    ticks = iter(range(0, 1000, 11))
    monkeypatch.setattr(mirror.time, "monotonic", lambda: next(ticks))
    beats = []
    mirror.sync(drive, local, now=NOW, beat=lambda: beats.append(1))
    assert len(beats) >= 3 and (local / "big.mp4").read_bytes() == b"x" * 64


def test_files_copied_without_a_name_are_listed_until_named(drive, local):
    put(drive, "IMG_9.png")
    mirror.sync(drive, local, unnamed=["IMG_9.png"], now=NOW)
    assert mirror.unnamed_copies(local) == ["IMG_9.png"]
    (drive / "IMG_9.png").rename(drive / "Announcement - Camp.png")
    mirror.sync(drive, local, now=NOW)
    assert mirror.unnamed_copies(local) == []


def test_removed_copies_go_after_thirty_days(tmp_path):
    old = mirror.removed_dir() / time.strftime("%Y-%m-%d", time.localtime(NOW - 31 * 86400))
    new = mirror.removed_dir() / time.strftime("%Y-%m-%d", time.localtime(NOW - 2 * 86400))
    for d in (old, new):
        (d / "Announcements").mkdir(parents=True)
    assert mirror.tidy_removed(NOW) == 1 and not old.exists() and new.exists()


def test_what_changed_is_kept_by_day_for_a_week(drive, local):
    put(drive, "Announcement - Camp.png")
    mirror.note_changes("Announcements", mirror.sync(drive, local, now=NOW - 9 * 86400), NOW - 9 * 86400)
    put(drive, "Giving - Christmas.png")
    mirror.note_changes("Announcements", mirror.sync(drive, local, now=NOW), NOW)
    got = mirror.changes(NOW)
    assert [(c["kind"], c["name"], c["folder"]) for c in got] == [("new", "Giving - Christmas", "Announcements")]
    assert mirror.changes(NOW, since=NOW - 1) == got and mirror.changes(NOW, since=NOW) == []


@pytest.mark.parametrize("path,cloud", [
    (r"G:\My Drive\Sunday Sync\PREACH", True),
    (r"G:\Shared drives\Media\Preach", True),
    (r"C:\Users\Tech\OneDrive\Documents\Media", True),
    ("/Users/x/Library/CloudStorage/GoogleDrive-a@b.c/My Drive/x", True),
    ("/Users/x/Library/Mobile Documents/com~apple~CloudDocs/x", True),
    (r"C:\Users\Tech\Dropbox\Slides", True),
    (r"C:\Users\Tech\ProPresenter Media\Announcements", False),
    (r"C:\Users\Tech\Documents\ProPresenter\Loop Videos", False)])
def test_in_cloud(path, cloud):
    assert mirror.in_cloud(path) is cloud


def test_default_folder_is_in_home_and_safe():
    p = mirror.default_folder('Sunday: "Preach"?')
    assert p.parent == Path.home() / "ProPresenter Media" and p.name == "Sunday Preach"
