# -*- coding: utf-8 -*-
"""A widget moved by hand in a layout session moves in its panel too (28/12/2026).

The pass of a panel runs in the order shown, while what it is said to apply, and what the agent, an export or another
machine read, follow the order of its rows in the project. A session moved the widgets on screen only: two spatial
filters swapped gave another result at the next Filter, and the panel did not know it. Done now puts the rows of each
panel whose widgets moved in the order shown. The real layout editor, controller, tools and undo of a turn; the project
is a stand-in.
"""
import importlib
import types
from unittest.mock import MagicMock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - fixtures
    PKG, QtCore, controller_module, host, kinds, layout_editor, model, real_qt)
from .test_turn_tabs_qt import dock, modules_tools, turn_effects  # noqa: F401 - dock is a fixture

pytestmark = pytest.mark.unit
apply_plan = importlib.import_module(PKG + ".core.modules.apply_plan")

HOST = "module_m1"
FIRST, RANGE, SECOND, THIRD = "m1.w1", "m1.w2", "m1.w3", "m1.w4"


def _spatial(row_id, chosen):
    return dict(id=row_id, kind="spatial", on=True, layer_id="L", layer_name="Layer", title=row_id, field="",
                mode="multiple_selection", key="id", chosen=chosen, targets=[{"layer_id": "T", "layer_name": "T"}])


@pytest.fixture
def panel(dock, monkeypatch):  # noqa: F811
    """The panel A (m1): a count (w1) and two spatial filters (w3, w4), holding what it applied."""
    spatial_row = importlib.import_module(PKG + ".ui.widgets.spatial_row")
    monkeypatch.setattr(spatial_row, "QgsProject", MagicMock())
    # Its layers are stand-ins: the row is drawn without reading any
    monkeypatch.setattr(spatial_row.SpatialRow, "_diagnose", lambda self: (True, ""))
    monkeypatch.setattr(spatial_row.SpatialRow, "_read_layer", lambda self: None)
    monkeypatch.setattr(spatial_row, "layer_of", lambda row, project=None: None)
    modules = dock.ctrl.modules()
    modules = model.without_row(modules, RANGE)
    modules = model.with_row(modules, "m1", _spatial(SECOND, [1]))
    modules = model.with_row(modules, "m1", _spatial(THIRD, [2]))
    dock.ctrl.save([dict(tab, applied_settings=apply_plan.settings(tab)) for tab in modules])
    assert _shown(dock) == _stored(dock) == [FIRST, SECOND, THIRD]
    dock.saved = []
    save = dock.ctrl.save
    dock.ctrl.save = lambda modules, exact=False: (dock.saved.append(1), save(modules, exact))[1]
    return dock


def _shown(dock, host=HOST):  # noqa: F811
    return dock.editor.positions()[host]


def _stored(dock, module_id="m1"):  # noqa: F811
    return [row["id"] for row in next(tab for tab in dock.ctrl.modules() if tab["id"] == module_id)["rows"]]


def _pending(dock):  # noqa: F811
    tab = dock.ctrl.modules()[0]
    return tab["applied_settings"] != apply_plan.settings(tab)


def _session(dock, *moves, host=HOST, keep=True):  # noqa: F811
    assert dock.editor.begin_panel(host)
    for row_id, destination, index in moves:
        assert dock.editor.move_row(row_id, destination, index)
    dock.editor.finish() if keep else dock.editor.abandon()
    assert not dock.editor.editing


def test_done_puts_the_rows_of_the_project_in_the_order_shown(panel):
    assert panel.editor.begin_panel(HOST)
    assert panel.editor._step_row(SECOND, 1)  # Move down
    assert _shown(panel) == [FIRST, THIRD, SECOND]
    assert _stored(panel) == [FIRST, SECOND, THIRD] and not panel.saved  # not before the session is over
    panel.editor.finish()
    assert _stored(panel) == _shown(panel) == [FIRST, THIRD, SECOND]
    assert _pending(panel)  # the spatial filters apply otherwise: the panel has something else to apply


def test_a_panel_that_filters_by_itself_is_asked_its_pass(panel):
    panel.state.direct = True
    modules = [dict(tab, auto=True) for tab in panel.ctrl.modules()]
    panel.ctrl.save(modules)
    panel.ctrl._auto.clear()
    _session(panel, (SECOND, HOST, 2))
    assert list(panel.ctrl._auto) == ["m1"]


def test_widgets_without_spatial_order_follow_and_leave_nothing_to_apply(panel):
    _session(panel, (FIRST, HOST, 2))
    assert _stored(panel) == _shown(panel) == [SECOND, THIRD, FIRST]
    assert not _pending(panel) and not panel.ctrl._auto


@pytest.mark.parametrize("keep", [True, False])
def test_a_session_that_moves_nothing_writes_nothing_in_the_panels(panel, keep):
    _session(panel, keep=keep)
    assert not panel.saved


def test_a_panel_arranged_before_is_left_as_it_is_without_a_gesture(panel):
    assert panel.editor.place_row(THIRD, 0)  # on screen only, as a session of before left it
    _session(panel)
    assert not panel.saved and _stored(panel) == [FIRST, SECOND, THIRD]


def test_discard_writes_nothing(panel):
    _session(panel, (THIRD, HOST, 0), keep=False)
    assert _shown(panel) == _stored(panel) == [FIRST, SECOND, THIRD] and not panel.saved


def test_undo_of_the_session_takes_the_order_of_the_project_with_it_and_redo_gives_it_again(panel):
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 0)
    panel.editor.undo()
    panel.editor.finish()
    assert _shown(panel) == _stored(panel) == [FIRST, SECOND, THIRD] and not panel.saved
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 0)
    panel.editor.undo()
    panel.editor.redo()
    panel.editor.finish()
    assert _shown(panel) == _stored(panel) == [THIRD, FIRST, SECOND]


def test_a_row_of_filtering_put_in_the_panel_and_a_widget_shown_elsewhere_shift_nothing(panel):
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(SECOND, "filtering", 0)
    panel.editor.finish()
    assert not panel.saved and _stored(panel) == [FIRST, SECOND, THIRD]
    assert panel.editor.begin_panel("filtering")
    native = _shown(panel, "filtering")[-1]
    assert native.startswith("filtering.")
    assert panel.editor.move_row(native, HOST, 0)
    panel.editor.finish()
    _session(panel, (THIRD, HOST, 1))  # above the count, under the row of FILTERING
    assert _shown(panel) == [native, THIRD, FIRST]
    assert _stored(panel) == [THIRD, SECOND, FIRST]  # the one shown in FILTERING, keeps its place


def test_a_session_ended_by_a_panel_that_goes_keeps_the_order_of_the_others(panel):
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 0)
    panel.editor._end_session("panel_removed")
    assert _stored(panel) == [FIRST, SECOND, THIRD]  # told from within a save: not written there and then
    assert panel.editor._order_timer.isActive()
    panel.editor._order_timer.timeout.emit()
    assert _stored(panel) == [THIRD, FIRST, SECOND]


def test_done_while_a_pass_runs_puts_the_order_once_it_is_over(panel):
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 0)
    panel.ctrl._feedback = object()
    panel.editor.finish()
    assert _stored(panel) == [FIRST, SECOND, THIRD]
    panel.ctrl._feedback = None
    panel.editor._order_panels()  # what its timer calls
    assert _stored(panel) == [THIRD, FIRST, SECOND]


def _saved(panel, project, monkeypatch):
    """What the file of a project saved now holds of the panel m1, and whether the project is left as saved."""
    dirty, file = {"dirty": True}, {}
    monkeypatch.setattr(project, "isDirty", lambda: dirty["dirty"], raising=False)
    monkeypatch.setattr(project, "setDirty", lambda value=True: dirty.update(dirty=value), raising=False)
    store = controller_module.store
    write = store.write_modules
    monkeypatch.setattr(store, "write_modules", lambda *args, **kwargs: (dirty.update(dirty=True), write(*args, **kwargs))[1])
    panel.editor._before_project_write()  # QgsProject.writeProject: the entries are written after it
    file.update(next(tab for tab in store.read_modules() if tab["id"] == "m1"))
    dirty["dirty"] = False  # the end of a save
    return file, dirty


def test_a_project_saved_before_done_has_the_order_shown_and_the_session_goes_on(panel, monkeypatch):
    """29/12/2026: saved in a session, then QGIS closed without Done, the file kept the order shown on the screen and
    another one in the rows of the panel."""
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 1)
    file, dirty = _saved(panel, panel.editor.project, monkeypatch)
    assert [row["id"] for row in file["rows"]] == _shown(panel) == [FIRST, THIRD, SECOND]
    assert file["applied_settings"] != apply_plan.settings(file)  # it says it has something else to apply
    QtCore.QCoreApplication.processEvents()
    assert _stored(panel) == [FIRST, SECOND, THIRD] and not _pending(panel)
    assert dirty["dirty"] is False and panel.editor.editing  # QGIS asks nothing: the file holds it all
    panel.editor.finish()
    assert _stored(panel) == [FIRST, THIRD, SECOND] and _pending(panel)


@pytest.mark.parametrize("keep", [True, False])
def test_done_or_discard_right_after_a_save_do_what_they_would_have_done(panel, monkeypatch, keep):
    panel.state.direct = True
    panel.ctrl.save([dict(tab, auto=True) for tab in panel.ctrl.modules()])
    panel.ctrl._auto.clear()
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 1)
    _saved(panel, panel.editor.project, monkeypatch)
    panel.editor.finish() if keep else panel.editor.abandon()  # before the event loop runs
    QtCore.QCoreApplication.processEvents()
    assert _stored(panel) == _shown(panel) == ([FIRST, THIRD, SECOND] if keep else [FIRST, SECOND, THIRD])
    assert list(panel.ctrl._auto) == (["m1"] if keep else [])  # a panel that filters by itself is still asked


def test_panels_changed_right_after_a_save_are_not_put_back(panel, monkeypatch):
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 1)
    _saved(panel, panel.editor.project, monkeypatch)
    panel.ctrl.rename("m1", "Renamed")
    QtCore.QCoreApplication.processEvents()
    assert panel.ctrl.modules()[0]["title"] == "Renamed"


def test_the_rows_wait_for_the_file_while_a_box_is_open(panel, monkeypatch):
    """Review of 29/12/2026: AGENT asks what to do of its layers as the project is saved, before QGIS writes the file."""
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 1)
    seen = []

    def loop(ends=None):
        """An event loop, that of QGIS or that of a box, until ``ends`` ran (50 ms without one)."""
        box = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(0 if ends else 50, lambda: (ends and ends(), box.quit()))
        box.exec() if hasattr(box, "exec") else box.exec_()

    def save():
        _file, dirty = _saved(panel, panel.editor.project, monkeypatch)
        loop()  # the box
        seen.append(_stored(panel))
        panel.editor._project_written()  # QgsProject.projectSaved
        seen.append((_stored(panel), dirty["dirty"]))
    loop(save)
    assert seen == [[FIRST, THIRD, SECOND], ([FIRST, SECOND, THIRD], False)]


def test_a_save_that_fails_leaves_the_session_and_the_project_as_they_were(panel, monkeypatch):
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 1)
    _file, dirty = _saved(panel, panel.editor.project, monkeypatch)
    dirty["dirty"] = True  # QGIS could not write it, and says nothing
    QtCore.QCoreApplication.processEvents()
    assert _stored(panel) == [FIRST, SECOND, THIRD] and dirty["dirty"] is True


def test_an_order_that_waited_for_a_pass_is_not_lost_to_a_save(panel, monkeypatch):
    assert panel.editor.begin_panel(HOST)
    assert panel.editor.move_row(THIRD, HOST, 0)
    panel.ctrl._feedback = object()  # a pass runs: Done keeps the order for its end
    panel.editor.finish()
    _saved(panel, panel.editor.project, monkeypatch)
    panel.ctrl._feedback = None
    panel.editor._order_panels()  # its timer, before the rows are back
    QtCore.QCoreApplication.processEvents()
    assert _stored(panel) == _shown(panel) == [THIRD, FIRST, SECOND]


def test_a_project_saved_without_a_widget_moved_writes_nothing_in_the_panels(panel, monkeypatch):
    assert panel.editor.place_row(THIRD, 0)  # on screen only, as a session of before left it
    assert panel.editor.begin_panel(HOST)
    file, _dirty = _saved(panel, panel.editor.project, monkeypatch)
    assert [row["id"] for row in file["rows"]] == [FIRST, SECOND, THIRD]
    panel.editor.finish()
    file, _dirty = _saved(panel, panel.editor.project, monkeypatch)  # and out of a session
    assert [row["id"] for row in file["rows"]] == [FIRST, SECOND, THIRD]


def test_a_turn_of_the_agent_is_undone_after_a_session_and_the_order_of_the_user_stays(panel):
    recorder = turn_effects.EffectsRecorder()
    recorder.before_call(types.SimpleNamespace(name="set_widget", arguments={"widget_id": FIRST, "title": "Renamed"}))
    panel.tools.run("set_widget", {"widget_id": FIRST, "title": "Renamed"})
    recorder.after_call()
    effects = [effect for effect in recorder.finish() if effect[0] in ("modules", "rows")]
    _session(panel, (THIRD, HOST, 0))
    done, left = turn_effects.apply_effects(effects, undo=True)
    assert done and not left
    assert model.find_row(panel.ctrl.modules(), FIRST)[1]["title"] != "Renamed"
    assert _shown(panel) == _stored(panel) == [THIRD, FIRST, SECOND]


def test_a_widget_the_agent_moved_then_the_user_stays_as_the_user_put_it_and_it_is_said(panel):
    move = ("set_widget", {"widget_id": THIRD, "options": {"position": 0}})
    recorder = turn_effects.EffectsRecorder()
    recorder.before_call(types.SimpleNamespace(name=move[0], arguments=move[1]))
    panel.tools.run(*move)
    recorder.after_call()
    effects = [effect for effect in recorder.finish() if effect[0] in ("modules", "rows")]
    _session(panel, (FIRST, HOST, 2))
    assert _shown(panel) == _stored(panel) == [THIRD, SECOND, FIRST]
    done, left = turn_effects.apply_effects(effects, undo=True)
    assert not done and left
    assert _shown(panel) == _stored(panel) == [THIRD, SECOND, FIRST]


def test_a_widget_removed_by_the_agent_comes_back_in_the_order_the_user_gave_since(panel):
    recorder = turn_effects.EffectsRecorder()
    recorder.before_call(types.SimpleNamespace(name="remove_widget", arguments={"widget_id": SECOND}))
    panel.tools.run("remove_widget", {"widget_id": SECOND})
    recorder.after_call()
    effects = [effect for effect in recorder.finish() if effect[0] in ("modules", "rows")]
    _session(panel, (THIRD, HOST, 0))
    done, left = turn_effects.apply_effects(effects, undo=True)
    assert done and not left
    # after the one it followed before, the two the user swapped as they put them
    assert _shown(panel) == _stored(panel) == [THIRD, FIRST, SECOND]
