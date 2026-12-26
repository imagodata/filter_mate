"""Where the handle between the two stacks of the dock goes while a custom panel is open in one of them.

Asked on 16/12/2026: the handle kept one share for every pair of panels, a list of twenty values cut above one figure
alone in a panel of 460 px. Now each pair has the place its two panels ask for (core/modules/room.py), by the widgets
they hold, and a handle dragged is kept for that pair, in this project. A double click on the handle gives the place
back to the panels.

With the row of tabs, EXPLORING and FILTERING are placed by what they hold too (the mockup of 16/12/2026), until the
handle is dragged: that share is then kept, and a double click places it by what they hold again. With the two rails,
or the headers stacked, they keep the share of the display profile or the one the handle was left at (asked on
19/11/2026: as in 5.1.1), unless the handle is double-clicked.

The handle does not follow what happens in the panels: it is placed when two panels open, when a widget comes or goes,
when a group folds above, and when the dock is resized. For a few seconds after the two panels open, their widgets read
their layers and take their heights: it follows them, until the user does something in them, also when the layout of
one of them is edited at once (a panel just made). Else a session of the layout leaves the handle where it is.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Dict, Iterable, Optional, Tuple

from qgis.PyQt.QtCore import QEvent, QObject, QSettings, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication

from ...adapters.project_identity import project_file
from ...core.modules.room import Need, upper_height

ELASTIC = ("exploring", "agent", "configuration")  # the sections that use any height
AGENT_PART = 0.58  # of the room, for the conversation above a panel: what its answers need (mockup of 16/12/2026)
KEPT_KEY = "FilterMate/splitter_pairs"  # {"<project>": {"<above>|<below>": share}}: where the user left the handle
NATIVE_KEY = "FilterMate/splitter_fits"  # the sections of FilterMate are placed by what they hold (double click)
MOST_PROJECTS = 40  # the projects whose pairs are kept, the last ones used
FOLLOWED = 5.0  # seconds
SURE = 0.4  # seconds after a change the user asked for in a panel: the place it needs is given at once
PAUSE = 60  # ms: several widgets that read their layer move the handle once
SCROLL_BAR = 8  # px (mockup.qss): a page given its height to the pixel kept a bar because it had one
EXPLORING_GROUPS = ("mGroupBox_exploring_single_selection", "mGroupBox_exploring_multiple_selection",
                    "mGroupBox_exploring_custom_selection")
WRITE = 400  # ms after the last move of the handle: the settings are written once for a drag

Pair = Tuple[str, str]


def _key(place: str) -> str:
    """What the pairs of a project are kept under (``ProjectFile.place``); "" for one never saved: its pairs go with the
    session."""
    return hashlib.sha256(place.encode("utf-8")).hexdigest()[:16] if place else ""


def _project_key() -> str:
    """The key of the project open."""
    from qgis.core import QgsProject
    return _key(project_file(QgsProject.instance()).place)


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


def _text(stored: Dict[str, Dict[str, float]]) -> str:
    return json.dumps(dict(list(stored.items())[-MOST_PROJECTS:]))


def copy_places(files: Iterable[Tuple[Any, Any]], unsaved: Optional[Dict[str, float]] = None) -> None:
    """Of each ``(first, saved)`` (``ProjectFile``), the places of the project of the file ``first`` (``unsaved``: those
    of one never saved) are those of ``saved`` too, the file it was just saved in; those of a project written over go."""
    before = _read()
    after = dict(before)
    for first, saved in files:
        source, target = _key(first.place), _key(saved.place)
        pairs = before.get(source) if source else unsaved
        after.pop(target, None)
        if pairs:
            after[target] = pairs
    if list(after.items()) != list(before.items()):  # the last ones are kept
        QSettings().setValue(KEPT_KEY, _text(after))


class StackRoom(QObject):
    def __init__(self, sections: Any) -> None:
        super().__init__(sections)
        self._sections, self._splitter = sections, sections._splitter
        self._bound: Optional[str] = None  # the key of the project open, once read; follow_saved_file moves it
        self._unsaved: Dict[str, float] = {}  # the pairs of a project never saved
        self._stored: Optional[Dict[str, Dict[str, float]]] = None  # the settings, read once
        self._writer = QTimer(self)
        self._writer.setSingleShot(True)
        self._writer.setInterval(WRITE)
        self._writer.timeout.connect(self._write)
        self._touched: Dict[str, Dict[str, float]] = {}  # the projects whose pairs changed since they were written
        self._placed: Optional[Tuple[Pair, int, int]] = None  # (the pair, the room, the height above) as last placed
        fits = str(QSettings().value(NATIVE_KEY, "")).lower()
        self._natives_fit = None if fits not in ("true", "1", "false", "0") else fits in ("true", "1")
        self._pages = []  # followed, until ``_until``
        self._until = self._sure = 0.0
        self._opened = 0.0  # until then a panel just made opens with its session: placed though edited
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PAUSE)
        self._timer.timeout.connect(self._again)
        self._handle = None
        self._groups_watched = False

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
        return self._pairs().get("|".join(pair))

    def _pairs(self) -> Dict[str, float]:
        """The pairs of the project open. Saved in another file, or for the first time, it is the one of before until
        ``follow_saved_file``: QGIS gives it the new name before the file is written, and when it cannot be."""
        if self._bound is None:
            self._bound = _project_key()
        if not self._bound:
            return self._unsaved
        if self._stored is None:
            self._stored = _read()
        return self._stored.setdefault(self._bound, {})

    def _keep(self, pair: Pair, share: Optional[float]) -> None:
        pairs, name = self._pairs(), "|".join(pair)
        if share is None:
            pairs.pop(name, None)
        else:
            pairs[name] = round(share, 4)
        self._touch(self._bound)

    def _touch(self, project: str) -> None:
        if project:
            self._touched[project] = self._stored[project]
            self._writer.start()

    def _write(self) -> None:
        """The pairs changed, in the settings as they are now: another QGIS may have written its own meanwhile."""
        self._writer.stop()
        stored, touched, self._touched = _read(), self._touched, {}
        for project, pairs in touched.items():
            stored.pop(project, None)
            if pairs:
                stored[project] = pairs  # last: the project used last
        if touched:
            QSettings().setValue(KEPT_KEY, _text(stored))

    def project_changed(self) -> None:
        """Another project: its panels may have the ids of those of the last one, never their places."""
        self._write()
        self._bound, self._unsaved, self._stored, self._placed = None, {}, None, None
        self._release()

    def read_again(self) -> None:
        """The places kept changed (``copy_places``), those of the project open may have."""
        self._write()
        self._stored = None

    def follow_saved_file(self, first: Any, saved: Any, backup: Any = None) -> None:
        """The project was saved in another file (FilterMateApp._follow_in_database): the handle stays where it is, and the
        copy has the places of the project from now on, on its own. Those of a project written over go. 2026-12-25: they
        stayed with the first file, and the copy opened as the panels place it.

        Args:
            first: Where the project was saved (``ProjectFile``); its name is empty for one never saved.
            saved: Where it is saved now.
            backup: The file that holds the project written over, if any (``DatabaseManager.backed_up``).
        """
        self._write()
        source, target = _key(first.place), _key(saved.place)
        copy_places([(saved, backup), (first, saved)] if backup else [(first, saved)], self._unsaved)
        if self._bound == source:  # else another project was read since
            self._bound, self._stored, self._unsaved = target, None, {}

    def forget(self, keys: Any) -> None:
        """The panels ``keys`` were deleted: one made later may take their id, not their place."""
        gone, pairs = set(keys), self._pairs()
        for name in [name for name in pairs if gone & set(name.split("|"))]:
            del pairs[name]
            self._touch(self._bound)

    def _fits_natives(self) -> bool:
        return self._sections._has_tabs() if self._natives_fit is None else self._natives_fit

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
        elif not self._fits_natives():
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
        elif not callable(natural) and key not in ELASTIC and sections._has_tabs():
            height += SCROLL_BAR
        return Need(wanted=height + chrome, least=least, more=more() if callable(more) else 0,
                    elastic=self._elastic(key))

    def _elastic(self, key: str) -> bool:
        """The section uses any height. EXPLORING does while a list of features is in it; with the fields of a vector
        layer, or the cards of a raster or of a point cloud, what is left is for FILTERING too."""
        if key == "exploring" and self._sections._has_tabs():
            groups = [getattr(self._sections._dock, name, None) for name in EXPLORING_GROUPS]
            shown = [group for group in groups if group is not None and not group.isHidden()]
            if shown:  # of a vector layer: the list of several features alone uses any height, when it is in its group
                return groups[1] in shown and not groups[1].isCollapsed() and groups[1].property("fm_choice") != "true"
            native = getattr(self._sections._dock, "_fm_native", None)
            if native is not None and native.cards:  # of a raster or a point cloud: as high as its cards
                return False
        return key in ELASTIC

    def _watch_groups(self) -> None:
        """A group of EXPLORING opened or folded: the handle goes where the sections ask for it then."""
        if self._groups_watched:
            return
        self._groups_watched = True
        for name in EXPLORING_GROUPS:
            signal = getattr(getattr(self._sections._dock, name, None), "collapsedStateChanged", None)
            if signal is not None:
                signal.connect(self._group_folded)

    def _group_folded(self, _collapsed: bool = False) -> None:
        if self._sections._has_tabs():
            self.changed("exploring", True)

    def moved(self, sizes: list) -> bool:
        """The user dragged the handle: kept for the pair. False: it is the share of the dock that is kept."""
        pair = self.pair()
        if pair is None:
            return False
        self._release()
        self._placed, self._opened = None, 0.0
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
        self._timer.start()

    def opens_edited(self) -> None:
        """The pair open holds a panel just made, whose layout session opens with it (``ModulesController.
        edit_module``): placed by what it shows then, though a session freezes the handle (``_again``). Said by who
        opens that session, never guessed from the time: a pencil clicked a second after its tab unfolds rows the
        panel does not need (review of 21/12/2026)."""
        self._opened = time.monotonic() + FOLLOWED
        self.again()

    def _frozen(self) -> bool:
        """The layout of a panel is edited: its rows fold and unfold, the handle stays."""
        editor = getattr(self._sections._dock, "_fm_layout_editor", None)
        return editor is not None and editor.editing is True

    def _follow(self, pair: Pair) -> None:
        self._release()
        self._watch_groups()
        self._until = time.monotonic() + FOLLOWED
        self._sure = time.monotonic() + SURE  # the panels just opened are laid out then, whatever the user does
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
                self._opened = 0.0  # the handle is where the user works from now on
            elif (not self._frozen() or now < self._opened) and self.pair() == self._placed[0]:
                # A panel just made by hand opens with its session (``opens_edited``) and is placed by what it shows
                # then: the band of its criteria and the bar of the session come after the first place, which the
                # session froze, 48 px for the panel, all under its bar (audit of 21/12/2026). A time, not a mark
                # ``again`` would have to keep: the band asks for the place again around the opening of the session.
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
            if not watched.isEnabled():  # nothing can be dragged now: it does not say « Drag… », nor fit the two
                return kind in (QEvent.Type.ToolTip, QEvent.Type.MouseButtonDblClick)
            if kind == QEvent.Type.MouseButtonDblClick and event.button() == Qt.MouseButton.LeftButton:
                self.fit()
                return True
        elif kind == QEvent.Type.LayoutRequest and self._pages and not self._timer.isActive():
            self._timer.start()
        return False
