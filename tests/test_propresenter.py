import json
import plistlib
import socket
import urllib.error
from urllib.parse import parse_qs, unquote, urlparse

import pytest

import propresenter as pp

BASE = "http://127.0.0.1:59607"


def media(name, uuid=None, index=0):
    """A run sheet's media item, the shape Runsheet Pilot writes and reads back."""
    uuid = uuid or "A-" + name
    return {"id": {"uuid": uuid, "name": name, "index": index}, "type": "media", "target_uuid": uuid,
            "destination": "presentation"}


def header(name):
    return {"id": {"uuid": "", "name": name, "index": 0}, "type": "header",
            "header_color": {"red": 0, "green": 0.5, "blue": 0, "alpha": 1}}


def presentation(name):
    return {"id": {"uuid": "P-" + name, "name": name, "index": 0}, "type": "presentation",
            "presentation_info": {"presentation_uuid": "P-" + name}}


class FakePP:
    """ProPresenter's API as far as the check uses it. Media playlists are served 100 items at a
    time from ?start=, as the real one does. run_sheets_page: "no" (all items at once, ?start=
    ignored), "yes" (100 at a time) or "refuse" (an error for ?start=)."""

    def __init__(self, bin=None, sheets=None, media_tree=None, tree=None, honour_start=True, run_sheets_page="no"):
        self.bin = {}  # uuid -> (name, [item names])
        for i, (name, names) in enumerate((bin or {}).items()):
            self.bin["M%d" % i] = (name, list(names))
        self.sheets = {}  # uuid -> (name, [items])
        for i, (name, items) in enumerate((sheets or {}).items()):
            self.sheets["S%d" % i] = (name, list(items))
        self.media_tree = media_tree if media_tree is not None else [
            {"id": {"uuid": u, "name": n, "index": i}, "type": "playlist", "children": []}
            for i, (u, (n, _)) in enumerate(self.bin.items())]
        self.tree = tree if tree is not None else [
            {"id": {"uuid": u, "name": n, "index": i}, "field_type": "playlist", "children": []}
            for i, (u, (n, _)) in enumerate(self.sheets.items())]
        self.honour_start = honour_start
        self.run_sheets_page = run_sheets_page
        self.calls, self.timeouts = [], []

    def get(self, url, timeout):
        self.calls.append(url)
        self.timeouts.append(timeout)
        u = urlparse(url)
        assert u.scheme + "://" + u.netloc == BASE
        start = int(parse_qs(u.query).get("start", ["0"])[0])
        uuid = unquote(u.path.rsplit("/", 1)[-1])
        if u.path == "/v1/media/playlists":
            return self.media_tree
        if u.path == "/v1/playlists":
            return self.tree
        if u.path.startswith("/v1/media/playlist/"):
            name, names = self.bin[uuid]
            start = start if self.honour_start else 0
            items = [{"id": {"uuid": "%s-%d" % (uuid, i), "name": n, "index": i}} for i, n in enumerate(names)]
            return {"id": {"uuid": uuid, "name": name}, "items": items[start:start + 100]}
        if u.path.startswith("/v1/playlist/"):
            name, items = self.sheets[uuid]
            if u.query and self.run_sheets_page == "refuse":
                raise urllib.error.HTTPError(url, 400, "Bad Request", {}, None)
            if self.run_sheets_page == "yes":
                items = items[start:start + 100]
            return {"id": {"uuid": uuid, "name": name}, "items": items}
        raise AssertionError("unexpected request " + url)


def folder(name, files, recent=()):
    return {"name": name, "files": list(files), "recent": list(recent)}


def run(copies, gone=(), **fake):
    p = FakePP(**fake)
    return pp.check(copies, list(gone), BASE, get=p.get, now=1000.0), p


# ---- Reading ProPresenter ----

def test_media_playlists_inside_folders_at_any_depth_are_read():
    tree = [
        {"id": {"uuid": "G1", "name": "Church"}, "type": "group", "children": [
            {"id": {"uuid": "G2", "name": "Sunday"}, "type": "group", "children": [
                {"id": {"uuid": "M0", "name": "SYNC Announcements"}, "type": "playlist", "children": []}]}]},
        {"id": {"uuid": "M1", "name": "Loops"}, "type": "playlist", "children": []},
    ]
    p = FakePP(bin={"SYNC Announcements": ["Announcement - Easter"], "Loops": ["Pre Service Loop"]}, media_tree=tree)
    assert pp.media_bin(BASE, get=p.get) == {"SYNC Announcements": ["Announcement - Easter"],
                                             "Loops": ["Pre Service Loop"]}
    assert not any("/G1" in c or "/G2" in c for c in p.calls), "a folder has no items to ask for"


def test_run_sheets_inside_folders_at_any_depth_give_their_media_items():
    tree = [{"id": {"uuid": "G1", "name": "2026"}, "field_type": "group", "children": [
        {"id": {"uuid": "G2", "name": "December"}, "field_type": "group", "children": [
            {"id": {"uuid": "S0", "name": "Sunday 7 Dec"}, "field_type": "playlist", "children": []}]}]}]
    p = FakePP(sheets={"Sunday 7 Dec": [header("Welcome"), media("Announcement - Easter"),
                                        presentation("Amazing Grace"), media("  Preach - Title  ")]}, tree=tree)
    assert pp.playlist_media(BASE, get=p.get) == [
        {"playlist": "Sunday 7 Dec", "item": "Announcement - Easter"},
        {"playlist": "Sunday 7 Dec", "item": "Preach - Title"}]


def test_every_page_of_a_big_media_playlist_is_read():
    names = ["Slide %d" % i for i in range(250)]
    p = FakePP(bin={"SYNC Preach": names})
    assert pp.media_bin(BASE, get=p.get) == {"SYNC Preach": names}
    assert [c.split("?")[-1] for c in p.calls[1:]] == ["start=0", "start=100", "start=200"]


def test_a_propresenter_that_ignores_start_cant_loop_forever():
    p = FakePP(bin={"SYNC Preach": ["Slide %d" % i for i in range(250)]}, honour_start=False)
    assert len(pp.media_bin(BASE, get=p.get)["SYNC Preach"]) == 100
    assert len(p.calls) == 1 + 2


@pytest.mark.parametrize("paging, calls", [("no", 2), ("yes", 2), ("refuse", 2)])
def test_a_run_sheet_over_100_items_is_read_whole(paging, calls):
    items = [media("Slide %d" % i, index=i) for i in range(150)]
    p = FakePP(sheets={"Conference": items}, run_sheets_page=paging)
    assert len(pp.playlist_media(BASE, get=p.get)) == 150
    assert len(p.calls) == 1 + calls
    assert "?" not in p.calls[1], "the first read asks the way Runsheet Pilot does"


def test_a_playlist_id_stays_one_path_segment():
    tree = [{"id": {"uuid": "../../v1/x?y=", "name": "Odd"}, "type": "playlist"}]
    calls = []

    def get(url, timeout):
        calls.append(url)
        return tree if len(calls) == 1 else {"items": []}

    pp.media_bin(BASE, get=get)
    assert calls[1] == BASE + "/v1/media/playlist/..%2F..%2Fv1%2Fx%3Fy%3D?start=0"


def test_two_media_playlists_with_one_name_are_both_kept():
    tree = [{"id": {"uuid": "M0", "name": "Sync"}, "type": "playlist"},
            {"id": {"uuid": "M1", "name": "Sync"}, "type": "playlist"}]
    p = FakePP(media_tree=tree)
    p.bin = {"M0": ("Sync", ["a"]), "M1": ("Sync", ["b"])}
    assert pp.media_bin(BASE, get=p.get) == {"Sync": ["a"], "Sync (2)": ["b"]}


def test_a_sidebar_entry_without_items_is_skipped():
    tree = [{"id": {"uuid": "M0", "name": "Sync"}, "type": "playlist"},
            {"id": {"uuid": "X", "name": "Not a playlist"}, "type": "playlist"}]

    def get(url, timeout):
        if url.endswith("/v1/media/playlists"):
            return tree
        return {"items": [{"id": {"uuid": "1", "name": "a"}}]} if "/M0" in url else {"id": {"uuid": "X"}}

    assert pp.media_bin(BASE, get=get) == {"Sync": ["a"]}


def test_requests_have_a_timeout_of_a_few_seconds():
    _, p = run([folder("Announcements", ["a"])], gone=["b"], bin={"Sync": ["a"]}, sheets={"Sunday": [media("a")]})
    assert p.timeouts and all(4 <= t <= 6 for t in p.timeouts)


# ---- Which playlist links a folder ----

def test_linked_by_the_playlist_holding_its_files():
    r, _ = run([folder("Announcements", ["Announcement - Easter", "Giving - Christmas"])],
               bin={"SYNC Announcements": ["Announcement - Easter", "Giving - Christmas"]})
    assert r["open"] is True
    assert r["linked"] == {"Announcements": "SYNC Announcements"}
    assert r["lines"][0] == {"ok": True, "text": "Announcements: linked by SYNC Announcements"}
    assert r["at"] == 1000.0 and r["error"] is None


def test_an_exact_match_beats_a_bigger_playlist_holding_the_same_files():
    r, _ = run([folder("Announcements", ["a", "b"])],
               bin={"All media": ["a", "b", "c", "d"], "SYNC Announcements": ["b", "a"]})
    assert r["linked"] == {"Announcements": "SYNC Announcements"}


def test_names_match_whatever_their_case_and_spaces():
    r, _ = run([folder("Announcements", ["Announcement - Easter"])],
               bin={"Sync": ["  announcement - EASTER "]})
    assert r["lines"][0]["ok"] is True


def test_with_none_holding_them_all_the_one_holding_most_is_named_with_what_it_misses():
    r, _ = run([folder("Announcements", ["a", "b", "c", "d"])], bin={"Old": ["a"], "SYNC Announcements": ["a", "b"]})
    assert r["linked"] == {"Announcements": "SYNC Announcements"}
    assert r["lines"][0] == {"ok": False, "text": "Announcements: SYNC Announcements is missing 2 files: c, d. "
                                                  "Check it links the local copy"}


def test_a_long_list_of_missing_files_is_cut_short():
    r, _ = run([folder("Preach", ["a", "b", "c", "d", "e", "f", "g"])], bin={"Sync": ["a"]})
    assert r["lines"][0]["text"] == "Preach: Sync is missing 6 files: b, c, d and 3 more. Check it links the local copy"


def test_no_playlist_showing_the_files_is_a_failure():
    r, _ = run([folder("Announcements", ["a"])], bin={"Loops": ["z"]})
    assert r["linked"] == {"Announcements": None}
    assert r["lines"][0] == {"ok": False, "text": "Announcements: no ProPresenter smart playlist shows these "
                                                  "files. Link its local copy in ProPresenter"}


def test_recent_files_missing_from_the_playlist_are_fine():
    r, _ = run([folder("Announcements", ["a", "b", "c"], recent=["c"])], bin={"Sync": ["a", "b"]})
    assert r["lines"][0] == {"ok": True, "text": "Announcements: linked by Sync, 1 new file still to show up"}


def test_a_recent_file_propresenter_already_lists_isnt_mentioned():
    r, _ = run([folder("Announcements", ["a", "c"], recent=["c"])], bin={"Sync": ["a", "c"]})
    assert r["lines"][0]["text"] == "Announcements: linked by Sync"


def test_a_folder_of_only_new_files_waits_for_propresenter():
    r, _ = run([folder("Preach", ["Preach - Title"], recent=["Preach - Title"])], bin={"Loops": ["z"]})
    assert r["lines"][0] == {"ok": None, "text": "Preach: its files are new, and ProPresenter can take a few "
                                                 "minutes to list them"}
    assert r["linked"] == {"Preach": None}
    r, _ = run([folder("Preach", ["Preach - Title"], recent=["Preach - Title"])], bin={"Sync": ["Preach - Title"]})
    assert r["lines"][0] == {"ok": True, "text": "Preach: linked by Sync"}


def test_an_empty_local_copy_is_nothing_to_check_yet():
    r, _ = run([folder("Countdown", [])], bin={"Sync": ["a"], "Empty": []})
    assert r["lines"][0] == {"ok": None, "text": "Countdown: nothing to check yet, the local copy is empty"}
    assert r["linked"] == {"Countdown": None}


# ---- Run sheets pointing at removed files ----

def test_a_run_sheet_still_using_a_removed_screen_is_broken():
    r, _ = run([], gone=["announcement - easter "], bin={"Sync": ["Giving - Christmas"]},
               sheets={"Sunday 7 Dec": [header("Notices"), media("Announcement - Easter"),
                                        media("Announcement - Easter", index=4), media("Giving - Christmas")],
                       "Sunday 14 Dec": [media("Giving - Christmas")]})
    assert r["broken"] == [{"playlist": "Sunday 7 Dec", "item": "Announcement - Easter"}]
    assert r["lines"] == [{"ok": False, "text": "Sunday 7 Dec still uses 'Announcement - Easter' (removed): "
                                                "update it in Runsheet Pilot"}]


def test_a_removed_name_back_in_the_bin_is_not_broken():
    r, _ = run([], gone=["Announcement - Easter"], bin={"Sync": ["Announcement - Easter"]},
               sheets={"Sunday 7 Dec": [media("Announcement - Easter")]})
    assert r["broken"] == []
    assert r["lines"] == [{"ok": True, "text": "No playlist uses a removed screen"}]


def test_a_name_never_removed_is_not_broken_even_when_missing_from_the_bin():
    r, _ = run([], gone=["Something else"], sheets={"Sunday 7 Dec": [media("Dragged in by hand")]})
    assert r["broken"] == []


def test_nothing_removed_means_the_run_sheets_arent_read():
    r, p = run([folder("Announcements", ["a"])], gone=[], bin={"Sync": ["a"]}, sheets={"Sunday": [media("a")]})
    assert r["lines"][-1] == {"ok": True, "text": "No playlist uses a removed screen"}
    assert not any("/v1/playlist" in c and "/media/" not in c for c in p.calls)


# ---- ProPresenter closed, odd answers, bugs ----

@pytest.mark.parametrize("error", [pp.Unavailable("no"), ConnectionRefusedError(61, "Connection refused"),
                                   socket.timeout("timed out"), urllib.error.URLError("refused")])
def test_propresenter_not_reachable_says_it_isnt_open_once(error):
    def get(url, timeout):
        raise error

    r = pp.check([folder("Announcements", ["a"]), folder("Preach", ["b"])], ["x"], BASE, get=get)
    assert r["open"] is False
    assert r["lines"] == [{"ok": None, "text": "ProPresenter isn't open"}]
    assert r["linked"] == {"Announcements": None, "Preach": None}
    assert r["broken"] == [] and r["error"]


def test_no_port_means_propresenter_cant_be_asked():
    r = pp.check([folder("Announcements", ["a"])], [], None, get=lambda url, timeout: pytest.fail("asked"))
    assert r["open"] is False and r["lines"] == [{"ok": None, "text": "ProPresenter isn't open"}]


def test_propresenter_closing_mid_check_says_it_isnt_open():
    p = FakePP(bin={"Sync": ["a"]})

    def get(url, timeout):
        if url.endswith("/v1/playlists"):
            raise ConnectionResetError(54, "reset")
        return p.get(url, timeout)

    r = pp.check([folder("Announcements", ["a"])], ["x"], BASE, get=get)
    assert r["open"] is False and r["lines"] == [{"ok": None, "text": "ProPresenter isn't open"}]
    assert r["linked"] == {"Announcements": None}


def test_a_real_request_to_a_closed_port_says_it_isnt_open():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    r = pp.check([folder("Announcements", ["a"])], [], pp.base_url(port))
    assert r["open"] is False and r["lines"] == [{"ok": None, "text": "ProPresenter isn't open"}]


def _answers(tree=None, page=None, error=None):
    def get(url, timeout):
        if error:
            raise error
        if url.endswith("/v1/media/playlists"):
            return [{"id": {"uuid": "M0", "name": "Sync"}, "type": "playlist"}] if tree is None else tree
        return page
    return get


@pytest.mark.parametrize("get", [
    _answers(tree={"playlists": []}),
    _answers(tree="nope"),
    _answers(page=["not", "a", "dict"]),
    _answers(page={"items": "not a list"}),
    _answers(page={"id": {"uuid": "M0"}}),  # no items anywhere
    _answers(error=json.JSONDecodeError("Expecting value", "<html>", 0)),
    _answers(error=urllib.error.HTTPError(BASE, 500, "Server Error", {}, None)),
    _answers(error=TypeError("a bug")),
])
def test_an_answer_the_check_cant_read_is_said_not_failed(get):
    r = pp.check([folder("Announcements", ["a"])], ["a"], BASE, get=get)
    assert r["open"] is True
    assert r["lines"] == [{"ok": None, "text": "Couldn't read ProPresenter's media playlists, so they weren't checked"}]
    assert r["linked"] == {"Announcements": None} and r["broken"] == [] and r["error"]


def test_unreadable_run_sheets_keep_the_folder_lines():
    p = FakePP(bin={"Sync": ["a"]}, tree={"oops": 1})
    r = pp.check([folder("Announcements", ["a"])], ["b"], BASE, get=p.get)
    assert r["lines"] == [
        {"ok": True, "text": "Announcements: linked by Sync"},
        {"ok": None, "text": "Couldn't read ProPresenter's playlists, so removed screens weren't checked"}]
    assert r["linked"] == {"Announcements": "Sync"}


@pytest.mark.parametrize("copies, gone", [
    ([None, "x", {"name": 5, "files": None, "recent": None}], [None, 3]),
    (42, None),
])
def test_the_check_never_raises(copies, gone):
    p = FakePP(bin={"Sync": ["a"]})
    r = pp.check(copies, gone, BASE, get=p.get)
    assert isinstance(r["lines"], list) and r["lines"]


# ---- Finding the port ----

def _mac_home(tmp_path, data):
    path = tmp_path / "Library" / "Preferences" / "com.renewedvision.propresenter.plist"
    path.parent.mkdir(parents=True)
    with path.open("wb") as fh:
        plistlib.dump(data, fh, fmt=plistlib.FMT_BINARY)
    return tmp_path


def _appdata(tmp_path, name, text):
    path = tmp_path / "RenewedVision" / "ProPresenter" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return {"APPDATA": str(tmp_path)}


@pytest.mark.parametrize("saved", [59607, "59607", " 59607 "])
def test_a_saved_port_wins(saved, tmp_path):
    home = _mac_home(tmp_path, {"networkEnabled": True, "networkPort": 50001})
    assert pp.find_port(saved, platform="darwin", home=home) == 59607


@pytest.mark.parametrize("saved", [None, "", "abc", 0, 70000, True, "59 607"])
def test_no_usable_saved_port_falls_back_to_propresenters_preferences(saved, tmp_path):
    home = _mac_home(tmp_path, {"networkEnabled": True, "networkPort": 59558})
    assert pp.find_port(saved, platform="darwin", home=home) == 59558


def test_network_turned_off_in_propresenter_gives_no_port(tmp_path):
    home = _mac_home(tmp_path, {"networkEnabled": False, "networkPort": 59558})
    assert pp.find_port(platform="darwin", home=home) is None


def test_no_preferences_gives_no_port(tmp_path):
    assert pp.find_port(platform="darwin", home=tmp_path) is None
    assert pp.find_port(platform="win32", env={"APPDATA": str(tmp_path)}) is None
    assert pp.find_port(platform="win32", env={}) is None
    assert pp.find_port(platform="linux", home=tmp_path) is None


@pytest.mark.parametrize("name, text, port", [
    ("Preferences.json", json.dumps({"networkEnabled": True, "networkPort": 59607}), 59607),
    ("ProPresenter.ini", "[Network]\nnetworkEnabled=true\nnetworkPort=50123\n", 50123),
    ("Preferences.plist", plistlib.dumps({"networkEnabled": True, "networkPort": 51000}).decode("utf-8"), 51000),
    ("Preferences/Network.json", json.dumps({"network": {"networkPort": 59607, "networkEnabled": True}}), 59607),
])
def test_windows_preferences_give_the_port(name, text, port, tmp_path):
    env = _appdata(tmp_path, name, text)
    assert pp.find_port(platform="win32", env=env) == port


def test_windows_preferences_with_the_network_off_give_no_port(tmp_path):
    env = _appdata(tmp_path, "ProPresenter.ini", "networkEnabled=false\nnetworkPort=50123\n")
    assert pp.find_port(platform="win32", env=env) is None


def test_base_url():
    assert pp.base_url(59607) == "http://127.0.0.1:59607"
    assert pp.base_url("59607") == "http://127.0.0.1:59607"
    assert pp.base_url(None) is None


# ---- Finding ProPresenter by itself ----

REAL_PIDS = pp._pids  # conftest swaps it out so no test looks at this computer's processes

TASKLIST = '"ProPresenter.exe","4321","Console","1","812,344 K"\r\n'
NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1000
  TCP    0.0.0.0:55416          0.0.0.0:0              ABHÖREN         4321
  TCP    127.0.0.1:50010        0.0.0.0:0              LISTENING       4321
  TCP    127.0.0.1:55416        127.0.0.1:61000        ESTABLISHED     4321
  TCP    127.0.0.1:61001        127.0.0.1:55416        TIME_WAIT       0
"""
NETSTAT6 = "  TCP    [::]:55417             [::]:0                 LISTENING       4321\n"
LSOF = "p4321\nf12\nn*:59558\nf13\nn127.0.0.1:50010\nf14\nn[::1]:59558\n"


class Proc:
    def __init__(self, out, code=0):
        self.stdout, self.returncode = out.encode("utf-8"), code


def fake_run(outputs, calls=None):
    """subprocess.run for tasklist/netstat/pgrep/lsof, answered from outputs by program (and netstat's -p)."""
    def run(cmd, **kw):
        assert kw.get("timeout") and kw.get("capture_output")
        if calls is not None:
            calls.append(cmd)
        key = cmd[0] + (":" + cmd[-1] if cmd[0] == "netstat" else "")
        if key not in outputs:
            raise FileNotFoundError(cmd[0])
        return Proc(outputs[key])
    return run


WINDOWS = {"tasklist": TASKLIST, "netstat:TCP": NETSTAT, "netstat:TCPv6": NETSTAT6}
MAC = {"pgrep": "4321\n", "lsof": LSOF}


def propresenter_on(*ports, asked=None):
    """A get() where ProPresenter's API answers /version on these ports, and nothing else does."""
    def get(url, timeout):
        port = int(urlparse(url).port)
        if asked is not None:
            asked.append(port)
        if urlparse(url).path == "/version" and port in ports:
            return {"name": "Booth PC", "platform": "win", "host_description": "ProPresenter 21.3.1", "api_version": "v1"}
        raise ConnectionRefusedError(port)
    return get


@pytest.fixture
def real_scan(monkeypatch):
    monkeypatch.setattr(pp, "_pids", REAL_PIDS)


def test_the_running_propresenter_s_listening_ports_are_found_on_windows():
    run = fake_run(WINDOWS)
    assert REAL_PIDS("win32", run) == [4321]
    # another program's port, a connection and a closing one are left out; the state word may be translated
    assert pp._listening([4321], "win32", run) == [50010, 55416, 55417]


def test_the_running_propresenter_s_listening_ports_are_found_on_a_mac():
    calls = []
    run = fake_run(MAC, calls)
    assert REAL_PIDS("darwin", run) == [4321]
    assert calls[0] == ["pgrep", "-x", "ProPresenter"]  # exactly: its helpers don't count
    assert pp._listening([4321], "darwin", run) == [50010, 59558]
    assert "4321" in calls[1]


def test_propresenter_not_running_has_no_process():
    assert REAL_PIDS("win32", fake_run({"tasklist": "INFO: No tasks are running which match the criteria.\r\n"})) == []
    assert REAL_PIDS("darwin", fake_run({"pgrep": ""})) == []
    assert pp._listening([], "darwin", fake_run({})) == []


def test_a_computer_that_cant_list_processes_can_t_tell():
    assert REAL_PIDS("win32", fake_run({})) is None
    assert REAL_PIDS("linux", fake_run({})) is None


def test_only_propresenter_answering_version_counts():
    assert pp.answers(55416, propresenter_on(55416))
    assert not pp.answers(50010, propresenter_on(55416))
    assert not pp.answers(5000, lambda url, timeout: {"status": "ok"})  # some other web server
    assert not pp.answers(5000, lambda url, timeout: ["ProPresenter"])
    assert not pp.answers(None, propresenter_on(55416))


def test_a_typed_port_that_answers_is_used_without_looking_further():
    asked = []
    found = pp.locate(55416, get=propresenter_on(55416, asked=asked), platform="win32", run=fake_run({}))
    assert found == {"port": 55416, "typed": True, "open": True, "text": "ProPresenter answers on port 55416"}
    assert asked == [55416]


def test_with_nothing_typed_the_port_is_found_from_the_running_propresenter(real_scan, tmp_path):
    asked = []
    found = pp.locate(None, get=propresenter_on(55416, asked=asked), platform="win32", env={"APPDATA": str(tmp_path)},
                      run=fake_run(WINDOWS))
    assert found == {"port": 55416, "typed": False, "open": True, "text": "Found ProPresenter on port 55416"}
    assert asked == [50010, 55416]  # ports that aren't its API are asked and passed over


def test_a_stale_typed_port_is_overruled_by_the_one_that_answers(real_scan, tmp_path):
    found = pp.locate(50001, get=propresenter_on(59558), platform="darwin", home=tmp_path, run=fake_run(MAC))
    assert found["port"] == 59558 and not found["typed"]
    assert found["text"] == "Found ProPresenter on port 59558 (port 50001, typed in Settings, didn't answer)"


def test_propresenter_s_own_preferences_are_asked_before_its_processes(tmp_path):
    home = _mac_home(tmp_path, {"networkEnabled": True, "networkPort": 59558})
    calls = []
    found = pp.locate(None, get=propresenter_on(59558), platform="darwin", home=home, run=fake_run(MAC, calls))
    assert found["port"] == 59558 and calls == []


def test_the_port_that_answered_last_is_asked_first_next_time(real_scan, tmp_path):
    get = propresenter_on(59558)
    pp.locate(None, get=get, platform="darwin", home=tmp_path, run=fake_run(MAC))
    calls, asked = [], []
    found = pp.locate(None, get=propresenter_on(59558, asked=asked), platform="darwin", home=tmp_path,
                      run=fake_run(MAC, calls))
    assert found["port"] == 59558 and asked == [59558] and calls == []


def test_propresenter_closed_says_it_isn_t_open(real_scan, tmp_path):
    found = pp.locate(None, get=propresenter_on(), platform="darwin", home=tmp_path, run=fake_run({"pgrep": ""}))
    assert found == {"port": None, "typed": False, "open": False, "text": "ProPresenter isn't open"}


def test_propresenter_open_with_its_network_off_says_so(real_scan, tmp_path):
    found = pp.locate(None, get=propresenter_on(), platform="win32", env={"APPDATA": str(tmp_path)},
                      run=fake_run(WINDOWS))
    assert found["port"] is None and found["open"] is True
    assert found["text"] == ("ProPresenter is open, but its network doesn't answer. "
                             "Turn on Network in ProPresenter's settings")


def test_a_computer_that_can_t_tell_says_it_can_t_find_propresenter(real_scan, tmp_path):
    found = pp.locate(None, get=propresenter_on(), platform="win32", env={"APPDATA": str(tmp_path)}, run=fake_run({}))
    assert found["port"] is None and found["open"] is None
    assert found["text"] == "Can't find ProPresenter. Is it open, with Network turned on in its settings?"


def test_locate_never_raises(real_scan, tmp_path):
    def broken(cmd, **kw):
        raise RuntimeError("boom")
    found = pp.locate("x", get=propresenter_on(), platform="win32", env={"APPDATA": str(tmp_path)}, run=broken)
    assert found["port"] is None
