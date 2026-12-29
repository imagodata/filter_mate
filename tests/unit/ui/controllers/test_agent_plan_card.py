# -*- coding: utf-8 -*-
"""The card of a plan and its Build (ui/controllers/agent_panels.py): the order of the user, sent with the widgets of
the panels ticked; one plan waits at a time. And what the card of the dashboards asks « + » for. The chat and the card
are stand-ins, ``core`` is the real one."""
import importlib.util
import pathlib
import sys
import types
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_agent_plan_card_test"
PLAN = {"panels": [
    {"title": "Sites", "where": "above FILTERING", "widgets": ["a list (nom)"]},
    {"title": "Sites", "where": "below", "widgets": ["a count", "bars (usage)"]},
    {"title": "Bâti “nord”", "widgets": ["a range (h)"]}]}


@pytest.fixture
def panels(monkeypatch):
    def package(name, path=None, **names):
        module = types.ModuleType(f"{_PKG}{name}")
        if path is not None:
            module.__path__ = [str(path)]
        module.__dict__.update(names)
        monkeypatch.setitem(sys.modules, module.__name__, module)
        return module

    qtcore = types.ModuleType("qgis.PyQt.QtCore")
    qtcore.QCoreApplication = types.SimpleNamespace(translate=lambda context, text: text)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", qtcore)
    package("", _ROOT)
    package(".core", _ROOT / "core")
    for name in (".adapters", ".adapters.agent", ".infrastructure", ".ui", ".ui.controllers"):
        package(name, _ROOT / "nowhere")
    package(".adapters.agent.modules_tools", **{name: name for name in (
        "EDITING_REFUSAL", "NEWER_FORMAT", "PROPOSALS_STALE", "PROPOSALS_THERE", "PROPOSALS_FULL")})
    package(".adapters.agent.turn_checkpoint", TurnCheckpoint=MagicMock())
    package(".infrastructure.wording", labelled=lambda label, text: f"{label}: {text}")
    package(".ui.controllers.ready_duos", forms=None, placed=None, show_made=None, words=None)
    spec = importlib.util.spec_from_file_location(f"{_PKG}.ui.controllers.agent_panels",
                                                  _ROOT / "ui" / "controllers" / "agent_panels.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


class Card:
    def __init__(self):
        self.done, self.said = False, []
        self.create_requested, self.dismiss_requested = MagicMock(), MagicMock()

        self.widgets = {}  # rank of a panel: the ranks of its widgets ticked (all when it is not there)

    def kept(self):
        return self.widgets

    def say(self, text):
        self.said.append(text)

    def finish(self, text):
        self.done = True
        self.said.append(text)


def chat(panels, accepted=True):
    held = types.SimpleNamespace(_memory_generation=1, _posture="act", _settings_outcomes=[], _sent=[],
                                 _flush_answer=lambda: None, _record=lambda *_args: None, chat_busy=lambda: False,
                                 panel=MagicMock())
    held.panel.add_panels_card.side_effect = lambda texts, shown: Card()

    def send(order):
        held._sent.append((order, list(held._settings_outcomes)))
        return accepted

    held._on_send = send
    return held


def built(panels, held, ranks):
    panels.plan(held, PLAN)
    card = held._plan_cards[-1]
    card.create_requested.connect.call_args[0][0](ranks)
    return card


def test_build_sends_the_panels_ticked_and_their_widgets_go_with_the_order(panels):
    held = chat(panels)
    card = built(panels, held, [1, 2])
    order, told = held._sent[0]
    assert order == "Build these panels of the plan: “Sites” (below), “Bâti 'nord'”."
    assert len(told) == 1 and "“Sites” (below): a count · bars (usage)" in told[0] and "a list (nom)" not in told[0]
    assert card.done


def test_an_order_refused_leaves_the_card_open_and_tells_nothing_twice(panels):
    held = chat(panels, accepted=False)
    card = built(panels, held, [0])
    assert not card.done and held._settings_outcomes == []


def test_a_new_plan_closes_the_one_that_waited(panels):
    held = chat(panels)
    panels.plan(held, PLAN)
    first = held._plan_cards[-1]
    panels.plan(held, PLAN)
    assert first.done and len(held._plan_cards) == 1 and not held._plan_cards[0].done
    panels.close_plans(held)
    assert held._plan_cards == []


def test_two_panels_of_one_title_and_one_place_are_told_by_their_rank(panels):
    from core.agent import plan_card
    shown = plan_card.shown({"panels": [{"title": "Sites", "widgets": ["a"]}, {"title": "Sites", "widgets": ["b"]}]})
    assert plan_card.quoted(shown, [0, 1]) == "“Sites” (1), “Sites” (2)"


def test_the_widgets_unticked_are_told_as_not_to_build(panels):
    """27/12/2026: the plan the model wrote still holds them: left unsaid, it would build them."""
    held = chat(panels)
    panels.plan(held, PLAN)
    card = held._plan_cards[-1]
    card.widgets = {1: [1]}
    card.create_requested.connect.call_args[0][0]([1])
    order, told = held._sent[0]
    assert order == "Build these panels of the plan: “Sites” (below)."
    assert "“Sites” (below): bars (usage) [unticked by the user, do not build: a count]" in told[0]


@pytest.mark.parametrize("arguments, asked", [
    ({}, ("sites", 3, False)), ({"layer": " Plots ", "limit": 1}, ("plots", 1, True)), ({"limit": 8}, ("sites", 3, False))])
def test_the_dashboards_are_those_of_the_layer_named_that_no_click_has_to_confirm(panels, monkeypatch, arguments, asked):
    """Third review of 29/12/2026, B and C: the ones that make nothing without a guessed link were left out once the
    places were given, and the layer the user named was no more than the one they work on."""
    calls = []
    offers = types.ModuleType(f"{_PKG}.adapters.modules.ready_duos")
    offers.offers = lambda **more: calls.append(more) or []
    modules = types.ModuleType(f"{_PKG}.adapters.modules")
    modules.ready_duos = offers
    for module in (modules, offers):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(panels.modules_tools, "offers_answer", lambda found, words, board: found, raising=False)
    held = chat(panels)
    held._active_layer = lambda: types.SimpleNamespace(id=lambda: "sites")
    held._memory_layer = lambda name: types.SimpleNamespace(id=lambda: name.lower())
    assert panels.propose(held, arguments) == []
    current, limit, named = asked
    assert calls == [dict(current=current, limit=limit, named=named, unconfirmed=False)]
