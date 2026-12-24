# -*- coding: utf-8 -*-
"""A check box and a radio button whose text goes to the next line (wrapped_choice.py), on real Qt, offscreen.

« Conserver l'historique des filtres dans le p » was read in a dock of 327 px (audit of 23/12/2026, A5 and B4): Qt
writes the text of a box on one line and cuts it where the widget ends.
"""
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
_PKG = "fm_wrapped_choice_qt_test"
LONG = "Conserver l'historique des filtres dans le projet, pour les retrouver à la prochaine ouverture"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the module loaded keeps the real Qt classes
    try:
        for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        return app, importlib.import_module(f"{_PKG}.ui.widgets.wrapped_choice")
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


APP, wrapped = _load()


def _column(width, *boxes):
    """A column ``width`` wide holding ``boxes``, shown: what a card of the thread or the page « + » gives them."""
    host = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    for box in boxes:
        box.setParent(host)
        layout.addWidget(box)
    layout.addStretch(1)
    host.resize(width, 600)
    host.show()
    APP.processEvents()
    return host


@pytest.mark.parametrize("made", [wrapped.WrappedCheckBox, wrapped.WrappedRadioButton])
def test_a_long_text_takes_more_lines_in_a_narrow_column(made):
    box = made(LONG)
    host = _column(200, box)
    line = box.fontMetrics().height()
    assert box.width() == 200
    assert box.height() >= 3 * line, (box.height(), line)
    host.resize(1600, 600)
    APP.processEvents()
    assert box.height() < 2 * line + 8, (box.height(), line)
    host.close()


@pytest.mark.parametrize("made, plain", [(wrapped.WrappedCheckBox, QtWidgets.QCheckBox),
                                         (wrapped.WrappedRadioButton, QtWidgets.QRadioButton)])
def test_a_short_text_is_as_high_as_qt_makes_it(made, plain):
    box, usual = made("Other"), plain("Other")
    host = _column(300, box, usual)
    assert box.height() == usual.height()
    host.close()


def test_the_box_stays_what_it_was_for_the_code_that_reads_it():
    box = wrapped.WrappedCheckBox(LONG)
    assert isinstance(box, QtWidgets.QCheckBox) and box.text() == LONG
    radios = [wrapped.WrappedRadioButton(text) for text in ("One", LONG)]
    host = _column(200, box, *radios)
    group = QtWidgets.QButtonGroup(host)
    for radio in radios:
        assert isinstance(radio, QtWidgets.QRadioButton)
        group.addButton(radio)
    radios[1].setChecked(True)
    assert group.checkedButton() is radios[1] and not radios[0].isChecked()
    host.close()


def test_a_click_on_its_last_line_checks_it():
    """Qt takes a click on the mark and on one line of text only."""
    box = wrapped.WrappedCheckBox(LONG)
    host = _column(200, box)
    assert box.height() >= 3 * box.fontMetrics().height()
    seen = []
    box.toggled.connect(seen.append)
    QtTest.QTest.mouseClick(box, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                            QtCore.QPoint(120, box.height() - 4))
    assert seen == [True] and box.isChecked()
    host.close()


def test_it_never_asks_for_the_width_of_its_text():
    """A long sentence of another language does not widen the dock: the column decides."""
    box = wrapped.WrappedCheckBox(LONG)
    policy = box.sizePolicy()
    assert policy.horizontalPolicy() == QtWidgets.QSizePolicy.Policy.Ignored and policy.hasHeightForWidth()
    assert box.minimumSizeHint().width() < 140
    host = _column(200, box)
    assert host.minimumSizeHint().width() < 140
    host.close()


def test_its_text_is_drawn_on_every_line():
    """What is painted reaches the last line: the lower half of a wrapped box is not left empty."""
    box = wrapped.WrappedCheckBox(LONG)
    host = _column(200, box)
    image = box.grab().toImage()
    background = image.pixelColor(image.width() - 1, 0)
    last = range(image.height() - box.fontMetrics().height(), image.height())
    inked = sum(1 for y in last for x in range(30, image.width()) if image.pixelColor(x, y) != background)
    assert inked > 20, inked
    host.close()


def test_the_icon_of_a_radio_stands_between_its_mark_and_its_text():
    """The forms of the page « + » carry a small drawing."""
    drawing = QtGui.QPixmap(16, 16)
    drawing.fill(QtGui.QColor("#ff0000"))
    box = wrapped.WrappedRadioButton(LONG)
    box.setIcon(QtGui.QIcon(drawing))
    box.setIconSize(QtCore.QSize(16, 16))
    bare = wrapped.WrappedRadioButton(LONG)
    host = _column(220, box, bare)
    assert box.height() >= bare.height()  # the icon leaves less room to the text
    image = box.grab().toImage()
    red = [(x, y) for y in range(image.height()) for x in range(image.width())
           if image.pixelColor(x, y) == QtGui.QColor("#ff0000")]
    assert len(red) >= 200 and max(y for _x, y in red) < 2 * box.fontMetrics().height() + 8
    host.close()


@pytest.mark.parametrize("made", [wrapped.WrappedCheckBox, wrapped.WrappedRadioButton])
def test_written_from_the_right_the_text_leaves_its_room_to_the_mark(made):
    """In Arabic the style draws the mark on the right: the text took the whole width and ran under it (review of
    24/12/2026). It stands on its left, as wide as on the other side, and its icon between the two."""
    drawing = QtGui.QPixmap(16, 16)
    drawing.fill(QtGui.QColor("#ff0000"))
    boxes = []
    for direction in (Qt.LayoutDirection.LeftToRight, Qt.LayoutDirection.RightToLeft):
        box = made(LONG)
        box.setLayoutDirection(direction)
        box.setIcon(QtGui.QIcon(drawing))
        box.setIconSize(QtCore.QSize(16, 16))
        boxes.append(box)
    host = _column(200, *boxes)
    rects = []
    for box in boxes:
        option = wrapped._option(box)
        probe = QtWidgets.QStyleOptionButton(option)
        probe.rect = wrapped._first_line(box, option, box.width())
        mark = box.style().subElementRect(box.MARK, probe, box)
        text = wrapped._text_rect(box, option, box.width())
        image = box.grab().toImage()
        red = [x for y in range(image.height()) for x in range(image.width())
               if image.pixelColor(x, y) == QtGui.QColor("#ff0000")]
        assert not mark.intersects(text), (mark, text)
        assert len(red) >= 200 and not (min(red) <= text.right() and max(red) >= text.left()), (min(red), text)
        rects.append((mark, text, min(red), max(red)))
    (mark, text, red, _), (mirrored, beside, _, mirrored_red) = rects
    assert mark.right() < red < text.left() and beside.right() < mirrored_red < mirrored.left()
    assert text.width() == beside.width() and boxes[0].height() == boxes[1].height()
    assert wrapped._flags(wrapped._option(boxes[1])) & int(getattr(Qt.AlignmentFlag.AlignRight, "value",
                                                                   Qt.AlignmentFlag.AlignRight))
    host.close()


@pytest.mark.parametrize("made, plain", [(wrapped.WrappedCheckBox, QtWidgets.QCheckBox),
                                         (wrapped.WrappedRadioButton, QtWidgets.QRadioButton)])
def test_a_line_break_in_its_text_is_counted_once(made, plain):
    """The hint of Qt counts the lines of « a, line break, b » and so did the lines after the first one."""
    box, one, two = made("a\nb"), plain("a"), plain("a\nb")
    host = _column(300, box, one, two)
    assert box.heightForWidth(300) == two.sizeHint().height() > one.sizeHint().height()
    assert wrapped._one_line(box) == one.sizeHint().height()
    host.close()
