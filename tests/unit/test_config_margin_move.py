# -*- coding: utf-8 -*-
"""The choices of the buttons of the margin kept in the settings of QGIS (``filter_mate/panels/margin/<kind>``) move to
config.json once, when the configuration loads (config/config.py: ``_migrate_config`` step 0e, marker
``APP.DOCKWIDGET.MARGIN_TOOLS_MOVED``), and the settings of QGIS forget them only after config.json was written."""
import json
from pathlib import Path

import pytest

from tests.unit import test_config_corrupt_backup as _corrupt_backup

pytestmark = pytest.mark.unit

config_module = _corrupt_backup.config_module  # config.py with QGIS stubbed, a profile in a temporary folder
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "config.default.json"
DEFAULT = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))
MARKER = "MARGIN_TOOLS_MOVED"


def key(kind):
    return "filter_mate/panels/margin/" + kind


class Settings:
    """The settings of QGIS as far as the move reads them."""

    def __init__(self, **held):
        self.held = {key(kind): text for kind, text in held.items()}
        self.read = []

    def value(self, name, default="", type=str):  # noqa: A002 - QGIS name
        self.read.append(name)
        return self.held.get(name, default)

    def remove(self, name):
        self.held.pop(name, None)


@pytest.fixture
def settings(config_module, monkeypatch):
    found = Settings()
    monkeypatch.setattr(config_module, "_margin_settings", lambda: found)
    config_module._margin_keys_to_clear.clear()
    yield found
    config_module._margin_keys_to_clear.clear()


def hold(settings, **choices):
    for kind, choice in choices.items():
        settings.held[key(kind)] = choice if isinstance(choice, str) else json.dumps(choice)


def old_config(**leaves):
    """The configuration of a profile before the marker: the shipped one without it, some leaves set."""
    data = json.loads(json.dumps(DEFAULT))
    del data["APP"]["DOCKWIDGET"][MARKER]
    for kind, text in leaves.items():
        data["APP"]["DOCKWIDGET"]["MARGIN_TOOLS"][kind + "_margin_hidden"]["value"] = text
    return data


def value(data, kind):
    return data["APP"]["DOCKWIDGET"]["MARGIN_TOOLS"][kind + "_margin_hidden"]["value"]


def write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_marker_is_a_hidden_leaf_of_the_defaults_and_of_the_shipped_config_json():
    for path in (DEFAULT_PATH, DEFAULT_PATH.with_name("config.json")):
        marker = json.loads(path.read_text(encoding="utf-8"))["APP"]["DOCKWIDGET"][MARKER]
        assert marker["value"] is True and marker["_hidden"] is True and marker["description"]


def test_a_choice_of_the_settings_of_qgis_fills_the_empty_leaf_and_the_marker_comes_after(config_module, settings):
    hold(settings, features={"layer": False, "zoom": True, "flash": False}, cloud={"cut": False})
    data = old_config()
    assert config_module._migrate_config(data, DEFAULT)
    assert value(data, "features") == "flash, layer" and value(data, "cloud") == "cut" and value(data, "raster") == ""
    assert data["APP"]["DOCKWIDGET"][MARKER]["value"] is True  # added by the merge, once the leaves were filled
    assert len(settings.held) == 2  # nothing is removed before config.json is written
    config_module._forget_moved_margin_settings()
    assert settings.held == {}
    # once: the marker is there, the settings of QGIS are not read again
    settings.read.clear()
    assert config_module._migrate_config(data, DEFAULT) is False and settings.read == []


def test_loading_a_file_moves_the_choice_then_forgets_it(config_module, settings, tmp_path):
    hold(settings, raster={"alike": False, "object": False})
    path = write(tmp_path / "config.json", old_config())
    data = config_module.load_migrated_config(str(path))
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert value(data, "raster") == value(on_disk, "raster") == "object, alike"
    assert on_disk["APP"]["DOCKWIDGET"][MARKER]["value"] is True
    assert settings.held == {}


def test_a_write_that_fails_keeps_the_settings_of_qgis_and_the_next_start_moves_them(config_module, settings, tmp_path,
                                                                                    monkeypatch):
    hold(settings, features={"layer": False})
    original = config_module._write_config_json
    path = write(tmp_path / "config.json", old_config())
    before = path.read_text(encoding="utf-8")

    def refuse(target, data):
        raise OSError("read only")

    monkeypatch.setattr(config_module, "_write_config_json", refuse)
    data = config_module.load_migrated_config(str(path))
    assert value(data, "features") == "layer"  # in memory, for this session
    assert path.read_text(encoding="utf-8") == before and MARKER not in json.loads(before)["APP"]["DOCKWIDGET"]
    assert settings.held == {key("features"): json.dumps({"layer": False})}  # kept: no marker on disk
    monkeypatch.setattr(config_module, "_write_config_json", original)  # the next start
    data = config_module.load_migrated_config(str(path))
    assert value(json.loads(path.read_text(encoding="utf-8")), "features") == "layer" and settings.held == {}


def test_a_value_the_configuration_holds_is_never_replaced(config_module, settings, tmp_path):
    hold(settings, features={"layer": False}, raster={"zone": False})
    path = write(tmp_path / "config.json", old_config(features="follow"))
    data = config_module.load_migrated_config(str(path))
    assert value(data, "features") == "follow" and value(data, "raster") == "zone"
    assert value(json.loads(path.read_text(encoding="utf-8")), "features") == "follow"
    assert settings.held == {}  # the configuration is what counts: the old value does not come back


def test_with_the_marker_the_settings_of_qgis_are_removed_without_being_read(config_module, settings):
    """A configuration shared with another profile of QGIS (3 and 4) that moved its own, a reset, a second load."""
    hold(settings, features={"layer": False}, cloud={"cut": False})
    data = json.loads(json.dumps(DEFAULT))
    assert config_module._migrate_config(data, DEFAULT) is False
    assert settings.read == [] and settings.held == {}
    assert value(data, "features") == "" and value(data, "cloud") == ""


def test_what_is_unreadable_or_hides_nothing_is_ignored_and_forgotten_after_the_write(config_module, settings, tmp_path):
    hold(settings, features="{not json", raster={"zoom": True}, cloud=["zoom"])
    path = write(tmp_path / "config.json", old_config())
    data = config_module.load_migrated_config(str(path))
    assert [value(data, kind) for kind in ("features", "raster", "cloud")] == ["", "", ""]
    assert settings.held == {}
    assert json.loads(path.read_text(encoding="utf-8"))["APP"]["DOCKWIDGET"][MARKER]["value"] is True


def test_a_configuration_without_the_section_gets_the_leaf_and_its_description(config_module, settings):
    hold(settings, features={"layer": False})
    data = {"APP": {"OPTIONS": {}}}
    config_module._migrate_config(data, DEFAULT)
    leaf = data["APP"]["DOCKWIDGET"]["MARGIN_TOOLS"]["features_margin_hidden"]
    assert leaf["value"] == "layer" and leaf["names"] == DEFAULT["APP"]["DOCKWIDGET"]["MARGIN_TOOLS"][
        "features_margin_hidden"]["names"]


def test_starting_moves_the_choice_and_forgets_it_once_config_json_is_written(config_module, settings):
    hold(settings, features={"layer": False})
    config_module.profile_config.parent.mkdir(parents=True, exist_ok=True)
    write(config_module.profile_config, old_config())
    config_module.init_env_vars()
    on_disk = json.loads(config_module.profile_config.read_text(encoding="utf-8"))
    assert value(on_disk, "features") == "layer" and on_disk["APP"]["DOCKWIDGET"][MARKER]["value"] is True
    assert settings.held == {}


def test_starting_with_a_write_that_fails_keeps_the_choice_for_the_next_start(config_module, settings, monkeypatch):
    hold(settings, features={"layer": False})
    config_module.profile_config.parent.mkdir(parents=True, exist_ok=True)
    before = write(config_module.profile_config, old_config()).read_text(encoding="utf-8")

    def refuse(target, data):
        raise OSError("locked")

    monkeypatch.setattr(config_module, "_write_config_json", refuse)
    config_module.init_env_vars()
    assert config_module.profile_config.read_text(encoding="utf-8") == before
    assert settings.held == {key("features"): json.dumps({"layer": False})}


def test_a_reset_to_the_defaults_carries_the_marker_so_the_old_choice_does_not_come_back(config_module, settings):
    """``reset_config_to_default`` copies config.default.json over config.json: the marker is in it."""
    hold(settings, features={"layer": False})
    config_module.profile_config.parent.mkdir(parents=True, exist_ok=True)
    config_module.profile_config.write_bytes(DEFAULT_PATH.read_bytes())
    config_module.init_env_vars()
    assert value(config_module.ENV_VARS["CONFIG_DATA"], "features") == "" and settings.held == {}
    assert settings.read == []
