# -*- coding: utf-8 -*-
"""The arguments of a filter and the texts of the permission cards in words (ui/controllers/agent_card_texts.py).

Loaded under a synthetic package (as test_agent_error_words does); QGIS stays mocked, the translation is the identity.
"""
import importlib
import json
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_card_words_test"


def _load():
    for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.controllers", _ROOT / "ui" / "controllers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return importlib.import_module(f"{_PKG}.ui.controllers.agent_card_texts")


texts = _load()
texts.QCoreApplication = types.SimpleNamespace(translate=lambda context, text: text)
raster = texts.raster_selection_words
cloud = texts.point_cloud_words


@pytest.mark.parametrize("selection, expected", (
    ({"mode": "range", "derivative": "slope_percent", "maximum": 10}, "Slope ≤ 10 %"),
    ({"mode": "range", "derivative": "slope_percent", "minimum": 30}, "Slope ≥ 30 %"),
    ({"mode": "range", "derivative": "slope_percent", "minimum": 5, "maximum": 15}, "Slope from 5 % to 15 %"),
    ({"mode": "range", "derivative": "slope_degrees", "maximum": 12.5}, "Slope ≤ 12.5°"),
    ({"mode": "range", "derivative": "aspect", "minimum": 135, "maximum": 225}, "Aspect from 135° to 225°"),
    ({"mode": "range", "derivative": "hillshade", "minimum": 200}, "Hillshade ≥ 200"),
    ({"mode": "range", "derivative": "roughness", "maximum": 5.0}, "Roughness ≤ 5"),
    ({"mode": "range", "minimum": 100.0, "maximum": 250.0}, "Values from 100 to 250"),
    ({"mode": "range", "minimum": 100, "band": 2}, "Values ≥ 100 · band 2"),
    ({"mode": "range", "derivative": "slope_percent"}, "Slope (no bound given)"),
    ({"mode": "classes", "classes": [1, 3, 5]}, "Pixel classes 1, 3, 5"),
    ({"mode": "classes", "classes": []}, "Pixel classes (none given)"),
    ({"mode": "expression", "expression": '"mnt@1" > 1200'}, 'Raster calculator: "mnt@1" > 1200'),
    ({"mode": "range", "dock_objects": True}, "the objects drawn in the dock"),
    ({"mode": "range", "derivative": "slope_percent", "maximum": 10, "segments": ["POLYGON((0 0,1 0,1 1,0 0))"]},
     "Slope ≤ 10 % · inside 1 polygon(s)"),
    ({"mode": "range", "maximum": 0.1 + 0.2}, "Values ≤ 0.3"),
    ({"mode": "range", "minimum": -5, "maximum": -1.5}, "Values from -5 to -1.5"),
    # What the tool does not read in this mode is not shown as if it acted (core/domain/api_requests).
    ({"mode": "range", "maximum": 10, "classes": [1, 2], "expression": "x > 1"}, "Values ≤ 10"),
    ({"mode": "classes", "classes": [4], "minimum": 1, "expression": "x"}, "Pixel classes 4"),
    ({"mode": "expression", "expression": "a > 1", "classes": [1]}, "Raster calculator: a > 1"),
))
def test_a_raster_selection_in_words(selection, expected):
    assert raster(selection) == expected


def test_what_no_case_knows_is_still_words_never_json():
    said = raster({"mode": "range", "derivative": "curvature", "maximum": 1, "smoothing": {"radius": 3, "passes": [1, 2]},
                   "note": True, "empty": None})
    assert said == "Curvature ≤ 1 · smoothing radius: 3; passes: 1, 2 · note Yes"
    assert "{" not in said and "[" not in said and '"' not in said
    assert raster({"mode": "magic", "minimum": 2}) == "Selection mode magic · minimum 2"
    assert raster("everything") == "everything"
    assert raster({"mode": "range", "minimum": "ten"}) == "Values ten"


def test_a_long_expression_is_told_to_its_end():
    """28/12/2026: cut at 400 characters, the end of what the user approves was not shown."""
    long = "x" * 900 + " OR true"
    assert raster({"mode": "expression", "expression": long}).endswith(long)
    assert cloud({"expression": long}).endswith(long)


@pytest.mark.parametrize("criteria, expected", (
    ({"classes": [2, 6]}, "Classes 2 (Ground), 6 (Building)"),
    ({"classes": [64]}, "Classes 64"),
    ({"classes": [True]}, "Classes Yes"),  # a boolean is no ASPRS code: True is not class 1
    ({"z_min": 100, "z_max": 250.5}, "Elevation (Z) from 100 to 250.5"),
    ({"intensity_max": 80}, "Intensity ≤ 80"),
    ({"return_number": 1, "expression": "Classification = 6 AND Z > 1000"},
     "Return number 1 · Expression: Classification = 6 AND Z > 1000"),
    ({"classes": [2], "z_min": None, "z_max": None, "expression": ""}, "Classes 2 (Ground)"),
    ({"vendor_flag": ["a", "b"]}, "vendor flag a, b"),
))
def test_point_cloud_criteria_in_words(criteria, expected):
    assert cloud(criteria) == expected


def test_the_share_of_a_polygon_inside_the_source():
    assert texts.coverage_words(50) == "at least 50 % of the area of the feature"
    assert texts.coverage_words(12.5) == "at least 12.5 % of the area of the feature"
    assert texts.coverage_words("half") == "coverage half"


def test_the_arguments_of_a_connector_action_are_words_cut_with_an_ellipsis():
    said = texts.connector_arguments({"query": "pipes", "limit": 5, "deep": True, "tags": ["a", "b"], "none": None,
                                      "nested": {"x": 1}, "trick": "pipes · deep No"})
    # A value that could pass for two arguments, or a structure, keeps the marks of JSON: it cannot be mistaken.
    assert said == 'query pipes · limit 5 · deep Yes · tags a, b · nested {"x": 1} · trick "pipes · deep No"'
    long = texts.connector_arguments({"query": "y" * 900}, limit=100)
    assert long.endswith("…") and len(long) == 100


def test_a_local_file_is_not_a_remote_source_and_says_nothing_of_the_network():
    body = texts.add_layer_body(texts.LOCAL_FILE, "/data/communes.gpkg")
    assert "remote" not in body.lower() and "server" not in body and "/data/communes.gpkg" in body
    assert "can be sent to FilterMate Cloud" in body  # a layer read is data the service may get
    assert texts.add_layer_undo(texts.LOCAL_FILE) == "↩ Undoable: Undo this turn takes it back."
    assert "⚠" not in texts.add_layer_undo(texts.ENABLED_SOURCE)
    assert "none of your enabled sources" in texts.add_layer_body(texts.OTHER_ADDRESS, "x.org\nhttps://x.org/a")
    assert texts.add_layer_undo(texts.OTHER_ADDRESS).startswith("⚠")


def test_a_layer_removed_comes_back_unless_it_lives_in_memory():
    assert texts.remove_layers_undo((), 2).startswith("↩ Undoable")
    assert "their data files are not deleted" in texts.remove_layers_undo((), 2).lower()
    assert texts.remove_layers_undo(("scratch",), 2) == (
        "⚠ Undo brings back the other layers, not scratch: their data lives in memory only.")
    assert texts.remove_layers_undo(("a", "b"), 2) == "⚠ Undo cannot bring them back: their data lives in memory only."
    body = texts.remove_layers_body("communes\nscratch", ("scratch",), ("communes",))
    # The tool does not remove a layer with unsaved edits: the card does not say they are lost.
    assert "Held in memory only, lost for good: scratch" in body
    assert "Not removed, they have unsaved edits: communes" in body and "lost" not in body.split("scratch", 2)[-1]


def test_an_undo_says_why_it_left_a_layer():
    """2026-12-27: « Changed since, left as is » was said of a layer being edited, which holds the turn, at each click;
    2026-12-28: and of a filter refused, of a file that is gone, of an effect that failed, which nobody had changed."""
    why = texts.report

    def told(name, reason, of=""):
        return why.Told(name, of or name, reason)

    def said(*left, undo=None):
        return texts.left_as_is(left, undo)
    assert said() == said(undo=True) == ""
    assert said(told("roads", why.CHANGED), told("towns", why.CHANGED)) == " Changed since, left as is: roads, towns."
    assert said(told("roads", why.CHANGED), told("towns", why.EDITING), told("mine", why.UNSAVED), undo=True) == (
        " Changed since, left as is: roads. Being edited: towns. Save or discard the edits, then try again."
        " Not removed, they have unsaved edits: mine")
    assert said(told("mine", why.UNSAVED)) == " Not removed, they have unsaved edits: mine"
    assert said(told("a", why.SAVED), told("b", why.GONE), told("c", why.REPLACED), undo=True) == (
        " Left as is, edits were saved in them since: a."
        " Could not be put back, the file of their local copy is gone: b."
        " Could not be put back, a newer local copy replaced the one they read: c.")
    refused = " Could not be put back, their source refused the filter: roads."
    assert said(told("roads", why.REFUSED), undo=True) == refused + " Redo, then Undo tries again."
    assert said(told("roads", why.REFUSED), undo=False) == refused + " Undo, then Redo tries again."
    assert said(told("roads", why.REFUSED)) == refused  # a go-back: the click on the step tries again by itself
    assert said(told("wfs", why.BARE), undo=True) == (
        " Shown without their filter, their source refused it: wfs. Filter them again.")
    assert said(told("wfs", why.UNOPENED), "Layer tree", undo=True) == (
        " Could not be put back, their source did not open: wfs. Could not be put back: Layer tree."
        " Redo, then Undo tries again.")
    assert said(told("scratch", why.MEMORY), told("made", why.UNEDITED)) == (
        " Their edits cannot be applied again: made. Held in memory only, lost for good: scratch")


def test_two_layers_of_one_name_each_have_their_reason():
    """2026-12-28: told by their names, one reason stood for both."""
    why = texts.report
    left = why.merged([why.Told("Parcels", "a", why.CHANGED)], [why.Told("Parcels", "b", why.REFUSED)],
                      [why.Told("Parcels", "a", why.CHANGED)])
    assert left == ["Parcels", "Parcels"] and texts.left_as_is(left) == (
        " Changed since, left as is: Parcels. Could not be put back, their source refused the filter: Parcels.")
    assert [(row["name"], row["layer_id"]) for row in why.for_model(left)] == [("Parcels", "a"), ("Parcels", "b")]
    assert not why.held(left) and why.held([why.Told("Parcels", "a", why.EDITING)])


def test_every_reason_has_its_words():
    why = texts.report
    reasons = {value for name, value in vars(why).items() if name.isupper() and isinstance(value, str)}
    for reason in reasons:
        row = why.for_model([why.Told("roads", "id", reason)])[0]
        assert row["name"] == "roads" and row["reason"] == why._FOR_MODEL[reason]
        # The undo of the agent alone leaves a protected layer: the model is told
        assert ("roads" in texts.left_as_is([why.Told("roads", "id", reason)])) is (reason != why.PROTECTED), reason


def test_an_export_says_where_in_what_and_whether_it_replaces():
    assert texts.export_folder_text("/home/u/exports/export", "export") == "/home/u/exports/export"
    assert texts.export_folder_text(None, "export") == "export, inside the export folder you choose next"
    assert texts.export_format_words("GPKG", "COG", None) == "GPKG for vector layers, COG for rasters"
    assert texts.export_format_words("GPKG", None, None, package="out", styles="qml") == (
        "GPKG for vector layers, packed in out.zip, with a qml style file for each layer")
    assert texts.replaced_words(["a.gpkg"], True, False) == "These files are replaced: a.gpkg"
    many = [f"{number}.gpkg" for number in range(30)]  # each of them: a yes is for what the card names
    assert texts.replaced_words(many, True, False) == "These files are replaced: " + ", ".join(many)
    assert texts.replaced_words([], True, False) == "No file of this folder is replaced."
    assert texts.replaced_words([], False, False).startswith("A file of the same name")
    # Names that could not be told exactly: the rule, never a list that may be incomplete.
    assert texts.replaced_words(["a.gpkg"], False, False).startswith("A file of the same name")
    assert "replaces nothing" in texts.replaced_words([], True, True)
    assert "replaced" not in texts.export_layout_body("Map", "PDF", "/e/layouts", False)
    assert "kept" in texts.export_layout_body("Map", "PDF", "/e/layouts", False)
    assert "new sub-folder" in texts.export_layout_body("Map", "PDF", "/e/layouts", True)


@pytest.mark.parametrize("key, name, label, expected", (
    ("add_layer@local", "add_layer", "", "every file of this computer that the agent adds to the project"),
    ("add_layer@data.gouv.fr", "add_layer", "", "every layer the agent adds from data.gouv.fr"),
    ("delete_features@Communes", "delete_features", "", "the deletion of features in the layer Communes"),
    ("remove_layers", "remove_layers", "", "the removal of any layer from the project"),
    ("export_layers", "export_layers", "", "the export of any layer to files, in any sub-folder and format"),
    ("mcp_x_search", "mcp_x_search", "Hub: Search", "every later call of the tool Hub: Search"),
))
def test_yes_for_this_conversation_says_what_it_covers(key, name, label, expected):
    assert texts.scope_of(key, name, label) == expected
    assert expected in texts.scope_line(expected) and "another mode" in texts.scope_line(expected)


def test_the_json_of_the_words_is_never_needed():
    for selection in ({"mode": "range", "derivative": "aspect", "minimum": 1}, {"mode": "classes", "classes": [1]}):
        assert json.dumps(selection) not in raster(selection)


@pytest.mark.parametrize("dashboard, title, detail", (
    ({"on": True}, [], "Dashboard: Yes"),
    ({"on": False}, [], "Dashboard: Bring back to the dock"),
    ({"on": True, "map": True, "save": "Meeting",
      "tiles": {"m1.w2": {"column": 6, "row": 0, "wide": 6, "high": 10}, "map": {"row": 0}}},
     ["Dashboard", "Kept: Meeting"], "Dashboard: Yes, Shown: Map, m1.w2 (column 6, row 0, wide 6, high 10), Map (row 0)"),
    ({"map": False, "show": "relations"}, [], "Dashboard: Hidden: Map, Shown: Relations"),
    ({"use": "Meeting"}, ["Dashboard", "Shown: Meeting"], ""),
    ({"forget": "Meeting"}, ["Dashboard", "Forget: Meeting"], ""),
    ({"rename": {"Meeting": "Committee"}}, ["Dashboard", "Meeting renamed Committee"], ""),
    # a call the tool will refuse is shown as it is made
    ({"save": True, "on": "yes", "tiles": "all"}, ["Dashboard", "Kept: Yes"], "Dashboard: on yes, tiles all"),
    ({"rename": "Meeting"}, ["Dashboard", "Meeting"], ""),
))
def test_the_page_of_the_dashboard_in_words(dashboard, title, detail):
    """27/12/2026: the card read ``dashboard {"use": "Meeting"}``, and the step done said the panel alone."""
    assert texts.page_named(dashboard) == title and texts.dashboard_words(dashboard) == detail
    assert "{" not in detail


def test_the_buttons_of_a_margin_in_words_and_its_choice_forgotten(monkeypatch):
    """An empty ``margin`` was not on the card at all: the user agreed to forget the buttons without knowing it."""
    monkeypatch.setitem(sys.modules, f"{_PKG}.ui.controllers.panel_actions", types.SimpleNamespace(
        _tool_word=lambda name: {"zoom": "Zoom", "follow": "Follow the choice", "flash": "Flash"}[name]))
    assert texts.margin_words({"zoom": False, "flash": True, "follow": False}) == (
        "Buttons of this panel: Shown: Flash, Hidden: Zoom, Follow the choice")
    assert texts.margin_words({}) == "Buttons of this panel: As for every panel of its layers"
    assert texts.margin_words({"zoom": "no"}) == "Buttons of this panel: zoom no"
