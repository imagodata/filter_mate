# -*- coding: utf-8 -*-
"""The widgets of a raster in a custom panel (``raster_controls``), on real Qt widgets."""
import importlib
import os
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit
BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore, QtGui = (importlib.import_module(BINDING + "." + name) for name in ("QtCore", "QtGui"))
Qt = QtCore.Qt
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_raster_controls_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for suffix in ("", ".core", ".core.modules", ".adapters", ".adapters.qgis", ".filtermate_core",
                       ".filtermate_core.domain", ".ui", ".ui.widgets", ".ui.styles", ".ui.widgets.coverage_panels"):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(_ROOT)]
            sys.modules[package.__name__] = package
        for later in ("adapters.qgis.point_cloud_classes", "ui.styles.mockup_design", "ui.widgets.raster_controls"):
            importlib.import_module(f"{_PKG}.{later}")  # imported when they are first needed, with the real Qt here
        return (app, importlib.import_module(f"{_PKG}.ui.widgets.row_controls"),
                importlib.import_module(f"{_PKG}.ui.widgets.raster_controls"),
                importlib.import_module(f"{_PKG}.core.modules.widget_types"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, controls, raster_controls, widget_types = _load()
ROLE = int(Qt.ItemDataRole.UserRole)
BASE = dict(id="m1.w1", layer_id="r", layer_name="Occupation", field="@1", title="Classes")


def shown(row):
    control = controls.build(row)
    control.resize(300, 300)
    control.show()
    _APP.processEvents()
    return control


def surfaces(**changed):
    return shown(dict(widget_types.make_values(
        dict(BASE, kind="values"), values=[5, 1, 2], coding="pixels", labels={"1": "Bâti", "2": "Route", "5": ""}),
        **changed))


def ranged(field="@1"):
    return shown(widget_types.make_range(dict(BASE, kind="range", field=field), minimum=0.0, maximum=18.0, integer=False))


def said(control, role):
    return [control.values.item(row).data(role) for row in range(control.values.count())]


def test_the_classes_of_a_raster_have_the_names_of_its_legend():
    control = surfaces()
    assert isinstance(control, raster_controls.SurfacesControl)
    assert said(control, ROLE) == [1, 2, 5] and said(control, ROLE + 3) == ["Bâti", "Route", "5"]
    assert control.values.item(0).toolTip() == "Bâti (1)"
    control.close()


def test_each_class_says_its_area_and_one_that_is_nowhere_nothing():
    control = surfaces()
    control.set_bars({1: (2000, "500 m²"), 2: (36_000, "9 000 m²"), 5: (0, "0 m²")})
    assert said(control, ROLE + 4) == ["500 m²", "9 000 m²", ""] and control.values.most() == 36_000
    assert "500 m²" in control.values.item(0).toolTip()
    control.set_bars(None)  # read again
    assert said(control, ROLE + 4) == ["", "", ""]
    control.close()


def test_what_is_kept_is_drawn_as_the_classes_of_a_cloud():
    control = surfaces(chosen=[1, 5])
    kept = [control.values.item(row).checkState() == Qt.CheckState.Checked for row in range(3)]
    assert kept == [True, False, True]
    control.close()


def test_a_range_of_pixels_writes_its_ends_and_the_bars_cut():
    control = ranged()
    assert isinstance(control, raster_controls.PixelRangeControl) and not any(end.isVisible() for end in control.ends)
    control.set_bars({"counts": [8, 1, 2], "unknown": [], "outside": 0, "empty": 0, "note": "Bar cut: 2,4 ha"})
    assert [end.text() for end in control.ends] == ["0", "18"] and all(end.isVisible() for end in control.ends)
    assert control.note.text() == "Bar cut: 2,4 ha" and control.note.isVisible()
    assert control.ends[0].x() < control.note.x() < control.ends[1].x()
    control.set_bars(None)
    assert not any(end.isVisible() for end in control.ends) and not control.note.isVisible()
    control.close()


def test_a_range_of_a_field_is_the_one_it_was():
    control = ranged("height")
    assert type(control) is controls.RangeControl
    control.close()


@pytest.mark.parametrize("area, about, words", [(None, False, ""), (55_000.0, False, "5.5 ha"), (55_000.0, True, "≈ 5.5 ha"),
                                                (36.0, False, "36 m²")])
def test_an_area_in_words(area, about, words):
    assert raster_controls.area_words(area, about).replace(",", ".") == words
