# -*- coding: utf-8 -*-
"""The groups of EXPLORING keep nothing in the settings of QGIS (Simon, 21/12/2026).

QgsCollapsibleGroupBox reads the state it saved the first time it is shown. Several and Expression are first shown by
the click that chooses them: the state of an earlier session folded them at once. The whole path is held by
tests/qgis_headless/check_exploring_group_opens.py.
"""
import pathlib
import xml.etree.ElementTree as ET

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("kind", ["single", "multiple", "custom"])
def test_the_state_of_a_group_is_not_saved(kind):
    name = f"mGroupBox_exploring_{kind}_selection"
    group = next(w for w in ET.parse(_ROOT / "filter_mate_dockwidget_base.ui").iter("widget") if w.get("name") == name)
    saved = {prop.get("name"): prop.findtext("bool") for prop in group.findall("property")
             if prop.get("name") in ("saveCollapsedState", "saveCheckedState")}
    assert saved == {"saveCollapsedState": "false", "saveCheckedState": "false"}  # QGIS saves when it is not said


def test_the_dock_does_not_turn_it_on_again():
    source = (_ROOT / "filter_mate_dockwidget.py").read_text(encoding="utf-8")
    assert "setSaveCollapsedState(True)" not in source and "setSaveCheckedState(True)" not in source
