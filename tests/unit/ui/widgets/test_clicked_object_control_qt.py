# -*- coding: utf-8 -*-
"""« Clicked object » in a custom panel (``clicked_object_control``), on real Qt widgets."""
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
_PKG = "fm_clicked_object_control_qt_test"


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
        for later in ("ui.styles.mockup_design", "ui.widgets.clicked_object_control"):
            importlib.import_module(f"{_PKG}.{later}")  # imported when they are first needed, with the real Qt here
        return (app, importlib.import_module(f"{_PKG}.ui.widgets.row_controls"),
                importlib.import_module(f"{_PKG}.ui.widgets.clicked_object_control"),
                importlib.import_module(f"{_PKG}.core.modules.clicked_object"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, controls, object_control, clicked_object = _load()
BASE = dict(id="m1.w1", kind="clicked_object", layer_id="o", layer_name="Ortho", field="", title="Clicked object")
ROOF = "Polygon ((0 0, 10 0, 10 8, 0 8, 0 0))"


def shown(**changed):
    control = controls.build(clicked_object.make_clicked_object(dict(BASE), **changed))
    control.resize(300, 140)
    control.show()
    _APP.processEvents()
    return control


def test_before_a_click_the_card_says_how_to_outline_an_object():
    control = shown()
    assert isinstance(control, object_control.ClickedObjectControl)
    assert control.note.isVisible() and "Outline an object" in control.note.text()
    assert not control.area.isVisible() and control.picture.image() is None
    assert control.engines.current() == "sam" and control.engines.button("sam").isEnabled()


def test_an_object_shows_its_area_and_its_picture():
    control = shown()
    control.take_row(clicked_object.clicked(dict(control.widget), ROOF, 1234.0, [3, 4]))
    image = QtGui.QImage(192, 192, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QtGui.QColor("#4a7"))
    control.set_picture(image)
    _APP.processEvents()
    assert control.area.isVisible() and control.area.text().replace("\u202f", " ").replace(",", " ") in (
        "1 234 m²", "1234 m²")
    assert not control.note.isVisible() and control.picture.image() is image
    grabbed = control.picture.grab().toImage()
    assert QtGui.QColor(grabbed.pixel(48, 48)).name() == "#44aa77"
    control.take_row(dict(control.widget, engine="colour"))  # the same object: its picture stays
    assert control.picture.image() is image
    control.take_row(clicked_object.clicked(dict(control.widget), "Polygon ((0 1, 10 1, 10 8, 0 8, 0 1))", 900.0,
                                            [3, 5]))
    assert control.picture.image() is None and control.area.isVisible()  # another one: not the picture of before
    control.take_row(dict(control.widget, object_wkt="", object_area=None, object_at=None))
    assert control.picture.image() is None and control.note.isVisible()


def test_the_engine_chosen_is_kept_and_sam_greyed_when_it_cannot_run():
    control, said = shown(), []
    control.changed.connect(said.append)
    control.engines.button("colour").click()
    assert said and said[-1]["engine"] == "colour" and control.engines.current() == "colour"
    control.engines.button("sam").click()
    assert said[-1]["engine"] == "sam"
    control.set_engines(False)
    sam = control.engines.button("sam")
    assert not sam.isEnabled() and "not installed" in sam.toolTip() and control.engines.current() == "colour"
    count = len(said)
    control._choose("sam")  # a greyed SAM is not chosen
    assert len(said) == count and control.engines.current() == "colour"
    control.set_engines(True)
    assert control.engines.button("sam").isEnabled() and control.engines.current() == "sam"
