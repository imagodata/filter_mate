"""The rows of FILTERING and EXPORTING are never cut on the right in the dock: the tool box is not narrower than their
page (``follow_scroll_bar`` of ui/layout/mockup_layout.py), with a real tool box. In QGIS: check_panel_room.py."""
import sys

import pytest

from .test_native_exporting_qt import _PKG, QtCore, QtWidgets, settled

pytestmark = pytest.mark.unit
layouts = sys.modules[_PKG + ".ui.layout.mockup_layout"]


class Form:
    """A tool box with a page of one row: a fixed field, and one that can be shown beside it."""

    def __init__(self):
        self.toolbox = QtWidgets.QToolBox()
        self.page = QtWidgets.QWidget()
        self.page.setObjectName("FILTERING")
        self.row = QtWidgets.QHBoxLayout(self.page)
        self.row.setSpacing(0)
        self.field, self.more = QtWidgets.QWidget(), QtWidgets.QWidget()
        for widget, width in ((self.field, 200), (self.more, 60)):
            widget.setFixedWidth(width)
            self.row.addWidget(widget)
        self.more.hide()
        self.toolbox.addItem(self.page, "FILTERING")
        self.toolbox.resize(150, 400)
        self.toolbox.show()
        self.bar = self.area.verticalScrollBar().sizeHint().width()
        settled()

    @property
    def area(self):
        return self.page.parentWidget().parentWidget()

    def follow(self, toolbox=True):
        layouts.follow_scroll_bar(self, self.page, self.row, (0, 0, 0), self.toolbox if toolbox else None)
        settled()

    def cut(self):
        return self.area.horizontalScrollBar().maximum()


@pytest.fixture
def form(monkeypatch):
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtWidgets", QtWidgets)  # what the follower imports when it runs
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", QtCore)
    form = Form()
    yield form
    form.toolbox.hide()
    form.toolbox.deleteLater()
    settled()


def test_the_tool_box_is_as_wide_as_the_rows_and_a_scroll_bar(form):
    form.follow()
    assert form.area.minimumWidth() == 200 + layouts.SCROLLBAR_MARGIN + form.bar
    assert form.toolbox.minimumSizeHint().width() >= form.area.minimumWidth()
    form.toolbox.resize(form.toolbox.minimumSizeHint().width(), 400)
    settled()
    assert form.cut() == 0


def test_the_same_width_with_and_without_the_scroll_bar(form):
    form.follow()
    before = form.area.minimumWidth()
    form.field.setFixedHeight(900)  # taller than the tool box
    form.toolbox.resize(form.toolbox.minimumSizeHint().width(), 400)
    settled()
    assert form.area.verticalScrollBar().isVisible() and form.row.contentsMargins().right() == layouts.SCROLLBAR_MARGIN
    assert form.area.minimumWidth() == before and form.cut() == 0


def test_it_follows_a_field_that_comes_and_goes(form):
    form.toolbox.resize(600, 400)  # wide: the page keeps its width, only its layout says that a field came
    form.follow()
    before = form.area.minimumWidth()
    form.more.show()
    settled()
    assert form.area.minimumWidth() == before + 60
    form.more.hide()
    settled()
    assert form.area.minimumWidth() == before


def test_a_hidden_page_holds_nothing(form):
    """The rows became cards while the page was hidden: shown again, it held the width of the rows for a moment, and
    ``QDockWidget`` never forgot it."""
    form.toolbox.hide()
    form.follow()
    assert form.area.minimumWidth() == 0
    form.toolbox.show()
    settled()
    held = form.area.minimumWidth()
    assert held == 200 + layouts.SCROLLBAR_MARGIN + form.bar
    form.toolbox.addItem(QtWidgets.QWidget(), "EXPORTING")
    form.toolbox.setCurrentIndex(1)  # another section
    settled()
    assert form.area.minimumWidth() == 0
    form.toolbox.setCurrentIndex(0)
    settled()
    assert form.area.minimumWidth() == held


def test_a_page_out_of_the_tool_box_leaves_its_new_place_alone(form):
    form.follow()
    panel = QtWidgets.QScrollArea()
    panel.setWidgetResizable(True)
    form.area.takeWidget()  # as dock_chrome.py: the area of the tool box, still there, would size the page too
    form.toolbox.removeItem(0)
    panel.setWidget(form.page)
    form.page.show()
    panel.resize(300, 300)
    panel.show()
    settled()
    form.more.show()
    settled()
    assert form.area is panel and panel.minimumWidth() == 0  # sized by section_panels.py (``_width_need``)
    panel.hide()
    panel.deleteLater()


def test_a_content_without_tool_box_is_not_held(form):
    form.follow(toolbox=False)
    assert form.area.minimumWidth() == 0


class Stack(QtWidgets.QWidget):
    """A stack of the dock: as wide as the section it holds needs, as a tool box is."""

    def __init__(self, width):
        super().__init__()
        column = QtWidgets.QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        self.section = QtWidgets.QWidget()
        column.addWidget(self.section)
        self.need(width)

    def need(self, width):
        self.section.setMinimumWidth(width)
        settled()


@pytest.fixture
def dock(monkeypatch):
    """A window as narrow as Qt lets it be, around a splitter that has a padding of its own, as mockup.qss gives it."""
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtWidgets", QtWidgets)
    window = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(window)
    column.setContentsMargins(0, 0, 0, 0)
    window.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
    window.splitter.setStyleSheet("QSplitter { padding: 8px 6px 8px 6px; }")
    window.above, window.below = Stack(80), Stack(200)
    for stack in (window.above, window.below):
        window.splitter.addWidget(stack)
    column.addWidget(window.splitter)
    yield window
    window.hide()
    window.deleteLater()
    settled()


def narrowest(window):
    window.show()
    settled()
    window.resize(1, 400)
    settled()
    return window.width(), window.splitter.contentsRect().width()


def test_the_splitter_leaves_the_tool_box_its_width_inside_its_padding(dock):
    dock._padding = layouts._SplitterPadding(dock.splitter, dock.below)
    assert narrowest(dock) == (212, 200)
    dock.below.need(260)  # a section that needs more
    assert narrowest(dock) == (272, 260)
    dock.below.need(100)
    assert narrowest(dock) == (112, 100)


def test_what_stands_above_does_not_widen_the_dock(dock):
    """The line of what is chosen asks for the width it is given: counted with the padding, it widened the dock."""
    dock._padding = layouts._SplitterPadding(dock.splitter, dock.below)
    dock.above.need(240)
    assert narrowest(dock) == (240, 228) and dock.splitter.minimumWidth() == 0
    dock.above.need(205)  # wider than the tool box, not than the tool box in its padding
    assert narrowest(dock) == (212, 200)


def test_a_padding_that_comes_later_is_counted(dock):
    sheet = dock.splitter.styleSheet()
    dock.splitter.setStyleSheet("")
    dock._padding = layouts._SplitterPadding(dock.splitter, dock.below)
    assert narrowest(dock) == (200, 200)
    dock.splitter.setStyleSheet(sheet)  # another theme
    settled()
    assert narrowest(dock) == (212, 200)


def test_a_docked_panel_gets_its_own_minimum_back(dock):
    """The display profile sets a minimum on the dock: Qt then keeps the widest one its content ever needed."""
    window, docked = QtWidgets.QMainWindow(), QtWidgets.QDockWidget()
    window.setCentralWidget(QtWidgets.QWidget())
    docked.setMinimumWidth(280)
    docked.setWidget(dock)
    dock._padding = layouts._SplitterPadding(dock.splitter, dock.below, docked)
    window.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, docked)
    window.resize(1200, 700)
    window.show()
    settled()
    assert docked.minimumWidth() == 280
    dock.below.need(400)
    assert docked.minimumWidth() == docked.width() == 412
    dock.below.need(200)
    assert docked.minimumWidth() == 280
    window.hide()
    docked.setWidget(QtWidgets.QWidget())
    dock.setParent(None)
    window.deleteLater()
