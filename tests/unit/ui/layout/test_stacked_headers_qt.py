# -*- coding: utf-8 -*-
"""The headers stacked with many panels of widgets (ui/layout/stacked_headers.py), on the real sections of a minimal
dock: no title over another, one page that scrolls, and the dock as it was with the other lists of sections."""
import importlib
import types

import pytest

from . import test_panels_apart_qt as apart
from .test_panels_apart_qt import QtCore, QtGui, QtWidgets

loaded, dock = apart.loaded, apart.dock  # pytest finds its fixtures in this module's names
MORE = [f"module_x{number}" for number in range(12)]


@pytest.fixture
def many(dock, loaded):
    """Twelve panels more, one stack then the other."""
    sections = dock.sections
    dark = QtGui.QPixmap(16, 16)
    dark.fill(QtGui.QColor("#123456"))
    sections._dock._icon_manager.get_icon = lambda _name: QtGui.QIcon(dark)

    # As resources/styles/mockup.qss: Qt leaves these margins out of the least height of a splitter
    sheet = sections._dock.styleSheet()
    sections._dock.setStyleSheet(sheet + "QSplitter { padding: 8px 6px; }")

    def fill(count=len(MORE)):
        for number, key in enumerate(MORE[:count]):
            stack = "top" if number % 2 else "bottom"
            section = loaded.sections.Section(key, f"Panel {number}", "filter_multi.png", stack, True)
            page = QtWidgets.QWidget()
            page.setMinimumHeight(50)
            sections.add_section(section, page)
        settle(loaded)
    yield types.SimpleNamespace(fill=fill, sections=sections, holder=sections._dock,
                                splitter=sections._splitter, settle=lambda: settle(loaded))
    sections.set_headers("rail")
    sections._dock.setStyleSheet(sheet)
    for key in MORE:
        if key in sections._pages:
            sections.remove_section(key)


def settle(loaded):
    for _ in range(12):
        loaded.app.processEvents()


def titles(sections):
    """``(name, top, height)`` of every header shown, down the dock."""
    shown = [header for header in sections._headers.values() if not header.isHidden()]
    shown += [button for button in sections._bottom_headers() if not button.isHidden()]
    origin = QtCore.QPoint(0, 0)
    return sorted((header.mapTo(sections._splitter, origin).y(), header.height(), header.text()) for header in shown)


def over_another(sections):
    rows = titles(sections)
    return [(one, other) for one, other in zip(rows, rows[1:]) if one[0] + one[1] > other[0]]


def area_of(sections):
    from importlib import import_module
    place = import_module(type(sections.scrolled).__module__).in_place(sections._splitter)
    return place if place is not sections._splitter else None


@pytest.mark.parametrize("height", (420, 600, 900, 1300))
@pytest.mark.parametrize("above, below", (("exploring", "filtering"), ("exploring", None), ("module_x1", "module_x4")))
def test_no_title_is_over_another_however_many_panels(many, height, above, below):
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, height)
    many.settle()
    for key in (above, below):
        if key:
            many.sections.open_section(key)
    if below is None:
        many.sections._toolbox.setCurrentWidget(many.sections._nothing)
    many.settle()
    assert len(titles(many.sections)) == 4 + 5 + 12 and not over_another(many.sections)
    assert all(high >= 34 for _y, high, _name in titles(many.sections))
    halves = [many.splitter.widget(index) for index in (0, 1)]
    assert all(half.height() >= half.minimumHeight() for half in halves)
    assert many.splitter.contentsRect().height() >= sum(half.minimumHeight() for half in halves) + (
        many.splitter.handleWidth())  # inside its own margins
    page = many.sections._pages[above]
    assert page.height() >= 50 and many.sections._top_widget(above).height() >= 100
    if below:
        assert many.sections._pages[below].parentWidget().height() >= 100  # what is seen of it


def test_the_least_the_display_profile_gives_the_lower_stack_does_not_squeeze_it(many):
    many.splitter.widget(1).setMinimumHeight(150)
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 500)
    many.sections.open_section("module_x4")
    many.settle()
    assert many.splitter.widget(1).minimumHeight() >= 9 * 34 + 120 and not over_another(many.sections)


def test_once_the_page_scrolls_what_is_open_shows_more_of_itself(many):
    many.fill()
    many.sections._pages["module_x1"].natural_height = lambda: 900  # as a tab of widgets says it
    many.sections._pages["module_x4"].natural_height = lambda: 200  # as a tab of widgets says it
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.settle()
    for key in ("module_x1", "module_x4"):
        many.sections.open_section(key)
    many.settle()
    seen = [many.sections._top_widget("module_x1").height(),
            many.sections._pages["module_x4"].parentWidget().height()]
    assert 255 <= seen[0] <= 305 and seen[1] >= 195 and not over_another(many.sections)  # half of the dock at most


@pytest.mark.parametrize("side", ("left", "right"))
def test_the_bar_of_a_side_stands_beside_the_page_that_scrolls(many, side):
    from importlib import import_module
    bars = import_module(type(many.sections).__module__.rpartition(".")[0] + ".action_bar_manager")
    many.sections.set_headers("stacked")
    many.settle()
    area, parent = area_of(many.sections), many.splitter.parentWidget().parentWidget().parentWidget()
    row = QtWidgets.QWidget(parent)
    dock = types.SimpleNamespace(main_splitter=many.splitter, dockWidgetContents=parent,
                                 frame_actions=QtWidgets.QFrame(), verticalLayout_main=parent.layout(),
                                 horizontalLayout_actions_container=QtWidgets.QHBoxLayout(row))
    manager = types.SimpleNamespace(dockwidget=dock, _alignment="top", _position=side, _side_action_wrapper=None,
                                    _vertical_action_spacer=None, _get_button_height=lambda: 34,
                                    restore_header_from_wrapper=lambda: None)
    bars.ActionBarManager._create_side_wrapper(manager)
    many.settle()
    beside = manager._side_action_wrapper
    assert beside is not None and beside.layout().indexOf(area) == (1 if side == "left" else 0)
    assert area_of(many.sections) is area and area.isVisible() and many.splitter.isVisible()
    bars.ActionBarManager.restore_side_action_bar_layout(manager)
    many.settle()
    assert parent.layout().indexOf(area) == 0 and area_of(many.sections) is area
    row.deleteLater()


def test_a_dock_with_room_for_everything_does_not_scroll(many):
    many.sections.set_headers("stacked")
    many.holder.resize(400, 1000)
    many.settle()
    area = area_of(many.sections)
    assert area is not None and area.verticalScrollBar().maximum() == 0
    assert many.splitter.height() == area.viewport().height()
    many.fill()
    assert area.verticalScrollBar().maximum() > 0  # then one bar for the two stacks


def test_the_dock_is_never_made_higher_by_its_panels(many):
    many.sections.set_headers("stacked")
    many.settle()
    before = many.holder.minimumSizeHint().height()
    many.fill()
    assert many.holder.minimumSizeHint().height() == before < 400


def test_what_is_opened_comes_in_view(many):
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.settle()
    area = area_of(many.sections)
    bar = area.verticalScrollBar()
    bar.setValue(0)
    many.sections.open_section("module_x10")  # the last title below
    many.settle()
    assert many.sections.scrolled._shower.isActive()
    many.sections.scrolled._shower.stop()
    many.sections.scrolled._show_opened()
    header = many.sections.scrolled._header("module_x10")
    top = header.mapTo(many.splitter, QtCore.QPoint(0, 0)).y()
    assert bar.value() > 0 and bar.value() <= top < bar.value() + area.viewport().height()
    many.sections.open_section("exploring")
    many.settle()
    assert many.sections.scrolled._shower.isActive()
    many.sections.scrolled._shower.stop()
    many.sections.scrolled._show_opened()
    header = many.sections._headers["exploring"]
    top = header.mapTo(many.splitter, QtCore.QPoint(0, 0)).y()
    assert bar.value() <= top < bar.value() + area.viewport().height()


def test_a_click_held_on_the_title_of_the_open_section_folds_it(many):
    """Its foot out of view: shown from the press on, the page moved under the pointer and the click was lost."""
    from importlib import import_module
    pointer = import_module(QtCore.__name__.partition(".")[0] + ".QtTest").QTest
    many.fill()
    many.sections._pages["filtering"].natural_height = lambda: 250
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.sections.open_section("exploring")  # one stays open: what is below folds over it
    many.sections.open_section("filtering")
    many.settle()
    scrolled, area = many.sections.scrolled, area_of(many.sections)
    scrolled._show_opened()
    scrolled._shower.stop()
    button, bar = scrolled._header("filtering"), area.verticalScrollBar()
    top = button.mapTo(many.splitter, QtCore.QPoint(0, 0)).y()
    bar.setValue(top - area.viewport().height() + 60)  # the title in view, not what is open under it
    before, left = bar.value(), QtCore.Qt.MouseButton.LeftButton
    assert 0 < before < bar.maximum()
    pointer.mousePress(button, left)
    pointer.qWait(120)
    assert bar.value() == before
    pointer.mouseRelease(button, left)
    many.settle()
    assert many.sections.bottom_key() is None


def test_a_panel_renamed_while_it_is_open_does_not_move_the_page(many):
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.sections.open_section("module_x10")
    many.settle()
    scrolled = many.sections.scrolled
    scrolled._show_opened()
    scrolled._shower.stop()
    many.sections.change_section("module_x10", title="Another name")
    many.settle()
    assert not scrolled._shower.isActive() and scrolled._header("module_x10").text() == "Another name"


def test_a_section_that_other_code_opens_is_shown_too(many):
    """The panel a duo opens with, a page of the tool box made current: nothing asked for it by its name."""
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.settle()
    scrolled, bar = many.sections.scrolled, area_of(many.sections).verticalScrollBar()
    scrolled._shower.stop()
    scrolled._show_opened()
    bar.setValue(0)
    many.sections._toolbox.setCurrentWidget(many.sections._pages["module_x10"])
    many.settle()
    assert scrolled._shower.isActive()
    scrolled._show_opened()
    assert bar.value() > 0


def test_a_section_open_already_and_out_of_view_is_shown_when_it_is_asked_for(many):
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.sections.open_section("module_x10")
    many.settle()
    scrolled, bar = many.sections.scrolled, area_of(many.sections).verticalScrollBar()
    scrolled._show_opened()
    bar.setValue(0)
    scrolled._shower.stop()
    many.sections.open_section("module_x10", by_user=True)
    assert scrolled._shower.isActive()
    scrolled._show_opened()
    assert bar.value() > 0
    bar.setValue(bar.maximum())
    many.sections.bring_in_view("exploring")
    scrolled._show_opened()
    assert bar.value() <= 8 + 34 + 8  # the header of EXPLORING, under the one of AGENT


@pytest.mark.parametrize("mode", ("rail", "rails"))
def test_the_window_keeps_its_height_when_the_headers_are_no_longer_stacked(many, mode):
    """Review of 25/12/2026: the splitter came back in the dock as high as the page that scrolled, and the window of
    QGIS took that height, for good."""
    many.fill()
    window = QtWidgets.QMainWindow()
    other = QtWidgets.QDockWidget("Layers")
    other.setWidget(QtWidgets.QTreeWidget())
    right = QtCore.Qt.DockWidgetArea.RightDockWidgetArea
    many.sections.set_headers("rails")
    window.addDockWidget(right, other)
    window.addDockWidget(right, many.holder)
    window.resize(1000, 1000)
    window.show()
    many.settle()
    window.resizeDocks([other, many.holder], [500, 480], QtCore.Qt.Orientation.Vertical)
    many.sections.set_headers("stacked")
    many.settle()
    for key in ("module_x1", "module_x0"):
        many.sections.open_section(key)
    many.settle()
    before = window.height(), other.height()
    assert many.sections.scrolled.scrolls()
    many.sections.set_headers(mode)
    many.settle()
    after = window.height(), other.height()
    window.removeDockWidget(many.holder)
    many.holder.setParent(None)
    window.close()
    window.deleteLater()
    assert after == before and before[1] > 300


def test_a_handle_that_moves_nothing_keeps_no_share(many, monkeypatch):
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.settle()
    kept, share = [], many.sections._share
    monkeypatch.setattr(many.sections.room, "moved", lambda sizes: kept.append(sizes) or True)
    assert many.sections.scrolled.scrolls()
    many.sections._on_handle_moved(0, 1)
    assert kept == [] and many.sections._share == share
    many.sections.set_headers("rails")
    many.settle()
    many.sections._on_handle_moved(0, 1)
    assert len(kept) == 1


def test_a_page_that_asks_for_more_while_it_is_open_gets_it(many):
    """The bar of a session of the layout, a request of AGENT of several lines: what was under it was drawn over."""
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.sections.open_section("exploring")
    many.settle()
    page = many.sections._pages["exploring"]
    least = page.minimumHeight()
    page.setMinimumHeight(440)
    many.settle()
    header = many.sections._headers["module_x1"]
    assert page.height() >= 440 and not over_another(many.sections)
    assert page.mapTo(many.splitter, QtCore.QPoint(0, 440)).y() <= header.mapTo(many.splitter, QtCore.QPoint(0, 0)).y()
    page.setMinimumHeight(least)
    many.settle()
    assert many.sections._top_widget("exploring").height() < 440


def test_a_panel_scrolled_in_view_is_read(many):
    """Its figures wait while nobody sees them, and no ``Show`` tells that it is seen again."""
    read = []
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.settle()
    scrolled = many.sections.scrolled
    scrolled._seen.stop()
    area_of(many.sections).verticalScrollBar().setValue(90)
    assert scrolled._seen.isActive()
    scrolled._seen.stop()
    scrolled._read_what_shows()  # no panel of widgets yet
    driver = types.SimpleNamespace(hosts_scrolled=lambda: read.append(1))
    many.holder._fm_modules = types.SimpleNamespace(_driver=driver)
    try:
        scrolled._read_what_shows()
    finally:
        del many.holder._fm_modules
    assert read == [1]


def test_the_width_asked_holds_the_scroll_bar_there_or_not(many):
    """Asked with the bar alone, it made a dock at its least width wider, and the map narrower, at the first scroll."""
    many.sections.set_headers("stacked")
    many.holder.resize(400, 1000)
    many.settle()
    area = area_of(many.sections)
    bar = area.verticalScrollBar()
    assert not bar.isVisible()
    assert area.minimumSizeHint().width() == many.splitter.minimumSizeHint().width() + bar.sizeHint().width()
    many.fill()
    assert bar.isVisible()
    assert area.minimumSizeHint().width() == many.splitter.minimumSizeHint().width() + bar.sizeHint().width()


def test_the_row_of_tabs_comes_back_with_the_splitter_in_the_dock(many):
    many.fill()
    parent, bottom = many.splitter.parentWidget(), many.splitter.widget(1)
    toolbox = many.sections._toolbox
    held = (many.sections.top, bottom, toolbox, many.splitter)
    limits = [(widget.minimumHeight(), widget.maximumHeight()) for widget in held]
    for mode in ("stacked", "rails", "stacked", "rail"):
        assert many.sections.set_headers(mode)
        many.settle()
        assert (area_of(many.sections) is not None) == (mode == "stacked")
        assert many.splitter.isVisible()
    assert many.splitter.parentWidget() is parent and parent.layout().indexOf(many.splitter) == 0
    assert [(widget.minimumHeight(), widget.maximumHeight()) for widget in held] == limits
    assert not parent.findChildren(QtWidgets.QScrollArea, "scrollArea_stacked_sections") or all(
        area.isHidden() for area in parent.findChildren(QtWidgets.QScrollArea, "scrollArea_stacked_sections"))


def test_the_title_of_a_panel_has_its_icon_at_the_left_as_those_of_filtermate(many):
    many.fill(4)
    many.sections.set_headers("stacked")
    many.settle()
    places = set()
    for key in ("module_x0", "module_x1", "module_x2", "module_x3"):
        header = many.sections.scrolled._header(key)
        icons = [label for label in header.findChildren(QtWidgets.QLabel, "label_section_icon")]
        assert len(icons) == 1 and icons[0].isVisible() and not icons[0].pixmap().isNull() and header.icon().isNull()
        places.add((icons[0].x(), header.minimumHeight()))
    assert len(places) == 1
    many.sections.remove_section("module_x1")
    many.settle()
    many.sections.scrolled.refresh_icons()  # as another theme asks: the header is gone
    assert "module_x1" not in many.sections.scrolled._labels


def test_the_titles_are_no_rail_and_follow_the_theme(many, monkeypatch):
    """What asks the rails (the edit mode, ``set_editing``) found the titles among them, and the dock did not open."""
    from importlib import import_module
    many.fill(2)
    many.sections.set_headers("stacked")
    many.settle()
    assert many.holder._fm_rails and all(callable(getattr(rail, "set_editing", None)) for rail in many.holder._fm_rails)
    layout = import_module(type(many.sections).__module__.rpartition(".")[0] + ".mockup_layout")
    light = QtGui.QPixmap(16, 16)
    light.fill(QtGui.QColor("#fedcba"))
    monkeypatch.setattr(many.holder._icon_manager, "get_icon", lambda _name: QtGui.QIcon(light))
    monkeypatch.setattr(many.holder, "_fm_section_icon_labels", {99: QtWidgets.QLabel()}, raising=False)
    layout.update_section_icons(many.holder, True)
    for key in ("module_x0", "module_x1"):
        pixmap = many.sections.scrolled._labels[key].pixmap()
        assert pixmap.toImage().pixelColor(8, 8).name() == "#fedcba"


def test_a_section_gone_to_its_own_panel_before_it_is_shown_is_left_alone(many, monkeypatch):
    """Review of 25/12/2026: EXPLORING, opened in the stack then given back to its panel in the same turn (a layout
    session undone), was still to be shown 50 ms later: ``mapTo`` on a page no longer under the splitter, which ends QGIS
    with Qt 5."""
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.settle()
    scrolled = many.sections.scrolled
    scrolled._show_opened()
    bar = area_of(many.sections).verticalScrollBar()
    bar.setValue(40)
    page, panel = QtWidgets.QWidget(), QtWidgets.QWidget()
    QtWidgets.QVBoxLayout(panel).addWidget(page)
    panel.show()
    many.settle()
    assert page.isVisible() and not many.splitter.isAncestorOf(page)
    with monkeypatch.context() as patched:
        patched.setitem(many.sections._pages, "exploring", page)
        scrolled._wanted = "exploring"
        scrolled._show_opened()  # said to be open in its stack: its parents say no
        patched.setattr(many.sections, "_open_in_stack", lambda key: key != "exploring")
        scrolled._asked = scrolled._wanted = "exploring"
        scrolled._show_opened()
    assert bar.value() == 40 and scrolled._wanted is None
    panel.close()
    panel.deleteLater()


def test_a_panel_whose_values_come_after_it_opened_gets_their_height(many, monkeypatch):
    """Opened with nothing read yet, it stayed as low as an empty one until something else opened."""
    many.fill()
    high = {"module_x1": 60, "module_x4": 60}
    for key in high:
        many.sections._pages[key].natural_height = lambda key=key: high[key]
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    for key in high:
        many.sections.open_section(key)
    many.settle()
    seen = lambda: [many.sections._top_widget("module_x1").height(),  # noqa: E731
                    many.sections._pages["module_x4"].parentWidget().height()]
    assert many.sections.scrolled.scrolls() and max(seen()) < 190
    for key, height in (("module_x1", 240), ("module_x4", 230)):
        high[key] = height
        QtWidgets.QApplication.postEvent(many.sections._pages[key], QtCore.QEvent(QtCore.QEvent.Type.LayoutRequest))
        many.settle()
    given = seen()
    assert given[0] >= 235 and given[1] >= 225 and not over_another(many.sections)

    def again(key, height):
        high[key] = height
        QtWidgets.QApplication.postEvent(many.sections._pages[key], QtCore.QEvent(QtCore.QEvent.Type.LayoutRequest))
        many.settle()

    again("module_x4", 90)  # less: what is under the pointer stays where it is
    assert seen() == given
    again("module_x1", 280)  # nor when the other one asks for more
    assert seen()[0] >= 275 and seen()[1] == given[1]
    monkeypatch.setattr(many.sections.room, "_frozen", lambda: True)  # a session of the layout, a widget dragged
    again("module_x4", 290)
    assert seen()[1] == given[1]
    monkeypatch.setattr(many.sections.room, "_frozen", lambda: False)
    held = [QtCore.Qt.MouseButton.LeftButton]
    app = importlib.import_module(type(many.sections.scrolled).__module__).QApplication
    monkeypatch.setattr(app, "mouseButtons", lambda: held[0])
    again("module_x4", 290)
    assert seen()[1] == given[1] and many.sections.scrolled._later.isActive()
    held[0] = QtCore.Qt.MouseButton.NoButton
    many.sections.scrolled._give_more()
    many.settle()
    assert seen()[1] >= 285 and not over_another(many.sections)
    high["module_x4"] = 90
    many.sections.open_section("module_x3")  # another one opens above: what is below shows what it holds now
    many.settle()
    assert many.sections._pages["module_x4"].parentWidget().height() < 190 or many.sections.bottom_key() != "module_x4"
    many.sections.set_headers("rails")
    many.settle()
    assert many.sections.scrolled._followed == () and not many.sections.scrolled._given


def test_a_section_folded_while_its_field_has_the_keyboard_does_not_move_the_page(many):
    many.fill()
    fields = {key: QtWidgets.QLineEdit(many.sections._pages[key]) for key in ("module_x1", "module_x10")}
    for field in fields.values():
        field.show()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    for key in fields:
        many.sections.open_section(key)
    many.holder.activateWindow()
    many.settle()
    many.sections.scrolled._show_opened()
    many.sections.scrolled._shower.stop()
    bar = area_of(many.sections).verticalScrollBar()
    fields["module_x10"].setFocus()
    many.settle()
    if QtWidgets.QApplication.focusWidget() is not fields["module_x10"]:
        pytest.skip("no window has the keyboard here")
    bar.setValue(bar.maximum())
    before = bar.value()
    for lost, back in ((lambda page, _field: page.hide(), lambda page, _field: page.show()),
                       (lambda _page, field: field.setEnabled(False), lambda _page, field: field.setEnabled(True))):
        lost(many.sections._pages["module_x10"], fields["module_x10"])
        assert QtWidgets.QApplication.focusWidget() is not fields["module_x10"]
        assert bar.value() == before > 0
        back(many.sections._pages["module_x10"], fields["module_x10"])
        fields["module_x10"].setFocus()
        many.settle()
        bar.setValue(before)
    order = QtWidgets.QWidget.setTabOrder
    order(fields["module_x10"], fields["module_x1"])  # Tab still brings in view what it reaches
    pointer = importlib.import_module(QtCore.__name__.partition(".")[0] + ".QtTest").QTest
    pointer.keyClick(fields["module_x10"], QtCore.Qt.Key.Key_Tab)
    assert QtWidgets.QApplication.focusWidget() is fields["module_x1"]
    top = fields["module_x1"].mapTo(many.splitter, QtCore.QPoint(0, 0)).y()
    assert bar.value() <= top < bar.value() + area_of(many.sections).viewport().height() and bar.value() < before


def test_two_panels_of_the_same_name_have_each_its_title(many):
    """The second one had no icon, and the page went to the title of the first."""
    many.fill()
    many.sections.change_section("module_x10", title="Panel 0")
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.settle()
    scrolled = many.sections.scrolled
    one, other = scrolled._header("module_x0"), scrolled._header("module_x10")
    assert one is not other and one.text() == other.text() == "Panel 0"
    for header in (one, other):
        assert not header.isHidden() and len(header.findChildren(QtWidgets.QLabel, "label_section_icon")) == 1
    many.sections.open_section("exploring")
    many.sections.open_section("filtering")
    many.settle()
    for key, header in (("module_x10", other), ("module_x0", one)):
        header.click()
        assert many.sections.bottom_key() == key
        many.sections.open_section("module_x1")  # one stays open: what is below folds over it
        assert many.sections.bottom_key() == key
        header.click()  # the one that is open folds, not the first that has its name
        assert many.sections.bottom_key() is None


def test_what_opens_while_the_dock_is_closed_comes_in_view_when_it_shows(many):
    many.fill()
    many.sections.set_headers("stacked")
    many.holder.resize(400, 600)
    many.settle()
    scrolled, bar = many.sections.scrolled, area_of(many.sections).verticalScrollBar()
    scrolled._show_opened()
    bar.setValue(0)
    many.holder.hide()
    many.sections.open_section("module_x10")
    many.settle()
    scrolled._shower.stop()
    scrolled._show_opened()
    assert scrolled._asked == "module_x10"
    many.holder.show()
    many.settle()
    assert scrolled._shower.isActive()
    scrolled._shower.stop()
    scrolled._show_opened()
    assert bar.value() > 0 and scrolled._asked is None


def test_the_keyboard_stays_in_its_field_when_the_list_of_sections_changes(many):
    field = QtWidgets.QLineEdit(many.sections._pages["exploring"])
    field.show()
    many.sections.open_section("exploring")
    many.holder.activateWindow()
    many.settle()
    field.setFocus()
    if QtWidgets.QApplication.focusWidget() is not field:
        pytest.skip("no window has the keyboard here")
    for mode in ("stacked", "rail"):
        many.sections.set_headers(mode)
        assert QtWidgets.QApplication.focusWidget() is field
    field.deleteLater()


def test_the_handle_is_off_while_the_page_scrolls(many):
    """25/12/2026: it kept its cursor and its colour under the pointer, and moved nothing."""
    many.fill()
    many.holder.resize(400, 600)
    many.sections.set_headers("stacked")
    many.settle()
    handle = many.splitter.handle(1)
    assert many.sections.scrolled.scrolls() and not handle.isEnabled()
    many.holder.resize(400, 2400)
    many.settle()
    assert not many.sections.scrolled.scrolls() and handle.isEnabled()
    many.holder.resize(400, 600)
    many.settle()
    assert not handle.isEnabled()
    many.holder.resize(400, 2400)
    many.settle()
    many.splitter.setEnabled(False)  # the dock off for a while, made low meanwhile
    many.holder.resize(400, 600)
    many.settle()
    many.splitter.setEnabled(True)
    assert many.sections.scrolled.scrolls() and not handle.isEnabled()
    many.sections.set_headers("rails")
    many.settle()
    assert many.splitter.handle(1).isEnabled()
