# -*- coding: utf-8 -*-
"""A combo that shows a word is read by the key of its entry; a combo without keys by its text, as before."""
import importlib.util
import pathlib
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_PATH = pathlib.Path(__file__).resolve().parents[3] / "infrastructure" / "combo_keys.py"
_SPEC = importlib.util.spec_from_file_location("fm_combo_keys_test", _PATH)
combo_keys = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(combo_keys)


class _Combo:
    """What the handlers of the dock use of a QComboBox."""

    def __init__(self):
        self.entries = []
        self.index = -1

    def clear(self):
        self.entries, self.index = [], -1

    def addItem(self, text, data=None):
        self.entries.append((text, data))
        if self.index < 0:
            self.index = 0

    def currentText(self):
        return self.entries[self.index][0] if self.index >= 0 else ""

    def currentData(self):
        return self.entries[self.index][1] if self.index >= 0 else None

    def findText(self, text):
        return next((at for at, entry in enumerate(self.entries) if entry[0] == text), -1)

    def findData(self, data):
        return next((at for at, entry in enumerate(self.entries) if entry[1] == data), -1)


FRENCH = {"Round": "Rond", "Flat": "Plat", "Square": "Carré"}


def _ends():
    combo = _Combo()
    combo_keys.fill(combo, ("Round", "Flat", "Square"), lambda key: FRENCH[key])
    return combo


def test_the_word_is_shown_and_the_key_is_read():
    combo = _ends()
    combo.index = 1
    assert combo.currentText() == "Plat"
    assert combo_keys.chosen_key(combo) == "Flat"


def test_a_stored_key_finds_its_entry_whatever_the_language():
    combo = _ends()
    assert [combo_keys.index_of_key(combo, key) for key in ("Round", "Flat", "Square")] == [0, 1, 2]
    assert combo_keys.index_of_key(combo, "Bevel") == -1
    assert combo_keys.index_of_key(combo, "") == -1
    assert combo_keys.index_of_key(combo, None) == -1


def test_a_combo_without_keys_is_read_by_its_text_as_before():
    combo = _Combo()
    for text in ("GPKG", "ESRI Shapefile"):
        combo.addItem(text)
    combo.index = 1
    assert combo_keys.chosen_key(combo) == "ESRI Shapefile"
    assert combo_keys.index_of_key(combo, "GPKG") == 0


def test_a_key_that_is_not_text_is_not_taken_for_one():
    """The data of an entry may be anything (a layer, a number): only a text is a key."""
    combo = _Combo()
    combo.addItem("Ten", 10)
    assert combo_keys.chosen_key(combo) == "Ten"


def test_a_stand_in_of_a_test_is_read_by_its_text():
    """The docks of the unit tests are mocks: what they answer to ``currentData`` is no key."""
    combo = MagicMock()
    combo.currentText.return_value = "Flat"
    combo.findText.return_value = 1
    assert combo_keys.chosen_key(combo) == "Flat"
    assert combo_keys.index_of_key(combo, "Flat") == 1
