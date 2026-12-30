"""The pencil of a duo edits its two panels in one session (asked on 18/12/2026): the widgets go from one half to the
other, are made taller or of another type from their menu, and what links the panels waits for the session. On a real
duo of the controller of panels; in a real QGIS, tests/qgis_headless/check_duo_edit.py."""
import importlib
import sys
import types

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    BINDING, PKG, QtCore, QtGui, QtWidgets, host, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit
row_shape = importlib.import_module(PKG + ".core.modules.row_shape")  # no Qt in it


def editors():
    """The module of the layout editor, imported under the real Qt (``real_qt``) as the fixture of the editor does: at
    the import of this file, qgis.PyQt is the stub of the tests."""
    return importlib.import_module(PKG + ".ui.controllers.layout_editor")


@pytest.fixture
def duo(layout_editor):  # noqa: F811
    """m2 above, a copy of m1: its stat m2.w1 and its range of the field n, m2.w2; m1 below, in a duo with it."""
    editor, ctrl, state, project, dock, entries = layout_editor
    upper = ctrl.create("Above", source_id="m1", place="top")
    ctrl.set_mate(upper, "m1")
    assert model.duos(state.data) == {upper: "m1"}
    return types.SimpleNamespace(editor=editor, ctrl=ctrl, state=state, dock=dock, upper="module_" + upper,
                                 lower="module_m1", upper_id=upper)


def rows_of(state, module_id):
    return [row["id"] for row in next(module for module in state.data if module["id"] == module_id)["rows"]]


def settle():
    for _ in range(3):
        QtWidgets.QApplication.processEvents()


def actions(menu):
    found = {}
    for action in menu.actions():
        if action.objectName():
            found[action.objectName()] = action
        if action.menu() is not None:
            found.update(actions(action.menu()))
    return found


# --- one session for the two halves -----------------------------------------------------------------------------------

def test_the_pencil_of_either_half_edits_the_duo_and_each_half_says_which_it_is(duo):
    editor, ctrl = duo.editor, duo.ctrl
    assert editor.begin_panel(duo.lower)
    assert editor._duo == (duo.upper, duo.lower) and editor.editing_host == duo.upper  # the bar on the upper one
    assert editor.is_editing(duo.upper) and editor.is_editing(duo.lower) and not editor.is_editing("filtering")
    assert editor._edited_hosts == {duo.upper, duo.lower}
    assert editor.mode_label.toolTip() == "EDIT LAYOUT · Above + Zones"  # its text, when the bar has room
    upper_tag, lower_tag = editor._half_tags["upper"], editor._half_tags["lower"]
    assert upper_tag.parentWidget() is ctrl.tab(duo.upper_id) and lower_tag.parentWidget() is ctrl.tab("m1")
    assert not upper_tag.isHidden() and not lower_tag.isHidden()
    assert upper_tag.text() == "Upper half · what you choose" and lower_tag.text() == "Lower half · what filters"
    assert editor.begin_panel(duo.upper)  # the pencil of the other half: the same session
    assert editor._duo == (duo.upper, duo.lower)
    assert editor.finish()
    assert editor._duo == () and upper_tag.isHidden() and lower_tag.isHidden()


def test_a_session_begun_while_agent_has_the_dock_gives_it_back_before_it_opens_the_panels(duo):
    """Review of 21/12/2026: the sections are opened before the session is editing; under AGENT they waited and the
    session edited a panel nobody saw."""
    calls, sections = [], duo.dock._fm_sections
    sections.agent_has_the_dock = lambda: True
    sections.give_back_dock = lambda: calls.append("back")
    sections.open_section.side_effect = lambda key, **_options: calls.append(key)
    assert duo.editor.begin_panel(duo.lower)
    assert calls[0] == "back" and set(calls[1:]) == {duo.upper, duo.lower}, calls
    assert duo.editor.finish()


def test_a_panel_alone_keeps_its_session_of_one_panel(duo):
    editor, ctrl = duo.editor, duo.ctrl
    alone = "module_" + ctrl.create("Alone", source_id="m1")
    assert editor.begin_panel(alone)
    assert editor._duo == () and editor.editing_host == alone and not editor.is_editing(duo.lower)
    assert all(tag.isHidden() for tag in editor._half_tags.values())
    assert editor.mode_label.toolTip() == "EDIT LAYOUT · Alone"


def test_the_half_in_the_panels_window_holds_the_bar_when_the_other_one_is_in_the_dock(duo):
    editor, dock = duo.editor, duo.dock
    dock._fm_sections.detached = {duo.lower}
    assert editor.begin_panel(duo.upper)
    assert editor.editing_host == duo.lower and editor._duo == (duo.upper, duo.lower)
    assert editor.toolbar.parentWidget() is duo.ctrl.tab("m1")


def test_the_menu_of_the_bar_has_the_commands_of_each_half(duo):
    editor = duo.editor
    assert editor.begin_panel(duo.upper)
    menu = editor.panel_menu()
    halves = [action.menu().objectName() for action in menu.actions() if action.menu() is not None]
    assert halves == ["menu_layout_panel_" + duo.upper, "menu_layout_panel_" + duo.lower]
    assert "action_layout_every_panel" in actions(menu)


# --- a widget goes from one half to the other -------------------------------------------------------------------------

def test_a_widget_dropped_in_the_other_half_is_its_own_and_undo_gives_it_back(duo):
    editor, state = duo.editor, duo.state
    assert editor.begin_panel(duo.upper)
    before = {key: list(names) for key, names in editor.positions().items()}
    assert editor.move_row("m1.w1", duo.upper, 1)
    given = editor._selected
    assert given.startswith(duo.upper_id + ".") and given not in before[duo.upper]
    assert rows_of(state, "m1") == ["m1.w2"] and given in rows_of(state, duo.upper_id)
    assert editor.positions()[duo.upper] == [before[duo.upper][0], given, before[duo.upper][1]]
    assert editor.positions()[duo.lower] == ["m1.w2"]
    editor.undo()
    assert rows_of(state, "m1") == ["m1.w1", "m1.w2"] and given not in rows_of(state, duo.upper_id)
    assert editor.positions()[duo.upper] == before[duo.upper] and editor.positions()[duo.lower] == before[duo.lower]
    editor.redo()
    assert editor.positions()[duo.upper] == [before[duo.upper][0], given, before[duo.upper][1]]
    editor._confirm_discard = lambda: True
    editor.abandon_button.click()
    assert not editor.editing and rows_of(state, "m1") == ["m1.w1", "m1.w2"]
    assert rows_of(state, duo.upper_id) == before[duo.upper]


def test_a_widget_the_other_half_cannot_take_stays_where_it_is_and_says_why(duo, monkeypatch):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    assert editor.begin_panel(duo.upper)
    data = model._copy(state.data)
    assert not editor.move_row("m1.w2", duo.upper, 0)  # the range of n: the panel above filters n already
    text, error = ctrl.tab("m1").status()
    assert error and "“Above” already filters “range” of this layer" in text
    assert state.data == data and not editor.undo_button.isEnabled()
    monkeypatch.setattr(model, "MAX_ROWS", 2)
    assert not editor.move_row("m1.w1", duo.upper, 0)
    assert ctrl.tab("m1").status()[0] == "“Above” is full: a panel holds 2 widgets at most."
    assert state.data == data


def test_the_session_of_a_duo_moves_its_widgets_between_its_halves_only(duo):
    editor = duo.editor
    assert editor.begin_panel(duo.upper)
    assert editor.destinations("m1.w1") == [duo.upper]
    assert not editor.move_row("m1.w1", "filtering", 0) and not editor.move_row("filtering.buffer", duo.lower, 0)
    editor._drag_row = "m1.w1"
    assert editor.can_drop_row(duo.dock, "m1.w1", duo.upper) and not editor.can_drop_row(duo.dock, "m1.w1", "exporting")


def test_move_down_past_the_upper_half_goes_to_the_top_of_the_lower_one_and_back(duo):
    editor, state = duo.editor, duo.state
    assert editor.begin_panel(duo.upper)
    first, second = editor.positions()[duo.upper]
    assert editor._step_target(first, -1) is None  # nothing above the first one of the panel above
    assert editor.handle_widget_command("down", first)
    assert editor.positions()[duo.upper] == [second, first]
    assert editor.handle_widget_command("down", first)  # the last one above: the first place below
    below = editor.positions()[duo.lower]
    assert below[0] == editor._selected and below[0].startswith("m1.") and below[1:] == ["m1.w1", "m1.w2"]
    assert editor.handle_widget_command("up", below[0])  # and back, at the end of the panel above
    assert editor.positions()[duo.upper][0] == second and len(editor.positions()[duo.upper]) == 2
    assert rows_of(state, "m1") == ["m1.w1", "m1.w2"]


def test_alt_and_the_arrows_move_a_widget_across_the_halves(duo):
    editor = duo.editor
    assert editor.begin_panel(duo.upper)
    first, second = editor.positions()[duo.upper]
    alt = QtCore.Qt.KeyboardModifier.AltModifier
    down = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Down, alt)
    assert editor._row_key(first, down, True)  # m2.w1, the stat
    assert editor._row_key(first, down, True)
    assert editor.positions()[duo.lower][0] == editor._selected and editor._selected.startswith("m1.")


def test_the_menu_of_a_widget_passes_it_to_the_other_half(duo):
    editor = duo.editor
    assert editor.begin_panel(duo.upper)
    menu = QtWidgets.QMenu()
    editor._add_half_move(menu, "m1.w1")
    found = actions(menu)
    assert list(found) == ["action_layout_row_to_upper"] and found["action_layout_row_to_upper"].text() == \
        "Move to the upper panel"
    found["action_layout_row_to_upper"].trigger()
    assert editor.positions()[duo.upper][-1] == editor._selected and editor.positions()[duo.lower] == ["m1.w2"]
    menu = QtWidgets.QMenu()
    editor.add_shape_commands(menu, editor._selected, later=True)  # the menu « ⋯ » of the widget: once closed
    found = actions(menu)
    assert found["action_layout_row_to_lower"].text() == "Move to the lower panel"
    found["action_layout_row_to_lower"].trigger()
    assert editor.positions()[duo.lower] == ["m1.w2"]  # not yet
    settle()
    assert editor.positions()[duo.lower][0] == editor._selected and len(editor.positions()[duo.lower]) == 2


# --- the height of a widget -------------------------------------------------------------------------------------------

def test_a_height_given_in_a_session_is_kept_in_the_project_read_again_and_undone(duo):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    assert editor.begin_panel(duo.lower)
    control = ctrl.tab("m1").control("m1.w2")
    assert control._grown == 0
    assert editor.size_row("m1.w2", steps=1)
    assert model.find_row(state.data, "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP
    assert model.find_row(ctrl.modules(), "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP  # read again from it
    assert ctrl.tab("m1").control("m1.w2") is control and control._grown == row_shape.HEIGHT_STEP  # not rebuilt
    assert editor.size_row("m1.w2", size=10_000)
    assert model.find_row(state.data, "m1.w2")[1]["height"] == row_shape.MOST_HEIGHT
    assert not editor.size_row("m1.w2", steps=1)  # at its limit
    menu = QtWidgets.QMenu()
    editor.add_shape_commands(menu, "m1.w2")
    found = actions(menu)
    assert not found["action_layout_row_taller"].isEnabled() and found["action_layout_row_shorter"].isEnabled()
    assert menu.findChild(QtWidgets.QMenu, "menu_layout_row_type") is None  # no layer of QGIS here: no other type
    editor.undo()
    editor.undo()
    assert "height" not in model.find_row(state.data, "m1.w2")[1] and control._grown == 0
    assert not editor.size_row("m1.w1", steps=1)  # a count has no height to give
    assert editor.finish()
    assert not editor.size_row("m1.w2", steps=1)  # out of a session


def test_the_foot_of_a_widget_that_grows_sets_its_height_while_it_is_edited(duo):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    tab = ctrl.tab("m1")
    grip, other = tab._grips["m1.w2"], tab._grips["m1.w1"]
    assert grip.isHidden()
    assert editor.begin_panel(duo.lower)
    assert not grip.isHidden() and other.isHidden()  # a count has none
    assert grip.toolTip() == "Height of the widget: drag, or arrows"
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    assert tab.control("m1.w2")._grown == row_shape.HEIGHT_STEP  # shown at once, kept once the arrows rest
    assert "height" not in model.find_row(state.data, "m1.w2")[1] and tab._step_timer.isActive()
    tab._steps_rest()
    assert model.find_row(state.data, "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP
    grip.dragged.emit(30)  # pulled: shown taller at once, kept once let go
    assert tab.control("m1.w2")._grown == row_shape.HEIGHT_STEP + 30
    assert model.find_row(state.data, "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP
    grip.dropped.emit(30)
    assert model.find_row(state.data, "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP + 30
    grip.dragged.emit(-500)
    assert tab.control("m1.w2")._grown == 0
    grip.dragged.emit(0)  # Escape: as it was
    assert tab.control("m1.w2")._grown == row_shape.HEIGHT_STEP + 30
    assert tab.control("m1.w2").isHidden()  # its settings stand in its place during the session
    QTest.mousePress(grip, QtCore.Qt.MouseButton.LeftButton)
    assert tab.control("m1.w2").isHidden()  # pressed: nothing comes in above it, under the pointer
    QTest.mouseRelease(grip, QtCore.Qt.MouseButton.LeftButton)
    assert not tab.control("m1.w2").isHidden()  # let go: the widget shows at the height it is given
    assert editor.finish()
    assert tab._grips["m1.w2"].isHidden() and not tab.control("m1.w2").isHidden()


def test_a_height_the_session_cannot_keep_shows_the_widget_as_it_was(duo):
    tab = duo.ctrl.tab("m1")
    tab._grips["m1.w2"].dragged.emit(80)  # not edited: nothing kept, the widget shows its height again
    tab._grips["m1.w2"].dropped.emit(80)
    assert tab.control("m1.w2")._grown == 0 and "height" not in model.find_row(duo.state.data, "m1.w2")[1]


# --- the type of a widget ---------------------------------------------------------------------------------------------

def test_the_type_of_a_widget_changes_from_its_menu(duo, monkeypatch):
    editor, ctrl = duo.editor, duo.ctrl
    asked = []
    monkeypatch.setattr(editors().LayoutEditor, "_numeric", staticmethod(lambda row: row.get("field") == "n"))
    monkeypatch.setattr(ctrl, "save_widget", lambda module_id, described, row_id="": asked.append(
        (module_id, described, row_id)))
    assert editor.begin_panel(duo.lower)
    menu = QtWidgets.QMenu()
    editor.add_shape_commands(menu, "m1.w2")
    types_menu = menu.findChild(QtWidgets.QMenu, "menu_layout_row_type")
    assert types_menu.title() == "Change to"
    choices = {action.objectName()[len("action_layout_row_type_"):]: action for action in types_menu.actions()}
    assert list(choices) == ["bars", "values", "pick", "histogram", "range"]
    assert [choices[name].text() for name in choices] == [
        "Horizontal bars", "Values", "Choice in a list", "Histogram", "Numeric range"]
    assert choices["range"].isChecked() and not choices["range"].isEnabled()
    choices["histogram"].trigger()
    assert asked == [("m1", dict(layer="L", field="n", title="range", kind="chart", shape="histogram"), "m1.w2")]
    menu = QtWidgets.QMenu()
    editor.add_shape_commands(menu, "m1.w1")  # a count of features: no field, no height
    assert not menu.actions()


def test_a_type_the_project_refuses_is_said_at_the_foot_of_the_panel(duo, monkeypatch):
    editor, ctrl = duo.editor, duo.ctrl
    monkeypatch.setattr(editors().LayoutEditor, "_numeric", staticmethod(lambda row: True))

    def refuse(*_args):
        raise model.ModuleError("No.")
    monkeypatch.setattr(ctrl, "save_widget", refuse)
    assert editor.begin_panel(duo.lower)
    assert not editor.retype_row("m1.w2", "values")
    assert ctrl.tab("m1").status() == ("No.", True)
    assert not editor.retype_row("m1.w2", "range")  # its own type
    assert not editor.retype_row("m1.w2", "columns")  # none the menu offers


def with_values(ctrl, field, title):
    """m1 given a list of values of ``field``: a widget that filters it."""
    module = next(module for module in ctrl.modules() if module["id"] == "m1")
    row = model.kinds.get("values").make(dict(id=model.new_row_id(module), kind="values", layer_id="L", field=field,
                                              title=title), values=[1, 2])
    ctrl.save(model.with_row(ctrl.modules(), "m1", row))
    return row["id"]


def layer_found(monkeypatch, layer_id="L", low=1, high=5):
    """The layer the store finds for every row: its id, and the least and the greatest value of its field."""
    store = importlib.import_module(PKG + ".adapters.modules.store")
    fields = types.SimpleNamespace(lookupField=lambda _name: 0)
    layer = types.SimpleNamespace(id=lambda: layer_id, fields=lambda: fields, minimumValue=lambda _index: low,
                                  maximumValue=lambda _index: high)
    monkeypatch.setattr(store, "layer_of", lambda _row, project=None: layer)


def test_a_type_another_widget_of_the_panel_filters_is_grey_and_said(duo, monkeypatch):
    editor, ctrl = duo.editor, duo.ctrl
    monkeypatch.setattr(editors().LayoutEditor, "_numeric", staticmethod(lambda row: True))
    asked = []
    monkeypatch.setattr(ctrl, "save_widget", lambda *args: asked.append(args))
    layer_found(monkeypatch)
    with_values(ctrl, "n", "Kinds")  # m1.w2 is the range of n: the list filters n too
    assert editor.begin_panel(duo.lower)
    menu = QtWidgets.QMenu()
    editor.add_shape_commands(menu, "m1.w2")
    found = actions(menu)
    words = "Another widget of this panel filters “n” already."
    for name in ("values", "pick"):
        assert not found["action_layout_row_type_" + name].isEnabled()
        assert found["action_layout_row_type_" + name].toolTip() == words
    assert found["action_layout_row_type_histogram"].isEnabled() and found["action_layout_row_type_bars"].isEnabled()
    assert not editor.retype_row("m1.w2", "values") and asked == []
    assert ctrl.tab("m1").status() == (words, True)


def test_a_range_without_two_numbers_and_what_the_factory_refuses_are_said_in_words(duo, monkeypatch):
    editor, ctrl = duo.editor, duo.ctrl
    monkeypatch.setattr(editors().LayoutEditor, "_numeric", staticmethod(lambda row: True))
    row_id = with_values(ctrl, "v", "Kinds")
    assert editor.begin_panel(duo.lower)
    layer_found(monkeypatch, low=None, high=None)
    assert not editor.retype_row(row_id, "range")
    assert ctrl.tab("m1").status() == ("“v” has no numbers to choose from: a range needs them.", True)
    layer_found(monkeypatch, low=3, high=3)
    assert not editor.retype_row(row_id, "range")
    assert ctrl.tab("m1").status() == ("Every feature has the same “v”: a range would have nothing to choose.", True)
    errors = importlib.import_module(PKG + ".core.modules.errors")

    def refuse(*_args):
        raise errors.WidgetError("A row of this panel already filters 'v' of this layer.")
    monkeypatch.setattr(ctrl, "save_widget", refuse)
    layer_found(monkeypatch)
    assert not editor.retype_row(row_id, "histogram")
    assert ctrl.tab("m1").status() == ("“Kinds” cannot become “Histogram” here.", True)


def test_a_new_type_reads_the_layer_found_by_its_name_and_is_named_after_it(duo, monkeypatch):
    editor, ctrl = duo.editor, duo.ctrl
    monkeypatch.setattr(editors().LayoutEditor, "_numeric", staticmethod(lambda row: True))
    asked = []
    monkeypatch.setattr(ctrl, "save_widget", lambda module_id, described, row_id="": asked.append(described))
    row_id = with_values(ctrl, "v", "Values")  # named after its type, by the editor of widgets
    layer_found(monkeypatch, layer_id="L2")  # its id is stale: the layer has another one now
    assert editor.begin_panel(duo.lower)
    assert editor.retype_row(row_id, "bars")
    assert asked[-1]["layer"] == "L2" and asked[-1]["title"] == "Horizontal bars"


# --- what links the panels waits for the session ----------------------------------------------------------------------

def test_the_chain_is_told_when_a_session_begins_and_ends(duo, monkeypatch):
    editor = duo.editor
    told = []
    monkeypatch.setattr(duo.dock._fm_sections, "view", types.SimpleNamespace(
        editing_changed=lambda: told.append(editor.editing)), raising=False)
    assert editor.begin_panel(duo.upper)
    assert told and told[-1] is True
    editor.finish()
    assert told[-1] is False


def test_parting_the_duo_ends_its_session_and_keeps_what_was_done(duo):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    assert editor.begin_panel(duo.upper)
    assert editor.size_row("m1.w2", steps=1)
    ctrl.set_mate(duo.upper_id, "")
    assert not editor.editing and model.duos(state.data) == {}
    assert model.find_row(state.data, "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP


def test_a_half_moved_to_the_other_stack_ends_the_session_first(duo):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    assert editor.begin_panel(duo.upper)
    assert editor.size_row("m1.w2", steps=1)
    ctrl.move(duo.upper_id, "bottom")
    assert not editor.editing and model.duos(state.data) == {}
    assert model.find_row(state.data, "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP


def test_linking_other_panels_leaves_the_session_alone(duo):
    editor, ctrl = duo.editor, duo.ctrl
    third = ctrl.create("Third", source_id="m1", place="top")
    alone = "module_" + ctrl.create("Alone", source_id="m1")
    assert editor.begin_panel(duo.upper)
    ctrl.set_mate(third, "filtering")
    assert editor.editing and editor._duo == (duo.upper, duo.lower)
    ctrl.set_mate(duo.upper_id, "m1")  # the same mate again: nothing changes, the session goes on
    assert editor.editing and editor._duo == (duo.upper, duo.lower)
    assert editor.begin_panel(alone)
    ctrl.set_mate(third, alone[len("module_"):])  # the session of one panel: the link is no part of it
    assert editor.editing and editor.editing_host == alone


# --- the pencil of the panels window ----------------------------------------------------------------------------------

def test_the_pencil_of_a_column_of_the_panels_window_opens_the_session_of_its_duo(duo):
    editor, dock = duo.editor, duo.dock
    editor_module = editors()
    holder = QtWidgets.QWidget()
    assert editor_module.window_pencil(dock, "agent", holder) is None
    below = editor_module.window_pencil(dock, duo.lower, holder)
    above = editor_module.window_pencil(dock, duo.upper, holder)
    alone = editor_module.window_pencil(dock, "filtering", holder)
    assert below.objectName() == editor_module.WINDOW_PENCIL and below.toolTip() == "Edit panel layout (Ctrl+Shift+E)"
    assert not below.isChecked()
    below.click()
    assert editor.editing and editor._duo == (duo.upper, duo.lower)
    assert below.isChecked() and above.isChecked() and not alone.isChecked()
    below.click()  # shows the way out, as the pencil of the dock
    assert editor.editing and below.isChecked()
    assert editor.finish()
    assert not below.isChecked() and not above.isChecked()
    alone.click()
    assert editor.editing_host == "filtering" and alone.isChecked() and not below.isChecked()
    editor.finish()
    holder.deleteLater()


def test_a_pencil_made_before_the_editor_follows_and_one_of_a_duo_undone_lets_go(duo):
    editor, dock, ctrl = duo.editor, duo.dock, duo.ctrl
    editor_module = editors()
    holder = QtWidgets.QWidget()
    dock._fm_layout_editor = None
    below = editor_module.window_pencil(dock, duo.lower, holder)  # the window restored before the layout editor
    dock._fm_layout_editor = editor
    assert editor.begin_panel(duo.upper)
    assert below.isChecked()
    ctrl.save(model.with_duo(ctrl.modules(), duo.upper_id, ""))  # as an agent parts them (modules_tools.set_module)
    assert editor.editing and editor.edited_duo() == () and not below.isChecked()
    editor.finish()
    holder.deleteLater()


def test_discard_gives_back_the_link_an_agent_undid_during_the_session(duo):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    assert editor.begin_panel(duo.upper)
    ctrl.save(model.with_duo(ctrl.modules(), duo.upper_id, ""))
    assert model.duos(state.data) == {} and editor.editing
    assert editor.abandon()
    assert not editor.editing and model.duos(state.data) == {duo.upper_id: "m1"}


def test_undo_and_redo_after_an_agent_undid_the_link_leave_it_undone(duo):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    assert editor.begin_panel(duo.upper)
    assert editor.size_row("m1.w2", steps=1)
    steps = len(editor.history.undo_stack)
    ctrl.save(model.with_duo(ctrl.modules(), duo.upper_id, ""))  # as an agent parts them
    assert len(editor.history.undo_stack) == steps  # no step of the session: Undo would join them, the session alone
    assert editor._duo == () and not editor.is_editing(duo.lower)
    editor.undo()  # the height goes, the link stays undone, as the session edits it
    assert model.duos(state.data) == {} and "height" not in model.find_row(state.data, "m1.w2")[1]
    editor.redo()
    assert model.duos(state.data) == {} and model.find_row(state.data, "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP
    assert editor.abandon()  # Discard puts back the start of the session, the link with it
    assert model.duos(state.data) == {duo.upper_id: "m1"} and "height" not in model.find_row(state.data, "m1.w2")[1]


def test_deleting_a_half_ends_the_session_of_the_duo_and_says_what_is_kept(duo, monkeypatch):
    editor, ctrl = duo.editor, duo.ctrl
    said = []
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_success", lambda text, *args: said.append(text))
    assert editor.begin_panel(duo.upper)
    assert editor.size_row("m1.w2", steps=1)
    ctrl.delete(duo.upper_id)
    assert not editor.editing and said == ["Editing of Zones ended: its changes are kept."]  # not the panel gone
    assert model.find_row(ctrl.modules(), "m1.w2")[1]["height"] == row_shape.HEIGHT_STEP


def test_arrows_held_down_make_one_step_and_read_nothing_again(duo, monkeypatch):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    tab = ctrl.tab("m1")
    grip = tab._grips["m1.w2"]
    assert grip.focusPolicy() == QtCore.Qt.FocusPolicy.ClickFocus  # not in the order of Tab
    assert editor.begin_panel(duo.lower)
    read = []
    monkeypatch.setattr(ctrl._driver, "refresh", lambda key, *args, **kwargs: read.append(key))
    steps = len(editor.history.undo_stack)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    for _ in range(3):
        QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    assert tab.control("m1.w2")._grown == 3 * row_shape.HEIGHT_STEP
    tab._steps_rest()
    assert model.find_row(state.data, "m1.w2")[1]["height"] == 3 * row_shape.HEIGHT_STEP
    assert len(editor.history.undo_stack) == steps + 1 and "module_m1" not in read
    QTest.mousePress(grip, QtCore.Qt.MouseButton.LeftButton)
    grip.dragged.emit(40)
    assert tab.control("m1.w2")._grown == 4 * row_shape.HEIGHT_STEP
    # hidden while it is pulled: the widget shows its own height again (the event itself, as Qt sends it to a grip on
    # screen; hide() sends none to a widget never shown, as the dock of this test)
    QtWidgets.QApplication.sendEvent(grip, QtGui.QHideEvent())
    assert tab.control("m1.w2")._grown == 3 * row_shape.HEIGHT_STEP and not grip.pulling()
    editor.finish()


@pytest.mark.parametrize("end", ["done", "escape"])
def test_arrows_that_wait_are_kept_by_the_end_of_the_session(duo, end):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    tab = ctrl.tab("m1")
    grip = tab._grips["m1.w2"]
    assert editor.begin_panel(duo.lower)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    if end == "done":
        editor.finish()  # within the rest of the arrows
    else:
        QTest.keyClick(grip, QtCore.Qt.Key.Key_Escape)  # not the grip's, out of a pull: the panel ends the session
    assert not editor.editing and not tab._step_timer.isActive()
    assert model.find_row(state.data, "m1.w2")[1]["height"] == 2 * row_shape.HEIGHT_STEP
    assert tab.control("m1.w2")._grown == 2 * row_shape.HEIGHT_STEP


def test_arrows_that_wait_come_before_undo_redo_and_discard(duo):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    tab = ctrl.tab("m1")
    grip = tab._grips["m1.w2"]
    QTest = importlib.import_module(BINDING + ".QtTest").QTest

    def height():
        return model.find_row(state.data, "m1.w2")[1].get("height")
    assert editor.begin_panel(duo.lower)
    assert editor.size_row("m1.w2", steps=1)
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    editor.undo()  # the arrow first, then Undo takes it back
    assert height() == row_shape.HEIGHT_STEP and len(editor.history.redo_stack) == 1
    tab._steps_rest()  # the timer, had it been left: nothing waits
    assert height() == row_shape.HEIGHT_STEP and len(editor.history.redo_stack) == 1
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Up)
    editor.redo()  # the arrow is a step after which there is nothing to redo
    assert height() is None and not editor.history.redo_stack
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    assert editor.abandon()
    assert height() is None and tab.control("m1.w2")._grown == 0 and not tab._step_timer.isActive()


def test_discard_forgets_the_arrows_that_wait_and_asks_nothing_for_them(duo, monkeypatch):
    """Second review: a step that waits is no change of the session to ask about; Discard drops it."""
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    tab = ctrl.tab("m1")
    grip = tab._grips["m1.w2"]
    asked = []
    monkeypatch.setattr(editor, "_confirm_discard", lambda: asked.append(True) or True)
    assert editor.begin_panel(duo.lower)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    assert tab.control("m1.w2")._grown == row_shape.HEIGHT_STEP  # shown at once
    assert editor.abandon(confirm=True)
    assert not asked and not editor.editing and not tab._step_timer.isActive() and not tab._stepped
    assert model.find_row(state.data, "m1.w2")[1].get("height") is None and tab.control("m1.w2")._grown == 0


def test_the_arrows_that_wait_say_nothing_of_the_settings_before_done(duo, monkeypatch):
    """Second review: Done said « Incomplete widget settings were not saved. » twice, Undo once where it said
    nothing: the steps kept first flush the settings without a word."""
    editor, ctrl = duo.editor, duo.ctrl
    tab = ctrl.tab("m1")
    grip = tab._grips["m1.w2"]
    flushed = []
    flush = ctrl._inline.flush
    monkeypatch.setattr(ctrl._inline, "flush", lambda *args, **kwargs: flushed.append(kwargs.get("say", False))
                        or flush(*args, **kwargs))
    assert editor.begin_panel(duo.lower)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    editor.undo()
    assert flushed and not any(flushed)  # Undo: never said, as before the steps waited
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    flushed.clear()
    editor.finish()
    assert flushed.count(True) == 1  # Done says it once, after the step


def test_a_session_ended_otherwise_forgets_the_arrows_that_wait(duo):
    """Second review: the panel gone or another project ended the session while the timer of the arrows went on."""
    editor, ctrl = duo.editor, duo.ctrl
    tab = ctrl.tab("m1")
    grip = tab._grips["m1.w2"]
    assert editor.begin_panel(duo.lower)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Down)
    assert tab._step_timer.isActive()
    editor._end_session("panel_removed")
    assert not tab._step_timer.isActive() and not tab._stepped and tab.control("m1.w2")._grown == 0


def test_deleting_the_only_half_that_changed_names_no_other(duo):
    """Second review: « Editing of Zones ended: its changes are kept » when only the half deleted had changed."""
    editor = duo.editor
    assert editor.begin_panel(duo.lower)
    assert editor.size_row("m1.w2", steps=1)  # a change of the lower half alone
    assert editor.changed() and not editor.changed(but=duo.lower) and editor.changed(but=duo.upper)
    editor.finish()


def test_a_grip_held_while_its_row_is_drawn_again_lets_go_quietly(duo, monkeypatch):
    editor, ctrl, dock = duo.editor, duo.ctrl, duo.dock
    caught = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: caught.append(exc[1]))
    tab = ctrl.tab("m1")
    assert editor.begin_panel(duo.lower)
    dock.resize(600, 900)
    dock.show()
    settle()
    grip = tab._grips["m1.w2"]
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.mousePress(grip, QtCore.Qt.MouseButton.LeftButton)
    assert grip.pulling()
    row = model.find_row(ctrl.modules(), "m1.w2")[1]
    ctrl.save(model.replaced_row(ctrl.modules(), dict(row, title="Other name")))  # as an agent renames it meanwhile
    settle()
    dock.hide()
    editor.finish()
    assert not caught  # the grip hidden with its row gave nothing back to a row gone (a KeyError reached QGIS)

def test_a_panel_gone_is_refused_in_words(duo):
    editor, ctrl = duo.editor, duo.ctrl
    with pytest.raises(model.ModuleError, match="This panel no longer exists."):
        ctrl.move("gone", "top")
    assert editor.begin_panel(duo.upper)
    assert editor._give_to_mate("m1.w2", "module_gone", 0) is False
    editor.finish()


@pytest.mark.parametrize("cause, words", [
    ("incomplete", "Complete or put back the settings of this widget first: it stays in its panel."),
    ("not written", "The settings of this widget could not be saved in this project: it stays in its panel."),
])
def test_a_widget_whose_settings_were_not_kept_stays_in_its_half_and_says_why_once(duo, monkeypatch, cause, words):
    editor, ctrl, state = duo.editor, duo.ctrl, duo.state
    warned = []
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_warning", lambda text, *args: warned.append(text))
    monkeypatch.setattr(feedback, "show_warning_with_action", lambda text, *args: warned.append(text))
    assert editor.begin_panel(duo.lower)
    with monkeypatch.context() as patched:  # the form of the widget is gone before the controller closes its forms
        patched.setattr(ctrl._inline, "commit", lambda form, *args, **kwargs: False)  # not kept
        patched.setitem(ctrl._inline.forms, "m1.w2", types.SimpleNamespace(_dirty=True))
        if cause == "not written":  # valid settings the project refused: they wait for Retry
            patched.setitem(ctrl._inline._pending, ("m1", "m1.w2"), {})
        assert not editor.move_row("m1.w2", duo.upper, 0)
    assert "m1.w2" in rows_of(state, "m1")
    assert ctrl.tab("m1").status() == (words, True) and warned == []  # one message, by the widget
    editor.finish()


def test_the_menus_of_the_two_halves_have_names_of_their_own(duo):
    editor = duo.editor
    assert editor.begin_panel(duo.upper)
    menu = editor.panel_menu()
    for name in ("mates", "icon"):
        assert menu.findChild(QtWidgets.QMenu, "menu_layout_panel_" + name) is None
        assert menu.findChild(QtWidgets.QMenu, "menu_layout_panel_" + name + "_top") is not None
        assert menu.findChild(QtWidgets.QMenu, "menu_layout_panel_" + name + "_bottom") is not None
    menu.deleteLater()
    editor.finish()
