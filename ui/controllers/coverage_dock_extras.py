# -*- coding: utf-8 -*-
"""
Dock additions of the raster / point cloud mode (FilterMate 5 mockup).

* A layer card at the top of the coverage panels: name, then
  ``1 band · Float32 · 1 m · NoData -99999`` or ``38.4 M points · Z 141.8 → 318.7``.
* Tools of the layer kind in the EXPLORING tool rail, between the vector
  buttons and the reset button. Raster: pipette, object detector, zone statistics.
  Point cloud: elevation profile, 3D map view. The tracking and
  linking buttons only make sense for vector layers: they are hidden meanwhile.
* The layer card shows vector layers too (geometry type, feature count).
* The selection strip between EXPLORING and FILTERING, for the three kinds:
  what the EXPLORING selection hands over as source geometry (features,
  range of pixels, kept points), see :mod:`ui.widgets.selection_strip`.

Kept apart from :class:`CoverageModeController`, which calls :meth:`show_for`,
:meth:`show_vector`, :meth:`leave` and :meth:`teardown`. The text builders are
pure functions, testable without Qt.
"""
import logging
import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

try:
    from qgis.PyQt.QtCore import QObject, QTimer
except ImportError:  # pragma: no cover - unit tests without Qt
    QObject = object
    QTimer = None

logger = logging.getLogger(__name__)

STRIP_DELAY_MS = 80  # bursts of selection signals refresh the strip once
STRIP_HOST_NAME = 'widget_selection_strip_host'
# Bottom of frame_exploring, under the scrolled groups: the strip takes its height from EXPLORING
# (which scrolls), FILTERING keeps all of its own (its two columns are aligned row by row).
STRIP_LAYOUT = 'verticalLayout_main_content'
ZONE_SAMPLE_SIZE = 250000
TOOL_RAIL_ANCHOR = 'pushButton_checkable_exploring_linking_widgets'
VECTOR_ONLY_BUTTONS = ('pushButton_checkable_exploring_tracking', 'pushButton_checkable_exploring_linking_widgets')
# 2026-10-18: no pixel picker on a raster (the pipette reads the bands); Identify stays for a point cloud (class pipette).
RASTER_HIDDEN_BUTTONS = ('pushButton_exploring_identify',)
LAYER_CARD_NAME = 'label_exploring_coverage_layer'
# Stroke icons of the mockup (24 x 24 view box).
ICON_ZONE = '<rect x="3" y="4" width="18" height="14" stroke-dasharray="2.5 2"/><path d="M8 15v-3M12 15V8M16 15v-5"/>'
ICON_PROFILE = '<path d="M2 18l5-7 4 4 4-8 7 11M2 21h20"/>'
ICON_PIPETTE = '<path d="M20.5 3.5a2.1 2.1 0 0 0-3 0L14 7l-1.5-1.5-1.5 1.5 1.5 1.5L4 16v4h4l7.5-7.5L17 14l1.5-1.5L17 11l3.5-3.5a2.1 2.1 0 0 0 0-3z"/>'
# Object detector: a blob outlined by a dashed line around a click cross.
ICON_DETECTOR = ('<path d="M7 5c3-2.5 8-2 10.5 1 2 2.5 1.5 6.5-.5 9S11 20 8 18.5 3 13.5 3.5 10 5.5 6.3 7 5z" stroke-dasharray="2.5 2"/>'
                 '<path d="M11 9v6M8 12h6"/>')
ICON_3D = '<path d="M12 2l9 5v10l-9 5-9-5V7z"/><path d="M12 12l9-5M12 12L3 7M12 12v10"/>'
# Value pipette of a point cloud: the pipette with a small scale beside it.
ICON_VALUE_PIPETTE = ('<path d="M20.5 3.5a2.1 2.1 0 0 0-3 0L14 7l-1.5-1.5-1.5 1.5 1.5 1.5L4 16v4h4l7.5-7.5L17 14l1.5-1.5L17 11l3.5-3.5a2.1 2.1 0 0 0 0-3z"/>'
                      '<path d="M3 3v8M3 3h2M3 5.5h2M3 8h2M3 10.5h2"/>')
# Similar objects: two blobs alike.
ICON_SIMILAR = ('<path d="M4 9c0-2.5 2-4 4.5-4S13 6.5 13 9s-2 4.5-4.5 4.5S4 11.5 4 9z"/>'
                '<path d="M11 16c0-2 1.7-3.5 3.8-3.5S19 14 19 16s-1.8 3.5-4.2 3.5S11 18 11 16z"/>')
# Zone of a point cloud, also the style link of a raster: a dashed rectangle drawn on the map.
ICON_PC_ZONE = '<rect x="3" y="5" width="18" height="14" rx="1" stroke-dasharray="2.5 2"/><path d="M8 19V5"/><path d="M3 10h18"/>'
# More tools: three dots.
ICON_MORE = '<circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/>'
# 2026-11-22: the local copy of a web service layer (a tray the stream goes down into).
ICON_STREAM_COPY = '<path d="M12 3v11M7.5 9.5L12 14l4.5-4.5"/><path d="M4 15v4.5h16V15"/>'
STREAM_COPY_BUTTON = 'pushButton_exploring_stream_copy'

# QGIS main window actions run by the point cloud tools, first name found wins
# (the 3D action is ``mActionNew3DMapCanvas`` in QGIS 4.2, ``mActionNew3DMapView`` in older builds).
ACTION_ELEVATION_PROFILE = ('mActionElevationProfile',)
# The QGIS selection tools and actions of the vector "more" menu (2026-10-18): the native tools, not a
# FilterMate copy; the "Select" mode is put on first so the map selection reaches the panel (R2).
ACTION_SELECT_RECTANGLE = ('mActionSelectFeatures', 'mActionSelectRectangle')
VECTOR_SELECT_TOOLS = (('rectangle', ACTION_SELECT_RECTANGLE),
                       ('polygon', ('mActionSelectPolygon',)), ('freehand', ('mActionSelectFreehand',)),
                       ('radius', ('mActionSelectRadius',)))
VECTOR_MAP_ACTIONS = dict(VECTOR_SELECT_TOOLS)
ACTION_SELECT_BY_EXPRESSION = ('mActionSelectByExpression',)
ACTION_INVERT_SELECTION = ('mActionInvertSelection',)
ACTION_DESELECT_ALL = ('mActionDeselectAll',)
ACTION_OPEN_TABLE_SELECTED = ('mActionOpenTableSelected',)
VECTOR_SHORTCUT_ACTIONS = tuple((key, names, True, True) for key, names in VECTOR_SELECT_TOOLS) + (
    ('select_expression', ACTION_SELECT_BY_EXPRESSION, True, False),
    ('invert_selection', ACTION_INVERT_SELECTION, False, False),
    ('clear_selection', ACTION_DESELECT_ALL, False, False),
    ('selection_table', ACTION_OPEN_TABLE_SELECTED, False, False),
)
VECTOR_LINK_BUTTON = 'pushButton_checkable_exploring_linking_widgets'
VECTOR_SELECT_BUTTON = 'pushButton_checkable_exploring_selecting'
# The raster and point cloud share a map tool for drawing selection shapes.
ZONE_BUTTONS = ('pushButton_checkable_exploring_raster_zone', 'pushButton_checkable_exploring_point_cloud_zone')
# Rubber band colour of the shape, by layer kind (mockup kind colours).
ZONE_COLORS = {'raster': '#f0b35a', 'point_cloud': '#4fd1b0'}
# The object detector of a point cloud (CLASSES, 2026-10-18): the object under a click, or the similar ones.
PC_OBJECT_BUTTON = 'pushButton_checkable_exploring_point_cloud_object'
ACTION_NEW_3D_VIEW = ('mActionNew3DMapCanvas', 'mActionNew3DMapView')
# Vector providers whose feature count is a database query: the card leaves it out (it is
# read on the main thread at every layer change). Web services and remote files are left
# out too, by filtermate_core.domain.source_capability (compared case-insensitively: QGIS names its web
# providers 'WFS' and 'OAPIF').
UNCOUNTED_PROVIDERS = ('postgres', 'oracle', 'mssql', 'hana', 'virtual')


def _identity(text: str) -> str:
    return text


def delete_when_closed(menu: Any) -> None:
    """Delete ``menu`` once it has closed: it is a child of its button, and one made per click would pile up on it.
    Deleted one turn of the event loop after ``aboutToHide`` (never in it): the action chosen is emitted after the menu
    hides, and a native menu may deliver it later still."""
    def delete() -> None:
        try:
            menu.deleteLater()
        except RuntimeError:  # already deleted with its parent
            pass
    menu.aboutToHide.connect(lambda: QTimer.singleShot(0, delete))


# ---------------------------------------------------------------------------
# Pure helpers (no Qt)
# ---------------------------------------------------------------------------

def format_number(value: float, max_decimals: int = 2) -> str:
    """``1.0`` -> ``"1"``, ``0.5`` -> ``"0.5"``, ``141.84`` -> ``"141.84"``; ``""`` when not finite."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(number):
        return ""
    if abs(number) >= 1e7:
        return f"{number:.6g}"  # Float32 NoData (-3.4e38) must not print 39 digits
    text = f"{number:.{max(0, int(max_decimals))}f}"
    if '.' in text:
        text = text.rstrip('0').rstrip('.')
    return "0" if text in ("-0", "") else text


def pixel_size_text(size_x: float, size_y: float, unit: str = "") -> str:
    """``"1 m"``, ``"0.5 × 0.25 m"``; ``""`` when unknown.

    Sizes below 0.01 (geographic CRS) keep 6 decimals.
    """
    sizes = []
    for size in (size_x, size_y):
        try:
            size = abs(float(size))
        except (TypeError, ValueError):
            return ""
        if not math.isfinite(size) or size <= 0:
            return ""
        sizes.append(size)
    decimals = 6 if min(sizes) < 0.01 else 3
    first, second = (format_number(size, decimals) for size in sizes)
    text = first if first == second else f"{first} × {second}"
    return f"{text} {unit}".strip()


def raster_card_text(bands: Sequence[Tuple[str, Optional[float]]], size_x: float, size_y: float,
                     unit: str = "", translate: Callable[[str], str] = _identity) -> str:
    """Second line of the raster card: ``"1 band · Float32 · 1 m · NoData -99999"``.

    Args:
        bands: ``(data_type, nodata)`` per band, in band order.
        size_x: Pixel width in layer units.
        size_y: Pixel height in layer units.
        unit: Abbreviated layer unit (``"m"``, ``"°"``), may be empty.
        translate: Translation function of the caller (named so pylupdate skips these calls).
    """
    count = len(bands)
    parts = [translate("1 band") if count == 1 else translate("{0} bands").format(count)]
    types = []
    for data_type, _nodata in bands:
        if data_type and data_type not in types:
            types.append(data_type)
    if types:
        parts.append(types[0] if len(types) == 1 else " / ".join(types))
    size = pixel_size_text(size_x, size_y, unit)
    if size:
        parts.append(size)
    nodata = format_number(bands[0][1], 3) if bands and bands[0][1] is not None else ""
    if nodata:
        parts.append(f"NoData {nodata}")
    return " · ".join(parts)


def point_cloud_card_text(point_count: Optional[int], z_range: Optional[Tuple[float, float]],
                          translate: Callable[[str], str] = _identity) -> str:
    """Second line of the point cloud card: ``"38.4 M points · Z 141.8 → 318.7"``; ``""`` when nothing is known."""
    from ..widgets.coverage_panels.point_cloud_exploring_panel import format_count
    parts = []
    counted = format_count(point_count) if point_count is not None and point_count >= 0 else ""
    if counted:
        parts.append(translate("{0} points").format(counted))
    if z_range is not None and z_range[0] is not None and z_range[1] is not None:
        parts.append(f"Z {format_number(z_range[0], 2)} → {format_number(z_range[1], 2)}")
    return " · ".join(parts)


def vector_card_text(geometry_label: str, feature_count: Optional[int],
                     translate: Callable[[str], str] = _identity) -> str:
    """Second line of the vector card: ``"Line · 12 438 features"``; ``""`` when nothing is known."""
    parts = [geometry_label] if geometry_label else []
    if feature_count is not None and feature_count >= 0:
        parts.append(translate("{0} features").format(f"{int(feature_count):,}".replace(",", "\u202f")))
    return " · ".join(parts)


def feature_count_is_cheap(provider: str, subset: str, source: str = '') -> bool:
    """Whether the card may count the features: a local source without a filter.

    A filtered GeoPackage / Spatialite layer counts through its subset
    (``EXISTS``, ``ST_DWithin``...), a database or web layer runs a query.
    """
    if (subset or '').strip() or (provider or '').lower() in UNCOUNTED_PROVIDERS:
        return False
    try:
        from ...filtermate_core.domain.source_capability import classify
    except ImportError:
        from filtermate_core.domain.source_capability import classify
    return classify(provider, source).counts_cheaply


def card_html(name: str, kind_label: str, meta: str, color: str, square: bool) -> str:
    """Rich text of the layer card: a kind bullet, the bold name, then ``kind · meta`` (mockup)."""
    from html import escape
    bullet = "■" if square else "●"
    second = " · ".join(part for part in (kind_label, meta) if part)
    head = f'<span style="color:{color}">{bullet}</span>&nbsp;<b>{escape(name)}</b>'
    return f"{head}<br>{escape(second)}" if second else head


# Buttons offered by workstation settings; the project editor can also pin shortcuts from More.
# Zoom and sync/preview are shared, followed by picking and object detection, then the type-specific tool.
# Raster picking samples values on click. Zone statistics, cloud elevation profiles, 3D and reset are
# accessible from More. The point cloud Identify button is the class pipette.
RAIL_TOOLS = {
    # 2026-10-18: the vector rail gets a "more" menu (the QGIS selection tools and actions).
    'vector': ('pushButton_exploring_vector_more',),
    'raster': ('pushButton_checkable_exploring_raster_pipette', 'pushButton_checkable_exploring_raster_detector',
               'pushButton_checkable_exploring_raster_similar', 'pushButton_checkable_exploring_raster_link',
               'pushButton_exploring_raster_more'),
    # 2026-10-18: Identify is the class pipette and the object detector the other tool of CLASSES; the value
    # pipette and the zone are the tools of ATTRIBUTES; the elevation profile and the 3D view are in the "more"
    # menu. Eight buttons, like the raster and vector rails.
    'point_cloud': (PC_OBJECT_BUTTON, 'pushButton_checkable_exploring_point_cloud_value_pipette',
                    'pushButton_checkable_exploring_point_cloud_zone', 'pushButton_exploring_point_cloud_more'),
}
_RAIL_TOOL_NAMES = frozenset(name for names in RAIL_TOOLS.values() for name in names)


def tools_for(kind_value: str) -> List[str]:
    """Object names of the extra tool buttons shown for a layer kind value."""
    return list(RAIL_TOOLS.get(kind_value, ()))


def zone_pixel_estimate(width: float, height: float, size_x: float, size_y: float) -> Optional[int]:
    """Pixels covered by a rectangle, None when the pixel size is unknown."""
    try:
        if size_x <= 0 or size_y <= 0:
            return None
        return int(round(abs(width) / size_x)) * int(round(abs(height) / size_y))
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _svg_document(body: str, color: str) -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')


# ---------------------------------------------------------------------------
# Dock additions
# ---------------------------------------------------------------------------

class CoverageDockExtras(QObject):
    """Layer card, kind tools and source geometry line of the coverage mode."""

    def __init__(self, controller: Any) -> None:
        super().__init__(controller if isinstance(controller, QObject) else None)
        self._controller = controller
        self._card = None
        self._tools: Dict[str, Any] = {}
        self._stream_copy_state = ''
        self._hidden_vector_buttons: Dict[str, bool] = {}
        self._pc_zone_tool = None
        self._pc_zone_previous_tool = None
        self._vector_select_tool = None
        self._vector_select_action = None
        self._vector_previous_tool = None
        self._vector_select_layer_id: Optional[str] = None
        self._vector_link_tip = None  # the Link tooltip of the dock, given back after the custom selection
        self._pc_zone_shape = 'rectangle'
        self._pc_object_tip = None  # the detector tooltip, given back on a point cloud with classes
        self._layer_id: Optional[str] = None
        self._link_connected = False
        self._linked_layer_id: Optional[str] = None  # raster whose style follows the range
        self._strip = None
        self._strip_host = None
        self._strip_kind = 'vector'
        self._card_kind = ''  # the kind of layer the card names, '' without one
        self._rail_kind = 'vector'  # the kind whose rail is shown: the tools the user hid are those of this kind
        self._rail_menu_rail = None  # the rail whose right-click menu is connected
        self._strip_timer = None
        self._strip_panels: List[Any] = []  # panels whose signals refresh the strip (by object, not id())
        # (layer id, EXPLORING group) -> features of the last EXPLORING selection (custom selection count)
        self._vector_counts: Dict[Tuple[str, str], int] = {}

    @property
    def dockwidget(self) -> Any:
        return self._controller.dockwidget

    def _catalog(self) -> None:  # pragma: no cover - never called
        """Literal tr() calls of the texts built by the module helpers, for pylupdate.

        The helpers receive ``self.tr`` and translate at run time in this class context;
        pylupdate only extracts literal calls made inside the class.
        """
        self.tr("1 band")
        self.tr("{0} bands")
        self.tr("{0} points")
        self.tr("{0} features")
        self.tr("Vector")
        self.tr("Raster")
        self.tr("Point cloud")
        self.tr("{0} feature(s)")
        self.tr("no feature selected")
        self.tr("expression")
        self.tr("whole layer")
        self.tr("no constraint")
        self.tr("{0} class(es)")
        self.tr("raster expression")
        self.tr("height ≥ {0} m")
        self.tr("{0} colour(s) picked")
        self.tr("all points")
        self.tr("{0} object(s)")
        self.tr("shown as the whole class in their box")

    # === Building ===

    def ensure(self, host: Any) -> None:
        """Build the layer card and the tool buttons, once."""
        self.ensure_card()
        self.ensure_strip()
        if not self._tools:
            self._build_tools()
        self._guarded(self._connect_rail_menu)

    def ensure_card(self) -> None:
        """Layer card at the top of EXPLORING, above the groups of every layer kind (mockup)."""
        if self._card is not None:
            return
        layout = getattr(self.dockwidget, 'verticalLayout_exploring_tabs_content', None)
        if layout is None:
            return
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QLabel
        card = QLabel()
        card.setObjectName(LAYER_CARD_NAME)
        card.setWordWrap(True)
        card.setTextFormat(Qt.TextFormat.RichText)
        card.setVisible(False)
        layout.insertWidget(0, card)
        self._card = card
        from ..layout.dock_chrome import put_source_tag_in_card
        put_source_tag_in_card(self.dockwidget, card)  # the source tag at its top right

    def ensure_strip(self) -> None:
        """Selection strip at the bottom of EXPLORING, right above the FILTERING header, once (mockup)."""
        if self._strip is not None:
            return
        layout = getattr(self.dockwidget, STRIP_LAYOUT, None)
        if layout is None:
            return
        from qgis.PyQt.QtCore import QTimer as _QTimer
        from qgis.PyQt.QtWidgets import QVBoxLayout, QWidget
        from ..styles.mockup_design import SPACING
        from ..widgets.selection_strip import SelectionStrip
        host = QWidget()
        host.setObjectName(STRIP_HOST_NAME)
        host_layout = QVBoxLayout(host)
        # One block above the strip (the layout already puts one gap); the splitter handle
        # below it is the block before the FILTERING header.
        host_layout.setContentsMargins(0, max(0, SPACING['fm_block'] - SPACING['fm_gap']), 0, 0)
        host_layout.setSpacing(0)
        strip = SelectionStrip(host)
        strip.linked.connect(self._on_strip_link)
        strip.dropped.connect(self._on_strip_chip)
        host_layout.addWidget(strip)
        host.setVisible(False)
        layout.addWidget(host, 0)
        self._strip, self._strip_host = strip, host
        timer = _QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(STRIP_DELAY_MS)
        timer.timeout.connect(self._safe_update_strip)
        self._strip_timer = timer
        if self._native() is not None:
            self._native().refresh()  # the band is there: it takes the relation and the distance

    def _build_tools(self) -> None:
        from qgis.PyQt.QtWidgets import QPushButton
        dw = self.dockwidget
        anchor = getattr(dw, TOOL_RAIL_ANCHOR, None)
        layout = self._controller._find_parent_layout(anchor) if anchor is not None else None
        if layout is None or not hasattr(layout, 'insertWidget'):
            logger.debug("[FM5] EXPLORING tool rail not found, kind tools not added")
            return
        from .exploring_tool_choice import SHORTCUTS, VECTOR_SHORTCUTS, labels, project_labels
        self._link_tip = self.tr("Link the range to the style: the layer colours stretch over the selected range")
        self._class_pipette_tip = self.tr(
            "Class pipette: click the map and the class of the points drawn there is checked. Ctrl+click adds "
            "another one")
        self._detector_tip = self.tr(
            "Object detector: click the map and the patch of pixels that look like the one you click is selected "
            "(a pool, a roof, a field, with the tolerance of the panel), not every pixel of its colour. "
            "Ctrl+click adds another object")
        self._raster_zone_tip = self.tr(
            "Zone: draw a rectangle, a polygon, a freehand shape or a circle on the map (right-click the "
            "button for the shape); only the pixels inside it are selected, and the minimum, maximum and "
            "mean of the current band (or of the slope, aspect... the range applies to) are read in its box")
        specs = (
            ('pushButton_checkable_exploring_raster_pipette', True,
             self.tr("Pipette: click the map and the pixels that look like the one you click are selected (a color "
                     "on an image, a value on a DTM or an index, a class on a classified raster, with the tolerance "
                     "of the panel). Ctrl+click adds another one"),
             self._on_pipette_toggled),
            ('pushButton_checkable_exploring_raster_detector', True, self._detector_tip, self._on_detector_toggled),
            ('pushButton_checkable_exploring_raster_similar', True,
             self.tr("Similar objects: click an object and every object of the raster like it is selected (the "
                     "patches of such pixels whose area is within the ratios of the panel). Ctrl+click adds another "
                     "reference object"),
             self._on_similar_toggled),
            ('pushButton_checkable_exploring_raster_zone', True, self._raster_zone_tip, self._on_zone_toggled),
            (SHORTCUTS['raster']['clear_zone'], False, self.tr("Clear the zone"), self._clear_raster_zone),
            ('pushButton_checkable_exploring_raster_link', True, self._link_tip, self._on_link_toggled),
            ('pushButton_checkable_exploring_point_cloud_pipette', True, self._class_pipette_tip,
             self._on_class_pipette_toggled),
            (PC_OBJECT_BUTTON, True,
             self.tr("Object detector: click the map and the object under the click is selected (the cluster of "
                     "points of its class: a building, a tree), not the whole class; or every object of the cloud "
                     "like it (right-click the button for the target). Ctrl+click adds another object"),
             self._on_pc_object_toggled),
            ('pushButton_checkable_exploring_point_cloud_value_pipette', True,
             self.tr("Value pipette: click the map and a condition is written on the attribute chosen in ATTRIBUTES "
                     "(Z, intensity...), around the value of the point there, with the tolerance of the panel. "
                     "Ctrl+click adds another condition (OR)"),
             self._on_value_pipette_toggled),
            ('pushButton_checkable_exploring_point_cloud_zone', True,
             self.tr("Zone: draw a rectangle, a polygon, a freehand shape or a circle on the map (right-click the "
                     "button for the shape); its X / Y box goes to ATTRIBUTES, the shape itself cuts the targets"),
             self._on_pc_zone_toggled),
            ('pushButton_exploring_raster_more', False,
             labels('raster')['more'], self._show_raster_more_menu),
            ('pushButton_exploring_vector_more', False,
             self.tr("More tools: the QGIS selection tools (rectangle, polygon, freehand, radius), select by "
                     "expression, invert or clear the selection, the attribute table of the selection"),
             self._show_vector_more_menu),
            ('pushButton_exploring_point_cloud_more', False,
             self.tr("More tools: the elevation profile and the 3D view of QGIS"), self._show_point_cloud_more_menu),
            ('pushButton_exploring_point_cloud_profile', False,
             self.tr("Elevation profile: open the QGIS elevation profile of the map"), self._open_elevation_profile),
            ('pushButton_exploring_point_cloud_3d', False,
             self.tr("3D view: open a new QGIS 3D map view"), self._open_3d_view),
        )
        vector_words = project_labels('vector')
        for key, names, mode, map_tool in VECTOR_SHORTCUT_ACTIONS:
            specs += ((VECTOR_SHORTCUTS[key], False, vector_words[key],
                       lambda _checked=False, n=names, m=mode, t=map_tool: self._select_with_qgis(n, m, t)),)
        shortcuts = {name for table in SHORTCUTS.values() for name in table.values()}
        specs = tuple(spec for spec in specs if spec[0] in _RAIL_TOOL_NAMES or spec[0] in shortcuts)
        index = layout.indexOf(anchor) + 1
        for offset, (name, checkable, tip, slot) in enumerate(specs):
            button = QPushButton(anchor.parentWidget())
            button.setObjectName(name)
            button.setCheckable(checkable)
            button.setToolTip(tip)
            button.setAccessibleName(tip.split(':')[0])
            button.setSizePolicy(anchor.sizePolicy())
            button.setMinimumSize(anchor.minimumSize())
            button.setMaximumSize(anchor.maximumSize())
            button.setIconSize(anchor.iconSize())
            button.setCursor(anchor.cursor())
            button.setFlat(anchor.isFlat())
            button.setVisible(False)
            if checkable:
                button.toggled.connect(slot)
            else:
                button.clicked.connect(slot)
            layout.insertWidget(index + offset, button, 0, layout.itemAt(layout.indexOf(anchor)).alignment())
            self._tools[name] = button
            if name in (*ZONE_BUTTONS, PC_OBJECT_BUTTON):
                from qgis.PyQt.QtCore import Qt
                button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                button.customContextMenuRequested.connect(
                    self._on_pc_object_context_menu if name == PC_OBJECT_BUTTON
                    else lambda position, n=name: self._on_pc_zone_context_menu(position, n))
        self._guarded(self._build_stream_copy_button, anchor, layout, index + len(specs))
        select = getattr(dw, VECTOR_SELECT_BUTTON, None)
        if select is not None:
            select.clicked.connect(self._on_vector_selection_clicked)
        self._guarded(self._connect_rail_menu, anchor)
        editor = getattr(dw, '_fm_layout_editor', None)
        if editor is not None:
            editor.exploring_panels_ready()

    def _build_stream_copy_button(self, anchor: Any, layout: Any, position: int) -> None:
        """Build the contextual button for web services and their local copies."""
        from qgis.PyQt.QtWidgets import QPushButton
        button = QPushButton(anchor.parentWidget())
        button.setObjectName(STREAM_COPY_BUTTON)
        tip = self.tr("Local copy: keep what this web service shows over the visible map in a file of this computer")
        button.setToolTip(tip)
        button.setAccessibleName(self.tr("Local copy"))
        button.setSizePolicy(anchor.sizePolicy())
        button.setMinimumSize(anchor.minimumSize())
        button.setMaximumSize(anchor.maximumSize())
        button.setIconSize(anchor.iconSize())
        button.setCursor(anchor.cursor())
        button.setFlat(anchor.isFlat())
        button.setVisible(False)
        button.clicked.connect(self._on_stream_copy)
        layout.insertWidget(position, button, 0, layout.itemAt(layout.indexOf(anchor)).alignment())
        self._tools[STREAM_COPY_BUTTON] = button

    def _stream_copy_layer(self) -> Any:
        layer_id = getattr(self, '_stream_layer_id', None)
        if not layer_id:
            return None
        try:
            from qgis.core import QgsProject
            return QgsProject.instance().mapLayer(layer_id)
        except Exception:
            return None

    def _show_stream_copy(self, layer: Any) -> None:
        """Show the local copy button for ``layer`` when it is a web service or its copy, with what it would do."""
        self._stream_layer_id = self._safe_id(layer)
        button = self._tools.get(STREAM_COPY_BUTTON)
        if button is None:
            return
        from .stream_copy_actions import get as stream_copy_actions
        actions = stream_copy_actions()
        if actions is not None:
            actions.on_change(self._on_stream_copy_changed)  # once: on_change keeps one of each
        state = actions.state_of(layer) if actions is not None and layer is not None else ''
        self._stream_copy_state = state
        button.setVisible(bool(state) and 'stream_copy' not in self.hidden_tools())
        if state:
            button.setToolTip(actions.tooltip_for(layer))
            button.setProperty('stream_copy_state', state)

    def _on_stream_copy(self, *_args) -> None:
        from .stream_copy_actions import get as stream_copy_actions
        actions, layer = stream_copy_actions(), self._stream_copy_layer()
        if actions is not None and layer is not None:
            actions.trigger(layer)

    def _on_stream_copy_changed(self, layer_id: str) -> None:
        if layer_id and layer_id == getattr(self, '_stream_layer_id', None):
            self._guarded(self._show_stream_copy, self._stream_copy_layer())

    def _connect_rail_menu(self, anchor: Any = None) -> None:
        """Right-click on the rail (a button without a menu of its own passes the click on): the tools it shows.
        Connected once, as soon as the rail exists (a project with no layer shows the rail too)."""
        if self._rail_menu_rail is not None:
            return
        from qgis.PyQt.QtCore import Qt
        rail = getattr(self.dockwidget, 'widget_exploring_keys', None) or (
            anchor.parentWidget() if anchor is not None else None)
        if rail is None:
            return
        rail.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        rail.customContextMenuRequested.connect(self._on_rail_menu_requested)
        self._rail_menu_rail = rail

    def _on_rail_menu_requested(self, position: Any) -> None:
        if self._rail_menu_rail is not None:
            self._show_tool_choice_menu(self._rail_menu_rail, position)

    def _disconnect_rail_menu(self) -> None:
        rail, self._rail_menu_rail = self._rail_menu_rail, None
        if rail is None:
            return
        from qgis.PyQt.QtCore import Qt
        try:
            rail.customContextMenuRequested.disconnect(self._on_rail_menu_requested)
        except (TypeError, RuntimeError):
            pass  # already gone with the dock
        try:
            rail.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)
        except RuntimeError:
            pass

    def refresh_icons(self) -> None:
        """The theme changed (IconManager.refresh_all_icons): the tool icons are drawn again, once Qt has given
        the buttons the text colour of the new style sheet. They were drawn when the current layer changed only:
        a theme set while FilterMate was open left them dark on a dark panel."""
        try:
            from qgis.PyQt.QtCore import QTimer
        except ImportError:
            return
        if getattr(self, '_icons_pending', False):
            return  # a theme that follows QGIS refreshes the icons several times in a row: drawn once
        self._icons_pending = True
        QTimer.singleShot(0, self._refresh_icons_safely)

    def _refresh_icons_safely(self) -> None:
        self._icons_pending = False
        try:
            self._refresh_icons()
            # The buttons the kinds of layer share: the icon manager just gave them their vector icon back.
            self._set_kind_icons(self._strip_kind)
            if self._strip is not None:
                self._strip.refresh_icons()
        except RuntimeError:  # the dock went away meanwhile
            pass

    def _refresh_icons(self) -> None:
        """Draw the tool icons in the text color of the current theme."""
        try:
            from qgis.PyQt.QtCore import QByteArray, Qt
            from qgis.PyQt.QtGui import QIcon, QPainter, QPalette, QPixmap
            from qgis.PyQt.QtSvg import QSvgRenderer
        except ImportError:
            return
        from ..styles.mockup_design import ICON_BODIES
        from .exploring_tool_choice import SHORTCUTS, VECTOR_SHORTCUTS
        bodies = {
            'pushButton_checkable_exploring_raster_pipette': ICON_PIPETTE,
            'pushButton_checkable_exploring_raster_detector': ICON_DETECTOR,
            'pushButton_checkable_exploring_raster_similar': ICON_SIMILAR,
            'pushButton_checkable_exploring_raster_zone': ICON_ZONE,
            'pushButton_checkable_exploring_raster_link': ICON_PC_ZONE,
            'pushButton_checkable_exploring_point_cloud_pipette': ICON_PIPETTE,
            PC_OBJECT_BUTTON: ICON_DETECTOR,
            'pushButton_checkable_exploring_point_cloud_value_pipette': ICON_VALUE_PIPETTE,
            'pushButton_checkable_exploring_point_cloud_zone': ICON_PC_ZONE,
            'pushButton_exploring_raster_more': ICON_MORE,
            'pushButton_exploring_point_cloud_more': ICON_MORE,
            'pushButton_exploring_vector_more': ICON_MORE,
            'pushButton_exploring_point_cloud_profile': ICON_PROFILE,
            'pushButton_exploring_point_cloud_3d': ICON_3D,
            STREAM_COPY_BUTTON: ICON_STREAM_COPY,
            SHORTCUTS['raster']['clear_zone']: ICON_BODIES['clear_zone'],
            **{name: ICON_BODIES[key] for key, name in VECTOR_SHORTCUTS.items()},
        }
        for name, button in self._tools.items():
            button.ensurePolished()  # the palette of a style sheet set since the button was last painted
            color = button.palette().color(QPalette.ColorRole.ButtonText).name()
            renderer = QSvgRenderer(QByteArray(_svg_document(bodies[name], color).encode('utf-8')))
            pixmap = QPixmap(48, 48)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            renderer.render(painter)
            painter.end()
            button.setIcon(QIcon(pixmap))

    # === Showing ===

    def show_for(self, layer: Any, kind: Any) -> None:
        """Adapt the card, the tool rail and the source geometry line to a raster / point cloud layer."""
        kind_value = getattr(kind, 'value', str(kind))
        layer_id = self._safe_id(layer)
        if layer_id != self._layer_id:
            self.leave()
            self._guarded(self._stop_vector_selection)
            self._guarded(self._show_top)
        self._layer_id = layer_id
        self._update_card(layer, kind_value)
        self._hide_vector_buttons(RASTER_HIDDEN_BUTTONS if kind_value == 'raster' else ())
        visible = set(tools_for(kind_value))
        for name, button in self._tools.items():
            button.setVisible(name in visible)
        self._rail_kind = kind_value
        self._guarded(self.apply_tool_choice)
        self._guarded(self._show_stream_copy, layer)
        if kind_value == 'point_cloud':
            self._tools_enabled_by_action(kind_value)
            self._guarded(self._class_pipette_enabled, layer)
        if kind_value == 'raster':
            self._guarded(self._watch_panel)
            try:
                from ...filtermate_core.domain.source_capability import classify
            except ImportError:  # loaded outside the plugin package (unit tests)
                from filtermate_core.domain.source_capability import classify
            rendered = not classify(layer.providerType(), layer.source(), is_raster=True).has_raw_values
            from .exploring_tool_choice import SHORTCUTS
            for name in (SHORTCUTS['raster']['zone'], SHORTCUTS['raster']['clear_zone']):
                button = self._tools.get(name)
                if button is not None:
                    if hasattr(button, 'setEnabled'):
                        button.setEnabled(not rendered)
                    if rendered:
                        button.setToolTip(self.tr("Only color selection is available: rendered colors depend on style and scale."))
                    elif name == SHORTCUTS['raster']['clear_zone']:
                        button.setToolTip(self.tr("Clear the zone"))
                    elif getattr(self, '_raster_zone_tip', None):
                        button.setToolTip(self._raster_zone_tip)
        self._refresh_icons()
        self._guarded(self._set_kind_icons, kind_value)
        self._guarded(self.ensure_strip)
        self._guarded(self._watch_strip_panels)
        self._strip_kind = kind_value
        self.schedule_strip()
        self._guarded(self._fit_cards)

    def _show_top(self) -> None:
        """Another layer is read from its first card, not from where the last one was scrolled to."""
        self.dockwidget.scrollArea_frame_exploring.verticalScrollBar().setValue(0)

    def _fit_cards(self) -> None:
        """The cards of another layer are higher or lower: FILTERING starts under them."""
        if self._native() is not None:
            self._native().fit_cards()

    def _watch_panel(self) -> None:
        """Keep the tools in step with the quantity the range applies to (connected once)."""
        panel = self._controller._raster_panel
        if panel is not None and getattr(self, '_watched_panel', None) is not panel:
            panel.selectionChanged.connect(self._sync_derivative_tools)
            panel.displayChanged.connect(self._sync_derivative_tools)
            self._watched_panel = panel  # a panel rebuilt after a teardown is watched again
        self._sync_derivative_tools()

    def _sync_derivative_tools(self, *_args) -> None:
        """The style link is the tool of the range of values (R1): off outside it, and off for a slope or an aspect."""
        panel = self._controller._raster_panel
        button = self._tools.get('pushButton_checkable_exploring_raster_link')
        if panel is None or button is None:
            return
        terrain = panel.current_derivative().is_terrain
        in_range = getattr(panel.active_mode(), 'value', '') == 'range'
        band_display = panel.display_bands() is not None
        if (terrain or not in_range or band_display) and button.isChecked():
            button.setChecked(False)  # runs the toggled slot: the style is given back
        button.setEnabled(in_range and not terrain and not band_display)
        if band_display:
            button.setToolTip(self.tr("To link the range to the style, choose Layer style in Map display"))
        elif not in_range:
            button.setToolTip(self.tr("The style link follows the range of values: choose Values first"))
        elif terrain:
            button.setToolTip(self.tr("The style link follows pixel values: not available while the range applies "
                                      "to a slope, aspect, hillshade or roughness"))
        else:
            button.setToolTip(self._link_tip)

    def show_vector(self, layer: Any = None) -> None:
        """Vector layer: its card, no kind tool, vector buttons back (no card without a layer: it was removed)."""
        if self._vector_select_layer_id != self._safe_id(layer):
            self._guarded(self._stop_vector_selection)
        self._layer_id = None
        if not self._tools:
            # Build the vector rail before a raster or point cloud has been shown.
            self._guarded(self._build_tools)
        for step in (self.leave, self._hide_coverage_widgets, self._restore_vector_buttons):
            self._guarded(step)
        for name in tools_for('vector'):
            button = self._tools.get(name)
            if button is not None:
                self._guarded(button.setVisible, True)
        self._rail_kind = 'vector'
        select = getattr(self.dockwidget, VECTOR_SELECT_BUTTON, None)
        if select is not None:
            from .exploring_tool_choice import labels
            self._guarded(select.setToolTip, self.tr("Select on the map") + "\n" + labels('vector')['sync'])
        self._guarded(self.apply_tool_choice)
        self._guarded(self._show_stream_copy, layer)
        self._guarded(self._tools_enabled_by_action, 'vector')
        self._guarded(self._refresh_icons)
        self._guarded(self._set_kind_icons, 'vector')
        self._guarded(self.sync_vector_tools, getattr(self.dockwidget, 'current_exploring_groupbox', None))
        if layer is not None:
            self._guarded(self.ensure_card)
            self._guarded(self._update_card, layer, 'vector')
        elif self._card is not None:
            self._card_kind = ''
            self._guarded(self._card.setVisible, False)
        self._strip_kind = 'vector'
        self._guarded(self.ensure_strip)
        self.schedule_strip()  # deferred: the dock makes the layer current after this call
        self._guarded(self._fit_cards)

    def _translator(self, text: str) -> str:
        """``self.tr`` for the text helpers: a bare ``self.tr`` misleads pylupdate5 (context ``self.self``)."""
        return self.tr(text)

    @staticmethod
    def _safe_id(layer: Any) -> Optional[str]:
        try:
            return layer.id() if layer is not None else None
        except RuntimeError:
            return None

    @staticmethod
    def _guarded(step: Callable, *args) -> None:
        """Run one step; a deleted Qt object must not stop the following ones."""
        try:
            step(*args)
        except (RuntimeError, AttributeError, TypeError) as exc:
            logger.debug(f"[FM5] dock addition step {getattr(step, '__name__', step)} skipped: {exc}")

    def _hide_coverage_widgets(self) -> None:
        for button in self._tools.values():
            button.setVisible(False)

    def leave(self) -> None:
        """Stop the map interactions of the outgoing layer."""
        for name in ('pushButton_checkable_exploring_raster_pipette', 'pushButton_checkable_exploring_raster_detector',
                     'pushButton_checkable_exploring_raster_similar',
                     'pushButton_checkable_exploring_raster_zone',
                     'pushButton_checkable_exploring_raster_link', 'pushButton_checkable_exploring_point_cloud_pipette',
                     'pushButton_checkable_exploring_point_cloud_value_pipette', PC_OBJECT_BUTTON,
                     'pushButton_checkable_exploring_point_cloud_zone'):
            button = self._tools.get(name)
            if button is not None:
                self._guarded(self._uncheck, button)
        self._guarded(self._stop_pc_zone_tool)

    @staticmethod
    def _uncheck(button: Any) -> None:
        if button.isChecked():
            button.setChecked(False)  # runs the toggled slot, which disconnects

    def forget_layers(self, layer_ids: Optional[Sequence[str]] = None) -> None:
        """Layers removed from the project (None: the project was closed).

        Their saved styles are dropped, never restored (a layer opened again
        with the same id has its own style); the tools of the shown layer stop.
        """
        from ...adapters.qgis.coverage_layers.raster_adapter import forget_linked_styles
        forget_linked_styles(layer_ids)
        counts = getattr(self._native(), 'counts', None)
        if counts is not None:
            counts.forget_layers(layer_ids)
        view = getattr(getattr(self.dockwidget, '_fm_sections', None), 'view', None)
        if getattr(view, 'export_band', None) is not None:
            view.export_band.forget_layers(layer_ids)

        def gone(layer_id: Optional[str]) -> bool:
            return layer_id is not None and (layer_ids is None or layer_id in layer_ids)

        if gone(self._linked_layer_id):
            self._linked_layer_id = None
        if gone(self._vector_select_layer_id):
            self._guarded(self._stop_vector_selection)
        self._vector_counts = {key: count for key, count in self._vector_counts.items() if not gone(key[0])}
        if gone(self._layer_id):
            self.leave()
            self._layer_id = None
            self._strip_kind = 'vector'  # no raster / point cloud figures for a removed layer
            self.schedule_strip()

    def teardown(self) -> None:
        self.leave()
        self._guarded(self._stop_vector_selection)
        select = getattr(self.dockwidget, VECTOR_SELECT_BUTTON, None)
        if select is not None and hasattr(select, 'clicked'):
            try:
                select.clicked.disconnect(self._on_vector_selection_clicked)
            except (TypeError, RuntimeError):
                pass
        self._guarded(self._disconnect_rail_menu)
        self._guarded(self._unlink_all_styles)  # plugin unloaded: every layer gets its own style back
        self._guarded(self._restore_vector_buttons)
        self._guarded(self._release_zone_tool)
        if self._strip_timer is not None:
            self._guarded(self._strip_timer.stop)
        self._guarded(lambda: self._watch_source(None))
        if self._native() is not None:
            self._guarded(self._native().release)  # the fields the band holds are not its own
        widgets = [self._card, self._strip_host, *self._tools.values()]
        self._card, self._tools = None, {}
        self._strip, self._strip_host, self._strip_timer = None, None, None
        self._strip_panels = []
        for widget in widgets:
            if widget is None:
                continue
            try:
                widget.setParent(None)
                widget.deleteLater()
            except RuntimeError:
                pass

    # === Selection strip ===

    def schedule_strip(self) -> None:
        """Refresh the selection strip a moment later (selection signals come in bursts)."""
        if self._strip_timer is not None and not self._strip_timer.isActive():
            self._strip_timer.start()  # not pushed back by the next signals: refreshed within the delay

    def note_vector_selection(self, layer_id: str, groupbox: str, count: int) -> None:
        """Features of the EXPLORING selection, from the exploring controller (custom selection count)."""
        if layer_id and groupbox:
            self._vector_counts[(layer_id, groupbox)] = max(0, int(count))
        self.schedule_strip()

    def forget_vector_selection(self, layer_id: str, groupbox: str) -> None:
        """What chooses the features changed (the expression): the count of the choice before it is not its own."""
        self._vector_counts.pop((layer_id, groupbox), None)
        self.schedule_strip()

    def _watch_strip_panels(self) -> None:
        """Raster / point cloud panel signals refresh the strip (connected once per panel)."""
        controller = self._controller
        raster, pc = getattr(controller, '_raster_panel', None), getattr(controller, '_pc_panel', None)
        for panel, signals in ((raster, ('summaryChanged', 'selectionChanged')),
                               (pc, ('summaryChanged', 'criteriaChanged'))):
            if panel is None or any(panel is watched for watched in self._strip_panels):
                continue
            for name in signals:
                getattr(panel, name).connect(self.schedule_strip)
            if panel is raster and hasattr(panel, 'targetChanged'):
                panel.targetChanged.connect(self._on_panel_target_changed)
            self._strip_panels.append(panel)
        if pc is not None and hasattr(pc, 'set_counts_inline') and self._strip is not None:
            pc.set_counts_inline(False)  # the strip shows the kept points

    def _safe_update_strip(self) -> None:
        """Timer slot: the strip never raises into the Qt event loop."""
        try:
            self._update_strip()
        except Exception as exc:  # display only: a failure leaves the previous text
            logger.debug(f"[FM5] selection strip not updated: {exc}")

    def _update_strip(self) -> None:
        strip, host = self._strip, self._strip_host
        if strip is None or host is None:
            return
        builders = {'raster': self._raster_strip, 'point_cloud': self._point_cloud_strip}
        native = self._native()
        if native is not None:
            native.sync()
        if self._strip_kind not in builders and self._awaits_ticks():
            return
        content = builders.get(self._strip_kind, self._vector_strip)()
        joined = getattr(strip, 'is_joined', None)
        joined = callable(joined) and joined()
        if content is None and not joined:
            host.setVisible(False)
            return
        caption, value, tooltip = content if content is not None else (self.tr("no feature selected"), '', '')
        one_colour = native is not None and native.cards is True
        choice = None
        if one_colour and content is not None:  # with FILTERING elsewhere too, or while its rows are edited
            if self._strip_kind in builders:
                # The relation is under it: what is chosen and what it keeps, without what it is for
                chosen, value = (self._joined_raster if self._strip_kind == 'raster' else self._joined_cloud)()
                caption = chosen or native.whole(self._strip_layer_name())
                if chosen:
                    tooltip = chosen + "\n" + tooltip  # whole: the band cuts a long one
            else:
                choice = self._vector_choice()
                look = self._say_look(choice)
                alone = not native.beside()
                if look == 'rest' and alone:  # alone at the foot of EXPLORING: hidden at rest, as the band of the
                    self._show_host(False, native)  # panels (chosen by the user on 18/12/2026)
                    return
                caption, value = native.band(*choice, kept=look == 'kept', labelled=bool(getattr(strip, '_chips', None)),
                                             alone=alone)
        if choice is None:
            self._say_look(None)
        strip.set_content(self._strip_kind if self._strip_kind in builders and not one_colour else 'vector',
                          caption, value, tooltip)
        self._show_host(True, native)

    def _show_host(self, shown: bool, native: Any) -> None:
        """The band comes or goes: the handle between the halves is placed again for the height EXPLORING takes
        (unless the user placed it), as when the band of the panels comes."""
        host = self._strip_host
        hidden = getattr(host, 'isHidden', None)
        moved = callable(hidden) and hidden() == shown
        host.setVisible(shown)
        if moved and native is not None and native.cards is True and not native.beside():
            try:
                native._band_resized()
            except RuntimeError:  # the dock went away
                pass

    def _say_look(self, choice: Optional[tuple]) -> str:
        """The look of the band and its link, for a vector layer (``choice``, of ``_vector_choice``), those of the band
        of the panels, with FILTERING or alone at the foot of EXPLORING (« Mêmes règles », chosen by the user on
        18/12/2026); the look of before otherwise (a raster, a cloud). Returns the look given."""
        strip, native = self._strip, self._native()
        if strip is None or not hasattr(strip, 'set_state'):
            return ''
        if choice is None or native is None:
            strip.set_state('')
            strip.set_link('')
            strip.set_chips(())
            return ''
        alone = not native.beside()  # FILTERING is not beside it: its layers to filter are none of its business
        self._watch_source(getattr(self.dockwidget, 'current_layer', None))
        group, names, _count, expression, layer_name = choice[:5]
        chosen, filtered = bool(names or expression), bool(native.filtered_layers(alone))
        state = native.state(native.choice_key(group, names, expression, getattr(self, '_chosen_keys', ())), chosen,
                             filtered, alone)
        strip.set_state(state)
        from ..layout.native_duo import TAKEN_BACK
        strip.set_link('unfilter' if filtered else 'clear' if chosen and group in TAKEN_BACK else '',
                       layer_name if alone and filtered else "")  # the vector layer of EXPLORING
        keys = getattr(self, '_chosen_keys', ())
        named = group in TAKEN_BACK and len(keys) == len(names) and all(str(name).strip() for name in names)
        strip.set_chips(names if named else (), keys if named else ())  # each feature with its cross; a NULL name: said
        self._chips_group = group
        return state

    def _watch_source(self, layer: Any) -> None:
        """The filter of the source layer set or taken back elsewhere (a panel, Undo, the agent) is said by the band:
        alone, no count of the layers to filter tells it."""
        old = getattr(self, '_watched_source', None)
        if old is layer:
            return
        if old is not None:
            try:
                old.subsetStringChanged.disconnect(self.schedule_strip)
            except (TypeError, RuntimeError):  # gone with its layer
                pass
        self._watched_source = None
        if layer is not None and hasattr(layer, 'subsetStringChanged'):
            try:
                layer.subsetStringChanged.connect(self.schedule_strip)
                self._watched_source = layer
            except (TypeError, RuntimeError):
                pass

    def _on_strip_chip(self, index: int) -> None:
        """The cross of the label of a feature: that one is taken back (``NativeDuo.drop_feature``), the one the label
        showed, whatever the list became since."""
        native, strip = self._native(), self._strip
        if native is not None and strip is not None:
            native.drop_feature(getattr(self, '_chips_group', ''), strip.chip_key(index))
            self.schedule_strip()

    def _on_strip_link(self, role: str) -> None:
        """« Clear » takes the choice of EXPLORING back, « Unfilter » removes the filter (``NativeDuo``)."""
        native = self._native()
        if native is None:
            return
        if role == 'unfilter':
            native.unfilter(alone=not native.beside())
        elif role == 'clear':
            native.take_back()
        self.schedule_strip()

    def _joined_raster(self) -> Tuple[str, str]:
        from ..widgets.selection_strip import raster_band
        panel = self._controller._raster_panel
        return raster_band(panel.selection(), panel.kept_ratio(), self._translator, panel.detected_objects(),
                           panel.class_names(), panel.pick_count())

    def _joined_cloud(self) -> Tuple[str, str]:
        from ..widgets.selection_strip import point_cloud_band
        panel = self._controller._pc_panel
        kept, total = panel.class_point_counts()
        height = panel.hag_settings()
        return point_cloud_band(panel.class_names(), kept, total if total is not None else panel.point_counts()[1],
                                panel.expression(), height[1] if height is not None else None, self._translator,
                                panel.detected_objects())

    def _strip_layer_name(self) -> str:
        layer = getattr(self._controller, 'active_layer', None)
        try:
            return layer.name()
        except (AttributeError, RuntimeError):
            return ''

    def say_joined(self) -> None:
        """The numbers of the layers to filter came: the band says them, nothing else is read again. Never alone: it
        says nothing of the layers to filter then (``_update_strip``)."""
        native = self._native()
        if native is None or not native.beside():
            return
        if self._strip is not None and self._strip_kind == 'vector' and not self._awaits_ticks() \
                and self._safe_id(getattr(self.dockwidget, 'current_layer', None)) is not None:
            choice = self._vector_choice()
            caption, value = self._native().band(*choice, kept=self._say_look(choice) == 'kept',
                                                 labelled=bool(getattr(self._strip, '_chips', None)))
            self._strip.set_content('vector', caption, value, self._vector_tip())

    def _awaits_ticks(self) -> bool:
        """The features ticked in « Several » are still being read: the band keeps what it said, and is written again as
        they come."""
        dw = self.dockwidget
        exploring = (getattr(dw, 'widgets', None) or {}).get('EXPLORING', {})
        several = (exploring.get('MULTIPLE_SELECTION_FEATURES') or {}).get('WIDGET')
        return (getattr(dw, 'current_exploring_groupbox', '') == 'multiple_selection' and several is not None
                and several.awaitsTicks())

    def _vector_choice(self) -> tuple:
        """``(group, names, count, expression, layer name)`` of the choice of EXPLORING: the names the lists show of the
        features chosen, how many they are (None when unknown), the expression that chooses them."""
        dw = self.dockwidget
        layer, group = dw.current_layer, getattr(dw, 'current_exploring_groupbox', '') or ''
        count, has_expression = self._vector_selection_count(layer.id(), group)
        exploring = (getattr(dw, 'widgets', None) or {}).get('EXPLORING', {})
        names, expression = [], ''
        self._chosen_keys = ()  # the feature ids of ``names``, in their order: what the labels of the band take back
        if count and group == 'single_selection':
            from qgis.PyQt.QtWidgets import QComboBox
            box = exploring['SINGLE_SELECTION_FEATURES']['WIDGET'].findChild(QComboBox)
            names = [box.currentText() if box is not None else '1']
            self._chosen_keys = (None,) if box is not None else ()
        elif count and group == 'multiple_selection':
            items = exploring['MULTIPLE_SELECTION_FEATURES']['WIDGET'].tickedRows()
            names = [str(item[0]) for item in items]
            self._chosen_keys = tuple(item[1] for item in items)
        elif has_expression:
            try:
                from ...filtermate_core.domain.expression_kind import is_filter_expression
            except ImportError:  # loaded outside the plugin package (unit tests)
                from filtermate_core.domain.expression_kind import is_filter_expression
            expression = exploring['CUSTOM_SELECTION_EXPRESSION']['WIDGET'].expression().strip()
            if not is_filter_expression(expression):  # a field alone: nothing is chosen with it
                count, expression = None, ''
        return group, names, count, expression, layer.name()

    def _vector_strip(self) -> Optional[Tuple[str, str, str]]:
        from ..widgets.selection_strip import vector_strip_value
        dw = self.dockwidget
        layer = getattr(dw, 'current_layer', None)
        layer_id = self._safe_id(layer)
        if layer_id is None:
            return None
        groupbox = getattr(dw, 'current_exploring_groupbox', '') or ''
        count, has_expression = self._vector_selection_count(layer_id, groupbox)
        native, hidden = self._native(), ''
        if native is not None and groupbox == 'multiple_selection' and not count:
            hidden = native.choice.said_hidden()  # Filter starts from them again
        return (self.tr("Selection → source geometry"),
                hidden or vector_strip_value(groupbox, count, has_expression, self._translator),
                self._vector_tip())

    def _vector_tip(self) -> str:
        """Under the mouse on the band: what it chooses, then why the numbers it says are not exact."""
        native, tip = self._native(), self.tr("Source geometry: the features selected in EXPLORING")
        counts = getattr(native, 'counts', None)
        why = counts.why() if counts is not None and native.beside() else ''
        return f"{tip}\n{why}" if why else tip

    def _vector_selection_count(self, layer_id: str, groupbox: str) -> Tuple[Optional[int], bool]:
        """``(features, custom expression set)`` of the EXPLORING selection, without querying the layer.

        Single and multiple selection read their widget (true even after a selection made on
        the map); the custom selection uses the count of its last evaluation, or the cache.
        """
        dw = self.dockwidget
        exploring = (getattr(dw, 'widgets', None) or {}).get('EXPLORING', {})

        def widget(key: str) -> Any:
            return (exploring.get(key) or {}).get('WIDGET')

        if groupbox == 'single_selection' and widget('SINGLE_SELECTION_FEATURES') is not None:
            feature = widget('SINGLE_SELECTION_FEATURES').feature()
            return (1 if feature is not None and feature.isValid() else 0), False
        if groupbox == 'multiple_selection' and widget('MULTIPLE_SELECTION_FEATURES') is not None:
            return len(widget('MULTIPLE_SELECTION_FEATURES').tickedRows()), False
        expression_widget = widget('CUSTOM_SELECTION_EXPRESSION')
        has_expression = bool(expression_widget is not None and (expression_widget.expression() or '').strip())
        if (layer_id, groupbox) in self._vector_counts:
            return self._vector_counts[(layer_id, groupbox)], has_expression
        cache = getattr(dw, '_exploring_cache', None)
        cached = cache.get(layer_id, groupbox) if cache is not None and groupbox else None
        if cached:
            return len(cached.get('features') or []), has_expression
        return None, has_expression

    def _raster_strip(self) -> Optional[Tuple[str, str, str]]:
        from ..widgets.selection_strip import raster_strip_value
        panel = getattr(self._controller, '_raster_panel', None)
        if panel is None:
            return None
        detected = panel.detected_objects() if hasattr(panel, 'detected_objects') else None
        return (self.tr("Selection → source geometry"),
                raster_strip_value(panel.selection(), panel.kept_ratio(), self._translator, detected),
                self.tr("Source geometry: the selected pixels, vectorized"))

    def _point_cloud_strip(self) -> Optional[Tuple[str, str, str]]:
        from ..widgets.selection_strip import point_cloud_strip_value
        panel = getattr(self._controller, '_pc_panel', None)
        if panel is None:
            return None
        kept, total = panel.class_point_counts()
        if total is None:
            total = panel.point_counts()[1]
        detected = panel.detected_objects() if hasattr(panel, 'detected_objects') else None
        value = point_cloud_strip_value(kept, total, panel.expression(), panel.hag_settings() is not None,
                                        self._translator, detected)
        current = panel.current_subset() if hasattr(panel, 'current_subset') else ''
        tooltip = self.tr("Source geometry: the footprint of the kept points")
        if current:
            tooltip += "\n" + self.tr("Current filter: {0}").format(current)
        return (self.tr("Kept points"), value, tooltip)

    def _update_card(self, layer: Any, kind_value: str) -> None:
        if self._card is None:
            return
        builders = {'raster': self._raster_meta, 'point_cloud': self._point_cloud_meta, 'vector': self._vector_meta}
        try:
            meta = builders.get(kind_value, self._vector_meta)(layer)
        except Exception as exc:
            logger.debug(f"[FM5] layer card not filled: {exc}")
            meta = ''
        from ..styles.mockup_design import KIND_COLORS
        labels = {'raster': self.tr("Raster"), 'point_cloud': self.tr("Point cloud"), 'vector': self.tr("Vector")}
        self._card.setText(card_html(layer.name() if layer is not None else '', labels.get(kind_value, ''), meta,
                                     KIND_COLORS.get(kind_value, KIND_COLORS['vector']), kind_value == 'raster'))
        source = layer.publicSource() if layer is not None else ''  # no password
        self._card.setToolTip(source)
        self._card_kind = kind_value
        self._say_details(" · ".join(part for part in (labels.get(kind_value, ''), meta) if part), source)
        self.show_card()

    def _say_details(self, *lines: str) -> None:
        """What the card of the layer says, in the tooltip of the list the layer is chosen in: the card is not shown
        with the row of tabs."""
        combo = getattr(self.dockwidget, 'comboBox_filtering_current_layer', None)
        if combo is not None:
            combo.setProperty('fm_details', "\n".join(line for line in lines if line))
            self.dockwidget._update_combo_tooltip(combo)

    def _native(self) -> Any:
        return getattr(self.dockwidget, '_fm_native', None)

    def show_card(self) -> None:
        """The card of the layer; not with the row of tabs, where the list the layer is chosen in stands above the
        choices (``NativeDuo``) and says the rest in its tooltip."""
        native = self._native()
        if self._card is not None and self._card_kind:
            self._card.setVisible(native is None or not native.cards)

    def _vector_meta(self, layer: Any) -> str:
        geometry = ''
        try:
            from qgis.core import QgsWkbTypes
            geometry = QgsWkbTypes.geometryDisplayString(layer.geometryType())
        except Exception:
            geometry = ''
        try:
            cheap = feature_count_is_cheap(layer.providerType(), layer.subsetString(), layer.source())
            count = layer.featureCount() if cheap else None
        except Exception:
            count = None
        return vector_card_text(geometry, count, self._translator)

    def _raster_meta(self, layer: Any) -> str:
        try:
            from ...filtermate_core.domain.source_capability import classify
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import classify
        if not classify(layer.providerType(), layer.source(), is_raster=True).has_raw_values:
            return self.tr("Rendered colors depend on style and scale.")
        from ...adapters.qgis.coverage_layers.raster_adapter import read_raster_summary
        summary = read_raster_summary(layer)
        bands = [(info.data_type, info.nodata) for info in summary.bands]
        return raster_card_text(bands, summary.pixel_size_x, summary.pixel_size_y, self._unit(layer), self._translator)

    def _point_cloud_meta(self, layer: Any) -> str:
        from ...adapters.qgis.point_cloud_layer_adapter import read_point_cloud_summary
        from ..widgets.coverage_panels.point_cloud_exploring_panel import summary_bounds
        summary = read_point_cloud_summary(layer)
        return point_cloud_card_text(summary.point_count, summary_bounds(summary, 'Z'), self._translator)

    @staticmethod
    def _unit(layer: Any) -> str:
        try:
            from qgis.core import QgsUnitTypes
            return QgsUnitTypes.toAbbreviatedString(layer.crs().mapUnits())
        except Exception:
            return ''

    def _set_kind_icons(self, kind_value: str) -> None:
        """Icons of the shared EXPLORING buttons for the layer kind (mockup rails); vector icons back otherwise."""
        from ..styles.mockup_design import KIND_BUTTON_ICONS, render_icon
        dw = self.dockwidget
        manager = getattr(dw, '_icon_manager', None)
        dark = bool(getattr(manager, 'is_dark_mode', False))
        swapped = set()
        for names in KIND_BUTTON_ICONS.values():
            swapped.update(names)
        wanted = KIND_BUTTON_ICONS.get(kind_value, {})
        for name in swapped:
            button = getattr(dw, name, None)
            if button is None:
                continue
            if name in wanted:
                icon = render_icon(wanted[name], dark)
                if icon is not None:
                    button.setIcon(icon)
            elif manager is not None and button.property('icon_name'):
                button.setIcon(manager.get_icon(button.property('icon_name')))  # the vector icon

    def _hide_vector_buttons(self, extra: Sequence[str] = ()) -> None:
        """Hide the vector-only buttons (and ``extra`` ones); the others hidden before come back."""
        dw = self.dockwidget
        wanted = set(VECTOR_ONLY_BUTTONS) | set(extra)
        for name in list(self._hidden_vector_buttons):
            if name not in wanted:  # hidden for the previous kind (Identify of a raster), shown again
                button = getattr(dw, name, None)
                if button is not None:
                    button.setVisible(self._hidden_vector_buttons.pop(name))
        for name in wanted:
            button = getattr(dw, name, None)
            if button is None:
                continue
            if name not in self._hidden_vector_buttons:
                self._hidden_vector_buttons[name] = not button.isHidden()
            button.setVisible(False)

    def _restore_vector_buttons(self) -> None:
        dw = self.dockwidget
        for name, visible in self._hidden_vector_buttons.items():
            button = getattr(dw, name, None)
            if button is not None:
                try:
                    button.setVisible(visible)
                except RuntimeError:
                    pass
        self._hidden_vector_buttons = {}

    # === The tools the user shows on the rail (APP.DOCKWIDGET.EXPLORING_TOOLS) ===

    def hidden_tools(self, kind_value: Optional[str] = None) -> frozenset:
        """Names (core/domain/exploring_tools.py) of the buttons the user hid on the rail of a layer kind (the one
        shown by default); nothing when the configuration has no such setting."""
        from ...core.domain.exploring_tools import hidden_in_config
        kind = kind_value or self._rail_kind
        editor = getattr(self.dockwidget, '_fm_layout_editor', None)
        if editor is not None:
            hidden = editor.exploring_hidden(kind)
            if isinstance(hidden, frozenset):
                return hidden
        return hidden_in_config(getattr(self.dockwidget, 'CONFIG_DATA', None), kind)

    def _tool_button(self, name: str) -> Any:
        return self._tools.get(name) or getattr(self.dockwidget, name, None)

    def layout_hidden_tools(self, kind: str) -> frozenset:
        from .exploring_tool_choice import layout_hidden
        editor = getattr(self.dockwidget, '_fm_layout_editor', None)
        shortcuts = editor.exploring_shortcuts(kind) if editor is not None else ()
        return layout_hidden(kind, self.hidden_tools(kind), shortcuts)

    def modes_in_menu(self, kind: str) -> frozenset:
        """The modes of the layer that are in the More tools menu now, not on the rail."""
        from ...core.domain.exploring_tools import MODES_IN_MORE
        native = self._native()
        return MODES_IN_MORE if kind == 'vector' and native is not None and native.cards else frozenset()

    def apply_tool_choice(self) -> None:
        """The rail of the kind shown, as the user chose it: the buttons they hid are hidden, the others shown.

        Called when a layer is shown (after the kind's own buttons were set) and when the setting changes, so the
        rail is laid out again at once (the spreader of mockup_layout follows every show / hide: no gap is left).
        A tool put on the map is put down before its button goes (a tool with no button to see would stay on the
        map). A mode of the layer (sync, follow, link, preview) keeps its state while its button is hidden: hiding
        a button is display-only, it writes nothing to the layer nor to the project (audit 24/11 #10: hiding link
        turned the linkage off and saved it into the .qgz, and showing it again did not turn it back on).
        """
        from .exploring_tool_choice import LAYOUT_BUTTONS, MAP_TOOLS
        self._guarded(self._connect_rail_menu)
        kind = self._rail_kind
        hidden = self.layout_hidden_tools(kind)
        modes_in_menu = self.modes_in_menu(kind)
        for key, name in LAYOUT_BUTTONS.get(kind, {}).items():
            button = self._tool_button(name)
            if button is None:
                continue
            if key in modes_in_menu:
                self._guarded(button.setVisible, False)  # in the More tools menu, its state kept
            elif key in hidden:
                map_control = key in MAP_TOOLS or (kind == 'vector' and (key == 'sync' or key in VECTOR_MAP_ACTIONS))
                if map_control and not button.isHidden():
                    self._guarded(self._put_tool_down, kind, key, button)
                self._guarded(button.setVisible, False)
            else:
                self._guarded(button.setVisible, key != 'stream_copy' or bool(self._stream_copy_state))
        if kind != 'vector':
            self._guarded(lambda: self._set_zone_indicator(self.zone_tool_on(), hidden))

    def _put_tool_down(self, kind: str, key: str, button: Any) -> None:
        """The map tool of a button about to be hidden leaves the map (modes keep their state, see above)."""
        controller = self._controller
        if kind == 'vector' and key == 'sync':
            self._stop_vector_selection()  # sync remains a property of the layer
        elif kind == 'vector' and key in VECTOR_MAP_ACTIONS:
            if self._vector_select_action == VECTOR_MAP_ACTIONS[key]:
                self._stop_vector_selection()
        elif kind == 'point_cloud' and key == 'identify':  # the class pipette: its button is not a toggle
            if controller._tool_on_map(controller._class_tool) and controller._pc_pick_mode == 'class':
                controller._on_class_pick_toggled(False)
        elif button.isCheckable() and button.isChecked():
            button.setChecked(False)  # runs the toggled slot: the tool leaves the map

    def _hidden_button_names(self) -> frozenset:
        """Object names of the buttons of the rail shown the user hid."""
        from .exploring_tool_choice import BUTTONS
        table = BUTTONS.get(self._rail_kind, {})
        return frozenset(table[key] for key in self.hidden_tools() if key in table)

    def _show_tool_choice_menu(self, rail: Any, position: Any) -> None:
        """Right-click on the rail: the tools it can show for this kind of layer, one check box each."""
        from qgis.PyQt.QtWidgets import QMenu
        from ...core.domain import exploring_tools as choice
        from .exploring_tool_choice import labels, menu_title, project_labels, tool_icon
        kind = self._rail_kind
        editor = getattr(self.dockwidget, '_fm_layout_editor', None)
        words = project_labels(kind) if editor is not None else labels(kind)
        keys = (editor.exploring_order(kind) if editor is not None
                else [key for key in choice.tools_of(kind) if key not in choice.IN_MORE])
        hidden = self.layout_hidden_tools(kind) if editor is not None else self.hidden_tools(kind)
        keys = [key for key in keys if key not in self.modes_in_menu(kind)]
        menu = QMenu(rail)
        from ..widgets.bubble_menu import CURSOR, bubble
        bubble(menu, CURSOR)  # the bubble of the menus of FilterMate
        title = menu.addAction(menu_title())  # a section title is not drawn by the native styles of Windows and macOS
        title.setEnabled(False)
        menu.addSeparator()
        for key in keys:
            action = menu.addAction(words.get(key, key))
            icon = tool_icon(kind, key, bool(getattr(getattr(self.dockwidget, '_icon_manager', None), 'is_dark_mode', False)))
            if icon is not None:
                action.setIcon(icon)
            action.setCheckable(True)
            action.setChecked(key not in hidden)
            if key in choice.LOCKED and editor is None:
                action.setEnabled(False)  # always on: it keeps the rail from being empty
            else:
                action.triggered.connect(lambda checked=False, k=key: self.set_tool_shown(kind, k, bool(checked)))
        try:
            menu.exec(rail.mapToGlobal(position))
        finally:
            menu.deleteLater()  # a child of the rail: one menu per right-click would pile up on it

    def set_tool_shown(self, kind: str, key: str, shown: bool) -> bool:
        """Show or hide a button of the rail of ``kind`` by writing the setting as the configuration tree does (saved,
        the rail laid out again by the handler of the change). With the layout editor, a project that has a layout of
        its own keeps the choice too (``LayoutEditor.choose_exploring_tool``). False when the panel could not apply
        it."""
        from ...core.domain import exploring_tools as choice
        editor = getattr(self.dockwidget, '_fm_layout_editor', None)
        if editor is not None:
            return editor.choose_exploring_tool(kind, key, shown)
        hidden = set(self.hidden_tools(kind))
        if shown:
            hidden.discard(key)
        else:
            hidden.add(key)
        manager = getattr(self.dockwidget, '_config_model_manager', None)
        apply_settings = getattr(manager, 'apply_settings', None)
        if apply_settings is None:
            return False
        try:
            apply_settings({choice.SETTING_PATHS[kind]: choice.format_hidden(kind, hidden)})
        except RuntimeError as exc:
            logger.warning(f"[FM5] tools of the rail not changed: {exc}")
            return False
        return True

    # === The rail driven by code (the agent: adapters/public_api/exploring_drive.py) ===

    def rail_kind(self) -> str:
        """The kind of layer whose rail is shown: ``vector``, ``raster`` or ``point_cloud``."""
        return self._rail_kind

    def _tool_on(self, kind: str, key: str, button: Any) -> bool:
        if kind == 'point_cloud' and key == 'identify':  # the class pipette: its button is held down, not checked
            controller = self._controller
            return bool(controller._tool_on_map(controller._class_tool) and controller._pc_pick_mode == 'class')
        return bool(button.isCheckable() and button.isChecked())

    def tool_states(self) -> Dict[str, Tuple[str, str]]:
        """Each button of the rail shown an agent drives, by its short name: its state (``on``, ``off``, ``press``
        for one that runs once, ``hidden`` by the user's setting, ``unavailable`` when greyed) and, greyed, why (its
        tooltip). The names and the states: ``core/agent/exploring_drive.py``."""
        from ...core.agent.exploring_drive import HIDDEN, OFF, ON, PRESS, UNAVAILABLE, actions_of, driven
        from .exploring_tool_choice import BUTTONS
        kind = self._rail_kind
        hidden = self.hidden_tools(kind)
        table = BUTTONS.get(kind, {})
        states: Dict[str, Tuple[str, str]] = {}
        editing = self._layout_editing_reason()
        for key in driven(kind):
            button = self._tool_button(table.get(key, ''))
            if key in hidden:
                states[key] = (HIDDEN, '')
            elif editing:  # its buttons are the handles of the session: enabled, and not to be run
                states[key] = (UNAVAILABLE, editing)
            elif button is None or (button.isHidden() and key not in self.modes_in_menu(kind)):
                states[key] = (UNAVAILABLE, '')
            elif not button.isEnabled():
                states[key] = (UNAVAILABLE, str(button.toolTip() or ''))
            elif key in actions_of(kind):
                states[key] = (PRESS, '')
            else:
                states[key] = (ON if self._tool_on(kind, key, button) else OFF, '')
        return states

    def _layout_editing_reason(self) -> str:
        """Why the rail cannot be driven now: the layout of EXPLORING is being edited. Empty otherwise.

        During that session the buttons of the rail stay enabled, as the handles a hand drags: their state
        no longer says that they must not run.
        """
        is_editing = getattr(getattr(self.dockwidget, '_fm_layout_editor', None), 'is_editing', None)
        if not callable(is_editing) or not is_editing('exploring'):
            return ''
        shown = getattr(self.dockwidget, 'isVisible', None)
        if callable(shown) and shown() is False:
            return ''  # a session nobody sees holds nothing outside the dock (as ``editing_reason``)
        words = ''
        try:
            from ...adapters.public_api.operations import editing_reason
            words = editing_reason('exploring')
        except Exception:  # nosec B110 - the words of the refusal only: the refusal itself stands
            pass
        return words or 'The layout of EXPLORING is being edited: finish editing the layout first.'

    def click_tool(self, key: str) -> bool:
        """Click the button ``key`` of the rail shown, as the user does: its own slots run, with the rules of the
        rail. False when the rail has no such button, or the user hid it."""
        from .exploring_tool_choice import BUTTONS
        if key in self.hidden_tools(self._rail_kind) or self._layout_editing_reason():
            return False
        button = self._tool_button(BUTTONS.get(self._rail_kind, {}).get(key, ''))
        if button is None or not button.isEnabled():
            return False
        button.click()
        return True

    # === Point cloud: class pipette ===

    def _on_class_pipette_toggled(self, checked: bool) -> None:
        self._controller._on_class_pick_toggled(checked)

    def _class_pipette_button(self) -> Any:
        """The class pipette of a point cloud is the Identify button of the dock (2026-10-18)."""
        return self._tools.get('pushButton_checkable_exploring_point_cloud_pipette') or getattr(
            self.dockwidget, 'pushButton_exploring_identify', None)

    def _class_pipette_enabled(self, layer: Any) -> None:
        """A point cloud without the Classification attribute has no class to pick, nor object to detect.

        The detector is followed whether the class pipette (the Identify button) exists or not; a detector
        left down is released, which takes the picker off the map.
        """
        from ...adapters.qgis.point_cloud_layer_adapter import may_have_classes
        enabled = may_have_classes(layer)
        button = self._class_pipette_button()
        if button is not None:
            button.setEnabled(enabled)
            button.setToolTip(self._class_pipette_tip if enabled else self.tr(
                "Class pipette: this point cloud has no Classification attribute"))
        detector = self._tools.get(PC_OBJECT_BUTTON)
        if detector is not None:
            if self._pc_object_tip is None:
                self._pc_object_tip = detector.toolTip()
            if not enabled and detector.isChecked():
                detector.setChecked(False)  # runs the toggled slot: the picker leaves the map
            detector.setEnabled(enabled)
            detector.setToolTip(self._pc_object_tip if enabled else self.tr(
                "Object detector: this point cloud has no Classification attribute"))

    def set_class_pipette_checked(self, checked: bool, mode: str = 'class') -> None:
        """The point cloud picker went on or left the map: the button of its mode follows, the others are up.

        Args:
            checked: Whether the picker is on the map.
            mode: ``'class'`` (the Identify button, held down), ``'value'`` (the value pipette button), ``'object'``
                or ``'similar'`` (the object detector button, both targets).
        """
        button = self._class_pipette_button()
        if button is not None:
            button.blockSignals(True)
            try:
                down = bool(checked) and mode == 'class'
                if button.isCheckable():
                    button.setChecked(down)
                else:
                    button.setDown(down)
            finally:
                button.blockSignals(False)
        for name, modes in (('pushButton_checkable_exploring_point_cloud_value_pipette', ('value',)),
                            (PC_OBJECT_BUTTON, ('object', 'similar'))):
            tool = self._tools.get(name)
            if tool is not None:
                tool.blockSignals(True)
                try:
                    tool.setChecked(bool(checked) and mode in modes)
                finally:
                    tool.blockSignals(False)

    def _on_value_pipette_toggled(self, checked: bool) -> None:
        self._controller._on_value_pick_toggled(checked)

    # === Point cloud: object detector (CLASSES) ===

    def _on_pc_object_toggled(self, checked: bool) -> None:
        self._controller._on_object_pick_toggled(checked)

    def _object_target_menu(self, parent: Any) -> Any:
        """Menu of the two targets of the detector (one checked), shared by its button and the "more" menu."""
        from qgis.PyQt.QtWidgets import QMenu
        try:
            from qgis.PyQt.QtGui import QActionGroup
        except ImportError:  # Qt5: QActionGroup is in QtWidgets
            from qgis.PyQt.QtWidgets import QActionGroup
        panel = getattr(self._controller, '_pc_panel', None)
        current = panel.object_target() if panel is not None and hasattr(panel, 'object_target') else 'object'
        menu = QMenu(self.tr("Object detector"), parent)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for key, label in (('object', self.tr("Clicked object")), ('similar_objects', self.tr("Similar objects"))):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == current)
            action.triggered.connect(lambda _checked=False, k=key: self._controller._on_point_cloud_object_target(k))
            group.addAction(action)
        return menu

    def _on_pc_object_context_menu(self, position: Any) -> None:
        button = self._tools.get(PC_OBJECT_BUTTON)
        if button is None:
            return
        menu = self._object_target_menu(button)
        from ..widgets.bubble_menu import CURSOR, bubble
        bubble(menu, CURSOR)  # the bubble of the menus of FilterMate, opened at the pointer
        delete_when_closed(menu)
        menu.exec(button.mapToGlobal(position))

    def zone_tool_on(self) -> bool:
        """Whether the Zone tool (the shapes of the QGIS selection tools) is the current map tool."""
        canvas = self._canvas()
        if canvas is None:
            return False
        return bool(self._pc_zone_tool is not None and canvas.mapTool() is self._pc_zone_tool)

    def stop_zone_tool(self) -> None:
        """Take the Zone tool off the map (its buttons follow)."""
        self._stop_pc_zone_tool()
        self._sync_zone_buttons(False)

    # === Point cloud: zone (the shapes of the QGIS selection tools) ===

    def _on_pc_zone_toggled(self, checked: bool) -> None:
        """Put the shared coverage shape tool on the map, or take it off."""
        if checked:
            self._start_pc_zone_tool()
            self._sync_zone_buttons(True)
            panel = getattr(self._controller, '_pc_panel', None)
            if self._strip_kind == 'point_cloud' and panel is not None and hasattr(panel, 'show_zone_active'):
                panel.show_zone_active()  # R2: the tool makes ATTRIBUTES the active group
        else:
            self._stop_pc_zone_tool()
            self._sync_zone_buttons(False)

    def _start_pc_zone_tool(self) -> None:
        canvas = self._canvas()
        if canvas is None:
            return
        try:
            from ..tools.zone_tools import ShapeZoneTool
        except ImportError:
            return
        color = ZONE_COLORS.get(self._strip_kind, ZONE_COLORS['point_cloud'])
        if self._pc_zone_tool is None:
            self._pc_zone_tool = ShapeZoneTool(canvas, self._pc_zone_shape, color)
            self._pc_zone_tool.zoneDrawn.connect(self._on_zone_shape_drawn)
            self._pc_zone_tool.deactivated.connect(self._on_pc_zone_tool_deactivated)
        else:
            self._pc_zone_tool.set_shape(self._pc_zone_shape)
            self._pc_zone_tool.set_color(color)
        current = canvas.mapTool()
        if current is self._pc_zone_tool:
            return
        controller = self._controller
        segmentation = getattr(controller, '_segmentation', None)
        if current is not None and current is getattr(controller, '_class_tool', None):
            # Take over the tool the picker would have restored: never restore the picker itself.
            current, controller._previous_class_map_tool = controller._previous_class_map_tool, None
        elif current is not None and current is getattr(controller, '_pixel_tool', None):
            current, controller._previous_map_tool = controller._previous_map_tool, None
        elif current is not None and segmentation is not None and current is segmentation.tool:
            current, segmentation._previous_tool = segmentation._previous_tool, None  # nor SAM's tool
        self._pc_zone_previous_tool = current
        canvas.setMapTool(self._pc_zone_tool)

    def _stop_pc_zone_tool(self) -> None:
        canvas = self._canvas()
        if canvas is None or self._pc_zone_tool is None or canvas.mapTool() is not self._pc_zone_tool:
            self._pc_zone_previous_tool = None
            return
        previous, self._pc_zone_previous_tool = self._pc_zone_previous_tool, None
        try:
            if previous is not None and previous is not self._pc_zone_tool:
                canvas.setMapTool(previous)
                return
        except RuntimeError:
            pass  # the previous tool was deleted (plugin unloaded)
        canvas.unsetMapTool(self._pc_zone_tool)

    def _on_pc_zone_tool_deactivated(self) -> None:
        """Another map tool took over: the buttons follow, and that tool inherits ours."""
        controller = self._controller
        # A picker or SAM that just remembered the zone tool gets the tool before ours: given back, the zone tool
        # would come back without its button (or, with the dock closed, no tool at all).
        for holder, name in ((controller, '_previous_map_tool'), (controller, '_previous_class_map_tool'),
                             (getattr(controller, '_segmentation', None), '_previous_tool')):
            if holder is not None and getattr(holder, name, None) is self._pc_zone_tool:
                setattr(holder, name, self._pc_zone_previous_tool)
        self._pc_zone_previous_tool = None
        self._sync_zone_buttons(False)

    def set_pc_zone_shape(self, shape: str) -> None:
        """Shape the Zone tool draws next: ``rectangle``, ``polygon``, ``freehand`` or ``radius``."""
        from ..tools.zone_tools import SHAPES
        if shape not in SHAPES:
            return
        self._pc_zone_shape = shape
        if self._pc_zone_tool is not None:
            self._pc_zone_tool.set_shape(shape)

    def pc_zone_shape(self) -> str:
        return self._pc_zone_shape

    def _zone_shape_menu(self, parent: Any) -> Any:
        """Menu of the four shapes (one checked), shared by the Zone button and the "more" menu."""
        from qgis.PyQt.QtWidgets import QMenu
        try:
            from qgis.PyQt.QtGui import QActionGroup
        except ImportError:  # Qt5: QActionGroup is in QtWidgets
            from qgis.PyQt.QtWidgets import QActionGroup
        menu = QMenu(self.tr("Zone shape"), parent)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for key, label in (('rectangle', self.tr("Rectangle")), ('polygon', self.tr("Polygon")),
                           ('freehand', self.tr("Freehand")), ('radius', self.tr("Radius"))):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == self._pc_zone_shape)
            action.triggered.connect(lambda _checked=False, k=key: self.set_pc_zone_shape(k))
            group.addAction(action)
        return menu

    def _on_pc_zone_context_menu(self, position: Any, name: str = 'pushButton_checkable_exploring_point_cloud_zone') -> None:
        button = self._tools.get(name)
        if button is None:
            return
        menu = self._zone_shape_menu(button)
        from ..widgets.bubble_menu import CURSOR, bubble
        bubble(menu, CURSOR)  # the bubble of the menus of FilterMate, opened at the pointer
        delete_when_closed(menu)
        menu.exec(button.mapToGlobal(position))

    def _sync_zone_buttons(self, checked: bool) -> None:
        for name in ZONE_BUTTONS:
            button = self._tools.get(name)
            if button is not None and button.isChecked() != checked:
                button.blockSignals(True)
                try:
                    button.setChecked(checked)
                finally:
                    button.blockSignals(False)
        self._set_zone_indicator(checked, self.layout_hidden_tools(self._rail_kind))

    def _set_zone_indicator(self, checked: bool, hidden) -> None:
        # A zone started from More needs an active indicator when the zone button is hidden.
        more = self._tools.get(f'pushButton_exploring_{self._rail_kind}_more')
        if more is not None and hasattr(more, 'setDown'):
            more.setDown(bool(checked) and 'zone' in hidden)

    def _on_zone_shape_drawn(self, geometry: Any) -> None:
        """A shape drawn on the map cuts raster pixels or filters the point cloud in X / Y."""
        if geometry is None or geometry.isEmpty():
            return
        if self._strip_kind == 'point_cloud':
            self._on_point_cloud_zone_drawn(geometry)
        elif self._strip_kind == 'raster':
            self._on_raster_zone_drawn(geometry)

    def _shape_in_layer_crs(self, geometry: Any, layer: Any) -> Any:
        """The canvas shape in the CRS of ``layer`` (the shape itself when it cannot be reprojected)."""
        try:
            from qgis.core import QgsCoordinateTransform, QgsGeometry, QgsProject
            shape = QgsGeometry(geometry)
            transform = QgsCoordinateTransform(self._canvas().mapSettings().destinationCrs(), layer.crs(),
                                               QgsProject.instance())
            shape.transform(transform)
            return shape
        except Exception as exc:
            logger.debug(f"[FM5] zone not reprojected to the layer CRS: {exc}")
            return geometry

    def _on_raster_zone_drawn(self, geometry: Any) -> None:
        """The shape cuts the selected pixels (its box gives the statistics of the zone)."""
        controller = self._controller
        layer, panel = controller.active_layer, controller._raster_panel
        if layer is None or panel is None:
            return
        shape = self._shape_in_layer_crs(geometry, layer)
        if hasattr(panel, 'set_zone_shape'):
            panel.set_zone_shape(shape.asWkt(6))
        self._on_zone_drawn(geometry.boundingBox())

    # === Vector: the tools follow the group (R1) and the "more" menu ===

    def _on_vector_selection_clicked(self, checked: bool) -> None:
        """An explicit click arms selection. Programmatic checks only synchronize the layer."""
        if self._rail_kind != 'vector':
            return  # the shared button is Preview on coverage layers
        if checked:
            self._select_with_qgis(ACTION_SELECT_RECTANGLE, mode=True, map_tool=True)
        else:
            self._stop_vector_selection()

    def _stop_vector_selection(self) -> None:
        tool, previous = self._vector_select_tool, self._vector_previous_tool
        self._vector_select_tool = self._vector_previous_tool = self._vector_select_layer_id = None
        self._vector_select_action = None
        if tool is None:
            return
        canvas = self._canvas()
        if canvas is None or canvas.mapTool() is not tool:
            return
        if previous is not None:
            try:
                canvas.setMapTool(previous)
                return
            except RuntimeError:
                pass  # the previous tool was deleted
        canvas.unsetMapTool(tool)

    def sync_vector_tools(self, groupbox: Optional[str]) -> None:
        """R1 on the vector rail: Link and the similar features tool belong to the single / multiple selections.

        Outside them (custom selection) Link is disabled, its checked state kept (the link is a
        property of the layer that resumes with one of its groups). "Select" is shared by the three groups (in the custom one it selects
        the features of the expression on the map).
        """
        from .selection_modes import tool_available
        link = getattr(self.dockwidget, VECTOR_LINK_BUTTON, None)
        if link is not None:
            if self._vector_link_tip is None:
                self._vector_link_tip = link.toolTip()
            available = tool_available('vector', groupbox, VECTOR_LINK_BUTTON)
            link.setEnabled(available)
            if available:
                link.setToolTip(self._vector_link_tip)
            else:
                link.setToolTip(self.tr("The link follows the single and multiple selections: make one of them "
                                        "the active group first"))

    def _show_vector_more_menu(self, *_args) -> None:
        """The QGIS selection tools and actions, from the rail; a tool puts the "Select" mode on (R2)."""
        from qgis.PyQt.QtWidgets import QMenu
        button = self._tools.get('pushButton_exploring_vector_more')
        if button is None:
            return
        menu = QMenu(button)
        tools = QMenu(self.tr("Select on the map"), menu)
        labels = {'rectangle': self.tr("Rectangle"), 'polygon': self.tr("Polygon"),
                  'freehand': self.tr("Freehand"), 'radius': self.tr("Radius")}
        for key, names in VECTOR_SELECT_TOOLS:
            action = tools.addAction(labels[key])
            action.setEnabled(self._main_window_action(names) is not None)
            action.triggered.connect(lambda _checked=False, n=names: self._select_with_qgis(n, mode=True, map_tool=True))
        menu.addMenu(tools)
        for text, names, mode in ((self.tr("Select by expression…"), ACTION_SELECT_BY_EXPRESSION, True),
                                  (self.tr("Invert the selection"), ACTION_INVERT_SELECTION, False),
                                  (self.tr("Clear the selection"), ACTION_DESELECT_ALL, False)):
            action = menu.addAction(text)
            action.setEnabled(self._main_window_action(names) is not None)
            action.triggered.connect(lambda _checked=False, n=names, m=mode: self._select_with_qgis(n, mode=m))
        self._append_modes(menu)
        menu.addSeparator()
        table = menu.addAction(self.tr("Attribute table of the selection"))
        table.setEnabled(self._main_window_action(ACTION_OPEN_TABLE_SELECTED) is not None)
        table.triggered.connect(lambda _checked=False: self._select_with_qgis(ACTION_OPEN_TABLE_SELECTED, mode=False))
        self._popup(button, menu)

    def _append_modes(self, menu: Any) -> None:
        """The modes that left the rail (``modes_in_menu``): on or off, as their button."""
        from .exploring_tool_choice import BUTTONS, labels, tool_icon
        kind = self._rail_kind
        shown = [(key, self._tool_button(BUTTONS[kind][key])) for key in sorted(self.modes_in_menu(kind))]
        shown = [(key, button) for key, button in shown if button is not None]
        if shown:
            menu.addSeparator()
        for key, button in shown:
            action = menu.addAction(labels(kind)[key])
            action.setObjectName('action_exploring_mode_' + key)
            action.setCheckable(True)
            action.setChecked(button.isChecked())
            action.setEnabled(button.isEnabled())
            icon = tool_icon(kind, key)
            if icon is not None:
                action.setIcon(icon)
            action.triggered.connect(lambda _checked=False, pressed=button: pressed.click())

    def _select_with_qgis(self, names: Sequence[str], mode: bool, map_tool: bool = False) -> None:
        """Run a QGIS selection action on the current vector layer.

        Args:
            names: The action's object names (the first found is run).
            mode: Put the "Select" mode on first, so the selection made on the map reaches the
                panel (R2: the action makes its mode active).
            map_tool: The action takes over the canvas until the selection control is turned off.
        """
        dw = self.dockwidget
        action = self._main_window_action(names)
        layer = getattr(dw, 'current_layer', None)
        if action is None or layer is None or (map_tool and not layer.isSpatial()):
            return
        iface = self._controller._iface()
        if iface is not None:
            self._guarded(iface.setActiveLayer, layer)
        select = getattr(dw, VECTOR_SELECT_BUTTON, None)
        sync_available = select is not None and 'sync' not in self.hidden_tools('vector')
        if mode and sync_available and not select.isChecked():
            select.setChecked(True)  # sync first; only the explicit action below chooses a map tool
        canvas = self._canvas() if map_tool else None
        previous = canvas.mapTool() if canvas is not None else None
        action.trigger()
        current = canvas.mapTool() if canvas is not None else None
        if current is not None and current is not previous:
            if previous is not self._vector_select_tool or self._vector_select_tool is None:
                self._vector_previous_tool = previous
            self._vector_select_tool = current
            self._vector_select_layer_id = self._safe_id(layer)
        if current is not None and current is self._vector_select_tool:
            self._vector_select_action = tuple(names)

    # === More tools (menus of the "..." buttons) ===

    def _append_reset_action(self, menu: Any) -> None:
        """Reset in the More tools menu of every kind of layer, while its button is not on the rail."""
        from .exploring_tool_choice import RESET, labels, tool_icon
        reset = self._tool_button(RESET)
        if reset is None or 'reset' not in self.layout_hidden_tools(self._rail_kind):
            return  # pinned to the rail by the project: one Reset, not two
        menu.addSeparator()
        action = menu.addAction(labels(self._rail_kind)['reset'])
        action.setObjectName('action_exploring_reset')
        action.setEnabled(reset.isEnabled())
        icon = tool_icon(self._rail_kind, 'reset')
        if icon is not None:
            action.setIcon(icon)
        action.triggered.connect(lambda _checked=False: reset.click())

    def _popup(self, button: Any, menu: Any) -> None:
        self._append_reset_action(menu)
        from ..widgets.bubble_menu import bubble
        from .exploring_tool_choice import menu_title
        editor = getattr(self.dockwidget, '_fm_layout_editor', None)
        if editor is not None:
            menu.addSeparator()
            configure = menu.addAction(menu_title())
            configure.triggered.connect(editor.show_exploring_tools)
        bubble(menu, button)  # the bubble of the menus of FilterMate, its tail toward the button
        delete_when_closed(menu)
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))  # PyQt5 and PyQt6 both spell it exec

    def _show_raster_more_menu(self, *_args) -> None:
        """Zone selection, clearing and shape options for the current raster."""
        from qgis.PyQt.QtWidgets import QMenu
        button = self._tools.get('pushButton_exploring_raster_more')
        if button is None:
            return
        menu = QMenu(button)
        zone = menu.addAction(self.tr("Zone"))
        try:
            from ...filtermate_core.domain.source_capability import classify
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import classify
        layer = self._controller.active_layer
        raw_values = layer is not None and classify(layer.providerType(), layer.source(), is_raster=True).has_raw_values
        zone.setEnabled(raw_values or self.zone_tool_on())
        zone.setCheckable(True)
        zone.setChecked(self.zone_tool_on())
        zone.toggled.connect(self._on_zone_toggled)
        menu.addMenu(self._zone_shape_menu(menu))
        panel = self._controller._raster_panel
        clear = menu.addAction(self.tr("Clear the zone"))
        clear.setEnabled(bool(panel is not None and hasattr(panel, 'zone_wkt') and panel.zone_wkt()))
        clear.triggered.connect(self._clear_raster_zone)
        self._popup(button, menu)

    def _clear_raster_zone(self, *_args) -> None:
        panel = self._controller._raster_panel
        if panel is not None:
            panel.clear_zone()

    def _show_point_cloud_more_menu(self, *_args) -> None:
        """The target of the object detector, the zone shape, then the QGIS elevation profile and 3D view."""
        from qgis.PyQt.QtWidgets import QMenu
        button = self._tools.get('pushButton_exploring_point_cloud_more')
        if button is None:
            return
        menu = QMenu(button)
        hidden = self.hidden_tools('point_cloud')
        if 'object' not in hidden:  # the detector put on by its target would have no button to show it down
            menu.addMenu(self._object_target_menu(menu))
        zone = menu.addAction(self.tr("Zone"))
        zone.setCheckable(True)
        zone.setChecked(self.zone_tool_on())
        zone.toggled.connect(self._on_pc_zone_toggled)
        menu.addMenu(self._zone_shape_menu(menu))
        menu.addSeparator()
        for text, names, slot in ((self.tr("Elevation profile"), ACTION_ELEVATION_PROFILE, self._open_elevation_profile),
                                  (self.tr("3D view"), ACTION_NEW_3D_VIEW, self._open_3d_view)):
            action = menu.addAction(text)
            action.setEnabled(self._main_window_action(names) is not None)
            action.triggered.connect(slot)
        self._popup(button, menu)

    # === Raster: colour pipette ===

    # Putting a pipette off does not choose a target: the button that shows the tool down may be one lent by another
    # target (the button of that target is hidden), and its release must not change what the panel picks.
    def _on_pipette_toggled(self, checked: bool) -> None:
        self._controller._on_color_pick_toggled(checked, 'similar' if checked else None)

    def _on_detector_toggled(self, checked: bool) -> None:
        self._controller._on_color_pick_toggled(checked, 'object' if checked else None)

    def _on_similar_toggled(self, checked: bool) -> None:
        self._controller._on_color_pick_toggled(checked, 'similar_objects' if checked else None)

    PIPETTE_BUTTONS = {
        'similar': 'pushButton_checkable_exploring_raster_pipette',
        'object': 'pushButton_checkable_exploring_raster_detector',
        'similar_objects': 'pushButton_checkable_exploring_raster_similar',
    }

    def set_pipette_checked(self, checked: bool, target: str = 'similar') -> None:
        """The pixel picker went on or left the map: the pipette or the detector button follows, the other one is up.

        Args:
            checked: Whether the tool is on the map.
            target: ``'similar'`` (the pipette button) or ``'object'`` (the detector button).
        """
        # The segmentation has no button of its own: no pipette of the rail shows down for it.
        wanted = None if target == 'segment' else self.PIPETTE_BUTTONS.get(target, self.PIPETTE_BUTTONS['similar'])
        if wanted is not None and self._rail_kind == 'raster':
            # The button of the target is hidden: the tool shows down on one the user kept (R4), if any.
            gone = self._hidden_button_names()
            wanted = wanted if wanted not in gone else next(
                (name for name in self.PIPETTE_BUTTONS.values() if name not in gone), wanted)
        for name in self.PIPETTE_BUTTONS.values():
            button = self._tools.get(name)
            if button is None:
                continue
            button.blockSignals(True)
            try:
                button.setChecked(bool(checked) and name == wanted)
            finally:
                button.blockSignals(False)

    def _on_panel_target_changed(self, target: str) -> None:
        """The user changed the target in the PIPETTE group: the rail shows the matching tool down (R4)."""
        if getattr(self._controller, '_color_pick', False):
            self.set_pipette_checked(True, target)

    def _canvas(self):
        iface = self._controller._iface()
        return iface.mapCanvas() if iface is not None else None

    # === Raster: range linked to the layer style ===

    def _on_link_toggled(self, checked: bool) -> None:
        panel = self._controller._raster_panel
        if panel is None:
            return
        if checked:
            if not self._link_connected:
                panel.selectionChanged.connect(self._apply_link)
                self._link_connected = True
            self._apply_link()
        else:
            if self._link_connected:
                try:
                    panel.selectionChanged.disconnect(self._apply_link)
                except (TypeError, RuntimeError):
                    pass
                self._link_connected = False
            self._unlink_style()

    def _link_range(self) -> Tuple[Optional[float], Optional[float]]:
        """Range of the panel, an open side replaced by the band minimum / maximum."""
        panel = self._controller._raster_panel
        selection = panel.selection() if panel is not None else None
        low, high = panel._data_bounds() if panel is not None else (None, None)
        if selection is not None and getattr(selection.mode, 'value', '') == 'range':
            low = selection.minimum if selection.minimum is not None else low
            high = selection.maximum if selection.maximum is not None else high
        return low, high

    def _apply_link(self, *_args) -> None:
        layer, panel = self._controller.active_layer, self._controller._raster_panel
        if layer is None or panel is None:
            return
        from ...adapters.qgis.coverage_layers.raster_adapter import link_range_to_style
        if panel.current_derivative().is_terrain:
            self._unlink_style()  # the range is in slope / aspect units, not in those of the style
            return
        selection = panel.selection()
        mode = getattr(getattr(panel, 'active_mode', lambda: None)(), 'value', '')
        if getattr(selection, 'segments', ()):
            return  # polygons have no range either
        if (selection is not None and getattr(selection.mode, 'value', '') != 'range') or (selection is None and mode == 'pipette'):
            # A colour, a class or an expression has no range: the current stretch stays as it is
            # (stretching over the whole data would undo the user's contrast for nothing).
            return
        low, high = self._link_range()
        try:
            if self._linked_layer_id not in (None, layer.id()):
                self._unlink_style()  # one linked raster at a time
            self._linked_layer_id = layer.id()
            if not link_range_to_style(layer, panel.current_band(), low, high):
                self._link_refused()
        except RuntimeError:
            pass

    def _link_refused(self) -> None:
        """The style has no single band range on the band of the panel: say so, the button comes up."""
        logger.debug("[FM5] this raster style has no single band range to link")
        button = self._tools.get('pushButton_checkable_exploring_raster_link')
        if button is not None and button.isChecked():
            button.setChecked(False)  # runs the toggled slot: disconnected, a previous link given back
        iface = self._controller._iface()
        if iface is not None:
            iface.messageBar().pushInfo("FilterMate", self.tr(
                "The style cannot follow the range: it needs a single band grey or pseudocolor style "
                "on the band of the panel"))

    def _unlink_style(self) -> None:
        """Give the linked raster its style back: the layer that was linked, which is no longer
        the active one when the controller has already moved to the next layer."""
        layer_id, self._linked_layer_id = self._linked_layer_id, None
        layer = self._controller._map_layer(layer_id) if layer_id is not None else None
        if layer is None:
            return
        from ...adapters.qgis.coverage_layers.raster_adapter import unlink_range_from_style
        try:
            unlink_range_from_style(layer)
        except RuntimeError:
            pass

    @staticmethod
    def _unlink_all_styles() -> None:
        from ...adapters.qgis.coverage_layers.raster_adapter import unlink_all_styles
        unlink_all_styles()

    # === Raster: statistics of a rectangle ===

    def _on_zone_toggled(self, checked: bool) -> None:
        """The raster Zone (menu of the rail): the shared Zone tool, its shape cuts the selected pixels."""
        self._on_pc_zone_toggled(checked)

    def _release_zone_tool(self) -> None:
        tool, self._pc_zone_tool = self._pc_zone_tool, None
        if tool is None:
            return
        canvas = self._canvas()
        try:
            if canvas is not None and canvas.mapTool() is tool:
                canvas.unsetMapTool(tool)
        except RuntimeError:
            pass
        for signal, slot in ((tool.zoneDrawn, self._on_zone_shape_drawn),
                             (tool.deactivated, self._on_pc_zone_tool_deactivated)):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        tool.deleteLater()

    def _on_zone_drawn(self, extent: Any) -> None:
        controller = self._controller
        layer, panel = controller.active_layer, controller._raster_panel
        if layer is None or panel is None or extent is None or extent.isEmpty():
            return
        try:
            from qgis.core import QgsCoordinateTransform, QgsProject
            from ...adapters.qgis.coverage_layers.raster_adapter import band_statistics
            canvas = self._canvas()
            transform = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), layer.crs(), QgsProject.instance())
            rect = transform.transformBoundingBox(extent).intersect(layer.extent())
            if rect.isEmpty():
                panel.set_zone_statistics(None, None)
                return
            base = controller._base_raster(layer)
            from ...filtermate_core.domain.source_capability import classify
            capability = classify(base.providerType(), base.source(), is_raster=True) if base is not None else None
            if capability is None or capability.is_remote or capability.provider_key == 'postgresraster':
                return
            rect = rect.intersect(base.extent())
            if rect.isEmpty():
                panel.set_zone_statistics(None, None)
                return
            band = panel.current_band()
            if panel.current_derivative().is_terrain:
                from ...adapters.qgis.coverage_layers.raster_adapter import derivative_zone_statistics
                found = derivative_zone_statistics(base, band, rect, panel.current_derivative(), ZONE_SAMPLE_SIZE)
                if found is None:
                    panel.set_zone_statistics(None, None)
                else:
                    panel.set_zone_statistics(*found)
                return
            stats = band_statistics(base.dataProvider(), band, rect, ZONE_SAMPLE_SIZE)
        except Exception as exc:
            logger.debug(f"[FM5] statistics of the rectangle unreadable: {exc}")
            return
        if stats.minimumValue > stats.maximumValue:
            panel.set_zone_statistics(None, None)
            return
        width = base.width() or 0
        height = base.height() or 0
        size_x = base.extent().width() / width if width else 0.0
        size_y = base.extent().height() / height if height else 0.0
        pixels = zone_pixel_estimate(rect.width(), rect.height(), size_x, size_y)
        count = int(stats.elementCount) if pixels is not None and pixels <= ZONE_SAMPLE_SIZE else None
        panel.set_zone_statistics(float(stats.minimumValue), float(stats.maximumValue), float(stats.mean), count)

    def _on_point_cloud_zone_drawn(self, geometry: Any) -> None:
        """A shape drawn on a point cloud: its X / Y box in ATTRIBUTES, the shape kept for the targets (layer CRS)."""
        controller = self._controller
        layer, panel = controller.active_layer, getattr(controller, '_pc_panel', None)
        if layer is None or panel is None or geometry is None or geometry.isEmpty():
            return
        try:
            from qgis.core import QgsCoordinateTransform, QgsGeometry, QgsProject
            canvas = self._canvas()
            shape = QgsGeometry(geometry)
            transform = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), layer.crs(), QgsProject.instance())
            shape.transform(transform)
        except Exception as exc:
            logger.debug(f"[FM5] zone not reprojected to the point cloud CRS: {exc}")
            shape = geometry
        rect = shape.boundingBox()
        if not panel.add_zone_conditions(rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum(),
                                         shape.asWkt(6)):
            iface = controller._iface()
            try:
                iface.messageBar().pushInfo("FilterMate", self.tr("This point cloud has no X / Y attribute to filter on"))
            except (AttributeError, RuntimeError):
                pass

    # === Point cloud: profile and 3D view ===

    def _main_window_action(self, names: Sequence[str]) -> Any:
        iface = self._controller._iface()
        if iface is None:
            return None
        try:
            from qgis.PyQt.QtGui import QAction
        except ImportError:  # QGIS < 3.34.2 (Qt5): QAction is in QtWidgets
            from qgis.PyQt.QtWidgets import QAction
        for name in names:
            try:
                action = iface.mainWindow().findChild(QAction, name)
            except Exception:
                action = None
            if action is not None:
                return action
        return None

    def _tools_enabled_by_action(self, kind: str) -> None:
        from .exploring_tool_choice import SHORTCUTS, VECTOR_SHORTCUTS
        if kind == 'vector':
            actions = [(VECTOR_SHORTCUTS[key], names) for key, names, _, _ in VECTOR_SHORTCUT_ACTIONS]
        else:
            point_cloud = SHORTCUTS['point_cloud']
            actions = [(point_cloud['profile'], ACTION_ELEVATION_PROFILE), (point_cloud['view_3d'], ACTION_NEW_3D_VIEW)]
        for name, action_name in actions:
            button = self._tools.get(name)
            if button is not None:
                button.setEnabled(self._main_window_action(action_name) is not None)

    def _trigger(self, action_names: Sequence[str]) -> None:
        action = self._main_window_action(action_names)
        if action is None:
            logger.info(f"[FM5] QGIS action {' / '.join(action_names)} not available in this version")
            return
        layer = self._controller.active_layer
        iface = self._controller._iface()
        try:
            if layer is not None and iface is not None:
                iface.setActiveLayer(layer)
            action.trigger()
        except Exception as exc:
            logger.debug(f"[FM5] QGIS action {action.objectName()} failed: {exc}")

    def _open_elevation_profile(self, *_args) -> None:
        self._trigger(ACTION_ELEVATION_PROFILE)

    def _open_3d_view(self, *_args) -> None:
        self._trigger(ACTION_NEW_3D_VIEW)
