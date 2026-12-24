# -*- coding: utf-8 -*-
"""The band over the splitter: the criteria of the panels, each with its cross, and what they keep.

One line of criteria and one of figures, always both: the first choice does not move what is under the pointer. The
criteria without room are counted at the end, named in the tooltip.

The figures are a sentence, « 24 of 48 places chosen » then « 57 of 300 places kept », and the link at the end of the
criteria follows it: « Clear » takes the choices back, « Unfilter » removes the filter of the panels (chosen by the
user on 18/12/2026, core/modules/band_words.py).
"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPalette
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QToolButton, QVBoxLayout,
    QWidget, QWidgetAction,
)

from ...core.modules.band_words import (CHOSEN, KEPT, QUIET, REST, SHOWN, THEIRS, Said, aspect, brief, by_words, each, first,
                                         head, sentence)

HEIGHT = 62  # px, as the mockup; more with a larger font
SIGN = 16  # px: the sign of the state, before the sentence (the size its icon is drawn at: sharp)
EDGE = 4  # px: the edge of the band on the left, in the colour of its state
QGIS_SELECTION = "#ffff00"  # the selection colour of a project that sets none
CHIP_MOST = 170  # px: a criterion longer is elided
GAP = 4
REPLAY = 0.3  # s: the click on the link that closed its list is given to the link again by Qt: not opened again
DEFAULT_RELATION = "Intersect"  # what an empty relation means (core/modules/spatial.py)
DISTANCE_FIELD = 112  # px: « 1500.00 m » and its arrows, as in the band of EXPLORING: the most a distance takes
DISTANCE_LEAST = 150.0  # the number a distance shows whole when the band is narrow
FIELD_CHROME = 34  # px: the padding, the frame and the arrows of a spin box of the dock (mockup.qss)
RELATION_MOST = 120  # px: the most a relation asks to show its words whole
RELATION_DELAY = 400  # ms: the relation or the distance written once the arrows are let go


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def fit_relation_row(predicate: Any, distance: Any) -> None:
    """The relation of a band shows its words whole; the distance gives way first, down to « 150.00 m ».

    A distance fixed at 112 px left 80 px to the relation at 306 px under QGIS 4.4, which showed « nters… » of
    Intersect (seen on 18/12/2026). The line says no « Relation » before them, as « Arbres à 150 m » of the mockup:
    this line sets the narrowest width of the dock, which stays the same. Their minimum and maximum only: the band of
    FILTERING gives them back (``Loan``)."""
    predicate.ensurePolished()
    distance.ensurePolished()
    predicate.setMinimumWidth(max(60, min(predicate.minimumSizeHint().width(), RELATION_MOST)))
    shown = distance.textFromValue(DISTANCE_LEAST) + distance.suffix()
    distance.setMinimumWidth(min(DISTANCE_FIELD, distance.fontMetrics().horizontalAdvance(shown) + FIELD_CHROME))
    distance.setMaximumWidth(DISTANCE_FIELD)


def _there(row: Dict[str, Any]) -> bool:
    """A spatial filter of the duo that is there, on or off (not proposed)."""
    return bool(row.get("id"))


def _on(row: Dict[str, Any]) -> bool:
    return _there(row) and bool(row.get("on", True))


def _words(text: str) -> str:
    """A sentence of ``band_words.WORDS`` in the language of the user: each is written here, for the catalogues."""
    return {
        "{count} of {total} {layer} chosen": _tr("{count} of {total} {layer} chosen"),
        "{count} {layer} chosen": _tr("{count} {layer} chosen"),
        "{count} of {total} {layer} kept": _tr("{count} of {total} {layer} kept"),
        "{count} {layer} kept": _tr("{count} {layer} kept"),
        "{count} of {total} {layer}": _tr("{count} of {total} {layer}"),
        "{count} {layer}": _tr("{count} {layer}"),
        "{said} by « {panel} »": _tr("{said} by « {panel} »"),
        "{said}, also by « {panel} »": _tr("{said}, also by « {panel} »"),
        "filtered by « {panel} »": _tr("filtered by « {panel} »"),
    }.get(text, text)


def said_text(figures: Any) -> str:
    """The sentence of the band, every layer of it; a plain text is said as it is."""
    return sentence(figures, _words) if isinstance(figures, Said) else str(figures or "")


def others_text(count: int) -> str:
    """The link to the other layers counted: the band writes the first one in full (chosen by the user on 18/12/2026).
    In English when a translation lost its field: never an error raised twice a second."""
    if count == 1:
        return _tr("+ 1 layer")
    try:
        return _tr("+ {count} layers").format(count=count)
    except (AttributeError, IndexError, KeyError, ValueError):
        return "+ {count} layers".format(count=count)


def selection_color() -> QColor:
    """The colour the project selects in on the map: what the band counts while a choice waits for Filter."""
    try:
        from qgis.core import QgsProject
        color = QColor(QgsProject.instance().selectionColor())
    except (ImportError, AttributeError, RuntimeError, TypeError):
        return QColor(QGIS_SELECTION)
    return color if color.isValid() else QColor(QGIS_SELECTION)


def _mixed(ground: QColor, color: QColor, share: float) -> QColor:
    return QColor(*(round(a + (b - a) * share) for a, b in ((ground.red(), color.red()), (ground.green(), color.green()),
                                                             (ground.blue(), color.blue()))))


def _light(color: QColor) -> float:
    return (0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()) / 255.0


def _apart(color: QColor, ground: QColor, least: float, dark: bool) -> QColor:
    """``color``, darkened on a light panel and lightened on a dark one until its lightness is ``least`` away from
    that of ``ground``: a white selection on a white dock, a black one on a black dock are seen all the same."""
    toward = QColor("#ffffff" if dark else "#000000")
    for step in range(11):
        shown = _mixed(color, toward, step / 10)
        if abs(_light(shown) - _light(ground)) >= least:
            return shown
    return toward


def chosen_look(selection: QColor, ground: QColor, dark: bool, frame: str = "frame_criteria_band") -> Tuple[str, QColor]:
    """``(style sheet, colour of the sign)`` of the band while a choice waits: a tint of the selection colour, its
    edge in that colour, opaque, apart enough from the dock; the sign apart enough from the tint to be read.
    ``frame``: the name of the band (the one of the duo EXPLORING + FILTERING too, ui/widgets/selection_strip.py)."""
    edge = _apart(QColor(selection.red(), selection.green(), selection.blue()), ground, 0.12, dark)
    tint, line = _mixed(ground, edge, 0.24 if dark else 0.2), _mixed(ground, edge, 0.6)
    sign = _apart(edge, tint, 0.4, dark)
    sheet = (f"QFrame#{frame}[fm_state=\"{CHOSEN}\"] {{ background-color: {tint.name()}; "
             f"border: 1px solid {line.name()}; border-left: {EDGE}px solid {edge.name()}; }}")
    return sheet, sign


class _Sentence(QLabel):
    """The sentence of the figures: where it does not fit, its brief form (``band_words.brief``), then cut with « … »
    where the room ends; its text stays whole (its tooltip says it). « → 484 matching » after it keeps its room under
    a panel above FILTERING."""

    _briefs: Tuple[str, ...] = ()

    def set_brief(self, *texts: str) -> None:
        """What it writes when its text does not fit, the longest first; none: its text cut."""
        texts = tuple(text for text in texts if text)
        if texts != self._briefs:
            self._briefs = texts
            self.update()

    def shown(self) -> str:
        """What it writes in the room it has: its text, else the first brief form that fits, else the last one, which
        « … » cuts."""
        text, room = self.text(), self.contentsRect().width()
        metrics = self.fontMetrics()
        if not text or metrics.horizontalAdvance(text) <= room or not self._briefs:
            return text
        return next((brief for brief in self._briefs if metrics.horizontalAdvance(brief) <= room), self._briefs[-1])

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        rect = self.contentsRect()
        text = self.text()
        if not text or self.fontMetrics().horizontalAdvance(text) <= rect.width():
            super().paintEvent(event)
            return
        painter = QPainter(self)
        try:
            cut = self.fontMetrics().elidedText(self.shown(), Qt.TextElideMode.ElideRight, rect.width())
            flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            self.style().drawItemText(painter, rect, int(getattr(flags, "value", flags)), self.palette(),
                                      self.isEnabled(), cut, QPalette.ColorRole.WindowText)
        finally:
            painter.end()


class CriteriaBand(QFrame):
    dropped = pyqtSignal(str, str)  # the cross of a criterion: (panel, widget)
    cleared = pyqtSignal()
    tried = pyqtSignal(float)  # the link « try 150 m »: the distance, in metres

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_criteria_band")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(HEIGHT)
        self._said: Any = None
        self._chips: List[QPushButton] = []
        self._filtered = False
        self._unfilter: Optional[Callable[[], None]] = None
        self._unfilter_one: Optional[Callable[[str], None]] = None
        self._layers_menu: Optional[QMenu] = None
        self._menu_closed_at = 0.0
        self._look: Any = None  # (aspect, selection colour, dark) as last drawn
        self._signed = False  # a sign is drawn for the aspect
        self.selection = selection_color  # read again at each saying: the project may change it
        self.setProperty("fm_state", REST)
        column = QVBoxLayout(self)
        column.setContentsMargins(9 - EDGE, 6, 6, 6)  # the text where it was with an edge of 1 px
        column.setSpacing(6)
        self._line = QHBoxLayout()
        self._line.setContentsMargins(0, 0, 0, 0)
        self._line.setSpacing(GAP)
        self._none = QLabel(_tr("No criterion"), self)
        self._none.setObjectName("label_criteria_none")
        self._none.setProperty("fm_muted", True)
        self._line.addWidget(self._none)
        self._more = QLabel(self)
        self._more.setObjectName("label_criteria_more")
        self._clear = QPushButton(_tr("Clear"), self)
        self._clear.setObjectName("pushButton_criteria_clear")
        self._clear.setProperty("fm_criterion", "true")
        self._clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear.clicked.connect(lambda _checked=False: self._on_link())
        self._say_link()
        self._line.addWidget(self._more)
        self._line.addWidget(self._clear)
        self._line.addStretch(1)
        column.addLayout(self._line)
        said = QHBoxLayout()
        said.setContentsMargins(0, 0, 0, 0)
        said.setSpacing(5)
        self.sign = QLabel(self)  # the colour is never alone: the sign of the selection, or the funnel
        self.sign.setObjectName("label_criteria_sign")
        self.sign.setFixedSize(SIGN, SIGN)
        self.sign.hide()
        said.addWidget(self.sign)
        self.figures = _Sentence(self)
        self.figures.setObjectName("label_criteria_figures")
        self.figures.setTextFormat(Qt.TextFormat.PlainText)
        self.figures.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        said.addWidget(self.figures, 1)
        self.others = QPushButton(self)  # « + 2 layers »: the list of the layers counted, a cross on each filtered
        self.others.setObjectName("pushButton_criteria_layers")
        self.others.setProperty("fm_criterion", "true")
        self.others.setCursor(Qt.CursorShape.PointingHandCursor)
        self.others.setToolTip(_tr("The other layers counted"))
        self.others.clicked.connect(lambda _checked=False: self._show_layers())
        self.others.hide()
        said.addWidget(self.others)
        # « → 484 matching »: what the choice keeps in the layers to filter of FILTERING, while a panel stands above
        # it (``set_matching``), as the band of EXPLORING says it. Never cut: the sentence before it is
        self.arrow = QLabel("→", self)
        self.arrow.setObjectName("label_criteria_arrow")
        self.arrow.hide()
        said.addWidget(self.arrow)
        self.matching = QLabel(self)
        self.matching.setObjectName("label_criteria_matching")
        self.matching.setTextFormat(Qt.TextFormat.PlainText)
        self.matching.hide()
        said.addWidget(self.matching)
        # « try 150 m »: nothing matches without a distance, the one the data suggest is one click away
        self.nearer = QPushButton(self)
        self.nearer.setObjectName("pushButton_criteria_nearer")
        self.nearer.setProperty("fm_criterion", "true")
        self.nearer.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nearer.clicked.connect(lambda _checked=False: self._try())
        self.nearer.hide()
        self._metres: Optional[float] = None
        said.addWidget(self.nearer)
        column.addLayout(said)
        # The relation and the distance of FILTERING, while a panel stands above it in the place of EXPLORING
        # (ui/layout/native_duo.py, ``_panel_band``): as in the band of EXPLORING, lent and given back
        self._joined = self._grown = False  # ``_grown``: another height, not yet told by ``say``
        self._form = QWidget(self)
        self._form.setObjectName("widget_criteria_form")
        form = QHBoxLayout(self._form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        # Else, in a duo of panels, those of its spatial filter (``set_relation``): set here as in its editor
        self._relation: Any = None  # (panel, its spatial filter) shown
        self._relation_key: Any = None
        self._on_relation: Optional[Callable[..., Any]] = None
        self._filling = False
        self._touched: set = set()  # what the user set since it was filled: only that is written
        self._own = QWidget(self._form)
        self._own.setObjectName("widget_criteria_relation")
        own = QHBoxLayout(self._own)
        own.setContentsMargins(0, 0, 0, 0)
        own.setSpacing(6)
        self._predicate = QComboBox(self._own)
        self._predicate.setObjectName("comboBox_criteria_relation")
        self._predicate.setMinimumWidth(60)
        self._distance = QDoubleSpinBox(self._own)
        self._distance.setObjectName("doubleSpinBox_criteria_distance")
        self._distance.setDecimals(2)
        self._distance.setSuffix(" m")
        self._distance.setFixedWidth(DISTANCE_FIELD)  # until its words are known (``_fill_relation``)
        # Checked: the spatial filter is on; unchecked, it is off, or proposed and made once checked. Without a word,
        # as « Arbres à 150 m » of the mockup: at 306 px « Relation » left « nters… » of Intersect (18/12/2026)
        self._use = QCheckBox(self._own)
        self._use.setObjectName("checkBox_criteria_relation")
        self._use.setAccessibleName(_tr("Relation"))
        own.addWidget(self._use)
        own.addWidget(self._predicate, 1)
        label = QLabel(_tr("at"), self._own)
        label.setObjectName("label_band_form")
        label.setBuddy(self._distance)
        own.addWidget(label)
        own.addWidget(self._distance)
        self._own.hide()
        form.addWidget(self._own)
        self._relation_timer = QTimer(self)  # one saving for the arrows held, the number typed
        self._relation_timer.setSingleShot(True)
        self._relation_timer.setInterval(RELATION_DELAY)
        self._relation_timer.timeout.connect(self._send_relation)
        self._predicate.currentIndexChanged.connect(self._relation_changed)
        self._distance.valueChanged.connect(self._relation_changed)
        self._use.toggled.connect(self._use_toggled)
        self._form.hide()
        column.addWidget(self._form)
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(0)
        self._fit_timer.timeout.connect(self._fit)

    def form(self) -> Any:
        """Where the relation and the distance are put."""
        return self._form.layout()

    def is_joined(self) -> bool:
        """It holds the relation and the distance of FILTERING: seen at rest too, they are there."""
        return self._joined

    def set_joined(self, joined: bool, _folded: bool = False) -> None:
        """The relation and the distance under what it says, or no longer (never folded: one line)."""
        if joined == self._joined:
            return
        self._joined = joined
        if joined:  # those of FILTERING, never with those of a spatial filter of the panels
            self._relation_timer.stop()
            self._relation = self._relation_key = None
            self._own.hide()
        self._form.setVisible(self._lined())
        self._grown = self._take_height() or self._grown

    def fit(self) -> None:
        """Its fields changed."""
        self._grown = self._take_height() or self._grown

    def holds_relation(self) -> bool:
        """A relation and a distance that are there, those of FILTERING lent or those of the spatial filter of the duo,
        on or off: seen at rest too (a proposed one is not)."""
        return self._joined or (self._relation is not None and _there(self._relation[1]))

    def _lined(self) -> bool:
        """The line of the relation is shown: those of FILTERING, or of a spatial filter on, off or proposed."""
        return self._joined or not self._own.isHidden()

    def set_relation(self, relation: Any, on_change: Optional[Callable[..., Any]] = None, offer: bool = True) -> None:
        """``(panel, its spatial filter)`` whose relation and distance the band shows and sets, by
        ``on_change(panel, row, relation, distance, on)`` (relation and distance None when the user did not set them;
        False back: nothing was written, the band shows the filter as it is); None: none. Never while it holds those
        of FILTERING. One proposed (an id ``""``) only with ``offer``: when the band says a choice or a filter, never
        at rest (hidden at rest, chosen by the user on 18/12/2026)."""
        self._on_relation = on_change
        if self._joined or relation is not None and not offer and not _there(relation[1]):
            relation = None
        found = (relation[1].get("settings") or {}) if relation is not None else {}
        key = None if relation is None else (relation[0], relation[1].get("id"), _on(relation[1]),
                                             tuple(found.get("geometric_predicates") or ()), found.get("buffer_value"),
                                             relation[1].get("tip", ""))
        if key == self._relation_key:
            return
        self._relation_timer.stop()  # what was set for another one is not written to this one
        self._relation_key, self._relation = key, relation
        if relation is not None:
            self._fill_relation(relation[1])
        self._own.setVisible(relation is not None)
        self._form.setVisible(self._lined())
        self._grown = self._take_height() or self._grown

    def _fill_relation(self, row: Dict[str, Any]) -> None:
        try:
            from ...filtermate_core.domain.filter_options import PREDICATE_LABELS
            from ...core.agent.panel_options import MAX_BUFFER
            from .spatial_row import predicate_word, summary_text
        except ImportError:  # pragma: no cover - loaded outside the plugin package
            from filtermate_core.domain.filter_options import PREDICATE_LABELS
            MAX_BUFFER, summary_text = 1_000_000, None

            def predicate_word(name: str) -> str:
                return name
        found = row.get("settings") or {}
        chosen = list(found.get("geometric_predicates") or ()) or [DEFAULT_RELATION]
        self._filling = True
        try:
            self._predicate.clear()
            for name in dict.fromkeys((*PREDICATE_LABELS, *chosen)):
                self._predicate.addItem(predicate_word(name), name)
            self._predicate.setCurrentIndex(max(0, self._predicate.findData(chosen[0])))
            self._distance.setRange(-MAX_BUFFER, MAX_BUFFER)
            self._distance.setValue(float(found.get("buffer_value") or 0.0))
            self._use.setChecked(_on(row))
        finally:
            self._filling = False
        fit_relation_row(self._predicate, self._distance)
        self._touched = set()
        tip = row.get("tip") or (summary_text(row) if summary_text is not None and row.get("id") else "")
        for widget in (self._own, self._predicate):
            widget.setToolTip(tip or _tr("Relation"))
        # The box has no word beside it (18/12/2026): its tooltip says what ticking it does, then what the filter
        # is. Nothing told that it turns the spatial filter on (audit of 23/12/2026, B2)
        does = _tr("Checked: this spatial filter is on. Unchecked: it is off.")
        self._use.setToolTip(does + "\n" + tip if tip else does)
        self._use.setAccessibleDescription(does)

    def _relation_changed(self, *_args: Any) -> None:
        """Written when it is on; off or proposed, kept here until it is checked."""
        if self._filling or self._relation is None:
            return
        self._touched.add("predicate" if self.sender() is self._predicate else "distance")
        if self._use.isChecked():
            self._relation_timer.start()

    def _use_toggled(self, on: bool) -> None:
        if not self._filling and self._relation is not None:
            self._relation_timer.stop()
            self._send(on)

    def _send_relation(self) -> None:
        if self._use.isChecked():
            self._send(True)

    def flush(self) -> None:
        """What is set and not yet written (the arrows just let go), written now: before Filter."""
        if self._relation_timer.isActive():
            self._relation_timer.stop()
            self._send(True)

    def _send(self, on: bool) -> None:
        relation, on_change = self._relation, self._on_relation
        if relation is None or on_change is None:
            return
        proposed = not _there(relation[1])  # made with what is shown
        predicate = (str(self._predicate.currentData() or DEFAULT_RELATION)
                     if proposed or "predicate" in self._touched else None)
        distance = float(self._distance.value()) if proposed or "distance" in self._touched else None
        written = on_change(relation[0], relation[1].get("id", ""), predicate, distance, on)
        if written is False:  # refused (a filter running, the panel gone): the band says what the filter is
            self._fill_relation(relation[1])
        else:
            self._relation_key = None  # filled again with what it is now, written or not

    def criteria(self) -> List[Tuple[str, str, str]]:
        return [item[:3] for item in self._said[0]] if self._said is not None else []

    def head(self) -> Tuple[str, str, str]:
        """What the head of a block of the panels window makes of it (``band_words.head``), as it was last said:
        ``(SHOWN, "", "")`` while it has something of its own to say or to set; ``(THEIRS, « filtered by … », its
        sentence)`` when other blocks alone filtered its layers; ``(QUIET, "", "")`` with nothing to say."""
        chosen, figures = (bool(self._said[0]), self._said[1]) if self._said is not None else (False, None)
        if not isinstance(figures, Said):
            return (SHOWN if figures or chosen or self.holds_relation() else QUIET), "", ""  # a plain text: said
        state = head(figures, chosen, self.holds_relation())
        return (state, by_words(figures, _words), said_text(figures)) if state == THEIRS else (state, "", "")

    @staticmethod
    def unfilter_words() -> str:
        """What its « Unfilter » does, as its tooltip says it: for who stands for it while it is not shown."""
        return _tr("Remove the filter of the layers of the panels")

    def set_unfilter(self, unfilter: Optional[Callable[[], None]],
                     one: Optional[Callable[[str], None]] = None) -> None:
        """Who removes the filter of the layers the band counts, while its link says « Unfilter »; ``one``, of a
        layer alone, from its cross in the list of layers."""
        self._unfilter, self._unfilter_one = unfilter, one

    @property
    def filtered(self) -> bool:
        """The band counts layers that hold a filter: its link removes it."""
        return self._filtered

    def _on_link(self) -> None:
        if not self._filtered:
            self.cleared.emit()
        elif self._unfilter is not None:
            self._unfilter()

    def _say_link(self) -> None:
        self._clear.setText(_tr("Unfilter") if self._filtered else _tr("Clear"))
        self._clear.setToolTip(_tr("Remove the filter of the layers of the panels") if self._filtered
                               else _tr("Take back every choice of the panels"))
        self._clear.setAccessibleName(self._clear.toolTip())

    def say(self, criteria: Sequence[Tuple[str, ...]], figures: Any, busy: bool = False) -> bool:
        """``criteria``: ``(panel, widget, text, the name of the panel when its tab is not the one open)``.
        ``figures``: what they keep (``band_words.Said``), empty when no layer tells. True when the band is shown for
        the first time, or takes another height."""
        said = (tuple(tuple(item) for item in criteria), figures, busy)
        self._show_aspect(aspect(figures if isinstance(figures, Said) else Said()))
        grown, self._grown = self._grown, False  # the form came or went meanwhile
        if said == self._said:
            return grown
        before, self._said = self._said, said
        self._close_layers()  # it said the layers of before
        filtered = bool(getattr(figures, "filtered", False))
        turned = filtered != self._filtered
        if turned:
            self._filtered = filtered
            self._say_link()
        if before is None or before[0] != said[0]:
            self._draw(said[0])
        elif turned:  # the same criteria, another link: it has another width
            self._say_ends(bool(said[0]))
            self._fit()
        for chip in self._chips:
            chip.setEnabled(not busy)
        self._clear.setEnabled(not busy)
        self._own.setEnabled(not busy)
        self.nearer.setEnabled(not busy)
        # Nothing counted while a layer is filtered (a point cloud, a service): not « everything is shown »
        whole = said_text(figures)
        layers = figures.layers if isinstance(figures, Said) else ()
        self.figures.setText((said_text(first(figures)) if len(layers) > 1 else whole)
                             or ("" if said[0] or filtered else _tr("Nothing chosen: everything is shown")))
        self.figures.set_brief(*((said_text(brief(figures)), said_text(brief(figures, verb=False))) if layers else ()))
        self._say_sign()
        self.figures.setToolTip(whole or self.figures.text())
        self.others.setText(others_text(len(layers) - 1) if len(layers) > 1 else "")
        self.others.setVisible(len(layers) > 1)
        self.others.setEnabled(not busy)
        return self._take_height() or before is None or grown

    def set_matching(self, text: str, tip: str = "", metres: Optional[float] = None) -> None:
        """``text``: « 484 matching », what the choice of the panel keeps in the layers to filter of FILTERING, then
        « 484 kept » once filtered (``NativeDuo.matching``); "" for none. ``tip``: what each layer would show.
        ``metres``: the distance to try when nothing matches without one (``NativeDuo.nearer``), a link after the
        number; None for none."""
        metres = metres if text and metres and metres > 0 else None
        if (text, tip, metres) == (self.matching.text(), self.matching.toolTip(), self._metres):
            return
        self.matching.setText(text)
        for part in (self.arrow, self.matching):
            part.setToolTip(tip)
            part.setVisible(bool(text))
        self._metres = metres
        if metres is not None:
            said = f"{metres:g}"
            # the fields of the catalogues are checked (tests/unit/test_i18n_runtime_contexts.py)
            self.nearer.setText(_tr("try {metres} m").format(metres=said))
            self.nearer.setToolTip(
                _tr("Nothing matches without a distance. Set it to {metres} m, about twice the distance between the "
                    "features of the layer.").format(metres=said))
            self.nearer.setAccessibleName(self.nearer.toolTip())
        self.nearer.setVisible(metres is not None)

    def _try(self) -> None:
        if self._metres is not None:
            self.tried.emit(float(self._metres))

    def _show_layers(self) -> None:
        """The list of the layers counted under the link, each with its verb, a cross on each the band can unfilter."""
        figures = self._said[1] if self._said is not None else None
        if not isinstance(figures, Said) or len(figures.layers) < 2 \
                or time.monotonic() - self._menu_closed_at < REPLAY:  # the click that closed it: it stays closed
            return
        if self._layers_menu is not None:
            self._layers_menu.deleteLater()
        menu = self._layers_menu = QMenu(self)
        menu.setObjectName("menu_criteria_layers")
        menu.aboutToHide.connect(self._layers_hidden)
        busy = bool(self._said[2])
        for told in each(figures):
            layer = told.layers[0]
            line = QWidget(menu)
            row = QHBoxLayout(line)
            row.setContentsMargins(8, 2, 4, 2)
            row.setSpacing(6)
            label = QLabel(said_text(told), line)
            label.setTextFormat(Qt.TextFormat.PlainText)
            row.addWidget(label, 1)
            if layer.held and self._unfilter_one is not None:
                cross = QToolButton(line)
                cross.setObjectName("toolButton_criteria_layer_unfilter")
                cross.setText("×")
                cross.setAutoRaise(True)
                cross.setToolTip(_tr("Remove the filter of this layer"))
                cross.setAccessibleName(cross.toolTip() + " — " + layer.name)
                cross.setEnabled(not busy)
                cross.clicked.connect(lambda _checked=False, key=layer.layer_id: self._unfilter_layer(key))
                row.addWidget(cross)
                line.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # the arrows of the menu reach the cross
                line.setFocusProxy(cross)
            action = QWidgetAction(menu)
            action.setText(said_text(told))  # what a screen reader says of the line
            action.setDefaultWidget(line)
            menu.addAction(action)
        from .bubble_menu import bubble
        bubble(menu, self.others)  # the colours of FilterMate, as its other menus: the labels are written in them
        menu.popup(self.others.mapToGlobal(self.others.rect().bottomLeft()))

    def _layers_hidden(self) -> None:
        self._menu_closed_at = time.monotonic()

    def _close_layers(self) -> None:
        if self._layers_menu is not None and self._layers_menu.isVisible():
            self._layers_menu.close()

    def _unfilter_layer(self, layer_id: str) -> None:
        if self._layers_menu is not None:
            self._layers_menu.close()
        if self._unfilter_one is not None:
            self._unfilter_one(layer_id)

    @property
    def state(self) -> str:
        """``CHOSEN``, ``KEPT`` or ``REST``: the look of the band (core/modules/band_words.aspect)."""
        return str(self.property("fm_state") or REST)

    def _show_aspect(self, state: str) -> None:
        """The colour of the band and its sign for ``state``; drawn again only when it, the selection colour of the
        project or the theme changed (read twice a second)."""
        from ..styles.mockup_design import plugin_is_dark, tokens
        dark = plugin_is_dark(self.figures)  # the theme of FilterMate, which may not be that of QGIS
        selection = self.selection() if state == CHOSEN else None
        look = (state, (selection.name(), selection.alpha()) if selection is not None else None, dark)
        if look == self._look:
            return
        self._look = look
        sign = None
        if state == CHOSEN:
            sheet, sign = chosen_look(selection, QColor(tokens(dark)["fm_bg"]), dark)
            self.setStyleSheet(sheet)
        elif self.styleSheet():
            self.setStyleSheet("")
        if self.property("fm_state") != state:
            self.setProperty("fm_state", state)
            self.style().unpolish(self)
            self.style().polish(self)
        self._draw_sign(state, sign, dark)

    def _draw_sign(self, state: str, color: Optional[QColor], dark: bool) -> None:
        icon = None
        if state in (CHOSEN, KEPT):
            from ..styles.mockup_design import render_icon, tokens
            ink = color.name() if color is not None else tokens(dark)["fm_accent"]
            icon = render_icon("select" if state == CHOSEN else "filter", dark, ink)
        self._signed = icon is not None
        if icon is None:
            self.sign.clear()
        else:
            self.sign.setPixmap(icon.pixmap(SIGN, SIGN))
        self._say_sign()

    def _say_sign(self) -> None:
        """The sign beside the sentence, never alone on an empty line."""
        self.sign.setVisible(self._signed and bool(self.figures.text()))

    def _take_height(self) -> bool:
        """From its fonts and its fields, whatever is said: the first choice moves nothing under the pointer."""
        # Its edges drawn by the style sheet, and the links of its second line, shown or not: counted as the font of the
        # sentence alone, they left the relation and the distance lent by FILTERING cut at their foot (22/12/2026)
        for widget in (self, self._clear, self.figures, self.others, self.nearer, self._form):
            widget.ensurePolished()
        margins, spacing = self.layout().contentsMargins(), self.layout().spacing()
        edges = self.height() - self.contentsRect().height()
        said = max(self.figures.fontMetrics().height(), self.sign.height(),
                   *(link.sizeHint().height() for link in (self.others, self.nearer)))
        height = max(HEIGHT, edges + margins.top() + self._clear.sizeHint().height() + spacing + said
                     + margins.bottom())
        if self._lined():
            height += spacing + max(self._form.sizeHint().height(), self._form.minimumSizeHint().height())
        if height == self.maximumHeight():
            return False
        self.setFixedHeight(height)
        return True

    def _draw(self, criteria: Sequence[Tuple[str, ...]]) -> None:
        for chip in self._chips:
            self._line.removeWidget(chip)
            chip.hide()
            chip.deleteLater()
        self._chips = []
        for index, (panel, widget, text, *elsewhere) in enumerate(criteria):
            chip = QPushButton(self)
            chip.setObjectName("pushButton_criterion")
            chip.setProperty("fm_criterion", "true")
            chip.setProperty("fm_text", text)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setToolTip(_tr("Take back: {criterion}").format(criterion=text) if not any(elsewhere) else _tr(
                "Take back: {criterion} (chosen in « {panel} »)").format(criterion=text, panel=elsewhere[0]))
            chip.setAccessibleName(chip.toolTip())
            chip.clicked.connect(lambda _checked=False, where=panel, which=widget: self.dropped.emit(where, which))
            self._line.insertWidget(index, chip)
            self._chips.append(chip)
        self._say_ends(bool(criteria))
        self._fit()

    def _say_ends(self, chosen: bool) -> None:
        """The link is there for a choice to take back or a filter to remove: one with no choice left too."""
        self._clear.setVisible(chosen or self._filtered)
        self._none.setVisible(not chosen and not self._filtered)

    def _fit(self) -> None:
        """As many criteria as the line has room for, in their order; the others are counted."""
        clear = self._clear.sizeHint().width() + GAP
        margins = self.layout().contentsMargins()
        room = self.contentsRect().width() - margins.left() - margins.right() - clear  # inside the edges of the frame
        left = []
        for index, chip in enumerate(self._chips):
            chip.ensurePolished()
            metrics = chip.fontMetrics()
            text = str(chip.property("fm_text"))
            frame = metrics.horizontalAdvance("  ×") + 20
            width = min(CHIP_MOST, metrics.horizontalAdvance(text) + 2 + frame)  # + 2: Qt elides at the integer advance
            kept = 0 if index == len(self._chips) - 1 else metrics.horizontalAdvance("+99") + GAP
            if left or (width > room - kept and index):
                left.append(text)
                chip.hide()
                continue
            width = max(40, min(width, room - kept))
            shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width - frame)
            chip.setText(shown.replace("&", "&&") + "  ×")  # a lone & would make a shortcut and vanish
            chip.setFixedWidth(width)
            chip.show()
            room -= width + GAP
        self._more.setText(f"+{len(left)}" if left else "")
        self._more.setToolTip("\n".join(left))
        self._more.setVisible(bool(left))

    def hideEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().hideEvent(event)
        self._close_layers()  # a window of its own: not hidden with the band

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._fit_timer.start()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange) and hasattr(self, "_fit_timer"):
            self._fit_timer.start()
            self._grown = self._take_height() or self._grown  # the line of the relation too, in another font
