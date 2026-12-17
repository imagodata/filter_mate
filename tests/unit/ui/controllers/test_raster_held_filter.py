# -*- coding: utf-8 -*-
"""EXPLORING follows the filter a panel writes on a raster (ui/controllers/raster_held_filter.py), on fakes of Qt."""
import importlib
from pathlib import Path
import sys
import types

import pytest

pytestmark = pytest.mark.unit
_PKG = "fm_raster_held_filter_test"


class Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self):
        for slot in list(self.slots):
            slot()


class Timer:
    def __init__(self, _parent=None):
        self.timeout = Signal()

    def setSingleShot(self, _on):
        pass

    setInterval = setSingleShot

    def start(self):
        self.timeout.emit()

    def stop(self):
        pass


class Raster:
    def __init__(self, text=""):
        self.dataSourceChanged, self.text = Signal(), text

    def id(self):
        return "r"

    def filtered(self, text):
        self.text = text
        self.dataSourceChanged.emit()


class Panel:
    def __init__(self):
        self.held = None

    def selection(self):
        return self.held

    def set_selection(self, selection):
        """As EXPLORING does: no group of classes, an empty range asks nothing."""
        assert selection.mode.value == "range"
        self.held = None if selection.minimum is None and selection.maximum is None else selection


@pytest.fixture
def made(monkeypatch):
    root = Path(__file__).resolve().parents[4]
    for suffix in ("", ".adapters", ".core", ".core.agent", ".core.modules", ".filtermate_core",
                   ".filtermate_core.domain", ".ui", ".ui.controllers"):
        package = types.ModuleType(_PKG + suffix)
        package.__path__ = [str(root.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(root)]
        monkeypatch.setitem(sys.modules, package.__name__, package)
    modules = types.ModuleType(_PKG + ".adapters.modules")
    modules.layer_filter = types.SimpleNamespace(read=lambda layer: layer.text)
    monkeypatch.setitem(sys.modules, modules.__name__, modules)
    qt = types.ModuleType("qgis.PyQt.QtCore")
    qt.QObject, qt.QTimer = type("QObject", (), {"__init__": lambda self, parent=None: None}), Timer
    monkeypatch.setitem(sys.modules, qt.__name__, qt)
    module = importlib.import_module(_PKG + ".ui.controllers.raster_held_filter")
    panel, said = Panel(), []
    yield module.HeldFilter(lambda: panel, said.append), panel, said, module.raster_filter
    for name in [name for name in sys.modules if name.startswith(_PKG)]:
        sys.modules.pop(name, None)


RANGE, CLASSES = '("@1" >= 3) AND ("@1" <= 8)', '"@1" IN (1, 5)'


def test_the_filter_of_a_panel_is_shown_and_followed(made):
    held, panel, said, words = made
    raster = Raster(RANGE)
    held.watch(raster)
    assert words.text(panel.held) == RANGE and said == [raster]
    raster.filtered(RANGE.replace("3", "5"))
    assert words.text(panel.held) == RANGE.replace("3", "5")
    raster.filtered(CLASSES)  # no group shows them: the range goes, the strip says the filter
    assert panel.held is None and len(said) == 3
    raster.filtered(CLASSES)
    held.watch(raster)
    assert len(said) == 3  # nothing new: the histogram is not read again
    raster.filtered("")
    assert panel.held is None and len(said) == 4


def test_numbers_exploring_writes_otherwise_are_the_same_filter(made):
    """A panel writes 3 for a raster of whole numbers, the boxes of EXPLORING give 3.0."""
    held, panel, said, words = made
    raster = Raster('"@1" >= 3')
    held.watch(raster)
    panel.held = words.selection('"@1" >= 3.0')
    raster.dataSourceChanged.emit()
    raster.dataSourceChanged.emit()
    assert len(said) == 1 and panel.held.minimum == 3


def test_another_project_starts_from_nothing(made):
    held, panel, said, words = made
    held.watch(Raster(RANGE))
    panel.held = None
    held.forget()
    held.watch(Raster(RANGE))  # the same id
    assert words.text(panel.held) == RANGE and len(said) == 2


def test_what_the_user_asked_there_stays(made):
    held, panel, said, words = made
    raster = Raster()
    held.watch(raster)
    panel.held = words.selection('"@1" >= 12')
    raster.filtered(RANGE)
    assert words.text(panel.held) == '"@1" >= 12' and not said
    panel.held = None  # taken back by the user: the filter of the raster shows
    raster.filtered(RANGE)
    assert words.text(panel.held) == RANGE
    panel.held = words.selection('"@1" >= 4')  # changed from there: it is theirs
    raster.filtered("")
    assert words.text(panel.held) == '"@1" >= 4'


def test_a_filter_it_cannot_say_changes_nothing(made):
    held, panel, said, words = made
    held.watch(Raster(words.OTHER))
    assert panel.held is None and not said


def test_the_raster_left_is_heard_no_more(made):
    held, panel, _said, _words = made
    raster = Raster()
    held.watch(raster)
    held.leave()
    assert not raster.dataSourceChanged.slots
    raster.filtered(RANGE)
    assert panel.held is None
    held.leave()
