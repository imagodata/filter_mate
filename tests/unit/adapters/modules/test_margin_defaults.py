"""The buttons of the margin chosen for every panel of a kind of layer (adapters/modules/margin_defaults.py): kept in
config.json, like the buttons of the EXPLORING rail, and moved there from the settings of QGIS once."""
import importlib
import json
from pathlib import Path
import sys
import types

import pytest

from core.modules import margin_tools

pytestmark = pytest.mark.unit
_PKG = "fm_margin_defaults_test"
ROOT = Path(__file__).resolve().parents[4]
DEFAULT = json.loads((ROOT / "config" / "config.default.json").read_text(encoding="utf-8"))


class Settings:
    """The settings of QGIS as far as the module reads them."""

    def __init__(self, **held):
        self.held = {margin_tools_key(kind): text for kind, text in held.items()}

    def value(self, key, default="", type=str):  # noqa: A002 - QGIS name
        return self.held.get(key, default)

    def remove(self, key):
        self.held.pop(key, None)


def margin_tools_key(kind):
    return "filter_mate/panels/margin/" + kind


@pytest.fixture
def subject(monkeypatch, tmp_path):
    for suffix in ("", ".adapters", ".adapters.modules", ".core", ".core.agent", ".core.modules", ".config",
                   ".infrastructure", ".infrastructure.utils", ".filtermate_core", ".core.domain"):
        package = types.ModuleType(_PKG + suffix)
        package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    module = importlib.import_module(_PKG + ".adapters.modules.margin_defaults")
    config = importlib.import_module(_PKG + ".config.config")
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "get_config_json_path", lambda: str(path))
    settings = Settings()
    monkeypatch.setattr(module, "_settings", lambda: settings)
    yield types.SimpleNamespace(module=module, path=path, settings=settings, tmp=tmp_path)
    for name in [name for name in sys.modules if name.startswith(_PKG)]:
        sys.modules.pop(name, None)


def saved(world):
    return json.loads(world.path.read_text(encoding="utf-8"))


def leaf(data, kind):
    node = data
    for key in margin_tools.SETTING_PATHS[kind].split("."):
        node = node[key]
    return node


def start_with(world, **values):
    """A config.json of a profile: the shipped defaults, some leaves of the margin set."""
    data = json.loads(json.dumps(DEFAULT))
    data["APP"]["DOCKWIDGET"]["SECTION_HEIGHT"]["value"] = "fit"  # something else of the user's, to keep
    for kind, text in values.items():
        leaf(data, kind)["value"] = text
    world.path.write_text(json.dumps(data), encoding="utf-8")
    return data


# --- the setting ------------------------------------------------------------------------------------------------

def test_the_defaults_have_one_setting_per_kind_that_hides_nothing_and_names_its_buttons():
    section = DEFAULT["APP"]["DOCKWIDGET"]["MARGIN_TOOLS"]
    assert section["_display_name"] and section["description"]
    for kind in margin_tools.KINDS:
        setting = section[margin_tools.SETTING_PATHS[kind].rsplit(".", 1)[1]]
        assert setting["value"] == "" and setting["description"]
        assert setting["names"] == list(margin_tools.OF_KIND[kind])  # what the agent and the tree check a text against
    assert (ROOT / "config" / "config.json").read_text(encoding="utf-8") and json.loads(
        (ROOT / "config" / "config.json").read_text(encoding="utf-8"))["APP"]["DOCKWIDGET"]["MARGIN_TOOLS"] == section


# --- read and write through config.json -------------------------------------------------------------------------

def test_a_choice_written_is_read_back_from_config_json_beside_what_the_user_kept(subject):
    start_with(subject)
    subject.module.write("features", {"layer": False, "flash": False, "zoom": True})
    data = saved(subject)
    assert leaf(data, "features")["value"] == "flash, layer"  # the order of the margin, only what is hidden
    assert leaf(data, "features")["names"] == list(margin_tools.OF_KIND["features"])  # the leaf keeps its metadata
    assert data["APP"]["DOCKWIDGET"]["SECTION_HEIGHT"]["value"] == "fit"
    assert subject.module.read_all() == {"features": {"flash": False, "layer": False}}
    subject.module.write("raster", {"alike": False})
    assert subject.module.read_all() == {"features": {"flash": False, "layer": False}, "raster": {"alike": False}}
    subject.module.write("features", {})
    assert leaf(saved(subject), "features")["value"] == "" and subject.module.read_all() == {"raster": {"alike": False}}
    assert not list(subject.tmp.glob(".fm_*")) and not list(subject.tmp.glob("*.tmp"))  # no temp file left


def test_a_file_edited_by_hand_is_read_as_the_rail_reads_its_text(subject):
    start_with(subject, features=" Layer ; zoom | nothing", cloud="cut,cut")
    assert subject.module.read_all() == {"features": {"zoom": False, "layer": False}, "cloud": {"cut": False}}
    start_with(subject, raster="pick")  # a name of another kind hides nothing here
    assert subject.module.read_all() == {}


def test_a_kind_of_layer_that_does_not_exist_is_refused_and_a_bad_choice_too(subject):
    start_with(subject)
    with pytest.raises(ValueError):
        subject.module.write("points", {"zoom": False})
    with pytest.raises(ValueError):
        subject.module.write("features", {"Zoom!": False})
    assert subject.module.read_all() == {}


def test_a_file_that_cannot_be_read_is_not_replaced(subject):
    subject.path.write_text("{not json", encoding="utf-8")
    with pytest.raises(RuntimeError):
        subject.module.write("features", {"zoom": False})
    assert subject.path.read_text(encoding="utf-8") == "{not json"
    assert subject.module.read_all() == {}


def test_with_the_dock_open_the_choice_goes_through_its_configuration_tree(subject):
    """The dock saves config.json from its tree: a write beside it would be lost at the next change of the tab."""
    applied = []
    config = json.loads(json.dumps(DEFAULT))
    leaf(config, "raster")["value"] = "zoom"
    manager = types.SimpleNamespace(apply_settings=lambda values: applied.append(values))
    dock = types.SimpleNamespace(CONFIG_DATA=config, _config_model_manager=manager)
    assert subject.module.read_all(dock) == {"raster": {"zoom": False}}
    subject.module.write("cloud", {"cut": False, "drop": False}, dock)
    assert applied == [{margin_tools.SETTING_PATHS["cloud"]: "drop, cut"}]
    assert not subject.path.exists()  # not written beside the tree

    def refuse(values):
        raise RuntimeError("the FilterMate panel is not ready")

    manager.apply_settings = refuse
    with pytest.raises(RuntimeError):
        subject.module.write("cloud", {"cut": False}, dock)


# --- the move from the settings of QGIS -------------------------------------------------------------------------

def test_a_choice_kept_in_the_settings_of_qgis_is_moved_once_to_config_json(subject):
    start_with(subject)
    subject.settings.held.update({margin_tools_key("features"): json.dumps({"layer": False, "zoom": True}),
                                  margin_tools_key("cloud"): json.dumps({"cut": False})})
    assert subject.module.read_all() == {"features": {"layer": False}, "cloud": {"cut": False}}
    data = saved(subject)
    assert leaf(data, "features")["value"] == "layer" and leaf(data, "cloud")["value"] == "cut"
    assert leaf(data, "raster")["value"] == "" and data["APP"]["DOCKWIDGET"]["SECTION_HEIGHT"]["value"] == "fit"
    assert subject.settings.held == {}  # removed from the settings of QGIS once kept
    # once: a choice made later in the configuration is not undone by what the settings of QGIS held
    subject.module.write("features", {})
    assert subject.module.read_all() == {"cloud": {"cut": False}}


def test_the_move_never_replaces_what_config_json_already_holds(subject):
    start_with(subject, features="follow")
    subject.settings.held[margin_tools_key("features")] = json.dumps({"layer": False})
    subject.settings.held[margin_tools_key("raster")] = json.dumps({"zone": False})
    assert subject.module.read_all() == {"features": {"follow": False}, "raster": {"zone": False}}
    assert leaf(saved(subject), "features")["value"] == "follow"
    assert subject.settings.held == {}  # the configuration is what counts now: the old value does not come back


def test_an_unreadable_value_is_dropped_and_what_hides_nothing_is_not_written(subject, caplog):
    start_with(subject)
    subject.settings.held.update({margin_tools_key("features"): "{not json",
                                  margin_tools_key("raster"): json.dumps({"zoom": True}),
                                  margin_tools_key("cloud"): json.dumps(["zoom"])})
    before = subject.path.read_text(encoding="utf-8")
    with caplog.at_level("DEBUG", logger="FilterMate.Modules"):
        assert subject.module.read_all() == {}
    assert subject.settings.held == {} and subject.path.read_text(encoding="utf-8") == before
    assert any("dropped" in record.getMessage() for record in caplog.records)


def test_nothing_is_forgotten_before_it_is_kept(subject):
    """config.json cannot be read now: the settings of QGIS keep their choice, which the margins show meanwhile."""
    subject.path.write_text("{not json", encoding="utf-8")
    subject.settings.held[margin_tools_key("features")] = json.dumps({"layer": False})
    assert subject.module.read_all() == {"features": {"layer": False}}
    assert subject.settings.held == {margin_tools_key("features"): json.dumps({"layer": False})}
    assert subject.path.read_text(encoding="utf-8") == "{not json"
    start_with(subject)  # the file is back: it is moved at the next read
    assert subject.module.read_all() == {"features": {"layer": False}}
    assert subject.settings.held == {} and leaf(saved(subject), "features")["value"] == "layer"


def test_with_the_dock_open_the_move_goes_through_its_tree_too(subject):
    applied = []
    config = json.loads(json.dumps(DEFAULT))
    manager = types.SimpleNamespace(apply_settings=lambda values: applied.append(values))
    dock = types.SimpleNamespace(CONFIG_DATA=config, _config_model_manager=manager)
    subject.settings.held[margin_tools_key("raster")] = json.dumps({"object": False, "alike": False})
    subject.module.read_all(dock)
    assert applied == [{margin_tools.SETTING_PATHS["raster"]: "object, alike"}]
    assert subject.settings.held == {}
    assert not subject.path.exists()
    # the dock is not ready: kept where it was, shown meanwhile, moved when it can
    subject.settings.held[margin_tools_key("raster")] = json.dumps({"alike": False})

    def refuse(values):
        raise RuntimeError("the FilterMate panel is not ready")

    manager.apply_settings = refuse
    assert subject.module.read_all(dock) == {"raster": {"alike": False}}
    assert margin_tools_key("raster") in subject.settings.held
