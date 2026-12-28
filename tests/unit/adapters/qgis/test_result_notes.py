# -*- coding: utf-8 -*-
"""Why a result is not exactly what was asked, kept with the filter it is about (adapters/qgis/result_notes.py)."""
import importlib.util
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

_PATH = Path(__file__).resolve().parents[4] / "adapters" / "qgis" / "result_notes.py"
WHY = "Approximate distance: 100 m measured in EPSG:3857 are 71 m on the ground here."


@pytest.fixture
def notes(monkeypatch):
    spec = importlib.util.spec_from_file_location("fm_test_result_notes", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "_tr", lambda text: text)
    return module


class _Layer:
    """A layer with its filter and what is written in the project with it."""

    def __init__(self, subset, kept=None):
        self.subset, self.kept, self.writes = subset, dict(kept or {}), 0

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def customProperty(self, key):  # noqa: N802 - QGIS name
        return self.kept.get(key)

    def setCustomProperty(self, key, value):  # noqa: N802 - QGIS name
        self.kept[key], self.writes = value, self.writes + 1

    def removeCustomProperty(self, key):  # noqa: N802 - QGIS name
        del self.kept[key]
        self.writes += 1


def test_a_note_is_said_while_the_layer_holds_its_filter(notes):
    shops = _Layer('"fid" IN (1, 2)')
    assert notes.result_note(shops) == ""
    notes.note_result(shops, shops.subset, WHY)
    assert notes.result_note(shops) == WHY
    shops.subset = '("fid" IN (1, 2)) AND ("kind" = \'cafe\')'  # refined by an exact filter: the distance still counts
    assert notes.result_note(shops) == WHY
    shops.subset = '"kind" = \'cafe\''  # replaced
    assert notes.result_note(shops) == ""
    shops.subset = '"fid" IN (1, 2)'  # Undo
    assert notes.result_note(shops) == WHY
    shops.subset = ""
    assert notes.result_note(shops) == ""


@pytest.mark.parametrize("held, said", [
    ("(a = 1)", True), ("(b) OR (a = 1)", True), ("((a = 1) AND (b)) AND NOT (c)", True),
    ("a = 12", False), ("aa = 1", False), ("(ba = 1)", False), ("(a = 1 OR b)", False), ("a = 1 OR b", False),
    ("(name = 'a = 1')", False)])
def test_a_filter_whose_text_only_begins_like_another_is_not_that_one(notes, held, said):
    """2026-12-28: « a = 1 » was found in « a = 12 », which keeps other features."""
    shops = _Layer("a = 1")
    notes.note_result(shops, "a = 1", WHY)
    shops.subset = held
    assert notes.result_note(shops) == (WHY if said else "")


def test_each_step_of_undo_has_its_note(notes):
    shops = _Layer("first")
    notes.note_result(shops, "first", WHY)
    shops.subset = "(first) AND (second)"  # refined with another distance
    notes.note_result(shops, shops.subset, f"the other reason\n{WHY}")
    assert notes.result_note(shops) == f"the other reason\n{WHY}"  # each reason once
    shops.subset = "first"
    assert notes.result_note(shops) == WHY
    for number in range(30):
        notes.note_result(shops, f"filter {number}", WHY)
        notes.note_result(shops, f"filter {number}", WHY)
    assert len(notes._notes_of(shops)) == notes.MOST_NOTES
    assert notes.result_note(_Layer("filter 29", shops.kept)) == WHY and not notes.result_note(_Layer("filter 9", shops.kept))


def test_a_note_is_saved_with_the_project_and_is_small(notes):
    """2026-12-28: the counts of a project opened again were written as exact ones, over the same filter."""
    text = "\"fid\" IN (" + ", ".join(map(str, range(50000))) + ")"
    shops = _Layer(text)
    notes.note_result(shops, text, "≈ " + WHY)
    kept, = shops.kept.values()
    assert isinstance(kept, str) and len(kept) < 300  # not the filter: a megabyte of numbers
    assert notes.result_note(_Layer(text, shops.kept)) == "≈ " + WHY
    assert notes.result_note(_Layer("other", shops.kept)) == ""


def test_an_exact_filter_writes_nothing_in_the_layer(notes):
    shops, roads = _Layer('"fid" IN (1)'), _Layer("")
    notes.note_result(shops, shops.subset, "")
    notes.note_result(roads, "", WHY)  # nothing was set
    assert notes.result_note(shops) == notes.result_note(roads) == "" and shops.writes == roads.writes == 0
    notes.note_result(shops, shops.subset, WHY)
    notes.note_result(shops, shops.subset, WHY)
    assert shops.writes == 1
    notes.note_result(shops, shops.subset, "")  # the same features, by a distance that is right
    assert notes.result_note(shops) == "" and shops.kept == {}


@pytest.mark.parametrize("kept", ["", "[", "{}", "[[1, 2]]", "[1]", 3, None])
def test_what_is_not_a_note_is_no_reason(notes, kept):
    shops = _Layer("a", {notes.NOTES: kept})
    assert notes.result_note(shops) == ""
    notes.note_result(shops, "a", WHY)
    assert notes.result_note(shops) == WHY
    assert notes.result_note(types.SimpleNamespace(subsetString=lambda: "a")) == ""  # a raster, a stub


@pytest.mark.parametrize("ground, said", [((0.7071, 0.7073), "71"), ((0.5, 0.7071), "50–71"), ((0.9996, 1.066), "100–107")])
def test_the_distance_is_said_as_it_is_on_the_ground(notes, ground, said):
    crs = types.SimpleNamespace(authid=lambda: "EPSG:3857", description=lambda: "WGS 84 / Pseudo-Mercator")
    assert notes.approximate_distance_text(crs, ground) == \
        f"Approximate distance: 100 m measured in EPSG:3857 are {said} m on the ground here."


def test_a_projection_without_a_code_is_said_by_its_name(notes):
    crs = types.SimpleNamespace(authid=lambda: "", description=lambda: "Lambert of the town")
    assert "measured in Lambert of the town are 90 m" in notes.approximate_distance_text(crs, (0.9, 0.9))
