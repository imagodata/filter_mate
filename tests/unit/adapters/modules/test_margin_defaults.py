"""The buttons of the margin chosen for every panel of a kind of layer (adapters/modules/margin_defaults.py): kept in
config.json, like the buttons of the EXPLORING rail. Their move from the settings of QGIS is in
tests/unit/test_config_margin_move.py."""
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
    yield types.SimpleNamespace(module=module, path=path, tmp=tmp_path)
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


def test_reading_never_touches_the_settings_of_qgis(subject, monkeypatch):
    """The move is made when the configuration loads (config/config.py), not by the margins that read it."""
    start_with(subject, features="layer")
    assert not hasattr(subject.module, "_settings") and not hasattr(subject.module, "migrate")
    assert subject.module.read_all() == {"features": {"layer": False}}


def test_a_file_that_cannot_be_written_is_an_error_not_a_loss(subject, monkeypatch):
    start_with(subject, features="layer")
    config = sys.modules[_PKG + ".config.config"]

    def refuse(path, data):
        raise OSError("read only")

    monkeypatch.setattr(config, "_write_config_json", refuse)
    with pytest.raises(RuntimeError):
        subject.module.write("features", {"zoom": False})
    assert subject.module.read_all() == {"features": {"layer": False}}
