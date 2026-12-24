# -*- coding: utf-8 -*-
"""The lines of EXPORTING a project starts with (core/domain/export_lines.py)."""
import importlib.util
import pathlib

import pytest

pytestmark = pytest.mark.unit
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_SPEC = importlib.util.spec_from_file_location("fm_export_lines_alone_test", _ROOT / "core" / "domain" / "export_lines.py")
export_lines = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(export_lines)


def test_the_option_of_a_line():
    assert export_lines.value_of("HAS_ZIP_TO_EXPORT") == "ZIP_TO_EXPORT"
    assert export_lines.value_of(export_lines.FORMAT) == "DATATYPE_TO_EXPORT"


def test_a_project_never_seen_has_nothing_of_the_one_before():
    before = {"HAS_STYLES_TO_EXPORT": True, "STYLES_TO_EXPORT": "SLD", "HAS_OUTPUT_FOLDER_TO_EXPORT": True,
              "OUTPUT_FOLDER_TO_EXPORT": "/other/project", "LAYERS_TO_EXPORT": ["a"], "HAS_LAYERS_TO_EXPORT": True,
              "HAS_ZIP_TO_EXPORT": True, "ZIP_TO_EXPORT": "/other/a.zip", "BATCH_ZIP": True, "MIN_COVERAGE": 25.0}
    kept = dict(before)
    fresh = export_lines.none_ticked(before)
    assert not any(value for key, value in fresh.items() if key.startswith(("HAS_", "BATCH_")))
    assert (fresh["LAYERS_TO_EXPORT"], fresh["OUTPUT_FOLDER_TO_EXPORT"], fresh["ZIP_TO_EXPORT"]) == ([], "", "")
    assert fresh["STYLES_TO_EXPORT"] == "SLD" and fresh["MIN_COVERAGE"] == 25.0
    assert before == kept  # the options of the project before are not written over
