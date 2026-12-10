# -*- coding: utf-8 -*-
"""H15 (audit of 2026-12-08): the Undo button of the action bar called itself "Reset" for a screen reader.

``_name_icon_button`` keeps the tooltip of the .ui as the accessible name when there is one, and only the Undo
button had one ("Reset", a leftover); without it, the button takes its label, "Undo the last filter", as Redo does.
"""
import pathlib
import xml.etree.ElementTree as ET

import pytest

pytestmark = pytest.mark.unit

_UI = pathlib.Path(__file__).resolve().parents[3] / "filter_mate_dockwidget_base.ui"


def _texts(name):
    widget = next(w for w in ET.parse(_UI).iter("widget") if w.get("name") == name)
    return {prop.get("name"): (prop.findtext("string") or "") for prop in widget.findall("property")
            if prop.get("name") in ("toolTip", "statusTip", "whatsThis", "accessibleName")}


@pytest.mark.parametrize("name", ["pushButton_action_undo_filter", "pushButton_action_redo_filter"])
def test_undo_and_redo_carry_no_text_of_another_action(name):
    assert not any(_texts(name).values()), _texts(name)
