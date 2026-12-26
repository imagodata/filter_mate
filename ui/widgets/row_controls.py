# -*- coding: utf-8 -*-
"""Registered Qt controls shared by dashboard cards and the rows of custom tabs.

Controls emit descriptions after a short pause. They never read a project or apply
filters: their host chooses whether and when to apply the emitted state.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from copy import deepcopy
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from html import escape
from math import atan2, ceil, degrees, floor, isfinite, log10
from typing import Any, Callable, Dict, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QLocale, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import (
    QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPainter, QPalette, QPen, QPixmap, QValidator,
)
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:  # QGIS < 3.34.2 (Qt5): QAction is in QtWidgets
    from qgis.PyQt.QtWidgets import QAction
from qgis.PyQt.QtWidgets import (
    QApplication, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QScrollArea, QSizePolicy, QToolTip, QVBoxLayout, QWidget,
)

from ...core.modules.chart_picks import picked_bars
from ...core.modules.choosers import PERIOD, PICK, RECORD, RESULTS
from ...core.modules.raster_filter import band_of
from ...core.modules.widget_types import (
    BARS, CATEGORIES, COLUMNS, COMPARE, DATE, EXTENT, HISTOGRAM, LAS, LAYER, PIE, PIXELS, SEGMENTS, SELECTION,
    SUMMARY, ZONE_VALUES, decimals, summary_keys,
)
from ...core.modules.clicked_object import CLICKED_OBJECT
from ...core.modules.similar_objects import SIMILAR_OBJECTS
from ...core.modules.cloud_cut import CLOUD_CUT
from .coverage_panels.histogram_widget import _GRIP_HEIGHT, HIGH_HANDLE, LOW_HANDLE, RangeHistogramWidget, x_of
from .check_field import CheckField
from .checkable_menu import CheckableMenu
from .class_colors import class_color, format_count
from .class_rows import COLOR_ROLE, ROW as CLASS_ROW, ClassRows
from .tab_chain import KeyedButton, draw_focus, names_joined

APPLY_DELAY_MS = 400
VALUES_LINES = 10  # the values a list shows before it scrolls; a shorter list is as tall as its values
FEW_VALUES = 3  # in view with their boxes; more than that, a field opens them and the panel stays short
_VALUE_ROLE = Qt.ItemDataRole.UserRole
_NAME_ROLE = int(Qt.ItemDataRole.UserRole) + 1  # the value as it reads, without its count
CHART_ROW = 22  # px: a line of horizontal bars, its bar BAR thick in the middle
BAR = 12
TICK_SCALE = 0.85  # the ticks of an axis (the bounds under a histogram, the labels under columns) are small print
COLUMN_STEP = 50  # a column of categories is at most 48 px wide, the columns to the left: three values, three columns
GROUP = "\u202f"  # thousands apart by a narrow no-break space in every language: neither "," nor "." is misread
# The colours of a chart the map gives none: on a light panel, and on a dark one (grey figures on #5f5f5f could not
# be read there).
CHART_ACCENT, CHART_MUTED = "#2f6db5", "#5f5f5f"
CHART_ACCENT_DARK, CHART_MUTED_DARK = "#5b9bdf", "#a3a3a3"
# The slices of a pie the map gives no colour, on a light panel and on a dark one, slot by slot: a value keeps the slot
# it was first seen with while its chart lives, whatever a filter leaves of the others.
PIE_COLORS = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
PIE_COLORS_DARK = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
VALUE_DOT = 10  # the dot of a value drawn in the colour the map gives it
# A colour whose lightness is this close to the background's is outlined: a pale category stays a bar one can see.
FAINT_CONTRAST = 0.16
LEGEND_MOST = 220  # px: the legend of a pie in a wide tile, its counts not far from their names
LEGEND_NAME = 9  # the average characters of a name of the legend of a pie it keeps before its counts and shares
HISTOGRAM_HEIGHT = 48
RANGE_HISTOGRAM_HEIGHT = HISTOGRAM_HEIGHT + 11
# In a tile lower than they need (ui/layout/panels_board.py), what draws smaller draws so down to these, then scrolls
LEAST_PLOT = 24  # px: the bars of a histogram or of columns, at their tallest
LEAST_PIE = 64  # px: a pie, its legend beside it whole
RANGE_LEAST_HEIGHT = LEAST_PLOT + 11  # px: the histogram of a range, its handles under it
RANGE_HISTOGRAM_MIN_WIDTH = 60
# The keys that go from bar to bar in a chart, and those that choose the one they are on
BEFORE, AFTER = (Qt.Key.Key_Left, Qt.Key.Key_Up), (Qt.Key.Key_Right, Qt.Key.Key_Down)
ENDS, CHOOSE = (Qt.Key.Key_Home, Qt.Key.Key_End), (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


def chart_formats():
    return ((BARS, _tr("Horizontal bars")), (COLUMNS, _tr("Vertical bars")),
            (HISTOGRAM, _tr("Histogram")), (PIE, _tr("Pie chart")))


def summary_scopes():
    return ((SELECTION, _tr("Follow selection")), (EXTENT, _tr("Map extent")),
            (LAYER, _tr("Entire filtered layer")))


def value_text(value: Any) -> str:
    return _tr("(empty)") if value is None else str(value)


def class_labels(codes) -> Dict[Any, Tuple[str, str]]:
    """``{code: (name, tooltip)}`` of classes of LiDAR points: Building, and its code 6 in the tooltip; with its code in
    the name too when two classes of the list bear the same (Reserved)."""
    from ...adapters.qgis.point_cloud_classes import class_name
    names = {code: class_name(code) for code in codes}
    borne = Counter(names.values())
    return {code: (name if borne[name] == 1 else f"{name} ({code})", f"{name} ({code})") for code, name in names.items()}


def _decimals(text: str) -> str:
    """``text``, a number written with "." before its decimals, with the decimal separator of the language of QGIS
    (``QLocale()``, which QGIS sets to the user's): 3,5 in French."""
    point = QLocale().decimalPoint()
    return text.replace(".", point) if point and point != "." else text


def number_text(value: Optional[float]) -> str:
    """A figure as a panel shows it: thousands apart, and the decimals it needs (12, 12.5, 3.33, 0.004), never 12.00
    nor 0.00 for 0.004: two decimals from 1 on, three significant digits below. « ≈ 300 000 » for what PostgreSQL only
    estimates (``feature_count.Estimate``)."""
    if value is None or not isfinite(value):
        return "—"
    if getattr(value, "estimated", False) is True:
        return "≈\u00a0" + number_text(float(value))
    if float(value).is_integer() and abs(value) < 1e15:
        return f"{int(value):,}".replace(",", GROUP)
    size = abs(value)
    if size >= 1e15 or size < 1e-6:
        return _decimals(f"{value:.3g}")
    places = 2 if size >= 1 else min(8, 2 - floor(log10(size)))
    return _decimals(f"{value:,.{places}f}".rstrip("0").rstrip(".").replace(",", GROUP))


def share_text(count: float, total: float) -> str:
    """The share of ``count`` in ``total``, a whole percentage: never 0 % for a few nor 100 % for nearly all."""
    if total <= 0:
        return ""
    if count >= total:
        return "100\u00a0%"
    if count <= 0:
        return "0\u00a0%"
    share = 100.0 * count / total
    return "<\u00a01\u00a0%" if share < 1 else f"{min(99, round(share))}\u00a0%"


def box_text(value: float, places: int) -> str:
    """A bound of a range as its box writes it: as the figures of a panel (thousands apart, the decimal separator of
    the language), with ``places`` decimals at most, never the zeros after the last digit (0.5, not 0.500)."""
    text = f"{value:,.{max(0, places)}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text == "-0":
        text = "0"
    return _decimals(text.replace(",", GROUP))


def _separators() -> Tuple[str, str, str]:
    """The decimal separator and the thousands separator of the language of QGIS (``QLocale()``: "٫" and "٬" in
    Arabic, "." and "’" in Swiss German), and every sign a number may be written apart with."""
    locale = QLocale()
    point, group = locale.decimalPoint(), locale.groupSeparator()
    signs = {".", ","} | {sign for sign in (point, group) if sign and not sign.isspace()}
    if group in ("\u2019", "'"):
        signs |= {"\u2019", "'"}  # the apostrophe typed for the one printed
    return point, group, "".join(sorted(signs))


def _minus(text: str) -> str:
    """``text`` with its minus and plus signs as Python reads them (as typed, as printed, as the language writes)."""
    locale = QLocale()
    for sign, plain in ((locale.negativeSign(), "-"), (locale.positiveSign(), "+"), ("\u2212", "-")):
        if sign and sign not in "-+":
            text = text.replace(sign, plain)
    return "".join(char for char in text if unicodedata.category(char) != "Cf")  # marks of direction


def parse_number(text: str) -> Optional[float]:
    """The number a person typed in a box, None if it is none. Spaces of any kind between the thousands. The decimal
    separator of the language is always the decimals. One thousands separator of the language before three digits
    (1,234 in English, 1.234 in German) is the thousands; one sign written several times (1,234,567) too; two signs
    written: the last one is the decimals. Any other single "," or "." is the decimals (1.5 in French)."""
    point, group, signs = _separators()
    bare = _minus("".join(char for char in str(text) if not char.isspace()))
    found = [char for char in bare if char in signs]
    decimal = found[-1] if len(set(found)) > 1 else None
    if len(found) == 1 and found[0] != point:
        thousands = re.fullmatch(r"[-+]?(\d{1,3})\D\d{3}", bare)
        # 0.123 has no thousands, whatever the language
        grouped = (found[0] == group or {found[0], group} <= {"\u2019", "'"}) and thousands and int(thousands[1])
        decimal = None if grouped else found[0]
    elif len(found) == 1:
        decimal = point
    if decimal is not None:
        head, _decimal, tail = bare.rpartition(decimal)
        bare = "".join(char for char in head if char not in signs) + "." + tail
    else:
        bare = "".join(char for char in bare if char not in signs)
    try:
        number = float(bare)
    except ValueError:
        return None
    return number if isfinite(number) else None


def lightness(color: QColor) -> float:
    """The perceived lightness of a colour, 0 (black) to 1 (white)."""
    return (0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()) / 255.0


def shades(color: QColor, count: int):
    """``count`` shades of one colour, from itself towards pale (towards dark for a pale colour): the slices of a
    pie whose layer has a single colour stay told apart, and stay its colour."""
    hue, saturation, light, _alpha = color.getHslF()
    end = 0.88 if light < 0.62 else 0.25
    result = []
    for index in range(count):
        step = index / count if count > 1 else 0.0
        shade = QColor()
        shade.setHslF(max(0.0, hue), saturation, light + (end - light) * step)
        result.append(shade)
    return result


def value_dot(color: Optional[str], ratio: float = 1.0) -> QIcon:
    """A round dot of ``color``; an empty icon of the same size without one, so that the texts stay aligned."""
    size = max(1, int(round(VALUE_DOT * ratio)))
    pixmap = QPixmap(size, size)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    if color:
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(color)
        painter.setBrush(fill)
        painter.setPen(QPen(fill.darker(130), 1))
        painter.drawEllipse(QRectF(0.5, 0.5, VALUE_DOT - 1, VALUE_DOT - 1))
        painter.end()
    return QIcon(pixmap)


def short_number(value: float) -> str:
    """A bound of a histogram, short: 1 200, 0.35, 1.2e+07."""
    if abs(value) >= 1e7:
        return _decimals(f"{value:.2g}")
    if float(value).is_integer():
        return f"{int(value):,}".replace(",", GROUP)
    return _decimals(f"{value:.3g}")


def dark_panel(widget: QWidget) -> bool:
    """Whether ``widget`` stands on a dark panel: told by its text, which a style sheet always sets, while the
    background may be that of a parent."""
    return lightness(widget.palette().text().color()) > 0.6


def panel_ground(widget: QWidget) -> QColor:
    """The colour of the panel ``widget`` is drawn on (that of its palette, unless a parent paints another one)."""
    window = widget.palette().window().color()
    dark = dark_panel(widget)
    if (lightness(window) < 0.5) != dark:  # the palette does not hold the background a parent paints
        return QColor("#2b2b2b" if dark else "#ffffff")
    return window


def tick_font(font: QFont) -> QFont:
    """``font`` at the size of the ticks of an axis."""
    small = QFont(font)
    if small.pointSizeF() > 0:
        small.setPointSizeF(small.pointSizeF() * TICK_SCALE)
    elif small.pixelSize() > 0:
        small.setPixelSize(max(1, round(small.pixelSize() * TICK_SCALE)))
    return small


def _nothing_typed(line: QLineEdit) -> bool:
    """Whether ``line`` has no typing to take back or to do again: Undo and Redo are for the filter."""
    return not line.isUndoAvailable() and not line.isRedoAvailable()


def leaves_undo(event, line: QLineEdit) -> bool:
    """Whether ``event`` is Undo or Redo claimed by a field that has nothing of it to do: ``line`` takes both keys
    even then, and Ctrl+Z in a field just applied did nothing instead of taking back the filter."""
    if event.type() != QEvent.Type.ShortcutOverride or event.isAutoRepeat():
        return False  # held down, the key takes back what is typed, then stops: it does not go on with the filters
    if event.matches(QKeySequence.StandardKey.Undo):
        return not line.isUndoAvailable()
    return event.matches(QKeySequence.StandardKey.Redo) and _nothing_typed(line)


class ChartView(QWidget):
    """Clickable categorical bars and slices, and a brushable vertical histogram.

    With the keyboard: the arrows, Home and End go from bar to bar, Space (or Enter) chooses the one they are on as a
    click does, Ctrl+Space adds or removes it, Shift+arrows extend the range of a histogram, Escape clears.
    """

    picked_changed = pyqtSignal(object)

    def __init__(self, mode: str, parent=None, *, shape: str = BARS) -> None:
        super().__init__(parent)
        self.mode = mode
        self.shape = shape
        self.bars = []
        self.colors = None  # the colour the map draws each bar with (None: none); None: the colours of the chart
        self.picked = None
        self.selected = None
        self._brush = self._brush_before = None
        self._brush_moved = False
        self.accent = QColor(CHART_ACCENT)
        self.muted = QColor(CHART_MUTED)
        self.read = None  # what the bars were read as: None not yet, False not readable, True read (maybe none)
        self._slots = {}  # value -> [slot of the pie colours, when it was last shown]: see _slot_colors
        self._clock = 0
        # The height a tile of the panels window offers beyond what the chart needs (ui/layout/panels_board.py): a
        # histogram, columns, a pie draw larger in it. 0 in the dock and in the columns: nothing changes there.
        self.offered = 0
        self._asked = 0  # what a tile offered it (offer_height); ``offered`` is that, never under what it draws in
        self.grown = 0  # the height the user gave it in a layout session, wherever it is shown (``grow``)
        # Labels and counts at the size of the text of the dock; the ticks of an axis smaller (tick_font).
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.name = ""  # that of its row, for a screen reader
        self._at = None  # the bar the keyboard is on
        self._from = None  # the bar of a histogram a range extended by Shift+arrows starts at
        self._framed = True  # the bar the keyboard is on is framed: not after a click, which shows its own choice
        self.setMouseTracking(True)
        self.setToolTip((_tr("Click: select on the map · Ctrl+click: add or remove · Esc: clear") if mode == CATEGORIES
                         else _tr("Click or drag: select on the map · Esc: clear")) + "\n" + self._keys_said())
        self._fit()
        self._describe()

    def row(self) -> int:
        return max(CHART_ROW, self.fontMetrics().height() + 6)

    def grows(self) -> bool:
        """Whether a taller chart draws larger: a histogram, columns, a pie. Bars keep their thickness, and show
        every value already: they do not stretch."""
        return not (self.mode == CATEGORIES and self.shape == BARS)

    def offer_height(self, extra: int) -> int:
        """Draw ``extra`` pixels taller than it needs (the tile it is shown in is that much higher), or smaller when
        ``extra`` is less than 0 (a lower tile), down to what still draws well (``LEAST_PLOT``, ``LEAST_PIE``); the
        pixels it takes, less than 0 when it gives some. None for bars: they keep their thickness."""
        self._asked = int(extra)
        offered = max(self._asked, self._least_offer()) if self.grows() else 0
        if offered != self.offered:
            self.offered = offered
            self._fit()
            self.update()
        return offered

    def _least_offer(self) -> int:
        """The least it is offered: what makes it draw at its least height, whatever the user gave it."""
        if self.mode == CATEGORIES and self.shape == PIE:
            legend = len(self.bars) * self.row() + 4
            return min(0, max(LEAST_PIE, legend) - max(108, legend) - self.grown)
        return min(0, LEAST_PLOT - HISTOGRAM_HEIGHT - self.grown)

    def taken_height(self) -> int:
        return self.offered if self.bars or self.read is None else 0  # nothing to draw: one line (_fit)

    def grow(self, extra: int) -> int:
        """Draw ``extra`` pixels taller, whatever a tile offers beside it: the height the user gave it (``height`` of
        its row). The pixels it takes: none for bars."""
        grown = max(0, int(extra)) if self.grows() else 0
        if grown != self.grown:
            self.grown = grown
            self._fit()
            self.update()
        return grown

    def _plot(self) -> float:
        """The height of the bars of a histogram or of columns, at their tallest."""
        return HISTOGRAM_HEIGHT + self.grown + self.offered

    def set_bars(self, bars) -> None:
        self.read = bars is not None
        bars = list(bars or [])
        if bars != self.bars:
            self._brush = self._brush_before = None  # changed bins may no longer match the held mouse indices
            self.colors = None  # they were those of the bars of before, in their order
            self._at, self._from = self._same_bar(bars), None
        self.bars = bars
        self.selected = None  # selected counts belong to the preceding total layout until supplied again
        if self._at is None and bars and self._framed and self.hasFocus():
            self._at = self._first()  # reached by Tab before it was read
        self._fit()
        self._describe()
        self.update()

    def set_colors(self, colors) -> None:
        """The colour the map draws each bar with, in the order of the bars (``"#rrggbb"``, None for a bar the map
        gives no clear colour); None, or a list of another length: the colours of the chart itself."""
        colors = list(colors) if colors is not None and len(colors) == len(self.bars) else None
        if colors is not None and not any(colors):
            colors = None
        if colors != self.colors:
            self.colors = colors
            self.update()

    def bar_colors(self):
        """The colour each bar is drawn in, opaque: the map's where it gives one, else the chart's own.

        Without a colour of the map: the accent (the colours of PIE_COLORS for a pie, each value in the slot it was
        first seen with), grey for the other values. With some: a bar the map gives none is grey. A pie whose slices
        would all be one colour (a layer drawn with a single symbol) is drawn in shades of it.
        """
        self._theme()
        pie = self.mode == CATEGORIES and self.shape == PIE
        given = self.colors or [None] * len(self.bars)
        known = [color for color, bar in zip(given, self.bars) if color and not bar.get("others")]
        result = []
        if not known:
            slots = iter(self._slot_colors([bar.get("value") for bar in self.bars if not bar.get("others")])
                         if pie else [])
            for bar in self.bars:
                if bar.get("others"):
                    result.append(QColor(self.muted))
                elif pie:
                    result.append(next(slots))
                else:
                    result.append(QColor(self.accent))
            return result
        named = [index for index, bar in enumerate(self.bars) if not bar.get("others")]
        if pie and len(set(known)) == 1 and len(known) == len(named) > 1:
            tints = dict(zip(named, shades(QColor(known[0]), len(named))))
            return [tints.get(index, QColor(self.muted)) for index in range(len(self.bars))]
        greys = 0
        for color, bar in zip(given, self.bars):
            if color and not bar.get("others"):
                result.append(QColor(color))
            elif pie:
                result.append(QColor.fromHsv(0, 0, ((175, 120, 150, 95) if self._dark()
                                                    else (95, 150, 120, 175))[greys % 4]))  # greys told apart
                greys += 1
            else:
                result.append(QColor(self.muted))
        return result

    def _slot_colors(self, values) -> list:
        """The colour of the slice of each of ``values``, the values shown, without a colour of the map: that of its
        slot of PIE_COLORS, kept while the chart knows the value (a filter that leaves out other values does not
        recolour it). A new value takes a free slot, else the slot of the value absent for the longest time: two
        values shown together never share a colour, and the chart knows 8 values besides those it shows, no more.
        Past 8 values shown at once (a host that gives more than MAX_BARS), the slots come round once more a shade
        apart, lent only while the value is shown; past 16, a shade is shared."""
        count = len(PIE_COLORS)
        keys = [(type(value).__name__, repr(value)) for value in values]  # repr: a NaN is one key, 1 and True two
        shown = set(keys)
        self._clock += 1
        for key in [key for key, (slot, _seen) in self._slots.items() if slot >= count and key not in shown]:
            del self._slots[key]
        for key in keys:
            if key in self._slots:
                self._slots[key][1] = self._clock
        for key in keys:
            if key in self._slots:
                continue
            held = {slot for slot, _seen in self._slots.values()}
            absent = sorted((seen, slot, other) for other, (slot, seen) in self._slots.items()
                            if other not in shown and slot < count)
            if len(held & set(range(count))) < count:
                slot = min(set(range(count)) - held)
            elif absent:
                slot = absent[0][1]
                del self._slots[absent[0][2]]
            elif len(held) < 2 * count:
                slot = min(set(range(count, 2 * count)) - held)
            else:
                continue  # shared below, kept nowhere
            self._slots[key] = [slot, self._clock]
        dark = self._dark()
        colors = PIE_COLORS_DARK if dark else PIE_COLORS
        result = []
        for index, key in enumerate(keys):
            slot = self._slots[key][0] if key in self._slots else count + index % count
            color = QColor(colors[slot % count])
            if slot >= count:  # the one spare shade: lighter on a dark panel, darker on a light one
                color = color.lighter(140) if dark else color.darker(140)
            result.append(color)
        return result

    def _dark(self) -> bool:
        return dark_panel(self)

    def _background(self) -> QColor:
        return panel_ground(self)

    def _theme(self) -> None:
        """The accent and the grey of the chart for the panel it stands on, light or dark."""
        dark = self._dark()
        self.accent = QColor(CHART_ACCENT_DARK if dark else CHART_ACCENT)
        self.muted = QColor(CHART_MUTED_DARK if dark else CHART_MUTED)

    def _faint(self, color: QColor) -> bool:
        return abs(lightness(color) - lightness(self._background())) < FAINT_CONTRAST

    def _fill(self, painter, rect, color: QColor, outline: bool) -> None:
        painter.fillRect(rect, color)
        if outline and rect.width() > 2 and rect.height() > 2:
            painter.setPen(QPen(self.muted, 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))

    def set_picked(self, picked) -> None:
        """Draw a transient choice without emitting or changing the row description."""
        self.picked = deepcopy(picked) if picked else None
        self._describe()
        self.update()

    def clear_pick(self):
        """An external selection retires this exploratory choice without starting another selection write."""
        self._brush = self._brush_before = None
        self.set_picked(None)

    def set_selection(self, counts):
        self.selected = list(counts) if counts is not None and len(counts) == len(self.bars) else None
        self._describe()
        self.update()

    def _bar_columns(self) -> Tuple[int, int]:
        """The width of the labels of horizontal bars, and of their counts: the widest label and a gap, kept between
        a quarter and 55 % of the chart (elided beyond); the widest count shown, not seven digits held for any."""
        metrics, width = self.fontMetrics(), self.width()
        # + 2: Qt elides a text of fractional width at its integer advance; + 6: the gap before the bars
        widest = max((metrics.horizontalAdvance(self.label(bar)) for bar in self.bars), default=0) + 2 + 6
        label = int(min(max(widest, width * 0.25), width * 0.55))
        count = max((metrics.horizontalAdvance(number_text(bar["count"])) for bar in self.bars), default=0) + 2
        return label, count

    def _fill_rects(self):
        if self.mode != CATEGORIES or self.shape == COLUMNS:
            return self.bar_rects()
        label, count = self._bar_columns()
        room = max(4, self.width() - label - count - 8)
        top = max((bar["count"] for bar in self.bars), default=0) or 1
        return [QRectF(label, index * self.row() + (self.row() - BAR) / 2,
                       max(1.0, room * bar["count"] / top) if bar["count"] else 0.0, BAR)
                for index, bar in enumerate(self.bars)]

    def selection_rects(self):
        """Selected fills share the total scale and baseline; the category hit areas stay whole rows."""
        if self.selected is None:
            return []
        rectangles = self._fill_rects()
        for rect, bar, count in zip(rectangles, self.bars, self.selected):
            ratio = max(0, min(count, bar["count"])) / bar["count"] if bar["count"] else 0
            if self.mode == CATEGORIES and self.shape == BARS:
                rect.setWidth(rect.width() * ratio)
            else:
                rect.setTop(rect.bottom() - rect.height() * ratio)
        return rectangles

    def _choose(self, picked):
        if picked != self.picked:
            self.set_picked(picked)
            self.picked_changed.emit(deepcopy(self.picked))

    def bar_rects(self):
        """The hit areas shared with painting: category rows, or the histogram bars themselves."""
        if self.mode == CATEGORIES and self.shape == BARS:
            return [QRectF(0, index * self.row(), self.width(), self.row()) for index in range(len(self.bars))]
        top = max((bar["count"] for bar in self.bars), default=0) or 1
        step, band = self._step(), self._band()
        plot = self._plot()
        return [QRectF(index * step + 1, band + plot - plot * bar["count"] / top,
                       max(1.0, step - 2), plot * bar["count"] / top)
                for index, bar in enumerate(self.bars)]

    def _columns(self) -> bool:
        return self.mode == CATEGORIES and self.shape == COLUMNS

    def _step(self) -> float:
        """The width each bar of a vertical chart takes: a histogram its whole width, a column at most COLUMN_STEP."""
        if not self.bars:
            return 0.0
        step = self.width() / len(self.bars)
        return min(step, COLUMN_STEP) if self._columns() else step

    def _band(self) -> int:
        """The height above the columns, where their values are written."""
        return self.fontMetrics().height() if self._columns() else 0

    def bar_at(self, pos):
        pos = QPointF(pos)  # QHelpEvent supplies a QPoint, while the hit areas are QRectF.
        if self.mode == CATEGORIES and self.shape == PIE:
            circle, angles, legend = self._pie_layout()
            dx, dy = pos.x() - circle.center().x(), pos.y() - circle.center().y()
            if dx * dx + dy * dy <= (circle.width() / 2) ** 2:
                angle = (90 - degrees(atan2(-dy, dx))) % 360 * 16
                return next((i for i, (start, end) in enumerate(angles) if start <= angle < end), None)
            return next((i for i, rect in enumerate(legend) if rect.contains(pos.x(), pos.y())), None)
        if self._columns():
            step = self._step()
            # The whole height: a column, its figure above it and its name under it.
            if 0 <= pos.y() < self.height() and 0 <= pos.x() < step * len(self.bars):
                return min(int(pos.x() / step), len(self.bars) - 1)
        return next((index for index, rect in enumerate(self.bar_rects()) if rect.contains(pos.x(), pos.y())), None)

    def _pie_layout(self):
        width, height = self.width(), self.height()
        diameter = max(0, min(int(width * 0.43) - 8, height - 4))
        if self.offered or self.grown:  # higher: as large as its height lets it, beside its whole legend
            label, count, share = self._legend_columns(float("inf"))
            legend = 12 + label + 8 + count + 6 + share
            diameter = max(diameter, min(height - 4, int(width - legend) - 10))
        circle = QRectF(2, (height - diameter) / 2, diameter, diameter)
        total, count = sum(bar["count"] for bar in self.bars) or 1, 0
        edges = [0]
        for bar in self.bars:
            count += bar["count"]
            edges.append(round(5760 * count / total))
        x = circle.right() + 8
        top = (height - len(self.bars) * self.row()) / 2
        label, count, share = self._legend_columns(max(0.0, width - x))
        wide = 12 + label + (8 + count if count else 0) + (6 + share if share else 0)  # all it draws, to hit and ring
        legend = [QRectF(x, top + i * self.row(), wide, self.row()) for i in range(len(self.bars))]
        return circle, list(zip(edges, edges[1:])), legend

    def _legend_columns(self, room: float) -> Tuple[int, int, int]:
        """The width of the names, of the counts and of the shares of the legend of a pie (0: a column left out): the
        counts at the right edge of the card, as those of bars, LEGEND_MOST away in a wide one at most. A
        narrow pie keeps its names (LEGEND_NAME average characters at least): it leaves out the shares first, then the
        counts, which its tooltips still give."""
        metrics = self.fontMetrics()
        total = sum(bar["count"] for bar in self.bars)
        count = max((metrics.horizontalAdvance(number_text(bar["count"])) for bar in self.bars), default=0) + 2
        share = max((metrics.horizontalAdvance(share_text(bar["count"], total)) for bar in self.bars), default=0) + 2
        widest = max((metrics.horizontalAdvance(self.label(bar)) for bar in self.bars), default=0) + 2
        least = min(widest, LEGEND_NAME * metrics.averageCharWidth())
        for count, share in ((count, share), (count, 0), (0, 0)):
            name = room - 12 - (8 + count if count else 0) - (6 + share if share else 0)
            if name >= least or not count:
                spread = name - max(0, room - LEGEND_MOST) if isfinite(room) else 0  # inf: the least it needs
                return int(max(0, min(max(widest, spread), name))), count, share

    def highlighted(self):
        """The current bars represented by the choice, matched by value or exact numeric endpoints."""
        return picked_bars(self.bars, self.picked)

    def _category_pick(self, index, control):
        bar = self.bars[index]
        named = [item.get("value") for item in self.bars if not item.get("others")]
        old = self.picked
        if control and old:
            values, others = list(old.get("values", [])), bool(old.get("others"))
            frozen = list(old.get("named", named))
            if bar.get("others"):
                others = not others
                if others:
                    frozen = named
            elif bar.get("value") in values:
                values.remove(bar.get("value"))
            else:
                values.append(bar.get("value"))
            picked = dict(values=values, others=others, named=frozen) if values or others else None
        else:
            picked = dict(values=[] if bar.get("others") else [bar.get("value")],
                          others=bool(bar.get("others")), named=named)
            if old and old.get("values") == picked["values"] and old.get("others") == picked["others"]:
                picked = None
        self._choose(picked)

    @staticmethod
    def _position(event):
        return event.position() if hasattr(event, "position") else event.pos()

    def _brush_pick(self):
        return self._range_pick(*self._brush)

    def _range_pick(self, first, last):
        return dict(low=float(self.bars[first]["low"]), high=float(self.bars[last]["high"]),
                    last=last == len(self.bars) - 1)

    def _extend_brush(self, pos):
        index = max(0, min(len(self.bars) - 1, int(pos.x() * len(self.bars) / max(1, self.width()))))
        first, last = self._brush
        self._brush_moved = self._brush_moved or index < first or index > last
        self._brush = (min(first, index), max(last, index))

    def mousePressEvent(self, event):  # noqa: N802 - Qt
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        self._framed = False  # also when the keyboard was here already
        if self.bars:
            index = self.bar_at(self._position(event))
            if index is not None:
                self._at = self._from = index  # the arrows go on from the bar clicked
            if index is None:
                self._choose(None)
            elif self.mode == CATEGORIES:
                self._category_pick(index, bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
            else:
                self._brush, self._brush_before = (index, index), deepcopy(self.picked)
                self._brush_moved = False
                self._choose(self._brush_pick())
        event.accept()

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt
        if self._brush is None:
            return super().mouseMoveEvent(event)
        self._extend_brush(self._position(event))
        self._choose(self._brush_pick())
        event.accept()

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt
        if self._brush is None or event.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(event)
        self._extend_brush(self._position(event))
        picked = self._brush_pick()
        if not self._brush_moved and picked == self._brush_before:
            picked = None
        first, last = self._brush
        self._brush = self._brush_before = None
        # Shift+arrows go on from the end the mouse came to
        self._from, self._at = (last, first) if self._from == last else (first, last)
        self._choose(picked)
        event.accept()

    def keyPressEvent(self, event):  # noqa: N802 - Qt
        if event.key() == Qt.Key.Key_Escape:
            self._brush = self._from = None
            self._choose(None)
            event.accept()
        elif self._takes(event):
            self._key(event)
            event.accept()
        else:
            super().keyPressEvent(event)

    # --- with the keyboard ---------------------------------------------------------------

    def _keys_said(self) -> str:
        return (_tr("Arrows: go from bar to bar · Space: select · Ctrl+Space: add or remove")
                if self.mode == CATEGORIES else
                _tr("Arrows: go from bar to bar · Space: select · Shift+arrows: select a range"))

    def _takes(self, event) -> bool:
        """Whether a key is the chart's own. Those with Alt are not: they move a tile of the page of the panels window
        (panels_board.KEYS), a block in columns."""
        other = Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
        return bool(self.bars) and event.key() in BEFORE + AFTER + ENDS + CHOOSE and not event.modifiers() & other

    def _key(self, event) -> None:
        key, modifiers = event.key(), event.modifiers()
        self._framed = True
        at = self._at if self._at is not None else self._first()
        if key in CHOOSE:
            self._at = self._from = at
            if not event.isAutoRepeat():  # held down, it would choose and clear in turn
                self._choose_at(at, bool(modifiers & Qt.KeyboardModifier.ControlModifier))
        else:
            last = len(self.bars) - 1
            if key in ENDS:
                to = 0 if key == Qt.Key.Key_Home else last
            elif self._at is None:
                to = at  # the first arrow shows where the keyboard is
            else:
                to = max(0, min(last, at + (-1 if key in BEFORE else 1)))
            self._at = to
            if self.mode != CATEGORIES and modifiers & Qt.KeyboardModifier.ShiftModifier:
                start = self._from = self._from if self._from is not None else at
                self._choose(self._range_pick(min(start, to), max(start, to)))
            else:
                self._from = to
        self._describe()
        self.update()
        if self._at is None or self._at >= len(self.bars):
            return  # the choice read the bars again, and none is left
        self._reveal(self._at)
        if key not in CHOOSE:
            place = self._frame_of(self._at)
            QToolTip.showText(self.mapToGlobal(place.bottomLeft().toPoint()),
                              f"<qt>{escape(self._bar_text(self._at))}</qt>", self)

    def _choose_at(self, index, control) -> None:
        """Choose a bar as a click on it does."""
        if self.mode == CATEGORIES:
            self._category_pick(index, control)
        else:
            picked = self._range_pick(index, index)
            self._choose(None if picked == self.picked else picked)

    def _first(self) -> int:
        """The bar the keyboard comes in on: the first one chosen, else the first."""
        return next(iter(sorted(self.highlighted())), 0)

    def _same_bar(self, bars) -> Optional[int]:
        """Where the bar the keyboard is on went in ``bars``, the new ones: the same value, else the same place."""
        if self._at is None or not bars:
            return None
        if self.mode == CATEGORIES:
            was = self.bars[self._at]
            for index, bar in enumerate(bars):
                if bool(bar.get("others")) == bool(was.get("others")) and bar.get("value") == was.get("value"):
                    return index
        return min(self._at, len(bars) - 1)

    def _frame_of(self, index) -> QRectF:
        """The place of the bar the keyboard is on: its row, its column whole (a bar may be empty), its line in the
        legend of a pie."""
        if self.mode == CATEGORIES and self.shape == PIE:
            return self._pie_layout()[2][index]
        if self.mode == CATEGORIES and self.shape == BARS:
            return self.bar_rects()[index]
        return QRectF(index * self._step(), 0, self._step(), self._band() + self._plot() + 2)

    def _paint_focus(self, painter) -> None:
        if not (self._framed and self.hasFocus()):
            return
        place = self._frame_of(self._at) if self._at is not None and self.bars else QRectF(self.rect())
        if self.bars and self.mode == CATEGORIES and self.shape == BARS:
            label, count = self._bar_columns()
            place = place.adjusted(label - 5, 0, -count - 2, 0)  # between the name and the count: it covered both ends
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        draw_focus(painter, place, self.palette().text().color())

    def _reveal(self, index) -> None:
        """Scroll what shows the chart for the bar the keyboard is on, when it is out of view: its panel; its tile,
        then the page of the panels window."""
        place, insets, area = self._frame_of(index), None, self.parentWidget()
        while area is not None and not area.isWindow():
            insets = getattr(area, "cue_insets", None) or insets
            if isinstance(area, QScrollArea) and area.widget() is not None and area.widget().isAncestorOf(self):
                above, below = insets() if callable(insets) else (0, 0)  # what covers its edges: a bar, the footer
                top = self.mapTo(area.widget(), place.topLeft().toPoint()).y()
                bar, height = area.verticalScrollBar(), area.viewport().height()
                if top < bar.value() + above:
                    bar.setValue(top - above)
                elif top + place.height() > bar.value() + height - below:
                    bar.setValue(ceil(top + place.height()) - height + below)
                insets = None
            area = area.parentWidget()

    def focusInEvent(self, event):  # noqa: N802 - Qt
        super().focusInEvent(event)
        if event.reason() == Qt.FocusReason.MouseFocusReason:
            self._framed = False
        elif event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self._framed = True
        if self._framed and self._at is None and self.bars:
            self._at = self._first()
        self._describe()
        self.update()

    def focusOutEvent(self, event):  # noqa: N802 - Qt
        super().focusOutEvent(event)
        self._describe()
        self.update()

    def name_fields(self, name: str) -> None:
        self.name = name
        self._describe()

    def _describe(self) -> None:
        """What a screen reader says: the name of the chart, with the bar the keyboard is on; then every bar, as their
        tooltips say them, and the keys."""
        at = self._at if self.bars and self.hasFocus() else None
        said = ""
        if at is not None:
            said = self._bar_text(at) + (", " + _tr("chosen") if at in self.highlighted() else "")
        self.setAccessibleName(names_joined(said, self.name))
        bars = "; ".join(self._bar_text(index) for index in range(len(self.bars)))
        self.setAccessibleDescription(". ".join(part for part in (bars, self._keys_said()) if part))

    def _fit(self) -> None:
        if self.grows():  # its parts, its font or its own height changed: what it was offered may draw too little
            self.offered = max(self._asked, self._least_offer())
        if not self.bars and self.read is not None:
            self.setFixedHeight(self.fontMetrics().height() + 4)  # one line says there is nothing to draw
        elif self.mode == CATEGORIES and self.shape == BARS:
            self.setFixedHeight(max(1, len(self.bars)) * self.row() + 2)
        elif self.mode == CATEGORIES and self.shape == PIE:
            self.setFixedHeight(max(108, len(self.bars) * self.row() + 4) + self.grown + self.offered)
        else:
            self.setFixedHeight(self._band() + int(self._plot()) + QFontMetrics(tick_font(self.font())).height() + 4)

    def changeEvent(self, event):  # noqa: N802 - Qt
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and hasattr(self, "read"):
            self._fit()  # the font of the dock, given once the chart is in it

    def label(self, bar) -> str:
        if bar.get("others"):
            return _tr("others")
        if bar.get("label"):
            return bar["label"]
        return value_text(bar.get("value")) if self.mode == CATEGORIES else short_number(bar["low"])

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            index = self.bar_at(event.pos())
            if index is not None:
                QToolTip.showText(event.globalPos(), f"<qt>{escape(self._bar_text(index))}</qt>", self)
                return True
        elif event.type() == QEvent.Type.ShortcutOverride and self._takes(event):
            event.accept()  # before a shortcut of QGIS on the same key
            return True
        return super().event(event)

    def _bar_text(self, index) -> str:
        """A bar in words: its whole name and its count, « selected / total » with a selection."""
        bar = self.bars[index]
        if self.mode == CATEGORIES:
            original = _tr("others") if bar.get("others") else value_text(bar.get("value"))
        else:
            original = f"{short_number(bar['low'])} – {short_number(bar['high'])}"
        label = f"{bar['label']} ({original})" if bar.get("label") and bar["label"] != original else original
        if self.selected is not None:
            return f"{label} · {number_text(self.selected[index])} / {number_text(bar['count'])}"
        return label + " · " + number_text(bar["count"])

    def _paint_pie(self, painter, highlighted):
        circle, angles, legend = self._pie_layout()
        metrics = self.fontMetrics()
        colors = self.bar_colors()
        total = sum(bar["count"] for bar in self.bars)
        label_width, count_width, share_width = self._legend_columns(max(0.0, self.width() - circle.right() - 8))
        right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
        # Slices told apart by a thin line of the background: two neighbours may have the colour of one symbol.
        several = sum(1 for bar in self.bars if bar["count"]) > 1
        edge = QPen(self._background(), 1) if several else QPen(Qt.PenStyle.NoPen)
        for index, ((start, end), rect, bar) in enumerate(zip(angles, legend, self.bars)):
            color = colors[index]
            base = QColor(color)
            if self.selected is not None or self.picked is not None and index not in highlighted:
                base.setAlpha(90)
            painter.setPen(edge)
            painter.setBrush(base)
            painter.drawPie(circle, 1440 - start, start - end)
            if self.selected is not None and bar["count"]:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                span = round((end - start) * min(self.selected[index], bar["count"]) / bar["count"])
                painter.drawPie(circle, 1440 - start, -span)
            out = self.picked is not None and index not in highlighted  # left out of the choice: pale, name and count too
            self._fill(painter, QRectF(rect.x(), rect.center().y() - 4, 8, 8), base if out else color,
                       self._faint(color))
            painter.setPen(self.muted if out else self.palette().text().color())
            text = metrics.elidedText(self.label(bar), Qt.TextElideMode.ElideRight, label_width)
            painter.drawText(QRectF(rect.x() + 12, rect.y(), label_width, rect.height()),
                             int(Qt.AlignmentFlag.AlignVCenter), text)
            left = rect.x() + 12 + label_width + 8
            if count_width:
                painter.drawText(QRectF(left, rect.y(), count_width, rect.height()), int(right),
                                 number_text(bar["count"]))
            if share_width:
                painter.setPen(self.muted)
                painter.drawText(QRectF(left + count_width + 6, rect.y(), share_width, rect.height()), int(right),
                                 share_text(bar["count"], total))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self.palette().text().color())
        for index in highlighted:
            start, end = angles[index]
            painter.drawPie(circle, 1440 - start, start - end)
            painter.drawRect(legend[index].adjusted(0.5, 0.5, -0.5, -0.5))

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt name
        self._theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.bars:
            if self.read is not None:  # before the first reading, nothing to say yet
                painter.setPen(self.muted)
                painter.drawText(QRectF(self.rect()), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                                 # a histogram may be empty with features whose field holds no number
                                 _tr("No feature") if self.read and self.mode == CATEGORIES else "—")
            self._paint_focus(painter)
            painter.end()
            return
        highlighted = set(self.highlighted())
        if self.mode == CATEGORIES and self.shape == PIE:
            self._paint_pie(painter, highlighted)
            self._paint_focus(painter)
            painter.end()
            return
        width = self.width()
        metrics = self.fontMetrics()
        rectangles = self.bar_rects()
        fills, selection = self._fill_rects(), self.selection_rects()

        colors = self.bar_colors()
        mapped = self.colors is not None  # the bars take the colours of the map: each keeps its own when chosen

        def color(index, bar):
            result = QColor(colors[index] if mapped or self.picked is None else self.accent)
            if self.selected is not None or self.picked is not None and index not in highlighted:
                result.setAlpha(90)
            return result

        def outlined(index):
            return mapped and self._faint(colors[index])

        def selected_color(index):
            return colors[index] if mapped else self.accent

        if self.mode == CATEGORIES and self.shape == BARS:
            label_width, count_width = self._bar_columns()
            line = self.row()
            for row, bar in enumerate(self.bars):
                y = rectangles[row].y()
                painter.setPen(self.muted if bar.get("others") else self.palette().text().color())
                text = metrics.elidedText(self.label(bar), Qt.TextElideMode.ElideRight, label_width - 6)
                painter.drawText(QRectF(0, y, label_width - 6, line), int(Qt.AlignmentFlag.AlignVCenter), text)
                self._fill(painter, fills[row], color(row, bar), outlined(row))
                if selection:
                    painter.fillRect(selection[row], selected_color(row))
                if row in highlighted:
                    painter.setPen(self.accent)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(rectangles[row].adjusted(0.5, 0.5, -0.5, -0.5))
                painter.setPen(self.muted if row not in highlighted else self.palette().text().color())
                painter.drawText(QRectF(width - count_width, y, count_width, line),
                                 int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight),
                                 number_text(bar["count"]))
        else:
            for index, bar in enumerate(self.bars):
                self._fill(painter, fills[index], color(index, bar), outlined(index))
                if selection:
                    painter.fillRect(selection[index], selected_color(index))
                if index in highlighted:
                    painter.setPen(self.accent)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(rectangles[index])
            painter.setPen(self.muted)
            step, band = self._step(), self._band()
            if self._columns():  # the value over its column, where it fits
                for rect, bar in zip(rectangles, self.bars):
                    count = number_text(bar["count"])
                    if metrics.horizontalAdvance(count) <= step - 2:
                        painter.drawText(QRectF(rect.x() - 1, rect.top() - band, step, band),
                                         int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom), count)
            ticks = tick_font(self.font())
            painter.setFont(ticks)
            metrics = QFontMetrics(ticks)
            baseline = QRectF(0, band + self._plot() + 2, width, metrics.height())
            if self.mode == CATEGORIES or any(bar.get("label") for bar in self.bars):
                for index, bar in enumerate(self.bars):
                    label = metrics.elidedText(self.label(bar), Qt.TextElideMode.ElideRight, max(0, int(step) - 3))
                    painter.drawText(QRectF(index * step, baseline.y(), step, baseline.height()),
                                     int(Qt.AlignmentFlag.AlignHCenter), label)
            else:
                painter.drawText(baseline, int(Qt.AlignmentFlag.AlignLeft), short_number(self.bars[0]["low"]))
                painter.drawText(baseline, int(Qt.AlignmentFlag.AlignRight), short_number(self.bars[-1]["high"]))
        self._paint_focus(painter)
        painter.end()


class RowControl(QWidget):
    """Editable row state and delayed changes, without any dashboard card or agent."""

    changed = pyqtSignal(object)
    inline = False

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.widget = dict(widget)
        self.applied = dict(widget)
        self.low = self.high = self.values = self.chart = self.histogram = self.note = self.value = None
        self.bars = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(APPLY_DELAY_MS)
        self._timer.timeout.connect(self._emit)

    def offer_height(self, extra: int) -> int:
        """Use ``extra`` pixels of height beyond what it needs, those a tile of the panels window offers
        (ui/layout/panels_board.py): draw larger, show more lines. Less than 0, the tile is lower than it needs:
        what draws draws smaller. The pixels it takes (``taken_height``). Nothing by default: what it shows keeps
        its height, the room stays under it, what is higher than the tile scrolls in it. 0 gives back the height it
        has in the dock."""
        return 0

    def unseen_height(self) -> int:
        """The height of what it hides now and would show in more room (lines of a list beyond those it shows): a
        tile laid out by itself takes it. Nothing by default."""
        return 0

    def more_height(self) -> int:
        """The height it can use beyond what it needs, whatever it was offered (ui/widgets/panel_room.py)."""
        return 0

    def taken_height(self) -> int:
        """What it takes now of the height it was offered."""
        return 0

    def grow(self, extra: int) -> int:
        """Show ``extra`` pixels taller, the height the user gave it in a layout session (``height`` of its row,
        core/modules/row_shape.py), beside what a tile offers; the pixels it takes. Nothing by default."""
        return 0

    def _column(self) -> QVBoxLayout:
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        return column

    def _emit(self) -> None:
        self.applied = dict(self.widget)
        self.changed.emit(dict(self.widget))

    def flush(self) -> bool:
        """Apply now what waits for the pause (tests, and a widget about to go); True when something was."""
        if self.histogram is not None and self.histogram.range() != self._histogram_range():
            self._on_histogram()  # a handle still held; before the boxes, which would put it back
        for box in (self.low, self.high):
            if box is not None:
                box.interpretText()  # a value typed without Enter
        return self.settle()

    def settle(self) -> bool:
        """Apply now a choice whose pause is not over, as its timer would in an instant; True when one was. A value
        typed without Enter, a handle of the histogram still held are no choice yet (``flush`` takes them)."""
        if not self._timer.isActive():
            return False
        self._timer.stop()
        self._emit()
        return True

    def set_value(self, text: str) -> None:
        if self.value is not None:
            self.value.setText(text)

    def set_figure(self, figure) -> None:
        """A number on what the other choices leave, and on the whole layer (``facet_rows.Figure``)."""
        self.set_value(number_text(figure.value))

    def set_name(self, text: str) -> bool:
        """Say the name of the widget by itself, in a card it shares with others ("" for a card of its own); False
        when it has no place for it: the card writes it above."""
        return False

    def name_fields(self, name: str) -> None:
        """Name its fields after the widget (``name``: its title), for a screen reader: what is written beside them is
        not read with them. Nothing shows (``set_name`` is the name it shows)."""

    def set_counts(self, counts) -> None:
        """How many features each value of a list still gives, in their order; nothing to say by default."""

    def set_selection(self, counts=None, note=""):
        if self.chart is not None:
            self.chart.set_selection(counts)
        if self.note is not None:
            self.note.setText(note)
            self.note.setVisible(bool(note))

    def set_colors(self, colors) -> None:
        """The colours the map draws the bars of a chart with, in their order; a row without a chart has none."""
        if self.chart is not None:
            self.chart.set_colors(colors)

    def _selection_note(self, column):
        self.note = QLabel("", self)
        self.note.setObjectName("label_agent_widget_note")
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        self.note.hide()
        column.addWidget(self.note)

    def set_bars(self, bars) -> None:
        """The bars of a chart; for a range ``{"counts", "unknown", "outside", "empty"}`` (the bars, those not known,
        the features left out of them), or None: then its boxes alone."""
        self.bars = bars
        if self.chart is not None:
            self.chart.set_bars(bars)
        elif self.histogram is not None:
            if bars:
                self.histogram.set_histogram(bars["counts"], self.widget["minimum"], self.widget["maximum"])
                self.histogram.set_unknown(bars["unknown"])  # set_histogram keeps the range of the handles
            self.histogram.setVisible(bool(bars))
            parts = []
            if bars and bars["outside"]:
                parts.append(_tr("{} outside the range").format(number_text(bars["outside"])))
            if bars and bars["empty"]:
                parts.append(_tr("{} without value").format(number_text(bars["empty"])))
            if bars and bars.get("note"):
                parts.append(bars["note"])  # of a raster: the bars cut
            self.note.setText(" · ".join(parts))
            self.note.setVisible(bool(parts))


def _places(value: float, most: int = 4) -> int:
    """The decimals ``value`` is written with, ``most`` at most."""
    return next((places for places in range(most) if round(value, places) == value), most)


class NumberBox(QDoubleSpinBox):
    """A bound of a range written as the other figures of a panel (thousands apart, the decimal separator of the
    language, no zeros after the last digit), at its ends the end of the field itself with the decimals of the data
    (4 at most: the box holds its value rounded, see RangeControl._bound), rounded outward so that the minimum is
    never shown above the field nor the maximum below it; read as parse_number reads, with the signs of the language
    (an Arabic box writes 0٫5 and reads it back). Without ``ends``, those of the box."""

    def __init__(self, ends: Optional[Tuple[float, float]] = None, parent=None) -> None:
        super().__init__(parent)
        self._ends = ends

    def textFromValue(self, value: float) -> str:  # noqa: N802 - Qt
        places = self.decimals()
        if self._ends is not None and (value <= self.minimum() or value >= self.maximum()):
            low = value <= self.minimum()
            value = self._ends[0] if low else self._ends[1]
            places = max(places, _places(value))
            if isfinite(value) and round(value, places) != value:  # 0.123456 shown 0.1234 from, 0.1235 to
                value = Decimal(repr(value)).quantize(Decimal(1).scaleb(-places), ROUND_FLOOR if low else ROUND_CEILING)
        return box_text(value, places)

    def _without_suffix(self, text: str) -> str:
        suffix = self.suffix()
        return str(text)[:-len(suffix)] if suffix and str(text).endswith(suffix) else str(text)

    def valueFromText(self, text: str) -> float:  # noqa: N802 - Qt
        text = self._without_suffix(text)
        typed = "".join(text.split())
        for end in (self.minimum(), self.maximum()):
            if typed == "".join(self.textFromValue(end).split()):
                return end  # an end as shown: not rounded twice to its neighbour
        number = parse_number(text)
        return self.value() if number is None else round(number, self.decimals())

    def validate(self, text: str, position: int):
        _point, _group, signs = _separators()
        number = self._without_suffix(text)
        bare = _minus("".join(number.split()))
        if any(not (char.isdecimal() or char in signs or char in "+-eE") for char in bare):
            return QValidator.State.Invalid, text, position
        state = QValidator.State.Acceptable if parse_number(number) is not None else QValidator.State.Intermediate
        return state, text, position

    def focusOutEvent(self, event):  # noqa: N802 - Qt
        super().focusOutEvent(event)
        line = self.lineEdit()
        kept = (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason)
        if event.reason() not in kept and not _nothing_typed(line):
            # What was typed is applied: taken back with the filter from now on, as after Return, which Qt sees to. Not
            # for the menu of the box, whose Undo it is, nor for another window: the typing goes on after it
            line.setText(line.text())

    def leaves_redo(self) -> bool:
        """Whether Ctrl+Y is for the filter, where the system has another key for Redo (``_on_ctrl_y`` of the dock)."""
        return _nothing_typed(self.lineEdit())

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride and leaves_undo(event, self.lineEdit()):
            event.ignore()  # nothing typed: the key takes back the filter (the shortcuts of the dock)
            return True
        try:
            return super().event(event)
        except RuntimeError:  # freed by Python with an event still to come: raised here, it ends QGIS under PyQt5
            return False


class SearchField(QLineEdit):
    """The search of a list: Undo is its own while it has a typing to take back."""

    def showEvent(self, event):  # noqa: N802 - Qt
        super().showEvent(event)
        if not event.spontaneous() and not _nothing_typed(self):
            self.setText(self.text())  # typed when its list was open before: nothing is being typed in this one

    def leaves_redo(self) -> bool:
        """As that of a number (``NumberBox``)."""
        return _nothing_typed(self)

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride and leaves_undo(event, self):
            event.ignore()
            return True
        try:
            return super().event(event)
        except RuntimeError:  # as in a number
            return False


class RangeBars(RangeHistogramWidget):
    """The histogram under the bounds of a range, drawn as the histogram of a chart: its bars in the colours of the
    map where the style gives them, else in the accent of the chart for a light or a dark panel, faded outside the
    bounds; on the panel itself, no box; light handles beside the bars they bound, not over the first or the last."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.colors = None

    def set_colors(self, colors) -> None:
        """The colour the map draws each bin with (None for a bin it gives none); None: the colour of the chart."""
        colors = list(colors) if colors is not None and any(colors) else None
        if colors != self.colors:
            self.colors = colors
            self.update()

    def _paint_plot(self, painter, rect, palette) -> None:
        pass  # a chart histogram stands on the panel itself

    def _bar_color(self, index, inside, accent, muted):
        dark = dark_panel(self)
        colors = self.colors if self.colors is not None and len(self.colors) == len(self._counts) else None
        if colors is None:
            color = QColor(CHART_ACCENT_DARK if dark else CHART_ACCENT)
        else:
            color = QColor(colors[index] or (CHART_MUTED_DARK if dark else CHART_MUTED))
        if not inside:
            color.setAlpha(90)  # as the bars a chart leaves out of its choice
        return color

    def _paint_bar(self, painter, rect, color) -> None:
        painter.fillRect(rect, color)
        ground = panel_ground(self)
        if abs(lightness(color) - lightness(ground)) < FAINT_CONTRAST and rect.width() > 2 and rect.height() > 2:
            line = QColor(CHART_MUTED_DARK if dark_panel(self) else CHART_MUTED)  # as ChartView._fill: seen at all
            line.setAlpha(color.alpha())
            painter.setPen(QPen(line, 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))

    def _paint_handles(self, painter, rect, palette) -> None:
        color = palette.color(QPalette.ColorRole.WindowText)
        low, high = self._effective_range()
        for side, value in ((LOW_HANDLE, low), (HIGH_HANDLE, high)):
            x = rect.left() + x_of(value, rect.width(), self._minimum, self._maximum)
            width = 2 if side == self._drag_handle else 1  # the handle dragged, thicker as the one of the raster
            # The pixel columns just outside the bars kept: the first bar whole under a handle at the minimum.
            column = floor(x) - width if side == LOW_HANDLE else ceil(x)
            painter.fillRect(QRectF(column, rect.top(), width, rect.height()), color)
            painter.fillRect(QRectF(column - 2, rect.bottom() + 1, 5, _GRIP_HEIGHT - 2), color)


class RangeControl(RowControl):
    """Two numeric bounds and the histogram and handles they share."""

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        column = self._column()
        if widget["maximum"] > widget["minimum"]:
            column.addWidget(self._build_histogram())
            self.note = QLabel(self)
            self.note.setObjectName("label_agent_widget_note")
            self.note.setTextFormat(Qt.TextFormat.PlainText)
            self.note.hide()
            column.addWidget(self.note)
        column.addLayout(self._build_range())

    def name_fields(self, name: str) -> None:
        for widget, said in ((self.low, _tr("Minimum")), (self.high, _tr("Maximum")),
                             (self.histogram, _tr("Histogram"))):
            if widget is not None:
                widget.setAccessibleName(names_joined(said, name))

    def _spin(self) -> QDoubleSpinBox:
        widget = self.widget
        places = decimals(widget)
        box = NumberBox((widget["minimum"], widget["maximum"]), self)
        box.setDecimals(places)
        box.setRange(widget["minimum"], widget["maximum"])  # rounded to the decimals: see _bound
        box.setSingleStep(max((widget["maximum"] - widget["minimum"]) / 100.0, 10.0 ** -places))
        box.setKeyboardTracking(False)
        box.setButtonSymbols(NumberBox.ButtonSymbols.NoButtons)  # the handles do it; so do the arrows of the keyboard
        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return box

    def _bound(self, box: QDoubleSpinBox) -> float:
        """The value of ``box``; at either end, the end of the field itself: the box shows it rounded, and 0.125
        written 0.13 would leave out the feature of the minimum."""
        if box.value() <= box.minimum():
            return self.widget["minimum"]
        if box.value() >= box.maximum():
            return self.widget["maximum"]
        return box.value()

    def offer_height(self, extra: int) -> int:
        """A taller histogram, or a lower one when ``extra`` is less than 0 (``RANGE_LEAST_HEIGHT`` at least): its
        bars, its handles where they were along it."""
        if self.histogram is None:
            return 0
        self._asked = int(extra)
        extra = self._least(self._asked)
        if extra != self._offered:
            self._offered = extra
            self.histogram.setFixedHeight(RANGE_HISTOGRAM_HEIGHT + self._grown + extra)
        return extra

    def _least(self, asked: int) -> int:
        """What a tile offered the histogram, never under what draws it at ``RANGE_LEAST_HEIGHT``."""
        return max(asked, min(0, RANGE_LEAST_HEIGHT - RANGE_HISTOGRAM_HEIGHT - self._grown))

    def grow(self, extra: int) -> int:
        if self.histogram is None:
            return 0
        extra = max(0, int(extra))
        if extra != self._grown:
            self._grown = extra
            self._offered = self._least(self._asked)  # less height of its own: the least it draws in again
            self.histogram.setFixedHeight(RANGE_HISTOGRAM_HEIGHT + extra + self._offered)
        return extra

    def taken_height(self) -> int:
        return self._offered if self.histogram is not None and not self.histogram.isHidden() else 0

    def _build_histogram(self) -> RangeHistogramWidget:
        """The bars of the field, the handles on the bounds; hidden until bars are read (set_bars)."""
        widget = self.widget
        self.histogram = RangeBars(self)
        self.histogram.setObjectName("widget_agent_range_histogram")
        # Neither its width (280 px wished, 200 at least) nor its height (90 px wished) comes from the histogram.
        self.histogram.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.histogram.setMinimumWidth(RANGE_HISTOGRAM_MIN_WIDTH)
        self.histogram.setFixedHeight(RANGE_HISTOGRAM_HEIGHT)
        self._offered = 0  # offer_height: the histogram that much taller
        self._asked = 0  # what a tile offered it; ``_offered`` is that, never under what it draws in
        self._grown = 0  # grow: so much taller again
        self.histogram.set_decimals(decimals(widget))  # 0 for whole numbers: the handles stop on them
        self.histogram.set_histogram([], widget["minimum"], widget["maximum"])  # its bounds first: set_range clamps
        self.histogram.set_range(widget["low"], widget["high"])
        self.histogram.rangeChanged.connect(self._on_histogram)
        self.histogram.hide()
        return self.histogram

    def set_colors(self, colors) -> None:
        """The colours the map draws the bins of the histogram with, as a chart histogram takes them."""
        if self.histogram is not None:
            self.histogram.set_colors(colors)

    def _histogram_range(self) -> tuple:
        """The range the histogram holds when it shows the state of the widget: None for a bound at an end."""
        widget = self.widget
        return (None if widget["low"] <= widget["minimum"] else widget["low"],
                None if widget["high"] >= widget["maximum"] else widget["high"])

    def _build_range(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.low, self.high = self._spin(), self._spin()
        self.low.setObjectName("doubleSpinBox_agent_widget_low")
        self.high.setObjectName("doubleSpinBox_agent_widget_high")
        self.low.setValue(self.widget["low"])
        self.high.setValue(self.widget["high"])
        self.low.valueChanged.connect(self._on_range)
        self.high.valueChanged.connect(self._on_range)
        row.addWidget(QLabel(_tr("from"), self))
        row.addWidget(self.low, 1)
        row.addWidget(QLabel(_tr("to"), self))
        row.addWidget(self.high, 1)
        return row

    def _on_range(self, _value: float = 0.0) -> None:
        # Only the bound moved is written: the other one keeps its value, which its box shows rounded.
        moved, other = (self.high, self.low) if self.sender() is self.high else (self.low, self.high)
        key, other_key = ("high", "low") if moved is self.high else ("low", "high")
        self.widget[key] = self._bound(moved)
        if self.widget["low"] > self.widget["high"]:  # the bound moved past the other one drags it along
            other.blockSignals(True)
            other.setValue(moved.value())
            other.blockSignals(False)
            self.widget[other_key] = self.widget[key]
        if self.histogram is not None:
            self.histogram.set_range(self.widget["low"], self.widget["high"])  # emits nothing
        self._timer.start()

    def _on_histogram(self, _low: float = 0.0, _high: float = 0.0) -> None:
        """A handle dropped: the bound it moved is written in its box, then read as a typed bound is (_bound: a value
        the box shows as an end is the end of the field itself, 0.1232 shown 0.123 keeps the feature of 0.1234). A
        value typed without Enter in a box is taken first; the bound dropped past the other one drags it along."""
        dropped, before = self.histogram.range(), self._histogram_range()
        for box in (self.low, self.high):
            box.interpretText()  # may move the handles (_on_range): ``dropped`` keeps where they were dropped
        moved = [index for index in (0, 1) if dropped[index] != before[index]]
        boxes, keys = (self.low, self.high), ("low", "high")
        ends = (self.widget["minimum"], self.widget["maximum"])
        for index in moved:
            box = boxes[index]
            box.blockSignals(True)  # written here: no second start of the timer
            box.setValue(ends[index] if dropped[index] is None else dropped[index])
            box.blockSignals(False)
            self.widget[keys[index]] = self._bound(box)
        if moved and self.widget["low"] > self.widget["high"]:
            other = 1 if moved[-1] == 0 else 0
            boxes[other].blockSignals(True)
            boxes[other].setValue(boxes[moved[-1]].value())
            boxes[other].blockSignals(False)
            self.widget[keys[other]] = self.widget[keys[moved[-1]]]
        self.histogram.set_range(self.widget["low"], self.widget["high"])  # an end shown at the end itself
        if moved:
            self._timer.start()


class ValuesControl(RowControl):
    """Ticked field values and their All / None buttons: a few of them in view, more in the list a field opens."""

    field = None

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self._ticks = []  # « All » and « None », when they are not those of a field
        values = self._build_values()
        if not self._opens():
            self._column().addWidget(values)
            return
        self.field = CheckField(self, "comboBox_widget_values", str(self.widget.get("title") or self.widget.get("field") or ""))
        self.field.set_content(values, self.search or self.values)
        self.field.all_wanted.connect(
            lambda on: self._tick_all(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked))
        self._column().addWidget(self.field)
        self._say_values()

    def _opens(self) -> bool:
        """Whether a field opens the list, instead of its values in view."""
        return len(self.widget["values"]) > FEW_VALUES

    def _say_values(self) -> None:
        """The values ticked, in the field: « All » rather than each of them."""
        if self.field is None:
            return
        ticked = [row for row in range(self.values.count())
                  if self.values.item(row).checkState() == Qt.CheckState.Checked]
        names = [self.values.item(row).data(_NAME_ROLE) or self.values.item(row).text() for row in ticked]
        dots = getattr(self, "_dots", [])
        if names and len(names) == self.values.count():
            self.field.set_names([_tr("All")], names)
        else:
            self.field.set_names(names, dots=[dots[row] for row in ticked] if dots else ())

    def _build_values(self) -> QWidget:
        box = QWidget(self)
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        self.values = QListWidget(box)
        self.values.setObjectName("listWidget_agent_widget_values")
        self.values.setIconSize(QSize(VALUE_DOT, VALUE_DOT))
        # A long value elided in its middle, whole in its tooltip: no scrollbar under the lines (see _fit_values).
        self.values.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.values.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        chosen = self.widget["chosen"]
        for value in self.widget["values"]:
            item = QListWidgetItem(value_text(value), self.values)
            item.setToolTip(item.text())
            item.setData(_VALUE_ROLE, value)
            item.setData(_NAME_ROLE, item.text())
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if value in chosen else Qt.CheckState.Unchecked)
        self._fit_values()
        self.values.itemChanged.connect(self._on_values)
        self._values_menu = CheckableMenu(self.values, self._on_values)
        self.search = None
        if len(self.widget["values"]) > 6:
            search = self.search = SearchField(box)
            search.setObjectName("lineEdit_widget_value_search")
            search.setPlaceholderText(_tr("Find a value"))
            search.setAccessibleName(search.placeholderText())
            search.setClearButtonEnabled(True)
            search.textChanged.connect(self._search)
            column.addWidget(search)
        column.addWidget(self.values)
        if not self._opens():  # a field has its own
            column.addLayout(self._tick_buttons(box))
        return box

    def _tick_buttons(self, box) -> QHBoxLayout:
        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        for text, state in ((_tr("All"), Qt.CheckState.Checked), (_tr("None"), Qt.CheckState.Unchecked)):
            button = KeyedButton(text, box)
            button.setObjectName("pushButton_agent_widget_tick")  # a small button, the same in both themes (mockup.qss)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _checked=False, state=state: self._tick_all(state))
            buttons.addWidget(button)
            self._ticks.append(button)
        buttons.addStretch(1)
        return buttons

    def name_fields(self, name: str) -> None:
        self.values.setAccessibleName(name)
        if self.field is not None:
            self.field.name_fields(name)
        for button in self._ticks:
            button.setAccessibleName(names_joined(button.text(), name))
        if self.search is not None:
            self.search.setAccessibleName(names_joined(self.search.placeholderText(), name))

    def set_colors(self, colors) -> None:
        """A dot before each value, in the colour the map draws it with (in the order of the values; None: no dot).
        No colour at all: no dot, and the texts where they were."""
        colors = list(colors) if colors is not None and len(colors) == self.values.count() else []
        if colors == getattr(self, "_dots", []):
            return
        self._dots = colors
        ratio = self.devicePixelRatioF()
        shown = any(colors)
        self.values.blockSignals(True)  # an icon is no tick: itemChanged must not start a filter
        for index in range(self.values.count()):
            self.values.item(index).setIcon(value_dot(colors[index], ratio) if shown else QIcon())
        self.values.blockSignals(False)
        self._fit_values()  # a line with a dot is taller
        self._say_values()

    def set_counts(self, counts) -> None:
        """« Café (20) »: the features each value would give with the other choices; a value that gives none is muted,
        and can be ticked all the same."""
        if counts is None or len(counts) != self.values.count():
            return
        muted = self.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
        self.values.blockSignals(True)  # a count is no tick: itemChanged must not start a filter
        for row, count in enumerate(counts):
            item = self.values.item(row)
            name = item.data(_NAME_ROLE)
            text = f"{name} ({number_text(count)})"
            if item.text() != text:
                item.setText(text)
                item.setToolTip(text)
            item.setData(Qt.ItemDataRole.ForegroundRole, None if count else muted)
        self.values.blockSignals(False)

    def _fit_values(self) -> None:
        """As tall as its values, VALUES_LINES at most, then it scrolls; whole lines (a line with the dot of a value,
        or under a style with more room, is taller). A value hidden by the search keeps its line: no jump. No value:
        one line of the text of the list, empty."""
        frame = 2 * self.values.frameWidth()
        if not self.values.count():
            self.values.setFixedHeight(self.values.fontMetrics().height() + 4 + frame)
            return
        line = self.values.sizeHintForRow(0)
        if line > 0:
            self.values.setFixedHeight(min(self.values.count(), VALUES_LINES) * line + frame)

    def showEvent(self, event):  # noqa: N802 - Qt
        super().showEvent(event)
        self._fit_values()  # the style of the dock is applied by now

    def changeEvent(self, event):  # noqa: N802 - Qt
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange) and getattr(self, "values", None):
            self._fit_values()

    def _search(self, text):
        needle = text.strip().casefold()
        for index in range(self.values.count()):
            item = self.values.item(index)
            item.setHidden(needle not in (item.data(_NAME_ROLE) or item.text()).casefold())

    def _tick_all(self, state) -> None:
        self.values.blockSignals(True)
        for row in range(self.values.count()):
            self.values.item(row).setCheckState(state)
        self.values.blockSignals(False)
        self._on_values()

    def _on_values(self, _item=None) -> None:
        self.widget["chosen"] = [self.values.item(row).data(_VALUE_ROLE) for row in range(self.values.count())
                                 if self.values.item(row).checkState() == Qt.CheckState.Checked]
        self._say_values()
        self._timer.start()


class ClassesControl(ValuesControl):
    """The classes of a LiDAR point cloud, drawn as in EXPLORING (``ClassRows``): the colour of the map, the name, a bar
    and the points of each. None kept is all of them: the list does not filter, and a first click keeps one class."""

    def _build_values(self) -> QWidget:
        self.values = ClassRows(self)
        self.values.setObjectName("listWidget_agent_widget_values")
        chosen, codes = self.widget["chosen"], self.widget["values"]
        self._names, self._standard = self._class_names(codes)
        for code, color in zip(codes, self._standard):
            item = self.values.add(code, self._names[code][0], color, tip=self._names[code][1])
            if code in chosen and len(chosen) < len(codes):
                item.setCheckState(Qt.CheckState.Checked)
        self.values.settle()
        self.search = None
        self.values.setAccessibleName(str(self.widget.get("title") or self.widget.get("field") or ""))
        self.values.itemChanged.connect(self._on_values)
        self._values_menu = CheckableMenu(self.values, self._on_values)
        return self.values

    def _class_names(self, codes):
        """``({code: (name, words of its tip)}, the colour of each until the legend gives one)``."""
        return class_labels(codes), [class_color(code) for code in codes]

    def _opens(self) -> bool:
        return False

    def set_colors(self, colors) -> None:
        """Those of the legend of the cloud (in the order of the classes); a class it does not draw so, the one
        EXPLORING gives it."""
        colors = list(colors) if colors is not None and len(colors) == self.values.count() else []
        for row, standard in enumerate(self._standard):
            color = (colors[row] if colors else None) or standard
            if self.values.item(row).data(COLOR_ROLE) != color:
                self.values.set_color(row, color)

    def set_bars(self, bars) -> None:
        """``{code: points}`` of the whole cloud, whatever filters it; None when QGIS has not read it whole."""
        counts = bars or {}
        if counts == (self.bars or {}):
            return
        self.bars = dict(counts)
        for row, code in enumerate(self.widget["values"]):
            count = counts.get(code, -1)
            tip = self._names[code][1]
            if count >= 0:
                tip += "\n" + _tr("{0} points").format(number_text(count))
            self.values.set_count(row, count, format_count(count) if count > 0 else "", tip)
        self.values.set_most(max([0, *counts.values()]))
        self.values.settle()

    def _fit_values(self) -> None:
        pass  # its rows have one height, whatever the style

    def offer_height(self, extra: int) -> int:
        """More of its classes in a taller tile, those it scrolled to before: whole rows, as many as it hides."""
        return self.values.show_more(max(0, int(extra)) // CLASS_ROW) * CLASS_ROW

    def taken_height(self) -> int:
        return self.values.more() * CLASS_ROW

    def unseen_height(self) -> int:
        return self.values.beyond() * CLASS_ROW  # whatever a tile offered it: what it needs is measured without

    def _on_values(self, _item=None) -> None:
        rows = range(self.values.count())
        if self.values.count() and all(self.values.item(row).checkState() == Qt.CheckState.Checked for row in rows):
            # Every class kept (Select all of the menu) is none kept, drawn as the list draws it once built again:
            # the next click keeps one class, as a first click does.
            blocked = self.values.blockSignals(True)
            try:
                for row in rows:
                    self.values.item(row).setCheckState(Qt.CheckState.Unchecked)
            finally:
                self.values.blockSignals(blocked)
            self.values.viewport().update()
        super()._on_values()
        if not self.widget["chosen"]:
            self.widget["chosen"] = list(self.widget["values"])


class FigureLabel(QLabel):
    """The figure of a stat widget, large and bold; with a selection (« 12 / 224 », the text its host gives) the part
    selected large, the total after it smaller and muted. In a place too narrow for both, the number is drawn smaller,
    down to the size of the text beside it, before anything is cut: « 1 2… » is no count. Its text stays the plain text
    given: hosts and checks read it as before."""

    SCALE = 1.6
    STEP = 0.1  # smaller by this much at a time
    PART = " / "

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self._figure = ("", "", "")

    def set_figure(self, head: str, tail: str, text: str) -> None:
        """``head`` large, ``tail`` after it; ``text`` says both."""
        self._figure = (text, head, tail)
        self.setText(text)

    def _fonts(self, scale: float = SCALE):
        large = QFont(self.font())
        if large.pointSizeF() > 0:
            large.setPointSizeF(large.pointSizeF() * scale)
        else:
            large.setPixelSize(round(large.pixelSize() * scale))
        large.setBold(True)
        return large, QFont(self.font())

    def _needs(self, large: QFont, small: QFont) -> int:
        """The width both parts take, drawn with these fonts."""
        head, tail = self._parts()
        return QFontMetrics(large).horizontalAdvance(head) + (
            QFontMetrics(small).horizontalAdvance(" " + tail) if tail else 0)

    def _fitted(self, room: int):
        """The fonts for a place ``room`` wide: the number as large as both parts still fit whole, never smaller than
        the text beside it."""
        scale = self.SCALE
        fonts = self._fonts(scale)
        while scale > 1.0 and self._needs(*fonts) > room:
            scale = max(1.0, scale - self.STEP)
            fonts = self._fonts(scale)
        return fonts

    def _parts(self):
        text = self.text()
        if text and text == self._figure[0]:
            return self._figure[1:]
        head, _sep, tail = text.partition(self.PART)
        return head, (self.PART.strip() + " " + tail) if tail else ""

    def sizeHint(self):  # noqa: N802 - Qt
        large, small = self._fonts()
        return QSize(self._needs(large, small) + 2, QFontMetrics(large).height() + 2)

    def minimumSizeHint(self):  # noqa: N802 - Qt
        return QSize(0, self.sizeHint().height())

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt
        large, small = self._fitted(self.width())
        head, tail = self._parts()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        text = self.palette().color(QPalette.ColorRole.WindowText)
        muted = QColor(text)
        muted.setAlpha(170)
        baseline = (self.height() + QFontMetrics(large).ascent() - QFontMetrics(large).descent()) // 2
        painter.setFont(large)
        painter.setPen(muted if head == "—" else text)
        room = self.width()
        head_text = QFontMetrics(large).elidedText(head, Qt.TextElideMode.ElideRight, room)
        painter.drawText(0, baseline, head_text)
        if tail:
            painter.setFont(small)
            painter.setPen(muted)
            left = QFontMetrics(large).horizontalAdvance(head_text) + QFontMetrics(small).horizontalAdvance(" ")
            painter.drawText(left, baseline, QFontMetrics(small).elidedText(tail, Qt.TextElideMode.ElideRight,
                                                                             max(0, room - left)))
        painter.end()


def percent_text(part: Optional[float]) -> str:
    """« 19 % » for 0.188 (``share_text``)."""
    return "—" if part is None else share_text(part, 1.0)


def figure_tail(row: Dict[str, Any], figure) -> str:
    """What stands beside the number of a stat: its share, the total it is a part of, the same for the whole layer;
    "" while nothing is chosen."""
    if figure.part is not None:
        return percent_text(figure.part)
    if figure.whole is None or figure.value == figure.whole:
        return ""
    whole = number_text(figure.whole)
    return (_tr("of {}") if row.get("aggregate") in ("count", "sum") else _tr("all: {}")).format(whole)


class StatControl(RowControl):
    """A number that its host reads, shown inline in the dashboard header."""

    inline = True

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self.value = FigureLabel("—", self)
        self.value.setObjectName("label_agent_widget_value")
        # Said once a selection is shown: the figure is then « selected / total ».
        self.caption = QLabel(_tr("selected / total"), self)
        self.caption.setObjectName("label_agent_widget_caption")
        self.caption.setTextFormat(Qt.TextFormat.PlainText)
        self.caption.setEnabled(False)  # the muted text of the palette, in both themes
        self.caption.hide()
        column = self._column()
        column.setSpacing(0)
        column.addWidget(self.value)
        column.addWidget(self.caption)
        self._selection_note(column)
        self.name = None

    def set_value(self, text: str) -> None:
        super().set_value(text)
        self.caption.setVisible(FigureLabel.PART in text)
        self.value.updateGeometry()
        self.value.update()

    def set_figure(self, figure) -> None:
        """« 24 of 36 »; « 16 19 % » for a share; an average beside that of the whole layer. Alone while nothing is
        chosen."""
        head, tail = number_text(figure.value), figure_tail(self.widget, figure)
        if not tail:
            self.set_value(head)
            return
        self.value.set_figure(head, tail, f"{head} {tail}")
        self.caption.hide()
        self.value.updateGeometry()
        self.value.update()

    def set_name(self, text: str) -> bool:
        """The name under the figure, as the figures of one card show it."""
        if self.name is None:
            if not text:
                return True
            self.name = QLabel(self)
            self.name.setObjectName("label_widget_figure_name")
            self.name.setTextFormat(Qt.TextFormat.PlainText)
            self.name.setProperty("fm_muted", True)
            self.name.setWordWrap(True)
            self.layout().insertWidget(1, self.name)
        self.name.setText(text)
        self.name.setVisible(bool(text))
        return True


class ChartControl(RowControl):
    """Bars supplied by the host, without reading its layer here."""

    picked_changed = pyqtSignal(object)

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self.chart = ChartView(widget["mode"], self, shape=widget.get("shape", BARS))
        self.chart.setObjectName("widget_agent_chart")
        self.chart.picked_changed.connect(self.picked_changed.emit)
        column = self._column()
        column.addWidget(self.chart)
        self._selection_note(column)

    @property
    def picked(self):
        return self.chart.picked

    def name_fields(self, name: str) -> None:
        self.chart.name_fields(name)

    def clear_pick(self):
        self.chart.clear_pick()

    def offer_height(self, extra: int) -> int:
        return self.chart.offer_height(extra)

    def taken_height(self) -> int:
        return self.chart.taken_height()

    def grow(self, extra: int) -> int:
        return self.chart.grow(extra)


def statistic_names() -> Dict[str, str]:
    """The words of the statistics of a summary widget (``widget_types.STATISTICS``), as its table and its editor
    say them."""
    return {
        "count": _tr("Count"), "sum": _tr("Sum"), "mean": _tr("Mean"), "median": _tr("Median"),
        "stdev": _tr("Standard deviation"), "stdev_sample": _tr("Sample standard deviation"),
        "min": _tr("Minimum"), "max": _tr("Maximum"), "range": _tr("Range"), "minority": _tr("Minority"),
        "majority": _tr("Majority"), "variety": _tr("Distinct values"), "q1": _tr("First quartile"),
        "q3": _tr("Third quartile"), "iqr": _tr("Interquartile range"), "missing": _tr("Missing (NULL)"),
        "distinct": _tr("Distinct values"), "min_length": _tr("Minimum length"), "max_length": _tr("Maximum length"),
        "mean_length": _tr("Mean length"),
    }


def duration_text(seconds: Optional[float]) -> str:
    """The span of dates of a summary: whole days, else days and hours, minutes, seconds."""
    if seconds is None or not isfinite(seconds):
        return "\u2014"
    whole = int(round(abs(seconds)))
    days, rest = divmod(whole, 86400)
    clock = "{:02d}:{:02d}:{:02d}".format(rest // 3600, rest % 3600 // 60, rest % 60)
    if not days:
        return clock
    said = _tr("{} days").format(number_text(days)) if days != 1 else _tr("1 day")
    return said if not rest else said + " " + clock


def statistic_text(value: Any, key: str, value_type: str) -> str:
    """A statistic of a summary as its table shows it: a figure as ``number_text``, a text as it is, a date as QGIS
    read it, the span of dates as ``duration_text``."""
    if value is None:
        return "\u2014"
    if value_type == DATE and key == "range":
        return duration_text(value)
    if isinstance(value, str):
        return value if value else _tr("(empty)")
    return number_text(value)


class SummaryTable(QWidget):
    """Statistics in two columns, as the Statistical Summary panel of QGIS: the name on the left, muted, the value on
    the right; rows told apart by a faint band, no frame. Its colors are read from the palette as it paints (the
    light and dark themes); a value too long is elided, its whole text in the tooltip. Copy puts the table on the
    clipboard, a tab between name and value."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rows = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        # By Tab only: to copy without the mouse (Ctrl+C, or its menu by the Menu key)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        copy = QAction(_tr("Copy statistics"), self)
        copy.triggered.connect(self.copy)
        self.addAction(copy)

    def line(self) -> int:
        return self.fontMetrics().height() + 6

    def set_rows(self, rows) -> None:
        """``rows``: ``(name, value text)`` in the order to show them."""
        rows = [(str(name), str(value)) for name, value in rows]
        if rows != self.rows:
            self.rows = rows
            self.setAccessibleDescription("; ".join(f"{name} · {value}" for name, value in rows))
            self.setFixedHeight(max(1, len(rows)) * self.line())
            self.updateGeometry()
            self.update()

    def sizeHint(self):  # noqa: N802 - Qt
        return QSize(180, max(1, len(self.rows)) * self.line())

    def minimumSizeHint(self):  # noqa: N802 - Qt
        return QSize(60, max(1, len(self.rows)) * self.line())

    def copy(self) -> None:
        if not self.rows:
            return  # nothing read yet: what the user copied before stays
        QApplication.clipboard().setText("\n".join(f"{name}\t{value}" for name, value in self.rows))

    def _columns(self, metrics, value):
        """The width of the name and of the value of a row: the value whole when it fits in three fifths (a pixel or
        two more than its integer advance, else Qt elides a text of fractional width), else elided there."""
        room = max(0, self.width() - 12)
        value_width = min(metrics.horizontalAdvance(value) + 3, int(room * 0.6))
        return max(0, room - value_width - 8), value_width

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and self.rows:
            index = int(event.pos().y() // self.line())
            if 0 <= index < len(self.rows):
                name, value = self.rows[index]
                QToolTip.showText(event.globalPos(), f"<qt>{escape(name)} \u00b7 {escape(value)}</qt>", self)
                return True
        elif event.type() == QEvent.Type.ShortcutOverride and event.matches(QKeySequence.StandardKey.Copy):
            event.accept()  # before Copy features of QGIS
            return True
        return super().event(event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy()
            event.accept()
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event):  # noqa: N802 - Qt
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):  # noqa: N802 - Qt
        super().focusOutEvent(event)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt name
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        text = self.palette().color(QPalette.ColorRole.WindowText)
        muted, band = QColor(text), QColor(text)
        muted.setAlpha(190)  # the names stay readable on the dark theme too
        band.setAlpha(14)
        plain, strong = QFont(self.font()), QFont(self.font())
        strong.setWeight(QFont.Weight.DemiBold)
        line, width = self.line(), self.width()
        for index, (name, value) in enumerate(self.rows):
            top = index * line
            if index % 2 == 0:
                painter.fillRect(QRectF(0, top, width, line), band)
            painter.setFont(strong)
            name_width, value_width = self._columns(painter.fontMetrics(), value)
            shown = painter.fontMetrics().elidedText(value, Qt.TextElideMode.ElideMiddle, value_width)
            painter.setPen(text)
            painter.drawText(QRectF(width - 6 - value_width, top, value_width, line),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), shown)
            painter.setFont(plain)
            painter.setPen(muted)
            painter.drawText(QRectF(6, top, name_width, line), int(Qt.AlignmentFlag.AlignVCenter),
                             painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, name_width))
        if self.hasFocus():
            draw_focus(painter, QRectF(self.rect()), text)
        painter.end()


class SummaryControl(RowControl):
    """Several statistics of one field, as the Statistical Summary panel of QGIS, read by its host
    (``set_statistics``); with a selection, those of the selection and a note of how many features it holds."""

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(widget, parent)
        self.table = SummaryTable(self)
        self.table.setObjectName("widget_agent_summary")
        self.reading = None
        column = self._column()
        column.addWidget(self.table)
        self._selection_note(column)
        self.set_statistics(None)

    def name_fields(self, name: str) -> None:
        self.table.setAccessibleName(name)

    def set_statistics(self, shown) -> None:
        """``shown``: ``{"reading", "note"}``, the reading of ``agent_widgets.summary_statistics`` to show (None:
        not read) and what to say under it; None before the first reading."""
        reading = (shown or {}).get("reading") or {}
        self.reading = reading or None
        value_type, values = reading.get("type", ""), reading.get("statistics") or {}
        names = statistic_names()
        self.table.set_rows((names.get(key, key), statistic_text(values.get(key), key, value_type))
                            for key in summary_keys(self.widget, value_type))
        note = (shown or {}).get("note") or reading.get("reason") or ""
        self.note.setText(note)
        self.note.setVisible(bool(note))

    def shown(self) -> Dict[str, str]:
        """``{statistic name: value text}`` as the table shows them (checks, copy)."""
        return dict(self.table.rows)


_BUILDERS: Dict[str, Callable[[Dict[str, Any], Any], QWidget]] = {}


def register(kind: str, builder: Callable[[Dict[str, Any], Any], QWidget]) -> None:
    """Register a control builder once; a type name has one renderer."""
    if not isinstance(kind, str) or not kind or kind in _BUILDERS:
        raise ValueError(f"Invalid or already registered control kind: {kind!r}")
    if not callable(builder):
        raise ValueError("A control builder must be callable.")
    _BUILDERS[kind] = builder


def build(widget: Dict[str, Any], parent: Optional[QWidget] = None) -> QWidget:
    """Draw a row, preserving an unknown type as a plain explanation for this version."""
    name = widget.get("kind")
    builder = _BUILDERS.get(name) if isinstance(name, str) else None
    if builder is not None:
        return builder(widget, parent)
    label = QLabel(_tr("Unknown kind in this version"), parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def kinds() -> Tuple[str, ...]:
    """Rendered kind names in registration order."""
    return tuple(_BUILDERS)


def _range_control(widget, parent):
    if band_of(widget.get("field")):
        from .raster_controls import PixelRangeControl
        return PixelRangeControl(widget, parent)
    return RangeControl(widget, parent)


register("range", _range_control)


def _values_control(widget, parent):
    if widget.get("look") == SEGMENTS:
        from .segments_control import SegmentsControl
        return SegmentsControl(widget, parent)
    if widget.get("coding") == PIXELS:
        from .raster_controls import SurfacesControl
        return SurfacesControl(widget, parent)
    return (ClassesControl if widget.get("coding") == LAS else ValuesControl)(widget, parent)


register("values", _values_control)


def _stat_control(widget, parent):
    if widget.get("look") == COMPARE:
        from .compare_control import CompareControl
        return CompareControl(widget, parent)
    return StatControl(widget, parent)


def _late(module: str, name: str):
    """A control of another module, that is made of this one: found when the first one is built."""
    def build_one(widget, parent):
        import importlib
        return getattr(importlib.import_module("." + module, __package__), name)(widget, parent)
    return build_one


register("stat", _stat_control)
register("chart", ChartControl)
register(SUMMARY, SummaryControl)


def _spatial_control(widget, parent):
    from .spatial_row import SpatialRow
    return SpatialRow(widget, parent)


# A spatial list of 5.1.5 (``cross``) is read as a spatial filter before a row reaches a control: only the
# spatial filter is drawn.
register("spatial", _spatial_control)
register(PICK, _late("pick_control", "PickControl"))
register(PERIOD, _late("period_control", "PeriodControl"))
register(RECORD, _late("record_control", "RecordControl"))
register(RESULTS, _late("results_control", "ResultsControl"))
register(ZONE_VALUES, _late("zone_values_control", "ZoneValuesControl"))
register(CLOUD_CUT, _late("cloud_cut_control", "CutControl"))
register(CLICKED_OBJECT, _late("clicked_object_control", "ClickedObjectControl"))
register(SIMILAR_OBJECTS, _late("similar_objects_control", "SimilarObjectsControl"))
