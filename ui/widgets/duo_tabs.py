# -*- coding: utf-8 -*-
"""The row at the top of the dock: AGENT, a tab for each duo of panels, EXPORTING, the list of them all and « + ».

It is a rail of sections (ui/widgets/section_rail.py) whose chips stand for what opens together (core/modules/tabs.py):
they are dragged, dropped on and right-clicked in the same way. AGENT, EXPORTING and the two buttons keep their place
whatever the number of panels; the tabs share the room between them, and the list names those without any.

With the two halves of the dock chosen separately, it lists the panels above, and a second row, over the lower half,
those below (``serve_half``): its tabs only, and the list when some of them have no room.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QPoint, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QMenu, QPushButton

from ...core.modules.tabs import CONFIGURATION, FIXED
from ...core.modules.duos import AGENT
from ..layout.section_registry import REGISTRY
from .section_rail import rail_class

ROW_HEIGHT = 32
SQUARE = 32  # px: the width of a button that shows its icon only
GAP = 4
NAME_MOST = 150  # px: the widest a tab that is not open gets, longer names are elided
NAME_LEAST = 56  # px: what a narrow dock leaves the open tab
PADDING = 10  # px on each side of the name, as in mockup.qss
BADGE = 16  # px: the disc with the number of criteria


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def _plain(name: str) -> str:
    """As the text of a button or a menu: a lone & would make a shortcut and vanish."""
    return name.replace("&", "&&")


class TabChip(QPushButton):
    """A tab: its name, and the number of criteria chosen in its panels when there is one."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.setProperty("fm_tab", "true")
        self._count = 0

    def set_count(self, count: int) -> None:
        if count != self._count:
            self._count = count
            self.updateGeometry()
            self.update()

    def count(self) -> int:
        return self._count

    def name_width(self, text: str) -> int:
        """The width the chip asks for to show ``text``, its number included."""
        # + 2 for the borders, + 2: Qt elides a text of fractional width at its integer advance
        return self.fontMetrics().horizontalAdvance(text) + 2 * PADDING + 4 + (BADGE + 5 if self._count else 0)

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().paintEvent(event)
        if not self._count or not self.text():
            return
        from ..styles.mockup_design import plugin_is_dark, tokens
        colors = tokens(plugin_is_dark(self))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        disc = QRectF(self.width() - PADDING - BADGE + 2, (self.height() - BADGE) / 2, BADGE, BADGE)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors["fm_accent"]))
        painter.drawEllipse(disc)
        font = painter.font()
        font.setPixelSize(10)
        painter.setFont(font)
        painter.setPen(QColor(colors["fm_accent_text"]))
        painter.drawText(disc, Qt.AlignmentFlag.AlignCenter, str(self._count) if self._count < 10 else "9+")
        painter.end()


def _tabs_class():
    rail = rail_class()

    class DuoTabs(rail):
        def __init__(self, *args: Any, **options: Any) -> None:
            self._names: Dict[str, Tuple[str, str]] = {}
            self._resting = ""
            self._counts: Dict[str, int] = {}
            self._below = False  # the row of the lower half
            self._halved = False  # each half is chosen separately: EXPLORING and FILTERING have their own icons
            self._elsewhere: List[Tuple[str, str]] = []  # the panels of the other half, while its row is hidden
            self._chain: Any = None  # (whether the halves open together, what parts them or puts them together)
            super().__init__(*args, **options)
            self.setObjectName("widget_duo_tabs")
            self.setFixedHeight(ROW_HEIGHT)
            self._row.setSpacing(GAP)
            self._more.setText("")
            self._more.setObjectName("pushButton_duo_list")
            self._more.setFixedSize(SQUARE, ROW_HEIGHT)
            self._more.setToolTip(_tr("Every panel"))
            self._more.setAccessibleName(_tr("Every panel"))
            self._create = QPushButton("+", self)
            self._create.setObjectName("pushButton_duo_create")
            self._create.setFixedSize(SQUARE, ROW_HEIGHT)
            self._create.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._creator: Any = None
            self._creating = False  # the page of « + » is open
            self.left_creating: Any = None  # called when another section opens under that page
            self.on_theme: Any = None  # called once its icons took the colours of another theme
            self._create.clicked.connect(self._on_create)

        def serve_half(self) -> None:
            """The row of the lower half: « + » and the list of them all stay in the row at the top."""
            self._below = True
            self._create.hide()

        def set_chain(self, linked: Any, part: Any) -> None:
            """The list says whether the two halves open together, and changes it. ``linked``: called, None while
            there is nothing to part."""
            self._chain = (linked, part)

        # --- what it lists --------------------------------------------------------------

        def set_tabs(self, keys: Sequence[str], names: Mapping[str, Tuple[str, str]], current: Optional[str],
                     counts: Mapping[str, int], resting: str = "", halved: bool = False) -> None:
            """``keys``: the sections that stand for each button, AGENT first, EXPORTING and CONFIGURATION last.
            ``names``: ``{key: (name, what it opens)}`` of the tabs. ``counts``: their criteria. ``resting``: the tab
            to come back to when none is open. ``halved``: the tabs of one half, chosen separately."""
            redrawn, self._halved = halved != self._halved, halved
            self._resting = resting
            self._names, self._counts = dict(names), dict(counts)
            self._hidden = set()
            before, self._current = self._current, current
            if list(keys) != self._order:
                self.set_sections(keys)
                self._draw_icons(bool(self._dark()))
            else:
                for key in self._order:
                    self._name(key)
                if redrawn:
                    self._draw_icons(bool(self._dark()))
                self.set_current(current)
            if self._creating and current != before and self.left_creating is not None:
                self.left_creating()  # another section opened under the page of « + », whoever opened it

        def set_elsewhere(self, entries: Iterable[Tuple[str, str]]) -> None:
            """``(section, name)`` of the panels of the other half while its row is not there: the list has them."""
            self._elsewhere = list(entries)

        def set_counts(self, counts: Mapping[str, int]) -> None:
            """Only the numbers changed: a choice was made, or taken back."""
            if dict(counts) != self._counts:
                self._counts = dict(counts)
                self._fit_chips()

        def set_creator(self, button: Any) -> None:
            """The button that creates a panel, hidden with the rails: « + » presses it."""
            self._creator = button
            self._create.setToolTip(button.toolTip())
            self._create.setAccessibleName(button.toolTip())

        def _on_create(self) -> None:
            if self._creator is not None and self._creator.isEnabled():
                self._creator.click()
            self.set_creating(self._creating)  # the click checked it, or not: the page says what it is

        def set_creating(self, on: bool) -> None:
            """The page of « + » stands over the panels: « + » is the button pressed, not the tab it covers."""
            self._creating = on
            self._create.setCheckable(on)
            self._create.setChecked(on)
            for name, chip in self._chips.items():
                chip.setChecked(name == self._current and not on)

        def _new_chip(self) -> Any:
            return TabChip(self)

        def _name(self, key: str) -> None:
            if key not in self._names:
                return super()._name(key)
            name, opens = self._names[key]
            chip = self._chips[key]
            chip.setToolTip(opens)
            chip.setAccessibleName(name)
            chip.setAccessibleDescription(opens if opens != name else "")

        def _set_icon(self, key: str, chip: Any, dark: bool) -> None:
            section = REGISTRY.get(key)
            if section is not None and section.custom:
                return  # its name tells a custom panel: most of them have the same icon
            if key in self._names and not self._halved:
                from ..styles.mockup_design import render_icon
                icon = render_icon("filter", dark)  # the duo of FilterMate: it filters by what it explores
                if icon is not None:
                    chip.setIcon(icon)
                return
            super()._set_icon(key, chip, dark)

        def _draw_icons(self, dark: bool) -> None:
            super().refresh_icons(dark)
            from ..styles.mockup_design import render_icon
            icon = render_icon("list", dark)
            if icon is not None:
                self._more.setIcon(icon)

        def refresh_icons(self, dark: Optional[bool] = None) -> None:
            dark = bool(self._dark()) if dark is None else bool(dark)
            self._draw_icons(dark)
            if self.on_theme is not None:
                self.on_theme(dark)

        # --- what has room ----------------------------------------------------------------

        def set_current(self, key: Optional[str]) -> None:
            self._current = key if key in self._chips else None
            for name, chip in self._chips.items():
                chip.setChecked(name == self._current and not self._creating)
            self._fit_chips()

        def _is_tab(self, key: str) -> bool:
            return key in self._names

        def _is_native(self, key: str) -> bool:
            section = REGISTRY.get(key)
            return self._is_tab(key) and not (section is not None and section.custom)

        def _fixed_shown(self) -> List[str]:
            """AGENT and EXPORTING always; CONFIGURATION while it is open, else in the list."""
            return [key for key in self._order if key in FIXED and (key != CONFIGURATION or key == self._current)]

        def _fit_chips(self) -> None:
            fixed = self._fixed_shown()
            tabs = [key for key in self._order if self._is_tab(key)]
            named_fixed = [key for key in fixed if key == self._current and key != AGENT]
            widths = {}
            for key in fixed:
                text = REGISTRY.get(key).title if key in named_fixed else ""
                self._chips[key].ensurePolished()  # measured in the font of the style sheet
                self._chips[key].setText(text)
                widths[key] = self._chips[key].name_width(text) + 22 if text else SQUARE
            room = self.width() if self._measured else 10 ** 6
            room -= sum(widths.values()) + GAP * len(fixed) + (0 if self._below else 2 * (SQUARE + GAP))
            shown, opened = self._share(tabs, room)
            if self._below and len(shown) < len(tabs):
                shown, opened = self._share(tabs, room - SQUARE - GAP)  # the list names the others
            self._over = [key for key in tabs if key not in shown]
            for key, chip in self._chips.items():
                inside = key in shown or key in fixed
                if key in shown:
                    icon_only = self._is_native(key) and key != opened and shown[key] == SQUARE
                    chip.set_count(0 if icon_only else self._counts.get(key, 0))
                    widths[key] = shown[key]
                    chip.setText("" if icon_only else _plain(self._elided(chip, key, shown[key])))
                if inside:
                    chip.setFixedWidth(widths[key])
                if not inside:
                    chip.hide()  # said, also of a new one: the layout shows those nobody hid
                elif chip.isHidden():
                    chip.show()
            self._more.setVisible(bool(self._over) or not self._below)

        def _share(self, tabs: Sequence[str], room: int) -> Tuple[Dict[str, int], Optional[str]]:
            """The tabs that have a place in ``room`` with their width, and the one named first. Each half chosen
            separately, the open section of FilterMate, whose line has its name, gives its own up to the others."""
            shown, opened = self._placed(tabs, room)
            if self._halved and len(shown) < len(tabs) and opened is not None and self._is_native(opened):
                shown, opened = self._placed(tabs, room, named=False)
            return shown, opened

        def _placed(self, tabs: Sequence[str], room: int,
                    named: bool = True) -> Tuple[Dict[str, int], Optional[str]]:
            shown: Dict[str, int] = {}
            # The open tab, or the one to come back to from AGENT: named first. The duo of FilterMate is an icon
            # beside it, always there as AGENT is; the others follow while they have room.
            opened = self._current if self._current in tabs else self._resting if self._resting in tabs else None
            if opened and self._is_native(opened) and (not named or opened != self._current
                                                       and self._wanted(opened) > room):
                opened = None  # its icon says more than its name cut
            natives = [key for key in tabs if self._is_native(key) and key != opened]
            if opened and opened != self._current and room - len(natives) * (SQUARE + GAP) < min(
                    self._wanted(opened), NAME_LEAST + (BADGE + 5 if self._counts.get(opened) else 0)):
                opened = None  # beside EXPORTING: its place is in the list, rather than « … »
            if opened is not None:
                shown[opened] = max(NAME_LEAST, min(self._wanted(opened), room - len(natives) * (SQUARE + GAP)))
                room -= shown[opened] + GAP
            for key in tabs:
                if key == opened:
                    continue
                alone = key in natives and (opened is not None or not named or key == self._resting)
                wanted = SQUARE if alone else min(self._wanted(key), NAME_MOST)
                if wanted > room:
                    break  # the first ones, without a hole: the others are in the list, in the same order
                shown[key] = wanted
                room -= wanted + GAP
            return shown, opened

        def _wanted(self, key: str) -> int:
            chip = self._chips[key]
            chip.ensurePolished()
            chip.set_count(self._counts.get(key, 0))
            return chip.name_width(self._names[key][0]) + (22 if self._is_native(key) else 0)

        def _elided(self, chip: Any, key: str, width: int) -> str:
            name = self._names[key][0]
            room = width + 2 - (chip.name_width("") + (22 if self._is_native(key) else 0))
            return chip.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, max(0, room))

        def minimumSizeHint(self) -> Any:  # noqa: N802 - Qt name
            """The buttons that stay, and the open tab with its name cut: a narrow dock keeps them."""
            fixed = len(self._fixed_shown()) + (1 if self._below else 2)
            return QSize(fixed * (SQUARE + GAP) + NAME_LEAST, ROW_HEIGHT)

        def sizeHint(self) -> Any:  # noqa: N802 - Qt name
            return QSize(max(300, self.minimumSizeHint().width()), ROW_HEIGHT)

        def _lay_out(self) -> None:
            """AGENT, the tabs, the room left, EXPORTING and CONFIGURATION, the list, « + »."""
            while self._row.count():
                self._row.takeAt(0)
            for key in self._order:
                if key == AGENT or self._is_tab(key):
                    self._row.addWidget(self._chips[key])
            self._row.addStretch(1)
            for key in self._order:
                if key in FIXED and key != AGENT:
                    self._row.addWidget(self._chips[key])
            for button in (self._more, self._create):
                self._row.addWidget(button)
            self.set_current(self._current)
            self.updateGeometry()

        # --- the list -----------------------------------------------------------------------

        def more_menu(self) -> Any:
            """Every tab by name, the open one checked; then the sections without a button in the row."""
            menu = QMenu(self)
            tabs = [key for key in self._order if self._is_tab(key)]
            for key in tabs:
                name, opens = self._names[key]
                count = self._counts.get(key, 0)
                action = menu.addAction(_plain(name) + (f"  ({count})" if count else "")
                                        + (f"\t{_plain(opens)}" if opens != name else ""))
                action.setObjectName("action_duo_" + key)
                action.setCheckable(True)
                action.setChecked(key == self._current)
                action.triggered.connect(lambda _checked=False, chosen=key: self._on_clicked(chosen))
            if tabs and self._elsewhere:
                menu.addSeparator()
            for key, name in self._elsewhere:
                action = menu.addAction(_plain(name))
                action.setObjectName("action_duo_" + key)
                action.triggered.connect(lambda _checked=False, chosen=key: self._on_clicked(chosen))
            others = [key for key in self._order if key in FIXED and key not in self._fixed_shown()]
            if others:
                menu.addSeparator()
            for key in others:
                action = menu.addAction(self._chips[key].icon(), REGISTRY.get(key).title)
                action.setObjectName("action_duo_" + key)
                action.triggered.connect(lambda _checked=False, chosen=key: self._on_clicked(chosen))
            linked = self._chain[0]() if self._chain is not None else None
            if linked is not None:
                menu.addSeparator()
                action = menu.addAction(_tr("Open the upper and the lower panels together"))
                action.setObjectName("action_duo_chain")
                action.setCheckable(True)
                action.setChecked(linked)
                action.triggered.connect(lambda checked=False: self._chain[1](not checked))
            return menu

        def _show_more(self) -> None:
            menu = self.more_menu()
            menu.aboutToHide.connect(menu.deleteLater)
            from .bubble_menu import bubble
            bubble(menu, self._more)
            menu.popup(self._more.mapToGlobal(QPoint(0, self._more.height())))

        # --- dragged ------------------------------------------------------------------------

        def move(self, key: str, index: int) -> bool:
            """Only the tabs of custom panels change places: the other buttons keep theirs."""
            own = [name for name in self._order if self._is_tab(name) and not self._is_native(name)]
            if key not in own:
                return False
            before = [name for name in self.shown_sections() if name != key][:max(0, index)]
            at = sum(1 for name in before if name in own)
            others = [name for name in own if name != key]
            wanted = others[:at] + [key] + others[at:]
            if wanted == own:
                return False
            self.reordered.emit([key, at])
            return True

    return DuoTabs


_DUO_TABS = None


def make_tabs(parent: Any = None, accepts: Any = None, dark: Any = None, icons: Any = None) -> Any:
    """The row of tabs (the class is made once, when Qt is there)."""
    global _DUO_TABS
    if _DUO_TABS is None:
        _DUO_TABS = _tabs_class()
    return _DUO_TABS(parent, accepts, dark, icons)


def fixed_order(present: Iterable[str], tabs: Sequence[str]) -> List[str]:
    """The buttons of the row in their order: AGENT, the tabs, EXPORTING, CONFIGURATION, those ``present``."""
    here = set(present)
    return ([AGENT] if AGENT in here else []) + list(tabs) + [key for key in FIXED if key != AGENT and key in here]
