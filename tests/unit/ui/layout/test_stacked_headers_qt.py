# -*- coding: utf-8 -*-
"""The headers stacked with many panels of widgets (ui/layout/stacked_headers.py), on the real sections of a minimal
dock: no title over another, one page that scrolls, and the dock as it was with the other lists of sections."""
import types

import pytest

from . import test_panels_apart_qt as apart
from .test_panels_apart_qt import QtCore, QtGui, QtWidgets

loaded, dock = apart.loaded, apart.dock  # pytest finds its fixtures in this module's names
MORE = [f"module_x{number}" for number in range(12)]


@pytest.fixture
def many(dock, loaded):
    """Twelve panels more, one stack then the other."""
    registry, sections = loaded.sections.REGISTRY, dock.sections
    dark = QtGui.QPixmap(16, 16)
    dark.fill(QtGui.QColor("#123456"))
    sections._dock._icon_manager.get_icon = lambda _name: QtGui.QIcon(dark)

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
    page = many.sections._pages[above]
    assert page.height() >= 50 and many.sections._top_widget(above).height() >= 100
    if below:
        assert many.sections._pages[below].parentWidget().height() >= 100  # what is seen of it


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
    many.sections.scrolled._shower.stop()
    many.sections.scrolled._show_opened()
    header = many.sections.scrolled._header("module_x10")
    top = header.mapTo(many.splitter, QtCore.QPoint(0, 0)).y()
    assert bar.value() > 0 and bar.value() <= top < bar.value() + area.viewport().height()
    many.sections.open_section("exploring")
    many.settle()
    many.sections.scrolled._shower.stop()
    many.sections.scrolled._show_opened()
    header = many.sections._headers["exploring"]
    top = header.mapTo(many.splitter, QtCore.QPoint(0, 0)).y()
    assert bar.value() <= top < bar.value() + area.viewport().height()


def test_the_row_of_tabs_comes_back_with_the_splitter_in_the_dock(many):
    many.fill()
    parent, bottom = many.splitter.parentWidget(), many.splitter.widget(1)
    toolbox = many.sections._toolbox
    limits = [(widget.minimumHeight(), widget.maximumHeight()) for widget in (many.sections.top, bottom, toolbox)]
    for mode in ("stacked", "rails", "stacked", "rail"):
        assert many.sections.set_headers(mode)
        many.settle()
        assert (area_of(many.sections) is not None) == (mode == "stacked")
        assert many.splitter.isVisible()
    assert many.splitter.parentWidget() is parent and parent.layout().indexOf(many.splitter) == 0
    assert [(widget.minimumHeight(), widget.maximumHeight())
            for widget in (many.sections.top, bottom, toolbox)] == limits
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
