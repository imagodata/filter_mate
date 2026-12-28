# -*- coding: utf-8 -*-
"""The widgets of a panel moved by the agent, and its turn undone or done again (two reviews of 26/12/2026).

The dock shows the widgets of a panel as its layout places them, whatever the order of the rows of the panel in the
project once one was moved in a session. set_widget and create_widget with a position moved the rows of the project:
nothing moved on screen where a session had been. The agent now moves a widget where it is shown
(``LayoutEditor.place_row``, kept beside the panels as the move of a session) and in the panel, counted among the
widgets it reads: the pass of a panel runs in the order shown, and what the panel is said to apply follows the order
of its rows. The turn keeps the lines to put them back (the effect « rows », beside the panels'). The real layout
editor, the real tools and the real undo of a turn; the project is a stand-in.
"""
import types

import pytest

from .test_module_tab_qt import host, kinds, layout_editor, model, real_qt  # noqa: F401 - fixtures
from .test_turn_tabs_qt import dock, modules_tools, turn_effects  # noqa: F401 - dock is a fixture

pytestmark = pytest.mark.unit

HOST = "module_m1"


@pytest.fixture
def panel(dock):  # noqa: F811
    """The panel A (m1) with three widgets: a count (w1) and two ranges (w2, w3)."""
    modules = dock.ctrl.modules()
    base = dict(id="m1.w3", kind="range", layer_id="L", layer_name="Layer", title="other", field="m")
    dock.ctrl.save(model.with_row(modules, "m1", kinds.get("range").make(base, minimum=0, maximum=10)))
    assert _shown(dock) == _stored(dock) == ["m1.w1", "m1.w2", "m1.w3"]
    return dock


def _shown(dock):  # noqa: F811
    return dock.editor.positions()[HOST]


def _stored(dock):  # noqa: F811
    return [row["id"] for row in dock.ctrl.modules()[0]["rows"]]


def _read(dock):  # noqa: F811
    """The widgets of the panel in the order the agent reads them."""
    return [row["id"] for row in modules_tools.as_read(dock.tools.dock, dock.ctrl.modules())[0]["rows"]]


def _step(dock, *calls):  # noqa: F811
    """The effects of a step of the agent, as its recorder finds them; a function is what the user does meanwhile."""
    recorder = turn_effects.EffectsRecorder()
    answers = []
    for call in calls:
        if callable(call):
            call()
            continue
        recorder.before_call(types.SimpleNamespace(name=call[0], arguments=call[1]))
        answers.append(dock.tools.run(*call))
        recorder.after_call()
    return [effect for effect in recorder.finish() if effect[0] in ("modules", "tabs", "rows")], answers


def _session(dock, row_id, index):  # noqa: F811
    """The user moves a widget in a layout session of the panel, and keeps it."""
    assert dock.editor.begin_panel(HOST)
    assert dock.editor.move_row(row_id, HOST, index)
    dock.editor.finish()
    assert not dock.editor.editing


def _move(widget, position, **more):
    return ("set_widget", {"widget_id": widget, "options": {"position": position}, **more})


LABEL = turn_effects._modules_label


def test_the_agent_moves_a_widget_where_it_is_shown_and_in_the_panel(panel):
    effects, answers = _step(panel, _move("m1.w3", 0))
    assert _shown(panel) == _stored(panel) == ["m1.w3", "m1.w1", "m1.w2"]
    assert [row["id"] for row in answers[0]["module"]["rows"]] == _read(panel) == _shown(panel)
    assert sorted(effect[0] for effect in effects) == ["modules", "rows"]
    assert next(effect for effect in effects if effect[0] == "rows")[4] == HOST
    assert "note" not in answers[0]
    assert panel.editor._state["rows"] == {}  # nobody arranged this panel: it shows the order of its rows


def test_where_a_session_arranged_the_panel_the_layout_keeps_its_line_and_no_other(panel):
    """Second review of 26/12/2026: the lines of every panel and section were stored at the first move, without the
    rows lent for now, which came back last in their section."""
    _session(panel, "m1.w3", 0)
    panel.editor._state = dict(panel.editor._state, rows={HOST: ["m1.w3", "m1.w1", "m1.w2"]})  # this line alone
    _step(panel, _move("m1.w2", 0))
    assert panel.editor._state["rows"] == {HOST: ["m1.w2", "m1.w3", "m1.w1"]}


def test_undo_puts_the_widgets_back_in_line_and_redo_moves_them_again(panel):
    effects, _answers = _step(panel, _move("m1.w3", 0), _move("m1.w1", 2))
    assert _shown(panel) == _stored(panel) == ["m1.w3", "m1.w2", "m1.w1"]
    # Two moves that follow each other: one effect, from the first line to the last
    assert len([effect for effect in effects if effect[0] == "rows"]) == 1
    assert turn_effects.apply_effects(effects, undo=True) == ([LABEL()], [])
    assert _shown(panel) == _stored(panel) == ["m1.w1", "m1.w2", "m1.w3"]
    assert turn_effects.apply_effects(effects, undo=False) == ([LABEL()], [])
    assert _shown(panel) == _stored(panel) == ["m1.w3", "m1.w2", "m1.w1"]


def test_the_agent_counts_from_what_a_session_left_on_screen(panel):
    """A layout that keeps another line than the rows of the project (a session of before 28/12/2026 moved widgets
    on screen only). The agent reads the widgets as they are shown, and its position is one of them; in the project
    the widget goes before the one that follows it on screen."""
    assert panel.editor.place_row("m1.w3", 0)
    assert _shown(panel) == _read(panel) == ["m1.w3", "m1.w1", "m1.w2"]
    assert _stored(panel) == ["m1.w1", "m1.w2", "m1.w3"]
    effects, _answers = _step(panel, _move("m1.w2", 0))
    assert _shown(panel) == _read(panel) == ["m1.w2", "m1.w3", "m1.w1"]
    assert _stored(panel) == ["m1.w1", "m1.w2", "m1.w3"]  # before m1.w3 there already
    assert [effect[0] for effect in effects] == ["rows"]
    assert turn_effects.apply_effects(effects, undo=True) == ([LABEL()], [])
    assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"]  # as the session left them, not as the project stores them
    assert turn_effects.apply_effects(effects, undo=True) == ([], [])  # already so: nothing done, nothing said


def test_widgets_the_user_moved_since_stay_where_they_are_and_it_is_said(panel):
    assert panel.editor.place_row("m1.w3", 0)  # on screen only, the rows of the project as they were
    effects, _answers = _step(panel, _move("m1.w2", 0))  # on screen only: the panel keeps its rows as they are
    _session(panel, "m1.w1", 0)
    assert _shown(panel) == ["m1.w1", "m1.w2", "m1.w3"]
    assert turn_effects.apply_effects(effects, undo=True) == ([], [LABEL()])
    assert _shown(panel) == ["m1.w1", "m1.w2", "m1.w3"]


def test_a_move_undone_while_a_layout_session_is_open_stays_and_it_is_said(panel):
    """Second review of 26/12/2026: nothing moved and nothing was said (« Nothing to restore. »), the turn used up."""
    _session(panel, "m1.w3", 0)
    effects, _answers = _step(panel, _move("m1.w2", 0))
    assert panel.editor.begin_panel(HOST)
    assert turn_effects.apply_effects(effects, undo=True) == ([], [LABEL()])
    panel.editor.abandon()
    assert _shown(panel) == ["m1.w2", "m1.w3", "m1.w1"]
    assert turn_effects.apply_effects(effects, undo=True) == ([LABEL()], [])  # the session over: it goes back
    assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"]


def test_a_widget_renamed_folded_and_moved_in_one_call_is_put_back_whole(panel):
    effects, answers = _step(panel, _move("m1.w3", 0, title="First"))
    assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"] and answers[0]["widget"]["title"] == "First"
    assert sorted(effect[0] for effect in effects) == ["modules", "rows"]
    turn_effects.apply_effects(effects, undo=True)
    assert _shown(panel) == _stored(panel) == ["m1.w1", "m1.w2", "m1.w3"]
    assert model.find_row(panel.ctrl.modules(), "m1.w3")[1]["title"] == "other"


def test_a_move_is_refused_during_a_session_and_nothing_moves(panel):
    assert panel.editor.begin_panel(HOST)
    with pytest.raises(Exception, match="rearranging the panels"):
        panel.tools.run(*_move("m1.w3", 0))
    assert not panel.editor.can_place("m1.w3") and not panel.editor.place_row("m1.w3", 0)  # nor by the layout itself
    assert panel.editor.place_row("m1.w3", 2)  # there already: nothing to do
    panel.editor.abandon()
    assert _shown(panel) == ["m1.w1", "m1.w2", "m1.w3"] and panel.editor.can_place("m1.w3")


def test_a_widget_removed_in_the_turn_comes_back_at_its_place_on_screen(panel):
    _session(panel, "m1.w3", 1)  # w1 w3 w2 on screen
    effects, _answers = _step(panel, ("remove_widget", {"widget_id": "m1.w3"}), _move("m1.w2", 0))
    assert _shown(panel) == ["m1.w2", "m1.w1"]
    turn_effects.apply_effects(effects, undo=True)
    assert _shown(panel) == ["m1.w1", "m1.w3", "m1.w2"]


def test_a_panel_removed_in_the_turn_comes_back_with_its_widgets_as_they_were_shown(panel):
    """Second review of 26/12/2026: back, it showed the order of its rows in the project, not the one a session or
    an earlier turn had given them."""
    _session(panel, "m1.w3", 0)
    effects, _answers = _step(panel, ("remove_module", {"module_id": "m1"}))
    assert HOST not in panel.editor.positions()
    assert next(effect for effect in effects if effect[0] == "rows")[3:] == ("[]", HOST)
    turn_effects.apply_effects(effects, undo=True)
    assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"]
    turn_effects.apply_effects(effects, undo=False)  # removed again: nothing to put in order
    assert HOST not in panel.editor.positions()


def test_a_panel_left_as_the_user_has_it_keeps_its_widgets_where_they_are(panel, monkeypatch):
    """Second review of 26/12/2026: the panel changed by the user since is left with the widget the turn made, which
    went from first to last all the same."""
    def create_row(modules, module_id, **_arguments):  # without a layer: a range
        base = dict(id=model.new_row_id(next(tab for tab in modules if tab["id"] == module_id)), kind="range",
                    layer_id="L", layer_name="Layer", title="new", field="m")
        return kinds.get("range").make(base, minimum=0, maximum=10)

    monkeypatch.setattr(modules_tools.rows, "create_row", create_row)
    made = ("create_widget", {"module": "m1", "kind": "range", "layer": "Layer", "field": "m", "position": 0})
    effects, answers = _step(panel, made)
    new = answers[0]["widget"]["id"]
    assert _shown(panel) == _stored(panel) == [new, "m1.w1", "m1.w2", "m1.w3"]
    panel.ctrl.save(model.changed_module(panel.ctrl.modules(), "m1", title="Mine"))  # the user renames the panel
    done, left = turn_effects.apply_effects(effects, undo=True)
    assert "Mine" in " ".join(left)
    assert _shown(panel) == [new, "m1.w1", "m1.w2", "m1.w3"]


def test_what_the_layout_answers_of_widgets_to_put_back(panel):
    editor = panel.editor
    assert editor.rows_back(HOST, ["m1.w1", "m1.w2", "m1.w3"], ["m1.w1", "m1.w2", "m1.w3"]) == ""  # so already
    assert editor.rows_back("module_m9", [], ["m9.w1"]) == ""  # a panel gone
    assert editor.rows_back(HOST, ["m1.w1", "m1.w2", "m1.w3"], ["m1.w3", "m1.w1", "m1.w2"]) == editor.ROWS_BACK
    assert editor.rows_back(HOST, ["m1.w1", "m1.w2", "m1.w3"], ["m1.w2", "m1.w1", "m1.w3"]) == editor.ROWS_LEFT
    assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"]


def _titled(dock):  # noqa: F811
    return " ".join(tab["title"] for tab in dock.ctrl.modules())


def test_a_panel_the_user_makes_stays_while_the_widgets_the_agent_moved_go_back(panel):
    """The order of the widgets (#258) and the panels of the user (#246) in one turn."""
    effects, _answers = _step(panel, _move("m1.w3", 0), lambda: panel.ctrl.create("U", allow_empty=True),
                              _move("m1.w1", 2))
    for _again in range(2):
        assert turn_effects.apply_effects(effects, undo=True) == ([LABEL()], [])
        assert _shown(panel) == _stored(panel) == ["m1.w1", "m1.w2", "m1.w3"] and _titled(panel) == "A B C U"
        assert turn_effects.apply_effects(effects, undo=False) == ([LABEL()], [])
        assert _shown(panel) == _stored(panel) == ["m1.w3", "m1.w2", "m1.w1"] and _titled(panel) == "A B C U"


def test_a_panel_both_changed_keeps_the_order_of_its_widgets_and_is_named_once(panel):
    effects, _answers = _step(panel, _move("m1.w3", 0), lambda: panel.ctrl.rename("m1", "Mine"), _move("m1.w1", 2))
    for _again in range(2):
        assert turn_effects.apply_effects(effects, undo=True) == ([LABEL()], ["Mine"])
        assert _shown(panel) == _stored(panel) == ["m1.w3", "m1.w1", "m1.w2"], "as they had it before the last call"
        assert turn_effects.apply_effects(effects, undo=False) == ([LABEL()], [])
        assert _shown(panel) == _stored(panel) == ["m1.w3", "m1.w2", "m1.w1"] and _titled(panel) == "Mine B C"


def test_a_widget_split_off_then_merged_by_the_user_stays_there_with_the_others_in_their_order(panel):
    split = ("split_module", {"module_id": "m1", "parts": [{"title": "N", "widgets": ["m1.w2"]}]})
    effects, _answers = _step(panel, split, _move("m1.w3", 0))
    made = next(tab for tab in panel.ctrl.modules() if tab["title"] == "N")
    panel.ctrl.save(model.without_module(
        model.moved_row(panel.ctrl.modules(), made["rows"][0]["id"], "m2", 0), made["id"]))
    was = _shown(panel)
    for undo in (True, False, True):
        turn_effects.apply_effects(effects, undo=undo)
        assert sum(len(tab["rows"]) for tab in panel.ctrl.modules()) == 3 and len(panel.ctrl.modules()[1]["rows"]) == 1
        assert sorted(_shown(panel)) == sorted(_stored(panel)) == sorted(was)


def test_a_widget_made_at_a_place_finds_it_again_once_the_turn_is_done_again(panel, monkeypatch):
    """The layout keeps no place of a widget that comes (#250), and the turn gives it the one the agent chose."""
    def create_row(modules, module_id, **_arguments):  # without a layer: a range
        base = dict(id=model.new_row_id(next(tab for tab in modules if tab["id"] == module_id)), kind="range",
                    layer_id="L", layer_name="Layer", title="new", field="m")
        return kinds.get("range").make(base, minimum=0, maximum=10)

    monkeypatch.setattr(modules_tools.rows, "create_row", create_row)
    _session(panel, "m1.w3", 0)
    effects, answers = _step(panel, ("create_widget", {"module": "m1", "kind": "range", "layer": "Layer", "field": "m",
                                                       "position": 1}))
    new = answers[0]["widget"]["id"]
    assert _shown(panel) == ["m1.w3", new, "m1.w1", "m1.w2"]
    for _again in range(2):
        assert turn_effects.apply_effects(effects, undo=True) == ([LABEL()], [])
        assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"]
        assert turn_effects.apply_effects(effects, undo=False) == ([LABEL()], [])
        assert _shown(panel) == ["m1.w3", new, "m1.w1", "m1.w2"]
