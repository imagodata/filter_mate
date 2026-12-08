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


def test_the_target_layers_of_a_spatial_widget_are_shown_in_height(widget_dialogs):
    form = widget_dialogs.WidgetEditor(project=widget_dialogs.QgsProject.instance(), kind="cross")
    targets, predicates = form.targets, form.predicates
    row = max(1, targets.fontMetrics().height())
    assert targets.minimumHeight() >= row * widget_dialogs.TARGET_ROWS
    assert targets.maximumHeight() > 10000  # no cap: a taller dialog gives it the height
    shown = sum(predicates.sizeHintForRow(n) for n in range(predicates.count()))
    assert predicates.height() >= shown  # every predicate, BBOX included, without a scroll bar
    form.deleteLater()
