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
from qgis.PyQt.QtWidgets import QFrame, QScrollArea, QWidget

from .section_registry import REGISTRY

logger = logging.getLogger("FilterMate")

PAGE_LEAST = 120  # px of an open section, while the two stacks fit in the dock
PAGE_SCROLLED = 260  # px of one once they scroll, or half of the dock: they cost no header its place then
LEAST_HEIGHT = 300  # px: the dock is never made higher by the area, nor squeezed by another panel in its column


class SectionsArea(QScrollArea):
    """Holds the splitter of the dock; as wide as it asks, with the scroll bar when there is one."""

    resized = pyqtSignal()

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
        return max(inner.minimumWidth(), inner.minimumSizeHint().width()) + (
            bar.sizeHint().width() if bar.isVisibleTo(self) else 0)  # Qt hides what holds the bar, not the bar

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
        at, stretch = layout.indexOf(now), 0
        if hasattr(layout, "stretch"):
            stretch = layout.stretch(at)
        layout.removeWidget(now)
        if on:
            self._least = splitter.minimumHeight()
            self._area = SectionsArea(splitter, parent)
            self._area.resized.connect(self._again.start)
            self._area.verticalScrollBar().valueChanged.connect(lambda _value: self._seen.start())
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
            for timer in (self._again, self._shower, self._seen):
                timer.stop()
            self._area, self._asked, self._wanted = None, None, None
            now.hide()
            now.deleteLater()
        splitter.show()

    def scrolls(self) -> bool:
        """The two stacks need more than the dock has: each is at its least."""
        return self._area is not None and self._area.verticalScrollBar().maximum() > 0

    def eventFilter(self, _watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        """The upper stack asks for more, or less, while it is open (the bar of a layout session, a request of AGENT
        of several lines): the height set on it takes the place of what it asks, until it is set again."""
        if event.type() == QEvent.Type.LayoutRequest:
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
            read()

    # --- the room of each stack --------------------------------------------------------------------------------------

    def pages(self, above: Optional[str], below: Optional[str], high: Callable[[int, int], int]) -> Tuple[int, int]:
        """The least heights of the sections open ``above`` and ``below`` (0 for none): ``PAGE_LEAST`` while the page
        they make (``high`` gives its height) fits in the dock, else what they show, up to half of the dock."""
        least = (PAGE_LEAST if above else 0, PAGE_LEAST if below else 0)
        room = self._area.viewport().height() if self._area is not None else 0
        if self._area is None or high(*least) <= room:
            return least
        most = max(PAGE_SCROLLED, room // 2)
        return self._whole(above, most), self._whole(below, most)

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
        opened = [key for key, last in ((below, before[1]), (above, before[0])) if key and key != last]
        if opened and before != (None, None):
            self._wanted = opened[0]
            self._shower.start()

    def _show_opened(self) -> None:
        asked, wanted, self._asked, self._wanted = self._asked, self._wanted, None, None
        try:
            key = asked if asked is not None and self._sections._open_in_stack(asked) else wanted
            area, header, page = self._area, self._header(key), self._sections._pages.get(key)
            if area is None or header is None or page is None or not page.isVisible():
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
        title = sections._toolbox.itemText(sections._toolbox.indexOf(page)) if page is not None else ""
        return next((button for button in sections._bottom_headers() if button.text() == title), None)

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
