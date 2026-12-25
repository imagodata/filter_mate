# -*- coding: utf-8 -*-
"""The sections listed by headers one above the other (``APP.DOCKWIDGET.SECTION_HEADERS`` = ``stacked``).

Each stack of the dock keeps its headers and a least of the section open in it. With many panels of widgets they need
more than the dock has: the tool box drew its last headers one over the other, and what was open above was a line high
(audit of 23/12/2026, fourteen panels). The splitter that holds the two stacks scrolls then, as one page, and what is
opened comes in view. While everything fits nothing changes, and with the row of tabs or the rails the splitter stands
in the dock as it always did.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional, Tuple

from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QFrame, QScrollArea, QWidget

from .section_registry import REGISTRY

logger = logging.getLogger("FilterMate")

PAGE_LEAST = 120  # px of an open section, while the two stacks fit in the dock
PAGE_SCROLLED = 260  # px of one once they scroll, or half of the dock: they cost no header its place then
LEAST_HEIGHT = 300  # px: the dock is never made higher by the area, nor squeezed by another panel in its column


class SectionsArea(QScrollArea):
    """Holds the splitter of the dock; as wide as it asks, and the scroll bar, there or not: a dock at its least width
    does not get wider, nor the map narrower, when the page starts to scroll."""

    resized = pyqtSignal()
    shown = pyqtSignal()

    def __init__(self, splitter: Any, parent: Any) -> None:
        super().__init__(parent)
        self.setObjectName("scrollArea_stacked_sections")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(splitter.sizePolicy())
        self._asked = QSize()
        filled = splitter.autoFillBackground()
        self.setWidget(splitter)
        splitter.setAutoFillBackground(filled)  # the ground is the one of the dock
        self.viewport().setAutoFillBackground(False)

    def _wide(self) -> int:
        inner, bar = self.widget(), self.verticalScrollBar()
        if inner is None:
            return 0
        return max(inner.minimumWidth(), inner.minimumSizeHint().width()) + bar.sizeHint().width()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        inner = self.widget()
        return QSize(self._wide(), min(LEAST_HEIGHT, inner.minimumSizeHint().height()) if inner is not None else 0)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        inner = self.widget()
        return inner.sizeHint().expandedTo(self.minimumSizeHint()) if inner is not None else super().sizeHint()

    def event(self, event: Any) -> bool:
        done = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and self.minimumSizeHint() != self._asked:
            self._asked = self.minimumSizeHint()
            self.updateGeometry()
        return done

    def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().resizeEvent(event)
        if event.size().height() != event.oldSize().height():
            self.resized.emit()

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self.shown.emit()

    def focusNextPrevChild(self, onward: bool) -> bool:  # noqa: N802 - Qt name
        """What Tab reaches is brought in view. Not the field Qt gives the keyboard to when the one that had it is
        hidden, its section folded, or disabled: the page would leave what the user clicked."""
        bar, held = self.verticalScrollBar(), QApplication.focusWidget()
        at, gone = bar.value(), held is not None and not (held.isVisible() and held.isEnabled())
        done = super().focusNextPrevChild(onward)
        if gone:
            bar.setValue(at)
        return done


def in_place(splitter: Any) -> Any:
    """What stands in the layouts of the dock for ``splitter``: the area that holds it, or itself."""
    viewport = splitter.parentWidget()
    area = viewport.parentWidget() if viewport is not None else None
    return area if isinstance(area, SectionsArea) and area.widget() is splitter else splitter


class StackedHeaders(QObject):
    """The splitter of one ``DockSections`` while its headers are stacked."""

    def __init__(self, sections: Any) -> None:
        super().__init__(sections)
        self._sections, self._splitter = sections, sections._splitter
        self._area: Optional[SectionsArea] = None
        self._labels: Dict[str, Any] = {}  # the icons of the headers of the custom panels
        self._open: Tuple[Optional[str], Optional[str]] = (None, None)
        self._least = 0  # the least height the splitter had in the dock
        self._again = QTimer(self)
        self._again.setSingleShot(True)
        self._again.setInterval(0)
        self._again.timeout.connect(sections._fit)
        self._shower = QTimer(self)  # once what was opened is laid out
        self._shower.setSingleShot(True)
        self._shower.setInterval(50)
        self._shower.timeout.connect(self._show_opened)
        self._asked: Optional[str] = None  # the section asked for, shown before one that opened with it
        self._wanted: Optional[str] = None
        self._needed = -1  # what the layout of the upper stack asked last
        self._given: Dict[str, int] = {}  # the height each open section was given while the page scrolls
        self._followed: Tuple[Any, ...] = ()  # the pages of the sections open
        self._grown = QTimer(self)  # one of them was laid out again
        self._grown.setSingleShot(True)
        self._grown.setInterval(0)
        self._grown.timeout.connect(self._give_more)
        self._later = QTimer(self)  # asked again once the button of the mouse is let go
        self._later.setSingleShot(True)
        self._later.setInterval(200)
        self._later.timeout.connect(self._give_more)
        self._seen = QTimer(self)  # once the page no longer scrolls
        self._seen.setSingleShot(True)
        self._seen.setInterval(150)
        self._seen.timeout.connect(self._read_what_shows)

    # --- the area ---------------------------------------------------------------------------------------------------

    def hold(self, on: bool) -> None:
        """The splitter in the area (``on``), or in the dock again, at the same place of the same layout."""
        from .dock_chrome import _layout_holding
        splitter = self._splitter
        now = in_place(splitter)
        if on == (now is not splitter):
            return
        parent = now.parentWidget()
        layout = _layout_holding(parent, now) if parent is not None else None
        if layout is None or not hasattr(layout, "insertWidget"):
            return  # not where the .ui puts it: left alone
        focus = QApplication.focusWidget()
        focus = focus if focus is not None and splitter.isAncestorOf(focus) else None
        at, stretch = layout.indexOf(now), 0
        if hasattr(layout, "stretch"):
            stretch = layout.stretch(at)
        layout.removeWidget(now)
        if on:
            self._least = splitter.minimumHeight()
            self._area = SectionsArea(splitter, parent)
            self._area.resized.connect(self._again.start)
            self._area.shown.connect(self._shown_again)
            self._area.verticalScrollBar().valueChanged.connect(lambda _value: self._seen.start())
            self._area.verticalScrollBar().rangeChanged.connect(lambda _least, most: self._free_handle(most == 0))
            self._sections.top.installEventFilter(self)
            layout.insertWidget(at, self._area, stretch)
            self._area.show()
            self._open = (None, None)
        else:
            filled = splitter.autoFillBackground()
            now.takeWidget()
            splitter.setParent(parent)
            splitter.setAutoFillBackground(filled)
            splitter.setMinimumHeight(self._least)
            layout.insertWidget(at, splitter, stretch)
            self._sections.top.removeEventFilter(self)
            self._free_handle(True)
            self._follow_pages()
            for timer in (self._again, self._shower, self._seen, self._grown, self._later):
                timer.stop()
            self._area, self._asked, self._wanted, self._given = None, None, None, {}
            now.hide()
            now.deleteLater()
        splitter.show()
        if focus is not None:  # Qt takes the keyboard from what changes parent
            try:
                focus.setFocus(Qt.FocusReason.OtherFocusReason)
            except RuntimeError:  # the editor of the setting just chosen, gone meanwhile
                pass

    def scrolls(self) -> bool:
        """The two stacks need more than the dock has: each is at its least."""
        return self._area is not None and self._area.verticalScrollBar().maximum() > 0

    def _free_handle(self, on: bool) -> None:
        """The handle between the two stacks is off while the page scrolls: each is at its least, and it would move
        nothing (25/12/2026: it still had its cursor, its colour under the pointer, and gave way to nothing)."""
        try:
            handle = self._splitter.handle(1) if self._splitter.count() > 1 else None
            if handle is not None:
                handle.setEnabled(on)  # whatever ``isEnabled`` says: it is False too in a dock that is off
        except RuntimeError:  # the dock went away
            pass

    def _follow_pages(self, *keys: Optional[str]) -> None:
        """The pages of the sections ``keys`` say when they are laid out again; those followed before no longer do."""
        pages = tuple(page for page in (self._sections._pages.get(key) for key in keys if key) if page is not None)
        if pages == self._followed:
            return
        for page in self._followed:
            try:
                page.removeEventFilter(self)
            except RuntimeError:  # gone with its panel
                pass
        self._followed = pages
        for page in pages:
            page.installEventFilter(self)

    def _give_more(self) -> None:
        """A section open while the page scrolls shows more than when it opened (its values are read, a group of it is
        unfolded): it gets that height, up to its share. One that shows less keeps its own until another opens: what
        is under the pointer, below, would move. Nothing moves under a button held, nor in a session of the layout."""
        try:
            if self._area is None or not self.scrolls() or self._sections.room._frozen():
                return
            if any(self._whole(key, self._most()) > high for key, high in self._given.items()):
                if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
                    self._later.start()
                else:
                    self._again.start()
        except RuntimeError:  # the dock went away
            pass

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        """The upper stack asks for more, or less, while it is open (the bar of a layout session, a request of AGENT
        of several lines): the height set on it takes the place of what it asks, until it is set again. A page open in
        one of the two stacks was laid out again: ``_give_more``."""
        if event.type() == QEvent.Type.LayoutRequest and any(watched is page for page in self._followed):
            self._grown.start()
        elif event.type() == QEvent.Type.LayoutRequest:
            try:
                needed = self._sections._top_layout.minimumSize().height()
                if needed != self._needed:
                    self._needed = needed
                    self._again.start()
            except (AttributeError, RuntimeError):  # the dock went away
                pass
        return False

    def _read_what_shows(self) -> None:
        """The figures of a panel out of view wait until it is seen: scrolled in view, no ``Show`` says so."""
        driver = getattr(getattr(self._sections._dock, "_fm_modules", None), "_driver", None)
        read = getattr(driver, "hosts_scrolled", None)
        if callable(read):
            try:
                read()
            except RuntimeError:  # a panel went away with the plugin
                logger.debug("The panels in view were not read", exc_info=True)

    # --- the room of each stack --------------------------------------------------------------------------------------

    def pages(self, above: Optional[str], below: Optional[str], high: Callable[[int, int], int]) -> Tuple[int, int]:
        """The least heights of the sections open ``above`` and ``below`` (0 for none): ``PAGE_LEAST`` while the page
        they make (``high`` gives its height) fits in the dock, else what they show, up to half of the dock."""
        least = (PAGE_LEAST if above else 0, PAGE_LEAST if below else 0)
        room = self._area.viewport().height() if self._area is not None else 0
        given, self._given = self._given, {}
        if self._area is None or high(*least) <= room:
            return least
        most = self._most()
        if set(given) != {key for key in (above, below) if key}:
            given = {}  # another section opened, or one was folded: each as high as what it shows now
        shown = [max(self._whole(key, most), min(most, given.get(key, 0))) if key else 0 for key in (above, below)]
        self._given = {key: height for key, height in zip((above, below), shown) if key}
        return shown[0], shown[1]

    def _most(self) -> int:
        """The height a section open gets at the most while the page scrolls."""
        return max(PAGE_SCROLLED, self._area.viewport().height() // 2)

    def _whole(self, key: Optional[str], most: int) -> int:
        page = self._sections._pages.get(key) if key else None
        if page is None:
            return 0
        natural = getattr(page, "natural_height", None)
        height = natural() if callable(natural) else page.sizeHint().height()
        return max(PAGE_LEAST, min(most, int(height)))

    def keep(self) -> None:
        """The page is as high as its two stacks ask, plus the margins its style gives the splitter: Qt leaves those
        out of the least height of one, and the last title of the upper stack went under the first of the lower one."""
        splitter = self._splitter
        if self._area is not None:
            around = splitter.height() - splitter.contentsRect().height()
            splitter.setMinimumHeight(splitter.minimumSizeHint().height() + max(0, around))
            self._seen.start()  # what is under a stack that went lower is seen now

    # --- what is opened comes in view --------------------------------------------------------------------------------

    def ask(self, key: Optional[str]) -> None:
        """The section ``key`` is asked for, by a click or by other code: it is shown, open already or not."""
        if key and self._area is not None:
            self._asked = key
            self._shower.start()

    def follow(self, above: Optional[str], below: Optional[str]) -> None:
        """The section just opened is shown, its header with it: the one asked for, when two open together."""
        before, self._open = self._open, (above, below)
        self._follow_pages(above, below)
        opened = [key for key, last in ((below, before[1]), (above, before[0])) if key and key != last]
        if opened and before != (None, None):
            self._wanted = opened[0]
            self._shower.start()

    def _shown_again(self) -> None:
        """The dock shows: what opened while it was closed, or behind another tab, comes in view."""
        if self._asked or self._wanted:
            self._shower.start()

    def _show_opened(self) -> None:
        area, asked, wanted = self._area, self._asked, self._wanted
        try:
            if area is not None and not area.isVisible():
                return  # kept for when it shows (``_shown_again``)
            self._asked = self._wanted = None
            # Open in its stack still: one that left for its own panel meanwhile is no longer under the splitter, and
            # ``mapTo`` of what is not under it ends QGIS with Qt 5
            key = next((name for name in (asked, wanted) if name and self._sections._open_in_stack(name)), None)
            header, page = self._header(key), self._sections._pages.get(key)
            if area is None or header is None or page is None or not page.isVisible() or not all(
                    self._splitter.isAncestorOf(widget) for widget in (header, page)):
                return
            bar = area.verticalScrollBar()
            top = header.mapTo(self._splitter, QPoint(0, 0)).y()
            holder = page.parentWidget()  # the area the page scrolls in is what is seen of it
            foot = holder.mapTo(self._splitter, QPoint(0, holder.height())).y() if (
                isinstance(holder.parentWidget(), QScrollArea)) else page.mapTo(
                self._splitter, QPoint(0, page.height())).y()
            if top < bar.value():
                bar.setValue(top)
            elif foot > bar.value() + area.viewport().height():
                bar.setValue(min(top, foot - area.viewport().height()))
        except RuntimeError:  # the dock went away
            pass

    def _header(self, key: Optional[str]) -> Any:
        sections = self._sections
        if key in sections._headers:
            return sections._headers[key]
        page = sections._pages.get(key) if key else None
        return sections._bottom_header_at(sections._toolbox.indexOf(page)) if page is not None else None

    # --- the icons of the custom panels ------------------------------------------------------------------------------

    def dress(self) -> None:
        """The headers of the custom panels as those of FilterMate: as high, their icon at the left."""
        from .mockup_layout import _section_icon_label
        for key, page in self._sections._pages.items():
            section = REGISTRY.get(key)
            header = self._header(key) if section is not None and section.custom else None
            if header is None:
                continue
            label = getattr(header, "icon_label", None) or header.findChild(QWidget, "label_section_icon")
            if label is None:
                label = _section_icon_label(header)
                label.show()
            self._labels[key] = label
        self._labels = {key: label for key, label in self._labels.items() if key in self._sections._pages}
        self.refresh_icons()

    def refresh_icons(self) -> None:
        """In the colours of the theme (``update_section_icons`` asks it)."""
        manager = getattr(self._sections._dock, "_icon_manager", None)
        draw = getattr(manager, "get_icon", None)
        for key, label in list(self._labels.items()):
            try:
                section = REGISTRY.get(key)
                icon = draw(section.icon) if callable(draw) and section is not None else None
                drawn = icon is not None and not icon.isNull()
                label.setVisible(drawn)
                if drawn:
                    label.setPixmap(icon.pixmap(64, 64))
            except RuntimeError:  # its panel went away
                self._labels.pop(key, None)
