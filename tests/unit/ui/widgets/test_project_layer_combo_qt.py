# -*- coding: utf-8 -*-
"""2026-12-29: the list of layers made while QGIS removes one, on the signals and the models of the real Qt.

QGIS is not played here (check_panel_built_during_removal.py does it): ``Model`` is written after QgsMapLayerModel of QGIS
3.22 to 4.5. It reads the project when it is made, connects itself to the announcement of a removal, and finds the row that
goes with ``match()`` and its options by default: the first id that begins with the one given, whatever the case. Every row
is read on the way, and a deleted layer read there is the end of QGIS: ``project.read_dead`` notes it.

2026-12-30: the layers left out of the list. ``Combo`` keeps them by their addresses, as QgsMapLayerProxyModel does, and
the first layer added to ``Project`` after a removal takes the address of the last one deleted.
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
LAYER_ID_ROLE = 0x0100 + 1  # Qt.UserRole + 1


class Layer:
    def __init__(self, layer_id, project, address=None):
        self._id, self._project, self.deleted = layer_id, project, False
        self.address = id(self) if address is None else address

    def id(self):
        if self.deleted:
            self._project.read_dead.append(self._id)
        return self._id


class Project(QtCore.QObject):
    layersWillBeRemoved = QtCore.pyqtSignal("QStringList")  # noqa: N815 - QGIS name
    layerWillBeRemoved = QtCore.pyqtSignal([str], [Layer])  # noqa: N815 - QGIS name
    layerWasAdded = QtCore.pyqtSignal(Layer)  # noqa: N815 - QGIS name
    layersAdded = QtCore.pyqtSignal(list)  # noqa: N815 - QGIS name

    def __init__(self, *layer_ids):
        super().__init__()
        self.layers, self.read_dead, self.freed = {}, [], None
        self.fill(*layer_ids)

    def mapLayers(self):  # noqa: N802 - QGIS name
        return dict(self.layers)

    def add(self, *layer_ids):
        """The signals of QgsMapLayerStore::addMapLayers, in their order."""
        for layer_id in layer_ids:
            layer = self.layers[layer_id] = Layer(layer_id, self, self.freed)
            self.freed = None
            self.layerWasAdded.emit(layer)
        self.layersAdded.emit([self.layers[layer_id] for layer_id in layer_ids])

    def fill(self, *layer_ids):
        self.layers = {layer_id: Layer(layer_id, self) for layer_id in layer_ids}

    def remove(self, *layer_ids):
        """The signals of QgsMapLayerStore::removeMapLayers, in their order."""
        self.layersWillBeRemoved.emit(list(layer_ids))
        for layer_id in layer_ids:
            self.layerWillBeRemoved[str].emit(layer_id)
            self.layerWillBeRemoved[Layer].emit(self.layers[layer_id])
            gone = self.layers.pop(layer_id)
            gone.deleted, self.freed = True, gone.address


class Model(QtCore.QAbstractListModel):
    def __init__(self, project, parent):
        super().__init__(parent)
        self.rows, self.asked = list(project.layers.values()), []
        project.layersWillBeRemoved.connect(self.removeLayers)
        project.layersAdded.connect(self.addLayers)

    def addLayers(self, layers):  # noqa: N802 - QGIS name
        self.beginInsertRows(QtCore.QModelIndex(), len(self.rows), len(self.rows) + len(layers) - 1)
        self.rows += layers
        self.endInsertRows()

    def rowCount(self, _parent=None):  # noqa: N802 - Qt name
        return len(self.rows)

    def data(self, index, role=0):
        return self.rows[index.row()].id() if role == LAYER_ID_ROLE else None

    def removeRows(self, row, count, parent=QtCore.QModelIndex()):  # noqa: N802 - QGIS: the rows asked, no search
        self.asked.append((row, count))
        self.beginRemoveRows(parent, row, row + count - 1)
        del self.rows[row:row + count]
        self.endRemoveRows()
        return True

    @QtCore.pyqtSlot("QStringList")
    def removeLayers(self, layer_ids):  # noqa: N802 - QGIS name
        self.asked.append(list(layer_ids))
        for layer_id in layer_ids:
            for index in self.match(self.index(0, 0), LAYER_ID_ROLE, layer_id, 1):
                self.beginRemoveRows(QtCore.QModelIndex(), index.row(), index.row())
                del self.rows[index.row()]
                self.endRemoveRows()


@pytest.fixture
def world(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    project = Project("a", "b", "c", "d")

    class Combo(QtWidgets.QComboBox):  # QgsMapLayerComboBox
        def __init__(self, parent=None):
            super().__init__(parent)
            self.source, self.excepted, self.seen = Model(project, self), [], set()
            self.source.rowsInserted.connect(lambda *_rows: self.seen.update(self.offered()))

        def setExceptedLayerList(self, layers):  # noqa: N802 - QGIS name
            self.excepted = [layer.address for layer in layers]

        def exceptedLayerList(self):  # noqa: N802 - QGIS name
            raise AssertionError("QGIS makes Python objects of layers that may be deleted")

        def offered(self):
            return [layer.id() for layer in self.source.rows if layer.address not in self.excepted]

        def model(self):  # a bare QSortFilterProxyModel for Python, whatever QGIS made
            return types.SimpleNamespace(sourceModel=lambda: self.source)

    core, gui = types.ModuleType("qgis.core"), types.ModuleType("qgis.gui")
    core.QgsProject, gui.QgsMapLayerComboBox = types.SimpleNamespace(instance=lambda: project), Combo
    core.QgsMapLayer, core.QgsMapLayerModel = Layer, types.SimpleNamespace(LayerIdRole=LAYER_ID_ROLE)
    for name, module in (("qgis.core", core), ("qgis.gui", gui), ("qgis.PyQt", types.ModuleType("qgis.PyQt")),
                         ("qgis.PyQt.QtCore", QtCore)):
        monkeypatch.setitem(sys.modules, name, module)
    spec = importlib.util.spec_from_file_location("fm_project_layer_combo_under_test", SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    made = []

    def make(kind, signal=None):
        """The combo is made in a slot of the signals of the next removal, as the panel of the next layer shown."""
        signal = project.layersWillBeRemoved if signal is None else signal
        signal.connect(lambda _said: made or made.append(kind()))
        return made

    return types.SimpleNamespace(app=app, project=project, qgis=Combo, combo=module.ProjectLayerCombo, make=make)


def _rows(combo):
    return [layer.id() for layer in combo.source.rows]


def test_a_plain_combo_keeps_the_layer_that_leaves(world):
    """The defect, as the model above plays it: without it the tests below would hold nothing."""
    made = world.make(world.qgis)
    world.project.remove("a")
    assert [layer.deleted for layer in made[0].source.rows] == [True, False, False, False]
    world.project.remove("d")
    assert world.project.read_dead == ["a"]


def test_the_layers_leaving_while_it_is_made_leave_its_list(world):
    made = world.make(world.combo)
    world.project.remove("a", "b")
    assert _rows(made[0]) == ["c", "d"]
    world.project.remove("d")
    assert _rows(made[0]) == ["c"] and not world.project.read_dead


def test_a_list_made_once_the_layer_itself_is_said_to_leave(world):
    """2026-12-30: another extension follows ``layerWillBeRemoved(str)``, and turns the dock to another layer there."""
    made = world.make(world.combo, world.project.layerWillBeRemoved[str])
    world.project.remove("a", "b")
    assert _rows(made[0]) == ["c", "d"]
    world.project.remove("d")
    assert _rows(made[0]) == ["c"] and not world.project.read_dead


def test_a_combo_made_before_follows_every_removal(world):
    combo = world.combo()
    world.project.remove("b")
    world.project.remove("a", "c")
    assert _rows(combo) == ["d"]


@pytest.mark.parametrize("ids, left", [
    (("dtm", "dtm_2019", "other"), ["dtm_2019", "other"]),
    (("dtm_2019", "dtm", "other"), ["other"]),  # QGIS itself takes « dtm_2019 » out; « dtm » does not stay behind it
    (("DTM_2019", "DTM_2020", "DTM_2021", "dtm", "other"), ["DTM_2020", "DTM_2021", "other"]),  # nor behind three
])
def test_a_layer_whose_id_begins_with_the_one_that_left_is_not_asked_out(world, ids, left):
    """2026-12-30: QGIS takes « dtm » out first; asked again, it took « dtm_2019 », which is still in the project."""
    world.project.fill(*ids)
    combo = world.combo()
    world.project.remove("dtm")
    assert _rows(combo) == left and not world.project.read_dead
    world.project.remove("other")  # QGIS reads every row before the one it takes out
    assert not world.project.read_dead


@pytest.mark.parametrize("ids, left", [
    (("dtm", "dtm_2019", "other"), ["dtm_2019", "other"]),  # the order of the ids, the one of a list just made
    # « DTM_2019 » is the one QGIS would take out, asked by the id: the row of « dtm » is taken out by its place
    (("DTM_2019", "dtm", "other"), ["DTM_2019", "other"]),
    (("DTM", "dtm", "other"), ["DTM", "other"]),  # two ids that differ by their case only
    # the place of the row in the list, not its rank among the rows found
    (("a", "DTM_2019", "dtm", "other"), ["a", "DTM_2019", "other"]),
])
def test_no_layer_of_the_project_is_lost_for_the_one_that_leaves(world, ids, left):
    world.project.fill(*ids)
    made = world.make(world.combo)
    world.project.remove("dtm")
    assert _rows(made[0]) == left and not world.project.read_dead


def test_nothing_is_asked_of_a_combo_that_is_gone(world):
    combo = world.combo()
    asked = combo.source.asked
    combo.deleteLater()
    delete = getattr(QtCore.QEvent, "Type", QtCore.QEvent).DeferredDelete
    QtCore.QCoreApplication.sendPostedEvents(combo, getattr(delete, "value", delete) if BINDING == "PyQt6" else delete)
    world.project.remove("a")
    assert asked == []


def _tiles(layer):
    return layer.id().startswith("tiles")


def test_the_layers_left_out_are_never_offered(world):
    world.project.fill("dtm", "tiles", "tiles_2", "other")
    combo = world.combo()
    combo.leave_out(_tiles)
    assert combo.offered() == ["dtm", "other"]
    world.project.add("tiles_3", "dtm_2")  # added later: not listed for a moment either
    assert combo.offered() == ["dtm", "other", "dtm_2"] and combo.seen == {"dtm", "other", "dtm_2"}
    world.project.remove("dtm")
    assert combo.offered() == ["other", "dtm_2"]


def test_a_new_layer_is_not_taken_for_one_left_out_that_is_gone(world):
    """2026-12-30: QGIS keeps the layers left out by their addresses, and a new layer takes the one of a layer deleted."""
    world.project.fill("tiles", "tiles_2", "other")
    combo = world.combo()
    combo.leave_out(_tiles)
    address = world.project.layers["tiles_2"].address
    world.project.remove("tiles", "tiles_2")
    world.project.add("dtm")
    assert world.project.layers["dtm"].address == address
    assert combo.offered() == ["other", "dtm"] and combo.excepted == [] and not world.project.read_dead


def test_the_layers_left_out_stay_so_when_one_of_them_goes(world):
    world.project.fill("tiles", "tiles_2", "other")
    combo = world.combo()
    combo.leave_out(_tiles)
    world.project.remove("tiles")
    assert combo.offered() == ["other"] and combo.excepted == [world.project.layers["tiles_2"].address]


def test_a_layer_left_out_that_leaves_while_the_list_is_made(world):
    world.project.fill("tiles", "other")

    def kind():
        combo = world.combo()
        combo.leave_out(_tiles)
        return combo
    made = world.make(kind)
    world.project.remove("tiles")
    world.project.add("dtm")
    assert made[0].offered() == ["other", "dtm"] and not world.project.read_dead


def test_one_left_out_that_came_later_and_goes(world):
    """The ids kept are those of the last list told: a mutation that kept the first ones passed every other test."""
    world.project.fill("tiles", "other")
    combo = world.combo()
    combo.leave_out(_tiles)
    world.project.add("tiles_late")
    address = world.project.layers["tiles_late"].address
    world.project.remove("tiles_late")
    world.project.add("dtm")
    assert world.project.layers["dtm"].address == address
    assert combo.offered() == ["other", "dtm"]


def test_one_left_out_goes_from_the_list_whatever_comes_before_it(world):
    """Two ids in capitals before the one that leaves: QGIS takes a wrong row out, and kept the row of the one it
    deletes. Left out by its address, that row was not read; told the list again without it, QGIS offered it and died."""
    world.project.fill("TILES_A_1", "TILES_A_2", "tiles_a", "other")
    combo = world.combo()
    combo.leave_out(_tiles)
    world.project.remove("tiles_a")
    assert _rows(combo) == ["TILES_A_2", "other"] and combo.offered() == ["TILES_A_2", "other"]
    world.project.add("dtm")  # takes the address of the one gone
    world.project.add("tiles_b")  # and the list goes on following the project
    assert combo.offered() == ["TILES_A_2", "other", "dtm"]
    world.project.remove("other")
    assert combo.offered() == ["TILES_A_2", "dtm"] and world.project.read_dead == []


def test_leaving_out_twice_listens_once_and_only_to_the_layers_to_leave_out(world):
    world.project.fill("tiles", "other")
    combo = world.combo()
    told = []
    combo.setExceptedLayerList = told.append
    combo.leave_out(_tiles)
    combo.leave_out(_tiles)
    del told[:]
    world.project.add("dtm")
    assert told == []
    world.project.add("tiles_2")
    assert len(told) == 1
