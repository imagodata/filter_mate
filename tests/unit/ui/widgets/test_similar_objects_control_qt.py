# -*- coding: utf-8 -*-
"""« Similar objects » in a custom panel (``similar_objects_control``), on real Qt widgets."""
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
_PKG = "fm_similar_objects_control_qt_test"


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
        for later in ("ui.styles.mockup_design", "ui.widgets.similar_objects_control"):
            importlib.import_module(f"{_PKG}.{later}")  # imported when they are first needed, with the real Qt here
        return (app, importlib.import_module(f"{_PKG}.ui.widgets.row_controls"),
                importlib.import_module(f"{_PKG}.ui.widgets.similar_objects_control"),
                importlib.import_module(f"{_PKG}.core.modules.similar_objects"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, controls, alike_control, similar = _load()
BASE = dict(id="m1.w2", kind="objects_alike", layer_id="o", layer_name="Ortho", field="", title="Similar objects")
ROOF = "Polygon ((0 0, 10 0, 10 8, 0 8, 0 0))"


def square(x):
    return f"Polygon (({x} 0, {x + 8} 0, {x + 8} 8, {x} 8, {x} 0))"


FOUND = [dict(wkt=square(20), area=64.0, score=0.71), dict(wkt=square(40), area=60.0, score=0.93),
         dict(wkt=square(60), area=70.0, score=0.62)]


def shown(row=None):
    control = controls.build(row or similar.make_similar_objects(dict(BASE)))
    control.resize(320, 300)
    control.show()
    _APP.processEvents()
    return control


def visible(control):
    return [tile for tile in control.tiles if tile.isVisible()]


def test_before_a_search_the_card_says_how_to_start_one():
    control = shown()
    assert isinstance(control, alike_control.SimilarObjectsControl)
    assert control.note.isVisible() and "Outline an object" in control.note.text()
    assert not visible(control) and not control.counts.isVisible()
    assert control.likeness.value() == 68 and control.least.text().replace(" ", " ") == "≥ 68 %"


def test_a_search_shows_those_as_alike_as_asked_best_first_and_their_pictures():
    control = shown()
    emitted = []
    control.changed.connect(emitted.append)
    control.take_row(similar.searched(dict(control.widget), ROOF, FOUND))
    _APP.processEvents()
    assert len(visible(control)) == 2 and all(tile.isChecked() for tile in visible(control))
    assert "93" in control.tiles[0].toolTip() and control.counts.text() == "Kept: 2, rejected: 0"
    assert not control.note.isVisible() and emitted == []  # a search is shown, it is no choice
    image = QtGui.QImage(144, 144, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QtGui.QColor("#4a7"))
    control.set_pictures({similar.print_of(square(40)): image, similar.print_of(square(20)): None})
    assert control.tiles[0].image() is image and control.tiles[1].image() is None


def test_a_click_rejects_an_object_and_the_slider_shows_the_less_alike():
    control = shown(similar.searched(similar.make_similar_objects(dict(BASE)), ROOF, FOUND))
    emitted = []
    control.changed.connect(emitted.append)
    control.tiles[1].click()
    assert emitted[-1]["rejected"] == [similar.print_of(square(20))] and not control.tiles[1].isChecked()
    assert control.counts.text() == "Kept: 1, rejected: 1"
    control.likeness.setValue(61)  # comes back on a step
    assert control.likeness.value() == 60 and control.widget["likeness"] == 60 and len(visible(control)) == 3
    assert control.flush() and emitted[-1]["likeness"] == 60
    control.likeness.setValue(92)
    assert len(visible(control)) == 1 and control.counts.text() == "Kept: 1, rejected: 0"  # 93 % alike
    control.take_row(similar.searched(dict(control.widget), ROOF, FOUND[:1]))
    assert not visible(control) and "lower the likeness" in control.note.text()


def test_the_colour_scores_nothing_the_slider_is_greyed_and_all_is_shown():
    found = [dict(wkt=square(20), area=64.0), dict(wkt=square(40), area=60.0)]
    control = shown(similar.with_likeness(similar.searched(similar.make_similar_objects(dict(BASE)), ROOF, found), 92))
    assert not control.likeness.isEnabled() and control.likeness.toolTip() and len(visible(control)) == 2


def test_a_search_that_found_none_says_so_and_another_search_lets_the_old_pictures_go():
    control = shown(similar.searched(similar.make_similar_objects(dict(BASE)), ROOF, FOUND))
    image = QtGui.QImage(144, 144, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    control.set_pictures({similar.print_of(square(40)): image})
    control.take_row(similar.searched(dict(control.widget), ROOF, []))
    assert "No object like it" in control.note.text() and not visible(control)
    control.take_row(similar.searched(dict(control.widget), ROOF, FOUND))
    assert control.tiles[0].image() is None  # not kept for an object found again after another search


def test_keep_nearby_is_greyed_without_a_layer_of_features_and_chooses_a_distance_with_one():
    control = shown(similar.searched(similar.make_similar_objects(dict(BASE)), ROOF, FOUND))
    emitted = []
    control.changed.connect(emitted.append)
    assert not control.near_box.isEnabled() and control.near_box.text() == "Keep nearby"
    assert "layer of features" in control.near_box.toolTip() and not control.near.isVisible()
    control.set_near_layers(["Bâtiments"])
    assert control.near_box.isEnabled() and control.near_box.text() == "Keep nearby: Bâtiments"
    control.near_box.click()
    assert emitted[-1]["near"] == 25 and control.near.isVisible() and control.near.current() == "25"
    assert control.near_box.text() == "Keep within 25 m: Bâtiments"
    control.near.button("50").click()
    assert emitted[-1]["near"] == 50 and control.near_box.text() == "Keep within 50 m: Bâtiments"
    control.set_near_layers([])  # the layer left the duo: what is ticked can still be unticked
    assert control.near_box.isEnabled()
    control.near_box.click()
    assert emitted[-1]["near"] == 0 and not control.near.isVisible() and not control.near_box.isEnabled()
