# -*- coding: utf-8 -*-
"""2026-12-29: the list of layers made while QGIS announces a removal, on the signals of the real Qt.

``Model`` does what QgsMapLayerModel does: it reads the project when it is made, connects itself to the removal, and reads
every row to find the one that goes. A deleted layer read there is the end of QGIS.
"""
import importlib
import importlib.util
import os
import sys
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING") or "PyQt5"
QtCore = pytest.importorskip(BINDING + ".QtCore")
QtWidgets = importlib.import_module(BINDING + ".QtWidgets")
SOURCE = Path(__file__).resolve().parents[4] / "ui" / "widgets" / "project_layer_combo.py"


class Layer:
    def __init__(self, layer_id):
        self._id, self.deleted = layer_id, False

    def id(self):
        assert not self.deleted, f"{self._id} is read after its deletion"
        return self._id


class Project(QtCore.QObject):
    layersWillBeRemoved = QtCore.pyqtSignal("QStringList")  # noqa: N815 - QGIS name
    layerWillBeRemoved = QtCore.pyqtSignal(str)  # noqa: N815 - QGIS name

    def __init__(self, *layer_ids):
        super().__init__()
        self.layers = {layer_id: Layer(layer_id) for layer_id in layer_ids}

    def remove(self, *layer_ids):
        self.layersWillBeRemoved.emit(list(layer_ids))
        for layer_id in layer_ids:
            self.layerWillBeRemoved.emit(layer_id)
            self.layers.pop(layer_id).deleted = True


class Model(QtCore.QObject):
    def __init__(self, project, parent):
        super().__init__(parent)
        self.rows, self.asked = list(project.layers.values()), []
        project.layersWillBeRemoved.connect(self.removeLayers)

    @QtCore.pyqtSlot("QStringList")
    def removeLayers(self, layer_ids):  # noqa: N802 - QGIS name
        self.asked.append(list(layer_ids))
        for layer_id in layer_ids:
            row = next((row for row, layer in enumerate(self.rows) if layer.id() == layer_id), None)
            if row is not None:
                del self.rows[row]


@pytest.fixture
def world(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    project = Project("a", "b", "c", "d")

    class Combo(QtWidgets.QComboBox):  # QgsMapLayerComboBox
        def __init__(self, parent=None):
            super().__init__(parent)
            self.source = Model(project, self)

        def model(self):  # a bare QSortFilterProxyModel for Python, whatever QGIS made
            return types.SimpleNamespace(sourceModel=lambda: self.source)

    core, gui = types.ModuleType("qgis.core"), types.ModuleType("qgis.gui")
    core.QgsProject, gui.QgsMapLayerComboBox = types.SimpleNamespace(instance=lambda: project), Combo
    for name, module in (("qgis.core", core), ("qgis.gui", gui), ("qgis.PyQt", types.ModuleType("qgis.PyQt")),
                         ("qgis.PyQt.QtCore", QtCore)):
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location("fm_project_layer_combo_under_test", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    made = []

    def make(kind):
        """The combo is made within the announcement of the next removal, as the panel of the next layer shown."""
        project.layersWillBeRemoved.connect(lambda _ids: made or made.append(kind()))
        return made

    return types.SimpleNamespace(app=app, project=project, qgis=Combo, combo=module.ProjectLayerCombo, make=make)


def _rows(combo):
    return [layer.id() for layer in combo.source.rows]


def test_the_combo_of_qgis_keeps_the_layer_that_leaves(world):
    """The reason of the class: when this one fails, QGIS has changed what is written here of it."""
    made = world.make(world.qgis)
    world.project.remove("a")
    assert len(made[0].source.rows) == 4
    assert made[0].source.rows[0].deleted  # read at the next removal


def test_the_layers_leaving_while_it_is_made_leave_its_list(world):
    made = world.make(world.combo)
    world.project.remove("a", "b")
    assert _rows(made[0]) == ["c", "d"]
    world.project.remove("d")
    assert _rows(made[0]) == ["c"]


def test_a_combo_made_before_follows_every_removal(world):
    combo = world.combo()
    world.project.remove("b")
    world.project.remove("a", "c")
    assert _rows(combo) == ["d"]


def test_nothing_is_asked_of_a_combo_that_is_gone(world):
    combo = world.combo()
    asked = combo.source.asked
    combo.deleteLater()
    delete = getattr(QtCore.QEvent, "Type", QtCore.QEvent).DeferredDelete
    QtCore.QCoreApplication.sendPostedEvents(combo, getattr(delete, "value", delete) if BINDING == "PyQt6" else delete)
    world.project.remove("a")
    assert asked == []
