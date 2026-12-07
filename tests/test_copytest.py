"""The rig test for local copies: --copy-test new, overwrite, swap and look."""
import os

import pytest
from PIL import Image

import config
import copytest
import mirror
import propresenter


@pytest.fixture
def said():
    return []


def run(said, step, folder=None, **kw):
    return copytest.main(step, folder, say=said.append, **kw)


def log():
    return (config.CONFIG_DIR / "copy-test.log").read_text("utf-8")


def test_new_overwrite_and_swap_each_put_in_a_new_screen(tmp_path, said):
    folder = tmp_path / "Rig test"
    folder.mkdir()
    screen = folder / "Copy test.png"
    seen = []
    for step in ("new", "overwrite", "swap"):
        assert run(said, step, str(folder)) == 0, said[-1]
        assert sorted(os.listdir(folder)) == ["Copy test.png"]  # never a .part left behind
        with Image.open(screen) as img:
            assert img.size == (1920, 1080)
        seen.append((screen.read_bytes(), os.stat(screen).st_ino))
    assert len({data for data, _ in seen}) == 3
    assert seen[1][1] == seen[0][1]  # overwritten in place: the same file
    assert seen[2][1] != seen[1][1]  # swapped in: a new file under the same name
    assert "screen A" in said[0] and "no .part" in said[0]
    assert "screen B" in said[1] and "written over in place" in said[1]
    assert "screen C" in said[2] and "swapped in" in said[2]
    assert log().count("Copy test: screen") == 3


def test_new_goes_through_a_part_file_then_its_name(tmp_path, said, monkeypatch):
    names = []
    real = os.rename
    monkeypatch.setattr(mirror.os, "rename", lambda a, b: (names.append((os.path.basename(a), os.path.basename(b))),
                                                          real(a, b))[1])
    assert run(said, "new", str(tmp_path)) == 0
    assert names == [("Copy test.png.part", "Copy test.png")]


def test_new_twice_is_refused_and_keeps_the_file(tmp_path, said):
    run(said, "new", str(tmp_path))
    before = (tmp_path / "Copy test.png").read_bytes()
    assert run(said, "new", str(tmp_path)) == 1
    assert "already in" in said[-1]
    assert (tmp_path / "Copy test.png").read_bytes() == before


@pytest.fixture
def folder(tmp_path):
    path = tmp_path / "Rig test"
    path.mkdir()
    return path


@pytest.mark.parametrize("step", ["overwrite", "swap"])
def test_a_change_before_new_asks_for_new_first(folder, said, step):
    assert run(said, step, str(folder)) == 1
    assert "Run the new step first" in said[-1]
    assert os.listdir(folder) == []


def test_a_screen_in_use_is_said_and_nothing_is_left_behind(folder, said, monkeypatch):
    run(said, "new", str(folder))

    def in_use(*a, **kw):
        raise PermissionError("in use")
    monkeypatch.setattr(mirror.os, "replace", in_use)
    assert run(said, "swap", str(folder)) == 1
    assert "in use" in said[-1] and "Take it off screen" in said[-1]
    assert sorted(os.listdir(folder)) == ["Copy test.png"]


def test_without_a_folder_it_uses_propresenter_media_copy_test():
    said = []
    assert copytest.main("new", say=said.append) == 0
    assert (config.default_copy_folder("Copy test") / "Copy test.png").is_file()


def test_a_folder_that_isn_t_there_is_said(tmp_path, said):
    assert run(said, "new", str(tmp_path / "nope")) == 1
    assert "can't find the folder" in said[-1]


@pytest.mark.parametrize("step", ["", "delete", None])
def test_an_unknown_step_lists_the_steps(said, step):
    assert copytest.main(step, say=said.append) == 1
    assert "new, overwrite, swap, look" in said[-1]


def fake_pp(port=55416, bin_=None, sheets=None):
    found = {"port": port, "typed": False, "open": bool(port),
             "text": "Found ProPresenter on port %d" % port if port else propresenter.NOT_OPEN}

    def get(url, timeout):
        if url.endswith("/v1/media/playlists"):
            return [{"id": {"uuid": "m%d" % i, "name": n}} for i, n in enumerate(bin_ or {})]
        if "/v1/media/playlist/" in url:
            name = list(bin_ or {})[int(url.split("/m")[-1].split("?")[0])]
            return {"items": [{"id": {"name": n}} for n in bin_[name]]}
        if url.endswith("/v1/playlists"):
            return [{"id": {"uuid": "p%d" % i, "name": n}} for i, n in enumerate(sheets or {})]
        if "/v1/playlist/" in url:
            name = list(sheets or {})[int(url.split("/p")[-1].split("?")[0])]
            return {"items": [{"id": {"name": n}, "type": "media"} for n in sheets[name]]}
        raise AssertionError(url)
    return (lambda saved, get=None: found), get


def test_look_says_where_propresenter_answers_and_which_playlists_show_the_screen():
    locate, get = fake_pp(bin_={"Rig test": ["Copy test"], "Announcements": ["Welcome"]},
                          sheets={"Sunday": ["Welcome", "Copy test"]})
    code, text = copytest.look(get, locate)
    assert code == 0
    assert text == ("Copy test: Found ProPresenter on port 55416. 'Copy test' is in the media playlist Rig test. "
                    "The playlist Sunday uses it.")


def test_look_before_the_smart_playlist_lists_it():
    locate, get = fake_pp(bin_={"Announcements": ["Welcome"]})
    code, text = copytest.look(get, locate)
    assert code == 1 and "isn't in any media playlist yet" in text and "No playlist uses it yet" in text


def test_look_with_propresenter_closed_says_so():
    locate, get = fake_pp(port=None)
    assert copytest.look(get, locate) == (1, "Copy test: ProPresenter isn't open.")


def test_look_asks_the_port_typed_in_settings_first(monkeypatch):
    config.save(watch={"propresenter_port": 50123})
    asked = []
    monkeypatch.setattr(propresenter, "locate", lambda saved, get=None: asked.append(saved) or {
        "port": None, "typed": False, "open": False, "text": propresenter.NOT_OPEN})
    said = []
    assert copytest.main("look", say=said.append) == 1
    assert asked == [50123] and said == ["Copy test: ProPresenter isn't open."]


def test_the_app_runs_the_copy_test_from_its_command_line(monkeypatch):
    import desktop
    got = []
    monkeypatch.setattr(copytest, "main", lambda *a: got.append(a) or 0)
    assert desktop.main(["--copy-test", "swap", "C:/Rig test"]) == 0
    assert desktop.main(["--copy-test", "look"]) == 0
    assert got == [("swap", "C:/Rig test"), ("look",)]
