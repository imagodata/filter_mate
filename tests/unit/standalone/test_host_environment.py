# -*- coding: utf-8 -*-
"""The environment the standalone host prepares (standalone/host/app.py, standard library and paths only).

Processing (GRASS) and the Qt libraries write beside $HOME (~/.grass8, ~/.cache): the host routes them into its
own folders instead (audit of 2026-11-24), unless the user already chose (an explicit XDG_CACHE_HOME, GISRC or
GRASS session keeps working as it does).
"""
import os
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

from standalone import paths
from standalone.host import app


@pytest.fixture
def moved_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("FILTERMATE_HOME", str(home))
    for key in ("XDG_CACHE_HOME", "GISRC", "QGIS_CUSTOM_CONFIG_PATH", "QGIS_AUTH_PASSWORD_FILE",
                "FILTERMATE_LOG_DIR"):
        monkeypatch.delenv(key, raising=False)
    return str(home)


def test_caches_and_grass_are_routed_into_the_application_folders(moved_home):
    profile = app.prepare_environment(SimpleNamespace(offscreen=True, profile=None))
    assert profile == paths.profile_dir()
    assert os.environ["XDG_CACHE_HOME"] == paths.cache_dir() == os.path.join(moved_home, "cache")
    assert os.environ["GISRC"] == paths.grassrc_file() == os.path.join(moved_home, "profile", "grassrc")


def test_an_explicit_cache_or_grass_setup_is_kept(moved_home, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", "/tmp/keep-cache")
    monkeypatch.setenv("GISRC", "/tmp/keep-grassrc")
    app.prepare_environment(SimpleNamespace(offscreen=True, profile=None))
    assert os.environ["XDG_CACHE_HOME"] == "/tmp/keep-cache"
    assert os.environ["GISRC"] == "/tmp/keep-grassrc"


class Manager:
    """The authentication manager of QGIS as to its master password: ``kept`` is the one its database has the hash of,
    ``read`` the one QGIS found in the file at its start."""

    def __init__(self, kept="", disabled=False, read=""):
        self.kept, self.disabled, self.tries = kept, disabled, 0
        self.open = bool(kept) and read == kept

    def isDisabled(self):
        return self.disabled

    def masterPasswordIsSet(self):
        return self.open

    def masterPasswordHashInDatabase(self):
        return bool(self.kept)

    def setMasterPassword(self, password, verify):
        assert isinstance(password, str) and verify is True  # True alone asks the user, through a box not installed here
        self.tries += 1
        self.kept = self.kept or password
        self.open = self.kept == password
        return self.open


def prepared(profile=None):
    """What main() does before QGIS starts: whether the folder is ours, and its environment."""
    options = SimpleNamespace(offscreen=True, profile=profile)
    ours = app.is_ours(app.profile_folder(options))
    app.prepare_environment(options)
    return ours


def test_the_first_launch_keeps_the_password_of_the_application(moved_home):
    """2026-12-26: QGIS reads the file only when its database already has a hash, so nobody could sign in."""
    ours = prepared()
    with open(paths.auth_password_file(), encoding="utf-8") as handle:
        password = handle.read()
    first = Manager()
    assert ours and app.unlock_keyring(first, ours) and first.kept == password
    # A profile of an earlier version, launched often and never signed in, takes it too.
    assert prepared() and app.unlock_keyring(Manager(), prepared())
    later = Manager(kept=password, read=password)
    assert app.unlock_keyring(later, ours) and later.tries == 0  # QGIS opened it


def test_the_password_of_another_qgis_is_never_chosen_here(moved_home, monkeypatch, tmp_path):
    """Its first password would be one its owner never saw: their QGIS would then ask for it."""
    theirs = tmp_path / "QGIS3"
    (theirs / "profiles").mkdir(parents=True)
    monkeypatch.setenv("QGIS_AUTH_DB_DIR_PATH", str(theirs))
    monkeypatch.setenv("QGIS_AUTH_DB_URI", "x")
    manager = Manager()
    ours = prepared(str(theirs))
    assert not ours and not app.unlock_keyring(manager, ours) and manager.kept == ""
    assert "QGIS_AUTH_DB_DIR_PATH" not in os.environ and "QGIS_AUTH_DB_URI" not in os.environ
    # An empty folder, or one to make, is given to the application; a name that only starts like ours is not ours.
    assert prepared(str(tmp_path / "new")) and (tmp_path / "new").is_dir()
    (tmp_path / "home-2" / "profiles").mkdir(parents=True)
    assert not app.is_ours(str(tmp_path / "home-2"))


def test_a_keyring_that_cannot_be_opened_does_not_stop_the_start(moved_home, monkeypatch):
    prepared()
    other = Manager(kept="the one of another profile")
    assert not app.unlock_keyring(other, True) and other.tries == 0  # five wrong tries close it
    assert not app.unlock_keyring(Manager(disabled=True), True) and not app.unlock_keyring(None, True)
    with open(paths.auth_password_file(), "wb") as handle:
        handle.write("caf\u00e9".encode("latin-1"))
    prepared()  # read here as it is, not written again: QGIS may open the keyring with it
    with open(paths.auth_password_file(), "rb") as handle:
        assert handle.read() == b"caf\xe9"
    assert not app.unlock_keyring(Manager(), True)
    monkeypatch.setenv("QGIS_AUTH_PASSWORD_FILE", os.path.join(moved_home, "gone"))
    assert not app.unlock_keyring(Manager(), True)
    monkeypatch.delenv("QGIS_AUTH_PASSWORD_FILE")
    assert not app.unlock_keyring(Manager(), True)
