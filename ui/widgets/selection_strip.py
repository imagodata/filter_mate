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

The texts are built by pure functions of this module (testable without Qt);
:class:`~ui.controllers.coverage_dock_extras.CoverageDockExtras` owns the widget,
translates the texts and refreshes it.
"""
import math
from decimal import Decimal
from typing import Callable, Optional, Sequence, Tuple

try:
    from qgis.PyQt.QtCore import QCoreApplication, QSize, Qt, pyqtSignal
    from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget
    QT_AVAILABLE = True
except ImportError:  # pragma: no cover - unit tests without Qt
    QT_AVAILABLE = False
    QFrame = QLabel = object

STRIP_NAME = 'frame_selection_strip'
CAPTION_NAME = 'label_selection_strip_caption'
VALUE_NAME = 'label_selection_strip_value'
FOLD_NAME = 'pushButton_selection_strip_fold'
FORM_NAME = 'widget_selection_strip_form'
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

    Without a selection the filter uses every feature of the source layer, except in
    single selection where it stops (see TaskParameterBuilder.get_and_validate_features).
    """
    if count or (count == 0 and groupbox == 'custom_selection' and has_expression):
        # A custom expression matching nothing filters the source down to nothing: "0 feature(s)".
        return translate("{0} feature(s)").format(f"{int(count):,}".replace(",", " "))
    if groupbox == 'single_selection':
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


# ---------------------------------------------------------------------------
# Widget
# ---------------------------------------------------------------------------

if QT_AVAILABLE:

    class _ElidedLabel(QLabel):
        """Label eliding its text in the middle instead of widening the dock."""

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
            super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, width)
                            if width else self._full)

    class SelectionStrip(QFrame):
        """Tinted line: a caption on the left, the selection value on the right (mono font)."""

        resized = pyqtSignal()  # another height: its form came, went or was folded
        folded = pyqtSignal(bool)  # by the user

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
            column = QVBoxLayout(self)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(0)
            self._line = QWidget(self)
            self._line.setObjectName('widget_selection_strip_line')
            layout = QHBoxLayout(self._line)
            layout.setContentsMargins(12, 0, 12, 0)
            layout.setSpacing(8)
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
            layout.addWidget(self._caption)
            layout.addWidget(self._arrow)
            layout.addWidget(self._value, 1)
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
            for widget in (self, self._caption, self._arrow, self._value):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
            self._fold.setVisible(joined)
            self._form.setVisible(joined and not folded)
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
            if self._joined:
                layout = self._line.layout()
                kept = self._value.fontMetrics().horizontalAdvance(self._value.full_text()) + 4
                margins = layout.contentsMargins()
                room = (self.width() - margins.left() - margins.right() - 24 - 3 * layout.spacing()
                        - self._arrow.sizeHint().width() - kept)
                caption = self._caption.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight, max(60, room))
            self._caption.setText(caption)

        def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
            super().resizeEvent(event)
            if self._joined:
                self._say()

        def caption(self) -> str:
            return self._full_caption

        def value(self) -> str:
            return self._value.full_text()

        def kind(self) -> str:
            return self.property(KIND_PROPERTY) or ''
