# -*- coding: utf-8 -*-
"""FILTERING as the mockup of 16/12/2026 shows it: three cards, and the relation and the distance in the band above.

Nothing is made twice but what is shown: the field of the layers to filter opens a view on the model of the combo box of
the form, the four words of « With the filter already set » are the key and the two operators of before, and the fields of
the relation, of the buffer and of the options are those of the form, lent and given back (``Loan``).
"""
from __future__ import annotations

import logging
from typing import Any, List, Mapping, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, QSettings, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ..widgets.criteria_band import fit_relation_row
from ...infrastructure.wording import labelled
from ..widgets.row_card import BAND, EDGE, RowCard
from .mockup_layout import fit_group
from .widget_rows import GRIP

logger = logging.getLogger("FilterMate")

TARGETS = "checkableComboBoxLayer_filtering_layers_to_filter"
TARGETS_KEY = "pushButton_checkable_filtering_layers_to_filter"
COMBINE_KEY = "pushButton_checkable_filtering_current_layer_combine_operator"
SOURCE_OPERATOR = "comboBox_filtering_source_layer_combine_operator"
OTHERS_OPERATOR = "comboBox_filtering_other_layers_combine_operator"
RELATION_KEY = "pushButton_checkable_filtering_geometric_predicates"
RELATION = "comboBox_filtering_geometric_predicates"
BUFFER_KEY = "pushButton_checkable_filtering_buffer_value"
DISTANCE = "mQgsDoubleSpinBox_filtering_buffer_value"
BY_EXPRESSION = "mPropertyOverrideButton_filtering_buffer_value_property"
ENDS = "comboBox_filtering_buffer_type"
ENDS_KEY = "pushButton_checkable_filtering_buffer_type"
SEGMENTS = "mQgsSpinBox_filtering_buffer_segments"
TARGET_CENTROIDS = "checkBox_filtering_use_centroids_distant_layers"
SOURCE_CENTROID = "checkBox_filtering_use_centroids_source_layer"
DEFAULT_RELATION = "Intersect"  # what an empty relation means (core/modules/spatial.py)
FOLDED_KEY = "FilterMate/band_folded"
OPTION_FIELD = 110  # px: the fields of the options, one under the other (mockup)
MOST_OUTCOMES = 4  # layers said one by one under the word chosen
# The four words, and the operators (their place in the combo boxes: AND, AND NOT, OR) they set on both sides
WAYS = (("replace", None), ("refine", 0), ("add", 2), ("exclude", 1))
PASSIVE_KEYS = (Qt.Key.Key_Tab, Qt.Key.Key_Backtab, Qt.Key.Key_Escape, Qt.Key.Key_Shift, Qt.Key.Key_Control,
                Qt.Key.Key_Alt, Qt.Key.Key_Meta, Qt.Key.Key_CapsLock)


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def _catalog() -> None:  # pragma: no cover - never called
    """The words of ``WAYS``, for pylupdate."""
    _tr("Replace")
    _tr("Refine")
    _tr("Add")
    _tr("Exclude")
    _tr("With the filter already set")
    _tr("More options")


class Loan:
    """Widgets of the form put elsewhere, then given back to the very place they had."""

    def __init__(self) -> None:
        self._origins: List[tuple] = []

    def __bool__(self) -> bool:
        return bool(self._origins)

    def take(self, widget: Any, layout: Any, stretch: int = 0) -> None:
        from .dock_chrome import _layout_holding
        origin = _layout_holding(widget.parentWidget(), widget) if widget.parentWidget() is not None else None
        if origin is None:
            return
        at = origin.indexOf(widget)
        kept = (widget, origin, at, origin.stretch(at) if hasattr(origin, "stretch") else 0,
                origin.itemAt(at).alignment(), widget.isHidden(), widget.minimumWidth(), widget.maximumWidth())
        origin.removeWidget(widget)
        layout.addWidget(widget, stretch)
        widget.setVisible(not kept[5])
        self._origins.append(kept)

    def give_back(self) -> None:
        origins, self._origins = self._origins, []
        for widget, layout, at, stretch, alignment, hidden, least, most in reversed(origins):
            try:
                widget.setMinimumWidth(least)
                widget.setMaximumWidth(most)
                layout.insertWidget(min(at, layout.count()), widget, stretch, alignment)
                widget.setVisible(not hidden)
            except RuntimeError:  # this one went away
                continue


class LiveFields(QObject):
    """Fields shown without their key: ready to be used, and the first use turns their key on.

    The dock greys them with their key, and a value changed with the key off would be forgotten: the key goes on
    before the field gets the click, the wheel or the letter.
    """

    def __init__(self, key: Any, fields: Sequence[Any], held: Any = None, first: Any = None) -> None:
        """``held(field)``: True for a field that stays greyed for a reason of its own. ``first``: the fields whose
        key this one waits for (no distance without a relation)."""
        super().__init__(key)
        self._key, self._fields, self._held, self._first = key, list(fields), held, first
        self._parts: List[Any] = []
        self._on = self._busy = False

    def set_on(self, on: bool) -> None:
        if on == self._on:
            return
        self._on = on
        if on:
            self._parts = [self._key]
            for field in self._fields:
                self._parts += [field] + [child for child in field.findChildren(QWidget)
                                          if child.window() is field.window()]
            for part in self._parts:
                part.installEventFilter(self)
            self.sync()
            return
        for part in self._parts:
            try:
                part.removeEventFilter(self)
            except RuntimeError:
                pass
        self._parts = []
        for field in self._fields:
            if not self._key.isChecked():
                field.setEnabled(False)  # greyed with its key, as before

    def sync(self) -> None:
        if not self._on or self._busy:
            return
        self._busy = True
        try:
            ready = self.ready()
            for field in self._fields:
                wanted = ready and not (self._held is not None and self._held(field))
                if field.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled) == wanted:
                    field.setEnabled(wanted)
        finally:
            self._busy = False

    def ready(self) -> bool:
        return not self._key.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled) \
            or (self._first is not None and self._first.ready())

    def use(self) -> None:
        if self._key.isChecked():
            return
        if self._first is not None:
            self._first.use()
        self._key.setChecked(True)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        kind = event.type()
        if kind == QEvent.Type.EnabledChange:
            if watched is self._key or watched in self._fields:
                self.sync()
        elif watched is not self._key and watched.isEnabled():
            if (kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton) \
                    or (kind == QEvent.Type.Wheel and watched.hasFocus()) \
                    or (kind == QEvent.Type.KeyPress and event.key() not in PASSIVE_KEYS):
                self.use()
        return False


class _Anchor(QWidget):
    """What the key of a card is centred on: the band of the card, not the whole of it.

    It stays shown in a folded card. QGIS hides all a card holds when it folds it; the key lost what it was centred
    on and went up against the key before it, 9 px above its band, or 56 px with the card before it left open
    (measured on 20/12/2026). The band is still there when the card is folded, and so is this."""

    def __init__(self, card: Any) -> None:
        super().__init__(card)
        self.setObjectName("widget_card_band")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(0, 0, 1, BAND)
        self.lower()

    def setVisible(self, visible: bool) -> None:  # noqa: N802 - Qt name
        super().setVisible(True)  # it draws nothing, and is seen no further than its card is


class _Phrase(QLabel):
    """A line that wraps, as high as the width it has asks. Qt asks a card that holds one for the height of a narrower
    card: the page kept a line empty."""

    def __init__(self, parent: Any) -> None:
        super().__init__(parent)
        self.setWordWrap(True)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt name
        return False

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(super().sizeHint().width(), self.heightForWidth(max(1, self.width())))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(super().minimumSizeHint().width(), self.heightForWidth(max(1, self.width())))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.updateGeometry()


class FilterCard(RowCard):
    """``heading``: the name and the grip of its row, for the layout editor. The card says the name: the grip stands at
    the right of its band, over it and not in it, for what the card holds is greyed while its row is edited."""

    heading: Any = None

    def __init__(self, title: str, name: str, parent: Any) -> None:
        super().__init__(parent)
        self.setObjectName(name)
        self.setProperty("fm_row_group", True)
        self._source = title
        self.setTitle(_tr(title))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        for setter, value in (("setSaveCollapsedState", False), ("setSaveCheckedState", False)):
            if hasattr(self, setter):
                getattr(self, setter)(value)
        self.body = QVBoxLayout(self)
        fit_group(self)  # the band, the arrow and the margins of every other group
        self.anchor = _Anchor(self)

    def hold(self, heading: Any, on: bool) -> None:
        column = heading.parentWidget().layout()
        heading.layout().itemAt(0).widget().setVisible(not on)
        if on:
            column.removeWidget(heading)
        else:
            column.insertWidget(0, heading)
        self.heading = heading if on else None
        self._place_grip()

    def _place_grip(self) -> None:
        if self.heading is not None:
            # Not the size its layout asks: it is none while the grip is hidden, before and between the sessions.
            left = self.x() + (EDGE if self.isRightToLeft() else self.width() - EDGE - GRIP)
            self.heading.setGeometry(left, self.y() + (BAND - GRIP) // 2, GRIP, GRIP)
            self.heading.raise_()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == QEvent.Type.LanguageChange and getattr(self, "_source", ""):
            self.setTitle(_tr(self._source))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._place_grip()

    def moveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().moveEvent(event)
        self._place_grip()


class OptionLine(QWidget):
    """A name at the left, its field at the right."""

    def __init__(self, text: str, parent: Any) -> None:
        super().__init__(parent)
        self.setObjectName("widget_option_line")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.label = QLabel(text, self)
        self.label.setWordWrap(True)
        self.label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.label, 1)


class MirrorBox(QCheckBox):
    """A check box with its words for one the form draws as an icon (``original``), which stays the one that is read."""

    def __init__(self, original: Any, text: str, name: str, parent: Any) -> None:
        super().__init__(text, parent)
        self.setObjectName(name)
        self._original = original
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._press)
        original.installEventFilter(self)
        original.toggled.connect(lambda _on=False: self.sync())
        self.sync()

    def _press(self, _checked: bool = False) -> None:
        self._original.click()
        self.sync()

    def sync(self) -> None:
        blocked = self.blockSignals(True)
        self.setTristate(self._original.isTristate())
        self.setCheckState(self._original.checkState())
        self.blockSignals(blocked)
        self.setEnabled(not self._original.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled))
        self.setToolTip(self._original.toolTip())

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if watched is self._original and event.type() in (QEvent.Type.EnabledChange, QEvent.Type.ToolTipChange):
            self.sync()
        return False


class _Elided(QLabel):
    """The name of a layer, cut where the room ends: the tooltip of the line says it whole."""

    def __init__(self, parent: Any) -> None:
        super().__init__(parent)
        self._whole = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def say(self, text: str) -> None:
        self._whole = text
        self._cut()

    def _cut(self) -> None:
        self.setText(self.fontMetrics().elidedText(self._whole, Qt.TextElideMode.ElideRight, max(1, self.width())))

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._cut()


class Outcomes(QWidget):
    """What the word chosen leaves in each layer once Filter is clicked: « Trees   36 → 12 »."""

    def __init__(self, parent: Any) -> None:
        super().__init__(parent)
        self.setObjectName("widget_filtering_outcomes")
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(8)
        self._grid.setVerticalSpacing(2)
        self._grid.setColumnStretch(0, 1)
        self._lines: List[tuple] = []
        self.more = QLabel(self)
        self.more.setObjectName("label_filtering_outcomes_more")
        self.more.setProperty("fm_muted", "true")
        self._grid.addWidget(self.more, MOST_OUTCOMES, 0, 1, 2)
        self.hide()

    def show_lines(self, lines: Sequence[Tuple[str, int, int]]) -> None:
        shown = list(lines) if len(lines) <= MOST_OUTCOMES else list(lines[:MOST_OUTCOMES - 1])
        while len(self._lines) < len(shown):
            name, figure = _Elided(self), QLabel(self)
            name.setObjectName("label_filtering_outcome_layer")
            figure.setObjectName("label_filtering_outcome")
            figure.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._grid.addWidget(name, len(self._lines), 0)
            self._grid.addWidget(figure, len(self._lines), 1)
            self._lines.append((name, figure))
        for row, (name, figure) in enumerate(self._lines):
            used = row < len(shown)
            if used:
                layer, before, after = shown[row]
                name.say(layer)
                figure.setText(_figure(before, after))
                for part in (name, figure):
                    part.setToolTip(_tr("{layer}: {before} shown now, {after} after Filter").format(
                        layer=layer, before=number(before), after=number(after)))
            name.setVisible(used)
            figure.setVisible(used)
        rest = lines[len(shown):]
        self.more.setText(_tr("and {n} more").format(n=len(rest)) if rest else "")
        self.more.setToolTip(told(rest))
        self.more.setVisible(bool(rest))
        self.setVisible(bool(lines))
        self.updateGeometry()

    def said(self) -> List[Tuple[str, str]]:
        return [(name._whole, figure.text()) for name, figure in self._lines if not name.isHidden()]


ABOUT = "≈\u00a0"  # before what PostgreSQL estimates, never cut from its number (as panel_criteria.ABOUT)


def number(value: int) -> str:
    """« 12 345 », « ≈ 12 345 » for what PostgreSQL estimates (``feature_count.Estimate``)."""
    from ...adapters.qgis.feature_count import Estimate
    return f"{ABOUT if isinstance(value, Estimate) else ''}{int(value):,}".replace(",", "\u202f")


def _figure(before: int, after: int) -> str:
    return f"{number(before)} → {number(after)}"


def told(lines: Sequence[Tuple[str, int, int]]) -> str:
    return "\n".join(labelled(layer, _figure(before, after)) for layer, before, after in lines)


class FilteringCards(QObject):
    """The cards of FILTERING and the form of the band, over the fields of ``dock``."""

    def __init__(self, dock: Any, editor: Any) -> None:
        super().__init__(dock)
        self._dock, self._editor = dock, editor
        self.on = self.joined = False
        self._made = False
        self._options_loan, self._band_loan = Loan(), Loan()
        self._strip: Any = None
        self._labels: List[Any] = []
        self._default_text: Optional[str] = None
        self._clears = True
        self._outcomes: dict = {}  # {word: what it would leave in each layer}
        self._cover: Any = None  # the least cover lent to its line, and the words before its number
        self._source_icon_hidden: Optional[bool] = None  # the icon of the centroid of the source, before the cards
        self.on_change: Any = None  # called when a setting of the filter changed
        self._relation_timer = QTimer(self)
        self._relation_timer.setSingleShot(True)
        self._relation_timer.setInterval(0)
        self._relation_timer.timeout.connect(self._relation_closed)

    def _of(self, name: str) -> Any:
        return getattr(self._dock, name, None)

    def rows(self) -> tuple:
        return self._editor.rows.get("filtering.targets"), self._editor.rows.get("filtering.combine")

    # --- made once ----------------------------------------------------------------------------

    def _ready(self) -> bool:
        return all(self._of(name) is not None for name in (
            TARGETS, TARGETS_KEY, COMBINE_KEY, SOURCE_OPERATOR, OTHERS_OPERATOR, RELATION_KEY, RELATION, BUFFER_KEY,
            DISTANCE, BY_EXPRESSION, ENDS, SEGMENTS, TARGET_CENTROIDS, SOURCE_CENTROID)) \
            and all(row is not None for row in self.rows()) and "filtering" in self._editor.hosts

    def _make(self) -> None:
        from ..widgets.layer_list import LayersField
        from ..widgets.segments import Segments
        self._made = True
        targets, combine = self.rows()
        page = self._editor.hosts["filtering"].page

        self.targets = FilterCard("Layers to filter", "groupBox_filtering_targets", targets.holder)
        self.field = LayersField(self._of(TARGETS), self.targets, "comboBox_option_targets", _tr("Layers to filter"))
        self.list = self.field.list
        self.list.used.connect(self._use_targets)
        self.list.checked.connect(self._target_checked)
        self.targets.body.addWidget(self.field)
        targets.holder.layout().addWidget(self.targets)

        self.combine = FilterCard("With the filter already set", "groupBox_filtering_combine", combine.holder)
        self.ways = Segments([(key, _tr(key.capitalize()), self.phrase(key)) for key, _index in WAYS], self.combine)
        self.ways.chosen.connect(self.choose_way)
        self.said = _Phrase(self.combine)
        self.said.setObjectName("label_filtering_combine")
        self.said.setProperty("fm_muted", "true")
        self.combine.body.addWidget(self.ways)
        self.combine.body.addWidget(self.said)
        self.outcomes = Outcomes(self.combine)
        self.combine.body.addWidget(self.outcomes)
        combine.holder.layout().addWidget(self.combine)

        self.options = FilterCard("More options", "groupBox_filtering_options", page)
        self.target_centroids = MirrorBox(self._of(TARGET_CENTROIDS), _tr("Centroids instead of outlines"),
                                          "checkBox_option_target_centroids", self.options)
        self.source_centroid = MirrorBox(self._of(SOURCE_CENTROID), _tr("Centroid of what is chosen"),
                                         "checkBox_option_source_centroid", self.options)
        self.options.body.addWidget(self.target_centroids)
        self.options.body.addWidget(self.source_centroid)
        self.lines = {}
        for name, text in ((ENDS, _tr("Buffer ends")), (SEGMENTS, _tr("Buffer segments")),
                           (BY_EXPRESSION, _tr("Distance by an expression")), ("coverage", _tr("Covered at least"))):
            self.lines[name] = OptionLine(text, self.options)
            self.options.body.addWidget(self.lines[name])
        self.lines["coverage"].hide()
        if hasattr(self.options, "setCollapsed"):
            self.options.setCollapsed(True)

        # The relations in the language of the user, in their list and in the band (« Intersecte »); the list keeps
        # their names of the catalog, that everything reads
        from ..widgets.shown_words import ShownWords
        from ..widgets.spatial_row import predicate_word
        self.relation_words = ShownWords(self._of(RELATION), predicate_word)

        buffer_key = self._of(BUFFER_KEY)
        relation = LiveFields(self._of(RELATION_KEY), [self._of(RELATION)])
        self.live = [relation, LiveFields(buffer_key, [self._of(DISTANCE)],
                                          lambda _field: self._of(BY_EXPRESSION).isActive(), relation)]
        self.live_options = [LiveFields(buffer_key, [self._of(ENDS), self._of(SEGMENTS), self._of(BY_EXPRESSION)],
                                        first=relation)]
        for name in (TARGETS_KEY, COMBINE_KEY, RELATION_KEY, BUFFER_KEY):
            self._of(name).toggled.connect(self._changed)
        self._of(TARGETS_KEY).clicked.connect(lambda on=False: self._target_checked() if on else None)
        # Never the signal the dock connects for a field (ui/managers/configuration_manager.py): it takes it off and
        # puts it back at each change of layer, and a slot of ours left there makes it skip the second half.
        for name in (SOURCE_OPERATOR, OTHERS_OPERATOR):
            self._of(name).currentTextChanged.connect(self._changed)
        self._of(ENDS).currentIndexChanged.connect(self._changed)
        for name in (DISTANCE, SEGMENTS):
            self._of(name).textChanged.connect(self._changed)
        for model in (self._of(TARGETS).model(), self._of(RELATION).model()):
            model.dataChanged.connect(self._changed)
        self._of(TARGETS).centroidsChanged.connect(self._changed)
        self._of(BY_EXPRESSION).activated.connect(self._changed)
        # An expression of distance edited while it is active: the band waits again (Checkpoint, 19/12/2026). It is the
        # signal the dock connects, and the one of this button that says it: changeSignalState keeps its own apart.
        self._of(BY_EXPRESSION).changed.connect(self._changed)

    # --- on and off ---------------------------------------------------------------------------

    def set_on(self, on: bool) -> bool:
        """The cards instead of the rows. True when they came or went."""
        if on == self.on or (on and not self._made and not self._ready()):
            return False
        if on and not self._made:
            self._make()
        self.on = on
        for row, card in zip(self.rows(), (self.targets, self.combine)):
            row.control.setVisible(not on)
            card.setVisible(on)
            card.hold(row.heading, on)
            row.card, row.anchor = (card, card.anchor) if on else (None, None)
        host = self._editor.hosts["filtering"]
        host.extras = [widget for widget in host.extras if widget is not self.options] + ([self.options] if on else [])
        if on:
            self._borrow_options()
        else:
            host.values.removeWidget(self.options)
            for live in self.live_options:
                live.set_on(False)
            self._options_loan.give_back()
            if self._cover is not None:
                spin, prefix = self._cover
                self._cover = None
                spin.setPrefix(prefix)
                spin.removeEventFilter(self)
        self.options.setVisible(on)
        self._hold_source_icon(on)
        self.sync()
        return True

    def _hold_source_icon(self, on: bool) -> None:
        """The centroid of what is chosen is a line of « More options » (``source_centroid``): the icon the form shows
        beside the source layer said the same twice, and goes while the cards are there (asked on 18/12/2026). The
        rows of 5.1.1 have it back, shown or not as they left it."""
        icon = self._of(SOURCE_CENTROID)
        if icon is None:
            return
        if on:
            if self._source_icon_hidden is None:
                self._source_icon_hidden = icon.isHidden()
            icon.hide()
        elif self._source_icon_hidden is not None:
            icon.setVisible(not self._source_icon_hidden)
            self._source_icon_hidden = None

    def _borrow_options(self) -> None:
        for name in (ENDS, SEGMENTS, BY_EXPRESSION):
            field = self._of(name)
            self._options_loan.take(field, self.lines[name].layout())
            if name != BY_EXPRESSION:
                field.setMaximumWidth(OPTION_FIELD)
                field.setMinimumWidth(OPTION_FIELD)
        for live in self.live_options:
            live.set_on(True)

    def take_coverage(self, spin: Any) -> None:
        """The least cover asked from a raster or a point cloud, beside the options of the buffer."""
        if spin is not None and self.on and spin.parentWidget() is not self.lines["coverage"]:
            self._options_loan.take(spin, self.lines["coverage"].layout())
            spin.setFixedWidth(OPTION_FIELD)
            self._cover = spin, spin.prefix()
            spin.setPrefix("")  # its line says it
            spin.installEventFilter(self)
        if self._made and spin is not None:
            self.lines["coverage"].setVisible(not spin.isHidden())

    def holder(self) -> Any:
        """The band that holds the relation and the distance, None while they are on their rows."""
        return self._strip

    def set_joined(self, strip: Any, panel: bool = False) -> bool:
        """The relation and the distance in ``strip`` (None: on their rows): the band of EXPLORING, joined; or, with
        ``panel``, the band of the panels while a panel of widgets stands above FILTERING in the place of EXPLORING
        (asked by the user on 18/12/2026), ``joined`` staying False: what EXPLORING chooses is not their source then.
        True when they moved."""
        holder = strip if strip is not None and self.on else None
        if holder is self._strip:
            return False
        if self._strip is not None and holder is not None:  # from a band to another: back on their rows first
            self.set_joined(None)
        self.joined = holder is not None and not panel
        relation, distance = self._of(RELATION), self._of(DISTANCE)
        if holder is not None:
            self._strip = strip
            form = strip.form()
            # « Intersect at 150.00 m », as « Arbres à 150 m » of the mockup (``fit_relation_row``)
            self._band_loan.take(relation, form, 1)
            label = QLabel(_tr("at"), strip)
            label.setObjectName("label_band_form")
            label.setBuddy(distance)
            form.addWidget(label)
            self._labels.append(label)
            self._band_loan.take(distance, form, 0)
            fit_relation_row(relation, distance)
            self._clears = distance.showClearButton()
            distance.setShowClearButton(False)  # it hid half of the number
            self._default_text = relation.defaultText()
            relation.setDefaultText(DEFAULT_RELATION)  # its name, said as in its list (``ShownWords``)
            relation.view().window().installEventFilter(self)
            folded = str(QSettings().value(FOLDED_KEY, "false")).lower() in ("true", "1")
            strip.set_joined(True, folded)
            strip.fit()
            for live in self.live:
                live.set_on(True)
            return True
        for live in self.live:
            live.set_on(False)
        relation.view().window().removeEventFilter(self)
        if self._default_text is not None:
            relation.setDefaultText(self._default_text)
        distance.setShowClearButton(self._clears)
        self._band_loan.give_back()
        for label in self._labels:
            label.hide()
            label.deleteLater()
        self._labels = []
        if self._strip is not None:
            self._strip.set_joined(False)
        self._strip = None
        return True

    # --- what is chosen -----------------------------------------------------------------------

    def _use_targets(self) -> None:
        key = self._of(TARGETS_KEY)
        if not key.isChecked():
            key.setChecked(True)

    def _target_checked(self) -> None:
        """A layer to filter without a relation would not be filtered: the one shown is set."""
        if self._of(TARGETS).checkedItems():
            self.ensure_relation()
        self._changed()

    def ensure_relation(self) -> None:
        relation = self._of(RELATION)
        self.live[0].use()
        if not relation.checkedItems():
            relation.setCheckedItems([DEFAULT_RELATION])

    def _relation_closed(self) -> None:
        if self._strip is not None and self._of(RELATION_KEY).isChecked():
            self.ensure_relation()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        kind = event.type()
        if kind == QEvent.Type.Hide and self._strip is not None and watched is self._of(RELATION).view().window():
            self._relation_timer.start()  # every box of the list unchecked: what is shown then is what is meant
        elif kind in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent) and self._made:
            self.lines["coverage"].setVisible(not watched.isHidden())
        return False

    def way(self) -> str:
        """The word that says the key and the two operators; "" when the two sides differ: set before in the rows of the
        form or by a script, they stay as they are until a word is chosen."""
        if not self._of(COMBINE_KEY).isChecked():
            return "replace"
        source, others = self._of(SOURCE_OPERATOR).currentIndex(), self._of(OTHERS_OPERATOR).currentIndex()
        return next((key for key, index in WAYS if index == source == others), "")

    def relation(self) -> Any:
        """The settings the engines would filter with; None when the layers would not be filtered (no relation), or one
        of the settings cannot be read before (a distance that an expression gives for each feature, two sides combined
        in two ways)."""
        from ...adapters.qgis.target_matches import Relation
        way, predicates = self.way(), tuple(self._of(RELATION).checkedItems())
        if not way or not predicates or not self._of(RELATION_KEY).isChecked() or self._of(BY_EXPRESSION).isActive():
            return None
        buffered, ends_key = self._of(BUFFER_KEY).isChecked(), self._of(ENDS_KEY)
        own_segments = ends_key is None or ends_key.isChecked()  # 8 without it, as the engines (task_builder.py)
        return Relation(predicates=predicates, distance=float(self._of(DISTANCE).value()) if buffered else 0.0,
                        ends=max(0, self._of(ENDS).currentIndex()),
                        segments=max(1, self._of(SEGMENTS).value()) if own_segments else 8,
                        centroid=self._of(SOURCE_CENTROID).isChecked(), way=way)

    def unsaid(self) -> tuple:
        """What Filter filters with too and ``relation`` does not say, for the key of a choice
        (``NativeDuo.choice_key``): the layers to filter tested by their centroids (the squares of their list, that
        « Centroids instead of outlines » sets, as the engines read them), and with a distance an expression gives
        (``relation`` is None then) that expression and the settings of the relation. Filter is on again when one of
        them changes."""
        targets, by_expression = self._of(TARGETS), self._of(BY_EXPRESSION)
        centroids = tuple(sorted(set(targets.centroid_layer_ids()) & set(targets.centroid_eligible_ids(True))))
        if not by_expression.isActive():
            return (centroids,)
        ends_key = self._of(ENDS_KEY)
        return (centroids, by_expression.toProperty().asExpression(),
                tuple(self._of(RELATION).checkedItems()), self._of(RELATION_KEY).isChecked(),
                self._of(BUFFER_KEY).isChecked(), self._of(ENDS).currentIndex(),
                self._of(SEGMENTS).value() if ends_key is None or ends_key.isChecked() else 8,
                self._of(SOURCE_CENTROID).isChecked())

    def choose_way(self, key: str) -> None:
        index = dict(WAYS).get(key)
        button = self._of(COMBINE_KEY)
        if button.isChecked() != (index is not None):
            button.setChecked(index is not None)
        if index is not None:
            for name in (SOURCE_OPERATOR, OTHERS_OPERATOR):
                self._of(name).setCurrentIndex(index)
        self.sync()

    @staticmethod
    def phrase(key: str, filtered: bool = True, offers: bool = False) -> str:
        """What the word does. ``filtered``: a filter is set on one of the layers; ``offers``: « Add », and the lists of
        EXPLORING hold what the filter hides (ui/controllers/whole_choices.py)."""
        if not filtered and key:
            return _tr("No filter is set yet: keeps everything but this choice.") if key == "exclude" \
                else _tr("No filter is set yet: keeps this choice.")
        if key == "add" and offers:
            return _tr("Keeps what passes one or the other. The lists of EXPLORING offer what the filter hides too.")
        return {"replace": _tr("Takes the place of the filter already set."),
                "refine": _tr("Keeps what passes both filters."),
                "add": _tr("Keeps what passes one or the other."),
                "exclude": _tr("Takes this choice away from what is shown.")}.get(
                    key, _tr("The source layer and the others are combined in two ways. Choose a word to "
                             "combine them alike."))

    def filtered(self) -> bool:
        """One of the layers the word is about has a filter; True too for one that does not tell (a raster)."""
        from qgis.core import QgsProject, QgsVectorLayer
        layers = [getattr(self._dock, "current_layer", None)]
        if self._of(TARGETS_KEY).isChecked():
            layers += [QgsProject.instance().mapLayer(layer_id) for layer_id in self._dock.get_layers_to_filter()]
        return any(not isinstance(layer, QgsVectorLayer) or bool(layer.subsetString())
                   for layer in layers if layer is not None)

    def say_outcomes(self, outcomes: Mapping[str, Sequence[Tuple[str, int, int]]]) -> None:
        """``{word: [(layer, the features it shows, those it would show)]}`` (ui/controllers/target_counts.py): those
        of the word chosen are written, the others are in the tooltips of the words."""
        if not self._made or not self.on:
            return
        self._outcomes = dict(outcomes)
        self._say_way()

    def outcomes_of(self, way: str) -> List[Tuple[str, int, int]]:
        """What ``way`` would leave in each layer, as last said (``say_outcomes``)."""
        return list(self._outcomes.get(way, ()))

    def _say_way(self) -> None:
        from ..controllers.whole_choices import whole_choices
        way, filtered = self.way(), self.filtered()
        whole, layer = whole_choices(self._dock), getattr(self._dock, "current_layer", None)
        offers = whole is not None and layer is not None and whole.hides(layer)
        self.ways.set_current(way)
        self.said.setText(self.phrase(way, filtered, offers))
        self.outcomes.show_lines(self._outcomes.get(way, ()))
        for key, _index in WAYS:
            lines = told(self._outcomes.get(key, ()))
            self.ways.button(key).setToolTip(self.phrase(key, filtered) + ("\n\n" + lines if lines else ""))

    def _changed(self, *_args: Any) -> None:
        if not self.on:
            return
        self.sync()
        if self.on_change is not None:
            self.on_change()

    def sync(self) -> None:
        """What is shown follows the fields: the dock writes them without their signals when the layer changes."""
        if not self._made or not self.on:
            return
        key = self._of(TARGETS_KEY)
        self.list.set_in_use(key.isChecked() or not self._of(TARGETS).checkedItems())
        ready = not key.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled)
        for widget in (self.field, self.ways):
            if widget.isEnabled() != ready and widget.parentWidget().isEnabled():
                widget.setEnabled(ready)
        self._say_way()
        self._hold_source_icon(True)  # the dock shows its fields again when the layer changes
        for box in (self.target_centroids, self.source_centroid):
            box.sync()
        for live in self.live + self.live_options:
            live.sync()

    def keep_folded(self, folded: bool) -> None:
        QSettings().setValue(FOLDED_KEY, folded)


def anchor_of(row: Any) -> Any:
    """What the key of a row is centred on."""
    return getattr(row, "anchor", None) or row.holder
