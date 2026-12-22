"""The look of the widgets of a panel: text sizes, columns of bars and legends, the empty chart, the colours of a pie
without a colour of the map, the histogram of a range, the figures in the language of QGIS."""
import importlib

import pytest

from . import test_module_tab_qt as support

QtCore, QtWidgets = support.QtCore, support.QtWidgets
QtGui = importlib.import_module(support.BINDING + ".QtGui")
QTest = importlib.import_module(support.BINDING + ".QtTest").QTest
controls = importlib.import_module(support.PKG + ".ui.widgets.row_controls")
pytestmark = pytest.mark.unit
NNBSP, NBSP = " ", " "
LONG = "Établissement recevant du public de 1re catégorie"


Locale = QtCore.QLocale
ENGLISH = (Locale.Language.English, Locale.Country.UnitedStates)
FRENCH = (Locale.Language.French, Locale.Country.France)
GERMAN = (Locale.Language.German, Locale.Country.Germany)
ITALIAN = (Locale.Language.Italian, Locale.Country.Italy)
SWISS = (Locale.Language.German, Locale.Country.Switzerland)
ARABIC = (Locale.Language.Arabic, Locale.Country.Egypt)
PERSIAN = (Locale.Language.Persian, Locale.Country.Iran)


@pytest.fixture(autouse=True)
def english():
    """The figures of these tests in English, whatever the language of the machine running them (LC_ALL)."""
    before = Locale()
    Locale.setDefault(Locale(*ENGLISH))
    yield
    Locale.setDefault(before)


@pytest.fixture
def french():
    Locale.setDefault(Locale(*FRENCH))
    yield  # back to English, then to the language of before (english)


def chart(shape="bars", bars=None, width=460, mode="categories"):
    view = controls.ChartView(mode, shape=shape)
    view.resize(width, 120)
    view.set_bars(bars if bars is not None else [dict(value="a", count=40), dict(value="b", count=2)])
    view.show()
    support._APP.processEvents()
    return view


# --- Figures ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value, text", [
    (1234567.891, f"1{NNBSP}234{NNBSP}567.89"), (12.5, "12.5"), (2063090, f"2{NNBSP}063{NNBSP}090"), (0.004, "0.004"),
    (2e-8, "2e-08"), (None, "—"),
])
def test_figures_in_english_are_written_as_before(value, text):
    assert controls.number_text(value) == text


@pytest.mark.parametrize("value, text", [
    (1234567.891, f"1{NNBSP}234{NNBSP}567,89"), (12.5, "12,5"), (2063090, f"2{NNBSP}063{NNBSP}090"), (0.004, "0,004"),
    (1.5e20, "1,5e+20"),
])
def test_figures_take_the_decimal_separator_of_the_language(french, value, text):
    assert controls.number_text(value) == text


def test_the_bounds_of_a_histogram_and_the_statistics_too(french):
    assert controls.short_number(0.35) == "0,35" and controls.short_number(1200) == f"1{NNBSP}200"
    assert controls.short_number(1.2e7) == "1,2e+07"
    assert controls.statistic_text(38364.23, "mean", "number") == f"38{NNBSP}364,23"


@pytest.mark.parametrize("count, total, text", [
    (240, 400, "60"), (1, 400, f"<{NBSP}1"), (2, 400, f"<{NBSP}1"), (4, 400, "1"), (399, 400, "99"),
    (400, 400, "100"), (0, 400, "0"),
])
def test_a_share_is_a_whole_percentage(count, total, text):
    assert controls.share_text(count, total) == text + NBSP + "%"


@pytest.mark.parametrize("text, value", [
    ("1234.5", 1234.5), ("1 234,5", 1234.5), (f"1{NNBSP}234{NBSP}567,25", 1234567.25), ("1,234.5", 1234.5),
    ("1.234,5", 1234.5), ("−3,5", -3.5), ("0,0001", 0.0001), ("2 063 090", 2063090.0), ("", None), ("-", None),
    ("abc", None),
])
def test_a_number_is_read_as_people_type_it(text, value):
    assert controls.parse_number(text) == value


@pytest.mark.parametrize("language, text, value", [
    # The decimal separator of the language is the decimals; its thousands separator once before three digits, the
    # thousands; any sign written twice, the thousands; two signs, the last the decimals; another sign, the decimals.
    (ENGLISH, "1,234", 1234.0), (ENGLISH, "1,500", 1500.0), (ENGLISH, "-1,234", -1234.0), (ENGLISH, "1,5", 1.5),
    (ENGLISH, "1.234", 1.234), (ENGLISH, "0,123", 0.123), (ENGLISH, "1,234,567", 1234567.0),
    (ENGLISH, "1,234.5", 1234.5), (ENGLISH, "12,3456", 12.3456),
    (FRENCH, "1.234", 1.234), (FRENCH, "1,234", 1.234), (FRENCH, "1 234,5", 1234.5), (FRENCH, "1.234.567", 1234567.0),
    (GERMAN, "1.234", 1234.0), (GERMAN, "1.5", 1.5), (GERMAN, "1,5", 1.5), (GERMAN, "0.123", 0.123),
    (GERMAN, "1.234,5", 1234.5), (GERMAN, "1.234.567", 1234567.0), (GERMAN, "1,234", 1.234),
    (ITALIAN, "1.234", 1234.0), (ITALIAN, "1,25", 1.25),
    (SWISS, "1\u2019234", 1234.0), (SWISS, "1'234", 1234.0), (SWISS, "1.5", 1.5), (SWISS, "1,5", 1.5),
    (SWISS, "1\u2019234.5", 1234.5),
])
def test_a_number_is_read_in_the_language_of_qgis(language, text, value):
    Locale.setDefault(Locale(*language))
    assert controls.parse_number(text) == value


@pytest.mark.parametrize("language, text, value", [
    (ENGLISH, "1,234", 1234.0), (ENGLISH, "1,5", 1.5), (ENGLISH, "1.25", 1.25), (FRENCH, "1.234", 1.23),
    (FRENCH, "1,25", 1.25), (GERMAN, "1.234", 1234.0), (GERMAN, "1,25", 1.25), (ITALIAN, "1.234", 1234.0),
    (SWISS, "1\u2019234", 1234.0), (SWISS, "1.25", 1.25),
])
def test_the_bound_a_range_filters_on_is_the_one_typed_in_the_language(language, text, value):
    Locale.setDefault(Locale(*language))
    control = range_box(0.0, 5000.0)  # two decimals in the box
    said = []
    control.changed.connect(said.append)
    control.high.lineEdit().setText(text)
    assert control.flush() and said[-1]["high"] == value
    control.deleteLater()


@pytest.mark.parametrize("language", [ARABIC, PERSIAN])
def test_a_box_reads_its_own_text_in_a_language_without_point_nor_comma(language):
    Locale.setDefault(Locale(*language))
    acceptable = QtGui.QValidator.State.Acceptable
    control = range_box(-1.0, 1.0)
    box = control.low
    for value in (0.5, -0.25, 0.0):
        box.setValue(value)
        text = box.text()
        assert box.validate(text, len(text))[0] == acceptable, text
        assert box.valueFromText(text) == value
    point = Locale().decimalPoint()
    assert point not in ".,"
    for typed in ("0.75", "0" + point + "75", "\u0660" + point + "\u0667\u0665"):  # in Arabic-Indic digits too
        assert box.validate(typed, len(typed))[0] == acceptable, typed
        box.lineEdit().setText(typed)
        box.interpretText()
        assert box.value() == 0.75, typed
    box.setValue(0.5)
    longer = box.text() + "1"  # a digit typed after the text shown
    assert box.validate(longer, len(longer))[0] == acceptable
    control.deleteLater()


def range_box(minimum, maximum, **changes):
    widget = dict(id="m1.w1", kind="range", layer_id="L", layer_name="L", field="f", title="", minimum=minimum,
                  maximum=maximum, low=minimum, high=maximum, integer=False)
    widget.update(changes)
    return controls.RangeControl(widget)


def test_the_bounds_of_a_range_are_written_as_the_figures_of_the_panel():
    control = range_box(15, 2063090, integer=True)
    assert (control.low.text(), control.high.text()) == ("15", f"2{NNBSP}063{NNBSP}090")
    control = range_box(0.0001, 0.9998)  # three decimals in the box: its ends are those of the data
    assert (control.low.text(), control.high.text()) == ("0.0001", "0.9998")
    control.low.setValue(0.25)
    assert control.low.text() == "0.25"  # not 0.250
    control.deleteLater()


@pytest.mark.parametrize("typed", ["0,375", "0.375", " 0,375 "])
def test_a_value_typed_in_french_is_kept_exactly(french, typed):
    control = range_box(0.0001, 0.9998)
    said = []
    control.changed.connect(said.append)
    control.low.lineEdit().setText(typed)
    assert control.flush() and said[-1]["low"] == 0.375
    assert control.low.text() == "0,375" and control.low.value() == 0.375
    control.low.lineEdit().setText(control.low.text())  # what it shows, read again: the same value
    control.low.interpretText()
    assert control.low.value() == 0.375
    control.deleteLater()


def test_a_large_value_typed_with_spaces_and_an_end_shown_stay_what_they_are(french):
    control = range_box(15, 2063090, integer=True)
    control.high.lineEdit().setText(f"1 500{NNBSP}000")
    control.high.interpretText()
    assert control.high.value() == 1500000 and control.high.text() == f"1{NNBSP}500{NNBSP}000"
    control = range_box(0.123456, 10.0)  # two decimals in the box, the end written with four
    assert control.low.text() == "0,1234"  # rounded down: not above the minimum
    control.low.interpretText()
    assert control.low.value() == control.low.minimum() and control.flush() is False
    control.deleteLater()


@pytest.mark.parametrize("language", [ENGLISH, FRENCH, GERMAN])
@pytest.mark.parametrize("minimum, maximum, low, high, integer", [
    (0.123456, 10.0, 0.123456, 10.0, False), (0.123456, 9.876543, 3.3, 7.77, False),
    (-1234.5678, 98765.4321, -1000.25, 5000.5, False), (-1234.56789, 98765.43211, -1234.56789, 98765.43211, False),
    (15, 2063090, 1000, 2000000, True), (1e-5, 1000.0, 1e-5, 1000.0, False), (1e-5, 3e-5, 1.5e-5, 2.5e-5, False),
    (-0.004, 0.004, -0.001, 0.001, False), (1e12, 5e12, 2e12, 3e12, False), (0.125, 0.875, 0.127, 0.5, False),
])
def test_the_ends_of_a_range_are_rounded_outward_and_read_back_unchanged(language, minimum, maximum, low, high,
                                                                          integer):
    Locale.setDefault(Locale(*language))
    control = range_box(minimum, maximum, low=low, high=high, integer=integer)
    shown = (controls.parse_number(control.low.text()), controls.parse_number(control.high.text()))
    if low == minimum:
        assert shown[0] <= minimum, control.low.text()
    if high == maximum:
        assert shown[1] >= maximum, control.high.text()
    assert control.flush() is False  # each box read again as it is: no filter moves
    control.low.setValue(control.low.minimum())
    control.high.setValue(control.high.maximum())
    assert controls.parse_number(control.low.text()) <= minimum <= maximum <= controls.parse_number(control.high.text())
    control.deleteLater()


# --- Charts -------------------------------------------------------------------------------------------------------

def test_labels_and_counts_are_at_the_size_of_the_dock_ticks_smaller():
    view = chart()
    assert view.font().pointSizeF() == QtWidgets.QApplication.font().pointSizeF()
    assert controls.tick_font(view.font()).pointSizeF() == pytest.approx(view.font().pointSizeF() * 0.85)
    view.close()


def test_the_labels_of_bars_take_the_room_of_the_longest_and_the_counts_theirs():
    view = chart(bars=[dict(value="ab", count=9), dict(value="c", count=3)])
    label, count = view._bar_columns()
    assert label == int(460 * 0.25)  # short labels: a quarter of the chart
    assert count == view.fontMetrics().horizontalAdvance("9") + 2
    view.set_bars([dict(value=LONG * 2, count=123456), dict(value="c", count=3)])
    label, count = view._bar_columns()
    assert label == int(460 * 0.55)  # elided beyond
    assert count == view.fontMetrics().horizontalAdvance(controls.number_text(123456)) + 2
    middle = "Commerce de proximité"
    view.set_bars([dict(value=middle, count=60)])
    assert view._bar_columns()[0] == view.fontMetrics().horizontalAdvance(middle) + 8
    assert view._fill_rects()[0].left() == view._bar_columns()[0]
    view.close()


def test_the_counts_of_a_pie_stand_at_the_right_edge_of_its_card_with_their_shares():
    view = chart("pie", bars=[dict(value="oui", count=199), dict(value="non", count=100), dict(value=None, count=1)])
    circle, _angles, legend = view._pie_layout()
    label, count, share = view._legend_columns(view.width() - circle.right() - 8)
    room = view.width() - circle.right() - 8
    assert label >= max(view.fontMetrics().horizontalAdvance(view.label(bar)) for bar in view.bars) + 2
    assert legend[0].width() == 12 + label + 8 + count + 6 + share
    assert abs(legend[0].width() - min(room, controls.LEGEND_MOST)) <= 1  # in a wide tile, not far from the names
    assert view.bar_at(legend[0].center().toPoint()) == 0
    view.grab()  # paints without error
    view.close()


def test_a_narrow_pie_keeps_its_names_and_leaves_out_its_shares_then_its_counts():
    bars = [dict(value=f"{LONG} {index}", count=123456 - index) for index in range(3)] + [dict(value="b", count=7)]
    columns = []
    for width in (460, 300, 230, 180):
        view = chart("pie", bars=bars, width=width)
        circle, _angles, legend = view._pie_layout()
        label, count, share = view._legend_columns(view.width() - circle.right() - 8)
        columns.append((bool(count), bool(share)))
        assert label >= controls.LEGEND_NAME * view.fontMetrics().averageCharWidth(), width
        assert legend[0].width() == 12 + label + (8 + count if count else 0) + (6 + share if share else 0)
        assert legend[0].right() <= view.width(), width
        image = view.grab().toImage()
        ratio = image.devicePixelRatio()
        ground = image.pixelColor(image.width() - 1, 1).name()
        # Everything the legend draws is in its rectangles (they ring a chosen value and take its click).
        drawn = [x for x in range(int(circle.right()) + 2, view.width()) if any(
            image.pixelColor(int(x * ratio), int(y * ratio)).name() != ground
            for y in range(int(legend[0].top()), int(legend[-1].bottom())))]
        assert drawn and max(drawn) <= legend[0].right(), (width, max(drawn), legend[0].right())
        assert view.bar_at(QtCore.QPointF(legend[0].right() - 1, legend[0].center().y())) == 0
        view.close()
    assert columns[0] == (True, True) and columns[-1] == (False, False), columns
    assert columns == sorted(columns, reverse=True) and not columns[2][1], columns  # the shares go first


def test_a_click_on_the_figure_over_a_column_keeps_the_choice():
    bars = [dict(value="oui", count=199), dict(value=None, count=101), dict(value="non", count=5)]
    view = chart("columns", bars=bars)
    rects = view.bar_rects()
    for index, rect in enumerate(rects):
        for y in (0, rect.top() - 2, rect.top() / 2):  # on the figure over a column, or the room over a low one
            assert view.bar_at(QtCore.QPointF(rect.center().x(), y)) == index, (index, y)
    said = []
    view.picked_changed.connect(said.append)
    QTest.mouseClick(view, QtCore.Qt.MouseButton.LeftButton, pos=rects[2].center().toPoint())
    QTest.mouseClick(view, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(int(rects[0].center().x()), 1))
    assert said[-1] is not None and said[-1]["values"] == ["oui"]
    view.close()


def test_columns_are_narrow_to_the_left_with_their_value_over_them():
    bars = [dict(value="oui", count=199), dict(value=None, count=101), dict(value="non", count=5)]
    view = chart("columns", bars=bars)
    rects = view.bar_rects()
    assert all(rect.width() <= 48 for rect in rects) and rects[-1].right() < 3 * controls.COLUMN_STEP
    assert rects[0].top() == view._band() > 0  # the room of the value over the tallest
    label_row = view._band() + controls.HISTOGRAM_HEIGHT + 2
    assert view.bar_at(QtCore.QPointF(rects[1].center().x(), label_row)) == 1
    assert view.bar_at(QtCore.QPointF(3 * controls.COLUMN_STEP + 20, label_row)) is None
    image = view.grab().toImage()
    ratio = image.devicePixelRatio()
    top = rects[0].top() - view._band()
    drawn = [image.pixelColor(int(x * ratio), int(y * ratio))
             for x in range(int(rects[0].left()), int(rects[0].right())) for y in range(int(top), int(rects[0].top()))]
    assert any(color.name() != drawn[0].name() for color in drawn)  # the count is written over its column
    view.close()


def test_an_empty_histogram_says_no_word_on_its_line():
    view = chart(mode="histogram", bars=[])  # a field without a number: the layer may have features
    assert view.height() == view.fontMetrics().height() + 4
    image = view.grab().toImage()
    words = controls.ChartView("categories", shape="bars")
    words.resize(view.size())
    words.set_bars([])
    words.show()
    support._APP.processEvents()
    dash = controls.ChartView("categories", shape="bars")
    dash.resize(view.size())
    dash.set_bars(None)  # "—": what it draws when nothing could be read
    dash.show()
    support._APP.processEvents()
    assert image == dash.grab().toImage() and image != words.grab().toImage()
    for widget in (view, words, dash):
        widget.close()


def test_a_chart_with_no_feature_says_so_on_one_line():
    view = chart(bars=[])
    assert view.height() == view.fontMetrics().height() + 4
    view.set_bars(None)  # not read: no word, the same line
    assert view.height() == view.fontMetrics().height() + 4
    view.set_bars([dict(value="a", count=1)])
    assert view.height() > view.fontMetrics().height() + 4
    fresh = controls.ChartView("categories", shape="pie")
    assert fresh.height() >= 108  # before its first reading, the height of its bars: no jump when they come
    view.close()


def test_a_pie_without_a_colour_of_the_map_keeps_each_value_in_its_slot():
    bars = [dict(value=name, count=10 - index) for index, name in enumerate("abcd")]
    view = chart("pie", bars=bars)
    first = [color.name() for color in view.bar_colors()]
    assert first == list(controls.PIE_COLORS[:4])
    view.set_bars([bars[0], bars[2], dict(value="e", count=1)])  # b and d filtered away, e appears
    assert [color.name() for color in view.bar_colors()] == [first[0], first[2], controls.PIE_COLORS[4]]
    view.set_bars(bars)
    assert [color.name() for color in view.bar_colors()] == first
    view.setStyleSheet("color: #e6e6e6; background-color: #2b2b2b;")
    support._APP.processEvents()
    view.grab()
    assert [color.name() for color in view.bar_colors()] == list(controls.PIE_COLORS_DARK[:4])
    view.close()


def test_a_new_value_takes_the_slot_of_the_value_gone_the_longest():
    names = "abcdefgh"
    view = chart("pie", bars=[dict(value=name, count=1) for name in names])
    first = {name: color.name() for name, color in zip(names, view.bar_colors())}
    view.set_bars([dict(value=name, count=1) for name in names[1:]])  # a goes
    view.bar_colors()
    view.set_bars([dict(value=name, count=1) for name in names[2:] + "x"])  # then b; x comes
    colors = {bar["value"]: color.name() for bar, color in zip(view.bars, view.bar_colors())}
    assert colors["x"] == first["a"] and all(colors[name] == first[name] for name in names[2:])
    view.set_bars([dict(value="b", count=1)])
    assert view.bar_colors()[0].name() == first["b"]  # still known: its colour
    view.close()


@pytest.mark.parametrize("dark", [False, True])
def test_the_slots_of_a_pie_stay_in_its_palette_however_many_values_come(dark):
    view = chart("pie", bars=[])
    if dark:
        view.setStyleSheet("color: #e6e6e6; background-color: #2b2b2b;")
        support._APP.processEvents()
    palette = list(controls.PIE_COLORS_DARK if dark else controls.PIE_COLORS)
    spare = [(QtGui.QColor(color).lighter(140) if dark else QtGui.QColor(color).darker(140)).name()
             for color in palette]
    for batch in range(6):
        values = [f"v{batch}.{index}" for index in range(8)]
        view.set_bars([dict(value=value, count=8 - index) for index, value in enumerate(values)])
        colors = [color.name() for color in view.bar_colors()]
        assert sorted(colors) == sorted(palette), (batch, colors)  # 8 shown: 8 colours of the palette, no two alike
        assert len(view._slots) <= len(values) + 8
    view.set_bars([dict(value=f"w{index}", count=1) for index in range(11)])  # more than a host should give
    colors = [color.name() for color in view.bar_colors()]
    assert len(set(colors)) == 11 and set(colors) <= set(palette + spare)
    assert not {"#000000", "#ffffff"} & set(colors)
    view.set_bars([dict(value="w0", count=1), dict(value="w9", count=1)])
    view.bar_colors()
    assert len(view._slots) <= 2 + 8  # the spare shades are lent while their values are shown only
    view.close()


# --- The histogram of a range ------------------------------------------------------------------------------------

def shown_range(**changes):
    holder = QtWidgets.QWidget()
    layout = QtWidgets.QVBoxLayout(holder)
    control = range_box(0.0, 100.0, **changes)
    control.setParent(holder)
    layout.addWidget(control)
    holder.resize(380, 200)
    holder.show()
    control.set_bars({"counts": [24 - index for index in range(24)], "unknown": [], "outside": 0, "empty": 0})
    support._APP.processEvents()
    return holder, control


def first_bar(histogram):
    rect = histogram._plot_rect()
    image = histogram.grab().toImage()
    ratio = image.devicePixelRatio()
    return image, ratio, rect


def bin_color(histogram, index):
    """The colour in the middle of the bar of bin ``index``, 2 px over the axis."""
    image, ratio, rect = first_bar(histogram)
    width = rect.width() / len(histogram._counts)
    return image.pixelColor(int((rect.left() + (index + 0.5) * width) * ratio), int((rect.bottom() - 2) * ratio)).name()


def test_the_histogram_of_a_range_is_drawn_as_that_of_a_chart():
    holder, control = shown_range(low=50.0)
    histogram = control.histogram
    assert bin_color(histogram, 2) not in (controls.CHART_ACCENT, controls.CHART_MUTED)  # left of the bound: faded
    assert bin_color(histogram, 15) == controls.CHART_ACCENT
    control.set_colors(["#d9783e"] * 24)  # the map gives a colour: the bars take it
    assert bin_color(histogram, 15) == "#d9783e"
    control.set_colors([None] * 24)
    assert histogram.colors is None
    holder.setStyleSheet("color: #e6e6e6; background-color: #2b2b2b;")
    support._APP.processEvents()
    assert bin_color(histogram, 15) == controls.CHART_ACCENT_DARK
    holder.deleteLater()


def test_a_pale_symbol_is_outlined_in_the_histogram_of_a_range():
    holder, control = shown_range()
    histogram = control.histogram
    ground = controls.panel_ground(histogram)
    assert controls.lightness(ground) > 0.9  # a light panel
    edges = {}
    for color in ("#ffffff", "#efefef", "#d9783e"):  # one white or pale symbol, then one seen on the panel
        image = QtGui.QImage(20, 20, QtGui.QImage.Format.Format_ARGB32)
        image.fill(ground)
        painter = QtGui.QPainter(image)
        histogram._paint_bar(painter, QtCore.QRectF(5, 5, 10, 10), QtGui.QColor(color))
        painter.end()
        edges[color] = (image.pixelColor(5, 10).name(), image.pixelColor(10, 10).name())
    assert edges["#ffffff"][1] == "#ffffff" and controls.lightness(QtGui.QColor(edges["#ffffff"][0])) < 0.9
    assert edges["#efefef"][1] == "#efefef" and edges["#efefef"][0] == edges["#ffffff"][0]  # the grey of the chart
    assert edges["#d9783e"] == ("#d9783e", "#d9783e")  # no line
    holder.deleteLater()


def test_the_handle_dragged_is_thicker():
    holder, control = shown_range(low=50.0)
    histogram = control.histogram
    rect = histogram._plot_rect()
    text = histogram.palette().color(QtGui.QPalette.ColorRole.WindowText).name()
    x = rect.left() + controls.x_of(50.0, rect.width(), 0.0, 100.0)

    def dark_columns():
        image = histogram.grab().toImage()
        ratio = image.devicePixelRatio()
        y = int((rect.top() + 1) * ratio)
        return sum(1 for column in range(int((x - 4) * ratio), int((x + 4) * ratio))
                   if image.pixelColor(column, y).name() == text)

    still = dark_columns()
    histogram._drag_handle = controls.LOW_HANDLE
    assert dark_columns() == 2 * still > 0
    histogram._drag_handle = None
    holder.deleteLater()


def test_the_handles_leave_the_first_bar_whole():
    holder, control = shown_range()
    histogram = control.histogram
    image, ratio, rect = first_bar(histogram)
    column = int(rect.left() * ratio)  # the first pixel column of the first bar, under the low handle before
    assert image.pixelColor(column, int((rect.bottom() - 2) * ratio)).name() == controls.CHART_ACCENT
    handle = image.pixelColor(int((rect.left() - 1) * ratio), int((rect.top() + 1) * ratio))
    assert handle.name() == histogram.palette().color(QtGui.QPalette.ColorRole.WindowText).name()
    holder.deleteLater()


# --- In a tile of the panels window (ui/layout/panels_board.py) ---------------------------------------------------

@pytest.mark.parametrize("shape, mode", [("histogram", "histogram"), ("columns", "categories")])
def test_a_histogram_or_columns_draw_smaller_in_a_lower_tile_down_to_their_least(shape, mode):
    bars = [dict(low=0, high=1, count=4), dict(low=1, high=2, count=2)] if mode == "histogram" else None
    view = chart(shape, bars=bars, mode=mode)
    natural = view.height()
    assert view.offer_height(40) == 40 == view.taken_height() and view.height() == natural + 40
    least = controls.LEAST_PLOT - controls.HISTOGRAM_HEIGHT
    assert view.offer_height(-10) == -10 and view.height() == natural - 10
    assert view.offer_height(-1000) == least == view.taken_height() and view.height() == natural + least
    view.grow(40)  # the height the user gave its row: the least is the same, whatever it is
    assert view.offer_height(-1000) == least - 40 and view.height() == natural + least
    view.grow(0)
    assert view.offer_height(0) == 0 and view.height() == natural  # the height of the dock again
    view.deleteLater()


def test_a_pie_draws_smaller_down_to_its_legend_and_bars_never_change():
    view = chart("pie")
    natural = view.height()
    assert view.offer_height(-1000) == controls.LEAST_PIE - 108 and view.height() == controls.LEAST_PIE
    assert view.offer_height(0) == 0 and view.height() == natural
    many = chart("pie", bars=[dict(value=f"v{number}", count=number + 1) for number in range(8)])
    legend = 8 * many.row() + 4
    assert many.offer_height(-1000) == 0 and many.height() == legend  # its legend whole: no smaller
    bars = chart("bars")
    assert bars.offer_height(-50) == 0 and bars.offer_height(50) == 0 and bars.taken_height() == 0
    for one in (view, many, bars):
        one.deleteLater()


def test_the_histogram_of_a_range_draws_smaller_in_a_lower_tile_down_to_its_least():
    holder, control = shown_range()
    histogram = control.histogram
    assert histogram is not None and histogram.height() == controls.RANGE_HISTOGRAM_HEIGHT
    assert control.offer_height(30) == 30 and histogram.height() == controls.RANGE_HISTOGRAM_HEIGHT + 30
    least = controls.RANGE_LEAST_HEIGHT - controls.RANGE_HISTOGRAM_HEIGHT
    assert control.offer_height(-1000) == least and histogram.height() == controls.RANGE_LEAST_HEIGHT
    assert control.offer_height(0) == 0 and histogram.height() == controls.RANGE_HISTOGRAM_HEIGHT
    assert control.unseen_height() == 0  # it hides nothing: a tile laid out by itself is as high as it needs
    holder.deleteLater()


def test_a_pie_drawn_smaller_keeps_its_legend_whole_when_it_has_more_parts():
    """Offered its least with three parts, a fourth part made its legend higher than the pie: cut, with no bar."""
    view = chart("pie", bars=[dict(value=f"v{number}", count=number + 1) for number in range(3)])
    view.offer_height(-1000)
    assert view.height() == max(controls.LEAST_PIE, 3 * view.row() + 4)
    view.set_bars([dict(value=f"v{number}", count=number + 1) for number in range(4)])
    support._APP.processEvents()
    assert view.height() == max(controls.LEAST_PIE, 4 * view.row() + 4) and view.taken_height() == view.offered
    view.deleteLater()


def test_the_height_given_back_to_its_row_never_draws_a_chart_under_its_least():
    view = chart("columns")
    natural = view.height()
    view.grow(40)
    view.offer_height(-1000)
    view.grow(0)  # its row as high as in the dock again, while it is lent to a lower tile
    assert view._plot() == controls.LEAST_PLOT
    assert view.height() == natural + controls.LEAST_PLOT - controls.HISTOGRAM_HEIGHT
    holder, control = shown_range()
    control.grow(40)
    control.offer_height(-1000)
    control.grow(0)
    assert control.histogram.height() == controls.RANGE_LEAST_HEIGHT
    holder.deleteLater()
    view.deleteLater()
