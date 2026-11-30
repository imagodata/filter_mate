# -*- coding: utf-8 -*-
"""A copy in pieces (2026-11-30): an area the server counts above ``auto_features`` is cut in four where it holds too
many, each piece read in turn into one file, a feature of an edge written once, up to a ceiling.

The service is simulated here: features are boxes (a point is a box of no size), a box of the area holds a feature when
they meet (edges included, as a WFS BBOX does), a count is what a box holds, a read gives what a box holds. The pieces
read one after another, deduplicated as the copy task does it, must give exactly the features of the area.
"""
import random

import pytest

from filtermate_core.domain import stream_copy as sc

pytestmark = pytest.mark.unit


def meets(feature, box):
    (fx1, fy1, fx2, fy2), (x1, y1, x2, y2) = feature["bounds"], box
    return fx1 <= x2 and x1 <= fx2 and fy1 <= y2 and y1 <= fy2


class Service:
    """Features and the requests asked of them."""

    def __init__(self, features):
        self.features = features
        self.counts = []
        self.reads = []

    def count_of(self, box):
        self.counts.append(box)
        return sum(1 for feature in self.features if meets(feature, box))

    def read(self, box):
        self.reads.append(box)
        return [feature for feature in self.features if meets(feature, box)]


def point(number, x, y, **values):
    return {"bounds": (x, y, x, y), "values": [number, *values.values()], "wkb": f"POINT({x} {y})".encode()}


def grid(columns, rows, step=10.0):
    return [point(row * columns + column, column * step, row * step) for row in range(rows) for column in range(columns)]


def copy(service, area, cap, **options):
    """What the copy task writes: each piece read, its features written unless a piece before wrote them."""
    seen = sc.SeenFeatures()
    written = []
    total = service.count_of(area)
    for box, count in sc.pieces(area, total, service.count_of, cap, **options):
        held = [feature for feature in service.read(box)
                if seen.take(sc.feature_identity(feature["values"], feature["wkb"]))]
        assert len(service.read(box)) == count  # the count of a piece is what its read gives
        written.extend(held)
        seen.piece_written()
    return written, total


def numbers(features):
    return sorted(feature["values"][0] for feature in features)


# --- whole, in pieces, or too many ----------------------------------------------------------------------------------

@pytest.mark.parametrize("count, expected", [
    (None, sc.WHOLE), (-1, sc.WHOLE), (0, sc.WHOLE), (10_000, sc.WHOLE),
    (10_001, sc.PIECES), (100_000, sc.PIECES), (100_001, sc.TOO_MANY), (5_000_000, sc.TOO_MANY),
])
def test_copy_in(count, expected):
    assert sc.copy_in(count, 10_000, 100_000) == expected


def test_a_ceiling_at_the_limit_of_one_read_copies_nothing_in_pieces():
    assert sc.copy_in(10_001, 10_000, 10_000) == sc.TOO_MANY
    assert sc.copy_in(10_000, 10_000, 10_000) == sc.WHOLE


def test_the_defaults():
    assert sc.DEFAULT_AUTO_FEATURES < sc.DEFAULT_CHAT_MAX_FEATURES <= sc.DEFAULT_MAX_FEATURES


@pytest.mark.parametrize("count, expected", [(10_001, 240.0), (25_000, 360.0), (100_000, 600.0), (1, 120.0)])
def test_pieces_seconds_the_bound_of_the_chat_per_piece_never_past_the_dock(count, expected):
    assert sc.pieces_seconds(count, 10_000, 120.0, 600.0) == expected


def test_count_budget_grows_with_the_pieces_needed():
    assert sc.count_budget(20_000, 10_000) == 64
    assert sc.count_budget(1_000_000, 10_000) == 800
    assert sc.count_budget(0, 0) == 64


# --- the pieces -----------------------------------------------------------------------------------------------------

def test_quarters_cover_the_box_and_share_their_edges():
    parts = sc.quarters((0.0, 0.0, 10.0, 4.0))
    assert parts == ((0.0, 0.0, 5.0, 2.0), (5.0, 0.0, 10.0, 2.0), (0.0, 2.0, 5.0, 4.0), (5.0, 2.0, 10.0, 4.0))


def test_an_area_under_the_cap_is_one_piece_counted_once():
    service = Service(grid(10, 10))
    assert list(sc.pieces((0, 0, 90, 90), 100, service.count_of, 100)) == [((0, 0, 90, 90), 100)]
    assert service.counts == []  # its count was given


def test_pieces_hold_at_most_the_cap_and_none_is_empty():
    service = Service(grid(200, 120))  # 24,000 points, 10 m apart
    found = list(sc.pieces((-10, -10, 1990, 1190), 24_000, service.count_of, 10_000))
    assert len(found) == 4 and all(0 < count <= 10_000 for _box, count in found)
    # The middle lines (x = 990, y = 590) are on the edges of two pieces, and counted in both.
    assert sum(count for _box, count in found) == 24_000 + 120 + 200 + 1


def test_empty_boxes_are_not_read():
    features = [point(n, 1000.0 + n % 10, 1000.0 + n // 10) for n in range(500)]  # all in one corner
    service = Service(features)
    found = list(sc.pieces((0, 0, 2000, 2000), 500, service.count_of, 100))
    assert found and all(count > 0 for _box, count in found)
    assert sum(count for _box, count in found) >= 500


def test_the_pieces_are_counted_as_they_are_taken():
    service = Service(grid(200, 120))
    walk = sc.pieces((-10, -10, 1990, 1190), 24_000, service.count_of, 10_000)
    first = next(walk)
    assert len(service.counts) == 1 and first[0] == service.counts[0]  # the first quarter, and nothing else yet
    walk.close()
    assert len(service.counts) == 1


def test_an_area_the_server_does_not_count():
    with pytest.raises(sc.PiecesError) as raised:
        list(sc.pieces((0, 0, 10, 10), 50, lambda box: None, 10))
    assert raised.value.reason == sc.NOT_COUNTED


def test_features_that_meet_in_one_place_cannot_be_cut():
    service = Service([point(n, 5.0, 5.0) for n in range(30)])  # 30 features on one point, a cap of 10
    with pytest.raises(sc.PiecesError) as raised:
        list(sc.pieces((0, 0, 10, 10), 30, service.count_of, 10))
    assert raised.value.reason == sc.TOO_DENSE
    assert len(service.counts) <= 4 * sc.PIECES_MAX_DEPTH  # it fails down one branch, not over the whole tree


def test_large_features_across_the_area_cannot_be_cut():
    big = [{"bounds": (0, 0, 100, 100), "values": [n], "wkb": b"big"} for n in range(15)]
    service = Service(big)
    with pytest.raises(sc.PiecesError) as raised:
        list(sc.pieces((0, 0, 100, 100), 15, service.count_of, 10))
    assert raised.value.reason == sc.TOO_DENSE


def test_more_counts_than_allowed():
    service = Service(grid(100, 100, step=1.0))
    with pytest.raises(sc.PiecesError) as raised:
        list(sc.pieces((0, 0, 99, 99), 10_000, service.count_of, 10, max_counts=20))
    assert raised.value.reason == sc.TOO_DENSE
    assert len(service.counts) == 20


# --- the copy: every feature once ----------------------------------------------------------------------------------

def test_a_grid_copied_in_pieces_holds_every_point_once():
    service = Service(grid(200, 120))
    written, total = copy(service, (-10, -10, 1990, 1190), 10_000)
    assert total == 24_000 and numbers(written) == list(range(24_000))


def test_a_copy_cut_to_the_area():
    service = Service(grid(200, 120))
    area = (95, 95, 1205, 805)  # the points from 100 to 1200 by 100 to 800
    written, total = copy(service, area, 1_000)
    truth = [feature for feature in service.features if meets(feature, area)]
    assert numbers(written) == numbers(truth) and len(written) == total == 111 * 71


def test_features_across_many_pieces_are_written_once():
    rng = random.Random(7)
    features = []
    for number in range(3_000):
        x, y = rng.uniform(0, 1000), rng.uniform(0, 1000)
        width, height = rng.choice((0.0, 5.0, 80.0, 400.0)), rng.choice((0.0, 5.0, 80.0, 400.0))
        features.append({"bounds": (x, y, x + width, y + height), "values": [number, f"n{number}", None],
                         "wkb": f"{x} {y} {width} {height}".encode()})
    service = Service(features)
    area = (0, 0, 1000, 1000)
    written, total = copy(service, area, 300)
    assert len(service.reads) > 10
    assert numbers(written) == numbers([feature for feature in features if meets(feature, area)])
    assert len(written) == total


def test_two_features_alike_are_both_kept():
    """Two features with the same values and geometry are two features of the service: every box that holds one holds
    the other, so the first piece that gives them writes both, the next ones neither."""
    twins = [{"bounds": (990, 590, 990, 590), "values": [7, "twin"], "wkb": b"POINT(990 590)"} for _ in range(2)]
    service = Service(grid(200, 120) + twins)
    written, total = copy(service, (-10, -10, 1990, 1190), 10_000)
    assert len(written) == total == 24_002
    assert sum(1 for feature in written if feature["values"] == [7, "twin"]) == 2


def test_the_order_of_the_pieces_does_not_change_the_copy():
    features = grid(60, 60)
    first, _ = copy(Service(features), (-5, -5, 595, 595), 500)
    second, _ = copy(Service(list(reversed(features))), (-5, -5, 595, 595), 500)
    assert numbers(first) == numbers(second) == list(range(3600))


# --- what a feature holds, and what was written ----------------------------------------------------------------------

def test_feature_identity_is_the_same_for_the_same_feature():
    assert sc.feature_identity([1, "a", None, 2.5], b"wkb") == sc.feature_identity([1, "a", None, 2.5], b"wkb")
    assert len(sc.feature_identity([], b"")) == 16


@pytest.mark.parametrize("first, second", [
    (([1], b"g"), (["1"], b"g")),  # a number is no text
    (([None], b"g"), (["N"], b"g")),  # NULL is no letter
    (([1.0], b"g"), ([1], b"g")),
    (([True], b"g"), ([1], b"g")),
    ((["a", "b"], b"g"), (["ab"], b"g")),
    ((["a", "b"], b"g"), (["b", "a"], b"g")),
    (([1], b"g1"), ([1], b"g2")),
    (([1], b""), ([1, ""], b"")),
    ((["a"], b"bc"), (["ab"], b"c")),
])
def test_feature_identity_tells_features_apart(first, second):
    assert sc.feature_identity(*first) != sc.feature_identity(*second)


def test_seen_features_keeps_every_feature_of_one_piece():
    seen = sc.SeenFeatures()
    assert seen.take(b"a") and seen.take(b"a") and seen.take(b"b")
    seen.piece_written()
    assert not seen.take(b"a") and not seen.take(b"b") and seen.take(b"c")


def test_seen_features_a_piece_read_again_from_its_start():
    seen = sc.SeenFeatures()
    assert seen.take(b"a")
    seen.piece_written()
    assert seen.take(b"b")
    seen.piece_dropped()  # its features were not written: read again, they are taken again
    assert seen.take(b"b") and not seen.take(b"a")
    seen.piece_written()
    assert not seen.take(b"b")
