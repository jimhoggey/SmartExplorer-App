import json
import os
from pathlib import Path

import pytest

import config
import renamer
import scanner


def test_scan(tmp_path):
    for n in ["b.PNG", "a.mp4", "c.txt", "d.pdf", "e.HEIC", "._e.HEIC"]:
        (tmp_path / n).write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "x.png").write_bytes(b"x")
    items = scanner.scan(str(tmp_path))
    assert [(i["name"], i["kind"], i["id"]) for i in items] == [
        ("a.mp4", "video", 0), ("b.PNG", "image", 1), ("d.pdf", "pdf", 2), ("e.HEIC", "image", 3)]
    assert items[0]["path"] == str(tmp_path / "a.mp4")


@pytest.mark.parametrize("name,kind", [
    ("a.JPG", "image"), ("a.jpeg", "image"), ("a.jfif", "image"), ("a.jpe", "image"), ("a.png", "image"),
    ("a.webp", "image"), ("a.gif", "image"), ("a.bmp", "image"), ("a.tif", "image"), ("a.heic", "image"),
    ("a.heif", "image"), ("a.avif", "image"), ("a.psd", "image"),
    ("a.mp4", "video"), ("a.MOV", "video"), ("a.m4v", "video"), ("a.avi", "video"), ("a.wmv", "video"),
    ("a.mkv", "video"), ("a.webm", "video"), ("a.mpg", "video"), ("a.mpeg", "video"), ("a.mts", "video"),
    ("a.m2ts", "video"), ("a.3gp", "video"),
    ("a.pdf", "pdf"), ("a.PDF", "pdf"),
    ("a.txt", None), ("a.docx", None), ("desktop.ini", None), ("a.tmp", None), ("a.png.part", None)])
def test_every_common_picture_video_and_pdf_type_is_recognised(name, kind):
    """Windows saves some JPEGs as .jfif, phones send HEIC, Canva can export WebM: none of
    them may be left out because of its type, whatever the case of its extension."""
    assert scanner.kind(name) == kind


def test_scan_sorts_canva_exports_naturally(tmp_path):
    for n in ["10.png", "2.png", "1.png", "Deck - 11.png", "Deck - 9.png"]:
        (tmp_path / n).write_bytes(b"x")
    assert [i["name"] for i in scanner.scan(str(tmp_path))] == ["1.png", "2.png", "10.png", "Deck - 9.png", "Deck - 11.png"]


def test_scan_mixes_folders_and_files_once_each(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    for p in [a / "1.png", a / "2.png", b / "x.jpg", b / "notes.txt"]:
        p.write_bytes(b"x")
    items = scanner.scan(str(a), str(a / "2.png"), str(b / "x.jpg"), str(b / "notes.txt"), str(tmp_path / "gone.png"))
    assert [i["path"] for i in items] == [str(a / "1.png"), str(a / "2.png"), str(b / "x.jpg")]
    assert [i["id"] for i in items] == [0, 1, 2]


def test_config_model_falls_back_from_retired(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "cfg")
    assert config.model() == config.DEFAULT_MODEL
    config.save(model="google/gemini-2.5-flash")  # being retired by Google
    assert config.model() == config.DEFAULT_MODEL
    config.save(model="someone/custom-model")
    assert config.model() == "someone/custom-model"


def test_config_roundtrip_and_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "cfg")
    assert config.load() == {}
    assert config.save(key="k") == {"key": "k"}
    assert config.load()["key"] == "k"
    assert config.save(model="m") == {"key": "k", "model": "m"}
    (tmp_path / "cfg" / "config.json").write_text("{not json")
    assert config.load() == {}


def test_sanitize():
    assert renamer.sanitize("Giving: Full/Details?", ".png") == "Giving Full Details.png"
    assert renamer.sanitize("  \x01 ", ".png") == "Untitled.png"
    assert renamer.sanitize("a" * 200, ".png") == "a" * 100 + ".png"
    assert renamer.sanitize("con", ".png") == "_con.png"
    assert renamer.sanitize("Aux. Details", ".png") == "_Aux. Details.png"
    assert renamer.sanitize("Scripture - John 3:16", ".png") == "Scripture - John 3.16.png"


def test_plan_collisions_and_unchanged(tmp_path):
    (tmp_path / "Giving.png").write_bytes(b"x")
    for n in ["one.png", "two.png", "same.png"]:
        (tmp_path / n).write_bytes(b"x")
    items = [
        {"path": str(tmp_path / "one.png"), "new_name": "Giving"},
        {"path": str(tmp_path / "two.png"), "new_name": "Giving"},
        {"path": str(tmp_path / "same.png"), "new_name": "same"},
    ]
    assert renamer.plan(items) == [
        (str(tmp_path / "one.png"), str(tmp_path / "Giving (2).png")),
        (str(tmp_path / "two.png"), str(tmp_path / "Giving (3).png")),
    ]


def test_plan_collisions_are_per_folder(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    one, two = tmp_path / "a" / "1.png", tmp_path / "b" / "1.png"
    one.write_bytes(b"x")
    two.write_bytes(b"x")
    items = [{"path": str(one), "new_name": "Giving"}, {"path": str(two), "new_name": "Giving"}]
    assert [Path(new).name for _, new in renamer.plan(items)] == ["Giving.png", "Giving.png"]


def test_apply_never_overwrites_a_file_that_appeared(tmp_path):
    a = tmp_path / "a.png"
    a.write_bytes(b"a")
    (tmp_path / "x.png").write_bytes(b"precious")
    r = renamer.apply([(str(a), str(tmp_path / "x.png"))], tmp_path / "journal")
    assert r["renamed"] == 0 and "a.png" in r["error"]
    assert (tmp_path / "x.png").read_bytes() == b"precious" and a.exists()


def test_apply_and_undo(tmp_path):
    a, b = tmp_path / "a.png", tmp_path / "b.png"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    journal = tmp_path / "journal"
    pairs = [(str(a), str(tmp_path / "x.png")), (str(b), str(tmp_path / "y.png"))]
    jid = renamer.apply(pairs, journal)["journal"]
    assert not a.exists() and (tmp_path / "x.png").read_bytes() == b"a"
    assert json.loads((journal / (jid + ".json")).read_text()) == [list(p) for p in pairs]
    assert renamer.undo(jid, journal) == [[str(tmp_path / "y.png"), str(b)], [str(tmp_path / "x.png"), str(a)]]
    assert a.read_bytes() == b"a" and b.read_bytes() == b"b"
    assert not (journal / (jid + ".json")).exists()


def test_apply_partial_failure_is_journaled(tmp_path):
    a = tmp_path / "a.png"
    a.write_bytes(b"a")
    pairs = [(str(tmp_path / "missing.png"), str(tmp_path / "y.png")), (str(a), str(tmp_path / "x.png"))]
    r = renamer.apply(pairs, tmp_path / "journal")
    assert r["renamed"] == 1 and "missing.png" in r["error"]  # it carried on past the failure
    assert r["moved"] == [[str(a), str(tmp_path / "x.png")]]
    assert len(renamer.undo(r["journal"], tmp_path / "journal")) == 1 and a.exists()


def in_use_error():
    """What Windows raises for a file another program has open (ProPresenter, say)."""
    e = PermissionError(13, "The process cannot access the file because it is being used by another process")
    e.winerror = 32
    return e


def test_a_file_in_use_does_not_stop_the_others_and_is_explained(tmp_path, monkeypatch):
    files = [tmp_path / n for n in ("a.png", "b.png", "c.png")]
    for f in files:
        f.write_bytes(b"x")
    real = os.rename

    def rename(old, new):
        if Path(old).name == "b.png":
            raise in_use_error()
        real(old, new)

    monkeypatch.setattr(renamer.os, "rename", rename)
    pairs = [(str(f), str(f.with_name("New " + f.name))) for f in files]
    r = renamer.apply(pairs, tmp_path / "journal")
    assert r["renamed"] == 2 and [Path(old).name for old, _ in r["moved"]] == ["a.png", "c.png"]
    assert [x["path"] for x in r["failed"]] == [str(files[1])] and r["failed"][0]["to"] == pairs[1][1]
    assert "open in another program" in r["failed"][0]["why"] and "b.png" in r["error"]
    assert files[1].exists() and (tmp_path / "New a.png").exists() and (tmp_path / "New c.png").exists()


def test_plan_skips_missing_files(tmp_path):
    assert renamer.plan([{"path": str(tmp_path / "nope.png"), "new_name": "x"}]) == []


def test_scan_survives_unicode_digits(tmp_path):
    for n in ["Room 1²3.png", "Room 2.png"]:
        (tmp_path / n).write_bytes(b"x")
    assert [i["name"] for i in scanner.scan(str(tmp_path))] == ["Room 1²3.png", "Room 2.png"]


def test_siblings_lists_other_files_in_the_batch_folders(tmp_path):
    for n in ["1.png", "2.png", "Giving.png", "Giving.pdf", "notes.txt", ".DS_Store"]:
        (tmp_path / n).write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    batch = [i for i in scanner.scan(str(tmp_path)) if i["name"] in ("1.png", "2.png")]
    assert scanner.siblings(batch) == ["Giving", "notes"]


def test_save_writes_atomically_and_leaves_no_temp_file(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    swaps = []
    real = os.replace
    monkeypatch.setattr(config.os, "replace", lambda a, b: (swaps.append((Path(a).name, Path(b).name)), real(a, b)))
    config.save(key="sk")
    assert config.load()["key"] == "sk"
    assert swaps and swaps[0][1] == "config.json" and swaps[0][0].endswith(".tmp")
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]


def test_write_json_retries_while_the_file_is_busy(tmp_path, monkeypatch):
    calls = []
    real = os.replace

    def busy_once(a, b):
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError("in use")  # Windows: another process is reading it
        real(a, b)

    monkeypatch.setattr(config.os, "replace", busy_once)
    monkeypatch.setattr(config.time, "sleep", lambda s: None)
    config.write_json(tmp_path / "x.json", {"a": 1})
    assert json.loads((tmp_path / "x.json").read_text()) == {"a": 1} and len(calls) == 2


def test_watch_settings_defaults_and_clamps(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    assert config.watch_settings() == config.WATCH_DEFAULTS
    config.save(watch={"enabled": "yes", "folder": 7, "startup_wait_min": 99, "monthly_limit_usd": -3, "autostart": True})
    s = config.watch_settings()
    assert s["enabled"] is False and s["folders"] == [] and s["autostart"] is True
    assert s["startup_wait_min"] == 30 and s["monthly_limit_usd"] == 0.0
    config.save(watch={"enabled": True, "folders": ["/x"], "startup_wait_min": True, "monthly_limit_usd": 12.5})
    s = config.watch_settings()
    assert s["enabled"] is True and s["folders"] == ["/x"] and s["startup_wait_min"] == 3 and s["monthly_limit_usd"] == 12.5
    (tmp_path / "config.json").write_text("{broken")
    assert config.watch_settings() == config.WATCH_DEFAULTS
    config.save(watch="nonsense")
    assert config.watch_settings() == config.WATCH_DEFAULTS


def test_watch_settings_folders_carry_the_old_single_folder_over(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    s = config.watch_settings()
    assert s["folders"] == [] and "folder" not in s
    s["folders"].append("/changed")  # a copy: the defaults stay as they are
    assert config.WATCH_DEFAULTS["folders"] == []
    config.save(watch={"enabled": True, "folder": "/x/Sunday Media"})  # saved before several folders
    assert config.watch_settings()["folders"] == ["/x/Sunday Media"]
    config.save(watch={"folders": ["G:/My Drive/Sunday", "g:\\my drive\\sunday\\", '"G:\\My Drive\\Youth"']})
    assert config.watch_settings()["folders"] == ["G:/My Drive/Sunday", "G:\\My Drive\\Youth"]  # Windows spellings, Copy as path quotes
    many = ["/x/A", "/x/a/", 7, "", " ", "/x/B"] + ["/x/F%d" % i for i in range(20)]
    config.save(watch={"folders": many, "folder": "/x/ignored"})
    folders = config.watch_settings()["folders"]
    assert folders[:3] == ["/x/A", "/x/B", "/x/F0"] and len(folders) == config.MAX_FOLDERS


def _named(*names, folder="/x/Slides"):
    return [{"path": "%s/%s" % (folder, n), "name": n} for n in names]


@pytest.mark.parametrize("names", [
    ["%d.png" % n for n in range(1, 11)],
    ["Slide1.png", "Slide2.png", "Slide3.png"],
    ["Sermon.001.png", "Sermon.002.png"],
    ["01 Welcome.png", "02 Giving.png"],
    ["1.png", "2.png", "4.png"],  # gaps allowed: deleted slides
])
def test_looks_numbered(names):
    assert scanner.looks_numbered(_named(*names))


@pytest.mark.parametrize("names", [
    ["IMG_4521.jpg", "IMG_4522.jpg"],  # a camera's numbers, not a deck
    ["Giving.png", "Sermon.png"],
    ["1.png"],  # one file has no order to keep
    ["1.png", "1 copy.png"],
    ["1-a.png", "1-b.png"],  # the same number twice
    ["1.png", "2.png", "Giving.png"],
])
def test_looks_numbered_rejects(names):
    assert not scanner.looks_numbered(_named(*names))


def test_looks_numbered_checks_each_folder():
    assert scanner.looks_numbered(_named("1.png", "2.png") + _named("Slide1.png", "Slide2.png", folder="/y"))
    assert not scanner.looks_numbered(_named("1.png", "2.png") + _named("a.png", "b.png", folder="/y"))


def test_order_numbers_per_folder_with_at_least_two_digits():
    assert scanner.order_numbers(_named("a", "b", "c")) == ["01", "02", "03"]
    assert scanner.order_numbers(_named(*map(str, range(100))))[:2] == ["001", "002"]
    assert scanner.order_numbers(_named("a", "b") + _named("c", folder="/y")) == ["01", "02", "01"]
