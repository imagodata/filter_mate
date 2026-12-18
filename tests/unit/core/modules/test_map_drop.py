"""What the pipette of the margin of a duo makes of the point clicked (core/modules/map_drop.py)."""
import pytest

from core.modules import map_drop

pytestmark = pytest.mark.unit


def span(**changed):
    return dict(dict(kind="range", field="@1", minimum=0.0, maximum=24.0, low=0.0, high=24.0, integer=False), **changed)


def classes(chosen=None, values=(2, 3, 5, 6)):
    return dict(kind="values", field="Classification", values=list(values),
                chosen=list(values if chosen is None else chosen), coding="las")


def test_a_range_is_set_a_bar_of_its_card_on_each_side_of_the_value():
    row = map_drop.around(span(), 7.25)
    assert (row["low"], row["high"]) == (6.25, 8.25) and row["minimum"] == 0.0 and row["maximum"] == 24.0


def test_a_range_stays_within_its_ends():
    assert [(row["low"], row["high"]) for row in (map_drop.around(span(), 0.5), map_drop.around(span(), 23.5))] == [
        (0.0, 1.5), (22.5, 24.0)]
    # Read out of the ends, that are estimated on a large raster: taken at the nearest
    assert [(row["low"], row["high"]) for row in (map_drop.around(span(), -4), map_drop.around(span(), 99))] == [
        (0.0, 1.0), (23.0, 24.0)]


def test_a_range_of_whole_numbers_is_set_on_whole_numbers():
    row = map_drop.around(span(maximum=240.0, high=240.0, integer=True), 100)
    assert (row["low"], row["high"]) == (90.0, 110.0)


def test_whole_numbers_that_each_have_their_bar_keep_the_value_alone():
    for most, value in ((10.0, 4), (2.0, 1), (1.0, 0), (1.0, 1)):
        row = map_drop.around(span(maximum=most, high=most, integer=True), value)
        assert (row["low"], row["high"]) == (float(value), float(value)), most


def test_a_range_is_never_the_wrong_way_round():
    # Numbers too large for the decimals of the card: its ends round past the value
    far = span(minimum=1e11 + 0.05, maximum=1e11 + 1.05, low=1e11 + 0.05, high=1e11 + 1.05)
    for value in (far["minimum"], far["maximum"], 1e11 + 0.5):
        row = map_drop.around(far, value)
        assert far["minimum"] <= row["low"] <= value <= row["high"] <= far["maximum"]


def test_a_narrow_range_is_set_with_the_decimals_its_card_shows():
    row = map_drop.around(span(minimum=0.001, maximum=0.005, low=0.001, high=0.005), 0.003)
    assert (row["low"], row["high"]) == (0.00283, 0.00317)  # five decimals, as its card


def test_the_first_class_clicked_is_the_only_one_kept_and_the_next_ones_are_added():
    row = map_drop.toggled(classes(), 6)
    assert row["chosen"] == [6]
    assert map_drop.toggled(row, 2)["chosen"] == [2, 6]  # in the order of the list


def test_a_class_clicked_again_is_unticked_and_the_last_one_leaves_the_list_as_it_was():
    assert map_drop.toggled(classes([2, 6]), 6)["chosen"] == [2]
    assert map_drop.toggled(classes([6]), 6)["chosen"] == [2, 3, 5, 6]


def test_a_value_read_as_a_decimal_is_the_code_of_the_list():
    row = map_drop.toggled(classes(), 5.0)
    assert row["chosen"] == [5] and isinstance(row["chosen"][0], int)


def test_a_class_the_list_does_not_have_is_refused():
    assert map_drop.toggled(classes(), 9) is None


def test_the_row_given_is_left_as_it_was():
    row, list_row = span(), classes()
    map_drop.around(row, 7)
    map_drop.toggled(list_row, 6)
    assert row == span() and list_row == classes()


def test_the_class_of_an_object_clicked_is_the_only_one_kept():
    assert map_drop.only(classes(), 6)["chosen"] == [6]
    assert map_drop.only(classes(chosen=[2, 3]), 6)["chosen"] == [6]  # its points, whatever was chosen before
    assert map_drop.only(classes(), 9) is None
