# -*- coding: utf-8 -*-
"""The history of the project narrowed to what the agent did (report of 27/12/2026): the box "Agent only" of the panel.

The real panel and the real items of the three histories, in real Qt; the operations are stand-ins with the fields a
``CrossOperation`` and a vector history entry carry. The history is kept in memory only (nothing writes the turns in
the project nor on disk), and what tells a turn of the agent is the history that holds it: no field is added, so there
is no older record to read.
"""
import importlib
import os
from pathlib import Path
import sys
import types

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore = importlib.import_module(BINDING + ".QtCore")
QtGui = importlib.import_module(BINDING + ".QtGui")

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
PKG = "fm_history_agent_only_qt_test"


def _load():
    qt = {"qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)
    try:
        for suffix in ("", ".core", ".core.domain", ".ui", ".ui.styles", ".ui.layout", ".ui.controllers", ".adapters",
                       ".adapters.qgis", ".infrastructure"):
            package = types.ModuleType(PKG + suffix)
            package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
            sys.modules[package.__name__] = package
        return tuple(importlib.import_module(PKG + "." + name) for name in (
            "ui.controllers.history_controller", "core.domain.history_timeline"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


view, timeline = _load()
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _turn(seconds, request, steps=()):
    return types.SimpleNamespace(timestamp=seconds, started=seconds - 1, description=request, changes=(), effects=(),
                                 steps=tuple((label, ()) for label in steps), step_times=(), op_id=seconds)


def _entry(seconds, description):
    return types.SimpleNamespace(timestamp=seconds, description=description, expression="", layer_ids=(),
                                 previous_filters=())


def _mixed():
    """A filter of the dock, a turn of two steps, another filter, a turn undone, newest last."""
    agent = timeline.cross_items("agent", [_turn(20, "keep the buildings near the river", ("Filter", "Color"))],
                                 [_turn(40, "add the schools")], str, agent=True)
    vector = timeline.vector_items([_entry(10, "population > 500"), _entry(30, "kind = 'road'")], [], str)
    return timeline.timeline(vector, agent)


def _panel(items, focus=None):
    panel = view.HistoryPanel(None)
    panel.set_timeline(items, focus or timeline.UndoFocus(""), {})
    return panel


def _listed(panel):
    """The rows of the list: ``(text, its children)``."""
    rows = [panel.tree.topLevelItem(index) for index in range(panel.tree.topLevelItemCount())]
    return [(row.text(view.COLUMN_WHAT), [row.child(i).text(view.COLUMN_WHAT) for i in range(row.childCount())])
            for row in rows]


EVERYTHING = [("add the schools", []), ("kind = 'road'", []),
              ("keep the buildings near the river", ["Filter", "Color"]), ("population > 500", [])]
AGENT = [EVERYTHING[0], EVERYTHING[2]]


def test_the_box_lists_the_turns_of_the_agent_under_their_request_then_everything_again():
    panel = _panel(_mixed())
    assert not panel.agent_only.isHidden() and not panel.agent_only.isChecked()
    assert _listed(panel) == EVERYTHING
    counts = panel.counts.text()
    panel.agent_only.setChecked(True)
    assert _listed(panel) == AGENT and panel.counts.text() != counts
    assert panel.counts.text() == view._tr("{} to undo · {} to redo").format(1, 1)
    panel.set_timeline(_mixed(), timeline.UndoFocus(""), {})  # a refresh while it is open keeps the choice
    assert _listed(panel) == AGENT
    panel.agent_only.setChecked(False)
    assert _listed(panel) == EVERYTHING and panel.counts.text() == counts


def test_a_row_listed_alone_is_still_the_item_it_was():
    panel = _panel(_mixed())
    panel.agent_only.setChecked(True)
    panel.tree.setCurrentItem(panel.tree.topLevelItem(1).child(1))
    step = panel.selected()
    assert step.kind == timeline.KIND_STEP and step.label == "Color"
    assert len(panel.items) == 6  # the other histories are still looked at by what "go back" and Undo read


def test_a_filter_selected_is_let_go_when_it_is_no_longer_listed():
    panel = _panel(_mixed())
    panel.tree.setCurrentItem(panel.tree.topLevelItem(1))
    assert panel.selected().kind == timeline.KIND_VECTOR
    panel.agent_only.setChecked(True)
    assert panel.selected() is None and not panel.compare_button.isEnabled() and not panel.back_button.isEnabled()


def test_without_the_agent_the_panel_is_as_it_was():
    items = timeline.timeline(timeline.vector_items([_entry(10, "population > 500")], [], str))
    panel = _panel(items)
    assert panel.agent_only.isHidden() and _listed(panel) == [("population > 500", [])]


def test_a_choice_made_hides_nothing_once_the_agent_has_nothing_left():
    panel = _panel(_mixed())
    panel.agent_only.setChecked(True)
    panel.set_timeline(timeline.vector_items([_entry(10, "population > 500")], [], str), timeline.UndoFocus(""), {})
    assert panel.agent_only.isHidden() and _listed(panel) == [("population > 500", [])]


def test_an_empty_history():
    panel = _panel([])
    assert panel.agent_only.isHidden() and _listed(panel) == []
    assert not panel.empty.isHidden() and panel.tree.isHidden()


def test_the_pin_stays_listed():
    panel = view.HistoryPanel(None)
    panel.set_timeline(_mixed(), timeline.UndoFocus(""), {}, pinned_at=0.0)
    panel.agent_only.setChecked(True)
    assert panel.tree.topLevelItemCount() == 3
    assert panel.tree.topLevelItem(0).data(view.COLUMN_ORIGIN, view.INDEX_ROLE) == view.PIN_INDEX
