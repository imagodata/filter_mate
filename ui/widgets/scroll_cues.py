"""Where a long panel is, seen at a glance and left in one step.

A thin scroll bar said nothing of what lay beyond the edge of the view: in a panel of eleven widgets read at its top,
the rows under it ended on a line as any panel ends. A shade along the edge of the view now says that there is more
beyond it, at the top and at the bottom, as long as there is; the right click on the scroll bar lists the widgets of
the panel and goes straight to the one chosen (``jump_rows``), as the menu of the panel does.

The shades are drawn over the content, inside the viewport, and let the pointer through. The page in the area may say
what covers the edges of its view (a bar pinned at its top, its footer floating at its bottom): ``cue_insets``.
"""
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, Qt
from qgis.PyQt.QtGui import QColor, QLinearGradient, QPainter
from qgis.PyQt.QtWidgets import QAbstractScrollArea, QMenu, QScrollArea, QWidget

CUES_NAME = "fm_scroll_cues"
TOP_NAME, BOTTOM_NAME = "widget_scroll_cue_top", "widget_scroll_cue_bottom"
SHADE = 10  # px: the height of a shade
GAP = 6  # px: above a row gone to, under what covers the top of the view
DARKEST = {False: 56, True: 150}  # the alpha of a shade at the edge, on a light and on a dark background


def _tr(text):
    return QCoreApplication.translate("ScrollCues", text)


def cues_of(beyond_top, beyond_bottom):
    """``(top, bottom)``: which edges of the view show a shade, from what is beyond each one."""
    return bool(beyond_top), bool(beyond_bottom)


def beyond(value, minimum, maximum):
    """``(above, below)``: whether a scroll bar at ``value`` has content above the view, and below it."""
    return value > minimum, value < maximum


def row_top(row, content, covered=0):
    """The value of the scroll bar that shows ``row`` (a widget in ``content``) from its top, under what covers
    the top of the view."""
    return max(0, row.mapTo(content, row.rect().topLeft()).y() - GAP - covered)


class _Shade(QWidget):
    """A gradient along one edge of the viewport, darkest at the edge."""

    def __init__(self, viewport, top):
        super().__init__(viewport)
        self.setObjectName(TOP_NAME if top else BOTTOM_NAME)
        self._top, self._is_dark = top, None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

    def _dark(self):
        """Whether the theme drawn is dark: read once, again when the style or the palette changes."""
        if self._is_dark is None:
            background = self.parentWidget().palette().color(self.parentWidget().backgroundRole())
            dark = background.lightness() < 128
            try:
                from ..styles.mockup_design import stylesheet_is_dark
                said = stylesheet_is_dark(self)
                dark = dark if said is None else said
            except ImportError:  # outside of the plugin (tests of this module alone)
                pass
            self._is_dark = dark
        return self._is_dark

    def changeEvent(self, event):  # noqa: N802 - Qt
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange, QEvent.Type.ParentChange):
            self._is_dark = None
        super().changeEvent(event)

    def paintEvent(self, _event):  # noqa: N802 - Qt
        edge, inner = QColor(0, 0, 0, DARKEST[self._dark()]), QColor(0, 0, 0, 0)
        gradient = QLinearGradient(0, 0, 0, self.height())
        gradient.setColorAt(0, edge if self._top else inner)
        gradient.setColorAt(1, inner if self._top else edge)
        painter = QPainter(self)
        painter.fillRect(self.rect(), gradient)
        painter.end()


class ScrollCues(QObject):
    """The shades and the menu of the scroll bar of ``area``: one per area (``attach``)."""

    @classmethod
    def attach(cls, area, rows=None):
        """The cues of ``area``, made once; ``rows`` () -> ``[(title, widget)]`` lists what the menu of its bar goes
        to, else the page in the area says it (``jump_rows``)."""
        cues = area.findChild(ScrollCues, CUES_NAME, Qt.FindChildOption.FindDirectChildrenOnly)
        if cues is None:
            cues = cls(area)
        if rows is not None:
            cues._rows = rows
        cues.update()
        return cues

    def __init__(self, area):
        super().__init__(area)
        self.setObjectName(CUES_NAME)
        self._area, self._rows = area, None
        viewport = area.viewport()
        self.top, self.bottom = _Shade(viewport, True), _Shade(viewport, False)
        bar = area.verticalScrollBar()
        bar.valueChanged.connect(self.update)
        bar.rangeChanged.connect(self.update)
        bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        bar.customContextMenuRequested.connect(self._bar_menu)
        viewport.installEventFilter(self)

    # --- the shades ---------------------------------------------------------------------

    def _insets(self):
        """``(top, bottom)``: the height covered at each edge of the view by what the page pins over it."""
        page = self._area.widget() if isinstance(self._area, QScrollArea) else None
        insets = getattr(page, "cue_insets", None)
        if callable(insets):
            try:
                top, bottom = insets()
                return max(0, int(top)), max(0, int(bottom))
            except (RuntimeError, TypeError, ValueError):
                pass
        return 0, 0

    def update(self, *_args):
        try:
            self._update()
        except RuntimeError:  # the area, its viewport or a shade is going away
            pass

    def _update(self):
        bar, viewport = self._area.verticalScrollBar(), self._area.viewport()
        above, below = beyond(bar.value(), bar.minimum(), bar.maximum())
        if isinstance(self._area, QScrollArea) and self._area.widget() is None:
            above = below = False  # its page taken out: Qt leaves the range of the bar as it was
        top, bottom = cues_of(above, below)
        covered_top, covered_bottom = self._insets()
        width = viewport.width()
        self.top.setGeometry(0, covered_top, width, SHADE)
        self.bottom.setGeometry(0, max(0, viewport.height() - covered_bottom - SHADE), width, SHADE)
        for shade, shown in ((self.top, top), (self.bottom, bottom)):
            shade.setVisible(shown)
            if shown:
                shade.raise_()  # over the page, and over a page put in the area after it
        if self.bottom.isVisible() or self.top.isVisible():
            page = self._area.widget() if isinstance(self._area, QScrollArea) else None
            pinned = [child for child in viewport.children()
                      if isinstance(child, QWidget) and child is not page and child not in (self.top, self.bottom)
                      and child.isVisible()]
            for child in pinned:  # a bar pinned over the view stays over its shade
                child.raise_()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() in (QEvent.Type.Resize, QEvent.Type.ChildAdded, QEvent.Type.ChildRemoved,
                            QEvent.Type.LayoutRequest):
            self.update()
        return False

    # --- the menu of the bar -----------------------------------------------------------

    def rows(self):
        """``[(title, widget)]``: what the menu of the bar goes to, in the order of the page."""
        rows = self._rows
        if rows is None:
            page = self._area.widget() if isinstance(self._area, QScrollArea) else None
            rows = getattr(page, "jump_rows", None)
        try:
            return list(rows()) if callable(rows) else []
        except RuntimeError:
            return []

    def fill(self, menu):
        """The entries of ``menu``: the top, each widget, the bottom."""
        top = menu.addAction(_tr("Top"))
        top.setObjectName("action_scroll_top")
        top.triggered.connect(lambda _checked=False: self._scroll(True))
        rows = self.rows()
        if rows:
            menu.addSeparator()
        for number, (title, widget) in enumerate(rows):
            action = menu.addAction(title or _tr("Widget {}").format(number + 1))
            action.setObjectName("action_scroll_to_row")
            action.triggered.connect(lambda _checked=False, row=widget: self.go_to(row))
        if rows:
            menu.addSeparator()
        bottom = menu.addAction(_tr("Bottom"))
        bottom.setObjectName("action_scroll_bottom")
        bottom.triggered.connect(lambda _checked=False: self._scroll(False))
        return menu

    def _scroll(self, top):
        try:
            bar = self._area.verticalScrollBar()
            bar.setValue(bar.minimum() if top else bar.maximum())
        except RuntimeError:  # the panel went while its menu was open
            pass

    def go_to(self, row):
        """Shows ``row`` from its top and gives it the keyboard: Tab goes into its fields, none of them takes the
        wheel (ui/widgets/wheel_guard.py)."""
        area = self._area
        try:
            page = area.widget()
            if page is None or not page.isAncestorOf(row):
                return
            covered = self._insets()[0]
            area.verticalScrollBar().setValue(row_top(row, page, covered))
            row.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:  # the row went with its panel
            pass

    def _bar_menu(self, pos):
        bar = self._area.verticalScrollBar()
        menu = self.fill(QMenu(bar))
        menu.setObjectName("menu_scroll_bar")
        menu.aboutToHide.connect(menu.deleteLater)
        try:
            from .bubble_menu import CURSOR, bubble
            bubble(menu, CURSOR)  # the bubble of the menus of FilterMate
        except ImportError:  # outside of the plugin (tests of this module alone)
            pass
        menu.popup(bar.mapToGlobal(pos))


def cue_area(widget):
    """The scroll area showing ``widget`` (its page), with its cues; None out of one."""
    viewport = widget.parentWidget()
    area = viewport.parentWidget() if viewport is not None else None
    if not isinstance(area, QAbstractScrollArea) or area.viewport() is not viewport:
        return None
    ScrollCues.attach(area)
    return area


def refresh_cues(viewport):
    """The cues of the area of ``viewport``, placed again (what covers its edges moved); none made."""
    area = viewport.parentWidget()
    cues = area.findChild(ScrollCues, CUES_NAME, Qt.FindChildOption.FindDirectChildrenOnly) if area else None
    if cues is not None:
        cues.update()
