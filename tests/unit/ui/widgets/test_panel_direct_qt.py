"""« Filter directly », in the options of a panel: it and the panel it opens with filter at each choice
(ModulesController.set_direct), with the real controller and a fake pass."""
import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, QtWidgets, model

# The fixtures of the panels (pytest finds them in this module's names).
real_qt, host, passes = support.real_qt, support.host, support.passes

pytestmark = pytest.mark.unit
APPLIED = {"L": {"print": "p", "conditions": ['"n" >= 5'], "base": ""}}


@pytest.fixture
def duo(passes):
    """m1 above, m2 below, each with a range, opening together."""
    ctrl = passes.ctrl
    modules = model.changed_module(ctrl.modules(), "m1", place="top")
    modules = model.with_module(modules, model.copy_module(modules, "m1", "Second"))
    modules = model.changed_module(modules, "m2", place="bottom")
    ctrl.save(model.with_duo(modules, "m1", "m2"))
    return passes


def choose(ctrl, module_id, low):
    control = ctrl.tab(module_id).control(module_id + ".w2")
    control.low.setValue(low)
    control.flush()
    _APP.processEvents()


def autos(ctrl):
    return {module["id"]: bool(module.get("auto")) for module in ctrl.modules()}


def asked(ctrl, monkeypatch):
    """What is asked of ``run``, kept: (panel, command, auto, lot)."""
    plain, calls = ctrl.run, []

    def run(module_id, command, *args, **options):
        calls.append((module_id, command, options.get("auto", False), options.get("lot")))
        return plain(module_id, command, *args, **options)
    monkeypatch.setattr(ctrl, "run", run)
    return calls


def done(run):
    """The pass ends as PanelPass does: the layers hold what it applied, and the choices it applied are said."""
    plan = support.importlib.import_module(support.PKG + ".core.modules.apply_plan")
    run.finish(applied=APPLIED, settings=plan.settings(run.module))
    _APP.processEvents()


def layers_hold(monkeypatch):
    """The layers hold what the panels left on them (``runner.state_of`` reads real layers, there are none here)."""
    runner = support.importlib.import_module(support.PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "state_of", lambda module, _project=None: "applied" if module.get("applied") else "none")
    return runner


def test_it_is_the_option_of_the_two_panels_of_a_duo(duo):
    ctrl = duo.ctrl
    assert ctrl.direct("m1") == (["m1", "m2"], False) and ctrl.direct("m2") == (["m2", "m1"], False)
    assert ctrl.can_set_direct("m1")
    ctrl.set_direct("m1", True)
    assert autos(ctrl) == {"m1": True, "m2": True}
    assert ctrl.direct("m2") == (["m2", "m1"], True)
    assert not duo.made  # nothing waited: nothing to filter
    ctrl.set_direct("m2", False)
    assert autos(ctrl) == {"m1": False, "m2": False} and ctrl.direct("m1") == (["m1", "m2"], False)


def test_on_in_one_panel_only_it_reads_off_and_ticking_sets_both(duo):
    ctrl = duo.ctrl
    ctrl.save(model.changed_module(ctrl.modules(), "m2", auto=True))  # « Apply automatically » of a layout session
    assert ctrl.direct("m1") == (["m1", "m2"], False)
    ctrl.set_direct("m1", True)
    assert autos(ctrl) == {"m1": True, "m2": True}


def test_a_panel_of_no_duo_sets_itself_alone(duo):
    ctrl = duo.ctrl
    ctrl.save(model.with_duo(ctrl.modules(), "m1", ""))
    assert ctrl.direct("m1") == (["m1"], False)
    ctrl.set_direct("m1", True)
    assert autos(ctrl) == {"m1": True, "m2": False}
    assert ctrl.direct("gone") == ([], False) and not ctrl.can_set_direct("gone")
    ctrl.set_direct("gone", True)  # a panel removed meanwhile: nothing
    assert autos(ctrl) == {"m1": True, "m2": False}


def test_ticked_each_choice_filters_and_unticked_it_waits_for_filter_again(duo):
    ctrl = duo.ctrl
    ctrl.set_direct("m1", True)
    choose(ctrl, "m2", 5)
    (run,) = duo.made
    assert run.running and run.module["id"] == "m2" and run.module["rows"][1]["low"] == 5
    run.finish(applied=APPLIED)
    _APP.processEvents()
    ctrl.set_direct("m1", False)
    choose(ctrl, "m1", 3)
    choose(ctrl, "m2", 7)
    assert len(duo.made) == 1 and not ctrl._auto  # they wait for Filter, as before


def test_ticked_while_choices_wait_they_are_filtered_at_once_as_one_step(duo, monkeypatch):
    ctrl = duo.ctrl
    choose(ctrl, "m1", 3)
    choose(ctrl, "m2", 5)
    assert not duo.made
    calls = asked(ctrl, monkeypatch)
    ctrl.set_direct("m2", True)
    assert not duo.made  # after the click, not inside it
    _APP.processEvents()
    (first,) = duo.made
    first.finish(applied=APPLIED)
    _APP.processEvents()
    _APP.processEvents()
    assert sorted(run.module["id"] for run in duo.made) == ["m1", "m2"]
    assert [(name, command, auto) for name, command, auto, _lot in calls] == [
        (duo.made[0].module["id"], "filter", True), (duo.made[1].module["id"], "filter", True)]
    assert calls[0][3] is not None and calls[0][3] is calls[1][3]  # one lot: one step of Undo for both


def test_ticked_while_one_panel_waits_it_is_filtered_alone(duo, monkeypatch):
    ctrl = duo.ctrl
    choose(ctrl, "m2", 5)
    calls = asked(ctrl, monkeypatch)
    ctrl.set_direct("m1", True)
    _APP.processEvents()
    assert calls == [("m2", "filter", True, None)] and len(duo.made) == 1


@pytest.mark.parametrize("why, text", [
    ("edited", "Finish editing the panel first."),
    ("working", "Wait for filtering to finish."),
    ("readonly", "This project uses a newer custom panel format."),
])
def test_it_cannot_change_while_a_panel_is_edited_or_works_nor_in_a_project_it_cannot_write(duo, monkeypatch, why,
                                                                                            text):
    ctrl = duo.ctrl
    if why == "edited":
        monkeypatch.setattr(ctrl, "_panel_editing", lambda host: host == "module_m2")  # the mate, not the one asked
    elif why == "working":
        ctrl._feedback = object()
    else:
        duo.state.writable = False
    try:
        assert not ctrl.can_set_direct("m1")
        with pytest.raises(model.ModuleError, match=text):
            ctrl.set_direct("m1", True)
        assert autos(ctrl) == {"m1": False, "m2": False}
        menu = QtWidgets.QMenu()
        action = ctrl.fill_direct(menu, "m1")
        assert not action.isEnabled() and action.toolTip() == text
        menu.deleteLater()
    finally:
        ctrl._feedback = None


def test_the_entry_of_the_menu_is_a_tick_that_names_both_panels(duo):
    ctrl = duo.ctrl
    menu = QtWidgets.QMenu()
    action = ctrl.fill_direct(menu, "m1")
    assert action.objectName() == "action_panel_direct" and action.text() == "Filter directly"
    assert action.isCheckable() and not action.isChecked() and action.isEnabled()
    assert action.toolTip() == "Each choice in “Zones” and “Second” filters at once, without the Filter button."
    assert menu.toolTipsVisible()
    action.trigger()
    assert autos(ctrl) == {"m1": True, "m2": True}
    again = QtWidgets.QMenu()
    ticked = ctrl.fill_direct(again, "m2")
    assert ticked.isChecked()
    ticked.trigger()
    assert autos(ctrl) == {"m1": False, "m2": False}
    ctrl.save(model.with_duo(ctrl.modules(), "m1", ""))
    alone = QtWidgets.QMenu()
    assert ctrl.fill_direct(alone, "m1").toolTip() == "Each choice in “Zones” filters at once, without the Filter button."
    assert ctrl.fill_direct(alone, "gone") is None
    for held in (menu, again, alone):
        held.deleteLater()


def test_a_refusal_met_at_the_click_is_said_by_the_panel(duo, monkeypatch):
    """The menu was opened, then a pass started: the click changes nothing and the panel says why."""
    ctrl = duo.ctrl
    menu = QtWidgets.QMenu()
    action = ctrl.fill_direct(menu, "m1")
    ctrl._feedback = object()
    try:
        action.trigger()
    finally:
        ctrl._feedback = None
    assert autos(ctrl) == {"m1": False, "m2": False}
    assert ctrl.tab("m1")._status.text() == "Wait for filtering to finish."
    menu.deleteLater()


def test_ticked_the_selection_its_choices_made_is_dropped(duo):
    ctrl = duo.ctrl
    duo_driver = ctrl._driver
    duo_driver.drop_selection.reset_mock()
    ctrl.set_direct("m1", True)
    assert sorted(call.args[0] for call in duo_driver.drop_selection.call_args_list) == ["module_m1", "module_m2"]
    duo_driver.drop_selection.reset_mock()
    ctrl.set_direct("m1", False)
    assert not duo_driver.drop_selection.called


def test_filter_is_off_while_nothing_waits_in_panels_that_filter_directly(duo, monkeypatch):
    """The mockup has no Filter in a duo that filters directly (« rien à valider »): the button is there for what
    waits, and off the rest of the time; Undo, Compare and Unfilter stay."""
    layers_hold(monkeypatch)
    ctrl = duo.ctrl
    ctrl.section_opened("module_m1")
    assert ctrl.action_states()["filter"] is True and not ctrl.direct_idle()  # they wait for Filter: as before
    ctrl.set_direct("m1", True)
    _APP.processEvents()
    assert ctrl.action_states()["filter"] is False and ctrl.direct_idle()
    choose(ctrl, "m2", 5)
    (run,) = duo.made
    assert run.running and ctrl.action_states()["filter"] is False  # busy: off, whatever waits
    done(run)
    assert ctrl.action_states()["filter"] is False and ctrl.direct_idle()  # filtered: nothing waits
    assert ctrl.action_states()["unfilter"] is True  # what it filtered can be taken back
    ctrl.set_direct("m1", False)
    assert ctrl.action_states()["filter"] is True and not ctrl.direct_idle()


def test_filter_is_on_in_panels_that_filter_directly_while_a_choice_waits(duo, monkeypatch):
    ctrl = duo.ctrl
    ctrl.section_opened("module_m1")
    ctrl.set_direct("m1", True)
    _APP.processEvents()
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *_args: None)  # the choice is kept waiting: a slow panel
    choose(ctrl, "m2", 5)
    assert not duo.made
    assert ctrl.action_states()["filter"] is True and not ctrl.direct_idle()


def test_a_panel_that_waits_for_filter_keeps_the_button_when_its_mate_filters_directly(duo):
    ctrl = duo.ctrl
    ctrl.section_opened("module_m1")
    ctrl.save(model.changed_module(ctrl.modules(), "m1", auto=True))  # one of the two only, as the old command did
    assert ctrl.action_states()["filter"] is True and not ctrl.direct_idle()


def test_ticked_while_both_wait_the_panel_of_a_spatial_filter_goes_first(duo, monkeypatch):
    """A spatial filter takes its targets over: run last, it took off the conditions the other panel had just
    written, without a word (the review of 18/12/2026). The order of Filter of the bar, whichever menu was used."""
    ctrl = duo.ctrl
    choose(ctrl, "m1", 3)
    choose(ctrl, "m2", 5)
    monkeypatch.setattr(support.controller_module, "takes_over",
                        lambda rows: any(row["id"].startswith("m2.") for row in rows))
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *_args: None)
    ctrl.set_direct("m1", True)  # from the menu of the other panel: it would have gone first
    assert list(ctrl._auto) == ["m2", "m1"]


def test_ticked_a_pass_that_already_waits_keeps_its_step_of_undo(duo, monkeypatch):
    ctrl = duo.ctrl
    ctrl.save(model.changed_module(ctrl.modules(), "m1", auto=True))
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *_args: None)
    choose(ctrl, "m2", 5)
    lot = {"mark": 1}
    ctrl._auto["m1"] = lot  # a pass of the panel that filtered by itself already, waiting its turn with its lot
    monkeypatch.setattr(ctrl._duos, "_waits", lambda module: True)
    ctrl.set_direct("m2", True)
    assert ctrl._auto["m1"] is lot and ctrl._auto["m2"] is lot  # one step for Undo, not two


def test_unticked_a_pass_that_waited_its_turn_is_dropped_and_the_choice_waits_for_filter(duo, monkeypatch):
    ctrl = duo.ctrl
    ctrl.set_direct("m1", True)
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *_args: None)
    choose(ctrl, "m2", 5)
    assert "m2" in ctrl._auto and not duo.made
    asked = []
    monkeypatch.setattr(ctrl._driver, "reselect", lambda: asked.append(True))
    ctrl.set_direct("m1", False)
    assert not ctrl._auto and asked == [True]  # what waits again is selected on the map again
    _APP.processEvents()
    assert not duo.made


def test_filter_is_on_in_panels_that_filter_directly_whose_layers_lost_their_filter(duo, monkeypatch):
    """FILTERING, the agent or a spatial filter of the other panel took the filter off: Filter gives it back, as it
    always did; off, the only way was to change a choice (the review of 18/12/2026)."""
    runner = layers_hold(monkeypatch)
    ctrl = duo.ctrl
    ctrl.section_opened("module_m1")
    ctrl.set_direct("m1", True)
    choose(ctrl, "m2", 5)
    (run,) = duo.made
    done(run)
    assert ctrl.action_states()["filter"] is False and ctrl.direct_idle()
    monkeypatch.setattr(runner, "state_of", lambda module, _project=None: "changed" if module["id"] == "m2" else "none")
    assert ctrl.action_states()["filter"] is True and not ctrl.direct_idle()


def test_nothing_changes_while_the_panels_load(duo):
    ctrl = duo.ctrl
    ctrl._loading = True
    try:
        ctrl.set_direct("m1", True)
    finally:
        ctrl._loading = False
    assert autos(ctrl) == {"m1": False, "m2": False} and not ctrl._auto


@pytest.fixture
def around(duo, monkeypatch):
    """m2 reads what m1 keeps (the duo « around », ``apply_plan.follows``), both filtering directly, m2 applied."""
    layers_hold(monkeypatch)
    monkeypatch.setattr(support.controller_module, "follows",
                        lambda rows, others: bool(rows) and rows[0]["id"].startswith("m2.")
                        and bool(others) and others[0]["id"].startswith("m1."))
    ctrl = duo.ctrl
    ctrl.set_direct("m1", True)
    _APP.processEvents()
    choose(ctrl, "m2", 5)
    done(duo.made[-1])
    return duo


def test_a_choice_above_filters_again_the_panel_that_reads_what_it_keeps(around, monkeypatch):
    """Directly too, the layers around what is chosen above follow each choice there, in one step of Undo with it
    (the review of 18/12/2026): m2 did not change, its pass reads again what m1 keeps."""
    ctrl = around.ctrl
    calls = asked(ctrl, monkeypatch)
    before = len(around.made)
    choose(ctrl, "m1", 3)
    _APP.processEvents()
    (first,) = around.made[before:]
    assert first.module["id"] == "m1"
    done(first)
    _APP.processEvents()
    assert [run.module["id"] for run in around.made[before:]] == ["m1", "m2"]
    assert [(name, auto) for name, _command, auto, _lot in calls] == [("m1", True), ("m2", True)]
    assert calls[0][3] is not None and calls[0][3] is calls[1][3]  # one lot: one step of Undo for both
    done(around.made[-1])
    choose(ctrl, "m2", 6)  # a choice below: its own pass, alone
    _APP.processEvents()
    assert [run.module["id"] for run in around.made[before:]] == ["m1", "m2", "m2"]


def test_the_panel_that_follows_does_not_run_after_a_pass_that_failed(around, monkeypatch):
    ctrl = around.ctrl
    before = len(around.made)
    choose(ctrl, "m1", 3)
    _APP.processEvents()
    (first,) = around.made[before:]
    first.finish(error="The selection of 'Places' keeps no feature: nothing was filtered.")
    _APP.processEvents()
    _APP.processEvents()
    assert [run.module["id"] for run in around.made[before:]] == ["m1"] and "m2" not in ctrl._auto
