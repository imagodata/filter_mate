"""What a layout session leaves behind: panels apart, the project's mark, copies and histories (audit of
2026-12-08, lot 5: M6, M7, M10)."""
import importlib
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, QtCore, free_ids, host, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit


class _Emitter(QtCore.QObject):
    dirtySet = QtCore.pyqtSignal()


def _dirty_project(project):
    """The project marks itself modified at every entry written, as QGIS does (QgsProject::writeEntry)."""
    emitter, state = _Emitter(), {"dirty": False}
    project._fm_emitter = emitter
    project.dirtySet = emitter.dirtySet
    write = project.writeEntry

    def set_dirty(value):
        if value:
            emitter.dirtySet.emit()
        state["dirty"] = bool(value)

    def write_entry(scope, key, text):
        done = write(scope, key, text)
        set_dirty(True)
        return done

    project.isDirty = lambda: state["dirty"]
    project.setDirty = set_dirty
    project.writeEntry = write_entry
    return state


def _forgotten(monkeypatch):
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    forgotten = []
    monkeypatch.setattr(runner, "forget", forgotten.append)
    return forgotten


def _saved_project(editor, project):
    """A project saved with its panel layout, not modified since."""
    dirty = _dirty_project(project)
    editor._write()
    project.setDirty(False)
    return dirty


def test_a_discarded_session_leaves_a_clean_project_clean(layout_editor):
    """M7: QGIS asked to save a project the same as its file after a session put back by Discard."""
    editor, ctrl, state, project, dock, entries = layout_editor
    dirty = _saved_project(editor, project)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1) and dirty["dirty"]
    assert editor.abandon() and not editor.editing
    assert editor.positions()["filtering"] == names and not dirty["dirty"]


def test_a_discarded_session_keeps_the_mark_of_what_else_changed(layout_editor):
    """M7: something else changed the project meanwhile (a layer, a filter): it stays marked modified."""
    editor, ctrl, state, project, dock, entries = layout_editor
    dirty = _dirty_project(project)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    project.setDirty(True)  # a layer moved in the layer tree, say
    assert editor.abandon()
    assert dirty["dirty"]


def test_a_discarded_session_keeps_a_project_modified_before_it(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dirty = _dirty_project(project)
    project.setDirty(True)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    assert editor.abandon() and dirty["dirty"]


def test_done_keeps_the_project_modified(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dirty = _dirty_project(project)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    assert editor.finish() and dirty["dirty"]


def test_undo_and_discard_of_panels_apart_are_remembered_for_the_next_start(layout_editor):
    """M6: the panels put back by Undo or Discard were not saved: the next start showed them as before."""
    editor, ctrl, state, project, dock, entries = layout_editor
    groups = [("exporting",)]

    def attach_all(remember=True):
        groups.clear()

    def detach(key, remember=True, **_kw):
        groups.append((key,))
        return True

    dock._fm_panels = types.SimpleNamespace(
        groups=lambda: tuple(groups), attach_all=attach_all, detach=detach, panel=lambda key: key,
        can_take=lambda key, panel: False, move=Mock(), remember_groups=Mock())
    assert editor.begin_panel("filtering")
    baseline = editor._baseline
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    groups.clear()  # the section came back into the dock during the session
    editor._state["panels"] = []
    baseline["layout"]["panels"] = [["exporting"]]
    assert editor.abandon()
    assert groups == [("exporting",)]
    dock._fm_panels.remember_groups.assert_called()


def test_the_section_panels_remember_their_groups_without_a_layout_step(monkeypatch):
    panels_module = importlib.import_module(PKG + ".ui.layout.section_panels")
    saved = []
    monkeypatch.setattr(panels_module, "_save", saved.append)
    monkeypatch.setattr(panels_module, "_saved", lambda: ())
    editor = Mock()
    panels = types.SimpleNamespace(groups=lambda: (("exporting",),), _present=lambda: ["exporting", "filtering"],
                                   _dock=types.SimpleNamespace(_fm_layout_editor=editor))
    panels_module.SectionPanels.remember_groups(panels)
    assert saved == [(("exporting",),)]
    editor.sections_changed.assert_not_called()


def test_a_copy_keeps_the_order_set_in_the_session(layout_editor):
    """M10: a copy took the rows in the order they were made, not the one set in a session."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w2", "module_m1", 0)
    assert editor.finish()
    copy = ctrl.create("Copy", source_id="m1")
    rows = next(module for module in ctrl.modules() if module["id"] == copy)["rows"]
    assert [row["kind"] for row in rows] == ["range", "stat"]


def test_a_copy_puts_the_rows_lent_elsewhere_after_its_own(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w1", "filtering", 0)
    assert editor.finish()
    copy = ctrl.create("Copy", source_id="m1")
    rows = next(module for module in ctrl.modules() if module["id"] == copy)["rows"]
    assert [row["kind"] for row in rows] == ["range", "stat"]


def test_discard_of_a_panel_deleted_in_the_session_keeps_its_history(layout_editor, monkeypatch):
    """M10: the history of a panel deleted then brought back by Discard was forgotten at once."""
    editor, ctrl, state, project, dock, entries = layout_editor
    forgotten = _forgotten(monkeypatch)
    assert editor.begin_panel("filtering") and editor.widen()
    ctrl.delete("m1")
    assert all(module["id"] != "m1" for module in ctrl.modules())
    assert editor.abandon() and not editor.editing
    assert any(module["id"] == "m1" for module in ctrl.modules())
    assert forgotten == []


def test_done_after_a_panel_deleted_in_the_session_forgets_its_history(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    forgotten = _forgotten(monkeypatch)
    assert editor.begin_panel("filtering") and editor.widen()
    ctrl.delete("m1")
    assert forgotten == []
    assert editor.finish()
    assert forgotten == ["m1"]


def test_a_panel_deleted_outside_a_session_forgets_its_history_at_once(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    forgotten = _forgotten(monkeypatch)
    ctrl.delete("m1")
    assert forgotten == ["m1"]


def test_a_project_saved_during_the_session_stays_modified_after_discard(layout_editor):
    """Review: the file holds what the session did; Discard puts the start back, which differs from it."""
    editor, ctrl, state, project, dock, entries = layout_editor
    dirty = _saved_project(editor, project)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    editor._before_project_write()  # QgsProject.writeProject, then the save marks it unmodified
    project.setDirty(False)
    assert editor.abandon() and dirty["dirty"]


def test_a_project_without_a_layout_entry_stays_modified_after_discard(layout_editor):
    """Review: the entry written by Discard is not in the file."""
    editor, ctrl, state, project, dock, entries = layout_editor
    dirty = _dirty_project(project)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    assert editor.abandon() and dirty["dirty"]


def test_a_discard_whose_layout_could_not_be_written_stays_modified(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    dirty = _saved_project(editor, project)
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_warning_with_action", lambda *_args, **_kw: None)
    monkeypatch.setattr(project, "writeEntry", lambda *_args: False)
    assert editor.abandon() and dirty["dirty"]


def test_a_panel_made_with_the_id_of_one_deleted_in_the_session_inherits_no_history(layout_editor, monkeypatch):
    """Review: the id of a panel deleted in a session was taken again, and kept its filter history."""
    editor, ctrl, state, project, dock, entries = layout_editor
    forgotten = _forgotten(monkeypatch)
    assert editor.begin_panel("filtering") and editor.widen()
    ctrl.delete("m1")
    free_ids()
    made = ctrl.create("Other", allow_empty=True)
    assert made == "m1" and forgotten == ["m1"]
    assert editor.finish() and forgotten == ["m1"]


def test_a_panel_brought_back_by_undo_is_not_forgotten_when_the_project_goes(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    forgotten = _forgotten(monkeypatch)
    assert editor.begin_panel("filtering") and editor.widen()
    ctrl.delete("m1")
    editor.undo()
    assert any(module["id"] == "m1" for module in ctrl.modules())
    editor._end_session("project")
    assert forgotten == []


def test_unloading_during_a_session_lets_the_project_go(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    forgotten = _forgotten(monkeypatch)
    _dirty_project(project)
    assert editor.begin_panel("filtering") and editor.widen()
    ctrl.delete("m1")
    editor.teardown()
    assert not editor._dirty_watched and forgotten == ["m1"]
