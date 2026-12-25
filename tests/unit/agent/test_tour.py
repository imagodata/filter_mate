# -*- coding: utf-8 -*-
"""How FilterMate works, told in the AGENT thread: which steps, and which have a button, from what the dock offers."""
from __future__ import annotations

import pytest

from core.agent import tour


def _keys(facts, *kinds):
    return [key for kind, key in tour.steps(facts) if kind in kinds]


def test_five_steps_and_each_opens_something():
    facts = tour.DockFacts(panels=True, made=True, model_ready=True)
    assert tour.steps(facts)[0] == (tour.INTRO, tour.INTRO)
    assert _keys(facts, tour.STEP) == [tour.CHOOSE, tour.PANELS, tour.WINDOW, tour.EXPORT, tour.SETTINGS]
    assert all(tour.has_button(key, facts) for key in _keys(facts, tour.STEP))
    assert _keys(facts, tour.NOTE, tour.LINK) == []


def test_the_panels_window_has_no_button_without_a_panel_to_show():
    facts = tour.DockFacts(panels=True)
    assert tour.WINDOW in _keys(facts, tour.STEP) and not tour.has_button(tour.WINDOW, facts)
    assert tour.has_button(tour.PANELS, facts)  # the duos to take


def test_a_dock_without_panels_of_widgets_says_nothing_of_them():
    assert _keys(tour.DockFacts(), tour.STEP) == [tour.CHOOSE, tour.EXPORT, tour.SETTINGS]


@pytest.mark.parametrize("off, steps", [
    (("filtering",), [tour.CHOOSE_ALONE, tour.EXPORT, tour.SETTINGS]),
    (("exporting",), [tour.CHOOSE, tour.SETTINGS]),
    (("filtering", "exporting"), [tour.CHOOSE_ALONE, tour.SETTINGS])])
def test_a_section_turned_off_is_named_before_what_brings_it_back(off, steps):
    told = tour.steps(tour.DockFacts(off=off))
    assert [key for kind, key in told if kind == tour.STEP] == steps
    assert told.index((tour.NOTE, "off")) == told.index((tour.STEP, tour.SETTINGS)) - 1


def test_a_model_connected_is_not_offered_again():
    assert _keys(tour.DockFacts(model_ready=True), tour.LINK) == []
    assert tour.steps(tour.DockFacts())[-1] == (tour.LINK, "connect")
