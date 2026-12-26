# -*- coding: utf-8 -*-
"""The tabs of the custom panels once a turn of the agent is undone or done again (follow-ups of #227).

The layout of the dock keeps the order of the tabs beside the panels: a panel that came back came last, whatever the
order of the panels in the project. The real layout editor and rails, the real tools and the real undo of a turn; the
project is a stand-in.
"""
import importlib
import random
import sys
import types
from unittest.mock import MagicMock, Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, ROOT, controller_module, free_ids, host, layout_editor, model, real_qt)

pytestmark = pytest.mark.unit


def _load():
    """The tools and the undo of a turn in the package of the real editor, QGIS mocked by the root conftest."""
    for suffix in (".core.agent", ".core.domain", ".adapters.agent", ".adapters.public_api"):
        if PKG + suffix not in sys.modules:
            package = types.ModuleType(PKG + suffix)
            package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))]
            sys.modules[package.__name__] = package
    stubs = [name for name in ("qgis.PyQt.QtXml", "qgis.PyQt.QtNetwork") if name not in sys.modules]
    sys.modules.update({name: MagicMock() for name in stubs})
    try:
        return tuple(importlib.import_module(f"{PKG}.adapters.{name}") for name in (
            "agent.modules_tools", "agent.turn_effects", "public_api.panel_options", "public_api.project_control"))
    finally:
        for name in stubs:
            sys.modules.pop(name, None)


modules_tools, turn_effects, panel_options, project_control = _load()


@pytest.fixture
def dock(layout_editor, monkeypatch):  # noqa: F811
    """FILTERING, EXPORTING and the panels A (m1), B (m2) and C (m3) below; ``step`` plays calls of the agent; ``free``
    gives the ids of the panels gone to the next ones, as once QGIS is started again."""
    editor, ctrl, state, project, widget, entries = layout_editor
    store = controller_module.store
    monkeypatch.setattr(store, "read_modules", lambda project=None, read=store.read_modules: read())
    monkeypatch.setattr(store, "writable", lambda project=None: state.writable)
    monkeypatch.setattr(store, "write_modules", lambda data, project=None, write=store.write_modules: write(data))
    monkeypatch.setattr(panel_options, "running_dock", lambda: widget)
    monkeypatch.setattr(turn_effects, "QgsProject", MagicMock())
    monkeypatch.setattr(project_control, "map_has_layer", lambda: True)
    ctrl.rename("m1", "A")
    for title in "BC":
        ctrl.create(title, allow_empty=True)
    tools = modules_tools.ModuleTools(widget, MagicMock())

    def step(*calls):
        """The effects of a step of the agent on the panels and the tabs, as its recorder finds them; a function is what
        the user does between two calls."""
        recorder = turn_effects.EffectsRecorder()
        for call in calls:
            if callable(call):
                call()
                continue
            recorder.before_call(types.SimpleNamespace(name=call[0], arguments=call[1]))
            tools.run(*call)
            recorder.after_call()
        return [effect for effect in recorder.finish() if effect[0] in ("modules", "tabs")]
    rail = widget._fm_sections.bottom_rail

    def shown(rail=rail):
        titles = {model.section_key(tab["id"]): tab["title"] for tab in ctrl.modules()}
        return " ".join(titles.get(key, key[0]) for key in rail.sections())

    def drag(*titles):
        """The tabs below as the user drags them: only the layout of the dock is written."""
        keys = {tab["title"]: model.section_key(tab["id"]) for tab in ctrl.modules()}
        rail.set_sections([keys.get(title, {"f": "filtering", "e": "exporting"}.get(title)) for title in titles])
        editor.sections_changed()
    drag("f", "e", "A", "B", "C")
    return types.SimpleNamespace(editor=editor, ctrl=ctrl, state=state, step=step, shown=shown, drag=drag, tools=tools,
                                 remove=lambda name: ctrl.save(model.without_module(ctrl.modules(), name)),
                                 top=widget._fm_sections.top_rail, free=free_ids)


def _listed(dock):
    return " ".join(tab["title"] for tab in dock.ctrl.modules())


def _read(dock):
    """The panels in the order the agent reads them, in a request and in the answers of its tools."""
    return " ".join(tab["title"] for tab in modules_tools.as_shown(dock.tools.dock, dock.ctrl.modules()))


def _back(effects, undo=True):
    done, left = turn_effects.apply_effects(effects, undo=undo)
    return done, left


REMOVE = ("remove_module", {"module_id": "m1"})
RENAME = ("set_module", {"module_id": "m2", "title": "B2"})


def _label():
    return [turn_effects._modules_label()]


@pytest.mark.parametrize("calls, left_as", [
    ((REMOVE,), "f e B C"),
    ((REMOVE, RENAME), "f e B2 C"),
    ((("set_module", {"module_id": "m3", "position": 0}),), "f e C A B"),
    ((("set_module", {"module_id": "m1", "position": 2}), REMOVE), "f e B C"),
    ((("create_module", {"title": "N", "place": "bottom"}), ("set_module", {"module_id": "m4", "position": 1})),
     "f e A N B C"),
])
def test_undo_gives_the_tabs_back_in_their_order_and_redo_takes_them_again(dock, calls, left_as):
    assert dock.shown() == "f e A B C"
    effects = dock.step(*calls)
    assert dock.shown() == left_as
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C" and _listed(dock) == "A B C"
    assert _back(effects, undo=False) == (_label(), []) and dock.shown() == left_as
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C"


def test_the_tabs_the_user_mixed_with_those_of_filtermate_before_the_turn_come_back_there(dock):
    dock.drag("C", "f", "A", "e", "B")
    effects = dock.step(REMOVE)
    assert dock.shown() == "C f e B"
    assert _back(effects) == (_label(), []) and dock.shown() == "C f A e B"


def test_the_tabs_the_user_moved_since_the_turn_stay_there(dock):
    effects = dock.step(REMOVE)
    dock.drag("C", "f", "e", "B")
    assert _back(effects) == (_label(), []) and dock.shown() == "C f e A B"  # A after the one it followed


def test_a_panel_only_moved_then_dragged_elsewhere_by_the_user_is_said_left(dock):
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    dock.drag("f", "e", "A", "C", "B")
    assert _back(effects) == ([], _label()) and dock.shown() == "f e A C B"


def test_a_panel_the_user_dragged_back_since_leaves_nothing_to_say(dock):
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    dock.drag("f", "e", "A", "B", "C")
    assert _back(effects) == ([], []) and dock.shown() == "f e A B C"


def test_a_panel_of_the_user_does_not_take_the_id_of_the_one_removed(dock):
    """That one could not come back: a new panel took the smallest id that was free."""
    effects = dock.step(REMOVE)
    assert dock.ctrl.create("U", allow_empty=True) == "m4" and dock.shown() == "f e B C U"
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C U" and _listed(dock) == "A B C U"
    assert _back(effects, undo=False) == (_label(), []) and dock.shown() == "f e B C U"


def test_a_copy_or_a_split_of_the_user_takes_no_id_of_a_panel_gone(dock):
    rows = dock.ctrl.modules()[0]["rows"]
    for number in (1, 2):
        dock.ctrl.save(model.with_row(dock.ctrl.modules(), "m2", dict(rows[0], id=f"m2.w{number}", field=f"f{number}")))
    dock.step(REMOVE)
    assert dock.ctrl.create("Copy", source_id="m2") == "m4"
    dock.remove("m3")
    assert dock.ctrl.split("m2", parts=[{"title": "Part", "widgets": ["m2.w1"]}]) == ("m5",)


def test_a_panel_of_the_user_under_the_id_of_the_one_removed_keeps_its_place(dock):
    effects = dock.step(REMOVE)
    dock.free()
    assert dock.ctrl.create("U", allow_empty=True) == "m1" and dock.shown() == "f e B C U"
    done, left = _back(effects)
    assert left == ["U"] and dock.shown() == "f e B C U" and _listed(dock) == "B C U"


def test_several_steps_are_taken_back_together(dock):
    steps = [dock.step(REMOVE), dock.step(("set_module", {"module_id": "m3", "position": 0})),
             dock.step(("create_module", {"title": "N", "place": "bottom"}))]
    assert dock.shown() == "f e C B N" and len(dock.ctrl.modules()) == 3
    effects = [effect for step in steps for effect in step]
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C" and _listed(dock) == "A B C"
    assert _back(effects, undo=False) == (_label(), []) and dock.shown() == "f e C B N"
    assert _back(steps[2]) == (_label(), []) and dock.shown() == "f e C B"
    assert _back(steps[1]) == (_label(), []) and dock.shown() == "f e B C"


def test_a_panel_sent_above_comes_back_among_those_below(dock):
    effects = dock.step(("set_module", {"module_id": "m2", "place": "top"}))
    assert dock.shown() == "f e A C" and dock.shown(dock.top) == "e B"  # EXPLORING, then B
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C" and dock.shown(dock.top) == "e"


def test_position_moves_the_tab_and_leaves_those_of_filtermate_in_place(dock):
    dock.drag("A", "f", "B", "e", "C")
    dock.step(("set_module", {"module_id": "m3", "position": 0}))
    assert dock.shown() == "C f A e B" and _listed(dock) == "C A B"


def test_position_counts_the_tabs_as_the_user_dragged_them(dock):
    dock.drag("f", "e", "C", "B", "A")
    assert _listed(dock) == "A B C"
    assert _read(dock) == "C B A"  # what the agent reads
    dock.step(("set_module", {"module_id": "m1", "position": 1}))
    assert dock.shown() == "f e C A B" and _read(dock) == _listed(dock) == "C A B"


def test_position_counts_a_panel_above_where_the_agent_reads_it(dock):
    dock.step(("create_module", {"title": "T", "place": "top"}))
    assert _read(dock) == "A B C T"
    dock.step(("set_module", {"module_id": "m3", "position": 1}))
    assert dock.shown() == "f e A C B" and _read(dock) == "A C B T"


def test_the_panel_split_off_is_read_where_its_tab_is(dock):
    """Split in the dock, the project keeps it after its panel and its tab comes last: « before B » moved nothing."""
    dock.ctrl.save(model.with_module(dock.ctrl.modules(), model.make_module(dock.ctrl.modules(), "N", "bottom")))
    dock.state.data.insert(1, dock.state.data.pop())
    assert _listed(dock) == "A N B C" and dock.shown() == "f e A B C N" and _read(dock) == "A B C N"
    dock.step(("set_module", {"module_id": "m3", "position": 1}))
    assert dock.shown() == "f e A C B N"


def test_the_panels_the_agent_splits_off_go_after_the_one_split(dock):
    """As its tool says: their tabs went last."""
    dock.drag("f", "C", "A", "e", "B")
    split = ("split_module", {"module_id": "m1", "parts": [{"title": "N", "widgets": ["m1.w2"]}]})
    effects = dock.step(split)
    assert dock.shown() == "f C A e N B" and _read(dock) == _listed(dock) == "C A N B"
    assert _back(effects) == (_label(), []) and dock.shown() == "f C A e B"
    assert _back(effects, undo=False) == (_label(), []) and dock.shown() == "f C A e N B"


def test_the_halves_of_the_duos_stay_together_for_the_agent(dock):
    dock.step(*(("create_module", {"title": title, "duo": below}) for title, below in zip("TUV", ("m1", "m2", "m3"))))
    assert _read(dock) == _listed(dock)
    titles = _read(dock).split()
    dock.step(("set_module", {"module_id": "m6", "position": titles.index("U")}))  # after the first duo
    assert _read(dock).split() == [title for name in titles if name != "V" for title in {"U": "VU"}.get(name, name)]
    assert dock.shown(dock.top).split()[1:] == ["T", "V", "U"] and dock.shown() == "f e A B C"


def test_a_turn_that_moves_no_tab_keeps_no_order(dock):
    assert [effect[0] for effect in dock.step(RENAME)] == ["modules"]
    dock.drag("C", "B2", "A", "f", "e")
    assert [effect[0] for effect in dock.step(("set_module", {"module_id": "m2", "title": "B"}))] == ["modules"]
    assert dock.shown() == "C B A f e"


def test_a_layout_session_open_keeps_the_tabs_and_says_them_left(dock):
    effects = dock.step(REMOVE)
    assert dock.editor.begin_panel("module_m2")
    assert _back(effects) == ([], _label()) and dock.shown() == "f e B C"
    dock.editor.finish()
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C"


def test_a_layout_session_open_keeps_the_tabs_the_turn_only_moved(dock):
    dock.drag("f", "e", "C", "A", "B")
    effects = dock.step(("set_module", {"module_id": "m3", "position": 2}))
    assert [effect[0] for effect in effects] == ["tabs"]  # the project had them so: only the tabs moved
    assert dock.editor.begin_panel("module_m2")
    assert _back(effects) == ([], _label()) and dock.shown() == "f e A B C"
    dock.editor.finish()
    assert _back(effects) == (_label(), []) and dock.shown() == "f e C A B"


def test_panels_that_cannot_be_written_keep_their_tabs(dock):
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    dock.state.writable = False  # a project of a newer format, opened since
    assert _back(effects) == ([], _label()) and dock.shown() == "f e C A B"


def test_what_the_project_keeps_of_a_section_this_version_does_not_have_stays(dock):
    dock.editor._state["rails"]["bottom"].append("later")
    dock.editor.tabs_follow(["module_m3", "module_m1", "module_m2"])
    assert "later" in dock.editor._state["rails"]["bottom"] and dock.shown() == "f e C A B"


@pytest.mark.parametrize("calls, shown", [((RENAME,), "f e C A B"), ((REMOVE, RENAME), "f e A C B")])
def test_a_tab_the_user_drags_during_the_turn_stays_where_they_put_it(dock, calls, shown):
    names = {"m1": "A", "m2": "B2" if RENAME in calls else "B", "m3": "C"}
    there = [names[name] for name in ("m3", "m1", "m2") if name != "m1" or REMOVE not in calls]
    effects = dock.step(*calls, lambda: dock.drag("f", "e", *there))
    assert _back(effects) == (_label(), []) and dock.shown() == shown


def test_a_tab_dragged_between_two_moves_of_the_agent_stays_there(dock):
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}), lambda: dock.drag("f", "e", "B", "C", "A"),
                        ("create_module", {"title": "N", "place": "bottom"}))
    assert [effect[0] for effect in effects] == ["modules", "tabs", "tabs"] and dock.shown() == "f e B C A N"
    assert _back(effects) == (_label(), []) and dock.shown() == "f e B C A"


def test_calls_whose_end_is_not_said_are_one(dock):
    recorder = turn_effects.EffectsRecorder()
    for name, arguments in (REMOVE, RENAME, ("create_module", {"title": "N", "place": "bottom"})):
        recorder.before_call(types.SimpleNamespace(name=name, arguments=arguments))
        dock.tools.run(name, arguments)
    effects = [effect for effect in recorder.finish() if effect[0] in ("modules", "tabs")]
    assert [effect[0] for effect in effects] == ["modules", "tabs"]
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C"


def test_the_place_the_user_gave_to_a_panel_comes_back_with_it(dock):
    effects = dock.step(("create_module", {"title": "N", "place": "bottom"}))
    dock.drag("N", "f", "e", "A", "B", "C")
    _back(effects)
    assert dock.shown() == "f e A B C"
    _back(effects, undo=False)
    assert dock.shown() == "N f e A B C"


def test_the_place_the_user_gave_to_a_panel_that_came_back_is_kept_too(dock):
    effects = dock.step(REMOVE)
    _back(effects)
    dock.drag("f", "e", "B", "C", "A")
    _back(effects, undo=False)
    assert dock.shown() == "f e B C"
    _back(effects)
    assert dock.shown() == "f e B C A"


def test_a_move_of_the_user_in_the_other_rail_changes_nothing_to_what_is_said(dock):
    dock.step(*(("create_module", {"title": title, "place": "top"}) for title in "TU"))
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    dock.top.set_sections(["exploring", "module_m5", "module_m4"])
    dock.editor.sections_changed()
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C" and dock.shown(dock.top) == "e U T"
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    dock.drag("f", "e", "A", "B", "C")
    dock.top.set_sections(["exploring", "module_m4", "module_m5"])
    dock.editor.sections_changed()
    assert _back(effects) == ([], []) and dock.shown(dock.top) == "e T U"


@pytest.mark.parametrize("call", [
    ("create_module", {"title": "N", "place": "bottom"}), ("create_module", {"title": "N"}),
    ("split_module", {"module_id": "m2", "parts": [{"title": "N", "widgets": ["m2.w1"]}]})])
def test_what_the_turn_removed_comes_back_beside_what_it_made_and_the_user_changed(dock, call):
    """The panel it made took the id of the one it had removed, and one of the two was lost."""
    rows = dock.ctrl.modules()[0]["rows"]
    for number in (1, 2):
        dock.ctrl.save(model.with_row(dock.ctrl.modules(), "m2", dict(rows[0], id=f"m2.w{number}", field=f"f{number}")))
    effects = dock.step(REMOVE, call)
    assert next(tab["title"] for tab in dock.ctrl.modules() if tab["id"] == "m4") == "N"
    dock.ctrl.rename("m4", "N2")
    _done, left = _back(effects)
    assert "N2" in left and {"A", "B", "C", "N2"} == set(_listed(dock).split())


def test_an_order_of_the_user_that_a_step_had_too_stays(dock):
    steps = [dock.step(("set_module", {"module_id": "m3", "position": 0})),
             dock.step(("set_module", {"module_id": "m1", "position": 0}))]
    assert dock.shown() == "f e A C B"
    dock.drag("f", "e", "C", "A", "B")
    assert _back(steps[0] + steps[1]) == ([], _label()) and dock.shown() == "f e C A B"


def test_an_error_of_qt_is_said_with_the_name_the_user_knows(dock, monkeypatch):
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    monkeypatch.setattr(dock.editor, "tabs_back", Mock(side_effect=RuntimeError("deleted")))
    assert _back(effects) == ([], _label())


def test_tabs_that_cannot_be_read_refuse_no_call(dock, monkeypatch):
    monkeypatch.setattr(dock.editor, "tab_order", Mock(side_effect=RuntimeError("deleted")))
    effects = dock.step(REMOVE)
    assert [effect[0] for effect in effects] == ["modules"] and dock.shown() == "f e B C"
    assert _back(effects) == (_label(), []) and _listed(dock) == "A B C"


@pytest.mark.parametrize("seed", range(6))
def test_whatever_the_steps_undo_and_redo_give_both_orders_back(dock, seed):
    draw = random.Random(seed)
    dock.drag(*draw.sample(["f", "e", "A", "B", "C"], 5))

    def both():
        return dock.shown(), dock.shown(dock.top), dock.ctrl.modules()

    def call():
        ids = [tab["id"] for tab in dock.ctrl.modules()]
        kind = draw.choice(["create_module", "remove_module", "set_module", "set_module", "place"])
        if kind == "create_module" or len(ids) < 2:
            return "create_module", {"title": f"N{draw.random():.6f}", "place": draw.choice(["top", "bottom"])}
        name = draw.choice(ids)
        if kind == "remove_module":
            return kind, {"module_id": name}
        return "set_module", {"module_id": name, **({"place": draw.choice(["top", "bottom"])} if kind == "place" else {
            "position": draw.randrange(len(ids))})}
    states, steps = [both()], []
    for _ in range(5):
        steps.append(dock.step(call()) + dock.step(call()))
        states.append(both())
    for index in reversed(range(5)):
        _done, left = _back(steps[index])
        assert not left and both() == states[index]
    for index in range(5):
        _done, left = _back(steps[index], undo=False)
        assert not left and both() == states[index + 1]
    whole = [effect for step in steps for effect in step]
    assert not _back(whole)[1] and both() == states[0]
    assert not _back(whole, undo=False)[1] and both() == states[-1]


def test_the_next_panel_of_the_user_does_not_take_the_place_of_one_undone(dock):
    """It took its id, which the layout of the dock kept with its place."""
    effects = dock.step(("create_module", {"title": "N", "place": "bottom"}), ("set_module", {"module_id": "m4",
                                                                                               "position": 0}))
    assert dock.shown() == "f e N A B C"
    _back(effects)
    dock.free()
    assert dock.ctrl.create("U", allow_empty=True) == "m4" and dock.shown() == "f e A B C U"


def test_a_panel_that_came_back_last_keeps_its_place_when_the_project_is_put_in_order(dock):
    """Its tab was at its place, which the layout did not hold: the next Undo, of an order in the project alone, moved
    it."""
    dock.drag("f", "e", "C", "B", "A")
    first = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    assert [effect[0] for effect in first] == ["modules"] and _listed(dock) == "C B A"
    second = dock.step(("remove_module", {"module_id": "m2"}), REMOVE)
    _back(second)
    assert dock.shown() == "f e C B A"
    _back(first)
    assert _listed(dock) == "A B C" and dock.shown() == "f e C B A"


def test_a_move_whose_undo_was_refused_is_undone_later(dock):
    """What the refused Undo « found » was kept for the next ones, which then moved nothing any more."""
    dock.drag("f", "e", "C", "A", "B")
    effects = dock.step(("set_module", {"module_id": "m3", "position": 2}))
    assert [effect[0] for effect in effects] == ["tabs"] and dock.shown() == "f e A B C"
    assert dock.editor.begin_panel("module_m2")
    assert _back(effects) == ([], _label())
    dock.editor.finish()
    assert _back(effects, undo=False) == ([], []) and dock.shown() == "f e A B C"
    assert _back(effects) == (_label(), []) and dock.shown() == "f e C A B"


def test_a_move_whose_undo_left_the_order_of_the_user_is_undone_once_they_put_it_back(dock):
    effects = dock.step(("set_module", {"module_id": "m3", "position": 0}))
    dock.drag("f", "e", "A", "C", "B")
    assert _back(effects) == ([], _label())
    dock.drag("f", "e", "C", "A", "B")
    assert _back(effects, undo=False) == ([], [])
    assert _back(effects) == (_label(), []) and dock.shown() == "f e A B C"


def test_two_turns_that_say_the_same_do_not_share_what_was_found(dock):
    first = dock.step(REMOVE)
    _back(first)
    dock.drag("f", "e", "B", "C", "A")
    _back(first, undo=False)
    dock.free()
    assert dock.ctrl.create("D", allow_empty=True) == "m1"  # the user makes another panel, first of them
    dock.drag("f", "e", "D", "B", "C")
    second = dock.step(REMOVE)
    assert [effect[2:] for effect in second if effect[0] == "tabs"] == [
        effect[2:] for effect in first if effect[0] == "tabs"]
    _back(second)
    assert dock.shown() == "f e D B C"


def test_what_was_found_is_not_kept_for_ever(dock, monkeypatch):
    monkeypatch.setattr(turn_effects, "TABS_FOUND", 3)
    for index in range(5):
        effects = dock.step(("set_module", {"module_id": "m3", "position": index % 2}))
        _back(effects)
        _back(effects, undo=False)
    assert len(turn_effects._TABS_FOUND) == 3


def test_a_tab_that_cannot_move_loses_no_pass_of_a_split(dock, monkeypatch):
    """The panels are saved by then: the call goes on, and the panel split still takes back what left it."""
    monkeypatch.setattr(dock.editor, "tabs_follow", Mock(side_effect=RuntimeError("deleted")))
    asked = Mock()
    monkeypatch.setattr(dock.ctrl, "ask_moved", asked)
    dock.step(("split_module", {"module_id": "m1", "parts": [{"title": "N", "widgets": ["m1.w2"]}]}))
    assert _listed(dock) == "A N B C" and asked.call_count == 1 and asked.call_args.args[1:] == ("m1", "m4")
