"""A panel's settings are edited in its rows, within the existing layout session."""
import pytest

from .test_module_tab_qt import QtCore, QtWidgets, host, layout_editor, real_qt  # noqa: F401 - fixtures
from .test_widget_edit_lock_qt import widget_dialogs  # noqa: F401 - fixture

pytestmark = pytest.mark.unit


@pytest.fixture
def inline_panel(layout_editor, widget_dialogs, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    layers = widget_dialogs.QgsProject.instance().mapLayers()
    monkeypatch.setattr(project, "mapLayers", lambda: layers)
    monkeypatch.setattr(project, "mapLayer", lambda key: layers.get(key))
    monkeypatch.setattr(widget_dialogs.store, "layer_of", lambda row, project=None: layers.get(row.get("layer_id")))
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
    assert draft.kind.count() == 5
    assert ctrl.tab("m1").isAncestorOf(draft)
