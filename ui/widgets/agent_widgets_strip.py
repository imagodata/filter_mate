# -*- coding: utf-8 -*-
"""The widgets the agent made, drawn above the line to ask: a range, ticked values, a number.

Widgets only: each one says what the user changed, the controller filters the layer and keeps the state.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Dict, Sequence

from qgis.PyQt.QtCore import QCoreApplication, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from ...core.agent.widgets import CHART, RANGE, STAT, VALUES
from ...core.modules.widget_types import BARS, CATEGORIES, HISTOGRAM, SELECTION, chart_format
from ..styles.mockup_design import plugin_is_dark, tokens
from .agent_thread import plain_tooltip
from . import row_controls
from .row_controls import (  # noqa: F401 - compatibility exports for the existing dashboard API
    APPLY_DELAY_MS, CHART_ROW, HISTOGRAM_HEIGHT, RANGE_HISTOGRAM_HEIGHT, RANGE_HISTOGRAM_MIN_WIDTH,
    VALUES_MAX_HEIGHT, ChartView, number_text, short_number, value_text,
)

STRIP_MAX_HEIGHT = 260


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentWidgets", text)


def default_title(widget: Dict[str, Any]) -> str:
    if widget["kind"] in (RANGE, VALUES, CHART):
        return widget["field"] or QCoreApplication.translate("Modules", "Chart")
    aggregate = {"count": _tr("Count"), "sum": _tr("Sum"), "mean": _tr("Mean"), "min": _tr("Minimum"),
                 "max": _tr("Maximum")}[widget["aggregate"]]
    return f"{aggregate} · {widget['field']}" if widget["field"] else aggregate


def _shape(widget: Dict[str, Any]) -> tuple:
    """What a card is drawn from, but its state (bounds, ticked values)."""
    return (widget["id"], widget["kind"], widget["title"], widget["field"], widget["layer_id"],
            tuple(map(str, widget.get("values", ()))), widget.get("minimum"), widget.get("maximum"),
            widget.get("mode"), widget.get("shape"), widget.get("scope"),
            widget.get("data_expression"), widget.get("label_expression"))


class WidgetCard(QFrame):
    """One dashboard card: title, removal, errors and a registered row control."""

    changed = pyqtSignal(object)
    remove_requested = pyqtSignal(str)
    picks_changed = pyqtSignal(str)

    def __init__(self, widget: Dict[str, Any], parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_widget")
        self.control = row_controls.build(widget, self)
        self.widget = self.control.widget
        self.control.changed.connect(self.changed)
        if hasattr(self.control, "picked_changed"):
            self.control.picked_changed.connect(lambda _picked: self.picks_changed.emit(self.widget["id"]))
        # Keep the card interface used by the dashboard, controller and existing Qt checks.
        for name in ("low", "high", "values", "chart", "histogram", "note", "value"):
            setattr(self, name, getattr(self.control, name))
        self._timer = self.control._timer
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(4)
        self.title = QLabel(widget["title"] or default_title(widget), self)
        self.title.setObjectName("label_agent_widget_title")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setToolTip(plain_tooltip(widget["layer_name"]))
        self.layer = QLabel(widget["layer_name"], self)
        self.layer.setObjectName("label_agent_widget_layer")
        self.layer.setTextFormat(Qt.TextFormat.PlainText)
        remove = QToolButton(self)
        remove.setObjectName("toolButton_agent_widget_remove")
        remove.setText("✕")
        remove.setAutoRaise(True)
        remove.setToolTip(_tr("Remove this widget; the filter it set stays until you change it"))
        remove.clicked.connect(lambda: self.remove_requested.emit(self.widget["id"]))
        head.addWidget(self.title)
        head.addWidget(self.layer, 1)
        if self.control.inline:
            head.addWidget(self.control)
        if widget["kind"] in (CHART, STAT):
            options = QToolButton(self)
            options.setObjectName("toolButton_agent_widget_options")
            options.setText("⋯")
            options.setAutoRaise(True)
            options.setToolTip(_tr("Widget options"))
            options.setAccessibleName(_tr("Widget options"))
            options.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QMenu(options)
            options.setMenu(menu)
            if widget["kind"] == CHART:
                self._add_options(menu.addMenu(_tr("Chart format")), row_controls.chart_formats(),
                                  chart_format(widget), self._change_format)
            self._add_options(menu.addMenu(_tr("Data scope")), row_controls.summary_scopes(),
                              widget.get("scope", SELECTION), self._change_scope)
            menu.addAction(QCoreApplication.translate("Modules", "Edit widget"), self._edit_summary)
            head.addWidget(options)
        head.addWidget(remove)
        layout.addLayout(head)
        if not self.control.inline:
            layout.addWidget(self.control)
        self.error = QLabel(self)
        self.error.setObjectName("label_agent_widget_error")
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.hide()
        layout.addWidget(self.error)

    def _edit_summary(self):
        from ...adapters.agent import agent_widgets
        from ...core.modules.errors import WidgetError
        from ..dialogs.module_editor import WidgetEditor

        editor = WidgetEditor(self.widget, self, fixed_source=True)

        def save():
            try:
                row = agent_widgets.edit_summary(self.widget, editor.description())
            except WidgetError as exc:
                editor.show_error(str(exc))
                return
            editor.close()
            self.changed.emit(row)

        editor.submitted.connect(save)
        editor.show()

    @staticmethod
    def _add_options(menu, options, current, on_change):
        for value, label in options:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == current)

            def choose(_checked=False, value=value, action=action):
                action.setChecked(value == current)
                if value != current:
                    on_change(value)

            action.triggered.connect(choose)

    def _change_format(self, shape):
        row = dict(self.widget, mode=HISTOGRAM if shape == HISTOGRAM else CATEGORIES)
        row.pop("shape", None)
        if shape not in (BARS, HISTOGRAM):
            row["shape"] = shape
        self.changed.emit(row)

    def _change_scope(self, scope):
        row = dict(self.widget)
        row.pop("scope", None)
        if scope != SELECTION:
            row["scope"] = scope
        self.changed.emit(row)

    @property
    def applied(self) -> Dict[str, Any]:
        return self.control.applied

    @property
    def bars(self):
        return self.control.bars

    def flush(self) -> bool:
        return self.control.flush()

    def set_value(self, text: str) -> None:
        self.control.set_value(text)

    def set_bars(self, bars) -> None:
        self.control.set_bars(bars)

    def set_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))


class WidgetsStrip(QFrame):
    """The cards of the widgets of the project; hidden when there is none."""

    changed = pyqtSignal(object)
    remove_requested = pyqtSignal(str)
    picks_changed = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_agent_widgets")
        self.cards: Dict[str, WidgetCard] = {}
        self._shape = ()
        self._area = QScrollArea(self)
        self._area.setWidgetResizable(True)
        self._area.setFrameShape(QFrame.Shape.NoFrame)
        self._area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._inner = QWidget(self._area)
        self._column = QVBoxLayout(self._inner)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(4)
        self._column.addStretch(1)
        self._area.setWidget(self._inner)
        self._area.setMaximumHeight(STRIP_MAX_HEIGHT)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._area)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        # The height of new cards is known once they are shown, on the next turn of the event loop (see _fit). A
        # timer of the strip, not QTimer.singleShot: it never fires for a strip deleted meanwhile.
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(0)
        self._fit_timer.timeout.connect(self._fit)
        self.hide()

    def set_widgets(self, widgets: Sequence[Dict[str, Any]]) -> None:
        """Draw ``widgets``; a card the user is moving is not drawn again when only its state changed."""
        shape = tuple(_shape(widget) for widget in widgets)
        states = {widget["id"]: widget for widget in widgets}
        if shape == self._shape and all(card.widget == states.get(key) for key, card in self.cards.items()):
            return
        # What was typed or ticked in the last moments is applied before its card goes, and drawn again as it is
        # now (``widgets`` was read before), unless its widget was removed or changed meanwhile (✕, an undo): its
        # filter stays as it was.
        flushed = {key: card for key, card in self.cards.items() if states.get(key) == card.applied and card.flush()}
        drawn = dict(self.cards)
        for card in self.cards.values():
            self._column.removeWidget(card)  # deleteLater alone leaves it in the column, measured, until it goes
            card.blockSignals(True)  # what hiding it commits is not applied
            card.hide()
            card.deleteLater()
        self.cards = {}
        for widget in widgets:
            old = flushed.get(widget["id"])
            card = WidgetCard(old.widget if old is not None else widget, self._inner)
            if old is not None:  # with what applying it answered, said to the card that went
                card.set_error(old.error.text())
            before = drawn.get(widget["id"])
            if before is not None and before.bars is not None and _shape(before.widget) == _shape(widget):
                card.set_bars(before.bars)  # until they are read again (the stat timer): no card without its bars
            card.changed.connect(self.changed)
            card.remove_requested.connect(self.remove_requested)
            card.picks_changed.connect(self.picks_changed.emit)
            self._column.insertWidget(self._column.count() - 1, card)
            self.cards[widget["id"]] = card
        self._shape = shape
        self.setVisible(bool(widgets))
        self._fit_timer.start()
        self.refresh_look()

    def picks(self):
        """Read choices from the live controls; a rebuilt card has no retained choice."""
        return {key: deepcopy(card.control.picked) for key, card in self.cards.items()
                if card.widget.get("kind") == CHART and getattr(card.control, "picked", None) is not None}

    def clear_picks(self, layer_id, *, scope=None):
        for card in self.cards.values():
            if (card.widget.get("kind") == CHART and (layer_id is None or card.widget.get("layer_id") == layer_id)
                    and (scope is None or card.widget.get("scope") == scope)):
                card.control.clear_pick()

    def set_selection(self, row_id, counts=None, note=""):
        card = self.cards.get(row_id)
        if card is not None:
            card.control.set_selection(counts, note)
            self._fit_timer.start()

    def _fit(self) -> None:
        """As high as the cards, up to STRIP_MAX_HEIGHT, then they scroll.

        Run once the cards are laid out: a card just added is shown on the next turn of the event loop, and a hidden
        one counts for nothing. The height is fixed both ways: the scroll area keeps the size hint it had first.
        """
        self._inner.adjustSize()
        width = self._area.viewport().width()
        column = self._column
        height = column.totalHeightForWidth(width) if column.hasHeightForWidth() else self._inner.sizeHint().height()
        self._area.setFixedHeight(min(height, STRIP_MAX_HEIGHT))
        self.updateGeometry()

    def set_value(self, widget_id: str, text: str) -> None:
        card = self.cards.get(widget_id)
        if card is not None:
            card.set_value(text)

    def set_bars(self, widget_id: str, bars) -> None:
        card = self.cards.get(widget_id)
        if card is not None:
            card.set_bars(bars)
            self._fit_timer.start()

    def set_error(self, widget_id: str, text: str) -> None:
        card = self.cards.get(widget_id)
        if card is not None:
            card.set_error(text)
            self._fit_timer.start()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._fit_timer.start()  # wrapped lines (an error) take another height at another width

    def refresh_look(self) -> None:
        palette = tokens(plugin_is_dark(self))
        for card in self.cards.values():
            if card.chart is not None:
                card.chart.accent = QColor(palette['fm_accent'])
                card.chart.muted = QColor(palette['fm_text_muted'])
                card.chart.update()
            if card.histogram is not None:
                card.histogram.set_accent(QColor(palette['fm_accent']))
        self.setStyleSheet(
            f"QFrame#frame_agent_widget {{ border: 1px solid {palette['fm_group_border']}; border-radius: 6px; }}"
            "QLabel#label_agent_widget_title { font-weight: 600; }"
            f"QLabel#label_agent_widget_layer {{ color: {palette['fm_text_muted']}; font-size: 11px; }}"
            f"QLabel#label_agent_widget_note {{ color: {palette['fm_text_muted']}; font-size: 11px; }}"
            "QLabel#label_agent_widget_value { font-size: 15px; font-weight: 600; }"
            "QLabel#label_agent_widget_error { color: #c0392b; font-size: 11px; }"
            f"QPushButton#pushButton_agent_widget_tick {{ color: {palette['fm_accent']}; border: none; padding: 0 6px;"
            " font-size: 11px; }")
