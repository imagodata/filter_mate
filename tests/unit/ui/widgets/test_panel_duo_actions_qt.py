"""The action bar and the two panels of a duo (ui/controllers/panel_duos.py), with the real controller."""
import importlib
import os
import types

import pytest

from . import test_module_tab_qt as support
from .test_module_tab_qt import _APP, PKG, kinds, model

real_qt, host, passes = support.real_qt, support.host, support.passes
pytestmark = pytest.mark.unit


class Histories:
    """The history of each panel, as the runner gives it: ``done`` and ``undone``, the operation to take last."""

    def __init__(self):
        self.done, self.undone, self.number = {}, {}, 0

    def add(self, name):
        self.number += 1
        self.done.setdefault(name, []).append(types.SimpleNamespace(op_id=self.number, description=f"step of {name}"))
        self.undone[name] = []

    def steps(self, name):
        return (self.done.get(name) or [None])[-1], (self.undone.get(name) or [None])[-1]

    def stacks(self, name):
        return self.done.get(name, []), self.undone.get(name, [])


@pytest.fixture
def duo(passes, monkeypatch):
    """m1 above, m2 below, each with a range; ``duo.ran``: what was asked of each panel."""
    ctrl = passes.ctrl
    modules = model.changed_module(ctrl.modules(), "m1", place="top")
    modules = model.with_module(modules, model.copy_module(modules, "m1", "Second"))
    modules = model.changed_module(modules, "m2", place="bottom")
    ctrl.save(model.with_duo(modules, "m1", "m2"))
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    history, ran, states = Histories(), [], {"m1": "none", "m2": "none"}
    told, failing = {}, {}  # what each panel was told the others of its click held; {panel: its error}
    monkeypatch.setattr(runner, "steps", history.steps)
    monkeypatch.setattr(runner, "stacks", history.stacks)
    monkeypatch.setattr(runner, "state_of", lambda module, _project: states.get(module["id"], "none"))

    def run(module_id, command, confirmed=False, only=None, whole=(), released=None):
        ran.append((module_id, command) if only is None else (module_id, command, sorted(only), sorted(whole)))
        if released is not None:
            told[module_id] = released
        if module_id in failing:
            return types.SimpleNamespace(error=failing[module_id])
        if command == "filter":
            history.add(module_id)
        elif command == "unfilter":
            history.add(module_id)
        else:
            source, other = ((history.done, history.undone) if command == "undo" else (history.undone, history.done))
            other.setdefault(module_id, []).append(source[module_id].pop())
        return types.SimpleNamespace(error="")
    monkeypatch.setattr(ctrl, "run", run)
    return types.SimpleNamespace(ctrl=ctrl, ran=ran, history=history, states=states, passes=passes, told=told,
                                 failing=failing)


def choose(duo, module_id, low):
    control = duo.ctrl.tab(module_id).control(module_id + ".w2")
    control.low.setValue(low)
    control.flush()
    _APP.processEvents()


def test_filter_applies_what_waits_in_both_panels_and_undo_takes_both_steps(duo):
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    duo.ctrl.act("m2", "filter")
    assert sorted(duo.ran) == [("m1", "filter"), ("m2", "filter")]
    assert duo.ctrl._duos.clicks("m1") == (1, 0)
    duo.ran.clear()
    duo.ctrl.act("m1", "undo")
    assert duo.ran == [("m2", "undo"), ("m1", "undo")]  # the last one applied first
    duo.ran.clear()
    duo.ctrl.act("m1", "redo")
    assert duo.ran == [("m1", "redo"), ("m2", "redo")]


def test_undo_and_redo_walk_the_steps_of_every_panel_whichever_is_open(duo, monkeypatch):
    """2026-12-17: a filter made in a panel could not be taken back from the panel gone to."""
    modules = duo.ctrl.modules()
    duo.ctrl.save(model.changed_module(model.with_module(modules, model.copy_module(modules, "m1", "Third")), "m3",
                                       place="top"))
    duo.history.add("m1")
    assert duo.ctrl._duos.walked("m3") == ["m1", "m2", "m3"]
    assert duo.ctrl._duos.clicks("m3") == (1, 0) and duo.ctrl._duos.clicks(None) == (1, 0)
    duo.ctrl.act("m3", "undo")
    assert duo.ran == [("m1", "undo")]
    duo.ctrl.act(None, "redo")  # EXPLORING and FILTERING open
    assert duo.ran == [("m1", "undo"), ("m1", "redo")]
    monkeypatch.setattr(duo.ctrl, "_panel_editing", lambda key: key == "module_m1")
    assert duo.ctrl._duos.walked("m3") == ["m2", "m3"] and duo.ctrl._duos.walked("m1") == ["m1"]


def test_what_was_undone_before_another_filter_is_not_done_again_after_it(duo):
    """2026-12-18: filter in m1, undo, filter in m2, undo: Redo put back the filter of m1, not the last one undone."""
    steps = duo.ctrl._duos.steps
    duo.history.add("m1")
    assert steps(["m1", "m2"]) == (["m1"], [])
    duo.ctrl.act("m1", "undo")
    assert steps(["m1", "m2"]) == ([], ["m1"])
    duo.history.add("m2")
    assert steps(["m1", "m2"]) == (["m2"], []) and duo.ctrl._duos.clicks("m1") == (1, 0)
    duo.ctrl.act("m1", "undo")
    assert steps(["m1", "m2"]) == ([], ["m2"]) and duo.ctrl._duos.clicks("m1") == (0, 1)
    duo.ctrl.act("m1", "redo")
    assert steps(["m1", "m2"]) == (["m2"], [])


def test_steps_undone_one_after_the_other_are_done_again_in_their_order(duo):
    steps = duo.ctrl._duos.steps
    duo.history.add("m1")
    steps(["m1", "m2"])
    duo.history.add("m2")
    steps(["m1", "m2"])
    duo.ctrl.act("m1", "undo")
    duo.ctrl.act("m1", "undo")
    assert steps(["m1", "m2"]) == ([], ["m1"]) and duo.ctrl._duos.clicks("m1") == (0, 2)
    duo.ctrl.act("m1", "redo")
    assert steps(["m1", "m2"]) == (["m1"], ["m2"])


def test_filter_leaves_a_panel_whose_choices_did_not_change(duo):
    choose(duo, "m2", 5)
    duo.ctrl.act("m1", "filter")
    assert duo.ran == [("m2", "filter")]


@pytest.fixture
def around(monkeypatch):
    """m2 below is a spatial filter that reads what m1 above keeps (the duo « around » of ``ready_duos``)."""
    def follows(rows, others):
        return bool(rows) and rows[0]["id"].startswith("m2.") and bool(others) and others[0]["id"].startswith("m1.")
    plan = importlib.import_module(PKG + ".core.modules.apply_plan")
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.controllers.panel_duos"), "follows", follows)
    monkeypatch.setattr(plan, "follows", follows)
    monkeypatch.setattr(plan, "takes_over", lambda rows: bool(rows) and rows[0]["id"].startswith("m2."))


def test_a_spatial_filter_from_what_the_other_panel_keeps_goes_after_it(duo, around):
    """2026-12-18: the amenities of a type chosen above, the layers within 150 m of them below. A spatial filter that
    chooses goes first, as it takes its targets over: here it read every amenity, before the choice above."""
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    duo.ctrl.act("m2", "filter")
    assert duo.ran == [("m1", "filter"), ("m2", "filter")]


def test_a_spatial_filter_from_what_the_other_panel_keeps_follows_each_of_its_passes(duo, around):
    """Another type chosen above, nothing new below: the layers around are filtered again, around the new ones."""
    choose(duo, "m1", 3)
    duo.ctrl.act("m1", "filter")
    assert duo.ran == [("m1", "filter"), ("m2", "filter")]


def test_the_second_panel_waits_for_the_first_one_to_be_over(duo, monkeypatch):
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    plain = duo.ctrl.run
    feedback = object()

    def slow(module_id, command, confirmed=False):
        result = plain(module_id, command)
        if len(duo.ran) == 1:
            duo.ctrl._feedback = feedback  # its operation goes on
        return result
    monkeypatch.setattr(duo.ctrl, "run", slow)
    duo.ctrl.act("m1", "filter")
    assert len(duo.ran) == 1 and duo.ctrl._duos.running
    duo.ctrl.act("m1", "filter")  # a second click meanwhile
    assert len(duo.ran) == 1
    duo.ctrl._feedback = None
    duo.ctrl._duos.over()
    _APP.processEvents()
    _APP.processEvents()
    assert len(duo.ran) == 2 and not duo.ctrl._duos.running
    assert duo.ctrl._duos.clicks("m1") == (1, 0)


def test_a_canceled_filter_leaves_the_other_panel_alone(duo, monkeypatch):
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    plain = duo.ctrl.run

    def slow(module_id, command, confirmed=False):
        duo.ctrl._feedback = object()
        return plain(module_id, command)
    monkeypatch.setattr(duo.ctrl, "run", slow)
    duo.ctrl.act("m1", "filter")
    duo.ctrl._feedback = None
    duo.ctrl._duos.over(canceled=True)
    _APP.processEvents()
    assert len(duo.ran) == 1 and not duo.ctrl._duos.running


def test_unfilter_takes_back_both_the_newest_first(duo):
    for name in ("m1", "m2"):
        duo.history.add(name)
    modules = [dict(module, applied={"L": {"print": "p", "conditions": [], "base": ""}}) for module in duo.ctrl.modules()]
    duo.ctrl.save(modules)
    duo.ctrl.act("m1", "unfilter")
    assert duo.ran == [("m2", "unfilter"), ("m1", "unfilter")]
    duo.ran.clear()
    duo.ctrl.act("m1", "undo")  # one click gives both back
    assert [name for name, command in duo.ran if command == "undo"] == ["m1", "m2"]


def test_a_panel_of_no_duo_acts_alone(duo):
    duo.ctrl.save(model.with_duo(duo.ctrl.modules(), "m1", ""))
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    duo.ctrl.act("m1", "filter")
    assert duo.ran == [("m1", "filter")]


def test_a_filter_that_fails_leaves_the_other_panel_alone(duo, monkeypatch):
    """The panel says why; its mate filtered alone would show a result nobody asked for."""
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    plain = duo.ctrl.run

    def slow(module_id, command, confirmed=False):
        duo.ctrl._feedback = object()
        return plain(module_id, command)
    monkeypatch.setattr(duo.ctrl, "run", slow)
    duo.ctrl.act("m1", "filter")
    first = duo.ran[0][0]
    duo.ctrl._release(failed=True)
    _APP.processEvents()
    assert duo.ran == [(first, "filter")] and not duo.ctrl._duos.running


def test_the_second_panel_waits_for_the_task_of_the_first_one_to_leave_the_list(duo, monkeypatch):
    choose(duo, "m1", 3)
    choose(duo, "m2", 5)
    plain, busy = duo.ctrl.run, {"now": False}

    def run(module_id, command, confirmed=False):
        busy["now"] = True
        return plain(module_id, command)
    monkeypatch.setattr(duo.ctrl, "run", run)
    monkeypatch.setattr(duo.ctrl, "_filtering_busy", lambda: busy["now"])
    duo.ctrl.act("m1", "filter")
    assert len(duo.ran) == 1 and duo.ctrl._duos.running, "refused while the task is listed, it would be lost"
    busy["now"] = False
    support.QtCore.QThread.msleep(importlib.import_module(PKG + ".ui.controllers.panel_duos").WAIT_MS + 20)
    _APP.processEvents()
    assert len(duo.ran) == 2


def test_reset_takes_both_panels_back_in_one_step(duo):
    for name in ("m1", "m2"):
        duo.history.add(name)
    plain = duo.ctrl.run

    def run(module_id, command, confirmed=False, released=None):
        result = plain(module_id, "unfilter" if command == "reset" else command)
        if command == "reset":
            duo.ran[-1] = (module_id, "reset")
        return result
    duo.ctrl.run = run
    try:
        duo.ctrl.act("m1", "reset")
        assert duo.ran == [("m2", "reset"), ("m1", "reset")]
        duo.ran.clear()
        duo.ctrl.act("m1", "undo")
        assert [name for name, command in duo.ran if command == "undo"] == ["m1", "m2"]
    finally:
        del duo.ctrl.run


def test_a_mate_being_edited_is_left_out_of_every_button(duo, monkeypatch):
    for name in ("m1", "m2"):
        duo.history.add(name)
    monkeypatch.setattr(duo.ctrl, "_panel_editing", lambda host: host == "module_m2")
    assert duo.ctrl._duos.acting("m1") == ["m1"]
    assert [op.op_id for op in duo.ctrl._duos.operations("m1")[0]] == [1]
    assert duo.ctrl._duos.clicks("m1") == (1, 0)


def test_what_still_waits_is_selected_again_after_an_undo(duo, monkeypatch):
    """Undo changes the filter of the layer, which empties its selection."""
    layer = types.SimpleNamespace(id=lambda: "L")
    monkeypatch.setattr(duo.ctrl._project, "mapLayer", lambda key: layer if key else None, raising=False)
    for name in ("m1", "m2"):
        tab = duo.ctrl.tab(name)
        monkeypatch.setattr(tab, "waiting", lambda found, pointed=False, name=name: [] if pointed or name == "m1"
                            else ['"n" >= 5'])
    duo.ctrl._driver.select_waiting.reset_mock()
    duo.ctrl.show_waiting(["m1", "m2"])
    duo.ctrl._driver.select_waiting.assert_called_once_with("module_m2", layer, quiet=True)  # no map follows it
    duo.ctrl.set_direct(True)  # « Filter directly » of the dock: m2 applies by itself
    duo.ctrl._driver.select_waiting.reset_mock()
    duo.ctrl.show_waiting(["m1", "m2"])
    duo.ctrl._driver.select_waiting.assert_not_called()


def test_a_panel_deleted_takes_its_selection_and_its_place_with_it(duo):
    room = duo.ctrl._dock._fm_sections.room = types.SimpleNamespace(forget=lambda keys: gone.extend(keys),
                                                                    project_changed=lambda: None)
    gone = []
    duo.ctrl._driver.drop_selection.reset_mock()
    duo.ctrl.save([module for module in duo.ctrl.modules() if module["id"] != "m2"])
    duo.ctrl._driver.drop_selection.assert_called_once_with("module_m2")
    assert gone == ["module_m2"] and room is duo.ctrl._dock._fm_sections.room


def test_the_bar_of_the_dock_never_serves_a_panel_of_the_panels_window(duo):
    """Audit of 21/12/2026: each panel that shows in the window, in columns, became the one the bar of the dock serves,
    whatever the dock showed: Filter, Unfilter and Undo of the dock went to a panel of the window, which has the
    buttons of its own banner."""
    ctrl = duo.ctrl
    ctrl.save(model.with_duo(ctrl.modules(), "m1", ""))
    windowed = set()
    ctrl._dock._fm_panels = types.SimpleNamespace(in_window=lambda key: key in windowed, _panels_window=None)
    ctrl.section_opened("module_m1")
    assert ctrl._active == "m1"
    windowed.add("module_m2")
    ctrl.section_opened("module_m2")  # shown there: a column, the window given back its size
    assert ctrl._active == "m1"  # the panel of the dock keeps the bar
    windowed.add("module_m1")  # sent there in its turn, before the dock says what it shows instead
    assert ctrl.active_id() is None and not ctrl.owns_actions()
    windowed.clear()
    ctrl.section_opened("module_m2")  # back in the dock, and open there
    assert ctrl._active == "m2"


def test_a_panel_deleted_takes_its_block_in_the_panels_window_along(duo, monkeypatch):
    """Its place and its width there, the tiles of its widgets: a panel or a widget made later under the same name
    starts automatic; not one that Undo or Discard of a session of the layout brings back (review of 20/12/2026)."""
    forgotten = []
    duo.ctrl._dock._fm_panels = types.SimpleNamespace(
        forget_panels=lambda keys, rows=(): forgotten.append((list(keys), list(rows))))
    before = duo.ctrl.modules()
    rows = sorted(row["id"] for row in next(module for module in before if module["id"] == "m2")["rows"])
    duo.ctrl.save([module for module in before if module["id"] != "m2"])
    assert forgotten == [(["module_m2"], [])]
    forgotten.clear()
    session = types.SimpleNamespace(panels_came=lambda ids: None, forget_later=lambda ids: True, restoring=False)
    monkeypatch.setattr(duo.ctrl._dock, "_fm_layout_editor", session, raising=False)
    monkeypatch.setattr(duo.ctrl, "_sync", lambda modules: None)  # the tabs as they were: what is saved is enough
    duo.ctrl.save(before)  # made anew under its name: nothing inherited
    assert forgotten == [(["module_m2"], rows)]
    forgotten.clear()
    duo.ctrl.save([module for module in before if module["id"] != "m2"])
    assert forgotten == []  # in a session: Discard or Undo may bring it back
    session.restoring = True
    duo.ctrl.save(before)
    assert forgotten == []  # brought back: what was set for it stays


def test_a_widget_gone_to_another_panel_keeps_its_tile_a_widget_made_takes_none(duo, monkeypatch):
    """Lot 6d: the tile of a widget on the page of the panels window follows it to its new panel (a new id there);
    a widget made in a panel that was there already, under the id of one deleted, does not inherit its tile."""
    forgotten, followed, told = [], [], []
    duo.ctrl._dock._fm_panels = types.SimpleNamespace(
        forget_panels=lambda keys, rows=(): (forgotten.append((list(keys), list(rows))), told.append("forget")),
        follow_rows=lambda moved: (followed.append(dict(moved)), told.append("follow")))
    monkeypatch.setattr(duo.ctrl, "_sync", lambda modules: None)
    before = duo.ctrl.modules()
    source = next(module for module in before if module["id"] == "m1")["rows"][0]
    count = kinds.get("stat").make(dict(id="m1.w9", kind="stat", layer_id=source["layer_id"],
                                        layer_name=source.get("layer_name", ""), title="Count", field=""))
    duo.ctrl.save(model.with_row(before, "m1", count))
    assert followed == [] and forgotten == [([], ["m1.w9"])]  # made: what was set under its id is not its own
    forgotten.clear()
    duo.ctrl.save(model.moved_row(duo.ctrl.modules(), "m1.w9", "m2", 0))
    (moved,) = followed
    assert list(moved) == ["m1.w9"] and moved["m1.w9"].startswith("m2.w")
    # what a widget deleted left under the id it takes there is forgotten first, then its own follows it
    assert forgotten == [([], [moved["m1.w9"]])] and told[-2:] == ["forget", "follow"]
    followed.clear()
    forgotten.clear()
    session = types.SimpleNamespace(panels_came=lambda ids: None, forget_later=lambda ids: True, restoring=True)
    monkeypatch.setattr(duo.ctrl._dock, "_fm_layout_editor", session, raising=False)
    duo.ctrl.save(model.moved_row(duo.ctrl.modules(), moved["m1.w9"], "m1", 0))  # Undo of a session
    assert followed and list(followed[0].values())[0].startswith("m1.w") and forgotten == []


# --- what the band says -------------------------------------------------------------------------------------------

@pytest.fixture
def told(duo):
    return importlib.import_module(PKG + ".ui.controllers.panel_criteria").PanelCriteria(duo.ctrl)


def test_the_panels_that_filtered_a_layer_are_given_apart(told):
    """25/12/2026: joined there, « Shops, 2026 » was two panels once the band named each of them once."""
    words = importlib.import_module(PKG + ".core.modules.band_words")
    layer = words.Counted("L", "places", "12", "48")
    (named,) = told._by((), [layer], ["L"], (set(), {"L": [("m3", "Shops, 2026"), ("m4", "Sites")]}))
    assert named.by == ("Shops, 2026", "Sites") and not named.also
    assert told._by((), [layer], ["L"], ({"L"}, {})) == [layer]


def test_every_choice_of_a_panel_is_a_criterion_and_its_cross_takes_it_back(duo, told):
    assert told.every() == {"module_m1": [], "module_m2": []}
    choose(duo, "m1", 3)
    ((row_id, text),) = told.every()["module_m1"]
    assert row_id == "m1.w2" and "3" in text
    told.drop("module_m1", row_id)
    _APP.processEvents()
    assert told.every() == {"module_m1": [], "module_m2": []}
    assert duo.ran == [], "a panel that waits for Filter is not filtered by its cross"


def test_a_cross_does_nothing_while_the_panel_works_nor_for_a_row_gone(duo, told):
    choose(duo, "m1", 3)
    duo.ctrl._feedback = object()
    assert told.is_busy()
    told.drop("module_m1", "m1.w2")
    duo.ctrl._feedback = None
    told.drop("module_m1", "m1.w99")
    told.drop("module_m77", "m1.w2")
    assert len(told.every()["module_m1"]) == 1


def test_clear_resets_the_duo(duo, told, monkeypatch):
    asked = []
    monkeypatch.setattr(duo.ctrl, "act", lambda name, command: asked.append((name, command)))
    told.clear("module_m2")
    told.clear("module_m77")
    assert asked == [("m2", "reset")]


def _said(told, keys):
    from core.modules.band_words import sentence
    return sentence(told.figures(keys))


class Layer:
    """A vector layer as the band counts it: its filter, what it shows, and its file read without its filter."""

    def __init__(self, name, every, provider="ogr", key="L", path="/no/file.gpkg"):
        self.name_, self.every, self.subset, self.shown, self.chosen, self.provider, self.copies = (
            name, every, "", every, 0, provider, 0)
        self.key, self.path, self.edited = key, path, False

    def id(self):
        return self.key  # « L »: the layer of the rows of the panels

    def name(self):
        return self.name_

    def isValid(self):  # noqa: N802 - Qt name
        return True

    def providerType(self):  # noqa: N802 - Qt name
        return self.provider

    def dataProvider(self):  # noqa: N802 - Qt name
        return None

    def source(self):
        return f"{self.path}|layername={self.name_}" + (f"|subset={self.subset}" if self.subset else "")

    def isModified(self):  # noqa: N802 - Qt name
        return self.edited

    def subsetString(self):  # noqa: N802 - Qt name
        return self.subset

    def setSubsetString(self, text):  # noqa: N802 - Qt name
        self.subset = text
        return True

    def featureCount(self):  # noqa: N802 - Qt name
        return self.shown if self.subset else self.every

    def selectedFeatureCount(self):  # noqa: N802 - Qt name
        return self.chosen

    def without_filter(self):
        """What ``source_refusal.unfiltered_copy`` opens: the same file, a second time."""
        self.copies += 1
        return Layer(self.name_, self.every, self.provider, self.key, self.path)

    def filter(self, text, shown):
        self.subset, self.shown = text, shown


@pytest.fixture
def places(duo, monkeypatch, tmp_path):
    """The layer « L » of the rows of the panels, a file of 300 places; its copies without a filter are counted."""
    (tmp_path / "places.gpkg").write_bytes(b"")
    layer = Layer("places", 300, path=str(tmp_path / "places.gpkg"))
    monkeypatch.setattr(duo.ctrl._project, "mapLayer", lambda key: layer if key == "L" else None, raising=False)
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.backends.source_refusal"), "unfiltered_copy",
                        Layer.without_filter)
    duo.ctrl._driver.goes_through = lambda layer: layer.featureCount()
    return layer


KEYS = ["module_m1", "module_m2"]


def _applied(duo, *layers):
    from core.modules.apply_plan import settings
    modules = duo.ctrl.modules()
    applied = dict(modules[0], applied={key: {"print": "p", "conditions": ["x"], "base": ""} for key in layers})
    applied["applied_settings"] = settings(applied)
    duo.ctrl.save([applied] + modules[1:])


def test_the_figures_count_what_is_selected_then_what_is_shown(duo, told, places):
    places.every, places.chosen = 1200, 36
    assert _said(told, KEYS) == "" and not told.figures(KEYS).filtered
    choose(duo, "m1", 3)
    said = _said(told, KEYS)
    assert said.startswith("36 of 1") and said.endswith("200 places chosen")
    assert told.filtered(KEYS) == [] and not told.figures(KEYS).filtered, "a selection is not a filter to remove"
    places.filter('"type" = 1', 36)
    _applied(duo, "L")
    said = _said(told, KEYS)
    assert said.startswith("36 of 1") and said.endswith("200 places kept")
    assert told.filtered(KEYS) == ["L"] and told.figures(KEYS).filtered
    places.shown = -1  # a service that does not know
    assert _said(told, ["module_m1"]) == "" and told.figures(KEYS).filtered, "not counted, and filtered all the same"


def test_what_a_filter_keeps_is_said_of_what_the_layer_had_when_it_was_chosen(duo, told, places):
    """Chosen by the user on 18/12/2026: « N of M ». M is what the layer showed while it held no filter."""
    places.chosen = 57
    choose(duo, "m1", 3)
    assert _said(told, KEYS) == "57 of 300 places chosen"
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert _said(told, KEYS) == "57 of 300 places kept" and places.copies == 0, "counted before the filter: no copy"


def test_the_whole_of_a_layer_is_noted_while_it_holds_no_filter(duo, told, places):
    """A table or a layer in memory is not read again once filtered: its features are noted at each reading before,
    with nothing chosen in it too (a panel that filters at each choice leaves no time between the two)."""
    places.provider = "postgres"
    assert _said(told, KEYS) == ""
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert _said(told, KEYS) == "57 of 300 places kept" and places.copies == 0


def test_a_layer_met_filtered_is_counted_once_on_its_file_without_its_filter(duo, told, places):
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert _said(told, KEYS) == "57 of 300 places kept" and _said(told, KEYS) == "57 of 300 places kept"
    assert places.copies == 1, "one reading, not one each time the band is said"
    places.filter('"type" = 2', 75)
    assert _said(told, KEYS) == "75 of 300 places kept" and places.copies == 1, "nor one for each filter"
    assert places.subset == '"type" = 2', "the layer of the project keeps its filter"
    places.every = 400
    places.filter('"type" = 3', 320)
    assert _said(told, KEYS) == "320 of 400 places kept" and places.copies == 2, "more than was counted: read again"


def test_a_filtered_layer_in_memory_is_counted_with_the_panels(duo, told, places, monkeypatch):
    """2026-12-28: QGIS goes through all of it to count what its filter keeps, at each turn of the band: the panels keep
    that count until the layer changes."""
    asked, places.provider = [], "memory"
    duo.ctrl._driver.goes_through = lambda layer: asked.append(layer) or 57
    places.filter('"type" = 1', 57)
    monkeypatch.setattr(places, "featureCount", lambda: 1 / 0 if places.subset else places.every)
    assert told._shows(places) == (57, False) and asked == [places]


def test_a_layer_being_edited_is_not_read_again_at_each_reading(duo, told, places):
    """Its count holds the features drawn since, its file not: the whole is left out, and the file left alone."""
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert _said(told, KEYS) == "57 of 300 places kept" and places.copies == 1
    places.edited, places.shown = True, 305
    for _reading in range(5):
        assert _said(told, KEYS) == "305 places kept"
    assert places.copies == 1
    places.edited, places.every = False, 310  # saved
    for _reading in range(5):
        assert _said(told, KEYS) == "305 of 310 places kept"
    assert places.copies == 2, "read once more after the edits"
    places.shown = 320  # more than its file says, and no edit: asked once for this filter, then left out
    for _reading in range(5):
        assert _said(told, KEYS) == "320 places kept"
    assert places.copies == 2
    places.shown = 304
    assert _said(told, KEYS) == "304 of 310 places kept" and places.copies == 2, "what was counted is not forgotten"


def test_a_total_that_cannot_be_counted_is_left_out(duo, told, places):
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    for provider in ("memory", "postgres"):
        told._wholes.clear()
        places.provider = provider
        assert _said(told, KEYS) == "57 places kept" and places.copies == 0, "only a local file is read again"
    told._wholes.clear()
    places.provider = "WFS"
    assert _said(told, KEYS) == "" and places.copies == 0 and told.figures(KEYS).filtered, \
        "a service is not asked what it shows either: no number, and its filter to remove"
    places.provider = "ogr"
    told._wholes.clear()
    places.provider, places.path = "ogr", "PG:dbname=city"
    assert _said(told, KEYS) == "57 places kept" and places.copies == 0, "a database read by OGR is a database"


def test_a_layer_of_the_map_of_the_relations_is_counted_as_the_band_counts_it(duo, told, places):
    """« 12 of 48 » on the card of a layer of the map of the relations (ui/layout/relations_view.py, lot 6): what its
    filter keeps, whoever wrote it, of what it has, never asked of a service."""
    assert told.counted([places]) == [("L", "places", "300", "", (), False, False)]  # no filter: what it has
    places.filter('"type" = 1', 57)
    assert told.counted([places]) == [("L", "places", "57", "300", (), False, False)]
    assert places.copies == 0, "counted before its filter: no copy"
    told._wholes.clear()
    assert told.counted([places])[0][2:4] == ("57", "300") and places.copies == 1, "its file read without its filter"
    places.provider = "WFS"
    assert told.counted([places]) == [], "a service is not asked what it shows"


def test_the_map_of_the_relations_forgets_what_was_counted_in_another_project(duo, told, places):
    assert told.counted([places])[0][2] == "300"
    places.filter('"type" = 1', 57)
    assert told.counted([places])[0][2:4] == ("57", "300")
    places.every = 100
    duo.ctrl._generation += 1  # what ``reload`` does when a project is read
    assert told.counted([places])[0][2:4] == ("57", "100")


@pytest.fixture
def served(places, monkeypatch):
    """« L » a PostgreSQL layer with estimated metadata: its own count is the guess of the planner, what its filter
    keeps is read on the server (``readings``), each reading taking ``step`` seconds of a clock of its own."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    clock = types.SimpleNamespace(now=1000.0, step=0.01, readings=0)

    def read(layer, budget=None, again=True):
        clock.readings += 1
        clock.now += clock.step
        return layer.shown

    monkeypatch.setattr(feature_count, "_estimated_postgres", lambda layer: layer.providerType() == "postgres")
    monkeypatch.setattr(feature_count, "exact_feature_count", read)
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.controllers.panel_criteria"), "_now", lambda: clock.now)
    places.provider = "postgres"
    monkeypatch.setattr(places, "source", lambda: (
        "dbname='city' key='id' estimatedmetadata=true table=\"public\".\"places\" (geom)"
        + (f" sql={places.subset}" if places.subset else "")))
    return clock


def test_what_the_filter_of_a_table_keeps_is_read_once_then_kept_a_while(served, told, places):
    """Read on the server, not at each turn of the band or of the map (review of 22/12/2026): ``SHOWN_LIFE`` seconds
    for its filter, never while it is edited."""
    assert told.counted([places])[0][2:4] == ("≈\u00a0300", "") and served.readings == 0, "no filter: what QGIS says"
    places.filter('"type" = 1', 57)
    for _turn in range(5):
        assert told.counted([places])[0][2:4] == ("57", "≈\u00a0300")
    assert served.readings == 1
    places.shown = 58  # on the server meanwhile
    served.now += 29
    assert told.counted([places])[0][2] == "57" and told._showing(places) == 57 and served.readings == 1, \
        "the band and the map say the same reading"
    served.now += 2
    assert told.counted([places])[0][2] == "58" and served.readings == 2, "read again once its life is over"
    places.filter('"type" = 2', 75)
    assert told.counted([places])[0][2] == "75" and served.readings == 3, "another filter: read"
    places.edited, places.shown = True, 76
    assert [told.counted([places])[0][2] for _turn in range(2)] == ["76", "76"] and served.readings == 5, \
        "being edited: read each time, its edits change what it shows"


def test_a_reading_past_its_budget_is_kept_for_its_filter_and_one_with_no_number_puts_none_on_the_map(
        served, told, places, monkeypatch):
    places.filter('"type" = 1', 57)
    monkeypatch.setattr(places, "featureCount", lambda: 1 if places.subset else places.every)  # the planner
    served.step = 1.0  # a filter that keeps few features of a large table: read through it
    for _turn in range(3):
        assert told.counted([places])[0][2] == "57", "the number it ended with, not the guess (#130)"
    served.now += 60
    assert told._showing(places) == 57 and served.readings == 1, "late: not read again at each turn, nor later"
    places.filter('"type" = 2', 75)
    places.shown = None  # past its budget with no number
    for _turn in range(3):
        assert told.counted([places]) == [], "not its guess on the map"
    assert told._showing(places) == 1 and served.readings == 2, "the band says the count of the provider, once read"
    places.edited = True
    assert told.counted([places]) == [] and served.readings == 2, "edited or not, not read again for that filter"
    places.edited = False
    served.step, places.shown = 0.01, 80
    places.filter('"type" = 3', 80)
    assert told.counted([places])[0][2] == "80" and served.readings == 3, "another filter is read"


def test_what_postgresql_only_estimates_is_said_so(duo, served, told, places, monkeypatch):
    """A table opened with estimated metadata counts itself by ``reltuples`` without a filter, by the guess of the
    planner with one: neither is read again on the server (decision of Simon of 23/12/2026), both are said « ≈ », on
    the map of the relations as in the band. What its filter keeps, read on the server, is exact."""
    assert told.counted([places])[0][2:4] == ("≈\u00a0300", "") and served.readings == 0, "no filter: reltuples, not read"
    places.chosen = 57
    choose(duo, "m1", 3)
    assert _said(told, KEYS) == "57 of ≈\u00a0300 places chosen", "what is chosen of what it has, an estimate"
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert told.counted([places])[0][2:4] == ("57", "≈\u00a0300") and served.readings == 1, "the whole noted before"
    assert _said(told, KEYS) == "57 of ≈\u00a0300 places kept"
    monkeypatch.setattr(places, "featureCount", lambda: 1 if places.subset else places.every)  # the planner
    places.filter('"type" = 2', 75)
    places.shown = None  # read with no number
    assert told.counted([places]) == [], "not its guess on the map"
    assert _said(told, KEYS) == "≈\u00a01 of ≈\u00a0300 places kept", "the guess of the planner in the band, said so"
    places.chosen = 1
    assert told._counted([places], "selectedFeatureCount", least=1)[0][2:4] == ("1", "≈\u00a01"), \
        "a selection of what the filter shows, the guess of the planner"


def test_the_reltuples_noted_of_a_table_is_kept_when_postgresql_says_no_number_any_more(served, told, places):
    """Said « ≈ », it stays where the number of a GeoPackage is forgotten (review of the follow-up of #180)."""
    assert told.counted([places])[0][2:4] == ("≈\u00a0300", "")
    places.every = -1  # emptied by TRUNCATE, or its statistics gone
    assert told.counted([places]) == []
    places.filter('"type" = 1', 57)
    assert told.counted([places])[0][2:4] == ("57", "≈\u00a0300")


def test_a_view_of_postgresql_says_no_number_without_a_filter(duo, served, told, places, monkeypatch):
    """The count of a view is the guess of the planner, filtered or not (``feature_count.may_be_view``): neither
    said, on the map and in the band, nor noted for « of ≈ N ». What its filter keeps, read on the server, is said."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    monkeypatch.setattr(feature_count, "may_be_view", lambda layer: not layer.subset)
    asked = []
    monkeypatch.setattr(places, "featureCount", lambda: asked.append(1) or 125)
    assert told.counted([places]) == [] and told._showing(places) == -1 and told._wholes == {}
    assert asked == [], "no EXPLAIN either"
    places.chosen = 57
    choose(duo, "m1", 3)
    assert _said(told, KEYS) == "57 places chosen"
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert told.counted([places])[0][2:4] == ("57", "") and _said(told, KEYS) == "57 places kept"


def test_a_table_postgresql_never_analysed_says_no_number(served, told, places):
    """``reltuples`` is 0 for a table never analysed (PostgreSQL 13 and before): not « ≈ 0 », the planner never guesses
    0 rows. What its filter keeps, read on the server, is said all the same."""
    places.every = 0
    assert told.counted([places]) == [] and told._wholes == {}, "not known: no number, no whole noted"
    places.filter('"type" = 1', 57)
    assert told.counted([places])[0][2:4] == ("57", "")


def test_a_layer_of_a_query_is_counted_by_postgresql_and_says_no_estimate(served, told, places, monkeypatch):
    """A SQL query opened as a layer is counted by ``count(*)`` (QgsPostgresProvider::featureCount), estimated
    metadata or not: its number is no estimate."""
    monkeypatch.setattr(places, "source", lambda: (
        "dbname='city' key='id' estimatedmetadata=true table=\"(SELECT * FROM places)\" (geom)"))
    assert told.counted([places])[0][2:4] == ("300", "")


def test_a_layer_of_a_query_read_too_late_says_its_count_on_the_map(served, told, places, monkeypatch):
    """What a filtered query keeps, read with no number (past its budget): its ``count(*)`` is exact, said on the map
    of the relations as in the band, not left out as the guess of the planner is (review of #163)."""
    monkeypatch.setattr(places, "source", lambda: (
        "dbname='city' key='id' estimatedmetadata=true table=\"(SELECT * FROM places)\" (geom)"
        + (f" sql={places.subset}" if places.subset else "")))
    places.filter('"type" = 1', None)  # past its budget with no number
    monkeypatch.setattr(places, "featureCount", lambda: 57 if places.subset else places.every)  # count(*)
    for _turn in range(3):
        assert told.counted([places])[0][2:4] == ("57", "")
    assert told._showing(places) == 57 and served.readings == 1


def test_the_reltuples_noted_of_a_table_stays_when_a_filter_shows_more(served, told, places):
    """Statistics older than the rows of the table: a filter shows more than ``reltuples``. That filter says no whole,
    the others still say the one noted (review of #163: « of ≈ 300 » was lost until the filter was removed)."""
    assert told.counted([places])[0][2:4] == ("≈\u00a0300", "")
    places.filter('"type" = 1', 310)
    for _turn in range(2):
        assert told.counted([places])[0][2:4] == ("310", "")
    places.filter('"type" = 2', 57)
    assert told.counted([places])[0][2:4] == ("57", "≈\u00a0300")
    places.edited = True
    assert told.counted([places])[0][2:4] == ("57", ""), "being edited: no whole"
    places.edited = False  # saved: reltuples has not changed
    places.filter('"type" = 3', 60)
    assert told.counted([places])[0][2:4] == ("60", "≈\u00a0300"), "its edits do not lose what was noted"


def test_the_whole_of_a_file_is_read_again_when_a_filter_shows_more(duo, told, places):
    """The whole noted of a file that grew since: read again, not kept as the estimate of a table is."""
    assert told.counted([places])[0][2:4] == ("300", "")
    places.every = 330
    places.filter('"type" = 1', 320)
    assert told.counted([places])[0][2:4] == ("320", "330") and places.copies == 1


@pytest.mark.parametrize("reltuples", [-1, 0])
def test_a_table_postgresql_cannot_estimate_while_edited_notes_no_whole(served, told, places, monkeypatch, reltuples):
    """``reltuples`` -1 (PostgreSQL 14 and after) or 0 (13 and before) and 3 features added: the layer says 2 or 3
    (measured on QGIS 3.28 to 4.3), the provider -1 or 0. Not known: neither said nor noted, and after the save a
    filter that keeps 1 is not « 1 of ≈ 2 »."""
    monkeypatch.setattr(places, "dataProvider", lambda: types.SimpleNamespace(featureCount=lambda: reltuples))
    places.every, places.edited = reltuples + 3, True
    assert told.counted([places]) == [] and told._wholes == {}
    places.every, places.edited = reltuples, False
    places.filter('"type" = 1', 1)
    assert told.counted([places])[0][2:4] == ("1", "")


def test_a_table_postgresql_cannot_estimate_is_not_asked_again_at_each_turn(served, told, places, monkeypatch):
    """``reltuples`` -1 (never analysed, PostgreSQL 14 and after): QGIS keeps no -1 and asks ``pg_class`` again at each
    ``featureCount()``. Not asked again for ``SHOWN_LIFE`` seconds (review of #163), then said once analysed."""
    criteria = importlib.import_module(PKG + ".ui.controllers.panel_criteria")
    asked = []
    places.every = -1
    monkeypatch.setattr(places, "featureCount", lambda: asked.append(1) or places.every)
    for _turn in range(5):
        assert told.counted([places]) == []
    assert len(asked) == 1
    places.every = 300  # ANALYZE
    served.now += criteria.SHOWN_LIFE + 1
    assert told.counted([places])[0][2:4] == ("≈\u00a0300", "") and len(asked) == 3, \
        "noted, then said: QGIS keeps a number"
    places.provider, places.every = "ogr", -1  # a provider that does not know, never kept unknown here
    monkeypatch.setattr(places, "source", lambda: "/no/file.gpkg|layername=places")
    asked.clear()
    for _turn in range(2):
        told.counted([places])
    assert len(asked) == 4


def test_a_geopackage_table_qgis_does_not_count_is_counted_or_says_no_number(told, places, monkeypatch):
    """A GeoPackage table of 100 000 rows or more without its row in ``gpkg_ogr_contents``: QGIS says ``MAX(fid) -
    MIN(fid) + 1`` (150 000 for 120 000 features, fids with holes). Counted by ``exact_feature_count``, as the layers
    to filter count it (``ShownCounts``), or no number (review of #163)."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    criteria = importlib.import_module(PKG + ".ui.controllers.panel_criteria")
    table = {"count": 120_000}
    monkeypatch.setattr(feature_count, "_is_geopackage", lambda layer: True)
    monkeypatch.setattr(feature_count, "exact_feature_count",
                        lambda layer, budget=None, again=True: layer.shown if layer.subsetString() else table["count"])
    places.every = 150_000
    assert told.counted([places])[0][2:4] == (criteria._number(120_000), "")
    places.filter('"type" = 1', 57)
    assert told.counted([places])[0][2:4] == ("57", criteria._number(120_000)), "the whole noted is the count"
    places.filter("", 150_000)
    told._wholes.clear()
    table["count"] = None  # past its budget: no number rather than MAX(fid) - MIN(fid) + 1
    assert told.counted([places]) == [] and told._wholes == {}
    table["count"], places.every, places.edited = 98_000, 99_999, True  # deletions: under the threshold, not its provider
    assert told.counted([places])[0][2] == criteria._number(98_000), "being edited: counted all the same"


def test_the_whole_of_a_geopackage_that_can_no_longer_be_counted_is_not_said(told, places, monkeypatch):
    """Its file written since (120 000 features, then more), the new count past its budget: the number noted before is
    of another state of the file, not « 57 of 120 000 » (review of #180). Counted again, it is said."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    criteria = importlib.import_module(PKG + ".ui.controllers.panel_criteria")
    table = {"count": 120_000}
    monkeypatch.setattr(feature_count, "_is_geopackage", lambda layer: True)
    monkeypatch.setattr(feature_count, "exact_feature_count",
                        lambda layer, budget=None, again=True: layer.shown if layer.subsetString() else table["count"])
    monkeypatch.setattr(feature_count, "count_table", lambda where, again=True: table["count"])
    places.every = 150_000
    assert told.counted([places])[0][2:4] == (criteria._number(120_000), "")
    table["count"], places.every = None, 180_000
    assert told.counted([places]) == []
    places.filter('"type" = 1', 57)
    assert told.counted([places])[0][2:4] == ("57", "")
    table["count"] = 140_000  # a second try, on a warm disk
    places.filter("", 180_000)
    assert told.counted([places])[0][2:4] == (criteria._number(140_000), "")
    places.filter('"type" = 1', 57)
    assert told.counted([places])[0][2:4] == ("57", criteria._number(140_000))


@pytest.fixture
def tables(monkeypatch):
    """Every layer is a GeoPackage table QGIS does not count itself: ``tables.answers`` are those of the counts of whole
    tables, in turn (None: cut by its budget), each of them taking ``tables.step`` seconds; ``tables.read``: their files."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    criteria = importlib.import_module(PKG + ".ui.controllers.panel_criteria")
    found = types.SimpleNamespace(now=1000.0, step=feature_count.TABLE_BUDGET, answers=[], read=[],
                                  retry=feature_count.RETRY_AFTER, every=feature_count.TRIES_EVERY, module=feature_count)

    def count_rows(path, _table, _index, _budget):
        found.read.append(path.rsplit("/", 1)[-1])
        found.now += found.step
        return found.answers.pop(0)
    monkeypatch.setattr(feature_count, "_is_geopackage", lambda layer: True)
    monkeypatch.setattr(feature_count, "APPROX_FROM", 100)
    monkeypatch.setattr(feature_count, "_clock", lambda: found.now)
    monkeypatch.setattr(criteria, "_now", lambda: found.now)
    monkeypatch.setattr(feature_count, "_count_rows", count_rows)
    monkeypatch.setattr(feature_count, "_read_count", lambda *_arguments: 57)  # what a filter keeps
    monkeypatch.setattr(feature_count, "_tries", (float("-inf"), 0.0))
    return found


@pytest.fixture
def to_filter(tables, monkeypatch):
    """The numbers of the layers to filter (``ShownCounts``), on the clock of ``tables``."""
    targets = importlib.import_module(PKG + ".ui.controllers.target_counts")
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    monkeypatch.setattr(targets, "time", types.SimpleNamespace(monotonic=lambda: tables.now))
    monkeypatch.setattr(probe, "feature_count_or_none", lambda layer: layer.featureCount())
    shown = targets.ShownCounts()
    return lambda *layers: list(shown.of(layers).values())


def _figures(told, *layers):
    return [said[2:4] for said in told.counted(layers)]


def test_the_whole_of_a_filtered_table_that_was_not_counted_in_time_is_said_after_its_second_try(told, places, tables):
    """« 57 » stayed without its « of 280 » as long as the layer held that filter: the total missed once, on a cold
    disk, was not asked again (review of #185). Its second try comes a minute later, then no more. No second layer is
    opened on the file."""
    places.filter('"type" = 1', 57)
    tables.answers = [None, 280]
    assert [_figures(told, places) for _turn in range(3)] == [[("57", "")]] * 3 and len(tables.read) == 1
    tables.now += tables.retry - 1
    assert _figures(told, places) == [("57", "")] and len(tables.read) == 1, "not yet"
    tables.now += 1
    assert [_figures(told, places) for _turn in range(3)] == [[("57", "280")]] * 3
    assert len(tables.read) == 2 and places.copies == 0


@pytest.mark.parametrize("written", [False, True])
def test_the_whole_of_a_filtered_table_too_long_to_count_does_not_hold_the_interface(told, places, tables, written):
    """``written``: another program writes its file all the time. Read at each of its states, it took a quarter of a
    second of the interface at each turn; once a minute at most then, and no more for a file left as it is."""
    places.filter('"type" = 1', 57)
    tables.answers = [None] * 100
    for turn in range(600):  # five minutes
        if written:
            with open(places.path, "ab") as file:
                file.write(b"x")
        assert _figures(told, places) == [("57", "")]
        tables.now += .5
    assert len(tables.read) == (6 if written else 2) and places.copies == 0


@pytest.mark.parametrize("held", [False, True])
def test_the_whole_of_a_filtered_table_counted_since_by_another_layer_is_said(told, places, tables, held):
    """Another layer on the same table, without a filter, had its second try first: nothing is read again. ``held``:
    GDAL holds the number of the table, which QGIS reads itself: the filtered layer had no total then."""
    places.filter('"type" = 1', 57)
    tables.answers = [None, tables.module._Held(300) if held else 280]
    assert _figures(told, places) == [("57", "")]
    tables.now += tables.retry
    bare = Layer("places", 300, key="B", path=places.path)
    total = "300" if held else "280"
    assert _figures(told, bare, places) == [(total, ""), ("57", total)] and len(tables.read) == 2


def test_the_whole_of_a_filtered_table_that_grew_is_counted_again(told, places, tables):
    """More features kept than the table had: written since by another program, under the same filter."""
    places.filter('"type" = 1', 57)
    tables.answers = [50, 280]
    assert _figures(told, places) == [("57", "")]
    with open(places.path, "ab") as file:
        file.write(b"x")
    assert [_figures(told, places) for _turn in range(3)] == [[("57", "280")]] * 3 and len(tables.read) == 2


def test_two_filtered_layers_of_one_table_both_say_its_total(told, places, tables):
    other = Layer("places", 300, key="B", path=places.path)
    for layer in (places, other):
        layer.filter('"type" = 1', 57)
    tables.answers = [None, 280]
    assert _figures(told, places, other) == [("57", "")] * 2 and len(tables.read) == 1
    tables.now += tables.retry
    assert _figures(told, places, other) == [("57", "280")] * 2 and len(tables.read) == 2


def _tables_of(tmp_path, count):
    for index in range(count):
        (tmp_path / f"t{index}.gpkg").write_bytes(b"")
    return [Layer(f"t{index}", 300, key=f"T{index}", path=str(tmp_path / f"t{index}.gpkg")) for index in range(count)]


@pytest.mark.parametrize("filtered", [False, True])
def test_the_tables_that_failed_together_are_not_all_tried_again_in_one_turn(told, tables, tmp_path, filtered):
    """Four tables of a cold disk cut by their budget at the same turn were due together a minute later: a second of the
    interface at once (review of #185). One a second then, each of them all the same, while those counted are said.
    ``filtered``: their totals, and another filter set meanwhile makes none of them sooner."""
    layers = _tables_of(tmp_path, 4)
    for layer in layers if filtered else ():
        layer.filter('"type" = 1', 57)
    tables.answers = [None] * 4 + [280] * 4

    def known():
        return sum(figures in (("280", ""), ("57", "280")) for figures in _figures(told, *layers))
    assert known() == 0 and len(tables.read) == 4, "the first counts: once for a project"
    tables.now += tables.retry
    for layer in layers if filtered else ():
        layer.filter('"type" = 2', 57)
    for said in range(1, 5):
        assert [known() for _turn in range(2)] == [said] * 2 and len(tables.read) == 4 + said
        tables.now += tables.every
    assert tables.read[4:] == ["t0.gpkg", "t1.gpkg", "t2.gpkg", "t3.gpkg"]


def test_the_second_tries_that_take_no_time_are_made_in_one_turn(told, tables, tmp_path):
    layers = _tables_of(tmp_path, 4)
    tables.answers = [None] * 4 + [280] * 4
    assert told.counted(layers) == []
    tables.now += tables.retry
    tables.step = 0.02  # warm
    assert len(told.counted(layers)) == 4 and len(tables.read) == 8


@pytest.mark.parametrize("band", [False, True])
def test_a_layer_to_filter_without_a_number_is_asked_after_the_tries_of_the_band(told, tables, to_filter, tmp_path, band):
    """The band of the panels tried the table meanwhile, its file being written: the layers to filter asked once more, a
    minute after their own try, too early for the table, then never again in that state of the layer, and « shown » said
    no number while the band had one (review of #218). ``band``: whether it makes the try that succeeds too."""
    layer, = _tables_of(tmp_path, 1)
    tables.step = 0.0
    tables.answers = [None, None, 280]
    assert to_filter(layer) == [None] and len(tables.read) == 1
    tables.now += 20
    (tmp_path / "t0.gpkg").write_bytes(b"x")  # the first other state of the file: tried at once
    assert told.counted([layer]) == [] and len(tables.read) == 2
    tables.now += tables.retry - 20
    assert [to_filter(layer) for _look in range(3)] == [[None]] * 3 and len(tables.read) == 2, "not yet"
    tables.now += 20
    if band:
        assert _figures(told, layer) == [("280", "")]
    assert [to_filter(layer) for _look in range(3)] == [[280]] * 3 and len(tables.read) == 3


def test_a_layer_to_filter_without_a_number_does_not_have_its_file_looked_at_at_each_look(tables, to_filter, tmp_path,
                                                                                         monkeypatch):
    """One refresh of the dock asks for the numbers several times, and a file of the network takes time to be found."""
    layer, = _tables_of(tmp_path, 1)
    tables.answers, looked, real = [None], [], tables.module.count_table
    monkeypatch.setattr(tables.module, "count_table", lambda *arguments: looked.append(1) or real(*arguments))
    assert [to_filter(layer) for _look in range(10)] == [[None]] * 10 and len(looked) == 1
    tables.now += tables.every
    assert [to_filter(layer) for _look in range(10)] == [[None]] * 10 and len(looked) == 2 and len(tables.read) == 1


def test_a_layer_to_filter_too_long_to_count_is_not_read_at_each_look(tables, to_filter, tmp_path):
    layer, = _tables_of(tmp_path, 1)
    tables.answers = [None] * 10
    for _look in range(600):  # five minutes
        assert to_filter(layer) == [None]
        tables.now += .5
    assert len(tables.read) == 2


def test_the_layers_to_filter_and_the_band_share_the_time_of_the_second_tries(told, tables, to_filter, tmp_path):
    """Those of the layers to filter were all made at one look, up to a second of the interface (review of #218)."""
    layers = _tables_of(tmp_path, 4)
    tables.answers = [None] * 4 + [280] * 4
    assert to_filter(*layers) == [None] * 4 and len(tables.read) == 4, "the first counts: once for a project"
    tables.now += tables.retry
    assert to_filter(*layers) == [280, None, None, None] and len(tables.read) == 5
    assert len(told.counted(layers)) == 1 and len(tables.read) == 5, "the band waits too"
    for said in range(2, 5):
        tables.now += tables.every
        assert [sum(count == 280 for count in to_filter(*layers)) for _look in range(2)] == [said] * 2
    assert tables.read[4:] == ["t0.gpkg", "t1.gpkg", "t2.gpkg", "t3.gpkg"]


def test_a_file_that_is_no_geopackage_is_not_opened_again_when_it_gave_no_total(told, places, monkeypatch):
    """A second layer opened on it is the only way to count it without its filter: once for a filter."""
    asked = []
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.backends.source_refusal"), "unfiltered_copy",
                        lambda layer: asked.append(1))
    places.filter('"type" = 1', 57)
    assert [_figures(told, places) for _turn in range(5)] == [[("57", "")]] * 5 and len(asked) == 1


@pytest.fixture
def long_file(places, monkeypatch):
    """``places`` in a GeoJSON of more than ``LONG_FILE`` bytes, filtered when the project was opened: ``opened`` is every
    second opening of it, ``tasks`` those started, each run by the test (``run``), when it says."""
    long_reads = importlib.import_module(PKG + ".adapters.modules.long_reads")
    os.truncate(places.path, long_reads.LONG_FILE + 1)
    state = types.SimpleNamespace(opened=[], tasks=[], every=300, kept={})

    def run():
        """Those started, and those that a look of the band starts once they are over."""
        for task in state.tasks:
            if task.task is not None:
                task.run()
    state.run = run

    def unfiltered_copy(layer):
        assert long_reads.OPENING.locked(), "one task at a time opens a long file"
        state.opened.append((layer.providerType(), layer.source(), layer.name()))
        if state.every is None:
            return None
        copy = Layer("places", state.every)
        copy.shown = state.kept[layer.subsetString()]
        return copy

    def filtered(text, shown, given=places.filter):
        state.kept[text] = shown
        given(text, shown)

    def counted_here():
        assert not places.subset or state.every is None, "QGIS goes through the file on the thread of the interface"
        return places.shown if places.subset else places.every

    class Task:
        """``async_query.SnapshotQueryTask`` and its slot, as far as who asks for them sees them."""

        def __init__(self, compute, deliver, dependencies):
            self.compute, self.deliver, self.dependencies, self.cancelled = compute, deliver, dependencies, False
            self.task = self  # that of its slot, None once it is over

        def cancel(self):
            self.cancelled = True

        def isCanceled(self):  # noqa: N802 - QGIS name
            return self.cancelled

        def run(self):
            result = self.compute(self)
            if not self.cancelled:
                self.deliver(result)
            self.task = None

    def submit_query(owner, attribute, _layer, _description, compute, deliver, dependencies=None, quiet=False):
        state.tasks.append(Task(compute, deliver, dependencies))
        setattr(owner, attribute, state.tasks[-1])
        return state.tasks[-1]

    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.backends.source_refusal"), "unfiltered_copy",
                        unfiltered_copy)
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.qgis.async_query"), "submit_query", submit_query)
    monkeypatch.setattr(places, "featureCount", counted_here)
    monkeypatch.setattr(places, "filter", filtered)
    monkeypatch.setattr(long_reads, "_COUNTED", type(long_reads._COUNTED)())
    places.filter('"type" = 1', 57)
    return state


def test_a_long_file_filtered_when_the_project_opens_is_counted_in_a_task(told, places, long_file):
    """Constat N of 27/12/2026: a GeoJSON is read whole to be opened, and it was opened again on the thread of the
    interface for the total the band says. 2026-12-28: QGIS goes through it too, for what its filter keeps."""
    assert [_figures(told, places) for _turn in range(3)] == [[]] * 3
    assert long_file.opened == [] and len(long_file.tasks) == 1, "no number meanwhile, and one task"
    long_file.run()
    assert [_figures(told, places) for _turn in range(3)] == [[("57", "")]] * 3 and len(long_file.tasks) == 2
    long_file.run()
    assert [_figures(told, places) for _turn in range(3)] == [[("57", "300")]] * 3
    assert long_file.opened == [("ogr", places.source(), "places")] * 2 and len(long_file.tasks) == 2


def test_the_total_of_a_long_file_is_counted_once_whatever_filters_its_layer(told, places, long_file):
    """2026-12-28: given up and started again at each filter, it never came, and GDAL does not stop opening a file:
    each of the tasks given up went on."""
    for kind in range(2, 6):
        places.filter(f'"type" = {kind}', 10 + kind)
        assert _figures(told, places) == []
    assert len(long_file.tasks) == 1 and long_file.tasks[0].dependencies == (), "one at a time"
    long_file.run()
    assert _figures(told, places) == [] and len(long_file.tasks) == 2, "then that of the filter of now"
    long_file.run()
    assert _figures(told, places) == [("15", "")]
    long_file.run()
    assert _figures(told, places) == [("15", "300")] and len(long_file.tasks) == 3
    places.filter('"type" = 9', 1)
    assert _figures(told, places) == []
    long_file.run()
    assert _figures(told, places) == [("1", "300")] and len(long_file.tasks) == 4, "its total is known"
    places.filter('"type" = 5', 15)
    assert _figures(told, places) == [("15", "300")] and len(long_file.tasks) == 4, "a filter counted before too"


def test_the_edits_of_a_long_file_are_added_to_its_count(told, places, long_file, monkeypatch):
    _figures(told, places)
    long_file.run()
    provider, transaction = types.SimpleNamespace(storageType=lambda: "GeoJSON", transaction=lambda: transaction), None
    monkeypatch.setattr(places, "dataProvider", lambda: provider)
    monkeypatch.setattr(places, "editBuffer", lambda: types.SimpleNamespace(
        addedFeatures=lambda: {-2: "new", -3: "new"}, deletedFeatureIds=lambda: [4]), raising=False)
    places.edited = True
    assert _figures(told, places) == [("58", "")] and len(long_file.tasks) == 1, "57, 2 added, 1 deleted"


def test_the_map_of_the_relations_reads_again_once_a_long_file_is_counted(duo, told, places, long_file, monkeypatch):
    """It is drawn once, and no later turn would say the number."""
    asked = []
    monkeypatch.setattr(duo.ctrl, "_tell_window", asked.append)
    assert told.counted([places]) == [] and asked == []
    long_file.run()
    assert asked == ["follow_panels"] and told.counted([places])[0][2] == "57"


def test_the_map_of_the_relations_reads_again_once_the_panel_that_reads_a_long_file_is_done(duo, told, places, long_file,
                                                                                              monkeypatch):
    """No count is started beside that reading: the map was told of none, and said no number until something else
    changed (review of 28/12/2026)."""
    asked, then = [], []
    monkeypatch.setattr(duo.ctrl, "_tell_window", asked.append)
    monkeypatch.setattr(duo.ctrl._facets.reads, "is_reading", lambda layer: layer is places)
    monkeypatch.setattr(duo.ctrl._facets.reads, "then", then.append)
    assert told.counted([places]) == [] and not long_file.tasks and asked == [] and len(then) == 1
    then[0]()
    assert asked == ["follow_panels"]


def test_a_long_file_written_meanwhile_is_counted_again(told, places, long_file):
    for _count in range(2):
        _figures(told, places)
        long_file.run()
    assert _figures(told, places) == [("57", "300")] and len(long_file.tasks) == 2
    os.truncate(places.path, os.stat(places.path).st_size + 10)
    long_file.every, long_file.kept[places.subset] = 400, 58
    for said in ([], [("58", "")], [("58", "400")]):
        assert _figures(told, places) == said
        long_file.run()
    assert len(long_file.tasks) == 4


def test_a_long_file_no_task_can_open_is_counted_by_qgis(told, places, long_file):
    long_file.every = None
    for said in ([], [("57", "")]):
        assert _figures(told, places) == said
        long_file.run()
    assert [_figures(told, places) for _turn in range(3)] == [[("57", "")]] * 3 and len(long_file.tasks) == 2


def test_a_count_under_way_goes_with_the_project_and_with_the_plugin(duo, told, places, long_file):
    _figures(told, places)
    duo.ctrl._generation += 1
    assert _figures(told, places) == [] and len(long_file.tasks) == 2
    assert [task.cancelled for task in long_file.tasks] == [True, False]
    long_file.tasks[1].run()
    assert _figures(told, places) == [("57", "")] and len(long_file.tasks) == 3
    duo.ctrl._criteria = told
    duo.ctrl.teardown()
    assert long_file.tasks[2].cancelled


@pytest.fixture
def gpkg(places, monkeypatch):
    """``places`` in a GeoPackage, its counts and its clock: ``state`` is its file as it is, ``step`` what a reading takes,
    ``counts`` what was counted under a filter for a file (None: nothing in that time), ``readings`` how many were made."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    criteria = importlib.import_module(PKG + ".ui.controllers.panel_criteria")
    file = types.SimpleNamespace(now=1000.0, step=0.01, readings=0, state=1, counts={}, transaction=False)

    def key(layer):
        return layer.subsetString(), file.state

    def read(layer, budget=None, again=True):
        if not layer.subsetString():
            return layer.featureCount()
        file.readings += 1
        if file.transaction and layer.edited:
            return None  # what its edits add is not known: nothing is read
        file.now += file.step
        file.counts[key(layer)] = None if layer.shown is None else layer.shown - (1 if layer.edited else 0)
        return layer.shown

    def before(layer):
        count = file.counts.get(key(layer))
        return None if count is None or file.transaction and layer.edited else count + (1 if layer.edited else 0)
    monkeypatch.setattr(feature_count, "_is_geopackage", lambda layer: True)
    monkeypatch.setattr(feature_count, "exact_feature_count", read)
    monkeypatch.setattr(feature_count, "counted_before", before)
    monkeypatch.setattr(feature_count, "file_state", key)
    monkeypatch.setattr(feature_count, "was_read", lambda layer, budget: key(layer) in file.counts)
    monkeypatch.setattr(criteria, "_now", lambda: file.now)
    monkeypatch.setattr(places, "featureCount", lambda: places.every)  # its filter left out: the whole table
    file.retry, file.share = feature_count.RETRY_AFTER, criteria.LATE_SHARE
    return file


def _shown(told, layer):
    """What the band says of ``layer``, turn after turn: the same each time."""
    said = [told.counted([layer]) for _turn in range(3)]
    assert said[0] == said[1] == said[2]
    return said[0][0][2] if said[0] else ""


def test_a_filtered_geopackage_never_says_its_own_count(told, places, gpkg):
    """``featureCount()`` of a filtered GeoPackage can leave its filter out (930 for the 7 communes it keeps,
    adapters/qgis/feature_count.py): after a reading past its budget, what was counted for its file as it is, else no
    number, never the whole table said as what the filter keeps (review of #178)."""
    assert told.counted([places])[0][2:4] == ("300", "")
    places.filter('"type" = 1', 57)
    gpkg.step = 1.0  # a filter that keeps few features of a large table: read through it
    for _turn in range(3):
        assert told.counted([places])[0][2:4] == ("57", "300"), "the number it ended with, not 300"
    assert gpkg.readings == 1 and told._showing(places) == 57
    places.filter('"type" = 2', None)  # past its budget with no number
    assert _shown(told, places) == "" and told._showing(places) == -1 and gpkg.readings == 2


def test_the_edits_of_a_filtered_geopackage_do_not_read_its_file_again(told, places, gpkg):
    """They are not in its file: its count of before and what they add are said (Q12 of 24/12/2026). Each edit begun, and
    each one taken back without saving, read it again for 0.3 s (review of #187). Once saved, it is another file."""
    gpkg.step = 1.0
    places.filter('"type" = 1', 57)
    assert _shown(told, places) == "57" and gpkg.readings == 1
    for _time in range(2):
        places.edited, places.shown = True, 58
        assert _shown(told, places) == "58" and gpkg.readings == 1
        places.edited, places.shown = False, 57  # taken back
        assert _shown(told, places) == "57" and gpkg.readings == 1
    places.edited = True
    assert _shown(told, places) == "58"
    places.edited, places.shown, gpkg.state = False, 56, 2  # saved: some were changed to fall out of the filter
    assert _shown(told, places) == "56" and gpkg.readings == 2, "read at once"
    places.edited, places.shown = True, 57
    assert _shown(told, places) == "57" and gpkg.readings == 2
    places.shown, gpkg.state = 55, 3  # saved and edited again between two looks
    assert _shown(told, places) == "55" and gpkg.readings == 3
    places.shown, gpkg.state = 54, 4
    assert _shown(told, places) == "" and gpkg.readings == 3, "not at each file written while it is edited"
    gpkg.now += gpkg.share
    assert _shown(told, places) == "54" and gpkg.readings == 4
    places.filter('"type" = 2', None)  # past its budget with no number, while edited
    assert _shown(told, places) == "" and gpkg.readings == 5
    places.edited = False
    assert _shown(told, places) == "" and gpkg.readings == 5, "taken back: the same file, not read again for nothing"
    places.edited = True
    assert _shown(told, places) == "" and gpkg.readings == 5
    places.edited, places.shown, gpkg.state, gpkg.step = False, 53, 5, 0.01
    assert _shown(told, places) == "53", "saved"


def test_what_a_transaction_hid_is_read_once_it_ends(told, places, gpkg):
    places.filter('"type" = 1', 81)
    gpkg.transaction = places.edited = True
    assert _shown(told, places) == "" and gpkg.readings == 1, "no number, asked once"
    places.edited = False
    assert _shown(told, places) == "81", "nothing was read of that file"


def test_a_geopackage_written_by_another_layer_says_its_count_again(told, places, gpkg):
    """Another table of its file saved, or another program: the count of a layer slow to read was lost for the whole
    session (review of #187). It is read again a minute later."""
    gpkg.step = 0.4
    places.filter('"type" = 1', 57)
    start = gpkg.now
    assert _shown(told, places) == "57" and gpkg.readings == 1
    places.shown = 56
    for gpkg.state in range(2, 6):
        assert _shown(told, places) == "" and gpkg.readings == 1
    gpkg.now = start + gpkg.retry - 1
    assert _shown(told, places) == "" and gpkg.readings == 1
    gpkg.now = start + gpkg.retry
    assert _shown(told, places) == "56" and gpkg.readings == 2
    gpkg.state = 6
    assert _shown(told, places) == "" and gpkg.readings == 2, "a minute again"
    gpkg.counts[places.subset, 6] = 55  # counted by the layers to filter
    assert _shown(told, places) == "55" and gpkg.readings == 2
    gpkg.state = 7
    gpkg.now += gpkg.share
    assert _shown(told, places) == "" and gpkg.readings == 2
    places.edited = True  # edited meanwhile: not a minute
    assert _shown(told, places) == "56" and gpkg.readings == 3
    places.filter('"type" = 2', 12)
    assert _shown(told, places) == "12" and gpkg.readings == 4, "another filter: at once"


@pytest.fixture
def long_table(places, gpkg, monkeypatch):
    """``places`` in a table of a GeoPackage of more rows than are read at once, filtered: ``tasks`` are those started,
    run by the test (``run``), ``counts`` what each finds (None: too long for it)."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    state = types.SimpleNamespace(tasks=[], counts=[57], gpkg=gpkg)
    places.every = importlib.import_module(PKG + ".adapters.modules.long_reads").MOST_AT_ONCE + 1
    read = feature_count.exact_feature_count
    # What was counted for the file as it is, without a reading; with a budget of 0, that or nothing
    monkeypatch.setattr(feature_count, "exact_feature_count", lambda layer, budget=None, again=True: (
        feature_count.counted_before(layer) if layer.subsetString() and (
            budget == 0 or feature_count.counted_before(layer) is not None) else read(layer, budget, again)))
    monkeypatch.setattr(feature_count, "count_in_file", lambda file, budget: state.counts.pop(0))

    def submit_query(owner, attribute, layer, _description, compute, deliver, quiet=False):
        assert quiet, "nobody is told: a later look asks again"
        slot = types.SimpleNamespace(cancelled=False)
        subset = layer.subsetString()

        def cancel():
            slot.task, slot.cancelled = None, True

        def run():
            assert not slot.cancelled
            count, slot.task = compute(None), None
            if count is not None:
                gpkg.counts[subset, gpkg.state] = count  # kept for the file as it is, for who asks next
            deliver(count)
        slot.task, slot.cancel, slot.run = slot, cancel, run
        state.tasks.append(slot)
        setattr(owner, attribute, slot)
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.qgis.async_query"), "submit_query", submit_query)
    places.filter('"type" = 1', 57)
    return state


def test_what_a_filter_leaves_of_a_long_table_is_counted_in_a_task(told, places, long_table):
    """2026-12-28: read here while the task of a panel read too, each feature let it go first: QGIS 4.4 was held 0.66 s
    for a budget of 0.3."""
    assert [told._showing(places) for _turn in range(3)] == [-1] * 3
    assert len(long_table.tasks) == 1 and long_table.gpkg.readings == 0, "no number meanwhile, and one task"
    long_table.tasks[0].run()
    assert [told._showing(places) for _turn in range(3)] == [57] * 3
    assert len(long_table.tasks) == 1 and long_table.gpkg.readings == 0


def test_the_map_of_the_relations_does_not_wait_for_a_task(told, places, long_table):
    """It is drawn once: no later turn would say the number."""
    assert told.counted([places])[0][2] == "57" and long_table.tasks == []


@pytest.mark.parametrize("every", [50_000, -1])  # -1: QGIS did not count the table it had just opened again
def test_a_table_not_known_to_be_long_has_its_number_at_once(told, places, long_table, every):
    places.every = every
    assert told._showing(places) == 57 and long_table.tasks == [] and long_table.gpkg.readings == 1


def test_a_long_table_the_task_did_not_count_in_time_is_not_read_here(told, places, long_table):
    long_table.counts[:] = [None, 57]
    told._showing(places)
    long_table.tasks[0].run()
    assert [told._showing(places) for _turn in range(3)] == [-1] * 3
    assert len(long_table.tasks) == 1 and long_table.gpkg.readings == 0
    long_table.gpkg.now += long_table.gpkg.retry
    assert told._showing(places) == -1 and len(long_table.tasks) == 2, "once more a minute later, in a task too"
    long_table.tasks[1].run()
    assert told._showing(places) == 57 and long_table.gpkg.readings == 0


def test_a_count_given_up_or_of_another_filter_is_asked_again(told, places, long_table):
    told._showing(places)
    long_table.tasks[0].cancel()  # the data of the layer changed
    assert told._showing(places) == -1 and len(long_table.tasks) == 2
    places.filter('"type" = 2', 12)
    assert told._showing(places) == -1 and len(long_table.tasks) == 3
    long_table.counts[:] = [12]
    long_table.tasks[2].run()
    assert told._showing(places) == 12


def test_the_reading_of_a_panel_counts_its_long_table(duo, told, places, long_table, monkeypatch):
    """It begins with that count (``long_reads.read_in``): a second one would slow both down."""
    reads = duo.ctrl._facets.reads
    monkeypatch.setattr(reads, "_slot", types.SimpleNamespace(cancel=lambda: None), raising=False)
    monkeypatch.setattr(reads, "_key", "read")
    monkeypatch.setattr(reads, "_of", ("L", places.subset))
    assert told._showing(places) == -1 and long_table.tasks == []
    monkeypatch.setattr(reads, "_of", ("L", '"type" = 9'))  # another filter
    assert told._showing(places) == -1 and len(long_table.tasks) == 1


def test_the_count_of_a_long_table_goes_with_the_project(duo, told, places, long_table):
    told._fresh()
    told._showing(places)
    duo.ctrl._generation += 1
    told._fresh()
    assert long_table.tasks[0].cancelled and told._counts == {}


def _late_layers(gpkg, count):
    """``count`` layers of one file, each longer to read than its budget."""
    layers = [Layer(f"t{index}", 300, key=f"K{index}", path="/no/city.gpkg") for index in range(count)]
    for index, layer in enumerate(layers):
        layer.filter(f'"type" = {index}', index + 1)
    gpkg.step = 0.4
    return layers


def test_the_layers_of_a_file_written_once_are_not_all_read_in_one_turn(told, gpkg):
    """Ten layers of one file: one turn held the interface for all of them, a minute after another program wrote the file
    (review of the follow-ups of #187)."""
    layers = _late_layers(gpkg, 10)
    assert len(told.counted(layers)) == 10 and gpkg.readings == 10, "each for its new filter"
    gpkg.state = 2
    gpkg.now += gpkg.retry
    known, start = [], gpkg.now
    while gpkg.now < start + 10 * (0.5 + gpkg.step * (gpkg.share + 1)):
        before = gpkg.readings
        known.append(len(told.counted(layers)))
        assert gpkg.readings - before <= 1
        gpkg.now += 0.5
    assert known[0] == 1 and known[-1] == 10 and gpkg.readings == 20


def test_each_layer_of_a_file_written_often_has_its_turn(told, gpkg):
    """The first ones took the turn of the others again and again: five of ten never had their number back (second review
    of the follow-ups of #187). One no longer looked at does not hold the others back."""
    layers = _late_layers(gpkg, 10)
    told.counted(layers)
    gpkg.now += gpkg.retry
    gone, read = layers.pop(0), {layer.id(): 0 for layer in layers}
    gpkg.state = 2
    told.counted([layers[0], gone])  # it waits for its turn, the oldest
    for turn in range(2400):  # twenty minutes
        if not turn % 10:
            gpkg.state += 1
        for known in told.counted(layers):
            read[known.layer_id] += 1
        gpkg.now += 0.5
    assert min(read.values()) >= 5, read


def test_what_was_read_for_another_reason_holds_nobody_back(told, places, gpkg, monkeypatch):
    """A PostgreSQL layer being edited is read at each turn: it had a GeoPackage wait for ever, and one long reading had
    them wait for minutes, in the next project too (second review of the follow-ups of #187)."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    late, = _late_layers(gpkg, 1)
    assert _shown(told, late) == "1"
    monkeypatch.setattr(feature_count, "_estimated_postgres", lambda layer: layer.providerType() == "postgres")
    monkeypatch.setattr(feature_count, "_is_geopackage", lambda layer: layer.providerType() == "ogr")
    served = Layer("served", 300, provider="postgres", key="P")
    served.filter('"type" = 1', 7)
    served.edited, gpkg.state, start = True, 2, gpkg.now
    while _figures(told, served, late)[1:] != [("1", "")]:
        gpkg.now += 0.5
        assert gpkg.now < start + gpkg.retry + 1


def test_the_turns_begin_again_with_another_project(duo, told, gpkg):
    first, second = _late_layers(gpkg, 2)
    told.counted([first, second])
    gpkg.state, gpkg.step = 2, 20.0
    gpkg.now += gpkg.retry
    assert len(told.counted([first, second])) == 1
    duo.ctrl._generation += 1  # what ``reload`` does when a project is read
    gpkg.step = 0.4
    assert len(told.counted([first, second])) == 2
    gpkg.state = 3
    gpkg.now += gpkg.retry
    assert len(told.counted([first, second])) == 1


def test_a_reading_out_of_its_turn_does_not_shorten_the_wait(told, gpkg):
    layers = _late_layers(gpkg, 3)
    told.counted(layers)
    gpkg.state = 2
    gpkg.now += gpkg.retry
    gpkg.step = 1.0
    assert len(told.counted(layers)) == 1, "the first one, for a second"
    gpkg.step = 0.01
    layers[1].filter('"type" = 9', 9)
    assert len(told.counted(layers)) == 2, "another filter: at once"
    gpkg.now += 2.0
    assert len(told.counted(layers)) == 2, "the last one still waits"
    gpkg.now += gpkg.share
    assert len(told.counted(layers)) == 3


@pytest.mark.parametrize("filtered, known", [(2, 2), (0, 1)])
def test_a_long_reading_out_of_its_turn_does_not_have_the_others_wait(told, gpkg, filtered, known):
    """Of a layer that waits, or of the one just read at its turn."""
    layers = _late_layers(gpkg, 3)
    told.counted(layers)
    gpkg.state, gpkg.step = 2, 1.0
    gpkg.now += gpkg.retry
    assert len(told.counted(layers)) == 1
    gpkg.step = 20.0
    layers[filtered].filter('"type" = 8', 8)
    gpkg.now += 5.0
    assert len(told.counted(layers)) == known
    gpkg.step = 1.0
    gpkg.now += gpkg.share
    assert len(told.counted(layers)) == known + 1


def test_edits_begun_while_a_layer_waits_for_its_turn_are_read_once_saved(told, gpkg):
    first, second = _late_layers(gpkg, 2)
    told.counted([first, second])
    gpkg.state = 2
    gpkg.now += gpkg.retry
    gpkg.step = 1.0
    assert len(told.counted([first, second])) == 1
    second.edited = True
    assert _shown(told, second) == ""
    second.edited, gpkg.state = False, 3
    assert _shown(told, second) == "2"


def test_a_file_written_all_the_time_does_not_hold_the_interface(told, places, gpkg):
    """Edited or not, a layer long to read is not read at each turn (review of the follow-ups of #187)."""
    gpkg.step = 0.4
    places.filter('"type" = 1', 57)
    for places.edited in (False, True):
        gpkg.readings, start = 0, gpkg.now
        for _turn in range(600):
            gpkg.state += 1
            told.counted([places])
            gpkg.now += 0.5
        assert 2 <= gpkg.readings and gpkg.readings * gpkg.step < (gpkg.now - start) / gpkg.share + 2 * gpkg.step


def test_a_geopackage_read_in_time_is_not_left(told, places, gpkg):
    """Late, then in time (a warm disk): what was late is forgotten."""
    gpkg.step = 1.0
    places.filter('"type" = 1', 57)
    assert _shown(told, places) == "57"
    gpkg.now += gpkg.retry * 10
    gpkg.state, gpkg.step, places.shown = 2, 0.01, 58
    assert _shown(told, places) == "58"
    gpkg.state, places.shown = 3, 59
    gpkg.now += 0.5  # the next turn
    assert _shown(told, places) == "59", "at once: it is quick to read"
    places.filter('"type" = 2', 12)
    gpkg.step = 1.0
    assert _shown(told, places) == "12"
    gpkg.now += gpkg.share
    gpkg.step, gpkg.state, places.edited = 0.01, 4, True  # in time, less than a minute after
    assert _shown(told, places) == "12"
    gpkg.state, places.edited, places.shown = 5, False, 11
    assert _shown(told, places) == "11", "saved: at once"


def test_a_reading_that_gave_no_number_is_made_once_more(told, places, gpkg):
    """A cold disk, or a file another program locked for a while: the layer had no number as long as its file stayed the
    same (review of #220). One that is too long is not read every minute."""
    gpkg.step = 0.4
    places.filter('"type" = 1', None)
    start = gpkg.now
    assert _shown(told, places) == "" and gpkg.readings == 1
    gpkg.now = start + gpkg.retry - 1
    assert _shown(told, places) == "" and gpkg.readings == 1, "not yet"
    gpkg.now, gpkg.step, places.shown = start + gpkg.retry, 0.1, 57
    assert _shown(told, places) == "57" and gpkg.readings == 2
    gpkg.step = 0.4
    places.filter('"type" = 2', None)
    for _turn in range(1200):  # ten minutes
        assert told.counted([places]) == []
        gpkg.now += 0.5
    assert gpkg.readings == 4
    places.filter('"type" = 3', None)
    assert _shown(told, places) == "" and gpkg.readings == 5
    gpkg.counts[places.subset, gpkg.state] = 12  # by the layers to filter, within a longer time
    gpkg.now += gpkg.retry
    assert _shown(told, places) == "12" and gpkg.readings == 5


@pytest.mark.parametrize("step", [0.01, 0.25])
def test_a_quick_layer_of_a_file_written_all_the_time_does_not_hold_the_interface(told, places, gpkg, step):
    """A quarter of a second of each half second, its reading being in time (review of #220): it says its number of a few
    seconds ago instead. One that takes no time is read as the file is written."""
    gpkg.step = step
    places.filter('"type" = 1', 0)
    start, oldest = gpkg.now, 0
    for turn in range(600):
        gpkg.state += 1
        places.shown = turn
        said, = told.counted([places])
        oldest = max(oldest, turn - int(said.count))
        gpkg.now += 0.5
    assert gpkg.readings * step < (gpkg.now - start) / gpkg.share + step
    assert oldest <= (0 if step == 0.01 else 15)
    places.edited = True
    places.shown = 601
    assert _shown(told, places) == "601", "its own edits: at once"


@pytest.fixture
def written(tables, to_filter, tmp_path, monkeypatch):
    """Layers to filter of one GeoPackage, each filtered: ``shown`` is what each keeps now, ``step`` what a reading
    takes, ``read`` those made, ``write`` writes the file."""
    path = tmp_path / "city.gpkg"
    path.write_bytes(b"")
    found = types.SimpleNamespace(shown={}, read=[], step=0.01, tables=tables)

    def read_count(_path, _table, _index, subset, _budget):
        found.read.append(subset)
        tables.now += found.step
        return found.shown[subset]

    def write():
        with open(path, "ab") as file:
            file.write(b"x")

    def layers(count):
        made = [Layer(f"t{index}", 300, key=f"T{index}", path=str(path)) for index in range(count)]
        for index, layer in enumerate(made):
            layer.filter(f"n = {index}", 0)
            found.shown[layer.subsetString()] = index
        return made
    monkeypatch.setattr(tables.module, "_read_count", read_count)
    tables.module._CACHE.clear()
    tables.answers, tables.step = [280] * 100, 0.0
    found.write, found.layers, found.of = write, layers, to_filter
    return found


def test_a_layer_to_filter_whose_file_was_written_says_its_new_number(told, written):
    """Another layer of its file saved, or another program: « 12 shown » was said until its filter changed, wrong or not
    (review of #220). The band, for which it is too long to read, has its number back from that reading."""
    layer, = written.layers(1)
    written.shown["n = 0"], written.step = 12, 0.6
    assert written.of(layer) == [12] and _figures(told, layer)[0][0] == "12" and len(written.read) == 1
    written.write()
    written.shown["n = 0"] = 11
    written.tables.now += written.tables.every
    assert [written.of(layer) for _look in range(3)] == [[11]] * 3 and len(written.read) == 2
    assert _figures(told, layer)[0][0] == "11"
    written.write()
    written.shown["n = 0"] = 10
    written.tables.now += 10
    assert written.of(layer) == [11] and len(written.read) == 2, "nobody waits for it: not that soon"
    written.tables.now += 10
    assert written.of(layer) == [10] and len(written.read) == 3
    written.write()
    layer.filter("n = 9", 0)
    written.shown["n = 9"] = 3
    assert written.of(layer) == [3], "another filter: at once"


def test_the_layers_to_filter_of_a_file_written_all_the_time_do_not_hold_the_interface(written):
    """Each has its turn, the one counted first before the others."""
    layers = written.layers(5)
    written.step = 0.4
    for _look in range(3):
        written.of(*layers)
    start, before = written.tables.now, len(written.read)
    assert before == 5
    for _look in range(1200):  # ten minutes
        written.write()
        written.tables.now += 0.5
        made = len(written.read)
        assert written.of(*layers) == [0, 1, 2, 3, 4] and len(written.read) - made <= 1
    reads = written.read[before:]
    assert len(reads) * written.step < (written.tables.now - start) / 30 + 1
    assert max(map(reads.count, set(reads))) - min(reads.count(f"n = {index}") for index in range(5)) <= 1


def test_a_whole_table_to_filter_whose_file_was_written_says_its_new_number(tables, to_filter, tmp_path):
    """Features deleted in the middle of a large table: QGIS, which counts its fids, says the same number as before."""
    layer, = _tables_of(tmp_path, 1)
    tables.answers, tables.step = [280, 270], 0.01
    assert to_filter(layer) == [280]
    (tmp_path / "t0.gpkg").write_bytes(b"x")
    tables.now += tables.every
    assert [to_filter(layer) for _look in range(3)] == [[270]] * 3 and len(tables.read) == 2


def test_quick_layers_to_filter_are_all_counted_again_in_one_look(written):
    layers = written.layers(20)
    written.step = 0.001
    assert written.of(*layers) == list(range(20))
    written.write()
    for subset in written.shown:
        written.shown[subset] += 100
    written.tables.now += written.tables.every
    assert written.of(*layers) == list(range(100, 120)) and len(written.read) == 40


def test_a_file_is_asked_of_the_system_once_a_look(told, written, monkeypatch):
    """Three times for each layer of the band, twice a second: 220 ms of each half second for ten layers of one file on a
    slow disk (26/12/2026)."""
    layers, asked, real = written.layers(10), [], written.tables.module.os.stat
    told.counted(layers)
    written.of(*layers)
    written.tables.now += 1000
    monkeypatch.setattr(written.tables.module.os, "stat", lambda path, *a, **k: asked.append(str(path)) or real(path, *a, **k))
    assert len(told.counted(layers)) == 10
    names = [name for name in asked if "city.gpkg" in name]
    assert len(names) == 2, names  # the file and its write-ahead log
    del asked[:]
    written.of(*layers)
    assert len([name for name in asked if "city.gpkg" in name]) == 2


def test_the_band_of_the_panels_asks_for_the_file_of_its_layer_once(duo, told, places, written, monkeypatch):
    places.filter("n = 0", 0)
    written.shown["n = 0"] = 12
    keys, asked, real = list(told._shown()), [], written.tables.module.os.stat
    told.figures(keys)
    written.tables.now += 1000
    monkeypatch.setattr(written.tables.module.os, "stat", lambda path, *a, **k: asked.append(str(path)) or real(path, *a, **k))
    assert told.figures(keys)
    assert [name for name in asked if "places.gpkg" in name] == [places.path, places.path + "-wal"]


def test_a_layer_to_filter_has_its_number_back_after_a_file_locked_for_long(written):
    """Locked at its two tries: it had no number any more, whatever was written afterwards (review of the follow-ups of
    #220). ``None`` is a reading that a lock refuses."""
    layer, = written.layers(1)
    written.shown["n = 0"] = 10
    assert written.of(layer) == [10]
    written.write()
    written.shown["n = 0"] = None
    for _try in range(3):
        written.tables.now += written.tables.retry
        assert written.of(layer) == [None]
    assert len(written.read) == 3, "read once more a minute later, no more"
    written.write()
    written.shown["n = 0"] = 9
    written.tables.now += 1
    assert written.of(layer) == [9]


def test_a_layer_to_filter_read_again_has_the_whole_time_it_had_first(written, monkeypatch):
    """What the ones before it had left of the look cut its reading, and its number was lost for a minute."""
    layers, needs, real = written.layers(2), [0.25, 0.8], written.tables.module._read_count

    def within(path, table, index, subset, budget):
        written.step = needs[int(subset[-1])]
        count = real(path, table, index, subset, budget)
        return count if budget >= written.step else None
    monkeypatch.setattr(written.tables.module, "_read_count", within)
    assert written.of(layers[0]) == [0] and written.of(layers[1]) == [1]
    written.tables.now += 1
    written.write()
    written.shown.update({"n = 0": 10, "n = 1": 11})
    assert written.of(*layers) == [10, 11], "the quick one, counted first, is read again before the long one"


@pytest.mark.parametrize("how", ["saved between two turns", "without its filter"])
def test_a_number_kept_a_while_is_not_said_after_the_edits_of_the_layer(told, places, gpkg, how):
    """Edited and saved by a script between two turns, or freed of its filter, edited, then filtered again: the band said
    the number of before for up to 9 seconds (review of the follow-ups of #220)."""
    gpkg.step = 0.25
    places.filter('"type" = 1', 10)
    assert _shown(told, places) == "10"
    if how == "without its filter":
        places.filter("", 300)
        assert _shown(told, places) == "300"
        places.edited = True
        told.counted([places])
        places.edited = False
    else:
        places.every = 293
    gpkg.state = 2
    places.filter('"type" = 1', 3)
    assert _shown(told, places) == "3"


def test_the_second_try_of_a_reading_is_not_spent_while_the_layer_is_edited(told, places, gpkg):
    """Nothing is read then (``feature_count.count_in_file``): the number was never said, its edits taken back."""
    gpkg.step = 0.4
    places.filter('"type" = 1', None)
    assert _shown(told, places) == ""
    places.edited = True
    gpkg.now += gpkg.retry
    assert _shown(told, places) == "" and gpkg.readings == 1
    places.edited, places.shown = False, 57
    assert _shown(told, places) == "57" and gpkg.readings == 2


@pytest.fixture
def memory(told, places, monkeypatch):
    """``places`` in a GeoPackage of ``/vsimem/``: no state of its file, its readings, a clock. ``rows``: what its file
    holds under its filter, ``edits``: what its edits add, ``fids``: ``MAX(fid) - MIN(fid) + 1``, what QGIS says of it."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    criteria = importlib.import_module(PKG + ".ui.controllers.panel_criteria")
    file = types.SimpleNamespace(now=1000.0, step=0.01, readings=0, rows=130_000, edits=0, fids=150_000,
                                 life=criteria.SHOWN_LIFE, share=criteria.LATE_SHARE, late=criteria.MEMORY_LATE)

    def read(layer, budget=None, again=True):
        file.readings += 1
        file.now += file.step
        return None if file.rows is None or file.edits is None else file.rows + file.edits

    def read_file(layer, allowed):
        assert layer.subsetString(), "for a filter only"
        count = read(layer)
        return None if count is None else count - file.edits
    places.path = "/vsimem/places.gpkg"
    monkeypatch.setattr(feature_count, "count_in_file", read_file)
    monkeypatch.setattr(feature_count, "_is_geopackage", lambda layer: True)
    monkeypatch.setattr(feature_count, "exact_feature_count", read)
    monkeypatch.setattr(feature_count, "_buffered", lambda layer: file.edits)
    monkeypatch.setattr(places, "featureCount", lambda: file.fids + (file.edits or 0))
    monkeypatch.setattr(places, "isModified", lambda: file.edits != 0)
    monkeypatch.setattr(places, "dataProvider", lambda: types.SimpleNamespace(featureCount=lambda: file.fids))
    monkeypatch.setattr(criteria, "_now", lambda: file.now)
    return file


def test_a_large_geopackage_in_memory_is_counted_and_not_at_each_turn(told, places, memory):
    """It said ``MAX(fid) - MIN(fid) + 1``, noted as its total too (review of #187). Its file has no state to keep a count
    for: counted again ``SHOWN_LIFE`` seconds later, and once its edits are saved."""
    number = importlib.import_module(PKG + ".ui.controllers.panel_criteria")._number
    assert _shown(told, places) == number(130_000) and memory.readings == 1
    memory.rows = 57
    places.filter('"type" = 1', 57)
    assert told.counted([places])[0][2:4] == ("57", number(130_000)) and memory.readings == 2
    memory.rows = 130_001
    places.filter("", 150_000)
    assert _shown(told, places) == number(130_001) and memory.readings == 3, "another filter was read since"
    memory.rows = 130_002
    memory.now += memory.life - 1
    assert _shown(told, places) == number(130_001) and memory.readings == 3
    memory.now += 1
    assert _shown(told, places) == number(130_002) and memory.readings == 4
    memory.edits = 1
    assert _shown(told, places) == number(130_003) and memory.readings == 4, "its edits added, not counted again"
    memory.edits = 2
    assert _shown(told, places) == number(130_004) and memory.readings == 4
    memory.edits, memory.rows = 0, 130_004
    assert _shown(told, places) == number(130_004) and memory.readings == 5, "saved: counted again"
    memory.rows, memory.fids = 130_010, 150_006  # saved between two looks: QGIS says another number
    assert _shown(told, places) == number(130_010) and memory.readings == 6
    memory.edits = None  # a transaction
    assert _shown(told, places) == "" and memory.readings == 6
    memory.edits, memory.rows = 0, 130_009  # saved, QGIS saying the same number
    assert _shown(told, places) == number(130_009) and memory.readings == 7


def test_another_project_forgets_what_a_geopackage_in_memory_held(duo, told, places, memory):
    assert told.counted([places]) and memory.readings == 1
    duo.ctrl._generation += 1  # what ``reload`` does when a project is read
    memory.rows = 120_000
    number = importlib.import_module(PKG + ".ui.controllers.panel_criteria")._number
    assert _shown(told, places) == number(120_000) and memory.readings == 2


def test_a_geopackage_in_memory_first_counted_while_it_is_edited_adds_its_edits_once(told, places, memory):
    number = importlib.import_module(PKG + ".ui.controllers.panel_criteria")._number
    memory.edits = 2
    assert _shown(told, places) == number(130_002)
    memory.edits = 3
    assert _shown(told, places) == number(130_003) and memory.readings == 1


def test_a_geopackage_in_memory_under_the_threshold_says_what_qgis_counted(told, places, memory):
    memory.rows = None  # not read
    memory.fids, memory.edits = 300, 1
    assert _shown(told, places) == "301" and memory.readings == 0
    memory.fids, memory.edits = 301, 0  # saved
    assert _shown(told, places) == "301"
    memory.edits = None  # a transaction: QGIS counts what it shows
    assert _shown(told, places) == "301" and memory.readings == 0


@pytest.mark.parametrize("seen", [True, False])
@pytest.mark.parametrize("step", [0.01, 0.4])
def test_what_a_filter_kept_in_memory_is_not_said_after_edits_made_without_it(told, places, memory, step, seen):
    """A small table: the filter removed, an attribute changed and saved, the filter set again (third review of the
    follow-ups of #187)."""
    memory.fids, memory.rows, memory.step = 300, 50, step
    places.filter('"type" = 1', 50)
    assert _shown(told, places) == "50"
    places.filter("", 300)
    memory.edits = 1 if seen else 0
    assert _shown(told, places) == str(300 + memory.edits)
    memory.edits, memory.rows = 0, 49
    places.filter('"type" = 1', 49)
    assert _shown(told, places) == "49"


def test_a_geopackage_in_memory_long_to_count_is_not_counted_again_soon(told, places, memory):
    """Two seconds each half a minute, for a file nobody writes (second review of the follow-ups of #187)."""
    number = importlib.import_module(PKG + ".ui.controllers.panel_criteria")._number
    for rows, step in ((None, 0.1), (130_000, 2.0)):
        memory.rows, memory.step, memory.readings, start = rows, step, 0, memory.now
        said = "" if rows is None else number(rows)
        assert _shown(told, places) == said and memory.readings == 1
        memory.now = start + memory.late - 1
        assert _shown(told, places) == said and memory.readings == 1
        memory.now = start + memory.late


def test_a_filtered_geopackage_in_memory_is_not_read_at_each_turn(told, places, memory):
    """Read in time, it was read again twice a second (review of #187); read late once, its number must not stay for the
    whole session: nothing tells that its file changed (review of the follow-ups of #187)."""
    places.filter('"type" = 1', 57)
    memory.rows = 57
    assert _shown(told, places) == "57" and memory.readings == 1
    memory.rows = 58
    memory.now += memory.life
    assert _shown(told, places) == "58" and memory.readings == 2
    memory.edits = 1
    assert _shown(told, places) == "59" and memory.readings == 2, "its edits added"
    memory.edits, memory.rows = 0, 60
    assert _shown(told, places) == "60" and memory.readings == 3, "saved"
    memory.now += memory.life
    memory.step, memory.rows = 2.0, 61
    assert _shown(told, places) == "61" and memory.readings == 4, "late: said, and kept"
    memory.rows = 12  # written by a script
    memory.now += memory.life * 3
    assert _shown(told, places) == "61" and memory.readings == 4
    memory.now += memory.late
    assert _shown(told, places) == "12" and memory.readings == 5


def test_the_features_deleted_from_a_geopackage_in_memory_do_not_count_it_again(told, places, memory, monkeypatch):
    """Those its filter hides are given back (``_not_given``), its file not read again for each of them; no number when
    they cannot be looked for."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    given = {"back": 0}
    monkeypatch.setattr(feature_count, "_not_given", lambda layer, budget: given["back"])
    places.filter('"type" = 1', 57)
    memory.rows = 57
    assert _shown(told, places) == "57" and memory.readings == 1
    for deleted in range(1, 5):
        memory.edits, given["back"] = -deleted, deleted - 1  # one of them was shown
        assert _shown(told, places) == "56" and memory.readings == 1
    given["back"] = None
    assert _shown(told, places) == "" and memory.readings == 1
    given["back"] = 0
    assert _shown(told, places) == "53" and memory.readings == 1


def test_several_geopackages_in_memory_are_counted_again_one_after_the_other(told, memory, monkeypatch):
    """All of them: half kept the number of before for ever (second review of the follow-ups of #187)."""
    memory.step = 0.2
    layers = [Layer(f"t{index}", 300, key=f"K{index}", path=f"/vsimem/t{index}.gpkg") for index in range(10)]
    for layer in layers:
        monkeypatch.setattr(layer, "featureCount", lambda: memory.fids)
    number = importlib.import_module(PKG + ".ui.controllers.panel_criteria")._number
    assert len(told.counted(layers)) == 10 and memory.readings == 10
    memory.now += memory.life
    memory.rows = 120_000
    for turn in range(200):
        before = memory.readings
        said = [known.count for known in told.counted(layers)]
        assert len(said) == 10 and memory.readings - before <= 1, "the number of before meanwhile"
        memory.now += 0.5
    assert said == [number(120_000)] * 10


def test_a_layer_of_one_geometry_type_out_of_a_mixed_table_says_the_count_qgis_reads(told, places, monkeypatch):
    """QGIS counts it by reading, its filter included (QgsOgrProvider): its count is right, and this module does not
    read it (``feature_count.read_by_qgis``; review)."""
    feature_count = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    monkeypatch.setattr(feature_count, "_is_geopackage", lambda layer: True)
    monkeypatch.setattr(places, "source", lambda: f"{places.path}|layername=places|geometrytype=Point"
                        + (f"|subset={places.subset}" if places.subset else ""))
    places.filter('"type" = 1', 57)
    assert [told.counted([places])[0][2] for _turn in range(2)] == ["57", "57"]


def test_another_project_forgets_what_was_counted(duo, told, places):
    """The same layer id on a file that changed: « 57 of 300 » would be said of 100 places."""
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert _said(told, KEYS) == "57 of 300 places kept"
    places.every = 100
    duo.ctrl._generation += 1  # what ``reload`` does when a project is read
    assert _said(told, KEYS) == "57 of 100 places kept" and places.copies == 2


def test_layers_no_longer_filtered_are_not_said_kept_nor_offered_to_unfilter(duo, told, places):
    """The panel still holds them as filtered when their filter was removed elsewhere (the dialog of QGIS, the
    agent): the band counts them, with no verb, and its link clears."""
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert told.figures(KEYS).filtered
    places.filter("", 300)
    assert _said(told, KEYS) == "300 places" and not told.figures(KEYS).filtered and told.filtered(KEYS) == []


def test_a_filtered_layer_that_is_not_counted_is_unfiltered_by_the_link_too(duo, told, monkeypatch):
    """A point cloud has no features to count: the band says no number, and « Unfilter » all the same."""
    cloud = types.SimpleNamespace(id=lambda: "L", name=lambda: "cloud", isValid=lambda: True,
                                  subsetString=lambda: "Classification = 2", source=lambda: "/c.copc.laz")
    monkeypatch.setattr(duo.ctrl._project, "mapLayer", lambda key: cloud if key == "L" else None, raising=False)
    _applied(duo, "L")
    said = told.figures(KEYS)
    assert said.layers == () and said.filtered and told.filtered(KEYS) == ["L"]


def test_a_block_of_the_panels_window_reads_and_takes_back_its_own_panels_alone(duo, told, places, monkeypatch):
    """The band of a block of the panels window (``only``, review of 19/12/2026): what waits and what is kept by the
    other panels, on their own layers, is not said there; its « Unfilter » and « Clear » touch its panels alone. The
    band of the dock still says every panel: one choice for all of them."""
    from core.modules.band_words import sentence
    roads = Layer("roads", 80, key="R", path=places.path)
    monkeypatch.setattr(duo.ctrl._project, "mapLayer", {"L": places, "R": roads}.get, raising=False)
    modules = duo.ctrl.modules()
    modules = [dict(module, rows=[dict(row, layer_id="R") for row in module["rows"]]) if module["id"] == "m2"
               else module for module in modules]
    duo.ctrl.save(model.with_module(modules, model.copy_module(modules, "m1", "Third")))
    places.chosen = 36
    choose(duo, "m1", 3)
    assert _said(told, ["module_m2"]) == "36 of 300 places chosen"
    alone = told.figures(["module_m2"], only=True)
    assert sentence(alone) == "" and not alone.waiting and not alone.filtered
    assert told.figures(["module_m1"], only=True).waiting
    places.filter('"type" = 1', 36)
    _applied(duo, "L")
    assert told.filtered(["module_m2"]) == ["L"] and told.filtered(["module_m2"], only=True) == []
    assert not told.figures(["module_m2"], only=True).filtered and told.figures(["module_m1"], only=True).filtered
    # The choice the panels of the project share is read with theirs (PanelFacets.of, review of 20/12/2026): the
    # layers of the others read there are not said in the band of a block
    known = duo.ctrl._facets.known
    monkeypatch.setattr(duo.ctrl._facets, "known", lambda key: types.SimpleNamespace(layers=("L", "R"), told=("L", "R")))
    assert not told.figures(["module_m2"], only=True).filtered and told.filtered(["module_m2"], only=True) == []
    assert told.figures(["module_m2"]).filtered  # the band of the dock: every layer read together
    monkeypatch.setattr(duo.ctrl._facets, "known", known)
    asked = []
    monkeypatch.setattr(duo.ctrl._dock, "_unfilter_menu", types.SimpleNamespace(unfilter=asked.append), raising=False)
    told.unfilter(["module_m2"], only=True)
    told.unfilter_layer(["module_m2"], "L", only=True)
    assert asked == []
    told.unfilter(["module_m1"], only=True)
    assert asked == [["L"]]
    reset = []
    monkeypatch.setattr(duo.ctrl, "act", lambda name, command: reset.append((name, command)))
    monkeypatch.setattr(duo.ctrl, "run", lambda name, command: reset.append(("alone", name, command)))
    monkeypatch.setattr(told, "every", lambda: {"module_m1": [1], "module_m2": [], "module_m3": [1]})
    told.clear("module_m2", among=["module_m2"])
    assert reset == [("alone", "m2", "reset")]  # its mate in the dock is left as it is
    reset.clear()
    told.clear("module_m1", among=["module_m1", "module_m2"])  # the duo in its block: both, one step
    assert reset == [("m1", "reset")]
    reset.clear()
    told.clear("module_m2")  # the band of the dock: the others that choose too (the mate of m2 is reset with it)
    assert reset == [("m2", "reset"), ("m3", "reset")]


def test_a_choice_made_over_a_filter_keeps_the_link_that_removes_it(duo, told, places):
    """« Clear » while nothing is filtered: with a filter in place the link unfilters, whatever waits over it."""
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    places.chosen = 12
    choose(duo, "m1", 3)
    said = told.figures(KEYS)
    assert _said(told, KEYS) == "12 of 57 places chosen" and said.filtered and told.filtered(KEYS) == ["L"]


def test_a_choice_that_selects_nothing_over_a_filter_waits_all_the_same(duo, told, places):
    """The selection colour while a choice waits for Filter, whatever it selects: nothing here."""
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    choose(duo, "m1", 3)
    said = told.figures(KEYS)
    assert said.waiting and said.filtered and said.state == "kept", "nothing selected: the filter is counted"


def test_a_choice_a_filter_was_made_from_is_kept_and_waits_no_more(duo, told, places):
    """FILTERING under the panel filtered from its choice (the driver saw the selection live through the new filter):
    the choice stays a criterion, the band says what is kept, in the blue of Filter (chosen by the user on 18/12/2026).
    A choice made over a filter that was already there waits, even when it selects all it shows."""
    places.filter('"type" = 1', 57)
    places.chosen = 57
    choose(duo, "m1", 3)
    assert _said(told, KEYS) == "57 of 57 places chosen" and told.figures(KEYS).waiting
    duo.ctrl._driver.went_through = lambda key: key == "L"
    said = told.figures(KEYS)
    assert _said(told, KEYS) == "57 of 300 places kept" and said.filtered and not said.waiting
    assert told.every()["module_m1"], "the choice is still a criterion"
    places.chosen = 0  # Filter did not give the selection back: the same
    assert _said(told, KEYS) == "57 of 300 places kept" and not told.figures(KEYS).waiting
    places.filter("", 300)  # unfiltered since: the choice waits again
    assert told.figures(KEYS).waiting


def test_a_panel_that_applies_by_itself_waits_for_nothing(duo, told, places):
    """Its pass is on the way: nothing is selected meanwhile, the band does not flash the selection colour."""
    choose(duo, "m1", 3)
    assert told.figures(KEYS).waiting
    duo.ctrl.set_direct(True)  # « Filter directly » of the dock
    assert not told.figures(KEYS).waiting


def test_a_layer_another_panel_filtered_is_said_with_its_name(duo, told, places):
    """The band of the duo m1 + m2 counts a layer that a panel of another tab filtered: it names it, while the layer
    holds what that panel wrote; the duo's own filter is never named."""
    from core.modules.cross import fingerprint
    places.filter('"type" = 1', 57)
    carried = {"print": fingerprint('"type" = 1'), "conditions": ['"type" = 1'], "base": ""}
    stale = {"print": fingerprint('"type" = 2'), "conditions": ['"type" = 2'], "base": ""}

    def stamped(walk, own=None):
        modules = [module for module in duo.ctrl.modules() if module["title"] != "Walk"]
        modules = model.with_module(modules, model.copy_module(modules, "m1", "Walk"))
        duo.ctrl.save([dict(module, applied={"L": walk}) if module["title"] == "Walk"
                       else dict(module, applied={"L": own}) if own and module["id"] == "m1" else module
                       for module in modules])

    stamped(carried)
    assert _said(told, KEYS) == "57 of 300 places kept by « Walk »" and told.filtered(KEYS) == ["L"]
    stamped(stale)  # filtered since by something else: Walk is not who filtered it
    assert _said(told, KEYS) == "57 of 300 places kept"
    stamped(carried, own=carried)  # filtered by the duo too: its own, not named
    assert _said(told, KEYS) == "57 of 300 places kept"


def test_every_other_panel_that_filtered_the_layer_is_named_never_the_mate(duo, told, places):
    """Two panels of other tabs hold the layer: both are named. The mate of the duo is never named, even when the
    band is read for one half only."""
    from core.modules.cross import fingerprint
    places.filter('"type" = 1 AND "size" > 2', 40)
    walk = {"print": fingerprint("x"), "conditions": ['"type" = 1'], "base": ""}
    bike = {"print": fingerprint("y"), "conditions": ['"size" > 2'], "base": ""}
    modules = duo.ctrl.modules()
    for title in ("Walk", "Bike"):
        modules = model.with_module(modules, model.copy_module(modules, "m1", title))
    duo.ctrl.save([dict(module, applied={"L": walk if module["title"] == "Walk" else bike})
                   if module["title"] in ("Walk", "Bike") else module for module in modules])
    assert _said(told, KEYS) == "40 of 300 places kept by « Walk, Bike »"
    duo.ctrl.save([dict(module, applied={"L": walk}) if module["id"] == "m2" else module
                   for module in duo.ctrl.modules() if module["title"] != "Bike"])
    assert _said(told, ["module_m1"]) == "40 of 300 places kept", "m2 is the mate of m1: the duo filtered it"


def test_a_block_of_the_window_names_the_block_that_filtered_its_layer_in_grey_and_its_unfilter_keeps_that_filter(
        duo, told, places, monkeypatch):
    """A layer filtered by two blocks of the panels window (decided on 20/12/2026): the band of the block that did not
    filter it names the one that did, as the window names it, in grey, not the blue of a filter of its own; the band
    of a block that filtered it too names the other « also ». What its « Unfilter » asks about (``shared``, read once),
    and « Keep »: the button takes back the conditions of its panels alone there. The band of the dock does not
    change."""
    from core.modules.band_words import KEPT, REST, aspect, sentence
    from core.modules.cross import fingerprint
    places.filter('"type" = 1', 57)
    carried = {"print": fingerprint('"type" = 1'), "conditions": ['"type" = 1'], "base": ""}
    modules = duo.ctrl.modules()
    modules = model.with_module(modules, model.copy_module(modules, "m1", "Walk"))
    walk = next(module["id"] for module in modules if module["title"] == "Walk")
    walks = ["module_" + walk]
    duo.ctrl.save([dict(module, applied={"L": carried}) if module["id"] == walk else module for module in modules])
    blocks = {}  # the blocks as the window names them: {panel: (who, name)}
    window = types.SimpleNamespace(named=lambda key, title: blocks.get(key, (key, title)),
                                   follow_panels=lambda: None, flush_bands=lambda: None)
    monkeypatch.setattr(duo.ctrl._dock, "_fm_panels", types.SimpleNamespace(_panels_window=window), raising=False)
    alone = told.figures(KEYS, only=True)
    assert sentence(alone) == "57 of 300 places kept by « Walk »"  # not in the window: the name of the panel
    assert alone.filtered and alone.theirs and aspect(alone) == REST
    blocks.update({walks[0]: (walks[0], "Walks"), "module_m1": ("module_m1", "Places"),
                   "module_m2": ("module_m1", "Places")})
    assert sentence(told.figures(KEYS, only=True)) == "57 of 300 places kept by « Walks »"
    assert _said(told, KEYS) == "57 of 300 places kept by « Walk »"  # the band of the dock: as before
    assert told.shared(KEYS) == (["L"], [("L", "places", ((walks[0], "Walks"),), False)], False)
    assert told.shared(KEYS, "elsewhere") == ([], [], False)
    own = told.figures(walks, only=True)  # the block that filtered it: its own filter, in blue
    assert sentence(own) == "57 of 300 places kept" and not own.theirs and aspect(own) == KEPT
    assert told.shared(walks)[:2] == (["L"], [])
    # Filtered by the duo too: each block names the other « also », in blue; a duo is named once
    duo.ctrl.save([dict(module, applied={"L": carried}) if module["id"] in (walk, "m1", "m2") else module
                   for module in duo.ctrl.modules()])
    both = told.figures(KEYS, only=True)
    assert sentence(both) == "57 of 300 places kept, also by « Walks »" and not both.theirs and aspect(both) == KEPT
    assert sentence(told.figures(walks, only=True)) == "57 of 300 places kept, also by « Places »"
    assert told.shared(walks) == (["L"], [("L", "places", (("module_m1", "Places"),), True)], True)
    assert _said(told, KEYS) == "57 of 300 places kept"  # the band of the dock: its own filter, not named
    # Two blocks of one name are two: the question says both
    blocks.update({walks[0]: (walks[0], "Places")})
    copy = model.copy_module(duo.ctrl.modules(), "m1", "Walk again")
    duo.ctrl.save(model.with_module(duo.ctrl.modules(), dict(copy, applied={"L": carried})))
    again = ["module_" + copy["id"]]
    assert told.shared(again)[1][0].others == (("module_m1", "Places"), (walks[0], "Places"))
    # Its answer: the button takes the layers, the conditions of the panels of the block alone on those kept
    asked = []
    menu = types.SimpleNamespace(unfilter=lambda ids, kept=(), panels=(): asked.append((ids, list(kept), list(panels))))
    monkeypatch.setattr(duo.ctrl._dock, "_unfilter_menu", menu, raising=False)
    told.take(KEYS, ["L", "V"], ["L"])
    told.take(KEYS, ["L"])
    told.take(KEYS, [])
    assert asked == [(["L", "V"], ["L"], ["m1", "m2"]), (["L"], [], [])]
    duo.ctrl._feedback = object()  # a panel at work: nothing
    told.take(KEYS, ["L"])
    duo.ctrl._feedback = None
    assert len(asked) == 2


def test_the_figures_name_the_layer_the_duo_is_about_and_those_linked_under_it(duo, told, monkeypatch):
    layers = {"L": Layer("places", 36, key="L"), "V": Layer("visits", 90, key="V"), "D": Layer("districts", 4, key="D")}
    layers["L"].chosen, layers["V"].chosen, layers["D"].chosen = 12, 30, 1
    monkeypatch.setattr(duo.ctrl._project, "mapLayer", layers.get, raising=False)
    reading = types.SimpleNamespace(told=("L", "V"), layers=("D", "L", "V"))
    monkeypatch.setattr(duo.ctrl._facets, "known", lambda host_id: reading)
    choose(duo, "m1", 3)
    assert _said(told, KEYS) == "12 of 36 places chosen · 30 of 90 visits"
    layers["L"].filter("x", 12), layers["V"].filter("x", 30), layers["D"].filter("x", 1)
    _applied(duo, "D", "V", "L")
    # The districts only lead to the places: what is chosen there is said by the band already
    assert _said(told, KEYS) == "12 of 36 places kept · 30 of 90 visits"
    assert sorted(told.filtered(KEYS)) == ["D", "L", "V"], \
        "what Unfilter is asked: the layers counted, and the one the choice is made on, filtered too"


def test_unfilter_of_the_band_asks_the_button_for_the_layers_of_the_panels(duo, told, places, monkeypatch):
    """The link « Unfilter »: the same way as the layers chosen in the menu of the button, one step of Undo."""
    asked = []
    monkeypatch.setattr(duo.ctrl._dock, "_unfilter_menu", types.SimpleNamespace(unfilter=asked.append), raising=False)
    told.unfilter(KEYS)
    assert asked == [], "nothing is filtered: nothing to remove"
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    duo.ctrl._feedback = object()
    told.unfilter(KEYS)
    duo.ctrl._feedback = None
    assert asked == [], "a panel at work is left alone"
    told.unfilter(KEYS)
    assert asked == [["L"]]


def _filters(duo, **layers):
    modules = duo.ctrl.modules()
    for module in modules:
        module["applied"] = {layer: {"print": "p", "conditions": ["x"], "base": ""}
                             for layer in layers.get(module["id"], "")}
    duo.ctrl.save(modules)


def test_some_layers_are_left_with_no_filter_the_others_with_what_was_there_before_the_panels(duo):
    """« Unfilter » of a block of the panels window that keeps the filter of another block on ``L`` (20/12/2026): its
    panels take back their conditions there, ``V``, theirs alone, is left with nothing; one step of Undo."""
    _filters(duo, m1="LV", m2="L")
    duo.history.add("m1")
    duo.history.add("m2")
    assert duo.ctrl.release(["L", "V"], ["V"], ["m1", "m2"]) == {"L", "V"}
    assert duo.ran == [("m2", "unfilter", ["L"], []), ("m1", "unfilter", ["L", "V"], ["V"])]
    assert [set(group) for group in duo.ctrl._duos._groups] == [{"m1", "m2"}]
    # Each was told what the other held before the click, whichever went first (runner.unfilter, ``released``)
    held = {"print": "p", "conditions": ["x"], "base": ""}
    assert duo.told == {"m2": {"m1": {"L": held, "V": held}}, "m1": {"m2": {"L": held}}}


def test_a_panel_that_fails_leaves_its_kept_layers_as_they_are_and_the_others_to_the_button(duo):
    """Review of 20/12/2026: the panel failed where its own conditions were asked for; its layers to keep the filter
    of another block stay as they are (``done``), not those to be left with no filter: the button clears them."""
    _filters(duo, m1="LV", m2="L")
    duo.history.add("m1")
    duo.history.add("m2")
    duo.failing["m2"] = "refused"
    assert duo.ctrl.release(["L", "V"], ["V"], ["m1", "m2"]) == {"L"}
    duo.ctrl.run = lambda *args, **kwargs: None  # being edited: all they hold stays as it is, as before
    assert duo.ctrl.release(["L", "V"], ["V"], ["m1", "m2"]) == {"L", "V"}


def test_a_layer_is_released_by_the_panels_that_filter_it_and_no_other_layer_is(duo):
    _filters(duo, m1="LV", m2="L")
    duo.history.add("m1")
    duo.history.add("m2")
    assert duo.ctrl.release(["L", "elsewhere"], names=["m1", "m2"]) == {"L"}
    assert duo.ran == [("m2", "unfilter", ["L"], []), ("m1", "unfilter", ["L"], [])]  # the last one applied first
    assert duo.ctrl._duos._groups == [{"m2": 3, "m1": 4}], "one Undo takes both"
    duo.ran.clear()
    assert duo.ctrl.release(["V"], names=["m1", "m2"], whole=True) == {"V"}
    assert duo.ran == [("m1", "unfilter", ["V"], ["V"])]
    duo.ran.clear()
    assert duo.ctrl.release(["elsewhere"], names=["m1", "m2"]) == set() and duo.ran == []


def test_a_layer_left_without_any_filter_is_cleared_by_the_last_of_the_two(duo):
    _filters(duo, m1="L", m2="L")
    duo.history.add("m1")
    duo.history.add("m2")
    duo.ctrl.release(["L"], names=["m1", "m2"], whole=True)
    assert duo.ran == [("m2", "unfilter", ["L"], []), ("m1", "unfilter", ["L"], ["L"])]


def test_nothing_is_released_while_an_operation_is_under_way(duo):
    _filters(duo, m1="L")
    duo.ctrl._feedback = object()
    try:
        assert duo.ctrl.release(["L"], names=["m1"]) == {"L"} and duo.ran == []
    finally:
        duo.ctrl._feedback = None


def test_a_panel_being_edited_keeps_its_layers_and_one_that_fails_leaves_them_to_the_button(duo, monkeypatch):
    """2026-12-18 (review): a panel that could not take its conditions back counted its layers as given back all the
    same, and the click did nothing more. Being edited, it says so and they stay; without its page, they are the
    button's to clear; failed, they are too when nothing was to be left on them, and stay when its own conditions
    were asked for: the button would clear the filter that was there before them too."""
    _filters(duo, m1="L", m2="V")
    answers = {"m1": None, "m2": types.SimpleNamespace(error="refused")}
    monkeypatch.setattr(duo.ctrl, "run", lambda module_id, command, **_more: answers[module_id])
    assert duo.ctrl.release(["L"], names=["m1"]) == {"L"} == duo.ctrl.release(["L"], names=["m1"], whole=True)
    assert duo.ctrl.release(["V"], names=["m2"], whole=True) == set()
    assert duo.ctrl.release(["V"], names=["m2"]) == {"V"}
    # The panels left are not asked: their layers stay with those of the one that failed, or go to the button with them
    duo.history.add("m1")
    duo.history.add("m2")  # the last one applied, asked first
    assert duo.ctrl.release(["L", "V"], names=["m1", "m2"]) == {"L", "V"}
    assert duo.ctrl.release(["L", "V"], names=["m1", "m2"], whole=True) == set()
    page, asked = duo.ctrl.tab, []
    monkeypatch.setattr(duo.ctrl, "tab", lambda name: None if name == "m1" else page(name))
    monkeypatch.setattr(duo.ctrl, "run", lambda module_id, command, **_more: asked.append(module_id))
    assert duo.ctrl.release(["L"], names=["m1"]) == set() and asked == []


# --- the steps of one click: several duos, the Unfilter button, the passes a panel asks by itself -----------------

KEY = "filtermate_unfilter"


def test_a_larger_group_takes_in_the_groups_it_holds(duo):
    duos = duo.ctrl._duos
    duos._together({"m1": 1, "m2": 2})
    duos._together({"m1": 5, "m2": 6})
    duos._together({"m1": 1, "m2": 2, "m3": 3})
    assert duos._groups == [{"m1": 5, "m2": 6}, {"m1": 1, "m2": 2, "m3": 3}]
    duos._together({"m3": 9})  # one step alone is no group
    assert len(duos._groups) == 2


def test_clear_of_the_band_is_one_step_of_undo_however_many_panels_it_resets(duo, told, monkeypatch):
    """2026-12-18 (review): « Clear » reset each duo in its turn, one step of Undo for each."""
    modules = duo.ctrl.modules()
    duo.ctrl.save(model.changed_module(model.with_module(modules, model.copy_module(modules, "m1", "Third")), "m3",
                                       place="top"))
    choose(duo, "m2", 5)
    choose(duo, "m3", 4)
    plain = duo.ctrl.run
    monkeypatch.setattr(duo.ctrl, "run", lambda module_id, command, confirmed=False, released=None: plain(
        module_id, "unfilter" if command == "reset" else command))
    told.clear("module_m2")
    assert sorted(name for name, _command in duo.ran) == ["m1", "m2", "m3"]
    assert [sorted(group) for group in duo.ctrl._duos._groups] == [["m1", "m2", "m3"]]
    assert duo.ctrl._duos.clicks("m1") == (1, 0)
    duo.ran.clear()
    duo.ctrl.act("m1", "undo")
    assert sorted(duo.ran) == [("m1", "undo"), ("m2", "undo"), ("m3", "undo")]
    assert duo.ctrl._duos.clicks("m1") == (0, 1)


def test_the_band_is_busy_while_a_panel_asks_about_its_large_targets(duo, told):
    duo.ctrl._confirming = object()
    try:
        assert told.is_busy()
    finally:
        duo.ctrl._confirming = None


def _click_of_the_menu(duo):
    """The panel m1 gave back its layer (its step 1), the button cleared another one (its operation 7)."""
    duos = duo.ctrl._duos
    _filters(duo, m1="L")
    marks = duos.marks()
    duo.ctrl.release(["L"], names=["m1"])
    duos.together_since(marks, {KEY: 7})
    duo.ran.clear()
    return duos


def test_the_click_on_unfilter_and_the_step_of_the_panel_it_was_made_with_are_taken_together(duo):
    """2026-12-18 (review): one click in the menu of Unfilter, two steps of Undo. Undo enters by the click, the
    newest (``HistoryController._take_unfilter``): the step of the panel follows."""
    duos = _click_of_the_menu(duo)
    assert duos._groups == [{"m1": 1, KEY: 7}]
    assert duos.made_with(KEY, 7) == {"m1": 1} and duos.made_with(KEY, 8) == {} and duos.made_with(KEY, None) == {}
    assert duos.joined(KEY) == ({7}, set()) and duos.clicks("m1") == (1, 0)
    assert duos.joined("another history") == (set(), set())
    assert duos.ready_with(KEY, 7) is True
    duos.take_with(KEY, 7, True)
    assert duo.ran == [("m1", "undo")] and duos.joined(KEY) == (set(), {7})
    assert duos.take_with(KEY, 7, True) == [] and len(duo.ran) == 1  # no longer the next step of the panel
    duos.take_with(KEY, 7, False)
    assert duo.ran[-1] == ("m1", "redo")


def test_the_tooltip_reads_the_words_of_the_whole_click(duo):
    """``HistoryController._click_words``: from the click of the button, the words of the steps of the panels it
    takes with it; from the steps of the panels, the click they were made with."""
    duos = _click_of_the_menu(duo)
    assert duos.click_of(KEY, [1]) == 7 and duos.click_of(KEY, [2, 9]) is None and duos.click_of(KEY, []) is None
    said = duos.said_with(KEY, 7, True)
    assert said == ["step of m1"] == duo.ctrl.said_with(KEY, 7, True)
    assert duos.said_with(KEY, 7, False) == [] and duos.said_with(KEY, 8, True) == []  # nothing undone; another click
    duos.take_with(KEY, 7, True)
    assert duos.said_with(KEY, 7, True) == [] and duos.said_with(KEY, 7, False) == said
    assert duo.ctrl.click_of(KEY, [1]) == 7


def test_the_click_is_counted_as_the_bar_counts_the_steps_of_the_panels(duo, monkeypatch):
    """While the panel the bar serves is edited, Undo walks its steps alone (``walked``): the click of the button
    made with a step of another panel is no longer counted with it, and counts for itself."""
    duos = _click_of_the_menu(duo)
    assert duos.joined(KEY, "m2") == ({7}, set())
    monkeypatch.setattr(duo.ctrl, "_panel_editing", lambda key: key == "module_m2")
    assert duos.walked("m2") == ["m2"] and duos.joined(KEY, "m2") == (set(), set())
    assert duos.joined(KEY, "m1") == ({7}, set())  # from the other panel, the one edited is left out, not m1


def test_the_step_of_the_panel_undone_alone_leaves_the_click_alone(duo):
    """The banner of the panels window took the step of the panel back: the click of the button, undone after it,
    finds nothing to take with it."""
    duos = _click_of_the_menu(duo)
    duo.ctrl.run("m1", "undo")
    duo.ran.clear()
    assert duos.take_with(KEY, 7, True) == [] and duo.ran == []


def test_a_panel_at_work_keeps_the_click_from_being_half_undone(duo):
    duos = _click_of_the_menu(duo)
    duo.ctrl._feedback = object()
    try:
        assert duos.ready_with(KEY, 7) is False and duos.ready_with(KEY, 8) is True
        assert duos.take_with(KEY, 7, True) == [] and duo.ran == []
    finally:
        duo.ctrl._feedback = None


def test_redo_of_the_step_of_the_panel_asks_for_the_click_made_with_it(duo, monkeypatch):
    """Redo enters by the step of the panel, the oldest one undone (``act``): the click of the button follows, and
    says them both (``HistoryController.take_unfilter_of``)."""
    duos, asked = _click_of_the_menu(duo), []
    history = types.SimpleNamespace(redo_lost=lambda: frozenset(), take_unfilter_of=lambda op_id, undo, said: (
        asked.append((op_id, undo, said)) or True))
    monkeypatch.setattr(duo.ctrl._dock, "_history_controller", lambda: history, raising=False)
    duos.take_with(KEY, 7, True)
    run = duo.ctrl.run
    monkeypatch.setattr(duo.ctrl, "run", lambda module_id, command: types.SimpleNamespace(
        error=run(module_id, command).error, done={"L": "Layer"}))  # it changed a layer: its words are said
    duo.ctrl.act("m1", "redo")
    assert duo.ran[-1] == ("m1", "redo") and asked == [(7, False, ("step of m1",))]
    duo.history.add("m2")  # a step of no click of the button
    duo.ctrl.act("m1", "undo")
    assert len(asked) == 1


def test_the_passes_one_gesture_asks_of_two_panels_are_one_step_of_undo(duo):
    """2026-12-18 (review): a choice the card of the other panel follows asked for the pass of both, and Undo took
    them one by one."""
    duos, lot = duo.ctrl._duos, {}
    duos.asked("m1", lot)
    assert duos.lot("m1") is lot and duos.lot("m2") is None
    duo.history.add("m1")
    duos.over()
    assert lot == {"m1": 1} and duos._groups == [] and duos.lot("m1") is None
    duos.asked("m2", lot)
    duos.over(canceled=True)  # refused: no step, nothing put with the first
    assert lot == {"m1": 1} and duos._groups == []
    duos.asked("m2", lot)
    duo.history.add("m2")
    duos.over()
    assert duos._groups == [{"m1": 1, "m2": 2}] and duos.clicks("m1") == (1, 0)
    duos.asked("m1", None)  # a pass alone
    duo.history.add("m1")
    duos.over()
    assert duos._groups == [{"m1": 1, "m2": 2}] and duos.clicks("m1") == (2, 0)


def test_the_project_is_read_once_to_say_every_panel_and_again_after(duo, monkeypatch):
    store = support.controller_module.store
    reads, plain = [], store.read_modules
    monkeypatch.setattr(store, "read_modules", lambda: reads.append(True) or plain())
    duo.ctrl.refresh_status()
    assert len(reads) == 1 and duo.ctrl._read_once is None
    duo.ctrl.modules()
    assert len(reads) == 2


# --- each half of the dock chosen separately ------------------------------------------------------------------------

@pytest.fixture
def apart(duo, monkeypatch):
    """m1 and m3 above, m2 below, a duo with m1; ``apart.show(above, below)``: the panels that show."""
    ctrl, duo.states["m3"] = duo.ctrl, "none"
    modules = model.with_module(ctrl.modules(), model.copy_module(ctrl.modules(), "m1", "Third"))
    ctrl.save(model.changed_module(modules, "m3", place="top"))
    view_module = importlib.import_module(PKG + ".ui.layout.duo_view")

    class View:
        apart, shown = True, ("", "")
        _sections = types.SimpleNamespace(detached=set(), _own=frozenset(),
                                          _is_custom=lambda key: str(key).startswith("module_"))
        working, on = view_module.DuoView.working, True
        explorer, _above_filtering = view_module.DuoView.explorer, view_module.DuoView._above_filtering

        def _open_keys(self):
            return tuple(key or None for key in self.shown)

        def showing(self):
            return self.shown

        def served(self):
            return [key for key in self.shown if key.startswith("module_")]

        def said(self):
            return []

        def under_agent(self):
            return False

        def update_criteria(self):
            pass
    ctrl._view = duo.view = View()
    ctrl._dock._fm_sections.is_open = lambda key: key in duo.view.shown
    told = []
    monkeypatch.setattr(ctrl._driver, "set_mates", told.append, raising=False)
    duo.told = told

    def show(above, below):
        duo.view.shown = (above, below)
        ctrl.halves_changed()
    duo.show = show
    show("module_m1", "module_m2")
    yield duo
    ctrl._view = None


def test_the_two_panels_that_show_work_together_whatever_the_project_says(apart):
    duos = apart.ctrl._duos
    assert duos.of("m2") == ["m1", "m2"] and duos.duo("m2") == ["m1", "m2"]
    apart.show("module_m3", "module_m2")
    assert duos.of("m2") == duos.of("m3") == duos.acting("m3") == ["m3", "m2"]
    assert duos.of("m1") == ["m1"]  # its mate shows with another one
    assert duos.duo("m3") == ["m3"] and duos.duo("m2") == ["m2"], "each margin keeps to the layers of its panel"
    assert apart.told[-1] == {"module_m3": "module_m2", "module_m2": "module_m3"}, "their choices are crossed"


def test_a_panel_beside_a_section_of_filtermate_works_alone(apart):
    for pair in (("exploring", "module_m2"), ("", "module_m2")):
        apart.show(*pair)
        assert apart.ctrl._duos.of("m2") == ["m2"]
    apart.show("module_m1", "filtering")
    assert apart.ctrl._duos.of("m1") == ["m1"]


def test_one_filter_and_one_undo_for_the_two_panels_that_show(apart):
    apart.show("module_m3", "module_m2")
    choose(apart, "m3", 3)
    choose(apart, "m2", 5)
    apart.ran.clear()
    apart.ctrl.act("m2", "filter")
    assert sorted(apart.ran) == [("m2", "filter"), ("m3", "filter")]
    apart.ran.clear()
    apart.ctrl.act("m3", "undo")
    assert sorted(apart.ran) == [("m2", "undo"), ("m3", "undo")]


def test_above_filtering_a_choice_selects_and_the_bar_stays_with_filtering(apart):
    """Asked on 17/12/2026: a custom panel in the place of EXPLORING; the filter comes after, with a predicate and a
    buffer. With FILTERING folded, or elsewhere, the panel filters by itself."""
    apart.show("module_m1", "filtering")
    apart.ctrl.section_opened("filtering")
    choose(apart, "m1", 4)
    assert apart.ctrl.active_id() is None
    for below in ("", "exporting"):
        apart.show("module_m1", below)
        apart.ctrl.section_opened(below or None)
        choose(apart, "m1", 5 if below else 6)
        assert apart.ctrl.active_id() == "m1"


def test_the_bar_names_the_panels_it_acts_on(apart):
    apart.show("module_m3", "module_m2")
    apart.ctrl.section_opened("module_m2")
    titles = {module["id"]: module["title"] for module in apart.ctrl.modules()}
    assert apart.ctrl.served_titles() == [titles["m3"], titles["m2"]]
    assert apart.ctrl.filtering() == []  # Unfilter takes back what those that filter wrote
    modules = apart.ctrl.modules()
    modules[0]["applied"] = modules[1]["applied"] = {"L": {"print": "p", "conditions": ["x"], "base": ""}}
    apart.ctrl.save(modules)
    assert apart.ctrl.filtering() == ["m2"] and apart.ctrl.filtering(["m1", "m3"]) == ["m1"]
    apart.ctrl.section_opened("filtering")
    assert apart.ctrl.served_titles() == []


def test_a_mate_in_its_own_panel_stays_one(apart):
    apart.view._sections.detached.add("module_m1")
    apart.show("module_m3", "module_m2")
    assert apart.ctrl._duos.of("m1") == ["m1", "m2"] and apart.ctrl._duos.of("m3") == ["m3"]


def test_the_cross_of_a_layer_in_the_list_of_the_band_unfilters_it_alone(duo, told, places, monkeypatch):
    """« + N layers »: each layer filtered has its cross, that removes its filter alone (chosen on 18/12/2026)."""
    asked = []
    monkeypatch.setattr(duo.ctrl._dock, "_unfilter_menu", types.SimpleNamespace(unfilter=asked.append), raising=False)
    assert not any(layer.held for layer in told.figures(KEYS).layers)
    told.unfilter_layer(KEYS, "L")
    assert asked == [], "nothing is filtered: nothing to remove"
    places.filter('"type" = 1', 57)
    _applied(duo, "L")
    assert [layer.held for layer in told.figures(KEYS).layers] == [True]
    told.unfilter_layer(KEYS, "X")
    assert asked == [], "a layer the band does not count is left alone"
    told.unfilter_layer(KEYS, "L")
    assert asked == [["L"]]


def test_the_band_of_a_panel_above_filtering_counts_only_what_filter_left_from_its_layer():
    """Review of 20/12/2026: any filter of a layer to filter was counted and freed by the band, whoever set it, and
    whatever layer was the source since."""
    below = importlib.import_module(PKG + ".ui.controllers.panel_criteria").PanelCriteria._below
    layers = {"R": "roads", "B": "buildings"}
    view = types.SimpleNamespace(explorer=lambda: "module_m1")
    native = types.SimpleNamespace(under_panel=lambda: True, left_filtered=lambda: ["R", "B", "gone"],
                                   _sections=types.SimpleNamespace(view=view))
    dock = types.SimpleNamespace(_fm_native=native, current_layer=types.SimpleNamespace(id=lambda: "A"))
    panels = types.SimpleNamespace(
        _dock=dock, _project=types.SimpleNamespace(mapLayer=layers.get),
        _facets=types.SimpleNamespace(known=lambda key: None),
        modules=lambda: [dict(id="m1", rows=[dict(layer_id="A")]), dict(id="m2", rows=[dict(layer_id="Z")])])
    criteria = types.SimpleNamespace(_panels=panels)
    assert below(criteria, ["module_m1"]) == ["roads", "buildings"], "a layer gone meanwhile is not said"
    assert below(criteria, ["module_m2"]) == [], "another panel than the one above FILTERING"
    dock.current_layer = types.SimpleNamespace(id=lambda: "Z")  # the source is a layer the panel does not read
    assert below(criteria, ["module_m1"]) == []
    panels._facets = types.SimpleNamespace(known=lambda key: types.SimpleNamespace(layers=["Z"]))
    assert below(criteria, ["module_m1"]) == ["roads", "buildings"], "a table of the panel leads to that layer"
    native.under_panel = lambda: False  # EXPLORING is back above FILTERING
    assert below(criteria, ["module_m1"]) == []
    dock._fm_native = None
    assert below(criteria, ["module_m1"]) == []


def test_a_panel_is_read_without_what_filter_of_filtering_added_for_its_choice(duo):
    """Decided by the user on 20/12/2026 (« Toutes ses barres »): its charts keep all their bars once its choice
    filters, whether its own Filter applied it or the one of FILTERING under it."""
    ctrl = duo.ctrl
    facets, modules = ctrl._facets, {module["id"]: module for module in ctrl.modules()}
    ctrl._dock._fm_native = types.SimpleNamespace(left_by=lambda host: (
        {"L": ('"fid" IN (3, 5)',)} if host == model.section_key("m1") else {}))
    held = {"L": dict(conditions=['"n" > 2'], base="")}
    own = dict(modules["m1"], applied=held)
    assert facets._applied(own) == {"L": dict(conditions=['"n" > 2', '"fid" IN (3, 5)'], base="")}
    assert held == {"L": dict(conditions=['"n" > 2'], base="")}, "what the panel holds is not changed"
    assert facets._applied(dict(modules["m1"], applied={})) == {"L": dict(conditions=['"fid" IN (3, 5)'])}
    assert facets._applied(dict(modules["m2"], applied=held)) is held, "the other panel: as it is"
    assert [panel.applied for panel in facets._shown([own])] == [facets._applied(own)]
    ctrl._dock._fm_native = None
    assert facets._applied(own) is held


# --- « List · Card » on the widget: the results and the card of a feature are one (21/12/2026) ----------------------


def _view(duo, panel, kind, **more):
    """Save a row of ``kind`` (the results, a card) of the layer L in ``panel``; its id."""
    kinds = importlib.import_module(PKG + ".core.modules.kinds")
    modules = duo.ctrl.modules()
    tab = next(module for module in modules if module["id"] == panel)
    base = dict(id=model.new_row_id(tab), kind=kind, layer_id="L", layer_name="Layer", title="", field="name")
    duo.ctrl.save(model.with_row(modules, panel, kinds.get(kind).make(base, key="id", fields=["n"], **more)))
    _APP.processEvents()
    return base["id"]


def _saved(duo, row_id):
    return next(row for module in duo.ctrl.modules() for row in module["rows"] if row["id"] == row_id)


def test_the_results_above_the_card_of_their_duo_do_not_offer_to_be_turned(duo):
    """The classic duo: the results above, the card of the line clicked below. Turned, they would be two cards."""
    results, card = _view(duo, "m1", "results"), _view(duo, "m2", "record")
    duo.ctrl.reload()
    assert duo.ctrl.tab("m1").control(results).views.isHidden()
    assert duo.ctrl.tab("m2").control(card).views.isHidden()


@pytest.mark.parametrize("direct", [False, True])
def test_the_results_turned_into_a_card_keep_the_feature_chosen_and_ask_no_pass(duo, direct):
    ctrl = duo.ctrl
    if direct:
        ctrl.set_direct(True)  # « Filter directly » of the dock: the panels apply by themselves
    results = _view(duo, "m1", "results", chosen=[7], name="Seven", lines=8)
    assert all(bool(module.get("auto")) is direct for module in ctrl.modules())
    tab = ctrl.tab("m1")
    control = tab.control(results)
    assert type(control).__name__ == "ResultsControl" and not control.views.isHidden()
    applied, ran = _saved(duo, results), list(duo.ran)
    taken = []
    ctrl._take_map, ctrl._take_bar = lambda: taken.append("map"), lambda tab: taken.append("bar")
    control.views.button("record").click()
    _APP.processEvents()
    row = _saved(duo, results)
    assert (row["kind"], row["chosen"], row["name"]) == ("record", [7], "Seven")
    assert row["other_view"]["lines"] == 8 and type(tab.control(results)).__name__ == "RecordControl"
    assert duo.ran == ran and "m1" not in ctrl._auto, "nothing is chosen: no pass, none waiting"
    assert taken == [], "nor is the selection of EXPLORING, or the shared bar, taken for it"
    tab.control(results).views.button("results").click()
    _APP.processEvents()
    back = _saved(duo, results)
    assert {name: back[name] for name in applied} == applied and type(tab.control(results)).__name__ == "ResultsControl"
    assert duo.ran == ran


def test_list_card_follows_the_panels_that_work_together_now(duo):
    """Review of 21/12/2026: the panel beside was the mate the project names, not the one a feature chosen goes to
    (``PanelDuos.of``); with the halves of the dock chosen separately, they are the two panels that show."""
    ctrl = duo.ctrl
    results, card = _view(duo, "m1", "results"), _view(duo, "m2", "record")
    ctrl.reload()
    assert ctrl.tab("m1").control(results).views.isHidden()
    together = ctrl._duos.of
    ctrl._duos.of = lambda module_id, modules=None, mates=None: [module_id]  # each works alone now
    ctrl.halves_changed()
    assert not ctrl.tab("m1").control(results).views.isHidden() and not ctrl.tab("m2").control(card).views.isHidden()
    read = []
    modules = ctrl.modules
    ctrl.modules = lambda: read.append(1) or modules()
    ctrl._show_turns()
    assert len(read) == 1, "the project is read once for all the panels"
    ctrl.modules, ctrl._duos.of = modules, together
    ctrl.halves_changed()
    assert ctrl.tab("m1").control(results).views.isHidden() and ctrl.tab("m2").control(card).views.isHidden()


@pytest.mark.parametrize("between", ["without its filter", "edited"])
def test_the_number_of_a_long_reading_on_a_server_comes_back(served, told, places, monkeypatch, between):
    """Its filter undone then redone, or its edits saved: the guess of the planner was said until another filter, that
    reading being the last one made (second review of the follow-ups of #220)."""
    monkeypatch.setattr(places, "featureCount", lambda: 1 if places.subset else places.every)  # the planner
    served.step = 1.0
    places.filter('"type" = 1', 57)
    assert _shown(told, places) == "57"
    if between == "edited":
        places.edited = True
        for _turn in range(3):
            told.counted([places])
        places.edited, places.shown = False, 58
        assert served.readings == 1, "not read at each turn while it is edited"
    else:
        places.filter("", 300)
        told.counted([places])
        places.filter('"type" = 1', 58)
    assert _shown(told, places) == "58" and served.readings == 2


@pytest.mark.parametrize("provider, cheap, most", [("WFS", False, 0), ("postgres", True, 1), ("ogr", False, 0)])
def test_a_look_asks_no_more_of_a_service_or_a_database_than_its_own_count(monkeypatch, tmp_path, provider, cheap, most):
    """« featureCount() » of a WFS layer is a request, that of an estimated table that answers -1 too; the state of a
    remote GeoPackage is one more (second review of the follow-ups of #220)."""
    module = importlib.import_module(PKG + ".adapters.qgis.feature_count")
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    layer, asked = Layer("far", 300, provider=provider, key="F", path=str(tmp_path / "far.gpkg")), []
    if provider == "ogr":
        monkeypatch.setattr(module, "_is_geopackage", lambda _layer: True)
        layer.filter("n = 0", 300)
    monkeypatch.setattr(layer, "featureCount", lambda: asked.append("count") or 300, raising=False)
    monkeypatch.setattr(probe, "counts_cheaply", lambda _layer: cheap)
    monkeypatch.setattr(module, "_file_times", lambda path: asked.append(path))
    shown = importlib.import_module(PKG + ".ui.controllers.target_counts").ShownCounts()
    for look in range(3):
        asked.clear()
        assert shown.of([layer]) == {"F": 300 if cheap else None}
        assert len(asked) == most or cheap and not look, asked  # the first look counts the layer


def test_a_long_look_that_counts_nothing_still_reads_again_a_file_written(written, monkeypatch):
    """Many files on a slow disk: their states alone took the time, and the number of before was said for good."""
    layers, real = written.layers(3), Layer.featureCount
    assert written.of(*layers) == [0, 1, 2]
    written.write()
    written.shown.update({"n = 0": 10, "n = 1": 11, "n = 2": 12})

    def slow(layer):
        written.tables.now += 0.11
        return real(layer)
    monkeypatch.setattr(Layer, "featureCount", slow)
    for _look in range(3):
        written.tables.now += 60
        said = written.of(*layers)
    assert said == [10, 11, 12]


def test_a_look_that_counted_for_long_does_not_read_again_too(written):
    """A filter just set is waited for: the layers whose file was written are for the next look."""
    layers = written.layers(2)
    assert written.of(*layers) == [0, 1]
    written.write()
    written.step = 0.5
    written.shown.update({"n = 0": 10, "n = 5": 5})
    layers[1].filter("n = 5", 0)
    assert written.of(*layers) == [0, 5]
    assert written.of(*layers) == [10, 5]


def test_a_whole_table_keeps_its_number_when_its_file_is_gone(tables, to_filter, tmp_path):
    """Its share lost, or replaced by a file not there yet: the number was that of its « fid », holes included."""
    layer, = _tables_of(tmp_path, 1)
    tables.answers, tables.step = [270, 271], 0.01
    assert to_filter(layer) == [270]
    held = (tmp_path / "t0.gpkg").read_bytes()
    (tmp_path / "t0.gpkg").unlink()
    tables.now += 100
    assert [to_filter(layer) for _look in range(3)] == [[270]] * 3
    (tmp_path / "t0.gpkg").write_bytes(held + b"x")
    assert to_filter(layer) == [271]


def test_a_transaction_does_not_spend_the_first_try_of_a_reading(told, places, gpkg):
    """Nothing is read in a transaction: once it is taken back, a cold disk still leaves a second try."""
    gpkg.transaction, places.edited = True, True
    places.filter('"type" = 1', 57)
    assert _shown(told, places) == ""
    gpkg.transaction, places.edited, places.shown = False, False, None
    assert _shown(told, places) == ""
    places.shown = 57
    gpkg.now += gpkg.retry
    assert _shown(told, places) == "57"


def test_a_choice_on_a_layer_the_panel_did_not_read_yet_is_said(duo, told, monkeypatch):
    """2026-12-29: the panel was last read before the widget of the choice was put, for one of a table linked to the
    layer Filter filters: the choice that filter is made from was said empty."""
    def reading(*layers):
        return types.SimpleNamespace(covers=layers.__contains__,
                                     joined=lambda one, other: one in layers and other in layers)
    asked, ctrl = [], duo.ctrl
    facets = types.SimpleNamespace(known=lambda _host: reading("R"), of=lambda host: asked.append(host) or reading("L", "R"))
    choose(duo, "m1", 3)
    with monkeypatch.context() as patched:
        patched.setattr(ctrl, "_view", types.SimpleNamespace(criteria=told))
        patched.setattr(ctrl, "_driver", types.SimpleNamespace(facets=facets, _together=lambda host: [host]))
        layers, chosen, _passing = ctrl.choice_said("module_m1", "R")
        assert layers == ("L", "R") and [found[:2] for found in chosen] == [("module_m1", "m1.w2")]
        assert asked == ["module_m1"]
        facets.known = lambda _host: reading("L", "R")
        assert ctrl.choice_said("module_m1", "R")[0] == ("L", "R") and len(asked) == 1, "read already"
