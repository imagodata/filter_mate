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
    assert state.data == before and not line.offers()  # as they were: no stamp of what they applied added
    assert ctrl.twins.note("m1") is not None and ctrl.twins.note("m2") is not None  # twins again: asked again


def test_keep_both_is_kept_in_the_project_for_the_pair_and_forgotten_with_it(pair, monkeypatch):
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
    # m2 renamed in a layout session, whose Discard may name it back: the pair stays until the session is over
    editor = types.SimpleNamespace(editing=True)
    monkeypatch.setattr(pair.dock, "_fm_layout_editor", editor, raising=False)
    renamed = model.changed_module(state.data, "m2", title="Other")
    monkeypatch.setattr(ctrl, "modules", lambda: renamed)  # as the session shows them
    ctrl.twins._refresh()
    assert entries[ENTRY] == '["m1|m2"]'
    editor.editing = False  # Done
    ctrl.twins._refresh()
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
    ctrl.twins.changed()  # the state changed: the note asks again
    settle()
    assert note.text.text() == "Two “Zones” panels at the bottom. Merge them?" and not note.text.property("error")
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


@pytest.mark.parametrize("by", ["menu", "note"])
def test_a_merge_is_a_click_the_panel_kept_takes_the_dock_from_agent(pair, by):
    """Review of 21/12/2026: « Merge with … » of a menu, or the button of a note, is asked by the user: the panel kept
    opens as a click does (``by_user``), it does not wait under AGENT, which has the whole dock."""
    ctrl = pair.ctrl
    sections = pair.dock._fm_sections
    sections.open_section.reset_mock()
    if by == "menu":
        menu = QtWidgets.QMenu()
        ctrl.twins.fill_menu(menu, "m2")
        next(action for action in menu.actions() if action.objectName() == "action_panel_merge_m1").trigger()
    else:
        ctrl.twins.note("m2").buttons["merge"].click()
    settle()
    kept = "module_m2" if by == "menu" else "module_m1"  # the panel whose menu asked; from a note, the older one
    sections.open_section.assert_called_once_with(kept, by_user=True)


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


class _Named(_Layer):
    def name(self):
        return "Places"

    def id(self):
        return "LF"


@pytest.fixture
def filtered(pair, monkeypatch):
    """m2 filters the layer LF; FilterMate takes it off, and puts it back, as the stand-ins of its layers say."""
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    snapshots = importlib.import_module(PKG + ".adapters.qgis.coverage_layers.snapshots")
    layer, refusal = _Named(), []

    def unfilter(module, *_args, **_options):
        layer.held = ""
        return types.SimpleNamespace(error="", reason="")
    monkeypatch.setattr(runner, "unfilter_refusal", lambda module, project=None: refusal[0] if refusal else "")
    monkeypatch.setattr(runner, "snapshot", lambda target: _Snapshot(target.held))
    monkeypatch.setattr(runner, "unfilter", unfilter)
    monkeypatch.setattr(snapshots, "restore_snapshot", lambda target, snapshot: setattr(target, "held", snapshot.held))
    monkeypatch.setattr(pair.project, "mapLayer", lambda key: layer if key == "LF" else None)
    pair.state.data[1]["applied"] = {"LF": {"print": "0123456789abcdef", "conditions": ['"n" > 1']}}
    return types.SimpleNamespace(layer=layer, refusal=refusal, snapshots=snapshots, **vars(pair))


def test_undo_refused_for_now_keeps_its_offer_then_takes_the_merge_back(filtered, monkeypatch):
    ctrl, state, layer = filtered.ctrl, filtered.state, filtered.layer
    ctrl.twins.merge("m1", "m2")
    settle()
    line = lines.shown_line(ctrl.tab("m1"))
    monkeypatch.setattr(ctrl, "working", lambda: True)  # a filtering under way
    line.button.click()
    settle()
    assert line.text() == "Wait for filtering to finish." and line.offers() and not line.button.isHidden()
    monkeypatch.setattr(ctrl, "working", lambda: False)
    filtered.refusal.append("Save or discard layer edits before removing this filter.")  # its layer edited
    line.button.click()
    settle()
    assert line.offers() and len(state.data) == 1 and layer.held == ""
    filtered.refusal.clear()
    line.button.click()
    settle()
    assert not line.offers() and len(state.data) == 2 and layer.held == "filtered"


def test_a_layer_that_cannot_be_put_back_leaves_the_merge_whole_and_says_so(filtered, monkeypatch):
    ctrl, state, layer = filtered.ctrl, filtered.state, filtered.layer
    ctrl.twins.merge("m1", "m2")
    settle()

    def fails(target, snapshot):
        raise RuntimeError("The saved source could not be opened")
    monkeypatch.setattr(filtered.snapshots, "restore_snapshot", fails)
    line = lines.shown_line(ctrl.tab("m1"))
    line.button.click()
    settle()
    assert line.text() == "The filter of “Places” could not be put back." and not line.offers()
    assert [module["id"] for module in state.data] == ["m1"] and layer.held == ""


def test_the_preview_of_exploring_is_taken_off_before_the_layers_are_read(filtered, monkeypatch):
    """Read with the preview, Undo would write it back as a filter of the user."""
    ctrl, layer = filtered.ctrl, filtered.layer
    layer.held = "filtered and previewed"
    monkeypatch.setattr(ctrl, "leave_preview", lambda module_id: setattr(layer, "held", "filtered"))
    ctrl.twins.merge("m1", "m2")
    settle()
    lines.shown_line(ctrl.tab("m1")).button.click()
    settle()
    assert layer.held == "filtered"


def test_a_merge_that_cannot_be_saved_puts_the_filter_back_and_its_step_goes(filtered, monkeypatch):
    ctrl, state, layer = filtered.ctrl, filtered.state, filtered.layer
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    history = importlib.import_module(PKG + ".core.services.cross_filter_service").get_cross_filter_service().history
    step = types.SimpleNamespace(changes=("a change",), effects=(), source_layer_id=model.history_key("m2"))

    def unfilter(module, *_args, **_options):
        layer.held = ""
        history.push(step)  # what runner.record_pass pushes
        return types.SimpleNamespace(error="", reason="")
    monkeypatch.setattr(runner, "unfilter", unfilter)
    monkeypatch.setattr(ctrl, "save", lambda modules, exact=False: (_ for _ in ()).throw(
        model.ModuleError("The custom panels could not be saved in this project.")))
    assert ctrl.twins.merge("m1", "m2") == "The custom panels could not be saved in this project."
    assert layer.held == "filtered" and len(state.data) == 2 and runner.stacks("m2") == ((), ())


def directly(pair):
    """Both panels filter directly, m2 by a bar of its chart; nothing waits. It returns the panels as they are."""
    ctrl, state = pair.ctrl, pair.state
    state.direct = True  # « Filter directly » of the dock: every panel applies by itself, one option for all of them
    modules = model.changed_module(state.data, "m1", auto=True)
    chart = with_row(modules[1], "chart", "t")["rows"][-1]
    chart["applied_pick"] = {"values": ["a"], "named": [], "others": False}  # the bar m2 filtered by
    ctrl.save(modules)  # not read again: a project read keeps only the bars its layers hold
    settle()
    ctrl._auto.clear()  # what waited before the merge: only what the merge brings is told below
    ctrl._auto_timer.stop()
    return json.loads(json.dumps(state.data))


def test_a_panel_kept_that_applies_by_itself_applies_what_came(pair):
    ctrl, state = pair.ctrl, pair.state
    directly(pair)
    ctrl.twins.merge("m1", "m2")
    settle()
    moved = next(row for row in state.data[0]["rows"] if row["kind"] == "chart")
    assert moved["applied_pick"] == {"values": ["a"], "named": [], "others": False}
    # Audit of 21/12/2026: its pass started 400 ms after the merge, stamped the panel and filtered the layers, and
    # « Undo », offered for eight seconds, answered « Nothing to undo: these panels changed since ». It waits for the
    # line: while that one offers Undo, what the merge left is as it left it.
    line = lines.shown_line(ctrl.tab("m1"))
    assert line is not None and line.offers()
    assert "m1" not in ctrl._auto and not ctrl._auto_timer.isActive()
    line.dismiss()  # its eight seconds, or its cross
    settle()
    assert "m1" in ctrl._auto and ctrl._auto_timer.isActive()  # Filter of the panel kept, by itself
    ctrl._auto.clear()
    ctrl._auto_timer.stop()


def test_a_merge_of_panels_that_filter_directly_is_undone_as_any_other(pair):
    ctrl, state = pair.ctrl, pair.state
    before = directly(pair)
    ctrl.twins.merge("m1", "m2")
    settle()
    assert len(state.data) == 1
    lines.shown_line(ctrl.tab("m1")).button.click()
    settle()
    assert state.data == before  # both panels back, as they were
    assert not ctrl._auto and not ctrl._auto_timer.isActive()  # and nothing left for a pass to apply


def test_a_second_merge_into_the_same_panel_keeps_its_pass_for_its_own_line(pair, monkeypatch):
    """Review of 21/12/2026: the line of a second merge takes the place of the first one, which goes. The pass of
    the first merge started then, and Undo of the second one was refused as before the fix."""
    ctrl, state = pair.ctrl, pair.state
    monkeypatch.setattr(ctrl, "_has_to_filter", lambda module: False)  # no layer here to tell what a chart filters
    third = with_row(model.make_module(state.data, "Zones"), "chart", "u")
    third["rows"][-1]["applied_pick"] = {"values": ["b"], "named": [], "others": False}
    ctrl.save(model.with_module(state.data, third))
    settle()
    directly(pair)
    assert ctrl.twins.merge("m1", "m2") == ""
    settle()
    first = lines.shown_line(ctrl.tab("m1"))
    assert ctrl.twins.merge("m1", third["id"]) == ""
    settle()
    second = lines.shown_line(ctrl.tab("m1"))
    assert second is not None and second is not first and second.offers() and len(state.data) == 1
    assert "m1" not in ctrl._auto and not ctrl._auto_timer.isActive()  # still for Undo to take back
    second.dismiss()
    settle()
    assert "m1" in ctrl._auto and ctrl._auto_timer.isActive()
    ctrl._auto.clear()
    ctrl._auto_timer.stop()


def test_a_line_that_goes_while_the_panel_kept_is_edited_leaves_its_pass_to_the_end_of_the_session(pair, monkeypatch):
    """Review of 21/12/2026: no pass starts in the layout session of its panel, and one asked then was dropped. The
    line of a merge outlives the opening of a session: the filter of the panel gone, taken off its layers, was never
    applied again. It waits for the end of the session, as the passes of a split do."""
    ctrl = pair.ctrl
    directly(pair)
    ctrl.twins.merge("m1", "m2")
    settle()
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: True)  # « Edit layout » on the panel kept, meanwhile
    lines.shown_line(ctrl.tab("m1")).dismiss()
    settle()
    assert "m1" not in ctrl._auto and "m1" in ctrl._deferred
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: False)  # Done
    ctrl._resume_auto()
    assert "m1" in ctrl._auto and "m1" not in ctrl._deferred
    ctrl._auto.clear()
    ctrl._auto_timer.stop()


def test_undo_of_a_merge_from_the_menu_keeps_the_twins_apart_again(pair):
    ctrl, state, entries = pair.ctrl, pair.state, pair.entries
    ctrl.twins.note("m1").buttons["keep"].click()
    settle()
    menu = QtWidgets.QMenu()
    ctrl.twins.fill_menu(menu, "m1")
    next(action for action in menu.actions() if action.objectName() == "action_panel_merge_m2").trigger()
    settle()
    assert len(state.data) == 1 and ENTRY not in entries  # m2 gone: its pair with it
    lines.shown_line(ctrl.tab("m1")).button.click()
    settle()
    assert len(state.data) == 2 and entries[ENTRY] == '["m1|m2"]'
    assert ctrl.twins.note("m1") is None and ctrl.twins.note("m2") is None


def test_a_panel_in_the_place_of_exploring_names_filtering_and_hands_it_its_place(pair):
    ctrl, state = pair.ctrl, pair.state
    filtering = importlib.import_module(PKG + ".core.modules.duos").FILTERING
    title = importlib.import_module(PKG + ".ui.layout.section_registry").REGISTRY.get(filtering).title
    modules = state.data
    for name in ("Above", "Above"):
        modules = model.with_module(modules, model.make_module(modules, name, "top"))
    state.data = model.with_duo(modules, "m3", filtering)
    ctrl.reload()
    settle()
    menu = QtWidgets.QMenu()
    ctrl.twins.fill_menu(menu, "m4")
    action = next(action for action in menu.actions() if action.objectName() == "action_panel_merge_m3")
    assert action.text() == f"Merge with “Above” (duo with “{title}”)"
    action.trigger()
    settle()
    assert [module["id"] for module in state.data] == ["m1", "m2", "m4"] and model.explorers(state.data) == ["m4"]
    assert lines.shown_line(ctrl.tab("m4")).text().endswith(f"“Above” now opens with {title}.")


def test_on_the_page_of_the_panels_window_undo_stands_over_the_page(pair, monkeypatch):
    """The page lends the widgets of the panels and hides the panels: a line over the panel would not be seen, nor
    one over the board that lays the page out, which is never shown."""
    ctrl, dock = pair.ctrl, pair.dock
    page = QtWidgets.QWidget()
    board = types.SimpleNamespace(active=True, surface=page)
    monkeypatch.setattr(dock._fm_sections, "in_window", lambda key: key == "module_m1", raising=False)
    monkeypatch.setattr(dock._fm_sections, "_panels_window", types.SimpleNamespace(board=board), raising=False)
    ctrl.twins.merge("m1", "m2")
    settle()
    assert lines.shown_line(page) is not None and lines.shown_line(ctrl.tab("m1")) is None
    lines.dismiss_undo(page)
    page.deleteLater()


def test_a_slot_never_raises(pair, monkeypatch):
    ctrl, state = pair.ctrl, pair.state
    twins = importlib.import_module(PKG + ".core.modules.twins")

    def fails(*_args, **_options):
        raise RuntimeError("a panel unread")
    monkeypatch.setattr(twins, "twins_of", fails)
    monkeypatch.setattr(twins, "proposal", fails)
    menu = QtWidgets.QMenu()
    ctrl.twins.fill_menu(menu, "m1")
    ctrl.twins._merge_asked("m1", "m2")
    ctrl.twins.note("m1").buttons["merge"].click()
    assert menu.actions() == [] and len(state.data) == 2
    assert ctrl.tab("m1")._status.text() == "These panels changed meanwhile: nothing was merged."
