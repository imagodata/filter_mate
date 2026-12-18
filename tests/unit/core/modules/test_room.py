"""Where the handle between the two stacks of the dock goes (core/modules/room.py)."""
import pytest

from core.modules.room import Need, shares, upper_height

pytestmark = pytest.mark.unit


def test_a_list_above_one_figure_is_not_cut_while_the_figure_is_lost_in_an_empty_panel():
    """The panels measured in QGIS on 16/12/2026: 232 px for a list of 325, 461 px for a count of 157."""
    top = upper_height(693, Need(325, more=600), Need(157))
    assert top >= 325 and 693 - top >= 157
    assert top > 500  # the list shows more of its values with what is left


def test_the_shorter_panel_is_whole_and_the_longer_one_scrolls():
    assert upper_height(693, Need(299), Need(698)) == 299
    assert upper_height(693, Need(698), Need(299)) == 693 - 299


def test_two_long_panels_scroll_alike():
    assert upper_height(800, Need(1200), Need(1200)) == 400
    assert upper_height(800, Need(1000), Need(600)) == 500
    assert upper_height(800, Need(5000), Need(500)) == round(800 * .65)  # neither is ever a strip


def test_two_panels_that_fit_leave_the_rest_below():
    """The band stands right under the upper cards (the mockup of 16/12/2026)."""
    assert upper_height(900, Need(200), Need(400)) == 200
    assert upper_height(900, Need(200, more=50), Need(400)) == 250
    assert upper_height(900, Need(200, elastic=True), Need(400, elastic=True)) == 300


def test_exploring_takes_what_filtering_leaves():
    assert upper_height(693, Need(348, 122, elastic=True), Need(307, 150)) == 693 - 307
    assert upper_height(560, Need(348, 122, elastic=True), Need(307, 150)) == 560 - 307
    assert upper_height(400, Need(348, 122, elastic=True), Need(307, 150)) == round(400 * .35)
    # ... and below as above
    assert upper_height(700, Need(250), Need(276, 150, elastic=True)) == 250


def test_a_long_panel_leaves_the_agent_its_part():
    assert upper_height(700, Need(400, 200, elastic=True), Need(900, 150)) == round(700 * .35)


def test_no_stack_goes_under_its_minimum():
    assert upper_height(500, Need(60), Need(900, 450)) == 50
    assert upper_height(500, Need(60, 90), Need(900)) == 90


def test_widgets_share_the_height_left_up_to_what_each_can_use():
    assert shares(100, [40, 500]) == [40, 60]
    assert shares(100, [500, 500]) == [50, 50]
    assert shares(100, [0, 20]) == [0, 20]
    assert shares(-5, [40]) == [0] and shares(10, []) == []
