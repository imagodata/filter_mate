# -*- coding: utf-8 -*-
"""The row at the top of the dock: AGENT, a tab for each duo of panels, EXPORTING, the list of them all and « + ».

It is a rail of sections (ui/widgets/section_rail.py) whose chips stand for what opens together (core/modules/tabs.py):
they are dragged, dropped on and right-clicked in the same way. AGENT, EXPORTING and the two buttons keep their place
whatever the number of panels; the tabs share the room between them, and the list names those without any.

Each tab shows its icon (21/12/2026, « icône toujours, + titre si choisi »: the icon a panel was given never showed
in the row). A tab of a custom panel shows the icon of its panel, of the panel above for a duo; only the open one, or
the one to come back to while none is, has its name beside it, the others are a square with their name in the
tooltip. The duo of FilterMate, AGENT, EXPORTING and CONFIGURATION are as before.

More names than room: they move along the row (18/12/2026), by the wheel over it or by « ‹ » and « › », which are
there only then, and only when the two of them cost nothing of what the row shows without them: the open name whole,
the sections of FilterMate in their place. Else the row is as before, the list has the others. The row shows the open
tab each time another one opens; moved by the user, it shows the names asked for, the open one or not, until then.

With the two halves of the dock chosen separately, it lists the panels above, and a second row, over the lower half,
those below (``serve_half``): its tabs only, and the list when some of them have no room.

The list of the row at the top ends with « Project history… » (18/12/2026): the steps of every panel, to undo, redo
and compare, were behind a right click on Undo that nobody guesses. The bar keeps its five buttons. Before it,
« Layout ▸ » (audit of 23/12/2026, A7): Classic, Hybrid and Separate panels by name, with their drawing.

The row at the top ends with the button of the panels window (the mockup of 16/12/2026, « Ouvrir la fenêtre »), while
the project has panels of widgets: it opens the window with all of them, and stays pressed while they are there; a
second click brings them back. Until then the window was behind the right click of a tab.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QPoint, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QMenu, QPushButton

from ...core.modules.tabs import CONFIGURATION, FIXED
from ...core.modules.duos import AGENT
from ...infrastructure.wording import NEXT_TAB_KEYS, PREVIOUS_TAB_KEYS, keys_said, labelled
from ..layout.section_registry import REGISTRY
from .section_rail import rail_class

ROW_HEIGHT = 32
SQUARE = 32  # px: the width of a button that shows its icon only
GAP = 4
NAME_MOST = 150  # px: the widest the duo of FilterMate gets named beside another tab, longer names are elided
NAME_LEAST = 56  # px: what a narrow dock leaves the open tab, besides the icon of a custom panel (``_least``)
PADDING = 10  # px on each side of the name, as in mockup.qss
BADGE = 16  # px: the disc with the number of criteria
ICON_ROOM = 22  # px: the icon before a name, and the gap between them
STEP = 16  # px: « ‹ » and « › »
NOTCH = 120  # a turn of the wheel, in the eighths of a degree Qt counts: one name


def _tr(text: str) -> str:
    return QCoreApplication.translate("DockChrome", text)


def _step_tip(forth: bool) -> str:
    """The words of the buttons beside a list (ui/widgets/pick_control.py): nothing more to translate."""
    if forth:
        return QCoreApplication.translate("AgentWidgets", "Next")
    return QCoreApplication.translate("AgentWidgets", "Previous")


def _list_tip() -> str:
    """The tooltip of the list of the row: what it lists, and the keys that walk the row without the mouse, with the
    words of the arrows beside a list (« Ctrl+PgDown: Next · Ctrl+PgUp: Previous »): nothing more to translate."""
    keys = " \u00b7 ".join(labelled(keys_said(keys), _step_tip(forth))
                           for keys, forth in ((NEXT_TAB_KEYS, True), (PREVIOUS_TAB_KEYS, False)))
    return _tr("Every panel") + "\n" + keys


def _plain(name: str) -> str:
    """As the text of a button or a menu: a lone & would make a shortcut and vanish."""
    return name.replace("&", "&&")


class TabChip(QPushButton):
    """A tab: its icon, its name, and the number of criteria chosen in its panels when there is one."""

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
            self._history: Any = None  # called to show the history of the project, None without one
            self._history_there: Any = None  # called to know whether there is one to show now; None: always
            self._layouts: Any = None  # (the layout there is, what puts another one), None where none can be put
            self._windowed: Optional[bool] = None  # the panels are in their window; None: no panel to show there
            self._to_window: Any = None  # called to open the panels window, or to bring its panels back
            self._window_shown = False  # its button is in the row (read by the size hints, before it is made)
            self._window_away = False  # its place given to a panel the row would not name: in the list then
            self._first = 0  # how many tabs of custom panels the names were moved by
            self._roamed = False  # by the user: the open tab may be out of the row, until another one opens
            self._target: Optional[str] = None  # the tab the row was laid out for
            self._before: List[str] = []  # the tabs left out on each side of those shown
            self._after: List[str] = []
            self._stepped = False  # « ‹ » and « › » have room
            self._turned = 0  # what the wheel turned of a name not moved yet
            self._steps: List[Any] = []
            super().__init__(*args, **options)
            self.setObjectName("widget_duo_tabs")
            self.setFixedHeight(ROW_HEIGHT)
            self._row.setSpacing(GAP)
            self._more.setText("")
            self._more.setObjectName("pushButton_duo_list")
            self._more.setFixedSize(SQUARE, ROW_HEIGHT)
            self._more.setToolTip(_list_tip())
            self._more.setAccessibleName(_tr("Every panel"))
            self._create = QPushButton("+", self)
            self._create.setObjectName("pushButton_duo_create")
            self._create.setFixedSize(SQUARE, ROW_HEIGHT)
            self._create.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._creator: Any = None
            self._open_at: Any = None
            self._creating = False  # the page of « + » is open
            self.left_creating: Any = None  # called when another section opens under that page
            self.on_theme: Any = None  # called once its icons took the colours of another theme
            self._create.clicked.connect(self._on_create)
            self._window_button = QPushButton("", self)
            self._window_button.setObjectName("pushButton_duo_window")
            self._window_button.setFixedSize(SQUARE, ROW_HEIGHT)
            self._window_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._window_button.setCheckable(True)
            self._window_button.hide()
            self._window_button.clicked.connect(self._on_window)
            for forth in (False, True):
                button = QPushButton("›" if forth else "‹", self)
                button.setObjectName("pushButton_duo_forth" if forth else "pushButton_duo_back")
                button.setFixedSize(STEP, ROW_HEIGHT)
                button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                button.setAutoRepeat(True)
                button.setToolTip(_step_tip(forth))
                button.setAccessibleName(_step_tip(forth))
                button.clicked.connect(lambda _checked=False, step=1 if forth else -1: self.scroll(step))
                button.hide()
                self._steps.append(button)

        def serve_half(self) -> None:
            """The row of the lower half: « + » and the list of them all stay in the row at the top."""
            self._below = True
            self._create.hide()

        def set_chain(self, apart: Any, set_apart: Any) -> None:
            """The list says whether the upper and the lower panels are chosen apart, each half with its row, and
            changes it (``set_apart(bool)``). ``apart``: called, None while there is nothing to part. It never makes
            a duo: the chain of the splitter does (Simon, 18/12/2026)."""
            self._chain = (apart, set_apart)

        def set_history(self, show: Any, there: Any = None) -> None:
            """The list ends with « Project history… », which calls ``show``; off while ``there()`` is false (a dock
            that has no history to show)."""
            self._history, self._history_there = show, there

        def set_layouts(self, now: Any, put: Any) -> None:
            """The list offers « Layout ▸ », the layouts of the panel by name with their drawing, the one there is
            checked. ``now()``: its name (core/domain/layout_presets.py; none is checked for a layout of the user's
            own). ``put(name)``: put another one in place."""
            self._layouts = (now, put)

        def set_window(self, windowed: Optional[bool], run: Any = None) -> None:
            """The button of the panels window: ``windowed`` False while panels of widgets are in the dock (a click
            opens the window with them), True while they are all in the window (a click brings them back), None
            when the project has none: no button. ``run``: what a click calls."""
            if run is not None:
                self._to_window = run
            shown = windowed is not None and not self._below and self._to_window is not None
            words = (_tr("Bring the panels back to the dock") if windowed
                     else _tr("Open the panels in their window: the dashboard and the relations"))
            self._window_button.setToolTip(words)
            self._window_button.setAccessibleName(words)
            self._window_button.setChecked(bool(windowed))
            changed = shown != self._window_shown or windowed != self._windowed
            self._windowed, self._window_shown = windowed, shown
            self._window_button.setVisible(shown and not self._window_away)
            if changed:
                self._fit_chips()
                self.updateGeometry()

        def _on_window(self) -> None:
            self._window_button.setChecked(bool(self._windowed))  # what the panels say, once they moved (``set_window``)
            if self._to_window is not None:
                self._to_window()

        def _end_squares(self) -> int:
            """The buttons after the tabs that show an icon only: the list and « + », the panels window."""
            if self._below:
                return 0
            return 3 if self._window_shown else 2

        def walk(self) -> List[str]:
            """The sections the row opens, in its order: AGENT, the tabs, EXPORTING, and CONFIGURATION while it is
            open. What Ctrl+PgDown and Ctrl+PgUp of the dock go through, the tabs in the list included."""
            fixed = self._fixed_shown()
            return [key for key in self._order if self._is_tab(key) or key in fixed]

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

        def set_creator(self, button: Any, open_at: Any = None) -> None:
            """The button that creates a panel, hidden with the rails: « + » presses it, or, with ``open_at``, opens
            what it opens under itself (the menu of ``CreateMenu``)."""
            self._creator, self._open_at = button, open_at
            self._create.setToolTip(button.toolTip())
            self._create.setAccessibleName(button.toolTip())

        def _on_create(self) -> None:
            if self._creator is not None and self._creator.isEnabled():
                if self._open_at is not None:
                    self._open_at(self._create)
                else:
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
            if self._is_native(key) and not self._halved:
                from ..styles.mockup_design import render_icon
                icon = render_icon("filter", dark)  # the duo of FilterMate: it filters by what it explores
                if icon is not None:
                    chip.setIcon(icon)
                return
            # A custom panel: the icon chosen for it, as on the rails (21/12/2026: its tab had none, its name only,
            # « most of them have the same icon »; closed, a tab is its icon now)
            super()._set_icon(key, chip, dark)

        def _draw_icons(self, dark: bool) -> None:
            super().refresh_icons(dark)
            from ..styles.mockup_design import render_icon
            icon = render_icon("list", dark)
            if icon is not None:
                self._more.setIcon(icon)
            icon = render_icon("window", dark)
            if icon is not None:
                self._window_button.setIcon(icon)

        def refresh_icons(self, dark: Optional[bool] = None) -> None:
            dark = bool(self._dark()) if dark is None else bool(dark)
            self._draw_icons(dark)
            if self.on_theme is not None:
                self.on_theme(dark)

        def redraw_icons(self) -> None:
            """The icon of a panel changed (``DockChrome.change_section``): its tab shows the new one at once."""
            self._draw_icons(bool(self._dark()))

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
            room -= sum(widths.values()) + GAP * len(fixed) + self._end_squares() * (SQUARE + GAP)
            target = self._current if self._current in tabs else self._resting if self._resting in tabs else None
            if target != self._target:
                self._target, self._roamed = target, False  # another tab opened: the row shows it
            moved = self._first, self._roamed  # where the user moved the names: each try below starts from there
            shown, opened = self._window(tabs, room)
            # The button of the panels window gives its place, and goes to the list, when the row would name no panel of
            # widgets without it, or every one of them whole with it (a dock of 306 pixels under QGIS 4 named none
            # beside EXPLORING, cut « Places »), or the open one whole with it (« Sh… » beside two others, 20/12/2026)
            movable = self._movable(tabs)
            self._window_away = False

            def cut(placed: Mapping[str, int], named_first: Optional[str], keys: Sequence[str] = movable) -> bool:
                return any(key not in placed or not self._whole(key, placed[key], named_first) for key in keys)
            if self._window_shown and movable and cut(shown, opened):
                # A try keeps the names where it placed them: the one without the button, started from the other's,
                # undid each step of « › », which stayed lit and never showed the last tab (21/12/2026)
                self._first, self._roamed = moved
                wider, opened_wider = self._window(tabs, room + SQUARE + GAP)
                named = any(key in shown for key in movable)
                open_one = [self._current] if self._current in movable and self._current in shown else []
                if (not cut(wider, opened_wider) or open_one and cut(shown, opened, open_one)
                        and not cut(wider, opened_wider, open_one)) \
                        and not self._stepped or not named and any(key in wider for key in movable):
                    shown, opened, self._window_away = wider, opened_wider, True
                else:
                    self._first, self._roamed = moved
                    shown, opened = self._window(tabs, room)  # as it was, its state too
            self._window_button.setVisible(self._window_shown and not self._window_away)
            self._over = [key for key in tabs if key not in shown]
            for key, chip in self._chips.items():
                inside = key in shown or key in fixed
                if key in shown:
                    icon_only = key != opened and shown[key] == SQUARE  # its name in its tooltip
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
            for button, left_out in zip(self._steps, (self._before, self._after)):
                button.setEnabled(bool(left_out))
                button.setVisible(self._stepped)

        def _movable(self, tabs: Sequence[str]) -> List[str]:
            """The tabs whose names move along the row: those of custom panels. The duo of FilterMate stays."""
            return [key for key in tabs if not self._is_native(key)]

        def _window(self, tabs: Sequence[str], room: int) -> Tuple[Dict[str, int], Optional[str]]:
            """The tabs that have a place in ``room`` with their width, and the one named first.

            All of them when they have room. Else the row as it is without « ‹ » and « › » (``_share``: the open tab
            named first, the first ones after it, the others in the list), unless the two arrows cost nothing of it:
            then the sections of FilterMate keep their place, and the names of the custom panels move along what is
            left, from ``_first``, with those left out on each side in ``_before`` and ``_after``.

            It leaves the names where it placed them (``_first``, ``_roamed``): who tries several rooms gives each try
            the place the user moved them to."""
            self._before, self._after, self._stepped = [], [], False
            shown, opened = self._share(tabs, room)
            if self._below and len(shown) < len(tabs):
                room -= SQUARE + GAP  # the list names the others
                shown, opened = self._share(tabs, room)
            movable = self._movable(tabs)
            natives = [key for key in tabs if key not in movable]
            # The name the row would not cut for two arrows: the open one, else the first one it shows
            kept = opened if opened in movable else next((key for key in movable if key in shown), None)
            names = room - 2 * (STEP + GAP) - sum(shown.get(key, 0) + GAP for key in natives)
            if (all(key in shown for key in movable) or any(key not in shown for key in natives)
                    or names < max(NAME_LEAST, shown[kept] if kept else 0)):
                self._first, self._roamed = 0, False
                return shown, opened
            self._stepped = True
            widths = {key: shown[key] if key == opened else self._asked(key, opened) for key in movable}
            first = max(0, min(self._first, len(movable) - 1))
            if opened in movable and not self._roamed:  # the open tab is in the row, with those before it
                index = movable.index(opened)
                first = min(first, index)
                while first < index and index >= first + self._run(movable, first, names, widths):
                    first += 1
            while first > 0 and first - 1 + self._run(movable, first - 1, names, widths) == len(movable):
                first -= 1  # room after the last one: the names before come back
            run = movable[first:first + self._run(movable, first, names, widths)]
            self._first, self._before, self._after = first, movable[:first], movable[first + len(run):]
            placed = {key: shown[key] for key in natives}
            placed.update({key: min(widths[key], names) if key == run[0] else widths[key] for key in run})
            return placed, opened

        @staticmethod
        def _run(movable: Sequence[str], first: int, room: int, widths: Mapping[str, int]) -> int:
            """How many names have a place in ``room`` from ``first``: that one cut to it, the next ones whole."""
            count = 0
            for key in movable[first:]:
                wanted = widths[key] if count else min(widths[key], room)
                if wanted > room:
                    break
                count, room = count + 1, room - wanted - GAP
            return count

        def scroll(self, step: int) -> bool:
            """The names move by one tab: ``step`` 1 for the next ones, -1 for those before. False when there is none
            that way."""
            if not (self._after if step > 0 else self._before):
                return False
            self._first = max(0, self._first + (1 if step > 0 else -1))
            self._roamed = True
            self._fit_chips()
            return True

        def wheelEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
            if not (self._before or self._after):
                self._turned = 0
                return super().wheelEvent(event)
            turn = event.angleDelta().y() or event.angleDelta().x()
            if not turn or (turn > 0) != (self._turned > 0):
                self._turned = 0  # turned back, or another turn begins
            self._turned += turn
            while abs(self._turned) >= NOTCH:  # a touchpad sends a notch in many events
                forth = self._turned < 0
                self._turned += NOTCH if forth else -NOTCH
                if not self.scroll(1 if forth else -1):
                    self._turned = 0
            event.accept()  # at an end too: what is under the row does not move for it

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
            # beside it, always there as AGENT is; the others follow while they have room, those of custom panels
            # as their icon.
            opened = self._current if self._current in tabs else self._resting if self._resting in tabs else None
            if opened and self._is_native(opened) and (not named or opened != self._current
                                                       and self._wanted(opened) > room):
                opened = None  # its icon says more than its name cut
            natives = [key for key in tabs if self._is_native(key) and key != opened]
            if opened and opened != self._current and room - len(natives) * (SQUARE + GAP) < min(
                    self._wanted(opened), self._least(opened) + (BADGE + 5 if self._counts.get(opened) else 0)):
                opened = None  # beside EXPORTING: its place is in the list, rather than « … »
            if opened is not None:
                shown[opened] = max(self._least(opened),
                                    min(self._wanted(opened), room - len(natives) * (SQUARE + GAP)))
                room -= shown[opened] + GAP
            for key in tabs:
                if key == opened:
                    continue
                alone = key in natives and (opened is not None or not named or key == self._resting)
                wanted = SQUARE if alone else min(self._asked(key, opened), NAME_MOST)
                if wanted > room:
                    break  # the first ones, without a hole: the others are in the list, in the same order
                shown[key] = wanted
                room -= wanted + GAP
            return shown, opened

        def _wanted(self, key: str) -> int:
            """The width of the tab with its name: its icon, its name and its number."""
            chip = self._chips[key]
            chip.ensurePolished()
            chip.set_count(self._counts.get(key, 0))
            return chip.name_width(self._names[key][0]) + ICON_ROOM

        def _asked(self, key: str, opened: Optional[str]) -> int:
            """The width the tab asks for as the row shows it: with its name when it is the one named first,
            ``opened``, or the duo of FilterMate; the other tabs of custom panels are their icon."""
            return self._wanted(key) if key == opened or self._is_native(key) else SQUARE

        def _whole(self, key: str, width: int, opened: Optional[str]) -> bool:
            """The tab shows at ``width`` all it shows: its icon, its name too when it is ``opened``. A name 1 or 2 px
            short of ``_wanted`` may be whole (Qt elides at the fractional width of the text): the row with the button
            of the window kept « S… » where it showed « Shops » without it (254 px, PyQt5, 21/12/2026)."""
            if width >= self._asked(key, opened):
                return True
            return key == opened and self._elided(self._chips[key], key, width) == self._names[key][0]

        def _least(self, key: str) -> int:
            """The narrowest the tab named first gets: a few letters of its name, beside its icon for a custom panel
            (21/12/2026). The duo of FilterMate keeps its width of before, its icon included."""
            return NAME_LEAST if self._is_native(key) else NAME_LEAST + ICON_ROOM

        def _elided(self, chip: Any, key: str, width: int) -> str:
            name = self._names[key][0]
            room = width + 2 - (chip.name_width("") + ICON_ROOM)
            return chip.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, max(0, room))

        def minimumSizeHint(self) -> Any:  # noqa: N802 - Qt name
            """The buttons that stay, and the open tab with its name cut: a narrow dock keeps them."""
            fixed = len(self._fixed_shown()) + (1 if self._below else self._end_squares())
            least = max((self._least(key) for key in self._order if self._is_tab(key)), default=NAME_LEAST)
            return QSize(fixed * (SQUARE + GAP) + least, ROW_HEIGHT)

        def sizeHint(self) -> Any:  # noqa: N802 - Qt name
            return QSize(max(300, self.minimumSizeHint().width()), ROW_HEIGHT)

        def _lay_out(self) -> None:
            """AGENT, the tabs, the room left, EXPORTING and CONFIGURATION, the list, « + », the panels window."""
            while self._row.count():
                self._row.takeAt(0)
            for key in self._order:
                if key == AGENT or self._is_tab(key):
                    self._row.addWidget(self._chips[key])
            self._row.addStretch(1)
            for button in self._steps:
                self._row.addWidget(button)
            for key in self._order:
                if key in FIXED and key != AGENT:
                    self._row.addWidget(self._chips[key])
            for button in (self._more, self._create, self._window_button):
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
                action.triggered.connect(lambda _checked=False, chosen=key: self._from_list(chosen))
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
            apart = self._chain[0]() if self._chain is not None else None
            if apart is not None:
                menu.addSeparator()
                action = menu.addAction(_tr("Choose the upper and the lower panels separately"))
                action.setObjectName("action_duo_chain")
                action.setCheckable(True)
                action.setChecked(apart)
                action.triggered.connect(lambda checked=False: self._chain[1](checked))
            if self._window_away and self._window_shown:  # its button gave its place to a panel
                menu.addSeparator()
                action = menu.addAction(self._window_button.icon(), self._window_button.toolTip())
                action.setObjectName("action_duo_window")
                action.setCheckable(True)
                action.setChecked(bool(self._windowed))
                action.triggered.connect(lambda _checked=False: self._on_window())
            if self._layouts is not None and not self._below:
                menu.addSeparator()
                menu.addMenu(self._layout_menu(menu))
            if self._history is not None and not self._below:
                if self._layouts is None:
                    menu.addSeparator()
                action = menu.addAction(_tr("Project history…"))
                action.setObjectName("action_duo_history")
                action.setEnabled(self._history_there is None or bool(self._history_there()))
                action.triggered.connect(lambda _checked=False: self._history())
            return menu

        def _layout_menu(self, parent: Any) -> Any:
            """« Layout ▸ »: Classic, Hybrid, Separate panels, each with its drawing (audit of 23/12/2026, A7: they
            were a row of the configuration tree, a card of the setup, and no menu)."""
            from ..layout.layout_preset import words as layout_words
            from . import layout_icons
            now, put = self._layouts
            name, dark = now(), bool(self._dark())
            menu = QMenu(QCoreApplication.translate("SetupWizard", "Layout"), parent)
            menu.setObjectName("menu_duo_layout")
            menu.setToolTipsVisible(True)
            words = layout_words()
            for key in layout_icons.KEYS:
                label, says = words[key]
                action = menu.addAction(layout_icons.icon(key, dark), label)
                action.setObjectName("action_duo_layout_" + key)
                action.setToolTip(says)
                action.setCheckable(True)
                action.setChecked(key == name)
                action.triggered.connect(lambda _checked=False, chosen=key: put(chosen))
            return menu

        def _from_list(self, key: str) -> None:
            """Chosen in the list: the row shows its tab, the open one too when the names were moved away from it."""
            self._roamed = False
            self._on_clicked(key)

        def _show_more(self) -> None:
            menu = self.more_menu()
            menu.aboutToHide.connect(menu.deleteLater)
            from .bubble_menu import bubble
            bubble(menu, self._more)
            menu.popup(self._more.mapToGlobal(QPoint(0, self._more.height())))

        # --- dragged ------------------------------------------------------------------------

        def _dropped_at(self, shown: Sequence[str], visible: Sequence[str], at: int) -> int:
            """After the last name the row shows, a tab is dropped after that one: not behind those left out."""
            if at and self._is_tab(visible[at - 1]) and (at == len(visible) or not self._is_tab(visible[at])):
                return shown.index(visible[at - 1]) + 1
            return super()._dropped_at(shown, visible, at)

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
