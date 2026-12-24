# -*- coding: utf-8 -*-
"""An option of an export the user turned off stays off at Export (review of 24/12/2026, core/export/kept_off.py)."""
import importlib.util
import pathlib

import pytest

pytestmark = pytest.mark.unit
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_SPEC = importlib.util.spec_from_file_location("fm_kept_off_test", _ROOT / "core" / "export" / "kept_off.py")
kept_off = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(kept_off)
CRS, STYLES = kept_off.OPTIONAL


def test_a_key_turned_off_is_told_from_one_never_touched():
    exporting = {CRS: False, STYLES: False}
    assert not kept_off.is_kept_off(exporting, CRS)  # never touched: the field counts, as it did
    kept_off.note(exporting, CRS, False)
    kept_off.note(exporting, CRS, False)
    assert kept_off.is_kept_off(exporting, CRS) and not kept_off.is_kept_off(exporting, STYLES)
    assert exporting[kept_off.KEPT_OFF] == [CRS]
    kept_off.note(exporting, CRS, True)
    assert not kept_off.is_kept_off(exporting, CRS) and kept_off.KEPT_OFF not in exporting


def test_the_agent_that_turns_it_on_is_heard():
    exporting = {}
    kept_off.note(exporting, STYLES, False)
    exporting[STYLES] = True  # the agent writes the options of the project
    assert not kept_off.is_kept_off(exporting, STYLES)


@pytest.mark.parametrize("key", ["HAS_DATATYPE_TO_EXPORT", "HAS_OUTPUT_FOLDER_TO_EXPORT", "HAS_ZIP_TO_EXPORT"])
def test_what_export_needs_or_empties_is_not_kept(key):
    exporting = {}
    kept_off.note(exporting, key, False)
    assert exporting == {}


def test_a_project_of_another_version_is_read():
    assert not kept_off.is_kept_off({kept_off.KEPT_OFF: None}, CRS)
