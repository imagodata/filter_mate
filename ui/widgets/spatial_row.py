"""The spatial filter of a panel at use time: its choice of source features, and what it filters in one line.

The predicates, the combination, the buffer and the display are set in the editing session of the panel: at use time
the row shows the choice, by mode, the layers to filter, and a locked summary of what the filter does with them.

The layers to filter are ticked in the row itself, as in FILTERING: every vector layer of the project that has
geometries is listed, but the source, and none is ticked until the user ticks it (asked on 20/12/2026: « proposer
dans les duo, liste des calques distants par defaut comme ds filtering »). They were chosen in the form of the
widget only, behind the pencil, and a duo made by « + » filtered three layers nobody had chosen.

The choice of one feature has the gestures of one who replays the same filter all day: the feature before or after
by name (two buttons, Up and Down at the picker), and a name typed then Enter. Both read the features of the layer in
one order of their own (``ordered_features``), not the list of the picker: QGIS cuts it at its fetch limit, reloads it
when it likes and orders it by provider on some versions. What the field shows, the feature the picker holds and the
choice are one feature as soon as a name typed is settled or forgotten; while it is typed, nothing is chosen.
"""
import logging
from collections import namedtuple

from qgis.core import (
    QgsApplication, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsProject,
    QgsVectorLayer,
)
from qgis.gui import QgsFeaturePickerWidget, QgsFieldExpressionWidget
from qgis.PyQt.QtCore import (
    QAbstractItemModel, QCoreApplication, QEvent, QLocale, QModelIndex, QObject, QSize, Qt, QTimer, pyqtSignal,
)
from qgis.PyQt.QtGui import QIcon, QPalette
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QCompleter, QHBoxLayout, QLabel, QLineEdit, QSizePolicy,
    QStyle, QStyleOptionComboBox, QStylePainter, QVBoxLayout, QWidget,
)

from ...adapters.modules.rows import WEB_SERVICE_SOURCE
from ...adapters.modules.store import layer_of
from ...adapters.native_filter.choice import key_expression
from ...core.modules.cross import MAX_CHOSEN, MAX_TARGETS
from ...core.modules.spatial import CUSTOM, SINGLE, is_display_expression, neighbour, typed_match
from ..layout.mockup_layout import GAP
from .check_field import closed_text
from .custom_widgets import (
    QgsCheckableComboBoxFeaturesListPickerWidget, QgsCheckableComboBoxLayer, apply_feature_picker_fetch_limit,
    clear_feature_picker_feature,
)
from .tab_chain import KeyedButton, chain, names_joined
from .wheel_guard import guard_input_wheel

try:
    from ...filtermate_core.domain.filter_options import PREDICATE_LABELS
    from ...filtermate_core.domain.source_capability import classify_layer
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_options import PREDICATE_LABELS
    from filtermate_core.domain.source_capability import classify_layer

logger = logging.getLogger("FilterMate.Modules")

LIST_ROWS = (3, 8)  # the fewest and the most features the list of a spatial widget shows without scrolling
APPLY_DELAY_MS = 400  # the pause after the last key of a typed expression
SEPARATOR = " · "
LOCK = "\U0001F512 "
WATCHED = "_fm_spatial_watched"  # the property of a widget of the picker whose signals the row listens to
STEP_BUTTONS = ("pushButton_spatial_previous", "pushButton_spatial_next")
# The id of the feature of an entry of the picker's list: QgsFeaturePickerModelBase.FeatureIdRole (Qt.UserRole + 4 from
# QGIS 3.14 to 4.x), not read from qgis.core so that it is a number wherever the row is built.
FEATURE_ID_ROLE = getattr(Qt.ItemDataRole.UserRole, "value", Qt.ItemDataRole.UserRole) + 4
FID_NULL = -(2 ** 63)  # the id of the empty entry of the picker (custom_widgets._FID_NULL)
# The features of a layer the steps go through, read once (``ordered_features``): about half a second for 200 000 on a
# file or in memory. Up to EAGER_ORDERED they are read with the list, and the buttons are off at either end at once;
# beyond, at the first step or name typed. A layer of more than MAX_ORDERED has no steps (their tooltip says why), and a
# name typed is looked for by its provider (``matching_features``).
EAGER_ORDERED, MAX_ORDERED = 20000, 300000
# A layer read from a database is asked nothing as the panel opens (its names are read at the first step, or name
# typed), and its steps go through fewer features: each one is a row its server sends, on the main thread.
DATABASE_PROVIDERS = frozenset(("postgres", "mssql", "oracle", "hana"))
MAX_ORDERED_DATABASE = 50000


def order_limits(layer):
    """``(eager, most)``: up to how many features the names of ``layer`` are read with its list, and read at all."""
    provider = getattr(layer, "providerType", None)
    if callable(provider) and str(provider() or "").lower() in DATABASE_PROVIDERS:
        return -1, min(MAX_ORDERED_DATABASE, MAX_ORDERED)
    return EAGER_ORDERED, MAX_ORDERED


def _tr(text):
    return QCoreApplication.translate("Modules", text)


def predicate_word(name):
    """A predicate as a panel says it, in the language of the user (« Intersect » was read in English in a duo made
    by « + », 2026-12-18). Its label of the catalog stays what the row keeps and what FILTERING, the favorites and the
    filter read: only what is shown is translated, here and in the editor of the widget. A name the catalog does not
    have is said as it is."""
    words = {  # written out: the catalogs are filled from the texts found here
        "Intersect": _tr("Intersect"), "Contain": _tr("Contain"), "Disjoint": _tr("Disjoint"), "Equal": _tr("Equal"),
        "Touch": _tr("Touch"), "Overlap": _tr("Overlap"), "Are within": _tr("Are within"), "Cross": _tr("Cross"),
    }
    return words.get(name) or QCoreApplication.translate("ComboboxPopulationManager", name)


def _catalog_rank(name):
    """Where a predicate stands in the catalog: the summary lists them in that order."""
    return PREDICATE_LABELS.index(name) if name in PREDICATE_LABELS else len(PREDICATE_LABELS)


def summary_text(row, targets=True):
    """What the filter of ``row`` does, in one line: its targets, predicates, combination and buffer.

    Args:
        row: A row of kind ``spatial``.
        targets: False where the targets are said beside the line (the row of a panel, that lists them ticked); or
            the ones to name, when that list cannot show them all.

    Returns:
        ``"{targets} · {predicates} · {operator} · {buffer}"`` with the labels of the catalog, a part left out
        when there is nothing to say of it, and ``source kept`` last when the source is not filtered on the choice.
    """
    settings = row.get("settings") or {}
    named = row.get("targets", ()) if targets is True else targets or ()
    names = [str(target.get("layer_name") or target.get("layer_id") or "") for target in named]
    parts = [", ".join(name for name in names if name)]
    predicates = sorted(set(settings.get("geometric_predicates") or ["Intersect"]), key=_catalog_rank)
    parts.append(", ".join(predicate_word(name) for name in predicates))
    parts.append(_operators(row, settings))
    if settings.get("buffer_value_expression"):
        parts.append(_tr("buffer by expression"))
    elif settings.get("buffer_value"):
        parts.append(_tr("buffer {} m").format(f"{settings['buffer_value']:g}"))
    if not row.get("filter_source", True):
        parts.append(_tr("source kept"))
    return SEPARATOR.join(part for part in parts if part)


def _operators(row, settings):
    """How the filter combines with the filters the layers had: nothing when it replaces them all (« — »).

    The operator of the source says nothing when the source is kept. With « — » on one side and an operator on the
    other, each side is named: « AND » alone read as combining both.
    """
    def word(name):
        return QCoreApplication.translate("FilterMateDockWidgetBase", name) if name else _tr("replace")
    others = settings.get("other_layers_combine_operator") or ""
    source = (settings.get("source_layer_combine_operator") or "") if row.get("filter_source", True) else others
    if bool(others) == bool(source):
        return " / ".join(word(name) for name in dict.fromkeys((others, source)) if name)
    return _tr("other layers: {others}, source: {source}").format(others=word(others), source=word(source))


def _scalar(value):
    """A key as the project stores it: a number or a text; None for NULL or anything else."""
    return value if isinstance(value, (str, int, float)) and not isinstance(value, bool) else None


_Order = namedtuple("_Order", "fids names rank")  # ids by name, their names, the place of each id


def _is_null(value):
    return value is None or (not isinstance(value, str) and callable(getattr(value, "isNull", None)) and value.isNull())


def _text(value):
    """A value of the display expression as the picker shows it (QVariant::toString)."""
    if _is_null(value):
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = repr(value)
        return text[:-2] if text.endswith(".0") else text
    if callable(getattr(value, "toString", None)):  # QDate, QDateTime, QTime
        try:
            return value.toString(Qt.DateFormat.ISODate)
        except TypeError:
            return value.toString()
    return str(value)


def _name_rank(value):
    """Where a value of the display stands: numbers by value, then texts without regard to case, then NULL."""
    if _is_null(value):
        return (2, 0, "")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (0, value, "")
    text = _text(value)
    return (1, text.casefold(), text)


def _display(layer, expression):
    """The display expression ready to read features of ``layer``: (expression, context, request)."""
    display = QgsExpression(expression or "")
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    display.prepare(context)
    request = QgsFeatureRequest()
    if not display.needsGeometry():
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    request.setSubsetOfAttributes(display.referencedColumns(), layer.fields())
    return display, context, request


def _by_name(layer, display, context, request):
    rows = []
    for feature in layer.getFeatures(request):
        context.setFeature(feature)
        value = display.evaluate(context)
        rows.append((_name_rank(value), feature.id(), _text(value)))
    rows.sort(key=lambda row: (row[0], row[1]))
    return [row[1] for row in rows], [row[2] for row in rows]


def ordered_features(layer, expression, most=MAX_ORDERED):
    """``(ids, names)`` of the features of ``layer`` in the order of their names (``expression``, the display of the
    picker), then of their ids: the order of the steps and of a name typed, the same on every QGIS, whatever its list
    holds or is reading. ``most`` + 1 of them, any, when there are more."""
    display, context, request = _display(layer, expression)
    return _by_name(layer, display, context, request.setLimit(most + 1))


def matching_features(layer, expression, typed):
    """``(ids, names)`` as ``ordered_features``, of the features whose name contains ``typed`` only, looked for by the
    provider: a name typed in a layer too large to be read whole (``MAX_ORDERED``)."""
    display, context, request = _display(layer, expression)
    pattern = "%" + typed.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    request.setFilterExpression(f"({expression}) ILIKE {QgsExpression.quotedString(pattern)}")
    request.setExpressionContext(context)
    return _by_name(layer, display, context, request)


def display_name(layer, expression, fid):
    """The name the picker shows of the feature ``fid`` of ``layer``."""
    display, context, request = _display(layer, expression)
    feature = next(iter(layer.getFeatures(request.setFilterFid(fid))), None)
    if feature is None:
        return ""
    context.setFeature(feature)
    return _text(display.evaluate(context))


def target_layers(project, source_id):
    """The layers a spatial filter can filter, as FILTERING lists its own: every vector layer of the project that has
    geometries, but the source; by name."""
    layers = [layer for layer in project.mapLayers().values()
              if isinstance(layer, QgsVectorLayer) and layer.isValid() and layer.isSpatial()
              and layer.id() != source_id]
    return sorted(layers, key=lambda layer: (layer.name().casefold(), layer.id()))


def target_entry(layer):
    """(its icon, its kind of geometry as FILTERING names it: the list reads it for its hints and its menu)."""
    try:
        from qgis.core import QgsIconUtils
        from ...infrastructure.utils import geometry_type_to_string
        return QgsIconUtils.iconForLayer(layer), geometry_type_to_string(layer)
    except Exception:  # noqa: BLE001 - a layer that cannot say its geometry is listed all the same, without them
        logger.debug("No icon or geometry for a layer to filter", exc_info=True)
        return QIcon(), ""


class _TargetList(QgsCheckableComboBoxLayer):
    """The layers to filter of a spatial filter, ticked in its row: the list of FILTERING (its check boxes, its
    square of the centroids, its menu), in the font of the panel; it says what it is for while nothing is ticked."""

    closed = pyqtSignal()  # its list was open and is no more, however it closed
    _popup = None  # until the list is built: the class it comes from filters its own events as it is made

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFont(parent.font() if parent is not None else QApplication.font())
        self.setIconSize(QSize(16, 16))
        self.set_target_hints(True)
        # The window Qt opens the list in: hidden by a click outside, Escape, or another window taking over, not
        # all of which go through hidePopup()
        self._popup = self.view().parentWidget()
        if self._popup is not None:
            self._popup.installEventFilter(self)

    def tr(self, text, *_args):
        """Its menu, its hints and its tooltips in the language of the user: PyQt looks a text of ``self.tr`` up
        under the class of the object, this one, where the catalogs have none of them."""
        return QCoreApplication.translate("QgsCheckableComboBoxLayer", text)

    def is_open(self):
        return self._popup is not None and self._popup.isVisible()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt name
        if self._popup is not None and watched is self._popup:
            if event.type() == QEvent.Type.Hide:
                self.closed.emit()
            return False
        return super().eventFilter(watched, event)

    def paintEvent(self, event):  # noqa: N802 - Qt name
        """The names of the layers ticked, or what the list is for; no icon beside them: the one Qt draws there is
        that of the first layer listed, ticked or not."""
        names = self.checkedItems()
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentIcon = QIcon()
        if names:
            option.currentText = closed_text(self, option, names)
            painter.setPen(self.palette().color(QPalette.ColorRole.Text))
        else:
            option.currentText = QCoreApplication.translate("FilterMateDockWidget", "Layers to filter")
            faded = self.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
            palette = QPalette(option.palette)
            palette.setColor(QPalette.ColorRole.Text, faded)
            palette.setColor(QPalette.ColorRole.ButtonText, faded)
            option.palette = palette
            painter.setPen(faded)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)


class _SummaryLabel(QLabel):
    """A locked line of text, cut with an ellipsis to the room it has; the whole text is its tooltip."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # the line never widens the dock
        self.setMinimumWidth(0)

    def full_text(self):
        return self._full

    def set_full_text(self, text):
        self._full = text
        self.setToolTip(text)
        self._elide()

    def _elide(self):
        room, line = self.width(), LOCK + self._full
        self.setText(self.fontMetrics().elidedText(line, Qt.TextElideMode.ElideRight, room) if room > 1 else line)

    def resizeEvent(self, event):  # noqa: N802 - Qt name
        super().resizeEvent(event)
        self._elide()


class _PopupEvents(QObject):
    """Installed on the application while a name is typed at a picker of one feature: the keys and clicks Qt sends
    to the popup of its completer, a window of its own that QGIS makes (and makes again) as it likes, reach the row
    before the completer, whichever completer it is (``SpatialRow._popup_event``)."""

    def __init__(self, row):
        super().__init__(row)
        self._row = row

    def eventFilter(self, watched, event):  # noqa: N802 - Qt name
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.MouseButtonRelease):
            return self._row._popup_event(watched, event)
        return False


class SpatialRow(QWidget):
    """The choice of a spatial filter, made at use time, the layers it filters, and its locked summary.

    Its control follows the mode of the choice: one feature (a picker), several (a list to tick) or an expression
    that selects. After a pass the list proposes the source as it was before the step of this filter
    (:meth:`set_stage`), read through a clone of the layer that the row owns.

    Under it, the layers to filter (``self.targets``): ticked there, they are the targets of the row as soon as
    the list closes (several are ticked in a row: one row written, one pass of a panel that filters by itself). A
    target is the layer the pass finds for it (``layer_of``: by its id, else by its name), whatever id it bears
    now; one whose layer is no longer in the project is not listed and stays a target, for the day the layer comes
    back. With none ticked the row says so and filters nothing, its source neither (``spatial.acts``).

    Beside a list of its layer in its panel, it shows no control of its own: it starts from what the list chooses,
    and says so (:meth:`set_reads`, ``core/modules/shared_choice.py``).
    """

    changed = pyqtSignal(dict)
    validity_changed = pyqtSignal(bool)

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.widget, self.applied = dict(row), dict(row)
        self.control = self.selection = None
        self._title = ""  # that of the widget, for a screen reader (``name_fields``)
        self._slot = None
        self._loading, self._valid, self._stage, self._clone = False, True, None, None
        self._clone_source, self._unclonable = None, False
        self._user_acted = False  # the user pressed, typed or activated at the single picker since the last fill
        self._typing, self._popup_events = False, None
        # The field kept its name as it lost the focus (its list opened), until the next key or click: the entry
        # QComboBox then finds for the text is no choice
        self._kept = False
        self._typed = False  # a name is being typed at the single picker: what it shows meanwhile is no choice
        # The id of the feature chosen in the layer the picker lists, None for none: what the picker and its field are
        # brought back to as soon as nothing is typed (``_follow``)
        self._fid = None
        self._held = None  # the layer the picker of one feature lists, None once it let go of it (``_hold``)
        self._order = self._count = None  # (key, the features by name), (key, how many): ``_ordered``, ``_counted``
        self._data_watched = None  # the layer whose changes of data drop the order
        self.previous = self.next = None  # the buttons of the feature before and after, for one feature
        self._steps_timer = QTimer(self)
        self._steps_timer.setSingleShot(True)
        self._steps_timer.setInterval(0)
        self._steps_timer.timeout.connect(self._update_steps)
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(2)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(APPLY_DELAY_MS)
        self._timer.timeout.connect(self._commit)
        self._filling = False  # the list of the layers to filter is being filled: its ticks are not the user's
        self._ticks_wait = False  # layers were ticked in the list while it is open: written when it closes
        self._offered = None  # the ids of the layers the list was made of (``_fill_targets``)
        self.targets = _TargetList(self)
        self.targets.setObjectName("comboBox_spatial_targets")
        self._targets_timer = QTimer(self)  # « Select All » ticks each layer in turn: one row written for them all
        self._targets_timer.setSingleShot(True)
        self._targets_timer.setInterval(0)
        self._targets_timer.timeout.connect(self._commit_targets)
        self.targets.model().itemChanged.connect(self._targets_ticked)
        self.targets.centroidsChanged.connect(self._targets_ticked)
        self.targets.closed.connect(self._list_closed)
        self._layers_timer = QTimer(self)  # a project that loads says its layers lot after lot: listed once
        self._layers_timer.setSingleShot(True)
        self._layers_timer.setInterval(0)
        self._layers_timer.timeout.connect(self._layers_changed)
        self.summary = _SummaryLabel(self)
        self.summary.setObjectName("label_spatial_summary")
        # The reason the panel cannot filter with this row (its key field, its targets or its source kind).
        self.error = QLabel(self)
        self.error.setObjectName("label_spatial_error")
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        # The lists of its layer in its panel, by their titles: it reads their choice, and its own control is away
        self._reads = ()
        self.reads = QLabel(self)
        self.reads.setObjectName("label_spatial_reads")
        self.reads.setTextFormat(Qt.TextFormat.PlainText)
        self.reads.setWordWrap(True)
        self.reads.hide()
        self._build_control()
        self._column.addWidget(self.reads)
        self._column.addWidget(self.targets)
        self._column.addWidget(self.summary)
        self._column.addWidget(self.error)
        guard_input_wheel(self)  # the list of the layers to filter: the wheel over it scrolls the panel
        self._project = QgsProject.instance()
        self._project.layersAdded.connect(self._layers_moved)
        self._project.layersRemoved.connect(self._layers_moved)
        self._fill_targets()
        self._show_summary()
        self.refill()

    @property
    def _typed(self):
        """A name is being typed at the picker of one feature: what it shows meanwhile is no choice."""
        return self._typing

    @_typed.setter
    def _typed(self, typing):
        typing = bool(typing)
        if typing == self._typing:
            return
        self._typing, self._kept = typing, False
        application = QCoreApplication.instance()
        if typing:
            self._popup_events = _PopupEvents(self)
            application.installEventFilter(self._popup_events)
        elif self._popup_events is not None:
            application.removeEventFilter(self._popup_events)
            self._popup_events.deleteLater()
            self._popup_events = None

    # --- The row ---------------------------------------------------------------------------------------------

    def set_widget(self, row):
        """Show another description of the widget; the stage of the last pass is kept for the same source only."""
        layer_id = self.widget.get("layer_id")
        mode = self.widget.get("mode")
        self._user_acted = False
        self.widget, self.applied = dict(row), dict(row)
        if row.get("layer_id") != layer_id:
            self._stage = None
            self._drop_clone(self._take_clone())
        if row.get("mode") != mode:
            self._build_control()
        self._fill_targets()
        self._show_summary()
        self.refill()

    def is_valid(self):
        return self._valid

    def set_reads(self, titles):
        """Start from what the lists of its layer choose, in its panel (``shared_choice.lists``).

        The control of the row goes: the list is on the screen already, and the features were chosen twice. What was
        chosen in the row stays in it, and is its choice again once no list is there.

        Args:
            titles: The titles of those lists; none: the row chooses by itself.
        """
        titles = tuple(str(title) for title in titles or () if title)
        if titles == self._reads:
            return
        was, self._reads = bool(self._reads), titles
        self.reads.setText(_tr("Reads the choice of « {} ».").format(", ".join(titles)))
        self.reads.setVisible(bool(titles))
        if self._slot is not None:
            self._slot.setVisible(not titles)
        if was != bool(titles):
            self._timer.stop()  # an expression typed for a control that goes is not read
            self._show_summary()
            self.refill()

    def flush(self):
        """Apply now what waits: the layers just ticked, the expression typed, the feature stepped to, a name typed
        at the picker (an exact one only, as when the field is left); True when something was."""
        ticked = self._targets_timer.isActive() or self._ticks_wait
        if ticked:
            self._targets_timer.stop()
            ticked = self._commit_targets()
        typed = self._typed and self._settle_typed(exact=True)
        if not self._timer.isActive():
            return bool(typed or ticked)
        self._timer.stop()
        self._commit()
        return True

    def settle(self):
        """Apply now what its timers hold, as they would in an instant (``RowControl.settle``): not the layers ticked in
        a list still open, nor a name being typed; True when something was."""
        ticked = self._targets_timer.isActive()
        if ticked:
            self._targets_timer.stop()
            ticked = self._commit_targets()
        if not self._timer.isActive():
            return ticked
        self._timer.stop()
        self._commit()
        return True

    def _show_summary(self):
        # Without the layers to filter: the list above the line says them, ticked. But those it cannot offer, which
        # the pass filters all the same until the row is written again (review of 20/12/2026: they were said nowhere)
        # Beside a list the layer is filtered by the list, not by this filter (``shared_choice.read``): « source kept »
        row = dict(self.widget, filter_source=False) if self._reads else self.widget
        self.summary.set_full_text(summary_text(row, targets=self._unlisted(self._offered)))

    def _unlisted(self, offered=None, own_layer=False):
        """The targets of the row whose layer is in the project and is none the list offers (a table without
        geometries kept from an older project, the source found again by its name).

        Args:
            offered: The ids of the layers the list was made of, for what it shows (the line under it); None to
                read the project now, for what is written (a layer that came back since is no such target).
            own_layer: Those found by their id only, and the source: what goes when the list is written. A layer
                the list does not offer may bear the name of one that is away: the pass filters it meanwhile, so
                the line says it, and the target is kept for the day its own layer comes back (fourth review of
                20/12/2026: kept, it was no longer said).
        """
        try:
            source = layer_of(self.widget, self._project)
            own = source.id() if source is not None else self.widget.get("layer_id")
            if offered is None:
                offered = {layer.id() for layer in target_layers(self._project, own)}
            return [target for layer_id, target in self._standing().items()
                    if layer_id not in offered and (not own_layer or target.get("layer_id") == layer_id
                                                    or layer_id == own)]  # the source, never a target of itself
        except Exception:  # noqa: BLE001 - a project that closes: the line says the rest
            logger.debug("The targets a spatial filter does not list were not read", exc_info=True)
            return []

    # --- The layers it filters ---------------------------------------------------------------------------------

    def _standing(self):
        """``{id of a layer of the project: the target of the row it stands for}``, in the order of the targets.

        As the pass finds them (``layer_of``): by its id, else by its name when one layer bears it. A layer taken
        away and added again bears another id: it was listed unticked while the pass filtered it, and ticked a
        second time it was a target twice (review of 20/12/2026)."""
        standing = {}
        for target in self.widget.get("targets", ()):
            layer = layer_of(target, self._project)
            if layer is not None:
                standing.setdefault(layer.id(), target)
        return standing

    def _fill_targets(self):
        """List the layers of the project the row can filter, its targets ticked, each with its square of the
        centroids as the row keeps it. What was ticked and not written yet goes with the list that goes: the list
        says what the row holds."""
        self._targets_timer.stop()
        self._ticks_wait = False
        try:
            source = layer_of(self.widget, self._project)  # the source as the pass finds it: never a target of itself
            layers = target_layers(self._project, source.id() if source is not None else self.widget.get("layer_id"))
            standing = self._standing()
            self._offered = {layer.id() for layer in layers}
        except Exception:  # noqa: BLE001 - a row that cannot list them still opens, with the targets it has
            logger.warning("The layers to filter of a spatial filter could not be listed", exc_info=True)
            layers, standing, self._offered = [], {}, None
        self._filling = True
        try:
            self.targets.clear()
            for layer in layers:
                icon, geometry = target_entry(layer)
                self.targets.addItem(icon, layer.name(), dict(layer_id=layer.id(), layer_geometry_type=geometry))
                item = self.targets.model().item(self.targets.count() - 1)
                if layer.id() in standing:
                    item.setCheckState(Qt.CheckState.Checked)
            self.targets.set_centroid_layer_ids(
                [layer_id for layer_id, target in standing.items() if target.get("centroid")])
        finally:
            self._filling = False
        self._say_targets()

    def _say_targets(self):
        names = self.targets.checkedItems()
        self.targets.setToolTip(QCoreApplication.translate("FilterMateDockWidget", "Layers to filter")
                                + (": " + ", ".join(names) if names else ""))
        self.targets.update()

    def _layers_moved(self, *_args):
        self._layers_timer.start()

    def _layers_changed(self, *_args):
        """A layer came into the project or left it: the list follows, what is ticked stays."""
        self._layers_timer.stop()
        try:
            if self._targets_timer.isActive() or self._ticks_wait:
                self._targets_timer.stop()
                self._commit_targets()
            self._fill_targets()
            self._show_summary()
            # The picker follows its layer: out of the project, or back in it. Not at each layer that comes or goes: a
            # name being typed would be lost.
            if self.widget.get("mode") == SINGLE and not self._reads and self._held is not self._read_layer():
                self.refill()
        except Exception:  # noqa: BLE001 - said by the project while it loads or closes: the row keeps its targets
            logger.warning("The layers to filter of a spatial filter were not listed again", exc_info=True)
        self._check_targets()

    def _targets_ticked(self, *_args):
        if self._filling:
            return
        if self.targets.is_open():
            # Several layers are ticked in a row: written together when the list closes (``_list_closed``). Each
            # one written as it was ticked, a panel that filters by itself ran a pass per tick, and drew its row
            # again under the hand (review of 20/12/2026).
            self._ticks_wait = True
        else:
            self._targets_timer.start()

    def _list_closed(self):
        if self._ticks_wait:
            self._ticks_wait = False
            self._targets_timer.start()

    def _commit_targets(self):
        """The layers ticked become the targets of the row; True when they changed.

        The targets the row had keep their order, each said by the layer that stands for it now (its id, its name);
        the layers just ticked come after them, in the order of the list: a tick moves no other target, so that
        the row is written, and a panel that filters by itself runs its pass, only for what changed. A target whose
        layer is not in the project is not listed: it is kept where it is. One whose layer is there and is none the
        list offers (``_unlisted``) could be neither seen nor unticked while the pass filtered it: it goes
        (review of 20/12/2026). ``MAX_TARGETS`` at most: a layer ticked beyond is unticked, so that the list never
        says more than the filter does."""
        self._ticks_wait = False
        listed = {}
        for item in self.targets._items():
            layer_id = self.targets._item_layer_id(item)
            if layer_id:
                listed[layer_id] = item
        centroids = set(self.targets.centroid_layer_ids())

        def ticked(layer_id):
            return listed[layer_id].checkState() == Qt.CheckState.Checked

        def target(layer_id):
            return dict(layer_id=layer_id, layer_name=listed[layer_id].text(), centroid=layer_id in centroids)

        try:
            standing = {id(stored): layer_id for layer_id, stored in self._standing().items()}
            here = {layer_id for layer_id in listed if self._project.mapLayer(layer_id) is not None}
            hidden = {id(stored) for stored in self._unlisted(own_layer=True)}
        except Exception:  # noqa: BLE001 - a project that closes: the targets stay as they are
            logger.warning("The layers ticked of a spatial filter were not read", exc_info=True)
            return False
        targets, taken = [], set()
        for stored in self.widget.get("targets", ()):
            layer_id = standing.get(id(stored))
            if layer_id is None and layer_of(stored, self._project) is not None:
                continue  # the same layer twice (by its id, then by its name): once
            if id(stored) in hidden:
                continue
            if layer_id not in listed:
                targets.append(dict(stored))  # its layer is away, or came back since the list was made: kept as it is
            elif ticked(layer_id):
                targets.append(target(layer_id))
                taken.add(layer_id)
        self._filling = True
        try:
            for layer_id, item in listed.items():
                if layer_id in taken or not ticked(layer_id):
                    continue
                if layer_id not in here:
                    continue  # it left the project since the list was read: no target to add (one the row had is kept)
                if len(targets) >= MAX_TARGETS:
                    item.setCheckState(Qt.CheckState.Unchecked)
                    continue
                targets.append(target(layer_id))
        finally:
            self._filling = False
        self._say_targets()
        if targets == list(self.widget.get("targets", ())):
            return False
        self.widget = dict(self.widget, targets=targets)
        self._show_summary()  # it named a target the list could not offer, which just went
        self._check_targets()
        self._emit()
        return True

    def _emit(self):
        self.applied = dict(self.widget)
        self.changed.emit(dict(self.widget))

    # --- The source it reads ------------------------------------------------------------------------------------

    def set_stage(self, subset):
        """Propose the source as it was before this filter's step in the last pass.

        Args:
            subset: The subset string the source had just before the step (``""``: none); None when there is no
                pass: the list reads the live layer again. The keys chosen that the source did not propose then are
                unchecked, and ``changed`` is emitted.
        """
        if subset == self._stage and (subset is None or self._clone is not None):
            return
        self._stage = subset
        self._unclonable = False
        old = self._take_clone()
        # Beside a list, the choice of the row is not what the pass read: nothing of it is unchecked
        pruned = self._prune() if subset is not None and not self._reads else False
        self.refill()
        self._drop_clone(old)  # after the controls read the new layer: none of them still holds it
        if pruned:
            self._emit()

    def _make_clone(self, source, subset):
        """A copy of ``source`` that holds ``subset``, owned by the row (None when the copy cannot hold it)."""
        clone = source.clone()
        if clone is None:
            self._unclonable = True
            return None
        if not clone.setSubsetString(subset):
            logger.warning(f"Spatial filter '{self.widget.get('title')}': the layer cannot hold the subset it had "
                           f"before its step; the list reads the layer as it is.")
            clone.deleteLater()
            self._unclonable = True
            return None
        clone.setParent(self)  # deleted with the row, whatever happens to the stage
        self._clone_source = source
        return clone

    def _take_clone(self):
        clone, self._clone = self._clone, None
        return clone

    @staticmethod
    def _drop_clone(clone):
        if clone is not None:
            clone.deleteLater()

    def _read_layer(self):
        """The layer the controls list: the clone of the stage, else the live source (None when it is gone).

        The clone goes with the source it copies: a source gone from the project (or replaced by another layer)
        leaves no clone behind, and one is made again of the source that comes back, while a stage is held.
        """
        live = layer_of(self.widget)
        if live is None or (self._clone is not None and self._clone_source is not live):
            self._drop_clone(self._take_clone())
        if live is None:
            return None
        if self._stage is not None and self._clone is None and not self._unclonable:
            self._clone = self._make_clone(live, self._stage)
        return self._clone if self._clone is not None else live

    def _features_of(self, layer, keys):
        """The features of ``layer`` that carry ``keys``."""
        expression = key_expression(self.widget.get("key"), keys, self.widget.get("key_numeric", True))
        if not expression:
            return []
        request = QgsFeatureRequest().setFilterExpression(expression).setFlags(QgsFeatureRequest.Flag.NoGeometry)
        return list(layer.getFeatures(request))

    def _prune(self):
        """Take off the choice the keys the source does not propose; True when some went."""
        layer, chosen = self._read_layer(), self.widget.get("chosen") or []
        if layer is None or not chosen or self.widget.get("mode") == CUSTOM or self._key_index(layer) < 0:
            return False
        present = {str(_scalar(feature.attribute(self.widget["key"]))) for feature in self._features_of(layer, chosen)}
        kept = [key for key in chosen if str(key) in present]
        if len(kept) == len(chosen):
            return False
        self.widget["chosen"] = kept
        return True

    # --- Its controls ---------------------------------------------------------------------------------------

    def _build_control(self):
        """The control of the mode of the widget, in the place of the one of another mode."""
        self._timer.stop()  # an expression typed for the control that goes is not read from the next one
        self._user_acted = self._typed = False
        self._fid = None
        if self._held is not None:
            self.control.setLayer(None)  # deleted at a later turn of the loop, maybe after its layer
            self._hold(None)
        self.previous = self.next = None
        if self._slot is not None:
            self._column.removeWidget(self._slot)
            self._slot.setParent(None)
            self._slot.deleteLater()
        slot = self._slot = QWidget(self)
        layout = QVBoxLayout(slot)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        mode = self.widget.get("mode")
        self.selection = None
        if mode == SINGLE:
            self.control = QgsFeaturePickerWidget(slot)
            self.control.setObjectName("widget_spatial_single")
            self.control.setAllowNull(True)
            apply_feature_picker_fetch_limit(self.control)
            self.control.featureChanged.connect(self._picked)
            self._watch(self.control)
            line = QHBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(GAP)
            line.addWidget(self.control, 1)
            self.previous, self.next = (self._step_button(slot, name, step)
                                        for name, step in zip(STEP_BUTTONS, (-1, 1)))
            line.addWidget(self.previous)
            line.addWidget(self.next)
            layout.addLayout(line)
            combo = self._combo()
            if combo is not None:
                listed = combo.model()
                # The picker reloads its list when it likes (a search, a feature beyond its fetch limit): it is
                # brought back to the choice, and the buttons read again, once it is done
                for signal in (listed.modelReset, listed.rowsInserted, listed.rowsRemoved, listed.layoutChanged,
                               listed.dataChanged, combo.currentIndexChanged):
                    signal.connect(lambda *_args: self._steps_timer.start())  # not start(msec) from an argument
        elif mode == CUSTOM:
            self.control = QgsFieldExpressionWidget(slot)
            self.control.setObjectName("widget_spatial_expression")
            # Each key: fieldChanged(str) alone comes only once the editing finishes (Return, focus out).
            self.control.fieldChanged[str, bool].connect(self._expression_typed)
        else:
            self.selection = KeyedButton(slot)
            self.selection.setObjectName("pushButton_spatial_selection")
            self.selection.setCheckable(True)
            self.selection.setStyleSheet("text-align: left;")
            layout.addWidget(self.selection)
            self.control = QgsCheckableComboBoxFeaturesListPickerWidget({}, slot)
            self.control.setObjectName("widget_spatial_list")
            self.control.setMinimumHeight(0)
            self.control.setMaximumHeight(260)  # until its list is filled: then ``_fit`` sizes it to its rows
            self.control.items_le.hide()
            self.control.hide()
            self.selection.toggled.connect(self.control.setVisible)
            self.control.updatingCheckedItemList.connect(self._ticked)
            self.control.populationFinished.connect(self._restore)
            self.control.populationFinished.connect(self._fit)
            self.control.filter_le.textChanged.connect(lambda *_args: QTimer.singleShot(0, self._fit))
        if mode != SINGLE:
            layout.addWidget(self.control)
        self._column.insertWidget(0, slot)
        slot.setVisible(not self._reads)
        self._name_control()
        guard_input_wheel(slot, lists=True)

    def name_fields(self, name):
        """Name its fields after the widget (``name``: its title), for a screen reader."""
        self._title = name
        self.targets.setAccessibleName(names_joined(
            QCoreApplication.translate("FilterMateDockWidget", "Layers to filter"), name))
        self._name_control()

    def _name_control(self):
        if self.selection is not None:
            self.selection.setAccessibleName(names_joined(self.selection.text(), self._title))
            for field in (self.control.filter_le, *self.control.list_widgets.values()):
                field.setAccessibleName(self._title)
            return
        for field in (self.control, *self.control.findChildren(QComboBox)):
            field.setAccessibleName(self._title)
        if self.previous is not None:
            self.previous.setAccessibleName(names_joined(_tr("Previous feature"), self._title))
            self.next.setAccessibleName(names_joined(_tr("Next feature"), self._title))

    def _step_button(self, parent, name, step):
        """The button of the feature before (``step`` -1) or after (1) the one chosen; off at the end of the list."""
        button = KeyedButton("↑" if step < 0 else "↓", parent)  # the theme gives it its arrow (ModuleTab.STEP_ICONS)
        button.setObjectName(name)
        button.setFlat(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        # A click leaves the keyboard in the picker, where Up and Down do the same; Tab still reaches the button.
        button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        side = self.control.sizeHint().height()
        if side > 0:
            button.setFixedSize(side, side)  # square, as high as the picker beside it
        button.setToolTip(self._step_tip(step, False))
        button.setEnabled(False)  # until the list is read (``_update_steps``)
        button.clicked.connect(lambda _checked=False: self.step(step))
        return button

    def refill(self):
        """Read the source again: the list, the picker or the expression are filled from the layer."""
        self._user_acted = False  # what the picker reports from now on answers the program, until the user acts
        self._typed = False
        self._check_targets()
        if self._reads:
            # Nothing is listed in a control that is away. What it reports when it lets go of its layer is no gesture
            # of the user, and the copy of the stage goes: it would hold its provider open for nothing.
            was, self._loading = self._loading, True
            try:
                self._detach()
            finally:
                self._loading = was
            self._drop_clone(self._take_clone())
            return
        layer = self._read_layer()
        mode = self.widget.get("mode")
        if layer is None or (mode != CUSTOM and self._key_index(layer) < 0):
            # Its layer, or its key field, is gone: nothing can be listed, and the panel says it cannot filter
            # with it. QgsFields.field(name) raised KeyError here, and the panels of the project did not open.
            self._detach()
            return
        self._loading = True
        try:
            if mode == SINGLE:
                self._fill_single(layer)
            elif mode == CUSTOM:
                self.control.setLayer(layer)
                self.control.setExpression(self.widget.get("expression", ""))
            else:
                self._fill_list(layer)
        finally:
            self._loading = False
        if self.selection is not None:
            self._restore()

    def _detach(self):
        """The controls let go of the layer they listed."""
        self._fid = None
        if self.selection is not None:
            self.control.reset()
        elif self.control is not None:
            self.control.setLayer(None)
            self._hold(None)

    def _fill_single(self, layer):
        self._user_acted = False
        self.control.setLayer(layer)
        self._hold(layer)
        if self.widget.get("expression"):
            # After the layer: QGIS names the features as a layer just set does, whatever was asked before. The list
            # named them one way and the field another (2026-12-30)
            self.control.setDisplayExpression(self.widget["expression"])
        self._show_chosen(layer)

    def _hold(self, layer):
        """The picker of one feature lists ``layer`` now (None: no layer): it is told when that one is deleted.

        2026-12-30: up to 3.44.13 and 4.2.0, QGIS keeps the layer of a picker by its address alone, and reads it there
        each time it draws the feature chosen. The layer removed, or the project closed, with the panel in view: QGIS
        3.22 and 3.28 died. The picker of EXPLORING lets go the same way (``_connect_feature_picker_layer_deletion``).
        """
        if layer is self._held:
            return
        if self._held is not None:
            try:
                self._held.willBeDeleted.disconnect(self._layer_deleted)
            except (RuntimeError, TypeError):  # deleted
                pass
        self._held = layer
        if layer is not None:
            layer.willBeDeleted.connect(self._layer_deleted)

    def _layer_deleted(self):
        """The layer of the picker, or the copy it read, is being deleted: the picker lets go of it at once. What it
        reports from now on, a list that was being read or a name half typed, is no choice: the one made stays."""
        self._held = None
        self._user_acted = self._typed = False
        self.control.setLayer(None)

    def _show_chosen(self, layer):
        """The picker on the feature chosen, or on its empty entry, and its field on its name."""
        found = self._features_of(layer, self.widget.get("chosen", [])[:1])
        self._fid = found[0].id() if found else None
        self._set_picker()
        self._show_name()

    def _set_picker(self):
        """The picker on ``_fid`` (on its empty entry for none); what it reports of it is no choice."""
        if self._held is None:
            # QGIS makes the empty entry from the fields of the layer, and dies when there is none, unless its list
            # has that entry already: 3.44 and 4.4 died of it as a layer went while its list was read
            return
        was, self._loading = self._loading, True
        try:
            if self._fid is not None:
                self.control.setFeature(self._fid)
            else:
                clear_feature_picker_feature(self.control)
        finally:
            self._loading = was

    def _fill_list(self, layer):
        props = dict(infos=dict(primary_key_name=self.widget["key"],
                                primary_key_is_numeric=self.widget.get("key_numeric", True)),
                     exploring=dict(multiple_selection_expression=self.widget.get("expression", "")))
        self.control.reset()  # a list is kept per layer: the clone of a stage, or the source again, starts afresh
        self.control.setLayer(layer, props)
        guard_input_wheel(self.control, lists=True)  # the list is a new one
        chain(self.selection, [self.control])  # the last Tab stop of the window until then

    def _restore(self):
        was, self._loading = self._loading, True
        try:
            self.control.setCheckedFeatureIds(self.widget.get("chosen", []), emit_signal=False)
            self._caption()
        finally:
            self._loading = was

    def _caption(self):
        labels = [str(item[0]) for item in self.control.checkedItems()]
        self.selection.setText(", ".join(labels[:4]) or str(len(self.widget.get("chosen", []))) + " ▾")
        self._name_control()

    def _fit(self):
        """The height of the list from its rows: three to eight in view, no blank under a short list."""
        layer = self.control.currentLayer()
        listing = self.control.list_widgets.get(layer.id()) if layer else None
        if listing is None:
            return
        shown = sum(1 for n in range(listing.count()) if not listing.item(n).isHidden())
        row = listing.sizeHintForRow(0) if listing.count() else listing.fontMetrics().height() + 4
        height = min(max(shown, LIST_ROWS[0]), LIST_ROWS[1]) * row + 2 * listing.frameWidth() + 2
        listing.setMinimumHeight(0)
        listing.setMaximumHeight(height)
        self.control.setMaximumHeight(
            self.control.filter_le.sizeHint().height() + self.control.layout.spacing() + height)

    # --- What the user chooses --------------------------------------------------------------------------------

    def _ticked(self, *_args):
        if self._loading:
            return
        self.widget["chosen"] = self.control.getCheckedFeatureIds()[:MAX_CHOSEN]
        self._restore()
        self._emit()

    def _picked(self, feature):
        if self._loading or self._typed:
            return  # filled by the program, or a name being typed: the picker shows the first that contains it
        if not self._user_acted:
            # The picker reloads its model when it likes (a slow source answers late) and then reports a null, or
            # a feature it was given: what it reports without the user's hand on it since the program filled it,
            # or since the choice it already took, is not a choice.
            return
        self._user_acted = False
        valid = feature is not None and feature.isValid()
        key, layer = None, self._read_layer()
        if layer is not None and valid:
            # The picker's feature may hold the attributes of its display only: read the whole one.
            key = _scalar(layer.getFeature(feature.id()).attribute(self.widget.get("key", "")))
        chosen = [] if key is None else [key]
        self._fid = feature.id() if chosen else None
        if chosen == self.widget.get("chosen", [])[:1]:
            return  # the picker saying again what the program told it
        self.widget["chosen"] = chosen
        self._emit()

    def _watch(self, widget):
        """Know when the user acts on ``widget``: a press or a key at it or at what it holds, its popups included.

        The popup of the combo is a window of its own, no child of the picker: it is watched through the combo that
        owns it, and ``activated`` (a choice made in a popup) counts too, as the choice of a completer of the picker.
        The popup of a completer is heard through the application while a name is typed (``_PopupEvents``). Widgets
        the picker makes later are watched as they come (``ChildPolished``).
        """
        for each in [widget, *widget.findChildren(QWidget)]:
            each.installEventFilter(self)  # once, however often: Qt keeps one filter per object
            if each.property(WATCHED):
                continue  # polished again (ChildPolished comes at every polish): its signals are connected already
            each.setProperty(WATCHED, True)
            if isinstance(each, QComboBox):
                each.activated.connect(self._activated)  # its row
                self._watch_view(each.view())
            if isinstance(each, QLineEdit):
                each.textEdited.connect(self._name_typed)  # keys, paste, cut: the user's edits only
                if hasattr(each, "cleared"):  # QgsFilterLineEdit: its button empties the text, no edit of the user's
                    each.cleared.connect(self._name_cleared)
        for completer in widget.findChildren(QCompleter):
            if not completer.property(WATCHED):
                completer.setProperty(WATCHED, True)
                # By its index: two features may bear the name it would give (``activated(str)``)
                completer.activated[QModelIndex].connect(self._completed)

    def _watch_view(self, view):
        if view is not None:
            view.installEventFilter(self)
            if isinstance(view, QAbstractItemView):
                view.viewport().installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt name
        kind = event.type()
        if kind == QEvent.Type.KeyPress and (self._typing_at(watched) and self._key(event)
                                             or self._list_key(watched, event)):
            return True
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            self._user_acted = True
        elif kind == QEvent.Type.FocusOut and self._typed and self._typing_at(watched):
            if event.reason() in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason) or (
                    self._into_list()):
                # Its popup, its list or another window are not leaving it. QComboBox takes the text for one of its
                # entries all the same as its field loses the focus (editingFinished): that is no choice of the user.
                self._kept = True  # until the next key or click (``_popup_event``)
            else:
                self._settle_typed(exact=True)  # the field left
        elif kind == QEvent.Type.ChildPolished and isinstance(event.child(), QWidget):
            self._watch(event.child())
        return False

    def _expression_typed(self, *_args):
        if not self._loading:
            self._timer.start()

    def _commit(self):
        """What waited for its pause: the expression typed, or the feature stepped to."""
        if self._reads:
            return  # its control is away: nothing of it is the choice of the row
        if self.widget.get("mode") == CUSTOM:
            self._commit_expression()
        elif self.widget.get("chosen") != self.applied.get("chosen"):
            self._emit()

    # --- The gestures of one feature ------------------------------------------------------------------------

    def _combo(self):
        """The list of the picker of one feature (a child of QgsFeaturePickerWidget); None in another mode."""
        if self.widget.get("mode") != SINGLE or self.control is None:
            return None
        return self.control.findChild(QComboBox)

    def _line(self):
        """Where a name is typed at the picker: the line of its list."""
        combo = self._combo()
        line = combo.lineEdit() if combo is not None and combo.isEditable() else None
        return line if line is not None else self.control.findChild(QLineEdit)

    def _into_list(self):
        """Whether the focus went to the list of the picker: Alt+Down opens it over the name typed, and QComboBox
        then gives its view the focus for another reason than its popup."""
        combo = self._combo()
        return combo is not None and QApplication.focusWidget() is combo.view()

    def _typing_at(self, watched):
        """Whether ``watched`` is where the keys of the picker of one feature go (its list, or the line of it)."""
        return (self.widget.get("mode") == SINGLE and isinstance(watched, (QComboBox, QLineEdit))
                and self.control is not None and (watched is self.control or self.control.isAncestorOf(watched)))

    def _picker_model(self):
        """The model of the picker as QGIS types it (its search, whether it is reading), None when it cannot be."""
        combo = self._combo()
        if combo is None or combo.model().metaObject().className() != "QgsFeaturePickerModel":
            return None  # cast only what is one: a cast of another model would call into what it is not
        try:
            from qgis.core import QgsFeaturePickerModel
            from qgis.PyQt import sip
            typed = sip.cast(combo.model(), QgsFeaturePickerModel)
        except (ImportError, AttributeError, TypeError):  # not a picker of QGIS
            return None
        return typed if isinstance(typed, QAbstractItemModel) else None

    def _shown(self):
        """``[(feature id, name)]`` of the list of the picker as it shows it: its order, the text searched in it, the
        source of the stage of the last pass; its empty entry left out."""
        combo = self._combo()
        listed = combo.model() if combo is not None else None
        found = []
        for number in range(listed.rowCount() if listed is not None else 0):
            index = listed.index(number, 0)
            fid = listed.data(index, FEATURE_ID_ROLE)
            if isinstance(fid, int) and not isinstance(fid, bool) and fid != FID_NULL:
                found.append((fid, str(listed.data(index) or "")))
        return found

    def _current_id(self):
        """The id of the feature the picker shows as chosen; None on its empty entry."""
        combo = self._combo()
        if combo is None or combo.currentIndex() < 0:
            return None
        fid = combo.model().data(combo.model().index(combo.currentIndex(), 0), FEATURE_ID_ROLE)
        return fid if isinstance(fid, int) and not isinstance(fid, bool) and fid != FID_NULL else None

    def _fid_at(self, index):
        """The id of the feature of an entry of the picker's list (or of its completer); None for its empty entry."""
        fid = index.data(FEATURE_ID_ROLE) if index is not None and index.isValid() else None
        return fid if isinstance(fid, int) and not isinstance(fid, bool) and fid != FID_NULL else None

    # --- The features in the order of their names -----------------------------------------------------------------

    def _expression(self, layer):
        """The display expression of the picker: the one of the widget, else the one of the layer."""
        return self.widget.get("expression") or layer.displayExpression()

    def _key_of(self, layer):
        return (layer, layer.subsetString(), self._expression(layer))

    def _counted(self, layer):
        """How many features the picker lists (-1 when the provider does not know, or when PostgreSQL only guesses: a
        filter, a view), counted once per layer and stage."""
        key = (layer, layer.subsetString())
        if self._count is None or self._count[0] != key:
            from ...adapters.qgis.feature_count import estimated_count, told_count
            count = told_count(layer) if estimated_count(layer) else layer.featureCount()
            self._count = (key, -1 if count is None else count)
        return self._count[1]

    def _too_many(self, layer):
        return self._counted(layer) > order_limits(layer)[1]

    def _ordered(self, build=True):
        """The features the picker lists, by name then id (``ordered_features``): read once, again when the layer, its
        stage, its display or its data change. None when there is no layer, when they are not read yet and ``build``
        is False, or when they are too many (``MAX_ORDERED``)."""
        layer = self._read_layer() if self.widget.get("mode") == SINGLE else None
        if layer is None:
            return None
        key = self._key_of(layer)
        if self._order is not None and self._order[0] == key:
            return self._order[1]
        if not build or self._too_many(layer):
            return None
        self._watch_data(layer)
        most = order_limits(layer)[1]
        fids, names = ordered_features(layer, key[2], most)
        if len(fids) > most:  # what PostgreSQL did not count, or a table that grew since it did
            self._count = (key[:2], len(fids))
            return None
        order = _Order(fids, names, {fid: index for index, fid in enumerate(fids)})
        self._order = (key, order)
        return order

    def _watch_data(self, layer):
        """The order of ``layer`` dropped when its features change (edited, added, deleted, its source reloaded)."""
        if self._data_watched is layer:
            return
        if self._data_watched is not None:
            try:
                self._data_watched.dataChanged.disconnect(self._drop_order)
                self._data_watched.layerModified.disconnect(self._drop_order)
            except (RuntimeError, TypeError):  # deleted, or never connected
                pass
        self._data_watched = layer
        layer.dataChanged.connect(self._drop_order)
        layer.layerModified.connect(self._drop_order)

    def _drop_order(self, *_args):
        self._order = self._count = None
        self._steps_timer.start()

    def _name_of(self, fid):
        """The name the picker shows of the feature ``fid`` of the layer it lists."""
        order = self._ordered(build=False)
        if order is not None and fid in order.rank:
            return order.names[order.rank[fid]]
        layer = self._read_layer()
        return display_name(layer, self._expression(layer), fid) if layer is not None else ""

    # --- The picker kept on the choice ----------------------------------------------------------------------------

    def _show_name(self):
        """The field of the picker shows the name of the choice, exactly, or the empty entry: never a name typed and
        settled, a name the list completed, nor the name of another feature. Nothing while a name is typed."""
        line = self._line()
        if line is None or self._typed:
            return
        text = self._name_of(self._fid) if self._fid is not None else QgsApplication.nullRepresentation()
        if line.text() != text:
            line.setText(text)  # no textEdited: no name typed

    def _follow(self):
        """The picker on the choice again, its list whole, its field on its name, once it reloaded on its own: a feature
        beyond its fetch limit is not in the list it reads again, and it moves to its first entry."""
        if self._typed or self._loading or self._held is None:
            return
        self._unsearch()
        if self._current_id() != self._fid:
            self._set_picker()
            self._user_acted = False
        self._show_name()

    def _step_tip(self, step, over, most=None):
        if over:
            return _tr("No previous or next feature: the layer has more than {} features. Type a name, then "
                       "Enter.").format(QLocale().toString(MAX_ORDERED if most is None else most))
        return _tr("Previous by name (Up)") if step < 0 else _tr("Next by name (Down)")

    def _update_steps(self):
        """The picker brought back to the choice (``_follow``), and the buttons of the feature before and after: off at
        either end of the features by name, and on a layer too large to go through, which their tooltip says. On a
        layer of more than EAGER_ORDERED features, they are on until the first step reads them."""
        if self.previous is None:
            return
        self._follow()
        layer = self._read_layer()
        count = self._counted(layer) if layer is not None else 0
        eager, most = order_limits(layer) if layer is not None else (EAGER_ORDERED, MAX_ORDERED)
        over = count > most
        order = None if over or layer is None else self._ordered(build=eager >= 0 and count <= eager)
        if order is not None:
            before, after = (neighbour(order.fids, self._fid, step) is not None for step in (-1, 1))
        else:
            before = after = not over and count != 0
        for button, step, enabled in ((self.previous, -1, before), (self.next, 1, after)):
            button.setEnabled(enabled)
            tip = self._step_tip(step, over, most)
            if button.toolTip() != tip:
                button.setToolTip(tip)

    def step(self, step):
        """Choose the feature before (``step`` -1) or after (1) the one chosen, by name (``ordered_features``): every
        feature of the stage is reached, whatever the list of the picker holds, searches or is reading.

        The choice is said after the pause of the other controls (``flush`` says it at once): steps close together
        are one change, the last one, and a panel that applies by itself runs one pass. A name being typed is
        forgotten: the step goes from the choice.

        Returns:
            True when another feature is chosen; False at either end, or on a layer too large to go through.
        """
        if self.widget.get("mode") != SINGLE or self._loading:
            return False
        if self._typed:
            self._forget_typed()
        order = self._ordered()
        target = neighbour(order.fids, self._fid, step) if order is not None else None
        if target is None:
            self._update_steps()
            return False
        return self._choose(target, at_once=False)

    def _choose(self, fid, at_once):
        """The feature ``fid`` of the layer listed becomes the choice; said now, or after the pause (``step``)."""
        feature = self._read_layer().getFeature(fid) if self._read_layer() is not None else None
        valid = feature is not None and feature.isValid()
        key = _scalar(feature.attribute(self.widget.get("key", ""))) if valid else None
        if key is None:
            return False
        self._fid = fid
        self._set_picker()
        self._user_acted = False  # what the picker reports from now on answers the program, until the user acts
        self.widget["chosen"] = [key]
        if at_once:
            self._timer.stop()
            self._commit()
        else:
            self._timer.start()
        self._show_name()
        self._update_steps()
        return True

    def _clear_choice(self):
        """No feature chosen, said at once; True when there was one."""
        changed = bool(self.widget.get("chosen"))
        self.widget["chosen"] = []
        self._fid = None
        self._timer.stop()
        self._show_again()
        if changed:
            self._emit()
        return changed

    # --- A name typed -----------------------------------------------------------------------------------------------

    def _typed_text(self):
        """The name typed at the picker: its text, without the end the list completed it with (selected); nothing for
        the empty entry its button leaves (QgsFilterLineEdit.isNull)."""
        line = self._line()
        if line is None or (callable(getattr(line, "isNull", None)) and line.isNull()):
            return ""
        text = line.text()
        if line.hasSelectedText() and line.selectionStart() + len(line.selectedText()) == len(text):
            return text[:line.selectionStart()]
        return text

    def _key(self, event):
        """A key at the picker of one feature; True when the row took it.

        Up and Down choose the feature before or after (``step``), at either end they do nothing (the list is not
        walked round). Enter chooses what the name typed names (``_settle_typed``); Escape forgets it. A key that
        writes begins a name (``_name_typed``, which the edits of the text say too: a paste, a cut).
        """
        key = event.key()
        plain = event.modifiers() in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)
        if plain and key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.step(-1 if key == Qt.Key.Key_Up else 1)
            return True
        if self._typed and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._settle_typed(exact=False)
            return True
        if self._typed and key == Qt.Key.Key_Escape:
            self._forget_typed()
            return True
        if (event.text() and event.text().isprintable()) or self._erases(key):
            self._name_typed()  # before the picker reads the key: what it shows of it is no choice
        return False

    def _erases(self, key):
        """Whether Backspace or Delete takes something out of the text of the picker (not at an end of it)."""
        line = self._line()
        if line is None or key not in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) or not line.text():
            return False
        if line.hasSelectedText():
            return True
        return line.cursorPosition() > 0 if key == Qt.Key.Key_Backspace else line.cursorPosition() < len(line.text())

    def _popup_event(self, watched, event):
        """A key or a click at the popup of the completer of the picker while a name is typed; True when the row
        took it (``_PopupEvents``).

        Qt sends the keys to the popup while it is open, and the completer hands Enter to QComboBox, which chooses as
        it likes. Enter chooses the entry the user moved to in the popup, else what the name typed names, as at the
        field; Escape forgets the name typed; a click chooses the entry clicked, by its id.
        """
        self._kept = False  # a key or a click of the user: an entry QComboBox reports now is theirs
        popup = QApplication.activePopupWidget()
        if (not self._typed or not isinstance(popup, QAbstractItemView) or self.widget.get("mode") != SINGLE
                or not self._typing_at(QApplication.focusWidget())):
            return False
        if event.type() == QEvent.Type.KeyPress and watched is popup:
            if event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
                return False
            popup.hide()
            if event.key() == Qt.Key.Key_Escape:
                self._forget_typed()
            elif popup.currentIndex().isValid():
                self._take(self._fid_at(popup.currentIndex()))
            else:
                self._settle_typed(exact=False)
            return True
        if (event.type() == QEvent.Type.MouseButtonRelease and watched is popup.viewport()
                and event.button() == Qt.MouseButton.LeftButton):
            index = popup.indexAt(event.position().toPoint() if hasattr(event, "position") else event.pos())
            if index.isValid():
                popup.hide()
                self._take(self._fid_at(index))
                return True
        return False

    def _list_key(self, watched, event):
        """Escape in the popup of the list of the picker while a name is typed: the name typed is forgotten, as at the
        field (Enter there chooses its entry, by ``activated``)."""
        combo = self._combo()
        if not self._typed or combo is None or watched is not combo.view() or event.key() != Qt.Key.Key_Escape:
            return False
        combo.hidePopup()
        self._forget_typed()
        return True

    def _name_typed(self, *_args):
        """The user edits the text of the picker: a name being typed, what the picker shows meanwhile is no choice."""
        if not self._loading and self.widget.get("mode") == SINGLE:
            self._typed = True

    def _name_cleared(self, *_args):
        """The button of the text of the picker emptied it: no feature chosen, without waiting for Enter."""
        if not self._loading and self.widget.get("mode") == SINGLE and (self._typed or self._user_acted):
            self._typed = False
            self._clear_choice()

    def _settle_typed(self, exact):
        """The name typed at the picker becomes the choice, said at once, or it is forgotten.

        Enter (``exact`` False) takes the first feature by name (``ordered_features``) whose name is the one typed,
        else starts with it, else contains it (``spatial.typed_match``), without regard to case; the name of the
        choice typed again keeps it (two features may bear it). The field left, or Filter clicked (``exact``), keep an
        exact name only: a fragment typed and left is no choice. A name typed away is no feature chosen. Whatever
        happens, the field shows the name of the choice, and the list is whole again.

        Returns:
            True when the choice changed.
        """
        typed = self._typed_text().strip()
        self._typed = False
        if not typed:
            return self._clear_choice()
        if self._fid is not None and self._name_of(self._fid).strip().casefold() == typed.casefold():
            self._show_again()
            return False
        layer = self._read_layer()
        if layer is None:
            return False
        order = self._ordered()
        if order is not None:
            fids, names = order.fids, order.names
        elif self._too_many(layer):
            fids, names = matching_features(layer, self._expression(layer), typed)
        else:
            fids, names = [], []
        index = typed_match(names, typed)
        if index is not None and exact and names[index].strip().casefold() != typed.casefold():
            index = None
        if index is None:
            self._show_again()
            return False
        before = list(self.applied.get("chosen") or [])
        chosen = self._choose(fids[index], at_once=True)
        self._unsearch()
        self._show_name()
        return chosen and self.widget.get("chosen") != before

    def _forget_typed(self):
        """Escape: the name typed goes, the picker shows the choice again."""
        self._typed = False
        self._show_again()

    def _show_again(self):
        """The picker back on the choice, its list whole, its field on its name."""
        self._unsearch()
        if self._read_layer() is None:
            return
        self._set_picker()
        self._user_acted = False
        self._show_name()

    def _unsearch(self):
        """The list of the picker no longer limited to the text searched (kept by QGIS after a choice)."""
        model = self._picker_model()
        if model is not None and model.filterValue():
            model.setFilterValue("")

    def _take(self, fid):
        """The feature ``fid`` of the list (None: its empty entry) becomes the choice, said at once."""
        self._typed = False
        if fid is None:
            self._clear_choice()
        elif not self._choose(fid, at_once=True):
            self._show_again()
        self._unsearch()

    def _activated(self, row):
        """An entry of the list of the picker chosen by the user (its popup, a key, the wheel): the feature the picker
        then reports is the user's choice (``_picked``). While a name is typed, it is the entry chosen, read by its row:
        what the picker reports of it may come before the name typed is done with."""
        self._user_acted = True
        combo = self._combo()
        if self._typed and not self._kept and combo is not None:
            self._take(self._fid_at(combo.model().index(row, 0)))

    def _completed(self, index):
        """An entry of the popup of the completer of the picker chosen by the user: that feature, by its index."""
        self._user_acted = True
        self._take(self._fid_at(index))

    def _commit_expression(self):
        typed = self.control.expression().strip()
        if typed != self.widget.get("expression", ""):
            self.widget["expression"] = typed
            self._emit()

    # --- Whether it can filter ----------------------------------------------------------------------------------

    def _key_index(self, layer):
        """Where the key field of the choice is in ``layer``; -1 when it is gone (renamed, removed)."""
        return layer.fields().lookupField(self.widget.get("key", "")) if layer is not None else -1

    def _check_targets(self, *_args):
        valid, reason = self._diagnose()
        self.error.setText(reason)
        self.error.setVisible(bool(reason))
        if valid != self._valid:
            self._valid = valid
            self.validity_changed.emit(valid)

    def _diagnose(self):
        """(whether the panel can filter with this row, the reason when it cannot)."""
        layer = layer_of(self.widget, self._project)
        if layer is None:
            return False, ""  # the panel already says its layer is no longer in the project
        if classify_layer(layer).is_remote_service:
            return False, QCoreApplication.translate("Modules", WEB_SERVICE_SOURCE)
        if not self._reads and self.widget.get("mode") != CUSTOM and self._key_index(layer) < 0:
            return False, _tr("Its key field is no longer in the layer: edit the widget to choose another.")
        if not self.widget.get("targets"):
            # No layer to filter ticked: the row filters nothing (``spatial.acts``) and says what it waits for. The
            # panel can filter all the same, with its other rows, and to take off what it held.
            return True, _tr("Tick the layers to filter.")
        if not any(layer_of(target, self._project) is not None for target in self.widget.get("targets", ())):
            return False, _tr("None of its target layers is in the project any more.")
        expression = (self.widget.get("expression") or "").strip()
        if not self._reads and self.widget.get("mode") == CUSTOM and expression and is_display_expression(expression):
            # The rule EXPLORING shares (spatial.chooses) reads it as a display: no step, which was said nowhere.
            return True, _tr("Not read as a selection: the filter is skipped. Write a comparison, such as "
                             "regexp_match(\"name\", '^A').")
        return True, ""
