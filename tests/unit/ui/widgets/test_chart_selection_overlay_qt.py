"""Selection overlays share the total geometry and never become row edits or new chart choices."""
import copy
import importlib

import pytest

from . import test_chart_hosts_qt as hosts
from . import test_module_tab_qt as support

controls = importlib.import_module(support.PKG + ".ui.widgets.row_controls")
QTest = importlib.import_module(support.BINDING + ".QtTest").QTest
Qt = support.QtCore.Qt
real_qt = support.real_qt
tab = hosts.tab
pytestmark = pytest.mark.unit


@pytest.fixture
def chart():
    view = controls.ChartView("categories")
    view.resize(400, 100)
    view.set_bars([dict(value="a", count=4), dict(value="b", count=2)])
    view.show()
    support._APP.processEvents()
    yield view
    view.close()
    view.deleteLater()


def test_category_overlay_changes_only_the_fill_and_restores_the_original_image(chart):
    before = chart.grab().toImage()
    bars, hit = copy.deepcopy(chart.bars), chart.bar_rects()
    chart.set_selection([1, 0])
    assert chart.selected == [1, 0] and chart.bars == bars and chart.bar_rects() == hit
    rects = chart.selection_rects()
    assert rects[0].width() > 0 and rects[1].width() == 0
    selected = chart.grab().toImage()
    assert selected != before
    full = rects[0].center().toPoint()
    assert selected.pixelColor(full).name() == chart.accent.name()
    chart.set_selection(None)
    assert chart.selected is None and chart.selection_rects() == []
    assert chart.grab().toImage() == before


def test_overlay_uses_total_scale_and_keeps_the_chosen_value_outline(chart):
    picked = dict(values=["b"], others=False, named=["a", "b"])
    chart.set_picked(picked)
    chart.set_selection([2, 1])
    first, second = chart.selection_rects()
    assert first.width() == pytest.approx(second.width() * 2)
    assert chart.picked == picked and chart.highlighted() == [1]


def test_vertical_columns_pick_the_category_and_overlay_from_the_baseline(chart):
    chart.shape = "columns"
    before = chart.grab().toImage()
    QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[1].center().toPoint())
    assert chart.picked["values"] == ["b"]
    chart.set_selection([2, 0])
    total, selected = chart.bar_rects()[0], chart.selection_rects()[0]
    assert selected.height() == pytest.approx(total.height() / 2)
    assert selected.bottom() == total.bottom()
    assert chart.grab().toImage() != before


def test_pie_selects_a_slice_and_its_legend_and_repaints_the_overlay(chart):
    chart.shape = "pie"
    chart.set_bars(chart.bars)
    before = chart.grab().toImage()
    circle, _angles, legend = chart._pie_layout()
    point = circle.center().toPoint()
    point.setX(point.x() + int(circle.width() / 4))
    QTest.mouseClick(chart, Qt.MouseButton.LeftButton, pos=point)
    assert chart.picked["values"] == ["a"]
    QTest.mouseClick(chart, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                     pos=legend[1].center().toPoint())
    assert chart.picked["values"] == ["a", "b"]
    chart.clear_pick()
    chart.set_selection([2, 0])
    assert chart.grab().toImage() != before


@pytest.mark.parametrize("shape", ("bars", "columns", "pie", "histogram"))
def test_tooltip_uses_the_bar_under_its_integer_position(chart, monkeypatch, shape):
    chart.shape = shape
    label = "b"
    if shape == "histogram":
        chart.mode = "histogram"
        chart.set_bars([dict(low=0.0, high=1.0, count=4), dict(low=1.0, high=2.0, count=2)])
        label = "1 – 2"
    else:
        chart.set_bars(chart.bars)
    chart.set_selection([1, 1])
    rects = chart._pie_layout()[2] if shape == "pie" else chart.bar_rects()
    pos = rects[1].center().toPoint()
    global_pos = chart.mapToGlobal(pos)
    event = support.QtGui.QHelpEvent(support.QtCore.QEvent.Type.ToolTip, pos, global_pos)
    tooltips = []
    monkeypatch.setattr(controls.QToolTip, "showText", lambda *args: tooltips.append(args))

    assert chart.event(event)
    assert tooltips == [(global_pos, f"<qt>{label} · 1 / 2</qt>", chart)]


def test_histogram_overlay_keeps_total_edges_scale_and_baseline(chart):
    chart.mode = "histogram"
    chart.set_bars([dict(low=0.0, high=1.0, count=4), dict(low=1.0, high=2.0, count=2)])
    hit = chart.bar_rects()
    chart.set_selection([1, 1])
    overlay = chart.selection_rects()
    assert chart.bar_rects() == hit
    assert overlay[0].height() == pytest.approx(hit[0].height() / 4)
    assert overlay[1].height() == pytest.approx(hit[1].height() / 2)
    assert overlay[0].height() == overlay[1].height()
    assert [r.bottom() for r in overlay] == [r.bottom() for r in hit]


def test_new_bars_forget_the_previous_overlay_but_keep_the_numeric_choice(chart):
    chart.set_picked(dict(values=["b"], others=False, named=["a", "b"]))
    chart.set_selection([1, 0])
    chart.set_bars([dict(value="b", count=6)])
    assert chart.selected is None and chart.highlighted() == [0]
    chart.set_selection([1, 2])  # delayed counts from an obsolete layout cannot be drawn
    assert chart.selected is None


def test_silent_clear_cancels_an_active_brush_and_emits_nothing(chart):
    chart.mode = "histogram"
    chart.set_bars([dict(low=0, high=1, count=4), dict(low=1, high=2, count=2)])
    QTest.mousePress(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[0].center().toPoint())
    assert chart.picked
    said = []
    chart.picked_changed.connect(said.append)
    chart.clear_pick()
    QTest.mouseRelease(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[1].center().toPoint())
    assert chart.picked is None and said == []


def test_refreshing_unchanged_totals_during_selection_does_not_interrupt_a_brush(chart):
    chart.mode = "histogram"
    bars = [dict(low=0, high=1, count=4), dict(low=1, high=2, count=2)]
    chart.set_bars(bars)
    QTest.mousePress(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[0].center().toPoint())
    chart.set_bars(copy.deepcopy(bars))  # the 150 ms selected-overlay refresh reuses cached total bars
    chart.set_selection([4, 0])
    QTest.mouseRelease(chart, Qt.MouseButton.LeftButton, pos=chart.bar_rects()[1].center().toPoint())
    assert chart.picked == dict(low=0.0, high=2.0, last=True)


def test_module_host_silently_clears_only_the_requested_layer(tab):
    first = hosts.chart_row("m1.w1")
    second = dict(hosts.chart_row("m1.w2"), layer_id="M")
    tab.set_widgets([first, second])
    choice = dict(values=["a"], others=False, named=["a"])
    for row in (first, second):
        tab.control(row["id"]).chart.set_picked(choice)
    before, picked, changed = tab.widgets(), [], []
    tab.picks_changed.connect(picked.append)
    tab.changed.connect(changed.append)
    tab.clear_picks("L")
    assert tab.picks() == {"m1.w2": choice}
    assert tab.widgets() == before and picked == changed == []


def test_module_host_forwards_overlays_and_notes_to_the_current_control(tab):
    old = tab.control("m1.w1")
    tab.set_selection("m1.w1", [1, 0], "note")
    assert old.chart.selected == [1, 0] and old.note.text() == "note"
    tab.set_widgets([dict(hosts.chart_row("m1.w1"), title="Rebuilt")])
    current = tab.control("m1.w1")
    current.set_bars(hosts.BARS)
    tab.set_selection("m1.w1", [0, 1])
    assert current is not old and current.chart.selected == [0, 1]
    assert old.chart.selected == [1, 0] and not current.note.text()


def test_dashboard_host_forwards_overlays_and_clears_choices_without_row_edits():
    strip_module = importlib.import_module(support.PKG + ".ui.widgets.agent_widgets_strip")
    driver = importlib.import_module(support.PKG + ".ui.controllers.widgets_driver")
    strip = strip_module.WidgetsStrip()
    row = hosts.chart_row("w1")
    strip.set_widgets([row])
    strip.set_bars("w1", hosts.BARS)
    host = driver.DashboardWidgetsHost(strip, lambda: True, lambda *_args: None)
    said = []
    host.picks_changed.connect(said.append)
    strip.cards["w1"].chart.set_picked(dict(values=["a"], others=False, named=["a", "b"]))
    host.set_selection("w1", [1, 0], "note")
    assert strip.cards["w1"].chart.selected == [1, 0] and strip.cards["w1"].note.text() == "note"
    host.clear_picks("L")
    assert host.picks() == {} and said == [] and strip.cards["w1"].widget == row
    strip.deleteLater()


def test_dashboard_options_emit_edits_for_an_existing_widget():
    module = importlib.import_module(support.PKG + ".ui.widgets.agent_widgets_strip")
    card = module.WidgetCard(hosts.chart_row("w1"))
    requested = []
    card.changed.connect(requested.append)
    options = card.findChild(support.QtWidgets.QToolButton, "toolButton_agent_widget_options")
    formats, scopes = [action.menu().actions() for action in options.menu().actions() if action.menu() is not None]
    formats[-1].trigger()
    scopes[1].trigger()
    assert requested[0]["id"] == "w1" and requested[0]["shape"] == "pie"
    assert requested[1]["id"] == "w1" and requested[1]["scope"] == "extent"
    card.deleteLater()


def test_stat_control_shows_and_clears_a_selection_note():
    control = controls.StatControl(dict(kind="stat", id="s1"))
    control.set_selection(note="limited")
    assert control.note.text() == "limited" and not control.note.isHidden()
    control.set_selection()
    assert not control.note.text() and control.note.isHidden()
    control.deleteLater()
