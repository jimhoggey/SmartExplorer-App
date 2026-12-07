import pytest

import config
import propresenter


@pytest.fixture(autouse=True)
def own_config(tmp_path, monkeypatch):
    """Every test gets an empty config, never the real ~/.smart-explorer one
    (saved prompt edits there would change what the prompts say). Home is a throwaway
    folder too, so a default local copy (~/ProPresenter Media/…) never lands in the real one."""
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))


@pytest.fixture(autouse=True)
def no_real_propresenter(monkeypatch):
    """Finding ProPresenter never looks at this computer's processes or asks a port it found in
    an earlier test: a ProPresenter open on the machine running the tests must not answer them.
    Tests of the search itself put the real _pids back (test_propresenter.py)."""
    monkeypatch.setattr(propresenter, "_pids", lambda platform, run: [])
    monkeypatch.setattr(propresenter, "_last_port", None)
