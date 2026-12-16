"""Where the handle between the two stacks of the dock goes while a custom panel is open in one of them.

Asked on 16/12/2026: the handle kept one share for every pair of panels, a list of twenty values cut above one figure
alone in a panel of 460 px. Now each pair has the place its two panels ask for (core/modules/room.py), by the widgets
they hold, and a handle dragged is kept for that pair, in this project. A double click on the handle gives the place
back to the panels.

EXPLORING, AGENT and CONFIGURATION with FILTERING or EXPORTING keep the share of the display profile, or the one the
handle was left at (asked on 19/11/2026: as in 5.1.1); a double click places the handle by what they hold too.

The handle does not follow what happens in the panels: it is placed when two panels open, when a widget comes or goes,
when a group folds above, and when the dock is resized. For a few seconds after the two panels open, their widgets read
their layers and take their heights: it follows them, until the user does something in them.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Dict, Optional, Tuple

from qgis.PyQt.QtCore import QEvent, QObject, QSettings, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication

from ...core.modules.room import Need, upper_height

ELASTIC = ("exploring", "agent", "configuration")  # the sections that use any height
AGENT_PART = 0.58  # of the room, for the conversation above a panel: what its answers need (mockup of 16/12/2026)
KEPT_KEY = "FilterMate/splitter_pairs"  # {"<project>": {"<above>|<below>": share}}: where the user left the handle
NATIVE_KEY = "FilterMate/splitter_fits"  # the sections of FilterMate are placed by what they hold (double click)
MOST_PROJECTS = 40  # the projects whose pairs are kept, the last ones used
FOLLOWED = 5.0  # seconds
SURE = 0.4  # seconds after a change the user asked for in a panel: the place it needs is given at once
PAUSE = 60  # ms: several widgets that read their layer move the handle once

Pair = Tuple[str, str]


def _project_key() -> str:
    """The project open, as its pairs are kept under; "" for one never saved: its pairs go with the session."""
    from qgis.core import QgsProject
    path = QgsProject.instance().absoluteFilePath()
    return hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:16] if path else ""


def _read() -> Dict[str, Dict[str, float]]:
    try:
        stored = json.loads(str(QSettings().value(KEPT_KEY, "") or "{}"))
    except (TypeError, ValueError):
        return {}
    if not isinstance(stored, dict):
        return {}
    return {str(project): {str(name): float(share) for name, share in pairs.items()
                           if isinstance(share, (int, float)) and 0 < share < 1}
            for project, pairs in stored.items() if isinstance(pairs, dict)}


class StackRoom(QObject):
    def __init__(self, sections: Any) -> None:
        super().__init__(sections)
        self._sections, self._splitter = sections, sections._splitter
        self._unsaved: Dict[str, float] = {}  # the pairs of a project never saved
        self._placed: Optional[Tuple[Pair, int, int]] = None  # (the pair, the room, the height above) as last placed
        self._natives_fit = str(QSettings().value(NATIVE_KEY, "")).lower() in ("true", "1")
        self._pages = []  # followed, until ``_until``
        self._until = self._sure = 0.0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PAUSE)
        self._timer.timeout.connect(self._again)
        self._handle = None

    # --- the pair, and who places it ------------------------------------------------------------------------------

    def pair(self) -> Optional[Pair]:
        """``(key above, key below)`` when both stacks show a section."""
        from .dock_chrome import TOP_KEYS
        sections = self._sections
        above = next((key for key in sections._pages if key in TOP_KEYS and sections._open_in_stack(key)), None)
        below = sections.bottom_key()
        return (above, below) if above is not None and below is not None else None

    def _custom(self, pair: Pair) -> bool:
        return any(self._sections._is_custom(key) for key in pair)

    def kept(self, pair: Pair) -> Optional[float]:
        """The share the user left the handle at, with this pair open; None: placed by the panels."""
        project = _project_key()
        pairs = _read().get(project, {}) if project else self._unsaved
        return pairs.get("|".join(pair))

    def _keep(self, pair: Pair, share: Optional[float]) -> None:
        project, name = _project_key(), "|".join(pair)
        stored = _read()
        pairs = stored.pop(project, {}) if project else self._unsaved
        pairs.pop(name, None)
        if share is not None:
            pairs[name] = round(share, 4)
        if project:
            if pairs:
                stored[project] = pairs  # last: the project used last
            QSettings().setValue(KEPT_KEY, json.dumps(dict(list(stored.items())[-MOST_PROJECTS:])))

    # --- the place of the handle ----------------------------------------------------------------------------------

    def room(self) -> int:
        """What the two stacks share, to the pixel."""
        splitter = self._splitter
        return max(0, splitter.contentsRect().height() - splitter.handle(1).sizeHint().height())

    def sizes(self) -> Optional[list]:
        """The heights of the two stacks; None: the share of the dock says them (sections of FilterMate alone)."""
        pair, room = self.pair(), self.room()
        if pair is None or room <= 0:
            return None
        self._watch_handle()
        if self._custom(pair):
            share = self.kept(pair)
            if share is not None:
                self._release()
                self._placed = None
                return [round(share * room), room - round(share * room)]
        elif not self._natives_fit:
            self._release()
            self._placed = None
            return None
        if self._placed is None or self._placed[0] != pair:
            self._follow(pair)
        elif self._placed[1] == room:
            return [self._placed[2], room - self._placed[2]]
        elif self._placed[1] > 0 and self._frozen():  # its rows are unfolded to be edited: not what it needs
            height = round(self._placed[2] * room / self._placed[1])
            return [height, room - height]
        height = upper_height(room, self._need(pair[0], True, room), self._need(pair[1], False, room))
        self._placed = (pair, room, height)
        return [height, room - height]

    def _need(self, key: str, above: bool, room: int) -> Need:
        sections = self._sections
        page = sections._pages[key]
        stack = sections.top if above else self._splitter.widget(1)
        chrome = sections.chrome_height(above)
        natural, more = getattr(page, "natural_height", None), getattr(page, "more_height", None)
        height = natural() if callable(natural) else page.sizeHint().height()
        least = stack.minimumHeight() or stack.minimumSizeHint().height()
        if key == "agent":
            least = max(least, round(AGENT_PART * room))
        return Need(wanted=height + chrome, least=least, more=more() if callable(more) else 0, elastic=key in ELASTIC)

    def moved(self, sizes: list) -> bool:
        """The user dragged the handle: kept for the pair. False: it is the share of the dock that is kept."""
        pair = self.pair()
        if pair is None:
            return False
        self._release()
        self._placed = None
        if self._custom(pair):
            self._keep(pair, sizes[0] / sum(sizes))
            return True
        self._fit_natives(False)
        return False

    def fit(self) -> None:
        """The handle back where the two panels ask for it, and no longer where the user left it."""
        pair = self.pair()
        if pair is None:
            return
        if self._custom(pair):
            self._keep(pair, None)
        else:
            self._fit_natives(True)
        self._placed = None
        self._sections._share_room()

    def _fit_natives(self, fits: bool) -> None:
        if fits != self._natives_fit:
            self._natives_fit = fits
            QSettings().setValue(NATIVE_KEY, fits)

    # --- when it is placed ----------------------------------------------------------------------------------------

    def changed(self, key: str, folded: bool) -> None:
        """The widgets of the panel ``key`` are others, or its user folded one of its groups: not followed below,
        where the rows hang on the handle (the arrow would leave the pointer)."""
        from .dock_chrome import TOP_KEYS
        pair = self.pair()
        if pair is not None and key in pair and not (folded and key not in TOP_KEYS):
            self.again()

    def again(self) -> None:
        """The panels open changed (a widget came or went, a group folded above, their layout is no longer edited):
        placed again once they are laid out, whatever the user is doing in them, who asked for it."""
        pair = self.pair()
        if pair is None or self._placed is None or self._placed[0] != pair:
            return  # the handle is the user's, or the pair is placed when it opens
        self._follow(pair)
        self._sure = time.monotonic() + SURE
        self._timer.start()

    def _frozen(self) -> bool:
        """The layout of a panel is edited: its rows fold and unfold, the handle stays."""
        editor = getattr(self._sections._dock, "_fm_layout_editor", None)
        return editor is not None and editor.editing is True

    def _follow(self, pair: Pair) -> None:
        self._release()
        self._until = time.monotonic() + FOLLOWED
        self._pages = [self._sections._pages[key] for key in pair]
        for page in self._pages:
            page.installEventFilter(self)

    def _release(self) -> None:
        self._timer.stop()
        for page in self._pages:
            try:
                page.removeEventFilter(self)
            except RuntimeError:  # gone with its panel
                pass
        self._pages = []

    def _busy(self) -> bool:
        """The user is doing something in one of the two panels."""
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return True
        focus = QApplication.focusWidget()
        return focus is not None and any(page.isAncestorOf(focus) for page in self._pages)

    def _again(self) -> None:
        """A widget of the pair that has just opened took another height."""
        try:
            if not self._pages or self._placed is None:
                return
            now = time.monotonic()
            if now > self._until or (now > self._sure and self._busy()):
                self._release()
            elif not self._frozen() and self.pair() == self._placed[0]:
                self._placed = (self._placed[0], -1, 0)  # the same pair, followed still: its heights are read again
                self._sections._share_room()
        except RuntimeError:  # the dock went away
            pass

    def _watch_handle(self) -> None:
        handle = self._splitter.handle(1)
        if handle is not self._handle:
            from .dock_chrome import _tr
            self._handle = handle
            handle.installEventFilter(self)
            handle.setToolTip(_tr("Drag to share the height · Double-click: fit the two panels"))

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        kind = event.type()
        if watched is self._handle:
            if kind == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                self.fit()
                return True
        elif kind == QEvent.Type.LayoutRequest and self._pages and not self._timer.isActive():
            self._timer.start()
        return False
