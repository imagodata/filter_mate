"""The panels window on its page: every control of the rows of its panels lent to a tile of a grid of twelve columns,
under the head of its panel, and always given back to its row; its banner acts on the panels it names."""
import importlib
import itertools
import sys
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (BINDING, PKG, QtCore, QtGui, QtWidgets, controller_module,  # noqa: F401
                                 host, kinds, layout_editor, model, registry, real_qt, tab_module)
from .test_panel_inline_edit_qt import inline_panel  # noqa: F401 - a fixture
from .test_panels_window_qt import _double_click, fake_map
from .test_widget_edit_lock_qt import widget_dialogs  # noqa: F401 - a fixture

pytestmark = pytest.mark.unit
KEYS = ("module_m1", "module_m2", "module_m3")
TITLES = {"module_m1": "Choose", "module_m2": "Figures", "module_m3": "Mixed"}
STATE = dict(auto=False, pending=False, valid=True, applied=False, undo=False, redo=False, busy=False)
grid = importlib.import_module(PKG + ".core.modules.window_grid")
panel_layout = importlib.import_module(PKG + ".core.modules.panel_layout")


def _app():
    return QtWidgets.QApplication.instance()


def _flush():
    app = _app()
    for _round in range(3):
        app.processEvents()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _row(module_id, number, kind, title, **args):
    base = dict(id=f"{module_id}.w{number}", kind=kind, layer_id="L", layer_name="Layer", title=title, field="f")
    return kinds.get(kind).make(base, **args)


def _module(module_id, title, rows):
    module = dict(model.make_module([], title), id=module_id)
    for row in rows:
        module = model.with_row([module], module_id, row)[0]
    return module


def _modules():
    return {
        "m1": _module("m1", "Choose", [_row("m1", 1, "range", "Age", field="n", minimum=0, maximum=10)]),
        "m2": _module("m2", "Figures", [_row("m2", 1, "stat", "Count", field="")]),
        "m3": _module("m3", "Mixed", [_row("m3", 1, "chart", "Types"), _row("m3", 2, "range", "Height", field="h",
                                                                            minimum=0, maximum=5),
                                      _row("m3", 3, "chart", "Kinds")]),
    }


class FakeModules:
    """What the page asks of ModulesController: its panels, their state, and to run a command on one of them."""

    def __init__(self, tabs):
        self._tabs = tabs
        self.states = {}
        self.runs = []
        self.acted = []  # asked as the bar of the dock asks: the panel with the one it opens with
        self._feedback = None
        self._confirming = None
        self.on_run = None
        self.series = False  # the passes of a duo, one after the other (DuoActions.running)
        self.duos = {}  # the panel each one opens with

    def panel_state(self, module_id):
        if module_id not in self.states:
            return None
        return dict(STATE, title=TITLES["module_" + module_id], **self.states[module_id])

    def run(self, module_id, command):
        self.runs.append((module_id, command))
        if self.on_run is not None:
            self.on_run(module_id, command)

    def act(self, module_id, command):
        self.acted.append((module_id, command))
        self.run(module_id, command)

    def acting(self, module_id):
        return [module_id] + ([self.duos[module_id]] if module_id in self.duos else [])

    def working(self):
        return self._feedback is not None or self._confirming is not None or self.series


class FakeEditor(QtCore.QObject):
    """The layout editor as the page asks it: the session of a panel (``edit``), or that of the page, whose steps are
    those of the page alone here (tests/unit/ui/widgets/test_panels_board_qt.py ``paged``: the real one)."""
    session_changed = QtCore.pyqtSignal()
    steps_changed = QtCore.pyqtSignal()

    def __init__(self):
        super().__init__()
        self.editing, self.editing_host, self.closed = False, None, False
        self.window, self.history, self.start, self.refusal, self.refuse = None, None, None, "", False
        self.ends = []

    def edit(self, key):
        self.window = None
        self.editing, self.editing_host = key is not False, (key if key is not False else None)
        self.session_changed.emit()

    def is_editing(self, key):  # what the pencil of a column follows (ui/controllers/layout_editor.py)
        if self.window is not None:
            return self.editing and key in self.window.members
        return self.editing and self.editing_host in (None, key)

    def edits_window(self):
        return self.editing and self.window is not None

    def begin_window(self, window):
        if self.refuse:
            return False
        self.editing, self.editing_host, self.window = True, "panels_window", window
        self.history = panel_layout.History()
        self.start = window.board.page_state()
        self.session_changed.emit()
        return True

    def _page(self):
        return {"page": self.window.board.page_state()}

    def step_page(self, change):
        before = self._page()
        change()
        self.history.record(before, self._page())
        self.steps_changed.emit()

    def undo(self):
        if self.history.undo_stack:
            self.window.board.restore_page(self.history.undo(self._page())["page"])
            self.steps_changed.emit()

    def redo(self):
        if self.history.redo_stack:
            self.window.board.restore_page(self.history.redo(self._page())["page"])
            self.steps_changed.emit()

    def discard_refusal(self):
        return self.refusal

    def finish(self, *_signal, **_options):
        self.ends.append("done")
        self.editing, self.editing_host, self.window = False, None, None
        self.session_changed.emit()
        return True

    def abandon(self, confirm=False):
        self.window.board.restore_page(self.start)
        self.ends.append("discard")
        self.editing, self.editing_host, self.window = False, None, None
        self.session_changed.emit()
        return True

    def page_row_actions(self, _menu, _row_id):
        return []


@pytest.fixture
def registered():
    for key in KEYS:
        registry.REGISTRY.add(registry.Section(key, TITLES[key], "filter_multi.png", "top", custom=True))
    yield
    for key in KEYS:
        registry.REGISTRY.remove(key)


@pytest.fixture
def boarded(registered):
    window_module = importlib.import_module(PKG + ".ui.layout.panels_window")
    icons = types.SimpleNamespace(set_button_icon=Mock())
    tabs = {module_id: tab_module.ModuleTab(module, icons) for module_id, module in _modules().items()}
    modules = FakeModules(tabs)
    dock = types.SimpleNamespace(_fm_modules=modules, _fm_layout_editor=FakeEditor())
    window = window_module.PanelsWindow(None, dock)
    for module_id, tab in tabs.items():
        window.add("module_" + module_id, tab)
    window.resize(1300, 700)
    window.show()
    _flush()
    yield types.SimpleNamespace(window=window, tabs=tabs, modules=modules, dock=dock, board=window.board)
    for key in list(window.members):
        page = window.take(key)
        page.setParent(None)
        page.deleteLater()
    window.hide()
    window.deleteLater()
    _flush()


def _board_module():
    return importlib.import_module(PKG + ".ui.layout.panels_board")


def _view(tab, row_id):
    return tab._views[row_id]


def _in_its_row(tab, row_id):
    _button, control, error, holder = _view(tab, row_id)
    layout = holder.layout()
    return control.parentWidget() is holder and layout.indexOf(control) == 1 and layout.indexOf(error) == 2


def _all_home(boarded):
    return all(_in_its_row(tab, row_id) for tab in boarded.tabs.values() for row_id in tab._views)


def _automatic(boarded, with_map=False, keys=KEYS):
    """The page the rules lay out with nothing set: the panels ``keys`` in the order of their blocks, the rows of each
    in the order of its column, the heads and the tiles as high as they were measured, what the zones of before
    kept (``Board.sizes``)."""
    window, board = boarded.window, boarded.board
    panels = []
    for key in keys:
        tab = boarded.tabs[key[len("module_"):]]
        panels.append((key, [(row_id, tab._rows[row_id]["kind"]) for row_id in tab._row_order]))
    return grid.arranged(panels, with_map, window.adjustments.get("order", ()), board.sizes())


def _widget(boarded, name):
    if name == grid.MAP:
        return boarded.window.window_map
    key = grid.panel_of(name)
    return boarded.board.head(key) if key else boarded.board.tile(name)


def _assert_placed(boarded):
    """Every tile where the rules put its cells on a page as wide as the window gives it; the columns it shows."""
    board = boarded.board
    margin = _board_module().PAGE_MARGIN
    width = board.page_width()  # as if its scroll bar showed: a bar that comes moves no tile
    columns = grid.columns_for(max(width, board.area.width() - 2 * margin))
    kept = bool(board.window.grid_items)
    assert board.shown_columns == columns and board.shown_cells == grid.shown(
        board._cells, columns, grid.by_panel(board._cells, board._owners()) if kept else list(board._cells),
        None if kept else board._asked)
    for name, cell in board.shown_cells.items():
        left, top, wide, high = grid.rect_of(cell, width, columns)
        assert _widget(boarded, name).geometry() == QtCore.QRect(margin + left, margin + top, wide, high), name
    assert board.surface.minimumHeight() == grid.page_height(board.shown_cells) + 2 * margin
    assert not any(grid.overlap(board.shown_cells[one], board.shown_cells[other])
                   for one, other in itertools.combinations(board.shown_cells, 2))
    return columns


@pytest.fixture
def settings(monkeypatch):
    """The lists and the ranges have a button in the margin, as the spatial filters of a panel of nothing else."""
    monkeypatch.setattr(tab_module.model, "keyed", lambda rows: frozenset(
        row["id"] for row in rows if not tab_module.shows_only(row)))


def _duo(boarded):
    """``module_m1`` above ``module_m2`` in one block, ``module_m3`` alone."""
    boarded.dock._fm_sections = types.SimpleNamespace(
        top_rail=types.SimpleNamespace(sections=lambda: ["module_m1", "module_m3"]),
        bottom_rail=types.SimpleNamespace(sections=lambda: ["module_m2"]),
        _mates={"module_m1": "module_m2", "module_m2": "module_m1"})
    boarded.window._arrange()
    _flush()


BARS = [dict(value="a", count=4), dict(value="b", count=2), dict(value="c", count=1)]


def _columns_chart(boarded, row_id="m3.w1"):
    """The chart of ``row_id`` in columns, as its row says it: what draws larger takes the height its tile offers."""
    tab = boarded.tabs[row_id.split(".")[0]]
    tab._rows[row_id]["shape"] = "columns"
    chart = _view(tab, row_id)[1].chart
    chart.shape = "columns"
    chart.set_bars(BARS)
    chart._fit()
    boarded.board.sync()
    _flush()
    return chart


# --- the page ------------------------------------------------------------------------------------------------------

def test_the_page_shows_every_control_of_its_panels_in_a_tile_the_same_instance(boarded):
    board, tabs, window = boarded.board, boarded.tabs, boarded.window
    assert window.shows_board() and board.active and window.stack.currentWidget() is board.area
    assert window.chosen_layout == "grid" and window.layout_buttons["grid"].isChecked()
    assert window.layout_buttons["grid"].objectName() == "pushButton_panels_window_grid"
    # No copy: every control of a row is still the one its row has, and is in one place only.
    assert {row_id: lent.control for row_id, lent in board._lent.items()} == {
        row_id: view[1] for tab in tabs.values() for row_id, view in tab._views.items()}
    for row_id, lent in board._lent.items():
        tile = board.tile(row_id)
        assert tile.parentWidget() is board.surface and tile.area.widget().isAncestorOf(lent.control)
    figure = board.tile("m2.w1")
    assert figure.objectName() == "frame_panels_window_figure" and _view(tabs["m2"], "m2.w1")[1].isVisible()
    # Set lower than its number, it scrolls to it: never cut without a bar (laid out by itself, it is shown whole)
    assert figure.area.verticalScrollBarPolicy() == QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert {board.tile(row).objectName() for row in ("m1.w1", "m3.w1", "m3.w2", "m3.w3")} == {
        "frame_panels_window_tile"}
    assert board.tile("m3.w1").area.verticalScrollBarPolicy() != QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    # Clicked, a tile takes the keyboard: the keys of its panel act from there (``owner_of``)
    assert {board.tile(row).focusPolicy() for row in board._lent} == {QtCore.Qt.FocusPolicy.ClickFocus}
    # A head for each panel, named as it
    assert sorted(board._heads) == sorted(KEYS)
    for key in KEYS:
        head = board.head(key)
        assert head.objectName() == "frame_panels_window_head" and head.parentWidget() is board.surface
        assert head.title.full() == TITLES[key] and head.isVisible()
    assert not any(tab.isVisible() for tab in tabs.values())  # the pages of the panels: not shown on the page


def test_the_page_is_laid_out_by_the_rules_each_panel_under_its_head(boarded):
    board = boarded.board
    assert board._cells == _automatic(boarded)
    assert all(rows >= grid.least_of(grid.HEAD)[1] for rows in board._head_rows.values())
    assert _assert_placed(boarded) == grid.COLUMNS
    order = grid.by_panel(board._cells)
    assert [name for name in order if grid.panel_of(name)] == [grid.head_of(key) for key in KEYS]
    # A list of values, a figure: side by side, each under its head; the panel with more than a row of widgets under
    # them
    first, second, third = (board._cells[grid.head_of(key)] for key in KEYS)
    assert first[1] == second[1] and first[0] + first[2] == second[0] and second[0] + second[2] == grid.COLUMNS
    assert board._cells["m2.w1"][:2] == (second[0], second[1] + second[3]) and third[:3:2] == (0, grid.COLUMNS)
    # Panel after panel, its head first; in it what chooses before what shows (the order of the zones)
    for key, rows in (("module_m1", ["m1.w1"]), ("module_m2", ["m2.w1"]), ("module_m3", ["m3.w2", "m3.w1", "m3.w3"])):
        assert order[order.index(grid.head_of(key)) + 1:][:len(rows)] == rows


def test_the_order_and_the_sizes_set_in_zones_are_taken_up_by_the_page(boarded):
    window, board = boarded.window, boarded.board
    window.set_adjustments({"order": ["m3.w3", "m3.w1"], "tiles": {"m3.w1": {"span": 2, "height": 480}}})
    sized = grid.zone_sizes(window.adjustments, {"m3.w1": "chart", "m3.w3": "chart"})["m3.w1"]
    assert board._cells["m3.w1"][2:] == sized != grid.size_of("chart")
    assert board._cells == _automatic(boarded)
    order = grid.reading(board._cells)
    assert order.index("m3.w3") < order.index("m3.w1")
    _assert_placed(boarded)


def test_the_width_the_window_opens_at_the_first_time_shows_the_twelve_columns_of_its_page(boarded):
    # core/modules/panels_window.GRID_LEAST: the least it opens at on its page, while the screen has it (23/12/2026)
    rules = importlib.import_module(PKG + ".core.modules.panels_window")
    board = boarded.board
    boarded.window.resize(rules.GRID_LEAST, 700)
    _flush()
    assert board.active and board.shown_columns == grid.COLUMNS
    _assert_placed(boarded)
    boarded.window.resize(rules.MIN_WIDTH, 700)  # what it opened at before: one column of tiles
    _flush()
    assert board.shown_columns == 1


def test_a_narrow_window_shows_the_page_in_six_columns_then_in_one_in_the_same_order(boarded):
    window, board = boarded.window, boarded.board
    for button in window.action_buttons.values():
        button.setText("")  # the icons of the buttons of the dock in QGIS, words without them
    _flush()
    assert window.minimumSizeHint().width() < 600  # neither the page nor the banner keep it wide
    cells = dict(board._cells)
    window.resize(900, 700)
    _flush()
    assert board.active and window.chosen_layout == "grid" and board._cells == cells  # the page of twelve kept
    assert _assert_placed(boarded) == grid.HALF
    assert grid.reading(board.shown_cells) == grid.by_panel(cells)
    window.resize(600, 700)
    _flush()
    assert board.active and window.stack.currentWidget() is board.area  # never the columns again
    assert _assert_placed(boarded) == 1
    assert grid.reading(board.shown_cells) == grid.by_panel(cells)
    assert all(cell[0] == 0 and cell[2] == 1 for cell in board.shown_cells.values())
    window.resize(1300, 700)
    _flush()
    assert _assert_placed(boarded) == grid.COLUMNS and board.shown_cells == cells


def test_a_page_kept_with_the_project_is_followed_a_tile_gone_left_out_a_new_one_after_its_panel(boarded):
    board, window, tab = boarded.board, boarded.window, boarded.tabs["m3"]
    automatic = dict(board._cells)
    assert not window.is_set()
    kept = grid.moved(automatic, "m3.w3", 0, automatic[grid.head_of("module_m3")][1])
    assert kept != automatic
    said = []
    window.adjusted.connect(lambda: said.append(True))
    window.set_grid(grid.written(kept), by_user=True)
    assert said == [True] and window.is_set()
    assert board._cells == window.grid_items == grid.read(grid.written(kept))
    _assert_placed(boarded)
    module = dict(tab._module)
    module["rows"] = [row for row in module["rows"] if row["id"] != "m3.w3"] + [_row("m3", 4, "stat", "Total",
                                                                                      field="")]
    tab.set_module(module)
    _flush()
    left = grid.pruned(window.grid_items, set(window.grid_items) - {"m3.w3"})
    mates = [name for name in (grid.head_of("module_m3"), "m3.w1", "m3.w2") if name in left]
    assert board._cells == grid.added(left, "m3.w4", board.sizes()["m3.w4"], mates)
    assert board.tile("m3.w3") is None and board.tile("m3.w4").objectName() == "frame_panels_window_figure"
    _assert_placed(boarded)
    # « Reset the layout of the window »: laid out by itself again
    window.more_button.click()
    menu = window.more_button.findChild(QtWidgets.QMenu, "menu_panels_window_more")
    reset = next(action for action in menu.actions() if action.objectName() == "action_panels_window_reset_layout")
    assert reset.isEnabled() and reset.text() == "Reset the layout of the window"
    reset.trigger()
    menu.close()
    assert window.grid_items == {} and not window.is_set() and board._cells == _automatic(boarded)


# --- lent and given back -------------------------------------------------------------------------------------------

def test_the_figures_of_a_card_are_one_low_tile_each_its_own_while_the_page_is_edited(boarded):
    """« Places 300 » and « Visits 1 212 » took two wide tiles almost empty (audit of 23/12/2026, D3)."""
    window, board, tab = boarded.window, boarded.board, boarded.tabs["m2"]
    module = dict(tab._module)
    module["rows"] = [dict(_row("m2", number, "stat", title, field=""), card=card) for number, title, card in (
        (1, "Count", "In figures"), (2, "Total", "In figures"), (3, "Visits", "In figures"), (4, "Alone", ""))]
    tab.set_module(module)
    _flush()
    names = ["m2.w1", "m2.w2", "m2.w3"]
    assert board._groups == [names]
    cells = board.shown_cells
    assert [cells[name][2] for name in names] == [3] * 3  # on a page of 1300, two columns would cut them
    window.resize(1500, 700)
    _flush()
    cells = board.shown_cells
    assert [cells[name][2] for name in names] == [grid.FIGURE_BESIDE] * 3 and cells["m2.w4"][2] == 3
    assert len({cells[name][1::2] for name in names}) == 1  # on the same rows
    tiles = [board.tile(name) for name in names]
    assert [tile.property("fm_joined") for tile in tiles] == ["first", "middle", "last"]
    assert not board.tile("m2.w4").property("fm_joined")
    assert [tile.geometry().right() + 1 for tile in tiles[:-1]] == [tile.x() for tile in tiles[1:]]  # no gap
    assert board.tile("m2.w4").x() - tiles[-1].geometry().right() - 1 in (grid.GAP, grid.GAP + 1)
    assert [name for name, _tile in board.jump_rows()][1:5] == ["Count", "Total", "Visits", "Alone"]
    _edit(boarded)
    assert not any(tile.property("fm_joined") for tile in tiles)
    _assert_placed(boarded)
    window.edit_button.click()
    _flush()
    assert [tile.property("fm_joined") for tile in tiles] == ["first", "middle", "last"]
    # One of them moved away by the user: the others stay together
    window.set_grid(grid.written(grid.moved(board._cells, "m2.w1", 0, 50)), by_user=True)
    _flush()
    assert [tile.property("fm_joined") for tile in tiles] == ["", "first", "last"]
    # A size set in zones is that of the user: its group keeps the widths of its kind
    window.set_grid({}, by_user=True)
    window.set_adjustments({"tiles": {"m2.w2": {"span": 2}}})
    _flush()
    assert [board._cells[name][2] for name in names] == [3, 6, 3]


def test_a_figure_in_a_narrow_tile_is_drawn_smaller_before_it_is_cut(boarded):
    """Review of the lot: « 1 212 of 9 702 » lost its end in a tile of two columns, a number is no name to cut."""
    label = importlib.import_module(PKG + ".ui.widgets.row_controls").FigureLabel("1 212 / 9 702")
    large, small = label._fonts()
    whole = label._needs(large, small)
    assert label.sizeHint().width() >= whole and label._fitted(whole)[0] == large
    for room in (whole - 1, int(whole * 0.8)):
        number, beside = label._fitted(room)
        assert label._needs(number, beside) <= room and beside == small
        assert small.pointSizeF() <= number.pointSizeF() < large.pointSizeF()
    number, _beside = label._fitted(10)  # no room at all: as small as the text beside it, then cut
    assert number.pointSizeF() == pytest.approx(small.pointSizeF())


def test_a_figure_whose_control_went_before_the_page_followed_its_panel_is_left_out_of_its_group(boarded):
    """Review of the lot: the sizes asked between ``forget`` and ``sync`` named a tile that went (KeyError)."""
    board, tab = boarded.board, boarded.tabs["m2"]
    module = dict(tab._module)
    module["rows"] = [dict(_row("m2", number, "stat", "Count %d" % number, field=""), card="In figures")
                      for number in (1, 2, 3)]
    tab.set_module(module)
    _flush()
    assert board._groups == [["m2.w1", "m2.w2", "m2.w3"]]
    lent = board._lent.pop("m2.w2")
    assert "m2.w2" not in board.sizes() and board.sizes()["m2.w1"][0] == 3
    board._lent["m2.w2"] = lent
    board.forget("module_m2")
    assert board._groups == [] and not any(name.startswith("m2.") for name in board.sizes())


def test_a_widget_new_on_a_page_the_user_set_takes_the_rows_it_asks_for(boarded):
    """Second review of the lot: it took those of the automatic page, where a list ends with its panel."""
    kinds_of = [("a", [("a.p", "pick"), ("a.v", "values"), ("a.c", "chart")]), ("b", [("b.w", "pick")]),
                ("c", [("c.w", "pick")])]
    automatic = grid.arranged(kinds_of, sizes={"a.v": (3, 5), "a.c": (6, 20)})
    assert automatic["a.v"][3] == 20
    kept = {name: cell for name, cell in automatic.items() if name != "a.v"}
    page = boarded.board._kept(kept, automatic, kinds_of, {panel: 2 for panel in "abc"}, set(), {"a.v": 5})
    assert page["a.v"][3] == 5


def test_a_double_click_on_an_edge_gives_the_automatic_width_of_the_page_as_wide_as_it_is_now(boarded):
    """Second review of the lot: on a page the user set, that of the width the window had before."""
    board, window, tab = boarded.board, boarded.window, boarded.tabs["m2"]
    module = dict(tab._module)
    module["rows"] = [dict(_row("m2", number, "stat", "Count %d" % number, field=""), card="In figures")
                      for number in (1, 2, 3)]
    tab.set_module(module)
    window.resize(1300, 800)
    _flush()
    _edit(boarded)
    window.set_grid(grid.written(grid.sized(board._cells, "m2.w1", 5, 6)), by_user=True)
    _flush()
    assert board._auto_cells["m2.w1"][2] == 3 and board._cells["m2.w1"][2] == 5
    window.resize(1800, 800)
    _flush()
    board.automatic_size("m2.w1", 1)
    assert board._cells["m2.w1"][2] == grid.FIGURE_BESIDE == 2


def test_the_map_shown_on_a_page_the_user_set_cuts_no_head(boarded):
    """Review of the lot: a head that began at the fourth column was left two columns beside the map, away from its
    widgets. The map then takes the whole width, over a page that stays as it was set."""
    board = boarded.board
    kinds_of = [("a", [("a.w", "values")]), ("b", [("b.w", "values"), ("b.v", "values")])]
    kept = {"head:a": (0, 0, 4, 2), "a.w": (0, 2, 4, 6), "head:b": (4, 0, 8, 2), "b.w": (4, 2, 4, 6),
            "b.v": (8, 2, 4, 6)}
    automatic = grid.arranged(kinds_of, True)
    heads = {"a": 2, "b": 2}
    page = board._kept(kept, automatic, kinds_of, heads, set(), {})
    high = grid.size_of(grid.MAP)[1]
    assert page.pop(grid.MAP) == (0, 0, grid.COLUMNS, high)
    assert page == {name: (x, y + high, wide, rows) for name, (x, y, wide, rows) in kept.items()}
    # A head as wide as the page is only narrower beside it: the map at the top right
    whole = {"head:a": (0, 0, 12, 2), "a.w": (0, 2, 4, 6), "head:b": (0, 8, 12, 2), "b.w": (0, 10, 4, 6),
             "b.v": (4, 10, 4, 6)}
    page = board._kept(whole, automatic, kinds_of, heads, set(), {})
    assert page[grid.MAP] == (6, 0, 6, high) and page["head:a"] == (0, 0, 6, 2) and page["head:b"][2] == 6
    assert all(page[grid.head_of(panel)][2] >= grid.least_of(grid.HEAD)[0] for panel in heads)


def test_the_figure_is_larger_in_its_tile_and_as_it_was_back_in_its_row(boarded):
    value = _view(boarded.tabs["m2"], "m2.w1")[1].value
    row_size = boarded.tabs["m2"].font().pointSizeF()
    assert value.font().pointSizeF() == pytest.approx(boarded.board.tile("m2.w1").font().pointSizeF() * 1.5)
    boarded.window.set_layout("columns")
    assert not value.testAttribute(QtCore.Qt.WidgetAttribute.WA_SetFont)
    assert value.font().pointSizeF() == pytest.approx(row_size)


def test_columns_give_every_control_back_to_its_row_in_its_place(boarded):
    window, board = boarded.window, boarded.board
    chosen = []
    window.layout_chosen.connect(lambda: chosen.append(window.chosen_layout))
    window.layout_buttons["columns"].click()
    assert chosen == ["columns"] and not board.active and not board._lent and not board._heads
    assert window.stack.currentWidget() is window.columns_area
    assert all(window.column(key).area.isVisibleTo(window) for key in window.members)
    assert _all_home(boarded)
    assert not board.surface.findChildren(QtWidgets.QFrame, "frame_panels_window_tile")
    _flush()
    assert _view(boarded.tabs["m3"], "m3.w1")[1].isVisible()
    window.layout_buttons["grid"].click()
    assert board.active and set(board._lent) == {"m1.w1", "m2.w1", "m3.w1", "m3.w2", "m3.w3"}
    assert chosen == ["columns", "grid"]


def test_a_panel_leaving_takes_all_its_rows_back_in_order(boarded):
    board, tab = boarded.board, boarded.tabs["m3"]
    page = boarded.window.take("module_m3")
    assert page is tab and tab.placer is None
    assert [tab._values.itemAt(index).widget() for index in range(tab._values.count())
            if tab._values.itemAt(index).widget() is not None] == [_view(tab, row_id)[3] for row_id in
                                                                   ("m3.w1", "m3.w2", "m3.w3")]
    assert all(_in_its_row(tab, row_id) for row_id in tab._views)
    assert board.head("module_m3") is None and not any(lent.owner is tab for lent in board._lent.values())
    assert not any(grid.panel_of(name) == "module_m3" or name.startswith("m3.") for name in board._cells)
    boarded.window.add("module_m3", page)  # back again: lent again
    assert board._lent["m3.w1"].control is _view(tab, "m3.w1")[1] and board.head("module_m3") is not None


def test_release_all_gives_every_control_band_pencil_and_the_map_back(boarded):
    window, board = boarded.window, boarded.board
    fake_map(window)
    window.set_map_shown(True)
    _flush()
    board.release_all()
    assert not board.active and not board._lent and not board._heads and _all_home(boarded)
    assert all(tab.actions.parentWidget() is tab and not tab.actions.seated() for tab in boarded.tabs.values())
    assert window.splitter.indexOf(window.window_map) >= 0
    for key in KEYS:
        block = window.block_of(key)
        assert block.band_slot.isAncestorOf(block.band) and block.header.isAncestorOf(window.column(key).pencil)
    board.decide()
    assert board.active and window.window_map.parentWidget() is board.surface


def test_a_row_built_again_has_its_new_control_lent_in_a_new_tile_and_the_old_one_goes(boarded):
    board, tab = boarded.board, boarded.tabs["m3"]
    old, old_tile = _view(tab, "m3.w1")[1], board.tile("m3.w1")
    old.setObjectName("old_chart")
    module = dict(tab._module)
    module["rows"] = [dict(row, title="Types renamed", mode="pie") if row["id"] == "m3.w1" else row
                      for row in module["rows"]]
    tab.set_module(module)
    new = _view(tab, "m3.w1")[1]
    assert new is not old and board._lent["m3.w1"].control is new and board.tile("m3.w1") is not old_tile
    assert board.tile("m3.w1").title.full() == "Types renamed"
    _flush()
    assert not [widget for widget in _app().allWidgets() if widget.objectName() == "old_chart"]


def test_a_row_whose_settings_are_open_in_its_group_has_no_tile(boarded):
    window, board, tab = boarded.window, boarded.board, boarded.tabs["m3"]
    window.set_layout("columns")
    _button, control, _error, holder = _view(tab, "m3.w1")
    holder.layout().removeWidget(control)  # what ``_borrow`` reads of a form in the place of its control
    window.set_layout("grid")
    assert board.active and board.tile("m3.w1") is None and "m3.w1" not in board._cells
    assert control.parentWidget() is holder and board.tile("m3.w3") is not None
    _assert_placed(boarded)
    window.set_layout("columns")
    holder.layout().insertWidget(1, control)
    window.set_layout("grid")
    assert board.tile("m3.w1") is not None and board._lent["m3.w1"].control is control


def test_a_layout_session_on_its_panels_shows_columns_and_its_end_the_page(boarded):
    board, editor = boarded.board, boarded.dock._fm_layout_editor
    editor.edit("module_m1")
    assert not board.active and _all_home(boarded)
    assert boarded.window.stack.currentWidget() is boarded.window.columns_area
    _flush()
    notes = [label.text() for label in boarded.window.notes.findChildren(QtWidgets.QLabel)]
    assert "Columns while the layout of its panels is edited" in notes
    editor.edit(False)
    assert board.active
    editor.edit("module_elsewhere")  # a session on a panel of the dock: the window keeps its page
    assert board.active
    editor.edit(None)  # every panel edited
    assert not board.active


def test_under_the_map_of_the_relations_no_panel_is_in_view_and_what_waited_is_read_back_on_the_dashboard(boarded):
    shown = []
    boarded.modules._driver = types.SimpleNamespace(host_shown=shown.append)
    board, tab = boarded.board, boarded.tabs["m2"]
    assert board.active and board.in_view(tab) is True and boarded.window.more_button.isVisible()
    boarded.window.show_tab("relations")
    _flush()
    # The page stays as it is under the map, and shows nothing: no figure is read for it meanwhile
    assert board.active and board.in_view(tab) is False and not tab.in_view()
    assert shown == [] and boarded.window.more_button.isHidden()
    boarded.window.show_tab("relations")  # already there: nothing more
    assert shown == []
    boarded.window.show_tab("dashboard")
    _flush()
    assert board.in_view(tab) is True and boarded.window.more_button.isVisible()
    assert sorted(set(shown)) == ["module_m1", "module_m2", "module_m3"]  # what waited is read
    assert len(shown) == 6  # once: each panel of the window, and each one that lends its controls
    boarded.window.set_layout("columns")
    _flush()
    assert board.in_view(tab) is None  # in columns: as in the dock, by what shows of the panel


def test_a_panel_of_the_window_is_hidden_by_it_under_the_relations_hidden_or_minimized_on_its_page_or_in_columns(
        boarded):
    """``ModuleTab.hidden_by_window``: what gives the margin of its duo to the half in the dock
    (PanelActions.holder)."""
    window, tab = boarded.window, boarded.tabs["m2"]
    for layout in ("grid", "columns"):
        window.set_layout(layout)
        _flush()
        assert not tab.hidden_by_window(), layout
        window.show_tab("relations")
        _flush()
        assert tab.hidden_by_window(), layout
        window.show_tab("dashboard")
        _flush()
        assert not tab.hidden_by_window(), layout
        window.showMinimized()
        _flush()
        assert tab.hidden_by_window() or not window.isMinimized(), layout  # a platform with no minimized window
        assert not (tab.hidden_by_window() and tab.margin_room()), layout  # Qt says a minimized window is visible
        window.showNormal()
        window.hide()
        _flush()
        assert tab.hidden_by_window(), layout
        window.show()
        _flush()
        assert not tab.hidden_by_window(), layout
    outside = tab_module.ModuleTab(_module("m9", "Other", [_row("m9", 1, "stat", "Count", field="")]),
                                   types.SimpleNamespace(set_button_icon=Mock()))
    try:
        outside.placer = boarded.board  # a panel of the dock that lends it a row: not held by it
        window.set_layout("grid")
        _flush()
        assert boarded.board.in_view(outside) is True  # its row is read on the page, wherever the panel is
        window.hide()
        _flush()
        assert not outside.hidden_by_window()
        assert boarded.board.active and boarded.board.in_view(tab) is False
        assert boarded.board.in_view(outside) is None  # as the dock shows it: its figures are read there
    finally:
        outside.deleteLater()


def test_back_from_the_map_the_columns_show_in_silence_and_read_what_waited(boarded):
    boarded.window.set_layout("columns")
    _flush()
    opened, read = [], []
    for key, tab in boarded.tabs.items():
        tab.shown.connect(lambda key=key: opened.append(key))  # what makes a panel the one the dock acts on
    boarded.modules._driver = types.SimpleNamespace(host_shown=read.append)
    boarded.window.show_tab("relations")
    _flush()
    assert not boarded.tabs["m1"].isVisible() and opened == []
    boarded.window.show_tab("dashboard")
    _flush()
    assert all(tab.isVisible() and not tab.signalsBlocked() for tab in boarded.tabs.values())
    assert opened == []  # no panel is the one of the dock for having been under the map
    assert read == ["module_m1", "module_m2", "module_m3"]  # and what each one waited to read is asked for
    boarded.window.hide()
    boarded.window.show()
    _flush()
    assert sorted(set(opened)) == ["m1", "m2", "m3"]  # the window shown again says so, as it did


def test_a_tile_made_while_the_window_shows_is_drawn_by_its_sheet(boarded, monkeypatch):
    """Review of 19/12/2026: what was made while the window shows was left as the platform draws it under Qt 5."""
    window, board = boarded.window, boarded.board
    styled = []
    monkeypatch.setattr(board, "_restyle", lambda: styled.append(True))
    page = window.take("module_m3")
    _flush()
    window.add("module_m3", page)
    _flush()
    assert styled and board.tile("m3.w1") is not None


# --- the heads of the panels ---------------------------------------------------------------------------------------

def _band_said(boarded, key, criteria=(), figures=None):
    """The band of the block of ``key`` said as the dock says it (DuoView.say_bands), then the window told."""
    words = importlib.import_module(PKG + ".core.modules.band_words")
    boarded.window.block_of(key).band.say(list(criteria), figures if figures is not None else words.Said())
    boarded.window.bands_told()
    _flush()
    return words


CHOICE = [("module_m1", "m1.w1", "Type = road", "")]


def test_each_head_holds_the_band_and_the_pencil_of_its_panel_and_gives_them_back_in_columns(boarded):
    window, board = boarded.window, boarded.board
    assert window.band_hosts() == {key: window.block_of(key) for key in KEYS}  # each panel alone
    for key in KEYS:
        _band_said(boarded, key, [(key, "w", "Type = road", "")])  # a choice: its band is there
        head, block, pencil = board.head(key), window.block_of(key), window.column(key).pencil
        assert head.band is block.band and head.isAncestorOf(block.band) and block.band.isVisible()
        assert pencil.objectName() == "pushButton_panels_window_edit" and head.isAncestorOf(pencil)
        assert not head.add.isVisibleTo(head)  # it has widgets: nothing offered
    window.set_layout("columns")
    for key in KEYS:
        block = window.block_of(key)
        assert block.band_slot.isAncestorOf(block.band) and block.header.isAncestorOf(window.column(key).pencil)
        assert block.band.isVisible()


def test_a_band_back_from_a_hidden_head_shows_in_its_block(boarded):
    """Qt keeps a widget hidden under its new parent when it is taken from a hidden one."""
    window, board = boarded.window, boarded.board
    _band_said(boarded, "module_m1", CHOICE)
    board.head("module_m1").hide()
    _flush()
    window.set_layout("columns")
    _flush()
    block = window.block_of("module_m1")
    assert block.band_slot.isAncestorOf(block.band) and not block.band.isHidden() and block.band.isVisible()
    rest = window.block_of("module_m2")  # one with nothing to say comes back hidden, as it was
    assert rest.band_slot.isAncestorOf(rest.band) and rest.band.isHidden() and rest.band_slot.isHidden()


def test_at_rest_the_head_of_a_panel_is_its_name_on_one_line_its_band_comes_with_its_first_choice(boarded):
    """23/12/2026: every panel of the page began with a band as wide as it, « No criterion · Nothing chosen:
    everything is shown ». Hidden at rest, as that of the dock; the page gives its head the rows it needs then."""
    window, board = boarded.window, boarded.board
    least = grid.least_of(grid.HEAD)[1]
    for key in KEYS:
        head, block = board.head(key), window.block_of(key)
        assert head.band is block.band and block.band.isHidden() and head.by.isHidden()
        assert board.shown_cells[grid.head_of(key)][3] == least, key  # its name, its buttons: one line
    rest = {name: cell for name, cell in board.shown_cells.items()}
    _band_said(boarded, "module_m1", CHOICE)
    head = board.head("module_m1")
    assert head.band.isVisible() and head.isAncestorOf(head.band)
    name = grid.head_of("module_m1")
    assert board.shown_cells[name][3] > least  # the rows its band needs
    assert head.height() >= head.need() and head.band.geometry().bottom() <= head.height()
    assert all(board.head(key).band.isHidden() for key in KEYS[1:])  # the others stay as they were
    _assert_placed(boarded)
    _band_said(boarded, "module_m1")  # taken back: its name alone again, the page as it was
    assert head.band.isHidden() and board.shown_cells == rest


def test_a_panel_other_blocks_filtered_names_them_beside_its_name_and_the_banner_says_once_what_they_keep(boarded):
    window, board = boarded.window, boarded.board
    words = importlib.import_module(PKG + ".core.modules.band_words")
    theirs = words.told(words.KEPT, [words.Counted("L", "places", "12", "48", by=("Filters", "Mixed"), held=True)],
                        filtered=True, theirs=True)
    least = grid.least_of(grid.HEAD)[1]
    for key in KEYS[1:]:
        _band_said(boarded, key, figures=theirs)
    _band_said(boarded, KEYS[0], CHOICE, words.told(words.KEPT, [words.Counted(
        "L", "places", "12", "48", by=("Mixed",), held=True, also=True)], filtered=True))
    board.refresh_banner()
    for key in KEYS[1:]:
        head = board.head(key)
        assert head.band.isHidden() and head.by.isVisible() and head.by.full() == "filtered by « Filters, Mixed »"
        # its tooltip: what the layers keep, then what its « × » does
        assert head.by.toolTip().split("\n") == ["12 of 48 places kept by « Filters, Mixed »",
                                                 "× Remove the filter of the layers of the panels"]
        assert board.shown_cells[grid.head_of(key)][3] == least  # still one line
        assert head.title.geometry().right() <= head.by.geometry().left()  # beside its name, not over it
        assert head.by.width() <= max(head.by.LEAST, head.width() // 2)
    own = board.head(KEYS[0])
    assert own.band.isVisible() and own.by.isHidden()  # its own filter: its band, with its « Unfilter »
    # The « × » of the chip is the « Unfilter » of the band it stands for (review of 24/12/2026: the band out of
    # sight, a panel others filtered had no way left to remove that filter)
    asked = []
    window.unfilter_block = lambda block, layer_id=None: asked.append(block)
    QtTest = importlib.import_module(BINDING + ".QtTest")
    QtTest.QTest.mouseClick(board.head(KEYS[1]).by, QtCore.Qt.MouseButton.LeftButton)
    assert asked == [window.block_of(KEYS[1])]
    kept = [note.text() for note in _notes(boarded) if note.property("fm_note") == "kept"]
    assert kept == ["12 of 48 places kept by « Filters, Mixed »"] == window.kept_notes  # once for the two panels
    window.set_layout("columns")  # in columns: beside the title of its block
    _flush()
    block = window.block_of(KEYS[1])
    assert block.by.isVisible() and block.by.full() == "filtered by « Filters, Mixed »" and block.band_slot.isHidden()
    window.set_layout("grid")
    _flush()
    assert board.head(KEYS[1]).by.isVisible()  # heads made again: said again
    _edit(boarded)  # while the page is edited the banner says how, nothing else
    board.refresh_banner()
    assert [note.property("fm_note") for note in _notes(boarded)] == ["help"]
    window.edit_button.click()
    _flush()
    for key in KEYS:
        _band_said(boarded, key)
    board.refresh_banner()
    assert all(board.head(key).by.isHidden() for key in KEYS) and window.kept_notes == []
    assert not [note for note in _notes(boarded) if note.property("fm_note") == "kept"]


def test_the_band_of_a_duo_is_in_the_head_of_its_lower_panel_whatever_order_the_heads_came_in(boarded):
    """The heads in another order than the blocks (a panel taken and added back): the page still follows the blocks,
    and the band of a duo made meanwhile stays in the head of its lower panel, never taken back by the upper one."""
    window, board = boarded.window, boarded.board
    window.add("module_m1", window.take("module_m1"))
    _flush()
    assert window.members == ["module_m2", "module_m3", "module_m1"] and list(board._heads)[0] == "module_m2"
    assert board._cells == _automatic(boarded)  # the order of the blocks, not that of the panels came
    _duo(boarded)
    duo, alone = window.block_of("module_m1"), window.block_of("module_m3")
    assert duo is window.block_of("module_m2") and window.band_hosts() == {"module_m2": duo, "module_m3": alone}
    upper, lower = board.head("module_m1"), board.head("module_m2")
    assert lower.band is duo.band and lower.isAncestorOf(duo.band) and upper.band is None
    assert board.head("module_m3").isAncestorOf(alone.band)
    assert all(board.head(key).isAncestorOf(window.column(key).pencil) for key in KEYS)
    assert board._cells == _automatic(boarded)
    order = grid.reading(board._cells)
    assert order.index(grid.head_of("module_m1")) < order.index(grid.head_of("module_m2"))
    window.set_layout("columns")
    assert duo.band_slot.isAncestorOf(duo.band) and alone.band_slot.isAncestorOf(alone.band)
    for key in ("module_m1", "module_m2"):  # a duo: the pencil on the line of its half
        assert window.column(key).header.isAncestorOf(window.column(key).pencil)
    assert alone.header.isAncestorOf(window.column("module_m3").pencil)


def test_a_panel_with_no_widget_keeps_its_head_and_offers_one(boarded):
    board, tab = boarded.board, boarded.tabs["m2"]
    asked = []
    tab.widget_command.connect(lambda command, row: asked.append((command, row)))
    module = dict(tab._module)
    module["rows"] = []
    tab.set_module(module)
    _flush()
    head = board.head("module_m2")
    assert board.active and grid.head_of("module_m2") in board._cells and head.add.isVisibleTo(head)
    assert head.add.objectName() == "pushButton_panels_window_add_widget" and head.add.text() == "Add widget"
    assert not board.head("module_m1").add.isVisibleTo(board.head("module_m1"))
    head.add.click()
    assert asked == [("add", "")]


# --- the buttons of the margin in the head (6f) ---------------------------------------------------------------------

def _margin_module():
    return importlib.import_module(PKG + ".ui.widgets.action_margin")


def _head_wide(boarded, key, columns):
    """The head of ``key`` set ``columns`` wide on the page kept."""
    board, name = boarded.board, grid.head_of(key)
    cells = dict(board._cells)
    x, y, _wide, high = cells[name]
    cells[name] = (x, y, columns, high)
    boarded.window.set_grid(grid.written(cells), by_user=True)
    _flush()


def _one_under_the_other(boarded):
    """The page kept with the head of each panel on a row of its own."""
    board, cells, row = boarded.board, {}, 0
    for key, rows in board._panels:
        for name, x in [(grid.head_of(key), 0)] + [(name, 3 * index) for index, (name, _kind) in enumerate(rows)]:
            _x, _y, wide, high = board._cells[name]
            cells[name] = (0, row, grid.COLUMNS, high) if grid.panel_of(name) else (x, row, 3, high)
            row += high if grid.panel_of(name) else 0
        row = grid.rows_of(cells)
    boarded.window.set_grid(grid.written(cells), by_user=True)
    _flush()


def test_filtered_by_takes_no_room_from_the_buttons_of_the_margin_of_a_head(boarded):
    """Review of 24/12/2026: the chip counted as a button of the head, the buttons of its margin went under its name
    when it came, and the page grew by a line each time another panel filtered its layers."""
    window, board, tabs = boarded.window, boarded.board, boarded.tabs
    words = importlib.import_module(PKG + ".core.modules.band_words")
    tabs["m1"].set_margin(True)
    _flush()
    head, margin = board.head("module_m1"), tabs["m1"].actions
    assert head.margin is margin
    # as narrow as its buttons stay beside its name: a column less and they go under it
    columns = next(wide for wide in range(2, 13) if (_head_wide(boarded, "module_m1", wide) or True)
                   and board.head("module_m1").inline.indexOf(margin) >= 0)
    head = board.head("module_m1")
    rows, least = board.shown_cells[grid.head_of("module_m1")][3], window.block_of("module_m1").minimumSizeHint()
    theirs = words.told(words.KEPT, [words.Counted("L", "places", "12", "48", by=("Filters", "Mixed"), held=True)],
                        filtered=True, theirs=True)
    _band_said(boarded, "module_m1", figures=theirs)
    head = board.head("module_m1")
    assert head.by.full() == "filtered by « Filters, Mixed »" and not head.by.isHidden()
    assert head.inline.indexOf(margin) >= 0 and head.below.indexOf(margin) < 0  # its buttons stay on its line
    assert board.shown_cells[grid.head_of("module_m1")][3] == rows  # and the page is as it was
    assert board.shown_cells[grid.head_of("module_m1")][2] == columns
    assert head.by.minimumSizeHint().width() == 0  # it asks for none: what its name leaves
    assert window.block_of("module_m1").minimumSizeHint() == least  # nor does it hold its block wider
    assert head.by.geometry().right() <= margin.geometry().left()
    head.by.resize(10, head.by.height())
    assert not head.by.drawn()  # less than its « … »: nothing drawn, rather than a frame around nothing
    head.by.grab()


def test_the_head_of_the_panel_that_holds_the_margin_shows_its_buttons_in_a_row_and_gives_them_back_in_columns(
        boarded):
    """What is done on the map with the choice of a panel, in its head on the page: the buttons of its margin
    (ui/widgets/action_margin.py), lent as its pencil, never a copy; smaller, in a row beside its name, the head as
    high as before. None in the head of a panel that does not hold it."""
    window, board, tabs = boarded.window, boarded.board, boarded.tabs
    _duo(boarded)
    least = grid.least_of(grid.HEAD)[1]
    margin = tabs["m1"].actions
    assert board._head_rows["module_m1"] == least  # the head above of a duo holds no band
    tabs["m1"].set_margin(True)
    _flush()
    head = board.head("module_m1")
    assert head.margin is margin and margin.seated() and margin.parentWidget() is head
    assert head.inline.indexOf(margin) >= 0 and margin.isVisible() and not margin.room.isVisible()
    shown = [button for button in margin.buttons.values() if button.isVisible()]
    assert [name for name, button in margin.buttons.items() if button.isVisible()] == list(
        _margin_module().FEATURES) + ["more"]
    assert {button.y() for button in shown} == {0} and [button.x() for button in shown] == [24 * index for index in
                                                                                           range(len(shown))]
    assert {(button.width(), button.height()) for button in shown} == {(22, 22)}
    assert {button.property("fm_margin") for button in margin.buttons.values()} == {"head"}
    assert board._head_rows["module_m1"] == least and head.title.width() >= _board_module().NAME_ROOM
    assert head.geometry().contains(margin.geometry().translated(head.pos()))
    for key in ("module_m2", "module_m3"):  # theirs are in their heads, hidden: they do not hold one
        assert board.head(key).margin is tabs[key[len("module_"):]].actions and board.head(key).margin.isHidden()
    asked = []
    margin.asked.connect(lambda name, on: asked.append((name, on)))
    margin.buttons["zoom"].click()
    margin.buttons["pick"].click()
    assert asked == [("zoom", False), ("pick", True)] and margin.buttons["pick"].isChecked()
    assert board.owner_of(margin.buttons["zoom"]) is tabs["m1"]  # the keys of its panel act from there
    window.set_layout("columns")
    _flush()
    assert not margin.seated() and margin.parentWidget() is tabs["m1"] and margin.isVisible() and margin.room.isVisible()
    assert {(button.width(), button.height()) for button in margin.buttons.values() if button.isVisible()} == {(32, 32)}
    assert {button.property("fm_margin") for button in margin.buttons.values()} == {"true"}
    assert margin.width() == 32 and margin.buttons["pick"].isChecked()  # the same buttons, pressed as they were
    window.set_layout("grid")
    _flush()
    assert margin.seated() and board.head("module_m1").margin is margin and margin.isVisible()


def test_a_head_too_narrow_for_the_buttons_beside_its_name_takes_them_on_a_line_under_it(boarded, monkeypatch):
    window, board, tabs = boarded.window, boarded.board, boarded.tabs
    _duo(boarded)
    tabs["m1"].set_margin(True)
    _flush()
    head, margin, name = board.head("module_m1"), tabs["m1"].actions, grid.head_of("module_m1")
    least, room = grid.least_of(grid.HEAD)[1], _board_module().NAME_ROOM
    _head_wide(boarded, "module_m1", 3)
    assert head.below.indexOf(margin) >= 0 and head.inline.indexOf(margin) < 0 and margin.isVisible()
    higher = board._cells[name][3]
    assert higher == board._measured()["module_m1"] > least and head.title.width() >= room  # the name whole
    assert head.rect().contains(margin.geometry()) and margin.y() > head.title.geometry().bottom()
    _assert_placed(boarded)
    _edit(boarded)  # its "+" shows: the buttons stay where they are
    assert head.plus.isVisible() and head.below.indexOf(margin) >= 0
    window.edit_button.click()
    _flush()
    _head_wide(boarded, "module_m1", 6)
    assert head.inline.indexOf(margin) >= 0 and board._cells[name][3] == least and head.title.width() >= room
    _assert_placed(boarded)
    # Other buttons, another width: placed again (the room of the name made larger than the head here)
    monkeypatch.setattr(_board_module(), "NAME_ROOM", head.width())
    margin.set_tools(margin.buttons)
    _flush()
    assert head.below.indexOf(margin) >= 0 and board._cells[name][3] == higher
    monkeypatch.setattr(_board_module(), "NAME_ROOM", 0)
    margin.set_tools(_margin_module().FEATURES)
    _flush()
    assert head.inline.indexOf(margin) >= 0 and board._cells[name][3] == least
    tabs["m1"].set_margin(False)  # hidden: no line of its own
    _flush()
    assert margin.isHidden() and board._cells[name][3] == least


def test_a_head_narrower_than_the_row_of_its_buttons_takes_them_on_more_lines_none_cut(boarded):
    """Three columns of the narrowest page of twelve, a panel with every button (a point cloud has ten): under its
    name, its buttons on as many lines as its width needs, each a row of the page; back on one line once the head is wide."""
    window, board, tabs = boarded.window, boarded.board, boarded.tabs
    _duo(boarded)
    tabs["m1"].set_margin(True)
    _flush()
    head, margin, name = board.head("module_m1"), tabs["m1"].actions, grid.head_of("module_m1")
    margin.set_tools(margin.buttons)
    _flush()
    window.resize(1125, 700)
    _flush()
    _one_under_the_other(boarded)
    _head_wide(boarded, "module_m1", 3)
    one_line = margin.line_width()
    assert board.shown_columns == grid.COLUMNS and board.shown_cells[name][2] == 3
    assert head.below.indexOf(margin) >= 0 and head.width() - 14 < one_line  # its contents margins: 10 and 4
    shown = [button for button in margin.buttons.values() if button.isVisible()]
    assert len(shown) == 11 and margin.height() == 2 * 22 + 2 and margin.width() < one_line
    assert all(margin.rect().contains(button.geometry()) for button in shown)
    assert len({(button.x(), button.y()) for button in shown}) == 11 and {button.y() for button in shown} == {0, 24}
    assert [button.x() for button in shown if button.y() == 0] == [24 * index for index in range(
        (margin.width() + 2) // 24)]
    assert shown[-1] is margin.buttons["more"]  # at the end, as on one line
    assert head.rect().contains(margin.geometry())
    assert board._cells[name][3] == board._measured()["module_m1"]
    _assert_placed(boarded)
    window.resize(1300, 700)
    _flush()
    _head_wide(boarded, "module_m1", 6)
    assert margin.size() == QtCore.QSize(one_line, 22)
    assert [button.x() for button in shown] == [24 * index for index in range(11)] and {
        button.y() for button in shown} == {0}


def test_buttons_changed_on_more_lines_are_laid_out_again_on_one(boarded, monkeypatch):
    """Review: a layout disabled while the buttons were on more lines dropped the request of a change of them; enabled
    again on one line, it laid nothing out until the next resize, More left under the line, out of the margin."""
    window, tabs = boarded.window, boarded.tabs
    monkeypatch.setattr(grid, "WIDE_FROM", 700)  # twelve columns in a narrow window: a head of three is narrow
    _duo(boarded)
    tabs["m1"].set_margin(True)
    _flush()
    margin = tabs["m1"].actions
    every = [name for name in margin.buttons if name != "more"]
    margin.set_tools(every)
    window.resize(800, 700)
    _flush()
    _one_under_the_other(boarded)
    _head_wide(boarded, "module_m1", 3)
    assert margin.height() == 2 * 22 + 2
    margin.set_tools(every[:-1])  # one less, still on two lines (a layer of the panel changed)
    _flush()
    assert margin.height() == 2 * 22 + 2
    margin.set_tools(every[:3])  # on one line now

    def one_line():
        shown = [button for button in margin.buttons.values() if button.isVisible()]
        return margin.height() == 22 and [(button.x(), button.y()) for button in shown] == [
            (24 * index, 0) for index in range(len(shown))]
    assert one_line()  # at once, not after the next resize
    _flush()
    assert one_line()
    margin.set_tools(every[:-1])
    _flush()
    window.resize(1300, 700)
    _flush()
    _head_wide(boarded, "module_m1", 6)
    assert one_line() and margin.buttons["more"].isVisible()


def test_buttons_changed_after_a_measure_at_another_width_stay_within_the_margin(boarded):
    """Second review: measured at another width (``need`` of a head not placed yet), the margin is on more lines; a
    change of its buttons resizes it, its head places it again within that resize, and the change went on with the
    lines of before: buttons out of the margin, for good."""
    tabs = boarded.tabs
    _duo(boarded)
    tabs["m1"].set_margin(True)
    _flush()
    head, margin = boarded.board.head("module_m1"), tabs["m1"].actions
    assert head.inline.indexOf(margin) >= 0 and margin.isVisible()
    head._fit_margin(100)  # the width of a head never placed
    margin.set_tools(_margin_module().FEATURES[:-1])  # one button less

    def outside():
        return [name for name, button in margin.buttons.items()
                if button.isVisible() and not margin.rect().contains(button.geometry())]
    assert outside() == []
    _flush()
    assert outside() == [] and margin.height() == 22 and head.inline.indexOf(margin) >= 0


def _sheet():
    """The style sheets of the dock, as the plugin gives them to the window: the height of a head is measured on them."""
    loader = importlib.import_module(PKG + ".ui.styles.style_loader")
    return loader.StyleLoader.load_stylesheet("default")


def test_with_the_sheets_of_the_dock_the_buttons_beside_the_name_add_no_row_and_under_it_one(boarded):
    """Review of the bench of 22/12/2026: a head of three rows at 1600 px with its buttons beside its name was as high
    without them (the padding of the frames of the dock, a name of 27 px); the buttons of 22 px never make it higher.
    Under its name, its buttons make it one row higher (``BELOW_GAP``), never two. The margin seated anew (the page
    left and laid out again) is measured in its row, never in its column of 32 px."""
    window, board, tabs = boarded.window, boarded.board, boarded.tabs
    window.setStyleSheet(_sheet())
    window.resize(1600, 900)
    _duo(boarded)
    _flush()
    head, margin, name = board.head("module_m1"), tabs["m1"].actions, grid.head_of("module_m1")
    bare = board._head_rows["module_m1"]
    tabs["m1"].set_margin(True)
    _flush()
    assert head.inline.indexOf(margin) >= 0 and margin.isVisible() and board._head_rows["module_m1"] == bare
    board.release_all()
    _flush()
    board.decide()  # a new head, the margin seated before the head is placed
    _flush()
    head = board.head("module_m1")
    assert head.inline.indexOf(margin) >= 0 and board._head_rows["module_m1"] == bare == board._cells[name][3]
    _head_wide(boarded, "module_m1", 3)
    assert head.below.indexOf(margin) >= 0 and board._cells[name][3] == bare + 1


def test_a_head_that_fails_to_give_its_margin_back_does_not_keep_the_others(boarded):
    board, tabs = boarded.board, boarded.tabs
    for tab in tabs.values():
        tab.set_margin(True)
    _flush()

    def gone():
        raise RuntimeError("wrapped C/C++ object has been deleted")
    tabs["m1"]._configure = gone
    try:
        board.release_all()
    finally:
        del tabs["m1"]._configure  # the window gives its pages back after the test
    assert not board._heads and not any(tab.actions.seated() for tab in tabs.values())
    assert all(tab.actions.parentWidget() is tab for tab in tabs.values())


def test_a_panel_leaving_the_window_takes_its_margin_back_beside_its_rows(boarded):
    window, board, tab = boarded.window, boarded.board, boarded.tabs["m1"]
    tab.set_margin(True)
    _flush()
    assert tab.actions.seated() and tab.actions.isVisible()
    page = window.take("module_m1")
    assert page is tab and not tab.actions.seated() and tab.actions.parentWidget() is tab
    assert not tab.actions.isHidden() and not tab.actions.room.isHidden()  # as the dock shows it
    window.add("module_m1", page)
    _flush()
    assert tab.actions.seated() and board.head("module_m1").margin is tab.actions and tab.actions.isVisible()


# --- the map -------------------------------------------------------------------------------------------------------

def test_the_map_is_a_tile_at_the_top_right_of_the_page_and_among_the_blocks_in_columns(boarded):
    window, board = boarded.window, boarded.board
    made, _let_go = fake_map(window)
    window.set_map_shown(True)
    _flush()
    window_map = window.window_map
    assert window_map.parentWidget() is board.surface and window_map.isVisible() and made
    assert window.map_on_page() and not window.map_in_row() and window.splitter.indexOf(window_map) < 0
    assert not window.map_squeezed
    assert board._cells == _automatic(boarded, with_map=True)
    x, y, wide, _high = board._cells["map"]
    assert y == 0 and x + wide == grid.COLUMNS
    _assert_placed(boarded)
    window.set_layout("columns")
    _flush()
    assert window_map.parentWidget() is window.splitter and window_map.isVisible() and window.map_in_row()
    window.set_layout("grid")
    _flush()
    assert window_map.parentWidget() is board.surface and window_map.isVisible()
    _assert_placed(boarded)
    window.set_map_shown(False)
    _flush()
    assert window_map.isHidden() and "map" not in board._cells and board._cells == _automatic(boarded)


def test_the_map_shown_on_a_kept_page_is_at_its_top_right_the_heads_beside_it_the_tiles_it_covers_under_it(boarded):
    window, board = boarded.window, boarded.board
    fake_map(window)
    window.set_grid(grid.written(board._cells))  # a page kept without the map
    kept = dict(window.grid_items)
    window.set_map_shown(True)
    _flush()
    wide, high = grid.size_of(grid.MAP)
    left = grid.COLUMNS - wide
    assert board._cells["map"] == (left, 0, wide, high) and window.grid_items == kept  # not written: shown only
    for name, (x, y, across, _rows) in board._cells.items():
        if grid.panel_of(name) and y < high:
            assert x + across <= left, name  # a head beside it, never under it
    assert board._cells[grid.head_of("module_m1")][:3] == (0, 0, left)
    _assert_placed(boarded)
    window.set_map_shown(False)
    _flush()
    assert "map" not in board._cells and board._cells == kept


def test_back_in_columns_a_double_click_on_the_handle_of_the_map_gives_it_its_automatic_width(boarded):
    window = boarded.window
    fake_map(window)
    window.set_map_shown(True)
    _flush()
    window.set_layout("columns", by_user=True)  # the map in the middle of the blocks again, its handles with it
    _flush()
    window_map, splitter = window.window_map, window.splitter
    assert window_map.parentWidget() is splitter and window_map.isVisible()
    assert splitter.indexOf(window_map) == 2
    splitter.moveSplitter(window_map.x() + 60 - splitter.handleWidth(), splitter.indexOf(window_map))
    _flush()
    assert window.map_width == window_map.width()
    handle = splitter.handle(splitter.indexOf(window_map))
    assert handle.toolTip() == "Drag to size the map. Double-click: its automatic width again"
    _double_click(handle)
    _flush()
    assert window.map_width is None and window.map_state() == {"shown": True}


# --- a tile ------------------------------------------------------------------------------------------------------

def test_with_nothing_set_a_tile_is_as_high_as_what_it_holds_needs(boarded):
    """A figure cut at half its height, a drop-down list in a tile of twelve rows, a chart of three bars in one half
    empty: the rows of a tile came from its kind alone (22/12/2026, the first captures of the page)."""
    board = boarded.board
    sizes, width = board.sizes(), board.page_width()
    for row_id, lent in board._lent.items():
        tile, kind = lent.frame, lent.kind
        wide, rows = board._cells[row_id][2:]
        assert (wide, rows) == sizes[row_id] and wide == grid.size_of(kind)[0], row_id
        assert rows == grid.fitted_rows(kind, tile.edges() + lent.natural + lent.unseen(), lent.grows,
                                        not tile.figure), row_id
        high = grid.rect_of(board.shown_cells[row_id], width, board.shown_columns)[3]
        assert tile.height() == high and lent.natural == tile.need() - lent.taken(), row_id
        if rows < grid.MOST_FITTED:
            assert tile.room(high) >= lent.natural, row_id  # shown whole: nothing scrolls in it, nothing is cut
        if not lent.grows and not lent.steady:
            assert tile.room(high) - lent.natural < grid.ROW, row_id  # and no row more than it needs
    figure = board._lent["m2.w1"]
    assert figure.frame.figure and not figure.grows
    assert figure.control.height() >= figure.control.sizeHint().height()  # its number whole


def test_a_tile_follows_what_its_control_asks_for(boarded):
    board = boarded.board
    lent = next(item for item in board._lent.values() if not item.grows and not item.frame.figure)
    row_id, before = lent.row_id, board._cells[lent.row_id][3]
    lent.control.setMinimumHeight(lent.control.sizeHint().height() + 3 * grid.ROW)  # its list has three lines more
    _flush()
    assert board._cells[row_id][3] == before + 3 == board.sizes()[row_id][1]
    _assert_placed(boarded)
    lent.control.setMinimumHeight(0)
    _flush()
    assert board._cells[row_id][3] == before
    _assert_placed(boarded)


def test_a_tile_keeps_its_column_for_a_few_lines_more_beside_it_not_for_another_page(boarded, monkeypatch):
    """25/12/2026: the page laid out again for a line more in a list is told where its tiles stand (``grid.steady``);
    not once one is folded, asks for many rows more, or when the page is reset."""
    board, told = boarded.board, []
    steady = grid.steady
    monkeypatch.setattr(grid, "steady", lambda lay, stood: told.append(dict(stood or {})) or steady(lay, stood))
    lent = next(item for item in board._lent.values() if not item.grows and not item.frame.figure)
    natural, cells = lent.control.sizeHint().height(), dict(board._cells)

    def asks(rows):
        told.clear()
        lent.control.setMinimumHeight(natural + rows * grid.ROW if rows else 0)
        _flush()
        return told[0]

    assert asks(1) == cells
    now = dict(board._cells)
    assert now[lent.row_id][3] == cells[lent.row_id][3] + 1
    assert asks(2) == now
    assert asks(2 + grid.LOW + 1) == {}  # many rows at once
    asks(0)
    told.clear()
    board.adjusted()  # Reset, another project
    assert told[0] == {}
    told.clear()
    board.lay_out()
    assert told[0] == board._cells
    monkeypatch.setattr(lent.holder, "isCollapsed", lambda: True, raising=False)
    told.clear()
    board.sync()
    _flush()
    assert told[0] == {}


def test_a_narrow_page_is_told_where_its_tiles_stand_in_as_many_columns(boarded, monkeypatch):
    window, board, told = boarded.window, boarded.board, []
    flowed = grid.flowed
    monkeypatch.setattr(grid, "flowed", lambda items, columns, names=None, rows=None, stood=None: told.append(
        (columns, dict(stood or {}))) or flowed(items, columns, names, rows, stood))
    window.resize(900, 700)
    _flush()
    assert board.shown_columns == grid.HALF and told[0] == (grid.HALF, {})
    told.clear()
    board.lay_out()
    assert (grid.HALF, board.shown_cells) in told
    told.clear()
    board.window.set_grid(grid.written(board._cells), by_user=True)  # by the user: each tile where it lands
    _flush()
    assert told and all(stood == {} for _columns, stood in told)


def test_tiles_end_at_the_same_pixel_and_what_they_hold_is_as_wide_in_every_column(boarded):
    window, board, seen, own = boarded.window, boarded.board, set(), {}
    for more in range(13):
        window.resize(1300 + more, 700)
        _flush()
        _assert_placed(boarded)
        width, wide = board.page_width(), {}
        for name, cell in board.shown_cells.items():
            if name not in board._lent or board._lent[name].frame.property("fm_joined") in ("first", "middle"):
                continue
            frame, spare = board._lent[name].frame, grid.spare_of(cell, width, board.shown_columns)
            seen.add(spare)
            margins = frame.layout().contentsMargins()
            wide.setdefault((cell[2], frame.figure), set()).add(frame.width() - margins.left() - margins.right())
            own.setdefault(name, set()).add((spare, margins.right() - spare))
        assert all(len(widths) == 1 for widths in wide.values()), (more, wide)
    assert seen == {0, 1}
    # Its margin has the pixel more while it is spare, and gives it back
    assert any(len(found) == 2 for found in own.values()), own
    assert all(len({margin for _spare, margin in found}) == 1 for found in own.values()), own


def test_a_chart_read_after_the_page_followed_its_panels_is_shown_whole(boarded):
    """Read once on the page (a pie of more parts, the histogram of a range that comes with its bars), what draws
    larger asked for more than its tile was laid out for: it went under the edge of its tile."""
    board, tab = boarded.board, boarded.tabs["m3"]
    tab._rows["m3.w1"]["shape"] = "pie"
    chart = _view(tab, "m3.w1")[1].chart
    chart.shape = "pie"
    chart.set_bars([])
    chart._fit()
    board.sync()
    _flush()
    lent = board._lent["m3.w1"]
    assert lent.grows
    rows = board._cells["m3.w1"][3]
    many = [dict(value=f"v{number}", count=20 - number) for number in range(16)]
    chart.set_bars(many)
    chart._fit()
    _flush()
    _flush()
    assert board._cells["m3.w1"][3] > rows  # the rows its parts need
    high = lent.frame.height()
    assert lent.frame.room(high) >= lent.natural + chart.offered and lent.natural == lent.frame.need() - lent.taken()
    assert lent.frame.area.verticalScrollBar().maximum() == 0  # nothing scrolls in it
    _assert_placed(boarded)


def test_a_line_that_says_an_error_under_a_chart_takes_its_height_from_the_chart(boarded):
    """What takes the height its tile offers took it all: the line of its error went under the edge of the tile."""
    board, tab = boarded.board, boarded.tabs["m3"]
    chart = _columns_chart(boarded)
    board.sync()
    _flush()
    lent = board._lent["m3.w1"]
    assert lent.grows and chart.offered > 0
    rows, offered = board._cells["m3.w1"][3], chart.offered
    tab.set_error("m3.w1", "Its layer is no longer in the project.")
    _flush()
    assert not lent.error.isHidden() and board._cells["m3.w1"][3] == rows  # the rows of its kind, as before
    assert 0 < chart.offered < offered  # the chart gives the line its height
    high = lent.frame.height()
    assert lent.frame.room(high) >= lent.natural + chart.offered
    tab.set_error("m3.w1", "")
    _flush()
    assert chart.offered == offered


def test_a_tile_folded_by_the_user_is_as_high_as_its_name_its_error_line_folded_with_it(boarded, monkeypatch):
    board, tab = boarded.board, boarded.tabs["m3"]
    lent = board._lent["m3.w1"]
    folded = [True]
    monkeypatch.setattr(lent.holder, "isCollapsed", lambda: folded[0], raising=False)  # QgsCollapsibleGroupBox
    board.sync()
    _flush()
    assert board._cells["m3.w1"][2:] == (grid.size_of("chart")[0], _board_module().FOLDED_ROWS)
    _assert_placed(boarded)
    tab.set_error("m3.w1", "Its layer is no longer in the project.")
    assert lent.error.isHidden()  # folded with its tile, as in its row
    folded[0] = False
    board.sync()
    _flush()
    assert board._cells["m3.w1"][2:] == board.sizes()["m3.w1"] != (grid.size_of("chart")[0],
                                                                   _board_module().FOLDED_ROWS)
    tab.set_error("m3.w1", "Its layer is no longer in the project.")
    assert not lent.error.isHidden()


def test_in_a_tile_set_lower_than_it_needs_a_chart_draws_smaller_and_the_page_keeps_the_tile(boarded):
    """A tile can be smaller than what it holds (decision 3 of the plan of lot 6): what draws draws smaller, down to
    what still draws well, then it scrolls in its tile; the rows set stay those set."""
    window, board = boarded.window, boarded.board
    chart = _columns_chart(boarded)
    lent = board._lent["m3.w1"]
    automatic = dict(board._cells)
    natural = lent.natural
    x, y, wide, _high = automatic["m3.w1"]
    low = grid.rows_for(lent.frame.edges() + natural) - 1  # a row lower than it needs, whatever the fonts
    assert low >= 1
    page = grid.settled({**automatic, "m3.w1": (x, y, wide, low)}, "m3.w1", grid.COLUMNS, grid.KEPT)
    window.set_grid(grid.written(page), by_user=True)
    _flush()
    _flush()
    assert board._cells["m3.w1"][3] == low and lent.natural == natural  # what it needs, measured as before
    room = lent.frame.room(lent.frame.height())
    assert chart.offered == max(room - natural, chart._least_offer()) < 0 and chart.taken_height() == chart.offered
    if room - natural >= chart._least_offer():
        assert lent.frame.area.verticalScrollBar().maximum() == 0  # drawn smaller: nothing scrolls
    tall = grid.settled({**automatic, "m3.w1": (x, y, wide, 2 * automatic["m3.w1"][3])}, "m3.w1", grid.COLUMNS,
                        grid.KEPT)
    window.set_grid(grid.written(tall), by_user=True)
    _flush()
    _flush()
    assert chart.offered == lent.frame.room(lent.frame.height()) - lent.natural > 0 and lent.natural == natural
    window.set_grid(None, by_user=True)
    _flush()
    _flush()
    assert board._cells == automatic and lent.natural == natural
    _assert_placed(boarded)


def test_a_chart_takes_the_height_its_tile_leaves_and_has_that_of_the_dock_again_in_columns(boarded):
    window, board = boarded.window, boarded.board
    chart = _columns_chart(boarded)
    window.set_layout("columns")
    _flush()
    in_dock = chart.height()
    window.set_layout("grid")
    _flush()
    lent = board._lent["m3.w1"]
    width = board.page_width()
    high = grid.rect_of(board.shown_cells["m3.w1"], width, board.shown_columns)[3]
    assert chart.offered == lent.frame.room(high) - lent.natural > 0 and chart.height() > in_dock
    window.set_layout("columns")
    _flush()
    assert chart.offered == 0 and chart.height() == in_dock


def test_the_menu_of_a_tile_does_what_its_margin_button_did(settings, boarded):
    board, tab = boarded.board, boarded.tabs["m3"]
    button = _view(tab, "m3.w1")[0]
    rows = []
    tab.changed.connect(rows.append)
    menu = board.menu("module_m3", board._lent["m3.w1"])
    use = next(action for action in menu.actions() if action.objectName() == "action_panels_window_use")
    assert use.isCheckable() and use.isChecked() and use.text() == "Use “Types”"
    use.trigger()
    assert not button.isChecked() and rows[-1]["on"] is False
    names = [action.objectName() for action in menu.actions()]
    commands = ["action_panels_window_" + name for name in ("filter", "unfilter", "undo", "redo", "reset")]
    assert commands == [name for name in names if name.startswith("action_panels_window_")
                        and name not in ("action_panels_window_use", "action_panels_window_fold")]
    head = board.menu("module_m3")  # the "⋯" of its head: the commands of the panel, its way back to the dock
    names = [action.objectName() for action in head.actions() if action.objectName()]
    assert names == commands + ["action_panels_window_back"]


def test_a_figure_folds_from_its_menu(boarded):
    tab, board = boarded.tabs["m2"], boarded.board
    menu = board.menu("module_m2", board._lent["m2.w1"])
    folds = [action for action in menu.actions() if action.objectName() == "action_panels_window_fold"]
    if not hasattr(_view(tab, "m2.w1")[3], "setCollapsed"):  # a plain group box without QGIS: nothing folds
        assert not folds
        return
    fold = folds[0]
    rows = []
    tab.changed.connect(rows.append)
    fold.trigger()
    assert rows and rows[-1].get("collapsed") is True


def test_a_choice_of_the_menu_made_after_its_row_was_built_again_acts_on_the_new_one(settings, boarded):
    tab, board = boarded.tabs["m3"], boarded.board
    menu = board.menu("module_m3", board._lent["m3.w1"])
    use = next(action for action in menu.actions() if action.objectName() == "action_panels_window_use")
    old = _view(tab, "m3.w1")[0]
    module = dict(tab._module)
    module["rows"] = [dict(row, title="Renamed") if row["id"] == "m3.w1" else row for row in module["rows"]]
    tab.set_module(module)
    _flush()
    assert _view(tab, "m3.w1")[0] is not old
    use.trigger()  # it was checked: unchecked now
    assert not _view(tab, "m3.w1")[0].isChecked()
    module["rows"] = [row for row in module["rows"] if row["id"] != "m3.w1"]
    tab.set_module(module)
    _flush()
    use.trigger()  # its row gone: nothing, no error


def test_the_keyboard_in_a_lent_control_names_its_panel(boarded):
    board, tabs = boarded.board, boarded.tabs
    control = _view(tabs["m3"], "m3.w1")[1]
    assert not tabs["m3"].isAncestorOf(control)
    assert board.owner_of(control) is tabs["m3"] and board.owner_of(board.tile("m1.w1")) is tabs["m1"]
    assert board.owner_of(boarded.window.heading) is None
    holds = controller_module.ModulesController._holds
    assert holds(tabs["m3"], control) and not holds(tabs["m1"], control)
    boarded.window.set_layout("columns")
    _flush()
    assert board.owner_of(control) is None and holds(tabs["m3"], control)


def test_in_the_list_a_field_of_a_tile_opened_the_keys_are_for_the_panel_of_the_tile(boarded):
    """A list is a window of its own: Ctrl+Z in its search undid in the dock (review of 25/12/2026)."""
    owner = boarded.tabs["m1"]
    fields = importlib.import_module(PKG + ".ui.widgets.check_field")
    field = fields.CheckField(owner.control("m1.w1"), "field", "Types")
    search = QtWidgets.QLineEdit()
    field.set_content(search)
    field.show()
    panels = importlib.import_module(PKG + ".ui.layout.section_panels").SectionPanels
    keyboard = types.SimpleNamespace(_panels_window=boarded.window)
    boarded.window.activateWindow()
    field.setFocus()
    assert panels.zones_focus(keyboard) == owner.host_id()
    field.showPopup()
    _flush()
    assert _app().focusWidget() is search and boarded.board.owner_of(search) is owner
    assert panels.zones_focus(keyboard) == owner.host_id()
    assert controller_module.ModulesController._holds(owner, search)
    field.popup.hide()


def test_a_lent_control_is_free_as_soon_as_its_panel_is(boarded):
    """The focus it lost with the operation is given back right then: a control still disabled would not take it."""
    tab, lent = boarded.tabs["m3"], boarded.board._lent["m3.w2"]
    tab.set_busy(True)
    boarded.board.refresh_banner()
    assert not lent.control.isEnabled()
    tab.set_busy(False)
    assert lent.control.isEnabled()


def test_the_focus_gone_to_the_banner_with_the_operation_is_given_back(boarded, monkeypatch):
    """The tile of a filter disabled, Qt hands its focus to the next widget: there Space would undo once more."""
    lost = controller_module.ModulesController._focus_lost
    owner = types.SimpleNamespace(_tabs=boarded.tabs, _holds=controller_module.ModulesController._holds)
    frame, other = boarded.board.tile("m3.w2"), boarded.board.tile("m1.w1")
    elsewhere = QtWidgets.QPushButton()
    for now, expected in ((None, True), (boarded.window.action_buttons["undo"], True), (other, False),
                          (elsewhere, False)):  # the user went to another panel, or window: left there
        monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda now=now: now))
        assert lost(owner, frame) is expected, now


# --- the banner: named actions -------------------------------------------------------------------------------------

def test_filter_applies_the_panels_that_wait_for_it_one_after_the_other_and_no_other(boarded):
    modules = boarded.modules
    modules.states = {"m1": dict(pending=True), "m2": dict(), "m3": dict(pending=True, auto=False)}
    boarded.board.refresh_banner()
    button = boarded.window.action_buttons["filter"]
    assert button.isEnabled() and button.toolTip() == "Filter the panels with changes to apply: Choose, Mixed"

    def a_pass(module_id, command):  # the pass of a panel is under way until the next tick
        modules._feedback = object()
        modules.states[module_id]["pending"] = False
        QtCore.QTimer.singleShot(0, lambda: setattr(modules, "_feedback", None))
    modules.on_run = a_pass
    button.click()
    assert modules.runs == [("m1", "filter")]  # the second waits for the first
    for _round in range(20):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.runs == [("m1", "filter"), ("m3", "filter")]


def test_filter_takes_a_panel_with_the_one_it_opens_with_as_the_bar_of_the_dock(boarded):
    """Audit of 21/12/2026: the banner ran each panel alone. The spatial filter below a choice kept the layers around
    on the choice of before, and the band said « + 2 layers ». Filter of the banner is asked as the bar of the dock
    asks it, and the next panel waits for the passes of the duo; the Filter of one panel (its note, its menu),
    Unfilter, Undo and Redo stay those of one panel."""
    modules, board = boarded.modules, boarded.board
    modules.states = {"m1": dict(pending=True), "m2": dict(), "m3": dict(pending=True, applied=True, undo=True)}

    def a_duo(module_id, command):  # its passes follow each other: nothing else is said of them than ``working``
        modules.series = True
        modules.states[module_id]["pending"] = False
    modules.on_run = a_duo
    board.act("filter")
    assert modules.acted == [("m1", "filter")]  # the second waits for the series of the first
    for _round in range(10):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.acted == [("m1", "filter")]
    modules.series = False
    for _round in range(20):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.acted == [("m1", "filter"), ("m3", "filter")]
    modules.on_run, modules.series = None, False
    modules.states["m3"]["pending"] = True
    board.refresh_banner()
    apply = boarded.window.notes.findChild(QtWidgets.QPushButton, "pushButton_panels_window_apply_module_m3")
    assert apply.isEnabled()
    apply.click()  # the button of its note: Filter of that panel, and of no other
    assert modules.runs[-1] == ("m3", "filter") and len(modules.acted) == 2
    board.act("unfilter")
    board.act("undo")
    assert len(modules.acted) == 2 and modules.runs[-2:] == [("m3", "unfilter"), ("m3", "undo")]


def test_a_duo_is_one_entry_of_the_filter_of_the_banner(boarded):
    """Review of 21/12/2026: both halves of a duo waited in the queue. The first asked for the duo; its question on
    large targets refused, or its pass failed, nothing was applied and the second half, still waiting, asked for the
    duo again: the same question, the same error, a second time."""
    modules = boarded.modules
    modules.duos = {"m1": "m2", "m2": "m1"}
    modules.states = {"m1": dict(pending=True), "m2": dict(pending=True), "m3": dict(pending=True)}
    boarded.board.act("filter")  # nothing applied: the three still wait, as after a question refused
    for _round in range(20):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.acted == [("m1", "filter"), ("m3", "filter")]


def test_filter_leaves_a_panel_that_applies_by_itself_and_a_choice_not_valid(boarded):
    modules = boarded.modules
    modules.states = {"m1": dict(auto=True), "m2": dict(pending=True, valid=False), "m3": dict(pending=True)}
    boarded.board.act("filter")
    assert modules.runs == [("m3", "filter")]
    boarded.board.refresh_banner()
    notes = [label.text() for label in boarded.window.notes.findChildren(QtWidgets.QLabel)]
    assert "Applies automatically: Choose" in notes and "Mixed: changes to apply" in notes
    apply = boarded.window.notes.findChild(QtWidgets.QPushButton, "pushButton_panels_window_apply_module_m3")
    modules.runs.clear()
    apply.click()
    assert modules.runs == [("m3", "filter")]


def test_filter_of_the_banner_writes_the_bands_of_the_blocks_first_the_panel_that_waits_then_in_the_pass(boarded):
    """Review of 20/12/2026: the panels that wait were read before what was just set in the band of a block was
    written: the panel that it made wait was left out of that Filter."""
    modules = boarded.modules
    modules.states = {"m1": dict(), "m2": dict(), "m3": dict()}
    boarded.window.flush_bands = lambda: modules.states["m3"].update(pending=True)
    boarded.board.act("filter")
    del boarded.window.flush_bands
    assert modules.runs == [("m3", "filter")]


def _notes(boarded):
    return boarded.window.notes.findChildren(QtWidgets.QLabel, "label_panels_window_note")


def test_the_banner_says_the_line_of_a_panel_the_page_does_not_show(boarded):
    modules, board = boarded.modules, boarded.board
    modules.states = {"m1": dict(auto=True, applied=True), "m2": dict(), "m3": dict(pending=True)}
    boarded.tabs["m1"].set_status("Filter applied · 2 layer(s) · Applies automatically")
    boarded.tabs["m2"].set_status("The layers no longer carry this filter")
    boarded.tabs["m3"].set_status("Changes to apply · click Filter")
    board.refresh_banner()
    said = [(note.property("fm_note"), note.text()) for note in _notes(boarded)]
    assert said == [("pending", "Mixed: changes to apply"), ("status", "Choose: Filter applied · 2 layer(s)"),
                    ("status", "Figures: The layers no longer carry this filter"),
                    ("auto", "Applies automatically: Choose")]
    for line, slow, waits in (("Changes to apply · click Filter · 3 bars left out", False,
                               "Mixed: changes to apply · 3 bars left out"),
                              ("Filter applied · 1 layer(s)", False, "Mixed: changes to apply"),  # not said again yet
                              ("Slow on Roads · click Filter", True, "Mixed: Slow on Roads · click Filter")):
        modules.states["m3"] = dict(pending=True, slow=slow)
        boarded.tabs["m3"].set_status(line)
        board.refresh_banner()
        assert [note.text() for note in _notes(boarded) if note.property("fm_note") == "pending"] == [waits]
    boarded.window.set_layout("columns")  # each panel shows its own line there
    _flush()
    board.refresh_banner()
    assert not [note for note in _notes(boarded) if note.property("fm_note") == "status"]


def test_a_note_without_room_is_cut_with_an_ellipsis_and_the_urgent_one_the_least(boarded):
    modules, board = boarded.modules, boarded.board
    modules.states = {"m1": dict(auto=True), "m2": dict(auto=True), "m3": dict(pending=True)}
    for button in boarded.window.action_buttons.values():
        button.setText("")  # icons in QGIS, not words: the room they leave is about what « Map » takes
    boarded.window.resize(1600, 700)
    board.refresh_banner()
    _flush()
    assert all(note.shown_text() == note.text() for note in _notes(boarded))
    boarded.tabs["m1"].set_status("Filter applied on a great many layers of the project, one after the other")
    boarded.window.resize(1180, 700)  # little is left
    board.refresh_banner()
    _flush()
    urgent, *others = _notes(boarded)
    assert any(note.shown_text().endswith("…") for note in others)
    assert all(note.toolTip() == note.text() for note in _notes(boarded))
    assert urgent.property("fm_note") == "pending" and urgent.width() >= urgent.minimumSizeHint().width()
    assert boarded.window.heading.isHidden()  # the name of the window gave its room to the tabs and to what waits
    assert all(tab.shown_text() == tab.text() for tab in boarded.window.tab_buttons.values())


def test_short_of_room_the_notes_go_on_a_line_of_their_own_what_waits_never_cut_away(boarded):
    """A dock whose buttons have no icon: Filter, Undo, Redo and Unfilter in words leave the notes no room in a window
    of 900 px. They go under the line of the banner, as wide as it, what waits for Filter whole; back beside the
    actions once the window is wide again, never under the width what waits is read in."""
    modules, window = boarded.modules, boarded.window
    modules.states = {"m1": dict(auto=True), "m2": dict(auto=True), "m3": dict(pending=True)}
    assert [button.text() for button in window.action_buttons.values()] == ["Filter", "Undo", "Redo", "Unfilter"]
    window.resize(900, 700)
    boarded.board.refresh_banner()
    _flush()
    urgent = _notes(boarded)[0]
    filter_button = window.action_buttons["filter"]
    assert window.notes_below and urgent.property("fm_note") == "pending" and urgent.isVisible()
    assert urgent.shown_text() == urgent.text() and urgent.width() >= urgent.minimumSizeHint().width()
    assert window.notes.geometry().top() > filter_button.geometry().bottom()
    assert all(tab.shown_text() == tab.text() for tab in window.tab_buttons.values())
    # Their place in the line kept empty: the buttons keep their width (review of 19/12/2026, they stretched)
    assert filter_button.width() <= filter_button.sizeHint().width() + 1
    window.resize(1600, 700)  # room again for what they need beside the actions (cut with « … » there at most)
    _flush()
    assert not window.notes_below and urgent.width() >= urgent.minimumSizeHint().width()
    assert abs(window.notes.geometry().center().y() - filter_button.geometry().center().y()) <= 2
    window.resize(900, 700)
    _flush()
    window.show_tab("relations")  # hidden with the actions: no line of their own
    _flush()
    assert not window.notes_below and window.notes.isHidden()


def test_with_words_on_its_buttons_beside_map_the_note_that_waits_is_never_cut_away(boarded):
    """A dock whose buttons have no icon: Filter, Undo, Redo and Unfilter in words, and « Map », leave the notes
    less room. What waits for Filter is never under its least width, its panel named (on the line of the banner or
    under it); the tabs keep their words."""
    modules, window = boarded.modules, boarded.window
    modules.states = {"m1": dict(auto=True), "m2": dict(auto=True), "m3": dict(pending=True)}
    assert [button.text() for button in window.action_buttons.values()] == ["Filter", "Undo", "Redo", "Unfilter"]
    boarded.tabs["m1"].set_status("Filter applied on a great many layers of the project, one after the other")
    window.resize(1180, 700)
    boarded.board.refresh_banner()
    _flush()
    assert window.map_button.isVisible() and window.map_button.shown_text() == "Map"
    urgent, *others = _notes(boarded)
    assert urgent.property("fm_note") == "pending" and urgent.isVisible()
    assert urgent.width() >= urgent.minimumSizeHint().width() and urgent.shown_text().startswith("Mixed")
    assert all(note.toolTip() == note.text() for note in _notes(boarded))
    assert all(tab.shown_text() == tab.text() for tab in window.tab_buttons.values())


def test_unfilter_undo_and_redo_name_their_panels(boarded):
    modules = boarded.modules
    modules.states = {"m1": dict(applied=True, undo=True), "m2": dict(), "m3": dict(applied=True, undo=True,
                                                                                   redo=True)}
    boarded.board.refresh_banner()
    buttons = boarded.window.action_buttons
    assert buttons["undo"].toolTip() == "Undo in Choose, Mixed" and buttons["redo"].toolTip() == "Redo in Mixed"
    buttons["unfilter"].click()
    assert modules.runs == [("m1", "unfilter"), ("m3", "unfilter")]
    modules.runs.clear()
    buttons["redo"].click()
    assert modules.runs == [("m3", "redo")]  # one panel can: it is the one
    modules.runs.clear()
    buttons["undo"].click()  # two can: the user says which, nothing is undone yet
    assert modules.runs == []
    menu = buttons["undo"].findChild(QtWidgets.QMenu, "menu_panels_window_undo")
    assert [action.text() for action in menu.actions()] == ["Choose", "Mixed"]
    menu.actions()[1].trigger()
    assert modules.runs == [("m3", "undo")]
    menu.hide()


def test_nothing_waits_nothing_is_offered(boarded):
    boarded.modules.states = {"m1": dict(), "m2": dict(), "m3": dict()}
    boarded.board.refresh_banner()
    assert not any(button.isEnabled() for button in boarded.window.action_buttons.values())
    assert boarded.window.action_buttons["undo"].toolTip() == "Nothing to undo"


def _wait_queue(board):
    for _round in range(10):
        _app().processEvents()
        QtCore.QThread.msleep(board._wait.interval() + 5)
    _app().processEvents()


def test_the_apply_of_a_waiting_panel_is_named_by_its_title_in_any_language(boarded, monkeypatch):
    banner_module = importlib.import_module(PKG + ".ui.layout.panels_banner")
    words = {"{}: changes to apply": "{}：待应用", "Filter {}": "筛选 {}"}
    monkeypatch.setattr(banner_module, "_tr", lambda text: words.get(text, text))
    boarded.modules.states = {"m3": dict(pending=True)}
    boarded.board._said_last = None
    boarded.board.refresh_banner()
    apply = boarded.window.notes.findChild(QtWidgets.QPushButton, "pushButton_panels_window_apply_module_m3")
    assert apply is not None and apply.toolTip() == "筛选 Mixed"


def test_the_queue_of_filter_waits_for_a_question_on_large_targets_and_for_the_busy_plugin(boarded):
    modules, board = boarded.modules, boarded.board
    modules.states = {"m1": dict(pending=True), "m3": dict(pending=True)}

    def asks(module_id, _command):  # the first panel asks whether to filter its large targets
        modules.states[module_id]["pending"] = False
        if module_id == "m1":
            modules._confirming = "m1"
    modules.on_run = asks
    board.act("filter")
    _wait_queue(board)
    assert modules.runs == [("m1", "filter")]  # the next one waits for the answer
    boarded.dock._plugin_busy = True
    modules._confirming = None  # answered
    _wait_queue(board)
    assert modules.runs == [("m1", "filter")]  # the plugin busy: it still waits, it is not passed
    boarded.dock._plugin_busy = False
    _wait_queue(board)
    assert modules.runs == [("m1", "filter"), ("m3", "filter")]


def test_unfilter_leaves_a_panel_that_is_busy_or_edited(boarded):
    boarded.modules.states = {"m1": dict(applied=True, busy=True), "m3": dict(applied=True)}
    boarded.board.act("unfilter")
    assert boarded.modules.runs == [("m3", "unfilter")]


def test_the_banner_is_offered_again_once_a_question_is_refused(boarded):
    """Nothing tells the panels that a question on large targets was closed, or the plugin free again."""
    modules = boarded.modules
    modules.states = {"m1": dict(), "m2": dict(), "m3": dict(pending=True)}
    modules._confirming = "m3"
    boarded.board.refresh_banner()
    button = boarded.window.action_buttons["filter"]
    assert not button.isEnabled()
    modules._confirming = None
    for _round in range(60):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert button.isEnabled() and not boarded.board._again.isActive()


def test_a_panel_that_leaves_is_no_longer_waiting_for_filter(boarded):
    """Its id may be that of a panel of the next project."""
    board, modules, window = boarded.board, boarded.modules, boarded.window
    modules.states = {"m1": dict(pending=True), "m2": dict(), "m3": dict(pending=True)}
    modules.on_run = lambda *_args: setattr(modules, "_feedback", object())
    board.act("filter")
    assert modules.runs == [("m1", "filter")] and board._queue == ["module_m3"]
    page = window.take("module_m3")
    assert board._queue == []
    window.add("module_m3", page)
    modules._feedback = None
    for _round in range(20):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.runs == [("m1", "filter")]


# --- « Edit the page »: the tiles moved and sized (lot 6d) ---------------------------------------------------------

def _send(widget, kind, place, buttons, modifiers=None):
    """A mouse event at ``place`` of ``widget`` (a QPoint), the left button pressed or let go, or held (``buttons``)."""
    button = QtCore.Qt.MouseButton.NoButton if kind == QtCore.QEvent.Type.MouseMove else QtCore.Qt.MouseButton.LeftButton
    _app().sendEvent(widget, QtGui.QMouseEvent(
        kind, QtCore.QPointF(place), QtCore.QPointF(widget.mapToGlobal(place)), button, buttons,
        modifiers or QtCore.Qt.KeyboardModifier.NoModifier))


def _drag(widget, start, end, release=True):
    """Pressed at ``start`` of ``widget``, dragged past the drag distance then to ``end`` (in ``widget``), let go."""
    held = QtCore.Qt.MouseButton.LeftButton
    _send(widget, QtCore.QEvent.Type.MouseButtonPress, start, held)
    _send(widget, QtCore.QEvent.Type.MouseMove, start + QtCore.QPoint(0, 2 * _app().startDragDistance()), held)
    _send(widget, QtCore.QEvent.Type.MouseMove, end, held)
    if release:
        _send(widget, QtCore.QEvent.Type.MouseButtonRelease, end, QtCore.Qt.MouseButton.NoButton)
    _flush()


def _edit(boarded):
    """« Edit the page », from the "⋯" of the banner."""
    window = boarded.window
    window.more_button.click()
    menu = window.more_button.findChild(QtWidgets.QMenu, "menu_panels_window_more")
    actions = [action for action in menu.actions() if not action.isSeparator()]
    assert actions[0].objectName() == "action_panels_window_edit" and actions[0].text() == "Edit the page"
    assert actions[0].isEnabled()
    actions[0].trigger()
    menu.close()
    _flush()
    assert boarded.board.editing


def _grip(board, name):
    grip = board._grips[name]
    assert grip.parentWidget() is (board.window.window_map if name == grid.MAP else board.head(grid.panel_of(name))
                                   if grid.panel_of(name) else board.tile(name))
    return grip


def test_the_page_is_edited_from_the_menu_of_its_banner_and_done_from_it_a_grip_over_each_tile(boarded):
    window, board = boarded.window, boarded.board
    assert not board.editing and not board._grips and window.edit_button.isHidden()
    assert all(button.isHidden() for button in window.edit_actions.values())
    _edit(boarded)
    assert set(board._grips) == set(board.shown_cells)  # every tile, the head of every panel
    for name in board.shown_cells:
        grip = _grip(board, name)
        assert grip.isVisible() and grip.geometry() == grip.parentWidget().rect()
        assert grip.focusPolicy() == QtCore.Qt.FocusPolicy.StrongFocus
        edges = {edge.edges for edge in grip.edges}
        assert edges == ({1} if grid.panel_of(name) else {1, 2, 3})  # a head is as high as what it holds
    # The banner: the steps of the page and « Done » in the place of the actions on the panels and of its "⋯"
    assert all(button.isHidden() for button in window.action_buttons.values()) and window.more_button.isHidden()
    assert window.edit_button.isVisible() and window.edit_button.text() == "Done"
    assert all(button.isVisible() for button in window.edit_actions.values())
    assert not window.edit_actions["undo"].isEnabled() and not window.edit_actions["redo"].isEnabled()
    assert [window.edit_actions[step].toolTip() for step in ("undo", "redo")] == ["Undo (Ctrl+Z)", "Redo (Ctrl+Y)"]
    assert [window.edit_actions[step].accessibleName() for step in ("undo", "redo")] == ["Undo", "Redo"]
    board.refresh_banner()
    assert [note.text() for note in _notes(boarded)] == [
        "Drag a tile to move it, its edges to size it; Alt+arrows move it, Alt+Shift+arrows size it"]
    window.edit_button.click()  # « Done »
    _flush()
    assert not board.editing and not board._grips and window.edit_button.isHidden() and window.more_button.isVisible()
    assert all(button.isVisible() for button in window.action_buttons.values())
    assert not board.surface.findChildren(QtWidgets.QWidget, "widget_panels_window_grip")


def test_how_the_page_is_edited_is_never_cut_a_line_of_its_own_then_two(boarded):
    # 23/12/2026: at 1 600 px the banner read « …Alt+Shift+arrows size i… »
    window, board = boarded.window, boarded.board
    for button in window.action_buttons.values():
        button.setText("")  # icons in QGIS
    window.resize(1600, 700)
    _edit(boarded)
    board.refresh_banner()
    _flush()
    (note,) = _notes(boarded)
    words = note.fontMetrics().horizontalAdvance(note.text())
    line = note.fontMetrics().height()
    assert note.property("fm_note") == "help" and note.shown_text() == note.text()
    assert note.width() >= words and note.height() < 2 * line  # whole, on one line: beside the buttons or under them
    window.resize(1140, 700)  # the width it opens at: its buttons leave the line less than the words need
    _flush()
    assert window.notes_below and note.width() >= words and note.height() < 2 * line
    assert window.notes.geometry().top() >= window.edit_button.geometry().bottom()  # under the line of the buttons
    assert window.edit_button.isVisible() and window.edit_button.shown_text() == "Done"
    high = window.bar.height()
    window.resize(max(window.minimumSizeHint().width(), 640), 700)  # fewer than twelve columns: it says to widen it
    _flush()
    board.refresh_banner()
    _flush()
    (note,) = _notes(boarded)
    assert note.property("fm_note") == "help" and note.text().startswith("Widen the window")
    assert note.shown_text() == note.text() and note.height() >= note.heightForWidth(note.width())  # never cut
    assert window.notes.geometry().bottom() <= window.bar.height()
    window.edit_button.click()  # « Done »: the banner as before
    _flush()
    board.refresh_banner()
    _flush()
    assert not [note for note in _notes(boarded) if note.property("fm_note") == "help"]
    assert window.bar.height() <= high


def test_the_help_of_the_banner_takes_a_second_line_in_a_width_narrower_than_its_words():
    """As in the banner: its notes in a widget that never holds the banner wider (its width ignored), on a line of the
    banner (``PanelsWindow._make_bar``)."""
    banner = importlib.import_module(PKG + ".ui.layout.panels_banner")
    holder = QtWidgets.QWidget()
    lines = QtWidgets.QVBoxLayout(holder)
    lines.setContentsMargins(0, 0, 0, 0)
    notes = QtWidgets.QWidget(holder)
    notes.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
    row = QtWidgets.QHBoxLayout(notes)
    row.setContentsMargins(0, 0, 0, 0)
    lines.addWidget(notes)
    text = "Drag a tile to move it, its edges to size it; Alt+arrows move it, Alt+Shift+arrows size it"
    note = banner._Note(text, banner._Note.HELP, notes)
    cut = banner._Note(text, "info", notes)
    cut.hide()
    row.addWidget(note)
    row.addWidget(cut)
    row.addStretch(1)
    words, line = note.fontMetrics().horizontalAdvance(text), note.fontMetrics().height()
    narrow = words // 2 + 20
    try:
        assert note.minimumSizeHint().width() >= words and note.sizeHint().width() >= words  # it asks for its line
        assert cut.minimumSizeHint().width() == 0  # a note as the others gives way down to nothing
        assert note.heightForWidth(words + 8) < 2 * line <= note.heightForWidth(words // 2)
        assert holder.minimumSizeHint().width() < narrow  # the banner is never wider for it
        holder.resize(narrow, holder.heightForWidth(narrow))
        holder.show()
        _flush()
        assert note.width() <= narrow and note.height() > 1.5 * line and note.shown_text() == text  # two lines
        assert holder.height() >= note.height()
        note.grab()  # drawn on its lines without a fault
        holder.resize(words + 40, holder.heightForWidth(words + 40))
        _flush()
        assert note.width() >= words and holder.heightForWidth(words + 40) < 2 * line
    finally:
        holder.hide()
        holder.deleteLater()


def test_out_of_edit_a_tile_dragged_moves_nothing(boarded):
    board, window = boarded.board, boarded.window
    cells = dict(board._cells)
    tile = board.tile("m3.w3")
    _drag(tile, tile.title.geometry().center(), board.tile("m3.w1").geometry().center() - tile.pos())
    assert board._cells == cells and not window.grid_items and board.gesture is None


def test_a_tile_dragged_lands_where_the_rules_say_one_step_of_the_page_undone_and_redone(boarded):
    board, window = boarded.board, boarded.window
    said = []
    window.adjusted.connect(lambda: said.append(True))
    _edit(boarded)
    start = dict(board._cells)
    grip = _grip(board, "m3.w3")
    grab = QtCore.QPoint(20, 8)
    target = board.tile("m3.w1").geometry().topLeft() + QtCore.QPoint(4, 4)  # on the page: on the upper half of it
    _drag(grip, grab, grip.mapFrom(board.surface, target + grab), release=False)
    assert board.gesture is not None and board._marker is not None and board._marker.isVisible()
    corner = target - QtCore.QPoint(board_module_margin(), board_module_margin())
    column, row = grid.cell_at(corner.x(), corner.y(), board.page_width())
    expected = grid.moved(start, "m3.w3", column, row)
    assert board.gesture.preview == expected and expected != start
    for name, cell in expected.items():  # the others made room already; the one held follows the pointer
        if name != "m3.w3":
            assert _widget(boarded, name).geometry().topLeft() == QtCore.QPoint(
                *(value + board_module_margin() for value in grid.rect_of(cell, board.page_width())[:2]))
    _send(grip, QtCore.QEvent.Type.MouseButtonRelease, grip.mapFrom(board.surface, target + grab),
          QtCore.Qt.MouseButton.NoButton)
    _flush()
    assert board.gesture is None and board._marker is None and said
    assert board._cells == expected and window.grid_items == grid.read(grid.written(expected))
    _assert_placed(boarded)
    assert window.edit_actions["undo"].isEnabled() and window.edit_actions["reset"].isEnabled()
    window.edit_actions["undo"].click()
    _flush()
    assert window.grid_items == {} and board._cells == start and not window.is_set()
    assert window.edit_actions["redo"].isEnabled() and not window.edit_actions["undo"].isEnabled()
    window.edit_actions["redo"].click()
    _flush()
    assert board._cells == expected and window.grid_items == grid.read(grid.written(expected))


def board_module_margin():
    return _board_module().PAGE_MARGIN


def test_escape_or_the_window_left_cancels_the_drag_nothing_kept(boarded):
    board, window = boarded.board, boarded.window
    _edit(boarded)
    start = dict(board._cells)
    for cancel in (lambda: board._escape.activated.emit(), lambda: _app().sendEvent(
            window, QtCore.QEvent(QtCore.QEvent.Type.WindowDeactivate))):
        grip = _grip(board, "m3.w3")
        _drag(grip, QtCore.QPoint(20, 8), QtCore.QPoint(20, 8) - QtCore.QPoint(0, 300), release=False)
        assert board.gesture is not None and board.gesture.preview != start
        cancel()
        _flush()
        assert board.gesture is None and board._cells == start and not window.grid_items
        _assert_placed(boarded)
        assert not boarded.dock._fm_layout_editor.history.undo_stack


def test_an_edge_dragged_sizes_the_tile_by_whole_cells_never_under_its_least_a_double_click_as_it_was(boarded):
    board = boarded.board
    _edit(boarded)
    start = dict(board._cells)
    x, y, wide, high = start["m3.w1"]
    grip = _grip(board, "m3.w1")
    right = next(edge for edge in grip.edges if edge.edges == 1)
    step = grid.pitch(board.page_width())
    middle = right.rect().center()
    _drag(right, middle, middle + QtCore.QPoint(round(2 * step), 0))
    expected = grid.sized(start, "m3.w1", wide + 2, high, board.least("m3.w1"))
    assert board._cells == expected and board._cells["m3.w1"][2] == wide + 2
    corner = next(edge for edge in _grip(board, "m3.w1").edges if edge.edges == 3)
    _drag(corner, corner.rect().center(), corner.rect().center() - QtCore.QPoint(2000, 2000))  # far too small
    least = board.least("m3.w1")
    assert board._cells["m3.w1"][2:] == least == grid.least_of("chart")
    _double_click(next(edge for edge in _grip(board, "m3.w1").edges if edge.edges == 3))
    _flush()
    automatic = board._auto_cells["m3.w1"][2:]  # as laid out by itself; never under its least all the same
    assert board._cells["m3.w1"][2:] == (max(automatic[0], least[0]), max(automatic[1], least[1]))
    assert len(boarded.dock._fm_layout_editor.history.undo_stack) == 3
    # A figure: never lower than its number
    figure = board.tile("m2.w1")
    assert figure.figure and board.least("m2.w1")[1] >= grid.rows_for(figure.edges() + board._lent["m2.w1"].natural)


def test_alt_arrows_move_a_tile_alt_shift_arrows_size_it(boarded):
    board = boarded.board
    _edit(boarded)
    grip = _grip(board, "m3.w1")
    grip.setFocus()
    alt, shift = QtCore.Qt.KeyboardModifier.AltModifier, QtCore.Qt.KeyboardModifier.ShiftModifier
    start = dict(board._cells)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(grip, QtCore.Qt.Key.Key_Right, alt)
    _flush()
    assert board._cells == grid.stepped(start, "m3.w1", 1, 0)
    moved = dict(board._cells)
    QTest.keyClick(_grip(board, "m3.w1"), QtCore.Qt.Key.Key_Down, alt | shift)
    _flush()
    x, y, wide, high = moved["m3.w1"]
    assert board._cells == grid.sized(moved, "m3.w1", wide, high + 1, board.least("m3.w1"))
    assert len(boarded.dock._fm_layout_editor.history.undo_stack) == 2
    # A head: as high as what it holds
    head = grid.head_of("module_m3")
    before = dict(board._cells)
    QTest.keyClick(_grip(board, head), QtCore.Qt.Key.Key_Down, alt | shift)
    _flush()
    assert board._cells == before


def test_undo_puts_back_a_page_laid_out_by_itself_with_the_columns_its_tiles_had_kept(boarded, monkeypatch):
    """25/12/2026 (review): a tile that had kept its column went where it lands anew, once a move was undone."""
    board = boarded.board
    monkeypatch.setattr(grid, "steady", lambda lay, stood: dict(stood) if stood else lay(None))
    anew = dict(board._cells)
    board._auto_cells = before = grid.stepped(anew, "m3.w1", 1, 0)
    board.lay_out()
    assert board._cells == before != anew
    _edit(boarded)
    start = board.page_state()
    board.key("m3.w3", "move", -1, 0)
    _flush()
    assert boarded.window.is_set() and len(boarded.dock._fm_layout_editor.history.undo_stack) == 1
    board.page_undo()
    assert board._cells == before and not boarded.window.is_set()
    board.page_redo()
    assert board._cells != before
    board.page_undo()
    assert board._cells == before
    # The columns kept are no change of their own: steps are compared
    board._auto_cells = {}
    assert board.page_state() == start and start != {**start, "map": 1}


def test_reset_in_edit_is_a_step_and_the_page_is_moved_only_at_twelve_columns(boarded):
    board, window = boarded.board, boarded.window
    _edit(boarded)
    board.key("m3.w3", "move", -1, 0)
    _flush()
    assert window.is_set()
    window.edit_actions["reset"].click()
    _flush()
    assert not window.is_set() and boarded.dock._fm_layout_editor.history.undo_stack
    board.page_undo()
    _flush()
    assert window.is_set()
    window.resize(900, 700)  # six columns: shown, not moved
    _flush()
    assert board.shown_columns == grid.HALF and not board._grips and not board.begin_move("m3.w1", QtCore.QPoint())
    board.refresh_banner()
    assert [note.text() for note in _notes(boarded)] == [
        "Widen the window to move the tiles: it shows fewer than twelve columns"]
    window.resize(1300, 700)
    _flush()
    assert set(board._grips) == set(board.shown_cells)


def test_the_relations_columns_or_escape_end_the_edit(boarded):
    board, window = boarded.board, boarded.window
    _edit(boarded)
    window.show_tab("relations")
    assert not board.editing and not board._grips
    window.show_tab("dashboard")
    _flush()
    assert window.more_button.isVisible() and all(button.isVisible() for button in window.action_buttons.values())
    _edit(boarded)
    window.set_layout("columns", by_user=True)
    _flush()
    assert not board.editing and not board._grips and window.edit_button.isHidden()
    assert all(button.isHidden() for button in window.edit_actions.values())
    window.set_layout("grid", by_user=True)
    _flush()
    _edit(boarded)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(window, QtCore.Qt.Key.Key_Escape)
    assert not board.editing


def test_a_folded_tile_is_moved_and_keeps_the_height_it_has_unfolded(boarded, monkeypatch):
    board, window = boarded.board, boarded.window
    holder = board._lent["m3.w1"].holder
    monkeypatch.setattr(holder, "isCollapsed", lambda: True, raising=False)  # QgsCollapsibleGroupBox
    board.decide()
    _flush()
    _edit(boarded)
    assert {edge.edges for edge in _grip(board, "m3.w1").edges} == {1}
    assert board._cells["m3.w1"][3] == _board_module().FOLDED_ROWS
    board.key("m3.w1", "move", 1, 0)
    _flush()
    assert window.grid_items["m3.w1"][3] == grid.size_of("chart")[1]  # unfolded, as high as its kind
    assert board._cells["m3.w1"][3] == _board_module().FOLDED_ROWS


def test_a_tile_moved_keeps_on_the_page_the_tiles_it_does_not_show_and_leaves_out_the_map_hidden(boarded):
    window, board = boarded.window, boarded.board
    fake_map(window)
    window.set_map_shown(True)
    _flush()
    _edit(boarded)
    window.set_grid(grid.written(board._cells), by_user=True)  # a page set, the map on it
    _flush()
    page = dict(window.grid_items)
    assert grid.MAP in page and "m1.w1" in page
    taken = window.take("module_m1")  # back in the dock: its tiles are no longer shown
    window.set_map_shown(False)
    _flush()
    assert "m1.w1" not in board._cells and grid.MAP not in board._cells
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(_grip(board, "m3.w1"), QtCore.Qt.Key.Key_Right, QtCore.Qt.KeyboardModifier.AltModifier)
    _flush()
    kept = window.grid_items
    assert kept.get("m3.w1") == board._cells["m3.w1"] != page["m3.w1"]
    for name in ("m1.w1", grid.head_of("module_m1")):  # of their sizes, where they were when that is free
        assert kept[name][2:] == page[name][2:]
        assert not any(grid.overlap(kept[name], kept[other]) for other in board._cells)
    assert grid.MAP not in kept  # shown again: at the top right, as on a page with nothing set
    assert all(kept[name] == cell for name, cell in board._cells.items())  # none of those shown moved
    window.add("module_m1", taken)
    _flush()
    assert board._cells["m1.w1"] == kept["m1.w1"]


def test_a_right_click_during_a_drag_opens_no_menu_and_the_tile_is_let_go(boarded, monkeypatch):
    board = boarded.board
    _edit(boarded)
    opened = []
    monkeypatch.setattr(board, "grip_menu", lambda name, place: opened.append(name))
    grip = _grip(board, "m3.w3")
    _drag(grip, QtCore.QPoint(20, 8), QtCore.QPoint(20, 8) - QtCore.QPoint(0, 300), release=False)
    assert board.gesture is not None
    grip.customContextMenuRequested.emit(QtCore.QPoint(20, 8))
    assert opened == []
    _send(grip, QtCore.QEvent.Type.MouseButtonRelease, QtCore.QPoint(20, 8) - QtCore.QPoint(0, 300),
          QtCore.Qt.MouseButton.NoButton)
    _flush()
    assert board.gesture is None
    grip = _grip(board, "m3.w3")
    grip.customContextMenuRequested.emit(QtCore.QPoint(20, 8))
    assert opened == ["m3.w3"]


def test_the_page_changed_by_something_else_than_its_edit_keeps_the_steps_of_its_session(boarded):
    """Its steps are those of its layout session, which puts the widgets back with the page (22/12/2026): a widget gone
    to another panel no longer forgets them."""
    window, board = boarded.window, boarded.board
    _edit(boarded)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    before = dict(board._cells)
    QTest.keyClick(_grip(board, "m3.w1"), QtCore.Qt.Key.Key_Right, QtCore.Qt.KeyboardModifier.AltModifier)
    _flush()
    assert window.edit_actions["undo"].isEnabled()
    board.page_changed()
    assert window.edit_actions["undo"].isEnabled()
    board.page_undo()
    _flush()
    assert board._cells == before and not window.grid_items


# --- « Edit the page » is one layout session of the panels of the window (decided on 22/12/2026, lot 6e-1) ------------

def test_the_page_is_not_edited_when_its_session_cannot_open(boarded):
    window, board, editor = boarded.window, boarded.board, boarded.dock._fm_layout_editor
    editor.refuse = True  # an operation under way, a project that cannot be written: the editor said why
    board.set_editing(True)
    _flush()
    assert not board.editing and not board._grips and window.edit_button.isHidden()
    assert all(button.isHidden() for button in window.edit_actions.values())


def test_done_escape_and_discard_end_the_session_of_the_page_and_one_ended_elsewhere_ends_the_edit(boarded):
    window, board, editor = boarded.window, boarded.board, boarded.dock._fm_layout_editor
    _edit(boarded)
    assert editor.edits_window() and editor.window is window and board.active  # the page stays
    assert window.edit_actions["discard"].isVisible() and window.edit_actions["discard"].text() == "Discard"
    assert window.edit_actions["discard"].isEnabled()
    window.edit_button.click()  # « Done »
    _flush()
    assert editor.ends == ["done"] and not editor.editing and not board.editing
    _edit(boarded)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(window, QtCore.Qt.Key.Key_Escape)
    assert editor.ends == ["done", "done"] and not board.editing
    _edit(boarded)
    board.key("m3.w3", "move", -1, 0)
    _flush()
    assert window.is_set()
    editor.refusal = "Wait for the current operation to finish."
    board._say_edit()
    discard = window.edit_actions["discard"]
    assert not discard.isEnabled() and discard.toolTip() == "Wait for the current operation to finish."
    editor.refusal = ""
    board._say_edit()
    discard.click()
    _flush()
    assert editor.ends[-1] == "discard" and not board.editing and not board._grips and not window.is_set()
    _edit(boarded)
    editor.edit("module_m9")  # the session of a panel of the dock: the edit of the page is over
    _flush()
    assert not board.editing and not board._grips and window.edit_button.isHidden() and board.active


def test_while_the_page_is_edited_every_head_offers_a_widget_by_its_plus_above_its_grip(boarded):
    """« Add widget » of a panel with no widget gives way to the "+" of every head, its settings in the drawer
    (6e-2)."""
    window, board = boarded.window, boarded.board
    registry.REGISTRY.add(registry.Section("module_m4", "Empty", "filter_multi.png", "top", custom=True))
    empty = tab_module.ModuleTab(_module("m4", "Empty", []), types.SimpleNamespace(set_button_icon=Mock()))
    try:
        window.add("module_m4", empty)
        _flush()
        add = board.head("module_m4").add
        assert not add.isHidden() and board.head("module_m1").add.isHidden()
        assert all(head.plus.isHidden() for head in board._heads.values())
        _edit(boarded)
        assert add.isHidden() and all(head.plus.isVisible() for head in board._heads.values())
        head = board.head("module_m4")
        grip = _grip(board, grid.head_of("module_m4"))
        siblings = head.children()  # the last one is drawn above the others, and is clicked
        assert siblings.index(head.plus) > siblings.index(grip) < siblings.index(head.menu_button)
        tile = board.tile("m1.w1")
        assert tile.children().index(tile.menu_button) > tile.children().index(_grip(board, "m1.w1"))
        asked = []
        empty.widget_command.connect(lambda command, row_id: asked.append((command, row_id)))
        head.plus.click()
        assert asked == [("add", "")]
        window.edit_button.click()
        _flush()
        assert not add.isHidden() and all(head.plus.isHidden() for head in board._heads.values())
    finally:
        window.take("module_m4").deleteLater()
        registry.REGISTRY.remove("module_m4")


# --- the session of the page with the real layout editor ------------------------------------------------------------

def _on_the_page(editor, ctrl, state, dock):
    """m1 and m2, a copy of it, on the page of a panels window."""
    ctrl.create("Second", source_id="m1")
    window_module = importlib.import_module(PKG + ".ui.layout.panels_window")
    window = window_module.PanelsWindow(None, dock)
    for module_id in ("m1", "m2"):
        window.add("module_" + module_id, ctrl.tab(module_id))
    dock._fm_panels = types.SimpleNamespace(groups=lambda: (), _panels_window=window,
                                            in_window=lambda key: key in window.members)
    window.resize(1300, 700)
    window.show()
    _flush()
    assert window.board.active and window.board.tile("m1.w2") is not None
    return types.SimpleNamespace(editor=editor, ctrl=ctrl, state=state, dock=dock, window=window, board=window.board)


def _off_the_page(paged):
    if paged.editor.editing:
        paged.editor.finish()
    window = paged.window
    for key in list(window.members):
        window.take(key).setParent(paged.dock)
    window.hide()
    window.deleteLater()
    _flush()


@pytest.fixture
def paged(layout_editor):  # noqa: F811
    """The real layout editor; m1 (a count m1.w1, a range of the field n m1.w2) and m2, a copy of it, on the page of
    the panels window."""
    editor, ctrl, state, project, dock, entries = layout_editor
    page = _on_the_page(editor, ctrl, state, dock)
    yield page
    _off_the_page(page)


def _rows_of(state, module_id):
    return [row["id"] for row in next(module for module in state.data if module["id"] == module_id)["rows"]]


def _menu_entries(menu):
    found = {}
    for action in menu.actions():
        if action.objectName():
            found[action.objectName()] = action
        if action.menu() is not None:
            if action.menu().objectName():
                found[action.menu().objectName()] = action
            found.update(_menu_entries(action.menu()))
    return found


def test_edit_the_page_is_one_session_of_the_panels_of_the_window_and_the_page_stays(paged):
    editor, board, window, ctrl = paged.editor, paged.board, paged.window, paged.ctrl
    _edit(paged)
    assert editor.editing and editor.edits_window() and editor._window == ("module_m1", "module_m2")
    assert editor.is_editing("module_m1") and editor.is_editing("module_m2") and not editor.is_editing("filtering")
    assert editor._edited_hosts == {"module_m1", "module_m2"}
    assert board.active and window.stack.currentWidget() is board.area  # not in columns
    assert board.tile("m1.w2") is not None and board.tile("m2.w1") is not None
    control = ctrl.tab("m1")._views["m1.w2"][1]
    assert board.tile("m1.w2").isAncestorOf(control) and not control.isHidden()  # no form in its place
    assert not ctrl._inline.forms and not editor.edits_rows("module_m1")
    assert not control.isEnabled()  # under its grip, not used meanwhile: Tab no longer reaches it
    # No bar in the dock: its commands are in the banner of the window; the pencil of the dock edits no panel of it
    assert editor.toolbar.isHidden() and editor.inspector.isHidden() and not editor.toggle.isChecked()
    assert editor.panel_menu() is None and not editor.offers_panel_menu("module_m1") and not editor.widen()
    window.edit_button.click()  # « Done »
    _flush()
    assert not editor.editing and not board.editing and board.active and board.tile("m1.w2") is not None
    assert control.isEnabled() and board.tile("m1.w2").isAncestorOf(control)


def test_while_the_page_is_edited_the_buttons_of_a_head_are_greyed_as_its_tiles_never_hidden(paged, monkeypatch):
    """The session of the page freezes the controls of its tiles (LayoutEditor._freeze): the buttons of the margin in
    the head of a panel are greyed with them, and stay in view: the head keeps its line and its height. An operation
    that ends meanwhile does not free them; Done does."""
    board, window, ctrl = paged.board, paged.window, paged.ctrl
    monkeypatch.setattr(ctrl._margin, "holder", lambda module_id, *_args: module_id if module_id == "m1" else None)
    # Said in its head at each turn of the status (PanelActions.refresh): a layer not drawn on the map
    monkeypatch.setattr(controller_module.store, "layer_of", lambda row, project=None: types.SimpleNamespace(
        id=lambda: "L", isSpatial=lambda: False))
    ctrl._margin.place()
    _flush()
    margin, head = ctrl.tab("m1").actions, board.head("module_m1")
    assert head.margin is margin and margin.isVisible() and margin.isEnabled()
    rows = board._head_rows["module_m1"]
    _edit(paged)
    assert margin.isVisible() and not margin.isEnabled() and head.margin is margin
    assert board._head_rows["module_m1"] == rows
    ctrl.tab("m1").set_busy(False)
    assert not margin.isEnabled()
    window.edit_button.click()  # « Done »
    _flush()
    assert margin.isVisible() and margin.isEnabled()


def test_an_operation_that_starts_while_the_page_is_edited_keeps_the_buttons_of_its_head_greyed_after_done(
        paged, monkeypatch):
    """Busy while the session froze them: Done leaves them greyed until the operation is over, as set_busy would."""
    board, window, ctrl = paged.board, paged.window, paged.ctrl
    monkeypatch.setattr(ctrl._margin, "holder", lambda module_id, *_args: module_id if module_id == "m1" else None)
    monkeypatch.setattr(controller_module.store, "layer_of", lambda row, project=None: types.SimpleNamespace(
        id=lambda: "L", isSpatial=lambda: False))
    ctrl._margin.place()
    _flush()
    margin = ctrl.tab("m1").actions
    assert board.head("module_m1").margin is margin and margin.isEnabled()
    _edit(paged)
    ctrl.tab("m1").set_busy(True)
    window.edit_button.click()  # « Done »
    _flush()
    assert margin.isVisible() and not margin.isEnabled()
    ctrl.tab("m1").set_busy(False)
    assert margin.isEnabled()


def test_the_margin_of_a_head_is_placed_again_as_soon_as_the_page_leaves_the_view_or_comes_back(paged, monkeypatch):
    """Under the relations, the window hidden or minimized, its head is no room for the margin (``margin_room``): the
    panels are told at once (PanelActions.place), as they are when the page shows again; not at their next change."""
    board, window, ctrl = paged.board, paged.window, paged.ctrl
    tab = ctrl.tab("m1")
    # The margin stands in m1 while its head shows it (a duo would give it to its half in the dock then)
    monkeypatch.setattr(ctrl._margin, "holder", lambda module_id, *_args: module_id if (
        module_id == "m1" and tab.margin_room()) else None)
    monkeypatch.setattr(controller_module.store, "layer_of", lambda row, project=None: types.SimpleNamespace(
        id=lambda: "L", isSpatial=lambda: False))
    ctrl._margin.place()
    _flush()
    margin = tab.actions
    assert board.head("module_m1").margin is margin and tab.holds_margin() and margin.isVisible()
    window.show_tab("relations")
    _flush()
    assert not tab.holds_margin() and margin.isHidden()
    window.show_tab("dashboard")
    _flush()
    assert tab.holds_margin() and margin.isVisible()
    window.hide()
    _flush()
    assert not tab.holds_margin()
    window.show()
    _flush()
    assert tab.holds_margin() and margin.isVisible()


def test_margins_that_cannot_be_placed_are_said_in_the_log_unless_a_panel_is_on_its_way_out(paged, monkeypatch):
    """Caught in silence, a fault of the placing would show nowhere but as a margin lost."""
    said, window = [], paged.window
    window_module = importlib.import_module(PKG + ".ui.layout.panels_window")
    monkeypatch.setattr(window_module, "logger", types.SimpleNamespace(
        debug=lambda *args, **kwargs: said.append("debug"), warning=lambda *args, **kwargs: said.append("warning")))
    for error in (RuntimeError("wrapped C/C++ object has been deleted"), KeyError("m9")):
        def seen(error=error):
            raise error
        monkeypatch.setattr(paged.ctrl, "view_changed", seen)
        window._seen_now()
    assert said == ["debug", "warning"]


def test_a_tile_moved_is_a_step_of_the_session_and_discard_puts_back_the_page_and_the_widgets(paged, monkeypatch):
    editor, board, window, state = paged.editor, paged.board, paged.window, paged.state
    editors = importlib.import_module(PKG + ".ui.controllers.layout_editor")
    # No layer of QGIS here (qgis.core may be a mock, collected with other files): the menu asks for the types
    monkeypatch.setattr(editors.LayoutEditor, "_numeric", staticmethod(lambda row: None))
    _edit(paged)
    start = dict(board._cells)
    board.key("m1.w2", "move", 1, 0)
    _flush()
    moved = dict(board._cells)
    assert moved != start and window.grid_items and len(editor.history.undo_stack) == 1
    assert window.edit_actions["undo"].isEnabled() and not window.edit_actions["redo"].isEnabled()
    window.edit_actions["undo"].click()
    _flush()
    assert board._cells == start and not window.grid_items and window.edit_actions["redo"].isEnabled()
    window.edit_actions["redo"].click()
    _flush()
    assert board._cells == moved
    # Removed from its tile: a step of the same session, with the page
    menu = board.menu("module_m2", board._lent["m2.w1"])
    _menu_entries(menu)["action_layout_row_remove"].trigger()
    _flush()
    assert _rows_of(state, "m2") == ["m2.w2"] and len(editor.history.undo_stack) == 2
    assert board.tile("m2.w1") is None
    window.edit_actions["undo"].click()
    _flush()
    assert _rows_of(state, "m2") == ["m2.w1", "m2.w2"] and board.tile("m2.w1") is not None
    _menu_entries(board.menu("module_m2", board._lent["m2.w1"]))["action_layout_row_remove"].trigger()
    _flush()
    asked = []
    editor._confirm_discard = lambda: asked.append(editor.discard_question()) or True
    window.edit_actions["discard"].click()
    _flush()
    assert asked == ["Discard the changes made to Zones, Second?"]
    assert not editor.editing and not board.editing and board.active
    assert _rows_of(state, "m2") == ["m2.w1", "m2.w2"] and not window.grid_items and board._cells == start


def test_a_step_is_undone_to_the_columns_the_tiles_had_just_before_it(paged, monkeypatch):
    """25/12/2026 (second review): the page of the last step was put back, with the columns of then: between two steps
    they follow the width of the window and what the tiles hold."""
    editor, board = paged.editor, paged.board
    monkeypatch.setattr(grid, "steady", lambda lay, stood: dict(stood) if stood else lay(None))

    def stands(cells):
        board._auto_cells = cells
        board.lay_out()
        return dict(board._cells)

    _edit(paged)
    since = stands(grid.stepped(dict(board._cells), "m2.w1", 1, 0))
    assert board._cells == since != editor._page["stood"].cells
    board.key("m1.w1", "size", 1, 0)
    _flush()
    assert board.window.is_set() and len(editor.history.undo_stack) == 1
    moved = dict(board._cells)
    editor.undo()
    assert board._cells == since and not board.window.is_set()
    later = stands(grid.stepped(since, "m2.w1", 1, 0))
    editor.redo()
    assert board._cells == moved
    editor.undo()
    assert board._cells == later != since
    # A step that leaves the page laid out by itself (the width of the map), undone once its columns changed again
    editor.step_page(lambda: board.window.set_map_width(300, by_user=True))
    last = stands(since)
    editor.undo()
    assert board._cells == later
    editor.redo()
    assert board._cells == last == since


def test_the_menu_of_a_tile_changes_its_type_and_moves_it_while_the_page_is_edited(paged, monkeypatch):
    editor, board, ctrl = paged.editor, paged.board, paged.ctrl
    editors = importlib.import_module(PKG + ".ui.controllers.layout_editor")
    monkeypatch.setattr(editors.LayoutEditor, "_numeric", staticmethod(lambda row: row.get("field") == "n"))
    asked = []
    monkeypatch.setattr(ctrl, "save_widget", lambda module_id, described, row_id="": asked.append(
        (module_id, described, row_id)))
    names = ("menu_layout_row_type", "menu_layout_row_move", "action_layout_row_remove")
    found = _menu_entries(board.menu("module_m1", board._lent["m1.w2"]))
    assert not any(name in found for name in names)  # out of the edit: the menu as it was
    _edit(paged)
    found = _menu_entries(board.menu("module_m1", board._lent["m1.w2"]))
    assert all(name in found for name in names)
    assert found["menu_layout_row_type"].text() == "Change to" and found["menu_layout_row_move"].text() == "Move to"
    assert found["action_layout_row_remove"].text() == "Remove widget"
    assert "action_layout_row_type_range" in found and not found["action_layout_row_type_range"].isEnabled()
    moves = [name for name in found if name.startswith("action_layout_row_move_")]
    assert moves == ["action_layout_row_move_module_m2"]
    assert found["action_layout_row_edit"].text() == "Edit widget"  # its settings in the drawer (6e-2)
    found["action_layout_row_type_histogram"].trigger()
    assert asked == [("m1", dict(layer="L", field="n", title="range", kind="chart", shape="histogram"), "m1.w2")]
    # Moved to the other panel of the window: it keeps its tile; Undo gives it back
    board.key("m1.w2", "move", 1, 0)
    _flush()
    cell = board._cells["m1.w2"]
    _menu_entries(board.menu("module_m1", board._lent["m1.w2"]))["action_layout_row_move_module_m2"].trigger()
    _flush()
    assert editor.positions()["module_m2"][-1] == "m1.w2" and board._lent["m1.w2"].member == "module_m2"
    assert board._cells["m1.w2"] == cell and board.active and editor.edits_window()
    editor.undo()
    _flush()
    assert "m1.w2" in editor.positions()["module_m1"] and board._lent["m1.w2"].member == "module_m1"
    assert not editor.move_row("m1.w2", "filtering", 0)  # nowhere out of the window
    assert editor.destinations("m1.w2") == ["module_m2"]


def test_a_session_of_a_panel_of_the_dock_ends_that_of_the_page(paged):
    editor, board, window = paged.editor, paged.board, paged.window
    _edit(paged)
    board.key("m1.w2", "move", 1, 0)
    _flush()
    assert editor.begin_panel("filtering")
    _flush()
    assert editor.editing_host == "filtering" and not editor.edits_window()
    assert not board.editing and not board._grips and window.edit_button.isHidden()
    assert board.active  # FILTERING is in the dock: the page stays
    assert window.grid_items  # Done kept what the page had
    editor.finish()
    _edit(paged)
    assert editor.begin_panel("module_m1")  # a panel of the window, its rows where they are in columns
    _flush()
    assert not board.editing and not board.active and editor.editing_host == "module_m1"


def test_a_panel_leaving_the_window_ends_the_session_of_its_page(paged):
    editor, board, window, dock = paged.editor, paged.board, paged.window, paged.dock
    _edit(paged)
    page = window.take("module_m2")
    page.setParent(dock)
    editor.sections_changed()  # what the dock says when a panel goes (SectionPanels._remember)
    _flush()
    assert not editor.editing and not board.editing
    window.add("module_m2", page)
    _flush()


def test_the_session_of_the_page_is_not_ended_from_the_dock_and_leaves_its_pencil_alone(paged, monkeypatch):
    editor, board, dock = paged.editor, paged.board, paged.dock
    _edit(paged)
    monkeypatch.setattr(dock, "isVisible", lambda: False)
    editor._end_if_hidden()  # the dock hidden behind another tab: the page is edited in the window all the same
    key = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Escape, QtCore.Qt.KeyboardModifier.NoModifier)
    assert editor.eventFilter(dock, key) is False
    _flush()
    assert editor.editing and editor.edits_window() and board.editing
    monkeypatch.setattr(editor, "_busy", lambda: True)
    monkeypatch.setattr(importlib.import_module(PKG + ".infrastructure.feedback"), "show_warning", lambda *_a: None)
    assert not editor.begin_panel("filtering")  # refused: no panel of the dock is edited, its pencil says so
    assert not editor.toggle.isChecked()


def test_while_the_page_is_edited_the_menu_of_a_tile_offers_what_changes_the_layout_only(paged, monkeypatch):
    board = paged.board
    # QgsVectorLayer is a mock once other files are collected: what reads a numeric field is told here
    monkeypatch.setattr(type(paged.editor), "_numeric", staticmethod(lambda row: row.get("field") == "n"))
    _edit(paged)
    found = _menu_entries(board.menu("module_m1", board._lent["m1.w2"]))
    assert "action_panels_window_use" not in found and "action_panels_window_fold" not in found
    assert "action_layout_row_remove" in found


# --- the drawer of the settings of a widget, while the page is edited (6e-2) ---------------------------------------

@pytest.fixture
def drawn(inline_panel, monkeypatch):  # noqa: F811
    """The real layout editor and forms over the fake layers Zones, Numbers and Bare: m1 (a count m1.w1 « stat », a
    range m1.w2 « range » of the field depth of Zones) and m2, a copy of it, on the page of the panels window."""
    editor, ctrl, state, project, dock, entries, dialogs = inline_panel
    # No layer of QGIS here (qgis.core may be a mock, collected with other files): the menu asks for the types
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    page = _on_the_page(editor, ctrl, state, dock)
    page.drawer = page.window.drawer
    yield page
    _off_the_page(page)


def _setting(ctrl, row_id, name="title"):
    """A setting of the widget ``row_id`` as the project holds it; None when it has no such widget."""
    try:
        return model.find_row(ctrl.modules(), row_id)[1].get(name)
    except model.ModuleError:
        return None


def _click(grip):
    """Pressed and let go where it was pressed: a click, no drag."""
    place = QtCore.QPoint(20, 30)
    _send(grip, QtCore.QEvent.Type.MouseButtonPress, place, QtCore.Qt.MouseButton.LeftButton)
    _send(grip, QtCore.QEvent.Type.MouseButtonRelease, place, QtCore.Qt.MouseButton.NoButton)
    _flush()


def test_edit_widget_opens_its_settings_in_the_drawer_beside_the_page_and_its_tile_keeps_the_widget(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    assert drawer.isHidden()
    _edit(drawn)
    assert drawer.isHidden() and not ctrl._inline.forms
    cells = dict(board._cells)
    _menu_entries(board.menu("module_m1", board._lent["m1.w2"]))["action_layout_row_edit"].trigger()
    _flush()
    form = ctrl._inline.form("m1.w2")
    assert form is not None and drawer.form is form and drawer.body.isAncestorOf(form) and form.isVisible()
    assert drawer.isVisible() and drawer.title.full() == "range" and not form.isWindow() and form.buttons.isHidden()
    # The widget stays in its tile, in use as before; no row of the dock is edited
    control = ctrl.tab("m1")._views["m1.w2"][1]
    assert board.tile("m1.w2").isAncestorOf(control) and not control.isHidden()
    assert not ctrl.tab("m1")._forms and not editor.edits_rows("module_m1")
    # Beside the page, which keeps its twelve columns and its tiles where they were, narrower; still edited
    area_right = board.area.mapTo(window, QtCore.QPoint(board.area.width(), 0)).x()
    assert area_right <= drawer.mapTo(window, QtCore.QPoint(0, 0)).x()
    assert board.page_width() < grid.WIDE_FROM
    assert board.shown_columns == grid.COLUMNS and board._cells == cells and set(board._grips) == set(board.shown_cells)
    assert board.editing and editor.edits_window()
    # A click on another tile, not a drag: its settings in the place of those, nothing moved
    _click(_grip(board, "m1.w1"))
    assert ctrl._inline.form("m1.w2") is None and drawer.form is ctrl._inline.form("m1.w1") is not None
    assert drawer.title.full() == "stat" and board.gesture is None and board._cells == cells
    assert not editor.history.undo_stack  # nothing typed, nothing kept
    # Enter on the grip of a tile, the same
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(_grip(board, "m1.w2"), QtCore.Qt.Key.Key_Return)
    _flush()
    assert drawer.form is ctrl._inline.form("m1.w2") is not None and ctrl._inline.form("m1.w1") is None


def test_the_drawer_is_as_wide_as_its_settings_need_and_never_wider_than_its_limit(drawn):
    ctrl, board, window, drawer = drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    room = _board_module()
    _edit(drawn)
    _menu_entries(board.menu("module_m1", board._lent["m1.w2"]))["action_layout_row_edit"].trigger()
    _flush()
    form = drawer.form
    assert drawer.isVisible() and drawer.maximumWidth() == room.DRAWER_WIDTH  # a range: 360 px are enough
    assert drawer.area.viewport().width() >= form.minimumSizeHint().width()
    # The settings of a summary: two columns of statistics, 450 px and more, were cut; the drawer widens to them
    summary = kinds.get("summary").make(dict(id="m1.w9", kind="summary", layer_id="Zones", layer_name="Zones",
                                             title="Summary", field="depth"))
    wide = ctrl._inline._make(ctrl.tab("m1"), summary, "", drawer)
    drawer.hold(wide, "Summary", None)
    _flush()
    assert drawer.area.viewport().width() >= wide.minimumSizeHint().width()  # whole, whatever the fonts
    wide.setMinimumWidth(450)  # as it needs with the fonts of QGIS: wider than 360 px
    _flush()
    assert room.DRAWER_WIDTH < drawer.width() <= room.DRAWER_MAX_WIDTH and drawer.area.viewport().width() >= 450
    assert window.drawer_room() == drawer.width() + window._drawer_row.spacing()
    assert board.shown_columns == grid.COLUMNS  # the page keeps its columns beside it, its tiles narrower
    # Settings that ask more once shown (a fold opened, a kind changed): wider, never past its limit
    wide.setMinimumWidth(2000)
    _flush()
    assert drawer.width() == room.DRAWER_MAX_WIDTH
    drawer.release(wide, None)
    wide.deleteLater()
    _flush()
    assert drawer.isHidden() and drawer.maximumWidth() == room.DRAWER_WIDTH  # shown again at its own width


def test_another_tile_clicked_keeps_in_the_drawer_settings_not_complete_and_says_why(drawn, monkeypatch):
    editor, ctrl, board, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.drawer
    _edit(drawn)
    board.edit_row("m1.w2")
    _flush()
    form = ctrl._inline.form("m1.w2")
    assert form is not None and drawer.form is form
    form.title.setText("Half typed")
    monkeypatch.setattr(form, "is_valid", lambda: False)  # not complete: no save keeps it
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda text, *args, **more: said.append(text))
    _click(_grip(board, "m1.w1"))
    # What was typed stays in the drawer, and why the other widget waits is said
    assert drawer.form is form and ctrl._inline.form("m1.w2") is form and form.title.text() == "Half typed"
    assert ctrl._inline.form("m1.w1") is None and drawer.isVisible()
    assert said == ["Complete these settings, or close the drawer to put them back, before editing another widget."]
    monkeypatch.setattr(form, "is_valid", lambda: True)  # complete now: kept, and the other tile takes the drawer
    _click(_grip(board, "m1.w1"))
    assert drawer.form is ctrl._inline.form("m1.w1") is not None and _setting(ctrl, "m1.w2") == "Half typed"
    editor.finish()


def test_the_settings_saved_from_the_drawer_are_steps_of_the_session_the_tile_drawn_again(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    _edit(drawn)
    board.edit_row("m1.w2")
    _flush()
    form = drawer.form
    form.title.setText("Depth")
    assert form._apply_timer.isActive()  # kept 400 ms after the keystroke
    importlib.import_module(BINDING + ".QtTest").QTest.qWait(form._apply_timer.interval() + 100)
    _flush()
    assert _setting(ctrl, "m1.w2") == "Depth" and len(editor.history.undo_stack) == 1
    assert window.edit_actions["undo"].isEnabled()
    assert board.tile("m1.w2").title.full() == "Depth" and drawer.title.full() == "Depth"
    assert drawer.form is form is ctrl._inline.form("m1.w2")  # the same form, being typed in
    window.edit_actions["undo"].click()
    _flush()
    assert _setting(ctrl, "m1.w2") == "range" and board.editing and drawer.isVisible()
    assert drawer.form is ctrl._inline.form("m1.w2") and drawer.form.title.text() == "range"
    assert drawer.title.full() == "range"
    window.edit_actions["redo"].click()
    _flush()
    assert _setting(ctrl, "m1.w2") == "Depth" and drawer.form.title.text() == "Depth"


def test_the_plus_of_a_head_is_not_on_a_panel_full_already(paged):
    ctrl, board = paged.ctrl, paged.board
    modules = ctrl.modules()
    for number in range(3, model.MAX_ROWS + 1):  # Second: two widgets, then as many as a panel holds
        modules = model.with_row(modules, "m2", kinds.get("stat").make(dict(
            id=f"m2.w{number}", kind="stat", layer_id="Zones", layer_name="Zones", title=f"Count {number}",
            field="")))
    ctrl.save(modules)
    _flush()
    _edit(paged)
    _flush()
    assert board.head("module_m1").plus.isVisible() and board.head("module_m2").plus.isHidden()
    paged.editor.finish()


def test_the_plus_of_a_head_opens_a_new_widget_in_the_drawer_which_once_saved_has_its_tile(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    _edit(drawn)
    board.head("module_m1").plus.click()
    _flush()
    draft = ctrl._inline.draft("m1")
    assert draft is not None and drawer.form is draft and drawer.isVisible() and drawer.title.full() == "Add widget"
    draft.kind.setCurrentIndex(draft.kind.findData("values"))
    draft.title.setText("Categories")
    ctrl._inline.flush()  # as the pause after the keystroke does
    _flush()
    row = ctrl.modules()[0]["rows"][-1]
    assert row["id"] == "m1.w3" and row["kind"] == "values" and row["title"] == "Categories"
    assert ctrl._inline.form("m1.w3") is draft and ctrl._inline.draft("m1") is None
    assert drawer.form is draft and drawer.title.full() == "Categories"  # its settings stay open
    assert board.tile("m1.w3") is not None and board.tile("m1.w3").isAncestorOf(ctrl.tab("m1")._views["m1.w3"][1])
    assert editor.history.undo_stack
    window.edit_actions["undo"].click()  # the widget goes: its drawer closes, the page stays edited
    _flush()
    assert _setting(ctrl, "m1.w3") is None and board.tile("m1.w3") is None
    assert drawer.isHidden() and drawer.form is None and ctrl._inline.drawn() is None and not ctrl._inline.forms
    assert board.editing and editor.edits_window()


def test_the_drawer_closes_by_its_button_by_escape_out_of_a_field_and_by_done_keeping_what_was_typed(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    _edit(drawn)
    board.edit_row("m1.w2")
    _flush()
    drawer.form.title.setText("Typed")
    drawer.close_button.click()
    _flush()
    assert _setting(ctrl, "m1.w2") == "Typed" and len(editor.history.undo_stack) == 1
    assert drawer.isHidden() and not ctrl._inline.forms and board.editing and editor.edits_window()
    board.edit_row("m1.w2")
    _flush()
    form = drawer.form
    form.title.setFocus()
    QTest.keyClick(form.title, QtCore.Qt.Key.Key_Escape)  # in a field: neither the drawer nor the edit ends
    _flush()
    assert drawer.isVisible() and drawer.form is form and board.editing
    assert form.layer.isVisible()  # its list of layers
    form.layer.setFocus()
    QTest.keyClick(form.layer, QtCore.Qt.Key.Key_Escape)  # out of one: the drawer closes, the page stays edited
    _flush()
    assert drawer.isHidden() and not ctrl._inline.forms and board.editing and editor.edits_window()
    board.edit_row("m1.w2")
    _flush()
    drawer.form.title.setText("Last")
    window.edit_button.click()  # « Done »: what was typed is kept, the drawer closes with the session
    _flush()
    assert _setting(ctrl, "m1.w2") == "Last" and not editor.editing and not board.editing
    assert drawer.isHidden() and not ctrl._inline.forms and ctrl._inline.drawn() is None


def test_the_drawer_closes_with_its_widget_removed_and_with_the_page_left(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    _edit(drawn)
    board.edit_row("m1.w2")
    _flush()
    _menu_entries(board.menu("module_m1", board._lent["m1.w2"]))["action_layout_row_remove"].trigger()
    _flush()
    assert _setting(ctrl, "m1.w2") is None and drawer.isHidden() and ctrl._inline.drawn() is None and board.editing
    window.edit_actions["undo"].click()
    _flush()
    assert _setting(ctrl, "m1.w2") == "range" and drawer.isHidden()  # back, its drawer closed
    board.edit_row("m1.w1")
    _flush()
    assert drawer.isVisible()
    window.show_tab("relations")  # the page left: its edit ends as by « Done », the drawer with it
    _flush()
    assert drawer.isHidden() and not editor.editing and not ctrl._inline.forms
    window.show_tab("dashboard")
    _flush()


def test_out_of_the_page_edited_the_settings_of_a_widget_open_in_its_row_never_in_the_drawer(drawn):
    editor, ctrl, drawer = drawn.editor, drawn.ctrl, drawn.drawer
    assert editor.begin_panel("module_m1")  # the session of the panel: the window shows its columns
    _flush()
    form = ctrl.edit_widget("m1", "m1.w2")
    assert form is not None and form._drawer is None and drawer.isHidden() and drawer.form is None
    assert form.parentWidget() is ctrl.tab("m1")._views["m1.w2"][3] and ctrl.tab("m1")._forms


def test_escape_in_an_editable_list_of_the_drawer_keeps_it_and_closed_the_keyboard_goes_back_to_its_tile(drawn):
    ctrl, board, drawer = drawn.ctrl, drawn.board, drawn.drawer
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    _edit(drawn)
    board.edit_row("m1.w2")
    _flush()
    form = drawer.form
    typed = QtWidgets.QComboBox(form)  # as the field or the expression of a widget: a list one types in
    typed.setEditable(True)
    typed.show()
    typed.setFocus()
    drawer.keyPressEvent(QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, QtCore.Qt.Key.Key_Escape,
                                         QtCore.Qt.KeyboardModifier.NoModifier))
    _flush()
    assert drawer.isVisible() and drawer.form is form and board.editing
    typed.deleteLater()
    form.layer.setFocus()
    _flush()
    QTest.keyClick(form.layer, QtCore.Qt.Key.Key_Escape)
    _flush()
    assert drawer.isHidden() and board.editing
    grip = board._grips.get("m1.w2")
    if _app().focusWidget() is not None:  # offscreen, a window may hold no keyboard: where it went, when it went
        assert _app().focusWidget() is grip
    assert ctrl._inline.drawn() is None


def test_a_form_of_the_drawer_finished_is_not_opened_again_by_the_next_refresh(drawn):
    ctrl, board, drawer = drawn.ctrl, drawn.board, drawn.drawer
    _edit(drawn)
    board.edit_row("m1.w2")
    _flush()
    form = drawer.form
    ctrl._inline._finished(form)  # its form closed by itself (rejected)
    _flush()
    ctrl._inline.refresh()
    _flush()
    assert ctrl._inline.drawn() is None and drawer.isHidden() and board.editing


def test_a_click_on_a_tile_its_panel_does_not_edit_opens_no_drawer(drawn, monkeypatch):
    editor, board, drawer = drawn.editor, drawn.board, drawn.drawer
    _edit(drawn)
    monkeypatch.setattr(editor, "_edited_row", lambda row_id: None)  # as a row a panel of the dock lends
    assert board.grip_clicked("m1.w2") is False
    _flush()
    assert drawer.isHidden()


# --- a widget edited from the map of the relations (lot 6, Relations palier A) ---------------------------------------

DOCK_SAID = "Its panel is edited in the dock: Done, Undo and Discard are there."


def _relations(page, with_dock=False):
    """The map of the relations of the panels window of ``page``, in view, drawn from its panels as the project keeps
    them (no layer of QGIS is read here). ``with_dock``: m3 « Third », a copy of m1, stays in the dock."""
    ctrl, relations = page.ctrl, page.window.relations
    if with_dock:
        ctrl.create("Third", source_id="m1")
        _flush()
        assert "module_m3" not in page.window.members and "module_m3" in page.editor.hosts
    pure = importlib.import_module(PKG + ".core.modules.relations_map")

    view = importlib.import_module(PKG + ".ui.layout.relations_view")

    def read():  # the rows of each panel in the order it shows them, as read_project reads them
        modules = [dict(module, rows=view._in_shown_order(ctrl, module)) for module in ctrl.modules()]
        names = {row["layer_id"]: row.get("layer_name") or row["layer_id"] for module in modules for row in module["rows"]}
        return pure.build(modules, model.duos(modules), names, lambda layers: []), names, {}
    relations.source = read
    page.window.show_tab("relations")
    _flush()
    assert relations.isVisible() and relations.map.editable
    return relations


def _moves(found):
    return sorted(name for name in found if name.startswith("action_relations_widget_move_"))


def test_edit_widget_from_the_relations_opens_the_drawer_beside_the_map_in_the_session_of_the_page(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    relations = _relations(drawn)
    assert relations.map.node_buttons["m1", "m1.w2"].more is not None
    found = _menu_entries(relations.widget_menu("m1", "m1.w2"))
    assert found["action_relations_widget_edit"].text() == "Edit widget"
    assert found["menu_relations_widget_move"].text() == "Move to"
    assert found["action_relations_widget_remove"].text() == "Remove widget"
    assert not editor.editing  # a menu opened changes nothing
    found["action_relations_widget_edit"].trigger()
    _flush()
    form = ctrl._inline.form("m1.w2")
    assert form is not None and drawer.form is form and drawer.isVisible() and drawer.title.full() == "range"
    assert window.tab() == "relations" and editor.edits_window() and board.editing
    assert relations.map.focus().row == "m1.w2"  # the widget edited is the one in view
    assert not editor.edits_rows("module_m1") and not ctrl.tab("m1")._forms  # no row of the dock edited
    # The banner: the steps of the session, Discard and Done; not Reset, the page is not in view; no action on panels
    assert window.edit_button.isVisible() and window.edit_actions["reset"].isHidden()
    assert all(window.edit_actions[name].isVisible() for name in ("undo", "redo", "discard"))
    assert all(button.isHidden() for button in window.action_buttons.values()) and window.more_button.isHidden()
    form.title.setText("Depth")
    ctrl._inline.flush()  # as the pause after the keystroke does
    _flush()
    assert _setting(ctrl, "m1.w2") == "Depth" and len(editor.history.undo_stack) == 1
    assert window.edit_actions["undo"].isEnabled()
    relations.refresh()  # the next turn of its timer
    assert relations.map.node_buttons["m1", "m1.w2"].name.text() == "Depth"
    window.edit_actions["undo"].click()
    _flush()
    assert _setting(ctrl, "m1.w2") == "range" and drawer.isVisible() and board.editing
    assert relations.map.node_buttons["m1", "m1.w2"].name.text() == "range"  # drawn again at once
    window.edit_button.click()  # « Done »: the session ends, the map stays
    _flush()
    assert not editor.editing and not board.editing and drawer.isHidden() and window.tab() == "relations"
    assert window.edit_button.isHidden() and all(button.isHidden() for button in window.edit_actions.values())
    assert all(button.isHidden() for button in window.action_buttons.values()) and window.more_button.isHidden()


def test_a_double_click_edits_from_the_relations_and_leaving_the_map_ends_the_session_keeping_what_was_typed(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    relations = _relations(drawn)
    _double_click(relations.map.node_buttons["m1", "m1.w1"])
    _flush()
    form = ctrl._inline.form("m1.w1")
    assert form is not None and drawer.form is form and board.editing and relations.map.focus().row == "m1.w1"
    assert not board._grips  # the page is not in view: no grip over its tiles
    form.title.setText("Typed")  # not kept yet: its pause is not over
    window.show_tab("dashboard")  # as « Done »: what was typed is kept, the page is not edited
    _flush()
    assert _setting(ctrl, "m1.w1") == "Typed" and not editor.editing and not board.editing and drawer.isHidden()
    assert board.active and not board._grips and window.more_button.isVisible()
    assert all(button.isVisible() for button in window.action_buttons.values())
    assert board.tile("m1.w1") is not None and board.tile("m1.w1").isAncestorOf(ctrl.tab("m1")._views["m1.w1"][1])
    window.show_tab("relations")
    _flush()
    relations.edit(("m1", "m1.w2"))
    _flush()
    assert board.editing and drawer.isVisible()
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    QTest.keyClick(window, QtCore.Qt.Key.Key_Escape)  # under the map too, as « Done »
    _flush()
    assert not editor.editing and not board.editing and drawer.isHidden() and window.tab() == "relations"


def test_move_to_and_remove_from_the_relations_are_steps_of_the_session_of_the_page(paged, monkeypatch):
    editor, board, window, state = paged.editor, paged.board, paged.window, paged.state
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged)
    found = _menu_entries(relations.widget_menu("m1", "m1.w1"))
    assert _moves(found) == ["action_relations_widget_move_m2"]  # the other panels of the window
    assert found["action_relations_widget_move_m2"].text() == "Second"
    assert found["action_relations_widget_move_m2"].isEnabled()
    refused = _menu_entries(relations.widget_menu("m1", "m1.w2"))  # Second filters its field already
    assert not refused["action_relations_widget_move_m2"].isEnabled()
    assert not refused["menu_relations_widget_move"].isEnabled()
    relations.map.click(("m1", "m1.w1"))  # in view
    found["action_relations_widget_move_m2"].trigger()
    _flush()
    assert _rows_of(state, "m1") == ["m1.w2"] and _rows_of(state, "m2") == ["m2.w1", "m2.w2", "m2.w3"]
    assert editor.edits_window() and board.editing and window.tab() == "relations"
    assert len(editor.history.undo_stack) == 1 and window.edit_actions["undo"].isEnabled()
    nodes = relations.map.node_buttons
    assert ("m2", "m2.w3") in nodes and ("m1", "m1.w1") not in nodes  # drawn again at once
    focus = relations.map.focus()
    assert (focus.panel, focus.row) == ("m2", "m2.w3")  # still the one in view, under its new id
    assert board.tile("m2.w3") is not None  # the widget has its tile on the page, under its new panel
    window.edit_actions["undo"].click()
    _flush()
    assert _rows_of(state, "m1") == ["m1.w1", "m1.w2"] and _rows_of(state, "m2") == ["m2.w1", "m2.w2"]
    assert ("m1", "m1.w1") in relations.map.node_buttons and ("m2", "m2.w3") not in relations.map.node_buttons
    _menu_entries(relations.widget_menu("m2", "m2.w1"))["action_relations_widget_remove"].trigger()
    _flush()
    assert _rows_of(state, "m2") == ["m2.w2"] and ("m2", "m2.w1") not in relations.map.node_buttons
    assert len(editor.history.undo_stack) == 1 and board.editing
    asked = []
    editor._confirm_discard = lambda: asked.append(editor.discard_question()) or True
    window.edit_actions["discard"].click()
    _flush()
    assert asked == ["Discard the changes made to Zones, Second?"]
    assert not editor.editing and not board.editing and _rows_of(state, "m2") == ["m2.w1", "m2.w2"]
    assert ("m2", "m2.w1") in relations.map.node_buttons


def test_a_widget_of_a_panel_of_the_dock_is_edited_in_its_session_there_and_the_map_says_so(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    relations = _relations(drawn, with_dock=True)
    found = _menu_entries(relations.widget_menu("m3", "m3.w2"))
    assert _moves(found) == ["action_relations_widget_move_m1", "action_relations_widget_move_m2"]  # every other one
    found["action_relations_widget_edit"].trigger()
    _flush()
    form = ctrl._inline.form("m3.w2")
    assert editor.editing_host == "module_m3" and not editor.edits_window() and not board.editing
    assert form is not None and form._drawer is None and form.parentWidget() is ctrl.tab("m3")._views["m3.w2"][3]
    assert drawer.isHidden() and window.tab() == "relations" and window.edit_button.isHidden()
    assert (relations.title.text(), relations.words.text()) == ("range", DOCK_SAID)
    relations.edit(("m1", "m1.w2"))  # a widget of the window now: that session ends as by « Done », the drawer opens
    _flush()
    assert editor.edits_window() and board.editing and drawer.form is ctrl._inline.form("m1.w2") is not None
    assert ctrl._inline.form("m3.w2") is None


def test_from_the_relations_a_widget_of_the_dock_moves_out_of_any_session_and_is_removed_in_its_own(paged):
    editor, board, state = paged.editor, paged.board, paged.state
    relations = _relations(paged, with_dock=True)
    board.set_editing(True)  # the session of the page, opened under the map
    assert editor.edits_window()
    relations.move(("m3", "m3.w1"), "m1")  # to a panel of the window: that session ends first, as by « Done »
    _flush()
    assert not editor.editing and not board.editing
    assert _rows_of(state, "m3") == ["m3.w2"] and _rows_of(state, "m1") == ["m1.w1", "m1.w2", "m1.w3"]
    assert ("m1", "m1.w3") in relations.map.node_buttons and ("m3", "m3.w1") not in relations.map.node_buttons
    relations.remove(("m3", "m3.w2"))  # a step of the session of its panel, in the dock
    _flush()
    assert editor.editing_host == "module_m3" and _rows_of(state, "m3") == []
    assert ("m3", "m3.w2") not in relations.map.node_buttons
    assert (relations.title.text(), relations.words.text()) == ("range", DOCK_SAID)
    editor.undo()
    _flush()
    assert _rows_of(state, "m3") == ["m3.w2"]
    editor.finish()


def test_move_to_from_the_relations_keeps_a_widget_whose_settings_are_not_complete(drawn, monkeypatch):
    editor, ctrl, window, drawer = drawn.editor, drawn.ctrl, drawn.window, drawn.drawer
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(drawn)
    relations.edit(("m1", "m1.w1"))
    _flush()
    form = ctrl._inline.form("m1.w1")
    assert form is not None and drawer.form is form
    form.title.setText("Half typed")
    monkeypatch.setattr(form, "is_valid", lambda: False)  # not complete: no save keeps it
    relations.move(("m1", "m1.w1"), "m2")
    _flush()
    assert [row["id"] for row in model.find_row(ctrl.modules(), "m1.w1")[0]["rows"]][0] == "m1.w1"  # it stays
    assert ctrl._inline.form("m1.w1") is form and form._dirty and drawer.form is form  # what was typed is there
    assert relations.words.text() == "Complete or put back the settings of this widget first: it stays in its panel."
    assert editor.edits_window() and window.tab() == "relations"
    editor.finish()


def test_a_command_of_the_relations_on_a_widget_gone_opens_no_session(paged):
    editor, board = paged.editor, paged.board
    relations = _relations(paged)
    relations.edit(("m1", "m1.w9"))
    relations.move(("m1", "m1.w9"), "m2")
    relations.remove(("m1", "m1.w9"))
    relations.move(("m1", "m1.w2"), "m2")  # Second filters its field already: a menu open while it changed
    _flush()
    assert not editor.editing and not board.editing
    assert _rows_of(paged.state, "m1") == ["m1.w1", "m1.w2"]


def test_a_widget_of_the_dock_moved_from_the_relations_asks_the_passes_of_the_panels_that_apply_by_themselves(paged):
    """Follow-up of lot 6 (23/12/2026): moved out of any session, the condition of the widget stayed on the layers of
    the panel it left. The one it left takes it back, then the one it went to writes it (``ask_moved``)."""
    ctrl, state = paged.ctrl, paged.state
    relations = _relations(paged, with_dock=True)
    fourth = ctrl.create("Fourth", allow_empty=True)  # in the dock too, empty
    state.direct = True  # « Filter directly »: every panel applies by itself
    apply_plan = importlib.import_module(PKG + ".core.modules.apply_plan")
    for module in state.data:
        if module["id"] == "m3":
            module["rows"][1]["low"] = 3  # its range of n chooses
        module["auto"] = True
        module["applied_settings"] = apply_plan.settings(module)
    ctrl._sync(ctrl.modules())
    relations.refresh()
    _flush()
    ran = []
    ctrl.run = lambda module_id, command, auto=False, lot=None: ran.append(module_id)
    relations.move(("m3", "m3.w2"), fourth)
    _flush()
    moved = _rows_of(state, fourth)
    assert _rows_of(state, "m3") == ["m3.w1"] and len(moved) == 1
    assert list(ctrl._auto) == ["m3", fourth]
    ctrl._auto_apply()
    assert ran == ["m3", fourth] and not ctrl._auto
    for module in state.data:  # what the two passes would have stamped
        module["applied_settings"] = apply_plan.settings(module)
    ctrl._sync(ctrl.modules())
    relations.refresh()
    _flush()
    before = [module["id"] for module in ctrl.modules()]
    relations.drop(("widget", fourth, moved[0]), ("new", "", 0))  # on a free place: a panel of its own
    _flush()
    made = [module["id"] for module in ctrl.modules() if module["id"] not in before]
    assert len(made) == 1 and _rows_of(state, fourth) == [] and len(_rows_of(state, made[0])) == 1
    assert list(ctrl._auto) == [fourth, made[0]]


# --- a panel and a field from the map of the relations (lot 6, Relations palier A) -----------------------------------

def test_the_menu_of_a_panel_on_the_relations_renames_it_and_offers_its_duo_and_a_widget(paged):
    editor, ctrl, state = paged.editor, paged.ctrl, paged.state
    relations = _relations(paged)
    assert sorted(relations.map.band_more) == ["m1", "m2"] and relations.panel_menu("m9") is None
    found = _menu_entries(relations.panel_menu("m1"))
    assert found["action_relations_panel_rename"].text() == "Rename…"
    assert found["menu_relations_panel_mates"].text() == "Duo with"
    assert found["action_relations_panel_add_widget"].text() == "Add widget"
    assert "action_relations_panel_split" not in found  # two widgets: no split is proposed
    # The panels it can open with, as the bar of its session offers them (``fill_mates``): alone now
    assert found["action_panel_mate_none"].isChecked() and found["action_panel_mate_none"].isEnabled()
    assert found["action_panel_mate_m2"].isEnabled() and not found["action_panel_mate_m2"].isChecked()
    state.writable = False  # a project of a newer format: greyed
    assert not any(action.isEnabled() for name, action in _menu_entries(relations.panel_menu("m1")).items()
                   if name.startswith("action_panel_mate_"))
    state.writable = True
    assert not editor.editing  # a menu opened changes nothing
    found["action_relations_panel_rename"].trigger()
    _flush()
    form = ctrl._menus[-1]  # the little form of the menu of its chip, under the pointer
    field = form.findChild(QtWidgets.QLineEdit)
    assert field.text() == "Zones"
    field.setText("Areas")
    form.findChild(QtWidgets.QPushButton, "pushButton_module_confirm").click()
    _flush()
    assert next(module for module in state.data if module["id"] == "m1")["title"] == "Areas"
    assert relations.map.band_labels["m1"].text().startswith("Areas,")  # drawn again at once
    assert not editor.editing and paged.window.tab() == "relations"
    _menu_entries(relations.panel_menu("m1"))["action_panel_mate_m2"].trigger()  # a duo: one band, drawn at once
    _flush()
    assert model.mate(ctrl.modules(), "m1") == "m2"
    assert [tuple(band.panel if band else None for band in pair) for pair in relations.map.drawn.duos] in (
        [("m1", "m2")], [("m2", "m1")])


def test_a_duo_refused_from_the_menu_of_a_panel_is_said_under_the_map(paged, monkeypatch):
    ctrl = paged.ctrl
    relations = _relations(paged)

    def refused(module_id, _run, *_era):  # as ModulesController._ask_mate says a refusal: in the panel
        ctrl.tab(module_id).set_status("Refused for the test", error=True)
    monkeypatch.setattr(ctrl, "_ask_mate", refused)
    _menu_entries(relations.panel_menu("m1"))["action_panel_mate_m2"].trigger()
    _flush()
    assert (relations.title.text(), relations.words.text()) == ("Zones", "Refused for the test")
    relations.map.click(("m1", "m1.w1"))  # the next click says what the map shows again
    assert relations.words.text() != "Refused for the test"


def test_a_menu_of_the_relations_left_open_while_another_project_is_read_does_nothing(paged, monkeypatch):
    editor, ctrl, state = paged.editor, paged.ctrl, paged.state
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged)
    widget = _menu_entries(relations.widget_menu("m2", "m2.w1"))
    panel = _menu_entries(relations.panel_menu("m2"))
    menus = list(ctrl._menus)
    ctrl._generation += 1  # another project read meanwhile (ModulesController.reload): its panels bear the same ids
    widget["action_relations_widget_remove"].trigger()
    widget["action_relations_widget_edit"].trigger()
    panel["action_relations_panel_rename"].trigger()
    panel["action_relations_panel_add_widget"].trigger()
    _flush()
    assert _rows_of(state, "m2") == ["m2.w1", "m2.w2"] and ctrl._menus == menus and not editor.editing
    _menu_entries(relations.widget_menu("m2", "m2.w1"))["action_relations_widget_remove"].trigger()  # made now
    _flush()
    assert _rows_of(state, "m2") == ["m2.w2"]
    editor.finish()


def test_split_is_offered_on_the_relations_for_a_panel_a_split_is_proposed_for(paged, monkeypatch):
    ctrl = paged.ctrl
    relations = _relations(paged)
    asked = []
    monkeypatch.setattr(ctrl, "split_proposal", lambda module_id, modules=None: object() if module_id == "m2" else None)
    monkeypatch.setattr(ctrl, "menu_command", lambda module_id, command: asked.append((module_id, command)))
    assert "action_relations_panel_split" not in _menu_entries(relations.panel_menu("m1"))
    found = _menu_entries(relations.panel_menu("m2"))
    assert found["action_relations_panel_split"].text() == "Split into panels…"
    found["action_relations_panel_split"].trigger()  # asked first, as from the menu of its chip
    assert asked == [("m2", "split")]


def test_add_widget_from_the_relations_opens_a_new_widget_in_the_drawer_or_in_its_row_of_the_dock(drawn):
    editor, ctrl, board, window, drawer = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.drawer
    relations = _relations(drawn, with_dock=True)
    _menu_entries(relations.panel_menu("m1"))["action_relations_panel_add_widget"].trigger()
    _flush()
    draft = ctrl._inline.draft("m1")
    assert draft is not None and drawer.form is draft and drawer.isVisible() and drawer.title.full() == "Add widget"
    assert editor.edits_window() and board.editing and window.tab() == "relations"
    relations.add_widget("m3")  # a panel of the dock: the session of the page ends as by « Done », its own opens
    _flush()
    assert editor.editing_host == "module_m3" and not board.editing and drawer.isHidden()
    form = ctrl._inline.draft("m3")
    assert form is not None and form._drawer is None and window.tab() == "relations"
    assert (relations.title.text(), relations.words.text()) == ("Third", DOCK_SAID)
    editor.finish()


def _labels_in_second(ctrl):
    """Second reads the field label of Zones, in a list of values, in the place of its range of depth."""
    labels = kinds.get("values").make(dict(id="m2.w2", kind="values", layer_id="Zones", layer_name="Zones",
                                           title="Labels", field="label"), values=["A", "B"])
    ctrl.save(model.replaced_row(ctrl.modules(), labels))
    _flush()


def test_the_plus_of_a_field_on_the_relations_makes_the_widget_its_field_suits_in_the_panel_in_view(drawn):
    editor, ctrl, board, window, state = drawn.editor, drawn.ctrl, drawn.board, drawn.window, drawn.state
    _labels_in_second(ctrl)
    relations = _relations(drawn)
    card = relations.map.cards["Zones"]
    assert sorted(card.adds) == ["depth", "label"]
    relations.map.click(("m2", "m2.w1"))  # the count of Second in view: its panel takes the widget
    card.adds["depth"].click()
    _flush()
    assert _rows_of(state, "m2") == ["m2.w1", "m2.w2", "m2.w3"]
    made = model.find_row(ctrl.modules(), "m2.w3")[1]
    assert (made["kind"], made["layer_id"], made["field"]) == ("range", "Zones", "depth")  # a number: a range
    assert editor.edits_window() and board.editing and window.tab() == "relations"
    assert len(editor.history.undo_stack) == 1 and board.tile("m2.w3") is not None
    assert relations.map.focus().row == "m2.w3"  # the widget made, in view
    assert ROLE_SAID not in relations.words.text()  # Second explored already: nothing said of its role
    window.edit_actions["undo"].click()
    _flush()
    assert _rows_of(state, "m2") == ["m2.w1", "m2.w2"] and ("m2", "m2.w3") not in relations.map.node_buttons
    relations.map.click(None)
    found = _menu_entries(relations.field_menu("Zones", "label"))  # no widget in view: the panels to choose from
    assert found["action_relations_field_add_m1"].text() == "Zones"
    assert found["action_relations_field_add_m1"].isEnabled()
    assert not found["action_relations_field_add_m2"].isEnabled()  # Second filters that field already
    state.writable = False
    assert not any(action.isEnabled() for action in relations.field_menu("Zones", "label").actions())
    state.writable = True
    found["action_relations_field_add_m1"].trigger()
    _flush()
    made = model.find_row(ctrl.modules(), "m1.w3")[1]
    assert (made["kind"], made["field"]) == ("values", "label") and len(editor.history.undo_stack) == 1
    assert relations.field_menu("Zones", "gone") is None  # no such field: nothing offered
    editor.finish()


def test_the_plus_of_a_field_asks_for_a_panel_when_the_one_in_view_cannot_take_the_widget(drawn):
    editor, state = drawn.editor, drawn.state
    relations = _relations(drawn)
    relations.map.click(("m1", "m1.w2"))  # the range of depth of Zones in view
    relations._field_asked(("Zones", "depth"), QtCore.QPoint(10, 10))
    _flush()
    popup = QtWidgets.QApplication.activePopupWidget()
    try:
        assert popup is not None and popup.objectName() == "menu_relations_field_add"
        assert not any(action.isEnabled() for action in popup.actions())  # both filter that field already
    finally:
        if popup is not None:
            popup.close()
            _flush()
    assert not editor.editing and _rows_of(state, "m1") == ["m1.w1", "m1.w2"]


def test_the_plus_of_a_field_makes_a_widget_of_a_panel_of_the_dock_in_its_session_there(drawn):
    editor, ctrl, board, state = drawn.editor, drawn.ctrl, drawn.board, drawn.state
    _labels_in_second(ctrl)
    relations = _relations(drawn, with_dock=True)
    relations.map.click(("m3", "m3.w1"))
    relations.map.cards["Zones"].adds["label"].click()
    _flush()
    assert editor.editing_host == "module_m3" and not board.editing
    assert _rows_of(state, "m3") == ["m3.w1", "m3.w2", "m3.w3"]
    assert model.find_row(ctrl.modules(), "m3.w3")[1]["kind"] == "values"
    assert relations.map.focus().row == "m3.w3" and (relations.title.text(), relations.words.text()) == (
        "Third", DOCK_SAID)
    editor.undo()
    _flush()
    assert _rows_of(state, "m3") == ["m3.w1", "m3.w2"]
    editor.finish()


ROLE_SAID = "This panel explores now: its new widget chooses features."


def test_the_plus_of_a_field_says_that_a_panel_which_only_read_explores_now(drawn):
    editor, ctrl = drawn.editor, drawn.ctrl
    roles = importlib.import_module(PKG + ".core.modules.roles")
    _labels_in_second(ctrl)
    ctrl.save(model.without_row(ctrl.modules(), "m1.w2"))  # First keeps its count only: it reads
    _flush()
    relations = _relations(drawn)
    assert roles.role(next(item for item in ctrl.modules() if item["id"] == "m1")) == roles.READ
    relations.map.click(("m1", "m1.w1"))
    relations.map.cards["Zones"].adds["label"].click()  # a list of labels: it chooses
    _flush()
    assert roles.role(next(item for item in ctrl.modules() if item["id"] == "m1")) == roles.EXPLORE
    assert relations.map.focus().row == "m1.w2", "the widget made, in view"
    title, words = relations.title.text(), relations.words.text()
    assert title == "Values chooses in Zones"  # its own title, and what the map says of it before the role
    assert words.endswith(" " + ROLE_SAID) and len(words) > len(ROLE_SAID) + 1
    editor.undo()  # put back: it reads again, and the map read again no longer says it explores
    _flush()
    assert roles.role(next(item for item in ctrl.modules() if item["id"] == "m1")) == roles.READ
    importlib.import_module(BINDING + ".QtTest").QTest.qWait(400)  # the map read again once the panels settled
    assert ROLE_SAID not in relations.words.text()
    editor.finish()


def test_the_plus_of_a_field_says_the_new_role_under_the_name_of_its_panel_when_the_widget_is_not_drawn(
        drawn, monkeypatch):
    editor, ctrl = drawn.editor, drawn.ctrl
    _labels_in_second(ctrl)
    ctrl.save(model.without_row(ctrl.modules(), "m1.w2"))  # First reads
    _flush()
    relations = _relations(drawn)
    relations.map.click(("m2", "m2.w1"))  # a widget of Second in view; the « + » made for First from its menu
    monkeypatch.setattr(relations, "refresh", lambda: None)  # the map not read again: the widget made not drawn
    relations.add_on_field("Zones", "label", "m1")
    _flush()
    assert model.find_row(ctrl.modules(), "m1.w2")[1]["field"] == "label"
    assert (relations.title.text(), relations.words.text()) == ("Zones", ROLE_SAID)  # the name of First
    editor.finish()


def test_the_plus_of_a_field_on_a_panel_of_the_dock_says_its_session_there_and_its_new_role(drawn):
    editor, ctrl = drawn.editor, drawn.ctrl
    _labels_in_second(ctrl)
    relations = _relations(drawn, with_dock=True)
    ctrl.save(model.without_row(ctrl.modules(), "m3.w2"))  # Third keeps its count only: it reads
    _flush()
    relations.refresh()
    relations.map.click(("m3", "m3.w1"))
    relations.map.cards["Zones"].adds["label"].click()
    _flush()
    assert editor.editing_host == "module_m3"
    assert (relations.title.text(), relations.words.text()) == ("Third", DOCK_SAID + " " + ROLE_SAID)
    editor.finish()


DUO_SAID = "Its panel is edited with the other one of its duo: Done, Undo and Discard are on the dashboard."


def _shows_dashboard(page):
    """``show_dashboard`` of the panels of the dock, as SectionPanels has it: the window on its dashboard when it holds
    the panel (a session of a duo with a half in the window shows the bar there)."""
    window = page.window
    page.dock._fm_panels.show_dashboard = lambda key: window.show_session() if key in window.members else None


def test_a_widget_of_a_panel_of_the_dock_in_a_duo_with_one_of_the_window_is_edited_without_leaving_the_map(
        drawn, monkeypatch):
    editor, ctrl, window = drawn.editor, drawn.ctrl, drawn.window
    # The margin of the duo says its layers at each turn of the status (PanelActions.shown): not drawn on the map
    monkeypatch.setattr(type(drawn.dock.current_layer), "isSpatial", lambda self: False, raising=False)
    relations = _relations(drawn, with_dock=True)
    place = next(item["place"] for item in ctrl.modules() if item["id"] == "m1")
    modules = model.changed_module(ctrl.modules(), "m3", place="bottom" if place == "top" else "top")
    upper, lower = ("m1", "m3") if place == "top" else ("m3", "m1")
    ctrl.save(model.with_duo(modules, upper, lower))  # First, in the window, opens with Third, in the dock
    _flush()
    _shows_dashboard(drawn)
    relations.refresh()
    relations.edit(("m3", "m3.w2"))
    _flush()
    assert editor.editing and editor.edited_duo(), "the session of the duo"
    assert window.tab() == "relations" and relations.isVisible(), "the map stays in view"
    assert relations.words.text() == DUO_SAID
    window.show_tab("dashboard")  # where its bar is
    _flush()
    assert editor.editing and editor.edited_duo() and window.isAncestorOf(editor.toolbar) and editor.toolbar.isVisible()
    editor.finish()
    window.show_tab("relations")  # the « + » of a field on Third: the same session, the map in view
    _flush()
    _labels_in_second(ctrl)
    relations.refresh()
    relations.map.click(("m3", "m3.w1"))
    relations.map.cards["Zones"].adds["label"].click()
    _flush()
    assert editor.editing and editor.edited_duo() and window.tab() == "relations"
    assert model.find_row(ctrl.modules(), "m3.w3")[1]["field"] == "label"
    assert (relations.title.text(), relations.words.text()) == ("Third", DUO_SAID)
    editor.finish()


def test_a_widget_of_the_dock_lent_to_a_panel_of_the_window_is_edited_on_the_dashboard_where_its_form_is(
        drawn, monkeypatch):
    editor, ctrl, window = drawn.editor, drawn.ctrl, drawn.window
    monkeypatch.setattr(type(drawn.dock.current_layer), "isSpatial", lambda self: False, raising=False)
    relations = _relations(drawn, with_dock=True)
    assert editor.begin_panel("module_m3") and editor.widen()  # Third lends its range to First, of the window
    editor.move_row("m3.w2", "module_m1", 0)
    editor.finish()
    _flush()
    assert editor.host_of("m3.w2") == "module_m1"
    _shows_dashboard(drawn)
    window.show_tab("relations")
    relations.refresh()
    _flush()
    relations.edit(("m3", "m3.w2"))
    _flush()
    assert editor.editing and editor.editing_host == "module_m1" and not editor.edited_duo()
    assert window.tab() == "dashboard", "a session of a panel of the window alone: its rows and its bar in view"
    assert relations.keeps_map == 0
    editor.finish()


def test_the_menu_of_a_panel_greys_opens_with_when_none_of_its_panels_can_be_chosen(paged):
    state = paged.state
    relations = _relations(paged)
    assert _menu_entries(relations.panel_menu("m1"))["menu_relations_panel_mates"].isEnabled()
    state.writable = False  # a project of a newer format: every entry greyed, the entry of the submenu too
    assert not _menu_entries(relations.panel_menu("m1"))["menu_relations_panel_mates"].isEnabled()
    state.writable = True


def test_split_from_the_relations_shows_the_dock_once_the_split_is_made_only(paged, monkeypatch):
    editor, ctrl = paged.editor, paged.ctrl
    relations = _relations(paged)
    shown = []
    monkeypatch.setattr(relations, "_dock_shown", lambda: shown.append(True))

    def asked(module_id, command):  # the question of the menu of its chip, under the pointer
        question = QtWidgets.QMenu()
        question.addAction("Split")
        ctrl._menus.append(question)
        question.popup(QtCore.QPoint(10, 10))
    monkeypatch.setattr(ctrl, "menu_command", asked)
    relations.split("m1")
    _flush()
    assert shown == [], "asked first: the dock stays as it is"
    ctrl._menus[-1].close()  # put away
    _flush()
    assert shown == [] and not editor.editing
    relations.split("m1")
    _flush()
    assert editor.begin()  # what the split confirmed does: a session of every panel
    ctrl._menus[-1].close()
    _flush()
    assert shown == [True]
    editor.finish()


def test_split_of_a_panel_of_the_window_from_the_relations_leaves_the_map_in_view(paged, monkeypatch):
    editor, ctrl, window = paged.editor, paged.ctrl, paged.window
    relations = _relations(paged)
    _shows_dashboard(paged)
    monkeypatch.setattr(relations, "_dock_shown", lambda: None)

    def asked(module_id, command):  # the question of its chip; confirmed, what ModulesController.split opens
        question = QtWidgets.QMenu()
        confirm = question.addAction("Split")

        def split():
            question.close()
            assert editor.begin_panel("module_" + module_id) and editor.widen()
        confirm.triggered.connect(split)
        ctrl._menus.append(question)
        question.popup(QtCore.QPoint(10, 10))
    monkeypatch.setattr(ctrl, "menu_command", asked)
    relations.split("m1")
    _flush()
    ctrl._menus[-1].actions()[0].trigger()
    _flush()
    assert editor.editing and window.tab() == "relations" and relations.isVisible()
    assert relations.splitting == 0, "let go once answered"
    editor.finish()
    monkeypatch.setattr(ctrl, "menu_command", lambda module_id, command: None)  # nothing asked: nothing held
    relations.split("m1")
    assert relations.splitting == 0
    monkeypatch.setattr(ctrl, "menu_command", asked)
    relations.split("m1")
    _flush()
    assert relations.splitting == 1
    ctrl._menus[-1].deleteLater()  # destroyed while asked, never closed (another project read)
    _flush()
    assert relations.splitting == 0
    assert editor.begin_panel("module_m1") and window.tab() == "dashboard", "a session from elsewhere: its rows in view"
    editor.finish()


def test_a_field_takes_no_plus_by_another_name_nor_on_a_web_service_nor_while_the_project_is_read(drawn, monkeypatch):
    editor, ctrl, state = drawn.editor, drawn.ctrl, drawn.state
    probe = sys.modules[PKG + ".adapters.qgis.source_capability_probe"]
    monkeypatch.setattr(probe, "capability_for_layer", lambda layer: types.SimpleNamespace(is_remote_service=True))
    relations = _relations(drawn)
    assert relations.map.cards["Zones"].adds == {} and relations.field_menu("Zones", "label") is None
    relations.add_on_field("Zones", "label", "m1")  # from a menu opened before: no session, no widget
    _flush()
    assert not editor.editing and _rows_of(state, "m1") == ["m1.w1", "m1.w2"]
    monkeypatch.setattr(probe, "capability_for_layer", lambda layer: None)
    assert relations._field_layer("Zones", "label") is not None
    assert relations._field_layer("Zones", "LABEL") is None, "its exact name, as the widget made would read it"
    ctrl._loading = True  # a project being read: no panel takes a widget
    try:
        assert not any(action.isEnabled() for action in relations.field_menu("Zones", "label").actions())
        relations.map.click(("m1", "m1.w1"))
        relations._field_asked(("Zones", "label"), QtCore.QPoint(10, 10))  # its « + »: the menu, all greyed
        _flush()
        popup = QtWidgets.QApplication.activePopupWidget()
        assert popup is not None and popup.objectName() == "menu_relations_field_add"
        popup.close()
        _flush()
        relations.add_on_field("Zones", "label", "m1")
        _flush()
        assert not editor.editing and _rows_of(state, "m1") == ["m1.w1", "m1.w2"]
    finally:
        ctrl._loading = False


def test_the_plus_of_a_field_asks_for_a_panel_when_the_one_in_view_has_no_tab(drawn, monkeypatch):
    editor, ctrl, state = drawn.editor, drawn.ctrl, drawn.state
    relations = _relations(drawn)
    relations.map.click(("m1", "m1.w1"))  # the count of Zones in view: its panel would take a list of labels
    tab = ctrl.tab
    monkeypatch.setattr(ctrl, "tab", lambda module_id: None if module_id == "m1" else tab(module_id))
    relations._field_asked(("Zones", "label"), QtCore.QPoint(10, 10))
    _flush()
    popup = QtWidgets.QApplication.activePopupWidget()
    try:
        assert popup is not None and popup.objectName() == "menu_relations_field_add"
        found = _menu_entries(popup)
        assert not found["action_relations_field_add_m1"].isEnabled() and found["action_relations_field_add_m2"].isEnabled()
    finally:
        if popup is not None:
            popup.close()
            _flush()
    assert not editor.editing and _rows_of(state, "m1") == ["m1.w1", "m1.w2"]


# --- Relations, palier B: dragged (lot 6, 6g-2) ----------------------------------------------------------------------


def _dnd(kind, widget, point, dragged):
    """A drag event of what the map drags (``dragged``: its kind, panel or layer, id or field) at ``point``: entered,
    moved, left or dropped; returned once sent."""
    data = QtCore.QMimeData()
    data.setData("application/x-filtermate-relations", QtCore.QByteArray("\n".join(dragged).encode("utf-8")))
    action, left, none = (QtCore.Qt.DropAction.MoveAction, QtCore.Qt.MouseButton.LeftButton,
                          QtCore.Qt.KeyboardModifier.NoModifier)
    if kind == "leave":
        event = QtGui.QDragLeaveEvent()
    elif kind == "drop":
        event = QtGui.QDropEvent(QtCore.QPointF(point), action, data, left, none)
    else:
        made = QtGui.QDragEnterEvent if kind == "enter" else QtGui.QDragMoveEvent
        event = made(point, action, data, left, none)
    QtWidgets.QApplication.instance().sendEvent(widget, event)
    return event


def _free_place(pure, plan, near=False):
    """A point of the map where nothing stands: far from every panel and layer, or (``near``) just beside one."""
    width, height = plan.size
    for x in range(0, width, 4):
        for y in range(0, height, 4):
            if pure.at(plan, x, y) == ("", "") and pure.clear_of(plan, x, y, 12) != near:
                return QtCore.QPoint(x, y)
    raise AssertionError("no such place on the map")


def test_a_widget_dropped_on_another_panel_of_the_map_goes_after_its_widgets(paged, monkeypatch):
    editor, board, window, state = paged.editor, paged.board, paged.window, paged.state
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged)
    assert relations.map.acceptDrops()
    x, _y, _wide, _tall = relations.map.plan.bands["m2"]
    first = relations.map.plan.nodes["m2", "m2.w1"]
    over_first = QtCore.QPoint(x + 10, first[1] + 2)
    # In another panel no place among its widgets is shown: it goes after them, as « Move to ▸ » puts it
    assert relations.map.target_at(over_first, ("widget", "m1", "m1.w1")) == ("panel", "m2", 0)
    assert relations.map.target_at(over_first, ("widget", "m2", "m2.w2")) == ("panel", "m2", 0)  # in its own: there
    assert relations.can_drop(("widget", "m1", "m1.w1"), ("panel", "m2", 0))
    assert not relations.can_drop(("widget", "m1", "m1.w2"), ("panel", "m2", 0))  # Second filters its field already
    assert not relations.can_drop(("widget", "m1", "gone"), ("panel", "m2", 0))
    # Second arranged in the session first: the layout holds a list of its own for it, which a widget made joins last
    relations.drop(("widget", "m2", "m2.w1"), ("panel", "m2", 2))
    _flush()
    assert relations._band_rows("m2") == ["m2.w2", "m2.w1"]
    relations.drop(("widget", "m1", "m1.w1"), ("panel", "m2", 0))
    _flush()
    assert _rows_of(state, "m1") == ["m1.w2"] and relations._band_rows("m2") == ["m2.w2", "m2.w1", "m2.w3"]
    assert editor.edits_window() and board.editing and window.tab() == "relations"
    assert len(editor.history.undo_stack) == 2
    window.edit_actions["undo"].click()
    _flush()
    assert _rows_of(state, "m1") == ["m1.w1", "m1.w2"] and _rows_of(state, "m2") == ["m2.w1", "m2.w2"]
    editor.finish()


def test_a_widget_shown_in_another_panel_is_not_reordered_in_its_own(paged, monkeypatch):
    editor = paged.editor
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged)
    _edit(paged)
    assert editor.move_row("m1.w1", "module_m2", 0)  # First's widget shown in Second
    _flush()
    relations.refresh()
    rows = relations._band_rows("m1")
    assert "m1.w1" in rows and len(rows) == 2
    elsewhere = 0 if rows.index("m1.w1") else 2
    shown, steps = dict(editor.positions()), len(editor.history.undo_stack)
    # Reordered in its own panel, it would be arranged in Second, which shows it, and its band would not move
    assert not relations.can_drop(("widget", "m1", "m1.w1"), ("panel", "m1", elsewhere))
    relations.drop(("widget", "m1", "m1.w1"), ("panel", "m1", elsewhere))
    _flush()
    assert editor.positions() == shown and len(editor.history.undo_stack) == steps
    # Its neighbour, dropped after it, at the end of the band: First shows nothing there
    assert rows == ["m1.w2", "m1.w1"]
    assert not relations.can_drop(("widget", "m1", "m1.w2"), ("panel", "m1", 2))
    editor.finish()


def test_a_widget_dropped_in_its_own_panel_takes_its_new_place_a_step_of_the_session(paged, monkeypatch):
    editor, window = paged.editor, paged.window
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged)

    def order():
        return relations._band_rows("m2")
    assert order() == ["m2.w1", "m2.w2"]
    assert not relations.can_drop(("widget", "m2", "m2.w1"), ("panel", "m2", 0))  # where it is: nothing to do
    assert not relations.can_drop(("widget", "m2", "m2.w1"), ("panel", "m2", 1))
    assert relations.can_drop(("widget", "m2", "m2.w1"), ("panel", "m2", 2))
    paged.dock._filtering_in_progress = True  # a filter running: the layout cannot change, nothing is taken
    assert not relations.can_drop(("widget", "m2", "m2.w1"), ("panel", "m2", 2))
    assert not relations.can_drop(("field", "Zones", "depth"), ("panel", "m2", 0))
    paged.dock._filtering_in_progress = False
    relations.drop(("widget", "m2", "m2.w1"), ("panel", "m2", 2))
    _flush()
    assert order() == ["m2.w2", "m2.w1"] and editor.edits_window() and len(editor.history.undo_stack) == 1
    relations.drop(("widget", "m2", "m2.w1"), ("panel", "m2", 0))
    _flush()
    assert order() == ["m2.w1", "m2.w2"] and len(editor.history.undo_stack) == 2
    window.edit_actions["undo"].click()
    _flush()
    assert order() == ["m2.w2", "m2.w1"]
    editor.finish()


def test_a_widget_of_the_dock_reordered_on_the_map_is_a_step_of_the_session_of_its_panel(paged, monkeypatch):
    editor = paged.editor
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged, with_dock=True)
    rows = relations._band_rows("m3")
    assert len(rows) == 2 and relations.can_drop(("widget", "m3", rows[0]), ("panel", "m3", 2))
    relations.drop(("widget", "m3", rows[0]), ("panel", "m3", 2))
    _flush()
    assert relations._band_rows("m3") == rows[::-1]
    assert editor.editing_host == "module_m3" and relations.words.text() == DOCK_SAID
    relations._say("Third", "")
    monkeypatch.setattr(editor, "move_row", lambda *args: False)  # the layout refuses it: nothing said of the dock
    relations.drop(("widget", "m3", rows[0]), ("panel", "m3", 0))
    _flush()
    assert relations._band_rows("m3") == rows[::-1] and relations.words.text() != DOCK_SAID
    editor.finish()


def test_a_widget_of_the_dock_dropped_on_a_free_place_of_the_map_makes_a_panel_of_its_own(paged, monkeypatch):
    editor, ctrl, state = paged.editor, paged.ctrl, paged.state
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged, with_dock=True)
    # A widget of a panel of the window: its panel would be made in the dock, out of the session of the page, whose
    # Undo and Discard would no longer reach it
    assert not relations.can_drop(("widget", "m1", "m1.w1"), ("new", "", 0))
    rows = _rows_of(state, "m3")
    key = ("m3", rows[0])
    assert relations.can_drop(("widget", *key), ("new", "", 0))
    state.writable = False
    assert not relations.can_drop(("widget", *key), ("new", "", 0))
    state.writable = True
    asked = []
    create, save = ctrl.create, ctrl.save
    monkeypatch.setattr(ctrl, "create", lambda *args, **more: asked.append(more) or create(*args, **more))
    before = [module["id"] for module in ctrl.modules()]

    def refusing(modules, *args, **more):  # the project refuses the widget in the panel made
        if any(module["id"] not in before and module["rows"] for module in modules):
            raise model.ModuleError("Refused for the test")
        return save(modules, *args, **more)
    monkeypatch.setattr(ctrl, "save", refusing)  # the panel made has nothing to show: it goes, and why is said
    relations.drop(("widget", *key), ("new", "", 0))
    _flush()
    assert [module["id"] for module in ctrl.modules()] == before and _rows_of(state, "m3") == rows
    assert relations.words.text() == "Refused for the test"
    monkeypatch.setattr(ctrl, "save", save)
    side = next(module["place"] for module in ctrl.modules() if module["id"] == "m3")
    title = relations._title_of(key)
    relations.drop(("widget", *key), ("new", "", 0))
    _flush()
    made = [module for module in ctrl.modules() if module["id"] not in before]
    assert len(made) == 1 and made[0]["title"] == title and made[0]["place"] == side  # on the side of its panel
    # The icon of what it shows (its widget, which it is made without), as a panel made from the map of the agent
    icon_choice = importlib.import_module(PKG + ".core.modules.icon_choice")
    assert made[0]["icon"] == icon_choice.panel_icon(dict(title=title, rows=made[0]["rows"]), model.DEFAULT_ICON)
    assert made[0]["icon"] != model.DEFAULT_ICON and asked[-1]["subject_icon"]
    assert len(made[0]["rows"]) == 1 and _rows_of(state, "m3") == rows[1:]
    assert relations.map.focus() is not None and relations.map.focus().panel == made[0]["id"]


def test_the_tooltip_of_a_widget_promises_a_free_place_only_where_it_makes_a_panel(paged, monkeypatch):
    """23/12/2026 (point 13): the drop of a widget of a panel of the window on a free place is refused (``can_drop``),
    so its tooltip no longer says it; that of a widget of a panel of the dock does, and follows the same predicate."""
    monkeypatch.setattr(type(paged.editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged, with_dock=True)
    key = ("m3", _rows_of(paged.state, "m3")[0])
    assert relations.drops_free(*key) and not relations.drops_free("m1", "m1.w1")
    assert relations.can_drop(("widget", *key), ("new", "", 0))
    assert not relations.can_drop(("widget", "m1", "m1.w1"), ("new", "", 0))
    both = "Drag it to another panel, or to a free place of the map to make a panel of its own."
    inside = relations.map.node_buttons["m1", "m1.w1"].toolTip()
    assert inside.endswith("\nDrag it to another panel.") and "free place" not in inside
    outside = relations.map.node_buttons[key].toolTip()
    assert outside.endswith("\n" + both)
    # Drawn again as it was: the tooltips are kept; a panel that goes to the dock says it at the next drawing
    relations.refresh()
    _flush()
    assert relations.map.node_buttons["m1", "m1.w1"].toolTip() == inside
    assert relations.map.node_buttons[key].toolTip() == outside
    monkeypatch.setattr(relations, "in_window", lambda panel, row: panel == "m3")
    relations.refresh()
    _flush()
    assert "free place" in relations.map.node_buttons["m1", "m1.w1"].toolTip()
    assert "free place" not in relations.map.node_buttons[key].toolTip()


def test_a_field_dropped_on_a_panel_or_on_a_free_place_makes_the_widget_it_suits(drawn, monkeypatch):
    editor, ctrl, state = drawn.editor, drawn.ctrl, drawn.state
    _labels_in_second(ctrl)
    relations = _relations(drawn)
    assert relations.can_drop(("field", "Zones", "depth"), ("panel", "m2", 0))
    assert not relations.can_drop(("field", "Zones", "label"), ("panel", "m2", 0))  # Second filters it already
    assert not relations.can_drop(("field", "Zones", "gone"), ("panel", "m1", 0))
    relations.drop(("field", "Zones", "depth"), ("panel", "m2", 0))
    _flush()
    made = model.find_row(ctrl.modules(), "m2.w3")[1]
    assert (made["kind"], made["field"]) == ("range", "depth") and len(editor.history.undo_stack) == 1
    editor.finish()
    _flush()
    asked = []
    create = ctrl.create
    monkeypatch.setattr(ctrl, "create", lambda *args, **more: asked.append(more) or create(*args, **more))
    before = [module["id"] for module in ctrl.modules()]
    relations.drop(("field", "Zones", "label"), ("new", "", 0))
    _flush()
    new = [module for module in ctrl.modules() if module["id"] not in before]
    assert len(new) == 1 and new[0]["place"] == "top" and new[0]["title"].startswith("Zones")
    assert [(row["kind"], row["field"]) for row in new[0]["rows"]] == [("values", "label")]
    assert asked[-1]["subject_icon"]


def test_what_is_dragged_is_dropped_on_a_band_at_the_place_its_height_says_and_on_a_free_place_as_new(paged):
    relations = _relations(paged)
    plan = relations.map.plan
    pure = importlib.import_module(PKG + ".core.modules.relations_map")
    x, y, wide, tall = plan.bands["m2"]
    first = plan.nodes["m2", "m2.w1"]
    own = ("widget", "m2", "m2.w1")
    assert relations.map.target_at(QtCore.QPoint(x + 10, first[1] + 2), own) == ("panel", "m2", 0)
    assert relations.map.target_at(QtCore.QPoint(x + 10, y + tall - 3), own) == ("panel", "m2", 2)
    card = next(iter(plan.cards.values()))
    assert relations.map.target_at(QtCore.QPoint(card[0] + 4, card[1] + 4), own) is None
    assert relations.map.target_at(_free_place(pure, plan), own) == ("new", "", 0)
    # Just beside a panel or a layer, which it missed: no panel made for it
    assert relations.map.target_at(_free_place(pure, plan, near=True), own) is None
    data = QtCore.QMimeData()
    data.setData("application/x-filtermate-relations", QtCore.QByteArray(b"widget\nm1\nm1.w1"))
    assert relations.map.dragged_of(data) == ("widget", "m1", "m1.w1")
    data.setData("application/x-filtermate-relations", QtCore.QByteArray(b"else\nm1"))
    assert relations.map.dragged_of(data) is None and relations.map.dragged_of(QtCore.QMimeData()) is None


def test_a_drag_over_the_map_asks_each_place_once_and_is_dropped_where_it_is_shown(paged, monkeypatch):
    editor, state = paged.editor, paged.state
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged)
    drawn = relations.map
    x, _y, _wide, _tall = drawn.plan.bands["m2"]
    first = drawn.plan.nodes["m2", "m2.w1"]
    point = QtCore.QPoint(x + 10, first[1] + 2)
    dragged = ("widget", "m1", "m1.w1")
    asked = []
    can_drop = drawn.can_drop
    drawn.can_drop = lambda what, where: asked.append(where) or can_drop(what, where)
    # Not dragged from this map (another map, another application): not taken
    assert not _dnd("enter", drawn, point, dragged).isAccepted() and not asked
    drawn.dragging = True  # as ``drag`` sets it while its drag goes on
    assert _dnd("enter", drawn, point, dragged).isAccepted()
    assert _dnd("move", drawn, point, dragged).isAccepted()
    assert _dnd("move", drawn, point + QtCore.QPoint(3, 0), dragged).isAccepted()
    assert asked == [("panel", "m2", 0)]  # asked once for that place
    assert drawn._drop == (("panel", "m2", 0), True)
    drawn.grab()  # drawn: the panel framed, no line among its widgets
    _dnd("leave", drawn, point, dragged)
    assert drawn._drop is None
    _dnd("enter", drawn, point, dragged)
    assert asked == [("panel", "m2", 0)] * 2  # asked again once back: the panels may have changed meanwhile
    view = importlib.import_module(PKG + ".ui.layout.relations_view")
    monkeypatch.setattr(view, "VERDICT_S", -1.0)  # what it said, past: asked again at the next move
    _dnd("move", drawn, point, dragged)
    assert asked == [("panel", "m2", 0)] * 3
    drawn.can_drop = lambda what, where: 1 / 0  # broken: a drag goes on, taken nowhere
    assert not _dnd("move", drawn, point, dragged).isAccepted()
    drawn.can_drop, drawn._verdicts = can_drop, {}
    event = _dnd("drop", drawn, point, dragged)
    assert event.isAccepted() and not drawn.dragging  # over: what it makes is drawn at once
    _flush()
    assert _rows_of(state, "m1") == ["m1.w2"] and relations._band_rows("m2")[-1] == "m2.w3"
    editor.finish()


def test_what_is_dragged_near_an_edge_of_the_map_in_view_scrolls_it(paged):
    relations = _relations(paged)
    drawn, area = relations.map, relations.area
    area.setMaximumHeight(max(80, drawn.plan.size[1] // 2))  # the map taller than what is in view of it
    _flush()
    bar = area.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == 0
    view = importlib.import_module(PKG + ".ui.layout.relations_view")
    seen = area.viewport()
    dragged = ("widget", "m1", "m1.w1")
    drawn.dragging = True
    middle = drawn.mapFrom(seen, QtCore.QPoint(seen.width() // 2, seen.height() // 2))
    assert _dnd("enter", drawn, middle, dragged).isAccepted()  # its moves come to the map from now on
    _dnd("move", drawn, drawn.mapFrom(seen, QtCore.QPoint(seen.width() // 2, seen.height() - 5)), dragged)
    assert drawn._scrolling.isActive() and drawn._scroll_by == (0, view.SCROLL_STEP)
    under = []
    target_at = drawn.target_at
    drawn.target_at = lambda point, what=None: under.append(point) or target_at(point, what)
    drawn._scroll_on()
    assert bar.value() == view.SCROLL_STEP
    assert len(under) == 1  # the place shown read again under the pointer that did not move: the map moved under it
    drawn.target_at = target_at
    _dnd("move", drawn, drawn.mapFrom(seen, QtCore.QPoint(seen.width() // 2, seen.height() // 2)), dragged)
    assert not drawn._scrolling.isActive()
    _dnd("move", drawn, drawn.mapFrom(seen, QtCore.QPoint(seen.width() // 2, 3)), dragged)
    assert drawn._scroll_by == (0, -view.SCROLL_STEP) and drawn._scrolling.isActive()
    _dnd("leave", drawn, QtCore.QPoint(0, 0), dragged)
    assert not drawn._scrolling.isActive()
    drawn.dragging = False
    area.setMaximumHeight(16777215)


def test_the_map_is_not_drawn_again_while_something_is_dragged_and_is_read_once_it_is_dropped(paged):
    relations = _relations(paged)
    read = []
    source = relations.source
    relations.source = lambda: read.append(1) or source()
    relations.map.dragging = True
    relations.refresh()
    assert not read and relations._behind
    relations.map.dragging = False
    relations.map.drag_ended.emit()
    assert not read  # once what was dropped is made: queued after it
    _flush()
    assert read == [1] and not relations._behind


# --- review of the follow-ups of lot 6 (#153): what the map says and keeps in view -------------------------------


def test_a_rename_refused_then_taken_says_no_old_refusal_under_the_map_nor_in_the_panel(paged, monkeypatch):
    ctrl, state = paged.ctrl, paged.state
    relations = _relations(paged)
    real, tries = ctrl.rename, []

    def once_refused(module_id, title):
        tries.append(title)
        if len(tries) == 1:
            raise model.ModuleError("Refused once")
        return real(module_id, title)
    monkeypatch.setattr(ctrl, "rename", once_refused)
    _menu_entries(relations.panel_menu("m1"))["action_relations_panel_rename"].trigger()
    _flush()
    form = ctrl._menus[-1]
    form.findChild(QtWidgets.QLineEdit).setText("Areas")
    confirm = form.findChild(QtWidgets.QPushButton, "pushButton_module_confirm")
    confirm.click()
    _flush()
    assert ctrl.tab("m1").status() == ("Refused once", True) and form.isVisible()  # the form stays, to try again
    confirm.click()
    _flush()
    assert next(module for module in state.data if module["id"] == "m1")["title"] == "Areas"
    assert ctrl.tab("m1").status() != ("Refused once", True)  # answered: no longer said in the panel
    assert relations.words.text() != "Refused once"  # nor under the map


def test_the_same_refusal_of_opens_with_said_again_is_said_again_under_the_map(paged, monkeypatch):
    ctrl = paged.ctrl
    relations = _relations(paged)

    def refused(module_id, _run, *_era):
        ctrl.tab(module_id).set_status("Refused for the test", error=True)
    monkeypatch.setattr(ctrl, "_ask_mate", refused)
    _menu_entries(relations.panel_menu("m1"))["action_panel_mate_m2"].trigger()
    _flush()
    assert relations.words.text() == "Refused for the test"
    relations.map.click(("m1", "m1.w1"))
    assert relations.words.text() != "Refused for the test"
    _menu_entries(relations.panel_menu("m1"))["action_panel_mate_m2"].trigger()  # the same refusal, again
    _flush()
    assert relations.words.text() == "Refused for the test"


def test_opens_with_of_a_menu_of_the_relations_left_open_while_another_project_is_read_does_nothing(paged):
    ctrl = paged.ctrl
    relations = _relations(paged)
    found = _menu_entries(relations.panel_menu("m1"))
    ctrl._generation += 1  # another project read meanwhile, whose panels may bear the same ids
    found["action_panel_mate_m2"].trigger()
    _flush()
    assert not model.duos(ctrl.modules())


def test_a_widget_moved_from_its_menu_leaves_the_view_as_it_was(paged, monkeypatch):
    editor = paged.editor
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged)
    assert relations.map.focus() is None  # the whole map: it stays whole
    _menu_entries(relations.widget_menu("m1", "m1.w1"))["action_relations_widget_move_m2"].trigger()
    _flush()
    assert relations.map.focus() is None
    paged.window.edit_actions["undo"].click()
    _flush()
    relations.refresh()
    relations.map.click(("m1", "m1.w2"))  # another widget in view: it stays in view
    _menu_entries(relations.widget_menu("m1", "m1.w1"))["action_relations_widget_move_m2"].trigger()
    _flush()
    focus = relations.map.focus()
    assert focus is not None and (focus.panel, focus.row) == ("m1", "m1.w2")


def test_a_move_refused_at_the_last_moment_is_said_under_the_map_too(paged, monkeypatch):
    ctrl, editor, state = paged.ctrl, paged.editor, paged.state
    monkeypatch.setattr(type(editor), "_numeric", staticmethod(lambda row: None))
    relations = _relations(paged)

    def refused(_generation, _source, target, _row_id, _index):  # as ModulesController.move_row says a refusal
        target.set_status("Not taken for the test", error=True)
    monkeypatch.setattr(ctrl, "move_row", refused)
    _menu_entries(relations.widget_menu("m1", "m1.w1"))["action_relations_widget_move_m2"].trigger()
    _flush()
    assert _rows_of(state, "m1") == ["m1.w1", "m1.w2"]
    assert relations.words.text() == "Not taken for the test"


def test_words_said_without_a_title_are_under_the_title_of_the_map(paged):
    relations = _relations(paged)
    relations._say("", "Said without a title")
    assert relations.words.text() == "Said without a title" and relations.title.text()

