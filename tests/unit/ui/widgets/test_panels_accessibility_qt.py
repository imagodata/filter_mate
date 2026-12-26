"""A custom panel without the mouse: Tab in the order shown, charts chosen from the keyboard, names that are said, the
text colour of FilterMate, Undo out of a field with nothing typed."""
import copy
import importlib
import types
from pathlib import Path
from unittest.mock import Mock

import pytest

from . import test_module_tab_qt as support
from .test_panels_board_qt import _flush, _view, _widget, boarded, registered  # noqa: F401 - fixtures

QtCore, QtWidgets, QtGui = support.QtCore, support.QtWidgets, support.QtGui
QTest = importlib.import_module(support.BINDING + ".QtTest").QTest
controls = importlib.import_module(support.PKG + ".ui.widgets.row_controls")
chain_module = importlib.import_module(support.PKG + ".ui.widgets.tab_chain")
model, kinds, real_qt = support.model, support.kinds, support.real_qt
pytestmark = pytest.mark.unit
Key, Modifier = QtCore.Qt.Key, QtCore.Qt.KeyboardModifier
Policy, Reason = QtCore.Qt.FocusPolicy, QtCore.Qt.FocusReason
BARS = [dict(value="a", count=4), dict(value="b", count=2), dict(others=True, count=1)]
BINS = [dict(low=float(i), high=float(i + 1), count=i) for i in range(5)]
REDO = QtGui.QKeySequence.StandardKey.Redo
STYLES = Path(__file__).resolve().parents[4] / "resources" / "styles"


def _panel(rows=None):
    module = dict(model.make_module([], "Places"), id="m1")
    rows = rows or (("values", "Types", dict(field="t", values=list("abc"))),
                    ("range", "Stars", dict(field="n", minimum=0, maximum=10)),
                    ("values", "Names", dict(field="u", values=list("abcdefgh"))),
                    ("chart", "Bars", dict(field="t")), ("stat", "Count", dict(field="")))
    for number, (kind, title, args) in enumerate(rows, 1):
        base = dict(dict(id=f"m1.w{number}", kind=kind, layer_id="L", layer_name="Layer", title=title), **args)
        module = model.with_row([module], "m1", kinds.get(kind).make(base, **args))[0]
    return module


@pytest.fixture
def window():
    """A panel between two fields of its window, as the dock holds it."""
    host = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(host)
    before = QtWidgets.QLineEdit(host)
    tab = support.tab_module.ModuleTab(_panel(), types.SimpleNamespace(set_button_icon=Mock()), host)
    after = QtWidgets.QLineEdit(host)
    for widget in (before, tab, after):
        column.addWidget(widget)
    tab.set_bars("m1.w4", BARS)
    host.resize(360, 1100)
    host.show()
    host.activateWindow()
    _flush()
    yield types.SimpleNamespace(host=host, tab=tab, before=before, after=after)
    host.close()
    host.deleteLater()
    _flush()


def _tabbed(start, presses=20):
    """What Tab goes through from ``start``, until it is back there."""
    start.setFocus(Reason.TabFocusReason)
    found = []
    for _press in range(presses):
        QTest.keyClick(QtWidgets.QApplication.focusWidget(), Key.Key_Tab)
        now = QtWidgets.QApplication.focusWidget()
        if now is start:
            break
        found.append(now)
    return found


def _following(order):
    """``order`` as the chain of Tab has it, from its first widget, those of other places left out."""
    following, widget = [], order[0]
    for _step in range(3000):
        widget = widget.nextInFocusChain()
        if widget in order:
            following.append(widget)
        if widget is order[0]:
            break
    return following[-1:] + following[:-1]


def _framed(button):
    """Whether ``button`` draws the frame of the keyboard: its two first lines in the text colour of FilterMate."""
    design = importlib.import_module(support.PKG + ".ui.styles.mockup_design")
    text = QtGui.QColor(design.tokens(design.plugin_is_dark(button))["fm_text"])
    image = button.grab().toImage()
    return [image.pixelColor(button.width() // 2, line) for line in (0, 1)] == [text, text]


def _inside(tab, row_id):
    control = tab.control(row_id)
    return {"m1.w1": lambda: [control.values, *control._ticks], "m1.w2": lambda: [control.low, control.high],
            "m1.w3": lambda: [control.field], "m1.w4": lambda: [control.chart], "m1.w5": lambda: []}[row_id]()


def _expected(tab):
    return [stop for row_id in tab._row_order for stop in _inside(tab, row_id)]


# --- the order of Tab ---------------------------------------------------------------------


def test_tab_goes_down_the_panel_as_it_is_shown_then_out_of_it(window):
    assert _tabbed(window.before) == _expected(window.tab) + [window.after]
    assert all(view[3].focusPolicy() == Policy.ClickFocus for view in window.tab._views.values())  # no stop on a card


def test_the_footer_is_reached_after_the_widgets(window):
    window.tab.set_resettable(True)
    window.tab.set_module(copy.deepcopy(window.tab._module))
    _flush()
    assert _tabbed(window.before) == _expected(window.tab) + [window.tab.reset_button, window.after]


def test_a_row_built_again_keeps_its_place_in_the_order_of_tab(window):
    module = copy.deepcopy(window.tab._module)
    module["rows"][0]["chosen"] = ["a"]
    old = window.tab.control("m1.w1")
    window.tab.set_module(module)
    _flush()
    assert window.tab.control("m1.w1") is not old
    assert _tabbed(window.before) == _expected(window.tab) + [window.after]


@pytest.mark.parametrize("layout", ["rows", "groups"])
def test_rows_moved_are_reached_in_their_new_order(window, layout):
    module = copy.deepcopy(window.tab._module)
    module["rows"] = [module["rows"][index] for index in (3, 0, 2, 1, 4)]
    window.tab.set_module(dict(module, layout=layout))
    _flush()
    assert list(window.tab._row_order) == ["m1.w4", "m1.w1", "m1.w3", "m1.w2", "m1.w5"]
    assert _tabbed(window.before) == _expected(window.tab) + [window.after]


def test_the_widgets_of_a_shared_card_are_reached_at_the_place_of_the_card(window):
    module = copy.deepcopy(window.tab._module)
    for index in (1, 2):
        module["rows"][index]["card"] = "Quality"
    for layout in ("groups", "rows"):
        window.tab.set_module(dict(copy.deepcopy(module), layout=layout))
        _flush()
        assert _tabbed(window.before) == _expected(window.tab) + [window.after], layout


def test_the_buttons_of_the_margin_come_before_the_widgets(window):
    window.tab.set_margin(True)
    _flush()
    margin = window.tab.actions
    shown = [button for button in margin.buttons.values() if button.isVisible() and button.isEnabled()]
    assert shown and _tabbed(window.before) == shown + _expected(window.tab) + [window.after]


def test_the_arrow_in_the_title_of_a_group_comes_before_what_the_group_holds():
    """QGIS draws it in no layout, and names it: a search of the children by an empty name does not find it."""
    group = QtWidgets.QGroupBox("Types")
    field = QtWidgets.QLineEdit()
    QtWidgets.QVBoxLayout(group).addWidget(field)
    arrow = QtWidgets.QToolButton(group)
    arrow.setObjectName("collapseButton")
    assert chain_module.stops(group)[-2:] == [arrow, field]


def test_the_arrow_of_a_group_is_24_px_wide_and_says_what_it_folds():
    layouts = importlib.import_module(support.PKG + ".ui.layout.mockup_layout")
    card = importlib.import_module(support.PKG + ".ui.widgets.row_card").RowCard()
    arrow = QtWidgets.QToolButton(card)
    arrow.setObjectName("collapseButton")
    layouts.fit_group(card)
    assert arrow.width() >= 24 and arrow.height() >= 24
    folded = [False]
    card._arrow, card.isCollapsed = arrow, lambda: folded[0]  # QGIS gives them
    card.say_name("Types")
    assert arrow.accessibleName() == "Fold “Types”"
    folded[0] = True
    card._say_arrow()
    assert arrow.accessibleName() == "Unfold “Types”"


def test_tab_does_not_stop_on_what_the_panel_scrolls_in(window):
    area = QtWidgets.QScrollArea()
    area.setWidgetResizable(True)
    window.host.layout().insertWidget(1, area)
    area.setWidget(window.tab)
    window.host.resize(360, 200)
    _flush()
    assert area.verticalScrollBar().maximum() > 0
    found = _tabbed(window.before)
    assert set(_expected(window.tab)) <= set(found) and area not in found


def test_a_card_keeps_the_keyboard_given_to_it_then_tab_goes_into_it(window):
    """« Go to » gives it the keyboard: handed to its first field, the next turn of the wheel changed that field."""
    holder = window.tab._views["m1.w2"][3]
    holder.setFocus(Reason.OtherFocusReason)
    assert QtWidgets.QApplication.focusWidget() is holder
    QTest.keyClick(holder, Key.Key_Tab)
    assert QtWidgets.QApplication.focusWidget() is window.tab.control("m1.w2").low


def test_an_edited_panel_keeps_the_order_of_its_session(window, monkeypatch):
    before = _expected(window.tab)
    monkeypatch.setattr(window.tab, "_editing", lambda: True)
    monkeypatch.setattr(support.tab_module, "chain", Mock(side_effect=AssertionError))
    window.tab.order_tab_stops()
    assert _following(before) == before


@pytest.fixture
def keyed(monkeypatch):
    """A panel whose rows have their button: ranges stand for the spatial filters, whose control reads a layer."""
    monkeypatch.setattr(kinds, "switched", lambda name: name == "range")
    state = _panel([("range", "First", dict(field="n", minimum=0, maximum=10)),
                    ("range", "Second", dict(field="n", minimum=0, maximum=10))])
    tab = support.tab_module.ModuleTab(state, types.SimpleNamespace(set_button_icon=Mock()))
    tab.resize(360, 400)
    tab.show()
    tab.activateWindow()
    _flush()
    yield tab
    tab.close()
    tab.deleteLater()
    _flush()


def test_the_button_of_a_setting_comes_before_its_fields_and_space_turns_it_off(keyed):
    first, second = (keyed._views[row_id] for row_id in ("m1.w1", "m1.w2"))
    order = [first[0], first[1].low, first[1].high, second[0], second[1].low, second[1].high]
    assert _tabbed(second[1].high) == order[:-1]
    assert first[0].accessibleName() == "First"
    first[0].setFocus(Reason.TabFocusReason)
    QTest.keyClick(first[0], Key.Key_Space)
    assert keyed._rows["m1.w1"]["on"] is False


def test_only_the_keyboard_frames_the_button_of_a_setting(keyed):
    button, other = keyed._views["m1.w1"][0], keyed._views["m1.w2"][0]
    box = keyed.control("m1.w2").low
    box.setFocus()
    button.setFocus(Reason.TabFocusReason)
    assert _framed(button)
    QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)  # the keyboard was on it already
    assert button.hasFocus() and not _framed(button)
    box.setFocus()
    assert not _framed(button)
    box.selectAll()
    QTest.keyClicks(box, "3")
    QTest.mouseClick(other, QtCore.Qt.MouseButton.LeftButton)
    assert box.value() == 3  # what was being typed is applied first
    assert other.hasFocus() and not _framed(other)


@pytest.mark.parametrize("reason", [Reason.PopupFocusReason, Reason.ActiveWindowFocusReason, Reason.OtherFocusReason])
def test_given_back_the_keyboard_a_button_is_framed_as_when_it_was_left(keyed, reason):
    """By a menu, another window, or the end of a pass: a click that starts one ended framed."""
    button, box = keyed._views["m1.w1"][0], keyed.control("m1.w2").low
    for given, framed in ((Reason.TabFocusReason, True), (Reason.MouseFocusReason, False)):
        box.setFocus()
        button.setFocus(given)
        box.setFocus(reason)
        assert not _framed(button)
        button.setFocus(reason)
        assert button.hasFocus() and _framed(button) is framed


def test_a_button_of_the_list_a_field_opens_is_no_longer_framed_once_it_is_closed(window):
    field = window.tab.control("m1.w3").field
    field.showPopup()
    _flush()
    button = field.popup.buttons[0]
    button.setFocus(Reason.TabFocusReason)
    assert _framed(button)
    field.popup.hide()
    _flush()
    assert not _framed(button)


def _page_order(boarded):  # noqa: F811
    """Where Tab first meets each tile of the page, in the order the page is read."""
    window, board = boarded.window, boarded.board
    window.activateWindow()
    _flush()
    found = _tabbed(window.layout_buttons["grid"], 80)
    assert len(found) < 80  # back where it started
    assert not [stop for stop in found if isinstance(stop, QtWidgets.QScrollArea)]
    names = [name for name in board.shown_cells if board.tile(name) is not None]
    return found, names, [next((index for index, stop in enumerate(found) if _widget(boarded, name).isAncestorOf(stop)),
                               None) for name in names]


def test_the_page_is_gone_through_tile_by_tile_and_its_panels_as_they_are_shown_in_columns(boarded):  # noqa: F811
    window = boarded.window
    found, names, places = _page_order(boarded)
    assert len(names) == 5 and None not in places and places == sorted(places)
    menus = [stop.accessibleName() for stop in found if stop.objectName() == "toolButton_panels_window_menu"]
    assert menus and all(" · " in name for name in menus) and len(set(menus)) == len(menus)  # « More » of which one
    window.set_layout("columns")
    _flush()
    tab = boarded.tabs["m3"]
    order = [stop for row_id in ("m3.w1", "m3.w2", "m3.w3") for stop in chain_module.stops(_view(tab, row_id)[3])]
    assert tab.control("m3.w1").chart in order and _following(order) == order
    window.set_layout("grid")
    _flush()
    _found, names, places = _page_order(boarded)
    assert None not in places and places == sorted(places)


def test_a_tile_moved_is_reached_at_its_new_place(boarded):  # noqa: F811
    board = boarded.board
    _found, names, _places = _page_order(boarded)
    cells = dict(board._cells)
    first, last = "m3.w1", "m3.w3"
    cells[first], cells[last] = cells[last], cells[first]
    grid = importlib.import_module(support.PKG + ".core.modules.window_grid")
    boarded.window.set_grid(grid.written(cells), by_user=True)
    _flush()
    _found, after, places = _page_order(boarded)
    assert after.index(last) < after.index(first) and names.index(first) < names.index(last)
    assert None not in places and places == sorted(places)


def test_a_row_built_again_keeps_its_place_on_the_page(boarded):  # noqa: F811
    tab = boarded.tabs["m3"]
    module = copy.deepcopy(tab._module)
    module["rows"][1].update(low=2)
    old = tab.control("m3.w2")
    tab.set_module(module)
    _flush()
    assert tab.control("m3.w2") is not old
    _found, _names, places = _page_order(boarded)
    assert None not in places and places == sorted(places)


# --- charts -------------------------------------------------------------------------------


@pytest.fixture(params=["bars", "columns", "pie"])
def chart(request):
    view = controls.ChartView("categories", shape=request.param)
    view.resize(320, 140)
    view.set_bars(BARS)
    view.show()
    view.activateWindow()
    _flush()
    view.setFocus(Reason.TabFocusReason)
    yield view
    view.close()
    view.deleteLater()


def test_arrows_go_from_bar_to_bar_and_space_chooses_as_a_click(chart):
    said = []
    chart.picked_changed.connect(said.append)
    QTest.keyClick(chart, Key.Key_Down)
    assert chart._at == 1 and not said  # going there chooses nothing
    QTest.keyClick(chart, Key.Key_Space)
    assert said == [{"values": ["b"], "others": False, "named": ["a", "b"]}]
    QTest.keyClick(chart, Key.Key_Home)
    QTest.keyClick(chart, Key.Key_Space, Modifier.ControlModifier)
    assert chart.picked["values"] == ["b", "a"]
    QTest.keyClick(chart, Key.Key_End)
    QTest.keyClick(chart, Key.Key_Right)  # no further than the last
    QTest.keyClick(chart, Key.Key_Return)
    assert chart.picked == {"values": [], "others": True, "named": ["a", "b"]}
    QTest.keyClick(chart, Key.Key_Space)  # once more: cleared, as a second click
    assert chart.picked is None


def test_space_held_down_chooses_once(chart):
    QTest.keyClick(chart, Key.Key_Space)
    chosen = copy.deepcopy(chart.picked)
    for _time in range(3):
        QtWidgets.QApplication.sendEvent(chart, QtGui.QKeyEvent(
            QtCore.QEvent.Type.KeyPress, Key.Key_Space, Modifier.NoModifier, " ", True))
        assert chosen and chart.picked == chosen


def test_the_keys_of_a_chart_and_the_copy_of_statistics_come_before_the_shortcuts_of_qgis(chart):
    assert all(_sent(chart, key) for key in (Key.Key_Left, Key.Key_Right, Key.Key_Home, Key.Key_End, Key.Key_Space))
    assert _sent(chart, Key.Key_Space, Modifier.ControlModifier)
    assert not _sent(chart, Key.Key_Left, Modifier.AltModifier) and not _sent(chart, Key.Key_A)
    chart.set_bars([])
    assert not _sent(chart, Key.Key_Left)  # nothing to go through
    table = controls.SummaryTable()
    assert _sent(table, Key.Key_C, Modifier.ControlModifier) and not _sent(table, Key.Key_C)
    table.deleteLater()


def test_the_bar_the_keyboard_is_on_is_framed_and_not_after_a_click(chart):
    framed = chart.grab().toImage()
    chart.clearFocus()
    assert chart.grab().toImage() != framed
    plain = chart.grab().toImage()
    place = chart._frame_of(0).center().toPoint()
    QTest.mouseClick(chart, QtCore.Qt.MouseButton.LeftButton, Modifier.NoModifier, place)
    QTest.mouseClick(chart, QtCore.Qt.MouseButton.LeftButton, Modifier.NoModifier, place)
    assert chart.hasFocus() and chart.picked is None and chart.grab().toImage() == plain


def test_the_frame_of_a_bar_covers_neither_its_name_nor_its_count():
    view = controls.ChartView("categories")
    view.resize(320, 140)
    view.set_bars([dict(value="cafe", count=2400), dict(value="bar", count=12)])
    view.show()
    view.activateWindow()
    _flush()
    view.setFocus(Reason.TabFocusReason)
    framed = view.grab().toImage()
    view.clearFocus()
    plain, (label, count) = view.grab().toImage(), view._bar_columns()
    row = [(x, y) for x in range(view.width()) for y in range(view.row()) if framed.pixel(x, y) != plain.pixel(x, y)]
    assert row and min(x for x, _y in row) >= label - 6 and max(x for x, _y in row) < view.width() - count
    view.close()
    view.deleteLater()


def test_keys_of_the_tile_and_of_the_panel_are_left_to_them(chart):
    for key, modifier in ((Key.Key_Down, Modifier.AltModifier), (Key.Key_Tab, Modifier.NoModifier),
                          (Key.Key_A, Modifier.NoModifier)):
        assert not chart._takes(QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, modifier))


def test_a_choice_that_leaves_no_bar_ends_there(chart):
    chart.picked_changed.connect(lambda _picked: chart.set_bars([]))
    QTest.keyClick(chart, Key.Key_Space)
    assert chart.bars == [] and chart._at is None


def test_the_keyboard_stays_on_its_value_when_the_bars_are_read_again(chart):
    QTest.keyClick(chart, Key.Key_Down)
    chart.set_bars([dict(value="c", count=9), dict(value="a", count=3), dict(value="b", count=1)])
    assert chart._at == 2
    chart.set_bars([dict(value="c", count=9)])
    assert chart._at == 0
    chart.set_bars([])
    QTest.keyClick(chart, Key.Key_Space)  # nothing to choose
    assert chart.picked is None
    chart.set_bars(BARS)
    assert chart._at == 0


def test_shift_and_arrows_select_a_range_of_a_histogram():
    view = controls.ChartView("histogram")
    view.resize(320, 120)
    view.set_bars(BINS)
    view.show()
    view.activateWindow()
    _flush()
    view.setFocus(Reason.TabFocusReason)
    QTest.keyClick(view, Key.Key_Right)
    QTest.keyClick(view, Key.Key_Space)
    assert view.picked == {"low": 1.0, "high": 2.0, "last": False}
    for _press in range(2):
        QTest.keyClick(view, Key.Key_Right, Modifier.ShiftModifier)
    assert view.picked == {"low": 1.0, "high": 4.0, "last": False} and view.highlighted() == [1, 2, 3]
    QTest.keyClick(view, Key.Key_Home, Modifier.ShiftModifier)
    assert view.picked == {"low": 0.0, "high": 2.0, "last": False}
    QTest.keyClick(view, Key.Key_Escape)
    assert view.picked is None
    QTest.keyClick(view, Key.Key_Right, Modifier.ShiftModifier)
    assert view.picked == {"low": 0.0, "high": 2.0, "last": False}  # from the bar it is on, not from the range cleared
    view.close()
    view.deleteLater()


@pytest.mark.parametrize("pulled, key, low, high", [
    ((1, 3), "Key_Right", 1.0, 5.0), ((1, 3), "Key_Left", 1.0, 3.0), ((3, 1), "Key_Left", 0.0, 4.0),
    ((1, 3, 2), "Key_Right", 1.0, 5.0)])
def test_shift_and_arrows_go_on_from_a_range_pulled_with_the_mouse(pulled, key, low, high):
    view = controls.ChartView("histogram")
    view.resize(320, 120)
    view.set_bars(BINS)
    view.show()
    _flush()
    left = QtCore.Qt.MouseButton.LeftButton
    columns = [int((index + 0.5) * view.width() / len(BINS)) for index in pulled]
    low_on_it = next(y for y in range(view.height(), 0, -1) if view.bar_at(QtCore.QPointF(columns[0], y)) == pulled[0])
    places = [QtCore.QPoint(x, low_on_it - 2) for x in columns]
    QTest.mousePress(view, left, Modifier.NoModifier, places[0])
    for place in places[1:]:
        QtWidgets.QApplication.sendEvent(view, QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseMove, QtCore.QPointF(place), QtCore.QPointF(view.mapToGlobal(place)), left, left,
            Modifier.NoModifier))
    QTest.mouseRelease(view, left, Modifier.NoModifier, places[-1])
    assert (view.picked["low"], view.picked["high"]) == (1.0, 4.0)
    QTest.keyClick(view, getattr(Key, key), Modifier.ShiftModifier)
    assert (view.picked["low"], view.picked["high"]) == (low, high)
    view.close()
    view.deleteLater()


def test_the_bar_the_keyboard_goes_to_is_scrolled_into_view():
    host = QtWidgets.QWidget()
    area = QtWidgets.QScrollArea()
    QtWidgets.QVBoxLayout(host).addWidget(area)
    area.setWidgetResizable(True)
    body = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(body)
    view = controls.ChartView("categories")
    view.set_bars([dict(value=str(index), count=1) for index in range(12)])
    column.addWidget(view)
    area.setWidget(body)
    host.resize(300, 150)
    host.show()
    host.activateWindow()
    _flush()
    view.setFocus(Reason.TabFocusReason)
    for key in (Key.Key_End, Key.Key_Home):
        QTest.keyClick(view, key)
        place = view._frame_of(view._at)
        top = view.mapTo(area.viewport(), place.topLeft().toPoint()).y()
        assert 0 <= top and top + place.height() <= area.viewport().height() + 1, key
    assert area.verticalScrollBar().maximum() > 0
    host.close()
    host.deleteLater()


# --- what is said -------------------------------------------------------------------------


def test_every_stop_of_a_panel_has_a_name_that_says_its_row(window):
    for stop in _tabbed(window.before)[:-1]:
        row = next(row for row_id, row in window.tab._rows.items()
                   if stop in window.tab._views[row_id] or window.tab._views[row_id][3].isAncestorOf(stop))
        assert row["title"] in stop.accessibleName(), stop.objectName()
    stars = window.tab.control("m1.w2")
    assert stars.low.accessibleName() != stars.high.accessibleName()
    assert "Names" in window.tab.control("m1.w3").field.popup.buttons[0].accessibleName()


def test_a_chart_says_its_bars_the_one_the_keyboard_is_on_and_the_choice(window):
    chart = window.tab.control("m1.w4").chart
    assert chart.accessibleName() == "Bars"
    assert "a · 4; b · 2; others · 1" in chart.accessibleDescription()
    chart.setFocus(Reason.TabFocusReason)
    assert chart.accessibleName() == "a · 4 · Bars"
    QTest.keyClick(chart, Key.Key_Space)
    assert chart.accessibleName() == "a · 4, chosen · Bars"


def test_the_statistics_are_said_and_copied_without_the_mouse():
    table = controls.SummaryTable()
    table.set_rows([("Mean", "3"), ("Sum", "9")])
    table.show()
    assert table.accessibleDescription() == "Mean · 3; Sum · 9"
    assert table.focusPolicy() == Policy.TabFocus  # framed whenever it has the keyboard: never after a click
    QtWidgets.QApplication.clipboard().setText("")
    QTest.keyClick(table, Key.Key_C, Modifier.ControlModifier)
    assert QtWidgets.QApplication.clipboard().text() == "Mean\t3\nSum\t9"
    table.set_rows([])
    QTest.keyClick(table, Key.Key_C, Modifier.ControlModifier)
    assert QtWidgets.QApplication.clipboard().text() == "Mean\t3\nSum\t9"  # nothing to copy empties nothing
    table.close()
    table.deleteLater()


# --- Undo ---------------------------------------------------------------------------------


def _sent(widget, code, modifiers=Modifier.NoModifier, held=False):
    """Whether ``widget`` keeps a key for itself: what Qt asks before it runs a shortcut."""
    event = QtGui.QKeyEvent(QtCore.QEvent.Type.ShortcutOverride, code, modifiers, "", held)
    event.ignore()
    QtWidgets.QApplication.sendEvent(widget, event)
    return event.isAccepted()


def _claims(field, key=QtGui.QKeySequence.StandardKey.Undo, held=False):
    """Whether ``field`` keeps Undo for itself."""
    sequence = QtGui.QKeySequence(key)[0]
    if hasattr(sequence, "key"):
        code, modifiers = sequence.key(), sequence.keyboardModifiers()
    else:
        mask = int(QtCore.Qt.KeyboardModifierMask)
        code, modifiers = sequence & ~mask, QtCore.Qt.KeyboardModifiers(sequence & mask)
    return _sent(field, code, modifiers, held)


def test_undo_in_a_number_box_is_its_own_only_while_something_is_typed(window):
    box = window.tab.control("m1.w2").low
    box.setFocus()
    assert not _claims(box)
    box.selectAll()
    QTest.keyClicks(box, "3")
    assert _claims(box) and _claims(box, REDO) and not box.leaves_redo()
    QTest.keyClick(box, Key.Key_Return)
    assert box.value() == 3 and not _claims(box)  # applied: Undo takes back the filter
    assert not _claims(box, REDO) and box.leaves_redo()


def test_undo_in_a_number_box_goes_through_all_that_was_typed_before_the_filter(window):
    """Typed back to the value that filters, or taken back to it halfway, the number is still being typed."""
    box = window.tab.control("m1.w2").low
    start = box.text()
    box.setFocus()
    for typed in ("3", start):
        box.selectAll()
        QTest.keyClicks(box, typed)
    assert box.text() == start and _claims(box) and not box.leaves_redo()
    for _press in range(20):
        if not _claims(box):
            break
        QTest.keyClick(box, Key.Key_Z, Modifier.ControlModifier)
    assert box.text() == start and not box.lineEdit().isUndoAvailable() and _claims(box, REDO)


def test_a_number_applied_as_its_box_is_left_is_taken_back_with_the_filter(window):
    control = window.tab.control("m1.w2")
    control.low.setFocus()
    control.low.selectAll()
    QTest.keyClicks(control.low, "3")
    control.high.setFocus()
    control.low.setFocus()
    assert control.low.value() == 3 and control.low.text() == "3"
    assert not _claims(control.low) and control.low.leaves_redo()


@pytest.mark.parametrize("reason", ["ActiveWindowFocusReason", "PopupFocusReason"])
def test_what_is_typed_in_a_number_is_still_its_own_after_another_window(window, reason):
    """Another window looked at, then Ctrl+Z: the filter before went away, and the number typed stayed."""
    box = window.tab.control("m1.w2").low
    start = box.text()
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, "3")
    for kind in (QtCore.QEvent.Type.FocusOut, QtCore.QEvent.Type.FocusIn):
        QtWidgets.QApplication.sendEvent(box, QtGui.QFocusEvent(kind, getattr(Reason, reason)))
    assert _claims(box)
    while _claims(box):
        QTest.keyClick(box, Key.Key_Z, Modifier.ControlModifier)
    assert box.text() == start


def test_a_typing_taken_back_is_not_done_again_once_the_number_is_left(window):
    """Typed, taken back, then the filter taken back: Ctrl+Y wrote the number again instead of the filter."""
    control = window.tab.control("m1.w2")
    control.low.setFocus()
    control.low.selectAll()
    QTest.keyClicks(control.low, "3")
    while _claims(control.low):
        QTest.keyClick(control.low, Key.Key_Z, Modifier.ControlModifier)
    assert _claims(control.low, REDO)
    control.high.setFocus()
    control.low.setFocus()
    assert not _claims(control.low, REDO) and control.low.leaves_redo()


def test_the_unit_written_after_a_number_is_not_a_typing():
    box = controls.NumberBox()
    box.setSuffix(" m")
    box.setValue(3)
    box.show()
    assert not _claims(box) and box.leaves_redo()
    box.close()
    box.deleteLater()


def test_undo_held_down_stops_at_what_was_typed(window):
    """Held, it emptied the field, then went on and took back one filter after the other."""
    search = window.tab.control("m1.w3").search
    assert _claims(search, held=True) and _claims(window.tab.control("m1.w2").low, held=True)


def test_undo_in_the_search_of_a_list_is_its_own_only_while_it_has_a_typing(window):
    search = window.tab.control("m1.w3").search
    assert not _claims(search) and search.leaves_redo()
    search.insert("a")
    assert _claims(search) and not search.leaves_redo()


def test_a_search_opened_again_has_nothing_typed():
    """Emptied, its list closed and opened again: Ctrl+Z wrote the search of before, not the filter before."""
    search = controls.SearchField()
    search.show()
    search.insert("a")
    search.clear()
    assert _claims(search)
    search.hide()
    said = []
    search.textChanged.connect(said.append)
    search.show()
    assert not _claims(search) and search.leaves_redo() and not said
    search.close()
    search.deleteLater()


@pytest.mark.parametrize("made", ["number", "search", "list"])
def test_an_event_that_comes_after_a_field_is_freed_is_let_go(made):
    """Seen once in thirty runs under PyQt5: the garbage collector had freed the list of a field, Qt still sent it an
    event, and the RuntimeError of the bindings, in a method Qt calls, ended the program."""
    field = importlib.import_module(support.PKG + ".ui.widgets.check_field").CheckField(None, "field", "Types")
    widget = {"number": controls.NumberBox, "search": controls.SearchField, "list": lambda: field.popup}[made]()
    importlib.import_module(support.BINDING + ".sip").delete(widget)
    for kind in (QtCore.QEvent.Type.LayoutRequest, QtCore.QEvent.Type.Polish):
        assert widget.event(QtCore.QEvent(kind)) is False


# --- colours and sizes --------------------------------------------------------------------


@pytest.fixture(params=[True, False], ids=["dark", "light"])
def styled(request):
    """The sheet of the dock over the palette of the other theme, that of QGIS."""
    design = importlib.import_module(support.PKG + ".ui.styles.mockup_design")
    root = QtWidgets.QWidget()
    root.setObjectName("dockWidgetContents")
    palette = QtGui.QPalette()
    for role in (QtGui.QPalette.ColorRole.WindowText, QtGui.QPalette.ColorRole.Text):
        palette.setColor(role, QtGui.QColor("#000000" if request.param else "#ffffff"))
    root.setPalette(palette)
    root.setStyleSheet(design.apply_tokens((STYLES / "mockup.qss").read_text(encoding="utf-8"), request.param))
    yield types.SimpleNamespace(root=root, dark=request.param,
                                text=QtGui.QColor(design.tokens(request.param)["fm_text"]))
    root.close()
    root.deleteLater()


def test_what_a_panel_draws_itself_takes_the_text_colour_of_filtermate_not_that_of_qgis(styled):
    chart = controls.ChartView("categories", styled.root)
    chart.setObjectName("widget_agent_chart")
    table = controls.SummaryTable(styled.root)
    table.setObjectName("widget_agent_summary")
    styled.root.show()
    _flush()
    assert chart.palette().text().color() == styled.text and controls.dark_panel(chart) is styled.dark
    assert table.palette().windowText().color() == styled.text


def test_all_and_none_are_24_px_high_and_framed_by_the_keyboard_only(styled):
    row = kinds.get("values").make(dict(id="m1.w1", kind="values", layer_id="L", layer_name="Layer", title="Types",
                                        field="t"), field="t", values=list("abc"))
    control = controls.ValuesControl(row, styled.root)
    QtWidgets.QVBoxLayout(styled.root).addWidget(control)
    styled.root.show()
    styled.root.activateWindow()
    _flush()
    button = control._ticks[0]
    assert button.height() >= 24 and button.width() >= 24
    size = button.sizeHint()

    assert not _framed(button)
    button.setFocus(Reason.TabFocusReason)
    assert _framed(button) and button.sizeHint() == size  # nothing moves around it
    control.values.setFocus()
    button.setFocus(Reason.MouseFocusReason)
    assert not _framed(button)


def test_no_button_of_a_panel_changes_its_size_when_the_keyboard_comes(keyed):
    """The theme gives these a border of 1 px, or none: a frame of 2 px made the button of a setting 36 px wide."""
    keyed.setObjectName("dockWidgetContents")
    keyed.setStyleSheet(importlib.import_module(
        support.PKG + ".ui.styles.style_loader").StyleLoader.load_stylesheet("default"))
    keyed.set_resettable(True)
    keyed.add_widget.show()
    keyed.starters.show()
    keyed.split_button.setText("Split")
    keyed.split_button.show()
    tools = keyed._views["m1.w1"][3].findChild(QtWidgets.QWidget, "widget_module_row_tools")
    tools.show()  # as while the panel is edited
    keyed._views["m1.w1"][3].findChild(QtWidgets.QPushButton, "toolButton_module_row_fold_m1_w1").setEnabled(True)
    _flush()
    buttons = [keyed._views["m1.w1"][0], keyed.reset_button, keyed.add_widget, keyed.split_button,
               *keyed.starters.findChildren(QtWidgets.QPushButton), *tools.findChildren(QtWidgets.QPushButton)]
    assert len(buttons) == 12
    for button in buttons:
        before = button.size(), button.sizeHint()
        button.setFocus(Reason.TabFocusReason)
        _flush()
        assert _framed(button) and (button.size(), button.sizeHint()) == before, button.objectName()
