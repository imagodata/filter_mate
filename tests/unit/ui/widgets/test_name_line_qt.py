# -*- coding: utf-8 -*-
"""Long names of layers in the lists of the dock (name_line.py, check_field.py), on real Qt, offscreen.

The source layer read « une, contours relevés en 2024 puis corrigés », the end of its name, and the lists of layers of
FILTERING and EXPORTING cut theirs in the middle of a letter (seen on 24/12/2026).
"""
import ast
import importlib
import logging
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
_PKG = "fm_name_line_qt_test"
LONG = "Quartiers de la commune, contours relevés en 2024 puis corrigés"
OTHER = "Lieux ouverts au public de la commune, relevé de terrain 2023"
INK, PALE = "#0000ff", "#ff0000"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for name, path in (("", _ROOT), (".ui", _ROOT / "ui"), (".ui.widgets", _ROOT / "ui" / "widgets"),
                           (".ui.styles", _ROOT / "ui" / "styles")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            sys.modules[_PKG + name] = package
        design = types.ModuleType(_PKG + ".ui.styles.mockup_design")
        design.plugin_is_dark = lambda _widget: False
        design.tokens = lambda _dark: {"fm_text": INK, "fm_text_disabled": PALE}
        sys.modules[design.__name__] = design
        mirror = importlib.import_module(f"{_PKG}.ui.widgets.layer_chooser_mirror")
        return (app, importlib.import_module(f"{_PKG}.ui.widgets.name_line"),
                importlib.import_module(f"{_PKG}.ui.widgets.check_field"), mirror._mirror_class())
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


APP, name_line, check_field, Mirror = _load()


def _layer_search():
    """``ConfigurationManager._enable_layer_search``, taken from the source: the class needs a whole dock."""
    tree = ast.parse((_ROOT / "ui" / "managers" / "configuration_manager.py").read_text(encoding="utf-8"))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_enable_layer_search")
    node.decorator_list = []

    def enable(combo):
        class _Refused(logging.Handler):
            def emit(self, record):
                raise AssertionError(record.getMessage())

        logger = logging.getLogger("name_line_test")
        logger.handlers = [_Refused(logging.WARNING)]
        core = types.SimpleNamespace(translate=lambda _context, text: text)
        space = {"logger": logger, "QCoreApplication": core}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "cm", "exec"), space)  # nosec B102 - our own source
        combo.layer = lambda row: combo.itemText(row) or None
        names = {"qgis": types.ModuleType("qgis"), "qgis.PyQt": types.ModuleType("qgis.PyQt"),
                 "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtWidgets": QtWidgets}
        saved = {name: sys.modules.get(name) for name in names}
        sys.modules.update(names)
        try:
            space["_enable_layer_search"](combo)
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

    return enable


def settled():
    for _ in range(4):
        APP.processEvents()


@pytest.fixture
def source():
    """The list of the source layer, too narrow for the name in it, and another field: ``(combo, its line, other)``."""
    window = QtWidgets.QWidget()
    combo = QtWidgets.QComboBox(window)
    combo.addItems([LONG, OTHER, "Haies"])
    _layer_search()(combo)
    other = QtWidgets.QLineEdit(window)
    combo.setGeometry(10, 10, 200, 28)
    other.setGeometry(10, 50, 200, 28)
    window.resize(220, 90)
    window.show()
    window.activateWindow()
    other.setFocus()
    line = name_line.read_from_start(combo)
    settled()
    yield combo, line, other
    window.close()
    window.deleteLater()
    settled()


def writer(edit):
    """Who wrote the line: « ours », « pale » (ours, greyed), or « qt »: in black, whose edges are red and blue."""
    image = edit.grab().toImage()
    dots = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
    blue, red = any(dot.blue() - dot.red() > 90 for dot in dots), any(dot.red() - dot.blue() > 90 for dot in dots)
    return "qt" if blue == red else "ours" if blue else "pale"


def ink(edit):
    """The first column of ``edit`` something is written in, and the first row."""
    image = edit.grab().toImage()
    paper = image.pixelColor(image.width() - 1, 0)
    dots = [(x, y) for x in range(image.width()) for y in range(image.height())
            if abs(image.pixelColor(x, y).lightness() - paper.lightness()) > 60]
    return min(x for x, _y in dots), min(y for _x, y in dots)


def test_a_long_name_reads_from_its_beginning_and_says_there_is_more(source):
    combo, line, _other = source
    edit = combo.lineEdit()
    assert line.shown().startswith("Quartiers de la") and line.shown().endswith("…")
    assert edit.fontMetrics().horizontalAdvance(line.shown()) <= edit.width() - 2 * name_line.MARGIN
    assert writer(edit) == "ours"


def test_the_text_of_the_line_stays_the_whole_name(source):
    combo, _line, _other = source
    assert combo.currentText() == combo.lineEdit().text() == LONG


def test_a_name_that_fits_is_left_to_qt(source):
    combo, line, _other = source
    combo.setCurrentIndex(2)
    settled()
    assert line.shown() is None and writer(combo.lineEdit()) == "qt"
    combo.setCurrentIndex(0)
    combo.resize(900, 28)
    settled()
    assert line.shown() is None and writer(combo.lineEdit()) == "qt"


@pytest.fixture(scope="module")
def plugin_font():
    """The font of the dock, whose lines Qt 6 writes one pixel higher than ``drawText`` does."""
    handle = QtGui.QFontDatabase.addApplicationFont(str(_ROOT / "resources" / "fonts" / "IBMPlexSans-Regular.ttf"))
    yield QtGui.QFontDatabase.applicationFontFamilies(handle)[0]
    QtGui.QFontDatabase.removeApplicationFont(handle)


@pytest.mark.parametrize("size", [None, 8.0, 9.0, 9.6, 10.0, 11.0, 12.3])
def test_the_cut_name_stands_where_qt_writes_it(source, monkeypatch, plugin_font, size):
    """Else it moves under the eyes when the keyboard enters the line: by one pixel under QGIS 4.4."""
    combo, line, _other = source
    monkeypatch.setattr(sys.modules[_PKG + ".ui.styles.mockup_design"], "tokens",
                        lambda _dark: {"fm_text": line._edit.palette().text().color().name()})
    edit = combo.lineEdit()
    if size:
        font = QtGui.QFont(plugin_font)
        font.setPointSizeF(size)
        combo.setFont(font)
        settled()
    ours = ink(edit)
    edit.removeEventFilter(line)
    edit.setCursorPosition(0)
    of_qt = ink(edit)
    assert ours[1] == of_qt[1] and abs(ours[0] - of_qt[0]) <= 1 and ours[0] < 10  # the edge of a letter is a shade


def test_a_greyed_list_writes_its_name_pale(source):
    combo, _line, _other = source
    combo.setEnabled(False)
    settled()
    assert writer(combo.lineEdit()) == "pale"


def test_a_layer_taken_with_the_keyboard_in_the_line_reads_from_its_beginning(source):
    combo, line, _other = source
    edit = combo.lineEdit()
    edit.setFocus()
    combo.setCurrentIndex(1)
    settled()
    assert edit.hasFocus() and edit.cursorPosition() == 0
    assert line.shown() is None and writer(edit) == "qt"  # Qt draws it, with the cursor


def test_the_same_name_written_again_leaves_it_at_its_beginning(source):
    combo, _line, _other = source
    combo.setEditText(LONG)  # the text does not change: Qt says nothing but the cursor
    assert combo.lineEdit().cursorPosition() == 0


def test_what_is_typed_keeps_its_cursor(source):
    combo, _line, _other = source
    edit = combo.lineEdit()
    edit.setFocus()
    edit.selectAll()
    QtTest.QTest.keyClicks(edit, "rien de tel")
    assert edit.text() == "rien de tel" and edit.cursorPosition() == len("rien de tel")
    QtTest.QTest.keyClick(edit, Qt.Key.Key_Left)
    assert edit.cursorPosition() == len("rien de tel") - 1


def test_the_line_is_back_at_its_beginning_once_the_keyboard_left_it(source):
    combo, line, other = source
    edit = combo.lineEdit()
    edit.setFocus()
    edit.end(False)
    settled()
    other.setFocus()
    settled()
    assert edit.cursorPosition() == 0 and writer(edit) == "ours"
    # and Qt scrolled back with it: a click in the first letters puts the cursor there
    spot = QtCore.QPoint(edit.fontMetrics().horizontalAdvance("Quar") + 2, edit.height() // 2)
    QtTest.QTest.mouseClick(edit, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    assert 3 <= edit.cursorPosition() <= 5


def typed(combo, text):
    """``text`` typed in the line, letter by letter, as the user does while what is found is open."""
    combo.lineEdit().setFocus()
    combo.lineEdit().selectAll()
    for letter in text:
        press(combo, letter)


def press(combo, key):
    popup = combo.completer().popup()
    target = popup if popup.isVisible() else combo.lineEdit()
    (QtTest.QTest.keyClicks if isinstance(key, str) else QtTest.QTest.keyClick)(target, key)
    settled()


def test_what_is_found_leaves_the_letters_and_their_cursor(source):
    combo, _line, _other = source
    edit = combo.lineEdit()
    typed(combo, "li")
    assert combo.completer().popup().isVisible() and edit.text() == "li" and edit.cursorPosition() == 2
    for key in (Qt.Key.Key_Down, Qt.Key.Key_Up):  # a line is passed on: Qt writes its name in the field, by program
        press(combo, key)
    for letter in "eux":
        press(combo, letter)
    assert edit.text() == "lieux" and edit.cursorPosition() == 5


def test_a_line_taken_in_what_is_found_reads_from_its_beginning(source):
    combo, _line, _other = source
    typed(combo, "li")
    press(combo, Qt.Key.Key_Down)
    press(combo, Qt.Key.Key_Return)
    assert combo.currentIndex() == 1 and combo.currentText() == OTHER and combo.lineEdit().cursorPosition() == 0


def test_a_whole_name_typed_then_enter_too(source):
    combo, _line, _other = source
    typed(combo, "haies")  # not an accent: QTest stops the program on it
    press(combo, Qt.Key.Key_Return)
    assert combo.currentIndex() == 2 and combo.currentText() == "Haies" and combo.lineEdit().cursorPosition() == 0


def test_a_line_clicked_in_what_is_found_too(source):
    combo, _line, _other = source
    typed(combo, "li")
    popup = combo.completer().popup()
    QtTest.QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                            popup.visualRect(popup.model().index(0, 0)).center())
    settled()
    assert combo.currentIndex() == 1 and combo.currentText() == OTHER and combo.lineEdit().cursorPosition() == 0


@pytest.mark.parametrize("text, keys", [
    ("rien de tel", ()), ("li", ()), ("li", (Qt.Key.Key_Return,)), ("li", (Qt.Key.Key_Tab,)),
    ("li", (Qt.Key.Key_Down, Qt.Key.Key_Tab)), ("li", (Qt.Key.Key_Escape,))])
def test_letters_that_chose_no_layer_leave_with_the_keyboard(source, text, keys):
    """The line said « li », or the name of the layer passed on, while the source was still the layer before."""
    combo, line, other = source
    typed(combo, text)
    for key in keys:
        press(combo, key)
    combo.completer().popup().hide()
    other.setFocus()
    settled()
    assert combo.currentIndex() == 0 and combo.currentText() == LONG
    assert combo.lineEdit().cursorPosition() == 0 and line.shown().startswith("Quartiers")


def test_a_list_or_a_menu_open_as_the_keyboard_leaves_only_delays_it(source):
    combo, _line, other = source
    typed(combo, "zzz")
    menu = QtWidgets.QMenu(combo.window())
    menu.addAction("anything")
    other.setFocus()
    menu.popup(combo.window().mapToGlobal(QtCore.QPoint(5, 5)))
    settled()
    assert combo.currentText() == "zzz"
    menu.close()
    QtTest.QTest.qWait(2 * name_line.CLOSED_MS)
    assert combo.currentText() == LONG


def test_the_list_opened_then_closed_leaves_the_letters_and_their_cursor(source):
    combo, _line, _other = source
    typed(combo, "zzz")
    combo.showPopup()
    settled()
    QtTest.QTest.keyClick(combo.view(), Qt.Key.Key_Escape)
    combo.lineEdit().setFocus()
    QtTest.QTest.qWait(2 * name_line.CLOSED_MS)
    press(combo, "y")
    assert combo.currentText() == "zzzy"


def test_another_window_leaves_the_letters(source):
    combo, _line, _other = source
    typed(combo, "zzz")
    APP.sendEvent(combo, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason))
    assert not _line._away.isActive()
    APP.sendEvent(combo, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))
    assert _line._away.isActive()


def test_another_window_of_qgis_takes_the_letters_away(source):
    """A dock out of the window of QGIS (25/12/2026): a click on the map, and « zzz » stayed over the source layer."""
    combo, line, _other = source
    typed(combo, "zzz")
    combo.completer().popup().hide()
    lost = QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason)
    combo.hasFocus = lambda: False  # the window that has the keyboard is another one: none offscreen
    try:
        APP.sendEvent(combo, lost)
        APP.sendEvent(combo, lost)  # said again: heard once
        APP.focusWindowChanged.emit(None)  # another application
        settled()
        assert combo.currentText() == "zzz" and line._waits
        window = QtGui.QWindow()
        APP.focusWindowChanged.emit(window)
        settled()
        assert combo.currentText() == LONG and combo.currentIndex() == 0 and not line._waits
        typed(combo, "yyy")
        APP.focusWindowChanged.emit(window)  # no longer heard
        assert not line._away.isActive()
    finally:
        del combo.hasFocus


def test_back_in_its_window_the_line_keeps_its_letters(source):
    combo, line, _other = source
    typed(combo, "zzz")
    APP.sendEvent(combo, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut, Qt.FocusReason.ActiveWindowFocusReason))
    APP.focusWindowChanged.emit(None)
    combo.setFocus()
    APP.focusWindowChanged.emit(combo.window().windowHandle() or QtGui.QWindow())
    settled()
    assert combo.hasFocus() and combo.currentText() == "zzz" and not line._waits


def test_a_whole_name_typed_takes_its_layer(source):
    combo, _line, other = source
    typed(combo, "Haies")
    combo.completer().popup().hide()
    other.setFocus()
    settled()
    assert combo.currentIndex() == 2 and combo.currentText() == "Haies"


def test_no_layer_left_empties_the_line(source):
    combo, _line, other = source
    typed(combo, "zzz")
    combo.setCurrentIndex(-1)
    combo.setEditText("zzz")
    other.setFocus()
    settled()
    assert combo.currentText() == "" and combo.lineEdit().placeholderText() == "Type to find a layer"


@pytest.mark.parametrize("name, leftwards", [
    (LONG, False), ("2024 Quartiers", False), ("أحياء المدينة", True), ("2024 רבעים", True), ("2024", False), ("", False)])
def test_a_name_is_written_the_way_its_letters_go(name, leftwards):
    assert name_line.reads_leftwards(name) is leftwards


def test_a_name_written_leftwards_starts_at_the_right(source):
    combo, line, _other = source
    combo.addItem("أحياء المدينة، حدود مرسومة عام 2024 ثم مصححة بعد زيارة الموقع")
    combo.setCurrentIndex(3)
    edit = combo.lineEdit()
    for width in range(200, 240):  # until what is cut leaves a gap: from the left, it would be seen
        combo.resize(width, 28)
        settled()
        if line._room().width() - edit.fontMetrics().horizontalAdvance(line.shown()) >= 5:
            break
    else:
        pytest.fail("no width leaves a gap")
    assert line.shown().endswith("…") and writer(edit) == "ours"
    image = edit.grab().toImage()
    paper = image.pixelColor(image.width() - 1, 0).lightness()
    inked = [x for x in range(image.width()) for y in range(image.height())
             if paper - image.pixelColor(x, y).lightness() > 60]
    assert image.width() - name_line.MARGIN - 3 <= max(inked) < image.width()


def test_a_window_from_right_to_left_does_not_move_the_cut_of_a_name(source):
    """« … » stood before the name."""
    combo, line, _other = source
    before = combo.lineEdit().grab().toImage()
    combo.lineEdit().setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    settled()
    assert line.shown() and combo.lineEdit().grab().toImage() == before


def test_a_list_nobody_types_in_is_left_alone_and_one_line_is_enough():
    combo = QtWidgets.QComboBox()
    assert name_line.read_from_start(combo) is None
    combo.setEditable(True)
    line = name_line.read_from_start(combo)
    assert line is not None and name_line.read_from_start(combo) is line
    combo.deleteLater()


# --- the lists of layers to check ---------------------------------------------------------------

def width_of(text):
    return 10 * len(text)


class _Metrics:
    """Ten pixels a letter."""

    @staticmethod
    def horizontalAdvance(text):  # noqa: N802 - Qt name
        return width_of(text)

    @staticmethod
    def elidedText(text, _mode, width):  # noqa: N802 - Qt name
        return text if width_of(text) <= width else text[:max(0, width // 10 - 1)] + "…"


@pytest.mark.parametrize("names, width, said", [
    ([], 200, ""), (["Arbres"], 60, "Arbres"), (["Arbres"], 50, "Arbr…"),
    (["Arbres", "Lieux"], 130, "Arbres, Lieux"), (["Arbres", "Lieux"], 129, "Arbres +1"),
    (["Arbres remarquables", "Lieux", "Haies"], 100, "Arbres… +2")])
def test_the_names_checked_say_there_is_more(names, width, said):
    assert check_field.fitted_names(names, width, _Metrics) == said


@pytest.mark.parametrize("icon", [False, True])
def test_a_closed_list_counts_its_icon_in_the_room_of_its_names(icon):
    combo = QtWidgets.QComboBox()
    combo.resize(200, 28)
    option = QtWidgets.QStyleOptionComboBox()
    combo.initStyleOption(option)
    whole = check_field.closed_text(combo, option, [LONG, OTHER])
    assert whole.startswith("Quart") and whole.endswith("… +1")
    if icon:
        pixmap = QtGui.QPixmap(16, 16)
        pixmap.fill(Qt.GlobalColor.black)
        option.currentIcon = QtGui.QIcon(pixmap)
        room = combo.style().subControlRect(QtWidgets.QStyle.ComplexControl.CC_ComboBox, option,
                                            QtWidgets.QStyle.SubControl.SC_ComboBoxEditField, combo).width()
        beside = check_field.closed_text(combo, option, [LONG, OTHER])
        assert option.fontMetrics.horizontalAdvance(beside) <= room - option.iconSize.width() - 4
        assert beside != whole and beside.endswith("… +1")
    combo.deleteLater()


def drawn(widget, monkeypatch):
    """What ``widget`` writes of its names as it is painted."""
    said, write = [], check_field.closed_text

    def told(*given):
        said.append(write(*given))
        return said[-1]
    monkeypatch.setattr(check_field, "closed_text", told)
    widget.grab()
    return said[-1] if said else None


def test_the_chooser_of_exploring_cuts_its_name_the_same_way(source, monkeypatch):
    combo, _line, _other = source
    mirror = Mirror(combo, combo.window())
    mirror.setGeometry(10, 50, 200, 28)
    assert drawn(mirror, monkeypatch).startswith("Quartiers de") and drawn(mirror, monkeypatch).endswith("…")
    mirror.resize(900, 28)
    assert drawn(mirror, monkeypatch) == LONG
    mirror._timer.stop()


def _dock_method(name):
    """A method of the dock, taken from its source: the class needs QGIS and a whole form."""
    tree = ast.parse((_ROOT / "filter_mate_dockwidget.py").read_text(encoding="utf-8"))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    space = {"QCoreApplication": types.SimpleNamespace(translate=lambda _context, text: text), "__package__": _PKG}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "dock", "exec"), space)  # nosec B102 - our own source
    return space[name]


@pytest.mark.parametrize("names, said", [
    ([LONG, OTHER], f"Selected layers:\n{LONG}\n{OTHER}"), ([], "No layers selected"),
    ([f"L{at}" for at in range(30)], "Selected layers:\n" + "\n".join(f"L{at}" for at in range(20)) + "\n+10")])
def test_the_tooltip_of_a_list_of_layers_gives_their_whole_names(names, said):
    """It said « No layers selected » whatever was checked: the list gives names, and it looked for items."""
    assert _dock_method("_checked_layers_tip")(names) == said


def test_an_empty_list_has_its_tooltip_followed_too():
    """PyQt takes an empty list for false: opened on an empty project, the dock never followed the source layer."""
    combo = QtWidgets.QComboBox()
    heard = []
    lists = [types.SimpleNamespace(tip=None, checkedItemsChanged=types.SimpleNamespace(connect=heard.append))
             for _ in range(2)]
    dock = types.SimpleNamespace(
        comboBox_filtering_current_layer=combo, checkableComboBoxLayer_filtering_layers_to_filter=lists[0],
        checkableComboBoxLayer_exporting_layers=lists[1], mFieldExpressionWidget_exploring_single_selection=None,
        mFieldExpressionWidget_exploring_multiple_selection=None, mFieldExpressionWidget_exploring_custom_selection=None,
        mFeaturePickerWidget_exploring_single_selection=None, _checked_layers_tip=len)
    dock._update_combo_tooltip = lambda which: _dock_method("_update_combo_tooltip")(dock, which)
    _dock_method("_setup_truncation_tooltips")(dock)
    assert combo.toolTip() == "No layer selected" and [each.tip for each in lists] == [len, len]
    # A slot there is taken for the one of the dock, never connected then: the layers ticked in EXPORTING were kept in
    # the project no more, and none was when it was opened again (check_save_as.py, 25/12/2026)
    assert heard == []
    combo.addItem(LONG)
    assert combo.toolTip() == LONG
    combo.deleteLater()
