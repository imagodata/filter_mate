"""A panel's settings are edited in its rows, within the existing layout session."""
import importlib
import sys
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import BINDING, PKG, QtCore, QtWidgets, host, layout_editor, real_qt  # noqa: F401 - fixtures
from .test_widget_edit_lock_qt import FieldList, widget_dialogs  # noqa: F401 - fixture

pytestmark = pytest.mark.unit


@pytest.fixture
def inline_panel(layout_editor, widget_dialogs, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    layers = widget_dialogs.QgsProject.instance().mapLayers()
    for layer in layers.values():
        layer._fields = FieldList(layer._fields)
        layer.minimumValue = lambda index: 0
        layer.maximumValue = lambda index: 10
        layer.uniqueValues = lambda index, limit: {"A", "B"}
    monkeypatch.setattr(project, "mapLayers", lambda: layers)
    monkeypatch.setattr(project, "mapLayer", lambda key: layers.get(key))
    monkeypatch.setattr(widget_dialogs.store, "layer_of", lambda row, project=None: layers.get(row.get("layer_id")))
    rows = importlib.import_module(PKG + ".adapters.modules.rows")
    monkeypatch.setattr(rows, "layer_of", lambda row, project=None: layers.get(row.get("layer_id")))
    monkeypatch.setitem(sys.modules, PKG + ".adapters.qgis.source_capability_probe",
                        types.SimpleNamespace(capability_for_layer=lambda layer: None))
    for row in state.data[0]["rows"]:
        row.update(layer_id="Zones", layer_name="Zones")
    state.data[0]["rows"][1]["field"] = "depth"
    ctrl._sync(ctrl.modules())
    dock.current_layer = layers["Zones"]
    yield editor, ctrl, state, project, dock, entries, widget_dialogs


def forms(panel):
    return panel.findChildren(QtWidgets.QDialog, "dialog_module_widget_editor")


def test_editing_shows_every_widget_form_in_place_without_a_window(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert not forms(ctrl.tab("m1"))
    assert editor.begin_panel("module_m1")

    embedded = forms(ctrl.tab("m1"))
    assert len(embedded) == 2
    assert all(not form.isWindow() and form.buttons.isHidden() for form in embedded)
    assert all(form.isEnabled() for form in embedded)
    assert ctrl.tab("m1").control("m1.w1").isHidden()
    assert not dock.findChildren(QtWidgets.QDialog, "dialog_module_widget_editor", QtCore.Qt.FindChildOption.FindDirectChildrenOnly)


def test_a_valid_edit_keeps_its_form_and_joins_the_session_history(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w1")
    form.title.setText("Buildings")
    ctrl._inline.flush()

    assert ctrl.modules()[0]["rows"][0]["title"] == "Buildings"
    assert ctrl._inline.form("m1.w1") is form
    assert editor.history.undo_stack
    editor.undo()
    assert ctrl.modules()[0]["rows"][0]["title"] == "stat"
    assert ctrl._inline.form("m1.w1").title.text() == "stat"
    editor.redo()
    assert ctrl._inline.form("m1.w1").title.text() == "Buildings"


def test_done_flushes_the_last_typed_setting_and_closes_the_forms(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w1")
    form.title.setText("Last keystroke")
    editor.finish()

    assert not editor.editing
    assert ctrl.modules()[0]["rows"][0]["title"] == "Last keystroke"
    assert not ctrl._inline.forms
    assert not ctrl.tab("m1").control("m1.w1").isHidden()


def test_discard_cancels_pending_edits_and_restores_committed_settings(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    before = ctrl.modules()
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w1")
    form.title.setText("Committed")
    ctrl._inline.flush()
    form.title.setText("Still typing")
    assert editor.abandon()

    assert ctrl.modules() == before and not ctrl._inline.forms
    assert not form._apply_timer.isActive()


def test_a_custom_row_moved_into_filtering_has_its_form_there(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin() and editor.move_row("m1.w1", "filtering", 0) and editor.finish()
    assert editor.begin_panel("filtering")

    form = ctrl._inline.form("m1.w1")
    assert form is not None and form.parentWidget() is editor.rows["m1.w1"].holder
    assert form.isEnabled() and not form.isWindow()
    assert ctrl._inline.form("m1.w2") is None


def test_add_widget_uses_the_current_layer_and_stays_inside_the_panel(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    ctrl.tab("m1").add_widget.click()
    draft = ctrl._inline.draft("m1")

    assert draft is not None and not draft.isWindow()
    assert draft.layer.currentData() == "Zones"
    # range, values, spatial, stat, summary, chart, those of the mockup (pick, period, record, results), the values
    # of a zone, a section, the object clicked in a photo and the objects like it
    assert [draft.kind.itemData(row) for row in range(draft.kind.count())].count("pick") == 1
    assert draft.kind.count() == 14
    assert ctrl.tab("m1").isAncestorOf(draft)


def test_a_new_valid_widget_keeps_the_form_that_was_being_typed_in(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    draft = ctrl.edit_widget("m1", kind="values")
    draft.title.setText("Categories")
    ctrl._inline.flush()

    row = ctrl.modules()[0]["rows"][-1]
    assert row["kind"] == "values" and row["field"] == "label" and row["title"] == "Categories"
    assert ctrl._inline.form(row["id"]) is draft and ctrl._inline.draft("m1") is None
    assert draft.parentWidget() is editor.rows[row["id"]].holder
    assert set(row["values"]) == {"A", "B"}


def test_naming_a_widget_preserves_its_choice_without_rereading_its_domain(inline_panel, monkeypatch):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    state.data[0]["rows"][1].update(low=2, high=8)
    ctrl._sync(ctrl.modules())
    assert editor.begin_panel("module_m1")
    rows = importlib.import_module(PKG + ".adapters.modules.rows")

    def no_read(*args, **kwargs):
        raise AssertionError("Naming a widget must not reread its layer")
    monkeypatch.setattr(rows, "create_row", no_read)
    form = ctrl._inline.form("m1.w2")
    form.title.setText("Depth")
    form.show_title.setChecked(True)
    editor.finish()

    row = ctrl.modules()[0]["rows"][1]
    assert (row["low"], row["high"], row["title"], row["show_title"]) == (2, 8, "Depth", True)


def test_done_explains_incomplete_settings_and_keeps_the_saved_widget(inline_panel, monkeypatch):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    before = ctrl.modules()
    said = []
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_warning", lambda words, *args: said.append(words))
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w1")
    form.layer.setCurrentIndex(0)
    form.title.setText("Not valid yet")
    editor.finish()

    assert not editor.editing and ctrl.modules() == before
    assert said == ["Incomplete widget settings were not saved."]
    assert not form._apply_timer.isActive()


def test_undo_flushes_an_edit_even_before_its_debounce_fires(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    ctrl._inline.form("m1.w1").title.setText("Still typing")
    editor.undo()
    assert ctrl.modules()[0]["rows"][0]["title"] == "stat"
    editor.redo()
    assert ctrl.modules()[0]["rows"][0]["title"] == "Still typing"


def test_an_editor_removed_with_its_row_cannot_write_from_a_late_callback(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w1")
    form.title.setText("Pending")
    ctrl.widget_command(ctrl._generation, ctrl.tab("m1"), "remove", "m1.w1")
    writes = state.writes
    form.submitted.emit()
    assert state.writes == writes and [row["id"] for row in ctrl.modules()[0]["rows"]] == ["m1.w2"]


def test_a_project_reload_discards_pending_forms_and_ignores_their_callbacks(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w1")
    form.title.setText("From the old project")
    project.readProject.emit()
    writes = state.writes
    form.submitted.emit()
    assert state.writes == writes and ctrl.modules()[0]["rows"][0]["title"] == "stat"
    assert not ctrl._inline.forms and not editor.editing


def test_widget_metadata_is_edited_from_its_header_and_is_undoable(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    menu = ctrl._inline.menu("m1.w1")
    menu.findChild(QtWidgets.QLineEdit, "lineEdit_module_widget_title").setText("Count")
    menu.close()
    assert ctrl.modules()[0]["rows"][0]["title"] == "Count"
    editor.undo()
    assert ctrl.modules()[0]["rows"][0]["title"] == "stat"


def test_an_edited_panel_shows_one_form_at_a_time(inline_panel, monkeypatch):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    tab = ctrl.tab("m1")
    count, span = ctrl._inline.form("m1.w1"), ctrl._inline.form("m1.w2")
    holder = tab._views["m1.w2"][3]  # the view shown: one built before may wait to be deleted, with the same names
    line = holder.findChild(QtWidgets.QLabel, "label_module_row_settings_m1_w2")
    fold = holder.findChild(QtWidgets.QPushButton, "toolButton_module_row_fold_m1_w2")
    # Two widgets: no form to scroll, a line of its settings under the name of each.
    assert count.isHidden() and span.isHidden()
    assert not line.isHidden() and line.text() == span.settings_line() and "Zones" in line.text()
    assert not fold.isHidden() and fold.toolTip() == "Show the settings"
    assert not tab._views["m1.w2"][3].layout().itemAt(0).layout().itemAt(0).widget().isHidden()  # its name
    assert tab.control("m1.w2").isHidden()
    fold.click()
    assert not span.isHidden() and count.isHidden() and line.isHidden() and fold.toolTip() == "Hide the settings"
    tab.open_form("m1.w1")  # one at a time: the form of the range folds
    assert span.isHidden() and not count.isHidden() and not line.isHidden()
    tab.toggle_form("m1.w1")
    assert span.isHidden() and count.isHidden()
    # The button of the row, and Space on it, unfold its settings as its arrow does.
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    button = editor.rows["m1.w2"].button
    QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
    assert not span.isHidden() and editor._selected == "m1.w2"
    QTest.keyClick(button, QtCore.Qt.Key.Key_Space)
    assert span.isHidden()
    # The settings asked for by name are shown, and a form with something to say is never left folded.
    ctrl._inline.open("m1", "m1.w2")
    assert not span.isHidden()
    tab.open_form("m1.w1")
    span._dirty = True
    monkeypatch.setattr(span, "is_valid", lambda: False)
    assert not ctrl._inline.commit(span) and not span.isHidden() and count.isHidden()
    monkeypatch.undo()
    span._dirty = False
    editor.finish()
    assert tab._open_form is None and not tab.control("m1.w2").isHidden()


def test_the_settings_stay_folded_in_a_panel_on_screen(inline_panel, monkeypatch):
    """A QDialog of Qt 6.8 put in the layout of a page on screen, then hidden, was shown by Qt a moment later: every
    widget of the panel had its settings unfolded (the QGIS 4.4 image of the benches has that Qt). Hidden as a plain
    widget is, it stays so. The Qt of the tests has it right either way: how it is hidden is what is looked at here,
    tests/qgis_headless/check_panel_inline_edit.py sees it stay hidden."""
    editor, ctrl, _state, _project, _dock, _entries, dialogs = inline_panel
    folded = []

    class Plain(QtWidgets.QWidget):
        def setVisible(self, visible):  # noqa: N802 - called on a form, as QWidget.setVisible(form, False)
            if isinstance(self, dialogs.WidgetEditor):
                folded.append((self, visible))
            QtWidgets.QWidget.setVisible(self, visible)
    monkeypatch.setattr(dialogs, "QWidget", Plain)
    page = ctrl.tab("m1")
    page.window().show()
    page.show()
    QtWidgets.QApplication.processEvents()
    assert page.isVisible() and editor.begin_panel("module_m1")
    first, second = (ctrl._inline.form(name) for name in ("m1.w1", "m1.w2"))
    QtWidgets.QApplication.processEvents()
    assert first.isHidden() and second.isHidden() and {id(form) for form, _shown in folded} == {id(first), id(second)}
    for opened, other in ((second, first), (first, second)):
        page.open_form("m1.w1" if opened is first else "m1.w2")
        QtWidgets.QApplication.processEvents()
        assert opened.isVisible() and other.isHidden()
    assert not any(shown for _form, shown in folded)
    page.window().hide()


def test_an_editor_with_its_own_window_hides_as_a_dialog(inline_panel, monkeypatch):
    dialogs, plain = inline_panel[-1], Mock()
    window = dialogs._Editor("Alone", None)
    monkeypatch.setattr(dialogs, "QWidget", plain)
    window.show()
    window.hide()
    assert window.isWindow() and window.isHidden() and not plain.setVisible.called
    window.deleteLater()


def test_the_only_widget_of_a_panel_shows_its_settings_at_once():
    tab_module = sys.modules[PKG + ".ui.widgets.module_tab"]
    model, kinds = sys.modules[PKG + ".core.modules.model"], sys.modules[PKG + ".core.modules.kinds"]
    state = model.make_module([], "Zones")
    base = dict(id=model.new_row_id(state), kind="stat", layer_id="L", layer_name="Layer", title="Count", field="")
    state = model.with_row([state], "m1", kinds.get("stat").make(base))[0]
    tab = tab_module.ModuleTab(state, types.SimpleNamespace(set_button_icon=Mock()))
    try:
        tab.set_editing(True)
        form = QtWidgets.QWidget()
        tab.set_editor("m1.w1", form)
        assert not form.isHidden() and tab._unfolded() == "m1.w1"
        tab.toggle_form("m1.w1")  # and it can be folded all the same
        assert form.isHidden() and tab._unfolded() == ""
        tab.set_editor("m1.w1", None)
        assert tab._open_form is None
    finally:
        tab.close()
        tab.deleteLater()


def _icon_grids(menu):
    return [widget for widget in menu.findChildren(QtWidgets.QWidget) if type(widget).__name__ == "IconGrid"]


def test_a_count_has_neither_a_name_to_hide_nor_an_icon_to_choose(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    count, span = ctrl._inline.form("m1.w1"), ctrl._inline.form("m1.w2")
    # A count sits in a titled group without a key: its form and its header offer only what still shows.
    assert count.show_title.isHidden() and not span.show_title.isHidden()
    menu = ctrl._inline.menu("m1.w1")
    assert menu.findChild(QtWidgets.QLineEdit, "lineEdit_module_widget_title") is not None
    assert all(box.isHidden() for box in menu.findChildren(QtWidgets.QCheckBox))
    assert [grid.isHidden() for grid in _icon_grids(menu)] == [True]
    menu.close()
    menu = ctrl._inline.menu("m1.w2")
    assert not any(box.isHidden() for box in menu.findChildren(QtWidgets.QCheckBox))
    assert [grid.isHidden() for grid in _icon_grids(menu)] == [False]
    menu.close()
    for kind, hidden in (("stat", True), ("values", False), ("summary", True), ("chart", False)):
        span.kind.setCurrentIndex(span.kind.findData(kind))
        assert span.show_title.isHidden() is hidden, kind


def test_a_missing_field_is_kept_visible_and_never_replaced_by_a_default(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    state.data[0]["rows"][1]["field"] = "removed_field"
    ctrl._sync(ctrl.modules())
    assert editor.begin_panel("module_m1")
    form = ctrl._inline.form("m1.w2")
    assert form.field.currentField()[0] == "removed_field" and not form.is_valid()
    form.field.setField("depth")
    ctrl._inline.flush()
    assert form.is_valid() and ctrl.modules()[0]["rows"][1]["field"] == "depth"


def test_collapsed_groups_open_their_settings_during_editing_and_fold_back_after_done(inline_panel, monkeypatch):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    tab_module = importlib.import_module(PKG + ".ui.widgets.module_tab")

    class Group(QtWidgets.QGroupBox):
        def say_name(self, name):
            pass

        def say_layer(self, name, icon):
            pass

        def setCollapsed(self, value):
            self.collapsed = value

        def isCollapsed(self):
            return self.collapsed

    monkeypatch.setattr(tab_module, "RowCard", Group)
    state.data[0]["layout"] = "groups"
    state.data[0]["rows"][0]["collapsed"] = True
    ctrl.reload()
    assert editor.begin_panel("module_m1")
    assert not editor.rows["m1.w1"].holder.isCollapsed()
    editor.finish()
    assert editor.rows["m1.w1"].holder.isCollapsed()


def test_a_failed_write_ends_the_session_and_retry_recovers_the_typed_settings(inline_panel, monkeypatch):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    store = dialogs.store
    write = store.write_modules
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    callbacks = []
    monkeypatch.setattr(feedback, "show_warning", lambda *args: None)
    monkeypatch.setattr(feedback, "show_warning_with_action", lambda words, label, run: callbacks.append(run))
    assert editor.begin_panel("module_m1")
    ctrl._inline.form("m1.w1").title.setText("Recover this")
    monkeypatch.setattr(store, "write_modules", lambda modules: False)
    editor.finish()

    assert not editor.editing and ctrl.modules()[0]["rows"][0]["title"] == "stat"
    assert len(callbacks) == 1
    monkeypatch.setattr(store, "write_modules", write)
    callbacks[0]()
    assert ctrl.modules()[0]["rows"][0]["title"] == "Recover this"
    assert editor.is_editing("module_m1")  # Retry edits settings through their host's session too


def test_a_retry_from_an_old_project_never_writes_its_pending_settings(inline_panel, monkeypatch):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    store = dialogs.store
    write = store.write_modules
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    callbacks = []
    monkeypatch.setattr(feedback, "show_warning", lambda *args: None)
    monkeypatch.setattr(feedback, "show_warning_with_action", lambda words, label, run: callbacks.append(run))
    assert editor.begin_panel("module_m1")
    ctrl._inline.form("m1.w1").title.setText("Old project")
    monkeypatch.setattr(store, "write_modules", lambda modules: False)
    editor.finish()
    assert len(callbacks) == 1
    monkeypatch.setattr(store, "write_modules", write)
    project.readProject.emit()
    writes = state.writes
    callbacks[0]()
    assert state.writes == writes and ctrl.modules()[0]["rows"][0]["title"] == "stat"


def test_retry_does_not_replace_settings_changed_since_the_failed_write(inline_panel, monkeypatch):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    write = dialogs.store.write_modules
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    callbacks = []
    monkeypatch.setattr(feedback, "show_warning", lambda *args: None)
    monkeypatch.setattr(feedback, "show_warning_with_action", lambda words, label, run: callbacks.append(run))
    assert editor.begin_panel("module_m1")
    ctrl._inline.form("m1.w1").title.setText("Failed")
    monkeypatch.setattr(dialogs.store, "write_modules", lambda modules: False)
    editor.finish()
    monkeypatch.setattr(dialogs.store, "write_modules", write)
    modules = ctrl.modules()
    modules[0]["rows"][0]["title"] = "Newer setting"
    ctrl.save(modules)
    callbacks[0]()
    assert ctrl.modules()[0]["rows"][0]["title"] == "Newer setting" and not editor.editing


def test_retry_adds_a_failed_new_widget_once(inline_panel, monkeypatch):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    write = dialogs.store.write_modules
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    callbacks = []
    monkeypatch.setattr(feedback, "show_warning", lambda *args: None)
    monkeypatch.setattr(feedback, "show_warning_with_action", lambda words, label, run: callbacks.append(run))
    assert editor.begin_panel("module_m1")
    draft = ctrl.edit_widget("m1", kind="values")
    draft.title.setText("Retry the new widget")
    monkeypatch.setattr(dialogs.store, "write_modules", lambda modules: False)
    editor.finish()
    assert len(ctrl.modules()[0]["rows"]) == 2 and len(callbacks) == 1
    monkeypatch.setattr(dialogs.store, "write_modules", write)
    callbacks[0]()
    callbacks[0]()
    assert len(ctrl.modules()[0]["rows"]) == 3
    assert ctrl.modules()[0]["rows"][-1]["title"] == "Retry the new widget" and ctrl._inline.draft("m1") is None


def test_moving_a_row_keeps_a_pending_setting_in_the_panel_left(inline_panel):
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    assert editor.begin_panel("module_m1")
    ctrl._inline.form("m1.w2").title.setText("Keep before leaving")
    assert editor.move_row("m1.w1", "filtering", 0)
    assert ctrl.modules()[0]["rows"][1]["title"] == "Keep before leaving"


# --- review of 2026-12-14: what unfolds the settings of a row, and what must not fold them back ---

def _edited(inline_panel):
    editor, ctrl = inline_panel[0], inline_panel[1]
    assert editor.begin_panel("module_m1")
    return editor, ctrl, ctrl.tab("m1")


def _mouse(widget, kind, place):
    gui = importlib.import_module(BINDING + ".QtGui")
    button, none = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier
    QtWidgets.QApplication.sendEvent(widget, gui.QMouseEvent(
        kind, QtCore.QPointF(place), QtCore.QPointF(widget.mapToGlobal(place)), button, button, none))


def test_enter_typed_in_the_settings_of_a_row_does_not_fold_them(inline_panel):
    _editor, ctrl, tab = _edited(inline_panel)
    test = importlib.import_module(BINDING + ".QtTest").QTest
    form = ctrl._inline.form("m1.w2")
    tab.open_form("m1.w2")
    for field in (form.title, form.show_title):
        test.keyClick(field, QtCore.Qt.Key.Key_Return)
        assert not form.isHidden() and tab._open_form == "m1.w2"


def test_a_click_on_the_name_of_a_row_unfolds_its_settings_and_a_double_click_does_not_fold_them_back(inline_panel):
    editor, ctrl, tab = _edited(inline_panel)
    kinds = QtCore.QEvent.Type
    form, row = ctrl._inline.form("m1.w2"), editor.rows["m1.w2"]
    name = row.holder.layout().itemAt(0).layout().itemAt(0).widget()
    assert isinstance(name, QtWidgets.QLabel) and form.isHidden()
    for kind in (kinds.MouseButtonPress, kinds.MouseButtonRelease):
        _mouse(name, kind, name.rect().center())
    assert not form.isHidden()
    tab.open_form("")
    assert form.isHidden()
    place = row.button.rect().center()
    for kind in (kinds.MouseButtonPress, kinds.MouseButtonRelease, kinds.MouseButtonDblClick,
                 kinds.MouseButtonRelease):
        _mouse(row.button, kind, place)
    assert not form.isHidden()  # unfolded by the first click, left so by the second
    for kind in (kinds.MouseButtonPress, kinds.MouseButtonRelease):
        _mouse(row.button, kind, place)
    assert form.isHidden()  # a click of its own folds them back


def test_a_widget_whose_kind_changes_takes_the_picture_of_its_new_kind(inline_panel):
    _editor, ctrl, _tab = _edited(inline_panel)
    model = sys.modules[PKG + ".core.modules.model"]
    form = ctrl._inline.form("m1.w2")
    before = model.find_row(ctrl.modules(), "m1.w2")[1]
    assert before["kind"] != "chart"
    form.kind.setCurrentIndex(form.kind.findData("chart"))
    form._kind_chosen = True
    ctrl._inline.flush()
    after = model.find_row(ctrl.modules(), "m1.w2")[1]
    assert after["kind"] == "chart" and model.row_icon(after).startswith("chart_")


def test_a_pause_in_an_unfinished_form_does_not_fold_the_one_opened_meanwhile(inline_panel, monkeypatch):
    _editor, ctrl, tab = _edited(inline_panel)
    first, second = ctrl._inline.form("m1.w1"), ctrl._inline.form("m1.w2")
    tab.open_form("m1.w1")
    first._dirty = True
    monkeypatch.setattr(first, "is_valid", lambda: False)
    tab.open_form("m1.w2")  # the user goes to another row before the pause ends
    assert ctrl._inline.commit(first, typed=True) is False
    assert not second.isHidden() and first.isHidden()
    first._dirty = True
    ctrl._inline.flush()  # Done: the form that cannot be saved shows why
    assert not first.isHidden()
