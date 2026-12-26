"""A panel that applies by itself (``auto``): a changed choice runs the pass of Filter, and nothing else does."""
import importlib

import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, PKG, controller_module, model

# The fixtures of the panels (pytest finds them in this module's names).
QtWidgets = support.QtWidgets
QTest = importlib.import_module(support.BINDING + ".QtTest").QTest
real_qt, host, passes, layout_editor = support.real_qt, support.host, support.passes, support.layout_editor

pytestmark = pytest.mark.unit


def automatic(passes, on=True):
    """« Filter directly » of the dock (``ModulesController.set_direct``): every panel applies each choice by itself."""
    ctrl = passes.ctrl
    ctrl.set_direct(on)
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


def test_a_setting_turned_off_filters_by_itself(passes, monkeypatch):
    monkeypatch.setattr(support.kinds, "switched", lambda name: True)  # as a spatial filter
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
    monkeypatch.setattr(runner, "unfilter", lambda module, **_asked: runner.RunReport(applied={}))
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


def test_the_bar_of_the_session_has_no_option_of_one_panel_any_more(layout_editor):
    """« Apply automatically » of one panel is « Filter directly » of the dock (18/12/2026), in the menu of each panel
    out of a session: Discard would not give it back."""
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    menu = editor.panel_menu()
    assert not any(action.objectName() == "action_layout_panel_auto" for action in menu.actions())
    assert ctrl.menu_command("m1", "auto_on") is None and "auto" not in state.data[0]  # the command is gone too


APPLIED = {"L": {"print": "p", "conditions": ['"n" >= 5'], "base": ""}}


def fingerprint(module):
    return importlib.import_module(PKG + ".core.modules.apply_plan").settings(module)


def test_a_choice_made_during_the_pass_is_saved_with_its_result_and_stays_on_screen(passes):
    ctrl, tab = automatic(passes)
    choose(tab, 5)
    _APP.processEvents()
    (first,) = passes.made
    control = tab.control("m1.w2")
    choose(tab, 8)  # through the control, as the user does it
    assert passes.state.data[0]["rows"][1]["low"] == 5
    first.finish(applied=APPLIED)
    # One save with the result: the row is never drawn back to 5, and its control is not built again under the mouse.
    assert passes.state.data[0]["rows"][1]["low"] == 8 and passes.state.data[0]["applied"] == APPLIED
    assert tab.control("m1.w2") is control and control.low.value() == 8 and not ctrl._held
    _APP.processEvents()
    assert len(passes.made) == 2 and passes.made[1].module["rows"][1]["low"] == 8
    passes.made[1].finish(applied=APPLIED)
    _APP.processEvents()
    assert len(passes.made) == 2


def with_cards(passes):
    """The results and the card of one layer in the panel, a line chosen in the results."""
    choosers = importlib.import_module(PKG + ".core.modules.choosers")
    ctrl, made = passes.ctrl, []
    modules = ctrl.modules()
    for kind in ("results", "record"):
        entry = dict(id=model.new_row_id(modules[0]), kind=kind, layer_id="L", layer_name="Layer", title=kind,
                     field="name")
        made.append(support.kinds.get(kind).make(entry, key="id"))
        modules = model.with_row(modules, "m1", made[-1])
    made[0] = choosers.choose(made[0], "k1", "Café")
    ctrl.save(model.replaced_row(modules, made[0]))
    return choosers, made[0], made[1]


def test_a_feature_chosen_during_the_pass_is_the_only_one_asked(passes):
    """The results hold a line, the pass runs, and the card goes to another feature: saved with the result, the results
    follow it as for a choice saved at once. The filter would keep what both chose, nothing."""
    ctrl, tab = automatic(passes)
    choosers, results, card = with_cards(passes)
    tab = ctrl.tab("m1")

    def chosen():
        rows = {row["id"]: row.get("chosen") for row in passes.state.data[0]["rows"]}
        return rows[results["id"]], rows[card["id"]]

    choose(tab, 5)
    _APP.processEvents()
    (first,) = passes.made
    tab.changed.emit(choosers.choose(card, "k2", "Port"))
    assert chosen() == (["k1"], [])  # held
    first.finish(applied=APPLIED)
    assert chosen() == ([], ["k2"]) and not ctrl._held
    _APP.processEvents()
    assert len(passes.made) == 2
    # Both clicked meanwhile: the last gesture is the one asked, whatever row was held first
    tab.changed.emit(choosers.choose(results, "k3"))
    tab.changed.emit(choosers.choose(card, "k4"))
    tab.changed.emit(choosers.choose(results, "k5"))
    passes.made[1].finish(applied=APPLIED)
    assert chosen() == (["k5"], [])


def test_the_results_sorted_during_the_pass_do_not_bring_their_old_choice_back(passes):
    """A row held is a copy of all it said: the results sorted after the card went to another feature still said the
    line they held, which came back and took the choice of the card away."""
    ctrl, tab = automatic(passes)
    choosers, results, card = with_cards(passes)
    tab = ctrl.tab("m1")
    choose(tab, 5)
    _APP.processEvents()
    (first,) = passes.made
    tab.changed.emit(choosers.choose(card, "k2", "Port"))
    shown = next(row for row in tab.widgets() if row["id"] == results["id"])
    assert shown["chosen"] == ["k1"]  # nothing was saved meanwhile
    tab.changed.emit(dict(shown, descending=not shown.get("descending")))
    first.finish(applied=APPLIED)
    rows = {row["id"]: row for row in passes.state.data[0]["rows"]}
    assert (rows[results["id"]]["chosen"], rows[card["id"]]["chosen"]) == ([], ["k2"])
    assert rows[results["id"]].get("descending") == (not shown.get("descending"))  # the sort is kept


def test_a_newer_choice_is_never_overwritten_by_one_made_during_the_pass(passes):
    ctrl, tab = automatic(passes)
    choose(tab, 5)
    _APP.processEvents()
    choose(tab, 8)
    passes.dock._filtering_in_progress = True  # FILTERING busy when the pass ends: the next pass waits
    passes.made[0].finish(applied=APPLIED)
    _APP.processEvents()
    assert len(passes.made) == 1 and passes.state.data[0]["rows"][1]["low"] == 8
    choose(tab, 6)  # the newest choice, made while the pass waits
    passes.dock._filtering_in_progress = False
    ctrl._auto_apply()
    _APP.processEvents()
    assert passes.state.data[0]["rows"][1]["low"] == 6 and tab.control("m1.w2").low.value() == 6
    assert [run.module["rows"][1]["low"] for run in passes.made] == [5, 6]


def test_a_canceled_pass_is_not_followed_by_another(passes):
    ctrl, tab = automatic(passes)
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    choose(tab, 5)
    _APP.processEvents()
    choose(tab, 8)
    ctrl.cancel()
    passes.made[0].finish(error=panel_pass.CANCELED, reason=(panel_pass.CANCELED,))
    _APP.processEvents()
    assert len(passes.made) == 1 and not ctrl._auto and not ctrl._auto_timer.isActive()
    assert passes.state.data[0]["rows"][1]["low"] == 8 and tab.control("m1.w2").low.value() == 8
    ctrl.refresh_status()
    assert tab._status.text() == "Changes to apply · click Filter"
    choose(tab, 7)  # the next choice asks again
    _APP.processEvents()
    assert len(passes.made) == 2 and passes.made[1].module["rows"][1]["low"] == 7


def test_a_choice_changed_and_changed_back_meanwhile_runs_no_pass(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "state_of", lambda module, project=None: "applied" if module.get("applied") else "none")
    choose(tab, 5)
    _APP.processEvents()
    passes.made[0].finish(applied=APPLIED, settings=fingerprint(passes.state.data[0]))
    _APP.processEvents()
    passes.dock._filtering_in_progress = True
    choose(tab, 7)
    choose(tab, 5)
    passes.dock._filtering_in_progress = False
    ctrl._auto_apply()
    _APP.processEvents()
    assert len(passes.made) == 1 and not ctrl._auto
    monkeypatch.setattr(runner, "state_of", lambda module, project=None: "changed")  # the layers lost it: again
    choose(tab, 7)
    choose(tab, 5)
    _APP.processEvents()
    assert len(passes.made) == 2


def test_passes_start_in_the_order_they_were_asked(passes):
    ctrl = passes.ctrl
    ctrl.create("Second", source_id="m1")
    ctrl.set_direct(True)
    second = ctrl.tab("m2")
    row_id = next(row["id"] for row in second.widgets() if row["kind"] == "range")
    second.control(row_id).low.setValue(4)
    second.control(row_id).flush()
    choose(ctrl.tab("m1"), 5)
    _APP.processEvents()
    assert [run.module["id"] for run in passes.made] == ["m2"]
    passes.made[0].finish()
    _APP.processEvents()
    assert [run.module["id"] for run in passes.made] == ["m2", "m1"]


def test_turning_the_option_off_forgets_what_it_said_of_large_targets(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    monkeypatch.setattr(ctrl, "_slow_targets", lambda module: ["Roads"])
    choose(tab, 5)
    _APP.processEvents()
    assert tab._status.text() == "Slow on Roads · click Filter"
    ctrl.set_direct(False)
    assert "auto" not in passes.state.data[0] and "m1" not in ctrl._slow
    ctrl.refresh_status()
    assert tab._status.text() == "Changes to apply · click Filter"


def test_a_choice_made_during_the_editing_session_is_dropped_not_postponed(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: True)
    choose(tab, 5)
    _APP.processEvents()
    assert not passes.made and not ctrl._auto and not ctrl._auto_timer.isActive()
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: False)  # Done: what the session changed is not applied
    ctrl._auto_apply()
    _APP.processEvents()
    assert not passes.made


def reporting_once(tab, low):
    """A tab whose next drawing of a saved description reports a row, as a control filled again may."""
    original, said = tab.set_module, []

    def drawn(module):
        original(module)
        if not said:
            said.append(low)
            tab.changed.emit(dict(module["rows"][1], low=low))
    return drawn


def test_what_a_tab_reports_while_it_is_drawn_asks_for_no_pass(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    monkeypatch.setattr(tab, "set_module", reporting_once(tab, 3))
    ctrl.rename("m1", "Other")  # drawn again (``_sync``)
    _APP.processEvents()
    assert passes.state.data[0]["rows"][1]["low"] == 3 and not passes.made


def test_what_a_tab_reports_after_a_refused_row_asks_for_no_pass(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    monkeypatch.setattr(tab, "set_module", reporting_once(tab, 3))
    tab.changed.emit(dict(ctrl.modules()[0]["rows"][1], id="m1.w9"))  # refused: the saved panel is drawn again
    _APP.processEvents()
    assert tab._status.property("error") and not passes.made


def test_what_is_reported_while_the_result_is_saved_asks_for_no_pass(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    choose(tab, 5)
    _APP.processEvents()
    refresh, said = ctrl._inline.refresh, []

    def refreshed():
        # The editors of the widgets refreshed after the tabs are drawn (``_sync``), while the result is saved
        refresh()
        if ctrl._saving_result and not said:
            said.append(True)
            tab.changed.emit(dict(ctrl.modules()[0]["rows"][1], low=2))
    monkeypatch.setattr(ctrl._inline, "refresh", refreshed)
    passes.made[0].finish(applied=APPLIED)
    _APP.processEvents()
    assert said and passes.state.data[0]["rows"][1]["low"] == 2 and len(passes.made) == 1


def undo_steps(passes, monkeypatch):
    """Two passes (5, then 7) and the Undo and Redo between them, as the runner gives them back."""
    ctrl, tab = automatic(passes)
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    steps = []
    for low in (5, 7):
        choose(tab, low)
        _APP.processEvents()
        module = passes.state.data[0]
        steps.append(dict(applied={"L": dict(APPLIED["L"], conditions=[f'"n" >= {low}'])},
                          settings=fingerprint(module), rows=module["rows"]))
        passes.made[-1].finish(applied=steps[-1]["applied"], settings=steps[-1]["settings"])
        _APP.processEvents()
    monkeypatch.setattr(runner, "undo", lambda module_id, project=None: runner.RunReport(stages=None, **steps[0]))
    monkeypatch.setattr(runner, "redo", lambda module_id, project=None: runner.RunReport(stages=None, **steps[1]))
    return ctrl, tab, steps


def test_undo_and_redo_put_the_applied_choices_back_on_the_rows_without_a_pass(passes, monkeypatch):
    ctrl, tab, steps = undo_steps(passes, monkeypatch)
    ctrl.run("m1", "undo")
    _APP.processEvents()
    module = passes.state.data[0]
    assert module["rows"][1]["low"] == 5 and tab.control("m1.w2").low.value() == 5
    assert module["applied_settings"] == fingerprint(module) and len(passes.made) == 2
    ctrl.refresh_status()
    assert "Changes to apply" not in tab._status.text()
    ctrl.run("m1", "redo")
    _APP.processEvents()
    assert passes.state.data[0]["rows"][1]["low"] == 7 and tab.control("m1.w2").low.value() == 7
    assert len(passes.made) == 2
    choose(tab, 9)  # the next choice applies itself alone
    _APP.processEvents()
    assert len(passes.made) == 3 and passes.made[2].module["rows"][1]["low"] == 9


def test_a_choice_changed_then_undone_before_its_pass_starts(passes, monkeypatch):
    ctrl, tab, steps = undo_steps(passes, monkeypatch)
    tab.control("m1.w2").low.setValue(9)  # in the pause of its control
    ctrl.run("m1", "undo")
    _APP.processEvents()
    assert passes.state.data[0]["rows"][1]["low"] == 5 and tab.control("m1.w2").low.value() == 5
    assert len(passes.made) == 2 and not ctrl._auto


def test_undo_leaves_the_rows_that_do_not_say_what_it_put_back(passes, monkeypatch):
    ctrl, tab, steps = undo_steps(passes, monkeypatch)
    steps[0]["settings"] = "0123456789abcdef"  # the rows recorded do not give the criteria restored
    ctrl.run("m1", "undo")
    assert passes.state.data[0]["rows"][1]["low"] == 7 and len(passes.made) == 2


def test_undo_of_a_panel_without_the_option_leaves_its_rows(passes, monkeypatch):
    ctrl, tab, steps = undo_steps(passes, monkeypatch)
    ctrl.set_direct(False)
    ctrl.run("m1", "undo")
    assert passes.state.data[0]["rows"][1]["low"] == 7 and passes.state.data[0]["applied_settings"] == steps[0]["settings"]


def test_an_operation_of_the_api_or_a_server_filter_makes_the_pass_wait(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    operations = importlib.import_module(PKG + ".adapters.public_api.operations")
    busy = ["A server filter is being prepared."]
    monkeypatch.setattr(operations, "busy_reason", lambda: busy[0])
    choose(tab, 5)
    _APP.processEvents()
    assert not passes.made and ctrl._auto_timer.isActive()
    assert ctrl._auto_timer.interval() == controller_module.AUTO_RETRY_MS
    busy[0] = ""
    ctrl._auto_apply()
    assert len(passes.made) == 1


def test_a_layer_not_read_yet_is_tried_again_a_few_times_then_filter_is_asked(passes, monkeypatch):
    ctrl, tab = automatic(passes)
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    choose(tab, 5)
    _APP.processEvents()
    for number in range(controller_module.AUTO_TRIES):
        assert len(passes.made) == number + 1
        passes.made[-1].finish(error=panel_pass.NOT_READY.format("Zones"), reason=(panel_pass.NOT_READY, "Zones"))
        assert not tab._status.property("error")
        if number + 1 < controller_module.AUTO_TRIES:
            assert ctrl._auto_timer.isActive() and ctrl._auto_timer.interval() == controller_module.AUTO_RETRY_MS
        ctrl._auto_apply()
    _APP.processEvents()
    assert len(passes.made) == controller_module.AUTO_TRIES and not ctrl._auto and not said
    assert tab._status.text() == "Changes to apply · click Filter"
    ctrl.run("m1", "filter")  # a click says why, as before
    passes.made[-1].finish(error=panel_pass.NOT_READY.format("Zones"), reason=(panel_pass.NOT_READY, "Zones"))
    assert tab._status.property("error") and "Zones" in tab._status.text()
    _APP.processEvents()
    assert len(passes.made) == controller_module.AUTO_TRIES + 1


def test_the_field_typed_in_has_the_focus_back_after_the_pass(passes):
    ctrl, tab = automatic(passes)
    window = tab.window()
    window.show()
    window.activateWindow()
    _APP.setActiveWindow(window)
    box = tab.control("m1.w2").low
    box.setFocus()
    _APP.processEvents()
    assert _APP.focusWidget() is box, (window, tab.isVisible(), _APP.focusWidget())
    choose(tab, 5)
    _APP.processEvents()
    assert passes.made and _APP.focusWidget() is not box  # its panel is disabled during the pass
    passes.made[0].finish(applied=APPLIED)
    assert _APP.focusWidget() is box


def _shown(tab):
    window = tab.window()
    window.show()
    window.activateWindow()
    _APP.setActiveWindow(window)
    _APP.processEvents()


def test_the_field_ctrl_z_was_typed_in_has_the_focus_back_after_the_undo(passes, monkeypatch):
    """Nothing had it any more: the next Ctrl+Z went to no panel, and Tab started from the top of the dock."""
    ctrl, tab = automatic(passes, on=False)
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    box, held = tab.control("m1.w2").low, []

    def undo(module_id, project=None):
        held.append(_APP.focusWidget())
        return runner.RunReport(applied={}, stages=None)
    monkeypatch.setattr(runner, "undo", undo)
    _shown(tab)
    box.setFocus()
    for time in (1, 2):
        ctrl.run("m1", "undo")
        assert held == [None] * time and _APP.focusWidget() is box
    field = importlib.import_module(PKG + ".ui.widgets.check_field").CheckField(tab.control("m1.w2"), "field", "Types")
    search = QtWidgets.QLineEdit()
    field.set_content(search)
    field.show()
    field.showPopup()  # a window of its own, closed with its panel
    assert _APP.focusWidget() is search
    ctrl.run("m1", "undo")
    assert held == [None] * 3 and _APP.focusWidget() is field


@pytest.mark.parametrize("before", [True, False], ids=["before the pass", "during it"])
def test_the_focus_given_back_does_not_take_the_bar_from_the_section_opened_since(passes, before):
    """Opened during the pass, it keeps the keyboard too: with the focus in the field and the bar on the other section,
    Ctrl+Z took back the filter of that one, and a click in the field, which had the focus, did not open its panel."""
    ctrl, tab = automatic(passes, on=False)
    box = tab.control("m1.w2").low
    _shown(tab)
    box.setFocus()
    _APP.processEvents()
    assert ctrl.active_id() == "m1"
    if before:
        ctrl.section_opened("filtering")  # a click on its title, which takes no focus
    ctrl.run("m1", "filter", confirmed=True)
    ctrl.section_opened("filtering")
    passes.made[0].finish(applied=APPLIED)
    assert ctrl.active_id() is None and (_APP.focusWidget() is box) is before
    if not before:
        box.setFocus(support.QtCore.Qt.FocusReason.MouseFocusReason)
        _APP.processEvents()
        assert ctrl.active_id() == "m1"  # a click in it serves its panel again


def _wheel(widget):
    core, gui = support.QtCore, support.QtGui
    place = widget.rect().center()
    _APP.sendEvent(widget, gui.QWheelEvent(
        core.QPointF(place), core.QPointF(widget.mapToGlobal(place)), core.QPoint(0, -120), core.QPoint(0, -120),
        core.Qt.MouseButton.NoButton, core.Qt.KeyboardModifier.NoModifier, core.Qt.ScrollPhase.NoScrollPhase, False))


def test_the_wheel_changes_no_field_the_focus_was_given_back_to_after_filter(passes):
    """Filter clicked, the number typed before had the focus back, and a wheel turned over it changed it."""
    ctrl, tab = automatic(passes, on=False)
    box, keys = tab.control("m1.w2").low, support.QtCore.Qt.Key
    _shown(tab)
    box.setFocus()
    _APP.processEvents()
    choose(tab, 5)
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(applied=APPLIED)
    was = box.value()
    assert _APP.focusWidget() is box
    _wheel(box)
    assert box.value() == was
    QTest.keyClick(box, keys.Key_End)  # used again
    _wheel(box)
    assert box.value() != was


def test_the_wheel_goes_on_in_the_field_of_a_panel_that_filters_directly(passes):
    ctrl, tab = automatic(passes)
    box = tab.control("m1.w2").low
    _shown(tab)
    box.setFocus()
    choose(tab, 5)
    _APP.processEvents()
    passes.made[0].finish(applied=APPLIED)
    was = box.value()
    assert _APP.focusWidget() is box
    _wheel(box)
    assert box.value() != was


def test_a_button_clicked_is_not_framed_once_the_pass_it_starts_is_over(passes):
    ctrl, tab = automatic(passes)
    chain_module = importlib.import_module(PKG + ".ui.widgets.tab_chain")
    button, reasons = chain_module.KeyedButton("All", tab.control("m1.w2")), support.QtCore.Qt.FocusReason
    _shown(tab)
    for reason, framed in ((reasons.MouseFocusReason, False), (reasons.TabFocusReason, True)):
        tab.control("m1.w2").low.setFocus()
        button.setFocus(reason)
        ctrl.run("m1", "filter", confirmed=True)
        assert _APP.focusWidget() is None
        passes.made[-1].finish(applied=APPLIED)
        assert _APP.focusWidget() is button and button._framed is framed


def opened_applied(passes, monkeypatch, low=3):
    """A panel that applies by itself, opened with its layers holding its choice (a project saved, a dashboard of 5.1
    converted): no step in its history yet."""
    ctrl, tab = automatic(passes)
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    module = ctrl.modules()[0]
    module["rows"][1]["low"] = low
    module = dict(module, applied=APPLIED)
    module["applied_settings"] = fingerprint(module)
    ctrl.save(model.with_module(ctrl.modules(), module))
    steps = [0]
    monkeypatch.setattr(runner, "can_undo", lambda module_id: steps[0] > 0)
    runner._FIRST_ROWS.pop("m1", None)
    return ctrl, tab, runner, steps, module


def test_undo_of_the_first_pass_puts_back_the_rows_the_panel_opened_with(passes, monkeypatch):
    """Review of 2026-12-13 (G3): its first pass undone, the layers came back and the rows stayed on the choice undone
    (« Changes to apply · click Filter »): no pass before it said them."""
    ctrl, tab, runner, steps, opened = opened_applied(passes, monkeypatch)
    choose(tab, 5)
    _APP.processEvents()
    passes.made[0].finish(applied=APPLIED, settings=fingerprint(passes.state.data[0]))
    steps[0] = 1
    _APP.processEvents()

    def replay(module_id, redo, project=None):  # the history goes back before its only step: no pass to say the rows
        steps[0] = 0
        return runner.RunReport(applied=APPLIED, settings=opened["applied_settings"], stages=None)
    monkeypatch.setattr(runner, "_replay", replay)
    ctrl.run("m1", "undo")
    _APP.processEvents()
    module = passes.state.data[0]
    assert module["rows"][1]["low"] == 3 and tab.control("m1.w2").low.value() == 3
    assert module["applied_settings"] == fingerprint(module) and len(passes.made) == 1
    ctrl.refresh_status()
    assert "Changes to apply" not in tab._status.text()


def test_the_rows_of_before_the_first_pass_are_those_of_before_the_first_choice(passes, monkeypatch):
    ctrl, tab, runner, steps, opened = opened_applied(passes, monkeypatch)
    choose(tab, 5)
    choose(tab, 6)  # a second choice before the pass: not what the layers hold
    assert runner._FIRST_ROWS["m1"][1]["low"] == 3
    _APP.processEvents()
    passes.made[0].finish(applied=APPLIED, settings=fingerprint(passes.state.data[0]))
    steps[0] = 1
    _APP.processEvents()
    choose(tab, 8)  # the rows say what is applied, a step in the history: Undo has its pass to say them
    assert runner._FIRST_ROWS["m1"][1]["low"] == 3


def test_the_rows_of_a_panel_that_does_not_apply_by_itself_are_not_kept(passes, monkeypatch):
    ctrl, tab, runner, steps, opened = opened_applied(passes, monkeypatch)
    ctrl.set_direct(False)
    choose(tab, 5)
    assert "m1" not in runner._FIRST_ROWS


@pytest.mark.parametrize("report, before, after", [
    ({}, True, False),  # the first step undone: the rows of before it
    ({}, True, True),  # a step before it: its pass says the rows (none here)
    ({}, False, False),  # nothing to undo
    ({"skipped": {"Layer": "Changed since, left as is."}}, True, False),  # a layer left as it is
    ({"error": "FilterMate is busy."}, True, False),
])
def test_undo_hands_the_rows_of_before_the_first_step_only_when_it_undid_that_step(passes, monkeypatch, report,
                                                                                   before, after):
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    states = iter((before, after))
    monkeypatch.setattr(runner, "can_undo", lambda module_id: next(states))
    monkeypatch.setattr(runner, "_replay", lambda module_id, redo, project=None: runner.RunReport(**report))
    runner.hold_first_rows("m1", [{"id": "m1.w1", "low": 3}])
    try:
        rows = runner.undo("m1").rows
    finally:
        runner.forget("m1")
    assert rows == ([{"id": "m1.w1", "low": 3}] if (before, after, report) == (True, False, {}) else None)
    assert "m1" not in runner._FIRST_ROWS


def test_one_question_on_large_targets_at_a_time_and_it_is_known_while_it_is_open(passes, monkeypatch):
    """The Filter of the panels window waits while it is open (ui/layout/panels_banner.py, Banner._running): a second
    panel never starts its pass under it, and the answer is never refused for a pass already running."""
    ctrl, tab = automatic(passes, on=False)
    monkeypatch.setattr(ctrl, "_slow_targets", lambda module: ["Roads"])
    assert ctrl._confirming is None
    ctrl.run("m1", "filter")
    assert ctrl._confirming == "m1" and len(ctrl._menus) == 1 and not passes.made
    ctrl.run("m1", "filter")  # asked again while it is open: no second question
    assert len(ctrl._menus) == 1
    ctrl._menus[0].close()  # answered: Cancel, or Escape
    _APP.processEvents()
    assert ctrl._confirming is None and not passes.made


def test_the_passes_one_choice_asks_of_two_panels_run_one_after_the_other_as_one_step(passes, monkeypatch):
    """2026-12-18 (review): a choice the card of the other panel follows asks for the pass of both panels; each made
    its own step of Undo. The two passes share what they made (``DuoActions.asked``), read when each is over."""
    import types
    ctrl, tab = automatic(passes)
    modules = model.with_module(ctrl.modules(), model.copy_module(ctrl.modules(), "m1", "Second"))
    ctrl.save(model.changed_module(modules, "m2", auto=True))
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    made = {}
    monkeypatch.setattr(runner, "steps", lambda name: (made.get(name), None))
    monkeypatch.setattr(runner, "state_of", lambda module, _project: "changed")
    lot = {}
    ctrl._auto = {"m1": lot, "m2": lot}
    ctrl._auto_apply()
    assert len(passes.made) == 1 and ctrl._duos.lot("m1") is lot and list(ctrl._auto) == ["m2"]
    made["m1"] = types.SimpleNamespace(op_id=1)
    passes.made[-1].finish(applied=APPLIED, settings="0123456789abcdef")
    _APP.processEvents()
    assert len(passes.made) == 2 and ctrl._duos.lot("m2") is lot and ctrl._duos._groups == []
    made["m2"] = types.SimpleNamespace(op_id=2)
    passes.made[-1].finish(applied=APPLIED, settings="0123456789abcdef")
    _APP.processEvents()
    assert ctrl._duos._groups == [{"m1": 1, "m2": 2}] and ctrl._duos.lot("m2") is None and not ctrl._auto

