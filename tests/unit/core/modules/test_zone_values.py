# -*- coding: utf-8 -*-
"""The figures of a raster in the zone of a panel (``core/modules/zone_values.py``), and what its panel keeps of them."""
import numpy as np
import pytest

from core.modules import kinds, model
from core.modules.apply_plan import settings
from core.modules.zone_values import SLOPE, VALUE, ZONE_VALUES, Figures, figures, places

pytestmark = pytest.mark.unit
BASE = dict(id="m1.w1", kind=ZONE_VALUES, layer_id="r", layer_name="MNH", field="@1", title="Values of the zone")
HEIGHTS = np.array([2.0, 3.0, 4.0, 8.0, 12.0, np.nan])


def test_the_figures_are_those_of_the_pixels_kept_that_have_a_value():
    kept = np.array([False, True, True, True, False, True])
    assert figures(HEIGHTS, kept) == Figures(3.0, 4.0, 8.0, 3)
    assert figures(HEIGHTS, kept, 4.0).share == pytest.approx(2 / 3)
    assert figures(HEIGHTS, kept, 3.0).share == 1.0  # « from 3 up » holds 3
    assert figures(HEIGHTS, kept & False, 3.0) == Figures(None, None, None, 0)


@pytest.mark.parametrize("ends, expected", [((3, 8), 1), ((0, 18), 1), ((0, 600), 0), ((0.1, 0.9), 3), ((5, 5), 1),
                                            ((None, None), 1), ((0, 1e-30), 8)])
def test_the_decimals_tell_the_values_apart(ends, expected):
    assert places(*ends) == expected


def test_a_widget_keeps_its_quantity_and_a_number_to_be_above():
    made = kinds.get(ZONE_VALUES).make(BASE, above=3)
    assert (made["quantity"], made["above"]) == (VALUE, 3.0)
    for above in (None, "", "3", True, float("nan"), float("inf"), []):
        assert kinds.get(ZONE_VALUES).make(BASE, above=above)["above"] is None
    stored = kinds.get(ZONE_VALUES).clean(dict(made, quantity="altitude", above="x"), BASE)
    assert (stored["quantity"], stored["above"]) == (VALUE, None)
    assert kinds.get(ZONE_VALUES).clean(dict(made, quantity=SLOPE), BASE)["quantity"] == SLOPE


def test_it_shows_and_asks_nothing_of_the_layer():
    made = kinds.get(ZONE_VALUES).make(BASE, above=3)
    assert kinds.shows_only(ZONE_VALUES) and kinds.get(ZONE_VALUES).condition is None and not kinds.hidden(ZONE_VALUES)
    assert kinds.get(ZONE_VALUES).summary(made, False)["above"] == 3.0
    alone = dict(id="m1", rows=[], title="M")
    assert settings(dict(alone, rows=[made])) == settings(alone)  # its segment is no change to apply


def test_undo_gives_the_zone_back_and_leaves_the_quantity_shown():
    zone = kinds.get("map_zone").make(dict(BASE, id="m1.w2", kind="map_zone", field="@", title="Zone"))
    drawn = dict(zone, wkt="Polygon ((0 0, 1 0, 1 1, 0 0))", area=0.5)
    shown = kinds.get(ZONE_VALUES).make(BASE)
    now = dict(id="m1", rows=[dict(shown, quantity=SLOPE), drawn])
    back = model.with_choices(now, [shown, zone])["rows"]
    assert back[0]["quantity"] == SLOPE and not back[1].get("wkt") and back[1].get("area") is None
