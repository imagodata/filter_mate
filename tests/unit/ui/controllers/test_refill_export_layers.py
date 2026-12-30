# -*- coding: utf-8 -*-
"""The layers to export, filled again when layers came or left (ExportingController.refill_export_combobox).

A click in the list is saved when the export starts, not before: the list on screen is what the user chose. 2026-12-30: a
layer added during a filter filled it from what was saved, and the ticks were lost.
"""
import types

import pytest

from .test_refill_layers_to_filter import CHECKED, UNCHECKED, _Item, _PKG, _ROOT, controller_class  # noqa: F401 - fixture

pytestmark = pytest.mark.unit


class _Formats:
    def __init__(self, *names):
        self.names, self.index = names, 0

    def currentText(self):  # noqa: N802 - Qt name
        return self.names[self.index]

    def findText(self, name):  # noqa: N802
        return self.names.index(name) if name in self.names else -1

    def setCurrentIndex(self, index):  # noqa: N802
        self.index = index


@pytest.fixture
def export(controller_class):  # noqa: F811
    """A list of three layers, the first saved as chosen; ``fill`` does what populate_export_combobox does."""
    import importlib.util
    import sys
    name = f"{_PKG}.ui.controllers.exporting_controller"
    spec = importlib.util.spec_from_file_location(name, _ROOT / "ui" / "controllers" / "exporting_controller.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["qgis.PyQt.QtCore"].QTimer = None
    spec.loader.exec_module(module)
    case = types.SimpleNamespace(layers=["roads", "rivers", "zones"], saved=["roads"], items=[], filled=True, said=[])
    model = types.SimpleNamespace(rowCount=lambda: len(case.items), item=lambda row: case.items[row])
    case.formats = _Formats("GPKG", "GeoJSON", "FlatGeobuf")

    def fill():
        if case.filled:
            case.said.append("filled")
            case.items = [_Item({"layer_id": i}, CHECKED if i in case.saved else UNCHECKED) for i in case.layers]
            case.formats.setCurrentIndex(0)
        return case.filled

    controller = module.ExportingController.__new__(module.ExportingController)
    controller.populate_export_combobox = fill
    controller._dockwidget = types.SimpleNamespace(
        widgets={"EXPORTING": {"LAYERS_TO_EXPORT": {"WIDGET": types.SimpleNamespace(model=lambda: model)},
                               "DATATYPE_TO_EXPORT": {"WIDGET": case.formats}}},
        manageSignal=lambda path, action, *signal: case.said.append((path[1], action, *signal)))
    fill()
    case.said.clear()
    case.refill = controller.refill_export_combobox
    case.ticked = lambda: [item.data(None)["layer_id"] for item in case.items if item.checkState() == CHECKED]
    return case


def test_the_layers_ticked_on_screen_stay_ticked(export):
    export.items[0].setCheckState(UNCHECKED)
    export.items[2].setCheckState(CHECKED)
    export.layers = ["roads", "zones", "added"]  # one left, one came
    assert export.refill() and export.ticked() == ["zones"]


def test_a_layer_that_comes_back_is_as_saved(export):
    export.layers = ["rivers"]
    export.refill()
    export.layers = ["roads", "rivers"]
    export.refill()
    assert export.ticked() == ["roads"]


def test_the_format_shown_stays(export):
    export.formats.setCurrentIndex(2)
    export.refill()
    assert export.formats.currentText() == "FlatGeobuf"


@pytest.mark.parametrize("filled", [True, False])
def test_nothing_is_said_while_the_list_is_filled_and_the_lists_are_heard_after(export, filled):
    export.filled = filled
    assert export.refill() is filled
    assert export.said == ([("LAYERS_TO_EXPORT", "disconnect"), ("DATATYPE_TO_EXPORT", "disconnect")]
                           + ["filled"] * filled
                           + [("LAYERS_TO_EXPORT", "connect", "checkedItemsChanged"),
                              ("DATATYPE_TO_EXPORT", "connect", "currentTextChanged")])
