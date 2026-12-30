# -*- coding: utf-8 -*-
"""
Custom Widgets for FilterMate

EPIC-1 Migration: Restored from before_migration/modules/widgets.py
Date: January 2026 - Updated with full functionality restoration

Custom QGIS widgets not available in qgis.gui:
- QgsCheckableComboBoxLayer: Multi-select layer combobox with context menu and geometry filtering
- QgsCheckableComboBoxFeaturesListPickerWidget: Multi-select feature picker with async loading
- ListWidgetWrapper: Feature list storage with sorting capabilities
- ItemDelegate: Custom delegate for checkable items with icons

Usage:
    from ui.widgets.custom_widgets import QgsCheckableComboBoxLayer, QgsCheckableComboBoxFeaturesListPickerWidget

    combo = QgsCheckableComboBoxLayer(parent)
    combo.addItem(icon, "Layer Name", {"layer_geometry_type": "GeometryType.Point"})
    selected_layers = combo.checkedItems()

    feature_picker = QgsCheckableComboBoxFeaturesListPickerWidget(config, parent)
    feature_picker.setLayer(layer, layer_props)
    selected_features = feature_picker.checkedItems()
"""

import gc
import logging
import time
import traceback
import weakref
from functools import partial

from qgis.PyQt.QtCore import (
    QCoreApplication,
    QEvent,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    pyqtSignal
)
from qgis.PyQt.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
    QStandardItem,
    QStandardItemModel
)
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:  # QGIS < 3.34.2 (Qt5): QAction is in QtWidgets
    from qgis.PyQt.QtWidgets import QAction
from qgis.PyQt.QtWidgets import (
    QApplication,
    QComboBox,
    QLineEdit,
    QListView,
    QListWidget,
    QMenu,
    QSizePolicy,
    QStyle,
    QStyleOptionViewItem,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget
)
from qgis.core import (
    QgsApplication,
    QgsExpression,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsFeatureRequest,
    QgsTask
)

# Import safe iteration utilities for OGR/GeoPackage error handling
from ...infrastructure.utils import safe_iterate_features, is_layer_valid
from .check_field import paint_closed

# PERF 2026-09-13: an identical feature-list population request (same layer,
# display expression, subset, sort and mode) issued within this delay of a
# completed one is skipped. setLayer() followed by setDisplayExpression()
# during a layer change rebuilt the same list twice.
POPULATE_DEDUPE_SECONDS = 3.0


def feature_picker_limit() -> int:
    """Row limit of the exploring feature pickers (APP.OPTIONS.EXPLORATION.feature_picker_limit)."""
    try:
        from ...config.config import ENV_VARS, _get_option_value
        exploration = ENV_VARS.get('CONFIG_DATA', {}).get('APP', {}).get('OPTIONS', {}).get('EXPLORATION', {})
        return int(_get_option_value(exploration.get('feature_picker_limit'), 1000) or 0)
    except (ImportError, AttributeError, TypeError, ValueError):
        return 1000


def apply_feature_picker_fetch_limit(picker) -> None:
    """Bound the rows fetched by a QgsFeaturePickerWidget to ``feature_picker_limit``.

    PERF 2026-09-13: the single-selection picker fetched every feature of the
    current layer (its model has no limit by default), one full scan of a
    filtered PostgreSQL layer at each layer change. Call it before
    ``setLayer()`` so the model fetches once, with the limit. A no-op on QGIS
    versions without ``setFetchLimit``.
    """
    limit = feature_picker_limit()
    if limit <= 0 or picker is None or not hasattr(picker, 'setFetchLimit'):
        return
    try:
        if hasattr(picker, 'fetchLimit') and picker.fetchLimit() == limit:
            return
        picker.setFetchLimit(limit)
    except (RuntimeError, TypeError, AttributeError) as exc:
        logger.debug(f"apply_feature_picker_fetch_limit: skipped ({exc})")


# FID_NULL of the QGIS API (the lowest qint64), not exposed to Python. -1 would add a "(-1)" row.
_FID_NULL = -(2 ** 63)


def clear_feature_picker_feature(picker) -> None:
    """Select no feature on a QgsFeaturePickerWidget (it needs ``setAllowNull(True)``).

    The picker keeps its feature id across ``setLayer()``: without this, the feature
    with the same id on the next layer shows up as selected, and is filtered on.

    Without its signals (2026-12-08): ``featureChanged`` with no feature is the user choosing the
    empty row of the list, which empties the choice of EXPLORING. The picker emits it at once.
    """
    try:
        blocked = picker.blockSignals(True)
        try:
            picker.setFeature(_FID_NULL)
        finally:
            picker.blockSignals(blocked)
    except (RuntimeError, TypeError, AttributeError, OverflowError) as exc:
        logger.debug(f"clear_feature_picker_feature: skipped ({exc})")


def feature_picker_is_empty(picker) -> bool:
    """True when a QgsFeaturePickerWidget shows the empty row of its list.

    No valid feature is not enough: a feature set by program that the list has not read yet is
    shown as ``(id)`` and has no valid feature until QGIS has read it, 100 ms later on a file,
    much later on a slow source; a text typed that finds nothing shows no row at all.
    """
    try:
        if picker.feature().isValid():
            return False
        combo = picker.findChild(QComboBox)
        return combo is not None and combo.itemText(combo.currentIndex()) == QgsApplication.nullRepresentation()
    except (RuntimeError, TypeError, AttributeError) as exc:
        logger.debug(f"feature_picker_is_empty: skipped ({exc})")
        return False


logger = logging.getLogger('FilterMate.UI.Widgets.CustomWidgets')


# Target layers of FILTERING may be vector, raster or point cloud layers (FilterMate 5):
# each item carries a short hint of what the filter does to it, right-aligned in the list.
TARGET_HINT_ROLE = 0x0101  # Qt.UserRole + 1
# Line / polygon targets: True / False = tested by their centroids or not (None: not applicable).
CENTROID_ROLE = 0x0102  # Qt.UserRole + 2
CENTROID_TOGGLE_SIZE = 16
COVERAGE_GEOMETRY_KINDS = {'GeometryType.Raster': 'raster', 'GeometryType.PointCloud': 'point_cloud'}


def target_kind(geometry_type) -> str:
    """``'vector'``, ``'raster'`` or ``'point_cloud'`` from a ``layer_geometry_type`` value."""
    return COVERAGE_GEOMETRY_KINDS.get(str(geometry_type or ''), 'vector')


class ItemDelegate(QStyledItemDelegate):
    """
    Custom item delegate for checkable combobox items with icons.

    Restored from before_migration/modules/widgets.py for full functionality.
    Provides custom painting for checkbox + icon + text layout.
    """

    def __init__(self, parent=None, *args):
        QStyledItemDelegate.__init__(self, parent, *args)
        self.parent = parent

    def sizeHint(self, option, index):
        # BUGFIX: Return fixed size hint for consistent row height
        # Match QGIS standard layer item height
        return QSize(200, 20)  # Width ignored by view, height = 20px

    def getCheckboxRect(self, option):
        return QRect(4, 4, 18, 18).translated(option.rect.topLeft())

    @staticmethod
    def trailing_layout(rect, metrics, index):
        """``(centroid toggle rect or None, hint x, hint width)`` at the right of an item."""
        hint = index.data(TARGET_HINT_ROLE)
        hint_width = metrics.horizontalAdvance(hint) + 12 if hint else 0
        hint_x = rect.x() + rect.width() - hint_width
        toggle = None
        if index.data(CENTROID_ROLE) is not None:
            size = CENTROID_TOGGLE_SIZE
            toggle = QRect(hint_x - size - 6, rect.y() + (rect.height() - size) // 2, size, size)
        return toggle, hint_x, hint_width

    @staticmethod
    def paint_centroid_toggle(painter, rect, on, color):
        """Centroid glyph of the mockup (square, centre dot); on: on a tinted rounded square."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        glyph = QColor(color)
        if on:
            fill = QColor(color)
            fill.setAlphaF(0.18)
            painter.setPen(QPen(Qt.PenStyle.NoPen))
            painter.setBrush(QBrush(fill))
            painter.drawRoundedRect(rect, 3, 3)
        else:
            glyph.setAlphaF(0.35)
        pen = QPen(glyph)
        pen.setWidthF(1.3)
        painter.setPen(pen)
        painter.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        # QRect.center() truncates half pixels and shifts the dot towards the top left.
        inner = QRectF(rect).adjusted(3, 3, -3, -3)
        painter.drawRect(inner)
        painter.setBrush(QBrush(glyph))
        # PyQt6 has no drawEllipse(QPoint, float, float): the centre must be a QPointF.
        painter.drawEllipse(QPointF(inner.center()), 1.6, 1.6)
        painter.restore()

    def getItemRect(self, item):
        size_hint = item.sizeHint()
        return QRect(0, 0, size_hint.width(), size_hint.height())

    def paint(self, painter, option, index):
        painter.save()

        # BUGFIX: Use fixed icon size instead of option.decorationSize which can be (0,0)
        # Standard QGIS icon size for layer items
        ICON_SIZE = 16
        CHECKBOX_WIDTH = 22  # Space for checkbox (18px + 4px margin)

        x, y, dx, dy = option.rect.x(), option.rect.y(), option.rect.width(), option.rect.height()

        # A layer listed only to say why it is no target (add_unfilterable_item): greyed, no check box.
        enabled = bool(index.flags() & Qt.ItemFlag.ItemIsEnabled)
        if not enabled:
            painter.setOpacity(0.5)

        # Decoration - Draw icon FIRST, positioned after checkbox
        # v4.0.2: Simplified - icon is now properly stored via setData(icon, Qt.ItemDataRole.DecorationRole)
        pic = index.data(Qt.ItemDataRole.DecorationRole)

        icon_drawn = False
        if pic:
            if isinstance(pic, QIcon):
                if not pic.isNull():
                    # Draw icon with fixed size, positioned after checkbox
                    icon_x = x + CHECKBOX_WIDTH
                    icon_y = y + (dy - ICON_SIZE) // 2  # Center vertically
                    pixmap = pic.pixmap(ICON_SIZE, ICON_SIZE)
                    painter.drawPixmap(icon_x, icon_y, pixmap)
                    icon_drawn = True
            elif isinstance(pic, QPixmap):
                icon_x = x + CHECKBOX_WIDTH
                icon_y = y + (dy - ICON_SIZE) // 2
                painter.drawPixmap(icon_x, icon_y, pic.scaled(ICON_SIZE, ICON_SIZE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                icon_drawn = True

        # Draw text AFTER icon
        text = index.data(Qt.ItemDataRole.DisplayRole)
        if text:
            # Position text after checkbox + icon + margins
            text_x = x + CHECKBOX_WIDTH + (ICON_SIZE + 4 if icon_drawn else 0)
            text_y = y + dy // 2 + 4  # Center vertically with offset
            # FilterMate 5: what the filter does to this target, muted and right-aligned;
            # the layer name is elided before it rather than drawn under it.
            hint = index.data(TARGET_HINT_ROLE)
            metrics = painter.fontMetrics()
            toggle, hint_x, hint_width = self.trailing_layout(option.rect, metrics, index)
            right = toggle.x() - 4 if toggle is not None else hint_x - 4
            available = max(0, right - text_x)
            painter.drawText(text_x, text_y, metrics.elidedText(text, Qt.TextElideMode.ElideRight, available))
            if hint:
                muted = QColor(painter.pen().color())
                muted.setAlphaF(0.6 if enabled else 1.0)  # a greyed row is muted already
                painter.save()
                painter.setPen(muted)
                painter.drawText(hint_x + 4, text_y, hint)
                painter.restore()
            if toggle is not None:
                self.paint_centroid_toggle(painter, toggle, bool(index.data(CENTROID_ROLE)), painter.pen().color())

        # Indicate Selected
        painter.setPen(QPen(Qt.PenStyle.NoPen))
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setBrush(QBrush(QColor(0, 70, 240, 128)))
        else:
            painter.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        painter.drawRect(QRect(x, y, dx, dy))

        # Checkstate
        value = index.data(Qt.ItemDataRole.CheckStateRole)
        if value is not None and index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            opt = QStyleOptionViewItem()
            opt.rect = self.getCheckboxRect(option)
            opt.state = opt.state & ~QStyle.StateFlag.State_HasFocus
            if value == Qt.CheckState.Unchecked:
                opt.state |= QStyle.StateFlag.State_Off
            elif value == Qt.CheckState.PartiallyChecked:
                opt.state |= QStyle.StateFlag.State_NoChange
            elif value == Qt.CheckState.Checked:
                opt.state = QStyle.StateFlag.State_On
            style = QApplication.style()
            style.drawPrimitive(
                QStyle.PrimitiveElement.PE_IndicatorItemViewItemCheck, opt, painter, None
            )

        painter.restore()


class QgsCheckableComboBoxLayer(QComboBox):
    """
    A checkable combobox for selecting multiple layers with context menu.

    Restored from before_migration/modules/widgets.py with full functionality:
    - Custom ItemDelegate for checkbox + icon + text
    - Context menu with Select All, Deselect All, filter by geometry type
    - Custom paintEvent showing the names checked that fit, then how many are left
    - Event filter for left/right click handling

    Signals:
        checkedItemsChanged: Emitted when the selection changes (list of layer names)
    """

    checkedItemsChanged = pyqtSignal(list)
    centroidsChanged = pyqtSignal(list)  # ids of the targets tested by their centroids
    populated = pyqtSignal()  # items were added: emitted once the filling is over (next event loop pass)
    tip = None  # tip(names): its tooltip, written as it opens (a click on a line emits itemChanged of the model alone)

    def __init__(self, parent=None):
        super(QgsCheckableComboBoxLayer, self).__init__(parent)

        self.parent = parent

        # Dimensions managed by QSS (20px standard height from resources/styles/default.qss)
        # Width and size policy still configured in Python for layout flexibility
        self.setMinimumWidth(30)
        self.setMaximumWidth(16777215)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        # Match comboBox_filtering_current_layer (QgsMapLayerComboBox) visual sizing:
        # - font Segoe UI Semibold 10pt (vs the historical 8pt that rendered ~16px tall)
        # - iconSize 36x20 forces sizeHint to ~26-28px so QSS's max-height:20px on the
        #   generic combobox selector does NOT clamp the widget shorter than the sibling
        #   QgsMapLayerComboBox row.
        font = QFont("Segoe UI Semibold", 10)
        font.setBold(True)
        self.setFont(font)
        self.setIconSize(QSize(36, 20))

        self._target_hints = False  # FILTERING targets: hint of the filter effect per layer kind
        self._populated_timer = QTimer(self)
        self._populated_timer.setSingleShot(True)
        self._populated_timer.setInterval(0)
        # Never the emit of the signal itself: PyQt calls it, and crashes, once Python has let the widget go
        self._populated_timer.timeout.connect(self._say_populated)
        # Imported by name: the tests of the panels give ``qgis.PyQt.QtGui`` its real classes, not the package
        self.setModel(QStandardItemModel(self))
        self.setItemDelegate(ItemDelegate(self))
        self.createMenuContext()

        self.view().setModel(self.model())

        self.installEventFilter(self)
        self.view().viewport().installEventFilter(self)

    def _say_populated(self):
        self.populated.emit()

    def createMenuContext(self):
        """Create the context menu with selection actions."""
        self.context_menu = QMenu(self)
        from .bubble_menu import CURSOR, bubble
        bubble(self.context_menu, CURSOR)  # the bubble of the menus of FilterMate

        self.action_check_all = QAction(self.tr('Select All'), self)
        self.action_check_all.triggered.connect(self.select_all)
        self.action_uncheck_all = QAction(self.tr('De-select All'), self)
        self.action_uncheck_all.triggered.connect(self.deselect_all)
        self.action_check_all_vector = QAction(self.tr('Select all vector layers'), self)
        self.action_check_all_vector.triggered.connect(partial(self.select_by_kind, 'vector', Qt.CheckState.Checked))
        self.action_uncheck_all_vector = QAction(self.tr('De-select all vector layers'), self)
        self.action_uncheck_all_vector.triggered.connect(partial(self.select_by_kind, 'vector', Qt.CheckState.Unchecked))
        self.action_check_all_geometry_line = QAction(self.tr('Select all layers by geometry type (Lines)'), self)
        self.action_check_all_geometry_line.triggered.connect(partial(self.select_by_geometry, 'GeometryType.Line', Qt.CheckState.Checked))
        self.action_uncheck_all_geometry_line = QAction(self.tr('De-Select all layers by geometry type (Lines)'), self)
        self.action_uncheck_all_geometry_line.triggered.connect(partial(self.select_by_geometry, 'GeometryType.Line', Qt.CheckState.Unchecked))
        self.action_check_all_geometry_point = QAction(self.tr('Select all layers by geometry type (Points)'), self)
        self.action_check_all_geometry_point.triggered.connect(partial(self.select_by_geometry, 'GeometryType.Point', Qt.CheckState.Checked))
        self.action_uncheck_all_geometry_point = QAction(self.tr('De-Select all layers by geometry type (Points)'), self)
        self.action_uncheck_all_geometry_point.triggered.connect(partial(self.select_by_geometry, 'GeometryType.Point', Qt.CheckState.Unchecked))
        self.action_check_all_geometry_polygon = QAction(self.tr('Select all layers by geometry type (Polygons)'), self)
        self.action_check_all_geometry_polygon.triggered.connect(partial(self.select_by_geometry, 'GeometryType.Polygon', Qt.CheckState.Checked))
        self.action_uncheck_all_geometry_polygon = QAction(self.tr('De-Select all layers by geometry type (Polygons)'), self)
        self.action_uncheck_all_geometry_polygon.triggered.connect(partial(self.select_by_geometry, 'GeometryType.Polygon', Qt.CheckState.Unchecked))

        self.context_menu.addAction(self.action_check_all)
        self.context_menu.addAction(self.action_uncheck_all)
        self.context_menu.addSeparator()
        self.context_menu.addAction(self.action_check_all_vector)
        self.context_menu.addAction(self.action_uncheck_all_vector)
        self.context_menu.addSeparator()
        self.context_menu.addAction(self.action_check_all_geometry_line)
        self.context_menu.addAction(self.action_uncheck_all_geometry_line)
        self.context_menu.addSeparator()
        self.context_menu.addAction(self.action_check_all_geometry_point)
        self.context_menu.addAction(self.action_uncheck_all_geometry_point)
        self.context_menu.addSeparator()
        self.context_menu.addAction(self.action_check_all_geometry_polygon)
        self.context_menu.addAction(self.action_uncheck_all_geometry_polygon)

        # FilterMate 5: raster and point cloud targets, shown only when the list holds some.
        self.action_check_all_raster = QAction(self.tr('Select all raster layers'), self)
        self.action_check_all_raster.triggered.connect(partial(self.select_by_geometry, 'GeometryType.Raster', Qt.CheckState.Checked))
        self.action_uncheck_all_raster = QAction(self.tr('De-select all raster layers'), self)
        self.action_uncheck_all_raster.triggered.connect(partial(self.select_by_geometry, 'GeometryType.Raster', Qt.CheckState.Unchecked))
        self.action_check_all_point_cloud = QAction(self.tr('Select all point cloud layers'), self)
        self.action_check_all_point_cloud.triggered.connect(partial(self.select_by_geometry, 'GeometryType.PointCloud', Qt.CheckState.Checked))
        self.action_uncheck_all_point_cloud = QAction(self.tr('De-select all point cloud layers'), self)
        self.action_uncheck_all_point_cloud.triggered.connect(partial(self.select_by_geometry, 'GeometryType.PointCloud', Qt.CheckState.Unchecked))
        self._raster_separator = self.context_menu.addSeparator()
        self.context_menu.addAction(self.action_check_all_raster)
        self.context_menu.addAction(self.action_uncheck_all_raster)
        self._point_cloud_separator = self.context_menu.addSeparator()
        self.context_menu.addAction(self.action_check_all_point_cloud)
        self.context_menu.addAction(self.action_uncheck_all_point_cloud)

    def set_target_hints(self, enabled):
        """Show, right of each item added from now on, what the filter does to it (FILTERING targets)."""
        self._target_hints = bool(enabled)

    def geometry_types(self):
        """Set of the ``layer_geometry_type`` values of the listed layers."""
        types = set()
        for i in range(self.count()):
            item = self.model().item(i)
            data = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(data, dict) and data.get("layer_geometry_type"):
                types.add(data["layer_geometry_type"])
        return types

    def _sync_kind_actions(self):
        """Raster / point cloud entries of the context menu only when such layers are listed."""
        types = self.geometry_types()
        for geometry_type, widgets in (
                ('GeometryType.Raster', (self._raster_separator, self.action_check_all_raster,
                                         self.action_uncheck_all_raster)),
                ('GeometryType.PointCloud', (self._point_cloud_separator, self.action_check_all_point_cloud,
                                             self.action_uncheck_all_point_cloud))):
            for widget in widgets:
                widget.setVisible(geometry_type in types)

    def _target_hint(self, kind):
        """Short hint of what the filter does to a target of ``kind`` (right of the list item)."""
        return {'raster': self.tr('pixels in the zone'), 'point_cloud': self.tr('points in the zone')}.get(
            kind, self.tr('features'))

    def _target_tooltip(self, kind):
        """What the filter does to a target of ``kind`` (tooltip of the list item)."""
        return {
            'raster': self.tr('Raster target: the pixels outside the source geometry become NoData '
                              '(those inside with Disjoint)'),
            'point_cloud': self.tr('Point cloud target: the points outside the source geometry are removed '
                                   '(those inside with Disjoint)'),
        }.get(kind, self.tr('Vector target: the features that satisfy the geometric predicate are kept'))

    def _items(self):
        for i in range(self.count()):
            item = self.model().item(i)
            if item is not None:
                yield item

    @staticmethod
    def _item_layer_id(item):
        data = item.data(Qt.ItemDataRole.UserRole)
        return data.get("layer_id") if isinstance(data, dict) else None

    def centroid_layer_ids(self):
        """Ids of the line / polygon targets whose centroid toggle is on (checked or not)."""
        return [self._item_layer_id(item) for item in self._items() if item.data(CENTROID_ROLE)]

    def centroid_eligible_ids(self, checked_only=False):
        """Ids of the targets that can be tested by their centroids (line / polygon layers)."""
        return [self._item_layer_id(item) for item in self._items()
                if item.data(CENTROID_ROLE) is not None
                and (not checked_only or item.checkState() == Qt.CheckState.Checked)]

    def set_centroid_layer_ids(self, layer_ids, emit=False):
        """Turn the centroid toggle on for ``layer_ids`` and off for the other eligible targets."""
        wanted = set(layer_ids or ())
        for item in self._items():
            if item.data(CENTROID_ROLE) is not None:
                item.setData(self._item_layer_id(item) in wanted, CENTROID_ROLE)
        self.view().viewport().update()
        if emit:
            self.centroidsChanged.emit(self.centroid_layer_ids())

    def clear_centroid_toggles(self):
        """No centroid toggle at all (the source is a raster or a point cloud: its targets are clipped)."""
        for item in self._items():
            if item.data(CENTROID_ROLE) is not None:
                item.setData(None, CENTROID_ROLE)
        self.view().viewport().update()

    def _centroid_toggle_at(self, pos):
        """Item whose centroid toggle is under ``pos`` (viewport coordinates), else None."""
        index = self.view().indexAt(pos)
        if not index.isValid() or index.data(CENTROID_ROLE) is None:
            return None
        toggle, _x, _w = ItemDelegate.trailing_layout(self.view().visualRect(index), self.view().viewport().fontMetrics(), index)
        return self.model().itemFromIndex(index) if toggle is not None and toggle.adjusted(-3, -2, 3, 2).contains(pos) else None

    def addItem(self, icon, text, data=None):
        """
        Add an item to the combobox with icon and optional data.

        Args:
            icon: QIcon for the layer
            text: Display text (layer name)
            data: Optional user data (dict with layer_geometry_type, etc.)

        v4.0.2 BUGFIX: Use setData(icon, Qt.ItemDataRole.DecorationRole) instead of setIcon()
        This ensures the ItemDelegate can retrieve the icon via index.data(Qt.ItemDataRole.DecorationRole)
        """
        item = QStandardItem()
        item.setCheckable(True)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
        item.setData(Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)

        # Set text first
        item.setText(text)
        item.setData(text, role=Qt.ItemDataRole.DisplayRole)

        # CRITICAL: Use setData() with DecorationRole, NOT setIcon()
        # setIcon() doesn't properly expose the icon to ItemDelegate.paint()
        if icon and not icon.isNull():
            item.setData(icon, role=Qt.ItemDataRole.DecorationRole)
            geom_type = data.get('layer_geometry_type', 'Unknown') if data else 'Unknown'
            logger.debug(f"QgsCheckableComboBoxLayer.addItem: '{text}' with icon (geom_type={geom_type})")
        else:
            logger.warning(f"QgsCheckableComboBoxLayer.addItem: '{text}' has NULL or missing icon!")

        if data is not None:
            item.setData(data, role=Qt.ItemDataRole.UserRole)
        if self._target_hints:
            kind = target_kind(data.get('layer_geometry_type') if isinstance(data, dict) else None)
            item.setData(self._target_hint(kind), TARGET_HINT_ROLE)
            tooltip = f"{text}\n{self._target_tooltip(kind)}"
            try:
                from ...filtermate_core.domain.centroid_targets import centroid_eligible
            except ImportError:  # loaded outside the plugin package (unit tests)
                from filtermate_core.domain.centroid_targets import centroid_eligible
            if centroid_eligible(data.get('layer_geometry_type') if isinstance(data, dict) else None):
                item.setData(False, CENTROID_ROLE)
                tooltip += "\n" + self.tr('Click the square on the right to test this layer by its centroids')
            item.setToolTip(tooltip)

        self.model().appendRow(item)
        self._populated_timer.start()

    def add_unfilterable_item(self, icon, text, layer_id):
        """Add a greyed row that cannot be checked: a web map that is not captured, listed to say why it is no target.

        The row has no flag (neither enabled, nor selectable, nor checkable), no check
        state and no ``layer_id`` in its data: it is never checked here nor read as a
        target (get_layers_to_filter, the saved ``layers_to_filter``).
        """
        item = QStandardItem()
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        item.setText(text)
        if icon and not icon.isNull():
            item.setData(icon, role=Qt.ItemDataRole.DecorationRole)
        item.setData({"unfilterable_layer_id": layer_id}, role=Qt.ItemDataRole.UserRole)
        item.setData(self.tr('not filterable'), TARGET_HINT_ROLE)
        # 2026-11-15: a WMS, a WMTS and XYZ tiles are targets (captured, then cut); this row is what is left.
        item.setToolTip(f"{text}\n" + self.tr('Web map that cannot be captured (ArcGIS MapServer, GDAL description '
                                              'of a WMS): colours only, it cannot be filtered'))
        self.model().appendRow(item)
        self._populated_timer.start()

    @staticmethod
    def _checkable(item):
        """False for a row added by add_unfilterable_item: the check writes of this widget skip it."""
        return item is not None and item.isCheckable()

    def setItemCheckState(self, i, state=None):
        """Set or toggle the check state of an item."""
        item = self.model().item(i)
        if not self._checkable(item):
            return
        if state is not None:
            item.setCheckState(state)
        else:
            state = item.data(Qt.ItemDataRole.CheckStateRole)
            if state == Qt.CheckState.Checked:
                item.setCheckState(Qt.CheckState.Unchecked)
            elif state == Qt.CheckState.Unchecked:
                item.setCheckState(Qt.CheckState.Checked)

    def setItemsCheckState(self, input_list, state):
        """Set check state for multiple items by index."""
        if not isinstance(input_list, list):
            raise TypeError("input_list must be a list")
        for i in input_list:
            item = self.model().item(i)
            if self._checkable(item):
                item.setCheckState(state)
        self.checkedItemsChangedEvent()

    def setCheckedItems(self, input_list):
        """Set checked items by text matching."""
        if not isinstance(input_list, list):
            raise TypeError("input_list must be a list")
        for text in input_list:
            items = self.model().findItems(text)
            for item in items:
                if self._checkable(item):
                    item.setCheckState(Qt.CheckState.Checked)

    def select_all(self):
        """Select all items."""
        for i in range(self.count()):
            item = self.model().item(i)
            if self._checkable(item):
                item.setCheckState(Qt.CheckState.Checked)
        self.checkedItemsChangedEvent()

    def deselect_all(self):
        """Deselect all items."""
        for i in range(self.count()):
            item = self.model().item(i)
            if self._checkable(item):
                item.setCheckState(Qt.CheckState.Unchecked)
        self.checkedItemsChangedEvent()

    def select_by_geometry(self, geometry_type, state):
        """Select/deselect items by geometry type."""
        items_to_be_checked = []
        for i in range(self.count()):
            item = self.model().item(i)
            if item:
                data = item.data(Qt.ItemDataRole.UserRole)
                if data and isinstance(data, dict) and "layer_geometry_type" in data:
                    if data["layer_geometry_type"] == geometry_type:
                        items_to_be_checked.append(i)
        self.setItemsCheckState(items_to_be_checked, state)

    def select_by_kind(self, kind, state):
        """Select/deselect every ``'vector'``, ``'raster'`` or ``'point_cloud'`` layer of the list."""
        indexes = []
        for i in range(self.count()):
            item = self.model().item(i)
            data = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(data, dict) and target_kind(data.get("layer_geometry_type")) == kind:
                indexes.append(i)
        self.setItemsCheckState(indexes, state)

    def eventFilter(self, obj, event):
        """Handle mouse events for item selection and context menu."""
        if event.type() == QEvent.Type.MouseButtonRelease and obj == self.view().viewport() and event.button() == Qt.MouseButton.LeftButton:
            position = event.position().toPoint() if hasattr(event, 'position') else event.pos()
            toggled = self._centroid_toggle_at(position)
            if toggled is not None:  # the centroid toggle of a line / polygon target, not its check box
                toggled.setData(not toggled.data(CENTROID_ROLE), CENTROID_ROLE)
                self.centroidsChanged.emit(self.centroid_layer_ids())
                return True
            # The row under the click, not the current row: hovering a greyed row leaves the last
            # enabled row current, so a click on a greyed row toggled the row hovered before it.
            index = self.view().indexAt(position)
            item = self.model().itemFromIndex(index)
            if self._checkable(item):
                state = index.data(Qt.ItemDataRole.CheckStateRole)
                if state == Qt.CheckState.Checked:
                    item.setCheckState(Qt.CheckState.Unchecked)
                elif state == Qt.CheckState.Unchecked:
                    item.setCheckState(Qt.CheckState.Checked)
            return True
        elif event.type() == QEvent.Type.MouseButtonRelease and obj in [self.view().viewport(), self] and event.button() == Qt.MouseButton.RightButton:
            self._sync_kind_actions()
            action = self.context_menu.exec(QCursor.pos())
            if action:
                return True
            else:
                return False
        return False

    def itemCheckState(self, i):
        """Get the check state of an item by index."""
        item = self.model().item(i)
        if item:
            return item.checkState()
        return None

    def checkedItems(self):
        """Get list of checked item texts (layer names)."""
        checked_items = []
        for i in range(self.count()):
            item = self.model().item(i)
            if item and item.checkState() == Qt.CheckState.Checked:
                checked_items.append(item.text())
        checked_items.sort()
        return checked_items

    def checkedItemsChangedEvent(self):
        """Emit the checkedItemsChanged signal."""
        event = self.checkedItems()
        self.checkedItemsChanged.emit(event)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and self.tip is not None:
            self.setToolTip(self.tip(self.checkedItems()))
        return super().event(event)

    def paintEvent(self, event):
        """The names checked, as many as the field holds, then how many are left (« Trees, Places +2 »)."""
        paint_closed(self, self.checkedItems())


# Rows changed in one go: past it they follow a part at a time (``ListWidgetWrapper.follow``)
ROWS_AT_ONCE = 5_000


class ListWidgetWrapper(QListWidget):
    """
    Wrapper for QListWidget that stores feature list metadata.

    Restored from before_migration/modules/widgets.py for full functionality.
    Stores display expression, filter state, and feature lists for the picker widget.
    """

    followed = pyqtSignal()  # the last of the rows to put is (``follow``)

    def __init__(self, identifier_field_name, primary_key_is_numeric, parent=None):
        super(ListWidgetWrapper, self).__init__(parent)

        # Dynamic sizing based on config - match before_migration/UIConfig compact profile
        # before_migration: list.min_height = 225px (ratio 1.5x for 5-6 items display)
        try:
            from ...config.config import ENV_VARS
            # Try to get from config, fallback to before_migration compact profile default
            ui_config = ENV_VARS.get('CONFIG_DATA', {}).get('APP', {}).get('DOCKWIDGET', {})
            list_min_height = ui_config.get('list_min_height', 225)
        except (ImportError, AttributeError, KeyError, TypeError):
            list_min_height = 225  # Match before_migration compact profile

        self.setMinimumHeight(list_min_height)
        # FIX 2026-01-18: Explicit sizePolicy to ensure list expands in parent layout
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.identifier_field_name = identifier_field_name
        self.identifier_field_type_numeric = primary_key_is_numeric
        self.filter_expression = ''
        self.filter_text = ''
        self.display_expression = ''
        self.field_flag = False
        self.subset_string = None  # the filter of the layer when its rows were read; None until they are
        self.read_with = None  # what its rows were read with (``_reads_with`` of the list of several features)
        self.taken_away = set()  # the identifiers of the ticked rows that went as it was read with this filter
        self.given_back = {}  # {what rows were read with: the identifiers it hid, all that was chosen, ticked since}
        self.ticked_names = {}  # {identifier: what its row said}, of the last rows ticked
        self.features_list = []
        self.filter_expression_features_id_list = []
        self.visible_features_list = []
        self.selected_features_list = []
        # Configurable via APP.OPTIONS.EXPLORATION.feature_picker_limit
        try:
            from ...config.config import ENV_VARS, _get_option_value
            _exp_cfg = ENV_VARS.get('CONFIG_DATA', {}).get('APP', {}).get('OPTIONS', {}).get('EXPLORATION', {})
            self.limit = _get_option_value(_exp_cfg.get('feature_picker_limit'), 1000)
        except (ImportError, AttributeError, TypeError):
            self.limit = 1000
        self.total_features_list_count = 0
        # PERF 2026-09-12: True when the list holds only the first `limit` rows
        # of the layer; `search_text` is the server-side search currently shown.
        self.truncated = False
        self.search_text = ''
        self._ticked = None  # what ``ticked`` found; None once a row changed
        self._by_name = (None, [])  # (what ``ticked`` found, the same in the order of ``by_name``)
        self._following = None  # the rows still to put, one at each step of this generator (``follow``)
        self._follower = QTimer(self)
        self._follower.setSingleShot(True)
        self._follower.timeout.connect(self._put_some)
        # Qt laid out every row each time one came, the style of the dock changed or the list was shown: 1.7 s for the
        # 150,000 of two clicks in a chart, as a panel was removed (2026-12-28)
        self.setLayoutMode(QListView.LayoutMode.Batched)
        self.setBatchSize(1000)

    def ticked(self):
        """``(what it says, identifier, whether the filter of its layer shows it)`` of each row ticked, in the order of
        the rows.

        2026-12-28: kept until a row changes. The dock asks at each of its refreshes, 19 times in a row as a panel is
        removed, and 30,000 rows took 0.1 s each time. Plain values in a tuple, which Python stops looking after: with a
        list for each of 75,000 rows it went through all that QGIS holds, three times in a row, 0.2 s each.
        """
        if self._ticked is None:
            rows = [self.item(index) for index in range(self.count())]
            self._keep_ticked([(item.data(0), item.data(3), item.data(4) == "True") for item in rows
                               if item and item.checkState() == Qt.CheckState.Checked])
        return self._ticked

    def by_name(self):
        """``ticked``, in the order of what the rows say: 75,000 were sorted four times each time the band was written."""
        ticked = self.ticked()
        if self._by_name[0] is not ticked:
            self._by_name = ticked, sorted(ticked, key=lambda row: row[0])
        return self._by_name[1]

    def _keep_ticked(self, ticked):
        self._ticked = ticked
        for changed in self._row_changes():
            changed.connect(self._forget_ticked)

    def _row_changes(self):
        """The signals of any change of the rows, even while those of the list itself are blocked."""
        model = self.model()
        return (model.dataChanged, model.rowsInserted, model.rowsRemoved, model.rowsMoved, model.layoutChanged,
                model.modelReset)

    def _forget_ticked(self, *_change):
        """Heard once: the thousands of other rows that change with this one cost nothing."""
        self._ticked = None
        for changed in self._row_changes():
            changed.disconnect(self._forget_ticked)

    def takes_time(self, more=0):
        """Its rows are too many to be gone through at once, ``more`` added to them, or still being put (``follow``)."""
        return self._following is not None or self.count() + more > ROWS_AT_ONCE

    def follow(self, ticked, rows):
        """``ticked`` is what this list says that is ticked from now on; its rows follow a part at a time, and QGIS
        answers meanwhile: 75,000 of them took 1 s (2026-12-28). ``rows``: a generator that puts one at each step and
        returns what ``ticked`` finds then. Those of before that were still to put are left: it looks at each row as it
        is. Whoever changes a row has them all put first (``put_all``)."""
        if self._following is None and self._ticked is not None:
            self._forget_ticked()
        self._ticked, self._following = ticked, rows
        self._follower.start(0)

    def _put_some(self, seconds=None):
        from ...adapters.qgis.async_query import BETWEEN_SLICES, SLICE
        until, blocked = time.monotonic() + (SLICE if seconds is None else seconds), self.blockSignals(True)
        try:
            while time.monotonic() < until:
                next(self._following)
            self._follower.start(BETWEEN_SLICES)
        except StopIteration as done:
            self._following = None
            self._keep_ticked(done.value)
        except Exception as error:  # its rows are left as they are: what is ticked is what they say
            logger.warning(f"The rows of a list were not all put: {type(error).__name__}: {error}")
            self._following = self._ticked = None
        finally:
            self.blockSignals(blocked)
        if self._following is None:
            self.followed.emit()

    def put_all(self):
        """The rows still to put (``follow``) are, now."""
        if self._following is not None:
            self._follower.stop()
            self._put_some(float('inf'))

    def clear(self):
        if self._following is not None:
            self._follower.stop()
            self._following = self._ticked = None
        super().clear()

    def setFilterExpression(self, filter_expression):
        self.filter_expression = filter_expression

    def setIdentifierFieldName(self, identifier_field_name):
        self.identifier_field_name = identifier_field_name

    def setFilterText(self, filter_text):
        self.filter_text = filter_text

    def setDisplayExpression(self, display_expression):
        self.display_expression = display_expression

    def setExpressionFieldFlag(self, field_flag):
        self.field_flag = field_flag

    def setSubsetString(self, subset_string):
        self.subset_string = subset_string

    def setTotalFeaturesListCount(self, total_features_list_count):
        self.total_features_list_count = total_features_list_count

    def setFeaturesList(self, features_list):
        self.features_list = features_list

    def setFilterExpressionFeaturesIdList(self, filter_expression_features_id_list):
        self.filter_expression_features_id_list = filter_expression_features_id_list

    def setVisibleFeaturesList(self, visible_features_list):
        self.visible_features_list = visible_features_list

    def setSelectedFeaturesList(self, selected_features_list):
        self.selected_features_list = selected_features_list

    def setCheckedByFeatureIds(self, feature_ids, parent_widget=None):
        """
        Check items in the list widget by matching feature IDs.

        This method updates the visual checkbox state (unlike setSelectedFeaturesList
        which only stores data). The feature ID is stored in item.data(3).

        Args:
            feature_ids: List of feature IDs to check
            parent_widget: Optional parent QgsCheckableComboBoxFeaturesListPickerWidget
                          for accessing font_by_state styling

        Returns:
            int: Number of items that were successfully checked
        """
        if not feature_ids:
            return 0

        # Convert to set for O(1) lookup
        feature_ids_set = set(feature_ids)
        checked_count = 0

        for i in range(self.count()):
            item = self.item(i)
            if item:
                item_fid = item.data(3)  # Feature ID is stored in data(3)

                if item_fid in feature_ids_set:
                    item.setCheckState(Qt.CheckState.Checked)
                    # Update font styling if parent_widget provided
                    if parent_widget and hasattr(parent_widget, 'font_by_state'):
                        # Check if item is in subset (data(4) == "True")
                        is_in_subset = item.data(4) == "True"
                        if is_in_subset:
                            item.setData(6, parent_widget.font_by_state['checked'][0])
                            item.setData(9, QBrush(parent_widget.font_by_state['checked'][1]))
                        else:
                            item.setData(6, parent_widget.font_by_state['checkedFiltered'][0])
                            item.setData(9, QBrush(parent_widget.font_by_state['checkedFiltered'][1]))
                    checked_count += 1
                else:
                    # Uncheck items not in the selection
                    if item.checkState() == Qt.CheckState.Checked:
                        item.setCheckState(Qt.CheckState.Unchecked)
                        if parent_widget and hasattr(parent_widget, 'font_by_state'):
                            is_in_subset = item.data(4) == "True"
                            if is_in_subset:
                                item.setData(6, parent_widget.font_by_state['unChecked'][0])
                                item.setData(9, QBrush(parent_widget.font_by_state['unChecked'][1]))
                            else:
                                item.setData(6, parent_widget.font_by_state['unCheckedFiltered'][0])
                                item.setData(9, QBrush(parent_widget.font_by_state['unCheckedFiltered'][1]))

        # Also update the stored selected_features_list
        self.selected_features_list = [[str(fid), fid, True] for fid in feature_ids]

        return checked_count

    def setLimit(self, limit):
        self.limit = limit

    def setTruncated(self, truncated):
        self.truncated = bool(truncated)

    def isTruncated(self):
        return bool(self.truncated)

    def setSearchText(self, search_text):
        self.search_text = search_text or ''

    def getSearchText(self):
        return self.search_text

    def getFilterExpression(self):
        return self.filter_expression

    def getIdentifierFieldName(self):
        return self.identifier_field_name

    def getFilterText(self):
        return self.filter_text

    def getDisplayExpression(self):
        return self.display_expression

    def getExpressionFieldFlag(self):
        return self.field_flag

    def getSubsetString(self):
        return self.subset_string

    def getTotalFeaturesListCount(self):
        return self.total_features_list_count

    def getFilterExpressionFeaturesIdList(self):
        return self.filter_expression_features_id_list

    def getFeaturesList(self):
        return self.features_list

    def getVisibleFeaturesList(self):
        return self.visible_features_list

    def getSelectedFeaturesList(self):
        return self.selected_features_list

    def getLimit(self):
        return self.limit

    def sortFeaturesListByDisplayExpression(self, nonSubset_features_list=[], reverse=False):
        """
        Sort features list by display expression.

        Args:
            nonSubset_features_list: List of feature IDs that are not in the current subset
            reverse: If True, sort in descending order (DESC)
        """
        def safe_sort_key(k):
            # k[0] is the display expression value, k[1] is the feature id
            # Handle None values by converting to empty string for comparison
            display_value = k[0] if k[0] is not None else ""
            is_in_subset = k[1] not in nonSubset_features_list
            return (is_in_subset, display_value)

        self.features_list.sort(key=safe_sort_key, reverse=reverse)


class QgsCheckableComboBoxFeaturesListPickerWidget(QWidget):
    """
    A widget for selecting multiple features from a layer with async loading.

    Restored from before_migration/modules/widgets.py with full functionality:
    - Cancellable service population using SnapshotQueryTask (local reads stay synchronous)
    - Live search/filter with debouncing (300ms)
    - Multi-select with checkboxes and font styling by state
    - Context menu (Select All, Deselect All, subset filtering)
    - ListWidgetWrapper for each layer with feature caching
    - Sort order support (ASC/DESC)

    Signals:
        updatingCheckedItemList: Emitted when checked items list is updated (list, flag)
        filteringCheckedItemList: Emitted when filtering checked items
    """

    updatingCheckedItemList = pyqtSignal(list, bool)
    filteringCheckedItemList = pyqtSignal()
    populationFinished = pyqtSignal()
    shown = pyqtSignal()  # its rows may be those of a filter changed while it was away (``follow_filter``)

    KEPT = Qt.ItemDataRole.UserRole + 1  # a ticked row that stays though the filter hides it (``_rows_to_keep``)
    _followed = None  # (layer id, filter) its rows are being read again for (``follow_filter``)
    _awaited = None  # reads now, on this thread, the rows a task is reading (``tickSelected``)
    _ticked_with = None  # (which choice is ticked, the filter its layer had) as ``tickSelected`` ticked it

    reads = None  # reads(layer): the layer to read its rows from (ui/controllers/whole_choices.py)

    def __init__(self, config_data, parent=None):
        QWidget.__init__(self, parent)

        self.config_data = config_data

        # FIX 2026-01-18 v14: Reference to parent dockwidget for sync protection check
        self._dockwidget_ref = None

        # FIX 2026-01-18 v16: Debounce protection for _emit_checked_items_update
        self._last_emit_time = 0
        self._emit_debounce_ms = 50  # 50ms debounce for rapid checkbox changes

        # Dynamic sizing based on config matching before_migration/UIConfig compact profile
        # before_migration: combobox.height = 36px, list.min_height = 225px
        # New v4.0: combobox.height = 26px (from QSS), list.min_height = 225px (ratio 1.5x)
        try:
            from ...config.config import ENV_VARS
            # Try to get from config, fallback to hardcoded defaults
            ui_config = ENV_VARS.get('CONFIG_DATA', {}).get('APP', {}).get('DOCKWIDGET', {})
            combobox_height = ui_config.get('combobox_height', 26)  # From QSS standard
            list_min_height = ui_config.get('list_min_height', 225)  # From before_migration compact
        except (AttributeError, TypeError, ValueError, ImportError, KeyError):
            combobox_height = 26  # Match QSS standard height
            list_min_height = 225  # Match before_migration compact profile (ratio 1.5x for 5-6 items)

        # Calculate total height: 2 QLineEdit + spacing + list
        # Match before_migration formula: lineedit_height + list_min_height + 4
        lineedit_height = combobox_height * 2 + 2  # 2 lineEdit (26px each) + 2px spacing = 54px
        total_min_height = lineedit_height + list_min_height + 4  # 54 + 225 + 4 = 283px

        self.setMinimumWidth(30)
        self.setMaximumWidth(16777215)
        self.setMinimumHeight(total_min_height)
        # Remove setMaximumHeight to allow expansion (before_migration pattern)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        font = QFont("Segoe UI", 8)
        self.setFont(font)

        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(2)
        self.filter_le = QLineEdit(self)
        self.filter_le.setPlaceholderText(self.tr('Type to filter...'))
        self.items_le = QLineEdit(self)
        self.items_le.setReadOnly(True)

        self.layout.addWidget(self.filter_le)
        self.layout.addWidget(self.items_le)

        # Context menu
        self.context_menu = QMenu(self)
        from .bubble_menu import CURSOR, bubble
        bubble(self.context_menu, CURSOR)  # the bubble of the menus of FilterMate
        self.action_check_all = QAction(self.tr('Select All'), self)
        self.action_check_all.triggered.connect(lambda state, x='Select All': self.select_all(x))
        self.action_check_all_non_subset = QAction(self.tr('Select All (non subset)'), self)
        self.action_check_all_non_subset.triggered.connect(lambda state, x='Select All (non subset)': self.select_all(x))
        self.action_check_all_subset = QAction(self.tr('Select All (subset)'), self)
        self.action_check_all_subset.triggered.connect(lambda state, x='Select All (subset)': self.select_all(x))
        self.action_uncheck_all = QAction(self.tr('De-select All'), self)
        self.action_uncheck_all.triggered.connect(lambda state, x='De-select All': self.deselect_all(x))
        self.action_uncheck_all_non_subset = QAction(self.tr('De-select All (non subset)'), self)
        self.action_uncheck_all_non_subset.triggered.connect(lambda state, x='De-select All (non subset)': self.deselect_all(x))
        self.action_uncheck_all_subset = QAction(self.tr('De-select All (subset)'), self)
        self.action_uncheck_all_subset.triggered.connect(lambda state, x='De-select All (subset)': self.deselect_all(x))

        self.context_menu.addAction(self.action_check_all)
        self.context_menu.addAction(self.action_check_all_non_subset)
        self.context_menu.addAction(self.action_check_all_subset)
        self.context_menu.addSeparator()
        self.context_menu.addAction(self.action_uncheck_all)
        self.context_menu.addAction(self.action_uncheck_all_non_subset)
        self.context_menu.addAction(self.action_uncheck_all_subset)

        # The fonts and colours of the rows, per theme of the panel (font_by_state).
        self._fonts_by_theme = {}

        self.list_widgets = {}
        self.tasks = {}

        self.tasks['buildFeaturesList'] = {}
        self.tasks['updateFeaturesList'] = {}
        self.tasks['loadFeaturesList'] = {}
        self.tasks['selectAllFeatures'] = {}
        self.tasks['deselectAllFeatures'] = {}
        self.tasks['filterFeatures'] = {}
        self.tasks['updateFeatures'] = {}

        self.last_layer = None
        self.layer = None
        self.is_field_flag = None
        self._cached_layer_name = None

        # Sort order settings (ASC/DESC)
        self._sort_order = 'ASC'
        self._sort_field = None

        # Debounce timer for filter text input (configurable via APP.OPTIONS.UI_RESPONSIVENESS.filter_debounce_ms)
        try:
            _ui_resp = (config_data or {}).get("APP", {}).get("OPTIONS", {}).get("UI_RESPONSIVENESS", {})
            _fd = _ui_resp.get("filter_debounce_ms", {})
            self._filter_debounce_ms = _fd.get("value", 300) if isinstance(_fd, dict) else 300
        except (AttributeError, TypeError):
            self._filter_debounce_ms = 300
        self._filter_debounce_timer = QTimer(self)
        self._filter_debounce_timer.setSingleShot(True)
        self._filter_debounce_timer.setInterval(self._filter_debounce_ms)
        self._filter_debounce_timer.timeout.connect(self._execute_filter)

    def showEvent(self, event):  # noqa: N802 - Qt name
        super().showEvent(event)
        self.shown.emit()

    def setSortOrder(self, order='ASC', field=None):
        """Set the sort order for the features list."""
        self._sort_order = order
        self._sort_field = field
        logger.debug(f"QgsCheckableComboBoxFeaturesListPickerWidget.setSortOrder: order={order}, field={field}")

        if is_layer_valid(self.layer) and self.layer.id() in self.list_widgets:
            expression = self.list_widgets[self.layer.id()].getDisplayExpression()
            if expression:
                self.setDisplayExpression(expression)

    def getSortOrder(self):
        """Get the current sort order settings."""
        return (self._sort_order, self._sort_field)

    def checkedItems(self):
        """Get list of checked items with their data."""
        styles = {shown: self.font_by_state['checked' if shown else 'checkedFiltered'] for shown in (True, False)}
        return [[display, fid, styles[shown][0], QBrush(styles[shown][1])] for display, fid, shown in self.tickedRows()]

    def tickedRows(self):
        """``checkedItems`` for who only reads what they say and their identifiers: the rows the list holds. Those of a
        click in a chart, 75,000, took 0.05 s to copy each time the band was written, twice (2026-12-28)."""
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return []
        self.bringRows()
        return self.list_widgets[self.layer.id()].by_name()

    def displayExpression(self):
        """Get current display expression."""
        if is_layer_valid(self.layer) and self.layer.id() in self.list_widgets:
            return self.list_widgets[self.layer.id()].getDisplayExpression()
        return False

    def currentLayer(self):
        """Get current layer or False if none."""
        if is_layer_valid(self.layer):
            return self.layer
        return False

    def currentSelectedFeatures(self):
        """Get currently selected features list or False if none."""
        if is_layer_valid(self.layer):
            if self.layer.id() not in self.list_widgets:
                return False
            self.bringRows()
            current_selected_features = self.list_widgets[self.layer.id()].getSelectedFeaturesList()
            return current_selected_features if len(current_selected_features) > 0 else False
        return False

    def stillTicked(self):
        """``currentSelectedFeatures`` without the ones whose row is gone: after a Filter of FilterMate the list holds
        what it left, while the choice it was made from is kept as it was. A list still to be read, cut at its limit or
        searched may lack a row that is chosen: the choice is then taken as it is."""
        chosen = self.currentSelectedFeatures()
        if chosen is False:
            return False
        listed = self.list_widgets[self.layer.id()]
        if (listed.getSubsetString() == (self.layer.subsetString() or '')
                and not listed.isTruncated() and not listed.getSearchText()):
            ticked = {str(fid) for fid in self.getCheckedFeatureIds()}
            chosen = [row for row in chosen if str(row[1]) in ticked]
        return chosen or False

    def letThrough(self, rows) -> int:
        """How many of ``rows`` the filter of the layer lets through, as this list was read; 0 when it was read with a
        filter the layer no longer has."""
        listed = self.list_widgets[self.layer.id()]
        if listed.getSubsetString() != (self.layer.subsetString() or ''):
            return 0
        items = [listed.item(index) for index in range(listed.count())]
        hidden = {str(item.data(3)) for item in items if item.data(4) == "False"}
        return sum(str(row[1]) not in hidden for row in rows)

    def takenAway(self):
        """The identifiers of the ticked rows that went as the list was read with the filter the layer has now, since
        the last Undo or Redo; None while it is still to be read with it.

        None of them when this filter had hidden the same ones, all that was chosen, before an Undo gave them back: Redo
        leaves them the choice, as the Filter did."""
        listed = self.list_widgets.get(self.layer.id()) if is_layer_valid(self.layer) else None
        if listed is None or listed.getSubsetString() != (self.layer.subsetString() or ''):
            return None
        return set() if self._as_left(listed, listed.taken_away) else set(listed.taken_away)

    def _as_left(self, list_widget, gone) -> bool:
        """The rows ``gone`` were hidden already by what the list is read with now, while they were all that is chosen,
        and no other choice was made since."""
        return (bool(gone) and list_widget.given_back.get(list_widget.read_with) == gone
                and not self.getCheckedFeatureIds())

    def _hidden_choice(self, list_widget):
        """The identifiers still chosen that no row shows, to look for among the rows about to be read, then ticked.

        « Exclude » hides the features it was made from. They stay the choice, that the next Filter starts from, and
        their rows came back unticked once Undo, Unfilter or QGIS took this filter off (26/12/2026). Only when no row
        is ticked: else the ticked ones are what is used. Not when the rows are read as they were already: nothing
        shows them more than before, and they would be looked for each time."""
        if list_widget.read_with == self._reads_with(list_widget) or not self.hidesChoice():
            return []
        return [row[1] for row in list_widget.getSelectedFeaturesList()]

    def hidesChoice(self) -> bool:
        """Features are still chosen while no row is ticked: a Filter hid them, or was made from a selection of the
        map."""
        return bool(self.currentSelectedFeatures()) and not self.getCheckedFeatureIds()

    def _hidden_still(self, list_widget, sought, read):
        """The rows of ``sought`` the filter of the layer hides while it shows others of them, among ``read``: they stay
        ticked, greyed, as those a panel hides (``_rows_to_keep``); else the ones shown were all that was left of the
        choice. None when it hides them all: the list holds what a Filter left. Nor when an expression of the link may
        be what leaves them out: it offers what it keeps, no more."""
        subset, link, whole = self._reads_with(list_widget)
        if not subset or link or whole:
            return []
        still = [fid for fid in sought if str(fid) not in read]
        if len(still) == len(sought):
            return []
        return [(list_widget.ticked_names.get(str(fid), str(fid)), fid) for fid in still]

    def _reads_with(self, list_widget):
        """What decides which rows there are: the filter of the layer, the expression of the link, and whether a copy of
        the layer without its filter is read."""
        return (self.layer.subsetString() or '', (list_widget.getFilterExpression() or '').strip(),
                self._read_layer() is not self.layer)

    def awaitsRows(self) -> bool:
        """Rows were asked for that have not come yet: read in a task, or once the map is drawn."""
        return (getattr(self, '_deferred_populate_armed', False)
                or any(getattr(getattr(self, name, None), 'task', None) is not None
                       for name in ('_population_query', '_lookup_query')))

    def tickSelected(self, ticked):
        """What is selected on the map becomes what is ticked: too many to be read here (``ROWS_AT_ONCE``), 75,000 took
        0.7 s (2026-12-28). A task reads them, or this thread a part at a time when what the rows say comes from a join
        or from the project. The task reads the rows of the list again too, when the filter of the layer changed since they
        were (``_rows_to_follow``): those ticked under the filter of before are no longer chosen, nor looked for.

        What was ticked stays until they come: who shows it asks ``awaitsTicks`` first; for who uses it they are read at
        once (``bringRows``). ``ticked(identifiers)`` is told as they come: of a file, those its filter hides too, that OGR
        gives by their ids. They are chosen, as those of a few are, and not ticked: no row shows them (2026-12-30)."""
        from itertools import islice
        from qgis.core import QgsVectorLayerSelectedFeatureSource
        from ...adapters.modules.facets import evaluated_in, variables_of
        from ...adapters.modules.long_reads import WRITTEN_AFTER, geopackage, read_in, whole
        from ...adapters.qgis.async_query import read_now, submit_query, task_source
        self._drop_awaited()
        layer, list_widget = self.layer, self.list_widgets[self.layer.id()]
        subset, expression = layer.subsetString() or '', list_widget.getDisplayExpression()
        identifier, fields = self._identifier_field_of_layer(list_widget.getIdentifierFieldName()), layer.fields()
        is_field = not expression or QgsExpression(expression).isField()
        made_of = [variables_of(layer, column) for column in
                   [(not is_field, expression), *([(False, identifier)] if identifier else [])]]
        in_slices = None in made_of
        context_of = evaluated_in(layer, None if in_slices else [variable for part in made_of for variable in part])
        request = QgsFeatureRequest()
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        attributes = self._row_attributes(expression, identifier)
        if attributes is not None:
            request.setSubsetOfAttributes(attributes, fields)
        follows = None if in_slices else self._rows_to_follow(list_widget, attributes)
        row_of, file = type(self)._row_from_feature, geopackage(layer)
        hides = bool(subset) and layer.providerType() == 'ogr' and self._read_layer() is layer
        bare = QgsFeatureRequest()
        bare.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        bare.setNoAttributes()
        # What is selected now in the layer as it is now, whatever they become before it is read, by the task then by ``now``;
        # without Python making a set of their ids, 0.04 s
        source = task_source(layer, QgsVectorLayerSelectedFeatureSource)
        came = []

        def gather(most=None):
            # An expression and a context for each reading: the task given up for ``now`` may still be at its own
            expr, context = None if is_field else QgsExpression(expression), context_of(fields)

            @whole
            def rows_of(features):
                rows = []
                for feature in islice(features, most):
                    try:
                        rows.append((feature.id(), row_of(feature, identifier, expression, expr, context)))
                    except Exception as error:  # as ``_populate_features_sync``: the others are there all the same
                        logger.debug(f"Error processing feature: {error}")
                    yield
                return rows
            return rows_of
        rows_of = gather()

        def shown_among(rows):
            """The ids, among those of ``rows``, that the filter lets through."""
            wanted = {fid for fid, _row in rows}

            @whole
            def shown_of(features):
                shown = set()
                for feature in features:
                    if feature.id() in wanted:
                        shown.add(feature.id())
                        if len(shown) == len(wanted):
                            break
                    yield
                return shown
            return shown_of

        def compute(task):
            rows = read_in(task, request, rows_of, file, source, some=True)
            shown = read_in(task, bare, shown_among(rows), file) if hides and rows else None
            return rows, shown, follows and read_in(task, follows[0], gather(follows[1] + 1), file)

        def by_slices(read):
            rows = yield from rows_of.steps(read.features(request, source))
            shown = (yield from shown_among(rows).steps(read.features(bare))) if hides and rows else None
            return rows, shown, None

        def deliver(found):
            if self._awaited is not now:
                return
            *read, listed = found
            came.append(read)
            if listed is None:
                now()
            else:  # the rows to tick come in the next turn (``settled``): those of before took as long to go
                self._list_again(list_widget, [row for _fid, row in listed], *follows[1:])

        def now():
            if not came:
                def at_once(read):
                    rows = gather()(read.features(request, source))
                    return rows, shown_among(rows)(read.features(bare)) if hides and rows else None
                done, read = read_now(layer, at_once, quiet=True)
                if not done:
                    return
                came.append(read)
            self._awaited = None
            if gc.isenabled():
                # Not before the next turn does Python go through all it holds to free its memory: 0.1 to 0.2 s in one go,
                # that these tens of thousands of rows bring on (2026-12-29)
                gc.disable()
                QTimer.singleShot(1, gc.enable)
            (rows, shown), = came
            rows.sort(key=lambda row: row[0])  # a layer in memory gives them in no order
            keys = [row[1] for _fid, row in rows]
            self.setCheckedFeatureIds(keys, emit_signal=False,
                                      rows=[row for fid, row in rows if shown is None or fid in shown])
            self._ticked_with = self._selection_revision, subset
            ticked(keys)
            self.populationFinished.emit()

        def settled():
            if self._awaited is now:  # the rows that come first are there, the layer changed meanwhile or the task failed
                QTimer.singleShot(0, self.bringRows)
        self._awaited = now
        submit_query(self, '_lookup_query', layer, self.tr("Loading values…"),
                     by_slices if in_slices else compute, deliver, self._population_loading, quiet=True, in_slices=in_slices,
                     given_up_by=('willBeDeleted', *(WRITTEN_AFTER if in_slices else ()))).when_settled(settled)

    def showsTicks(self) -> bool:
        """What is ticked was selected on the map with the filter the layer has now (``tickSelected``): it hides none."""
        return self._ticked_with == (getattr(self, '_selection_revision', 0), self.layer.subsetString() or '')

    def _rows_to_follow(self, list_widget, attributes):
        """``(request, how many rows, text searched, whether they come in their order)`` that read the rows of a list
        again in a task, once the filter of the layer is no longer the one they were read with. None when it is, or
        when only this thread can read them: they follow it as the list is shown (``follow_filter``)."""
        from ...adapters.modules.facets import variables_of
        from ...adapters.qgis.async_query import read_refusal
        layer, most = self.layer, int(list_widget.getLimit() or 0)
        if (list_widget.getSubsetString() in (None, layer.subsetString() or '') or self._read_layer() is not layer
                or not most):
            return None
        link = (list_widget.getFilterExpression() or '').strip()
        if any(variables_of(layer, (False, name)) is None for name in QgsExpression(link).referencedColumns()):
            return None  # a joined field: its layer is not for a worker to read (``read_refusal`` lets it through)
        searched = self.filter_le.text().strip()  # the list cannot hold every row of a layer where so many are selected
        asked = self._request_of_rows(list_widget, list_widget.getDisplayExpression(), link, searched, most)
        if asked is None:
            return None
        request, in_order = asked
        request.setLimit(-1)  # ``read_in`` takes one for the most a figure is read of
        if attributes is not None:
            request.setSubsetOfAttributes(attributes, layer.fields())
        return None if read_refusal(layer, request) else (request, most, searched, in_order)

    def _list_again(self, list_widget, rows, most, searched, in_order):
        """The rows a task read again with those to tick (``tickSelected``) take the place of all of them: the list says
        what was ticked before until those are."""
        blocked, awaited, said = self.blockSignals(True), self._awaited, self.items_le.text()
        self._awaited = None
        try:
            list_widget.clear()
            self._apply_population(
                list_widget, sorted(rows[:most], key=lambda row: row[0], reverse=self._sort_order == 'DESC'),
                len(rows) > most, len(rows), searched, in_order, most, set(), [], None, time.perf_counter(), False)
            self.items_le.setText(said)
        finally:
            self._awaited = awaited
            self.blockSignals(blocked)

    def awaitsTicks(self) -> bool:
        """The rows to tick are being read (``tickSelected``): the ones ticked are those of before."""
        return self._awaited is not None

    def bringRows(self):
        """The rows to tick that a task is reading are read now: what is ticked is about to be used."""
        awaited = self._awaited
        if awaited is None:
            return
        if not is_layer_valid(self.layer):
            self._drop_awaited()
            return
        self._drop_awaited()
        self._awaited = awaited  # its own ``deliver`` knows it by that
        awaited()
        self._awaited = None

    def _drop_awaited(self):
        """Another choice takes the place of the rows being read."""
        if self._awaited is not None:
            self._awaited = None
            self._lookup_query.cancel()

    def _every_row(self):
        """The list of the layer once each row awaited, or still to put, is there: for a gesture on one of them."""
        self.bringRows()
        list_widget = self.list_widgets[self.layer.id()]
        list_widget.put_all()
        return list_widget

    def currentVisibleFeatures(self):
        """The features the text typed above the list lets through; False when it holds none back, and when the rows
        were read with a filter the layer no longer has."""
        if is_layer_valid(self.layer):
            if self.layer.id() not in self.list_widgets:
                return False
            if self.list_widgets[self.layer.id()].getSubsetString() != (self.layer.subsetString() or ''):
                return False
            visible_features_list = self.list_widgets[self.layer.id()].getVisibleFeaturesList()
            return visible_features_list if len(visible_features_list) > 0 else False
        return False

    def setLayer(self, layer, layer_props, skip_task=False, preserve_checked=False):
        """
        Set the current layer and initialize its list widget.

        Args:
            layer: QgsVectorLayer to display features from
            layer_props: Dictionary with layer properties including:
                - infos.primary_key_name: Primary key field name
                - infos.primary_key_is_numeric: Whether PK is numeric
                - exploring.multiple_selection_expression: Display expression
            skip_task: If True, skip launching the feature loading task (useful during
                widget reload to avoid redundant task execution)
            preserve_checked: If True, preserve checked items during list rebuild.
                FIX 2026-01-18 v8: Added to support QGIS sync.
        """
        if self.layer is not layer:
            self.bringRows()  # chosen in the layer that is left
            for name in ('_population_query', '_lookup_query'):
                slot = getattr(self, name, None)
                if slot is not None:
                    slot.cancel()
            self._pending_select_all = None
            if hasattr(self, '_requested_search'):
                del self._requested_search
        try:
            if layer is not None:
                # FIX 2026-01-19: Skip reconfiguration if SAME layer AND list is already populated
                # This prevents unnecessary list clearing when user selects items in multiple_selection
                if is_layer_valid(self.layer) and self.layer.id() == layer.id():
                    # Same layer - check if we already have a populated list
                    if self.layer.id() in self.list_widgets:
                        list_widget = self.list_widgets[self.layer.id()]
                        if list_widget.count() > 0:
                            logger.debug(f"setLayer: Same layer {layer.name()} with {list_widget.count()} items, skipping reconfigure")
                            # Still ensure visibility
                            list_widget.setVisible(True)
                            list_widget.show()
                            self.manage_list_widgets(layer_props)
                            return

                # Cancel all tasks for the OLD layer BEFORE changing to new layer
                if is_layer_valid(self.layer) and self.layer.id() != layer.id():
                    old_layer_id = self.layer.id()
                    self._filter_debounce_timer.stop()
                    self._cancel_deferred_populate()
                    for task_type in self.tasks:
                        if old_layer_id in self.tasks[task_type]:
                            try:
                                task = self.tasks[task_type][old_layer_id]
                                if isinstance(task, QgsTask):
                                    task.cancel()
                                    logger.debug(f"Cancelled task {task_type} for old layer {old_layer_id}")
                            except (RuntimeError, KeyError):
                                pass

                    self.filter_le.clear()
                    self.items_le.clear()

                self.layer = layer
                self._cached_layer_name = layer.name()

                # Ensure the widget exists for the new layer
                widget_already_existed = self.layer.id() in self.list_widgets
                if not widget_already_existed:
                    self.manage_list_widgets(layer_props)

                # Validate required keys exist
                pk_name = layer_props.get("infos", {}).get("primary_key_name")
                if pk_name is not None and self.layer.id() in self.list_widgets:
                    if self.list_widgets[self.layer.id()].getIdentifierFieldName() != pk_name:
                        logger.debug(f"Updating identifier field from '{self.list_widgets[self.layer.id()].getIdentifierFieldName()}' to '{pk_name}'")
                        self.list_widgets[self.layer.id()].setIdentifierFieldName(pk_name)

                    # Reset stale display expression when reusing widget
                    current_expr = self.list_widgets[self.layer.id()].getDisplayExpression()
                    if current_expr and current_expr != pk_name:
                        logger.debug(f"Resetting stale display expression '{current_expr}'")
                        self.list_widgets[self.layer.id()].setDisplayExpression("")

                # FIX 2026-01-18: Only refresh widget visibility if it already existed
                # If widget was just created, it's already visible and properly configured
                if widget_already_existed:
                    self.manage_list_widgets(layer_props)

                if self.layer.id() in self.list_widgets:
                    self.filter_le.setText(self.list_widgets[self.layer.id()].getFilterText())

                    # Update display expression
                    expected_expression = layer_props.get("exploring", {}).get("multiple_selection_expression", "")
                    current_expression = self.list_widgets[self.layer.id()].getDisplayExpression()

                    # FIX 2026-01-18: ALWAYS ensure we have a valid expression
                    # If expected_expression is empty, use identifier field or first field
                    if not expected_expression or expected_expression.strip() == '':
                        identifier_field = self.list_widgets[self.layer.id()].getIdentifierFieldName()
                        if identifier_field:
                            expected_expression = identifier_field
                            logger.debug(f"Empty expected_expression, using identifier field '{identifier_field}'")
                        else:
                            # Fallback to first field
                            field_names = [field.name() for field in layer.fields()]
                            if field_names:
                                expected_expression = field_names[0]
                                logger.debug(f"No identifier, using first field '{expected_expression}'")

                    # CRITICAL: Always update if current is empty or different
                    should_update = (not current_expression or
                                   current_expression != expected_expression or
                                   self.list_widgets[self.layer.id()].count() == 0)

                    if should_update:
                        logger.debug(f"Updating display expression to '{expected_expression}'")
                        # FIX 2026-01-18: Never skip task when list is empty
                        force_task = self.list_widgets[self.layer.id()].count() == 0
                        # FIX 2026-01-18 v8: Propagate preserve_checked
                        self.setDisplayExpression(expected_expression, skip_task=(skip_task and not force_task), preserve_checked=preserve_checked)
                    elif not skip_task:
                        # Only launch task if not skipped and expression already correct
                        # FIX 2026-01-19 v4: Always preserve checked when sync-populating
                        self._populate_features_sync(expected_expression, preserve_checked=True)
                else:
                    logger.error(f"Failed to create list widget for layer {self.layer.id()}")

        except (AttributeError, RuntimeError):
            try:
                self.filter_le.clear()
                self.items_le.clear()
            except (AttributeError, RuntimeError):
                pass

    def setFilterExpression(self, filter_expression, layer_props):
        """Set the filter expression for the current layer.

        FIX 2026-01-19 v4: Added preserve_checked=True to preserve checked items
        when the display expression is rebuilt after filter change.
        """
        if is_layer_valid(self.layer):
            if self.layer.id() not in self.list_widgets:
                self.manage_list_widgets(layer_props)
            if self.layer.id() in self.list_widgets:
                if filter_expression != self.list_widgets[self.layer.id()].getFilterExpression():
                    if QgsExpression(filter_expression).isField() is False:
                        self.list_widgets[self.layer.id()].setFilterExpression(filter_expression)
                        expression = self.list_widgets[self.layer.id()].getDisplayExpression()
                        # FIX 2026-01-19 v4: Always preserve checked items during filter change
                        self.setDisplayExpression(expression, preserve_checked=True)

    def setDisplayExpression(self, expression, skip_task=False, preserve_checked=False):
        """Set the display expression and rebuild the features list.

        Args:
            expression: The display expression to use
            skip_task: If True, skip the feature population task. However, if the list
                      is empty, task will be forced to ensure data is loaded.
            preserve_checked: If True, save checked items before clear and restore after.
                            Use when syncing from QGIS to prevent losing selection.

        FIX 2026-01-18: Enhanced to always ensure list is populated, even when skip_task=True
        if the list widget is empty. This fixes the issue where multiple selection widget
        shows empty list on first load.

        FIX 2026-01-18 v8: Added preserve_checked parameter to save/restore checked items
        during list rebuild. This prevents items from disappearing during QGIS sync.
        """
        logger.debug(f"QgsCheckableComboBoxFeaturesListPickerWidget.setDisplayExpression: {expression}, skip_task={skip_task}, preserve_checked={preserve_checked}")

        if is_layer_valid(self.layer):
            if self.layer.id() not in self.list_widgets:
                logger.warning(f"No list widget found for layer {self.layer.id()}")
                return

            self.filter_le.clear()
            self.items_le.clear()

            # FIX 2026-01-18: Force task if list is empty (data must be loaded)
            list_widget = self.list_widgets[self.layer.id()]
            if list_widget.count() == 0 and skip_task:
                logger.info("setDisplayExpression: List is empty, forcing feature load (was skip_task=True)")
                skip_task = False

            # Handle empty or invalid expression
            working_expression = expression
            if not expression or expression.strip() == '':
                identifier_field = list_widget.getIdentifierFieldName()
                if identifier_field:
                    logger.debug(f"Empty expression, using identifier field '{identifier_field}'")
                    working_expression = identifier_field
                    list_widget.setExpressionFieldFlag(True)
                else:
                    field_names = [field.name() for field in self.layer.fields()]
                    if field_names:
                        working_expression = field_names[0]
                        logger.debug(f"No identifier field, using first field '{working_expression}'")
                        list_widget.setExpressionFieldFlag(True)
                    else:
                        logger.warning("No fields available for layer")
                        return
            elif QgsExpression(expression).isField():
                working_expression = expression.replace('"', '')
                self.list_widgets[self.layer.id()].setExpressionFieldFlag(True)
            else:
                expr = QgsExpression(expression)
                if not expr.isValid():
                    identifier_field = self.list_widgets[self.layer.id()].getIdentifierFieldName()
                    if identifier_field:
                        logger.debug(f"Invalid expression '{expression}', using identifier field")
                        working_expression = identifier_field
                        self.list_widgets[self.layer.id()].setExpressionFieldFlag(True)
                    else:
                        logger.warning("Invalid expression and no identifier field")
                        return
                else:
                    working_expression = expression
                    self.list_widgets[self.layer.id()].setExpressionFieldFlag(False)

            self.list_widgets[self.layer.id()].setDisplayExpression(working_expression)

            # FIX 2026-01-18 v10: Save checked items before clear if preserve_checked is True
            # Use getCheckedFeatureIds() on self (the parent widget), NOT on list_widgets
            saved_checked_fids = []
            if preserve_checked:
                try:
                    # getCheckedFeatureIds() is defined on QgsCheckableComboBoxFeaturesListPickerWidget
                    saved_checked_fids = self.getCheckedFeatureIds()
                    if saved_checked_fids:
                        logger.info(f"Preserving {len(saved_checked_fids)} checked items: {saved_checked_fids}")
                except Exception as save_err:
                    logger.warning(f"Could not save checked items: {save_err}")

            # FIX 2026-01-19 v4: Don't clear here - _populate_features_sync will do it
            # and can preserve checked items. Just update visuals.
            # PERF 2026-09-12: no processEvents() here — it re-entered pending
            # selection/layer signals in the middle of a rebuild.
            try:
                self.list_widgets[self.layer.id()].viewport().update()
            except Exception as clear_err:
                logger.debug(f"Could not update widget: {clear_err}")

            # Build features list synchronously (unless skipped)
            # FIX 2026-01-19 v4: Pass preserve_checked to _populate_features_sync
            if not skip_task:
                self._populate_features_sync(working_expression, preserve_checked=preserve_checked)
            else:
                # FIX 2026-01-19: Even when skipping task, ensure list widget is visible
                # This prevents the list from disappearing when skip_task=True
                list_widget = self.list_widgets[self.layer.id()]
                if not list_widget.isVisible():
                    logger.debug("setDisplayExpression: List widget hidden, making visible (skip_task=True)")
                    list_widget.setVisible(True)
                    list_widget.show()
                    list_widget.viewport().update()
                    if self.layout:
                        self.layout.invalidate()
                        self.layout.activate()
                    # FIX 2026-02-12: Propagate geometry change to parent layouts
                    self.updateGeometry()

            # FIX 2026-01-18 v10: Restore checked items after populate if preserve_checked is True
            if preserve_checked and saved_checked_fids:
                try:
                    logger.info(f"Restoring {len(saved_checked_fids)} checked items after populate")
                    self.setCheckedFeatureIds(saved_checked_fids, emit_signal=False)
                except Exception as restore_err:
                    logger.warning(f"Could not restore checked items: {restore_err}")

    def _orders_server_side(self) -> bool:
        """Whether the limited request may carry an ORDER BY.

        PERF 2026-09-14, measured in QGIS 4.2 on PostgreSQL (LIMIT 1001,
        NoGeometry): ORDER BY "cleabs" 13.6 s and ORDER BY the primary key
        11.0 s on troncon_de_route (370 690 rows), 16.8 s / 12.6 s on batiment
        (681 654 rows), against 24 ms without ORDER BY. The order is not pushed
        to the server, so the whole table is fetched and sorted client-side
        before the limit applies; a layer change paid that on every PostgreSQL
        layer. The rows are sorted by display value client-side anyway, and the
        text filter searches the whole layer server-side. GeoPackage keeps the
        server order (batiment, 1.17 M rows: 0.6 s).

        2026-10-17: same for web services and remote files (WFS, OGC API
        Features, /vsicurl/...): QGIS sorts them client-side, so the limited
        request downloaded the whole layer before keeping 1001 rows.
        """
        try:
            provider = self.layer.providerType()
            source = self.layer.source()
        except (RuntimeError, AttributeError):
            return True
        if provider == 'postgres':
            return False
        try:
            from ...filtermate_core.domain.source_capability import classify
        except ImportError:
            from filtermate_core.domain.source_capability import classify
        return not classify(provider, source).is_remote

    CANVAS_DEFER_FALLBACK_MS = 15000
    CANVAS_DEFER_MAX_ROUNDS = 3

    def _layer_id_or_none(self):
        try:
            return self.layer.id() if self.layer is not None else None
        except (RuntimeError, AttributeError):  # layer deleted
            return None

    def _cancel_deferred_populate(self):
        """Drop the population waiting for the canvas (the layer changes)."""
        self._deferred_populate_armed = False
        self._deferred_populate_request = None

    def _canvas_is_drawing(self) -> bool:
        try:
            from qgis.utils import iface
            canvas = iface.mapCanvas() if iface is not None else None
            return bool(canvas is not None and canvas.isDrawing())
        except Exception:
            return False

    def _defer_populate_while_canvas_draws(self, expression, preserve_checked, force_full, search_text) -> bool:
        """Postpone a PostgreSQL population while the canvas is rendering.

        PERF 2026-09-14, QGIS 4.2: the limited request takes 12 ms on an idle
        PostgreSQL layer but blocked the main thread for 17.7 s right after a
        project opened, while the canvas was rendering the 18 PostgreSQL
        layers (the provider connection pool is busy with the render jobs).
        The population is run once the canvas has refreshed, or after
        CANVAS_DEFER_FALLBACK_MS at the latest. Returns True when deferred.
        """
        if getattr(self, '_skip_canvas_defer', False) or self._orders_server_side():
            return False
        if not self._canvas_is_drawing():
            return False
        # 2026-10-17: the latest request runs, for the layer it was made for. The closure ran
        # the first request's expression, and the requests made while it waited were lost;
        # after a layer change it populated the new layer with the old layer's expression.
        self._deferred_populate_request = (
            self._layer_id_or_none(), expression, preserve_checked, force_full, search_text)
        if getattr(self, '_deferred_populate_armed', False):
            return True
        self._deferred_populate_armed = True
        revision = getattr(self, '_selection_revision', 0)
        generation = self._deferred_populate_gen = getattr(self, '_deferred_populate_gen', 0) + 1
        weak_self = weakref.ref(self)
        from qgis.utils import iface
        canvas = iface.mapCanvas()
        rounds = {'timer': 0}

        def run_deferred(from_timer=False):
            widget = weak_self()
            if (widget is None or not getattr(widget, '_deferred_populate_armed', False)
                    or getattr(widget, '_deferred_populate_gen', None) != generation):
                try:  # canceled (layer change) or superseded: no longer waits for the canvas
                    canvas.mapCanvasRefreshed.disconnect(run_deferred)
                except (TypeError, RuntimeError):
                    pass
                return
            if from_timer and widget._canvas_is_drawing() and rounds['timer'] < widget.CANVAS_DEFER_MAX_ROUNDS:
                # 2026-09-14: an 8 s fallback fired while the canvas was still
                # rendering and the population blocked 10.8 s anyway; wait
                # another round (the refresh signal still ends the wait).
                rounds['timer'] += 1
                QTimer.singleShot(widget.CANVAS_DEFER_FALLBACK_MS, lambda: run_deferred(True))
                return
            widget._deferred_populate_armed = False
            try:
                canvas.mapCanvasRefreshed.disconnect(run_deferred)
            except (TypeError, RuntimeError):
                pass
            request = widget._deferred_populate_request
            widget._deferred_populate_request = None
            if request is None or request[0] is None or request[0] != widget._layer_id_or_none():
                logger.debug("_populate_features_sync: deferred population dropped (the layer changed)")
                return
            _, expression_now, preserve_now, force_now, search_now = request
            widget._skip_canvas_defer = True
            try:
                widget._populate_features_sync(
                    expression_now, preserve_checked=preserve_now,
                    force_full=force_now, search_text=search_now,
                )
            finally:
                widget._skip_canvas_defer = False
            if preserve_now and getattr(widget, '_selection_revision', 0) != revision:
                # Selected on the map while the rows of before were there: these had no row to tick
                wanted = {str(fid) for fid in widget._desired_checked_ids}
                if wanted - {str(fid) for fid in widget.getCheckedFeatureIds()}:
                    widget.setCheckedFeatureIds(widget._desired_checked_ids, emit_signal=False)

        try:
            canvas.mapCanvasRefreshed.connect(run_deferred)
        except (TypeError, RuntimeError, AttributeError) as exc:
            logger.debug(f"mapCanvasRefreshed unavailable, fallback timer only: {exc}")
        QTimer.singleShot(self.CANVAS_DEFER_FALLBACK_MS, lambda: run_deferred(True))
        logger.info(
            f"_populate_features_sync: {self._cached_layer_name} population deferred until the canvas "
            f"finishes rendering (PostgreSQL / remote source, fallback {self.CANVAS_DEFER_FALLBACK_MS} ms "
            f"x{self.CANVAS_DEFER_MAX_ROUNDS + 1})"
        )
        return True

    def _populate_features_sync(self, expression, preserve_checked=False, force_full=False, search_text=None):
        """Populate features list synchronously.

        FIX 2026-01-19: Added explicit visual refresh after population to ensure
        the list is displayed correctly.

        FIX 2026-01-19 v4: Added preserve_checked parameter to maintain checkbox state
        during repopulation. This prevents the auto-uncheck issue.

        PERF 2026-09-12: the scan is bounded by ``feature_picker_limit`` (rows are
        requested sorted by the display expression so the first N are
        predictable). Checked rows beyond the limit are recovered by identifier,
        ``search_text`` runs the text filter server-side over the whole layer,
        and ``force_full`` loads everything (used by "Select All").

        Args:
            expression: The display expression to use
            preserve_checked: If True, save and restore checked items after population
            force_full: Ignore the fetch limit and load every feature
            search_text: Case-insensitive text to match against the display value
        """
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return

        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self.layer):
            return self._populate_features_async(expression, preserve_checked, force_full, search_text)
        self.bringRows()

        list_widget = self.list_widgets[self.layer.id()]
        try:
            link_filter = (list_widget.getFilterExpression() or "").strip()
        except (RuntimeError, AttributeError):
            link_filter = ""

        # PERF 2026-09-13: skip a request identical to the one just completed
        # (two full ordered scans of a filtered PostgreSQL road layer cost
        # 6 s each during one layer change).
        _t0 = time.perf_counter()
        try:
            subset_signature = (self.layer.subsetString() or '', self._read_layer() is not self.layer)
        except (RuntimeError, AttributeError):
            subset_signature = ''
        signature = (
            self.layer.id(), str(expression), subset_signature,
            self._sort_order, bool(force_full), (search_text or '').strip(),
            link_filter,
        )
        last_signature, last_time = getattr(self, '_last_populate', (None, 0.0))
        if (signature == last_signature and list_widget.count() > 0
                and time.monotonic() - last_time < POPULATE_DEDUPE_SECONDS):
            logger.debug("_populate_features_sync: identical request just completed - skipped")
            return
        if self._defer_populate_while_canvas_draws(expression, preserve_checked, force_full, search_text):
            return

        # FIX 2026-01-19 v4: Save checked items BEFORE clearing
        saved_checked_fids = []
        if preserve_checked:
            saved_checked_fids = self.getCheckedFeatureIds()
            if saved_checked_fids:
                logger.debug(f"_populate_features_sync: Preserving {len(saved_checked_fids)} checked items")
        sought = self._hidden_choice(list_widget) if preserve_checked else []
        saved_checked_fids = saved_checked_fids or sought

        identifier_field = self._identifier_field_of_layer(list_widget.getIdentifierFieldName())
        identifier_numeric = bool(getattr(list_widget, 'identifier_field_type_numeric', False))
        expr, context = self._make_display_evaluator(expression)

        # PERF 2026-09-12: bound the synchronous scan. Before this, the whole
        # layer was iterated on the GUI thread at every layer change (a
        # 500k-feature BD TOPO layer froze QGIS for seconds). The limit comes
        # from APP.OPTIONS.EXPLORATION.feature_picker_limit (default 1000, at
        # least 100 from the options panel; 0 only by code disables it).
        fetch_limit = 0
        if not force_full:
            try:
                fetch_limit = int(list_widget.getLimit() or 0)
            except (TypeError, ValueError):
                fetch_limit = 0

        search_text = (search_text or '').strip()
        asked = self._request_of_rows(list_widget, expression, link_filter, search_text, fetch_limit)
        if asked is None:
            return
        request, server_sorted = asked
        kept = self._rows_to_keep(list_widget)
        list_widget.clear()

        features_data = []
        scanned = 0
        for feature in safe_iterate_features(self._read_layer(), request):
            scanned += 1
            if fetch_limit > 0 and scanned > fetch_limit:
                break
            try:
                features_data.append(self._row_from_feature(feature, identifier_field, expression, expr, context))
            except Exception as e:
                logger.debug(f"Error processing feature: {e}")
                continue

        truncated = fetch_limit > 0 and scanned > fetch_limit

        # FIX 2026-01-19 v4: Build set of checked FIDs for O(1) lookup
        checked_fid_set = set()
        if saved_checked_fids:
            for fid in saved_checked_fids:
                checked_fid_set.add(fid)
                # Also add string version for comparison
                if not isinstance(fid, str):
                    checked_fid_set.add(str(fid))

        # PERF 2026-09-12: rows checked before the rebuild that fall outside the
        # (limited or searched) scan must still be shown, otherwise a multi-step
        # filter would silently drop them. Fetch just those rows by identifier.
        if checked_fid_set and (truncated or search_text):
            loaded_fids = {row[1] for row in features_data}
            loaded_fids.update(str(f) for f in list(loaded_fids))
            missing = [fid for fid in saved_checked_fids if fid not in loaded_fids and str(fid) not in loaded_fids]
            if missing:
                recovered = self._fetch_rows_by_identifier(identifier_field, missing, expression, identifier_numeric)
                features_data.extend(recovered)
                logger.debug(f"_populate_features_sync: Recovered {len(recovered)}/{len(missing)} checked items beyond the scan")

        # Sort features
        reverse = self._sort_order == 'DESC'
        features_data.sort(key=lambda x: (x[0] if x[0] is not None else ""), reverse=reverse)

        self._apply_population(list_widget, features_data, truncated, scanned, search_text, server_sorted,
                               fetch_limit, checked_fid_set, saved_checked_fids, signature, _t0, force_full, kept,
                               set() if sought else None, sought)
        to_search = self._to_search(list_widget)
        if to_search:
            self._populate_features_sync(expression, preserve_checked=True, search_text=to_search)

    def _request_of_rows(self, list_widget, expression, link_filter, search_text, fetch_limit):
        """``(request, whether its features come in the order of the rows)`` for the rows of a list, the ``fetch_limit``
        first ones when it has one; None for a filter that is not valid: nothing new is read, the list is left as it is.

        The link expression of EXPLORING filters the rows read, ANDed with the text search (audit of 2026-11-24: the
        multiple list never applied it)."""
        request = QgsFeatureRequest()
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        display_sql = self._display_expression_sql(expression, list_widget)
        search_filter = self._search_expression(display_sql, search_text) if search_text else ""
        combined = self._combine_filter_expressions(link_filter, search_filter)
        if combined and not QgsExpression(combined).isValid():
            logger.warning(f"_populate_features_sync: invalid combined filter left unread: {combined!r}")
            return None
        if combined:
            request.setFilterExpression(combined)
        server_sorted = False
        if fetch_limit > 0:
            # Sorted by display value so "the first N" is predictable, and one
            # extra row so truncation is detected exactly. Not on PostgreSQL:
            # see _orders_server_side (the order is not pushed to the server).
            if self._orders_server_side():
                try:
                    order = QgsFeatureRequest.OrderBy([
                        QgsFeatureRequest.OrderByClause(display_sql, self._sort_order != 'DESC')
                    ])
                    request.setOrderBy(order)
                    server_sorted = True
                except Exception as order_err:
                    logger.debug(f"_populate_features_sync: could not order request: {order_err}")
            request.setLimit(fetch_limit + 1)
        return request, server_sorted

    def _apply_population(self, list_widget, features_data, truncated, scanned, search_text, server_sorted,
                          fetch_limit, checked_fid_set, saved_checked_fids, signature, _t0, force_full, kept=(),
                          asked=None, sought=()):
        """Render a completed list read on the GUI thread. ``kept``: the ticked rows that stay, though the filter of the
        layer hides them (``_rows_to_keep``). ``asked``: the ticked rows looked for, when not all of them were.
        ``sought``: the ones chosen that had no row until now (``_hidden_choice``)."""
        list_widget.setTruncated(truncated)
        list_widget.setSearchText(search_text)
        subset = self.layer.subsetString() or ''
        away = {str(fid) for fid in (saved_checked_fids if asked is None else asked)}
        if list_widget.getSubsetString() == subset:
            away |= list_widget.taken_away  # by an earlier read with this filter
        read = {str(row[1]) for row in features_data}
        if sought:
            kept = [*kept, *self._hidden_still(list_widget, sought, read)]
            wanted, back = {str(fid) for fid in sought}, read | {str(fid) for _display, fid in kept}
            list_widget.given_back[list_widget.read_with] = wanted & back or wanted  # one may have been deleted
        list_widget.setSubsetString(subset)
        list_widget.read_with = self._reads_with(list_widget)
        self._followed = None
        if truncated and server_sorted:
            logger.info(f"_populate_features_sync: List limited to the first {fetch_limit} features (feature_picker_limit)")
            tooltip = QCoreApplication.translate(
                "QgsCheckableComboBoxFeaturesListPickerWidget",
                "Showing the first {0} features sorted by display value. "
                "Type in the text filter to search the whole layer; "
                "\"Select All\" loads the full list."
            ).format(fetch_limit)
        elif truncated:
            logger.info(f"_populate_features_sync: List limited to {fetch_limit} features (feature_picker_limit, unordered sample)")
            tooltip = QCoreApplication.translate(
                "QgsCheckableComboBoxFeaturesListPickerWidget",
                "Showing {0} features of the layer, sorted by display value. "
                "Type in the text filter to search the whole layer; "
                "\"Select All\" loads the full list."
            ).format(fetch_limit)
        elif search_text:
            tooltip = QCoreApplication.translate(
                "QgsCheckableComboBoxFeaturesListPickerWidget",
                "Search results for \"{0}\" over the whole layer."
            ).format(search_text)
        else:
            tooltip = ""
        try:
            list_widget.setToolTip(tooltip)
        except Exception:  # nosec B110 - tooltip is cosmetic
            pass

        if kept:
            kept = [row for row in kept if str(row[1]) not in read and row[1] in checked_fid_set]
            features_data = sorted(features_data + kept, key=lambda row: row[0] or "",
                                   reverse=self._sort_order == 'DESC')

        list_widget.taken_away = away - {str(row[1]) for row in features_data}

        # Populate list widget
        kept_ids = {fid for _display, fid in kept}
        hidden = self._hidden_rows(list_widget, features_data) | kept_ids
        for display_value, fid in features_data:
            item = self._add_row_item(list_widget, display_value, fid, fid in checked_fid_set)
            if fid in hidden:
                item.setData(4, "False")
                self._style_row(item)
                if fid in kept_ids:
                    item.setData(self.KEPT, True)

        list_widget.setFeaturesList(features_data)
        list_widget.setTotalFeaturesListCount(len(features_data))
        self._last_populate = (signature, time.monotonic())
        _elapsed_ms = (time.perf_counter() - _t0) * 1000.0
        if _elapsed_ms >= 250:
            # The caller chain names the path that asked for this population
            # (2026-09-13: two identical 700 ms populations per PostgreSQL layer
            # change, from two different callers; the log could not tell which).
            callers = " < ".join(
                frame.name for frame in reversed(traceback.extract_stack(limit=7)[:-1])
            )
            logger.info(
                f"⏱ picker_populate: {_elapsed_ms:.0f} ms ({self._cached_layer_name}, "
                f"{len(features_data)} row(s), scanned {scanned}, "
                f"{'search' if search_text else ('full' if force_full else f'limit {fetch_limit}')}; "
                f"via {callers})"
            )

        # FIX 2026-01-19: Force visual refresh after population
        # This ensures the list is displayed correctly, especially after layer changes
        list_widget.setVisible(True)
        list_widget.show()
        list_widget.viewport().update()
        list_widget.update()

        # Force layout update
        if self.layout:
            self.layout.invalidate()
            self.layout.activate()

        # FIX 2026-02-12: Propagate geometry change to parent layouts so scroll area
        # and parent groupbox allocate space for the populated list widget
        self.updateGeometry()

        self.connect_filter_lineEdit()
        self._name_checked(self.tickedRows())

        # Whoever reads the rows, the text typed above them hides those without it
        if self.filter_le.text():
            self._hide_by_text(list_widget, self.filter_le.text())
        else:
            list_widget.setVisibleFeaturesList([])

        restored_count = len([fid for fid in saved_checked_fids if fid in checked_fid_set]) if saved_checked_fids else 0
        logger.debug(f"Populated {len(features_data)} features (restored {restored_count} checked), visible={list_widget.isVisible()}")
        self.populationFinished.emit()

    def _read_layer(self):
        """The layer the rows are read from: ``self.layer``, or a copy of it without its filter
        (ui/controllers/whole_choices.py)."""
        return self.reads(self.layer) if self.reads is not None else self.layer

    def _hidden_rows(self, list_widget, rows):
        """The identifiers of ``rows`` the filter of the layer hides: none, but when a copy without it was read."""
        if not rows or self._read_layer() is self.layer:
            return set()
        from ...adapters.qgis.whole_layer import among
        identifier = self._identifier_field_of_layer(list_widget.getIdentifierFieldName())
        listed, shown = [row[1] for row in rows], set()
        index = self.layer.fields().indexOf(identifier) if identifier else -1
        for feature in self._features_of(self.layer, identifier, listed, lambda part: (
                self._build_identifier_lookup_request(identifier, part, self._identifier_is_numeric())
                if identifier else among(part)), key_only=True):
            shown.add(str(feature.attribute(index) if index >= 0 else feature.id()))
        return {fid for fid in listed if str(fid) not in shown}

    @staticmethod
    def _features_of(layer, identifier, values, chunked, chunk_size=500, key_only=False):
        """The features of ``layer`` whose ``identifier`` is among ``values``: by chunks (``chunked(part)``, the request of
        one), or in one pass when there are several and QGIS would compare every feature with each of them."""
        if identifier and len(values) > chunk_size:
            from ...adapters.native_filter.choice import compares_each, features_of_keys
            if compares_each(layer):
                yield from features_of_keys(layer, identifier, values, geometry=False, key_only=key_only)
                return
        for start in range(0, len(values), chunk_size):
            yield from safe_iterate_features(layer, chunked(values[start:start + chunk_size]))

    def read_again(self):
        """The rows read again, after what they are read from changed; a row ticked that is no longer offered is no
        longer chosen, and that is announced. What « Exclude » hid is the choice before and after, whether « Add »
        shows it or not: nothing is announced then."""
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return
        list_widget = self.list_widgets[self.layer.id()]
        before = {str(fid) for fid in self.getCheckedFeatureIds()}
        choice = before or {str(row[1]) for row in list_widget.getSelectedFeaturesList()}
        self._populate_features_sync(list_widget.getDisplayExpression(), preserve_checked=True)
        if {str(fid) for fid in self.getCheckedFeatureIds()} not in (before, choice) \
                and not self._as_left(list_widget, before):
            self._emit_checked_items_update(force_emit=True)

    def follow_filter(self) -> bool:
        """The rows read again once the filter of the layer is no longer the one they were read with.

        Unfilter, a panel, the agent and the Query Builder of QGIS change it without a word to this list, which went on
        offering what the filter before had left (25/12/2026). None of them is a choice made here: a ticked row the new
        filter hides stays ticked, in the colour of the rows it hides (``_rows_to_keep``).

        Returns:
            True when the rows are read again, now or in a task.
        """
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return False
        list_widget, subset = self.list_widgets[self.layer.id()], self.layer.subsetString() or ''
        if list_widget.getSubsetString() in (None, subset):
            return False
        if getattr(getattr(self, '_population_query', None), 'task', None) is not None:
            return False  # a change of the filter ends the reads under way: this one was asked since
        self._followed = (self.layer.id(), subset)
        self._populate_features_sync(list_widget.getDisplayExpression(), preserve_checked=True,
                                     search_text=self._search_wanted(list_widget) or None)
        return True

    def _rows_to_keep(self, list_widget):
        """``(display value, identifier)`` of the ticked rows that stay when they are not read again: the filter of the
        layer hides them. All of them when it changed under the list (``follow_filter``), then the same ones until it
        changes again. Not after a Filter of FilterMate or an Undo: their list holds what they left.

        Taken just before the rows go: one may have been ticked while the new ones were awaited."""
        ticked = list_widget.ticked()
        if ticked:
            list_widget.ticked_names = {str(row[1]): row[0] for row in ticked}
        subset = self.layer.subsetString() or ''
        if not subset or self._read_layer() is not self.layer:  # nothing is hidden, or the hidden ones are read too
            return []
        follows = self._followed == (self.layer.id(), subset)
        if not follows and list_widget.getSubsetString() != subset:
            return []
        stay = ticked
        if not follows:
            items = [list_widget.item(index) for index in range(list_widget.count())]
            hidden = {item.data(3) for item in items if item.data(self.KEPT)}
            stay = [row for row in ticked if row[1] in hidden]
        return [(row[0], row[1]) for row in stay]

    def _search_wanted(self, list_widget):
        """What to ask the layer for the text typed: '' while the list holds all the rows, that hide by themselves."""
        searched = (list_widget.isTruncated() or list_widget.getSearchText()
                    or getattr(self, '_requested_search', ''))
        return self.filter_le.text().strip() if searched else ''

    def _to_search(self, list_widget):
        """The text to search the layer for, once the rows are there: the one typed above a list that no longer holds
        every row, and was not read for it; else ''."""
        if not list_widget.isTruncated() or list_widget.getSearchText():
            return ''
        return self.filter_le.text().strip()

    def _hide_by_text(self, list_widget, text):
        """Show the rows that hold ``text`` alone; without a text, all of them. The list of one feature, linked to this
        one, offers those a text lets through (``currentVisibleFeatures``).

        A web service searched for this text answers as it compares texts, accents left out for one: its answer is
        shown whole."""
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        list_widget.put_all()
        wanted, let_through = text.strip().lower(), []
        answered = bool(wanted) and list_widget.getSearchText() == text.strip() and not counts_cheaply(self.layer)
        for index in range(list_widget.count()):
            item = list_widget.item(index)
            if item:
                item.setHidden(not answered and wanted not in item.text().lower())
                if wanted and not item.isHidden():
                    let_through.append([item.data(0), item.data(3)])
        list_widget.setVisibleFeaturesList(let_through)

    def _say_refused(self, refusal):
        """Say why the rows are not read, once for a filter of the layer and not each time the list is shown. The ones
        that stay were read with the filter before: the list of one feature is not given them."""
        from ...adapters.qgis.async_query import refusal_message
        from ...infrastructure.feedback import show_warning
        show_warning(refusal_message(refusal), self.tr("Values"))
        list_widget = self.list_widgets[self.layer.id()]
        list_widget.setSubsetString(self.layer.subsetString() or '')
        list_widget.setVisibleFeaturesList([])

    def _population_loading(self, loading):
        """Show loading feedback without replacing the last successful list."""
        self.setProperty('filtermateLoading', loading)
        self.setToolTip(self.tr("Loading values…") if loading else '')

    def _populate_features_async(self, expression, preserve_checked=False, force_full=False, search_text=None,
                                 also=()):
        """Read service rows in a cancellable snapshot task; keep local reads synchronous.

        ``also``: identifiers to tick that have no row yet.

        A display expression or virtual field a worker cannot evaluate is
        refused on a web service; another source that cannot count cheaply
        (network database, remote file) is then listed on the GUI thread, as
        before 5.1.
        """
        from ...adapters.qgis.async_query import SYNTAX, expression_refusal, read_now, submit_query
        from ...adapters.qgis.source_capability_probe import capability_for_layer
        capability = capability_for_layer(self.layer)
        service = capability is not None and capability.is_remote_service
        refusal = expression_refusal(expression, self.layer.fields()) if expression else None
        if refusal == SYNTAX:
            refusal = None  # a broken display (a removed field) shows NULL rows, it reaches nothing live
        if refusal is not None and service:
            slot = getattr(self, '_population_query', None)
            if slot is not None:
                slot.cancel()
            self._say_refused(refusal)
            return
        layer = self.layer
        layer_id = layer.id()
        self._requested_search = (search_text or '').strip()
        revision = getattr(self, '_selection_revision', 0)
        if not force_full:
            self._pending_select_all = None
        lookup_slot = getattr(self, '_lookup_query', None)
        if lookup_slot is not None:
            lookup_slot.cancel()
        list_widget = self.list_widgets[layer_id]
        try:
            link_filter = (list_widget.getFilterExpression() or "").strip()
        except (RuntimeError, AttributeError):
            link_filter = ""
        saved = [*(self.getCheckedFeatureIds() if preserve_checked else []), *also]
        hidden = self._hidden_choice(list_widget) if preserve_checked and not saved else []
        saved = saved or hidden
        identifier = self._identifier_field_of_layer(list_widget.getIdentifierFieldName())
        numeric = self._identifier_is_numeric()
        search_text = (search_text or '').strip()
        limit = max(1, int(list_widget.getLimit() or feature_picker_limit() or 1000))
        if force_full:
            # "Select All" loads every row, but a web service never more keys than it can be sent.
            limit = capability.key_list_limit if service else None
        needs_geometry = bool(expression) and QgsExpression(expression).needsGeometry()
        attributes = self._row_attributes(expression, identifier)
        fields = layer.fields()
        request = QgsFeatureRequest().setFlags(
            QgsFeatureRequest.Flag.NoFlags if needs_geometry else QgsFeatureRequest.Flag.NoGeometry)
        if attributes is not None:
            request.setSubsetOfAttributes(attributes, fields)
        if limit is not None:
            request.setLimit(limit + 1)
        # The link expression of EXPLORING filters the rows read, ANDed with the text search (audit of
        # 2026-11-24: the multiple list never applied it). It goes through the read refusal below, as any
        # read of the layer does; an invalid combination reads nothing new.
        search_filter = self._search_expression(
            self._display_expression_sql(expression, list_widget), search_text) if search_text else ""
        combined = self._combine_filter_expressions(link_filter, search_filter)
        if combined and not QgsExpression(combined).isValid():
            logger.warning(f"_populate_features_async: invalid combined filter left unread: {combined!r}")
            return None
        if combined:
            request.setFilterExpression(combined)
        if refusal is None:
            from ...adapters.qgis.async_query import read_refusal
            refusal = read_refusal(layer, request)
            # A search built on a broken display (a removed field) cannot match: said, not read.
            if refusal is not None and (service or refusal == SYNTAX):
                slot = getattr(self, '_population_query', None)
                if slot is not None:
                    slot.cancel()
                self._say_refused(refusal)
                return
        immediate = refusal is not None
        expr, context = self._make_display_evaluator(expression, worker=not immediate)
        row_from_feature = type(self)._row_from_feature
        lookup_request = type(self)._build_identifier_lookup_request
        reverse = self._sort_order == 'DESC'
        signature = (layer_id, str(expression), layer.subsetString() or '', self._sort_order, bool(force_full),
                       search_text, link_filter)
        started = time.perf_counter()

        def compute(task):
            rows = []
            scanned = 0
            for feature in task.features(request):
                scanned += 1
                if limit is not None and scanned > limit:
                    break
                rows.append(row_from_feature(feature, identifier, expression, expr, context))
            truncated = limit is not None and scanned > limit
            loaded = {str(row[1]) for row in rows}
            missing = [fid for fid in saved if str(fid) not in loaded]
            if hidden and not truncated and not search_text:
                missing = []  # all the rows are there: this filter hides them still
            for start in range(0, len(missing), 500):
                if task.isCanceled():
                    break
                recovery = lookup_request(identifier, missing[start:start + 500], numeric)
                if needs_geometry:
                    recovery.setFlags(QgsFeatureRequest.Flag.NoFlags)
                if attributes is not None:
                    recovery.setSubsetOfAttributes(attributes, fields)
                for feature in task.features(recovery):
                    rows.append(row_from_feature(feature, identifier, expression, expr, context))
            rows.sort(key=lambda row: row[0] or '', reverse=reverse)
            return rows, truncated, scanned

        def deliver(result):
            if not is_layer_valid(self.layer) or self.layer is not layer:
                return
            if str(list_widget.getDisplayExpression()) != str(expression):
                return
            if getattr(self, '_requested_search', '') != search_text:
                return
            try:
                landed_link = (list_widget.getFilterExpression() or "").strip()
            except (RuntimeError, AttributeError):
                return
            if landed_link != link_filter:
                return  # a newer link expression launched its own read meanwhile
            rows, truncated, scanned = result
            if force_full and truncated:
                from ...infrastructure.feedback import show_warning
                show_warning(self.tr(
                    "The remote list exceeds the safe selection limit. Select fewer features or filter the layer first."),
                    self.tr("Selection"))
                return
            wanted, sought = saved, hidden
            if getattr(self, '_selection_revision', 0) != revision:
                wanted, sought = getattr(self, '_desired_checked_ids', self.getCheckedFeatureIds()), []
            current_checked = set(wanted)
            current_checked.update(str(fid) for fid in wanted)
            kept, asked = self._rows_to_keep(list_widget), {str(fid) for fid in saved}
            if truncated or search_text:
                # Ticked while the rows were awaited, they were not looked for: beyond the list, or hidden, none knows
                loaded = {str(row[1]) for row in rows}
                rows = sorted(rows + [row for row in kept if str(row[1]) not in asked | loaded
                                      and row[1] in current_checked], key=lambda row: row[0] or '', reverse=reverse)
            list_widget.clear()
            self._apply_population(list_widget, rows, truncated, scanned, search_text, False,
                                   limit, current_checked, wanted, signature, started, force_full, kept,
                                   set() if sought else asked if truncated or search_text else None, sought)
            present = {str(row[1]) for row in [*rows, *kept]} | {str(fid) for fid in sought}  # just looked for
            missing = [fid for fid in wanted if str(fid) not in present]
            to_search = self._to_search(list_widget)
            if to_search:  # this other read looks for them too: it would end theirs
                self._populate_features_async(expression, True, search_text=to_search, also=missing)
                return
            if missing:
                self._recover_remote_rows(identifier, missing, expression, numeric)
            pending = getattr(self, '_pending_select_all', None)
            if pending and force_full:
                self._pending_select_all = None
                self.select_all(pending)

        if immediate:
            slot = getattr(self, '_population_query', None)
            if slot is not None:
                slot.cancel()
            done, result = read_now(layer, compute)
            if done:
                deliver(result)
            return None
        return submit_query(self, '_population_query', layer, self.tr("Loading values…"),
                            compute, deliver, self._population_loading)

    def _row_attributes(self, expression, identifier):
        """Fields a list row reads (its identifier, its display expression), None for all of them.

        A worker evaluates only the virtual fields a request reads: one a
        worker cannot evaluate refuses the list only when it is displayed.
        """
        fields = self.layer.fields()
        names = {identifier} if identifier else set()
        if expression:
            if fields.indexOf(expression) >= 0:
                names.add(expression)
            else:
                parsed = QgsExpression(expression)
                columns = set(parsed.referencedColumns())
                if parsed.hasParserError() or '#!allattributes!#' in columns:
                    return None
                names |= columns
        return sorted(names)

    def _make_display_evaluator(self, expression, worker=True):
        """Return ``(expr, context)`` for the display expression; ``expr`` is None for a plain field.

        A layer read in a worker (no cheap count) gets a context of its fields
        only: project and layer scopes reach live objects. ``worker=False``
        (a read on the GUI thread) keeps them.
        """
        expr = QgsExpression(expression) if expression and not QgsExpression(expression).isField() else None
        context = QgsExpressionContext()
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if worker and not counts_cheaply(self.layer):
            fields = self.layer.fields()
            if expr is None and expression and fields.indexOf(expression) < 0:
                expr = QgsExpression(expression)
            context.setFields(fields)
            return expr, context
        context.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(self.layer))
        return expr, context

    @staticmethod
    def _combine_filter_expressions(*parts):
        """One filter from several: each part kept in parentheses, ANDed. Empty parts are dropped."""
        kept = [part.strip() for part in parts if part and part.strip()]
        if not kept:
            return ""
        return " AND ".join(f"({part})" for part in kept)

    def _search_expression(self, display_sql, search_text):
        """Case-insensitive "contains" filter of the text search.

        2026-10-17: on a web service (or remote file) whose display is a text
        field, ``"field" ILIKE '%x%'``: QGIS translates it to the server's
        filter (OGC PropertyIsLike matchCase=false, CQL2...), where
        ``lower(to_string(...)) LIKE`` is evaluated client-side after
        downloading every feature.
        """
        pattern = QgsExpression.quotedValue('%' + search_text + '%')
        if not display_sql.startswith('(') and self._displays_remote_text_field(display_sql):
            return f"{display_sql} ILIKE {pattern}"
        return f"lower(to_string({display_sql})) LIKE {QgsExpression.quotedValue('%' + search_text.lower() + '%')}"

    def _displays_remote_text_field(self, display_sql):
        """Whether ``display_sql`` (a quoted field name) is a text field of a remote layer."""
        if self._orders_server_side():
            return False
        try:
            if self.layer.providerType() == 'postgres':
                return False
            fields = self.layer.fields()
            index = fields.indexOf(display_sql.strip('"').replace('""', '"'))
            if index < 0:
                return False
            field = fields.at(index)
            is_date = getattr(field, 'isDateOrTime', lambda: False)()
            return not field.isNumeric() and not is_date
        except (RuntimeError, AttributeError):
            return False

    @staticmethod
    def _display_expression_sql(expression, list_widget):
        """Display expression as an expression string (quoted when it is a bare field name)."""
        if list_widget.getExpressionFieldFlag() or QgsExpression(expression).isField():
            return QgsExpression.quotedColumnRef(expression.replace('"', ''))
        return f"({expression})"

    def _identifier_field_of_layer(self, identifier_field):
        """``identifier_field`` when it is a field of the layer, else None (rows keyed by feature id).

        2026-10-17: a layer without a unique key field is keyed by its QGIS
        feature id, recorded as 'fid' (filtermate_core.domain.stable_key); a Shapefile or a
        web layer has no field of that name.
        """
        if not identifier_field:
            return None
        try:
            if self.layer.fields().indexOf(identifier_field) < 0:
                return None
        except (RuntimeError, AttributeError):
            pass
        return identifier_field

    @staticmethod
    def _row_from_feature(feature, identifier_field, expression, expr, context):
        """Build the ``(display_value, fid)`` row for a feature."""
        fid = feature[identifier_field] if identifier_field else feature.id()
        if expr:
            context.setFeature(feature)
            display_value = str(expr.evaluate(context))
        else:
            # Simple field access
            display_value = str(feature[expression]) if expression else str(fid)
        # UUID FIX v4.0: Ensure fid is converted to string for UUID/text PKs
        # This ensures proper handling when building SQL expressions later
        fid_value = str(fid) if not isinstance(fid, (int, float)) else fid
        return (display_value, fid_value)

    def rowsOf(self, keys, read):
        """``[(what its row would say, identifier)]`` of the features ``keys`` in ``read``, a copy of the layer."""
        listed = self.list_widgets[self.layer.id()]
        return self._fetch_rows_by_identifier(listed.getIdentifierFieldName(), keys, listed.getDisplayExpression(),
                                              self._identifier_is_numeric(), read=read)

    def _fetch_rows_by_identifier(self, identifier_field, values, expression, identifier_numeric=False, chunk_size=500,
                                  read=None):
        """Fetch ``(display_value, fid)`` rows for the given identifiers, in chunks.

        2026-10-17: an identifier that is no field of the layer (the feature-id
        key '$id' / a legacy 'fid') looks the rows up by feature id.
        """
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self.layer):
            self._recover_remote_rows(identifier_field, values, expression, identifier_numeric)
            return []
        rows = []
        values = list(values)
        if not values:
            return rows
        identifier_field = self._identifier_field_of_layer(identifier_field)
        try:
            expr, context = self._make_display_evaluator(expression)
            for feature in self._features_of(read or self._read_layer(), identifier_field, values, lambda part: (
                    self._build_identifier_lookup_request(identifier_field, part, identifier_numeric)), chunk_size):
                try:
                    rows.append(self._row_from_feature(feature, identifier_field, expression, expr, context))
                except Exception as e:
                    logger.debug(f"Error processing looked-up feature: {e}")
        except Exception as lookup_err:
            logger.debug(f"_fetch_rows_by_identifier failed: {lookup_err}")
        return rows

    def _recover_remote_rows(self, identifier, values, expression, numeric):
        """Recover checked rows outside the page without blocking the GUI."""
        from ...adapters.qgis.async_query import SYNTAX, expression_refusal, read_now, read_refusal, submit_query
        from ...adapters.qgis.source_capability_probe import capability_for_layer
        layer = self.layer
        list_widget = self.list_widgets[layer.id()]
        identifier = self._identifier_field_of_layer(identifier)
        revision = getattr(self, '_selection_revision', 0)
        values = list(values)
        needs_geometry = bool(expression) and QgsExpression(expression).needsGeometry()
        attributes = self._row_attributes(expression, identifier)
        fields = layer.fields()
        refusal = expression_refusal(expression, fields) if expression else None
        if refusal == SYNTAX:
            refusal = None  # as the population: NULL display, nothing live reached
        if refusal is None:
            probe = QgsFeatureRequest()
            if attributes is not None:
                probe.setSubsetOfAttributes(attributes, fields)
            refusal = read_refusal(layer, probe)
        capability = capability_for_layer(layer)
        if refusal is not None and capability is not None and capability.is_remote_service:
            return  # The population refused this display with a message.
        immediate = refusal is not None
        expr, context = self._make_display_evaluator(expression, worker=not immediate)
        build = type(self)._build_identifier_lookup_request
        row = type(self)._row_from_feature

        def compute(task):
            rows = []
            for start in range(0, len(values), 500):
                if task.isCanceled():
                    break
                request = build(identifier, values[start:start + 500], numeric)
                if needs_geometry:
                    request.setFlags(QgsFeatureRequest.Flag.NoFlags)
                if attributes is not None:
                    request.setSubsetOfAttributes(attributes, fields)
                for feature in task.features(request):
                    rows.append(row(feature, identifier, expression, expr, context))
            return rows

        def deliver(rows):
            if getattr(self, '_selection_revision', 0) != revision:
                return
            if self.layer is not layer or list_widget.getDisplayExpression() != expression:
                return
            present = {str(list_widget.item(i).data(3)) for i in range(list_widget.count())}
            added = []
            for display, fid in rows:
                if str(fid) not in present:
                    self._add_row_item(list_widget, display, fid, True)
                    added.append((display, fid))
            list_widget.setFeaturesList(list(list_widget.getFeaturesList()) + added)
            list_widget.setTotalFeaturesListCount(list_widget.count())

        if immediate:
            done, rows = read_now(layer, compute)
            if done:
                deliver(rows)
            return
        submit_query(self, '_lookup_query', layer, self.tr("Loading selected values…"), compute, deliver)

    # Text of a row, and of a row whose feature the filter of the layer hides: (light theme, dark theme).
    ROW_COLOURS = {False: ('#000000', '#0000FF'), True: ('#E8E8E8', '#8AB4F8')}
    _dark = None  # the theme read once (a list is filled row by row), forgotten by refresh_row_colours()

    def _dark_rows(self) -> bool:
        """The theme the panel draws its lists in: the stylesheet applied above this widget, else its palette.
        Kept until the next change of theme: reading it walks up the parents and their stylesheets."""
        if self._dark is not None:
            return self._dark
        try:
            from ..styles.mockup_design import stylesheet_is_dark
            dark = stylesheet_is_dark(self)
        except Exception:  # styles not importable (tests without the package)
            dark = None
        if dark is None:  # no stylesheet above yet, or none at all: the palette says it
            try:
                dark = self.palette().color(self.backgroundRole()).lightness() < 128
            except Exception:
                dark = False
        # Kept in every case (a list of thousands of rows would walk up the parents for each of them): every path
        # that applies a stylesheet ends in refresh_row_colours(), which asks again.
        self._dark = bool(dark)
        return self._dark

    @property
    def font_by_state(self):
        """Font and colour of a row by its state. The colours follow the theme of the panel: they were black and
        blue whatever the theme, and a dark list could not be read."""
        dark = self._dark_rows()
        fonts = self._fonts_by_theme.get(dark)
        if fonts is None:
            text, hidden = (QColor(colour) for colour in self.ROW_COLOURS[dark])
            fonts = {
                'unChecked': (QFont("Segoe UI", 8, QFont.Weight.Medium), text),
                'checked': (QFont("Segoe UI", 8, QFont.Weight.Bold), text),
                'unCheckedFiltered': (QFont("Segoe UI", 8, QFont.Weight.Medium), hidden),
                'checkedFiltered': (QFont("Segoe UI", 8, QFont.Weight.Bold), hidden),
            }
            self._fonts_by_theme[dark] = fonts
        return fonts

    @staticmethod
    def _row_state(item) -> str:
        """The key of font_by_state for a row: checked or not, and whether the filter of its layer hides its feature."""
        state = 'checked' if item.checkState() == Qt.CheckState.Checked else 'unChecked'
        return state if item.data(4) == "True" else state + 'Filtered'

    def _style_row(self, item, fonts=None) -> None:
        """The font (bold when checked) and the colour of a row, from its state."""
        font, colour = (fonts or self.font_by_state)[self._row_state(item)]
        item.setData(6, font)
        item.setData(9, QBrush(colour))

    def refresh_row_colours(self) -> int:
        """After a change of theme: the rows already listed take the colours of the new one. The rows coloured again
        (none when the theme is the one they were drawn in: this is called by every path that touches the style)."""
        before, self._dark = self._dark, None
        if self._dark_rows() == before:  # asked again, same theme: the rows already have its colours
            return 0
        fonts, done = self.font_by_state, 0
        for list_widget in list(self.list_widgets.values()):
            try:
                list_widget.put_all()
                for row in range(list_widget.count()):
                    item = list_widget.item(row)
                    item.setData(9, QBrush(fonts[self._row_state(item)][1]))
                    done += 1
            except RuntimeError:  # the list went away with its layer
                continue
        return done

    def _add_row_item(self, list_widget, display_value, fid, checked):
        """Append one checkable row to the list widget. The list makes it: each of those made here is an object that Python
        goes through whenever it looks for what to free (0.1 s a time for 300,000 rows, in QGIS 4.4)."""
        list_widget.addItem("")
        item = list_widget.item(list_widget.count() - 1)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        item.setData(0, display_value)
        item.setData(3, fid)
        item.setData(4, "True")
        state = 'checked' if checked else 'unChecked'
        item.setData(6, self.font_by_state[state][0])
        item.setData(9, QBrush(self.font_by_state[state][1]))
        return item

    def eventFilter(self, obj, event):
        """Handle mouse events for feature selection and context menu."""
        # Use is_layer_valid to check both None and deleted C++ object
        if not is_layer_valid(self.layer):
            return False
        if self.layer.id() not in self.list_widgets:
            return False

        if event.type() == QEvent.Type.MouseButtonPress and obj == self.list_widgets[self.layer.id()].viewport():
            identifier_field_name = self.list_widgets[self.layer.id()].getIdentifierFieldName()

            if event.button() == Qt.MouseButton.LeftButton:
                self._every_row()
                # Qt6 exposes position() as QPointF; Qt5 uses pos() as QPoint.
                click_pos = event.position().toPoint() if hasattr(event, 'position') else event.pos()
                clicked_item = self.list_widgets[self.layer.id()].itemAt(click_pos)
                if clicked_item is not None:
                    id_item = clicked_item.data(3)
                    # PERF 2026-09-12: one indexed lookup for the clicked row instead
                    # of scanning the whole layer (with attributes) on every click.
                    in_layer = self._is_feature_in_layer(identifier_field_name, id_item)
                    if clicked_item.checkState() == Qt.CheckState.Checked:
                        clicked_item.setCheckState(Qt.CheckState.Unchecked)
                        if in_layer:
                            clicked_item.setData(6, self.font_by_state['unChecked'][0])
                            clicked_item.setData(9, QBrush(self.font_by_state['unChecked'][1]))
                            clicked_item.setData(4, "True")
                        else:
                            clicked_item.setData(6, self.font_by_state['unCheckedFiltered'][0])
                            clicked_item.setData(9, QBrush(self.font_by_state['unCheckedFiltered'][1]))
                            clicked_item.setData(4, "False")
                    else:
                        clicked_item.setCheckState(Qt.CheckState.Checked)
                        if in_layer:
                            clicked_item.setData(6, self.font_by_state['checked'][0])
                            clicked_item.setData(9, QBrush(self.font_by_state['checked'][1]))
                            clicked_item.setData(4, "True")
                        else:
                            clicked_item.setData(6, self.font_by_state['checkedFiltered'][0])
                            clicked_item.setData(9, QBrush(self.font_by_state['checkedFiltered'][1]))
                            clicked_item.setData(4, "False")

                    # Emit update signal
                    self._emit_checked_items_update()
                return True

            elif event.button() == Qt.MouseButton.RightButton:
                self.context_menu.exec(QCursor.pos())
                return True
        return False

    @staticmethod
    def _build_identifier_lookup_request(identifier_field_name, values, identifier_numeric=False):
        """Build a request selecting rows whose identifier is in ``values``.

        Without an identifier field the values are treated as feature ids.
        With a numeric identifier, text values are cast back to numbers so the
        expression compiles to ``"id" IN (1, 2)`` rather than ``IN ('1', '2')``
        (which matches nothing once compiled to SQL). The request never
        fetches geometry. Used to check membership of a single clicked row and
        to recover checked rows beyond the fetch limit.
        """
        request = QgsFeatureRequest()
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
        values = list(values)
        if identifier_field_name:
            if identifier_numeric:
                values = [QgsCheckableComboBoxFeaturesListPickerWidget._to_number(v) for v in values]
            quoted_values = ", ".join(QgsExpression.quotedValue(v) for v in values)
            request.setFilterExpression(
                f"{QgsExpression.quotedColumnRef(identifier_field_name)} IN ({quoted_values})"
            )
        else:
            fids = []
            for v in values:
                try:
                    fids.append(int(v))
                except (TypeError, ValueError):
                    continue
            request.setFilterFids(fids)
        return request

    @staticmethod
    def _to_number(value):
        """Cast a text identifier back to int/float when possible."""
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        try:
            return int(value)
        except (TypeError, ValueError):
            try:
                return float(value)
            except (TypeError, ValueError):
                return value

    def _identifier_is_numeric(self):
        try:
            return bool(self.list_widgets[self.layer.id()].identifier_field_type_numeric)
        except Exception:
            return False

    def _is_feature_in_layer(self, identifier_field_name, id_value):
        """Return True when the row identified by ``id_value`` exists in the
        layer's current subset.

        Returns True when the answer cannot be established (request could not be
        built, expression does not parse) so the click keeps its previous,
        non-filtered styling. A provider that silently rejects the request still
        yields False: that matches what the former full scan returned on error.
        """
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        if not counts_cheaply(self.layer):
            # Read through the current filter in the population task, all but the ticked rows it hides
            list_widget = self.list_widgets[self.layer.id()]
            return not any(item.data(3) == id_value and item.data(4) == "False" for item in
                           (list_widget.item(index) for index in range(list_widget.count())))
        try:
            identifier = self._identifier_field_of_layer(identifier_field_name)
            if identifier:
                request = self._build_identifier_lookup_request(identifier, [id_value], self._identifier_is_numeric())
            else:
                # Without a key the row is its feature id: asked by id, OGR answers a feature its filter hides too
                from ...adapters.qgis.whole_layer import among
                request = among([int(id_value)])
            request.setLimit(1)
            try:
                filter_expression = request.filterExpression()
                if filter_expression is not None and filter_expression.hasParserError():
                    return True
            except Exception:  # nosec B110 - parser check is best effort
                pass
            for _ in safe_iterate_features(self.layer, request):
                return True
            return False
        except Exception as lookup_err:
            logger.debug(f"_is_feature_in_layer: lookup failed, assuming present: {lookup_err}")
            return True

    def setDockwidgetRef(self, dockwidget):
        """Set reference to parent dockwidget for sync protection checks."""
        self._dockwidget_ref = dockwidget

    def _emit_checked_items_update(self, force_emit=False):
        """Emit update signal with current checked items.

        Args:
            force_emit: If True, bypass sync protection (for explicit user actions like deselect_all)
        """
        self._selection_revision = getattr(self, '_selection_revision', 0) + 1
        self._pending_select_all = None
        checked = self.checkedItems()
        self._desired_checked_ids = [row[1] for row in checked]
        self.list_widgets[self.layer.id()].given_back.clear()  # another choice
        # 2026-12-26: read by the list of one feature, linked to this one, and by « Several » as it opens. A click did
        # not write it: rows unticked one by one stayed the choice there. In the order announced below, that a web
        # service is not asked for the same rows twice.
        self.list_widgets[self.layer.id()].setSelectedFeaturesList([[str(fid), fid, True]
                                                                    for fid in self._desired_checked_ids])
        import time

        # FIX 2026-01-18 v16: Debounce protection for rapid changes (except for forced emits)
        current_time = time.time() * 1000  # ms
        if not force_emit and (current_time - self._last_emit_time) < self._emit_debounce_ms:
            logger.debug(f"🔔 _emit_checked_items_update: DEBOUNCED (delta={(current_time - self._last_emit_time):.0f}ms < {self._emit_debounce_ms}ms)")
            return
        self._last_emit_time = current_time

        # FIX 2026-01-18 v14: Check if we should skip emission during sync protection
        # FIX 2026-01-18 v15: Unless force_emit is True (explicit user action)
        if self._dockwidget_ref and not force_emit:
            # Check if syncing from QGIS
            if getattr(self._dockwidget_ref, '_syncing_from_qgis', False):
                logger.info("🔔 _emit_checked_items_update: SKIPPED (syncing from QGIS)")
                return

            # Check sync protection timestamp
            protection_until = getattr(self._dockwidget_ref, '_sync_protection_until', 0)
            if protection_until > time.time():
                if not checked:
                    logger.info(f"🔔 _emit_checked_items_update: SKIPPED empty during protection (until {protection_until:.2f})")
                    return

        logger.info(f"🔔 _emit_checked_items_update: {len(checked)} items (force_emit={force_emit})")

        self._name_checked(checked)
        self.updatingCheckedItemList.emit(checked, True)

    def _name_checked(self, checked):
        """The text under the list names the first rows ticked."""
        if checked:
            display_text = ", ".join([str(item[0]) for item in checked[:5]])
            if len(checked) > 5:
                display_text += f"... (+{len(checked) - 5})"
            self.items_le.setText(display_text)
        else:
            self.items_le.clear()

    def connect_filter_lineEdit(self):
        """Connect filter line edit to appropriate signal."""
        if is_layer_valid(self.layer) and self.layer.id() in self.list_widgets:
            if self.list_widgets[self.layer.id()].getTotalFeaturesListCount() == self.list_widgets[self.layer.id()].count():
                try:
                    self.filter_le.editingFinished.disconnect()
                except TypeError:
                    pass
                # PERF 2026-09-12: the list is rebuilt more often now (server-side
                # search); never stack a second textChanged connection.
                try:
                    self.filter_le.textChanged.disconnect(self._on_filter_text_changed)
                except (TypeError, RuntimeError):
                    pass
                self.filter_le.textChanged.connect(self._on_filter_text_changed)
            else:
                try:
                    self.filter_le.textChanged.disconnect()
                except TypeError:
                    pass
                self.filter_le.editingFinished.connect(self.filter_items)

    def _on_filter_text_changed(self, text):
        """Handle filter text changes with debouncing."""
        self._pending_filter_text = text
        self._filter_debounce_timer.start()

    def _execute_filter(self):
        """Execute the filter after debounce delay."""
        if hasattr(self, '_pending_filter_text'):
            self.filter_items(self._pending_filter_text)

    def manage_list_widgets(self, layer_props):
        """Manage visibility and creation of list widgets.

        FIX 2026-01-19: Enhanced visibility management to prevent list disappearing bug.
        The issue was that setVisible(True) alone doesn't always properly show widgets
        in QVBoxLayout. We now call show() explicitly and force layout updates.
        """
        # Hide all list widgets first
        for key in self.list_widgets.keys():
            self.list_widgets[key].setVisible(False)
            self.list_widgets[key].hide()  # FIX: Also call hide() for consistency

        if not is_layer_valid(self.layer):
            return

        if self.layer.id() in self.list_widgets:
            list_widget = self.list_widgets[self.layer.id()]
            # FIX 2026-01-19: Proper widget showing sequence
            list_widget.setVisible(True)
            list_widget.show()  # Explicit show() is more reliable than setVisible alone

            # FIX 2026-01-19: Force layout update to ensure widget is properly displayed
            if self.layout:
                self.layout.invalidate()
                self.layout.activate()

            # Force repaint to ensure visual update
            list_widget.viewport().update()
            list_widget.update()

            # FIX 2026-02-12: Propagate geometry change to parent layouts
            self.updateGeometry()

            logger.debug(f"manage_list_widgets: Showed list widget for layer {self.layer.id()}, visible={list_widget.isVisible()}, count={list_widget.count()}")
        else:
            self.add_list_widget(layer_props)

    def remove_list_widget(self, layer_id):
        """Remove list widget for a layer."""
        if layer_id in self.list_widgets:
            for task in self.tasks:
                try:
                    del self.tasks[task][layer_id]
                except KeyError:
                    pass
            try:
                widget = self.list_widgets[layer_id]
                # Remove from layout, hide and schedule for deletion
                self.layout.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
                del self.list_widgets[layer_id]
            except (KeyError, RuntimeError):
                pass

    def reset(self):
        """Reset the widget to initial state."""
        self._filter_debounce_timer.stop()
        self._drop_awaited()
        self.layer = None
        self.tasks = {
            'buildFeaturesList': {},
            'updateFeaturesList': {},
            'loadFeaturesList': {},
            'selectAllFeatures': {},
            'deselectAllFeatures': {},
            'filterFeatures': {},
            'updateFeatures': {}
        }

        # Properly remove and delete all list widgets
        for layer_id, widget in list(self.list_widgets.items()):
            try:
                self.layout.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
            except RuntimeError:
                pass

        # Clear the dictionary after all widgets are removed
        self.list_widgets = {}

        # Also clear items_le to reflect empty state
        self.items_le.clear()

    def add_list_widget(self, layer_props):
        """Add a new list widget for the current layer."""
        if "infos" not in layer_props:
            logger.warning("layer_props missing 'infos' dictionary")
            return

        infos = layer_props["infos"]
        pk_name = infos.get("primary_key_name")
        pk_is_numeric = infos.get("primary_key_is_numeric", True)

        from ...adapters.qgis.source_capability_probe import counts_cheaply, stable_key_for_layer
        if not counts_cheaply(self.layer):
            key = stable_key_for_layer(self.layer, scan=False)
            # $id is only an internal row handle when the service has no stable field;
            # the source-filter path still refuses an unproven server key list.
            pk_name = key.name if key.is_field else '$id'
            pk_is_numeric = self.layer.fields().field(key.name).isNumeric() if key.is_field else True

        if pk_name is None:
            logger.warning("primary_key_name is None, attempting fallback")

            if is_layer_valid(self.layer):
                fields = self.layer.fields()
                fallback_names = ['fid', 'id', 'ID', 'FID', 'ogc_fid', 'gid']
                for fallback_name in fallback_names:
                    if fields.indexFromName(fallback_name) >= 0:
                        pk_name = fallback_name
                        field = fields.field(fallback_name)
                        pk_is_numeric = field.isNumeric() if field else True
                        logger.info(f"Using fallback identifier field: {pk_name}")
                        break

                if pk_name is None and fields.count() > 0:
                    pk_name = fields.field(0).name()
                    pk_is_numeric = fields.field(0).isNumeric()
                    logger.info(f"Using first field as fallback: {pk_name}")

        if pk_name is None:
            logger.error("Could not determine identifier field")
            return

        self.list_widgets[self.layer.id()] = ListWidgetWrapper(pk_name, pk_is_numeric, self)
        self.list_widgets[self.layer.id()].followed.connect(self.populationFinished)
        self.list_widgets[self.layer.id()].viewport().installEventFilter(self)
        self.layout.addWidget(self.list_widgets[self.layer.id()])
        # FIX 2026-01-18: Ensure list widget is visible after adding to layout
        self.list_widgets[self.layer.id()].setVisible(True)
        self.list_widgets[self.layer.id()].show()

        # FIX 2026-02-12: Propagate geometry change to parent layouts so scroll area
        # and parent groupbox allocate space for the newly added list widget
        self.updateGeometry()

    def select_all(self, x):
        """Select all items based on action type."""
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return

        list_widget = self._every_row()
        # PERF 2026-09-12: the list normally holds only the first
        # feature_picker_limit rows. "Select All" means all of them, so load
        # the full list on this explicit action only (the former default cost
        # of every layer change).
        if list_widget.isTruncated() or list_widget.getSearchText():
            logger.info("select_all: loading the full feature list before selecting")
            from ...adapters.qgis.source_capability_probe import counts_cheaply
            if not counts_cheaply(self.layer):
                self._pending_select_all = x
                self._populate_features_async(list_widget.getDisplayExpression(), preserve_checked=True, force_full=True)
                return
            self._populate_features_sync(list_widget.getDisplayExpression(), preserve_checked=True, force_full=True)
            list_widget = self.list_widgets[self.layer.id()]
        fonts = None  # read when a first row changes
        for i in range(list_widget.count()):
            item = list_widget.item(i)
            if item:
                if (x == 'Select All' and not item.data(self.KEPT)) \
                        or (x == 'Select All (subset)' and item.data(4) == "True") \
                        or (x == 'Select All (non subset)' and item.data(4) == "False"):
                    item.setCheckState(Qt.CheckState.Checked)
                    fonts = fonts or self.font_by_state
                    self._style_row(item, fonts)  # bold, as a row ticked by hand

        self._emit_checked_items_update()

    def deselect_all(self, x):
        """Deselect all items based on action type."""
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return

        self._pending_select_all = None
        if x == 'De-select All':
            self._drop_awaited()
        list_widget = self.list_widgets[self.layer.id()]
        every = x == 'De-select All' and list_widget.takes_time()
        if every:
            self._tick_many(list_widget, frozenset())
        else:
            self._every_row()
        slot = getattr(self, '_lookup_query', None)
        if slot is not None:
            slot.cancel()
        fonts = None  # read when a first row changes
        for i in range(0 if every else list_widget.count()):
            item = list_widget.item(i)
            if item:
                if x == 'De-select All' \
                        or (x == 'De-select All (subset)' and item.data(4) == "True") \
                        or (x == 'De-select All (non subset)' and item.data(4) == "False"):
                    item.setCheckState(Qt.CheckState.Unchecked)
                    fonts = fonts or self.font_by_state
                    self._style_row(item, fonts)  # no longer bold

        # FIX 2026-01-18 v15: Force emit to bypass sync protection (explicit user action)
        self._emit_checked_items_update(force_emit=True)

    def uncheck_feature(self, fid) -> bool:
        """The row of ``fid`` unchecked, as when the user clicks it: from the label of the feature in the band of the
        duo, its cross (ui/widgets/selection_strip.py). False when no checked row has it."""
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return False
        list_widget = self._every_row()
        for i in range(list_widget.count()):
            item = list_widget.item(i)
            if item is None or item.data(3) != fid or item.checkState() != Qt.CheckState.Checked:
                continue
            in_layer = self._is_feature_in_layer(list_widget.getIdentifierFieldName(), fid)
            state = 'unChecked' if in_layer else 'unCheckedFiltered'
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(6, self.font_by_state[state][0])
            item.setData(9, QBrush(self.font_by_state[state][1]))
            item.setData(4, "True" if in_layer else "False")
            self._emit_checked_items_update(force_emit=True)  # an explicit gesture of the user, as deselect_all
            return True
        return False

    def filter_items(self, filter_txt=None):
        """Filter items based on text."""
        if filter_txt is None:
            self.filter_txt = self.filter_le.text()
        else:
            self.filter_txt = filter_txt

        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return

        list_widget = self.list_widgets[self.layer.id()]

        # PERF 2026-09-12: when the list is truncated, the text filter searches
        # the whole layer server-side (rows beyond the limit would otherwise be
        # unreachable); clearing the text goes back to the first N rows.
        wanted_search = self.filter_txt.strip() if (list_widget.isTruncated() or list_widget.getSearchText()
                                                    or getattr(self, '_requested_search', '')) else ''
        completed_or_pending = getattr(self, '_requested_search', list_widget.getSearchText())
        if wanted_search != completed_or_pending:
            self._populate_features_sync(
                list_widget.getDisplayExpression(), preserve_checked=True,
                search_text=wanted_search or None)
            list_widget = self.list_widgets[self.layer.id()]

        list_widget.setFilterText(self.filter_txt)

        self._hide_by_text(list_widget, self.filter_txt)

        # FIX 2026-01-19 v4: Force visual refresh after filtering
        list_widget.viewport().update()
        list_widget.update()

        self.filteringCheckedItemList.emit()

    def _tick_many(self, list_widget, wanted, added=()):
        """The rows of ``wanted`` ticked and no other, then ``added``, new ones that are ticked too: a part at a time
        (``ListWidgetWrapper.follow``)."""
        ticked = [(display, fid, True) for display, fid in list_widget.getFeaturesList() if fid in wanted]
        ticked += [(display, fid, True) for display, fid in added]
        list_widget.follow(ticked, self._put_ticks(list_widget, wanted, added))

    def _put_ticks(self, list_widget, wanted, added):
        """The steps of ``_tick_many``, a row for each."""
        fonts, ticked, there = self.font_by_state, [], list_widget.getFeaturesList()
        for index in range(list_widget.count()):
            item = list_widget.item(index)
            on = item.data(3) in wanted
            if on != (item.checkState() == Qt.CheckState.Checked):
                item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
                self._style_row(item, fonts)
            if on:
                ticked.append((item.data(0), item.data(3), item.data(4) == "True"))
            yield
        for display, fid in added:
            self._add_row_item(list_widget, display, fid, True)
            there.append((display, fid))
            list_widget.setTotalFeaturesListCount(list_widget.count())
            ticked.append((display, fid, True))
            yield
        return ticked

    def setCheckedFeatureIds(self, feature_ids, emit_signal=True, rows=None):
        """
        Set checked items by feature IDs.

        This method synchronizes the widget's checked items with the given feature IDs,
        updating the visual checkbox state and optionally emitting the update signal.

        Args:
            feature_ids: List of feature IDs to check. Can be integers or strings.
            emit_signal: If True (default), emit updatingCheckedItemList signal.
                        Set to False when syncing from QGIS to prevent feedback loops.
            rows: ``(what it says, identifier)`` of each of them that is to be ticked, when they were read already, as those
                of the list are. The others are chosen all the same: the filter of the layer hides them.

        Returns:
            int: Number of items that were successfully checked
        """
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            logger.warning("setCheckedFeatureIds: No layer or list_widget available")
            return 0
        self._drop_awaited()

        if not feature_ids:
            # Clear all selections - but don't emit signal if emit_signal=False
            if emit_signal:
                self.deselect_all('De-select All')
            else:
                # Silent deselect - also clear items_le since we're not calling _emit_checked_items_update
                list_widget = self.list_widgets[self.layer.id()]
                if list_widget.takes_time():
                    self._tick_many(list_widget, frozenset())
                else:
                    for i in range(list_widget.count()):
                        item = list_widget.item(i)
                        if item:
                            item.setCheckState(Qt.CheckState.Unchecked)
                list_widget.setSelectedFeaturesList([])
                self.items_le.clear()
                self._selection_revision, self._desired_checked_ids = getattr(self, '_selection_revision', 0) + 1, []
            return 0

        list_widget = self.list_widgets[self.layer.id()]

        self._selection_revision = getattr(self, '_selection_revision', 0) + 1
        self._pending_select_all = None
        self._desired_checked_ids = list(feature_ids)
        # Normalize feature IDs for comparison (handle both int and str types)
        normalized_fids = set(feature_ids) if rows is None else {row[1] for row in rows}
        if rows is None:
            # Also add string version for text-based PKs
            normalized_fids.update([str(fid) for fid in feature_ids if not isinstance(fid, str)])

        # Rows read under another filter than those of the list may not be there, however few it holds
        cut = list_widget.isTruncated() or list_widget.getSearchText() or rows is not None
        many = list_widget.takes_time(len(feature_ids) if cut else 0)
        if many:
            added = []
            if rows is not None:
                there = {fid for _display, fid in list_widget.getFeaturesList()}
                added = [row for row in rows if row[1] not in there]
            elif cut:
                there = {str(fid) for _display, fid in list_widget.getFeaturesList()}
                added = self._fetch_rows_by_identifier(
                    list_widget.getIdentifierFieldName(), [fid for fid in feature_ids if str(fid) not in there],
                    list_widget.getDisplayExpression(), self._identifier_is_numeric())
            self._tick_many(list_widget, normalized_fids, added)
            checked_count = len(list_widget.ticked())
        else:
            checked_count = list_widget.setCheckedByFeatureIds(normalized_fids, self)
        # 2026-11-22: one entry per feature asked, not per form matched (1 and '1'): the normalized ids
        # listed 10 selected features for 5, and the expression of the linked picker read each twice.
        # Tuples when they are many (``ListWidgetWrapper.ticked``).
        list_widget.setSelectedFeaturesList([(str(fid), fid, True) for fid in feature_ids] if many
                                            else [[str(fid), fid, True] for fid in feature_ids])

        # PERF 2026-09-12: ids not present in a truncated/searched list (canvas
        # selection of a feature beyond the first N) are fetched by identifier
        # and appended as checked rows.
        if not many and checked_count < len(feature_ids) and cut:
            present = set()
            for i in range(list_widget.count()):
                item = list_widget.item(i)
                if item:
                    present.add(item.data(3))
            present.update(str(v) for v in list(present))
            missing = [fid for fid in feature_ids if fid not in present and str(fid) not in present]
            if missing:
                rows = self._fetch_rows_by_identifier(
                    list_widget.getIdentifierFieldName(), missing,
                    list_widget.getDisplayExpression(), self._identifier_is_numeric())
                for display_value, fid in rows:
                    self._add_row_item(list_widget, display_value, fid, True)
                    checked_count += 1
                if rows:
                    list_widget.setFeaturesList(list(list_widget.getFeaturesList()) + rows)
                    list_widget.setTotalFeaturesListCount(list_widget.count())
                    logger.debug(f"setCheckedFeatureIds: appended {len(rows)} rows beyond the loaded list")

        logger.debug(f"setCheckedFeatureIds: Checked {checked_count}/{len(feature_ids)} items (emit_signal={emit_signal})")

        # Emit update signal only if requested (not during QGIS sync)
        # _emit_checked_items_update handles items_le update
        if emit_signal:
            self._emit_checked_items_update()
        else:
            # If not emitting, still need to update items_le manually
            self._name_checked(self.tickedRows())
            logger.debug("setCheckedFeatureIds: Signal emission suppressed (syncing from QGIS)")

        return checked_count

    def getCheckedFeatureIds(self):
        """
        Get list of currently checked feature IDs.

        Returns:
            list: List of feature IDs (from item.data(3)) for checked items
        """
        if not is_layer_valid(self.layer) or self.layer.id() not in self.list_widgets:
            return []
        self.bringRows()

        return [row[1] for row in self.list_widgets[self.layer.id()].ticked()]


__all__ = [
    'ItemDelegate',
    'ListWidgetWrapper',
    'QgsCheckableComboBoxLayer',
    'QgsCheckableComboBoxFeaturesListPickerWidget',
]
