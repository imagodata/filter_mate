# -*- coding: utf-8 -*-
"""The widgets of a panel moved by the agent, and its turn undone or done again (review of 26/12/2026).

The dock shows the widgets of a panel as its layout places them, whatever the order of the rows of the panel in the
project once one was moved in a session. set_widget and create_widget with a position moved the rows of the project:
nothing moved on screen where a session had been, and the steps of the panel changed their order where none had. The
move of the agent is that of a session now (``LayoutEditor.place_row``), kept beside the panels, and the turn keeps the
lines to put them back (the effect « rows »). The real layout editor, the real tools and the real undo of a turn; the
project is a stand-in.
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


def test_the_agent_moves_a_widget_where_it_is_shown_and_the_panel_keeps_its_steps(panel):
    effects, answers = _step(panel, _move("m1.w3", 0))
    assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"]
    assert _stored(panel) == ["m1.w1", "m1.w2", "m1.w3"]  # the order of its steps: not changed by a move on screen
    assert [row["id"] for row in answers[0]["module"]["rows"]] == _read(panel) == _shown(panel)
    assert [effect[0] for effect in effects] == ["rows"] and effects[0][4] == HOST
    assert "note" not in answers[0]


def test_undo_puts_the_widgets_back_in_line_and_redo_moves_them_again(panel):
    effects, _answers = _step(panel, _move("m1.w3", 0), _move("m1.w1", 2))
    assert _shown(panel) == ["m1.w3", "m1.w2", "m1.w1"]
    assert len(effects) == 1  # two moves that follow each other: one effect, from the first line to the last
    assert turn_effects.apply_effects(effects, undo=True) == ([turn_effects._modules_label()], [])
    assert _shown(panel) == ["m1.w1", "m1.w2", "m1.w3"]
    assert turn_effects.apply_effects(effects, undo=True) == ([], [])  # already so: nothing done, nothing said
    assert turn_effects.apply_effects(effects, undo=False) == ([turn_effects._modules_label()], [])
    assert _shown(panel) == ["m1.w3", "m1.w2", "m1.w1"]


def test_the_agent_counts_from_what_a_session_left_on_screen(panel):
    """A session moved a widget: the layout keeps the lines of every panel from then on, and the rows of the project
    are no longer what is shown. The agent reads the widgets as they are shown, and its position is one of them."""
    _session(panel, "m1.w3", 0)
    assert _shown(panel) == _read(panel) == ["m1.w3", "m1.w1", "m1.w2"]
    assert _stored(panel) == ["m1.w1", "m1.w2", "m1.w3"]
    effects, _answers = _step(panel, _move("m1.w2", 0))
    assert _shown(panel) == _read(panel) == ["m1.w2", "m1.w3", "m1.w1"]
    turn_effects.apply_effects(effects, undo=True)
    assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"]  # as the session left them, not as the project stores them


def test_widgets_the_user_moved_since_stay_where_they_are(panel):
    effects, _answers = _step(panel, _move("m1.w3", 0))
    _session(panel, "m1.w1", 0)
    assert _shown(panel) == ["m1.w1", "m1.w3", "m1.w2"]
    assert turn_effects.apply_effects(effects, undo=True) == ([], [])
    assert _shown(panel) == ["m1.w1", "m1.w3", "m1.w2"]


def test_a_widget_renamed_folded_and_moved_in_one_call_is_put_back_whole(panel):
    effects, answers = _step(panel, _move("m1.w3", 0, title="First"))
    assert _shown(panel) == ["m1.w3", "m1.w1", "m1.w2"] and answers[0]["widget"]["title"] == "First"
    assert sorted(effect[0] for effect in effects) == ["modules", "rows"]
    turn_effects.apply_effects(effects, undo=True)
    assert _shown(panel) == ["m1.w1", "m1.w2", "m1.w3"]
    assert model.find_row(panel.ctrl.modules(), "m1.w3")[1]["title"] == "other"


def test_a_move_is_refused_during_a_session_and_nothing_moves(panel):
    assert panel.editor.begin_panel(HOST)
    with pytest.raises(Exception, match="rearranging the panels"):
        panel.tools.run(*_move("m1.w3", 0))
    assert not panel.editor.place_row("m1.w3", 0)  # nor by the layout itself
    panel.editor.abandon()
    assert _shown(panel) == ["m1.w1", "m1.w2", "m1.w3"]


def test_a_widget_removed_in_the_turn_comes_back_at_its_place_on_screen(panel):
    _session(panel, "m1.w3", 1)  # w1 w3 w2 on screen
    effects, _answers = _step(panel, ("remove_widget", {"widget_id": "m1.w3"}), _move("m1.w2", 0))
    assert _shown(panel) == ["m1.w2", "m1.w1"]
    turn_effects.apply_effects(effects, undo=True)
    assert _shown(panel) == ["m1.w1", "m1.w3", "m1.w2"]
