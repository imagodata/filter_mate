"""The panels window: custom panels side by side in a window of their own, the same widgets as in the dock."""
import sys
import types
from pathlib import Path

import pytest

import importlib

from .test_module_tab_qt import PKG, QtCore, QtGui, QtWidgets, real_qt  # noqa: F401 - fixture

pytestmark = pytest.mark.unit
KEYS = ("module_m1", "module_m2", "module_m3")
TITLES = {"module_m1": "Zones", "module_m2": "Roads", "module_m3": "Parcels of the whole commune of the valley"}


def _app():
    return QtWidgets.QApplication.instance()


def _flush():
    app = _app()
    for _round in range(3):
        app.processEvents()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


class _Sections:
    """The rails of the dock, as SectionPanels reaches them: the pages of the upper stack, in a layout of the dock."""

    def __init__(self, contents, keys):
        self.detached = set()
        self._top_layout = QtWidgets.QVBoxLayout(contents)
        self._pages = {}
        self.opened = []
        for key in keys:
            page = QtWidgets.QWidget(contents)
            page.setObjectName("page_" + key)
            QtWidgets.QVBoxLayout(page).addWidget(QtWidgets.QLabel(key, page))
            self._top_layout.addWidget(page)
            self._pages[key] = page

    def is_open(self, _key):
        return False

    def open_top(self, key):
        self.opened.append(key)

    def release_top(self, key):
        page = self._pages.get(key)
        self._top_layout.removeWidget(page)
        return page

    def place_top(self, key):
        page = self._pages[key]
        index = [name for name in self._pages if name not in self.detached].index(key)
        self._top_layout.insertWidget(index, page)
        page.show()

    def refresh_rails(self):
        pass

    def section_shown(self, _key):
        return True


@pytest.fixture
def window_module():
    return importlib.import_module(PKG + ".ui.layout.panels_window")


@pytest.fixture
def registered():
    registry = sys.modules[PKG + ".ui.layout.section_registry"]
    for key in KEYS:
        registry.REGISTRY.add(registry.Section(key, TITLES[key], "filter_multi.png", "top", custom=True))
    yield registry.REGISTRY
    for key in KEYS:
        registry.REGISTRY.remove(key)


@pytest.fixture
def lone_window(window_module, registered):
    window = window_module.PanelsWindow(None, None)
    pages = {key: QtWidgets.QWidget() for key in KEYS}
    yield window, pages
    window.hide()
    window.deleteLater()
    for page in pages.values():
        if page.parent() is None:
            page.deleteLater()


@pytest.fixture
def setup(monkeypatch, registered):
    """A main window, its dock with EXPLORING and three custom panels, and the panels of FilterMate on it."""
    monkeypatch.setattr(sys.modules["qgis.gui"], "QgsDockWidget", QtWidgets.QDockWidget, raising=False)
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    monkeypatch.setattr(section_panels, "_save", lambda _groups: None)
    monkeypatch.setattr(section_panels, "_saved", lambda: ())
    project = types.SimpleNamespace(readEntry=lambda *_args: ("", False))  # it keeps no page under a name
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.modules.pages_store"), "QgsProject",
                        types.SimpleNamespace(instance=lambda: project))
    main = QtWidgets.QMainWindow()
    main.resize(1200, 800)
    dock = QtWidgets.QDockWidget("FilterMate", main)
    dock.setObjectName("FilterMate")
    dock.dockWidgetContents = QtWidgets.QWidget(dock)
    dock.dockWidgetContents.setObjectName("dockWidgetContents")
    dock.setWidget(dock.dockWidgetContents)
    dock._fm_sections = _Sections(dock.dockWidgetContents, ("exploring",) + KEYS)
    main.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, dock)
    panels = section_panels.SectionPanels(dock, main)
    remembered = []
    monkeypatch.setattr(panels, "_remember", lambda *_before: remembered.append(panels.windowed()))
    main.show()
    _flush()
    yield panels, dock, main, remembered
    panels.shutdown()
    _flush()
    main.close()
    main.deleteLater()
    _flush()


def _close_as_the_user(window):
    """What its close button does: the window system asks the window (its widget gets a spontaneous close event)."""
    _app().sendEvent(window.windowHandle(), QtGui.QCloseEvent())


def _pages(dock):
    return dock._fm_sections._pages


def _in_window(panels, key):
    window = panels._panels_window
    column = window.column(key)
    return column is not None and column.area.widget() is _pages(panels._dock)[key]


# --- the window alone --------------------------------------------------------------------------------------------

def test_a_column_holds_the_page_itself_under_its_title_and_gives_it_back(lone_window):
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    window.add("module_m2", pages["module_m2"])
    window.add("module_m3", pages["module_m3"], index=0)
    assert window.members == ["module_m3", "module_m1", "module_m2"]
    assert window.page("module_m1") is pages["module_m1"]
    column = window.column("module_m1")
    block = window.block_of("module_m1")
    assert column.area.widget() is pages["module_m1"] and block.title.full() == "Zones"
    assert block.title.toolTip() == "Zones" and column.header.isHidden()  # alone: its block names it, once
    # the blocks in the order of the tabs of the dock (that of the project), whatever order they came in
    assert window.block_names() == ["module_m1", "module_m2", "module_m3"] and window.splitter.indexOf(block) == 0
    assert window.take("module_m1") is pages["module_m1"]
    assert pages["module_m1"].parent() is None  # out of the column: not deleted with it
    assert window.members == ["module_m3", "module_m2"] and window.take("module_m1") is None


def test_the_two_tabs_show_the_dashboard_or_the_map_of_the_relations(lone_window):
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    window.resize(1200, 600)
    window.show()
    _flush()
    assert window.tab() == "dashboard" and window.tab_buttons["dashboard"].isChecked()
    assert window.pages.currentWidget() is window.stack and window.legend.isHidden()
    assert all(not button.isHidden() for button in window.layout_buttons.values())
    window.tab_buttons["relations"].click()
    _flush()
    assert window.tab() == "relations" and window.tab_buttons["relations"].isChecked()
    assert not window.tab_buttons["dashboard"].isChecked()
    assert window.pages.currentWidget() is window.relations and window.relations.isVisible()
    assert window.legend.isVisible() and window.more_button.isHidden()
    assert all(button.isHidden() for button in window.layout_buttons.values())
    # The map changes nothing: the actions on the panels and what waits for Filter are those of the dashboard
    assert all(button.isHidden() for button in window.action_buttons.values()) and window.notes.isHidden()
    assert window.legend.geometry().right() > window.bar.width() - 60  # its legend at the right of the banner
    assert window.page("module_m1") is pages["module_m1"]  # its panels stay where they are under the map
    window.set_layout("columns")  # columns or the page decided under the map: its menu stays out of the banner
    window.set_layout("grid")
    _flush()
    assert window.more_button.isHidden() and window.tab() == "relations"
    window.show_tab("dashboard")
    _flush()
    assert window.tab() == "dashboard" and window.legend.isHidden() and not window.relations.isVisible()
    assert all(button.isVisible() for button in window.layout_buttons.values())
    assert all(button.isVisible() for button in window.action_buttons.values()) and window.notes.isVisible()
    assert window.more_button.isVisible() == window.shows_board() and window.tab_gap.isHidden()


def test_the_name_of_the_window_leaves_the_banner_to_its_tabs_when_it_is_narrow(lone_window, window_module):
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    window.resize(window_module.HEADING_FROM, 500)
    window.show()
    _flush()
    assert window.heading.isVisible() and window.windowTitle() == window.heading.text()
    window.resize(window_module.HEADING_FROM - 1, 500)
    _flush()
    assert window.heading.isHidden() and all(tab.isVisible() for tab in window.tab_buttons.values())
    window.resize(window_module.HEADING_FROM + 200, 500)
    _flush()
    assert window.heading.isVisible()


def test_a_tab_is_cut_rather_than_widen_the_banner(lone_window):
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    tabs = window.tab_buttons
    least = window.bar.minimumSizeHint().width()
    assert all(tab.minimumSizeHint().width() <= tab.LEAST < tab.sizeHint().width() for tab in tabs.values())
    window.resize(least + 400, 400)
    window.show()
    _flush()
    assert [tab.shown_text() for tab in tabs.values()] == ["Dashboard", "Relations"]
    window.resize(least, 400)  # as narrow as its banner lets it be
    _flush()
    assert all(tab.shown_text().endswith("\u2026") and tab.shown_text() != tab.text() for tab in tabs.values())
    assert all(tab.toolTip() for tab in tabs.values())
    tabs["relations"].grab()  # drawn cut without a fault


def test_columns_grid_and_map_show_their_drawing_when_the_banner_lacks_the_room_for_their_word(lone_window):
    # 23/12/2026: at the width the window opened at, the three buttons read « … », « … », « … »
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    buttons = [window.layout_buttons["columns"], window.layout_buttons["grid"], window.map_button]
    assert [button.glyph for button in buttons] == ["columns", "grid", "map"]
    least = window.bar.minimumSizeHint().width()
    window.resize(least + 600, 400)
    window.show()
    _flush()
    assert [button.shown_text() for button in buttons] == ["Columns", "Grid", "Map"]
    assert not any(button.shows_glyph() for button in buttons)
    assert all(button.tip() == button.toolTip() for button in buttons)
    # Together: the longest word cut alone, the three of them drawn (review of 24/12/2026: « Columns » drawn beside
    # « Grid » and « Map » written read as two kinds of buttons, and under Qt 6 it was so at the least width)
    assert all(button.mates == tuple(buttons) for button in buttons)
    width = next((wide for wide in range(least + 600, least, -4) if (window.resize(wide, 400) or _flush() or True)
                  and any(button._cut()[1] for button in buttons)), None)
    assert width is not None
    assert all(button.shows_glyph() and button.shown_text() == "" for button in buttons), [
        (button.width(), button._cut()[1]) for button in buttons]
    window.resize(least, 400)  # as narrow as its banner lets it be
    _flush()
    assert all(button.shows_glyph() and button.shown_text() == "" for button in buttons), [
        (button.width(), button.shown_text()) for button in buttons]
    assert all(button.width() >= button.GLYPH + 8 for button in buttons)  # the room of its drawing
    # its word, that the drawing stands for, said first by its tooltip; a screen reader still reads it
    assert [button.tip().split(" \u2014 ")[0] for button in buttons[:2]] == ["Columns", "Grid"]
    assert all(button.toolTip() and button.text() for button in buttons)
    drawn = []
    for button in buttons:
        image = button.grab().toImage()
        ground = image.pixelColor(2, image.height() // 2)
        middle = [image.pixelColor(x, y) for x in range(image.width() // 2 - 8, image.width() // 2 + 8)
                  for y in range(image.height() // 2 - 8, image.height() // 2 + 8)]
        drawn.append(sum(1 for colour in middle if colour != ground))
    assert all(count >= 20 for count in drawn), drawn  # something is drawn in its middle, not an empty button
    assert window.tab_buttons["dashboard"].glyph == "" and not window.tab_buttons["dashboard"].shows_glyph()
    # « Done », while the page is edited: its word while it fits (the fonts of Qt 6 leave it at the least width), a
    # check mark rather than « … » when it is cut; alone, it follows no other button
    done = window.edit_button
    assert done.glyph == "done" and tuple(done.mates) == ()
    window.say_editing(True)
    _flush()
    assert done.isVisible() and done.shows_glyph() == done._cut()[1]
    done.setFixedWidth(done.GLYPH + 8)  # the room of its drawing, less than its word in any font: cut for sure
    _flush()
    assert done.shows_glyph() and done.shown_text() == "" and done.tip().startswith("Done"), (
        done.width(), done.fontMetrics().horizontalAdvance("Done"))
    done.grab()
    done.setMinimumWidth(0)
    done.setMaximumWidth(16777215)
    window.resize(least + 900, 400)
    _flush()
    assert done.shown_text() == "Done" and not done.shows_glyph()


def _ink(button):
    """How light what the icon of ``button`` draws is (0 black, 255 white), while it can be clicked."""
    image = button.icon().pixmap(QtCore.QSize(32, 32), QtGui.QIcon.Mode.Normal).toImage()
    inks = [image.pixelColor(x, y) for x in range(image.width()) for y in range(image.height())]
    drawn = [ink.lightness() for ink in inks if ink.alpha() > 200]
    return sum(drawn) / len(drawn) if drawn else None


def _contrast(button):
    """How far the lines of the icon of ``button`` are from its ground, as drawn (0 none, 255 black on white)."""
    image = button.grab().toImage()
    middle, reach = image.rect().center(), button.iconSize().width() // 2
    lights = [image.pixelColor(x, y).lightness() for x in range(middle.x() - reach, middle.x() + reach)
              for y in range(middle.y() - reach, middle.y() + reach)]
    ground = sorted(lights)[len(lights) // 2]  # the icon is made of lines: the ground is most of its square
    return max(abs(light - ground) for light in lights)


@pytest.fixture
def dressed_dock(monkeypatch):
    """The dock with the row of tabs: its Filter is the main button, written, its icon small and white on its blue
    ground (ui/layout/main_action.py); its icons are those of the icon manager."""
    svg = importlib.import_module(QtCore.__name__.split(".")[0] + ".QtSvg")
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtSvg", svg)
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.styles.mockup_design"), "_ICON_CACHE", {})
    icon_module = importlib.import_module(PKG + ".ui.styles.icon_manager")
    monkeypatch.setattr(icon_module, "QAbstractButton", QtWidgets.QAbstractButton)
    main_action = importlib.import_module(PKG + ".ui.layout.main_action")
    monkeypatch.setattr(main_action, "nothing_to_filter", lambda: False)

    class Dock(QtWidgets.QWidget):
        window = None

        def findChildren(self, *args):  # noqa: N802 - Qt name
            """As that of FilterMate: what the panels window holds with its own (filter_mate_dockwidget.py)."""
            return super().findChildren(*args) + (self.window.findChildren(*args) if self.window else [])

    dock = Dock()
    dock.frame_actions = QtWidgets.QFrame(dock)
    layout = QtWidgets.QHBoxLayout(dock.frame_actions)
    dock._icon_manager = icon_module.IconManager(dock)
    dock._icon_manager._initialized = True
    for name, file_name in (("pushButton_action_filter", "filter.png"), ("pushButton_action_export", "export.png"),
                            ("pushButton_action_undo_filter", "undo.png"),
                            ("pushButton_action_redo_filter", "redo.png"),
                            ("pushButton_action_unfilter", "unfilter.png")):
        button = QtWidgets.QPushButton(dock.frame_actions)
        button.setObjectName(name)
        button.setIconSize(QtCore.QSize(22, 22))
        dock._icon_manager.set_button_icon(button, file_name)
        setattr(dock, name, button)
        layout.addWidget(button)
    dock._fm_sections = types.SimpleNamespace(view=types.SimpleNamespace(on=True), bottom_key=lambda: "filtering",
                                              _open_in_stack=lambda _key: False)
    dock.main = main_action.MainAction(types.SimpleNamespace(
        dockwidget=dock, get_position=lambda: "top", _get_button_height=lambda: 34, _get_icon_size=lambda: 22))
    dock.main.sync()
    yield dock
    dock.deleteLater()


def test_the_filter_of_the_banner_is_read_when_it_can_be_clicked_in_both_themes(window_module, dressed_dock):
    """White on white, and smaller than the three others, once choices waited for it: it had the icon of the main
    button of the dock (seen on 27/12/2026). A theme changed with the window open is that of its icons too."""
    main_filter = dressed_dock.pushButton_action_filter
    assert _ink(main_filter) > 230 and main_filter.iconSize().width() == 16  # white, small: made for its blue ground
    window = window_module.PanelsWindow(None, dressed_dock)
    try:
        dressed_dock.window = window
        actions = window.action_buttons
        steps = [window.edit_actions["undo"], window.edit_actions["redo"]]
        assert {(button.iconSize().width(), button.iconSize().height()) for button in actions.values()} == {(22, 22)}
        assert len({button.sizeHint().height() for button in actions.values()}) == 1
        assert not any(button.text() for button in actions.values())
        for button in list(actions.values()) + steps:
            assert _ink(button) < 100, button.objectName()  # dark, on the light ground of the banner
        for theme, readable in (("dark", lambda ink: ink > 150), ("default", lambda ink: ink < 100)):
            dressed_dock._icon_manager.on_theme_changed(theme)
            dressed_dock.main.sync(True)
            for button in list(actions.values()) + steps:
                assert readable(_ink(button)), (theme, button.objectName(), _ink(button))
            assert {button.iconSize().width() for button in actions.values()} == {22}
    finally:
        window.deleteLater()


@pytest.mark.parametrize("qgis", ["#efefef", "#2b2b2b"])
@pytest.mark.parametrize("theme", ["default", "dark"])
def test_the_ground_of_the_actions_is_of_the_theme_of_the_icons_not_of_qgis(window_module, dressed_dock, theme, qgis):
    """The buttons drew the ground of the palette of QGIS: with FilterMate alone in the dark theme, white on white."""
    dressed_dock._icon_manager.on_theme_changed(theme)
    root = Path(__file__).resolve().parents[4] / "resources" / "styles"
    design = importlib.import_module(PKG + ".ui.styles.mockup_design")
    window = window_module.PanelsWindow(None, dressed_dock)
    try:
        palette = QtGui.QPalette(QtGui.QColor(qgis))  # the others of its colours worked out from it
        window.setPalette(palette)
        window.contents.setStyleSheet(design.apply_tokens((root / "mockup.qss").read_text(encoding="utf-8"),
                                                          theme == "dark"))
        window.resize(1200, 600)
        window.show()
        for button in window.edit_actions.values():
            button.show()
        _flush()
        for button in list(window.action_buttons.values()) + [window.edit_actions["undo"], window.edit_actions["redo"]]:
            button.setEnabled(True)
            assert _contrast(button) > 120, (button.objectName(), _contrast(button))
        # as high as one another, and never squeezed under what their icon asks
        undo = window.action_buttons["undo"]
        assert {button.height() for button in window.action_buttons.values()} == {undo.sizeHint().height()}
        assert undo.height() >= undo.iconSize().height() + 4
    finally:
        window.hide()
        window.deleteLater()


def test_a_long_title_is_cut_rather_than_widen_its_column(lone_window):
    window, pages = lone_window
    for key in ("module_m3", "module_m1", "module_m2"):
        window.add(key, pages[key])
    window.resize(window.minimumSizeHint().width(), 300)  # three columns in the width of the banner
    window.show()
    _flush()
    title = window.block_of("module_m3").title
    assert title.sizePolicy().horizontalPolicy() == QtWidgets.QSizePolicy.Policy.Ignored
    assert title.text() != TITLES["module_m3"] and title.text().endswith("\u2026")
    assert title.fontMetrics().horizontalAdvance(title.text()) <= title.width()
    assert title.full() == TITLES["module_m3"] and title.toolTip() == TITLES["module_m3"]


def test_a_column_is_never_narrower_than_its_page(lone_window):
    window, pages = lone_window
    page = pages["module_m1"]
    QtWidgets.QVBoxLayout(page).addWidget(QtWidgets.QLabel("x", page))
    page.layout().itemAt(0).widget().setMinimumWidth(300)
    window.add("module_m1", page)
    window.add("module_m2", pages["module_m2"])
    window.resize(400, 300)
    window.show()
    _flush()
    column = window.column("module_m1")
    assert column.area.minimumWidth() >= 300 and column.width() >= 300
    assert not column.area.horizontalScrollBar().isVisible()
    page.layout().itemAt(0).widget().setMinimumWidth(360)  # a wider row: the column follows
    _flush()
    assert column.area.minimumWidth() >= 360


def test_the_blocks_keep_the_order_of_the_tabs_and_fill_the_window(lone_window):
    window, pages = lone_window
    for key in KEYS:
        window.add(key, pages[key])
    window.resize(1300, 500)
    window.show()
    _flush()
    window.set_order(["module_m2", "module_m3"])
    assert window.members == ["module_m2", "module_m3", "module_m1"]
    assert window.block_names() == ["module_m1", "module_m2", "module_m3"]  # the order of the tabs of the dock
    # the widths of the columns of a layout of before the blocks: read without fault, the blocks keep theirs
    assert not window.set_sizes([100, 200])
    assert window.set_sizes([100, 200, 300])
    sizes = window.sizes()
    viewport = window.columns_scroll.viewport().width()
    assert len(sizes) == 3 and sum(sizes) + 2 * window.splitter.handleWidth() == viewport  # the window filled
    assert max(sizes) - min(sizes) <= 2  # three blocks that ask the same: alike


def test_its_buttons_and_its_title_ask_the_panels_what_to_do(lone_window):
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    back, menus = [], []
    window.back_asked.connect(back.append)
    window.menu_asked.connect(lambda key, place: menus.append((key, place)))
    column, block = window.column("module_m1"), window.block_of("module_m1")
    assert block.back.toolTip() == "Bring back to the dock"
    block.back.click()
    column.header.customContextMenuRequested.emit(QtCore.QPoint(3, 3))  # the line of a half: the menu of its chip
    assert back == [["module_m1"]] and menus and menus[0][0] == "module_m1"


def test_full_screen_by_its_button_or_f11_and_escape_leaves_it(lone_window):
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    window.show_as(QtCore.QRect(40, 50, 700, 400), False, False)
    _flush()
    assert window.full_button.toolTip() == "Full screen (F11)"
    window.full_button.click()
    _flush()
    assert window.full_screen() and window.full_button.inward
    assert window.full_button.toolTip() == "Leave full screen (Esc)"
    assert window.normal_geometry() == QtCore.QRect(40, 50, 700, 400)
    escape = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Escape,
                             QtCore.Qt.KeyboardModifier.NoModifier)
    _app().sendEvent(window, escape)
    _flush()
    assert not window.full_screen() and not window.full_button.inward
    window.toggle_full_screen()
    _flush()
    assert window.full_screen()
    window.toggle_full_screen()
    _flush()
    assert not window.full_screen()
    shortcut_class = getattr(QtGui, "QShortcut", None) or QtWidgets.QShortcut
    keys = [shortcut.key().toString() for shortcut in window.findChildren(shortcut_class)]
    assert "F11" in keys


def test_closed_by_the_user_it_says_so(lone_window):
    """Its close button: the window system asks (a spontaneous event). The application closing every window (QGIS
    quits, QApplication.closeAllWindows) is not the user: said apart."""
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    window.show()
    _flush()
    closed = []
    window.closed_by_user.connect(lambda: closed.append("user"))
    window.closed_by_application.connect(lambda: closed.append("application"))
    _close_as_the_user(window)
    assert closed == ["user"]
    window.show()
    _flush()
    window.close()
    assert closed == ["user", "application"]


def test_what_a_column_was_given_besides_its_page_waits_in_the_dock(lone_window):
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    bar = QtWidgets.QWidget()
    window.box_layout("module_m1").addWidget(bar)
    home = QtWidgets.QWidget()
    window.dock = type("Dock", (), {"dockWidgetContents": home})()
    window.take("module_m1")
    assert bar.parent() is home and bar.isHidden()
    home.deleteLater()


# --- with the dock: the same widgets, moved -----------------------------------------------------------------------

def test_a_panel_opens_in_the_window_with_its_own_widgets_and_comes_back(setup):
    panels, dock, _main, remembered = setup
    page = _pages(dock)["module_m1"]
    assert panels.to_window("module_m1")
    window = panels._panels_window
    assert window.isVisible() and window.parent() is _main
    assert _in_window(panels, "module_m1") and panels.in_window("module_m1")
    assert panels.panel("module_m1") is None and panels.windowed() == ("module_m1",)
    assert "module_m1" in dock._fm_sections.detached and remembered == [("module_m1",)]
    assert window.contents.objectName() == "dockWidgetContents"  # the style sheet of the dock reaches it
    assert panels.attach("module_m1")
    assert page.parent() is dock.dockWidgetContents and not page.isHidden()
    assert "module_m1" not in dock._fm_sections.detached
    assert not window.isVisible()  # with no panel left, it closes
    assert panels.windowed() == ()


def test_the_first_time_the_window_opens_wide_on_its_page_and_a_column_per_panel_in_columns(setup, monkeypatch):
    # Chosen by Simon on 23/12/2026: on its page, 70 % of the screen of QGIS (it opened 480 px wide, one column)
    rules = importlib.import_module(PKG + ".core.modules.panels_window")
    panels, _dock, _main, _remembered = setup
    monkeypatch.setattr(panels, "_screens", lambda: ([(0, 0, 1920, 1040)], 0))
    assert panels.to_window("module_m1")
    window = panels._panels_window
    _flush()
    assert window.chosen_layout == "grid" and window.width() == int(1920 * rules.GRID_SHARE)
    assert window.height() == int(1040 * rules.HEIGHT_SHARE)
    assert panels.attach("module_m1")
    _flush()
    # a place kept is kept: the user set it
    panels._window_memory["geometry"] = [100, 80, 900, 500]
    assert panels.to_window("module_m1")
    _flush()
    assert (window.width(), window.height()) == (900, 500)
    assert panels.attach("module_m1")
    _flush()
    # in columns, as before: a column per panel
    panels._window_memory.pop("geometry", None)
    window.set_layout("columns")
    assert panels.to_window("module_m1")
    _flush()
    assert rules.MIN_WIDTH <= window.width() < 700  # no narrower than its banner lets it be
    assert panels.attach("module_m1")
    _flush()
    # its page chosen, a layout session on its panels: it shows them in columns, and opens as wide as columns
    # (review of 24/12/2026: it opened 70 % wide on one column)
    window.set_layout("grid")
    window.dock._fm_layout_editor = types.SimpleNamespace(editing=True, closed=False, editing_host=None,
                                                          edits_window=lambda: False, is_editing=lambda key: True)
    assert window.board.page_chosen() is False
    assert panels.to_window("module_m1")
    _flush()
    assert rules.MIN_WIDTH <= window.width() < 700
    window.dock._fm_layout_editor = None
    assert window.board.page_chosen() is True


def test_a_section_of_filtermate_and_the_last_one_of_the_dock_stay(setup):
    panels, _dock, _main, _remembered = setup
    assert not panels.to_window("exploring")
    assert panels.all_to_window() == list(KEYS)  # EXPLORING stays in the dock
    assert panels.windowed() == KEYS
    assert not panels.to_window("module_m1")  # already there


def test_every_panel_goes_in_one_step(setup):
    panels, _dock, _main, remembered = setup
    panels.all_to_window()
    assert remembered == [KEYS]
    assert all(_in_window(panels, key) for key in KEYS)


def test_never_in_the_window_and_in_a_panel_of_qgis_at_once(setup):
    panels, dock, _main, _remembered = setup
    page = _pages(dock)["module_m2"]
    panels.all_to_window()
    assert panels.detach("module_m2")
    assert panels.windowed() == ("module_m1", "module_m3")
    holder = panels.panel("module_m2")
    assert holder is not None and holder.page("module_m2") is page
    assert panels._panels_window.column("module_m2") is None
    assert panels.to_window("module_m2", index=1)  # by way of the dock
    assert panels.panel("module_m2") is None and panels.windowed() == ("module_m1", "module_m2", "module_m3")
    assert _in_window(panels, "module_m2") and holder not in panels._panels


def test_the_menu_of_a_panel_offers_the_window_then_the_dock(setup):
    panels, _dock, _main, _remembered = setup
    menu = panels.build_menu("module_m1", None)
    assert {"action_section_window", "action_section_window_all"} <= {action.objectName() for action in menu.actions()}
    panels.to_window("module_m1")
    menu = panels.build_menu("module_m1", None)
    texts = {action.objectName(): action.text() for action in menu.actions()}
    assert texts["action_section_attach"] == "Bring back to the dock"
    assert "action_section_window" not in texts
    menu = panels.build_menu("module_m2", None)
    action = next(action for action in menu.actions() if action.objectName() == "action_section_window_all")
    assert action.text() == "Open all panels in the panels window"
    action.trigger()
    assert panels.windowed() == KEYS


def test_closed_by_the_user_its_panels_come_back_to_the_dock(setup):
    panels, dock, _main, remembered = setup
    panels.all_to_window()
    window = panels._panels_window
    _flush()
    _close_as_the_user(window)
    assert panels.windowed() == KEYS  # not during the close event
    _flush()
    assert panels.windowed() == () and remembered[-1] == ()
    assert [dock._fm_sections._top_layout.itemAt(index).widget().objectName() for index in range(4)] == [
        "page_exploring", "page_module_m1", "page_module_m2", "page_module_m3"]


def test_a_window_narrowed_to_the_width_of_a_column_stays_so(setup, monkeypatch):
    """26/12/2026: a column a panel is what the window opened with before 24/12, when nobody had chosen it: it was
    widened at each opening. The project says now that the user sized it."""
    panels, _dock, _main, _remembered = setup
    monkeypatch.setattr(panels, "_screens", lambda: ([(0, 0, 1920, 1040)], 0))
    high = int(1040 * 0.8)

    def shown(state):
        panels.restore_window(None)
        panels.forget_window()
        panels.restore_window(state)
        _flush()
        return panels._panels_window

    old = {"members": ["module_m1"], "geometry": [580, 104, 760, high], "layout": "grid"}  # where it opened, untouched
    window = shown(old)
    wide = window.width()
    assert wide == 1344 and panels.window_state()["sized"] is False  # as it opens now: nobody chose that size either
    window.resize(760, high)
    _flush()
    kept = panels.window_state()
    assert kept["sized"] is True and kept["geometry"][2:] == [760, high]
    window = shown(kept)
    assert (window.width(), window.height()) == (760, high)
    assert panels.window_state()["sized"] is True  # not sized again since: said all the same
    assert shown(old).width() == wide and panels.window_state()["sized"] is False  # another project
    panels._window_shown = ()  # a move or a resize as it opens: with what size is not known yet
    panels._keep_window_place()
    assert panels.window_state()["sized"] is False
    narrowed = dict(old, geometry=[288, 104, 760, high])  # by its right side, before the project said so
    assert shown(narrowed).width() == 760 and "sized" not in panels.window_state()  # worked out, not known
    moved = panels.window_state()
    moved.update(geometry=[60, 40, 760, high], sized=False)  # opened in columns, carried, then on its page
    assert shown(moved).width() == wide
    gone = dict(old, geometry=[9000, 104, 760, high])  # its screen gone: as wide as it opens now, for good
    assert shown(gone).width() == wide and panels.window_state()["sized"] is False
    panels.restore_window(None)
    panels.forget_window()
    panels.restore_window(dict(kept, members=[]))  # not opened: a step of a layout session put back, then another
    assert panels._window_memory["sized"] is True
    panels.restore_window(dict(old, members=[]))
    assert panels._window_memory["geometry"] == old["geometry"] and "sized" not in panels._window_memory


def test_its_layout_is_said_and_put_back(setup):
    panels, _dock, _main, _remembered = setup
    assert panels.window_state() is None  # never used: nothing for the project
    panels.all_to_window()
    window = panels._panels_window
    window.set_order(["module_m3", "module_m1", "module_m2"])
    # The widths the user gave two blocks (a handle dragged between them): what the window keeps of them
    window.set_adjustments({"widths": {"module_m3": 520, "module_m1": 300}}, by_user=True)
    # The tiles of its page as the user set them (the head of a panel, a widget): kept with the layout too
    page = {"columns": 12, "items": {"head:module_m1": [0, 0, 6, 2], "m1.w1": [6, 0, 6, 4]}}
    window.set_grid(page, by_user=True)
    panels._note_widths()
    state = panels.window_state()
    assert state["members"] == ["module_m3", "module_m1", "module_m2"]
    assert len(state["sizes"]) == 3 and state["zones"]["widths"] == {"module_m3": 520, "module_m1": 300}
    assert state["grid"] == page and window.is_set()
    assert len(state["geometry"]) == 4 and state["full_screen"] is False
    panels.attach_all(remember=False)
    assert panels.windowed() == () and not window.isVisible()
    came = panels.restore_window(state)
    assert came == ["module_m3", "module_m1", "module_m2"] and window.members == came
    assert window.isVisible() and window.adjustments["widths"] == {"module_m3": 520, "module_m1": 300}
    assert window.grid_items == {"head:module_m1": (0, 0, 6, 2), "m1.w1": (6, 0, 6, 4)}
    window.resize(1600, 700)  # room enough for them (narrower, a width set gives way)
    _flush()
    assert [window.block_of(key).width() for key in ("module_m3", "module_m1")] == [520, 300]
    # A layout without the window: its panels back in the dock.
    assert panels.restore_window(None) == [] and panels.windowed() == ()


def test_a_panel_deleted_takes_the_place_and_the_width_of_its_block_along(setup):
    """Review of 19/12/2026: the places and the widths of the blocks were never pruned, a panel deleted then made
    again under the same name (the first free one) took those of the one before; past 512 widths, a new one was
    lost."""
    panels, dock, _main, _remembered = setup
    panels.all_to_window()
    window = panels._panels_window
    window.set_adjustments({"blocks": ["module_m3", "module_m1"], "widths": {"module_m3": 520, "module_m1": 300},
                            "order": ["m3.w1"]}, by_user=True)
    panels.forget_panels(["module_m3"])
    assert window.adjustments == {"blocks": ["module_m1"], "widths": {"module_m1": 300}, "order": ["m3.w1"]}
    assert panels.window_state()["zones"] == window.adjustments  # what the project keeps follows it
    window.set_adjustments(dict(window.adjustments, widths={"module_m1": 300, "module_m2": 400}), by_user=True)
    # Written with the project: of the panels and the widgets it still has
    dock._fm_modules = types.SimpleNamespace(_tabs={"m1": types.SimpleNamespace(_rows={"m1.w1": {}})})
    assert panels.window_state()["zones"] == {"blocks": ["module_m1"], "widths": {"module_m1": 300}}


def test_a_tile_follows_its_widget_to_another_panel_and_the_page_kept_is_of_the_widgets_still_there(setup):
    """Lot 6d: a widget gone to another panel keeps its tile under its new id, never the tile of a widget deleted
    that had this id; what the project keeps of the page is of the widgets, the panels and the map it still has."""
    panels, dock, _main, _remembered = setup
    panels.all_to_window()
    window = panels._panels_window
    page = {"columns": 12, "items": {"head:module_m1": [0, 0, 6, 2], "m1.w1": [6, 0, 6, 4], "m2.w1": [0, 2, 3, 4],
                                     "map": [6, 4, 6, 8]}}
    window.set_grid(page, by_user=True)
    panels.follow_rows({"m1.w1": "m2.w1"})  # m2.w1 was deleted, m1.w1 took its id there
    assert window.grid_items["m2.w1"] == (6, 0, 6, 4) and "m1.w1" not in window.grid_items
    assert panels._window_memory["grid"]["items"]["m2.w1"] == [6, 0, 6, 4]  # what the project keeps follows it
    # What the zones kept of it follows it too, not what they kept of the widget deleted
    window.set_adjustments({"tiles": {"m1.w4": {"span": 2}, "m2.w4": {"span": 1}}, "order": ["m2.w4", "m1.w4"]},
                           by_user=True)
    panels.follow_rows({"m1.w4": "m2.w4"})
    assert window.adjustments["tiles"] == {"m2.w4": {"span": 2}} and window.adjustments["order"] == ["m2.w4"]
    # The window closed: what it keeps follows all the same
    panels.attach_all(remember=False)
    panels._panels_window = None
    try:
        panels.follow_rows({"m2.w1": "m3.w1"})
        assert panels._window_memory["grid"]["items"]["m3.w1"] == [6, 0, 6, 4]
    finally:
        panels._panels_window = window
    # Written with the project: of the widgets and the panels it still has, and the map
    dock._fm_modules = types.SimpleNamespace(_tabs={"m1": types.SimpleNamespace(_rows={"m3.w1": {}})})
    panels._window_memory["grid"] = {"columns": 12, "items": {"head:module_m1": [0, 0, 6, 2], "m3.w1": [6, 0, 6, 4],
                                                               "m2.w7": [0, 2, 3, 4], "head:module_m9": [0, 6, 6, 2],
                                                               "map": [6, 4, 6, 8]}}
    window.set_grid(panels._window_memory["grid"])
    assert set(panels.window_state()["grid"]["items"]) == {"head:module_m1", "m3.w1", "map"}


def test_ctrl_z_while_the_page_is_edited_is_a_step_of_the_page(setup, monkeypatch):
    panels, _dock, _main, _remembered = setup
    assert panels.page_step("undo") is False  # no window
    panels.all_to_window()
    window = panels._panels_window
    _flush()
    assert panels.page_step("undo") is False  # not edited: the keys do what they do
    steps = []
    window.board.editing = True
    monkeypatch.setattr(window.board, "page_undo", lambda: steps.append("undo"))
    monkeypatch.setattr(window.board, "page_redo", lambda: steps.append("redo"))
    monkeypatch.setattr(QtWidgets.QApplication, "activeWindow", staticmethod(lambda: window))
    assert panels.page_step("undo") is True and panels.page_step("redo") is True and steps == ["undo", "redo"]
    monkeypatch.setattr(QtWidgets.QApplication, "activeWindow", staticmethod(lambda: None))
    monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda: None))
    assert panels.page_step("undo") is False  # the keyboard elsewhere
    window.board.editing = False


def test_the_button_of_a_block_brings_its_panels_back_in_one_step_of_the_layout(setup):
    """Review of 19/12/2026: a duo brought back from its block was two steps of the layout, one for each half."""
    panels, _dock, _main, remembered = setup
    panels.all_to_window()
    remembered.clear()
    panels._panels_window.back_asked.emit(["module_m1", "module_m2"])
    assert remembered == [("module_m3",)]


def test_a_layout_naming_a_panel_the_dock_has_not_moves_the_others(setup):
    panels, _dock, _main, _remembered = setup
    state = {"members": ["module_m9", "module_m2", "module_m2", "exploring"], "sizes": [], "geometry": [0, 0, 600, 400]}
    assert panels.restore_window(state) == ["module_m2"]
    assert panels.windowed() == ("module_m2",)


def test_where_it_stood_is_forgotten_with_its_project(setup):
    panels, _dock, _main, _remembered = setup
    panels.to_window("module_m1")
    panels.attach_all(remember=False)
    assert panels.window_state() is not None  # closed, it opens there again
    panels.forget_window()
    assert panels.window_state() is None


def test_the_window_follows_the_dock_closed_and_shown_again(setup):
    panels, dock, _main, _remembered = setup
    panels.to_window("module_m1")
    window = panels._panels_window
    dock.close()
    _flush()
    assert not window.isVisible() and panels.windowed() == ("module_m1",)
    dock.show()
    _flush()
    assert window.isVisible()


def test_unloaded_nothing_is_left_behind(setup):
    panels, dock, _main, _remembered = setup
    panels.all_to_window()
    window = panels._panels_window
    destroyed = []
    window.destroyed.connect(lambda *_args: destroyed.append(True))
    panels.shutdown()
    _flush()
    assert destroyed == [True] and panels._panels_window is None
    for key in KEYS:
        assert _pages(dock)[key].parent() is dock.dockWidgetContents
    assert not [widget for widget in _app().topLevelWidgets() if widget.objectName() == "FilterMatePanelsWindow"]


def test_closed_by_the_application_its_panels_stay_and_it_comes_back(setup):
    """QGIS closing every window, its quitting then canceled: the panels were not sent back to the dock, and the
    window is there again, where it was."""
    panels, _dock, main, _remembered = setup
    panels.all_to_window()
    window = panels._panels_window
    _flush()
    window.close()
    assert not window.isVisible() and panels.windowed() == KEYS
    _flush()
    assert panels.windowed() == KEYS and window.isVisible() and main.isVisible()


def test_a_panel_asked_for_brings_the_dashboard_back_over_the_map_of_the_relations(setup):
    panels, dock, _main, _remembered = setup
    assert panels.to_window("module_m1")
    window = panels._panels_window
    window.show_tab("relations")
    panels.raise_panel("module_m1")  # opened by the agent, a session, a project: the user keeps the map
    assert window.tab() == "relations"
    panels.raise_panel("module_m1", by_user=True)  # its chip clicked
    assert window.tab() == "dashboard"
    window.show_tab("relations")
    assert panels.to_window("module_m2")  # another panel sent to the window, from its menu
    assert window.tab() == "dashboard"
    window.show_tab("relations")
    panels.show_dashboard("module_m3")  # a layout session on a panel of the dock: the window keeps its map
    assert window.tab() == "relations"
    panels.show_dashboard("module_m2")  # on one of its panels: its rows in view
    assert window.tab() == "dashboard"
    window.show_tab("relations")
    dock.close()  # the window goes with the dock
    _flush()
    assert not window.isVisible() and window.tab() == "relations"
    panels.raise_panel("module_m1", by_user=True)  # asked for meanwhile: on its panels when the dock is back
    assert window.tab() == "dashboard"
    dock.show()
    _flush()
    assert window.isVisible() and window.tab() == "dashboard"
    window.show_tab("relations")
    for key in ("module_m1", "module_m2"):
        panels.attach(key)
    assert not window.isVisible() and window.tab() == "dashboard"  # emptied: on its panels the next time


def test_over_the_map_of_the_relations_the_keys_of_the_panels_act_on_none(setup, monkeypatch):
    panels, dock, _main, _remembered = setup
    assert panels.to_window("module_m1")
    window = panels._panels_window
    window.set_layout("columns")
    inside = [window.tab_buttons["relations"]]
    monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda: inside[0]))
    assert panels.zones_focus() is False  # its columns: Ctrl+Z, Ctrl+Y and Ctrl+Shift+E as in the dock
    window.show_tab("relations")
    assert panels.zones_focus() is None  # over the map, which changes nothing: on no panel
    inside[0] = dock
    assert panels.zones_focus() is False  # the keyboard elsewhere: as in the dock
    window.show_tab("dashboard")
    inside[0] = window.tab_buttons["relations"]
    assert panels.zones_focus() is False


def test_activated_the_window_decides_nothing_and_it_shows_without_the_focus(setup):
    """Filter in the window names its panels (its banner): the activation of the window chooses none of them. Shown by
    itself (a project, Undo, the dock shown again), it does not take the focus from QGIS."""
    panels, dock, _main, _remembered = setup
    opened = []
    dock._fm_modules = type("Modules", (), {"section_opened": lambda _self, key: opened.append(key)})()
    panels.all_to_window()
    window = panels._panels_window
    _app().sendEvent(window, QtCore.QEvent(QtCore.QEvent.Type.WindowActivate))
    assert opened == [] and not hasattr(window, "focused")
    assert window.testAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)


# --- its map --------------------------------------------------------------------------------------------------------

class FakeCanvas(QtWidgets.QWidget):
    """What the map of the window asks of a canvas of QGIS: frozen or not, drawn again, a view taken; every key
    taken, as a canvas of QGIS with a map tool takes them (QgsMapCanvas.keyPressEvent)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.frozen, self.drawn, self.views, self.keys = False, 0, [], []

    def keyPressEvent(self, event):  # noqa: N802 - Qt name
        self.keys.append(event.key())
        event.accept()

    def freeze(self, frozen):
        self.frozen = frozen

    def refresh(self):
        self.drawn += 1

    def setDestinationCrs(self, crs):  # noqa: N802 - QGIS name
        self.views.append(("crs", crs))

    def setRotation(self, angle):  # noqa: N802 - QGIS name
        self.views.append(("rotation", angle))

    def setExtent(self, extent):  # noqa: N802 - QGIS name
        self.views.append(("extent", extent))


QGIS_MAP = types.SimpleNamespace(crs="EPSG:2154", rotation=0.0, extent="the extent of QGIS")


def fake_map(window):
    """The canvases the map of ``window`` makes, and those it lets go: fakes, without QGIS."""
    made, let_go = [], []

    def make(owner):
        canvas = FakeCanvas(owner)
        made.append(canvas)
        return canvas, lambda: let_go.append(canvas)

    window.window_map.make = make
    window.window_map.main = lambda: QGIS_MAP
    window.window_map.view = lambda main: (main.crs, main.rotation, main.extent)
    return made, let_go


def _notes(window):
    return [label.text() for label in window.notes.findChildren(QtWidgets.QLabel)]


def test_the_map_is_hidden_until_the_user_shows_it_from_the_banner_of_the_dashboard(lone_window):
    window, pages = lone_window
    made, _let_go = fake_map(window)
    window.add("module_m1", pages["module_m1"])
    window.resize(1200, 600)
    window.show()
    _flush()
    button = window.map_button
    assert button.objectName() == "pushButton_panels_window_map" and button.text() == "Map"
    assert not window.map_shown and not button.isChecked() and button.isVisible()
    assert window.window_map.isHidden() and made == []  # no canvas is made for a map never shown
    assert button.toolTip() == "Show the map in this window" and button.accessibleName() == button.toolTip()
    window.show_tab("relations")
    _flush()
    assert button.isHidden()  # the map of the relations changes nothing: no map of the project over it
    window.show_tab("dashboard")
    _flush()
    assert button.isVisible()
    said = []
    window.map_chosen.connect(lambda: said.append(True))
    button.click()
    _flush()
    assert window.map_shown and button.isChecked() and said == [True] and window.map_state() == {"shown": True}
    assert window.window_map.isVisible() and len(made) == 1 and made[0].isVisible()
    assert button.toolTip() == "Hide the map" and button.accessibleName() == "Hide the map"
    button.click()
    _flush()
    assert not window.map_shown and window.window_map.isHidden() and said == [True, True]
    window.set_map_shown(True)  # as a layout read says it: the user did not choose it, nothing is said
    assert said == [True, True] and button.isChecked()


def _row(window):
    """What the row of the blocks shows from the left: the name of each block, « map » for the map."""
    splitter = window.splitter
    return [("map" if widget is window.window_map else widget.name)
            for widget in map(splitter.widget, range(splitter.count())) if not widget.isHidden()]


def _room(window, widgets):
    """The room the blocks and the map share: the width of the row, less its frame and the handles between them."""
    splitter = window.splitter
    frame = splitter.width() - splitter.contentsRect().width()
    return window.columns_scroll.viewport().width() - frame - splitter.handleWidth() * (widgets - 1)


def _drag_map(window, by):
    """The user drags the handle at the left of the map ``by`` pixels (to the right: the map narrower)."""
    splitter, window_map = window.splitter, window.window_map
    splitter.moveSplitter(window_map.x() - splitter.handleWidth() + by, splitter.indexOf(window_map))
    _flush()


def test_in_columns_the_map_stands_in_the_middle_of_the_blocks_their_widths_their_own(lone_window):
    """Chosen by Simon on 20/12/2026, as the mockup: the first half of the blocks at its left, the others at its
    right; half the room until the user gives it a width."""
    window, pages = lone_window
    fake_map(window)
    for key in KEYS:
        window.add(key, pages[key])
    window.resize(1200, 600)
    window.show()
    _flush()
    assert not window.shows_board()  # pages that are not panels of the project: columns
    window.set_map_shown(True)
    _flush()
    window_map = window.window_map
    assert window.stack.currentWidget() is window.columns_area and window_map.parentWidget() is window.splitter
    assert _row(window) == ["module_m1", "module_m2", "map", "module_m3"] and window_map.isVisible()
    assert window.block_of("module_m2").x() < window_map.x() < window.block_of("module_m3").x()
    assert window.block_names() == list(KEYS)  # the blocks alone, as before the map
    assert abs(window_map.width() - round(_room(window, 4) / 2)) <= 1
    assert len(window.sizes()) == 3 and window.set_sizes([100, 200, 300])
    assert window.splitter.width() == window.columns_scroll.viewport().width()  # the window filled, nothing scrolls
    _drag_map(window, 100)  # the user drags the handle between the second block and the map
    second = window.block_of("module_m2")
    assert window.map_width == window_map.width() and window.adjustments["widths"] == {"module_m2": second.width()}
    width, kept = window_map.width(), second.width()
    window.resize(1400, 600)
    _flush()
    assert window_map.width() == width and second.width() == kept  # kept: the other blocks take what it gains
    window.set_map_shown(False)
    _flush()
    assert window_map.isHidden() and _row(window) == list(KEYS)  # hidden, the blocks join
    sizes = window.sizes()
    assert sum(sizes) + 2 * window.splitter.handleWidth() == window.splitter.contentsRect().width()


def test_a_block_alone_stands_at_the_left_of_the_map_two_on_both_sides(lone_window):
    window, pages = lone_window
    fake_map(window)
    window.add("module_m1", pages["module_m1"])
    window.resize(1200, 600)
    window.show()
    window.set_map_shown(True)
    _flush()
    assert _row(window) == ["module_m1", "map"]
    window.add("module_m2", pages["module_m2"])
    _flush()
    assert _row(window) == ["module_m1", "map", "module_m2"]
    handles = [window.splitter.handle(index) for index in (1, 2)]
    tip = "Drag to size the map. Double-click: its automatic width again"
    assert [handle.toolTip() for handle in handles] == [tip, tip]  # either side of it
    window.add("module_m3", pages["module_m3"])
    _flush()
    assert _row(window) == ["module_m1", "module_m2", "map", "module_m3"]
    assert window.splitter.handle(1).toolTip() == ""  # between two blocks: not one of the map


def test_a_block_moved_beside_the_map_crosses_it_and_the_reset_brings_the_middle_back(lone_window):
    window, pages = lone_window
    fake_map(window)
    for key in KEYS:
        window.add(key, pages[key])
    window.resize(1400, 600)
    window.show()
    window.set_map_shown(True)
    _flush()
    first, second, third = (window.block_of(key) for key in KEYS)
    actions = {action.objectName(): action for action in window.menu_of(second).actions()}
    assert actions["action_panels_window_move_right"].isEnabled()  # the map at its right: it crosses it
    actions["action_panels_window_move_right"].trigger()
    _flush()
    assert _row(window) == ["module_m1", "map", "module_m2", "module_m3"]
    assert window.adjustments["blocks"] == ["module_m1", "map", "module_m2", "module_m3"]
    assert window.block_names() == list(KEYS) and first.x() < window.window_map.x() < second.x()
    window.move_block(third, 1)  # the last one: nowhere further
    window.move_block(first, 1)
    _flush()
    assert _row(window) == ["map", "module_m1", "module_m2", "module_m3"]  # all of them at its right
    actions = {action.objectName(): action for action in window.menu_of(first).actions()}
    assert actions["action_panels_window_move_left"].isEnabled()  # the map at its left: it can cross it back
    window.board.reset_layout()  # « Reset the layout of the window »
    _flush()
    assert _row(window) == ["module_m1", "module_m2", "map", "module_m3"] and window.adjustments == {}


def test_hidden_the_map_keeps_its_place_and_the_blocks_moved_meanwhile_keep_their_side_count(lone_window):
    window, pages = lone_window
    fake_map(window)
    for key in KEYS:
        window.add(key, pages[key])
    window.resize(1400, 600)
    window.show()
    window.set_map_shown(True)
    _flush()
    window.move_block(window.block_of("module_m3"), -1)  # across the map: the three at its left
    _flush()
    assert _row(window) == ["module_m1", "module_m2", "module_m3", "map"]
    window.set_map_shown(False)
    _flush()
    assert _row(window) == list(KEYS)
    window.move_block(window.block_of("module_m3"), -1)  # among the blocks alone: the map is not there to cross
    _flush()
    assert window.block_names() == ["module_m1", "module_m3", "module_m2"]
    assert window.adjustments["blocks"] == ["module_m1", "module_m3", "module_m2", "map"]
    window.set_map_shown(True)
    _flush()
    assert _row(window) == ["module_m1", "module_m3", "module_m2", "map"]


def test_a_layout_of_before_the_map_moved_shows_the_map_in_the_middle_of_its_order(lone_window):
    """A project of before (the map at the right of the blocks then): the order of its blocks read, the map in their
    middle; one that says where the map is, there."""
    window, pages = lone_window
    fake_map(window)
    for key in KEYS:
        window.add(key, pages[key])
    window.resize(1400, 600)
    window.show()
    window.set_adjustments({"blocks": ["module_m3", "module_m1", "module_m2"]})
    window.set_map_shown(True)
    _flush()
    assert _row(window) == ["module_m3", "module_m1", "map", "module_m2"]
    window.set_adjustments({"blocks": ["module_m3", "module_m1", "module_m2", "map"]})
    _flush()
    assert _row(window) == ["module_m3", "module_m1", "module_m2", "map"]
    window.set_adjustments({"blocks": ["map"]})  # a place among no block: the automatic one
    _flush()
    assert window.adjustments == {} and _row(window) == ["module_m1", "module_m2", "map", "module_m3"]


def test_narrower_than_a_column_and_the_map_the_map_hides_and_the_banner_says_why(lone_window):
    window, pages = lone_window
    fake_map(window)
    window.add("module_m1", pages["module_m1"])
    window.resize(1000, 600)
    window.show()
    _flush()
    window.set_map_shown(True)
    _flush()
    assert window.window_map.isVisible() and not window.map_squeezed
    window.resize(600, 600)
    _flush()
    assert window.map_shown and window.map_button.isChecked() and window.window_map.isHidden()
    assert window.map_squeezed and "Map hidden: the window is too narrow" in _notes(window)
    assert _row(window) == ["module_m1"] and window.splitter.handle(1).isHidden()  # nothing to move across
    window.resize(1000, 600)
    _flush()
    assert window.window_map.isVisible() and "Map hidden: the window is too narrow" not in _notes(window)


def test_its_canvas_is_made_when_it_first_shows_frozen_while_hidden_and_let_go_when_the_window_closes(lone_window):
    window, pages = lone_window
    made, let_go = fake_map(window)
    window.add("module_m1", pages["module_m1"])
    window.resize(1200, 600)
    window.show()
    _flush()
    window.set_map_shown(True)
    _flush()
    canvas = made[0]
    assert window.window_map.canvas is canvas and canvas.parentWidget() is window.window_map
    assert not canvas.frozen and canvas.drawn and ("extent", "the extent of QGIS") in canvas.views  # the view of QGIS
    canvas.views.clear()
    window.set_map_shown(False)
    _flush()
    assert canvas.frozen and made == [canvas]  # hidden: nothing drawn for nothing, and not made again
    window.set_map_shown(True)
    _flush()
    assert not canvas.frozen and made == [canvas] and canvas.views == []  # its own view kept
    window.show_tab("relations")
    _flush()
    assert canvas.frozen
    window.show_tab("dashboard")
    _flush()
    assert not canvas.frozen
    window.window_map.same_view_button.click()
    assert canvas.views[-3:] == [("crs", "EPSG:2154"), ("rotation", 0.0), ("extent", "the extent of QGIS")]
    destroyed = []
    canvas.destroyed.connect(lambda *_args: destroyed.append(True))
    _close_as_the_user(window)
    _flush()
    assert let_go == [canvas] and destroyed == [True] and window.window_map.canvas is None
    window.show()
    _flush()
    assert len(made) == 2 and window.window_map.canvas is made[1]  # made again, on the view of QGIS
    assert ("extent", "the extent of QGIS") in made[1].views


def test_a_canvas_that_cannot_be_made_is_said_once_and_map_is_greyed_saying_why(lone_window, monkeypatch):
    window, pages = lone_window
    window.add("module_m1", pages["module_m1"])
    tried, said = [], []
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.layout.window_map").logger, "warning",
                        lambda *args, **_kwargs: said.append(args[0]))

    def make(owner):
        tried.append(owner)
        raise RuntimeError("no QGIS here")

    window.window_map.make = make
    window.resize(1200, 600)
    window.show()
    _flush()
    window.map_button.click()
    _flush()
    assert len(tried) == 1 and len(said) == 1 and window.window_map.failed == "no QGIS here"
    assert window.window_map.canvas is None and window.window_map.isHidden() and window.isVisible()
    assert not window.map_shown and not window.map_button.isChecked() and not window.map_button.isEnabled()
    assert window.map_button.toolTip() == "No map here: QGIS could not make it\nno QGIS here"
    assert window.map_button.accessibleName() == "No map here: QGIS could not make it"
    window.set_map_shown(True)  # as a layout read says it: it stays hidden, and nothing is tried again
    window.hide()
    window.show()
    _flush()
    assert window.window_map.isHidden() and not window.map_shown and len(tried) == 1 and len(said) == 1


def test_escape_in_the_map_leaves_full_screen_as_its_button_says(lone_window):
    """A canvas of QGIS with a map tool takes every key: its Escape goes on to the window all the same."""
    window, pages = lone_window
    made, _let_go = fake_map(window)
    window.add("module_m1", pages["module_m1"])
    window.resize(1200, 600)
    window.show()
    window.set_map_shown(True)
    _flush()
    canvas = made[0]
    window.toggle_full_screen()
    _flush()
    assert window.full_screen() and window.full_button.toolTip() == "Leave full screen (Esc)"
    for key in (QtCore.Qt.Key.Key_A, QtCore.Qt.Key.Key_Escape):
        _app().sendEvent(canvas, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key,
                                                 QtCore.Qt.KeyboardModifier.NoModifier))
    _flush()
    assert canvas.keys == [QtCore.Qt.Key.Key_A]  # its other keys stay its own
    assert not window.full_screen() and window.full_button.toolTip() == "Full screen (F11)"


def test_its_handle_leaves_the_blocks_what_they_need_and_the_width_kept_is_the_one_shown(lone_window):
    window, pages = lone_window
    fake_map(window)
    window.add("module_m1", pages["module_m1"])
    window.resize(1200, 600)
    window.show()
    window.set_map_shown(True)
    _flush()
    window_map, block = window.window_map, window.block_of("module_m1")
    block.setMinimumWidth(400)  # what its panel needs
    window.fit_soon()
    _flush()
    room = _room(window, 2)
    _drag_map(window, -window_map.x())  # dragged as far as the block would be nothing
    assert block.width() == 400 and window_map.width() == room - 400  # what the block needs beside it
    assert window.map_width == window_map.width()
    window.resize(1201, 600)
    _flush()
    assert window_map.width() == window.map_width  # what was kept is what showed


def _double_click(widget):
    place = QtCore.QPointF(widget.rect().center())
    for kind in (QtCore.QEvent.Type.MouseButtonPress, QtCore.QEvent.Type.MouseButtonRelease,
                 QtCore.QEvent.Type.MouseButtonDblClick, QtCore.QEvent.Type.MouseButtonRelease):
        pressed = kind != QtCore.QEvent.Type.MouseButtonRelease
        _app().sendEvent(widget, QtGui.QMouseEvent(
            kind, place, QtCore.QPointF(widget.mapToGlobal(place.toPoint())), QtCore.Qt.MouseButton.LeftButton,
            QtCore.Qt.MouseButton.LeftButton if pressed else QtCore.Qt.MouseButton.NoButton,
            QtCore.Qt.KeyboardModifier.NoModifier))


def test_in_columns_a_double_click_on_a_handle_of_the_map_gives_it_its_automatic_width_again(lone_window):
    window, pages = lone_window
    fake_map(window)
    for key in KEYS[:2]:
        window.add(key, pages[key])
    window.resize(1200, 600)
    window.show()
    window.set_map_shown(True)
    _flush()
    window_map, splitter = window.window_map, window.splitter
    _drag_map(window, 200)
    assert window.map_width == window_map.width() and list(window.adjustments["widths"]) == ["module_m1"]
    said = []
    window.map_chosen.connect(lambda: said.append(True))
    handle = splitter.handle(splitter.indexOf(window_map) + 1)  # the one at its right this time
    assert handle.toolTip() == "Drag to size the map. Double-click: its automatic width again"
    _double_click(handle)
    _flush()
    assert window.map_width is None and said == [True]
    assert "widths" not in window.adjustments  # the width the drag gave the block beside it goes too
    assert abs(window_map.width() - round(_room(window, 3) / 2)) <= 1


def test_in_columns_a_block_keeps_the_width_its_handle_gave_it_below_a_tile(lone_window):
    """Review of 20/12/2026: a width set by a handle in columns was raised to that of a tile (280 px), the block
    jumped wider than it was let go. In columns a block goes down to what its widgets need."""
    window, pages = lone_window
    fake_map(window)
    for key in KEYS[:2]:
        window.add(key, pages[key])
    window.resize(1200, 600)
    window.show()
    window.set_map_shown(True)
    _flush()
    first = window.block_of("module_m1")
    _drag_map(window, 250 - first.width())
    assert first.width() == 250 and window.adjustments["widths"] == {"module_m1": 250}
    window.resize(1201, 600)
    _flush()
    assert first.width() == 250


def test_a_block_moved_on_one_side_of_the_map_keeps_no_place_of_the_map(lone_window):
    """Review of 20/12/2026: the map stays in the middle by itself while no block crossed it; a move among the blocks
    of one side keeps their order alone."""
    window, pages = lone_window
    fake_map(window)
    for key in KEYS:
        window.add(key, pages[key])
    window.resize(1400, 600)
    window.show()
    window.set_map_shown(True)
    _flush()
    window.move_block(window.block_of("module_m2"), -1)
    _flush()
    assert _row(window) == ["module_m2", "module_m1", "map", "module_m3"]
    assert window.adjustments["blocks"] == ["module_m2", "module_m1", "module_m3"]
    window.move_block(window.block_of("module_m1"), 1)  # across it: its place is kept
    _flush()
    assert window.adjustments["blocks"] == ["module_m2", "map", "module_m1", "module_m3"]


class _Layer:
    def __init__(self, spatial=True, valid=True):
        self.spatial, self.valid = spatial, valid

    def isSpatial(self):  # noqa: N802 - QGIS name
        return self.spatial

    def isValid(self):  # noqa: N802 - QGIS name
        return self.valid


class _Project(QtCore.QObject):
    """The project as the map of the window follows it: its layer tree, its CRS, its colours, its file written."""
    crsChanged = QtCore.pyqtSignal()
    backgroundColorChanged = QtCore.pyqtSignal()
    selectionColorChanged = QtCore.pyqtSignal()
    writeProject = QtCore.pyqtSignal(object)

    def __init__(self, layers):
        super().__init__()
        self.layers = layers

    def layerTreeRoot(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(findLayers=lambda: [types.SimpleNamespace(layer=lambda one=one: one)
                                                         for one in self.layers])

    def crs(self):
        return "EPSG:2154"

    def backgroundColor(self):  # noqa: N802 - QGIS name
        return "white"

    def selectionColor(self):  # noqa: N802 - QGIS name
        return "yellow"


class _Bridge(QtCore.QObject):
    canvasLayersChanged = QtCore.pyqtSignal(list)

    def __init__(self, _root, _canvas, parent):
        super().__init__(parent)

    def setAutoSetupOnFirstLayer(self, automatic):  # noqa: N802 - QGIS name
        self.automatic = automatic


class _Main(QtCore.QObject):
    """The map of QGIS: the time and the heights it shows."""
    temporalRangeChanged = QtCore.pyqtSignal()
    zRangeChanged = QtCore.pyqtSignal()

    def __init__(self):
        super().__init__()
        self.time, self.heights = "all the time", "all heights"

    def temporalRange(self):  # noqa: N802 - QGIS name
        return self.time

    def zRange(self):  # noqa: N802 - QGIS name
        return self.heights


class _OlderMain(QtCore.QObject):
    temporalRangeChanged = QtCore.pyqtSignal()

    def temporalRange(self):  # noqa: N802 - QGIS name
        return "all the time"


class _FollowingCanvas(FakeCanvas):
    def __init__(self):
        super().__init__(None)
        self.tool = self.time = self.heights = None

    def setMapTool(self, tool):  # noqa: N802 - QGIS name
        self.tool = tool

    def setCanvasColor(self, color):  # noqa: N802 - QGIS name
        pass

    def setSelectionColor(self, color):  # noqa: N802 - QGIS name
        pass

    def setTemporalRange(self, time):  # noqa: N802 - QGIS name
        self.time = time

    def setZRange(self, heights):  # noqa: N802 - QGIS name
        self.heights = heights


@pytest.fixture
def follow(monkeypatch):
    """What the canvas of the map follows, on a fake project and a fake map of QGIS."""
    project = _Project([_Layer(), _Layer()])
    monkeypatch.setitem(sys.modules, "qgis.core", types.SimpleNamespace(
        QgsProject=types.SimpleNamespace(instance=lambda: project)))
    monkeypatch.setitem(sys.modules, "qgis.gui", types.SimpleNamespace(
        QgsLayerTreeMapCanvasBridge=_Bridge, QgsMapToolPan=lambda canvas: ("pan", canvas)))
    window_map = importlib.import_module(PKG + ".ui.layout.window_map")
    made = []

    def make(main):
        soon = []
        canvas = _FollowingCanvas()
        owner = types.SimpleNamespace(main=lambda: main, same_view_soon=lambda: soon.append(True))
        made.append(canvas)
        return window_map._Follow(canvas, owner), canvas, soon

    yield project, make
    for canvas in made:
        canvas.deleteLater()


def test_the_view_of_qgis_comes_back_with_the_first_layers_of_the_project_not_with_layers_shown_again(follow):
    project, make = follow
    main = _Main()
    followed, canvas, soon = make(main)
    assert followed.bridge.automatic is False and canvas.tool == ("pan", canvas)
    layers = followed.bridge.canvasLayersChanged
    layers.emit([])  # every layer of the tree unticked, or its group
    layers.emit(["places"])  # one ticked again
    project.layers = [_Layer()]  # the only layer shown replaced by another
    layers.emit([])
    layers.emit(["other"])
    assert soon == []  # its own view stays
    project.layers = [_Layer(spatial=False), _Layer(valid=False)]  # nothing on a map left in the project
    layers.emit([])
    project.layers.append(_Layer())  # its first layer on a map: QGIS sets its view on it
    layers.emit(["first"])
    layers.emit(["first"])
    assert soon == [True]


def test_it_shows_the_time_and_the_heights_the_map_of_qgis_shows_until_it_is_let_go(follow):
    project, make = follow
    main = _Main()
    followed, canvas, _soon = make(main)
    assert (canvas.time, canvas.heights) == ("all the time", "all heights")
    main.time, main.heights = "a day of 2024", "0 to 10 m"
    main.temporalRangeChanged.emit()
    main.zRangeChanged.emit()
    assert (canvas.time, canvas.heights) == ("a day of 2024", "0 to 10 m")
    followed.release()
    main.time = "a year"
    main.temporalRangeChanged.emit()
    project.crsChanged.emit()
    assert canvas.time == "a day of 2024"
    _followed, older, _soon = make(_OlderMain())  # a map of QGIS without an elevation range: none asked for
    assert older.time == "all the time" and older.heights is None


def test_the_project_file_keeps_the_view_of_the_map_of_qgis_and_none_of_its_own(follow):
    """QGIS connects a canvas to the writing of the project as it is made (QgsMapCanvas.writeProject), in a way
    Python cannot disconnect: what it wrote is taken out after it."""
    project, make = follow
    QtXml = importlib.import_module(QtCore.__name__.rsplit(".", 1)[0] + ".QtXml")
    document = QtXml.QDomDocument()
    document.setContent('<qgis><mapcanvas name="theMapCanvas"/><mapcanvas name="mapCanvas_panels_window"/></qgis>')
    followed, _canvas, _soon = make(_Main())
    project.writeProject.emit(document)
    canvases = document.elementsByTagName("mapcanvas")
    assert [canvases.item(index).toElement().attribute("name") for index in range(canvases.count())] == [
        "theMapCanvas"]
    followed.release()  # the canvas may still write until it goes: what it writes is still taken out
    document.setContent('<qgis><mapcanvas name="mapCanvas_panels_window"/></qgis>')
    project.writeProject.emit(document)
    assert document.elementsByTagName("mapcanvas").count() == 0


def test_it_is_drawn_with_the_options_of_rendering_of_qgis(monkeypatch):
    window_map = importlib.import_module(PKG + ".ui.layout.window_map")
    smooth = object()
    monkeypatch.setitem(sys.modules, "qgis.core", types.SimpleNamespace(
        Qgis=types.SimpleNamespace(MapSettingsFlag=types.SimpleNamespace(Antialiasing=smooth))))
    main = types.SimpleNamespace(isParallelRenderingEnabled=lambda: False, isCachingEnabled=lambda: True,
                                 mapUpdateInterval=lambda: 500,
                                 mapSettings=lambda: types.SimpleNamespace(testFlag=lambda flag: flag is not smooth))
    calls = []
    canvas = types.SimpleNamespace(**{name: (lambda value, name=name: calls.append((name, value))) for name in (
        "setParallelRenderingEnabled", "setCachingEnabled", "setMapUpdateInterval", "enableAntiAliasing")})
    window_map._drawn_as(canvas, main)
    assert sorted(calls) == [("enableAntiAliasing", False), ("setCachingEnabled", True),
                             ("setMapUpdateInterval", 500), ("setParallelRenderingEnabled", False)]


def test_the_view_of_a_turned_map_of_qgis_is_the_rectangle_it_shows_not_the_box_around_it(monkeypatch):
    window_map = importlib.import_module(PKG + ".ui.layout.window_map")
    monkeypatch.setitem(sys.modules, "qgis.core", types.SimpleNamespace(QgsRectangle=lambda *box: box))
    settings = types.SimpleNamespace(
        destinationCrs=lambda: "EPSG:2154", outputSize=lambda: QtCore.QSize(800, 400), mapUnitsPerPixel=lambda: 2.0,
        # The box around 1600 x 800 m turned by 30°, larger than what it shows
        visibleExtent=lambda: types.SimpleNamespace(center=lambda: types.SimpleNamespace(x=lambda: 1000.0,
                                                                                        y=lambda: 500.0)))
    main = types.SimpleNamespace(mapSettings=lambda: settings, rotation=lambda: 30.0)
    assert window_map.qgis_view(main) == ("EPSG:2154", 30.0, (200.0, 100.0, 1800.0, 900.0))


def test_its_map_is_said_with_the_layout_and_put_back_hidden_when_the_layout_says_nothing(setup):
    panels, _dock, _main, _remembered = setup
    assert panels.to_window("module_m1")
    window = panels._panels_window
    fake_map(window)
    window.resize(1200, 700)  # room for a column and the map
    _flush()
    assert "map" not in panels.window_state()  # hidden until the user shows it
    window.map_button.click()
    _flush()
    assert panels.window_state()["map"] == {"shown": True} and panels._window_memory["map"] == {"shown": True}
    _drag_map(window, window.window_map.width() - 320)
    width = window.window_map.width()
    state = panels.window_state()
    assert state["map"] == {"shown": True, "width": width} and panels._window_memory["map"] == state["map"]
    panels.attach_all(remember=False)
    panels.forget_window()  # another project
    assert not window.map_shown and window.map_width is None and panels.window_state() is None
    assert panels.restore_window(state) == ["module_m1"]
    assert window.isVisible() and window.map_shown and window.map_width == width
    _flush()
    assert window.window_map.isVisible() and window.window_map.width() == width
    panels.attach_all(remember=False)
    panels.forget_window()
    panels.restore_window({name: value for name, value in state.items() if name != "map"})  # a layout of before
    assert window.isVisible() and not window.map_shown and window.window_map.isHidden()


def test_the_place_of_the_map_among_the_blocks_is_kept_with_the_layout(setup):
    panels, _dock, _main, _remembered = setup
    for key in KEYS:
        assert panels.to_window(key)
    window = panels._panels_window
    fake_map(window)
    window.resize(1400, 700)
    window.map_button.click()
    _flush()
    assert _row(window) == ["module_m1", "module_m2", "map", "module_m3"]
    window.move_block(window.block_of("module_m3"), -1)
    _flush()
    state = panels.window_state()
    assert state["zones"]["blocks"] == ["module_m1", "module_m2", "module_m3", "map"]
    panels.attach_all(remember=False)
    panels.forget_window()  # another project
    assert sorted(panels.restore_window(state)) == sorted(KEYS)
    _flush()
    assert window.map_shown and _row(window) == ["module_m1", "module_m2", "module_m3", "map"]
    panels.attach_all(remember=False)
    panels.forget_window()
    zones = dict(state["zones"], blocks=["module_m3", "module_m1", "module_m2"])  # a layout of before the map moved
    panels.restore_window(dict(state, zones=zones))
    _flush()
    assert _row(window) == ["module_m3", "module_m1", "map", "module_m2"]


def test_unloaded_with_its_map_shown_nothing_of_the_map_is_left(setup):
    panels, _dock, _main, _remembered = setup
    panels.all_to_window()
    window = panels._panels_window
    made, let_go = fake_map(window)
    window.set_map_shown(True)
    _flush()
    canvas = made[0]
    destroyed = []
    canvas.destroyed.connect(lambda *_args: destroyed.append(True))
    panels.shutdown()
    _flush()
    assert let_go == [canvas] and destroyed == [True] and panels._panels_window is None


# --- the button of the row of tabs ---------------------------------------------------------------------------------
def test_the_button_of_the_row_sends_every_panel_then_brings_them_back(setup):
    panels, dock, _main, _remembered = setup
    assert panels.window_holds_all() is False  # they are in the dock, and can go
    assert panels.to_window("module_m1")
    assert panels.window_holds_all() is False  # two more can
    panels.toggle_window()
    assert panels.windowed() == KEYS and panels.window_holds_all() is True
    panels.toggle_window()
    _flush()
    assert panels.windowed() == () and panels.window_holds_all() is False
    assert [dock._fm_sections._top_layout.itemAt(index).widget().objectName() for index in range(4)] == [
        "page_exploring", "page_module_m1", "page_module_m2", "page_module_m3"]
    assert panels.all_from_window() == []  # nothing there: nothing to bring back


def test_the_button_says_nothing_when_the_project_has_no_panel_of_widgets(setup):
    panels, dock, _main, _remembered = setup
    dock._fm_sections.section_shown = lambda key: key == "exploring"
    assert panels.window_holds_all() is None


def test_the_button_says_nothing_when_no_panel_can_leave_the_dock(setup):
    """The only section of the dock stays in it (the dock is never left empty): a button that did nothing."""
    panels, dock, _main, _remembered = setup
    dock._fm_sections.section_shown = lambda key: key == "module_m1"
    assert panels.in_dock() == ("module_m1",)
    assert panels.window_holds_all() is None
    panels.toggle_window()
    assert panels.windowed() == ()


def test_a_panel_of_qgis_says_whether_a_click_on_its_rail_or_a_program_opened_a_section(setup):
    """Under AGENT, which has the whole dock, the mate of a section chosen in the rail of its panel of QGIS comes (a
    click takes the dock); the mate of one the agent or a script opens there waits. ``_note_open`` passes on who it
    was to ``DockSections.pair``."""
    panels, dock, _main, _remembered = setup
    first, second = KEYS[0], KEYS[1]
    pairs = []
    dock._fm_sections.pair = lambda key, by_user=False: pairs.append((key, by_user))
    assert panels.detach(first)
    panel = panels.panel(first)
    assert panels.move(second, panel) and panels.panel(second) is panel
    _flush()
    panel.open(first)
    _flush()
    del pairs[:]
    panels.raise_panel(second)  # the agent, a script: no click
    _flush()
    assert pairs == [(second, False)]
    panel.rail.chosen.emit(first)  # a click on its chip
    _flush()
    assert pairs == [(second, False), (first, True)] and panel.by_user is False


def test_a_double_click_in_the_rail_of_a_panel_of_qgis_renames_its_panel(setup):
    """The rail of a panel of QGIS that holds several sections renames a custom panel by a double click, as the rails
    and the rows of the dock do (review of PR 4, « Autour »)."""
    panels, dock, _main, _remembered = setup
    first, second = KEYS[0], KEYS[1]
    asked = []
    dock._fm_sections.pair = lambda key, by_user=False: None
    assert panels.detach(first)
    panel = panels.panel(first)
    assert panels.move(second, panel) and panels.panel(second) is panel
    _flush()
    dock._fm_modules = types.SimpleNamespace(rename_from_tab=lambda key: asked.append(key) or True)
    assert panel.rail.on_rename is not None and panel.rail.on_rename(second) is True and asked == [second]
