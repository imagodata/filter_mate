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
        for later in ("adapters.qgis.point_cloud_classes", "ui.styles.mockup_design", "ui.widgets.raster_controls",
                      "ui.widgets.zone_values_control"):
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


# --- the values of the zone ---------------------------------------------------------------------------------------

zone_control = importlib.import_module(_PKG + ".ui.widgets.zone_values_control")
zone_values = importlib.import_module(_PKG + ".core.modules.zone_values")
Figures = zone_values.Figures


def zoned(**changed):
    return shown(zone_values.make_zone_values(dict(BASE, kind="zone_values"), **changed))


def read(**changed):
    """9 232 pixels of a canopy between 3 and 8 m, in a zone."""
    return dict({"value": Figures(3.0, 4.0, 8.0, 9232, 0.5), "slope": Figures(0.0, 1.5, 63.2, 9232), "zone": True,
                 "unit": "m", "area": "9 232 m²", "places": {"value": 1, "slope": 1}}, **changed)


def figures_of(control):
    return [plain(control.figures[end]) for end in ("low", "middle", "high")]


def plain(label):
    return label.text().replace("\u00a0", " ")


def test_the_figures_of_a_zone_say_their_unit():
    control = zoned()
    assert figures_of(control) == ["—", "—", "—"] and control.note.isHidden() and control.area.isHidden()
    control.set_zone(read())
    assert figures_of(control) == ["3.0 m", "4.0 m", "8.0 m"]
    assert control.area.text() == "9 232 m²" and control.share.text() == "" and control.note.isHidden()
    control.set_zone(read(unit="", places={"value": 0, "slope": 1}))
    assert figures_of(control) == ["3", "4", "8"]
    control.close()


def test_the_slope_is_a_segment_the_panel_keeps():
    control, kept = zoned(above=3), []
    control.changed.connect(lambda widget: kept.append(widget["quantity"]))
    control.set_zone(read())
    assert plain(control.share) == "50 % from 3 m up"
    control.segments.chosen.emit("slope")
    assert kept == ["slope"] and figures_of(control) == ["0.0°", "1.5°", "63.2°"]
    assert control.share.text() == ""  # a height is not a slope
    control.segments.chosen.emit("slope")
    assert kept == ["slope"]
    control.close()


def test_it_says_when_nothing_is_drawn_and_when_nothing_is_left():
    control = zoned()
    control.set_zone(read(zone=False))
    assert not control.note.isHidden() and "whole raster" in control.note.text()
    none = Figures(None, None, None, 0)
    control.set_zone(read(value=none, slope=none, area=""))
    assert control.note.text() == "No pixel is left." and figures_of(control) == ["—", "—", "—"]
    control.set_zone(read())
    assert control.note.isHidden()
    control.close()


def test_pixels_whose_slope_is_unknown_are_left_all_the_same():
    control = zoned(quantity="slope")
    control.set_zone(read(slope=Figures(None, None, None, 0)))  # a zone of one pixel, or at the edge of the data
    assert figures_of(control) == ["—", "—", "—"] and control.note.isHidden()
    control.close()


@pytest.mark.parametrize("value, text", [(-0.04, "0.0 m"), (-0.06, "-0.1 m"), (float("nan"), "—"), (None, "—")])
def test_a_figure_is_neither_minus_zero_nor_not_a_number(value, text):
    zone_values_control = importlib.import_module(_PKG + ".ui.widgets.zone_values_control")
    assert zone_values_control.fixed_text(value, 1, "m").replace("\u00a0", " ") == text


def test_the_value_under_the_pointer_is_that_of_the_segment():
    control = zoned()
    control.set_zone(read())
    assert control.pointer.text() == "Move the pointer over the map"
    control.set_under({"value": 3.42, "slope": 12.04})
    assert plain(control.pointer) == "Value 3.4 m"
    control.segments.chosen.emit("slope")
    assert control.pointer.text() == "Slope 12.0°"
    control.set_under({"value": 3.42, "slope": None})  # at the edge of the data
    assert control.pointer.text() == "Move the pointer over the map"
    control.set_under(None)
    assert control.pointer.text() == "Move the pointer over the map"
    assert not control.pointer.grab().isNull()
    control.close()


def test_the_end_of_a_range_says_the_unit_of_the_file():
    control = ranged()
    control.set_bars({"counts": [1, 2], "unknown": [], "outside": 0, "empty": 0, "note": "", "unit": "m"})
    assert [label.text() for label in control.ends] == ["0", "18\u00a0m"]
    control.close()
