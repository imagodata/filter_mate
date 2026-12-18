"""Two custom panels of one title in one stack (ui/controllers/panel_twins.py, asked on 18/12/2026), with real Qt
controls: the note at their top, Merge, Keep both kept in the project, the entry of their menu, and Undo by the line
of the panel kept (ui/widgets/undo_line.py). The dock of a real QGIS: tests/qgis_headless/check_panel_twins.py."""
import importlib
import json
import types

import pytest

from .test_module_tab_qt import PKG, QtWidgets, kinds, model  # noqa: F401
from .test_module_tab_qt import host, real_qt  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit
lines = importlib.import_module(PKG + ".ui.widgets.undo_line")
settings = importlib.import_module(PKG + ".core.modules.apply_plan").settings
_APP = QtWidgets.QApplication.instance()
ENTRY = ("FilterMate", "panel_twins_apart")


def settle():
    for _turn in range(4):
        _APP.processEvents()


def with_row(module, kind, field, **args):
    base = dict(id=model.new_row_id(module), kind=kind, layer_id="L", layer_name="Layer", title=f"{kind} {field}",
                field=field)
    module["rows"].append(kinds.get(kind).make(base, **args))
    return module


def shown(state):
    return [(module["id"], [(row["kind"], row["field"]) for row in module["rows"]]) for module in state.data]


def without_stamp(modules):
    return [{key: value for key, value in module.items() if key != "applied_settings"} for module in modules]


@pytest.fixture
def pair(host):  # noqa: F811
    """m1 and m2, two panels « Zones » below: m2 has the range of m1 and a sum of its own."""
    ctrl, state, project, dock, driver = host
    entries = {}
    project.readEntry = lambda scope, key, default="": (entries.get((scope, key), default), (scope, key) in entries)
    project.writeEntry = lambda scope, key, text: entries.__setitem__((scope, key), text) or True
    project.removeEntry = lambda scope, key: entries.pop((scope, key), None) is not None
    second = with_row(model.make_module(state.data, " zones"), "range", "n", minimum=0, maximum=10)
    state.data = model.with_module(state.data, with_row(second, "stat", "n", aggregate="sum"))
    ctrl.reload()
    settle()
    return types.SimpleNamespace(ctrl=ctrl, state=state, project=project, dock=dock, entries=entries)


def test_both_panels_say_it_at_their_top_and_merge_makes_one_that_undo_parts_again(pair):
    ctrl, state = pair.ctrl, pair.state
    first, second = ctrl.twins.note("m1"), ctrl.twins.note("m2")
    assert first is not None and second is not None and ctrl.tab("m1").layout().indexOf(first) == 0
    assert first.text.text() == second.text.text() == "Two “Zones” panels at the bottom. Merge them?"
    assert first.shown() == ["keep", "merge"] and not first.text.property("error")
    before = json.loads(json.dumps(state.data))
    second.buttons["merge"].click()  # from either note, the older panel is kept
    settle()
    assert shown(state) == [("m1", [("stat", ""), ("range", "n"), ("stat", "n")])]
    assert ctrl.tab("m2") is None and ctrl.twins.note("m1") is None
    line = lines.shown_line(ctrl.tab("m1"))
    assert line is not None and line.text() == "Merged: 1 widget(s) added, 1 already here."
    line.button.click()
    settle()
    assert without_stamp(state.data) == without_stamp(before) and not line.offers()
    kept = state.data[0]
    assert kept.get("applied_settings", settings(kept)) == settings(kept)  # back, it waits for no Filter
    assert ctrl.twins.note("m1") is not None and ctrl.twins.note("m2") is not None  # twins again: asked again


def test_keep_both_is_kept_in_the_project_for_the_pair_and_forgotten_with_it(pair):
    ctrl, state, entries = pair.ctrl, pair.state, pair.entries
    ctrl.twins.note("m1").buttons["keep"].click()
    settle()
    assert entries[ENTRY] == '["m1|m2"]' and ctrl.twins.note("m1") is None and ctrl.twins.note("m2") is None
    ctrl.reload()  # the project read again
    settle()
    assert ctrl.twins.note("m1") is None and len(state.data) == 2 and entries[ENTRY] == '["m1|m2"]'
    # A third panel of the title is asked about, with the older of the two
    state.data = model.with_module(state.data, model.make_module(state.data, "ZONES"))
    ctrl.reload()
    settle()
    assert ctrl.twins.note("m1") is not None and ctrl.twins.note("m3") is not None and ctrl.twins.note("m2") is None
    # m2 renamed: the pair kept apart goes from the project
    ctrl.save(model.changed_module(state.data, "m2", title="Other"))
    settle()
    assert ENTRY not in entries


def test_a_merge_refused_is_said_in_the_note_until_it_can_be_made(pair, monkeypatch):
    ctrl, state = pair.ctrl, pair.state
    monkeypatch.setattr(ctrl, "working", lambda: True)
    ctrl.twins.note("m2").buttons["merge"].click()
    settle()
    note = ctrl.twins.note("m1")
    assert note.text.text() == "Wait for filtering to finish." and note.text.property("error") is True
    assert len(state.data) == 2 and note.shown() == ["keep", "merge"]
    monkeypatch.setattr(ctrl, "working", lambda: False)
    note.buttons["merge"].click()
    settle()
    assert [module["id"] for module in state.data] == ["m1"]


def test_a_panel_that_would_hold_too_many_widgets_is_not_merged(pair, monkeypatch):
    ctrl, state = pair.ctrl, pair.state
    monkeypatch.setattr(model, "MAX_ROWS", 2)
    ctrl.twins.note("m1").buttons["merge"].click()
    settle()
    assert ctrl.twins.note("m1").text.text() == "Not merged: “Zones” would hold 3 widgets, 2 at most."
    assert len(state.data) == 2


def test_the_menu_of_a_panel_merges_its_twin_into_it(pair):
    ctrl, state = pair.ctrl, pair.state
    menu = QtWidgets.QMenu()
    ctrl.twins.fill_menu(menu, "m2")
    action = next(action for action in menu.actions() if action.objectName() == "action_panel_merge_m1")
    assert action.text() == "Merge with “Zones” (alone)" and action.isEnabled()
    action.trigger()
    settle()
    assert shown(state) == [("m2", [("range", "n"), ("stat", "n"), ("stat", "")])]  # the panel whose menu asked
    empty = QtWidgets.QMenu()
    ctrl.twins.fill_menu(empty, "m2")
    assert empty.actions() == []  # no twin left


def test_while_the_layout_is_edited_nothing_is_offered_and_the_entry_says_why(pair, monkeypatch):
    ctrl, dock = pair.ctrl, pair.dock
    monkeypatch.setattr(dock, "_fm_layout_editor", types.SimpleNamespace(editing=True), raising=False)
    ctrl.twins._refresh()
    assert ctrl.twins.note("m1") is None and ctrl.twins.note("m2") is None
    menu = QtWidgets.QMenu()
    ctrl.twins.fill_menu(menu, "m1")
    action = next(action for action in menu.actions() if action.objectName() == "action_panel_merge_m2")
    assert not action.isEnabled() and action.toolTip() == "Finish editing the layout (Done), then merge these panels."
    assert ctrl.twins.merge("m1", "m2") == action.toolTip() and len(pair.state.data) == 2


def test_two_duos_alike_are_merged_whole(pair):
    ctrl, state = pair.ctrl, pair.state
    modules = state.data
    for title in ("Above", "above"):
        modules = model.with_module(modules, model.make_module(modules, title, "top"))
    state.data = model.with_duo(model.with_duo(modules, "m3", "m1"), "m4", "m2")
    ctrl.reload()
    settle()
    note = ctrl.twins.note("m3")
    assert note is not None and ctrl.twins.note("m4") is not None and ctrl.twins.note("m1") is None
    assert note.text.text() == "Two “Above” duos. Merge them, top with top and bottom with bottom?"
    note.buttons["merge"].click()
    settle()
    assert [module["id"] for module in state.data] == ["m1", "m3"] and model.duos(state.data) == {"m3": "m1"}
    assert lines.shown_line(ctrl.tab("m3")).text() == "Merged: 1 widget(s) added, 1 already here."


def test_the_mate_of_the_panel_merged_away_is_said_to_open_alone(pair):
    ctrl, state = pair.ctrl, pair.state
    state.data = model.with_duo(model.with_module(state.data, model.make_module(state.data, "Above", "top")),
                                "m3", "m2")
    ctrl.reload()
    settle()
    assert ctrl.twins.note("m1").text.text() == ("Two “Zones” panels at the bottom. Merge them? "
                                                 "“Above” would then open alone.")
    ctrl.twins.note("m1").buttons["merge"].click()
    settle()
    assert [module["id"] for module in state.data] == ["m1", "m3"] and model.duos(state.data) == {}
    assert lines.shown_line(ctrl.tab("m1")).text() == ("Merged: 1 widget(s) added, 1 already here. "
                                                       "“Above” opens alone now.")


class _Layer:
    def __init__(self):
        self.held = "filtered"


class _Snapshot:
    def __init__(self, held):
        self.held = held

    def same_state(self, other):
        return self.held == other.held


def test_the_filter_of_the_panel_merged_away_is_taken_off_and_undo_puts_it_back(pair, monkeypatch):
    ctrl, state, project = pair.ctrl, pair.state, pair.project
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    snapshots = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.snapshots")
    layer, unfiltered = _Layer(), []

    def unfilter(module, *_args, **_options):
        unfiltered.append(module["id"])
        layer.held = ""
        return types.SimpleNamespace(error="", reason="")
    monkeypatch.setattr(runner, "unfilter_refusal", lambda module, project=None: "")
    monkeypatch.setattr(runner, "state_of", lambda module, project=None: "applied")
    monkeypatch.setattr(runner, "snapshot", lambda target: _Snapshot(target.held))
    monkeypatch.setattr(runner, "unfilter", unfilter)
    monkeypatch.setattr(snapshots, "restore_snapshot", lambda target, snapshot: setattr(target, "held", snapshot.held))
    monkeypatch.setattr(project, "mapLayer", lambda key: layer if key == "LF" else None)
    state.data[1]["applied"] = {"LF": {"print": "0123456789abcdef", "conditions": ['"n" > 1']}}
    ctrl.twins.merge("m1", "m2")
    settle()
    assert unfiltered == ["m2"] and layer.held == "" and [module["id"] for module in state.data] == ["m1"]
    line = lines.shown_line(ctrl.tab("m1"))
    assert line.text().endswith("The filter of the other panel was taken off the layers: Filter applies it here.")
    line.button.click()
    settle()
    assert layer.held == "filtered" and state.data[1]["applied"] == {
        "LF": {"print": "0123456789abcdef", "conditions": ['"n" > 1']}}
    # A layer changed since the merge: nothing is taken back
    ctrl.twins.merge("m1", "m2")
    settle()
    layer.held = "something else"
    line = lines.shown_line(ctrl.tab("m1"))
    line.button.click()
    settle()
    assert line.text() == "Nothing to undo: a layer changed since." and len(state.data) == 1
