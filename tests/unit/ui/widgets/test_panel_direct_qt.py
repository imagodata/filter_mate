"""« Filter directly », one option for the whole dock, in the options of each panel and of EXPLORING and FILTERING:
every panel filters at each choice (ModulesController.set_direct), with the real controller and a fake pass."""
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


def test_it_is_one_option_for_every_panel_of_the_dock(duo):
    """Simon, 18/12/2026: « Une seule pour le dock », as the mockup has it; kept with the project."""
    ctrl = duo.ctrl
    modules = model.with_module(ctrl.modules(), model.copy_module(ctrl.modules(), "m1", "Third", place="bottom"))
    ctrl.save(model.with_duo(modules, "m1", "m2"))  # a panel of no duo too
    assert ctrl.direct() == (["m1", "m2", "m3"], False) and ctrl.can_set_direct()
    ctrl.set_direct(True)
    assert autos(ctrl) == {"m1": True, "m2": True, "m3": True} and duo.state.direct is True
    assert ctrl.direct() == (["m1", "m2", "m3"], True)
    assert not duo.made  # nothing waited: nothing to filter
    ctrl.set_direct(False)
    assert autos(ctrl) == {"m1": False, "m2": False, "m3": False} and duo.state.direct is False


def test_a_project_of_before_says_on_when_one_of_its_panels_filtered_by_itself(duo):
    """No entry for the option: the panels had it one by one before 18/12/2026. One that applied by itself is the
    option on, for every panel (one truth, the review of 18/12/2026); read only, nothing is written at the opening."""
    ctrl, state = duo.ctrl, duo.state
    state.data = [dict(tab, auto=True) if tab["id"] == "m2" else tab for tab in state.data]
    ctrl.reload()
    writes = state.writes
    assert ctrl.direct() == (["m1", "m2"], True) and state.direct is None
    menu = QtWidgets.QMenu()
    assert ctrl.fill_direct(menu, "m1").isChecked()
    assert autos(ctrl) == {"m1": True, "m2": True} and state.writes == writes
    ctrl.set_direct(False)
    assert autos(ctrl) == {"m1": False, "m2": False} and state.direct is False
    assert not any(tab.get("auto") for tab in state.data)  # written as it is, for a version of before
    menu.deleteLater()


def test_a_panel_given_its_own_auto_does_what_the_dock_says(duo):
    """An agent, a session undone or discarded, a version of before: whatever a panel is given, it does what « Filter
    directly » of the dock says."""
    ctrl, state = duo.ctrl, duo.state
    ctrl.save(model.changed_module(ctrl.modules(), "m1", auto=True))
    assert autos(ctrl) == {"m1": False, "m2": False} and not any(tab.get("auto") for tab in state.data)
    ctrl.set_direct(True)
    ctrl.save(model.changed_module(ctrl.modules(), "m1", auto=False))
    assert autos(ctrl) == {"m1": True, "m2": True}
    state.data = [{key: value for key, value in tab.items() if key != "auto"} for tab in state.data]  # written by another
    assert autos(ctrl) == {"m1": True, "m2": True}


def test_an_option_the_project_did_not_take_changes_nothing(duo):
    ctrl, state = duo.ctrl, duo.state
    state.taken = False
    writes = state.writes
    with pytest.raises(model.ModuleError, match="The custom panels could not be saved in this project."):
        ctrl.set_direct(True)
    assert autos(ctrl) == {"m1": False, "m2": False} and state.direct is None and state.writes == writes


def test_the_entry_is_greyed_while_the_panels_load(duo):
    ctrl = duo.ctrl
    menu = QtWidgets.QMenu()
    ctrl._loading = True
    try:
        assert not ctrl.fill_direct(menu, "m1").isEnabled() and not ctrl.fill_direct(menu).isEnabled()
    finally:
        ctrl._loading = False
    assert ctrl.fill_direct(menu).isEnabled()
    menu.deleteLater()


def test_a_panel_made_while_it_is_on_filters_at_each_choice_too(duo):
    ctrl = duo.ctrl
    ctrl.set_direct(True)
    made = ctrl.create("Third", allow_empty=True)
    copied = ctrl.create("Fourth", source_id="m1")
    assert autos(ctrl) == {"m1": True, "m2": True, made: True, copied: True}
    ctrl.set_direct(False)
    later = ctrl.create("Fifth", allow_empty=True)
    assert autos(ctrl)[later] is False
    ctrl.save(model.changed_module(ctrl.modules(), "m1", title="Renamed"))  # a panel there before: as it is
    assert autos(ctrl)["m1"] is False


def test_with_no_panel_it_is_kept_for_exploring_and_the_panels_to_come(duo):
    ctrl = duo.ctrl
    duo.state.data = []
    ctrl.reload()
    assert ctrl.direct() == ([], False)
    writes = duo.state.writes
    ctrl.set_direct(True)
    assert duo.state.direct is True and duo.state.writes == writes  # no panel written
    menu = QtWidgets.QMenu()
    assert ctrl.fill_direct(menu).isChecked()
    menu.deleteLater()


def test_ticked_each_choice_filters_and_unticked_it_waits_for_filter_again(duo):
    ctrl = duo.ctrl
    ctrl.set_direct(True)
    choose(ctrl, "m2", 5)
    (run,) = duo.made
    assert run.running and run.module["id"] == "m2" and run.module["rows"][1]["low"] == 5
    run.finish(applied=APPLIED)
    _APP.processEvents()
    ctrl.set_direct(False)
    choose(ctrl, "m1", 3)
    choose(ctrl, "m2", 7)
    assert len(duo.made) == 1 and not ctrl._auto  # they wait for Filter, as before


def test_ticked_while_choices_wait_they_are_filtered_at_once_as_one_step(duo, monkeypatch):
    ctrl = duo.ctrl
    choose(ctrl, "m1", 3)
    choose(ctrl, "m2", 5)
    assert not duo.made
    calls = asked(ctrl, monkeypatch)
    ctrl.set_direct(True)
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
    ctrl.set_direct(True)
    _APP.processEvents()
    assert calls == [("m2", "filter", True, None)] and len(duo.made) == 1


@pytest.mark.parametrize("why, text", [
    ("edited", "Finish editing the panel first."),
    ("working", "Wait for filtering to finish."),
    ("readonly", "This project uses a newer custom panel format."),
])
def test_it_cannot_change_while_a_layout_is_edited_or_a_panel_works_nor_in_a_project_it_cannot_write(
        duo, monkeypatch, why, text):
    ctrl = duo.ctrl
    if why == "edited":  # any layout session: the option is the one of every panel, and Discard gives the panels back
        monkeypatch.setattr(duo.dock, "_fm_layout_editor", support.types.SimpleNamespace(
            editing=True, is_editing=lambda host: False), raising=False)
    elif why == "working":
        ctrl._feedback = object()
    else:
        duo.state.writable = False
    try:
        assert not ctrl.can_set_direct()
        with pytest.raises(model.ModuleError, match=text):
            ctrl.set_direct(True)
        assert autos(ctrl) == {"m1": False, "m2": False} and not duo.state.direct
        menu = QtWidgets.QMenu()
        action = ctrl.fill_direct(menu, "m1")
        assert not action.isEnabled() and action.toolTip() == text
        assert not ctrl.fill_direct(menu).isEnabled()  # EXPLORING and FILTERING: the same
        menu.deleteLater()
    finally:
        ctrl._feedback = None


def test_the_entry_of_the_menu_is_the_same_tick_in_every_menu(duo):
    ctrl = duo.ctrl
    menu = QtWidgets.QMenu()
    action = ctrl.fill_direct(menu, "m1")
    assert action.objectName() == "action_panel_direct" and action.text() == "Filter directly"
    assert action.isCheckable() and not action.isChecked() and action.isEnabled()
    assert action.toolTip() == ("Each choice filters at once, without the Filter button: in the panels, and in "
                                "EXPLORING while FILTERING is beside it.")
    assert menu.toolTipsVisible()
    action.trigger()
    assert autos(ctrl) == {"m1": True, "m2": True} and duo.state.direct is True
    again, native = QtWidgets.QMenu(), QtWidgets.QMenu()
    assert ctrl.fill_direct(again, "m2").isChecked()
    ticked = ctrl.fill_direct(native)  # the menu of EXPLORING or FILTERING
    assert ticked.isChecked() and ticked.toolTip() == action.toolTip()
    ticked.trigger()
    assert autos(ctrl) == {"m1": False, "m2": False} and duo.state.direct is False
    for held in (menu, again, native):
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
    assert autos(ctrl) == {"m1": False, "m2": False} and not duo.state.direct
    assert ctrl.tab("m1")._status.text() == "Wait for filtering to finish."
    menu.deleteLater()


def test_a_refusal_met_at_the_click_in_exploring_is_said_in_the_message_bar(duo, monkeypatch):
    ctrl = duo.ctrl
    said = []
    feedback = support.importlib.import_module(support.PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    menu = QtWidgets.QMenu()
    action = ctrl.fill_direct(menu)
    ctrl._feedback = object()
    try:
        action.trigger()
    finally:
        ctrl._feedback = None
    assert said == ["Wait for filtering to finish."] and not duo.state.direct
    menu.deleteLater()


def test_exploring_and_filtering_say_and_set_filter_through_the_dock(duo, monkeypatch):
    """With no panel of its own on the bar, the hub of Filter asks EXPLORING (ui/controllers/native_direct.py)."""
    ctrl = duo.ctrl
    ctrl.section_opened("filtering")
    assert ctrl.active_id() is None and not ctrl.direct_idle()  # no native mode here: never idle
    native = support.types.SimpleNamespace(idle=lambda: True, sync_filter=support.Mock(), retire=support.Mock())
    monkeypatch.setattr(duo.dock, "_fm_direct", native, raising=False)
    assert ctrl.direct_idle()
    assert ctrl.update_actions() is False and native.sync_filter.call_count == 1
    ctrl.section_opened("module_m1")
    native.sync_filter.reset_mock()
    ctrl.update_actions()
    assert not native.sync_filter.called  # a panel of its own has the bar


def test_ticked_the_selection_its_choices_made_is_dropped(duo):
    ctrl = duo.ctrl
    duo_driver = ctrl._driver
    duo_driver.drop_selection.reset_mock()
    ctrl.set_direct(True)
    assert sorted(call.args[0] for call in duo_driver.drop_selection.call_args_list) == ["module_m1", "module_m2"]
    duo_driver.drop_selection.reset_mock()
    ctrl.set_direct(False)
    assert not duo_driver.drop_selection.called


def test_filter_is_off_while_nothing_waits_in_panels_that_filter_directly(duo, monkeypatch):
    """The mockup has no Filter in a duo that filters directly (« rien à valider »): the button is there for what
    waits, and off the rest of the time; Undo, Compare and Unfilter stay."""
    layers_hold(monkeypatch)
    ctrl = duo.ctrl
    ctrl.section_opened("module_m1")
    assert ctrl.action_states()["filter"] is True and not ctrl.direct_idle()  # they wait for Filter: as before
    ctrl.set_direct(True)
    _APP.processEvents()
    assert ctrl.action_states()["filter"] is False and ctrl.direct_idle()
    choose(ctrl, "m2", 5)
    (run,) = duo.made
    assert run.running and ctrl.action_states()["filter"] is False  # busy: off, whatever waits
    done(run)
    assert ctrl.action_states()["filter"] is False and ctrl.direct_idle()  # filtered: nothing waits
    assert ctrl.action_states()["unfilter"] is True  # what it filtered can be taken back
    ctrl.set_direct(False)
    assert ctrl.action_states()["filter"] is True and not ctrl.direct_idle()


def test_filter_is_on_in_panels_that_filter_directly_while_a_choice_waits(duo, monkeypatch):
    ctrl = duo.ctrl
    ctrl.section_opened("module_m1")
    ctrl.set_direct(True)
    _APP.processEvents()
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *_args: None)  # the choice is kept waiting: a slow panel
    choose(ctrl, "m2", 5)
    assert not duo.made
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
    ctrl.set_direct(True)
    assert list(ctrl._auto) == ["m2", "m1"]


def test_ticked_a_pass_that_already_waits_keeps_its_step_of_undo(duo, monkeypatch):
    ctrl = duo.ctrl
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *_args: None)
    choose(ctrl, "m2", 5)
    lot = {"mark": 1}
    ctrl._auto["m1"] = lot  # a pass of the panel that filtered by itself already, waiting its turn with its lot
    monkeypatch.setattr(ctrl._duos, "_waits", lambda module: True)
    ctrl.set_direct(True)
    assert ctrl._auto["m1"] is lot and ctrl._auto["m2"] is lot  # one step for Undo, not two


def test_ticked_panels_of_two_duos_on_one_layer_are_filtered_spatial_first_in_one_step(duo, monkeypatch):
    """Four panels of two duos, on the same layer, each with a choice that waits: ticked, every one is filtered, the
    one of a spatial filter first (``takes_over``), in one step of Undo (the review of 18/12/2026)."""
    ctrl = duo.ctrl
    modules = ctrl.modules()
    modules = model.with_module(modules, model.copy_module(modules, "m1", "Third", place="top"))
    modules = model.with_module(modules, model.copy_module(modules, "m1", "Fourth", place="bottom"))
    ctrl.save(model.with_duo(modules, "m3", "m4"))
    for name, low in (("m1", 3), ("m2", 5), ("m3", 4), ("m4", 6)):
        choose(ctrl, name, low)
    assert not duo.made
    monkeypatch.setattr(support.controller_module, "takes_over",
                        lambda rows: any(row["id"].startswith("m3.") for row in rows))
    calls = asked(ctrl, monkeypatch)
    ctrl.set_direct(True)
    for _turn in range(8):  # each pass ends, the next one starts
        _APP.processEvents()
        if duo.made and duo.made[-1].running:
            duo.made[-1].finish(applied=APPLIED)
    _APP.processEvents()
    assert [run.module["id"] for run in duo.made] == ["m3", "m1", "m2", "m4"]
    assert [(name, command, auto) for name, command, auto, _lot in calls] == [
        ("m3", "filter", True), ("m1", "filter", True), ("m2", "filter", True), ("m4", "filter", True)]
    assert calls[0][3] is not None and all(lot is calls[0][3] for *_rest, lot in calls)  # one step of Undo


def test_unticked_a_pass_that_waited_its_turn_is_dropped_and_the_choice_waits_for_filter(duo, monkeypatch):
    ctrl = duo.ctrl
    ctrl.set_direct(True)
    monkeypatch.setattr(ctrl._auto_timer, "start", lambda *_args: None)
    choose(ctrl, "m2", 5)
    assert "m2" in ctrl._auto and not duo.made
    asked = []
    monkeypatch.setattr(ctrl._driver, "reselect", lambda: asked.append(True))
    ctrl.set_direct(False)
    assert not ctrl._auto and asked == [True]  # what waits again is selected on the map again
    _APP.processEvents()
    assert not duo.made


def test_filter_is_on_in_panels_that_filter_directly_whose_layers_lost_their_filter(duo, monkeypatch):
    """FILTERING, the agent or a spatial filter of the other panel took the filter off: Filter gives it back, as it
    always did; off, the only way was to change a choice (the review of 18/12/2026)."""
    runner = layers_hold(monkeypatch)
    ctrl = duo.ctrl
    ctrl.section_opened("module_m1")
    ctrl.set_direct(True)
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
        ctrl.set_direct(True)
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
