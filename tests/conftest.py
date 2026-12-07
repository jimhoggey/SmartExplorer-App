import sys

import pytest

import config
import propresenter


class FakeKeyring:
    """Windows Credential Manager for one test: a key one test saves never reaches another,
    nor the computer's real store."""

    def __init__(self):
        self.store = {}

    def get_password(self, service, user):
        return self.store.get((service, user))

    def set_password(self, service, user, value):
        self.store[(service, user)] = value

    def delete_password(self, service, user):
        self.store.pop((service, user))


@pytest.fixture(autouse=True)
def own_config(tmp_path, monkeypatch):
    """Every test gets an empty config, never the real ~/.smart-explorer one
    (saved prompt edits there would change what the prompts say). Home is a throwaway
    folder too, so a default local copy (~/ProPresenter Media/…) never lands in the real one.
    On Windows the key store is a fresh fake too: the real one outlives the test."""
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    keyring = FakeKeyring() if sys.platform == "win32" else None
    monkeypatch.setattr(config, "_keyring", lambda: keyring)


@pytest.fixture(autouse=True)
def no_real_propresenter(monkeypatch):
    """Finding ProPresenter never looks at this computer's processes or asks a port it found in
    an earlier test: a ProPresenter open on the machine running the tests must not answer them.
    Tests of the search itself put the real _pids back (test_propresenter.py)."""
    monkeypatch.setattr(propresenter, "_pids", lambda platform, run: [])
    monkeypatch.setattr(propresenter, "_last_port", None)
