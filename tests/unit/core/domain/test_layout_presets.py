# -*- coding: utf-8 -*-
"""The three layouts offered by name (23/12/2026): what each one sets, and the one the settings make now."""
import json
from pathlib import Path

import pytest

from core.domain import layout_presets as presets

ROOT = Path(__file__).resolve().parents[4]


def _values(**by_key):
    keys = {"bar": presets.ACTION_BAR, "headers": presets.SECTION_HEADERS, "height": presets.SECTION_HEIGHT,
            "sizing": presets.PANEL_SIZING}
    return {keys[key]: value for key, value in by_key.items()}


CLASSIC = _values(bar="bottom", headers="rail", height="fill", sizing="auto")
HYBRID = _values(bar="sections", headers="rail", height="fill", sizing="auto")


@pytest.mark.parametrize("values, place, name", [
    (CLASSIC, presets.IN_DOCK, presets.CLASSIC),
    (HYBRID, presets.IN_DOCK, presets.HYBRID),
    (HYBRID, presets.IN_PANELS, presets.PANELS),
    # every section apart with one bar for all: no layout has it
    (CLASSIC, presets.IN_PANELS, presets.CUSTOM),
    # some sections apart, some in the dock: taken out by hand
    (HYBRID, presets.AS_NOW, presets.CUSTOM),
    (CLASSIC, presets.AS_NOW, presets.CUSTOM),
    # none can move: a layout in the dock
    (CLASSIC, "", presets.CLASSIC),
    (HYBRID, "", presets.HYBRID),
])
def test_the_layout_the_settings_and_the_sections_make(values, place, name):
    assert presets.preset_of(values, place) == name


@pytest.mark.parametrize("change", [
    _values(bar="top"), _values(bar="left"), _values(bar="right"),
    _values(headers="rails"), _values(headers="stacked"), _values(height="fit"),
])
def test_a_value_outside_the_layouts_is_custom(change):
    for base, place in ((CLASSIC, presets.IN_DOCK), (HYBRID, presets.IN_DOCK), (HYBRID, presets.IN_PANELS)):
        assert presets.preset_of({**base, **change}, place) == presets.CUSTOM


def test_the_heights_left_as_set_matter_only_to_the_panels():
    manual = _values(sizing="manual")
    assert presets.preset_of({**CLASSIC, **manual}, presets.IN_DOCK) == presets.CLASSIC
    assert presets.preset_of({**HYBRID, **manual}, presets.IN_DOCK) == presets.HYBRID
    assert presets.preset_of({**HYBRID, **manual}, presets.IN_PANELS) == presets.CUSTOM


def test_a_configuration_without_the_settings_reads_their_defaults():
    """A configuration from before the rails, the height of the rows or the sizing has no such setting."""
    assert presets.preset_of({}, presets.IN_DOCK) == presets.CLASSIC
    assert presets.preset_of(_values(bar="sections"), presets.IN_PANELS) == presets.PANELS
    assert presets.preset_of({presets.ACTION_BAR: None, presets.SECTION_HEADERS: 3}, presets.IN_DOCK) == \
        presets.CLASSIC


def test_a_value_is_read_in_any_case_and_padding():
    assert presets.preset_of(_values(bar=" Sections ", headers="RAIL"), presets.IN_DOCK) == presets.HYBRID


def test_choosing_a_layout_changes_only_what_differs_and_names_it():
    assert presets.changes_for(presets.HYBRID, CLASSIC) == {presets.ACTION_BAR: "sections",
                                                             presets.PATH: presets.HYBRID}
    stacked = {**CLASSIC, **_values(headers="stacked", height="fit", sizing="manual", bar="top"),
               presets.PATH: presets.CUSTOM}
    assert presets.changes_for(presets.PANELS, stacked) == {
        presets.ACTION_BAR: "sections", presets.SECTION_HEADERS: "rail", presets.SECTION_HEIGHT: "fill",
        presets.PANEL_SIZING: "auto", presets.PATH: presets.PANELS}
    # The heights left as set stay with a layout in the dock: they are no part of it.
    assert presets.PANEL_SIZING not in presets.changes_for(presets.CLASSIC, stacked)
    assert presets.changes_for(presets.CLASSIC, {**CLASSIC, presets.PATH: presets.CLASSIC}) == {}


def test_custom_is_no_layout_to_put():
    assert presets.changes_for(presets.CUSTOM, CLASSIC) == {}
    assert presets.changes_for("anything", CLASSIC) == {}


@pytest.mark.parametrize("value, name", [
    ("hybrid", presets.HYBRID), (" Panels ", presets.PANELS), ("custom", presets.CUSTOM), ("rails", presets.CUSTOM),
    (None, presets.CUSTOM), (3, presets.CUSTOM),
])
def test_the_setting_is_read_as_a_name(value, name):
    assert presets.read_preset(value) == name


def test_every_layout_sets_values_the_settings_offer():
    """A layout sets only the choices config.default.json gives each setting; the default is Classic."""
    dock = json.loads((ROOT / "config" / "config.default.json").read_text(encoding="utf-8"))["APP"]["DOCKWIDGET"]
    for settings in presets.SETTINGS.values():
        for path, value in settings.items():
            assert value in dock[path.rsplit(".", 1)[1]]["choices"], path
    preset = dock["LAYOUT_PRESET"]
    assert tuple(preset["choices"]) == presets.CHOICES and preset["value"] == presets.CLASSIC
    defaults = {f"APP.DOCKWIDGET.{key}": dock[key]["value"] for key in
                ("ACTION_BAR_POSITION", "SECTION_HEADERS", "SECTION_HEIGHT", "PANEL_SIZING")}
    assert defaults == presets.DEFAULTS
    assert presets.preset_of(defaults, presets.IN_DOCK) == presets.CLASSIC
