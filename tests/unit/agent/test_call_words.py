# -*- coding: utf-8 -*-
"""The arguments of a tool call in words, for the question that asks the user about it."""
import pytest

from core.agent.call_words import named_arguments, plain_number, plain_value

pytestmark = pytest.mark.unit


def test_a_number_reads_as_a_person_writes_it():
    assert plain_number(500.0) == "500"
    assert plain_number(500) == "500"
    assert plain_number(0.5) == "0.5"
    assert plain_number(-12.0) == "-12"


def test_a_value_has_no_mark_of_json():
    assert plain_value("Urumea") == "Urumea"
    assert plain_value(["Intersect", "Touch"]) == "Intersect, Touch"
    assert plain_value(True, "Oui", "Non") == "Oui"
    assert plain_value(False, "Oui", "Non") == "Non"
    assert plain_value(30.0) == "30"


def test_a_structure_stays_whole():
    """Its shape is what it says: nothing of it is dropped to make it prettier."""
    assert plain_value({"z": {"min": 2}}) == '{"z": {"min": 2}}'
    assert plain_value([{"key": "building"}]) == '[{"key": "building"}]'
    assert plain_value([True, 2]) == "[true, 2]"


def test_a_value_that_could_pass_for_something_else_keeps_its_marks():
    """A name is free text: without marks it could read as two arguments, or as one list of two items."""
    assert plain_value("Routes · selected features") == '"Routes · selected features"'
    assert plain_value(["a, b"]) == '["a, b"]'
    assert plain_value(["a", "b"]) == "a, b"
    assert plain_value("   ") == '"   "'
    assert plain_value(" roads") == '" roads"'
    assert named_arguments({"separator": "   ", "name": "x · operator OR"}) == [
        'separator "   "', 'name "x · operator OR"']


def test_every_argument_is_written_but_those_already_told():
    arguments = {"source_layer": "Urumea", "target_layers": ["Bâtiments"], "coverage_min": 30, "filter_source": True}
    assert named_arguments(arguments, told=("source_layer", "target_layers")) == ["coverage min 30", "filter source Yes"]
    assert named_arguments(arguments) == ["source layer Urumea", "target layers Bâtiments", "coverage min 30",
                                          "filter source Yes"]


def test_an_argument_that_says_nothing_is_not_written():
    assert named_arguments({"operator": None, "name": "", "layers": [], "criteria": {}, "buffer": 0}) == ["buffer 0"]
    assert named_arguments(None) == []
    assert named_arguments("not a mapping") == []
