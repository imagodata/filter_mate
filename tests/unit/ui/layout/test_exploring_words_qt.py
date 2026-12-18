# -*- coding: utf-8 -*-
"""The words of EXPLORING (« One », « Several », « Expression ») moved by the layout editor to order the groups, on real
Qt widgets. The same on the complete dock: tests/qgis_headless/check_native_duo.py."""
import importlib
import os
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit
BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore, QtGui, QtTest = (importlib.import_module(BINDING + "." + name) for name in ("QtCore", "QtGui", "QtTest"))
Qt = QtCore.Qt
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_exploring_words_qt_test"
ORDER = ("mGroupBox_exploring_single_selection", "mGroupBox_exploring_multiple_selection",
         "mGroupBox_exploring_custom_selection")
ALT = Qt.KeyboardModifier.AltModifier


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for suffix in ("", ".core", ".core.domain", ".ui", ".ui.widgets", ".ui.layout", ".ui.controllers"):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(_ROOT)]
            sys.modules[package.__name__] = package
        return (app, importlib.import_module(_PKG + ".ui.widgets.segments"),
                importlib.import_module(_PKG + ".ui.layout.exploring_layout"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, segments, exploring_layout = _load()


class _Editor(QtCore.QObject):
    """What the drag asks of the layout editor, the order kept here."""

    def __init__(self, page):
        super().__init__(page)
        self.line = segments.Segments([(name, word, "") for name, word in zip(ORDER, ("One", "Several", "Expression"))],
                                      page)
        page.layout().addWidget(self.line)
        self.dock = types.SimpleNamespace(
            _fm_sections=types.SimpleNamespace(_pages={"exploring": page}),
            _fm_native=types.SimpleNamespace(cards=True, words=self._words))
        self.moves = []

    def _words(self, kind):
        return {self.line.button(name): name for name in self.line.keys()} if kind == "vector" else {}

    def is_editing(self, host):
        return host == "exploring"

    def _busy(self):
        return False

    def exploring_kind(self):
        return "vector"

    def exploring_group_layout(self, kind):
        return None

    def move_exploring_item(self, category, kind, name, before, visible):
        self.moves.append((category, kind, name, before))
        order = [item for item in visible if item != name]
        order.insert(order.index(before) if before in order else len(order), name)
        self.line.set_order(order)
        return True


@pytest.fixture(params=["left to right", "right to left"])
def edited(request):
    page = QtWidgets.QWidget()
    page.setLayoutDirection(Qt.LayoutDirection.RightToLeft if request.param == "right to left"
                            else Qt.LayoutDirection.LeftToRight)
    QtWidgets.QVBoxLayout(page)
    page.resize(400, 120)
    editor = _Editor(page)
    drag = exploring_layout.ExploringDrag(editor)
    page.show()
    _APP.processEvents()
    drag.frozen_widgets(QtWidgets.QWidget(page), QtWidgets.QWidget(page))
    yield types.SimpleNamespace(page=page, editor=editor, drag=drag, mirrored=request.param == "right to left")
    drag.clear_handles()
    page.deleteLater()


def test_the_arrows_move_a_word_the_way_they_point(edited):
    line = edited.editor.line
    first = line.button(ORDER[0])
    onwards, back = ((Qt.Key.Key_Left, Qt.Key.Key_Right) if edited.mirrored else (Qt.Key.Key_Right, Qt.Key.Key_Left))
    start = first.x()
    QtTest.QTest.keyClick(first, back, ALT)
    assert line.keys() == list(ORDER)  # already the first one
    QtTest.QTest.keyClick(first, onwards, ALT)
    _APP.processEvents()
    assert line.keys() == [ORDER[1], ORDER[0], ORDER[2]]
    assert (first.x() < start) if edited.mirrored else (first.x() > start)
    QtTest.QTest.keyClick(first, Qt.Key.Key_Up, ALT)  # as a button of the margin
    assert line.keys() == list(ORDER)


def test_a_word_is_dropped_before_the_one_it_is_over(edited):
    line, drag = edited.editor.line, edited.drag
    last = line.button(ORDER[2])
    middle = last.mapTo(edited.page, last.rect().center())
    side = 1 if edited.mirrored else -1  # where the word before it is
    drag._moving = "groups", "vector", ORDER[0]
    drag._point = middle + QtCore.QPoint(6 * side, 0)
    assert drag._indicate() == (ORDER[2], list(ORDER))
    edge = last.mapTo(edited.page, QtCore.QPoint(last.width() if edited.mirrored else 0, 0)).x()
    assert abs(drag._line.geometry().center().x() - edge) <= 2 and drag._line.height() == last.height()
    drag._point = middle - QtCore.QPoint(6 * side, 0)
    assert drag._indicate() == (None, list(ORDER))  # after the last one
    drag._moving = None


def test_a_click_on_a_word_chooses_nothing(edited):
    line, chosen = edited.editor.line, []
    line.chosen.connect(chosen.append)
    QtTest.QTest.mouseClick(line.button(ORDER[1]), Qt.MouseButton.LeftButton)
    assert chosen == [] and edited.editor.moves == []
    edited.drag.clear_handles()
    QtTest.QTest.mouseClick(line.button(ORDER[1]), Qt.MouseButton.LeftButton)
    assert chosen == [ORDER[1]]
