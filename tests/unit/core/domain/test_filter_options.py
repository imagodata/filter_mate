# -*- coding: utf-8 -*-
"""One catalog of the filter options: predicates (with BBOX), combine operators, buffer types."""
import pytest

from core.domain.filter_options import (
    BUFFER_TYPES,
    COMBINE_OPERATORS,
    PREDICATE_LABELS,
    buffer_type_index,
    predicate,
    sql_predicate_call,
)

pytestmark = pytest.mark.unit


def test_the_listed_labels_keep_their_indexes_and_end_with_bbox():
    assert PREDICATE_LABELS == ("Intersect", "Contain", "Disjoint", "Equal", "Touch", "Overlap",
                                "Are within", "Cross", "BBOX")


def test_a_predicate_is_found_by_label_alias_sql_name_or_index():
    assert predicate("Are within") is predicate("within") is predicate("ST_Within") is predicate(6)
    assert predicate(8).label == "BBOX" and predicate("bbox").qgis_code is None


def test_covers_and_coveredby_are_known_but_not_listed():
    assert predicate("covers").sql == "ST_Covers" and "covers" not in PREDICATE_LABELS


def test_an_unknown_predicate_is_refused():
    with pytest.raises(ValueError):
        predicate("Near")


def test_a_predicate_call_is_written_per_dialect():
    assert sql_predicate_call("ST_Intersects", "t.geom", "s.geom", "postgresql") == "ST_Intersects(t.geom, s.geom)"
    assert sql_predicate_call("BBOX", "t.geom", "s.geom", "postgresql") == "(t.geom && s.geom)"
    assert sql_predicate_call("BBOX", "t.geom", "s.geom", "spatialite") == "MbrIntersects(t.geom, s.geom)"


def test_operators_and_buffer_types():
    assert COMBINE_OPERATORS == ("AND", "AND NOT", "OR")
    assert [buffer_type_index(label) for label in BUFFER_TYPES] == [0, 1, 2]
