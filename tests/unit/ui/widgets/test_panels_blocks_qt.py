"""The panels window in blocks: a duo is one block under one title, the panel above, its band, the panel below; the
blocks in the order of the tabs of the dock, as wide as what they show asks, moved and sized by the user."""
import importlib
import sys
import types

import pytest

from .test_module_tab_qt import PKG, QtCore, QtGui, QtWidgets, real_qt  # noqa: F401 - fixture

pytestmark = pytest.mark.unit
# Two duos (places + roads, trees + parks) and a panel alone, each stack in the order of its rail.
STACKS = {"module_m1": "top", "module_m2": "bottom", "module_m3": "top", "module_m4": "bottom", "module_m5": "top"}
TITLES = {"module_m1": "Places", "module_m2": "Roads", "module_m3": "Trees", "module_m4": "Parks",
          "module_m5": "Notes"}
MATES = {"module_m1": "module_m2", "module_m2": "module_m1", "module_m3": "module_m4", "module_m4": "module_m3"}


def _flush():
    app = QtWidgets.QApplication.instance()
    for _round in range(3):
        app.processEvents()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


class _Rail:
    def __init__(self, keys):
        self.keys = list(keys)

    def sections(self):
        return list(self.keys)


class FakeCriteria:
    """What the band of the dock reads (PanelCriteria), as the window asks it: what the layers of each panel keep
    (``kept``), said of the panels asked alone (``only``, a block), or of every one, those asked first (the dock)."""

    def __init__(self, words):
        self.words = words
        self.found = {}
        self.kept = {}
        self.asked = []
        self.held = {}  # {the panels of a block: the layers that hold a filter}; ["L"] when not said
        # {the panels of a block: {layer id: (its name, the other blocks that filter it, whether the block does too)}}
        self.shares = {}
        self.own = {}  # {the panels of a block: whether it filtered one of its layers itself}; guessed when not said
        self.busy = False

    def every(self):
        return self.found

    def figures(self, keys, only=False):
        self.asked.append(("figures", tuple(keys), only))
        told = [self.kept[key] for key in (keys if only else dict.fromkeys((*keys, *self.kept))) if key in self.kept]
        return told[0] if told else self.words.Said()

    def is_busy(self):
        return self.busy

    def title(self, key):
        return TITLES.get(key, key)

    def unfilter(self, keys, only=False):
        self.asked.append(("unfilter", tuple(keys), only))

    def unfilter_layer(self, keys, layer_id, only=False):
        self.asked.append(("unfilter_layer", tuple(keys), layer_id, only))

    def shared(self, keys, layer_id=None):
        self.asked.append(("shared", tuple(keys), layer_id))
        shared = importlib.import_module(PKG + ".ui.controllers.panel_criteria").Shared
        shares = self.shares.get(tuple(keys), {})
        layers = [key for key in self.held.get(tuple(keys), ["L", *shares]) if layer_id in (None, key)]
        found = [shared(key, name, tuple((name, name) for name in others), mine)
                 for key, (name, others, mine) in shares.items() if key in layers]
        own = self.own.get(tuple(keys), any(one.mine for one in found) or any(key not in shares for key in layers))
        return layers, found, own

    def take(self, keys, layer_ids, kept=()):
        self.asked.append(("take", tuple(keys), tuple(layer_ids), tuple(kept)))

    def drop(self, key, row_id):
        self.asked.append(("drop", key, row_id))

    def clear(self, key, among=None):
        self.asked.append(("clear", key, None if among is None else tuple(among)))


@pytest.fixture
def words():
    return importlib.import_module(PKG + ".core.modules.band_words")


@pytest.fixture
def blocked(words):
    registry = sys.modules[PKG + ".ui.layout.section_registry"]
    for key, stack in STACKS.items():
        registry.REGISTRY.add(registry.Section(key, TITLES[key], "filter_multi.png", stack, custom=True))
    window_module = importlib.import_module(PKG + ".ui.layout.panels_window")
    criteria = FakeCriteria(words)
    sections = types.SimpleNamespace(top_rail=_Rail(["module_m1", "module_m3", "module_m5"]),
                                     bottom_rail=_Rail(["module_m2", "module_m4"]), _mates=dict(MATES))
    # The bands of the window are said by the dock, its controller and its view, as its own: those code paths here
    duo_view = importlib.import_module(PKG + ".ui.layout.duo_view").DuoView
    controller = importlib.import_module(PKG + ".ui.controllers.modules_controller").ModulesController
    view = types.SimpleNamespace(criteria=criteria)
    for name in ("_criteria", "say_bands"):
        setattr(view, name, getattr(duo_view, name).__get__(view))
    modules = types.SimpleNamespace(_view=view, _closed=False, _loading=False, _read_once=None, read=[])
    modules.modules = lambda: modules.read.append("project") or []
    modules.say_window_bands = controller.say_window_bands.__get__(modules)
    dock = types.SimpleNamespace(_fm_sections=sections, _fm_modules=modules)
    window = window_module.PanelsWindow(None, dock)
    modules._dock = types.SimpleNamespace(_fm_panels=types.SimpleNamespace(_panels_window=window))
    pages = {key: QtWidgets.QWidget() for key in STACKS}
    yield types.SimpleNamespace(window=window, pages=pages, criteria=criteria, sections=sections, module=window_module)
    for key in list(window.members):
        window.take(key)
    window.hide()
    window.deleteLater()
    for page in pages.values():
        if page.parent() is None:
            page.deleteLater()
    _flush()
    for key in STACKS:
        registry.REGISTRY.remove(key)


def _fill(blocked, keys=("module_m4", "module_m2", "module_m5", "module_m1", "module_m3"), width=1500):
    for key in keys:  # in any order: the blocks follow the tabs of the dock
        blocked.window.add(key, blocked.pages[key])
    blocked.window.resize(width, 700)
    blocked.window.show()
    _flush()
    return blocked.window


def _said(window):
    """Its bands said, as they are once its events are done: ``say_bands`` says them after all that comes together."""
    window.say_bands()
    _flush()


def _key(widget, key, modifiers):
    for kind in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
        QtWidgets.QApplication.sendEvent(widget, QtGui.QKeyEvent(kind, key, modifiers))


def _mouse(widget, kind, place, buttons, button):
    place = QtCore.QPoint(place)
    QtWidgets.QApplication.sendEvent(widget, QtGui.QMouseEvent(
        kind, QtCore.QPointF(place), QtCore.QPointF(widget.mapToGlobal(place)), button, buttons,
        QtCore.Qt.KeyboardModifier.NoModifier))


LEFT, NONE = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton


# --- a duo, one block ---------------------------------------------------------------------------------------------

def test_a_duo_is_one_block_under_one_title_in_the_order_of_the_tabs(blocked, words):
    window = _fill(blocked)
    assert window.block_names() == ["module_m1", "module_m3", "module_m5"]
    block = window.block_of("module_m2")
    assert block is window.block_of("module_m1") and block.keys() == ["module_m1", "module_m2"]
    assert block.title.full() == "Places" and block.title.toolTip() == "Places + Roads"  # the name once
    upper, lower = window.column("module_m1"), window.column("module_m2")
    # Above, what is chosen; the band of the duo; below, what filters, named
    assert [block.halves.itemAt(index).widget() for index in range(block.halves.count())] == [
        upper, block.band_slot, lower]
    assert upper.header.isVisible() and upper.title.full() == "Top · what you choose"
    assert lower.title.full() == "Bottom · what filters · Roads" and lower.title.toolTip() == "Roads"
    assert block.band.isHidden() and block.band_slot.isHidden()  # nothing to say: its halves one under the other
    assert upper.geometry().bottom() < lower.y() <= upper.geometry().bottom() + 2
    blocked.criteria.found = {"module_m2": [types.SimpleNamespace(row_id="m2.w1", text="Type = road")]}
    _said(window)  # a choice: the band between them
    assert block.band.isVisible() and upper.y() < block.band.mapTo(block, QtCore.QPoint(0, 0)).y() < lower.y()
    alone = window.block_of("module_m5")
    assert alone.keys() == ["module_m5"] and window.column("module_m5").header.isHidden()
    assert alone.title.full() == "Notes"
    # one place for the tools of a block (the pencil that edits its panels), before its menu
    assert block.tools.count() == 0 and block.header.layout().indexOf(block.menu_button) > 0


def test_a_half_that_leaves_leaves_the_other_alone_and_a_duo_undone_parts_the_blocks(blocked):
    window = _fill(blocked)
    window.take("module_m1")
    assert window.block_names() == ["module_m3", "module_m5", "module_m2"]  # a panel below alone after the duos
    assert window.column("module_m2").header.isHidden() and window.block_of("module_m2").title.full() == "Roads"
    blocked.sections._mates = {}  # the duo of trees and parks undone in the dock
    _said(window)
    assert window.block_names() == ["module_m3", "module_m5", "module_m2", "module_m4"]
    blocked.sections._mates = dict(MATES)
    window.add("module_m1", blocked.pages["module_m1"])
    _said(window)
    assert window.block_names() == ["module_m1", "module_m3", "module_m5"]


def test_the_button_of_a_block_brings_both_halves_back_to_the_dock(blocked):
    window = _fill(blocked)
    back = []
    window.back_asked.connect(back.append)
    window.block_of("module_m3").back.click()
    assert back == [["module_m3", "module_m4"]]  # together: one step of the layout


# --- its width, its place -------------------------------------------------------------------------------------------

def test_a_block_is_as_wide_as_what_it_shows_asks_and_the_window_is_filled(blocked):
    blocked.pages["module_m4"]._rows = {"w1": {"kind": "chart"}, "w2": {"kind": "summary"}}
    window = _fill(blocked)
    sizes = dict(zip(window.block_names(), (window.block_of(key).width() for key in ("module_m1", "module_m3",
                                                                                     "module_m5"))))
    assert sizes["module_m3"] > sizes["module_m1"]  # a chart asks more than a list to choose in
    handles = 2 * window.splitter.handleWidth()
    assert sum(sizes.values()) + handles == window.columns_scroll.viewport().width()
    keys = ("module_m1", "module_m3", "module_m5")
    window.resize(800, 700)  # narrower than they ask: they give way, each in proportion, the window still filled
    _flush()
    narrow = [window.block_of(key).width() for key in keys]
    assert sum(narrow) + handles == window.columns_scroll.viewport().width() and narrow[1] > narrow[0]
    for key in keys:  # what they need held: narrower still, they scroll across, none cut
        window.block_of(key).setMinimumWidth(300)
    window.fit_soon()  # as a panel that needs another width says it (``_Column.eventFilter``)
    _flush()
    assert window.splitter.width() > window.columns_scroll.viewport().width()
    assert all(window.block_of(key).width() >= 300 for key in keys)


def test_a_block_moves_and_widens_from_its_menu_and_its_keys(blocked):
    window = _fill(blocked)
    said = []
    window.adjusted.connect(lambda: said.append(dict(window.adjustments)))
    block = window.block_of("module_m1")
    menu = window.menu_of(block)
    actions = {action.objectName(): action for action in menu.actions()}
    assert not actions["action_panels_window_move_left"].isEnabled()  # the first: nothing at its left
    assert actions["action_panels_window_move_right"].text() == "Move right"
    assert actions["action_panels_window_move_right"].shortcut().toString() == "Alt+Right"
    actions["action_panels_window_move_right"].trigger()
    assert window.block_names() == ["module_m3", "module_m1", "module_m5"]
    assert window.adjustments["blocks"] == ["module_m3", "module_m1", "module_m5"] and len(said) == 1
    # With the focus on its title, the keys
    block.header.setFocus()
    alt = QtCore.Qt.KeyboardModifier.AltModifier
    _key(block.header, QtCore.Qt.Key.Key_Right, alt)
    assert window.block_names() == ["module_m3", "module_m5", "module_m1"]
    width = block.width()
    _key(block.header, QtCore.Qt.Key.Key_Right, alt | QtCore.Qt.KeyboardModifier.ShiftModifier)
    _flush()
    assert window.adjustments["widths"]["module_m1"] == width + 40 and abs(block.width() - (width + 40)) <= 1
    block.width = lambda: width + 36  # a few pixels less shown than given (a style sheet, under Qt 6)
    window.widen_block(block, 40)
    del block.width
    assert window.adjustments["widths"]["module_m1"] == width + 80  # from the width given: the steps never drift
    automatic = next(action for action in window.menu_of(block).actions()
                     if action.objectName() == "action_panels_window_automatic_width")
    assert automatic.isEnabled()
    automatic.trigger()
    assert "widths" not in window.adjustments


def test_a_frame_of_the_splitter_takes_nothing_from_the_widths_given(blocked):
    """A style may give the splitter of the blocks a frame (6 px each side in QGIS 4.4): a block keeps the width the
    user gave it all the same, and the blocks still fill the window."""
    window = _fill(blocked)
    window.splitter.setFrameShape(QtWidgets.QFrame.Shape.Box)
    window.splitter.setLineWidth(6)
    block = window.block_of("module_m3")
    window.widen_block(block, 40)
    _flush()
    window.fit_soon()
    _flush()
    splitter = window.splitter
    assert splitter.width() - splitter.contentsRect().width() == 12
    assert block.width() == window.adjustments["widths"]["module_m3"]
    assert splitter.width() == window.columns_scroll.viewport().width()


def test_a_block_dragged_by_its_title_lands_where_the_line_shows_and_escape_cancels(blocked):
    window = _fill(blocked)
    block, last = window.block_of("module_m1"), window.block_of("module_m5")
    head = block.header
    start = QtCore.QPoint(20, head.height() // 2)
    _mouse(head, QtCore.QEvent.Type.MouseButtonPress, start, LEFT, LEFT)
    beyond = head.mapFrom(window.splitter, QtCore.QPoint(last.geometry().center().x() + 10, 5))
    _mouse(head, QtCore.QEvent.Type.MouseMove, QtCore.QPoint(start.x() + 30, start.y()), LEFT, NONE)
    _mouse(head, QtCore.QEvent.Type.MouseMove, beyond, LEFT, NONE)
    assert window.moving is block and block.property("fm_moving") is True
    line = window._drop_line
    assert line is not None and line.isVisible()
    assert line.geometry().left() > window.splitter.mapTo(window.columns_scroll.viewport(),
                                                          last.geometry().topLeft()).x()  # after the last one
    assert window.adjustments == {}  # nothing kept before it is let go
    _mouse(head, QtCore.QEvent.Type.MouseButtonRelease, beyond, NONE, LEFT)
    _flush()
    assert window.moving is None and window._drop_line is None and not block.property("fm_moving")
    assert window.block_names() == ["module_m3", "module_m5", "module_m1"]
    # Again, and Escape: where it was, nothing more kept
    _mouse(head, QtCore.QEvent.Type.MouseButtonPress, start, LEFT, LEFT)
    _mouse(head, QtCore.QEvent.Type.MouseMove, QtCore.QPoint(start.x() - 200, start.y()), LEFT, NONE)
    window._escape.activated.emit()
    _mouse(head, QtCore.QEvent.Type.MouseButtonRelease, QtCore.QPoint(start.x() - 200, start.y()), NONE, LEFT)
    assert window.moving is None and window.block_names() == ["module_m3", "module_m5", "module_m1"]


def test_a_block_dragged_by_its_title_or_moved_by_its_keys_crosses_the_map(blocked):
    """The map in the middle of the blocks (chosen by Simon on 20/12/2026): a block dropped beyond its middle, or moved
    beside it, stands on its other side from then on."""
    from .test_panels_window_qt import fake_map
    window = _fill(blocked)
    fake_map(window)
    window.set_map_shown(True)
    _flush()
    window_map, splitter = window.window_map, window.splitter

    def row():
        return [("map" if widget is window_map else widget.name)
                for widget in map(splitter.widget, range(splitter.count())) if not widget.isHidden()]
    assert row() == ["module_m1", "module_m3", "map", "module_m5"]  # the duos at its left, the panel alone at its right
    block = window.block_of("module_m1")
    head = block.header
    start = QtCore.QPoint(20, head.height() // 2)
    beyond = head.mapFrom(splitter, QtCore.QPoint(window_map.geometry().center().x() + 10, 5))
    _mouse(head, QtCore.QEvent.Type.MouseButtonPress, start, LEFT, LEFT)
    _mouse(head, QtCore.QEvent.Type.MouseMove, QtCore.QPoint(start.x() + 30, start.y()), LEFT, NONE)
    _mouse(head, QtCore.QEvent.Type.MouseMove, beyond, LEFT, NONE)
    line = window._drop_line
    assert line is not None and line.isVisible()
    viewport = window.columns_scroll.viewport()
    assert line.geometry().left() > splitter.mapTo(viewport, window_map.geometry().topLeft()).x()  # beyond the map
    _mouse(head, QtCore.QEvent.Type.MouseButtonRelease, beyond, NONE, LEFT)
    _flush()
    assert row() == ["module_m3", "map", "module_m1", "module_m5"]
    assert window.adjustments["blocks"] == ["module_m3", "map", "module_m1", "module_m5"]
    block.header.setFocus()
    _key(block.header, QtCore.Qt.Key.Key_Left, QtCore.Qt.KeyboardModifier.AltModifier)
    _flush()
    assert row() == ["module_m3", "module_m1", "map", "module_m5"]  # back across it
    window.set_map_shown(False)
    _flush()
    assert row() == ["module_m3", "module_m1", "module_m5"]  # hidden: the blocks join, the map keeps its place
    assert window.adjustments["blocks"] == ["module_m3", "module_m1", "map", "module_m5"]


def test_a_block_moved_ends_with_its_button_and_where_it_was_once_the_window_is_left_or_hidden(blocked):
    window = _fill(blocked)
    block = window.block_of("module_m1")
    head = block.header
    start = QtCore.QPoint(20, head.height() // 2)
    far = QtCore.QPoint(start.x() + 600, start.y())
    press, move, release = (QtCore.QEvent.Type.MouseButtonPress, QtCore.QEvent.Type.MouseMove,
                            QtCore.QEvent.Type.MouseButtonRelease)

    def drag():
        _mouse(head, press, start, LEFT, LEFT)
        _mouse(head, move, QtCore.QPoint(start.x() + 30, start.y()), LEFT, NONE)
        _mouse(head, move, far, LEFT, NONE)
        assert window.moving is block
    drag()
    _mouse(head, release, far, LEFT, QtCore.Qt.MouseButton.RightButton)  # another button let go: still moving
    assert window.moving is block and window._drop_line is not None
    other = QtWidgets.QWidget()  # Alt+Tab: its button will be let go elsewhere
    other.show()
    other.activateWindow()
    _flush()
    if window.moving is block:  # a platform with no activation (offscreen): as Qt says it there
        QtWidgets.QApplication.sendEvent(window, QtCore.QEvent(QtCore.QEvent.Type.ActivationChange))
    assert window.moving is None and window._drop_line is None and not block.property("fm_moving")
    _mouse(head, release, far, NONE, LEFT)
    assert window.block_names() == ["module_m1", "module_m3", "module_m5"] and window.adjustments == {}
    other.close()
    other.deleteLater()
    window.activateWindow()
    _flush()
    drag()
    window.hide()  # closed, minimised: where it was
    assert window.moving is None and window.block_names() == ["module_m1", "module_m3", "module_m5"]
    window.show()


def test_the_menu_of_a_block_gone_meanwhile_does_nothing(blocked):
    window = _fill(blocked)
    actions = {action.objectName(): action for action in window.menu_of(window.block_of("module_m1")).actions()}
    for key in ("module_m1", "module_m2"):  # its duo leaves the window while its menu is open
        blocked.pages[key] = window.take(key)
    _flush()
    for name in ("move_right", "wider", "back"):
        actions["action_panels_window_" + name].trigger()
    assert window.block_names() == ["module_m3", "module_m5"] and window.adjustments == {}


def test_the_half_above_is_as_high_as_its_panel_needs_not_as_what_its_lists_were_offered(blocked):
    page = blocked.pages["module_m1"]
    QtWidgets.QVBoxLayout(page).addWidget(QtWidgets.QWidget())
    page.layout().itemAt(0).widget().setMinimumHeight(500)  # its list, given the whole height alone in its block
    page.natural_height = lambda: 150  # ModuleTab: what it needs, nothing offered to its lists
    window = _fill(blocked)
    upper = window.block_of("module_m1").upper
    assert upper.maximumHeight() == max(upper.minimumSizeHint().height(), 150 + upper.header.sizeHint().height() + 2)
    assert upper.maximumHeight() < 500


def test_the_handle_between_two_blocks_keeps_their_widths_and_reset_puts_back_the_automatic_layout(blocked):
    window = _fill(blocked)
    said = []
    window.adjusted.connect(lambda: said.append(True))
    first = window.block_of("module_m1")
    window.splitter.moveSplitter(first.width(), 1)  # clicked, not dragged: nothing set
    assert "widths" not in window.adjustments and not said
    window.splitter.moveSplitter(first.width() + 120, 1)  # the user drags the handle between the first two
    _flush()
    widths, second = window.adjustments["widths"], window.block_of("module_m3")
    shown = [first.width(), second.width()]
    # The two blocks the handle moved, as the user left them; not the third, whose width the room gives it
    assert set(widths) == {"module_m1", "module_m3"} and said and [widths["module_m1"], widths["module_m3"]] == shown
    window.fit_soon()  # given again (a title cut again, the page laid out again): the handle stays where let go
    _flush()
    assert [first.width(), second.width()] == shown
    window.resize(1700, 700)
    _flush()
    assert [first.width(), second.width()] == shown  # kept: the automatic one takes what the window gains
    window.set_adjustments(dict(window.adjustments, blocks=["module_m5"]), by_user=True)
    assert window.block_names()[0] == "module_m5"
    reset = next(action for action in window.menu_of(first).actions()
                 if action.objectName() == "action_panels_window_reset_layout")
    assert reset.isEnabled() and reset.text() == "Reset the layout of the window"
    reset.trigger()
    _flush()
    assert window.adjustments == {} and window.block_names() == ["module_m1", "module_m3", "module_m5"]


def test_a_width_set_on_a_wide_window_gives_way_in_a_narrow_one_and_comes_back(blocked):
    """Review of 19/12/2026: a handle dragged by a pixel in a window of 1800 px kept the widths the room gave both
    blocks, and held them 1566 px wide in a window of 1000. The widths the handle gave are kept, and give way, down
    to what each block needs, when the window is narrower than the blocks ask."""
    window = _fill(blocked, width=1800)
    first = window.block_of("module_m1")
    window.splitter.moveSplitter(first.width() + 1, 1)
    _flush()
    set_width = window.adjustments["widths"]["module_m1"]
    assert set(window.adjustments["widths"]) == {"module_m1", "module_m3"}
    for key in ("module_m3", "module_m5"):  # what the others need: the room left is short of the width set
        window.block_of(key).setMinimumWidth(300)
    window.resize(1000, 700)
    _flush()
    room = window.columns_scroll.viewport().width()
    assert window.splitter.width() == room  # filled, no scrolling
    assert window.block_of("module_m1").minimumSizeHint().width() <= first.width() < set_width
    window.resize(1800, 700)
    _flush()
    assert first.width() == set_width  # wide again: the width set


def test_what_the_user_set_of_the_blocks_is_read_with_the_layout(blocked):
    window = _fill(blocked)
    window.set_adjustments({"blocks": ["module_m5", "module_m3"], "widths": {"module_m3": 700}})
    _flush()
    assert window.block_names() == ["module_m5", "module_m3", "module_m1"]
    assert window.block_of("module_m3").width() == 700


# --- the band of each block ----------------------------------------------------------------------------------------

def test_the_band_of_each_block_says_its_duo_grey_at_rest_yellow_chosen_blue_filtered(blocked, words):
    window = _fill(blocked)
    criteria = blocked.criteria
    _said(window)
    bands = {key: window.block_of(key).band for key in ("module_m1", "module_m3", "module_m5")}
    # At rest it says nothing, and is not shown: as that of the dock (23/12/2026; it was always there before)
    assert all(band.isHidden() and band.state == words.REST for band in bands.values())
    assert all(window.block_of(key).band_slot.isHidden() and window.block_of(key).by.isHidden() for key in bands)
    assert ("figures", ("module_m1", "module_m2"), True) in criteria.asked  # what the duo keeps, of its panels alone
    criteria.found = {"module_m2": [types.SimpleNamespace(row_id="m2.w1", text="Type = road")]}
    criteria.kept = {"module_m2": words.Said(words.CHOSEN, (words.Counted("L", "roads", "3", "10"),), waiting=True)}
    _said(window)
    assert bands["module_m1"].state == words.CHOSEN and bands["module_m1"].isVisible()
    assert bands["module_m3"].isHidden() and bands["module_m5"].isHidden()  # its block alone
    assert bands["module_m1"].criteria()[0] == ("module_m2", "m2.w1", "Type = road")
    criteria.kept = {"module_m4": words.Said(words.KEPT, (words.Counted("P", "parks", "3", "10"),), filtered=True)}
    _said(window)
    assert bands["module_m3"].state == words.KEPT and bands["module_m3"].filtered and bands["module_m3"].isVisible()
    block = window.block_of("module_m1")
    least = block.minimumSizeHint().width()
    criteria.found = {"module_m2": [types.SimpleNamespace(row_id="m2.w{}".format(index), text="Type = road " * 3)
                                    for index in range(12)]}
    _said(window)
    assert block.minimumSizeHint().width() == least  # its chips fit the block: they never hold it wider
    bands["module_m3"]._on_link()  # its link says « Unfilter »: the layers of its duo
    assert ("take", ("module_m3", "module_m4"), ("L",), ()) in criteria.asked
    bands["module_m1"].dropped.emit("module_m2", "m2.w1")
    bands["module_m5"].cleared.emit()
    assert ("drop", "module_m2", "m2.w1") in criteria.asked
    assert ("clear", "module_m5", ("module_m5",)) in criteria.asked


def test_a_block_other_blocks_filtered_shows_no_band_they_are_named_beside_its_title_the_banner_says_it_once(
        blocked, words):
    """23/12/2026: the panels that only read said each, in a band of their own, « 12 of 48 places kept by « Filters,
    Mixed » »."""
    window = _fill(blocked)
    criteria = blocked.criteria
    theirs = words.told(words.KEPT, [words.Counted("L", "places", "12", "48", by=("Roads", "Notes"), held=True)],
                        filtered=True, theirs=True)
    criteria.kept = {"module_m4": theirs, "module_m5": theirs,
                     "module_m2": words.told(words.KEPT, [words.Counted("L", "places", "12", "48", by=("Notes",),
                                                                         held=True, also=True)], filtered=True)}
    _said(window)
    own, read, other = (window.block_of(key) for key in ("module_m1", "module_m3", "module_m5"))
    assert own.band.isVisible() and own.by.isHidden() and own.kept == ""  # a filter of its own: its band, blue
    for block in (read, other):
        assert block.band.isHidden() and block.band_slot.isHidden() and not block.band_shown
        assert block.by.isVisible() and block.by.full() == "filtered by « Roads, Notes »"
        assert block.kept == "12 of 48 places kept by « Roads, Notes »"
        # its tooltip: what the layers keep, then what its « × » does
        assert block.by.toolTip().split("\n") == [block.kept, "× Remove the filter of the layers of the panels"]
        assert block.by.accessibleName() == block.by.full()
        assert block.by.geometry().left() >= block.title.geometry().left()  # beside its title, on its line
        assert block.by.width() <= max(block.by.LEAST, block.header.width() // 2)  # its title keeps half of it
    assert window.kept_notes == ["12 of 48 places kept by « Roads, Notes »"]  # once, for the two of them
    notes = [(note.property("fm_note"), note.text()) for note in window.notes.findChildren(
        QtWidgets.QLabel, "label_panels_window_note")]
    assert notes.count(("kept", "12 of 48 places kept by « Roads, Notes »")) == 1
    read.by.grab()  # drawn without a fault
    # Its « × » is the « Unfilter » of the band it stands for: the layers of its duo (asked first when it says who)
    QtTest = importlib.import_module(QtCore.__name__.rsplit(".", 1)[0] + ".QtTest")
    QtTest.QTest.mouseClick(read.by, QtCore.Qt.MouseButton.LeftButton)
    assert ("take", ("module_m3", "module_m4"), ("L",), ()) in criteria.asked
    assert read.by.cursor().shape() == QtCore.Qt.CursorShape.PointingHandCursor
    window.resize(700, 700)  # narrow: cut with « … », never over its title
    _flush()
    assert read.by.width() < read.by.sizeHint().width()  # less than its words: cut
    assert read.by.shown_text().endswith("…") and read.by.shown_text() != read.by.full()
    assert read.title.geometry().right() < read.by.geometry().left()  # beside its title, never over it
    criteria.kept = {}
    _said(window)  # their filter removed: the title alone again, nothing more in the banner
    assert all(block.by.isHidden() and block.band.isHidden() for block in (own, read, other))
    assert window.kept_notes == [] and not [note for note in window.notes.findChildren(
        QtWidgets.QLabel, "label_panels_window_note") if note.property("fm_note") == "kept"]


def test_a_filter_of_the_others_that_names_none_and_a_relation_to_set_keep_the_band(blocked, words):
    window = _fill(blocked)
    criteria = blocked.criteria
    # a point cloud another block filtered: nothing counted, nobody named. Its band says it, with its « Unfilter »
    criteria.kept = {"module_m5": words.told(words.KEPT, [], filtered=True, theirs=True)}
    _said(window)
    alone = window.block_of("module_m5")
    assert alone.band.isVisible() and alone.by.isHidden() and window.kept_notes == []
    criteria.kept = {}
    _said(window)
    assert alone.band.isHidden()
    # a spatial filter of the duo that is there: its relation and its distance are set in the band, at rest too
    row = dict(id="m2.w9", kind="cross", settings=dict(geometric_predicates=["intersects"], buffer_value=0.0))
    criteria.relation = lambda keys, propose=True: ("module_m2", row) if "module_m2" in keys else None
    criteria.set_relation = lambda *args: True
    _said(window)
    block = window.block_of("module_m1")
    assert block.band.holds_relation() and block.band.isVisible() and block.band_slot.isVisible()
    assert window.block_of("module_m3").band.isHidden()


def test_the_band_of_a_block_says_and_takes_back_its_own_panels_never_those_of_another_block(blocked, words):
    """Two blocks, places + roads and trees + parks (review of 19/12/2026): a choice that waits in the first, then its
    filter, leave the band of the second at rest; « Unfilter » and « Clear » of the second touch its panels alone."""
    window = _fill(blocked)
    criteria = blocked.criteria
    places, trees = window.block_of("module_m1").band, window.block_of("module_m3").band
    criteria.found = {"module_m2": [types.SimpleNamespace(row_id="m2.w1", text="Type = road")]}
    criteria.kept = {"module_m2": words.Said(words.CHOSEN, (words.Counted("L", "roads", "3", "10"),), waiting=True)}
    _said(window)
    assert places.state == words.CHOSEN and places.criteria() == [("module_m2", "m2.w1", "Type = road")]
    assert trees.state == words.REST and trees.criteria() == []
    criteria.found = {}
    criteria.kept = {"module_m2": words.Said(words.KEPT, (words.Counted("L", "roads", "3", "10"),), filtered=True)}
    _said(window)
    assert places.state == words.KEPT and places.filtered
    assert trees.state == words.REST and not trees.filtered
    criteria.asked.clear()
    trees._on_link()  # its link says « Clear », its own choices: those of the other block stay
    trees._unfilter()  # once its own layers hold a filter, « Unfilter » removes theirs alone
    keys = ("module_m3", "module_m4")
    assert criteria.asked == [("clear", "module_m3", keys), ("shared", keys, None), ("take", keys, ("L",), ())]


def test_unfilter_of_a_block_asks_once_when_another_block_filters_one_of_its_layers_too(blocked, monkeypatch):
    """A layer filtered by two blocks (decided on 20/12/2026): « Unfilter » of the band of one of them asks first,
    in a question of the window, whether the filter of the other goes too; « Keep » (the default) takes back what this
    block filtered alone, the layers it filters alone whole as before. What the block reads once (``shared``) is what
    it takes. Nothing shared: no question, as before; a panel at work: nothing, no question."""
    window = _fill(blocked)
    criteria, questions, answers = blocked.criteria, [], []
    cancel = QtWidgets.QMessageBox.StandardButton.Cancel

    def answer(box):
        buttons = {button.text() for button in box.buttons() if button is not box.button(cancel)}
        questions.append((box.parent() is window, box.objectName(), box.windowTitle(), box.text(),
                          box.informativeText(), buttons, box.defaultButton().text()))
        wanted = answers.pop(0)
        next((button for button in box.buttons() if button.text() == wanted), box.button(cancel)).click()
        return 0
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", answer)
    band = window.block_of("module_m3").band
    keys = ("module_m3", "module_m4")
    criteria.asked.clear()
    band._unfilter()
    assert questions == [] and criteria.asked == [("shared", keys, None), ("take", keys, ("L",), ())]
    criteria.shares = {keys: {"P": ("places", ["Places"], True)}}
    criteria.asked.clear()
    answers.append("Keep the filter of “Places”")
    band._unfilter()
    assert questions == [(True, "messageBox_panels_window_unfilter", "Unfilter", "“Places” filters places too.",
                          "Remove its filter too, or only what “Trees” filtered?",
                          {"Remove it too", "Keep the filter of “Places”"}, "Keep the filter of “Places”")]
    # What this block filtered alone: its own conditions on the shared layer, « L », its own, whole; read again once
    # answered
    assert criteria.asked == [("shared", keys, None), ("shared", keys, None), ("take", keys, ("L", "P"), ("P",))]
    criteria.asked.clear()
    answers.append("Remove it too")
    band._unfilter()
    assert criteria.asked[2:] == [("take", keys, ("L", "P"), ())]  # the whole filter, as without the other block
    criteria.asked.clear()
    answers.append(None)  # cancelled: nothing removed
    band._unfilter()
    assert criteria.asked == [("shared", keys, None)] and len(questions) == 3
    # The cross of one layer: asked about that layer alone
    criteria.shares = {keys: {"P": ("places", ["Places"], True), "Q": ("parks", ["Notes"], True)}}
    criteria.asked.clear()
    answers.append("Keep the filter of “Notes”")
    band._unfilter_one("Q")
    assert questions[-1][3] == "“Notes” filters parks too."
    assert criteria.asked[2:] == [("take", keys, ("Q",), ("Q",))]
    criteria.asked.clear()
    band._unfilter_one("L")  # held by this block alone
    assert len(questions) == 4 and criteria.asked[1:] == [("take", keys, ("L",), ())]
    criteria.asked.clear()
    answers.append("Keep their filters")  # two other blocks
    band._unfilter()
    assert questions[-1][3:] == ("Other blocks filter places, parks too: Places, Notes.",
                                 "Remove their filters too, or only what “Trees” filtered?",
                                 {"Remove them too", "Keep their filters"}, "Keep their filters")
    assert criteria.asked[2:] == [("take", keys, ("L", "P", "Q"), ("P", "Q"))]
    criteria.asked.clear()
    criteria.busy = True  # a panel at work: no question, nothing taken
    band._unfilter()
    criteria.busy = False
    assert criteria.asked == [] and len(questions) == 5
    # A panel set to work while the question was open: the answer waits, said, never lost silently
    warned = []
    monkeypatch.setattr(importlib.import_module(PKG + ".infrastructure.feedback"), "show_warning", warned.append)
    answers.append("Keep their filters")
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda box: setattr(criteria, "busy", True) or answer(box))
    band._unfilter()
    criteria.busy = False
    assert criteria.asked == [("shared", keys, None)] and warned == ["Wait for filtering to finish."]


def test_a_block_that_filtered_none_of_its_layers_asks_only_whether_to_remove_the_filter_of_the_other(
        blocked, monkeypatch):
    """Review of 20/12/2026: its layers hold the filter of another block alone (its band grey); « Keep » did nothing,
    no message, no step of Undo. Asked only whether to remove that filter, the default; two blocks of one name are
    two; a name is said as it is, in plain text, an « & » of it no shortcut key; a translation that lost a field is
    said in English."""
    window = _fill(blocked)
    criteria, questions, answers = blocked.criteria, [], []
    cancel = QtWidgets.QMessageBox.StandardButton.Cancel

    def answer(box):
        buttons = {button.text() for button in box.buttons() if button is not box.button(cancel)}
        questions.append((box.text(), box.informativeText(), buttons, box.defaultButton().text()))
        wanted = answers.pop(0)
        next((button for button in box.buttons() if button.text() == wanted), box.button(cancel)).click()
        return 0
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", answer)
    band = window.block_of("module_m3").band
    keys = ("module_m3", "module_m4")
    criteria.held = {keys: ["P"]}
    criteria.shares = {keys: {"P": ("places", ["Places"], False)}}
    answers.append("Remove the filter of “Places”")
    band._unfilter()
    assert questions == [("“Places” filters places.", "Remove its filter?", {"Remove the filter of “Places”"},
                          "Remove the filter of “Places”")]
    assert criteria.asked[-1] == ("take", keys, ("P",), ())
    criteria.asked.clear()
    answers.append(None)
    band._unfilter()
    assert criteria.asked == [("shared", keys, None)]
    # Two blocks of one name: two blocks, said both
    shared = importlib.import_module(PKG + ".ui.controllers.panel_criteria").Shared
    two = [shared("P", "places", (("module_m1", "Places"), ("module_m5", "Places")), False)]
    monkeypatch.setattr(criteria, "shared", lambda keys, layer_id=None: (["P"], two, False))
    answers.append("Remove their filters")
    band._unfilter()
    assert questions[-1] == ("Other blocks filter places: Places, Places.", "Remove their filters?",
                             {"Remove their filters"}, "Remove their filters")
    # A name as it is: never HTML, an « & » shown
    odd = [shared("P", "places", (("module_m1", "<b>Sites</b> & Bars"),), True)]
    monkeypatch.setattr(criteria, "shared", lambda keys, layer_id=None: (["P"], odd, True))
    monkeypatch.setattr(blocked.module, "_tr", lambda text: {
        "Remove its filter too, or only what “{block}” filtered?": "Remove “{bloc}” too?"}.get(text, text))
    monkeypatch.setattr(window, "title_of", lambda key: "<i>Trees</i>")
    answers.append(None)
    band._unfilter()
    assert questions[-1][0] == "“<b>Sites</b> & Bars” filters places too."
    assert questions[-1][1] == "<p>Remove its filter too, or only what “&lt;i&gt;Trees&lt;/i&gt;” filtered?</p>"
    assert questions[-1][3] == "Keep the filter of “<b>Sites</b> && Bars”"
    # Its other layer filtered by no panel of its own (FILTERING): it filtered nothing itself, the question says so
    monkeypatch.setattr(criteria, "shared", lambda keys, layer_id=None: (
        ["L", "P"], [shared("P", "places", (("module_m1", "Places"),), False)], False))
    answers.append(None)
    band._unfilter()
    assert questions[-1][:2] == ("“Places” filters places.", "Remove its filter?")


def test_a_panel_of_the_dock_with_the_name_of_a_block_is_never_named_as_that_block(blocked):
    """Review of 20/12/2026: in the band of « Trees », a panel of the dock also named « Trees » read as the block
    itself, one named « Places » as that block (« Places, Places »); each is said with « (dock) ». A block is named
    once, by its panel above, for either panel of its duo."""
    window = _fill(blocked, keys=("module_m1", "module_m2", "module_m3", "module_m4"))
    assert window.named("module_m2", "Roads") == ("module_m1", "Places")
    assert window.named("module_m1", "Places") == ("module_m1", "Places")
    assert window.named("module_m9", "Trees") == ("module_m9", "Trees (dock)")
    assert window.named("module_m9", "Places") == ("module_m9", "Places (dock)")
    assert window.named("module_m5", "Notes") == ("module_m5", "Notes")  # in the dock: its title


def test_the_band_of_a_block_has_the_relation_of_its_duo_and_what_is_set_there_is_in_the_next_filter(blocked):
    """The relation and the distance of the spatial filter of a duo, on a line of the band of its block as in the
    dock; a distance just set there is written before the Filter of the window runs (ModulesController.act does the
    same for the band of the dock)."""
    window = _fill(blocked)
    criteria, events = blocked.criteria, []
    spatial = dict(id="m2.w9", kind="spatial", on=True,
                   settings=dict(geometric_predicates=["intersects"], buffer_value=25.0))
    criteria.relation = lambda keys, propose=True: ("module_m2", spatial) if "module_m2" in keys else None
    criteria.set_relation = lambda *args: events.append(("written",) + args)
    window.dock._fm_modules.run = lambda module_id, command: events.append(("run", module_id, command))
    _said(window)
    band = window.block_of("module_m1").band
    assert band.holds_relation() and not window.block_of("module_m3").band.holds_relation()
    band._distance.setValue(40.0)  # its arrows: written once let go, or before Filter
    assert events == []
    window.board.run("module_m1", "filter")
    assert events == [("written", "module_m2", "m2.w9", None, 40.0, True), ("run", "m1", "filter")]


def test_the_line_of_the_relation_of_a_band_is_never_crushed_the_block_stops_there(blocked):
    """Review of 19/12/2026: its chips fit any width, so the band gave the block no width of its own, and its line of
    the relation and the distance was crushed in a narrow block. The block keeps that line whole."""
    window = _fill(blocked)
    spatial = dict(id="m2.w9", kind="spatial", on=True,
                   settings=dict(geometric_predicates=["intersects"], buffer_value=25.0))
    blocked.criteria.relation = lambda keys, propose=True: ("module_m2", spatial) if "module_m2" in keys else None
    blocked.criteria.set_relation = lambda *args: True
    _said(window)
    block, other = window.block_of("module_m1"), window.block_of("module_m3")
    line = block.band.form().parentWidget()
    assert block.band.holds_relation() and line.isVisible()
    assert block.band.minimumWidth() > line.minimumSizeHint().width() and other.band.minimumWidth() == 1
    window.resize(600, 700)
    _flush()
    assert block.width() >= block.band.minimumWidth() and line.width() >= line.minimumSizeHint().width()
    blocked.criteria.relation = lambda keys, propose=True: None
    _said(window)
    assert block.band.minimumWidth() == 1  # no line: its chips fit any width again


def test_the_controller_of_the_panels_says_the_bands_of_the_window_with_that_of_the_dock(blocked):
    controller = importlib.import_module(PKG + ".ui.controllers.modules_controller").ModulesController
    told = []
    window = types.SimpleNamespace(bands=lambda: [(["module_m1"], "band")])
    view = types.SimpleNamespace(update_criteria=lambda: told.append("dock"), say_bands=told.append)
    fake = types.SimpleNamespace(_view=view, _closed=False, _loading=False, _read_once=None, modules=lambda: [],
                                 _dock=types.SimpleNamespace(_fm_panels=types.SimpleNamespace(_panels_window=window)))
    fake.say_window_bands = controller.say_window_bands.__get__(fake)
    controller._say_criteria(fake)
    assert told == ["dock", [(["module_m1"], "band")]]
    fake._dock = types.SimpleNamespace()  # no window yet
    controller._say_criteria(fake)
    fake._loading = True  # a project read: neither
    controller._say_criteria(fake)
    fake.say_window_bands()
    assert told == ["dock", [(["module_m1"], "band")], "dock"]


def test_a_hidden_window_hands_no_band_and_none_is_said_without_a_controller(blocked):
    window = _fill(blocked)
    assert [keys for keys, _band in window.bands()] == [["module_m1", "module_m2"], ["module_m3", "module_m4"],
                                                         ["module_m5"]]
    window.hide()
    assert window.bands() == []
    window.show()
    blocked.criteria.asked.clear()
    window.dock._fm_modules = None  # the plugin ends
    _said(window)
    assert blocked.criteria.asked == []


def test_the_bands_are_said_once_after_panels_that_come_together_and_not_while_minimized(blocked):
    """Review of 19/12/2026: each panel that came or went said every band, the project read again each time; and the
    bands were read twice a second with the window minimized."""
    window, criteria, modules = blocked.window, blocked.criteria, blocked.window.dock._fm_modules
    window.resize(1500, 700)
    window.show()
    _flush()
    modules.read.clear()
    criteria.asked.clear()
    for key in ("module_m4", "module_m2", "module_m5", "module_m1", "module_m3"):  # « All to the window »
        window.add(key, blocked.pages[key])
    _flush()
    assert modules.read == ["project"]
    assert [entry[1] for entry in criteria.asked if entry[0] == "figures"] == [
        ("module_m1", "module_m2"), ("module_m3", "module_m4"), ("module_m5",)]
    window.showMinimized()
    _flush()
    criteria.asked.clear()
    assert window.bands() == []
    _said(window)
    assert criteria.asked == []
    window.showNormal()
    _flush()
    assert len([entry for entry in criteria.asked if entry[0] == "figures"]) == 3  # said again, once shown


# --- review of 19/12/2026, the simple points ------------------------------------------------------------------------

def test_wider_and_narrower_are_greyed_where_they_would_change_nothing(blocked):
    window = blocked.window
    window.add("module_m5", blocked.pages["module_m5"])
    window.resize(1500, 700)
    window.show()
    _flush()

    def able(block):
        actions = {action.objectName(): action for action in window.menu_of(block).actions()}
        return [actions["action_panels_window_" + name].isEnabled() for name in ("wider", "narrower")]
    alone = window.block_of("module_m5")
    assert able(alone) == [False, False]  # a block alone: the window fills it whatever its width
    window.widen_block(alone, 40)  # nor its keys: no width set that would show later, unasked
    assert "widths" not in window.adjustments
    for key in ("module_m1", "module_m2", "module_m3", "module_m4"):
        window.add(key, blocked.pages[key])
    _flush()
    assert able(alone) == [True, True]
    alone.setMinimumWidth(320)
    window.set_adjustments({"widths": {"module_m5": 320}})  # set down to what it needs: narrower changes nothing
    _flush()
    assert alone.width() == 320 and able(alone) == [True, False]


def test_a_block_back_from_the_dock_finds_the_place_the_user_gave_it(blocked):
    window = _fill(blocked)
    window.set_adjustments({"blocks": ["module_m5", "module_m1", "module_m3"]}, by_user=True)
    for key in ("module_m1", "module_m2"):  # the duo back in the dock
        window.take(key)
    _flush()
    window.move_block(window.block_of("module_m3"), -1)
    assert window.block_names() == ["module_m3", "module_m5"]
    assert window.adjustments["blocks"] == ["module_m3", "module_m5", "module_m1"]
    for key in ("module_m1", "module_m2"):
        window.add(key, blocked.pages[key])
    _flush()
    assert window.block_names() == ["module_m3", "module_m5", "module_m1"]


def test_any_filter_writes_first_what_was_just_set_in_the_band_of_a_block_and_a_band_that_goes_too(blocked):
    """Review of 19/12/2026: only the Filter of the window wrote the distance just set in the band of a block; F5,
    the Filter of a page or of the bar of the dock left it out (ModulesController.act wrote that of the dock)."""
    window = _fill(blocked)
    criteria, events = blocked.criteria, []
    spatial = dict(id="m2.w9", kind="spatial", on=True,
                   settings=dict(geometric_predicates=["intersects"], buffer_value=25.0))
    criteria.relation = lambda keys, propose=True: ("module_m2", spatial) if "module_m2" in keys else None
    where = []  # the panel of the band still in the window when it is written: never in the middle of its move
    criteria.set_relation = lambda *args: events.append(("written",) + args) or where.append(
        window.column("module_m1") is not None)
    _said(window)
    band = window.block_of("module_m1").band
    band._distance.setValue(40.0)
    controller = importlib.import_module(PKG + ".ui.controllers.modules_controller").ModulesController
    fake = types.SimpleNamespace(_view=types.SimpleNamespace(band=None),
                                 _dock=types.SimpleNamespace(_fm_panels=types.SimpleNamespace(_panels_window=window)),
                                 _duos=types.SimpleNamespace(act=lambda module_id, command: events.append(
                                     ("act", module_id, command))))
    fake._tell_window = controller._tell_window.__get__(fake)
    fake._flush_bands = controller._flush_bands.__get__(fake)
    controller.act(fake, "m3", "filter")  # F5, with the panel of another block open
    assert events == [("written", "module_m2", "m2.w9", None, 40.0, True), ("act", "m3", "filter")]
    events.clear()
    band._distance.setValue(60.0)
    window.take("module_m1")  # its block goes, the band with it
    assert events == [("written", "module_m2", "m2.w9", None, 60.0, True)] and where == [True, True]


def test_the_blocks_follow_a_duo_undone_once_the_panels_changed(blocked):
    """Review of 19/12/2026: only the saying of the bands made the blocks follow the duos, twice a second and never
    during a pass."""
    window = _fill(blocked)
    blocked.sections._mates = {}
    controller = importlib.import_module(PKG + ".ui.controllers.modules_controller").ModulesController
    fake = types.SimpleNamespace(
        _dock=types.SimpleNamespace(_fm_layout_editor=None,
                                    _fm_panels=types.SimpleNamespace(_panels_window=window)),
        _drawing=False, _sync_modules=lambda modules: None, _inline=types.SimpleNamespace(refresh=lambda: None),
        twins=types.SimpleNamespace(changed=lambda: None))
    fake._tell_window = controller._tell_window.__get__(fake)
    blocked.criteria.asked.clear()
    controller._sync(fake, [])
    assert len(window.block_names()) == 3  # once the change is over
    _flush()
    assert window.block_names() == ["module_m1", "module_m3", "module_m5", "module_m2", "module_m4"]
    assert [entry[1] for entry in blocked.criteria.asked if entry[0] == "figures"] == [
        ("module_m1",), ("module_m3",), ("module_m5",), ("module_m2",), ("module_m4",)]  # their bands said at once


def test_a_block_asked_for_moved_or_sized_is_scrolled_to_and_its_title_keeps_the_arrows(blocked):
    window = _fill(blocked, width=800)
    for key in ("module_m1", "module_m3", "module_m5"):
        window.block_of(key).setMinimumWidth(500)
    window.fit_soon()
    _flush()
    bar = window.columns_scroll.horizontalScrollBar()
    assert bar.maximum() > 0 and bar.value() == 0
    window.open("module_m5")
    _flush()
    assert bar.value() == bar.maximum()
    head = window.block_of("module_m1").header
    assert head.focusPolicy() == QtCore.Qt.FocusPolicy.ClickFocus  # not a stop of Tab
    bar.setValue(0)
    _key(head, QtCore.Qt.Key.Key_Right, QtCore.Qt.KeyboardModifier.NoModifier)
    assert bar.value() == 0  # Left and Right alone on a title: the blocks do not scroll under it
    _key(head, QtCore.Qt.Key.Key_Right, QtCore.Qt.KeyboardModifier.AltModifier)
    _flush()
    assert window.block_names()[1] == "module_m1" and bar.value() > 0  # moved, and in view


def test_a_block_asks_the_width_of_its_wider_half_its_menu_is_one_of_the_plugin(blocked):
    words = importlib.import_module(PKG + ".core.modules.panels_window")
    for key in ("module_m3", "module_m4"):  # two tiles each: not four side by side
        blocked.pages[key]._rows = {"w1": {"kind": "chart"}, "w2": {"kind": "summary"}}
    window = _fill(blocked)
    assert window.block_of("module_m3").want() == words.WANTS[words.TILES]
    block = window.block_of("module_m3")
    block.lower.setMaximumHeight(50)  # held as the half above of another block before
    block.fit_heights()
    assert block.lower.maximumHeight() == window.block_of("module_m5").upper.maximumHeight()
    window.block_menu(block, QtCore.QPoint(5, 5))
    menu = window.board.findChild(QtWidgets.QMenu, "menu_panels_window_block")
    looks = importlib.import_module(PKG + ".ui.widgets.bubble_menu")
    assert menu is not None and looks.look_of(menu) is not None  # its parent and its bubble, as those of its tiles
    menu.close()


# --- review of 20/12/2026 -------------------------------------------------------------------------------------------

def test_narrower_starts_from_the_width_a_block_gave_way_to_on_a_smaller_screen(blocked):
    """A width set on a wide screen gives way on a smaller one: « Narrower » from there, not from the width set, else
    it was greyed, and its keys did nothing for a dozen presses."""
    window = _fill(blocked, width=1000)
    first = window.block_of("module_m1")
    window.set_adjustments({"widths": {"module_m1": 1200}})
    _flush()
    shown = first.width()
    assert shown < 1200
    actions = {action.objectName(): action for action in window.menu_of(first).actions()}
    assert actions["action_panels_window_narrower"].isEnabled()
    window.widen_block(first, -40)
    _flush()
    assert window.adjustments["widths"]["module_m1"] == shown - 40 and abs(first.width() - (shown - 40)) <= 1


def test_a_distance_just_set_is_written_when_its_block_holds_another_duo(blocked):
    """The block of a duo undone keeps its name (its panel above): what was just set in its band, the relation of
    the panel that leaves it, is written before the band says another one."""
    window = _fill(blocked)
    events = []
    spatial = dict(id="m2.w9", kind="spatial", on=True,
                   settings=dict(geometric_predicates=["intersects"], buffer_value=25.0))
    blocked.criteria.relation = lambda keys, propose=True: ("module_m2", spatial) if "module_m2" in keys else None
    blocked.criteria.set_relation = lambda *args: events.append(args)
    _said(window)
    window.block_of("module_m1").band._distance.setValue(40.0)
    blocked.sections._mates = {}
    window.follow_panels()
    _flush()
    assert window.block_of("module_m1").pair() == ("module_m1", "")
    assert events == [("module_m2", "m2.w9", None, 40.0, True)]


def test_no_band_is_read_under_the_map_of_the_relations(blocked):
    window = _fill(blocked)
    window.show_tab("relations")
    assert window.bands() == []
    blocked.criteria.asked.clear()
    window.show_tab("dashboard")
    _flush()
    assert len([entry for entry in blocked.criteria.asked if entry[0] == "figures"]) == 3  # said again, in view


def test_a_width_or_a_place_of_a_block_leaves_the_page_as_it_is(blocked):
    window = _fill(blocked)
    told = []
    window.board.adjusted = lambda rows=None: told.append(rows)
    window.set_adjustments({"widths": {"module_m1": 400}})
    window.set_adjustments({"widths": {"module_m1": 400}, "blocks": ["module_m5"]})
    assert told == [] and window.block_names()[0] == "module_m5"
    window.set_adjustments({"widths": {"module_m1": 400}, "blocks": ["module_m5"], "order": ["m1.w1"]})
    assert told == [None]
    del window.board.adjusted
