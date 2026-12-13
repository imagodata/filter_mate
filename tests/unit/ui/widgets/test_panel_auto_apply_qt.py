"""A panel that applies by itself (``auto``): a changed choice runs the pass of Filter, and nothing else does."""
import importlib

import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, PKG, controller_module, model

# The fixtures of the panels (pytest finds them in this module's names).
real_qt, host, passes, layout_editor = support.real_qt, support.host, support.passes, support.layout_editor

pytestmark = pytest.mark.unit


def automatic(passes, on=True):
    ctrl = passes.ctrl
    ctrl.save(model.changed_module(ctrl.modules(), "m1", auto=on))
    return ctrl, ctrl.tab("m1")


def choose(tab, low):
    """A value chosen in the range of the panel, read at once (as after the pause of its control)."""
    control = tab.control("m1.w2")
    control.low.setValue(low)
    control.flush()


def test_a_changed_range_filters_without_a_click(passes):
    ctrl, tab = automatic(passes)
    choose(tab, 5)
    assert not passes.made  # after the signal of the control, not inside it
    _APP.processEvents()
    (run,) = passes.made
    assert run.running and run.module["rows"][1]["low"] == 5
    run.finish(applied={"L": {"print": "p", "conditions": ['"n" >= 5'], "base": ""}}, settings="0123456789abcdef")
    _APP.processEvents()
    assert len(passes.made) == 1 and ctrl._feedback is None
    assert passes.state.data[0]["applied"]["L"]["conditions"] == ['"n" >= 5']


def test_a_panel_without_the_option_still_waits_for_filter(passes):
    ctrl, tab = automatic(passes, on=False)
    choose(tab, 5)
    _APP.processEvents()
    assert not passes.made and passes.state.data[0]["rows"][1]["low"] == 5


def test_what_the_panel_would_not_write_differently_runs_nothing(passes):
    ctrl, tab = automatic(passes)
    ctrl.save(model.changed_module(ctrl.modules(), "m1", layout="groups"))
    tab._collapsed("m1.w2", True)  # folded: the same filter
    row = dict(ctrl.modules()[0]["rows"][1], title="Depth", show_title=False)
    tab.changed.emit(row)  # renamed and titled: the same filter
    choose(tab, 0)  # the value it already has
    _APP.processEvents()
    assert not passes.made
    assert passes.state.data[0]["rows"][1]["collapsed"] is True and passes.state.data[0]["rows"][1]["title"] == "Depth"


def test_a_row_ticked_off_filters_by_itself(passes):
    ctrl, tab = automatic(passes)
    choose(tab, 5)
    _APP.processEvents()
    passes.made[0].finish(applied={"L": {"print": "p", "conditions": ['"n" >= 5'], "base": ""}})
    tab.findChild(type(tab.add_widget), "pushButton_checkable_module_m1_w2").click()
    _APP.processEvents()
    assert len(passes.made) == 2 and passes.made[1].module["rows"][1]["on"] is False


def test_changes_close_together_make_one_pass_with_the_last_values(passes):
    ctrl, tab = automatic(passes)
    choose(tab, 3)
    choose(tab, 4)
    tab.control("m1.w2").low.setValue(6)  # still in the pause of its control: read by the pass
    _APP.processEvents()
    (run,) = passes.made
    assert run.module["rows"][1]["low"] == 6
    run.finish()
    _APP.processEvents()
    assert len(passes.made) == 1


def test_a_change_during_the_pass_is_replayed_once_when_it_is_over(passes):
    ctrl, tab = automatic(passes)
    choose(tab, 5)
    _APP.processEvents()
    (first,) = passes.made
    row = dict(passes.state.data[0]["rows"][1])
    # A row of the panel shown in another panel stays usable during the pass: what it says is held, not refused.
    tab.changed.emit(dict(row, low=7))
    tab.changed.emit(dict(row, low=8))
    assert passes.state.data[0]["rows"][1]["low"] == 5 and not tab._status.property("error")
    _APP.processEvents()
    assert len(passes.made) == 1
    first.finish(applied={"L": {"print": "p", "conditions": ['"n" >= 5'], "base": ""}})
    _APP.processEvents()
    assert passes.state.data[0]["rows"][1]["low"] == 8 and tab.control("m1.w2").low.value() == 8
    assert len(passes.made) == 2 and passes.made[1].module["rows"][1]["low"] == 8
    passes.made[1].finish()
    _APP.processEvents()
    assert len(passes.made) == 2


def test_undo_unfilter_and_what_a_pass_hands_back_never_start_a_pass(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    choose(tab, 5)
    _APP.processEvents()
    passes.made[0].finish(applied={"L": {"print": "p", "conditions": ['"n" >= 5'], "base": ""}})
    monkeypatch.setattr(runner, "undo", lambda module_id, project=None: runner.RunReport(applied={}, stages=None))
    monkeypatch.setattr(runner, "unfilter", lambda module, project=None: runner.RunReport(applied={}))
    tab.control("m1.w2").low.setValue(9)  # in the pause of its control when Undo is clicked: saved, not applied
    ctrl.run("m1", "undo")
    _APP.processEvents()
    assert len(passes.made) == 1 and passes.state.data[0]["rows"][1]["low"] == 9
    ctrl.run("m1", "unfilter")
    _APP.processEvents()
    assert len(passes.made) == 1
    ctrl._handing_stages = "m1"  # a choice pruned to the stage of the pass, an Undo or a Redo
    try:
        tab.changed.emit(dict(passes.state.data[0]["rows"][1], low=2))
    finally:
        ctrl._handing_stages = None
    _APP.processEvents()
    assert len(passes.made) == 1 and passes.state.data[0]["rows"][1]["low"] == 2


def test_large_targets_open_no_dialog_and_the_panel_says_to_click_filter(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    asked = []
    monkeypatch.setattr(ctrl, "_slow_targets", lambda module: ["Roads", "Roads"])
    monkeypatch.setattr(ctrl, "_confirm_filter", lambda module_id, names: asked.append(names))
    choose(tab, 5)
    _APP.processEvents()
    assert not passes.made and not asked and not ctrl._menus
    assert tab._status.text() == "Slow on Roads · click Filter" and not tab._status.property("error")
    ctrl.refresh_status()
    assert tab._status.text() == "Slow on Roads · click Filter"
    ctrl.run("m1", "filter")  # Filter asks, as before
    assert asked == [["Roads", "Roads"]]
    ctrl.run("m1", "filter", confirmed=True)
    assert len(passes.made) == 1


def test_never_during_an_editing_session_nor_for_an_invalid_choice(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: True)
    choose(tab, 5)
    _APP.processEvents()
    assert not passes.made and not said  # no warning either: nobody clicked
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: False)
    monkeypatch.setattr(tab, "is_valid", lambda: False)
    choose(tab, 6)
    _APP.processEvents()
    assert not passes.made


def test_a_pass_asked_while_filtering_works_starts_when_it_is_free(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    passes.dock._filtering_in_progress = True
    choose(tab, 5)
    _APP.processEvents()
    assert not passes.made and ctrl._auto_timer.isActive()
    assert ctrl._auto_timer.interval() == controller_module.AUTO_RETRY_MS
    passes.dock._filtering_in_progress = False
    ctrl._auto_apply()
    assert len(passes.made) == 1


def test_nothing_asked_survives_a_project_change(passes):
    ctrl, tab = automatic(passes)
    choose(tab, 5)
    passes.project.readProject.emit()
    _APP.processEvents()
    assert not passes.made and not ctrl._auto


def test_the_status_line_says_the_panel_applies_by_itself(passes):
    ctrl, tab = automatic(passes)
    ctrl.refresh_status()
    assert tab._status.text() == "Applies automatically"
    automatic(passes, on=False)
    ctrl.refresh_status()
    assert tab._status.text() == ""


def test_the_bar_of_the_session_sets_the_option(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    menu = editor.panel_menu()
    action = next(action for action in menu.actions() if action.objectName() == "action_layout_panel_auto")
    assert action.isCheckable() and not action.isChecked() and action.text() == "Apply automatically"
    action.trigger()
    assert state.data[0]["auto"] is True and editor.is_editing("module_m1")
    menu = editor.panel_menu()
    action = next(action for action in menu.actions() if action.objectName() == "action_layout_panel_auto")
    assert action.isChecked()
    action.trigger()
    assert "auto" not in state.data[0]
