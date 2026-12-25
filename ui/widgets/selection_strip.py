# -*- coding: utf-8 -*-
"""
Selection strip between EXPLORING and FILTERING (FilterMate 5 mockup).

One line, tinted with the colour of the source layer kind, saying what the
EXPLORING selection hands over to FILTERING:

* vector: ``Selection → source geometry    3 features``
* raster: ``Selection → source geometry    200 – 260 · 38.9 %``
* point cloud: ``Kept points    18.9 M / 38.4 M (49.1 %)``

With EXPLORING and FILTERING together under the row of tabs (``set_joined``), it has one colour for every kind of layer,
names the choice and what it keeps, « Centre → 33 matching », « 3 – 8 → 12.0 % », « Building → 89.0 k points », and
holds the relation and the distance (ui/layout/native_filtering.py), that its arrow folds.

For a vector layer it has the three looks of the band of the panels (``set_state``, chosen by the user on 18/12/2026):
grey at rest, the selection colour of the project while a choice waits for Filter, the blue of Filter with its funnel
once the filter is set; and their link (``set_link``): « Clear » takes the choice back, « Unfilter » removes the filter.
The features chosen one by one are labels with a cross (``set_chips``), as the criteria of the band of the panels.

The texts are built by pure functions of this module (testable without Qt);
:class:`~ui.controllers.coverage_dock_extras.CoverageDockExtras` owns the widget,
translates the texts and refreshes it.
"""
import math
import time
from decimal import Decimal
from typing import Callable, List, Optional, Sequence, Tuple

try:
    from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSize, Qt, pyqtSignal
    from qgis.PyQt.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
                                     QWidget)
    QT_AVAILABLE = True
except ImportError:  # pragma: no cover - unit tests without Qt
    QT_AVAILABLE = False
    QFrame = QLabel = object

STRIP_NAME = 'frame_selection_strip'
CAPTION_NAME = 'label_selection_strip_caption'
VALUE_NAME = 'label_selection_strip_value'
FOLD_NAME = 'pushButton_selection_strip_fold'
FORM_NAME = 'widget_selection_strip_form'
LINK_NAME = 'pushButton_selection_strip_link'
SIGN_NAME = 'label_selection_strip_sign'
STATE_PROPERTY = 'fm_state'  # '' | 'rest' | 'chosen' | 'kept', read by mockup.qss (core/modules/band_words.py)
SIGN = 16  # px, as the sign of the band of the panels
CHIP_NAME = 'pushButton_selection_strip_chip'
CHIP_MOST = 150  # px: a feature named longer is elided
CHIPS_MADE = 20  # labels made at most: the band never shows more; the others are counted
TIP_LINES = 20  # names said in the tooltip of « +N », then « … »
EDGE = 3  # px the edge on the left adds to the border of 1 px: the text does not move from one look to another
KIND_PROPERTY = 'fm_kind'  # 'vector' | 'raster' | 'point_cloud', read by mockup.qss

# Unit after the bounds of a terrain derivative (raster_exploring_panel.DERIVATIVE_SUFFIXES).
_DERIVATIVE_UNITS = {'slope_degrees': '°', 'slope_percent': '%', 'aspect': '°'}


def _identity(text: str) -> str:
    return text


def _number(value: float) -> str:
    """``200.0`` -> ``"200"``, ``0.25`` -> ``"0.25"``, at most 3 decimals."""
    text = f"{float(value):.3f}".rstrip('0').rstrip('.')
    return "0" if text in ("-0", "") else text


# ---------------------------------------------------------------------------
# Pure helpers (no Qt)
# ---------------------------------------------------------------------------

def vector_strip_value(groupbox: str, count: Optional[int], has_expression: bool = False,
                       translate: Callable[[str], str] = _identity) -> str:
    """Value of the vector strip.

    Args:
        groupbox: Active EXPLORING group (``single_selection``, ``multiple_selection``,
            ``custom_selection``).
        count: Features of the EXPLORING selection, None when unknown.
        has_expression: Whether the custom selection has an expression (count unknown).
        translate: Translation function of the caller.

    Without a feature in single or multiple selection the filter stops (« No valid selection »,
    FilteringOrchestrator); a custom selection without an expression to choose with (empty, or a
    field alone) uses every feature of the source layer (TaskParameterBuilder.determine_skip_source_filter).
    """
    if count or (count == 0 and groupbox == 'custom_selection' and has_expression):
        # A custom expression matching nothing filters the source down to nothing: "0 feature(s)".
        return translate("{0} feature(s)").format(f"{int(count):,}".replace(",", " "))
    if groupbox in ('single_selection', 'multiple_selection'):
        return translate("no feature selected")
    if groupbox == 'custom_selection' and has_expression and count is None:
        return translate("expression")
    return translate("whole layer")


def percent_text(ratio: float) -> str:
    """Fraction in [0, 1] as ``"38.9 %"``; two significant digits below 0.1 % (``"0.012 %"``), ``"–"`` for NaN.

    2026-10-18: the pools a pipette click selects on an orthophoto are about 0.01 % of
    its pixels, which "0.0 %" showed as nothing selected. The two notations meet at
    0.1 % without a jump ("0.099 %", then "0.1 %"); no trailing zero ("0.01 %").
    """
    percent = float(ratio) * 100
    if math.isnan(percent):
        return "–"
    percent = max(0.0, percent)
    if 0 < percent < 0.1:
        return f"{format(Decimal(f'{percent:.2g}'), 'f')} %"
    return f"{percent:.1f} %"


def raster_strip_value(selection, kept_ratio: Optional[float],
                       translate: Callable[[str], str] = _identity, detected=None) -> str:
    """Value of the raster strip: ``"200 – 260 · 38.9 %"``, ``"3 classes · 12.0 %"``, ``"… · 3 object(s) · 125 m²"``.

    Args:
        selection: The panel's ``RasterSelection`` (None: no constraint).
        kept_ratio: Share (0-1) of the pixels kept, None when unknown.
        translate: Translation function of the caller.
        detected: ``(count, area in m², truncated)`` of the object detection, None without one.
    """
    if selection is None:
        return translate("no constraint")
    mode = getattr(getattr(selection, 'mode', None), 'value', '')
    if getattr(selection, 'segments', ()):
        text = translate("segmented")
    elif mode == 'range':
        unit = _DERIVATIVE_UNITS.get(getattr(getattr(selection, 'derivative', None), 'value', ''), '')
        low, high = selection.minimum, selection.maximum
        if low is not None and high is not None:
            text = f"{_number(low)} – {_number(high)}"
        elif low is not None:
            text = f"≥ {_number(low)}"
        elif high is not None:
            text = f"≤ {_number(high)}"
        else:
            text = translate("no constraint")
        if unit and (low is not None or high is not None):
            text = f"{text} {unit}"
    elif mode == 'classes':
        count = len(getattr(selection, 'classes', ()) or ())
        text = translate("{0} class(es)").format(count)
    else:
        text = translate("raster expression")
    if kept_ratio is not None:
        text += f" · {percent_text(kept_ratio)}"
    if detected is not None:
        count, area = detected[0], detected[1] if len(detected) > 1 else None
        if count is not None:
            text += " · " + translate("{0} object(s)").format(int(count))
        area_text = _area_text(area)
        if area_text:
            text += f" · {area_text}"
    return text


def names_text(names: Sequence[str], most: int = 3) -> str:
    """``"Ground, Water"``, ``"Ground, Water, Building + 2"``."""
    said = ", ".join(str(name) for name in names[:most])
    return f"{said} + {len(names) - most}" if len(names) > most else said


def raster_band(selection, kept_ratio: Optional[float], translate: Callable[[str], str] = _identity, detected=None,
                names: Sequence[str] = (), picks: int = 0) -> Tuple[str, str]:
    """``(what is chosen, what it keeps)`` of a raster: ``("3 – 8", "12.0 %")``; the first is empty without a choice.

    Args:
        names: The labels of the classes kept.
        picks: The colours clicked with the pipette; 0 for an expression typed by the user, shown itself.
    """
    if selection is None:
        return "", ""
    kept = [percent_text(kept_ratio)] if kept_ratio is not None else []
    if detected is not None and detected[0] is not None:
        area = _area_text(detected[1] if len(detected) > 1 else None)
        return translate("{0} object(s)").format(int(detected[0])), area or " ".join(kept)
    mode = getattr(getattr(selection, 'mode', None), 'value', '')
    if mode == 'classes' and names:
        chosen = names_text(names)
    elif mode == 'expression' and not getattr(selection, 'segments', ()):
        chosen = translate("{0} colour(s) picked").format(picks) if picks else " ".join(selection.expression.split())
    else:
        chosen = raster_strip_value(selection, None, translate)
    return chosen, " ".join(kept)


def point_cloud_band(names: Sequence[str], kept: Optional[int], total: Optional[int], expression: str = "",
                     height: Optional[float] = None, translate: Callable[[str], str] = _identity,
                     detected=None) -> Tuple[str, str]:
    """``(what is chosen, what it keeps)`` of a point cloud: ``("Building", "89.0 k points · 1.2 %")``.

    Args:
        names: The classes kept, when the classes are the choice.
        height: The lowest height above the ground kept, None without one.
    """
    from .coverage_panels.point_cloud_exploring_panel import format_count
    points = translate("{0} points")
    if detected is not None and detected[0] is not None:
        chosen, said = translate("{0} object(s)").format(int(detected[0])), _area_text(detected[1])
    elif names or (expression or "").strip():
        chosen = names_text(names) if names else " ".join(expression.split())
        said = points.format(format_count(kept)) if kept is not None and kept >= 0 else ""
        if said and total:
            said += f" · {percent_text(kept / total)}"
        if said and height is not None:
            said = f"≤ {said}"
    else:
        counted = format_count(total) if total is not None and height is None else ""
        chosen, said = "", points.format(counted) if counted else ""
    if height is not None:
        above = translate("height ≥ {0} m").format(_number(height))
        chosen = f"{chosen} · {above}" if chosen else above
    return chosen, said


def _area_text(square_metres: Optional[float]) -> str:
    """``"125 m²"``, ``"3.4 ha"``, ``"2.15 km²"``; ``""`` when unknown."""
    try:
        value = float(square_metres)
    except (TypeError, ValueError):
        return ""
    if math.isnan(value) or value < 0:
        return ""
    if value < 10000:
        return f"{value:.0f} m²" if value >= 10 else f"{value:.1f} m²"
    if value < 1e6:
        return f"{value / 1e4:.1f} ha"
    return f"{value / 1e6:.2f} km²"


def objects_text(count: Optional[int], area: Optional[float], translate: Callable[[str], str] = _identity) -> str:
    """``"3 object(s) · 125 m²"``, without the area when unknown; ``""`` without a count."""
    if count is None:
        return ""
    text = translate("{0} object(s)").format(int(count))
    area_text = _area_text(area)
    return f"{text} · {area_text}" if area_text else text


def point_cloud_strip_value(kept: Optional[int], total: Optional[int], expression: str = "",
                            at_most: bool = False, translate: Callable[[str], str] = _identity,
                            detected=None) -> str:
    """Value of the point cloud strip.

    Args:
        kept: Points kept by the criteria when they can be counted (checked classes), else None.
        total: Points of the layer, None when unknown.
        expression: Subset expression of the criteria (shown when the points cannot be counted).
        at_most: The count is an upper bound (the height above the DTM filters further).
        translate: Translation function of the caller.
        detected: ``(count, area in m², truncated, merged)`` of the object detector, None without objects:
            shown instead of their expression (one X / Y box per object); ``merged``: the subset keeps
            one box per class, said so (the preview shows the whole class in that box).
    """
    from .coverage_panels.point_cloud_exploring_panel import format_count, format_point_counts
    if detected is not None and detected[0] is not None:
        text = objects_text(detected[0], detected[1] if len(detected) > 1 else None, translate)
        if len(detected) > 3 and detected[3]:
            text += " · " + translate("shown as the whole class in their box")
        return text
    if kept is not None and kept >= 0:
        counted = format_point_counts(kept, total)
        return f"≤ {counted}" if at_most else counted
    if (expression or "").strip():
        return expression.strip()
    counted = format_count(total) if total is not None else ""
    return f"{translate('all points')} · {counted}" if counted else translate("all points")


CAPTION_LEAST = 60  # px: the name of the choice keeps a few letters while what it keeps has its room
CAPTION_FLOOR = 24  # px: one letter and « … », where the band has room for no more beside the figure

# What a cut never falls in (``whole_parts``): a sign and the figure after it, the two ends of a range, a figure and
# its unit, as ``format_count`` (« 89.0 k ») and the areas (« 3.4 ha ») write them.
SIGNS = frozenset(("≤", "≥", "<", ">", "~", "≈", "±", "+"))
RANGES = frozenset(("–", "—", "-"))
UNITS = frozenset(("k", "M", "G", "T", "%", "‰", "°", "mm", "cm", "m", "km", "m²", "km²", "ha", "m³", "px"))
BREAKS = frozenset(("·", "|", "/"))  # what parts two things said: never the last thing kept before « … »


def whole_parts(text: str) -> List[str]:
    """``text`` in the parts a cut may fall between: its words, but a figure with its unit, a sign with its figure
    and a range with its two ends each in one part. « 89.0 k points » cut at a word read « 89.0 … », 89 where
    89 000 points were kept, and « 200 – 260 · 38.9 % » read « 200 – … » (review of 24/12/2026)."""
    parts: List[str] = []
    held = False  # the word before asks for the next one
    for word in text.split(" "):
        figure = bool(parts) and parts[-1].rsplit(" ", 1)[-1][:1].isdigit()
        if parts and (held or word in RANGES or (word in UNITS and figure)):
            parts[-1] += " " + word
        else:
            parts.append(word)
        held = word in SIGNS or word in RANGES
    return parts


def cut_at_a_part(text: str, fits: Callable[[str], bool]) -> Optional[str]:
    """The longest start of ``text`` that ``fits`` with « … » after it, cut between two of its parts; None when its
    first part alone does not hold."""
    parts = whole_parts(text)
    for kept in range(len(parts) - 1, 0, -1):
        if parts[kept - 1] in BREAKS:
            continue
        shorter = " ".join(parts[:kept]) + " …"
        if fits(shorter):
            return shorter
    return None


# ---------------------------------------------------------------------------
# Widget
# ---------------------------------------------------------------------------

if QT_AVAILABLE:

    class _ElidedLabel(QLabel):
        """Label that shortens its text instead of widening the dock: whole words, then « … ». Cut in its middle,
        « 28 concernées » was read « 28 co…rnées » at 327 px (audit of 23/12/2026, B2); the figure comes first and
        stays, the tooltip says the whole."""

        def __init__(self, parent=None):
            super().__init__(parent)
            self._full = ""
            self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        def set_full_text(self, text: str) -> None:
            self._full = text or ""
            self.setToolTip(self._full)
            self._elide()

        def full_text(self) -> str:
            return self._full

        def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
            super().resizeEvent(event)
            self._elide()

        def _elide(self) -> None:
            width = max(0, self.contentsRect().width())
            super().setText(self.shortened(self._full, width) if width else self._full)

        def shortened(self, text: str, width: int) -> str:
            """``text`` in ``width``: whole, or its first parts and « … », never a word cut in its middle nor a
            figure parted from its unit while a whole part holds (``whole_parts``); a first part too long alone
            loses its end."""
            metrics = self.fontMetrics()
            if metrics.horizontalAdvance(text) <= width:
                return text
            shorter = cut_at_a_part(text, lambda said: metrics.horizontalAdvance(said) <= width)
            if shorter is not None:
                return shorter
            if " " in whole_parts(text)[0]:
                return "…"  # no room for a figure and its unit: nothing rather than « 89.… » (the tooltip says it)
            return metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)

    class SelectionStrip(QFrame):
        """Tinted line: a caption on the left, the selection value on the right (mono font)."""

        resized = pyqtSignal()  # another height: its form came, went or was folded
        folded = pyqtSignal(bool)  # by the user
        linked = pyqtSignal(str)  # its link clicked: 'clear' or 'unfilter'
        dropped = pyqtSignal(int)  # the cross of the label of a feature: its place among the names given

        def __init__(self, parent=None):
            super().__init__(parent)
            self.setObjectName(STRIP_NAME)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
            self._band = 32
            try:  # one title band high, like the section headers (spacing scale)
                from ..styles.mockup_design import SPACING
                self._band = SPACING['fm_band']
            except (ImportError, KeyError):  # pragma: no cover
                pass
            self._joined, self._is_folded, self._full_caption = False, False, ""
            self._role, self._look = "", None
            self._only = ""  # the layer « Unfilter » frees alone (the band at the foot of EXPLORING, FILTERING away)
            self._chip_names: Tuple[str, ...] = ()
            self._chip_keys: tuple = ()
            self._quiet_until = 0.0  # a second click of a double click is not a second cross
            self._chips: list = []
            column = QVBoxLayout(self)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            self._line = QWidget(self)
            self._line.setObjectName('widget_selection_strip_line')
            layout = QHBoxLayout(self._line)
            layout.setContentsMargins(12, 0, 12, 0)
            layout.setSpacing(8)
            self._sign = QLabel(self._line)  # the colour is never alone: the sign of the selection, or the funnel
            self._sign.setObjectName(SIGN_NAME)
            self._sign.setFixedSize(SIGN, SIGN)
            self._sign.hide()
            self._caption = QLabel(self._line)
            self._caption.setObjectName(CAPTION_NAME)
            self._arrow = QLabel("→", self._line)
            self._arrow.setObjectName('label_selection_strip_arrow')
            self._arrow.hide()
            self._value = _ElidedLabel(self._line)
            self._value.setObjectName(VALUE_NAME)
            self._fold = QPushButton(self._line)
            self._fold.setObjectName(FOLD_NAME)
            self._fold.setProperty('fm_half', 'true')
            self._fold.setFixedSize(24, 24)
            self._fold.setIconSize(QSize(14, 14))
            self._fold.setCursor(Qt.CursorShape.PointingHandCursor)
            self._fold.clicked.connect(self._on_fold)
            self._fold.hide()
            self._link = QPushButton(self._line)
            self._link.setObjectName(LINK_NAME)
            self._link.setProperty('fm_criterion', 'true')
            self._link.setCursor(Qt.CursorShape.PointingHandCursor)
            self._link.clicked.connect(lambda _checked=False: self.linked.emit(self._role))
            self._link.hide()
            self._chips_box = QWidget(self._line)  # the labels of the features chosen, in place of their names
            self._chips_box.setObjectName('widget_selection_strip_chips')
            chips = QHBoxLayout(self._chips_box)
            chips.setContentsMargins(0, 0, 0, 0)
            chips.setSpacing(4)
            self._more = QLabel(self._chips_box)
            self._more.setObjectName('label_selection_strip_more')
            chips.addWidget(self._more)
            self._chips_box.hide()
            layout.addWidget(self._sign)
            layout.addWidget(self._caption)
            layout.addWidget(self._chips_box)
            layout.addWidget(self._arrow)
            layout.addWidget(self._value, 1)
            layout.addWidget(self._link)
            layout.addWidget(self._fold)
            column.addWidget(self._line)
            self._form = QWidget(self)
            self._form.setObjectName(FORM_NAME)
            form = QHBoxLayout(self._form)
            form.setContentsMargins(11, 0, 11, 9)
            form.setSpacing(6)
            self._form.hide()
            column.addWidget(self._form)
            self._take_height()

        # --- with the fields of the filter -------------------------------------------------

        def form(self):
            """Where the relation and the distance are put."""
            return self._form.layout()

        def is_joined(self) -> bool:
            return self._joined

        def is_folded(self) -> bool:
            return self._is_folded

        def set_joined(self, joined: bool, folded: bool = False) -> None:
            """The choice named, what it keeps beside it, and the form under them."""
            if (joined, folded) == (self._joined, self._is_folded):
                return
            self._joined, self._is_folded = joined, folded
            margins = self._line.layout().contentsMargins()
            self._line.layout().setContentsMargins(margins.left(), 0, 6 if joined else 12, 0)
            alignment = Qt.AlignmentFlag.AlignLeft if joined else Qt.AlignmentFlag.AlignRight
            self._value.setAlignment(alignment | Qt.AlignmentFlag.AlignVCenter)
            self.setProperty('fm_joined', 'true' if joined else 'false')
            for widget in (self, self._caption, self._arrow, self._value, self._more):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
            self._fold.setVisible(joined)
            self._form.setVisible(joined and not folded)
            if not joined:  # alone at the foot of EXPLORING: its look of before
                self.set_state("")
                self.set_link("")
                self.set_chips(())
            self._say()
            self.refresh_icons()
            self._take_height()

        def _on_fold(self, _checked=False) -> None:
            self.set_joined(self._joined, not self._is_folded)
            self.folded.emit(self._is_folded)

        def refresh_icons(self) -> None:
            from ..styles.mockup_design import plugin_is_dark, render_icon
            icon = render_icon('unfold' if self._is_folded else 'fold', plugin_is_dark(self))
            if icon is not None:
                self._fold.setIcon(icon)
            text = QCoreApplication.translate('DockChrome', "Show the relation and the distance" if self._is_folded
                                              else "Hide the relation and the distance")
            self._fold.setToolTip(text)
            self._fold.setAccessibleName(text)

        def _catalog(self) -> None:  # pragma: no cover - never called
            QCoreApplication.translate('DockChrome', "Show the relation and the distance")
            QCoreApplication.translate('DockChrome', "Hide the relation and the distance")

        # --- its look and its link (vector layer, with FILTERING) --------------------------------------------

        def state(self) -> str:
            """'' (its look of before), 'rest', 'chosen' or 'kept'."""
            return str(self.property(STATE_PROPERTY) or '')

        def set_state(self, state: str) -> None:
            """The look of ``state``, drawn again only when it, the selection colour of the project or the theme
            changed: it is said at each look of the dock."""
            from ..styles.mockup_design import plugin_is_dark, render_icon, tokens
            from .criteria_band import selection_color, chosen_look
            from ...core.modules.band_words import CHOSEN, KEPT
            dark = plugin_is_dark(self)
            selection = selection_color() if state == CHOSEN else None
            look = (state, (selection.name(), selection.alpha()) if selection is not None else None, dark)
            if look == self._look:
                return
            self._look = look
            ink = None
            if state == CHOSEN:
                from qgis.PyQt.QtGui import QColor
                sheet, ink = chosen_look(selection, QColor(tokens(dark)['fm_bg']), dark, STRIP_NAME)
                self.setStyleSheet(sheet)
            elif self.styleSheet():
                self.setStyleSheet("")
            if self.state() != state:
                self.setProperty(STATE_PROPERTY, state)
                self.style().unpolish(self)
                self.style().polish(self)
                edge = EDGE if state else 0
                for part, left in ((self._line, 12), (self._form, 11)):
                    margins = part.layout().contentsMargins()
                    part.layout().setContentsMargins(left - edge, margins.top(), margins.right(), margins.bottom())
            icon = None
            if state in (CHOSEN, KEPT):
                icon = render_icon('select' if state == CHOSEN else 'filter', dark,
                                   ink.name() if ink is not None else tokens(dark)['fm_accent'])
            if icon is None:
                self._sign.clear()
            else:
                self._sign.setPixmap(icon.pixmap(SIGN, SIGN))
            self._sign.setVisible(icon is not None)
            self._say()

        def link_role(self) -> str:
            return self._role

        # --- the labels of the features chosen ---------------------------------------------------------------

        def chips(self) -> list:
            """The labels shown, in their order; none while the band says the names in words (no room for them)."""
            if self._chips_box.isHidden():
                return []
            return [chip for chip in self._chips if not chip.isHidden()]

        def _chips_fit(self, room: int) -> bool:
            """The first label holds a name begun, with « +N » for the others, in ``room``."""
            chip = self._chips[0]
            chip.ensurePolished()
            self._more.ensurePolished()
            metrics = chip.fontMetrics()
            frame = metrics.horizontalAdvance("  ×") + 20
            need = min(min(CHIP_MOST, metrics.horizontalAdvance(str(chip.property('fm_text'))) + 2 + frame),
                       frame + metrics.horizontalAdvance("Mm…"))
            others = len(self._chip_names) - 1
            if others:
                need += self._more.fontMetrics().horizontalAdvance(f"+{others}") + self._chips_box.layout().spacing()
            return need <= room

        def set_chips(self, names: Sequence[str], keys: Sequence = ()) -> None:
            """A label with a cross for each feature of ``names``, in place of their names; none: the names said.
            ``keys``: what each one is (a feature id), given back by :meth:`chip_key` when its cross is clicked."""
            names = tuple(str(name) for name in names) if self._joined or self.state() else ()  # not the look of before
            keys = tuple(keys) if len(tuple(keys)) == len(names) else ()
            if (names, keys) == (self._chip_names, self._chip_keys):
                return
            self._chip_names, self._chip_keys = names, keys
            box = self._chips_box.layout()
            for chip in self._chips:
                box.removeWidget(chip)
                chip.hide()
                chip.deleteLater()
            self._chips = []
            for index, name in enumerate(names[:CHIPS_MADE]):
                chip = QPushButton(self._chips_box)
                chip.setObjectName(CHIP_NAME)
                chip.setProperty('fm_criterion', 'true')
                chip.setProperty('fm_text', name)
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                tip = QCoreApplication.translate('DockChrome', "Take back: {criterion}").format(criterion=name)
                chip.setToolTip(tip)
                chip.setAccessibleName(tip)
                chip.clicked.connect(lambda _checked=False, at=index: self._on_chip(at))
                box.insertWidget(index, chip)
                self._chips.append(chip)
            previous = self._chips_box  # the keyboard goes as the eye: the labels, the link, the fold
            for widget in self._chips + [self._link, self._fold]:
                QWidget.setTabOrder(previous, widget)
                previous = widget
            self._caption.setVisible(not names)
            self._chips_box.setVisible(bool(names))
            self._say()

        def chip_key(self, index: int):
            """The key given with the label at ``index`` (:meth:`set_chips`), None without one."""
            return self._chip_keys[index] if 0 <= index < len(self._chip_keys) else None

        def _on_chip(self, index: int) -> None:
            now = time.monotonic()
            if now < self._quiet_until:  # the label under the pointer may be the next one already
                return
            self._quiet_until = now + QApplication.doubleClickInterval() / 1000
            self.dropped.emit(index)

        def _fit_chips(self, room: int) -> None:
            """As many labels as ``room`` holds, in their order; the others counted, named in the tooltip."""
            gap = self._chips_box.layout().spacing()
            self._more.ensurePolished()
            left = []
            for index, chip in enumerate(self._chips):
                chip.ensurePolished()
                metrics = chip.fontMetrics()
                text = str(chip.property('fm_text'))
                frame = metrics.horizontalAdvance("  ×") + 20
                width = min(CHIP_MOST, metrics.horizontalAdvance(text) + 2 + frame)
                after = len(self._chip_names) - 1 - index  # counted if this label is the last one shown
                kept = self._more.fontMetrics().horizontalAdvance(f"+{after}") + gap if after else 0
                if left or (width > room - kept and index):
                    left.append(text)
                    chip.hide()
                    continue
                width = min(width, max(frame + metrics.horizontalAdvance("Mm…"), room - kept))  # a name begun
                shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width - frame)
                chip.setText(shown.replace("&", "&&") + "  ×")  # a lone & would make a shortcut and vanish
                chip.setFixedWidth(width)
                chip.show()
                room -= width + gap
            left += self._chip_names[len(self._chips):]  # never made: no room for them anyway
            self._more.setText(f"+{len(left)}" if left else "")
            self._more.setToolTip("\n".join(left[:TIP_LINES] + (["…"] if len(left) > TIP_LINES else [])))
            self._more.setVisible(bool(left))

        def link(self):
            return self._link

        def set_link(self, role: str, only: str = "") -> None:
            """``'clear'``: « Clear » takes the choice back; ``'unfilter'``: « Unfilter » removes the filter (of the
            source layer and of the layers to filter, or of the layer named ``only``: the band alone); '': none."""
            if (role, only) == (self._role, self._only):
                return
            self._role, self._only = role, only
            if role:
                if role == 'unfilter':
                    text = QCoreApplication.translate('DockChrome', "Unfilter")
                    tip = (QCoreApplication.translate('ActionTips', "Remove the filter of {}").format(only) if only
                           else QCoreApplication.translate(
                               'DockChrome', "Remove the filter of the source layer and of the layers to filter"))
                else:
                    text = QCoreApplication.translate('DockChrome', "Clear")
                    tip = QCoreApplication.translate('DockChrome', "Take back the features chosen in EXPLORING")
                self._link.setText(text)
                self._link.setToolTip(tip)
                self._link.setAccessibleName(tip)
            self._link.setVisible(bool(role))
            self._say()

        def _take_height(self) -> None:
            height = self._band
            self._line.setMaximumHeight(height)
            self._line.setMinimumHeight(height if self._joined else 0)  # alone, inside the edges of the band
            if self._joined and not self._is_folded:
                height += self._form.sizeHint().height()
            if height != self.maximumHeight():
                self.setFixedHeight(height)
                self.resized.emit()

        def fit(self) -> None:
            """Its fields changed."""
            self._take_height()

        # --- what it says ------------------------------------------------------------------

        def set_content(self, kind_value: str, caption: str, value: str, tooltip: str = "") -> None:
            """Show ``caption`` and ``value`` in the colours of ``kind_value``."""
            if self.property(KIND_PROPERTY) != kind_value:
                self.setProperty(KIND_PROPERTY, kind_value)
                for widget in (self, self._caption, self._value):
                    widget.setProperty(KIND_PROPERTY, kind_value)
                    widget.style().unpolish(widget)
                    widget.style().polish(widget)
            self._full_caption = caption
            self._value.set_full_text(value)
            self.setToolTip(tooltip)
            self._say()

        def _say(self) -> None:
            """The choice named gives its room to what it keeps, when the two are too long for the line."""
            caption = self._full_caption
            self._arrow.setVisible(self._joined and bool(self._value.full_text()))
            if self._joined or self.state():  # alone at the foot of EXPLORING too, with the looks of the band
                layout = self._line.layout()
                said = self._value.full_text()
                kept = self._value.fontMetrics().horizontalAdvance(said) + 4
                margins = layout.contentsMargins()
                beside = sum(part.sizeHint().width() + layout.spacing() for part in (self._sign, self._link)
                             if not part.isHidden())
                arrow = 0 if self._arrow.isHidden() else self._arrow.sizeHint().width() + layout.spacing()
                fold = 0 if self._fold.isHidden() else self._fold.width() + layout.spacing()
                room = self.width() - margins.left() - margins.right() - layout.spacing() - fold - arrow - kept - beside
                parts = whole_parts(said)
                if room < CAPTION_LEAST and len(parts) > 1:
                    # No room for the two: the word of what is kept goes whole before the name of the choice loses
                    # its letters, « 28 … »; its figure stays, with its unit (``_ElidedLabel.shortened``)
                    figure = self._value.fontMetrics().horizontalAdvance(parts[0] + " …") + 4
                    room += kept - figure
                if self._chips:  # labels while a name begun holds; else the names in words, what is kept readable
                    labelled = self._chips_fit(room)
                    self._chips_box.setVisible(labelled)
                    self._caption.setVisible(not labelled)
                    if labelled:
                        self._fit_chips(room)
                # A few letters of the name at least, while what is kept has its room; its first letter otherwise
                least = CAPTION_LEAST if room >= CAPTION_LEAST else CAPTION_FLOOR
                caption = self._caption.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight,
                                                                 max(least, room))
            self._caption.setText(caption)

        def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
            super().resizeEvent(event)
            if self._joined or self.state():
                self._say()

        def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
            super().changeEvent(event)
            if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange) and hasattr(self, '_form') \
                    and (self._joined or self.state()):
                self._say()  # the labels measured again in their new font

        def caption(self) -> str:
            return self._full_caption

        def value(self) -> str:
            return self._value.full_text()

        def kind(self) -> str:
            return self.property(KIND_PROPERTY) or ''
