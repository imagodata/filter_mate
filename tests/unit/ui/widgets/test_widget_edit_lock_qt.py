"""The parameters of a widget change in the editing session of its panel only (08/12/2026)."""
import importlib
import types

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, QtWidgets, host, layout_editor, real_qt,
)
from .test_panel_workflow_qt import fake_layers

pytestmark = pytest.mark.unit


@pytest.fixture
def widget_dialogs(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    project = fake_layers(monkeypatch, editor_module)
    monkeypatch.setattr(editor_module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(editor_module.store, "layer_of", lambda row, project=None: None)
    return editor_module


def test_adding_a_widget_from_outside_a_session_opens_the_session_of_its_panel(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert not editor.editing
    dialog = ctrl.edit_widget("m1", kind="range")
    assert dialog is not None and editor.is_editing("module_m1")
    dialog.close()


def test_no_editor_of_a_widget_where_the_session_cannot_open(layout_editor, widget_dialogs, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    monkeypatch.setattr(editor, "begin_panel", lambda host: False)
    assert ctrl.edit_widget("m1", kind="range") is None
    assert not dock.findChildren(QtWidgets.QDialog, "dialog_module_widget_editor")


def test_the_end_of_the_session_closes_the_editors_of_widgets(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    row_id = ctrl.tab("m1").widgets()[0]["id"]
    dialog = ctrl.edit_widget("m1", row_id)
    dialog.show()
    saved = []
    ctrl.save_widget = lambda *args, **more: saved.append(args)
    editor.finish()
    assert not editor.editing and not dialog.isVisible()
    dialog.submitted.emit()  # a Save that reached it anyway changes nothing
    assert saved == []


def test_a_widget_saved_once_its_panel_is_no_longer_edited_is_refused(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    row_id = ctrl.tab("m1").widgets()[0]["id"]
    dialog = ctrl.edit_widget("m1", row_id)
    saved = []
    ctrl.save_widget = lambda *args, **more: saved.append(args)
    editor.editing = False  # ended without the step that closes the editors
    dialog.submitted.emit()
    assert saved == []


def test_a_row_moved_to_another_panel_closes_the_editor_of_the_panel_left(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin_panel("module_m1")
    row_id = editor.positions()["module_m1"][0]
    dialog = ctrl.edit_widget("m1", ctrl.tab("m1").widgets()[0]["id"])
    dialog.show()
    assert editor.move_row(row_id, "module_m2", 0) and editor.is_editing("module_m2")
    assert not dialog.isVisible()


def test_a_widget_placed_in_filtering_is_edited_in_the_session_of_filtering(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin() and editor.move_row("m1.w1", "filtering", 0) and editor.finish()
    assert editor.begin_panel("filtering")
    dialog = ctrl.edit_widget("m1", "m1.w1")
    assert dialog is not None
    dialog.show()
    assert editor.is_editing("filtering") and not editor.is_editing("module_m1")  # the session of FILTERING goes on
    saved = []
    ctrl.save_widget = lambda *args, **more: saved.append(args)
    dialog.submitted.emit()
    assert len(saved) == 1  # its Save is not refused
    editor.finish()
    assert not dialog.isVisible()


def test_a_widget_placed_in_filtering_opens_the_session_of_filtering(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin() and editor.move_row("m1.w1", "filtering", 0) and editor.finish()
    dialog = ctrl.edit_widget("m1", "m1.w1")
    assert dialog is not None and editor.is_editing("filtering") and editor.editing_host == "filtering"
    dialog.close()


def shown_form(widget_dialogs, monkeypatch, room):
    monkeypatch.setattr(widget_dialogs.WidgetEditor, "_room", lambda self: room)
    form = widget_dialogs.WidgetEditor(project=widget_dialogs.QgsProject.instance(), kind="cross")
    form.show()  # measured once shown: the style sheet sets the rows, the padding and a minimum height
    QtWidgets.QApplication.processEvents()
    return form


def test_the_target_layers_of_a_spatial_widget_are_shown_in_height(widget_dialogs, monkeypatch):
    form = shown_form(widget_dialogs, monkeypatch, 3000)
    targets, predicates = form.targets, form.predicates
    assert targets.minimumHeight() >= predicates.sizeHintForRow(0) * widget_dialogs.TARGET_ROWS
    assert targets.maximumHeight() > 10000  # no cap: a taller dialog gives it the height
    assert predicates.verticalScrollBar().maximum() == 0  # every predicate, BBOX included, without a scroll bar
    form.close()


def test_on_a_short_screen_the_lists_give_back_rows_before_save_leaves_it(widget_dialogs, monkeypatch):
    tall = shown_form(widget_dialogs, monkeypatch, 3000)
    heights = tall.targets.minimumHeight(), tall.predicates.minimumHeight(), tall.minimumSizeHint().height()
    tall.close()
    form = shown_form(widget_dialogs, monkeypatch, heights[2] - 150)
    assert form.targets.minimumHeight() < heights[0] or form.predicates.minimumHeight() < heights[1]
    assert form.height() <= heights[2] - 150 or form.predicates.minimumHeight() < heights[1]
    form.close()
