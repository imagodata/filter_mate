# -*- coding: utf-8 -*-
"""The options of FilterMate's panels read and set as the panel does (adapters/public_api/panel_options.py).

The module is loaded for real under a synthetic package; the dock is a stand-in with what the module touches, the
layers plain objects, and the few reads of QGIS (vector or not, an expression, a CRS, the formats, the project file)
are replaced per test.
"""
import importlib
import copy
import pathlib
import sys
import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_panel_options_test"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".core.domain", _ROOT / "core" / "domain"), (".adapters", _ROOT / "adapters"),
                       (".adapters.public_api", _ROOT / "adapters" / "public_api")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.adapters.public_api.panel_options")


panel_options = _load()


class _Layer:
    def __init__(self, layer_id, name, vector=True):
        self._id, self._name, self.vector = layer_id, name, vector

    def id(self):
        return self._id

    def name(self):
        return self._name


COMMUNES, ROUTES, MNT = _Layer("communes_a1", "communes"), _Layer("routes_c3", "routes"), _Layer("mnt_f6", "mnt", False)


def _props():
    return {"exploring": {"single_selection_expression": '"fid"', "multiple_selection_expression": '"fid"',
                          "custom_selection_expression": '"fid"', "current_exploring_groupbox": "single_selection",
                          "is_tracking": False, "is_linking": False, "is_selecting": False},
            "filtering": {"has_layers_to_filter": False, "layers_to_filter": [], "has_buffer_value": False,
                          "buffer_value": 0.0}}


@pytest.fixture
def project():
    layers = {layer.id(): layer for layer in (COMMUNES, ROUTES, MNT)}
    return SimpleNamespace(mapLayers=lambda: dict(layers), mapLayer=layers.get)


@pytest.fixture
def dock():
    exporting = {"HAS_LAYERS_TO_EXPORT": False, "LAYERS_TO_EXPORT": [], "HAS_DATATYPE_TO_EXPORT": False,
                 "DATATYPE_TO_EXPORT": "GPKG", "BATCH_ZIP": False}
    calls = MagicMock()
    has = {key: {"WIDGET": MagicMock()} for key in ("HAS_LAYERS_TO_EXPORT", "HAS_PROJECTION_TO_EXPORT",
                                                     "HAS_STYLES_TO_EXPORT", "HAS_DATATYPE_TO_EXPORT",
                                                     "HAS_OUTPUT_FOLDER_TO_EXPORT", "HAS_ZIP_TO_EXPORT")}
    dock = SimpleNamespace(
        calls=calls, widgets={"EXPORTING": has},
        current_layer_changed=calls.current_layer_changed, resettingLayerVariable=MagicMock(),
        exporting_populate_combobox=calls.exporting_populate_combobox,
        widgets_initialized=True, current_layer=None,
        PROJECT_LAYERS={COMMUNES.id(): _props(), ROUTES.id(): _props()},
        settingLayerVariable=MagicMock(), _synchronize_layer_widgets=MagicMock(),
        _reset_exploring_button_states=MagicMock(), _reset_filtering_button_states=MagicMock(),
        project_props={"EXPORTING": exporting}, CONFIG_DATA={"CURRENT_PROJECT": {"EXPORTING": exporting}},
        setProjectVariablesEvent=calls.setProjectVariablesEvent, set_exporting_properties=calls.set_exporting_properties)
    return dock


@pytest.fixture(autouse=True)
def qgis_reads(monkeypatch):
    monkeypatch.setattr(panel_options, "_is_vector", lambda layer: layer.vector)
    monkeypatch.setattr(panel_options, "_is_listed_target", lambda layer: False)
    monkeypatch.setattr(panel_options, "_expression_problem",
                        lambda layer, text: "unknown field nmo" if "nmo" in text else "")
    monkeypatch.setattr(panel_options, "_crs_problem", lambda value: "")
    monkeypatch.setattr(panel_options, "_driver_map", lambda: {"GPKG": "GPKG", "GEOJSON": "GeoJSON", "JSON": "GeoJSON",
                                                               "SHP": "ESRI Shapefile"})
    monkeypatch.setattr(panel_options, "_field_names", lambda layer: ["fid", "nom", "insee"])
    monkeypatch.setattr(panel_options, "_project_saved", lambda: True)


def test_current_layer_is_saved_and_shown(dock, project):
    dock.current_layer = COMMUNES
    answer = panel_options.set_layer_options(
        dock, [{"layer": "communes", "exploring": {"single_selection_expression": '"nom"'}}], project=project)
    assert dock.PROJECT_LAYERS[COMMUNES.id()]["exploring"]["single_selection_expression"] == '"nom"'
    dock.settingLayerVariable.emit.assert_called_once_with(COMMUNES, [("exploring", "single_selection_expression")])
    dock.current_layer_changed.assert_called_once_with(COMMUNES, manual_change=True)
    dock._reset_filtering_button_states.assert_not_called()  # it empties the predicates and the buffer
    assert answer == {"changed": [{"layer_name": "communes", "exploring": {"single_selection_expression": '"nom"'}}],
                      "shown_in_panel": True}


def test_the_layer_shown_is_not_loaded_again_while_the_user_rearranges_exploring(dock, project):
    """The panel would load its layer again from the options: its groups, its buttons, under the handles."""
    _edit(dock, "exploring")
    dock.current_layer = COMMUNES
    with pytest.raises(ValueError, match="rearranging the EXPLORING panel"):
        panel_options.set_layer_options(
            dock, [{"layer": "routes", "exploring": {"is_tracking": True}},
                   {"layer": "communes", "exploring": {"single_selection_expression": '"nom"'}}], project=project)
    dock.settingLayerVariable.emit.assert_not_called()  # all or none
    dock.current_layer_changed.assert_not_called()
    assert dock.PROJECT_LAYERS[ROUTES.id()]["exploring"]["is_tracking"] is False
    # A layer the panel does not show is only written: nothing of the session changes.
    answer = panel_options.set_layer_options(dock, [{"layer": "routes", "exploring": {"is_tracking": True}}],
                                             project=project)
    assert answer["shown_in_panel"] is False and dock.PROJECT_LAYERS[ROUTES.id()]["exploring"]["is_tracking"] is True


def test_other_layer_is_saved_not_shown(dock, project):
    dock.current_layer = ROUTES
    answer = panel_options.set_layer_options(dock, [{"layer": "communes", "exploring": {"is_tracking": True}}],
                                             project=project)
    dock.settingLayerVariable.emit.assert_called_once_with(COMMUNES, [("exploring", "is_tracking")])
    dock.current_layer_changed.assert_not_called()
    assert answer["shown_in_panel"] is False


def test_nothing_written_when_one_layer_is_wrong(dock, project):
    with pytest.raises(ValueError, match="communes: custom_selection_expression: unknown field nmo"):
        panel_options.set_layer_options(
            dock, [{"layer": "routes", "exploring": {"is_tracking": True}},
                   {"layer": "communes", "exploring": {"custom_selection_expression": '"nmo"'}}], project=project)
    dock.settingLayerVariable.emit.assert_not_called()
    assert dock.PROJECT_LAYERS[ROUTES.id()]["exploring"]["is_tracking"] is False


@pytest.mark.parametrize("layers, message", [
    ([], "one layer at least"),
    ([{"layer": "communes"}] * 51, "at most 50 layers"),
    ([{"layer": "nowhere", "exploring": {"is_tracking": True}}], "No layer nowhere"),
    ([{"layer": "mnt", "exploring": {"is_tracking": True}}], "mnt: only a vector layer has these options"),
])
def test_refused_calls(dock, project, layers, message):
    with pytest.raises(ValueError, match=message):
        panel_options.set_layer_options(dock, layers, project=project)


def test_a_layer_the_panel_has_not_read(dock, project):
    del dock.PROJECT_LAYERS[ROUTES.id()]
    with pytest.raises(ValueError, match="FilterMate has not read routes yet"):
        panel_options.layer_options(dock, "routes", project=project)


def test_a_raster_target_the_panel_lists_is_accepted_and_kept(dock, project, monkeypatch):
    """layer_options names the raster the panel keeps among the targets; giving the list back must not refuse it."""
    monkeypatch.setattr(panel_options, "_is_listed_target", lambda layer: layer is MNT)
    dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["layers_to_filter"] = [ROUTES.id(), MNT.id()]
    seen = panel_options.layer_options(dock, "communes", project=project)["filtering"]["layers_to_filter"]
    assert seen == ["routes", "mnt"]
    answer = panel_options.set_layer_options(
        dock, [{"layer": "communes", "filtering": {"layers_to_filter": seen}}], project=project)
    assert dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["layers_to_filter"] == [ROUTES.id(), MNT.id()]
    assert answer["changed"][0]["filtering"]["layers_to_filter"] == ["routes", "mnt"]


def test_a_raster_the_panel_does_not_list_is_still_refused(dock, project):
    with pytest.raises(ValueError, match="communes: layers_to_filter: mnt is not a target the panel lists"):
        panel_options.set_layer_options(
            dock, [{"layer": "communes", "filtering": {"layers_to_filter": ["routes", "mnt"]}}], project=project)
    assert dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["layers_to_filter"] == []


def test_layer_options_name_the_layers_to_filter(dock, project):
    dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["layers_to_filter"] = [ROUTES.id()]
    answer = panel_options.layer_options(dock, "communes", project=project)
    assert answer["filtering"]["layers_to_filter"] == ["routes"]
    assert "is_selecting" not in answer["exploring"] and answer["layer_id"] == COMMUNES.id()
    assert answer["choices"]["combine_operators"] == ["AND", "AND NOT", "OR"]


def test_export_options_are_saved_and_shown(dock, project, tmp_path):
    answer = panel_options.set_export_options(
        dock, {"layers_to_export": ["communes"], "output_folder_to_export": str(tmp_path)}, project=project)
    exporting = dock.CONFIG_DATA["CURRENT_PROJECT"]["EXPORTING"]
    assert exporting["LAYERS_TO_EXPORT"] == [COMMUNES.id()] and exporting["HAS_OUTPUT_FOLDER_TO_EXPORT"] is True
    assert exporting is dock.project_props["EXPORTING"]
    names = [call[0] for call in dock.calls.mock_calls]
    assert names == ["exporting_populate_combobox", "set_exporting_properties", "setProjectVariablesEvent"]
    dock.widgets["EXPORTING"]["HAS_LAYERS_TO_EXPORT"]["WIDGET"].setChecked.assert_called_with(True)
    dock.widgets["EXPORTING"]["HAS_OUTPUT_FOLDER_TO_EXPORT"]["WIDGET"].setChecked.assert_called_with(True)
    assert answer["changed"]["output_folder_to_export"] == str(tmp_path) and answer["saved"] is True


def test_export_folder_must_exist(dock, project, tmp_path):
    with pytest.raises(ValueError, match="output_folder_to_export: no such folder"):
        panel_options.set_export_options(dock, {"output_folder_to_export": str(tmp_path / "nope")}, project=project)
    dock.setProjectVariablesEvent.assert_not_called()


def test_export_options_say_when_not_saved(dock, project, monkeypatch):
    monkeypatch.setattr(panel_options, "_project_saved", lambda: False)
    answer = panel_options.set_export_options(dock, {"batch_zip": True}, project=project)
    assert answer["saved"] is False and "once the project is saved" in answer["note"]


def test_export_options_read_with_names(dock, project):
    dock.project_props["EXPORTING"]["LAYERS_TO_EXPORT"] = [ROUTES.id()]
    answer = panel_options.export_options(dock, project=project)
    assert answer["layers_to_export"] == ["routes"] and answer["datatype_to_export"] == "GPKG"
    assert answer["formats"] == ["ESRI Shapefile", "GPKG", "GeoJSON"] and answer["saved"] is True


def test_no_panel():
    assert "Open the FilterMate panel first" in panel_options.dock_problem(None)
    assert "Open the FilterMate panel first" in panel_options.dock_problem(SimpleNamespace(widgets_initialized=False))
    with pytest.raises(ValueError, match="Open the FilterMate panel first"):
        panel_options.export_options(None)


def _edit(dock, host):
    dock._fm_layout_editor = SimpleNamespace(is_editing=lambda panel: host is None or panel == host,
                                           editing_host=host)


@pytest.mark.parametrize("host", ["exporting", None])
def test_export_options_wait_for_their_panel_before_any_write(dock, project, host):
    _edit(dock, host)
    before = copy.deepcopy(dock.project_props)
    with pytest.raises(ValueError, match="rearranging") as error:
        panel_options.set_export_options(dock, {"datatype_to_export": "GeoJSON"}, project=project)
    assert error.value.busy is True
    assert dock.project_props == before and not dock.calls.mock_calls


@pytest.mark.parametrize("host", ["exploring", "filtering", "module_m1"])
def test_export_options_leave_other_panels_live(dock, project, host):
    _edit(dock, host)
    answer = panel_options.set_export_options(dock, {"datatype_to_export": "GeoJSON"}, project=project)
    assert answer["changed"]["datatype_to_export"] == "GeoJSON"


@pytest.mark.parametrize("host", ["exporting", None])
def test_export_undo_leaves_an_edited_panel_unchanged(dock, project, host):
    panel_options.set_export_options(dock, {"datatype_to_export": "GeoJSON"}, project=project)
    _edit(dock, host)
    dock.calls.reset_mock()
    before = copy.deepcopy(dock.project_props)
    part = {"values": {"EXPORTING": {"DATATYPE_TO_EXPORT": "GPKG"}}, "absent": [["EXPORTING", "BATCH_ZIP"]]}
    assert panel_options.restore_export_state(dock, part) is False
    assert dock.project_props == before and not dock.calls.mock_calls


@pytest.mark.parametrize("host, current, group, refused", [
    ("filtering", False, "filtering", False), ("exploring", False, "exploring", False),
    ("filtering", False, "exploring", False), ("exploring", False, "filtering", False),
    ("filtering", True, "exploring", True), ("exploring", True, "filtering", True),
    ("exporting", True, "filtering", False), ("module_m1", True, "exploring", False),
    (None, True, "filtering", True),
])
def test_layer_options_hold_what_the_call_changes_or_reloads(dock, project, host, current, group, refused):
    _edit(dock, host)
    dock.current_layer = COMMUNES if current else None
    values = {"buffer_value": 100} if group == "filtering" else {"single_selection_expression": '"nom"'}
    changes = [{"layer": "communes", group: values}]
    before = copy.deepcopy(dock.PROJECT_LAYERS)
    if refused:
        with pytest.raises(ValueError, match="rearranging") as error:
            panel_options.set_layer_options(dock, changes, project=project)
        assert error.value.busy is True
        assert dock.PROJECT_LAYERS == before
        dock.settingLayerVariable.emit.assert_not_called()
        dock.current_layer_changed.assert_not_called()
    else:
        answer = panel_options.set_layer_options(dock, changes, project=project)
        assert all(answer["changed"][0][group][key] == value for key, value in values.items())


def test_a_layer_batch_checks_every_panel_before_changing_the_first_layer(dock, project):
    _edit(dock, "filtering")
    dock.current_layer = COMMUNES
    before = copy.deepcopy(dock.PROJECT_LAYERS)
    with pytest.raises(ValueError, match="FILTERING"):
        panel_options.set_layer_options(dock, [
            {"layer": "routes", "exploring": {"single_selection_expression": '"nom"'}},
            {"layer": "communes", "filtering": {"buffer_value": 100}},
        ], project=project)
    assert dock.PROJECT_LAYERS == before
    dock.settingLayerVariable.emit.assert_not_called()


@pytest.mark.parametrize("host, current, group, refused", [
    ("filtering", True, "filtering", True), ("exploring", True, "exploring", True),
    ("filtering", False, "exploring", False), ("exploring", False, "filtering", False),
    ("filtering", True, "exploring", True), ("exploring", True, "filtering", False),
    ("exporting", True, "filtering", False), (None, True, "filtering", True),
])
def test_layer_undo_waits_for_the_affected_panel(dock, project, host, current, group, refused):
    _edit(dock, host)
    dock.current_layer = COMMUNES if current else None
    values = {"buffer_value": 100} if group == "filtering" else {"single_selection_expression": '"nom"'}
    before = copy.deepcopy(dock.PROJECT_LAYERS)
    done = panel_options.restore_layer_state(dock, COMMUNES.id(), {"values": {group: values}}, project=project)
    assert done is not refused
    if refused:
        assert dock.PROJECT_LAYERS == before
        dock.settingLayerVariable.emit.assert_not_called()
        dock.current_layer_changed.assert_not_called()
    else:
        assert dock.PROJECT_LAYERS[COMMUNES.id()][group] == dict(before[COMMUNES.id()][group], **values)


def test_layer_undo_cannot_remove_an_option_while_its_panel_is_edited(dock, project):
    _edit(dock, "filtering")
    dock.current_layer = COMMUNES
    before = copy.deepcopy(dock.PROJECT_LAYERS)
    part = {"values": {}, "absent": [["filtering", "buffer_value"]]}
    assert panel_options.restore_layer_state(dock, COMMUNES.id(), part, project=project) is False
    assert dock.PROJECT_LAYERS == before
    dock.resettingLayerVariable.emit.assert_not_called()


def test_a_hidden_dock_keeps_the_existing_operations_policy(dock, project):
    _edit(dock, None)
    dock.isVisible = lambda: False
    assert panel_options.set_export_options(dock, {"datatype_to_export": "GeoJSON"}, project=project)
    assert panel_options.set_layer_options(dock, [{"layer": "communes", "filtering": {"buffer_value": 100}}],
                                          project=project)


def test_option_undo_can_resume_after_the_edit_session_finishes(dock, project):
    dock.current_layer = COMMUNES
    dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["buffer_value"] = 100
    dock.project_props["EXPORTING"]["DATATYPE_TO_EXPORT"] = "GeoJSON"
    _edit(dock, None)
    layer_part = {"values": {"filtering": {"buffer_value": 0}}}
    export_part = {"values": {"EXPORTING": {"DATATYPE_TO_EXPORT": "GPKG"}}}
    assert panel_options.restore_layer_state(dock, COMMUNES.id(), layer_part, project=project) is False
    assert panel_options.restore_export_state(dock, export_part) is False
    dock._fm_layout_editor.is_editing = lambda panel: False
    assert panel_options.restore_layer_state(dock, COMMUNES.id(), layer_part, project=project) is True
    assert panel_options.restore_export_state(dock, export_part) is True
    assert dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["buffer_value"] == 0
    assert dock.project_props["EXPORTING"]["DATATYPE_TO_EXPORT"] == "GPKG"


# --- what the turn keeps to undo them (adapters/agent/turn_effects.py) ------------------------------------------------

def test_layer_state_keeps_only_the_options_an_agent_sets(dock):
    dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["layers_to_filter"] = [ROUTES.id()]
    state = panel_options.layer_state(dock, COMMUNES.id())
    assert "is_selecting" not in state["exploring"] and state["filtering"]["layers_to_filter"] == [ROUTES.id()]
    assert panel_options.layer_state(dock, "gone") is None and panel_options.layer_state(None, COMMUNES.id()) is None


def _undo_of(before, after):
    from core.agent.panel_options import state_change
    return state_change(before, after)[0]


def test_layer_state_restored_as_the_panel_saves_it(dock, project):
    before = panel_options.layer_state(dock, COMMUNES.id())
    dock.current_layer = COMMUNES
    panel_options.set_layer_options(dock, [{"layer": "communes", "exploring": {"single_selection_expression": '"nom"'}}],
                                    project=project)
    dock.settingLayerVariable.emit.reset_mock()
    dock.current_layer_changed.reset_mock()
    undo = _undo_of(before, panel_options.layer_state(dock, COMMUNES.id()))
    assert panel_options.restore_layer_state(dock, COMMUNES.id(), undo, project=project) is True
    assert dock.PROJECT_LAYERS[COMMUNES.id()]["exploring"]["single_selection_expression"] == '"fid"'
    dock.settingLayerVariable.emit.assert_called_once_with(COMMUNES, [("exploring", "single_selection_expression")])
    dock.current_layer_changed.assert_called_once_with(COMMUNES, manual_change=True)
    assert panel_options.restore_layer_state(dock, "gone", undo, project=project) is False


def test_export_state_restored(dock, project):
    before = {"EXPORTING": panel_options.export_state(dock)}
    panel_options.set_export_options(dock, {"datatype_to_export": "GeoJSON"}, project=project)
    dock.calls.reset_mock()
    undo = _undo_of(before, {"EXPORTING": panel_options.export_state(dock)})
    assert panel_options.restore_export_state(dock, undo) is True
    assert dock.CONFIG_DATA["CURRENT_PROJECT"]["EXPORTING"]["DATATYPE_TO_EXPORT"] == "GPKG"
    assert dock.CONFIG_DATA["CURRENT_PROJECT"]["EXPORTING"]["HAS_DATATYPE_TO_EXPORT"] is False
    assert [call[0] for call in dock.calls.mock_calls][-1] == "setProjectVariablesEvent"
    assert panel_options.export_state(None) is None and panel_options.restore_export_state(None, undo) is False


def test_an_option_the_agent_turns_off_stays_off_at_export_until_its_turn_is_undone(dock, project):
    """Export turns on the key of a field that holds something: not of one that was turned off (24/12/2026)."""
    kept_off, before = panel_options.kept_off, {"EXPORTING": panel_options.export_state(dock)}
    exporting = lambda: dock.CONFIG_DATA["CURRENT_PROJECT"]["EXPORTING"]  # noqa: E731
    panel_options.set_export_options(dock, {"has_styles_to_export": False}, project=project)
    assert kept_off.is_kept_off(exporting(), "HAS_STYLES_TO_EXPORT")
    assert not kept_off.is_kept_off(exporting(), "HAS_PROJECTION_TO_EXPORT")
    undo = _undo_of(before, {"EXPORTING": panel_options.export_state(dock)})
    assert panel_options.restore_export_state(dock, undo) is True
    assert not kept_off.is_kept_off(exporting(), "HAS_STYLES_TO_EXPORT")  # never touched, as before the turn


def test_a_restored_state_is_the_one_kept(dock, project):
    before = panel_options.layer_state(dock, COMMUNES.id())
    panel_options.set_layer_options(dock, [{"layer": "communes", "filtering": {"geometric_predicates": ["Intersect"]}}],
                                    project=project)
    undo = _undo_of(before, panel_options.layer_state(dock, COMMUNES.id()))
    panel_options.restore_layer_state(dock, COMMUNES.id(), undo, project=project)
    assert panel_options.layer_state(dock, COMMUNES.id()) == before
    dock.resettingLayerVariable.emit.assert_called_once_with(
        COMMUNES, [("filtering", "geometric_predicates"), ("filtering", "has_geometric_predicates")])


def test_nothing_to_save_emits_nothing(dock, project):
    """An empty list of keys tells FilterMate to save every option of the layer."""
    panel_options.restore_layer_state(dock, COMMUNES.id(), {"values": {}, "absent": []}, project=project)
    dock.settingLayerVariable.emit.assert_not_called()


def test_the_answer_is_what_the_panel_keeps(dock, project):
    """The panel resets a group whose box is unticked: the answer says what it holds, not what was asked."""
    def panel_resets_datatype():
        dock.project_props["EXPORTING"]["DATATYPE_TO_EXPORT"] = "GPKG"
    dock.set_exporting_properties = panel_resets_datatype
    answer = panel_options.set_export_options(dock, {"datatype_to_export": "GeoJSON", "has_datatype_to_export": False},
                                              project=project)
    assert answer["changed"]["datatype_to_export"] == "GPKG"


@pytest.mark.parametrize("value, stored", [("SHP", "ESRI Shapefile"), ("geojson", "GeoJSON"), ("GPKG", "GPKG")])
def test_formats_are_stored_as_the_panel_names_them(dock, project, value, stored):
    panel_options.set_export_options(dock, {"datatype_to_export": value}, project=project)
    assert dock.project_props["EXPORTING"]["DATATYPE_TO_EXPORT"] == stored


@pytest.mark.parametrize("value", ["DXF", ["GPKG"], {"a": 1}, 3])
def test_a_wrong_format_is_refused_not_crashed(dock, project, value):
    with pytest.raises(ValueError, match="datatype_to_export"):
        panel_options.set_export_options(dock, {"datatype_to_export": value}, project=project)


def test_single_and_multiple_selection_take_a_field(dock, project):
    """2026-11-16, review: the panel puts back its key field when either is not a field of the layer."""
    with pytest.raises(ValueError, match="single_selection_expression: a field of the layer"):
        panel_options.set_layer_options(
            dock, [{"layer": "communes", "exploring": {"single_selection_expression": '"nom" || "insee"'}}],
            project=project)
    panel_options.set_layer_options(dock, [{"layer": "communes", "exploring": {
        "multiple_selection_expression": "insee", "custom_selection_expression": '"nom" || \' (\' || "insee" || \')\''}}],
        project=project)
    assert dock.PROJECT_LAYERS[COMMUNES.id()]["exploring"]["multiple_selection_expression"] == "insee"


# --- the panel follows a cross filter of the agent (follow_cross_filter) ----------------------------------------------

@pytest.fixture
def follow(dock, monkeypatch):
    """The panel as a cross filter finds it: on routes; the reads of QGIS and of the dock the call makes are stand-ins,
    the layer chosen in the selector recorded, the undo of the turn ready (``arm_follow``)."""
    drive = importlib.import_module(f"{_PKG}.adapters.public_api.exploring_drive")
    journal = []
    dock.current_layer = ROUTES
    state = SimpleNamespace(remote=False, protected=False, listed=True, busy="", taken=True, active=ROUTES.id(),
                            journal=journal)

    def show_layer(_dock, layer):
        if state.taken:
            dock.current_layer = layer
            state.active = layer.id()  # a legend linked to the panel follows it
        return state.taken

    monkeypatch.setattr(panel_options, "_is_remote", lambda layer: state.remote)
    monkeypatch.setattr(panel_options, "_active_id", lambda: state.active)
    monkeypatch.setattr(drive, "_protected", lambda layer: state.protected)
    monkeypatch.setattr(drive, "_listed", lambda _dock, layer: state.listed)
    monkeypatch.setattr(drive, "_busy", lambda _dock: state.busy)
    monkeypatch.setattr(drive, "_show_layer", show_layer)
    monkeypatch.setattr(drive, "_note", journal.append)
    panel_options.arm_follow(COMMUNES.id())
    return state


def test_the_source_of_a_cross_filter_holds_it_and_is_shown(dock, project, follow):
    assert panel_options.follow_cross_filter(dock, "communes", ["routes"], ["Intersect", "Touch"], buffer=500,
                                             operator="AND", project=project) is True
    props = dock.PROJECT_LAYERS[COMMUNES.id()]
    assert props["filtering"] == dict(_props()["filtering"], has_layers_to_filter=True, layers_to_filter=[ROUTES.id()],
                                      has_geometric_predicates=True, geometric_predicates=["Intersect", "Touch"],
                                      has_combine_operator=True, other_layers_combine_operator="AND",
                                      source_layer_combine_operator="AND", has_buffer_value=True, buffer_value=500.0,
                                      has_buffer_type=False, buffer_type="Round")
    assert props["exploring"] == _props()["exploring"]  # EXPLORING is the user's: never changed
    assert dock.settingLayerVariable.emit.call_args.args[0] is COMMUNES
    assert all(group == "filtering" for group, _key in dock.settingLayerVariable.emit.call_args.args[1])
    assert dock.current_layer is COMMUNES
    # Undone with the turn: the layer shown, and the active layer of QGIS it moved.
    assert follow.journal == [{"kind": "layer", "was": ROUTES.id(), "now": COMMUNES.id(), "active_was": ROUTES.id(),
                               "active_now": COMMUNES.id()}]


def test_once_only_and_only_when_the_undo_kept_it(dock, project, follow):
    """The recorder of the turn arms the call once what the panel changes is kept; a capture that failed does not."""
    arguments = (dock, "communes", ["routes"], ["Intersect"])
    assert panel_options.follow_cross_filter(*arguments, project=project) is True
    dock.settingLayerVariable.emit.reset_mock()
    assert panel_options.follow_cross_filter(*arguments, project=project) is False  # used: not armed any more
    panel_options.arm_follow(ROUTES.id())  # kept for another source
    assert panel_options.follow_cross_filter(*arguments, project=project) is False
    dock.settingLayerVariable.emit.assert_not_called()


def test_an_expression_being_typed_is_applied_before_the_widgets_are_set_from_the_options(dock, project, follow):
    """The sync sets the expression widgets from the options of the layer: the text typed and not yet applied (the
    debounce of the dock) would be replaced by the stored one, and its echo would replace the change that waited."""
    dock.current_layer = COMMUNES
    order = []
    dock._pending_expression_change = ("custom_selection", "\"nom\" = 'x'")
    dock._expression_debounce_timer = SimpleNamespace(stop=lambda: order.append("stop"))
    dock._execute_debounced_expression_change = lambda: order.append("apply")
    dock._synchronize_layer_widgets.side_effect = lambda *args, **kwargs: order.append("sync")
    assert panel_options.follow_cross_filter(dock, "communes", ["routes"], ["Intersect"], project=project) is True
    assert order == ["stop", "apply", "sync"]


def test_nothing_is_applied_early_without_an_expression_being_typed(dock, project, follow):
    dock.current_layer = COMMUNES
    dock._pending_expression_change = None
    dock._execute_debounced_expression_change = MagicMock()
    assert panel_options.follow_cross_filter(dock, "communes", ["routes"], ["Intersect"], project=project) is True
    dock._execute_debounced_expression_change.assert_not_called()


def test_a_source_already_shown_gets_its_widgets_only(dock, project, follow):
    """Not a change of layer: that one selects on the map when the selection sync is on."""
    dock.current_layer = COMMUNES
    assert panel_options.follow_cross_filter(dock, "communes", ["routes"], ["Intersect"], project=project) is True
    dock.current_layer_changed.assert_not_called()
    dock._synchronize_layer_widgets.assert_called_once_with(COMMUNES, dock.PROJECT_LAYERS[COMMUNES.id()],
                                                            manual_change=True)
    assert follow.journal == []


def test_a_source_with_the_selection_sync_on_is_not_shown(dock, project, follow):
    dock.PROJECT_LAYERS[COMMUNES.id()]["exploring"]["is_selecting"] = True
    assert panel_options.follow_cross_filter(dock, "communes", ["routes"], ["Intersect"], project=project) is True
    assert dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["layers_to_filter"] == [ROUTES.id()]
    assert dock.current_layer is ROUTES and follow.journal == [] and follow.active == ROUTES.id()


def test_with_the_row_of_tabs_the_source_is_shown_and_the_map_left_alone(dock, project, follow):
    """« Select » is on by default there: EXPLORING does not select on the source it is given."""
    left = []
    dock._fm_native = SimpleNamespace(leave_map=lambda: left.append(1) or True)
    dock.PROJECT_LAYERS[COMMUNES.id()]["exploring"]["is_selecting"] = True
    assert panel_options.follow_cross_filter(dock, "communes", ["routes"], ["Intersect"], project=project) is True
    assert dock.current_layer is COMMUNES and left == [1]


def test_a_source_the_selector_does_not_take_keeps_its_options(dock, project, follow):
    follow.taken = False
    props = dock.PROJECT_LAYERS[COMMUNES.id()]
    props["filtering"]["buffer_value"] = 40.0
    assert panel_options.follow_cross_filter(dock, "communes", ["routes"], ["Intersect"], buffer=500,
                                             project=project) is False
    assert props == _props() | {"filtering": dict(_props()["filtering"], buffer_value=40.0)}
    assert follow.journal == [] and dock.current_layer is ROUTES
    dock.resettingLayerVariable.emit.assert_called_once()  # the keys it had not: out of the database again


def test_a_replace_without_buffer_unticks_them(dock, project, follow):
    props = dock.PROJECT_LAYERS[COMMUNES.id()]
    props["filtering"].update(has_combine_operator=True, other_layers_combine_operator="OR", has_buffer_value=True,
                              buffer_value=40.0)
    panel_options.follow_cross_filter(dock, "communes", ["routes"], [], project=project)
    assert props["filtering"]["has_combine_operator"] is False and props["filtering"]["has_buffer_value"] is False
    assert props["filtering"]["other_layers_combine_operator"] == "OR" and props["filtering"]["buffer_value"] == 40.0
    assert props["filtering"]["geometric_predicates"] == ["Intersect"]  # what the cross filter takes by default


def test_targets_given_with_their_id_when_two_share_a_name(dock, project, follow):
    assert panel_options.follow_cross_filter(dock, "communes", [f"routes ({ROUTES.id()})"], ["Intersect"],
                                             project=project) is True
    assert dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]["layers_to_filter"] == [ROUTES.id()]


@pytest.mark.parametrize("case", ["no panel", "coverage", "protected", "not listed", "busy", "web service", "raster",
                                  "raster target", "unknown", "not read", "no target", "buffer expression",
                                  "centroids", "distant centroids", "simplified"])
def test_the_panel_is_left_as_it_is(dock, project, follow, case):
    source, targets, coverage = "communes", ["routes"], 0.0
    unsaid = {"buffer expression": "buffer_value_property", "centroids": "use_centroids_source_layer",
              "distant centroids": "use_centroids_distant_layers", "simplified": "has_simplify_tolerance"}
    if case == "coverage":
        coverage = 20.0  # the panel has no option for it
    elif case == "protected":
        follow.protected = True
    elif case == "not listed":
        follow.listed = False
    elif case == "busy":
        follow.busy = "a filter runs"
    elif case == "web service":
        follow.remote = True
    elif case == "raster":
        source = "mnt"
    elif case == "raster target":
        targets = ["routes", "mnt"]
    elif case == "unknown":
        source = "nowhere"
    elif case == "not read":
        del dock.PROJECT_LAYERS[COMMUNES.id()]
    elif case == "no target":
        targets = []
    elif case in unsaid:
        dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"][unsaid[case]] = True
    before = {key: dict(value, filtering=dict(value["filtering"])) for key, value in dock.PROJECT_LAYERS.items()}
    panel = None if case == "no panel" else dock
    assert panel_options.follow_cross_filter(panel, source, targets, ["Intersect"], coverage_min=coverage,
                                             project=project) is False
    assert dock.PROJECT_LAYERS == before
    dock.settingLayerVariable.emit.assert_not_called()
    assert dock.current_layer is ROUTES and follow.journal == []


def test_filtering_put_back_on_the_layer_shown_syncs_its_widgets_only(dock, project):
    """Not a change of layer: that one selects on the map when the selection sync is on (2026-11-29, the undo of a
    cross filter replaced the selection of its source)."""
    dock.current_layer = COMMUNES
    part = {"values": {"filtering": {"buffer_value": 0.0}}, "absent": [["filtering", "has_buffer_type"]]}
    dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"].update(buffer_value=500.0, has_buffer_type=False)
    assert panel_options.restore_layer_state(dock, COMMUNES.id(), part, project=project) is True
    dock.current_layer_changed.assert_not_called()
    dock._synchronize_layer_widgets.assert_called_once_with(COMMUNES, dock.PROJECT_LAYERS[COMMUNES.id()],
                                                            manual_change=True)
    assert "has_buffer_type" not in dock.PROJECT_LAYERS[COMMUNES.id()]["filtering"]
