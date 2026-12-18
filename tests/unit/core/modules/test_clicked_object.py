# -*- coding: utf-8 -*-
"""« Clicked object » (``core/modules/clicked_object.py``): the object last clicked in an orthophoto, which Undo leaves
as it is."""
import pytest

from core.modules import kinds, model, widget_types
from core.modules.clicked_object import (
    CLICKED_OBJECT, COLOUR, SAM, SHOWN, clean_clicked_object, clicked, make_clicked_object,
)
from core.modules.map_zone import MAX_TEXT

pytestmark = pytest.mark.unit
BASE = dict(id="m1.w1", kind=CLICKED_OBJECT, layer_id="o", layer_name="Ortho", field="", title="Clicked object")
ROOF = "Polygon ((0 0, 10 0, 10 8, 0 8, 0 0))"


def test_a_new_card_holds_no_object_and_sam_outlines_the_first():
    made = make_clicked_object(BASE)
    assert (made["engine"], made["object_wkt"], made["object_area"], made["object_at"], made["field"]) == (
        SAM, "", None, None, "")
    assert make_clicked_object(BASE, engine=COLOUR)["engine"] == COLOUR
    assert make_clicked_object(BASE, engine="laser")["engine"] == SAM


def test_an_object_clicked_is_kept_with_its_area_and_the_point_clicked():
    held = clicked(make_clicked_object(BASE), ROOF, 80.0, (3, 4))
    assert (held["object_wkt"], held["object_area"], held["object_at"]) == (ROOF, 80.0, [3.0, 4.0])
    assert kinds.get(CLICKED_OBJECT).summary(held, False) == {"engine": SAM, "object": True, "area_m2": 80.0}


def test_what_is_stored_wrong_is_read_as_no_object():
    clean = kinds.get(CLICKED_OBJECT).clean
    assert clean(dict(BASE, object_wkt=42, object_area=3.0, object_at=[1, 2]), BASE)["object_wkt"] == ""
    assert clean(dict(BASE, object_wkt=ROOF, object_area=3.0), BASE)["object_at"] is None
    too_long = "Polygon ((" + "1 1, " * (MAX_TEXT // 5) + "1 1))"
    assert clean(dict(BASE, object_wkt=too_long), BASE)["object_wkt"] == ""
    assert clean(dict(BASE, object_wkt=ROOF, object_area=-1.0), BASE)["object_area"] is None
    assert clean(dict(BASE, object_wkt=ROOF, object_area=float("nan")), BASE)["object_area"] is None
    assert clean(dict(BASE, object_wkt=ROOF, object_at=["x", 2]), BASE)["object_at"] is None
    assert clean(dict(BASE, object_wkt="", object_area=3.0, object_at=[1, 2]), BASE)["object_area"] is None
    assert clean_clicked_object(dict(BASE, field="@1"), BASE)["field"] == ""  # read as it is drawn: no band


def test_it_shows_a_picture_chooses_nothing_and_undo_leaves_its_object():
    assert kinds.shows_only(CLICKED_OBJECT) and kinds.get(CLICKED_OBJECT).condition is None
    assert not kinds.filters(CLICKED_OBJECT) and not kinds.switched(CLICKED_OBJECT)
    assert CLICKED_OBJECT in widget_types.RASTER_KINDS and CLICKED_OBJECT in widget_types.NO_FEATURES
    made = make_clicked_object(BASE)
    held = clicked(made, ROOF, 80.0, [3, 4])
    assert model.shows_only(made, held) and model.shows_only(made, dict(made, engine=COLOUR))
    assert set(SHOWN) <= set(model._SHOWN_KEYS) and not set(SHOWN) & set(model._CHOICE_KEYS)
    module = dict(id="m1", rows=[held])
    assert model.with_choices(module, [made])["rows"][0]["object_wkt"] == ROOF
