# -*- coding: utf-8 -*-
"""A horizontal rail that lists sections: one chip each, the open one with its name.

* It stands above the sections it lists: AGENT / EXPLORING at the top of the dock, FILTERING / EXPORTING /
  CONFIGURATION above the lower stack, and the sections a panel of QGIS holds (ui/layout/section_panels.py). It
  replaces the headers stacked one above the other: one row of 34 px whatever the number of sections.
* A click on a chip opens its section. A chip is dragged along the rail to put the sections in another order, and
  onto another rail to move its section there (the rail says which sections it takes).
* The names of the sections are never translated, as on the headers before.
* A project has as many custom panels as wanted: the chips the rail has no room for are behind a button at its end,
  « » », whose menu names them. The open section keeps its chip, and the sections of FilterMate keep theirs.

The order and the moves are plain rules (``drop_index``, ``moved``, ``parse_order``); the widget is at the end.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Iterable, List, Mapping, Optional, Sequence

from ..layout.section_registry import FieldView, REGISTRY

logger = logging.getLogger(__name__)

SECTION_MIME = "application/x-filtermate-section"
CHIP_NAME = "pushButton_rail_section"  # every chip bears this name: one rule of the style sheet for all
RAIL_NAME = "widget_section_rail"
TITLES = FieldView("title")
ICONS = FieldView("icon")
RAIL_HEIGHT = 34  # as a section header
CHIP_GAP = 6
MORE_NAME, MORE_WIDTH = "pushButton_rail_more", 24
ICON_SIZE = 16
# A widget that decides by itself what a dragged chip does on it (a rail, a panel of sections, the dock) bears this
# property; anywhere else in the application, the rail the chip comes from takes the drop (``_Catcher``).
TAKES_SECTIONS = "fm_takes_sections"


def drop_index(centres: Sequence[float], x: float) -> int:
    """Where a chip dropped at ``x`` goes among chips whose centres are ``centres`` (left to right, the dragged
    one left out): before the first chip whose centre is right of ``x``."""
    for index, centre in enumerate(centres):
        if x < centre:
            return index
    return len(centres)


def moved(order: Sequence[str], key: str, index: int) -> List[str]:
    """``order`` with ``key`` at ``index``, counted among the others: a chip moved along its rail, or come from
    another one."""
    others = [name for name in order if name != key]
    index = max(0, min(index, len(others)))
    return others[:index] + [key] + others[index:]


def fitting(order: Sequence[str], widths: Mapping[str, int], room: int, more: int, gap: int = CHIP_GAP,
            kept: Iterable[str] = ()) -> List[str]:
    """The chips a rail ``room`` px wide shows, in their order: all of them when they fit, else those of ``kept`` and
    as many others as fit beside the button of those left out, ``more`` px wide.

    Args:
        widths: The width each chip asks for.
        kept: The chips shown whatever the room (the open section, the sections of FilterMate).
    """
    def length(names):
        return sum(widths[name] + gap for name in names)

    names = list(order)
    if length(names) - gap <= room:
        return names
    always = set(kept)
    chosen = [name for name in names if name in always]
    for name in names:
        if name not in always:
            if length(chosen) + widths[name] + gap + more > room:
                break  # the first ones, without a hole: what follows is in the menu, in the same order
            chosen.append(name)
    return [name for name in names if name in chosen]


def named_order(value: Any, known: Iterable[str]) -> List[str]:
    """The sections ``known`` that the order kept in the settings names, as it names them, once each."""
    usual = list(known)
    if isinstance(value, str):
        names = [name.strip().lower() for name in value.split(",")]
    elif isinstance(value, (list, tuple)):
        names = [str(name).strip().lower() for name in value]
    else:
        names = []
    ordered: List[str] = []
    for name in names:
        if name in usual and name not in ordered:
            ordered.append(name)
    return ordered


def parse_order(value: Any, known: Iterable[str]) -> List[str]:
    """The order kept in the settings, for the sections ``known``: those it names first, as it names them, then
    the others in their usual order. Names it does not know, and repeats, are left out."""
    usual = list(known)
    ordered = named_order(value, usual)
    return ordered + [name for name in usual if name not in ordered]


def format_order(order: Iterable[str]) -> str:
    return ",".join(order)


def _rail_class():
    """The widget, made when Qt is there (the rules above are read without it)."""
    from qgis.PyQt.QtCore import QEvent, QMimeData, QObject, QPoint, QSize, Qt, QTimer, pyqtSignal
    from qgis.PyQt.QtGui import QDrag
    from qgis.PyQt.QtWidgets import QApplication, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QWidget

    class _Catcher(QObject):
        """While a chip is dragged: a widget of the application that knows nothing of sections (the map, another
        panel of QGIS) takes its drop all the same, and ``place`` says where. Without it nothing there accepts the
        drag, and QDrag.exec answers the same for a drop nobody took and for a drag given up with Escape: nothing
        tells them apart afterwards (Qt reports the button released in both cases, checked with a real pointer).

        It watches the windows of the application, not the application: a drag over a widget that ignores it goes
        up to its window (Qt passes DragEnter and DragMove to the parents), which then accepts it. A Python filter
        of the whole application gets the events of objects being destroyed too, and sip crashed converting one
        (QGIS 3.22, Qt 5.15.3, a real drag: sipSubClass_QgsGraphDirector, 17 November 2026)."""

        def __init__(self, key: str, parent: Any) -> None:
            super().__init__(parent)
            self.key = key
            self.place: Any = None
            self._windows: List[Any] = []

        def watch(self) -> None:
            """The windows shown that are not of FilterMate (they decide themselves) take a drop of the chip."""
            for window in QApplication.topLevelWidgets():
                try:
                    if not window.isVisible() or window.property(TAKES_SECTIONS):
                        continue
                    self._windows.append((window, window.acceptDrops()))
                    window.setAcceptDrops(True)
                    window.installEventFilter(self)
                except RuntimeError:
                    continue

        def unwatch(self) -> None:
            for window, accepted in self._windows:
                try:
                    window.removeEventFilter(self)
                    window.setAcceptDrops(accepted)
                except RuntimeError:  # the window went away
                    pass
            self._windows = []

        def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
            kind = event.type()
            if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
                return False
            try:
                if not isinstance(watched, QWidget) or SectionRail.dragged_key(event.mimeData()) != self.key:
                    return False
                event.acceptProposedAction()
                if kind == QEvent.Type.Drop:
                    try:
                        point = event.position().toPoint()  # Qt6
                    except AttributeError:
                        point = event.pos()
                    self.place = watched.mapToGlobal(point)
                return True
            except RuntimeError:  # the widget went away
                return False

    class SectionRail(QWidget):
        chosen = pyqtSignal(str)  # a click on the chip of this section
        reordered = pyqtSignal(list)  # its chips were dragged into this order
        dropped_in = pyqtSignal(str, int)  # the chip of this section, of another rail, was dropped here at this place
        dropped_out = pyqtSignal(str, QPoint)  # its chip was dropped where nothing took it, at this place of the screen
        menu_requested = pyqtSignal(str, QPoint)  # a right click on the chip of this section, at this place of the screen

        def __init__(self, parent: Any = None, accepts: Optional[Callable[[str], bool]] = None,
                     dark: Optional[Callable[[], bool]] = None, icons: Any = None) -> None:
            super().__init__(parent)
            self.setObjectName(RAIL_NAME)
            self._accepts = accepts or (lambda _key: False)
            self._dark = dark or (lambda: False)
            self._icons = icons
            self._order: List[str] = []
            self._chips: dict = {}
            self._hidden: set = set()
            self._measured = False
            self._notes: dict = {}  # what the tooltip of a chip says below its name
            self._current: Optional[str] = None
            self._press: Any = None
            self._trailer: Any = None
            self._dragging = False
            self._editing = None  # None keeps standalone/legacy rails compatible; the shared editor sets it.
            # Called with the key of a chip double clicked: True when it renamed what the chip names (a custom panel,
            # 22/12/2026), and the double click is then no second click; None: a double click is two clicks
            self.on_rename: Optional[Callable[[str], bool]] = None
            # The last press on a chip: its key, whether its section was open, when. The double click that follows
            # renames that chip, wherever the first click moved the chips (review of « Autour »)
            self._pressed: Any = None
            self._retired: List[Any] = []  # chips that left while one of them was dragged: deleted once it ends
            self._row_hover = None
            self._row_timer = QTimer(self)
            self._row_timer.setSingleShot(True)
            self._row_timer.setInterval(350)
            self._row_timer.timeout.connect(self._open_row_target)
            self.setProperty(TAKES_SECTIONS, True)
            self.setFixedHeight(RAIL_HEIGHT)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self._row = QHBoxLayout(self)
            self._row.setContentsMargins(0, 0, 0, 0)
            self._row.setSpacing(CHIP_GAP)
            self._more = QPushButton("»", self)  # the chips without room, named in its menu
            self._more.setObjectName(MORE_NAME)
            self._more.setFixedSize(MORE_WIDTH, RAIL_HEIGHT)
            self._more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._more.hide()
            self._more.clicked.connect(self._show_more)
            self._over: List[str] = []  # the sections whose chip has no room, in order
            self._row.addWidget(self._more)
            self._row.addStretch(1)
            self.setAcceptDrops(True)
            owner = self

            class _Chips(QObject):
                def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
                    return owner._on_chip_event(watched, event)

            self._filter = _Chips(self)

        # --- what it lists ------------------------------------------------------------

        def sections(self) -> List[str]:
            return list(self._order)

        def set_editing(self, enabled: bool) -> None:
            self._editing = bool(enabled)
            self._press = None
            if not enabled:
                self._row_timer.stop()
                self._row_hover = None
            for chip in self._chips.values():
                chip.setCursor(Qt.CursorShape.OpenHandCursor if enabled else Qt.CursorShape.PointingHandCursor)

        def _layout_editor(self):
            return getattr(getattr(self._icons, "dockwidget", None), "_fm_layout_editor", None)

        def shown_sections(self) -> List[str]:
            return [key for key in self._order if key not in self._hidden]

        def current(self) -> Optional[str]:
            return self._current

        def chip(self, key: str) -> Any:
            return self._chips.get(key)

        def set_sections(self, keys: Iterable[str]) -> None:
            """The sections listed, in this order; the chips of those that left go."""
            order = [key for key in keys if key in TITLES]
            for key in [name for name in self._chips if name not in order]:
                chip = self._chips.pop(key)
                self._row.removeWidget(chip)
                chip.hide()
                if self._dragging:  # it may be the chip whose mouse move started the drag, still being handled
                    self._retired.append(chip)
                else:
                    chip.setParent(None)
                    chip.deleteLater()
                self._hidden.discard(key)
            for key in order:
                if key not in self._chips:
                    self._chips[key] = self._make_chip(key)
                else:
                    self._name(key)
            self._order = order
            if self._current not in order:
                self._current = None
            self._lay_out()

        def set_notes(self, notes: Any) -> None:
            """A line below the name of a section, in the tooltip of its chip: ``{key: line}``."""
            self._notes = dict(notes)
            for key in self._chips:
                self._name(key)

        def _name(self, key: str) -> None:
            chip, note = self._chips[key], self._notes.get(key, "")
            chip.setToolTip(TITLES[key] + ("\n" + note if note else ""))
            chip.setAccessibleName(TITLES[key])
            chip.setAccessibleDescription(note)

        def set_shown(self, key: str, shown: bool) -> None:
            """Hide the chip of a section that is turned off, or shown elsewhere."""
            if shown:
                self._hidden.discard(key)
            else:
                self._hidden.add(key)
            self._fit_chips()

        def set_current(self, key: Optional[str]) -> None:
            """The open section: its chip is checked and shows its name; None with none open."""
            self._current = key if key in self._chips else None
            for name, chip in self._chips.items():
                chip.setChecked(name == self._current)
                chip.setText(TITLES[name] if name == self._current else "")
            self._fit_chips()

        # --- more sections than room ----------------------------------------------------

        def _beside_width(self) -> int:
            """What stands beside the chips (the button that creates a panel, the label of AGENT), with its gaps."""
            width = 0
            for index in range(self._row.count()):
                widget = self._row.itemAt(index).widget()
                if (widget is None or widget is self._more or widget.isHidden()
                        or widget in self._chips.values()):
                    continue
                width += max(widget.minimumSizeHint().width(), widget.minimumWidth()) + CHIP_GAP
            return width

        def _kept(self) -> List[str]:
            return [key for key in self.shown_sections()
                    if key == self._current or not (REGISTRY.get(key) is not None and REGISTRY.get(key).custom)]

        def _fit_chips(self) -> None:
            shown = self.shown_sections()
            widths = {key: self._chips[key].sizeHint().width() for key in shown if key in self._chips}
            shown = [key for key in shown if key in widths]
            room = self.width() - self._beside_width()
            inside = set(fitting(shown, widths, room, MORE_WIDTH, kept=self._kept()) if self._measured else shown)
            self._over = [key for key in shown if key not in inside]
            for key, chip in self._chips.items():
                if chip.isHidden() == (key in inside):
                    chip.setVisible(key in inside)
            if self._more.isHidden() == bool(self._over):
                self._more.setVisible(bool(self._over))
            if self._over:
                self._more.setToolTip("\n".join(TITLES[key] for key in self._over))
                self._more.setAccessibleName(self._more.toolTip())

        def overflow(self) -> List[str]:
            """The sections whose chip is behind « » »."""
            return list(self._over)

        def resizeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            super().resizeEvent(event)
            self._measured = True  # before its first size from its layout, a rail is 100 px wide: no room to judge by
            self._fit_chips()

        def minimumSizeHint(self) -> Any:  # noqa: N802 - Qt name
            """The chips that stay whatever the room: the dock may be narrower than all its panels side by side."""
            hint = super().minimumSizeHint()
            kept = self._kept()
            if len(kept) == len(self.shown_sections()):
                return hint
            width = sum(self._chips[key].sizeHint().width() + CHIP_GAP for key in kept if key in self._chips)
            return QSize(min(hint.width(), width + MORE_WIDTH + CHIP_GAP + self._beside_width()), hint.height())

        def more_menu(self) -> Any:
            """The menu of « » »: the sections without a chip, by name."""
            menu = QMenu(self)
            for key in self._over:
                action = menu.addAction(self._chips[key].icon(), TITLES[key])
                action.setObjectName("action_rail_more_" + key)
                action.triggered.connect(lambda _checked=False, name=key: self._on_clicked(name))
            return menu

        def _show_more(self) -> None:
            menu = self.more_menu()
            menu.aboutToHide.connect(menu.deleteLater)
            from .bubble_menu import bubble
            bubble(menu, self._more)
            menu.popup(self._more.mapToGlobal(QPoint(0, self._more.height())))

        def trailer(self) -> Any:
            """A muted label at the right of the rail (where the requests of AGENT go)."""
            if self._trailer is None:
                self._trailer = QLabel(self)
                self._trailer.setObjectName("label_section_rail_trailer")
                self._trailer.setTextFormat(Qt.TextFormat.PlainText)
                self._row.addWidget(self._trailer)
            return self._trailer

        def add_action(self, text: str, tooltip: str) -> Any:
            """An action beside the chips, outside their order and drag handling."""
            button = QPushButton(text, self)
            button.setToolTip(tooltip)
            button.setAccessibleName(tooltip)
            button.setFixedHeight(RAIL_HEIGHT)
            self._row.addWidget(button)
            return button

        def refresh_icons(self, dark: Optional[bool] = None) -> None:
            """The icons in the color of the theme (``dark`` when the caller knows it before the dock does)."""
            dark = bool(self._dark()) if dark is None else bool(dark)
            for key, chip in self._chips.items():
                try:
                    self._set_icon(key, chip, dark)
                except (ImportError, RuntimeError):  # nosec B110 - a retiring chip, or Qt unavailable
                    pass

        def _set_icon(self, key: str, chip: Any, dark: bool) -> None:
            section = REGISTRY.get(key)
            if section is not None and section.custom:
                if self._icons is not None:
                    self._icons.set_button_icon(chip, section.icon)
                return
            from ..styles.mockup_design import render_icon
            icon = render_icon(ICONS[key], dark)
            if icon is not None:
                chip.setIcon(icon)

        def move(self, key: str, index: int) -> bool:
            """The chip of ``key`` at ``index`` among the others shown; True when the order changed."""
            if key not in self._chips:
                return False
            shown = [name for name in self.shown_sections() if name != key]
            index = max(0, min(index, len(shown)))
            # Among all the sections: before the shown one it lands in front of, else after the last shown one.
            others = [name for name in self._order if name != key]
            at = others.index(shown[index]) if index < len(shown) else (
                others.index(shown[-1]) + 1 if shown else len(others))
            order = others[:at] + [key] + others[at:]
            if order == self._order:
                return False
            self._order = order
            self._lay_out()
            self.reordered.emit(list(order))
            return True

        # --- the chips ------------------------------------------------------------------

        def _new_chip(self) -> Any:
            return QPushButton(self)

        def _make_chip(self, key: str) -> Any:
            chip = self._new_chip()
            chip.setObjectName(CHIP_NAME)
            chip.setProperty("fm_section", key)
            chip.setCheckable(True)
            chip.setAcceptDrops(True)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            chip.setToolTip(TITLES[key])
            chip.setAccessibleName(TITLES[key])
            chip.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
            chip.setFixedHeight(RAIL_HEIGHT)
            chip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda pos, name=key, button=chip: self.menu_requested.emit(name, button.mapToGlobal(pos)))
            chip.clicked.connect(lambda _checked=False, name=key: self._on_clicked(name))
            chip.installEventFilter(self._filter)
            try:
                self._set_icon(key, chip, bool(self._dark()))
            except Exception:  # nosec B110 - a chip without its icon still names its section in its tooltip
                pass
            return chip

        def _lay_out(self) -> None:
            for chip in self._chips.values():
                self._row.removeWidget(chip)
            for position, key in enumerate(self._order):
                chip = self._chips[key]
                self._row.insertWidget(position, chip)
                chip.setVisible(key not in self._hidden)
            self.set_current(self._current)
            self.updateGeometry()

        def _on_clicked(self, key: str) -> None:
            self.set_current(self._current)  # the click toggled the chip: what is open is said by the owner
            self.chosen.emit(key)

        def _double_clicked(self, under: Optional[str]) -> bool:
            """A double click, on the chip ``under`` or beside the chips (None). It renames the chip of the press it
            follows, the first click of the two: that click opened its section, or folded it when it was open, and may
            have moved the chips under the pointer (an open chip shows its name). A section the first click folded is
            opened again, as the second click did. True: the double click is taken, it is no second click."""
            pressed, self._pressed = self._pressed, None
            if self.on_rename is None:
                return False
            key, was_open = under, False
            interval = QApplication.doubleClickInterval() / 1000 + 0.5
            if pressed is not None and time.monotonic() - pressed[2] <= interval:
                key, was_open = pressed[0], pressed[1]
            if key is None:
                return False
            self._press = None
            folded = was_open and self._current != key
            if folded:
                self.chosen.emit(key)  # its first click folded it: open again, as the second click did
            try:
                renamed = bool(self.on_rename(key))
            except Exception:  # noqa: BLE001 - from an event of Qt: the double click stays the clicks it was
                logger.exception("FilterMate: the rename of a section by a double click failed")
                renamed = False
            return renamed or folded

        def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            """The second press of a double click beside the chips: the first click moved them from under the
            pointer."""
            if event.button() == Qt.MouseButton.LeftButton and self._double_clicked(None):
                event.accept()
                return
            super().mouseDoubleClickEvent(event)

        # --- drag and drop --------------------------------------------------------------

        def _on_chip_event(self, chip: Any, event: Any) -> bool:
            kind = event.type()
            if kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
                key = self.dragged_key(event.mimeData())
                if key is not None and self.takes(key, event.source()):
                    if kind == QEvent.Type.Drop:
                        point = event.position().toPoint() if hasattr(event, "position") else event.pos()
                        self.drop(key, chip.mapTo(self, point).x(), event.source())
                    event.setDropAction(Qt.DropAction.MoveAction)
                    event.accept()
                    return True
                from .module_rows_drag import RowDrag
                row_id = RowDrag.row_id(event.mimeData())
                if row_id:
                    editor = self._layout_editor()
                    if editor is not None:
                        key = chip.property("fm_section")
                        accepted = editor.accept_rail_row(event, key)
                        if accepted and kind != QEvent.Type.Drop:
                            hover = ("layout", event.source(), key, row_id)
                            if self._row_hover != hover:
                                self._row_hover = hover
                                self._row_timer.start()
                        elif kind == QEvent.Type.Drop:
                            self._row_timer.stop()
                            self._row_hover = None
                        return accepted
                    controller = getattr(getattr(self._icons, "dockwidget", None), "_fm_modules", None)
                    key = chip.property("fm_section")
                    target = controller.tab(key[7:]) if controller is not None and key.startswith("module_") else None
                    source = event.source()
                    if target is None or not controller.can_move_row(source, target, row_id):
                        return False
                    if kind == QEvent.Type.Drop:
                        self._row_timer.stop()
                        self._row_hover = None
                        index = len(target.widgets())
                        if source._row_drag.running:
                            source._row_drag._handoff = target._row_drag, row_id, index
                        else:
                            target._row_drag.queue(source, row_id, index)
                    elif self._row_hover != (source, target, row_id):
                        self._row_hover = source, target, row_id
                        self._row_timer.start()
                    event.setDropAction(Qt.DropAction.MoveAction)
                    event.accept()
                    return True
            elif kind == QEvent.Type.DragLeave:
                self._row_timer.stop()
                self._row_hover = None
            if (kind == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton
                    and self._double_clicked(str(chip.property("fm_section")))):
                return True
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._press = (chip, event.pos())
                key = str(chip.property("fm_section"))
                self._pressed = (key, key == self._current, time.monotonic())
            elif kind == QEvent.Type.MouseButtonRelease:
                self._press = None
            elif kind == QEvent.Type.MouseMove and self._press is not None and self._press[0] is chip:
                if (event.pos() - self._press[1]).manhattanLength() >= QApplication.startDragDistance():
                    self._press = None
                    self._drag(chip)
                    return True
            return False

        def _open_row_target(self):
            if self._row_hover is None:
                return
            if self._row_hover[0] == "layout":
                _kind, source, key, row_id = self._row_hover
                editor = self._layout_editor()
                if editor is not None and editor.can_drop_row(source, row_id, key):
                    self.chosen.emit(key)
                return
            source, target, row_id = self._row_hover
            if target.accepts_row(source, row_id):
                self.chosen.emit(target.host_id())

        def _drag(self, chip: Any) -> None:
            key = chip.property("fm_section")
            data = QMimeData()
            data.setData(SECTION_MIME, str(key).encode("utf-8"))
            drag = QDrag(self)
            drag.setMimeData(data)
            drag.setPixmap(chip.grab())
            drag.setHotSpot(QPoint(chip.width() // 2, chip.height() // 2))
            chip.setDown(False)
            run = getattr(drag, "exec", None) or drag.exec_  # PyQt5 before 5.15 only has exec_
            catcher = self.catcher(str(key))
            catcher.watch()
            self._dragging = True
            editor = self._layout_editor()
            generation = editor._generation if editor is not None else None
            if editor is not None:
                editor.section_drag_started()
            try:
                run(Qt.DropAction.MoveAction)
            finally:
                self._dragging = False
                catcher.unwatch()
                drag.deleteLater()
            place = catcher.place
            catcher.deleteLater()  # one per drag: kept, they piled up as children of the rail
            current = editor is None or (not editor.closed and editor._generation == generation
                                          and not editor._project_changing)
            if not current:
                place = None  # A project switch cancelled this gesture; an identically named tab may now be new.
            self.finish_drag(str(key), place)
            if editor is not None and current:
                editor.section_drag_finished()

        def catcher(self, key: str) -> Any:
            """What takes the drop of the chip of ``key`` where nothing of FilterMate does (an event filter of the
            windows of the application, while the chip is dragged: ``watch``, ``unwatch``)."""
            return _Catcher(key, self)

        def finish_drag(self, key: str, place: Any) -> None:
            """The drag of the chip of ``key`` is over. ``place``: where it was dropped on a widget of the
            application that takes no section (the map, another panel of QGIS): its owner gives the section a
            panel there. A drag that nothing took changes nothing: given up with Escape, or dropped out of the
            windows of QGIS (on the desktop, another application)."""
            for chip in self._retired:
                chip.setParent(None)
                chip.deleteLater()
            self._retired = []
            self.set_current(self._current)
            if place is not None:
                self.dropped_out.emit(key, place)

        @staticmethod
        def dragged_key(mime: Any) -> Optional[str]:
            if mime is None or not mime.hasFormat(SECTION_MIME):
                return None
            return bytes(mime.data(SECTION_MIME)).decode("utf-8")

        def takes(self, key: Optional[str], source: Any) -> bool:
            """A chip of this rail is put elsewhere on it; one of another rail comes if the owner takes it."""
            if key is None:
                return False
            return key in self._chips if source is self else bool(self._accepts(key))

        def dragEnterEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            if self.takes(self.dragged_key(event.mimeData()), event.source()):
                event.acceptProposedAction()

        def dragMoveEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            if self.takes(self.dragged_key(event.mimeData()), event.source()):
                event.acceptProposedAction()

        def dropEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            key = self.dragged_key(event.mimeData())
            if not self.takes(key, event.source()):
                return
            try:
                x = event.position().x()  # Qt6
            except AttributeError:
                x = event.pos().x()
            if self.drop(key, x, event.source()):
                event.acceptProposedAction()

        def drop(self, key: str, x: float, source: Any = None) -> bool:
            """The chip of ``key`` dropped at ``x``: moved along this rail, or handed to the owner when it comes
            from another one. True when it was taken."""
            if not self.takes(key, source):
                return False
            shown = [name for name in self.shown_sections() if name != key]
            visible = [name for name in shown if name not in self._over]
            at = drop_index([self._chips[name].geometry().center().x() for name in visible], x)
            index = self._dropped_at(shown, visible, at)
            if source is self:
                self.move(key, index)
            else:
                self.dropped_in.emit(key, index)
            return True

        def _dropped_at(self, shown: Sequence[str], visible: Sequence[str], at: int) -> int:
            """The place among all the sections shown, those behind « » » included, of what is dropped before the
            ``at``-th one of those ``visible``."""
            return shown.index(visible[at]) if at < len(visible) else (shown.index(visible[-1]) + 1 if visible else 0)

    return SectionRail


_SECTION_RAIL = None


def rail_class() -> Any:
    """The class of the rails, for the row of tabs that extends it (ui/widgets/duo_tabs.py)."""
    global _SECTION_RAIL
    if _SECTION_RAIL is None:
        _SECTION_RAIL = _rail_class()
    return _SECTION_RAIL


def make_rail(parent: Any = None, accepts: Optional[Callable[[str], bool]] = None,
              dark: Optional[Callable[[], bool]] = None, icons: Any = None) -> Any:
    """A rail of sections (the class is made once, when Qt is there)."""
    return rail_class()(parent, accepts, dark, icons)
