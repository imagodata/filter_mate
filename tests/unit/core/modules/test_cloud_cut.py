# -*- coding: utf-8 -*-
"""The section of a point cloud in a panel (``core/modules/cloud_cut.py``): where its strip is, and what its panel keeps
of it."""
import pytest

from core.modules import kinds, model, widget_types
from core.modules.apply_plan import settings
from core.modules.cloud_cut import (
    CLOUD_CUT, FIELD, LOWEST_SPAN, MOST_POINTS, NARROWEST, WIDEST, WIDTH, Line, at_of, heights, line, spacing,
)

pytestmark = pytest.mark.unit
BASE = dict(id="m1.w1", kind=CLOUD_CUT, layer_id="c", layer_name="LiDAR", field="", title="Section")
BOX = (1000.0, 2000.0, 1480.0, 2720.0)  # west, south, east, north


def test_a_section_crosses_the_box_from_west_to_east_between_its_north_and_its_south():
    assert line(BOX, 0.5) == Line(1000.0, 1480.0, 2360.0) and line(BOX, 0.5).length == 480.0
    assert line(BOX, 0).north == 2720.0 and line(BOX, 1).north == 2000.0
    assert line(BOX, -3).north == 2720.0 and line(BOX, 7).north == 2000.0  # never beside the cloud
    assert line((5.0, 0.0, 5.0, 9.0), 0.5) is None  # no width: nothing to cross
    assert line((0.0, 4.0, 9.0, 4.0), 0.5) == Line(0.0, 9.0, 4.0)  # a line of points is its own section


@pytest.mark.parametrize("north, at", [(2720.0, 0.0), (2000.0, 1.0), (2360.0, 0.5), (9999.0, 0.0), (0.0, 1.0)])
def test_a_place_of_the_map_says_where_its_section_is(north, at):
    assert at_of(BOX, north) == at
    assert line(BOX, at_of(BOX, north)).north == min(2720.0, max(2000.0, north))


def test_a_box_without_a_height_has_one_section():
    assert at_of((0.0, 4.0, 9.0, 4.0), 4.0) == 0.5


def test_a_long_strip_is_read_with_its_points_further_apart():
    assert spacing(150, 2) == pytest.approx((300 / MOST_POINTS) ** 0.5)
    assert spacing(1500, 2) > spacing(150, 2) > spacing(150, 0.5) > 0
    assert spacing(0, 2) == 0 and spacing(150, 2, 0) == pytest.approx(300 ** 0.5)  # never a division by nothing


def test_a_flat_ground_stays_flat_in_the_card():
    assert heights(100.0, 100.4) == (100.0, 100.0 + LOWEST_SPAN)
    assert heights(100.0, 142.0) == (100.0, 142.0)


def test_a_few_points_far_from_the_others_do_not_flatten_the_section():
    assert heights(100.0, 142.0, 100.5, 141.0) == (100.0, 142.0)  # every point is drawn
    assert heights(-50.0, 900.0, 100.0, 140.0) == (100.0, 140.0)  # but a bird and a point under the ground
    assert heights(99.0, 130.0, 100.0, 100.2) == (100.0, 100.0 + LOWEST_SPAN)


def test_a_widget_keeps_where_it_is_and_how_wide():
    made = kinds.get(CLOUD_CUT).make(BASE)
    assert (made["field"], made["at"], made["width"]) == (FIELD, 0.5, WIDTH)
    made = kinds.get(CLOUD_CUT).make(BASE, at=0.2, width=5)
    assert (made["at"], made["width"]) == (0.2, 5.0)
    for at in (None, "0.2", True, float("nan"), float("inf"), []):
        assert kinds.get(CLOUD_CUT).make(BASE, at=at)["at"] == 0.5
    stored = kinds.get(CLOUD_CUT).clean(dict(made, at=4, width=0.001, field="Intensity"), BASE)
    assert (stored["at"], stored["width"], stored["field"]) == (1.0, NARROWEST, FIELD)
    assert kinds.get(CLOUD_CUT).clean(dict(made, width=900), BASE)["width"] == WIDEST
    assert kinds.get(CLOUD_CUT).clean(dict(made, width="wide"), BASE)["width"] == WIDTH


def test_it_shows_and_asks_nothing_of_the_layer():
    made = kinds.get(CLOUD_CUT).make(BASE, at=0.2)
    assert kinds.shows_only(CLOUD_CUT) and kinds.get(CLOUD_CUT).condition is None and not kinds.hidden(CLOUD_CUT)
    assert kinds.get(CLOUD_CUT).summary(made, False) == {"at": 0.2, "width_metres": WIDTH}
    alone = dict(id="m1", rows=[], title="M")
    assert settings(dict(alone, rows=[made])) == settings(alone)
    assert settings(dict(alone, rows=[dict(made, at=0.9)])) == settings(alone)  # its handle is no change to apply


def test_undo_leaves_the_section_where_its_handle_is():
    before, now = kinds.get(CLOUD_CUT).make(BASE, at=0.2), kinds.get(CLOUD_CUT).make(BASE, at=0.9)
    assert model.with_choices(dict(id="m1", rows=[now]), [before])["rows"][0]["at"] == 0.9


def test_a_section_is_a_widget_of_a_cloud_only():
    assert CLOUD_CUT in widget_types.CLOUD_KINDS and CLOUD_CUT in widget_types.NO_FEATURES
    assert CLOUD_CUT not in widget_types.RASTER_KINDS
    assert widget_types.CLOUD_KINDS[-1] == "values"  # the widget a form proposes first for a cloud


def test_the_place_of_a_handle_is_no_choice():
    from core.modules import model
    row = dict(id="m1.w1", kind="cloud_cut", layer_id="c", at=0.5, width=2.0, title="Section")
    assert model.shows_only(row, dict(row, at=0.25)) and model.shows_only(row, dict(row, title="Profile"))
    assert not model.shows_only(row, dict(row, width=5.0)) and not model.shows_only(row, dict(row, on=False))
