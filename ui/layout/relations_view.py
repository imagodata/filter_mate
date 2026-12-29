# -*- coding: utf-8 -*-
"""The map of the relations, in the window of panels (the mockup of 16/12/2026, tab « Relations »).

Each duo is a band: its upper panel at the left, its lower panel at the right, a row for each widget. The layers the
widgets read stand in a column between them, each one under those it is linked to, with the fields that are read. A
wire goes from a widget to what it reads: in the accent colour, its tip at the layer, when the widget chooses there;
grey, its tip at the widget, when it only shows. A line joins two linked layers, with its key. A widget clicked says
what it reads and which layers follow its choice; the others fade. A link only guessed (the values of two layers tell
it, nothing declares it) is dotted, its key a button « field ? ».

It draws and says. It changes a guessed link whose key the user clicks: once its values, read again, still tell it, it
becomes a relation of the project, which a second click takes back while the window is open, in that project. And, in
the panels window, the widgets and the panels (palier A of lot 6): the "⋯" of a widget, a right click on it, offer
« Edit widget », « Move to ▸ » and « Remove widget », a double click edits it (``RelationsPage.edit``, ``move``,
``remove``); the "⋯" of a panel, a right click on its name, offer « Rename… », « Duo with ▸ », « Split into
panels… » and « Add widget » (``panel_menu``); the « + » of a field makes a widget on it (``add_on_field``), by the
commands of the panels and in their layout sessions. A layer says what its filter keeps of its features, « 12 of 48 »
(``figures_of``). ``core/modules/relations_map.py`` says what there is to draw and where; ``source`` gives the panels
and the layers of the project.
"""
from __future__ import annotations

import functools
import logging
import time
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Set, Tuple

from qgis.PyQt.QtCore import (QByteArray, QCoreApplication, QEvent, QMimeData, QPoint, QPointF, QRectF, QSize, Qt,
                              QTimer, pyqtSignal)
from qgis.PyQt.QtGui import QColor, QCursor, QDrag, QGuiApplication, QPainter, QPainterPath, QPen, QTextOption
from qgis.PyQt.QtWidgets import (QAbstractScrollArea, QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout,
                                 QLabel, QMenu, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout,
                                 QWidget)

from ...core.modules import relations_map
from ...core.modules.relations_map import BOTTOM, CARD_HEAD, FIELD, HEAD, LABEL, LEAST_WIDTH, PAD, Map, Node, Plan

Dragged = Tuple[str, str, str]  # (WIDGET, its panel, its id) or (FIELD_DRAGGED, its layer, its name)
Target = Tuple[str, str, int]  # ("panel", the panel, the place among its widgets) or ("new", "", 0)

logger = logging.getLogger("FilterMate.Layout")

SHOWS = "#8a8f98"  # the wire of a widget that only shows, as the mockup draws it; one that chooses has the accent
ROW_FADED, LAYER_FADED, WIRE_FADED = 0.6, 0.45, 0.14  # what a widget clicked has nothing to do with
PILL_MOST = LABEL  # the label of a link is no wider: a long key is cut, its tooltip says it whole
READ_AFTER_MS = 150  # the map read again once, this long after the last change of what it draws (``changed``)
# Its features and fields changed: later, a filter of many layers, a paste of many features, read once at their end
READ_DATA_AFTER_MS = 500
# Of each layer of the project: its name (and where it is read from), always
NAME_SIGNALS = ("nameChanged", "dataSourceChanged")
# Of each vector layer drawn on the map: its filter, its features (« 12 of 48 », the links guessed) and its fields
# (the « + », the links guessed), in the edit buffer and out of it
LAYER_SIGNALS = ("subsetStringChanged", "dataChanged", "featureAdded", "featureDeleted", "afterCommitChanges",
                 "afterRollBack", "attributeAdded", "attributeDeleted", "updatedFields")
# What is dragged on the map (lot 6, Relations, palier B): "widget\n<panel>\n<row>" or "field\n<layer>\n<field>". No
# other window takes it.
DRAGGED = "application/x-filtermate-relations"
WIDGET, FIELD_DRAGGED = "widget", "field"
# Types of field no widget reads: not among the other fields. By their names, as the providers give them...
NOT_A_FIELD = ("blob", "binary", "bytea", "geometry", "geography", "json")
# ... and by their types: a map, a list, a list of words, bytes (QVariant and QMetaType give them the same numbers)
NOT_A_FIELD_TYPE = (8, 9, 11, 12)
NEAR = 12  # a drop this close to a panel or a layer missed it: it makes no new panel (``RelationsMap.target_at``)
EDGE = 24  # what is dragged this close to an edge of the map in view scrolls it...
SCROLL_STEP = 16  # ... by this much...
SCROLL_MS = 40  # ... this often
VERDICT_S = 0.5  # what ``can_drop`` said of a place during a drag holds this long
# The kinds of widgets, as the editor of a panel names them (ui/dialogs/module_editor.py, context « Modules »)
KIND_WORDS = {"range": "Numeric range", "values": "Values", "pick": "Choice in a list", "period": "Period",
              "record": "Feature card", "results": "Results", "spatial": "Spatial filter", "stat": "Statistic",
              "summary": "Statistics", "chart": "Chart", "zone_values": "Values of the zone", "cloud_cut": "Section"}


def _tr(text: str) -> str:
    return QCoreApplication.translate("SectionPanels", text)


def kind_word(kind: str) -> str:
    return QCoreApplication.translate("Modules", KIND_WORDS[kind]) if kind in KIND_WORDS else kind


def _name(text: str) -> str:
    """``text`` as a part of an object name."""
    return "".join(letter if letter.isalnum() else "_" for letter in text)


def told(drawn: Map, node: Optional[Node], names: Dict[str, str]) -> Tuple[str, str]:
    """(the title, the words) under the map: how to read it, or what the widget clicked reads and leads to (to no
    other layer for a widget of a duo that filters by a place: QGIS alone reads that duo)."""
    if not drawn.bands():
        return _tr("No panel yet"), _tr("The panels of the project and the layers they read are drawn here.")
    if node is None:
        return (_tr("What the panels read"),
                _tr("Click a widget to see the layers it reads and those that follow its choice."))
    title = node.title or kind_word(node.kind)
    if not node.acts:
        said = ", ".join(names.get(layer, layer) for layer in relations_map.touched(drawn, node))
        return (_tr("{widget} shows").format(widget=title),
                _tr("It reads {layers} and changes nothing.").format(layers=said))
    # Those its choice leads to: not a layer it only tells something of (the visits of the place chosen)
    follows = ", ".join(names.get(layer, layer) for layer in relations_map.followed(drawn, node))
    return (_tr("{widget} chooses in {layer}").format(widget=title, layer=names.get(node.layer, node.layer)),
            _tr("Follow: {layers}.").format(layers=follows) if follows else _tr("No other layer follows."))


def _holds(link: Any, names: Dict[str, str]) -> str:
    """« Stops.district holds Districts.name »: what a link says."""
    return _tr("{child}.{child_field} holds {parent}.{parent_field}").format(
        child=names.get(link.child, link.child), child_field=link.child_field,
        parent=names.get(link.parent, link.parent), parent_field=link.parent_field)


def band_name(band: Any) -> str:
    """How the map names a panel: by where it opens. « Places, dashboard » in the panels window (it read « Places,
    bottom » there, the half of the dock it would open in: 23/12/2026); in the dock, the half it opens in."""
    if band.windowed:
        return _tr("{panel}, dashboard").format(panel=band.title)
    return (_tr("{panel}, bottom") if band.side == BOTTOM else _tr("{panel}, top")).format(panel=band.title)


def _windowed(dock: Any) -> List[str]:
    """The panels of the panels window, by their ids; none without it."""
    try:
        keys = dock._fm_panels.windowed()
    except (AttributeError, RuntimeError):  # no panels yet, or the window gone with QGIS
        return []
    return [key[len("module_"):] for key in keys if isinstance(key, str) and key.startswith("module_")]


def read_project(dock: Any) -> Optional[Tuple[Map, Dict[str, str], Dict[str, str]]]:
    """(the map, the names of the layers, the features each one shows) for the panels of the project of ``dock``;
    None without its panels."""
    controller = getattr(dock, "_fm_modules", None)
    if controller is None:
        return None
    from qgis.core import QgsVectorLayer

    from ...adapters.modules import links, ready_duos, store
    from ...core.modules import model
    project = controller._project
    layers = dict(project.mapLayers())
    names = {key: layer.name() for key, layer in layers.items()}

    def found_again(entry: Any) -> Any:
        """A row, or a layer it names, with the layer the panels find for it: by its name when its id is gone
        (ui/widgets/module_tab.py ``choices``)."""
        if not isinstance(entry, dict) or entry.get("layer_id") in layers:
            return entry
        layer = store.layer_of(entry, project)
        return dict(entry, layer_id=layer.id()) if layer is not None else entry

    modules = []
    for module in controller.modules():
        rows = []
        for row in _in_shown_order(controller, module):
            row = dict(found_again(row))
            for part in ("per", "related"):
                if isinstance(row.get(part), dict):
                    row[part] = found_again(row[part])
            if isinstance(row.get("targets"), (list, tuple)):
                row["targets"] = [found_again(target) for target in row["targets"]]
            rows.append(row)
        modules.append(dict(module, rows=rows))

    def vectors_of(asked: List[str]) -> List[Any]:
        return [layers[key] for key in asked if isinstance(layers.get(key), QgsVectorLayer)]

    def links_of(asked: List[str]) -> List[Any]:
        found = vectors_of(asked)
        return list(links.between(found, project)) if len(found) > 1 else []

    def guessed_of(asked: List[str]) -> List[Any]:
        """Their values are read again only when a layer changes (``guessed_between``): not at each turn of the timer
        of the page."""
        return list(ready_duos.guessed_between(vectors_of(asked), project))

    vectors = [key for key, layer in layers.items() if isinstance(layer, QgsVectorLayer)]
    drawn = relations_map.build(modules, model.duos(modules), names, links_of, vectors, guessed_of,
                                windowed=_windowed(dock))
    criteria = getattr(getattr(controller, "_view", None), "criteria", None)  # what counts for the band of the dock
    figures = figures_of(criteria, [layers[card.layer] for card in drawn.cards if card.layer in vectors])
    # The names of the layers drawn only: another layer of the project renamed draws nothing again
    return drawn, {card.layer: card.name for card in drawn.cards}, figures


def _in_shown_order(controller: Any, module: Dict[str, Any]) -> List[Any]:
    """The rows of ``module`` in the order its panel shows them (a session, a widget dragged on the map, may have
    moved them: ``ModulesController._shown_order``), those it does not show after them, as they are stored."""
    rows = list(module.get("rows") or ())
    shown = getattr(controller, "_shown_order", None)
    try:
        order = list(shown(module.get("id"))) if callable(shown) else []
    except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
        order = []
    rank = {name: index for index, name in enumerate(order)}
    return [row for _index, row in sorted(enumerate(rows), key=lambda item: (
        rank.get(item[1].get("id") if isinstance(item[1], dict) else None, len(rank)), item[0]))]


def figures_of(criteria: Any, layers: List[Any]) -> Dict[str, str]:
    """``{layer id: what its card says of its features}``: « 12 of 48 », those its filter keeps of those it has, when
    both are known; else those it shows. Nothing for a layer whose features are not known, a web service above all,
    which is never asked, nor without ``criteria``, which counts them as the band of the dock does
    (ui/controllers/panel_criteria.py ``counted``)."""
    if criteria is None:
        return {}
    return {said.layer_id: _tr("{count} of {total}").format(count=said.count, total=said.total) if said.total
            else said.count for said in criteria.counted(layers)}


def _colours(widget: QWidget) -> Dict[str, str]:
    from ..styles.mockup_design import plugin_is_dark, tokens
    return tokens(plugin_is_dark(widget))


def _guessed_pen(colours: Dict[str, str]) -> QPen:
    """The line of a link only guessed: dotted, as the mockup draws it."""
    pen = QPen(QColor(colours["fm_text_muted"]), 2.0)
    pen.setStyle(Qt.PenStyle.DashLine)
    return pen


class Legend(QWidget):
    """What the lines of the map mean, in the banner of the window."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_relations_legend")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self.samples: List[Tuple[QLabel, str]] = []
        for kind, text in (("chooses", _tr("chooses")), ("shows", _tr("shows")), ("link", _tr("link of the project")),
                           ("guess", _tr("guessed link"))):
            label = QLabel(text, self)
            label.setObjectName(f"label_relations_legend_{kind}")
            label.setContentsMargins(30, 0, 0, 0)  # the room of its line, drawn by ``paintEvent``
            row.addWidget(label)
            self.samples.append((label, kind))

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        colours = _colours(self)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            for label, kind in self.samples:
                if kind == "guess":
                    painter.setPen(_guessed_pen(colours))
                else:
                    colour, wide = {"chooses": (colours["fm_accent"], 3.0), "shows": (SHOWS, 1.6)}.get(
                        kind, (colours["fm_text"], 2.2))
                    painter.setPen(QPen(QColor(colour), wide))
                y = label.geometry().center().y() + 1
                painter.drawLine(label.x() + 1, y, label.x() + 24, y)
        finally:
            painter.end()


class _Cut(QLabel):
    """A line of the map, cut with « … » when it lacks room."""

    def __init__(self, text: str, name: str, parent: QWidget, through: bool = False) -> None:
        super().__init__(text, parent)
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setMinimumWidth(1)
        # In a row, a click goes through it to the row
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, through)

    def shown_text(self) -> str:
        """What the width leaves of its text."""
        # One pixel of slack: a width rounded down by the layout does not cut a text that fits.
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.contentsRect().width() + 1)

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        option = QTextOption(self.alignment())
        option.setWrapMode(QTextOption.WrapMode.NoWrap)
        painter = QPainter(self)
        try:
            painter.setPen(self.palette().color(self.foregroundRole()))
            painter.drawText(QRectF(self.contentsRect()), self.shown_text(), option)
        finally:
            painter.end()


class _Row(QPushButton):
    """A widget of a panel: its name over what it is. When the map edits the widgets (``editable``), its "⋯" at its
    right while the pointer is over it, or it is clicked or has the keyboard, and a right click, open its menu; a
    double click edits it."""

    edit_asked = pyqtSignal()
    menu_asked = pyqtSignal(object)  # where, on the screen
    drag_asked = pyqtSignal()  # pressed and moved further than a click: dragged to a panel (``RelationsMap.drag``)

    def __init__(self, node: Node, layer: str, parent: QWidget, editable: bool = False, free: bool = True) -> None:
        """``free``: whether dropped on a free place of the map, it makes a panel of its own (``RelationsPage.
        drops_free``): what its tooltip promises."""
        super().__init__(parent)
        word = kind_word(node.kind)
        self.setObjectName("pushButton_relations_widget_" + _name(node.row))
        self.setProperty("fm_relations", "chooses" if node.acts else "shows")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        line = QHBoxLayout(self)
        line.setContentsMargins(10, 4, 4 if editable else 10, 4)
        line.setSpacing(2)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.name = _Cut(node.title or word, "label_relations_widget_name", self, through=True)
        self.what = _Cut(word if node.title else node.field or layer, "label_relations_widget_what", self, through=True)
        column.addWidget(self.name)
        column.addWidget(self.what)
        line.addLayout(column, 1)
        said = _tr("{widget}: {kind} on {layer}").format(widget=node.title or word, kind=word, layer=layer)
        self.setToolTip(said)
        self.setAccessibleName(said)
        self.more: Optional[QToolButton] = None
        self._pointed = False
        self._pressed_at: Optional[QPoint] = None
        if not editable:
            return
        self.setToolTip(said + "\n" + (_tr("Drag it to another panel, or to a free place of the map to make a panel "
                                           "of its own.") if free else _tr("Drag it to another panel.")))
        self.more = QToolButton(self)
        self.more.setObjectName("toolButton_relations_widget_more")
        self.more.setText("⋯")
        self.more.setAutoRaise(True)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the keyboard opens the menu from the row: its menu key
        self.more.setToolTip(_tr("More"))
        self.more.setAccessibleName(_tr("More"))
        policy = self.more.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # its name is cut at the same place, the "⋯" shown or not
        self.more.setSizePolicy(policy)
        self.more.clicked.connect(lambda _checked=False: self.menu_asked.emit(
            self.more.mapToGlobal(QPoint(0, self.more.height()))))
        line.addWidget(self.more, 0, Qt.AlignmentFlag.AlignVCenter)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda point: self.menu_asked.emit(self.mapToGlobal(point)))
        self.toggled.connect(self._say_more)
        self._say_more()

    def _say_more(self, *_args: Any) -> None:
        if self.more is not None:
            self.more.setVisible(self._pointed or self.isChecked() or self.hasFocus())

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._pressed_at = event.pos() if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if (self.more is not None and self._pressed_at is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.pos() - self._pressed_at).manhattanLength() >= QApplication.startDragDistance()):
            self._pressed_at = None
            self.setDown(False)  # no click once it is dropped
            self.drag_asked.emit()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._pressed_at = None  # a move without the button pressed again drags nothing
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._pressed_at = None  # the second press of a double click edits: it drags nothing
        # Not pressed again: the widget clicked first stays the one in view
        if self.more is not None and event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.edit_asked.emit()
            return
        super().mouseDoubleClickEvent(event)

    def enterEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().enterEvent(event)
        self._pointed = True
        self._say_more()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().leaveEvent(event)
        self._pointed = False
        self._say_more()

    def focusInEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().focusInEvent(event)
        self._say_more()

    def focusOutEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().focusOutEvent(event)
        self._say_more()


class _FieldLine(QFrame):
    """The line of a field under a layer. ``draggable``: pressed and moved further than a click, it asks to be dragged
    to a panel (``RelationsMap.drag``)."""

    def __init__(self, parent: QWidget, dragged: Optional[Callable[[], None]] = None) -> None:
        super().__init__(parent)
        self.setObjectName("frame_relations_field")
        self.setFixedHeight(FIELD)
        self._dragged = dragged
        self._pressed_at: Optional[QPoint] = None
        if dragged is not None:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._pressed_at = event.pos() if event.button() == Qt.MouseButton.LeftButton else None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if (self._dragged is not None and self._pressed_at is not None and event.buttons() & Qt.MouseButton.LeftButton
                and (event.pos() - self._pressed_at).manhattanLength() >= QApplication.startDragDistance()):
            self._pressed_at = None
            self._dragged()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._pressed_at = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        # Not passed on: QWidget would take it for a press again (``mousePressEvent``), and a move would drag
        self._pressed_at = None
        event.accept()


class _Card(QFrame):
    """A layer: its name over its features, then the fields read. A field that takes a widget (``addable``) has a
    « + » at its right, that asks for one, and is dragged to a panel. Its other fields (``others``: the fields that take
    a widget and that no widget reads) are under a fold, « 12 other fields », each one with its « + » and dragged as
    well, once it is unfolded."""

    NAME_MOST = 130  # a field keeps its name whole up to this width; what reads it has the rest
    add_asked = pyqtSignal(str, object)  # the « + » of a field: its name, where on the screen
    drag_asked = pyqtSignal(str, object)  # a field dragged: its name, its line
    fold_asked = pyqtSignal()  # its other fields shown or hidden

    def __init__(self, card: Any, figure: str, parent: QWidget,
                 addable: Optional[Callable[[str], bool]] = None, others: Tuple[str, ...] = (),
                 unfolded: bool = False) -> None:
        super().__init__(parent)
        self.layer = card.layer
        self.setObjectName("frame_relations_layer_" + _name(card.layer))
        self.setProperty("fm_relations", "layer")
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        head = QWidget(self)
        head.setFixedHeight(CARD_HEAD)
        lines = QVBoxLayout(head)
        lines.setContentsMargins(10, 5, 10, 4)
        lines.setSpacing(0)
        self.name = _Cut(card.name, "label_relations_layer_name", head)
        self.name.setToolTip(card.name)
        self.figure = _Cut(figure, "label_relations_layer_figure", head)
        lines.addWidget(self.name)
        lines.addWidget(self.figure)
        column.addWidget(head)
        self.fields: Dict[str, _Cut] = {}
        self.said: Dict[str, _Cut] = {}
        self.adds: Dict[str, QToolButton] = {}
        self.lines: Dict[str, _FieldLine] = {}  # the line of each field shown, drawn or other
        for field in card.fields:
            words = [_tr("key")] if field.key else []
            words += [kind_word(kind) for kind in field.kinds]
            # Not on the key of a link: a list of its ids, read from the whole table, says nothing
            self._line(column, field.name, ", ".join(dict.fromkeys(words)),
                       addable is not None and not field.key and addable(field.name))
        self.fold: Optional[QToolButton] = None
        self.others = tuple(others)
        self.unfolded = bool(others) and unfolded
        if others:
            self.fold = QToolButton(self)
            self.fold.setObjectName("toolButton_relations_layer_fold")
            self.fold.setAutoRaise(True)
            self.fold.setCheckable(True)
            self.fold.setChecked(self.unfolded)
            self.fold.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            self.fold.setArrowType(Qt.ArrowType.DownArrow if self.unfolded else Qt.ArrowType.RightArrow)
            self.fold.setText((_tr("1 other field") if len(others) == 1 else _tr("{count} other fields").format(
                count=len(others))))
            self.fold.setFixedHeight(FIELD)
            self.fold.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.fold.setCursor(Qt.CursorShape.PointingHandCursor)
            self.fold.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            self.fold.setToolTip(_tr("The fields of {layer} no widget reads: drag one to a panel, or click its « + »")
                                 .format(layer=card.name))
            self.fold.clicked.connect(lambda _checked=False: self.fold_asked.emit())
            column.addWidget(self.fold)
            if self.unfolded:
                for name in others:
                    self._line(column, name, "", True)
        column.addStretch(1)

    def _line(self, column: QVBoxLayout, field: str, words: str, addable: bool) -> None:
        line = _FieldLine(self, (lambda named=field: self.drag_asked.emit(named, self.lines[named]))
                          if addable else None)
        row = QHBoxLayout(line)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(8)
        name = _Cut(field, "label_relations_field", line)
        name.setToolTip(field + ("\n" + _tr("Drag it to a panel to add a widget on it, or to a free place of the map "
                                            "to make a panel of its own.") if addable else ""))
        name.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        name.setMinimumWidth(min(name.sizeHint().width(), self.NAME_MOST))
        said = _Cut(words, "label_relations_field_said", line)
        said.setToolTip(said.text())
        said.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        said.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(name)
        row.addWidget(said, 1)
        if addable:
            plus = QToolButton(line)
            plus.setObjectName("toolButton_relations_field_add")
            plus.setText("+")
            plus.setAutoRaise(True)
            plus.setCursor(Qt.CursorShape.PointingHandCursor)
            plus.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            tip = _tr("Add a widget on {field}").format(field=field)
            plus.setToolTip(tip)
            plus.setAccessibleName(tip)
            plus.clicked.connect(lambda _checked=False, named=field, plus=plus: self.add_asked.emit(
                named, plus.mapToGlobal(QPoint(0, plus.height()))))
            row.addWidget(plus)
            self.adds[field] = plus
        column.addWidget(line)
        self.lines[field] = line
        self.fields[field] = name
        self.said[field] = said

    def extra_lines(self) -> int:
        """The lines it has under the fields read (``relations_map.place``): its fold, and its other fields unfolded."""
        return (1 + (len(self.others) if self.unfolded else 0)) if self.others else 0


class RelationsMap(QWidget):
    """The map itself: the bands, the layers, the wires and the links."""

    focus_changed = pyqtSignal()
    confirm_asked = pyqtSignal(object)  # the key of a guessed link clicked: the link, to add to the project
    take_back_asked = pyqtSignal(object)  # the key of a link of ``added`` clicked: the link, to take back
    edit_asked = pyqtSignal(object)  # a widget double clicked: (its panel, its id)
    menu_asked = pyqtSignal(object, object)  # the "⋯" of a widget, a right click on it: (its panel, its id), where
    panel_menu_asked = pyqtSignal(object, object)  # the "⋯" of a panel, a right click on its name: its id, where
    field_add_asked = pyqtSignal(object, object)  # the « + » of a field: (its layer, its name), where
    dropped = pyqtSignal(object, object)  # something dragged dropped where it is taken: (``Dragged``, ``Target``)
    drag_ended = pyqtSignal()  # a drag from the map is over, dropped or not

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_relations_map")
        self.setMinimumWidth(LEAST_WIDTH)
        self.editable = False  # its widgets have a menu and are edited from here: ``RelationsPage.edit_with``
        # (layer, field) -> whether the field takes a widget, its « + »: ``RelationsPage.edit_with``
        self.addable: Optional[Callable[[str, str], bool]] = None
        # (layer, its card) -> its fields that take a widget and that no widget reads, under its fold; None: no fold
        self.others: Optional[Callable[[str, Any], Tuple[str, ...]]] = None
        # (what is dragged, where it would go) -> whether it is taken there: ``RelationsPage.can_drop``
        self.can_drop: Optional[Callable[[Dragged, Target], bool]] = None
        # (panel, widget) -> whether that widget dropped on a free place makes a panel of its own, which its tooltip
        # says: ``RelationsPage.drops_free``; None: it does
        self.drops_free: Optional[Callable[[str, str], bool]] = None
        self.dragging = False  # a drag from the map is under way: it is not drawn again meanwhile (``RelationsPage``)
        self._drop: Optional[Tuple[Target, bool]] = None  # where what is dragged would go, and whether it is taken
        self._unfolded: Set[str] = set()  # the layers whose other fields are shown
        self._dragged: Optional[Dragged] = None  # what is dragged over the map
        # What ``can_drop`` said of each place during a drag, and when: not asked again at each move of the pointer,
        # asked again after ``VERDICT_S`` (a filter that ended, a panel that changed)
        self._verdicts: Dict[Tuple[Dragged, Target], Tuple[bool, float]] = {}
        self._scroll_by = (0, 0)  # what is dragged near an edge of the map in view: the map scrolls that way
        self._scrolling = QTimer(self)
        self._scrolling.setInterval(SCROLL_MS)
        self._scrolling.timeout.connect(self._scroll_on)
        self._said_broken = False  # ``can_drop`` failed once: said once in the log
        self.drawn: Map = relations_map.build([], {}, {}, lambda layers: [])
        self.plan: Plan = relations_map.place(self.drawn, LEAST_WIDTH)
        self.names: Dict[str, str] = {}
        self.colours: Dict[str, str] = {}  # of the dock, light or dark: ``RelationsPage.restyle``
        # The links added from the map while its window is open, with the ids of the relations written for them: their
        # keys take them back. Not a relation the user or « + » wrote: panels follow it.
        self.added: Dict[Any, List[str]] = {}
        self._kept: FrozenSet[Any] = frozenset()  # the links of ``added`` when the keys were drawn
        self._pressed: Optional[Tuple[Any, float]] = None  # the link of the key last clicked, and when: ``_ask``
        self._figures: Dict[str, str] = {}
        self._focus: Optional[Tuple[str, str]] = None
        self._carried: Set[Any] = set()  # the links the choice of the widget clicked goes through
        self._labels: Dict[Any, int] = {}  # link -> the width of its label
        self.band_labels: Dict[str, QLabel] = {}
        self.band_more: Dict[str, QToolButton] = {}  # the "⋯" of each panel, when the map edits it
        self.node_buttons: Dict[Tuple[str, str], _Row] = {}
        self.cards: Dict[str, _Card] = {}
        self.pills: List[QWidget] = []  # one for each link drawn: ``plan.bonds``; a button for one guessed
        # What each of them was made for (``show_map`` keeps those it would make the same)
        self._band_made: Dict[str, Tuple[str, str, bool]] = {}
        self._node_made: Dict[Tuple[str, str], Tuple[Node, str, bool, bool]] = {}
        self._card_made: Dict[str, Tuple[Any, Tuple[str, ...]]] = {}
        self._pill_made: List[Tuple[Tuple[Any, ...], int]] = []  # of each of ``pills``: (``_pill_key``, its width)

    # --- what it shows -------------------------------------------------------------------

    def show_map(self, drawn: Map, names: Dict[str, str], figures: Dict[str, str]) -> None:
        """Draw ``drawn``; the widget clicked stays the one in view when it is still there."""
        if drawn == self.drawn and names == self.names and frozenset(self.added) == self._kept and all(
                self._card_made.get(card.layer) == self._card_of(card) for card in drawn.cards) and all(
                    made[3] == self._frees(key) for key, made in self._node_made.items()):  # a panel went to the window
            if figures != self._figures:  # the features only: the map stays, with the keyboard where it is
                self._figures = dict(figures)
                for layer, card in self.cards.items():
                    card.figure.setText(figures.get(layer, ""))
            return
        try:
            self._remake(drawn, names, figures)
        except Exception:
            self._cleared()  # no row, layer or key left that nothing follows: drawn whole at the next reading
            raise

    def _cleared(self) -> None:
        """Nothing drawn: every child of the map gone, the map empty, so that the next reading draws it all."""
        for child in self.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            self._dropped(child)
        self.band_labels, self.band_more, self.node_buttons, self.cards, self.pills = {}, {}, {}, {}, []
        self._band_made, self._node_made, self._card_made, self._pill_made, self._labels = {}, {}, {}, [], {}
        self.drawn, self._focus = relations_map.build([], {}, {}, lambda layers: []), None
        self.plan = relations_map.place(self.drawn, LEAST_WIDTH)
        self.update()

    def _tab_order(self) -> None:
        """Tab goes through the map in the order it is drawn, as when everything was made again: the names of the
        panels and their widgets, then the « + » of the fields, then the keys of the links. Kept widgets keep their
        place in the chain of Qt, and those made again would come last."""
        chain: List[QWidget] = []
        for band in self.drawn.bands():
            chain += [self.band_labels[band.panel]] if band.panel in self.band_labels else []
            chain += [self.node_buttons[band.panel, node.row] for node in band.nodes
                      if (band.panel, node.row) in self.node_buttons]
        for card in self.drawn.cards:
            frame = self.cards.get(card.layer)
            if frame is None:
                continue
            chain += [frame.adds[field.name] for field in card.fields if field.name in frame.adds]
            chain += [frame.fold] if frame.fold is not None else []
            chain += [frame.adds[name] for name in frame.others if name in frame.adds]
        chain += [pill for pill in self.pills if isinstance(pill, QPushButton)]
        chain = [widget for widget in chain if widget.focusPolicy() & Qt.FocusPolicy.TabFocus]
        for before, after in zip(chain, chain[1:]):
            QWidget.setTabOrder(before, after)

    def _band_key(self, band: Any) -> tuple:
        """What the name of a panel is made of: made again when one of them changes."""
        return band.title, band.side, band.windowed, self.editable

    def _remake(self, drawn: Map, names: Dict[str, str], figures: Dict[str, str]) -> None:
        """Draw ``drawn``, making again only what changed (``show_map``)."""
        was, now = self.focus(), drawn.node(*self._focus) if self._focus is not None else None
        if was is None or now is None or (was.kind, was.layer) != (now.kind, now.layer):
            self._focus = None  # gone, or another widget under its name: that of another project
        self.drawn, self.names, self._figures, self._kept = drawn, dict(names), dict(figures), frozenset(self.added)
        held = next((key for key, button in self.node_buttons.items() if button.hasFocus()), None)
        held_band = next((panel for panel, label in self.band_labels.items() if label.hasFocus()), None)
        # A key clicked with the keyboard: the one of the same link has it again, guessed or added
        held_link = next((bond.link for pill, bond in zip(self.pills, self.plan.bonds) if pill.hasFocus()), None)
        # What did not change stays as it is (the keyboard on it, a drag from it): only the rest is made again
        bands, mores, buttons, cards, pills = {}, {}, {}, {}, []
        for band in drawn.bands():
            made = self._band_made.get(band.panel)
            if made is not None and made == self._band_key(band) and band.panel in self.band_labels:
                bands[band.panel] = self.band_labels.pop(band.panel)
                if band.panel in self.band_more:
                    mores[band.panel] = self.band_more.pop(band.panel)
            else:
                label = _Cut(band_name(band), "label_relations_band_" + _name(band.panel), self)
                label.setProperty("fm_relations", "band")
                label.setToolTip(label.text())
                label.show()
                bands[band.panel] = label
                if self.editable:
                    mores[band.panel] = self._panel_menu_on(label, band.panel)
            for node in band.nodes:
                key = (node.panel, node.row)
                layer = names.get(node.layer, node.layer)
                free = self._frees(key)
                if self._node_made.get(key) == (node, layer, self.editable, free) and key in self.node_buttons:
                    buttons[key] = self.node_buttons.pop(key)
                    continue
                button = _Row(node, layer, self, self.editable, free)
                button.clicked.connect(lambda _checked=False, key=key: self.click(key))
                button.edit_asked.connect(lambda key=key: self.edit_asked.emit(key))
                button.menu_asked.connect(lambda place, key=key: self.menu_asked.emit(key, place))
                button.drag_asked.connect(lambda key=key: self.drag((WIDGET, *key), self.node_buttons.get(key)))
                button.show()
                buttons[key] = button
        card_made = {}
        for card in drawn.cards:
            made = card_made[card.layer] = self._card_of(card)
            frame = self.cards.pop(card.layer, None)
            if frame is not None and self._card_made.get(card.layer) == made:
                frame.figure.setText(figures.get(card.layer, ""))
                cards[card.layer] = frame
                continue
            if frame is not None:
                self._dropped(frame)
            cards[card.layer] = self._card(card, figures.get(card.layer, ""), made)
        # Each key with what it was made for and the width it asks
        old_pills = {made: (pill, wide) for pill, (made, wide) in zip(self.pills, self._pill_made)}
        self._labels, pill_made = {}, []
        for bond in relations_map.place(drawn, self.width()).bonds:
            made = self._pill_key(bond, names)
            pill, wide = old_pills.pop(made, (None, 0))
            if pill is None:
                pill, wide = self._pill(bond, names)
                pill.show()
            pills.append(pill)
            pill_made.append((made, wide))
            self._labels[bond.link] = min(wide, PILL_MOST)
        for child in (*self.band_labels.values(), *self.band_more.values(), *self.node_buttons.values(),
                      *self.cards.values(), *(pill for pill, _wide in old_pills.values())):
            self._dropped(child)
        self.band_labels, self.band_more, self.node_buttons, self.cards, self.pills = bands, mores, buttons, cards, pills
        self._band_made = {band.panel: self._band_key(band) for band in drawn.bands()}
        self._node_made = {(node.panel, node.row): (node, names.get(node.layer, node.layer), self.editable,
                                                    self._frees((node.panel, node.row)))
                           for band in drawn.bands() for node in band.nodes}
        self._card_made = card_made
        self._pill_made = pill_made
        # Once everything of the map is there: a width that changes places it at once. No narrower than its links
        # ask: the tab scrolls sideways instead.
        self.setMinimumWidth(relations_map.least_width(drawn))
        self._place()
        self._tab_order()
        self._say_focus()
        if held in self.node_buttons:  # the keyboard stays on the widget it was on
            self.node_buttons[held].setFocus(Qt.FocusReason.OtherFocusReason)
        if held_band in self.band_labels:  # or on the name of the panel it was on: renamed, say
            self.band_labels[held_band].setFocus(Qt.FocusReason.OtherFocusReason)
        for pill, bond in zip(self.pills, self.plan.bonds):
            if held_link is not None and bond.link == held_link and isinstance(pill, QPushButton):
                pill.setFocus(Qt.FocusReason.OtherFocusReason)
        self.focus_changed.emit()

    def _adds(self, card: Any) -> Tuple[str, ...]:
        """The fields of ``card`` that have a « + »: those that take a widget, not the key of a link."""
        addable = self.addable
        return tuple(field.name for field in card.fields
                     if addable is not None and not field.key and addable(card.layer, field.name))

    def _pill_key(self, bond: Any, names: Dict[str, str]) -> Tuple[Any, ...]:
        """What the key of a link shows: the same, it is kept as it is."""
        link = bond.link
        return (link, bond.guessed, link in self.added, names.get(link.child, link.child),
                names.get(link.parent, link.parent))

    def _frees(self, key: Tuple[str, str]) -> bool:
        """Whether the widget ``key`` dropped on a free place of the map makes a panel of its own (its tooltip says so);
        read again at each drawing, as a panel goes to the window or back to the dock between two of them."""
        if not self.editable or self.drops_free is None:
            return True
        try:
            return bool(self.drops_free(*key))
        except Exception:  # noqa: BLE001 - a tooltip: it promises nothing it cannot read
            return False

    @staticmethod
    def _dropped(child: QWidget) -> None:
        child.hide()
        child.setParent(None)
        child.deleteLater()

    def _card_of(self, card: Any) -> Tuple[Any, ...]:
        """What the card of ``card`` is made of: (it, the fields with a « + », its other fields, unfolded)."""
        adds = self._adds(card)
        others = tuple(self.others(card.layer, card)) if self.editable and self.others is not None else ()
        return card, adds, others, bool(others) and card.layer in self._unfolded

    def _card(self, card: Any, figure: str, made: Tuple[Any, ...]) -> _Card:
        _card, adds, others, unfolded = made
        frame = _Card(card, figure, self, None if self.addable is None else (lambda field, kept=adds: field in kept),
                      others, unfolded)
        frame.add_asked.connect(lambda field, place, layer=card.layer: self.field_add_asked.emit((layer, field), place))
        frame.drag_asked.connect(lambda field, line, layer=card.layer: self.drag((FIELD_DRAGGED, layer, field), line))
        frame.fold_asked.connect(lambda layer=card.layer: self.fold(layer))
        frame.show()
        return frame

    def fold(self, layer: str) -> None:
        """The other fields of ``layer`` shown, or hidden again: its card made again, the map placed again."""
        old = self.cards.get(layer)
        card = next((item for item in self.drawn.cards if item.layer == layer), None)
        if old is None or card is None:
            return
        self._unfolded ^= {layer}
        made = self._card_of(card)
        keyed = old.fold is not None and old.fold.hasFocus()
        self._dropped(old)
        frame = self.cards[layer] = self._card(card, self._figures.get(layer, ""), made)
        self._card_made[layer] = made
        self._place()
        self._tab_order()  # its fields and their « + » made again: Tab goes through them where the card stands
        self._say_focus()
        if keyed and frame.fold is not None:
            frame.fold.setFocus(Qt.FocusReason.OtherFocusReason)

    def _more(self, layer: str) -> int:
        frame = self.cards.get(layer)
        return frame.extra_lines() if frame is not None else 0

    # --- dragged to a panel (lot 6, Relations, palier B) -----------------------------------------------------------

    def drag(self, dragged: Dragged, source: Optional[QWidget]) -> None:
        """``dragged`` taken from ``source`` (the row of a widget, the line of a field) and dragged on the map: dropped
        on a panel that takes it, or on a free place of the map, ``dropped`` says it. The map is not drawn again
        meanwhile: ``source`` stays under the pointer."""
        if self.dragging or source is None:
            return
        data = QMimeData()
        data.setData(DRAGGED, QByteArray("\n".join(dragged).encode("utf-8")))
        drag = QDrag(self)
        drag.setMimeData(data)
        try:
            picture = source.grab()
            drag.setPixmap(picture)
            drag.setHotSpot(source.mapFromGlobal(source.cursor().pos()) if source.underMouse()
                            else QPoint(picture.width() // 2, picture.height() // 2))
        except RuntimeError:  # gone meanwhile
            return
        self.dragging, self._verdicts = True, {}
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self.dragging, self._drop, self._dragged, self._verdicts = False, None, None, {}
            try:
                self._scrolling.stop()
                self.update()
                self.drag_ended.emit()
            except RuntimeError:  # the map went with its window during the drag
                pass

    @staticmethod
    def dragged_of(data: Any) -> Optional[Dragged]:
        """What ``data`` drags, when it was dragged from a map of the relations; None otherwise."""
        if data is None or not data.hasFormat(DRAGGED):
            return None
        parts = bytes(data.data(DRAGGED)).decode("utf-8", "replace").split("\n")
        if len(parts) != 3 or parts[0] not in (WIDGET, FIELD_DRAGGED):
            return None
        return parts[0], parts[1], parts[2]

    def target_at(self, point: Any, dragged: Optional[Dragged] = None) -> Optional[Target]:
        """Where something dropped at ``point`` goes: a panel; a free place of the map, a new panel; None on a layer,
        or just beside a panel or a layer, which it missed (``NEAR``). In its own panel a widget goes at the place among
        its widgets its height says; in another one, after them (« Move to ▸ »), as a field does."""
        x, y = int(point.x()), int(point.y())
        kind, key = relations_map.at(self.plan, x, y)
        if kind == "band":
            if dragged is not None and (dragged[0], dragged[1]) == (WIDGET, key):
                return "panel", key, relations_map.insertion(self.plan, self.drawn, key, y)
            return "panel", key, 0
        if kind == "card" or not relations_map.clear_of(self.plan, x, y, NEAR):
            return None
        return "new", "", 0

    def _verdict(self, dragged: Dragged, target: Optional[Target]) -> bool:
        """Whether ``dragged`` is taken at ``target`` (``can_drop``), asked once for each place during a drag."""
        if target is None or self.can_drop is None:
            return False
        now = time.monotonic()
        found, when = self._verdicts.get((dragged, target), (False, None))
        if when is None or now - when > VERDICT_S:
            try:
                found = bool(self.can_drop(dragged, target))
            except Exception:  # noqa: BLE001 - a drag goes on: taken nowhere, said once
                if not self._said_broken:
                    self._said_broken = True
                    logger.warning("The map of the relations could not tell where %s is taken", dragged, exc_info=True)
                found = False
            self._verdicts[dragged, target] = (found, now)
        return found

    def _over(self, event: Any) -> bool:
        # Only what this map drags: one drag at a time in the application, from it while ``dragging``; not one from
        # another map, another window or another application
        dragged = self.dragged_of(event.mimeData()) if self.dragging else None
        if dragged is None:
            return False
        point = event.position().toPoint() if hasattr(event, "position") else event.pos()
        target = self.target_at(point, dragged)
        taken = self._verdict(dragged, target)
        self._dragged = dragged
        drop = (target, taken) if target is not None else None
        if self._drop != drop:  # drawn again only when the place shown changes
            self._drop = drop
            self.update()
        return taken

    def _area(self) -> Optional[QAbstractScrollArea]:
        """The scroll area the map is in, if any."""
        viewport = self.parentWidget()
        area = viewport.parentWidget() if viewport is not None else None
        return area if isinstance(area, QAbstractScrollArea) and area.viewport() is viewport else None

    def _scroll_near(self, point: Any) -> None:
        """What is dragged near an edge of the map in view: the map scrolls that way until it leaves it (``EDGE``)."""
        area = self._area()
        if area is None:
            self._scrolling.stop()
            return
        seen = area.viewport()
        at = self.mapTo(seen, point)

        def step(where: int, size: int) -> int:
            return -SCROLL_STEP if where < EDGE else (SCROLL_STEP if where > size - EDGE else 0)
        self._scroll_by = (step(at.x(), seen.width()), step(at.y(), seen.height()))
        if self._scroll_by == (0, 0):
            self._scrolling.stop()
        elif not self._scrolling.isActive():
            self._scrolling.start()

    def _scroll_on(self) -> None:
        area = self._area()
        if area is None or not self.dragging:
            self._scrolling.stop()
            return
        for bar, step in zip((area.horizontalScrollBar(), area.verticalScrollBar()), self._scroll_by):
            if step:
                bar.setValue(bar.value() + step)
        if self._dragged is not None:  # the pointer still, the map moved under it: the place shown is the one under it
            target = self.target_at(self.mapFromGlobal(QCursor.pos()), self._dragged)
            drop = (target, self._verdict(self._dragged, target)) if target is not None else None
            if self._drop != drop:
                self._drop = drop
                self.update()

    def dragEnterEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if not self.dragging or self.dragged_of(event.mimeData()) is None:
            event.ignore()  # dragged from elsewhere: another map, another window
            return
        self._verdicts = {}  # the panels may have changed while it was out of the map
        self._over(event)
        event.acceptProposedAction()  # its moves come here, even over a place that does not take it

    def dragMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if self._over(event):
            event.acceptProposedAction()
        else:
            event.ignore()
        if self.dragging:
            self._scroll_near(event.position().toPoint() if hasattr(event, "position") else event.pos())

    def dragLeaveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._scrolling.stop()
        if self._drop is not None:
            self._drop = None
            self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        self._scrolling.stop()
        taken = self._over(event)
        dragged, target = self._dragged, self._drop[0] if self._drop is not None else None
        self._drop = None
        self.update()
        if not taken or dragged is None or target is None:
            event.ignore()
            return
        event.acceptProposedAction()
        # Over now: what ``dropped`` makes is drawn at once, even when it comes before the drag returns
        self.dragging = False
        self.dropped.emit(dragged, target)

    def _panel_menu_on(self, label: QLabel, panel: str) -> QToolButton:
        """The menu of the panel ``panel`` on its name ``label``: a right click on it, the key of the menu once Tab gave
        it the keyboard; and its "⋯" at its right, which this returns."""
        label.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        label.customContextMenuRequested.connect(
            lambda point: self.panel_menu_asked.emit(panel, label.mapToGlobal(point)))
        more = QToolButton(self)
        more.setObjectName("toolButton_relations_panel_more")
        more.setText("⋯")
        more.setAutoRaise(True)
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        more.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the keyboard opens the menu from the name: its menu key
        more.setToolTip(_tr("More"))
        more.setAccessibleName(_tr("More"))
        more.clicked.connect(lambda _checked=False: self.panel_menu_asked.emit(
            panel, more.mapToGlobal(QPoint(0, more.height()))))
        more.show()
        return more

    def _pill(self, bond: Any, names: Dict[str, str]) -> Tuple[QWidget, int]:
        """(the key of a link, on its line; the width it asks): a label, but for a link only guessed, a button that adds
        it to the relations of the project, and for one added from here, a button that takes it back."""
        link = bond.link
        said = dict(child=names.get(link.child, link.child), child_field=link.child_field,
                    parent=names.get(link.parent, link.parent), parent_field=link.parent_field)
        holds = _holds(link, names)
        if not bond.guessed and link not in self.added:
            pill = QLabel(self)
            pill.setTextFormat(Qt.TextFormat.PlainText)
            pill.setText(pill.fontMetrics().elidedText(_tr("key {field}").format(field=link.child_field),
                                                       Qt.TextElideMode.ElideRight, PILL_MOST - 18))
            pill.setObjectName("label_relations_key")
            pill.setProperty("fm_relations", "key")
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setToolTip(holds)
            return pill, pill.sizeHint().width() + 18
        button = QPushButton(self)
        if bond.guessed:
            words = _tr("{field} ?").format(field=link.child_field)
            tip = _tr("Guessed link: every value of {child_field} in {child} is a value of {parent_field} in "
                      "{parent}. Click to add it to the relations of the project.").format(**said)
            button.setObjectName("button_relations_guess")
            button.setProperty("fm_relations", "guess")
            button.clicked.connect(lambda _checked=False: self._ask(self.confirm_asked, link))
        else:
            words = _tr("key {field}").format(field=link.child_field)
            tip = holds + "\n" + _tr("Added to the relations of the project. Click to take it back.")
            button.setObjectName("button_relations_added")
            button.setProperty("fm_relations", "added")
            button.clicked.connect(lambda _checked=False: self._ask(self.take_back_asked, link))
        shown = button.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, PILL_MOST - 22)
        button.setText(shown.replace("&", "&&"))  # a field named « a&b »: no shortcut
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        return button, button.fontMetrics().horizontalAdvance(shown) + 22

    def _ask(self, signal: Any, link: Any) -> None:
        """The key of ``link`` clicked: ``signal`` asks for it. Not the second press of the same gesture (a double
        click, Space struck twice), which lands on the key drawn in place of the one clicked: it would take back what
        the first one added."""
        now = time.monotonic()
        last, self._pressed = self._pressed, (link, now)
        if last is not None and last[0] == link and (
                now - last[1]) * 1000 < QGuiApplication.styleHints().mouseDoubleClickInterval():
            return
        signal.emit(link)

    def focus(self) -> Optional[Node]:
        """The widget clicked; None for none."""
        return self.drawn.node(*self._focus) if self._focus is not None else None

    def click(self, key: Optional[Tuple[str, str]]) -> None:
        """A widget clicked comes into view; clicked again, or None, the whole map does."""
        self._focus = None if key is None or key == self._focus or self.drawn.node(*key) is None else key
        self._say_focus()
        self.focus_changed.emit()

    def touched(self) -> List[str]:
        """The layers the widget clicked has to do with; none without one."""
        node = self.focus()
        return relations_map.touched(self.drawn, node) if node is not None else []

    def follows(self, link: Any) -> bool:
        """Whether the choice of the widget clicked goes through ``link``."""
        return link in self._carried

    # --- where everything stands ---------------------------------------------------------

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(*self.plan.size)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        if self.width() != self.plan.size[0]:
            self._place()

    def _place(self) -> None:
        self.plan = plan = relations_map.place(self.drawn, self.width(), self._labels.get, self._more)
        self.setMinimumHeight(plan.size[1])
        for panel, (x, y, wide, _tall) in plan.bands.items():
            more = self.band_more.get(panel)
            room = HEAD - 6 if more is not None else 0  # its "⋯", square, at the right of its name
            self.band_labels[panel].setGeometry(x + PAD + 3, y + 3, wide - 2 * PAD - 6 - room, HEAD - 6)
            if more is not None:
                more.setGeometry(x + wide - PAD - 3 - room, y + 3, room, HEAD - 6)
        for key, rect in plan.nodes.items():
            self.node_buttons[key].setGeometry(*rect)
        for layer, rect in plan.cards.items():
            self.cards[layer].setGeometry(*rect)
        for pill, bond in zip(self.pills, plan.bonds):
            pill.setGeometry(*bond.label)
        self.update()

    def _say_focus(self) -> None:
        """The widget clicked and the layers it has to do with stay as they are; the others fade."""
        node = self.focus()
        touched = set(self.touched())
        self._carried = relations_map.carried(self.drawn, node) if node is not None else set()
        for key, button in self.node_buttons.items():
            button.setChecked(key == self._focus)
            self._fade(button, ROW_FADED if self._focus is not None and key != self._focus else None)
        for layer, card in self.cards.items():
            card.setProperty("fm_touched", bool(touched) and layer in touched)
            card.style().unpolish(card)
            card.style().polish(card)
            self._fade(card, LAYER_FADED if touched and layer not in touched else None)
        # The keys of the links stay as they are, as their lines do (the mockup): faded, a line would show through
        self.update()

    @staticmethod
    def _fade(widget: QWidget, opacity: Optional[float]) -> None:
        if opacity is None:
            if widget.graphicsEffect() is not None:
                widget.setGraphicsEffect(None)
        elif widget.graphicsEffect() is None:
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(opacity)
            widget.setGraphicsEffect(effect)

    # --- the boxes of the panels, the wires and the links --------------------------------------

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        colours = self.colours or _colours(self)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.fillRect(self.rect(), QColor(colours["fm_bg"]))
            painter.setPen(QPen(QColor(colours["fm_group_border"]), 1.0))
            painter.setBrush(QColor(colours["fm_header"]))
            for x, y, wide, tall in self.plan.bands.values():
                painter.drawRoundedRect(QRectF(x + 0.5, y + 0.5, wide - 1, tall - 1), 8, 8)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for bond in self.plan.bonds:
                lit = self.follows(bond.link)  # never one only guessed: no choice goes through it
                if bond.guessed:
                    painter.setPen(_guessed_pen(colours))
                else:
                    painter.setPen(QPen(QColor(colours["fm_accent" if lit else "fm_text"]), 3.5 if lit else 2.2))
                path = QPainterPath(QPointF(*bond.path[0]))
                for point in bond.path[1:]:
                    path.lineTo(QPointF(*point))
                painter.drawPath(path)
            for wire in self.plan.wires:
                mine = self._focus == (wire.panel, wire.row)
                colour = QColor(colours["fm_accent"] if wire.acts else SHOWS)
                if self._focus is not None and not mine:
                    colour.setAlphaF(WIRE_FADED)
                pen = QPen(colour, (3.0 if mine else 2.0) if wire.acts else (2.5 if mine else 1.3))
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                (x1, y1), (x2, y2) = wire.start, wire.end
                middle = (x1 + x2) / 2.0
                path = QPainterPath(QPointF(x1, y1))
                path.cubicTo(QPointF(middle, y1), QPointF(middle, y2), QPointF(x2, y2))
                # Its tip: at the layer when the widget chooses there, at the widget when the layer is shown to it
                away = 7 if x2 > x1 else -7
                tip_x, tip_y, back = (x2, y2, -away) if wire.acts else (x1, y1, away)
                path.moveTo(QPointF(tip_x + back, tip_y - 4))
                path.lineTo(QPointF(tip_x, tip_y))
                path.lineTo(QPointF(tip_x + back, tip_y + 4))
                painter.drawPath(path)
            self._paint_drop(painter, colours)
        finally:
            painter.end()

    def _paint_drop(self, painter: QPainter, colours: Dict[str, str]) -> None:
        """Where what is dragged goes, when it is taken there: the panel framed in the accent colour, with the line it
        goes in among its widgets (a widget in its own panel; elsewhere, it goes after them); a free place of the map,
        the map framed with a dashed line (a new panel)."""
        if self._drop is None or not self._drop[1]:
            return
        (kind, panel, index), _taken = self._drop
        pen = QPen(QColor(colours["fm_accent"]), 2.0)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "new":
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            seen = self.visibleRegion().boundingRect()
            painter.drawRoundedRect(QRectF(seen).adjusted(3, 3, -3, -3), 8, 8)
            return
        if panel not in self.plan.bands:
            return
        x, y, wide, tall = self.plan.bands[panel]
        painter.setPen(pen)
        painter.drawRoundedRect(QRectF(x + 1, y + 1, wide - 2, tall - 2), 8, 8)
        if self._dragged is None or (self._dragged[0], self._dragged[1]) != (WIDGET, panel):
            return  # in another panel it goes after its widgets: no place among them to show
        band = next((band for band in self.drawn.bands() if band.panel == panel), None)
        rows = [self.plan.nodes[panel, node.row] for node in band.nodes if (panel, node.row) in self.plan.nodes] \
            if band is not None else []
        if index < len(rows):
            line = rows[index][1] - 3
        else:
            line = rows[-1][1] + rows[-1][3] + 3 if rows else y + HEAD
        pen.setWidthF(3.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(x + PAD + 2, line), QPointF(x + wide - PAD - 2, line))


def _from_map(command: Callable[..., Any]) -> Callable[..., Any]:
    """A command of the map that may open the session of a panel of the dock: a session of its duo with a panel of the
    panels window leaves the map in view (``PanelsWindow.show_session``; decided by Simon on 23/12/2026)."""
    @functools.wraps(command)
    def run(self: "RelationsPage", *args: Any, **kwargs: Any) -> Any:
        self.keeps_map += 1
        try:
            return command(self, *args, **kwargs)
        finally:
            self.keeps_map -= 1
    return run


class RelationsPage(QWidget):
    """The tab: the map, which scrolls, over the words that say how to read it."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("widget_relations_page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.source: Optional[Callable[[], Optional[Tuple[Map, Dict[str, str], Dict[str, str]]]]] = None
        self.panels: Optional[Any] = None  # the panels window whose widgets it edits (``edit_with``); None: it draws
        self._styled: Optional[Dict[str, str]] = None  # the colours its style sheet was written with
        self._window: Optional[QWidget] = None  # whose closing ends what ``map.added`` can take back: ``eventFilter``
        self._era: Optional[int] = None  # of the project the links of ``map.added`` were written to: ``_forgotten``
        self.keeps_map = 0  # a command of the map is under way (``_from_map``)
        self.splitting = 0  # a split asked from the map, from its question to its answer (``split``)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.area = QScrollArea(self)
        self.area.setObjectName("scrollArea_relations")
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.map = RelationsMap()
        self.area.setWidget(self.map)
        column.addWidget(self.area, 1)
        foot = QVBoxLayout()
        foot.setContentsMargins(16, 8, 16, 16)
        self.told = QFrame(self)
        self.told.setObjectName("frame_relations_told")
        self.told.setProperty("fm_relations", "told")
        words = QVBoxLayout(self.told)
        words.setContentsMargins(16, 10, 16, 10)
        words.setSpacing(4)
        # Cut when it lacks room: a long name of a widget does not make the window wider
        self.title = _Cut("", "label_relations_told_title", self.told)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.words = QLabel(self.told)
        self.words.setObjectName("label_relations_told")
        self.words.setWordWrap(True)
        self.words.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        words.addWidget(self.title)
        words.addWidget(self.words)
        foot.addWidget(self.told)
        column.addLayout(foot)
        self.map.focus_changed.connect(self._say)
        # Once the click is over: the map drawn again replaces the key that was clicked
        self.map.confirm_asked.connect(self._confirm, Qt.ConnectionType.QueuedConnection)
        self.map.take_back_asked.connect(self._take_back, Qt.ConnectionType.QueuedConnection)
        # Once the double click is over: the session it opens, the map drawn again
        self.map.edit_asked.connect(self.edit, Qt.ConnectionType.QueuedConnection)
        self.map.menu_asked.connect(self._popup)
        self.map.panel_menu_asked.connect(self._panel_popup)
        # Once the click is over: the map drawn again replaces the « + » that was clicked
        self.map.field_add_asked.connect(self._field_asked, Qt.ConnectionType.QueuedConnection)
        # Read again once what it draws changed (``changed``), not at each turn of a timer
        self._soon = QTimer(self)
        self._soon.setSingleShot(True)
        self._soon.setInterval(READ_AFTER_MS)
        self._soon.timeout.connect(self.refresh)
        self._later = QTimer(self)  # a change of the features or the fields of a layer drawn: ``data_changed``
        self._later.setSingleShot(True)
        self._later.setInterval(READ_DATA_AFTER_MS)
        self._later.timeout.connect(self.refresh)
        self._retry = QTimer(self)  # the links guessed that failed are read again: ``ready_duos.next_retry``
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self.refresh)
        self._broken = False  # it could not be drawn: not read again until it shows again
        self._behind = False  # something changed while a drag was under way: read once it is over
        self._project: Any = None  # whose layers and relations it follows (``watch``)
        self.watched: Optional[Callable[[], Any]] = None  # that project, followed once the map shows
        self._layers: Dict[str, Any] = {}  # layer id -> the layer whose signals it follows
        self.restyle()
        self._say()

    def restyle(self) -> None:
        """The boxes, the rows and the layers in the colours of the dock, light or dark."""
        colours = _colours(self)
        if colours == self._styled:
            return
        self._styled = self.map.colours = colours
        # The frames and the labels of the dock have a padding (resources/styles/default.qss): none here, where
        # each thing stands where the map says.
        self.setStyleSheet("""
            QWidget#widget_relations_page {{ background: {fm_bg}; }}
            QWidget#widget_relations_page QFrame, QWidget#widget_relations_page QLabel {{ padding: 0px;
                margin: 0px; }}
            QScrollArea#scrollArea_relations {{ background: transparent; border: none; }}
            QFrame[fm_relations="layer"] {{ background: {fm_field}; border: 1px solid {fm_field_hover};
                border-radius: 6px; }}
            QFrame[fm_relations="layer"][fm_touched="true"] {{ border: 2px solid {fm_accent}; }}
            QFrame[fm_relations="layer"] QLabel {{ background: transparent; border: none; color: {fm_text}; }}
            QFrame#frame_relations_field {{ background: transparent; border: none;
                border-top: 1px solid {fm_group_border}; border-radius: 0px; }}
            QFrame[fm_relations="layer"] QLabel#label_relations_layer_name {{ font-weight: 600; }}
            QFrame[fm_relations="layer"] QLabel#label_relations_layer_figure,
            QFrame[fm_relations="layer"] QLabel#label_relations_field_said {{ color: {fm_text_muted}; }}
            QLabel[fm_relations="band"] {{ background: transparent; border: none; color: {fm_text};
                font-weight: 600; }}
            QLabel[fm_relations="band"]:focus {{ color: {fm_accent}; }}
            QLabel[fm_relations="key"] {{ background: {fm_field}; color: {fm_text};
                border: 1px solid {fm_field_hover}; border-radius: 12px; }}
            QPushButton[fm_relations="guess"], QPushButton[fm_relations="added"] {{ background: {fm_field};
                color: {fm_text}; border: 1px dashed {fm_text_muted}; border-radius: 12px; padding: 0px;
                min-height: 0px; }}
            QPushButton[fm_relations="added"] {{ border: 1px solid {fm_field_hover}; }}
            QPushButton[fm_relations="guess"]:hover, QPushButton[fm_relations="added"]:hover {{
                border-color: {fm_accent}; }}
            QPushButton[fm_relations="guess"]:focus {{ border: 2px dashed {fm_accent}; }}
            QPushButton[fm_relations="added"]:focus {{ border: 2px solid {fm_accent}; }}
            QPushButton[fm_relations="chooses"], QPushButton[fm_relations="shows"] {{ background: {fm_field};
                border: 1px solid {fm_field_border}; border-radius: 5px; padding: 0px; min-height: 0px; }}
            QPushButton[fm_relations="chooses"]:hover, QPushButton[fm_relations="shows"]:hover {{
                border: 1px solid {fm_field_hover}; }}
            QPushButton[fm_relations="chooses"]:checked, QPushButton[fm_relations="shows"]:checked {{
                background: {fm_active}; border: 1px solid {fm_accent}; }}
            QPushButton[fm_relations="chooses"]:focus, QPushButton[fm_relations="shows"]:focus {{
                border: 2px solid {fm_accent}; }}
            QLabel#label_relations_widget_name {{ background: transparent; border: none; color: {fm_text};
                font-weight: 600; }}
            QLabel#label_relations_widget_what {{ background: transparent; border: none; color: {fm_text_muted}; }}
            QToolButton#toolButton_relations_widget_more, QToolButton#toolButton_relations_panel_more {{
                background: transparent; border: none; color: {fm_text}; padding: 0px 2px; }}
            QToolButton#toolButton_relations_widget_more:hover, QToolButton#toolButton_relations_panel_more:hover {{
                background: {fm_field_hover}; border-radius: 4px; }}
            QToolButton#toolButton_relations_field_add {{ background: transparent; border: none;
                color: {fm_text_muted}; padding: 0px 2px; }}
            QToolButton#toolButton_relations_field_add:hover, QToolButton#toolButton_relations_field_add:focus {{
                background: {fm_field_hover}; border-radius: 4px; color: {fm_text}; }}
            QFrame[fm_relations="told"] {{ background: {fm_strip_vector_bg};
                border: 1px solid {fm_strip_vector_border}; border-radius: 6px; }}
            QLabel#label_relations_told_title {{ background: transparent; border: none; color: {fm_text};
                font-weight: 600; }}
            QLabel#label_relations_told {{ background: transparent; border: none; color: {fm_text}; }}
        """.format(**colours))
        self.map.update()

    def refresh(self) -> None:
        """Read the panels and the layers again, and draw them when they changed."""
        if self.source is None:
            return
        if self.map.dragging:  # what is dragged stays under the pointer: read once it is dropped
            self._behind = True
            return
        if self._project is None and self.watched is not None and self.isVisible():
            project = self.watched()  # the panels of the dock came after the map first showed
            if project is not None:
                self.watch(project)
        self._forgotten()
        try:
            found = self.source()
        except (AttributeError, KeyError, RuntimeError, TypeError, ValueError):
            logger.debug("The map of the relations was not read", exc_info=True)
            return
        if found is None:
            return
        self._soon.stop()
        self._later.stop()
        try:
            self.map.show_map(*found)
        except Exception:  # noqa: BLE001 - said once: not at each change of what it draws
            logger.exception("The map of the relations was not drawn")
            self._broken = True  # until the tab shows again
            return
        self._retry_later()

    def _retry_later(self) -> None:
        """Read again when the links guessed that failed are to be read again: no signal says it. Never sooner than
        ``RETRY`` seconds after this reading: one that left them waiting would be followed by another at once."""
        from ...adapters.modules import ready_duos
        due = ready_duos.next_retry()
        if due is None:
            self._retry.stop()
        elif self.isVisible():
            self._retry.start(int(max(due, ready_duos.RETRY) * 1000) + 100)

    def changed(self, *_args: Any) -> None:
        """What it draws changed (the panels, the layers, their names, the relations): read again once,
        ``READ_AFTER_MS`` after the last change. Hidden it reads nothing: it reads as it shows."""
        if self.isVisible() and not self._broken:
            self._soon.start()

    def data_changed(self, layer: str) -> None:
        """The features, the filter or the fields of ``layer`` changed: read again once, ``READ_DATA_AFTER_MS`` after the
        last such change, when the map draws it; nothing else for a layer it does not draw."""
        if layer in self.map.cards and self.isVisible() and not self._broken and not self._soon.isActive():
            self._later.start()

    def watch(self, project: Any) -> None:
        """Read again (``changed``) when the layers of ``project`` come or go, its relations change, and a vector layer
        changes its name, its fields or its features (``LAYER_SIGNALS``). The panels say themselves that they changed
        (ui/layout/panels_window.py ``follow_panels``)."""
        if project is self._project:
            return
        self._project = project
        self._layers = {}
        for name in ("layersAdded", "layersRemoved"):
            signal = getattr(project, name, None)
            if signal is not None:
                signal.connect(self.changed)
        added = getattr(project, "layersAdded", None)
        if added is not None:
            added.connect(self._follow_layers)
        removed = getattr(project, "layersRemoved", None)
        if removed is not None:
            removed.connect(self._forget_layers)
        manager = project.relationManager() if callable(getattr(project, "relationManager", None)) else None
        for name in ("changed", "relationsLoaded"):
            signal = getattr(manager, name, None)
            if signal is not None:
                signal.connect(self.changed)
        layers = getattr(project, "mapLayers", None)
        if callable(layers):
            self._follow_layers(list(layers().values()))

    def _follow_layers(self, layers: Any) -> None:
        """Those of ``layers`` not followed yet: their name read the map again (a raster, a point cloud are drawn too);
        the ``LAYER_SIGNALS`` of a vector layer read it again when the map draws it. Qt takes the connections away with
        a layer deleted."""
        for layer in layers or ():
            try:
                key = layer.id()
                if self._layers.get(key) is layer:
                    continue
                for name in NAME_SIGNALS:
                    signal = getattr(layer, name, None)
                    if signal is not None:
                        signal.connect(self.changed)
                for name in LAYER_SIGNALS:
                    signal = getattr(layer, name, None)
                    if signal is not None:
                        signal.connect(self._layer_data)  # a method of the page: gone with it, unlike a lambda
            except (AttributeError, RuntimeError, TypeError):  # deleted meanwhile; not a layer
                continue
            self._layers[key] = layer

    def _layer_data(self, *_args: Any) -> None:
        layer = self.sender()
        try:
            key = layer.id() if layer is not None else None
        except (AttributeError, RuntimeError):
            return
        if key is not None:
            self.data_changed(key)

    def _forget_layers(self, keys: Any) -> None:
        for key in keys or ():
            self._layers.pop(key, None)

    def _say(self, title: str = "", words: str = "") -> None:
        """What the map shows; ``title`` and ``words`` in its place when given, until the next click. ``words`` without
        a title: under the title of the map."""
        if not title:
            title, own = told(self.map.drawn, self.map.focus(), self.map.names)
            words = words or own
        self.title.setText(title)
        self.title.setToolTip(title)
        self.words.setText(words)

    def _forgotten(self) -> None:
        """Another project since the links of ``map.added`` were written (``ready_duos.era``): none of them is taken
        back from it, though it may bear the same relations."""
        from ...adapters.modules import ready_duos
        era = ready_duos.era()
        if era != self._era:
            self._era = era
            self.map.added.clear()

    def _confirm(self, link: Any) -> None:
        """A guessed link clicked: a relation of the open project (that of the panels), drawn at once as the others,
        once its values, read again, still tell it."""
        from ...adapters.modules import ready_duos
        self._forgotten()
        try:
            held = ready_duos.still_holds(link)
            made = ready_duos.add_links([link]) if held else []
        except Exception as error:  # noqa: BLE001 - a slot of Qt: nothing goes up to the error box of QGIS
            self._failed(_tr("This link was not added"), error)
            return
        if made and self.window().isVisible():  # its window closed meanwhile: the relation is the project's
            self.map.added[link] = made
        names = dict(self.map.names)
        self.refresh()
        if not made:  # said once the map is drawn again: without the guess its values no longer tell
            why = _tr("The values of its two layers no longer tell it.") if not held else _holds(link, names)
            self._say(_tr("This link was not added"), why)

    def _take_back(self, link: Any) -> None:
        """The key of a link added from here clicked: the relation goes, the link is only guessed again. One the user
        changed or wrote again meanwhile stays: its key is that of a link of the project."""
        from ...adapters.modules import ready_duos
        self._forgotten()
        made = self.map.added.pop(link, None)
        if made is None:  # the key of a window closed, of another project: that of a link of the project now
            self.refresh()
            return
        try:
            if ready_duos.still_added(link, made):
                ready_duos.drop_links(made)
        except Exception as error:  # noqa: BLE001 - a slot of Qt
            self.map.added[link] = made
            self._failed(_tr("This link was not taken back"), error)
            return
        self.refresh()

    def _failed(self, title: str, error: Exception) -> None:
        from ...core.modules.model import ModuleError
        if not isinstance(error, ModuleError):  # what the project refused says itself
            logger.warning("The map of the relations: %s", title, exc_info=error)
        self._say(title, str(error))

    # --- its widgets edited (lot 6, Relations, palier A) -------------------------------------------------------

    def edit_with(self, window: Any) -> None:
        """Its widgets edited by the panels of ``window`` (ui/layout/panels_window.py): the "⋯" of each one and a right
        click on it offer « Edit widget », « Move to ▸ » and « Remove widget »; a double click edits it. Its panels too,
        by their "⋯" and a right click on their names (``panel_menu``), and a field of a layer takes a widget by its
        « + » (``add_on_field``). Before the map is drawn: its rows are made with their "⋯"."""
        self.panels = window
        self.map.editable = True
        self.map.addable = lambda layer, field: self._field_layer(layer, field) is not None
        # Palier B: a widget, a field, dragged to a panel or to a free place of the map; the other fields of a layer
        self.map.others = self._others_of
        self.map.can_drop = self.can_drop
        self.map.drops_free = self.drops_free
        self.map.dropped.connect(self.drop, Qt.ConnectionType.QueuedConnection)  # once the drag is over
        # After what was dropped (``dropped``, queued too): what changed meanwhile is read once it is made
        self.map.drag_ended.connect(self._drag_over, Qt.ConnectionType.QueuedConnection)
        self.map.setAcceptDrops(True)
        # Undo, Redo and Discard of the session in the banner: the map drawn again at once, not at the next turn of
        # its timer (after the board, connected first, put the widgets back)
        for button in getattr(window, "edit_actions", {}).values():
            button.clicked.connect(lambda _checked=False: self.refresh() if self.isVisible() else None)

    def _reached(self, panel: str) -> Tuple[Any, Any, Any]:
        """(the panels of the project, the panel ``panel``, the layout editor) of the dock of the panels window; the
        panel None without them."""
        dock = getattr(self.panels, "dock", None)
        controller = getattr(dock, "_fm_modules", None)
        tab = controller.tab(panel) if controller is not None else None
        return controller, tab, getattr(dock, "_fm_layout_editor", None)

    def in_window(self, panel: str, row: str) -> bool:
        """Whether the widget ``row`` of ``panel`` is edited in the session of the page of the panels window (« Edit the
        page »): its panel is in the window, and shows it there. Else in the session of the panel that shows it, in the
        dock."""
        controller, tab, _editor = self._reached(panel)
        if tab is None:
            return False
        from ...core.modules.model import section_key
        members = set(self.panels.members)
        return section_key(panel) in members and controller._widget_host(panel, row) in members

    def _page_session(self) -> bool:
        """The session of the page of the panels window open, the map staying in view (``Board.set_editing``): its
        steps, Discard and « Done » in the banner. False when it cannot open: the editor said why."""
        board = self.panels.board
        board.set_editing(True)
        return bool(board.editing)

    def _still(self, key: Tuple[str, str]) -> bool:
        """Whether the widget ``key`` (its panel, its id) is still that panel's: a menu stays open, a double click
        waits, while the project changes or a panel takes the widget. A command on one gone opens no session."""
        controller, tab, _editor = self._reached(key[0])
        if tab is None:
            return False
        from ...core.modules.model import ModuleError, find_row
        try:
            return find_row(controller.modules(), key[1])[0]["id"] == key[0]
        except ModuleError:
            return False

    def _dock_shown(self) -> None:
        """The dock in view before a session of one of its panels opens from the map: its bar, Undo and Discard are
        there, and a session hidden would keep Filter and Export frozen out of sight."""
        dock = getattr(self.panels, "dock", None)
        if dock is not None and hasattr(dock, "isVisible") and not dock.isVisible():
            dock.show()
            dock.raise_()

    def _title_of(self, key: Tuple[str, str]) -> str:
        node = self.map.drawn.node(*key)
        return (node.title or kind_word(node.kind)) if node is not None else ""

    def _say_in_dock(self, title: str, more: str = "") -> None:
        """A widget of a panel of the dock edited from the map: its session is in the dock, and so are its steps;
        ``more`` after them. A panel in a duo with one of the panels window: the session of the duo, whose bar is on
        the dashboard (``LayoutEditor._primary``), the map left in view."""
        if not title or not self.isVisible():
            return
        editor = getattr(getattr(self.panels, "dock", None), "_fm_layout_editor", None)
        members = getattr(self.panels, "members", ())
        if editor is not None and any(key in members for key in editor.edited_duo()):
            words = _tr("Its panel is edited with the other one of its duo: Done, Undo and Discard are on the dashboard.")
        else:
            words = _tr("Its panel is edited in the dock: Done, Undo and Discard are there.")
        self._say(title, words + " " + more if more else words)

    def _refused(self, key: Tuple[str, str], error: Exception) -> None:
        """A command on the widget ``key`` that the panels refused (the widget went meanwhile): the map read again, and
        why under it."""
        title = self._title_of(key)
        self.refresh()
        if title:
            self._failed(title, error)

    def destinations(self, panel: str, row: str) -> List[Tuple[str, str, bool]]:
        """``[(panel, its title, whether it takes the widget now)]`` for « Move to ▸ » of the widget ``row`` of ``panel``:
        the other panels of the window for one of them, all edited by the session of its page (Undo and Discard put
        both back); every other panel of the project for one of the dock."""
        controller, tab, _editor = self._reached(panel)
        if tab is None:
            return []
        from ...core.modules.model import section_key
        inside, members = self.in_window(panel, row), set(self.panels.members)
        found = []
        for module in controller.modules():
            target = module["id"]
            if target == panel or (inside and section_key(target) not in members):
                continue
            goal = controller.tab(target)
            found.append((target, str(module.get("title") or target),
                          goal is not None and controller.can_move_row(tab, goal, row)))
        return found

    def _in_era(self, command: Callable[[], None]) -> Callable[..., None]:
        """``command`` run only in the project the menu was made in: one left open while another project is read
        does nothing there, whose panels may bear the same ids; the map is read again instead."""
        controller = self._controller()
        era = getattr(controller, "_generation", None)

        def run(*_args: Any) -> None:
            now = self._controller()
            if now is controller and getattr(now, "_generation", None) == era:
                command()
            else:
                self.refresh()
        return run

    def widget_menu(self, panel: str, row: str) -> Optional[QMenu]:
        """The menu of the widget ``row`` of ``panel``: « Edit widget », « Move to ▸ » the panels it can go to, « Remove
        widget » (``edit``, ``move``, ``remove``). None when the map edits nothing."""
        _controller, tab, _editor = self._reached(panel)
        if tab is None:
            return None
        key = (panel, row)
        menu = QMenu(self)
        menu.setObjectName("menu_relations_widget")
        edit = menu.addAction(QCoreApplication.translate("Modules", "Edit widget"))
        edit.setObjectName("action_relations_widget_edit")
        edit.triggered.connect(self._in_era(lambda: self.edit(key)))
        moves = menu.addMenu(QCoreApplication.translate("LayoutEditor", "Move to"))
        moves.setObjectName("menu_relations_widget_move")
        for target, title, able in self.destinations(panel, row):
            action = moves.addAction(title.replace("&", "&&"))
            action.setObjectName("action_relations_widget_move_" + target)
            action.setEnabled(able)
            action.triggered.connect(self._in_era(lambda to=target: self.move(key, to)))
        moves.setEnabled(any(action.isEnabled() for action in moves.actions()))
        remove = menu.addAction(QCoreApplication.translate("Modules", "Remove widget"))
        remove.setObjectName("action_relations_widget_remove")
        remove.triggered.connect(self._in_era(lambda: self.remove(key)))
        return menu

    def _popup(self, key: Tuple[str, str], place: Any) -> None:
        menu = self.widget_menu(*key)
        if menu is None:
            return
        menu.aboutToHide.connect(menu.deleteLater)
        from ..widgets.bubble_menu import CURSOR, bubble
        bubble(menu, CURSOR)
        menu.popup(place)

    @_from_map
    def edit(self, key: Tuple[str, str]) -> None:
        """« Edit widget » of ``key`` (its panel, its id), the widget in view on the map: in the drawer at the right of
        the map for a widget of the panels window, in the session of its page; in its row of the dock for another one,
        in the session of its panel there (ModulesController.edit_widget), which the words under the map say."""
        panel, row = key
        controller, tab, _editor = self._reached(panel)
        if tab is None:
            return
        if not self._still(key):
            self.refresh()
            return
        node = self.map.focus()
        if (node is None or (node.panel, node.row) != key) and self.map.drawn.node(*key) is not None:
            self.map.click(key)
        try:
            if self.in_window(panel, row):
                if self._page_session():
                    controller.edit_widget(panel, row)
            else:
                self._dock_shown()
                if controller.edit_widget(panel, row) is not None:
                    self._say_in_dock(self._title_of(key))
        except ValueError as error:  # a ModuleError, a WidgetError: the widget went meanwhile
            self._refused(key, error)

    def move(self, key: Tuple[str, str], target: str) -> None:
        """« Move to ▸ », or dropped on another panel: the widget ``key`` given to the panel ``target``, after its widgets
        (ModulesController.move_row: that panel's from now on, under a new id; its tile goes with it). For a widget of the panels window, a step of the session of its
        page, which edits both panels. For one of the dock, out of any session: one that edits either panel ends first,
        as by « Done », or its Undo would put the widget back in one panel and leave it in the other."""
        panel, row = key
        controller, tab, editor = self._reached(panel)
        goal = controller.tab(target) if controller is not None else None
        if tab is None or goal is None:
            return
        node = self.map.focus()
        followed = node is not None and (node.panel, node.row) == key  # the widget in view: still in view, moved
        from ...core.modules.model import section_key
        inside = self.in_window(panel, row)
        if inside and section_key(target) not in self.panels.members:
            return  # the session of the page would put back one of the two panels: not offered (``destinations``)
        if not self._still(key) or not controller.can_move_row(tab, goal, row):
            self.refresh()  # a menu open while the panels changed: the map says what is now
            return
        try:
            if inside:
                if not self._page_session():
                    return
                # Under its new id what was typed in its form would be lost: kept first, or the widget stays
                if not self._settings_kept(controller, key):
                    return
            elif editor is not None and editor.editing and any(editor.is_editing(host) for host in (
                    controller._widget_host(panel, row), section_key(panel), section_key(target))):
                editor.finish(say=True)
            rows = next((module["rows"] for module in controller.modules() if module["id"] == target), [])
            had = {item["id"] for item in rows}
            title, said = self._title_of(key), self._status_of(target)
            controller.move_row(controller._generation, tab, goal, row, len(rows))
        except ValueError as error:
            self._refused(key, error)
            return
        if self._answered(target, said, title):  # refused at the last moment: said in that panel (move_row), and here
            return
        # The widget moved, under its new id: still the one in view when it was; the whole map, or another widget in
        # view, stays as it was (review of lot 6)
        made = [item["id"] for module in controller.modules() if module["id"] == target for item in module["rows"]
                if item["id"] not in had]
        now = self.map.focus()
        if (followed and len(made) == 1 and self.map.drawn.node(target, made[0]) is not None
                and (now is None or (now.panel, now.row) != (target, made[0]))):
            self.map.click((target, made[0]))

    def _settings_kept(self, controller: Any, key: Tuple[str, str]) -> bool:
        """What was typed in the form of the widget ``key`` saved before « Move to » gives it a new id, as a move between
        the two halves of a duo does (LayoutEditor._give_to_mate); False, and said under the map, when it cannot be:
        incomplete, or refused by the project (its Retry finds it under its id only)."""
        inline = controller._inline
        ready = inline.flush()  # what is valid kept; the incomplete stays typed in its form
        title = self._title_of(key)
        if any(pending[1] == key[1] for pending in inline._pending):
            self._say(title, QCoreApplication.translate(
                "LayoutEditor", "The settings of this widget could not be saved in this project: it stays in its panel."))
            return False
        form = inline.form(key[1])
        if form is not None and form._dirty:
            self._say(title, QCoreApplication.translate(
                "LayoutEditor", "Complete or put back the settings of this widget first: it stays in its panel."))
            return False
        if not ready:
            inline.say_unsaved()  # those of another widget, as any move says them
        return True

    @_from_map
    def remove(self, key: Tuple[str, str]) -> None:
        """« Remove widget »: for a widget of the panels window, a step of the session of its page; for one of the dock,
        a step of the session of its panel there (opened as by its pencil), which the words under the map say: its
        Undo and Discard are there."""
        panel, row = key
        controller, tab, editor = self._reached(panel)
        if tab is None:
            return
        if not self._still(key):
            self.refresh()
            return
        title, inside = self._title_of(key), self.in_window(panel, row)
        try:
            if inside:
                if not self._page_session():
                    return
            else:
                host = controller._widget_host(panel, row)
                self._dock_shown()
                if editor is not None and not editor.is_editing(host) and not editor.begin_panel(host):
                    return
            controller.widget_command(controller._generation, tab, "remove", row)
        except ValueError as error:
            self._refused(key, error)
            return
        self.refresh()
        if not inside and not self._still(key):  # removed: refused, its panel said why in the dock
            self._say_in_dock(title)

    # --- its panels, and a widget on a field (lot 6, Relations, palier A) ---------------------------------------------

    def _panel_title(self, panel: str) -> str:
        return next((band.title for band in self.map.drawn.bands() if band.panel == panel), "")

    def panel_menu(self, panel: str) -> Optional[QMenu]:
        """The menu of the panel ``panel``, on its name on the map: « Rename… », « Duo with ▸ » the panels it can open
        with (``ModulesController.fill_mates``: greyed while it cannot), « Split into panels… » when a split is proposed
        for it, « Add widget » (``rename``, ``split``, ``add_widget``); the words of the menu of its chip and of the bar
        of its session. None when the map edits nothing."""
        controller, tab, _editor = self._reached(panel)
        if tab is None:
            return None
        from ..controllers.modules_controller import menu_label
        menu = QMenu(self)
        menu.setObjectName("menu_relations_panel")
        rename = menu.addAction(menu_label("rename"))
        rename.setObjectName("action_relations_panel_rename")
        rename.triggered.connect(self._in_era(lambda: self.rename(panel)))
        mates = menu.addMenu(QCoreApplication.translate("Modules", "Duo with"))
        mates.setObjectName("menu_relations_panel_mates")
        controller.fill_mates(mates, panel)
        # Once its entry has done what it does: the map drawn again, with the duo it made or undid; a refusal, said in
        # the panel, said under the map too
        said = self._status_of(panel)
        mates.triggered.connect(lambda _action: QTimer.singleShot(0, lambda: self._answered(panel, said)))
        mates.setEnabled(any(action.isEnabled() for action in mates.actions() if not action.isSeparator()))
        if controller.split_proposal(panel) is not None:  # a panel of many widgets
            split = menu.addAction(menu_label("split"))
            split.setObjectName("action_relations_panel_split")
            split.triggered.connect(self._in_era(lambda: self.split(panel)))
        add = menu.addAction(QCoreApplication.translate("Modules", "Add widget"))
        add.setObjectName("action_relations_panel_add_widget")
        add.triggered.connect(self._in_era(lambda: self.add_widget(panel)))
        return menu

    def _panel_popup(self, panel: str, place: Any) -> None:
        menu = self.panel_menu(panel)
        if menu is None:
            return
        menu.aboutToHide.connect(menu.deleteLater)
        from ..widgets.bubble_menu import CURSOR, bubble
        bubble(menu, CURSOR)
        menu.popup(place)

    def _asked(self, panel: str, command: str, then: Optional[Callable[[], None]] = None,
               gone: Optional[Callable[[], None]] = None) -> bool:
        """``command`` of the menu of the panel ``panel`` (« rename », « split »), as its chip runs it
        (ModulesController.menu_command): its question under the pointer, the name to type or the split to confirm;
        the map read again once it is answered, or put away, then ``then``; ``gone`` when the question is destroyed
        (closed or not). False when no question was asked (neither is called)."""
        controller, tab, _editor = self._reached(panel)
        if tab is None:
            return False
        before, said = list(controller._menus), self._status_of(panel)
        controller.menu_command(panel, command)

        def answered() -> None:
            try:
                self._answered(panel, said)
            finally:
                if then is not None:
                    then()
        asked = False
        for menu in controller._menus:
            if menu not in before:  # closed after what it asked is done: the map read again at the next turn of events
                menu.aboutToHide.connect(lambda: QTimer.singleShot(0, answered))
                if gone is not None:
                    menu.destroyed.connect(lambda *_args: gone())
                asked = True
        return asked

    def _status_of(self, panel: str) -> Tuple[str, bool, int]:
        """What the panel ``panel`` says under its rows, whether it is an error, and how many errors it has said
        (ModuleTab.status, errors_said): the same refusal said again is a new one."""
        _controller, tab, _editor = self._reached(panel)
        try:
            if tab is None:
                return "", False, 0
            text, error = tab.status()
            count = tab.errors_said() if hasattr(tab, "errors_said") else 0
            return str(text), bool(error), int(count)
        except (AttributeError, RuntimeError, TypeError, ValueError):  # gone meanwhile
            return "", False, 0

    def _answered(self, panel: str, said: Tuple[str, bool, int], title: str = "") -> bool:
        """A command about ``panel`` done, or put away: the map read again; what the panel refused (a duo it cannot
        make, a widget it cannot take) since ``said``, said under the map too, where the user looks, after ``title``
        (that of the panel by default). True when it was. At the next turn of events, the page may have gone."""
        try:
            before = title or self._panel_title(panel)
            self.refresh()
            text, error, count = self._status_of(panel)
            if error and text and (count > said[2] or (text, error) != tuple(said[:2])):
                self._say(title or self._panel_title(panel) or before, text)
                return True
        except RuntimeError:  # the page went with its window meanwhile
            pass
        return False

    def rename(self, panel: str) -> None:
        """« Rename… »: the name of the panel ``panel`` typed in the little form of the menu of its chip, under the
        pointer; out of any session, as from that menu."""
        self._asked(panel, "rename")

    def split(self, panel: str) -> None:
        """« Split into panels… »: the split proposed for the panel ``panel``, asked first, as from the menu of its
        chip; made in a session of every panel of the dock (ModulesController.split), which is shown once the split is
        made when it is hidden: its bar, Undo and Discard are there. Refused or put away, the dock stays as it is. For a
        panel of the panels window, the map stays in view as the split is made (``PanelsWindow.show_session``), from the
        question to its answer or its end (``splitting``)."""
        held = [True]
        self.splitting += 1

        def let_go() -> None:
            if held:
                held.clear()
                self.splitting -= 1

        def shown() -> None:
            let_go()
            _controller, _tab, editor = self._reached(panel)
            if editor is not None and editor.editing and editor.editing_host is None:  # the session of every panel
                self._dock_shown()
        try:
            asked = self._asked(panel, "split", shown, let_go)
        except Exception:
            let_go()
            raise
        if not asked:
            let_go()

    @_from_map
    def add_widget(self, panel: str) -> None:
        """« Add widget » of the panel ``panel``: the form of a new widget in the drawer at the right of the map for a
        panel of the panels window, in the session of its page, as the « + » of the head of a panel; in a new row of the
        panel in the dock for another one, in the session of that panel there, which the words under the map say."""
        controller, tab, _editor = self._reached(panel)
        if tab is None:
            return
        try:
            if self.in_window(panel, ""):
                if self._page_session():
                    controller.edit_widget(panel)
            else:
                self._dock_shown()
                if controller.edit_widget(panel) is not None:
                    self._say_in_dock(self._panel_title(panel))
        except ValueError as error:  # a ModuleError: the panel went meanwhile
            title = self._panel_title(panel)
            self.refresh()
            self._say(title, str(error))

    def _field_layer(self, layer: str, field: str) -> Any:
        """The layer ``layer`` of the project when it has the field ``field``, by its exact name, as the kind it suits
        and the panels that take it read it (``proposed_kind``, ``_takes``); None for none: not a vector layer (the band
        of a raster), an expression a widget reads, a layer gone, and a web service, whose values a widget made would
        read from the server (``rows.create_row`` refuses it)."""
        found = self._vector_layer(layer)
        try:
            return found if found is not None and any(item.name() == field for item in found.fields()) else None
        except (AttributeError, RuntimeError, TypeError):  # a layer deleted meanwhile
            return None

    def _vector_layer(self, layer: str) -> Any:
        """The layer ``layer`` of the project, when a widget can read its fields: one with fields, not a web service."""
        controller = getattr(getattr(self.panels, "dock", None), "_fm_modules", None)
        try:
            found = controller._project.mapLayer(layer) if controller is not None else None
            if not callable(getattr(found, "fields", None)):
                return None
            from ...adapters.qgis.source_capability_probe import capability_for_layer
            capability = capability_for_layer(found)
            return None if capability is not None and capability.is_remote_service else found
        except (AttributeError, RuntimeError, TypeError):  # a layer deleted meanwhile
            return None

    def _others_of(self, layer: str, card: Any) -> Tuple[str, ...]:
        """The fields of ``layer`` that take a widget and that its card does not draw, for its fold: not its key when
        it is a number, nor a blob, bytes, a geometry, a map, a list or a JSON document, which no widget reads."""
        found = self._vector_layer(layer)
        if found is None:
            return ()
        drawn = {field.name for field in card.fields}
        try:
            fields = found.fields()
            # Its key when it is a number (``fid``, a serial): a code that means something (INSEE) stays
            keys = {fields.at(index).name() for index in (found.primaryKeyAttributes() or ())
                    if 0 <= index < len(fields) and getattr(fields.at(index), "isNumeric", lambda: True)()} \
                if callable(getattr(found, "primaryKeyAttributes", None)) else set()

            def read(field: Any) -> bool:
                kind = field.type()
                return int(getattr(kind, "value", kind)) not in NOT_A_FIELD_TYPE and not any(
                    word in str(field.typeName()).lower() for word in NOT_A_FIELD)
            return tuple(field.name() for field in fields
                         if field.name() not in drawn and field.name() not in keys and read(field))
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return ()

    def _kind_on(self, layer: str, field: str) -> Optional[str]:
        """The kind of widget the field ``field`` of the layer ``layer`` suits (``rows.proposed_kind``); None for no
        such field (``_field_layer``)."""
        found = self._field_layer(layer, field)
        if found is None:
            return None
        from ...adapters.modules.rows import proposed_kind
        try:
            return proposed_kind(found, field)
        except (AttributeError, RuntimeError, TypeError):
            return None

    @staticmethod
    def _takes(controller: Any, module: Dict[str, Any], layer: str, field: str, kind: str) -> bool:
        """Whether the panel ``module`` takes a widget of ``kind`` on ``field`` of ``layer``, as the project would
        (``rows.create_row``, ``model.with_row``): the project is read and written, the panel is not full and does not
        filter that field already. Asked before a session opens: one opened for a widget refused would stay open."""
        from ...adapters.modules import store
        from ...core.modules import kinds, model
        rows = module.get("rows") or ()
        if getattr(controller, "_loading", False) or getattr(controller, "_closed", False):
            return False

        def filters(row: Dict[str, Any]) -> bool:
            found = kinds.get(row.get("kind"))
            return found is not None and found.role == kinds.FIELD
        return store.writable() and len(model.widget_rows(rows)) < model.MAX_ROWS and not (
            filters(dict(kind=kind)) and any(filters(row) and (row.get("layer_id"), row.get("field")) == (layer, field)
                                             for row in rows))

    def field_menu(self, layer: str, field: str) -> Optional[QMenu]:
        """The panels a widget on ``field`` of ``layer`` can go to, for its « + » when no widget in view says which: a
        panel that cannot take it (full, or that filters that field already) is greyed. None when the map edits
        nothing, or the layer no longer has that field."""
        controller = getattr(getattr(self.panels, "dock", None), "_fm_modules", None)
        kind = self._kind_on(layer, field) if controller is not None else None
        if kind is None:
            return None
        menu = QMenu(self)
        menu.setObjectName("menu_relations_field_add")
        for module in controller.modules():
            target = module["id"]
            action = menu.addAction(str(module.get("title") or target).replace("&", "&&"))
            action.setObjectName("action_relations_field_add_" + target)
            action.setEnabled(controller.tab(target) is not None and self._takes(controller, module, layer, field, kind))
            action.triggered.connect(self._in_era(lambda to=target: self.add_on_field(layer, field, to)))
        return menu

    def _field_asked(self, key: Tuple[str, str], place: Any) -> None:
        """The « + » of a field: a widget on it in the panel of the widget in view, when that panel takes it; else the
        menu of the panels, to choose one (``field_menu``)."""
        layer, field = key
        node = self.map.focus()
        controller = getattr(getattr(self.panels, "dock", None), "_fm_modules", None)
        if node is not None and controller is not None and controller.tab(node.panel) is not None:
            module = next((item for item in controller.modules() if item["id"] == node.panel), None)
            kind = self._kind_on(layer, field)
            if module is not None and kind is not None and self._takes(controller, module, layer, field, kind):
                self.add_on_field(layer, field, node.panel)
                return
        menu = self.field_menu(layer, field)
        if menu is None:
            self.refresh()  # the layer lost the field meanwhile: the map says what is now
            return
        menu.aboutToHide.connect(menu.deleteLater)
        from ..widgets.bubble_menu import CURSOR, bubble
        bubble(menu, CURSOR)
        menu.popup(place)

    @_from_map
    def add_on_field(self, layer: str, field: str, panel: str) -> None:
        """A widget on the field ``field`` of the layer ``layer`` in the panel ``panel``, of the kind its field suits (a
        range for a number, a period for days, a list of values otherwise: ``rows.proposed_kind``, as the form of a
        widget proposes it), then in view on the map. For a panel of the panels window, a step of the session of its
        page; for one of the dock, a step of the session of that panel there (opened as by its pencil), which the words
        under the map say: its Undo and Discard are there. A widget the project refuses (a web service) is said under
        the map."""
        controller, tab, editor = self._reached(panel)
        if tab is None:
            return
        kind = self._kind_on(layer, field)
        module = next((item for item in controller.modules() if item["id"] == panel), None)
        if kind is None or module is None or not self._takes(controller, module, layer, field, kind):
            self.refresh()  # a menu open while the panels or the layer changed: the map says what is now
            return
        inside = self.in_window(panel, "")
        # Struck with the keyboard: the keyboard goes on to the widget made
        keyed = any(plus.hasFocus() for card in self.map.cards.values() for plus in card.adds.values())
        from ...core.modules import roles
        before = roles.role(module)
        try:
            if inside:
                if not self._page_session():
                    return
            else:
                host = controller._widget_host(panel)
                self._dock_shown()
                if editor is not None and not editor.is_editing(host) and not editor.begin_panel(host):
                    return
            row = controller.save_widget(panel, dict(kind=kind, layer=layer, field=field))
        except ValueError as error:  # a WidgetError, a ModuleError: what the project refused says itself
            self.refresh()
            self._say(field, str(error))
            return
        self.refresh()
        if self.map.drawn.node(panel, row["id"]) is not None:
            self.map.click((panel, row["id"]))  # the widget made, in view
            if keyed:
                self.map.node_buttons[panel, row["id"]].setFocus(Qt.FocusReason.OtherFocusReason)
        # A panel that only read explores once a widget chooses in it, as « Role ▸ » shows it (in a duo, the margin of
        # buttons goes to it: ``roles.margin``), which the map says. A field gives a range, values or a period: no other
        # role comes of it
        after = next((roles.role(item) for item in controller.modules() if item["id"] == panel), before)
        changed = _tr("This panel explores now: its new widget chooses features.") \
            if before == roles.READ and after == roles.EXPLORE else ""
        if not inside:
            self._say_in_dock(self._panel_title(panel), changed)
        elif changed and self.map.drawn.node(panel, row["id"]) is not None:  # after what the map says of the widget
            title, own = told(self.map.drawn, self.map.focus(), self.map.names)
            self._say(title, own + " " + changed if own else changed)
        elif changed:  # not drawn: under the name of its panel, not under the widget in view before
            self._say(self._panel_title(panel) or module.get("title") or panel, changed)

    # --- dragged (lot 6, Relations, palier B) ---------------------------------------------------------------------

    def _drag_over(self) -> None:
        """A drag from the map ended: what changed meanwhile is read now."""
        if self._behind:
            self._behind = False
            self.refresh()

    def _controller(self) -> Any:
        return getattr(getattr(self.panels, "dock", None), "_fm_modules", None)

    def _may_make(self) -> bool:
        """Whether a panel can be made now: the project read and written, room for one more, no filter running, a
        layout that can change. Said nowhere: the drop, which makes it, says why not (``create_menu._may_create``)."""
        controller = self._controller()
        if controller is None or getattr(controller, "_loading", False) or getattr(controller, "_closed", False) \
                or getattr(controller, "_feedback", None) is not None:
            return False
        from ...adapters.modules import store
        from ...core.modules import model
        return store.writable() and len(controller.modules()) < model.MAX_MODULES and self._may_lay_out()

    def _may_lay_out(self) -> bool:
        """Whether the layout can change now (no filter running, the project written), said nowhere."""
        editor = getattr(getattr(self.panels, "dock", None), "_fm_layout_editor", None)
        can_edit = getattr(editor, "can_edit", None)
        return can_edit is None or bool(can_edit())

    def _band_rows(self, panel: str) -> List[str]:
        """The widgets of ``panel`` on the map, in the order it shows them."""
        band = next((band for band in self.map.drawn.bands() if band.panel == panel), None)
        return [node.row for node in band.nodes] if band is not None else []

    def drops_free(self, panel: str, row: str) -> bool:
        """Whether the widget ``row`` of ``panel``, dropped on a free place of the map, can make a panel of its own: not
        a widget of a panel of the window, whose panel would be made in the dock (``can_drop``, which its tooltip
        follows). Said apart from ``_may_make``: a tooltip does not follow a filter that runs."""
        return not self.in_window(panel, row)

    def can_drop(self, dragged: Dragged, target: Target) -> bool:
        """Whether ``dragged`` is taken at ``target``: a widget by another panel that can take it (« Move to ▸ »), by
        its own panel at another place, by a free place of the map as a panel of its own; a field by a panel that
        takes a widget on it (its « + »), by a free place of the map as a new panel. Nothing while the layout cannot
        change (a filter running).

        Not taken: a widget shown in another panel than its own (FILTERING, another tab), reordered in its own, which
        would arrange the panel that shows it; and a widget of a panel of the window dropped on a free place, whose
        panel would be made in the dock, out of the session of the page that its Undo and Discard would no longer
        reach."""
        controller = self._controller()
        if controller is None or self.panels is None or not self._may_lay_out():
            return False
        kind, first, second = dragged
        goal, panel, index = target
        if kind == WIDGET:
            key = (first, second)
            if not self._still(key):
                return False
            if goal == "new":
                return self.drops_free(*key) and self._may_make()
            if panel == first:
                from ...core.modules.model import section_key
                rows = self._band_rows(panel)
                # Its own widgets, those shown in it (a widget lent to another panel comes last in its band)
                own = [name for name in rows if controller._widget_host(panel, name) == section_key(panel)]
                return second in own and index not in (rows.index(second), rows.index(second) + 1) and \
                    index <= rows.index(own[-1]) + 1
            return any(name == panel and able for name, _title, able in self.destinations(*key))
        kind_on = self._kind_on(first, second)
        if kind_on is None:
            return False
        if goal == "new":
            return self._may_make()
        module = next((item for item in controller.modules() if item["id"] == panel), None)
        return module is not None and controller.tab(panel) is not None and self._takes(
            controller, module, first, second, kind_on)

    def drop(self, dragged: Dragged, target: Target) -> None:
        """``dragged`` dropped at ``target`` (``can_drop`` said yes as it was dropped; asked again, the panels may have
        changed since)."""
        try:
            taken = self.can_drop(dragged, target)
        except Exception:  # noqa: BLE001 - dropped: nothing made, the map read again
            logger.warning("The map of the relations could not tell where %s is taken", dragged, exc_info=True)
            taken = False
        if not taken:
            self.refresh()
            return
        kind, first, second = dragged
        goal, panel, index = target
        if kind == WIDGET:
            if goal == "new":
                self.to_new_panel((first, second))
            elif panel == first:
                self.reorder((first, second), index)
            else:
                self.move((first, second), panel)
        elif goal == "new":
            self.new_panel_on(first, second)
        else:
            self.add_on_field(first, second, panel)

    @_from_map
    def reorder(self, key: Tuple[str, str], index: int) -> None:
        """The widget ``key`` dropped in its own panel, at the place ``index`` among its widgets on the map: a step of
        the session of the page for a panel of the window, of the session of its panel in the dock for another one
        (Move up and Move down of that session do the same), which the words under the map say."""
        panel, row = key
        controller, tab, editor = self._reached(panel)
        rows = self._band_rows(panel)
        if tab is None or editor is None or row not in rows:
            return
        others = [name for name in rows if name != row]
        position = index - (1 if index > rows.index(row) else 0)
        inside, opened = self.in_window(panel, row), False
        try:
            if inside:
                if not self._page_session():
                    return
            else:
                host = controller._widget_host(panel, row)
                self._dock_shown()
                opened = not editor.is_editing(host)
                if opened and not editor.begin_panel(host):
                    return
            host = editor.host_of(row)
            shown = [name for name in editor.positions().get(host, ()) if name != row]
            if position < len(others) and others[position] in shown:
                at = shown.index(others[position])
            elif position >= len(others) and others and others[-1] in shown:
                at = shown.index(others[-1]) + 1
            else:
                at = len(shown)
            moved = editor.move_row(row, host, at)
        except ValueError as error:
            self._refused(key, error)
            return
        self.refresh()
        if (moved or opened) and not inside:  # its session, opened in the dock: where its steps are
            self._say_in_dock(self._title_of(key))

    def to_new_panel(self, key: Tuple[str, str]) -> None:
        """The widget ``key`` dropped on a free place of the map: a panel of its own, made on the side of its panel,
        under the name of the widget and with the icon of its subject, then the widget moved there (« Move to ▸ » a new
        panel). A session of the layout ends first, as by « Done », as « + » does. The panel made is opened in the
        dock; when the widget cannot go there, it is taken away and why is said under the map."""
        panel, row = key
        controller, tab, _editor = self._reached(panel)
        if tab is None or not self._still(key):
            return
        menu = getattr(controller, "create_menu", None)
        if menu is not None and not menu._may_create():
            return
        from ...core.modules import icon_choice, model
        from ...core.modules.creation import unique_title
        module = next((item for item in controller.modules() if item["id"] == panel), None)
        node = self.map.drawn.node(*key)
        title = (node.title or kind_word(node.kind)) if node is not None else self._panel_title(panel)
        made = ""
        try:
            moved = model.find_row(controller.modules(), row)[1]
            icon = icon_choice.panel_icon(dict(title=title, rows=[moved]), model.DEFAULT_ICON,
                                          icon_choice.siblings(controller.modules())) or model.DEFAULT_ICON
            made = controller.create(unique_title(controller.modules(), title),
                                     place=(module or {}).get("place") or "bottom", icon=icon, allow_empty=True,
                                     by_user=True, subject_icon=True)
            source, goal = controller.tab(panel), controller.tab(made)
            if source is None or goal is None or not controller.can_move_row(source, goal, row):
                controller.save(model.without_module(controller.modules(), made))  # nothing to show in it
                self.refresh()
                return
            # As ModulesController.move_row, but what is refused is said here: the panel it would say it in goes
            controller._flush_tabs()
            before = controller.modules()
            controller.save(model.moved_row(before, row, made, 0))
        except ValueError as error:  # a ModuleError, a WidgetError: the panel made has nothing to show, it goes
            if made and any(item["id"] == made for item in controller.modules()):
                try:
                    controller.save(model.without_module(controller.modules(), made))
                except ValueError:
                    logger.warning("The panel %s made from the map of the relations stayed empty", made, exc_info=True)
            self._refused(key, error)
            return
        controller.ask_moved(before, panel, made)  # the panel it left takes back what went, the new one writes it
        self.refresh()
        self._show_first(made)

    def new_panel_on(self, layer: str, field: str) -> None:
        """The field ``field`` of ``layer`` dropped on a free place of the map: a new panel above, named after its
        layer, with the widget its field suits (as its « + » makes it). A session of the layout ends first, as by
        « Done », as « + » does. The panel made is opened in the dock."""
        controller = self._controller()
        kind = self._kind_on(layer, field)
        found = self._field_layer(layer, field)
        if controller is None or kind is None or found is None:
            self.refresh()
            return
        menu = getattr(controller, "create_menu", None)
        if menu is not None and not menu._may_create():
            return
        from ...core.modules.creation import unique_title
        try:
            made = controller.create(unique_title(controller.modules(), found.name()), place="top",
                                     widget=dict(kind=kind, layer=layer, field=field), by_user=True, subject_icon=True)
        except ValueError as error:  # what the project refused says itself
            self.refresh()
            self._say(field, str(error))
            return
        self.refresh()
        self._show_first(made)

    def _show_first(self, panel: str) -> None:
        """The first widget of the panel ``panel``, made from the map, in view on it."""
        rows = self._band_rows(panel)
        if rows:
            self.map.click((panel, rows[0]))

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange:  # the theme of the dock changed (its own sheet set: no change)
            self.restyle()

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        window = self.window()
        if window is not self._window:  # its closing is seen whatever tab it shows
            if self._window is not None:
                try:
                    self._window.removeEventFilter(self)
                except RuntimeError:  # gone with its window
                    pass
            window.installEventFilter(self)
            self._window = window
        self.restyle()
        project = self.watched() if self.watched is not None else None
        if project is not None:
            self.watch(project)
        self._broken = False  # tried again as it shows
        self.refresh()

    def hideEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        for timer in (self._soon, self._later, self._retry):
            timer.stop()
        super().hideEvent(event)

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        # Its window closed, from this tab or another (not made smaller: still visible): what was added stays in the
        # project, and is no longer taken back from here
        if watched is self._window and event.type() == QEvent.Type.Hide and not watched.isVisible():
            self.map.added.clear()
        return super().eventFilter(watched, event)
