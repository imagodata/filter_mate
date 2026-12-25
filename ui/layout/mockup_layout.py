# -*- coding: utf-8 -*-
"""
Layout changes of the FilterMate 5 design (mockup), applied once after setupUi.

* EXPLORING: the tools sit beside the scroll area, one under the other from the top, without a band
  behind them: they stay in view while the groups scroll.
* Section headers (FILTERING, EXPORTING, CONFIGURATION) get the mockup height.
* One spacing scale (``SPACING`` in ``ui/styles/mockup_design.py``, also used by mockup.qss):
  every block between the same edges and 8 px apart, 6 px between two widgets (rows, fields,
  groups, rail and widgets), 8 px inside a group, 34 px title bands (section headers, collapsed
  groups).
* FILTERING / EXPORTING rows one gap apart at the top of the section, or spread over its height
  (``APP.DOCKWIDGET.SECTION_HEIGHT``, :func:`lay_out_rows`); each key button centred on its row
  (:class:`_ColumnAligner`); the right margin only beside a scroll bar (:class:`_ScrollBarMargin`).
* FILTERING, buffer: the buffer type and the segment count join the buffer
  value row (``25,00 m | Round | 5``). The emptied row and its spacer leave the
  values column, the buffer type button and its spacer leave the buttons
  column, so the two columns stay aligned row by row. The buffer type follows
  the buffer button: one switch, as in the mockup.
"""
import logging
import os
from typing import Any

try:
    from qgis.PyQt.QtCore import QEvent, QObject
except ImportError:  # pragma: no cover - unit tests without Qt
    QEvent = QObject = None

from ..styles.mockup_design import HEADER_BADGE_HEIGHT, SPACING

logger = logging.getLogger(__name__)

EDGE = SPACING['fm_edge']      # dock edge -> every block
BLOCK = SPACING['fm_block']    # between two blocks
GAP = SPACING['fm_gap']        # between two widgets
INSET = SPACING['fm_inset']    # group border -> its widgets (mockup.qss padding)
BAND = SPACING['fm_band']      # section header / collapsed group height
DOCK_MARGIN = 2                # dockWidgetContents layout margin, part of EDGE
QWIDGETSIZE_MAX = 16777215

# A background keeps the size of the grip in a handle of any height; an image is stretched to it (26 px with the chain).
# The grip is a hairline across the handle with a short bar at its middle (the image is far wider than a dock, and
# centred): the chain stands on that middle, over the bar, the line going on at each side of it.
# No grip on a handle turned off: one half only is open, there is nothing to share.
_SPLITTER_SHEET = (
    "QSplitter::handle:vertical {{ margin: 0px 12px; background-color: transparent; image: none; }}"
    "QSplitter::handle:vertical:enabled {{ background-image: url({grip}); background-repeat: no-repeat;"
    " background-position: center; }}"
    "QSplitter::handle:vertical:enabled:hover, QSplitter::handle:vertical:enabled:pressed"
    " {{ background-image: url({hover}); }}"
)
# Where the chain stands (ui/widgets/chain_button.py), the line stays on a handle turned off, at each side of it:
# over a panel that opens without another one, the chain floated alone between the band and the panel (2026-12-18).
_SPLITTER_LINE = (
    "QSplitter::handle:vertical:disabled {{ background-image: url({grip}); background-repeat: no-repeat;"
    " background-position: center; }}"
)
HANDLE_LINED = "fm_handle_lined"  # the property of the splitter that says its handle holds the chain


def _style_file(name: str) -> str:
    """Path of a file of resources/styles, with forward slashes for a stylesheet url()."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(root, 'resources', 'styles', name).replace('\\', '/')


BUFFER_TYPE_MAX_WIDTH = 110
SEGMENTS_MAX_WIDTH = 64


def _remove_spacer(layout: Any, name_hint: str, index_hint: int) -> bool:
    """Take the spacer at ``index_hint`` out of ``layout`` (spacers have no object name)."""
    if layout is None or not 0 <= index_hint < layout.count():
        return False
    item = layout.itemAt(index_hint)
    if item is None or item.spacerItem() is None:
        logger.debug(f"mockup layout: no spacer at {name_hint}")
        return False
    layout.takeAt(index_hint)
    return True


def _index_of_layout(parent: Any, child: Any) -> int:
    for index in range(parent.count()):
        if parent.itemAt(index).layout() is child:
            return index
    return -1


def merge_buffer_rows(dw: Any) -> bool:
    """Buffer type and segments on the buffer value row; True when done."""
    values = getattr(dw, 'verticalLayout_filtering_values', None)
    value_row = getattr(dw, 'horizontalLayout_filtering_values_buttons', None)
    type_row = getattr(dw, 'horizontalLayout_filtering_buffer_type_segments', None)
    combo = getattr(dw, 'comboBox_filtering_buffer_type', None)
    segments = getattr(dw, 'mQgsSpinBox_filtering_buffer_segments', None)
    keys = getattr(dw, 'verticalLayout_filtering_keys', None)
    value_button = getattr(dw, 'pushButton_checkable_filtering_buffer_value', None)
    type_button = getattr(dw, 'pushButton_checkable_filtering_buffer_type', None)
    if None in (values, value_row, type_row, combo, segments, keys, value_button, type_button):
        return False
    if dw.property('fm_buffer_rows_merged'):
        return True
    type_index = _index_of_layout(values, type_row)
    if type_index < 0:
        return False

    # Values column: widgets onto the value row, then the empty row and the spacer above it go.
    for widget, max_width in ((combo, BUFFER_TYPE_MAX_WIDTH), (segments, SEGMENTS_MAX_WIDTH)):
        type_row.removeWidget(widget)
        widget.setMaximumWidth(max_width)
        value_row.addWidget(widget)
    # The data-defined override button goes last: the row starts with the value, like the others.
    override = getattr(dw, 'mPropertyOverrideButton_filtering_buffer_value_property', None)
    if override is not None and value_row.indexOf(override) >= 0:
        value_row.removeWidget(override)
        value_row.addWidget(override)
    values.takeAt(type_index)
    _remove_spacer(values, 'verticalSpacer_filtering_values_buttons_bottom1', type_index - 1)

    # Buttons column: the buffer type button and the spacer above it go too.
    button_index = keys.indexOf(type_button)
    if button_index >= 0:
        keys.takeAt(button_index)
        type_button.setVisible(False)
        _remove_spacer(keys, 'verticalSpacer_filtering_keys_field_bottom', button_index - 1)

    link_buffer_type_to_value(value_button, type_button, combo, segments)
    dw.setProperty('fm_buffer_rows_merged', True)
    return True


def link_buffer_type_to_value(value_button: Any, type_button: Any, combo: Any, segments: Any = None) -> None:
    """The hidden buffer type switch follows the buffer value row (FilterMate 5 design).

    It follows the value switch, and (2026-10-17) it is turned on when the
    type or the segment count is changed while a buffer is active: the type
    shown on the row is the type applied. ``has_buffer_type`` used to stay
    False after a layer change (signals blocked), and Flat / Square buffers
    came out Round. The filter task applies the type whenever a buffer is
    active anyway (SourceSubsetBufferBuilder._extract_buffer_type); this keeps
    the stored flag, the favorites and the history consistent with it.
    """
    def follow(checked: bool) -> None:
        if type_button.isChecked() != checked:
            type_button.setChecked(checked)

    def type_changed(*_args) -> None:
        if value_button.isChecked() and not type_button.isChecked():
            type_button.setChecked(True)

    value_button.toggled.connect(follow)
    combo.currentIndexChanged.connect(type_changed)
    if segments is not None and hasattr(segments, 'valueChanged'):
        segments.valueChanged.connect(type_changed)


TOOL_GAP = 2  # px between two tools of EXPLORING


# One order for the EXPLORING rail of the three layer kinds (2026-10-26), a kind showing only its own buttons:
# the view of the selection first (zoom, then the eye: the map selection kept in sync on a vector layer, the
# preview on a raster or a point cloud), then the tools clicked on the map, from the point to the area (pick,
# object, similar objects, value pipette, zone), then the link, the "more" menu and the reset. Zoom and the eye
# are always the first two buttons, the menu and the reset the last two, and the Identify button (class pipette
# of a point cloud) is third on a vector layer and on a point cloud alike.
RAIL_ORDER = (
    'pushButton_exploring_zoom',
    'pushButton_checkable_exploring_selecting',
    'pushButton_exploring_identify',
    'pushButton_checkable_exploring_tracking',
    'pushButton_checkable_exploring_raster_pipette',
    'pushButton_checkable_exploring_raster_detector',
    'pushButton_checkable_exploring_point_cloud_object',
    'pushButton_checkable_exploring_raster_similar',
    'pushButton_checkable_exploring_point_cloud_value_pipette',
    'pushButton_checkable_exploring_raster_zone',
    'pushButton_checkable_exploring_point_cloud_zone',
    'pushButton_checkable_exploring_linking_widgets',
    'pushButton_checkable_exploring_raster_link',
    'pushButton_exploring_vector_more',
    'pushButton_exploring_raster_more',
    'pushButton_exploring_point_cloud_more',
    'pushButton_exploring_point_cloud_profile',
    'pushButton_exploring_point_cloud_3d',
    'pushButton_exploring_reset_layer_properties',
)
_RAIL_RANK = {name: rank for rank, name in enumerate(RAIL_ORDER)}


def rail_rank(names) -> list:
    """Indexes of ``names`` (rail buttons in layout order) sorted by :data:`RAIL_ORDER`.

    A button not listed keeps its place relative to its neighbours, before the "more" menus.
    """
    unlisted = _RAIL_RANK['pushButton_exploring_vector_more'] - 0.5
    return sorted(range(len(names)), key=lambda index: (_RAIL_RANK.get(names[index], unlisted), index))


def rail_floor(button_heights, gap: int) -> int:
    """Height under which the rail buttons would overlap: the shown buttons, one gap between two."""
    heights = [int(h) for h in button_heights]
    return sum(heights) + gap * (len(heights) - 1) if heights else 0


def rail_width(rail: Any) -> int:
    """Width the rail really takes: a scroll area keeps its widget at the larger of these two.

    ``minimumSizeHint`` alone is the width of the buttons, and ignores the minimum width of the display profile (56 px
    from 1920 x 1080 up until 5.1.5): the scroll area cut the rail, and the centred icons, on the right.
    """
    return max(rail.minimumWidth(), rail.minimumSizeHint().width())


COMPACT_BUTTON_MIN = 22  # a rail button never goes under this (16 px icon with a margin)


def compact_height(available: int, count: int, gap: int, natural: int) -> int:
    """Height of the rail buttons for the band height ``available``: natural when it fits, else compacted.

    A vector layer with eight tools and collapsed groups gives the rail a 260 px band for
    342 px of buttons (2026-10-18): rather than overlapping, or forcing EXPLORING taller (the
    splitter could no longer shrink it), the buttons share the band with one gap between two,
    never under :data:`COMPACT_BUTTON_MIN`.
    """
    if count <= 0:
        return natural
    if rail_floor([natural] * count, gap) <= available:
        return natural
    return max(COMPACT_BUTTON_MIN, min(natural, (available - gap * (count - 1)) // count))


class _RailPacker(QObject if QObject is not None else object):
    """Keeps the EXPLORING tools one under the other from the top, in their order, ``TOOL_GAP`` apart.

    Until 5.1.5 they were spread over the height of a grey band. The band went (asked on 16/12/2026: the buttons
    alone, as in the mockup), and so did the reason to spread them. Built again when a button is shown, hidden or
    added (raster / point cloud tools of ``coverage_dock_extras``, tracking and linking hidden).
    """

    def __init__(self, rail: Any, layout: Any, dw: Any = None) -> None:
        super().__init__(rail)
        self._layout = layout
        self._dw = dw
        self._state = None
        self._watched = set()
        self._watched_bands = set()
        self._pending = False
        rail.installEventFilter(self)
        self.pack()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        try:
            if event.type() in (QEvent.Type.ShowToParent, QEvent.Type.HideToParent,
                                QEvent.Type.ChildAdded, QEvent.Type.LayoutRequest):
                self._schedule()
            elif event.type() == QEvent.Type.Resize and (watched is self.parent() or watched is self._band()):
                self._follow_rail_width()
                self._fit()  # the band changed: the buttons fit it (compact or natural)
        except RuntimeError:
            pass  # plugin closing
        return False

    def _band(self):
        """The viewport of the scroll area holding the rail, None before rail_outside_scroll."""
        viewport = self.parent().parentWidget() if self.parent() is not None else None
        return viewport if viewport is not None and viewport.objectName() == 'qt_scrollarea_viewport' else None

    def _follow_rail_width(self) -> None:
        """The scroll area has the width of the rail, and goes away with it."""
        band = self._band()
        if band is None:
            return
        holder = band.parentWidget()
        rail = self.parent()
        holder.setFixedWidth(rail_width(rail))
        if holder.isHidden() != rail.isHidden():
            holder.setVisible(not rail.isHidden())
        if band not in self._watched_bands:
            band.installEventFilter(self)  # the band can change while the rail keeps its height
            self._watched_bands.add(band)

    def _schedule(self) -> None:
        if not self._pending:
            self._pending = True
            from qgis.PyQt.QtCore import QTimer
            QTimer.singleShot(0, self.pack)

    def reset(self) -> None:
        """Rebuild even if no button changed: the dimensions manager resets the rail spacing and
        resizes its spacers (``apply_dynamic_dimensions`` runs after this packer is built)."""
        self._state = None
        self._follow_rail_width()  # a lower minimum width (other screen) resizes nothing by itself
        self.pack()

    def pack(self) -> None:
        self._pending = False
        try:
            layout = self._layout
            items = [layout.itemAt(i) for i in range(layout.count())]
            buttons = [(item.widget(), item.alignment()) for item in items if item.widget() is not None]
            names = [button.objectName() for button, _ in buttons]
            order = rail_rank(names)
            editor = getattr(self._dw, '_fm_layout_editor', None)
            if editor is not None:
                order = editor.exploring_rank(names, order)
            buttons = [buttons[index] for index in order]
            visible = [not button.isHidden() for button, _ in buttons]
            state = tuple((id(button), shown) for (button, _), shown in zip(buttons, visible))
            if state == self._state:
                return
            self._state = state
            for button, _ in buttons:
                if id(button) not in self._watched:
                    button.installEventFilter(self)  # its show / hide packs the rail again
                    self._watched.add(id(button))
            from qgis.PyQt.QtWidgets import QSizePolicy, QSpacerItem
            while layout.count():
                layout.takeAt(0)
            for button, alignment in buttons:
                layout.addWidget(button, 0, alignment)
            layout.addItem(QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.MinimumExpanding))
            layout.setSpacing(TOOL_GAP)  # a hidden button takes none
            margins = layout.contentsMargins()
            layout.setContentsMargins(margins.left(), 0, margins.right(), 0)
            layout.invalidate()
            self._fit([button for (button, _), shown in zip(buttons, visible) if shown])
        except RuntimeError:
            pass  # plugin closing

    def _shown_buttons(self) -> list:
        layout = self._layout
        return [layout.itemAt(i).widget() for i in range(layout.count())
                if layout.itemAt(i).widget() is not None and not layout.itemAt(i).widget().isHidden()]

    def _fit(self, shown=None) -> None:
        """The shown buttons take their natural height when the band has room, else a compact one.

        The frame keeps its configured minimum (the splitter can still shrink EXPLORING): a band
        shorter than the buttons plus their gaps compacts the buttons (:func:`compact_height`)
        instead of overlapping them. The natural height (the dimensions manager's) is kept on
        each button and given back when the band grows.
        """
        rail = self.parent()
        if rail is None:
            return
        try:
            buttons = self._shown_buttons() if shown is None else list(shown)
            if not buttons:
                return
            naturals = []
            for button in buttons:
                natural = button.property('fm_natural_height')
                if natural is None:
                    natural = max(button.minimumHeight(), button.sizeHint().height())
                    button.setProperty('fm_natural_height', natural)
                    button.setProperty('fm_natural_max', button.maximumHeight())
                naturals.append(int(natural))
            margins = self._layout.contentsMargins()
            # The rail may be taller than its band when it scrolls: the band is what counts.
            band = self._band()
            available = (band.height() if band is not None else rail.height()) - margins.top() - margins.bottom()
            if available <= 0:
                return
            natural = max(naturals)
            height = compact_height(available, len(buttons), TOOL_GAP, natural)
            for button in buttons:
                wanted = min(height, int(button.property('fm_natural_height')))
                if height >= natural:  # room enough: the natural sizes come back
                    if button.minimumHeight() != wanted or button.maximumHeight() != int(button.property('fm_natural_max')):
                        button.setMinimumHeight(wanted)
                        button.setMaximumHeight(int(button.property('fm_natural_max')))
                elif button.minimumHeight() != wanted or button.maximumHeight() != wanted:
                    button.setFixedHeight(wanted)
        except RuntimeError:
            pass


def pack_exploring_rail(dw: Any) -> bool:
    """EXPLORING tools one under the other, from the top (mockup)."""
    layout = getattr(dw, 'verticalLayout_exploring_content', None)
    rail = getattr(dw, 'widget_exploring_keys', None)
    if layout is None or rail is None or layout.property('fm_packed'):
        return layout is not None
    for index in reversed(range(layout.count())):
        if layout.itemAt(index).spacerItem() is not None:
            layout.takeAt(index)
    layout.setProperty('fm_packed', True)
    dw._fm_rail_packer = _RailPacker(rail, layout, dw)
    return True


SECTION_TAB_HEIGHT = BAND
SECTION_ICON_SIZE = 16
SECTION_ICON_LEFT = 12
SECTION_ICONS = ('filter', 'export', 'settings', 'agent')  # FILTERING, EXPORTING, CONFIGURATION, AGENT (optional)
AGENT_SECTION_TITLE = 'AGENT'
_AGENT_ICON_KEY = SECTION_ICONS.index('agent')


def size_section_tabs(dw: Any) -> bool:
    """FILTERING / EXPORTING / CONFIGURATION headers 34 px high, as in the mockup.

    QToolBox sizes its tab buttons from their size hint and ignores the
    stylesheet heights: the icon was drawn above the text in a 25 px button.
    """
    toolbox = getattr(dw, 'toolBox_tabTools', None)
    if toolbox is None:
        return False
    if getattr(dw, '_fm_section_icon_labels', None):
        return True  # already done: a second pass would stack a second set of labels
    from qgis.PyQt.QtGui import QIcon
    from qgis.PyQt.QtWidgets import QAbstractButton
    buttons = {button.text(): button for button in toolbox.findChildren(QAbstractButton)
               if button.objectName() == 'qt_toolbox_toolboxbutton'}
    labels = {}
    for index in range(toolbox.count()):
        button = buttons.get(toolbox.itemText(index))
        if button is None:
            continue
        toolbox.setItemIcon(index, QIcon())
        labels[index] = _section_icon_label(button)
    dw._fm_section_icon_labels = labels
    update_section_icons(dw)
    return bool(labels)


def _section_icon_label(button: Any) -> Any:
    """Header at the mockup height. Qt draws a tab icon at the top of the tab: it becomes a label centred on the left."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QLabel
    button.setMinimumHeight(SECTION_TAB_HEIGHT)
    label = QLabel(button)
    label.setObjectName('label_section_icon')
    label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    label.setScaledContents(True)  # a 64 px pixmap shown at 16 px stays sharp on HiDPI screens
    label.setGeometry(SECTION_ICON_LEFT, (SECTION_TAB_HEIGHT - SECTION_ICON_SIZE) // 2,
                      SECTION_ICON_SIZE, SECTION_ICON_SIZE)
    return label


def add_agent_section(dw: Any, page: Any) -> Any:
    """``page`` as the first section of the accordion, with the look of the others. The open section stays open.

    Returns the label at the right of its header (where the requests go), None when the header stays plain.
    """
    sections = getattr(dw, '_fm_sections', None)
    if sections is not None:  # the stack it shares with EXPLORING (ui/layout/dock_chrome.py)
        trailer = sections.add_agent(page)
        dw._fm_agent_icon_label = sections._headers['agent'].icon_label
        update_section_icons(dw)
        return trailer
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QAbstractButton, QHBoxLayout, QLabel
    toolbox = dw.toolBox_tabTools
    toolbox.insertItem(0, page, AGENT_SECTION_TITLE)
    labels = getattr(dw, '_fm_section_icon_labels', None)
    if not labels:
        return None
    trailer = None
    try:
        for button in toolbox.findChildren(QAbstractButton):
            if button.objectName() == 'qt_toolbox_toolboxbutton' and button.text() == AGENT_SECTION_TITLE:
                labels[_AGENT_ICON_KEY] = _section_icon_label(button)
                labels[_AGENT_ICON_KEY].show()
                row = QHBoxLayout(button)
                row.setContentsMargins(0, 0, SECTION_ICON_LEFT, 0)
                row.addStretch(1)
                trailer = QLabel(button)
                trailer.setObjectName('label_agent_destination')
                trailer.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                trailer.setTextFormat(Qt.TextFormat.PlainText)
                row.addWidget(trailer)
        update_section_icons(dw)
    except RuntimeError:  # the section is there, its header is only plainer
        pass
    return trailer


def update_section_icons(dw: Any, dark: Any = None) -> bool:
    """Draw the section header icons in the theme color.

    False when the tabs keep native icons or when no icon could be drawn (QtSvg missing).
    """
    labels = getattr(dw, '_fm_section_icon_labels', None)
    if not labels:
        return False
    from ..styles.mockup_design import render_icon
    if dark is None:
        dark = bool(getattr(getattr(dw, '_icon_manager', None), 'is_dark_mode', False))
    drawn = False
    for index, label in labels.items():
        icon = render_icon(SECTION_ICONS[index], dark) if index < len(SECTION_ICONS) else None
        label.setVisible(icon is not None)
        if icon is not None:
            label.setPixmap(icon.pixmap(64, 64))
            drawn = True
    for attribute, key in (('_fm_exploring_icon_label', 'zoom'), ('_fm_agent_icon_label', 'agent')):
        label = getattr(dw, attribute, None)
        if label is None:
            continue
        try:
            icon = render_icon(key, dark)
            label.setVisible(icon is not None)
            if icon is not None:
                label.setPixmap(icon.pixmap(64, 64))
        except RuntimeError:  # the dock went away
            pass
    titles = getattr(getattr(dw, '_fm_sections', None), 'scrolled', None)
    if titles is not None:  # those of the custom panels, listed one above the other (ui/layout/stacked_headers.py)
        titles.refresh_icons()
    for rail in getattr(dw, '_fm_rails', None) or ():  # the chips of the rails of sections (ui/widgets/section_rail.py)
        try:
            rail.refresh_icons(dark)
            drawn = True
        except RuntimeError:  # a rail that went with its panel
            pass
    return drawn


RAIL_GAP = GAP       # rail -> widgets, as in FILTERING / EXPORTING
RAIL_LEFT_INSET = 0  # both rails start at the dock edge


def rail_outside_scroll(dw: Any) -> bool:
    """EXPLORING rail beside the scroll area instead of inside it (mockup): only the groups scroll, the tools stay in
    view."""
    rail = getattr(dw, 'widget_exploring_keys', None)
    grid = getattr(dw, 'gridLayout_main_actions', None)
    outer = getattr(dw, 'verticalLayout_main_content', None)
    scroll = getattr(dw, 'scrollArea_frame_exploring', None)
    if None in (rail, grid, outer, scroll) or dw.property('fm_rail_outside'):
        return False
    index = outer.indexOf(scroll)
    if index < 0 or grid.indexOf(rail) < 0:
        return False
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QSizePolicy
    grid.removeWidget(rail)
    grid.setColumnMinimumWidth(0, 0)
    grid.setHorizontalSpacing(0)
    outer.removeWidget(scroll)
    row = QHBoxLayout()
    row.setObjectName('horizontalLayout_exploring_rail_and_groups')
    row.setContentsMargins(RAIL_LEFT_INSET, 0, 0, 0)
    row.setSpacing(RAIL_GAP)
    # 2026-11-06: a band shorter than the compact buttons (103 px on a 720 px screen, 218 needed) overlapped
    # them. The rail now scrolls with the wheel in that case, without a scroll bar (no room for one).
    holder = QScrollArea()
    holder.setObjectName('scrollArea_exploring_rail')
    holder.setFrameShape(QFrame.Shape.NoFrame)
    holder.setWidgetResizable(True)
    holder.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    holder.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    holder.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
    holder.setMinimumHeight(0)
    holder.setStyleSheet('QScrollArea#scrollArea_exploring_rail { background: transparent; border: none; }')
    holder.viewport().setAutoFillBackground(False)
    holder.setWidget(rail)
    row.addWidget(holder, 0)
    row.addWidget(scroll, 1)
    outer.insertLayout(index, row, 1)
    dw.setProperty('fm_rail_outside', True)
    return True


BLOCK_GAP = BLOCK      # between the header, EXPLORING and each section of the tool box
BADGE_HEIGHT = HEADER_BADGE_HEIGHT
HEADER_HEIGHT = BADGE_HEIGHT + BLOCK  # badges one block below the dock title
ROW_GAP = GAP          # between two rows of FILTERING / EXPORTING


def tighten_vertical_rhythm(dw: Any) -> bool:
    """One 8 px rhythm from the header to the action bar (mockup).

    * The header was fixed at 13 px while its badges are 24 px high.
    * The tool box laid its section headers edge to edge (stylesheet margins are ignored).
    * FILTERING and EXPORTING rows: one stretch between two rows (see below); the lower
      zone is resized with the splitter (no height cap on the tool box).
    """
    header = getattr(dw, 'frame_header', None)
    if header is not None:
        header.setFixedHeight(HEADER_HEIGHT)
    toolset = getattr(dw, 'frame_toolset', None)
    if toolset is not None and toolset.layout() is not None:
        toolset.layout().setContentsMargins(0, 0, 0, 0)
    toolbox = getattr(dw, 'toolBox_tabTools', None)
    if toolbox is None:
        return False
    if toolbox.layout() is not None:
        toolbox.layout().setSpacing(BLOCK_GAP)
    # Rows of the values columns: one gap apart at the top of the section, or spread over its
    # height (APP.DOCKWIDGET.SECTION_HEIGHT, lay_out_rows); the key buttons follow their rows
    # (align_key_columns).
    lay_out_rows(dw)
    return True


SECTION_FIT, SECTION_FILL = 'fit', 'fill'  # APP.DOCKWIDGET.SECTION_HEIGHT
SECTION_HEIGHTS = (SECTION_FIT, SECTION_FILL)
ROW_SECTIONS = ('filtering', 'exporting')  # the sections laid out in rows, a key button in front of each


def section_height(config_data: Any) -> str:
    """``APP.DOCKWIDGET.SECTION_HEIGHT``: ``fit`` when it says so, ``fill`` otherwise (the default, as the rows
    were laid out until 5.1.1, and a configuration written before the setting, which has none)."""
    try:
        node = config_data['APP']['DOCKWIDGET']['SECTION_HEIGHT']
    except (KeyError, TypeError):
        return SECTION_FILL
    value = node.get('value') if isinstance(node, dict) else node
    return SECTION_FIT if isinstance(value, str) and value.strip().lower() == SECTION_FIT else SECTION_FILL


def rows_mode(dock: Any, config_data: Any = None) -> str:
    """How the rows of the sections of ``dock`` are laid out: one gap apart under the row of tabs, where what is left
    stays under them, else as ``APP.DOCKWIDGET.SECTION_HEIGHT`` says."""
    if getattr(getattr(dock, '_fm_sections', None), 'headers', None) == 'rail':
        return SECTION_FIT
    return section_height(config_data if config_data is not None else getattr(dock, 'CONFIG_DATA', None))


def row_items(row_count: int, mode: str) -> list:
    """Items of a values column of ``row_count`` rows: the row indexes, with one stretch (None) between two rows
    when the rows fill the section; none when they fit (the rows one gap apart, the room left under them)."""
    items = []
    for index in range(row_count):
        if index and mode == SECTION_FILL:
            items.append(None)
        items.append(index)
    return items


def lay_out_rows(dw: Any, mode: Any = None) -> bool:
    """FILTERING and EXPORTING rows as ``APP.DOCKWIDGET.SECTION_HEIGHT`` says (``mode``, read from the
    configuration of the dock when None); True when a section was laid out.

    * ``fill`` (default): one stretch between two rows, the rows spread over the height of the section, as from
      5.0 to 5.1.1 (``fit`` was the default from 18 to 19 November 2026, before 5.1.2: the user asked for the layout
      of 5.1.1 back).
    * ``fit``: each row at its own height, one gap (``ROW_GAP``) apart. The page takes the height of its rows:
      it is held to it in the scroll area that holds it (tool box or panel of QGIS, a ``Fixed`` vertical policy:
      neither stretched nor squeezed), so the room left stays under the section, the rail band ends with the
      last row, and a host shorter than the rows scrolls instead of squeezing them.

    Run when the dock is built, after the dimension managers (they resize the spacers of these columns) and
    when the setting changes; every spacer of the columns is rebuilt, so it can run any number of times.
    """
    if mode not in SECTION_HEIGHTS:
        mode = rows_mode(dw)
    from qgis.PyQt.QtWidgets import QSizePolicy
    done = False
    for section in ROW_SECTIONS:
        values = getattr(dw, f'verticalLayout_{section}_values', None)
        page = getattr(dw, section.upper(), None)
        if values is None or page is None:
            continue
        values.setSpacing(ROW_GAP)
        values.setContentsMargins(0, 0, 0, 0)  # rows on the rail band: top on its top, one gap beside it
        for position in reversed(range(values.count())):
            if values.itemAt(position).spacerItem() is not None:
                values.takeAt(position)  # the .ui spacers (two between some rows), or the stretches of before
        rows = values.count()
        for position, item in enumerate(row_items(rows, mode)):  # in order: each position is a final one
            if item is None:
                values.insertStretch(position, 1)
        policy = page.sizePolicy()
        wanted = QSizePolicy.Policy.Preferred if mode == SECTION_FILL else QSizePolicy.Policy.Fixed
        if policy.verticalPolicy() != wanted:
            policy.setVerticalPolicy(wanted)
            page.setSizePolicy(policy)
        values.invalidate()
        page.updateGeometry()  # the scroll area reads the new hint and policy
        done = True
    dw.setProperty('fm_section_height', mode)
    modules = getattr(dw, '_fm_modules', None)
    if modules is not None:
        for module in modules.modules():
            page = modules.tab(module['id'])
            if page is not None:
                page.apply_row_layout(mode)
                page.refresh_look()
    for aligner in ('_fm_aligner_filtering', '_fm_aligner_exporting'):
        if getattr(dw, aligner, None) is not None:
            getattr(dw, aligner).reset()
    return done


def rows_height(page: Any) -> int:
    """The height the rows of a FILTERING or EXPORTING page need, each at its own height and one gap apart: the
    height ``fit`` holds the page to, and the least ``fill`` spreads them from. The size hint of the page in both
    modes: the stretches of ``fill`` are empty items, which take no gap in a box layout and hint no height."""
    return page.sizeHint().height()


FILTERING_PAIRS = (
    ('pushButton_checkable_filtering_auto_current_layer', 'comboBox_filtering_current_layer'),
    ('pushButton_checkable_filtering_layers_to_filter', 'checkableComboBoxLayer_filtering_layers_to_filter'),
    ('pushButton_checkable_filtering_current_layer_combine_operator', 'comboBox_filtering_source_layer_combine_operator'),
    ('pushButton_checkable_filtering_geometric_predicates', 'comboBox_filtering_geometric_predicates'),
    ('pushButton_checkable_filtering_buffer_value', 'mQgsDoubleSpinBox_filtering_buffer_value'),
)
EXPORTING_PAIRS = (
    ('pushButton_checkable_exporting_layers', 'checkableComboBoxLayer_exporting_layers'),
    ('pushButton_checkable_exporting_projection', 'mQgsProjectionSelectionWidget_exporting_projection'),
    ('pushButton_checkable_exporting_styles', 'comboBox_exporting_styles'),
    ('pushButton_checkable_exporting_datatype', 'comboBox_exporting_datatype'),
    ('pushButton_checkable_exporting_output_folder', 'lineEdit_exporting_output_folder'),
    ('pushButton_checkable_exporting_zip', 'lineEdit_exporting_zip'),
)


def key_column_plan(buttons, lead_now: int = 0, start: int = 0) -> tuple:
    """Where the key buttons go so each one is centred on its row: ``(spacers, lead, overflow)``.

    ``buttons``, in the order of the key column: ``(height, row_top, row_height, adjustable)``, the row in the
    coordinates of the key column as it is now; ``height`` 0 for a hidden button (it takes no room), ``row_top``
    None for a button without a row shown (it keeps its place, no spacer). ``adjustable`` False: no spacer above it.
    ``lead_now``: the top margin of the values column now; ``start``: where the first item of the key column sits.

    * ``spacers``: the height of the spacer above each button. Computed from the rows and the button heights alone,
      not from where the buttons are: one pass is enough, whatever the spacers held before.
    * ``lead``: the top margin the values column needs so the first button, when it is taller than its row, does
      not have to start above the column (EXPORTING rows are 4 px lower than their buttons in the compact profile).
    * ``overflow``: how far the last button ends under its row; the values column takes it as a bottom margin, so
      the rail band holds the button instead of cutting it.
    """
    shown = [(index, entry) for index, entry in enumerate(buttons) if entry[0] > 0 and entry[1] is not None]
    if not shown:
        return [0] * len(buttons), 0, 0
    first, (height, row_top, row_height, _adjustable) = shown[0]
    before = start + sum(entry[0] for entry in buttons[:first])
    lead = max(0, before - (row_top - lead_now + (row_height - height) // 2))
    shift = lead - lead_now
    spacers, cursor, last_row_end = [], start, 0
    for height, row_top, row_height, adjustable in buttons:
        if height <= 0 or row_top is None or not adjustable:
            spacers.append(0)
            cursor += max(0, height)
            continue
        top = row_top + shift + (row_height - height) // 2
        spacer = max(0, top - cursor)
        spacers.append(spacer)
        cursor += spacer + height
        last_row_end = row_top + shift + row_height
    # The whole column against the last row: a shown button without a row after it hangs below too.
    overflow = max(0, cursor - last_row_end)
    return spacers, lead, overflow


class _ColumnAligner(QObject if QObject is not None else object):
    """Puts each key button in front of its value row, exactly.

    The two columns of FILTERING / EXPORTING are separate layouts. Here the spacer above each button gets the
    height that centres it on its row (:func:`key_column_plan`), after every layout pass; the values column gets
    the margins that keep the first and the last button inside the rail band.

    The heights come from the rows and the buttons alone (5.0 to 5.1.1 added to each spacer what the button was off
    by, which needed every layout pass to be over first: after a change of the rows the aligner ran out of passes
    and the last buttons stayed 10 to 17 px off their rows). The layout is invalidated only when a spacer or a
    margin really changed, and at most ``MAX_ROUNDS`` passes follow one another until the next resize or show.
    Hidden pages are left alone.
    """

    MAX_ROUNDS = 6

    def __init__(self, page: Any, keys_layout: Any, pairs, values_layout: Any = None) -> None:
        super().__init__(page)
        self._page, self._keys, self._pairs, self._values = page, keys_layout, list(pairs), values_layout
        self._pending = False
        self._rounds = 0
        self._top_spacer()
        page.installEventFilter(self)

    def _top_spacer(self) -> None:
        """A spacer above the first button, so it meets its row too (it had none: a row a few pixels taller than
        the button, or a top margin of the values column, left it above its row)."""
        first = self._keys.itemAt(0) if self._keys.count() else None
        if first is not None and first.widget() is not None:
            from qgis.PyQt.QtWidgets import QSizePolicy, QSpacerItem
            # insertSpacerItem hands the spacer to the layout: with insertItem, PyQt5 (QGIS 3.22) deleted it with
            # its Python wrapper and QGIS died at the next walk through the column (dimension managers).
            self._keys.insertSpacerItem(0, QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

    def reset(self) -> None:
        """The rows moved for another reason than a resize (other spacing, rows fit or fill): align again."""
        self._rounds = 0
        self.schedule()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        try:
            kind = event.type()
            if kind in (QEvent.Type.Resize, QEvent.Type.Show):
                self._rounds = 0
            if kind == QEvent.Type.Show:
                # Rows laid out another way while the page was hidden: Qt posts the new hint to a visible parent
                # only. The tool box resizes the page when it opens it (bench step s_rows_hidden_change passes
                # without this); a panel of QGIS brought back from behind a tab may not.
                self._page.updateGeometry()
            if kind in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest):
                self.schedule()
        except RuntimeError:
            pass
        return False

    def schedule(self) -> None:
        """Align once the current layout pass is over (positions are final then)."""
        if not self._pending:
            self._pending = True
            from qgis.PyQt.QtCore import QTimer
            QTimer.singleShot(0, self.align)

    def _slots(self):
        """``(spacer above or None, button)`` in the order of the key column, and the spacers that belong to no
        button (several in a row, or after the last button): those are held at 0."""
        from qgis.PyQt.QtWidgets import QAbstractButton
        slots, spare, pending = [], [], None
        for index in range(self._keys.count()):
            item = self._keys.itemAt(index)
            if item.spacerItem() is not None:
                if pending is not None:
                    spare.append(pending)
                pending = item.spacerItem()
            elif isinstance(item.widget(), QAbstractButton):
                slots.append((pending, item.widget()))
                pending = None
        if pending is not None:
            spare.append(pending)
        return slots, spare

    def align(self) -> None:
        self._pending = False
        try:
            if not self._page.isVisible():
                return
            holder = self._keys.parentWidget() or (self._pairs[0][0].parentWidget() if self._pairs else None)
            if holder is None:
                return
            _keys_follow_rows(holder)  # the holder of the key column (its first button may be lent to EXPLORING)
            from qgis.PyQt.QtCore import QPoint
            from qgis.PyQt.QtWidgets import QSizePolicy
            rows = {button: value for button, value in self._pairs}
            offset = holder.mapTo(self._page, QPoint(0, 0)).y()
            slots, spare = self._slots()
            entries = []
            for spacer, button in slots:
                value = rows.get(button)
                if button.isHidden():
                    entries.append((0, None, 0, spacer is not None))
                elif value is None or value.isHidden() or not value.isVisibleTo(self._page):
                    entries.append((button.height(), None, 0, spacer is not None))
                else:
                    top = value.mapTo(self._page, QPoint(0, 0)).y() - offset
                    entries.append((button.height(), top, value.height(), spacer is not None))
            margins = self._values.contentsMargins() if self._values is not None else None
            container = holder.layout()
            start = (container.contentsMargins().top() if container is not None else 0) \
                + self._keys.contentsMargins().top()
            spacers, lead, overflow = key_column_plan(entries, margins.top() if margins is not None else 0, start)
            wanted = [(spacer, height) for (spacer, _button), height in zip(slots, spacers)] + \
                [(spacer, 0) for spacer in spare]
            margins_off = margins is not None and (margins.top(), margins.bottom()) != (lead, overflow)
            if not margins_off and not any(_spacer_off(spacer, height, QSizePolicy) for spacer, height in wanted):
                self._rounds = 0
                return
            if self._rounds >= self.MAX_ROUNDS:
                return  # still moving: nothing changed until the next resize or show
            self._rounds += 1
            for spacer, height in wanted:
                if _spacer_off(spacer, height, QSizePolicy):
                    spacer.changeSize(spacer.sizeHint().width(), height, QSizePolicy.Policy.Minimum,
                                      QSizePolicy.Policy.Fixed)
            if margins_off:
                self._values.setContentsMargins(margins.left(), lead, margins.right(), overflow)
            self._keys.invalidate()  # changeSize alone does not: the buttons kept their old places
        except RuntimeError:
            pass  # widgets deleted (plugin closing)


def _spacer_off(spacer: Any, height: int, size_policy: Any) -> bool:
    """``spacer`` is not ``height`` high and fixed (the dimension managers make them expanding)."""
    if spacer is None:
        return False
    return spacer.sizeHint().height() != height or spacer.sizePolicy().verticalPolicy() != size_policy.Policy.Fixed


def _keys_follow_rows(holder: Any) -> None:
    """The key column follows the value rows and never sets the page height.

    The aligner grows the fixed spacers of the key column up to the value rows; those rows
    are spread by stretches over the page height. With the key column counting in the page's
    minimum height, every alignment made the page taller (it sits in a resizable scroll area),
    the stretches wider and the next alignment larger: rows ended up 4000 px apart (FILTERING
    showed one row). With an ``Ignored`` vertical policy its height is the row's, set by the
    value column alone. ``holder`` is the widget holding the key buttons (widget_filtering_keys).
    An explicit minimum height (1 px) wins over the minimum size hint whatever the policy, which
    the dimension managers reset: both are enforced at every alignment pass.
    """
    from qgis.PyQt.QtWidgets import QSizePolicy
    if holder is None:
        return
    if holder.minimumHeight() != 1:
        holder.setMinimumHeight(1)
    policy = holder.sizePolicy()
    if policy.verticalPolicy() != QSizePolicy.Policy.Ignored:
        policy.setVerticalPolicy(QSizePolicy.Policy.Ignored)
        holder.setSizePolicy(policy)


def align_key_columns(dw: Any) -> bool:
    """Exact button / row alignment in FILTERING and EXPORTING (see :class:`_ColumnAligner`)."""
    done = False
    for page_name, keys_name, pairs in (('FILTERING', 'verticalLayout_filtering_keys', FILTERING_PAIRS),
                                        ('EXPORTING', 'verticalLayout_exporting_keys', EXPORTING_PAIRS)):
        page, keys = getattr(dw, page_name, None), getattr(dw, keys_name, None)
        widgets = [(getattr(dw, b, None), getattr(dw, v, None)) for b, v in pairs]
        widgets = [(b, v) for b, v in widgets if b is not None and v is not None]
        if page is None or keys is None or not widgets:
            continue
        if getattr(dw, f'_fm_aligner_{page_name.lower()}', None) is None:
            values = getattr(dw, f'verticalLayout_{page_name.lower()}_values', None)
            setattr(dw, f'_fm_aligner_{page_name.lower()}', _ColumnAligner(page, keys, widgets, values))
        done = True
    return done


FIELD_GAP = GAP    # between two widgets of one row
SCROLLBAR_MARGIN = 6  # between the widgets and the scroll bar (user request)
GROUP_GAP = GAP    # between two EXPLORING groups, and between their rows


def _row_widgets(layout: Any):
    """Widgets placed directly in ``layout`` and its sub-layouts (not their children)."""
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.widget() is not None:
            yield item.widget()
        elif item.layout() is not None:
            yield from _row_widgets(item.layout())


def _row_layouts(layout: Any):
    for index in range(layout.count()):
        child = layout.itemAt(index).layout()
        if child is not None:
            yield child
            yield from _row_layouts(child)


def _set_layout(layout: Any, margins=None, spacing=None) -> None:
    if layout is None:
        return
    if margins is not None:
        layout.setContentsMargins(*margins)
    if spacing is not None:
        layout.setSpacing(spacing)


BARE = 'QgsCollapsibleGroupBoxBasic { border: none; }'  # what QGIS writes there


class _CollapsedBand(QObject if QObject is not None else object):
    """Keeps a collapsed group exactly one title band high.

    QgsCollapsibleGroupBox caps a collapsed group at its title height plus 6 px,
    but its minimum still counts the stylesheet padding, the layout margins and the
    minimum set by the dimensions manager: collapsed groups came out 60 px high in
    EXPLORING and 25 px in the raster panel. Refitted on every resize and show (the
    dock disconnects ``collapsedStateChanged`` wholesale, and QGIS sets its own
    maximum in its showEvent, after this filter); the expanded minimum is kept.
    """

    def __init__(self, group: Any) -> None:
        super().__init__(group)
        self._group = group
        self._pending = False
        self._collapsed = False
        self._expanded_min = group.minimumHeight()
        self._arrow = None
        group.installEventFilter(self)
        self._arrow = _collapse_button(group)
        if self._arrow is not None:
            self._arrow.installEventFilter(self)
        self.fit()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        try:
            if watched is self._arrow:
                if event.type() == QEvent.Type.Paint:
                    try:
                        self._tint_arrow()  # QGIS sets its icon again on every setCollapsed, even unchanged
                    except Exception as exc:  # never an error box on every paint
                        logger.debug(f"Collapse arrow not tinted: {exc}")
            elif event.type() in (QEvent.Type.Show, QEvent.Type.Resize):
                self._schedule()
        except RuntimeError:
            pass  # plugin closing
        return False

    def _schedule(self, *_args) -> None:
        if not self._pending:
            self._pending = True
            from qgis.PyQt.QtCore import QTimer
            QTimer.singleShot(0, self.fit)

    def fit(self) -> None:
        self._pending = False
        group = self._group
        try:
            if group.isCollapsed():
                if not self._collapsed:
                    self._expanded_min = group.minimumHeight()
                    self._collapsed = True
                elif group.minimumHeight() != BAND:
                    self._expanded_min = group.minimumHeight()  # set while collapsed (profile change)
                if group.minimumHeight() != BAND or group.maximumHeight() != BAND:
                    group.setMinimumHeight(BAND)
                    group.setMaximumHeight(BAND)
                self._keep_edge()
            else:
                opened, self._collapsed = self._collapsed, False
                if opened:
                    group.setMinimumHeight(self._expanded_min)
                if group.maximumHeight() == BAND:
                    group.setMaximumHeight(QWIDGETSIZE_MAX)
                if opened and group.layout() is not None:
                    # The layout had already written the height its rows need as the minimum of the group: the older
                    # one, just given back, let a low dock squeeze the group to less than its first row.
                    group.layout().invalidate()
                    group.layout().activate()
        except RuntimeError:
            pass  # group deleted

    def _keep_edge(self) -> None:
        """QGIS takes the border off a collapsed group, in its own stylesheet: a card keeps its own (mockup of 16/12)."""
        group = self._group
        if group.property('fm_row_group') is True or group.property('fm_choice') == 'true':
            own = group.styleSheet()
            if BARE in own:
                group.setStyleSheet(own.replace(BARE, ''))

    def _tint_arrow(self) -> None:
        """Collapse arrow in the muted text colour of the plugin theme.

        QGIS sets a dark theme icon on every ``setCollapsed`` (also with an unchanged state, which
        the dock does on layer changes): nearly invisible on the dark dock. Checked before each
        paint of the button; ``setIcon`` within the paint only schedules one more paint.
        """
        button = self._arrow
        if button is None:
            return
        from ..styles.mockup_design import plugin_is_dark, render_icon, tokens
        dark = plugin_is_dark(self._group)
        key = 'group_expand' if self._group.isCollapsed() else 'group_collapse'
        icon = render_icon(key, dark, tokens(dark)['fm_text_muted'])
        if icon is not None and button.icon().cacheKey() != icon.cacheKey():
            button.setIcon(icon)


def _collapse_button(group: Any) -> Any:
    """The collapse arrow of a QgsCollapsibleGroupBox (None for a plain QGroupBox)."""
    from qgis.PyQt.QtWidgets import QAbstractButton
    return next((b for b in group.findChildren(QAbstractButton)
                 if b.parentWidget() is group and (b.objectName() == 'collapseButton'
                                                   or type(b).__name__ == 'QgsGroupBoxCollapseButton')), None)


COLLAPSE_BUTTON_HEIGHT = BAND - 2  # inside the borders: arrow and title centred in the band
COLLAPSE_BUTTON_WIDTH = 24  # of QGIS: 16 px, less than a target needs (WCAG 2.5.8); the title starts there at the least


def fit_group(group: Any) -> None:
    """A group of EXPLORING or of a raster / point cloud panel on the spacing scale.

    The stylesheet padding gives the title band and the inset; the layout adds
    nothing but the gap between widgets. Safe to call more than once.
    """
    if group is None:
        return
    layout = group.layout()
    _set_layout(layout, (0, 0, 0, 0), GAP)
    if layout is not None:
        for row in _row_layouts(layout):
            row.setSpacing(GAP)
    # QGIS places the title from the collapse button height (its own stylesheet, written at the
    # first show): 38 px buttons in EXPLORING, 16 px in the panels, so titles sat 10 px apart.
    from qgis.PyQt.QtWidgets import QAbstractButton
    for button in group.findChildren(QAbstractButton):
        if button.parentWidget() is group and (button.objectName() == 'collapseButton'
                                               or type(button).__name__ == 'QgsGroupBoxCollapseButton'):
            button.setFixedSize(COLLAPSE_BUTTON_WIDTH, COLLAPSE_BUTTON_HEIGHT)
    if hasattr(group, 'collapsedStateChanged') and getattr(group, '_fm_band', None) is None:
        group._fm_band = _CollapsedBand(group)
    # A layout centres a widget in a taller cell: top-aligned, the gaps stay one GAP.
    parent = group.parentWidget()
    holder = _layout_holding(parent.layout(), group) if parent is not None else None
    if holder is not None:
        from qgis.PyQt.QtCore import Qt
        holder.setAlignment(group, Qt.AlignmentFlag.AlignTop)


def _layout_holding(layout: Any, widget: Any):
    """The layout (``layout`` or one of its sub-layouts) that holds ``widget`` directly."""
    if layout is None:
        return None
    if layout.indexOf(widget) >= 0:
        return layout
    for child in _row_layouts(layout):
        if child.indexOf(widget) >= 0:
            return child
    return None


def fit_panel(panel: Any) -> None:
    """Raster / point cloud EXPLORING panel on the spacing scale (built lazily, after harmonize)."""
    if panel is None or panel.layout() is None:
        return
    from qgis.PyQt.QtWidgets import QGroupBox
    _set_layout(panel.layout(), (0, 0, 0, 0), GAP)
    for row in _row_layouts(panel.layout()):
        row.setSpacing(GAP)
    title_size = _exploring_title_size(panel)
    for group in panel.findChildren(QGroupBox):
        fit_group(group)
        _title_font(group, title_size)


def _exploring_title_size(widget: Any) -> float:
    """Point size of the vector EXPLORING group titles (set in the .ui), 10 without the dock."""
    owner = widget
    while owner is not None and getattr(owner, 'mGroupBox_exploring_single_selection', None) is None:
        owner = owner.parentWidget()
    if owner is None:
        return 10.0
    size = owner.mGroupBox_exploring_single_selection.font().pointSizeF()
    return size if size > 0 else 10.0


def _title_font(group: Any, size: float) -> None:
    """Group title at ``size`` like the vector EXPLORING titles, its content at the size it had.

    The panel groups took the 9 pt dock font for their titles, the vector ones 10 pt (2026-10-18).
    A group's font is also its content's: the direct children keep the former size explicitly.
    """
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QWidget
    current = group.font()
    if size <= 0 or current.pointSizeF() <= 0 or current.pointSizeF() >= size:
        return
    content = QFont(current)
    content.setPointSizeF(current.pointSizeF())  # explicit: the children no longer inherit the title size
    for child in group.children():
        if (isinstance(child, QWidget) and not child.isWindow()
                and not child.testAttribute(Qt.WidgetAttribute.WA_SetFont)):  # an own font (mono value) stays
            child.setFont(content)
    title = QFont(current)
    title.setPointSizeF(size)
    group.setFont(title)


def _crs_row_gap(dw: Any) -> None:
    """The CRS combo and its picker button one gap apart (the button is sized in mockup.qss)."""
    widget = getattr(dw, 'mQgsProjectionSelectionWidget_exporting_projection', None)
    layout = widget.layout() if widget is not None else None
    if layout is None:
        return
    layout.setSpacing(GAP)
    for index in reversed(range(layout.count())):
        if layout.itemAt(index).spacerItem() is not None:
            layout.takeAt(index)  # QGIS puts 3 px between them, on top of the spacing


def splitter_sheet(lined: bool = False) -> str:
    """The sheet of the splitter of the dock: a short centred grip on its handle (a bar of the dock width hugged the
    selection strip and the header on hover, and nothing showed at rest); it beats the dock-wide handle colours of
    default.qss / mockup.qss.

    Args:
        lined: The chain stands on the handle: its line shows even while the handle is off (``_SPLITTER_LINE``).
    """
    grip = _style_file('splitter_grip.svg')
    sheet = _SPLITTER_SHEET.format(grip=grip, hover=_style_file('splitter_grip_hover.svg'))
    return sheet + (_SPLITTER_LINE.format(grip=grip) if lined else "")


def set_handle_lined(splitter: Any, lined: bool) -> None:
    """Whether the handle keeps its line while it is off (``splitter_sheet``); kept by ``harmonize_spacing``."""
    splitter.setProperty(HANDLE_LINED, bool(lined))
    sheet = splitter_sheet(bool(lined))
    if splitter.styleSheet() != sheet:
        splitter.setStyleSheet(sheet)


def set_handle_height(splitter: Any, height: int) -> None:
    """The handle ``height`` px high, what the style sheets add around it included."""
    handle = splitter.handle(1) if splitter.count() > 1 else None
    for width in range(height, 1, -1):
        splitter.setHandleWidth(width)
        if handle is None or handle.sizeHint().height() <= height:
            return
    splitter.setHandleWidth(height)  # could not be measured: keep a handle one can grab


class _SplitterPadding(QObject if QObject is not None else object):
    """The splitter of the dock leaves the tool box the width it needs, inside its own padding (mockup.qss: 6 px on each
    side).

    ``QSplitter`` leaves that padding out of its minimum size: the rows of FILTERING, held by ``follow_scroll_bar``, got
    12 px less than they need, and were cut on the right with no scroll bar to say so (seen on 25/12/2026, QGIS 4.4).
    Only the tool box is counted: the line of what is chosen, above, asks for the width it is given, and the dock grew
    with it. Nothing is held while the tool box has its width.

    When a section needs less, the dock gets its own minimum back: once a minimum was set on it (that of the display
    profile), ``QDockWidget`` writes the widest its content ever needed over it, and never comes down.
    """

    def __init__(self, splitter: Any, toolbox: Any, dock: Any = None) -> None:
        super().__init__(splitter)
        self._splitter, self._toolbox, self._dock = splitter, toolbox, dock
        splitter.installEventFilter(self)
        self.apply()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.LayoutRequest:  # a section opened, a field that comes, another theme
            try:
                self.apply()
            except RuntimeError:  # deleted (plugin closing)
                pass
        return False

    def apply(self) -> None:
        splitter = self._splitter
        need = self._toolbox.minimumSizeHint().width() + splitter.width() - splitter.contentsRect().width()
        least = need if need > splitter.minimumSizeHint().width() else 0
        before = splitter.minimumWidth()
        if before == least:
            return
        splitter.setMinimumWidth(least)
        if least < before and self._dock is not None:
            from ..config import UIConfig
            self._dock.setMinimumWidth(UIConfig.get_config('dockwidget', 'min_width') or 0)


def harmonize_spacing(dw: Any) -> bool:
    """One spacing scale for the whole dock (see the module docstring); field heights are in mockup.qss.

    Run after the dimension and spacing managers (end of ``apply_dynamic_dimensions``),
    which set their own per-layout values.
    """
    from qgis.PyQt.QtWidgets import QBoxLayout, QGroupBox
    side = EDGE - DOCK_MARGIN
    # Header: badges one block under the dock title, right edge on the dock edge.
    header = getattr(dw, 'frame_header', None)
    if header is not None:
        _set_layout(header.layout(), (side, BLOCK, side, 0))
        header.setFixedHeight(HEADER_HEIGHT)
    splitter = getattr(dw, 'splitter_main', None)
    if splitter is not None:
        # EXPLORING -> FILTERING header, one block. The handle is handleWidth plus what the
        # stylesheets add around it (it came out 12 px, then 14): the width is lowered until
        # the handle measures one block. The splitter manager's sheet is replaced (``splitter_sheet``).
        splitter.setStyleSheet(splitter_sheet(splitter.property(HANDLE_LINED) is True))
        set_handle_height(splitter, BLOCK)  # 24 px where the chain stands on it (``DuoView.refresh``, after this)
        toolbox = getattr(dw, 'toolBox_tabTools', None)
        if toolbox is not None and getattr(dw, '_fm_splitter_padding', None) is None:
            dw._fm_splitter_padding = _SplitterPadding(splitter, toolbox, dw)
    # EXPLORING: rail on the dock edge, groups one gap beside it, no stacked margins.
    _set_layout(getattr(dw, 'verticalLayout_main_content', None), (0, 0, 0, 0), GAP)
    if getattr(dw, '_fm_rail_packer', None) is not None:
        dw._fm_rail_packer.reset()
    _set_layout(getattr(dw, 'horizontalLayout_exploring_rail_and_groups', None), (RAIL_LEFT_INSET, 0, 0, 0), RAIL_GAP)
    # A small right margin, like a default Qt layout, between the widgets and the scroll bar,
    # and one gap under the last widget so a scrolled panel does not end flush on the edge.
    # The right margin only while the scroll bar shows (follow_scroll_bar): the same edge as the blocks otherwise.
    follow_scroll_bar(dw, getattr(dw, 'scrollAreaWidgetContents', None), getattr(dw, 'gridLayout_main_header', None),
                      (0, 0, GAP))
    _set_layout(getattr(dw, 'gridLayout_main_actions', None), (0, 0, 0, 0))
    _set_layout(getattr(dw, 'verticalLayout_exploring_tabs_content', None), (0, 0, 0, 0), GROUP_GAP)
    for name in ('mGroupBox_exploring_single_selection', 'mGroupBox_exploring_multiple_selection',
                 'mGroupBox_exploring_custom_selection'):
        fit_group(getattr(dw, name, None))
    frame = getattr(dw, 'frame_exploring', None)
    if frame is not None:
        for group in frame.findChildren(QGroupBox):
            fit_group(group)  # raster / point cloud panels already built
    stack = getattr(dw, 'stackedWidget_exploring_coverage', None)
    if stack is not None:
        _set_layout(stack.layout(), (0, 0, 0, 0))
    # FILTERING / EXPORTING: rail on the section edge, widgets one gap beside it, rows one gap apart.
    # The key buttons are kept apart by the spacers alone (the aligner sizes them): a layout spacing counted twice
    # around each spacer (4 px in the normal profile) kept them 44 px apart for rows 43 px apart, and the last one
    # ended under its row, cut at the bottom of a short section.
    for section in ROW_SECTIONS:
        main = getattr(dw, f'horizontalLayout_{section}_main', None)
        _set_layout(main, None, 0)
        follow_scroll_bar(dw, getattr(dw, section.upper(), None), main, (0, 0, 0), getattr(dw, 'toolBox_tabTools', None))
        _set_layout(getattr(dw, f'horizontalLayout_{section}_content', None), (0, 0, 0, 0), RAIL_GAP)
        keys = getattr(dw, f'verticalLayout_{section}_keys', None)
        _set_layout(keys, (0, 0, 0, 0), 0)
        if keys is not None:  # at the top of the band, where the aligner counts from (the managers centre it)
            from qgis.PyQt.QtCore import Qt
            keys.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        values = getattr(dw, f'verticalLayout_{section}_values', None)
        if values is None:
            continue
        for row in _row_layouts(values):
            if isinstance(row, QBoxLayout) and row.direction() in (QBoxLayout.Direction.LeftToRight,
                                                                   QBoxLayout.Direction.RightToLeft):
                row.setSpacing(FIELD_GAP)
    configuration = getattr(dw, 'CONFIGURATION', None)
    if configuration is not None and configuration.layout() is not None:
        m = configuration.layout().contentsMargins()
        configuration.layout().setContentsMargins(m.left(), m.top(), SCROLLBAR_MARGIN, m.bottom())
    _crs_row_gap(dw)
    # The managers above resized the spacers of the rows: laid out again as the setting says. It also aligns
    # the key buttons again once the layouts have run (geometry is stale until then).
    lay_out_rows(dw)
    return True


class _ScrollBarMargin(QObject if QObject is not None else object):
    """The right margin of a scrolled content is the gap to the scroll bar while that bar shows, and nothing
    otherwise: the widgets then end on the same edge as the blocks around them (strip, rails, headers), as far
    from the right edge of the dock as the rails are from its left edge. It was always there: 6 px more on the
    right than on the left of every row (user report of 18 November 2026, "centrer").

    In ``toolbox`` (FILTERING and EXPORTING), the scroll area is never narrower than the content beside its scroll bar:
    under QGIS 4.4 the dock opened 17 px narrower than the row of the buffer, every row was cut on the right and a bar
    across took their height (seen on 25/12/2026). A page in its own panel is sized by section_panels.py.

    Checked after each resize of the content (a scroll bar that comes or goes resizes the viewport, hence the
    content of a resizable scroll area) and when the content changes parent (a section into a panel of QGIS, and
    back to the tool box), a turn of the loop later: Qt shows the bar after it has resized the content.
    """

    def __init__(self, content: Any, layout: Any, margins, toolbox: Any = None) -> None:
        super().__init__(content)
        self._content, self._layout, self._margins, self._toolbox = content, layout, tuple(margins), toolbox
        self._pending = False
        self._bar = None  # the scroll bar watched: that of the scroll area holding the content now
        content.installEventFilter(self)

    def set_margins(self, margins) -> None:
        """``(left, top, bottom)``, the margins that do not depend on the scroll bar."""
        self._margins = tuple(margins)
        self.apply()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        try:
            if watched is self._content and event.type() == QEvent.Type.Hide and self._toolbox is not None:
                self._let_width_go()
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.ParentChange) \
                    or (watched is self._bar and event.type() == QEvent.Type.Hide) \
                    or (self._toolbox is not None and event.type() == QEvent.Type.LayoutRequest):
                self._schedule()
        except RuntimeError:
            pass
        return False

    def _schedule(self) -> None:
        if not self._pending:
            self._pending = True
            from qgis.PyQt.QtCore import QTimer
            QTimer.singleShot(0, self.apply)

    def _area(self) -> Any:
        """The scroll area that holds the content now, None when none does."""
        from qgis.PyQt.QtWidgets import QAbstractScrollArea
        viewport = self._content.parentWidget()
        area = viewport.parentWidget() if viewport is not None else None
        return area if isinstance(area, QAbstractScrollArea) and area.viewport() is viewport else None

    def bar_shown(self) -> bool:
        """The vertical scroll bar of the scroll area holding the content shows (the area itself may be hidden).
        That bar is watched from then on (``eventFilter``): a content that takes the height of its viewport, as
        the pages of FILTERING and EXPORTING with their rows spread (the default), has its size before Qt hides
        the bar, and no resize tells of the bar gone (a section given its height back in one step kept the 6 px
        beside a bar that was no longer there)."""
        area = self._area()
        if area is None:
            return False
        bar = area.verticalScrollBar()
        if bar is not self._bar:  # its Show and Hide are followed too
            if self._bar is not None:
                try:
                    self._bar.removeEventFilter(self)
                except RuntimeError:  # the bar went with its scroll area
                    pass
            bar.installEventFilter(self)
            self._bar = bar
        return bar.isVisibleTo(area)

    def apply(self) -> None:
        self._pending = False
        try:
            left, top, bottom = self._margins
            right = scroll_bar_margin(self.bar_shown())
            current = self._layout.contentsMargins()
            if (current.left(), current.top(), current.right(), current.bottom()) != (left, top, right, bottom):
                self._layout.setContentsMargins(left, top, right, bottom)
            self._hold_width(right)
        except RuntimeError:
            pass  # deleted (plugin closing)

    def _hold_width(self, right: int) -> None:
        """The same width whether the scroll bar shows or not: the dock does not move when it comes. Not while the
        content is hidden: nothing tells that its rows became cards, and the dock would open at the width of the rows."""
        area = self._area()
        if self._toolbox is None or area is None or not self._toolbox.isAncestorOf(area) or not self._content.isVisible():
            return
        need = (self._content.minimumSizeHint().width() - right + SCROLLBAR_MARGIN
                + area.verticalScrollBar().sizeHint().width())
        if area.minimumWidth() != need:
            area.setMinimumWidth(need)

    def _let_width_go(self) -> None:
        area = self._area()
        if area is not None and self._toolbox.isAncestorOf(area):
            area.setMinimumWidth(0)


def scroll_bar_margin(bar_shown: bool) -> int:
    """Right margin of a scrolled content: one gap from the scroll bar, none without it."""
    return SCROLLBAR_MARGIN if bar_shown else 0


def follow_scroll_bar(dw: Any, content: Any, layout: Any, margins, toolbox: Any = None) -> None:
    """``layout`` (of ``content``) gets ``margins`` (left, top, bottom) and a right margin that follows the scroll
    bar beside ``content`` (:class:`_ScrollBarMargin`, made once per content), which is not cut in ``toolbox``."""
    if content is None or layout is None or QObject is None:
        return
    followers = getattr(dw, '_fm_scroll_bar_margins', None)
    if followers is None:
        followers = dw._fm_scroll_bar_margins = {}
    follower = followers.get(content.objectName())
    if follower is None:
        follower = followers[content.objectName()] = _ScrollBarMargin(content, layout, margins, toolbox)
    follower.set_margins(margins)


def even_exploring_groups(dw: Any) -> bool:
    """Spacers between two EXPLORING groups go: the layout spacing alone separates them."""
    layout = getattr(dw, 'verticalLayout_exploring_tabs_content', None)
    if layout is None:
        return False
    for index in reversed(range(1, layout.count() - 1)):
        before, item, after = layout.itemAt(index - 1), layout.itemAt(index), layout.itemAt(index + 1)
        if item.spacerItem() is not None and before.widget() is not None and after.widget() is not None:
            layout.takeAt(index)
    # Groups at their natural height, the final spacer takes the rest: equal gaps between them.
    from qgis.PyQt.QtWidgets import QSizePolicy
    for name in ('mGroupBox_exploring_single_selection', 'mGroupBox_exploring_multiple_selection',
                 'mGroupBox_exploring_custom_selection'):
        group = getattr(dw, name, None)
        if group is not None:
            group.setSizePolicy(group.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Maximum)
    if not layout.property('fm_stretched'):
        layout.addStretch(1)  # without an expanding item, the surplus would widen every gap
        layout.setProperty('fm_stretched', True)
    let_list_group_grow(dw)
    return True


def list_group_stretch(expanded: bool) -> tuple:
    """``(group stretch, final spacer stretch)``: the expanded multiple selection takes the free height."""
    return (1, 0) if expanded else (0, 1)


class _ListGroupGrowth(QObject if QObject is not None else object):
    """Follows the multiple selection group: expanded, it takes the free height of EXPLORING.

    Event filter (Show / Resize / LayoutRequest), not ``collapsedStateChanged``: the dock
    disconnects every slot of that signal when it rewires the groups.
    """

    def __init__(self, group: Any, layout: Any) -> None:
        super().__init__(group)
        self._group, self._layout = group, layout
        self._expanded = None
        group.installEventFilter(self)
        self.apply()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self.apply()
        return False

    def apply(self) -> None:
        try:
            group, layout = self._group, self._layout
            collapsed = group.isCollapsed() if hasattr(group, 'isCollapsed') else False
            # With the card of the duo its list is in what a field opens: nothing in it can use the height.
            expanded = not collapsed and not group.isHidden() and group.property('fm_choice') != 'true'
            if expanded == self._expanded:
                return
            self._expanded = expanded
            from qgis.PyQt.QtWidgets import QSizePolicy
            policy = QSizePolicy.Policy.MinimumExpanding if expanded else QSizePolicy.Policy.Maximum
            group.setSizePolicy(group.sizePolicy().horizontalPolicy(), policy)
            group_stretch, end_stretch = list_group_stretch(expanded)
            layout.setStretch(layout.indexOf(group), group_stretch)
            last = layout.count() - 1
            if last >= 0 and layout.itemAt(last).spacerItem() is not None:
                layout.setStretch(last, end_stretch)
        except RuntimeError:
            pass  # deleted (plugin closing)


def let_list_group_grow(dw: Any) -> bool:
    """The multiple selection group, when expanded, grows with EXPLORING (its feature list can use it).

    The other groups keep their natural height (an empty band otherwise); the final spacer
    takes the free height when the multiple selection is collapsed.
    """
    layout = getattr(dw, 'verticalLayout_exploring_tabs_content', None)
    group = getattr(dw, 'mGroupBox_exploring_multiple_selection', None)
    if layout is None or group is None or layout.indexOf(group) < 0 or dw.property('fm_list_group_grows'):
        return False
    dw._fm_list_group_growth = _ListGroupGrowth(group, layout)
    dw.setProperty('fm_list_group_grows', True)
    return True


def apply_mockup_layout(dw: Any) -> None:
    """Every layout change of the design; each one is skipped on its own if the form differs."""
    for change in (merge_buffer_rows, pack_exploring_rail, size_section_tabs, rail_outside_scroll,
                   tighten_vertical_rhythm, align_key_columns, even_exploring_groups):
        try:
            change(dw)
        except Exception as exc:
            logger.warning(f"mockup layout change {change.__name__} skipped: {exc}")
