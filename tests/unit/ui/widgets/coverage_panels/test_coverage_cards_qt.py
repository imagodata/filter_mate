# -*- coding: utf-8 -*-
"""The groups of a raster and of a point cloud as the cards of the mockup, on real Qt widgets (no qgis.gui: plain
QGroupBox, which do not fold). What folding does is in tests/qgis_headless/check_coverage_cards.py."""
import importlib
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
_ROOT = pathlib.Path(__file__).resolve().parents[5]
_PKG = "fm_coverage_cards_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets, "qgis.gui": types.ModuleType("qgis.gui")}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for suffix in ("", ".core", ".core.domain", ".ui", ".ui.widgets", ".ui.styles", ".ui.layout",
                       ".ui.widgets.coverage_panels"):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(_ROOT)]
            sys.modules[package.__name__] = package
        for later in ("widgets.selection_strip", "widgets.card_titles", "widgets.segments", "widgets.row_controls",
                      "widgets.bubble_menu", "widgets.coverage_panels.panel_cards", "styles.mockup_design"):
            importlib.import_module(f"{_PKG}.ui.{later}")  # imported when they are first needed, with the real Qt here
        return (app,) + tuple(importlib.import_module(f"{_PKG}.ui.widgets.{name}") for name in (
            "class_rows", "coverage_panels.raster_exploring_panel", "coverage_panels.point_cloud_exploring_panel"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, class_rows, raster, cloud = _load()
CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked


def _gone(widget):
    for timer in widget.findChildren(QtCore.QTimer):
        timer.stop()
    widget._debounce.stop()
    widget.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(widget, QtCore.QEvent.Type.DeferredDelete)


def _band(number, kind="Byte"):
    return types.SimpleNamespace(number=number, name=f"Band {number}", data_type=kind, nodata=None, is_alpha=False)


def _summary(bands=1, classes=(), kind="Byte"):
    return types.SimpleNamespace(
        layer_id="r", layer_name="r", provider="gdal", crs_authid="EPSG:2154", width=10, height=10, pixel_size_x=1.0,
        pixel_size_y=1.0, bands=[_band(number, kind) for number in range(1, bands + 1)], classes=list(classes),
        renderer_type="paletted" if classes else "singlebandgray", renderer_bands={}, is_categorical=bool(classes))


COVER = ((1.0, "Water", "#3b7dd8"), (2.0, "Meadow", "#a6d96a"), (3.0, "Forest", "#1a7f37"))


@pytest.fixture
def raster_panel(monkeypatch):
    with monkeypatch.context() as real:  # the names of the classes FLAIR finds are translated when the panel is built
        real.setitem(sys.modules, "qgis.PyQt.QtCore", QtCore)
        widget = raster.RasterExploringPanel()
    widget._runtime_asked = True
    yield widget
    _gone(widget)


@pytest.fixture
def cloud_panel():
    widget = cloud.PointCloudExploringPanel()
    widget.populate(cloud.PointCloudLayerSummary(
        "lidar", "lidar", "copc", 1000, ("X", "Y", "Z", "Classification"), ((2, 600), (5, 300), (6, 100))))
    yield widget
    _gone(widget)


def shown(panel):
    groups = [panel.layout().itemAt(index).widget() for index in range(panel.layout().count())]
    return [group.objectName() for group in groups if isinstance(group, QtWidgets.QGroupBox) and not group.isHidden()]


def words(panel, key):
    line = panel._cards.segments(key)
    return [line.button(name).text() for name in line.keys()]


def codes(rows, state):
    return [rows.item(row).data(Qt.ItemDataRole.UserRole) for row in range(rows.count())
            if rows.item(row).checkState() == state]


class TestRasterCards:
    def test_one_way_to_choose_is_shown_and_names_the_others(self, raster_panel):
        raster_panel.set_summary(_summary())
        raster_panel.set_cards(True)
        assert shown(raster_panel) == ["mGroupBox_raster_value_range"]
        assert words(raster_panel, "range") == ["Values", "Pipette", "Expression"]
        assert raster_panel._range_group.title() == "Choose"

    def test_a_word_puts_its_group_in_use_as_its_box_did(self, raster_panel):
        raster_panel.set_summary(_summary())
        raster_panel.set_cards(True)
        chosen, changed = [], []
        raster_panel.modeChosen.connect(chosen.append)
        raster_panel.cardChanged.connect(lambda: changed.append(True))
        raster_panel._cards.segments("range").button("expression").click()
        assert shown(raster_panel) == ["mGroupBox_raster_expression"] and raster_panel._expression_group.isChecked()
        assert chosen == ["expression"] and changed
        assert raster_panel._cards.segments("range").current() == "range"  # each line names its own group

    def test_the_bands_come_after_the_choice_and_only_when_there_are_several(self, raster_panel):
        raster_panel.set_cards(True)
        raster_panel.set_summary(_summary(1))
        assert "mGroupBox_raster_bands" not in shown(raster_panel)
        raster_panel.set_summary(_summary(3))
        assert "mGroupBox_raster_bands" in shown(raster_panel) and raster_panel._bands_group.title() == "Bands"

    def test_the_groups_come_back_as_they_were(self, raster_panel):
        raster_panel.set_summary(_summary(3))
        before, titles = shown(raster_panel), [group.title() for group in raster_panel.findChildren(QtWidgets.QGroupBox)]
        raster_panel.set_cards(True)
        raster_panel.set_cards(False)
        assert shown(raster_panel) == before and len(before) == 4
        assert [group.title() for group in raster_panel.findChildren(QtWidgets.QGroupBox)] == titles
        assert raster_panel._cards.segments("range") is None

    def test_the_order_of_the_user_is_the_order_of_the_words(self, raster_panel):
        raster_panel.set_summary(_summary())
        raster_panel.set_cards(True, ("mGroupBox_raster_expression", "mGroupBox_raster_value_range",
                                      "mGroupBox_raster_pipette"))
        assert words(raster_panel, "range") == ["Expression", "Values", "Pipette"]

    def test_the_words_move_while_they_are_shown(self, raster_panel):
        """2026-12-17: the cards stay while EXPLORING is edited; the word that is moved is the same button after."""
        raster_panel.set_summary(_summary())
        raster_panel.order_cards(("mGroupBox_raster_expression",))
        assert raster_panel.card_choices() == {}  # no card, no word to move
        raster_panel.set_cards(True)
        line, choices = raster_panel._cards.segments("range"), raster_panel.card_choices()
        usual = line.keys()
        assert set(choices.values()) == {"mGroupBox_raster_expression", "mGroupBox_raster_value_range",
                                         "mGroupBox_raster_pipette"}
        raster_panel.order_cards(("mGroupBox_raster_expression", "mGroupBox_raster_value_range",
                                  "mGroupBox_raster_pipette"))
        assert line.keys() == ["expression", "range", "pipette"] != usual
        assert raster_panel._cards.segments("range") is line and raster_panel.card_choices() == choices
        raster_panel.order_cards(())
        assert line.keys() == usual and raster_panel.card_choices() == choices

    def test_new_words_are_said_and_moved_ones_are_not(self, raster_panel):
        """2026-12-17: the layout editor holds the words; those of another layer came live in the middle of a session."""
        raster_panel.set_summary(_summary())
        said = []
        raster_panel.cardWordsChanged.connect(lambda: said.append(len(raster_panel.card_choices())))
        raster_panel.set_cards(True)
        assert said == [9]  # three words in each of the three groups, all there when they are said
        raster_panel.order_cards(("mGroupBox_raster_expression", "mGroupBox_raster_value_range",
                                  "mGroupBox_raster_pipette"))
        raster_panel.set_summary(_summary(3))
        assert said == [9]
        raster_panel.set_summary(_summary(1, COVER))  # « Classes » in the place of « Pipette »
        assert said == [9, 9]

    def test_a_land_cover_opens_on_its_classes(self, raster_panel):
        raster_panel.set_cards(True)
        raster_panel.set_summary(_summary(1, COVER))
        assert shown(raster_panel) == ["mGroupBox_raster_pipette"]
        assert words(raster_panel, "pipette") == ["Classes", "Values", "Expression"]
        rows = raster_panel._class_rows
        assert [rows.item(row).data(class_rows.NAME_ROLE) for row in range(rows.count())] == ["Water", "Meadow", "Forest"]

    def test_the_rows_and_the_pipette_are_one_choice(self, raster_panel):
        raster_panel.set_cards(True)
        raster_panel.set_summary(_summary(1, COVER))
        rows = raster_panel._class_rows
        rows.item(2).setCheckState(CHECKED)
        assert sorted(raster_panel.selection().classes) == [3] and raster_panel.class_names() == ["Forest"]
        raster_panel.set_color_sample({1: 1.0})
        assert codes(rows, CHECKED) == [1] and sorted(raster_panel.selection().classes) == [1]
        rows.item(0).setCheckState(UNCHECKED)
        assert raster_panel.selection() is None and raster_panel.class_names() == []

    def test_the_histogram_gives_the_share_of_each_class(self, raster_panel):
        raster_panel.set_summary(_summary(1, COVER))
        counts = [0] * 256
        counts[0], counts[128], counts[255] = 50, 25, 25
        raster_panel.set_histogram(1, counts, 1.0, 3.0)
        rows = raster_panel._class_rows
        assert [rows.item(row).data(class_rows.SAID_ROLE) for row in range(3)] == ["50.0 %", "25.0 %", "25.0 %"]
        assert rows.most() == 50

    def test_nothing_is_drawn_for_an_expression_not_read(self, raster_panel):
        raster_panel.set_summary(_summary())
        raster_panel.set_cards(True)
        raster_panel._cards.segments("range").button("expression").click()
        raster_panel._expression_edit.setPlainText('"r@1" * 2')
        assert raster_panel._expression_histogram.isHidden() and raster_panel._as_quantity_button.isHidden()
        raster_panel.set_histogram(1, [1, 2, 3], 0.0, 10.0, expression='"r@1" * 2')
        assert not raster_panel._expression_histogram.isHidden() and not raster_panel._as_quantity_button.isHidden()

    def test_the_last_pixel_is_said_without_useless_zeros(self, raster_panel):
        raster_panel.set_summary(_summary(kind="Float32"))
        raster_panel.set_cards(True)
        raster_panel.set_pixel_values(0, 0, {1: 148.25})
        assert raster_panel._readout.text() == "148.25"
        raster_panel.set_pixel_values(0, 0, {1: None})
        assert raster_panel._readout.text() == "NoData"

    def test_what_a_group_holds_is_in_one_child(self, raster_panel):
        """QGIS 3.28 shows every child of a group it unfolds: the formula hidden on purpose came back."""
        for group in raster_panel.findChildren(QtWidgets.QGroupBox):
            own = [child for child in group.children() if isinstance(child, QtWidgets.QWidget)]
            assert [child.objectName() for child in own] == ["widget_group_body"]


class TestPointCloudCards:
    def test_one_choice_then_the_rest(self, cloud_panel):
        cloud_panel.set_cards(True)
        assert shown(cloud_panel) == ["mGroupBox_point_cloud_classes", "mGroupBox_point_cloud_height"]
        assert words(cloud_panel, "classes") == ["Classes", "Attributes", "Expression"]
        assert cloud_panel._hag_group.title() == "More options"
        assert cloud_panel._hag_group.isAncestorOf(cloud_panel._apply_tiles_check)
        assert cloud_panel._apply_tiles_check.text() == "The other tiles too"

    def test_the_groups_come_back_as_they_were(self, cloud_panel):
        before = shown(cloud_panel)
        cloud_panel.set_cards(True)
        cloud_panel.set_cards(False)
        assert shown(cloud_panel) == before and cloud_panel._classes_group.title() == "CLASSES"
        assert not cloud_panel._hag_group.isAncestorOf(cloud_panel._apply_tiles_check)
        assert cloud_panel._apply_tiles_check.text() == "Apply to the other tiles of the dataset"

    def test_the_classes_are_named_counted_and_kept_by_a_click(self, cloud_panel):
        cloud_panel.set_cards(True)
        rows = cloud_panel._classes_list
        said = [(rows.item(row).data(class_rows.NAME_ROLE), rows.item(row).data(class_rows.SAID_ROLE))
                for row in range(rows.count())]
        assert said == [("Ground", "600"), ("High vegetation", "300"), ("Building", "100")] and rows.most() == 600
        assert cloud_panel._class_summary_label.text() == "All classes" and cloud_panel.class_names() == []
        rows.item(2).setCheckState(CHECKED)
        assert cloud_panel.checked_class_codes() == [6] and cloud_panel.class_names() == ["Building"]
        assert cloud_panel._class_summary_label.text() == "1 / 3"

    def test_the_classes_take_the_colours_of_the_map(self, cloud_panel):
        rows = cloud_panel._classes_list
        colors = [rows.item(row).data(class_rows.COLOR_ROLE) for row in range(rows.count())]
        assert colors == [class_rows.class_color(code) for code in (2, 5, 6)]
        cloud_panel.set_class_colors({2: "#aa5500", 6: "#ff0000", 9: "#0000ff"})
        assert [rows.item(row).data(class_rows.COLOR_ROLE) for row in range(rows.count())] == [
            "#aa5500", class_rows.class_color(5), "#ff0000"]
        cloud_panel.populate(cloud.PointCloudLayerSummary(  # the statistics again: the legend stays
            "lidar", "lidar", "copc", 1000, ("X", "Y", "Z", "Classification"), ((2, 600), (5, 300), (6, 100))))
        assert rows.item(0).data(class_rows.COLOR_ROLE) == "#aa5500"
        cloud_panel.populate(cloud.PointCloudLayerSummary(  # another cloud: not the legend of the first
            "other", "other", "copc", 1000, ("X", "Y", "Z", "Classification"), ((2, 600),)))
        assert rows.item(0).data(class_rows.COLOR_ROLE) == class_rows.class_color(2)

    def test_the_height_is_a_box_with_its_fields(self, cloud_panel):
        assert not cloud_panel._hag_spin.isEnabled() and cloud_panel.hag_settings() is None
        cloud_panel._hag_available = True
        cloud_panel._hag_check.setChecked(True)
        assert cloud_panel._hag_spin.isEnabled()

    def test_a_cloud_without_classes_opens_on_its_attributes(self):
        panel = cloud.PointCloudExploringPanel()
        panel.set_cards(True)
        panel.populate(cloud.PointCloudLayerSummary("lidar", "lidar", "copc", 1000, ("X", "Y", "Z")))
        try:
            assert not panel.has_classes() and shown(panel)[0] == "mGroupBox_point_cloud_ranges"
            assert words(panel, "ranges") == ["Attributes", "Expression"]
        finally:
            _gone(panel)


class TestClassRows:
    @pytest.fixture
    def rows(self):
        widget = class_rows.ClassRows()
        for code, name, count in ((2, "Ground", 80), (5, "High vegetation", 40), (6, "Building", -1)):
            widget.add(code, name, "#808080", count, str(count) if count >= 0 else "")
        widget.set_most(80)
        widget.settle()
        widget.resize(260, widget.height())
        widget.show()
        _APP.processEvents()
        yield widget
        widget.deleteLater()

    def _click(self, rows, row, button=Qt.MouseButton.LeftButton):
        at = rows.visualItemRect(rows.item(row)).center() + QtCore.QPoint(60, 0)  # on the bar, far from any box
        QtTest.QTest.mouseClick(rows.viewport(), button, Qt.KeyboardModifier.NoModifier, at)

    def test_a_click_anywhere_on_the_row_keeps_it_then_leaves_it(self, rows):
        self._click(rows, 1)
        assert codes(rows, CHECKED) == [5] and rows.any_kept()
        self._click(rows, 1)
        assert codes(rows, CHECKED) == [] and not rows.any_kept()

    def test_another_button_does_nothing(self, rows):
        self._click(rows, 1, Qt.MouseButton.RightButton)
        assert codes(rows, CHECKED) == []

    def test_a_double_click_is_two_clicks(self, rows):
        at = rows.visualItemRect(rows.item(0)).center()
        QtTest.QTest.mouseDClick(rows.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at)
        assert codes(rows, CHECKED) == []

    def test_the_space_bar_keeps_the_row_the_keyboard_is_on(self, rows):
        rows.setCurrentRow(2)
        QtTest.QTest.keyClick(rows, Qt.Key.Key_Space)
        assert codes(rows, CHECKED) == [6]

    def test_a_bar_is_as_long_as_its_share(self, rows):
        assert [rows.share(count) for count in (80, 40, 0, -1, None, 999)] == [1.0, 0.5, 0.0, 0.0, 0.0, 1.0]

    def test_a_screen_reader_says_the_count(self, rows):
        assert rows.item(0).text() == "Ground, 80" and rows.item(2).text() == "Building"

    def test_it_is_as_high_as_its_rows(self, rows):
        assert rows.height() == 3 * class_rows.ROW + 2 * rows.frameWidth()
        rows.clear()
        for code in range(20):
            rows.add(code, str(code), None)
        rows.settle()
        assert rows.height() == class_rows.MOST_ROWS * class_rows.ROW + 2 * rows.frameWidth()
