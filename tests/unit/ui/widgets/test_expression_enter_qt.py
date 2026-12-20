"""Enter in the field of an expression keeps what is typed (ui/widgets/expression_enter.py): the editable list of a
QgsFieldExpressionWidget emptied it. Simon, 20/12/2026: « Corriger »."""
import importlib

import pytest

from .test_module_tab_qt import _APP, PKG, QtCore, QtWidgets, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit
QtGui = importlib.import_module(QtCore.__name__.replace("QtCore", "QtGui"))


class Field(QtWidgets.QWidget):
    """A QgsFieldExpressionWidget: an editable list, and the expressions it was given (``kept``)."""

    def __init__(self):
        super().__init__()
        self.kept = []
        self.box = QtWidgets.QComboBox(self)
        self.box.setEditable(True)

    def setExpression(self, text):  # noqa: N802 - QGIS name
        self.kept.append(text)


@pytest.fixture
def field(real_qt):  # noqa: F811
    made = Field()
    yield made
    made.deleteLater()
    _APP.processEvents()


def keeper():
    return importlib.import_module(PKG + ".ui.widgets.expression_enter")


def press(line, key):
    """A key in the line: whether the line had it (False when it was taken before)."""
    seen = []

    def pressed():
        seen.append(True)
    line.returnPressed.connect(pressed)
    QtWidgets.QApplication.sendEvent(line, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key,
                                                           QtCore.Qt.KeyboardModifier.NoModifier))
    line.returnPressed.disconnect(pressed)
    return bool(seen)


@pytest.mark.parametrize("key", [QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter])
def test_enter_gives_the_field_what_is_typed_and_keeps_it(field, key):
    assert keeper().keep_typed_on_enter(field)
    line = field.box.lineEdit()
    line.setText('"population" > 1000')
    assert not press(line, key)  # taken: the list would add a line its model does not take, and empty the field
    assert field.kept == ['"population" > 1000']
    assert line.text() == '"population" > 1000' and field.box.count() == 0


def test_other_keys_are_the_field_s(field):
    keeper().keep_typed_on_enter(field)
    line = field.box.lineEdit()
    line.setText("abc")
    press(line, QtCore.Qt.Key.Key_Left)
    assert field.kept == []


def test_set_up_again_it_watches_the_line_once(field):
    made = keeper()
    assert made.keep_typed_on_enter(field) and made.keep_typed_on_enter(field)
    line = field.box.lineEdit()
    line.setText("x")
    press(line, QtCore.Qt.Key.Key_Return)
    assert field.kept == ["x"]  # one keeper, not two


def test_a_field_without_a_list_or_none(real_qt):  # noqa: F811
    made = keeper()
    plain = QtWidgets.QWidget()
    assert not made.keep_typed_on_enter(plain) and not made.keep_typed_on_enter(None)
    plain.deleteLater()


def test_a_filter_installed_after_it_sees_enter_first(field):
    """« Filter directly » (ui/controllers/native_direct.py) watches the same line after it: when it takes Enter, the
    field is given the text once."""
    keeper().keep_typed_on_enter(field)
    line = field.box.lineEdit()

    class Later(QtCore.QObject):
        def eventFilter(self, watched, event):  # noqa: N802 - Qt name
            if event.type() == QtCore.QEvent.Type.KeyPress:
                field.setExpression(watched.text())
                return True
            return False
    later = Later(line)
    line.installEventFilter(later)
    line.setText("y")
    press(line, QtCore.Qt.Key.Key_Return)
    assert field.kept == ["y"]


def test_it_still_keeps_once_nothing_holds_the_line(field):
    """The line is Qt's: its wrapper goes once nothing holds it, and took the Python part of the keeper with it."""
    import gc
    keeper().keep_typed_on_enter(field)
    gc.collect()
    line = field.box.lineEdit()
    line.setText("z")
    assert not press(line, QtCore.Qt.Key.Key_Return)
    assert field.kept == ["z"]
