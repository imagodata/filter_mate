# -*- coding: utf-8 -*-
"""The banner of the panels window: what waits for Filter, and the actions on the panels it names.

* It names what waits for Filter, and its Filter applies exactly those panels, one after the other, each by its own
  way (ModulesController.run): never the panel that happened to have the focus. A panel that waits has its Apply
  beside its note. Unfilter is that of the dock (the active layer; a right click, the choice of the layers); Undo and
  Redo act in the one panel that can, and ask which with several (each keeps its own history).
* Its "⋯": « Edit the page » (its tiles moved and sized), the layout of the window back to the automatic one.
* The buttons and the notes themselves are made by the window (``PanelsWindow._make_bar``); what shows its panels
  (ui/layout/panels_board.py) is a ``Banner``, and says what only it knows: why the window shows columns
  (``_layout_notes``), and which of its tiles a pass leaves usable (``_follow_busy``).
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QPoint, QRectF, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QPainter, QPen
from qgis.PyQt.QtWidgets import QLabel, QMenu, QPushButton, QSizePolicy, QWidget

from ..controllers.action_tips import unfilter_tip
from ...infrastructure.wording import labelled
from ..widgets.tab_chain import names_joined

logger = logging.getLogger("FilterMate")
WAIT_MS = 50  # banner Filter: how often it looks whether the pass of the panel before is over
AGAIN_MS = 250  # the banner, its buttons off while something is under way: how often it looks whether that is over


def _tr(text: str) -> str:
    return QCoreApplication.translate("SectionPanels", text)


def _alive(widget: Any) -> bool:
    """The C++ widget is still there (its Python wrapper outlives it)."""
    if widget is None:
        return False
    try:
        widget.objectName()
        return True
    except RuntimeError:
        return False


def _module_id(key: str) -> str:
    return key[len("module_"):] if key.startswith("module_") else key


class _Note(QLabel):
    """A note of the banner: cut with « … » when the banner lacks room (its tooltip says it whole), never sharply. What
    waits for the user, or went wrong, keeps a width to be read in, the line of a panel a smaller one: the others
    give way first, down to nothing.

    How the page is edited (``HELP``) is never cut (23/12/2026: « …Alt+Shift+arrows size i… » read nothing): it asks
    for its whole line, so the banner gives it the line under its buttons when theirs lacks the room
    (``PanelsWindow._fit_notes``), and there it takes a second line in a window narrower than its words."""

    HELP = "help"
    KEPT = "kept"  # what the filter of other blocks keeps of the layers of a block that shows no band (``ByChip``)
    LEAST = {"pending": 150, "error": 150, "status": 90, "kept": 90}

    def __init__(self, text: str, kind: str, parent: QWidget) -> None:
        super().__init__(text, parent)
        self.setObjectName("label_panels_window_note")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setProperty("fm_note", kind)
        self.setToolTip(text)
        self._least = self.LEAST.get(kind, 0)
        self._whole = kind == self.HELP
        if self._whole:
            self.setWordWrap(True)  # its height for the width it is given (QLabel.heightForWidth)

    def _line(self) -> QSize:
        """What its words take on one line."""
        margins = self.contentsMargins()
        metrics = self.fontMetrics()
        # + 2: a width rounded down by the layout does not send its last word to a second line
        return QSize(metrics.horizontalAdvance(self.text()) + margins.left() + margins.right() + 2 * self.margin() + 2,
                     metrics.height() + margins.top() + margins.bottom() + 2 * self.margin())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return self._line() if self._whole else super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        if self._whole:
            return self._line()
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), self._least), hint.height())

    def shown_text(self) -> str:
        """What the width leaves of its text."""
        if self._whole:
            return self.text()
        # One pixel of slack: a width rounded down by the layout does not cut a text that fits.
        return self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.contentsRect().width() + 1)

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if self._whole:
            super().paintEvent(event)  # on as many lines as its width asks
            return
        painter = QPainter(self)
        try:
            painter.setPen(self.palette().color(self.foregroundRole()))
            painter.drawText(self.contentsRect(), int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeading),
                             self.shown_text())
        finally:
            painter.end()


class ByChip(QLabel):
    """« filtered by « Filters, Mixed » » beside the title of a block of the panels window, or of a panel of its page,
    that shows no band: other blocks alone filtered its layers (``band_words.THEIRS``, 23/12/2026: each panel that
    only reads said the whole sentence again in a band of its own). A chip drawn here, cut with « … » when it lacks
    the room; its tooltip says what the layers keep, that the banner of the window says once.

    It never asks for room: it takes what the name beside it leaves, at most half of their line (``LEAST`` at
    least, set by who holds it), and draws nothing in less than its « … » takes; the buttons of a head stay on its
    line (review of 24/12/2026: it sent them under the name, and a block was 60 px wider at least with it).
    ``on_click``: what its « × » does, the « Unfilter » of the band it stands for (asked first: the filter is not of
    this block); none, it is words alone."""

    PAD, LEAST, CROSS = 7, 56, 13

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("label_panels_window_by")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self._full = ""
        self.on_click: Optional[Callable[[], None]] = None
        self.hide()

    def act(self, on_click: Optional[Callable[[], None]]) -> None:
        """What a click on it does (its « × »), None for nothing."""
        had = self.on_click is not None
        self.on_click = on_click
        if had != (on_click is not None):
            if on_click is None:
                self.unsetCursor()
            else:
                self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.updateGeometry()
            self.update()

    def _cross(self) -> int:
        """The room of its « × », none without a click."""
        return self.CROSS if self.on_click is not None else 0

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        if (self.on_click is not None and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.pos())):
            event.accept()
            self.on_click()
            return
        super().mouseReleaseEvent(event)

    def say(self, text: str, tip: str = "") -> None:
        """``text`` beside the title, "" for none; ``tip``: the sentence of what the layers keep."""
        tip = tip or text
        if text == self._full and tip == self.toolTip() and self.isHidden() == (not text):
            return
        self._full = text
        self.setToolTip(tip)
        self.setAccessibleName(text)
        self.setVisible(bool(text))
        self.updateGeometry()
        self.update()

    def full(self) -> str:
        return self._full

    def shown_text(self) -> str:
        """What its width leaves of its words."""
        return self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight,
                                             max(0, self.width() - 2 * self.PAD - self._cross()) + 1)

    def drawn(self) -> bool:
        """Whether its width leaves it anything to draw: its « … » at least."""
        return self.width() >= 2 * self.PAD + self._cross() + self.fontMetrics().horizontalAdvance("\u2026")

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt name
        metrics = self.fontMetrics()
        # Two pixels over its words, not four: the head of a block is ``TITLE_BUTTON + 6`` high, and squashed it
        return QSize(metrics.horizontalAdvance(self._full) + 2 * self.PAD + self._cross() + 2, metrics.height() + 2)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt name
        return QSize(0, self.sizeHint().height())

    def paintEvent(self, _event: Any) -> None:  # noqa: N802 - Qt name
        if not self.drawn():
            return
        try:
            from ..styles.mockup_design import plugin_is_dark, tokens
            found = tokens(plugin_is_dark(self))
            ink, edge = QColor(found["fm_text_muted"]), QColor(found["fm_field_border"])
        except Exception:  # no theme read: the colours of the words of the window
            ink = self.palette().color(self.foregroundRole())
            edge = QColor(ink)
            edge.setAlpha(90)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QPen(edge, 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            painter.drawRoundedRect(box, box.height() / 2.0, box.height() / 2.0)
            painter.setPen(ink)
            cross = self._cross()
            painter.drawText(self.rect().adjusted(self.PAD, 0, -self.PAD - cross, 0),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeading), self.shown_text())
            if cross:
                painter.drawText(self.rect().adjusted(self.width() - self.PAD - cross, 0, -self.PAD + 2, 0),
                                 int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), "\u00d7")
        finally:
            painter.end()


def _waits() -> str:
    return QCoreApplication.translate("Modules", "Changes to apply · click Filter")


def _said_apart(text: str) -> str:
    """What a panel says under its rows, without what the banner says already of all of them: that it applies by
    itself, that it has changes to apply."""
    if text.startswith(_waits()):
        text = text[len(_waits()):]
    by_itself = QCoreApplication.translate("Modules", "Applies automatically")
    return " · ".join(part for part in (part.strip() for part in text.split(" · ")) if part and part != by_itself)


class Banner(QWidget):
    """What the banner of the window says and does. Never shown itself: the window holds its buttons and its notes."""

    def __init__(self, window: Any) -> None:
        super().__init__(window)
        self.window = window
        self.hide()
        self.active = False  # the page shows: the line of each panel is out of view, the banner says it
        self.editing = False  # « Edit »: its tiles are moved and sized, the banner says how (``_edit_notes``)
        self._queue: List[str] = []  # banner Filter: the panels still to apply, in their order
        self._said_last: Any = None
        self._titles: Dict[str, str] = {}  # the title of each panel of the window, as the banner last said them
        self._said = QTimer(self)
        self._said.setSingleShot(True)
        self._said.setInterval(0)
        self._said.timeout.connect(self.refresh_banner)
        self._again = QTimer(self)  # said while something is under way: said again until it is over (refresh_banner)
        self._again.setSingleShot(True)
        self._again.setInterval(AGAIN_MS)
        self._again.timeout.connect(self.refresh_banner)
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(WAIT_MS)
        self._wait.timeout.connect(self._next_filter)
        for command, button in window.action_buttons.items():
            button.clicked.connect(lambda _checked=False, name=command: self.act(name))
        self._followed = None  # the controller of the Unfilter button whose reading the banner follows
        chooser = window.action_buttons["unfilter"]
        chooser.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        chooser.customContextMenuRequested.connect(self.choose_unfilter)
        window.more_button.clicked.connect(self._banner_menu)

    def _modules(self) -> Any:
        return getattr(self.window.dock, "_fm_modules", None)

    @staticmethod
    def _drop(widget: QWidget) -> None:
        if _alive(widget):
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()

    # --- what only the one that shows the panels knows ----------------------------------------

    def _layout_notes(self) -> List[str]:
        """Why the window shows columns though its page was chosen; nothing to say otherwise."""
        return []

    def _follow_busy(self) -> None:
        """Its tiles usable or not, as their panels are now (a pass under way)."""

    def set_editing(self, on: bool) -> None:
        """« Edit the page » (``on``), or « Done »: what shows the panels moves its tiles."""

    def _edit_notes(self) -> List[str]:
        """What the banner says while the page is edited, in the place of what waits for Filter."""
        return []

    # --- its "⋯" ---------------------------------------------------------------------------

    def _banner_menu(self) -> None:
        """The "⋯" of the banner: the layout of the window back to the automatic one."""
        button = self.window.more_button
        menu = QMenu(button)
        menu.setObjectName("menu_panels_window_more")
        edit = menu.addAction(_tr("Edit the page"))
        edit.setObjectName("action_panels_window_edit")
        edit.setEnabled(self.active)
        edit.triggered.connect(lambda _checked=False: self.set_editing(True))
        reset = menu.addAction(_tr("Reset the layout of the window"))
        reset.setObjectName("action_panels_window_reset_layout")
        reset.setEnabled(self.window.is_set())
        reset.triggered.connect(self.reset_layout)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(button.mapToGlobal(QPoint(0, button.height())))

    def reset_layout(self) -> None:
        """The blocks in the order of the tabs of the dock and at their automatic widths again, the tiles of the page
        at their automatic places and sizes, the map with them."""
        self.window.set_adjustments({}, by_user=True)
        self.window.set_grid(None, by_user=True)
        self.window.set_map_width(None, by_user=True)

    # --- what waits, and the actions on the panels it names -----------------------------------

    def run(self, key: str, command: str) -> None:
        """``command`` on the panel ``key``, by its own way (ModulesController.run)."""
        modules = self._modules()
        if modules is not None and key in self.window.members:
            self._flush_bands()
            modules.run(_module_id(key), command)
        self._said.start()

    def _flush_bands(self) -> None:
        """The distance just set in the band of a block written now, in this pass (ModulesController.act does the
        same for the band of the dock)."""
        self.window.flush_bands()

    def _states(self) -> List[Tuple[str, Dict[str, Any]]]:
        modules = self._modules()
        if modules is None or not hasattr(modules, "panel_state"):
            return []
        states = []
        for key in self.window.members:
            try:
                state = modules.panel_state(_module_id(key))
            except Exception:  # noqa: BLE001 - a panel that cannot say its state is left out of the banner
                logger.debug("Panel %s did not say its state", key, exc_info=True)
                state = None
            if state is not None:
                states.append((key, state))
        return states

    def _running(self) -> bool:
        """An operation of a panel is under way, or the plugin is busy, or a panel asks whether to filter large
        targets: the next one waits (ModulesController.run would refuse it, or open a second question)."""
        modules = self._modules()
        dock = self.window.dock
        working = getattr(modules, "working", None)  # the passes of a duo, one after the other, too
        return ((callable(working) and working() is True)
                or getattr(modules, "_feedback", None) is not None
                or getattr(modules, "_confirming", None) is not None
                or getattr(dock, "_filtering_in_progress", False) is True
                or getattr(dock, "_plugin_busy", False) is True)

    def act(self, command: str) -> None:
        """A button of the banner. Filter: every panel of the window whose choices wait for it, one after the other in
        their order. Unfilter: the active layer, as the button of the dock (UnfilterMenuController), and a right click
        the choice of the layers; without it, every panel that filters. Undo, Redo: in the one panel that can; with
        several, the user chooses the panel (each keeps its own history)."""
        if command == "filter":
            self._flush_bands()  # first: a distance just set there makes its panel wait for this Filter too
        states = self._states()
        if command == "filter":
            self._queue = [key for key, state in states if state["pending"] and state["valid"]]
            self._next_filter()
            return
        if command == "unfilter":
            menu = self._unfilter_menu()
            if menu is not None and menu.handle_click(self.window.action_buttons[command],
                                                      [_module_id(key) for key, _state in states]):
                self._said.start()
                return
            modules = self._modules()
            for key, _state in states:
                state = modules.panel_state(_module_id(key)) if modules is not None else None
                # One being edited, or busy, is left as it is (run would only say it is being edited).
                if state is not None and state["applied"] and not state["busy"] and not self._running():
                    self.run(key, "unfilter")
            return
        able = [(key, state["title"]) for key, state in states if state[command] and not state["busy"]]
        if len(able) == 1:
            self.run(able[0][0], command)
        elif able:
            button = self.window.action_buttons[command]
            menu = QMenu(button)
            menu.setObjectName(f"menu_panels_window_{command}")
            for key, title in able:
                action = menu.addAction(title)
                action.setObjectName("action_panels_window_" + key)
                action.triggered.connect(lambda _checked=False, name=key: self.run(name, command))
            menu.aboutToHide.connect(menu.deleteLater)
            menu.popup(button.mapToGlobal(QPoint(0, button.height())))

    def _unfilter_menu(self) -> Any:
        """The controller of the Unfilter button of the dock, whose reading of the layers the banner follows."""
        menu = getattr(self.window.dock, "_unfilter_menu", None)
        if menu is not None and menu is not self._followed:
            self._followed = menu
            menu.read.connect(self._said.start)
        return menu

    def choose_unfilter(self, _pos: Any = None) -> None:
        """A right click on Unfilter: the layers to unfilter, chosen in the bubble."""
        menu = self._unfilter_menu()
        if menu is not None:
            menu.show_menu(None, self.window.action_buttons["unfilter"],
                           [_module_id(key) for key in self.window.members])
            self._said.start()

    def _next_filter(self) -> None:
        """The next panel of the queue of Filter, once the one before is over (its pass, or its question on large
        targets, answered either way). A panel whose pass fails does not stop the others: each says its own error.
        One that is being edited, or no longer waits, is passed.

        A duo is one entry, asked as the bar of the dock asks it (ModulesController.act): run alone, each half by its
        own way, the spatial filter of the other half kept the layers around on the choice of before, while the band
        said they followed (audit of 21/12/2026). Its other half leaves the queue with it: refused or failed, the
        duo would be asked a second time, its question on large targets with it."""
        modules = self._modules()
        while self._queue and modules is not None:
            if self._running():
                self._wait.start()  # the pass of the panel before is not over
                return
            key = self._queue.pop(0)
            state = modules.panel_state(_module_id(key)) if key in self.window.members else None
            if state is not None and state["pending"] and state["valid"] and not state["busy"]:
                together = self._together(modules, key)
                self._queue = [name for name in self._queue if name not in together]
                modules.act(_module_id(key), "filter")  # it writes what the bands of the blocks hold first
                self._said.start()
        self._queue = []
        self._said.start()

    @staticmethod
    def _together(modules: Any, key: str) -> set:
        """The panels Filter of ``key`` acts on, itself and the one it opens with (``DuoActions.acting``)."""
        try:
            return {"module_" + name for name in modules.acting(_module_id(key))} | {key}
        except (AttributeError, RuntimeError, TypeError):  # panels that tell no duo: one panel, one entry
            return {key}

    def say_soon(self) -> None:
        """What the banner says changed (what the layers of the blocks keep: ``PanelsWindow.bands_told``): said again
        once the events under way are over."""
        self._said.start()

    def refresh_banner(self) -> None:
        """What the banner says (``notes``) and offers, as the panels of the window are now."""
        try:
            window = self.window
            states = self._states() if window.members else []
            busy = self._running() or bool(self._queue)
            if busy and window.members:  # not all that ends tells the panels: a question refused, the plugin free again
                self._again.start()
            notes: List[Tuple[str, str, str]] = []
            told: List[Tuple[str, str, str]] = []
            notes += [("info", "", text) for text in self._layout_notes()]
            if window.members and window.map_shown and window.map_squeezed:
                notes.append(("info", "", _tr("Map hidden: the window is too narrow")))
            for key, state in states:
                text, error = getattr(window.page(key), "status", lambda: ("", False))()
                said = "" if error else _said_apart(text)
                if state["pending"]:
                    waits = _tr("{}: changes to apply").format(state["title"])
                    if said and state.get("slow"):
                        waits = labelled(state["title"], said)  # why it waits: its slow targets
                    elif said and text.startswith(_waits()):
                        waits = "{} · {}".format(waits, said)
                    notes.append(("pending", key, waits))  # its line may still be that of before the change
                elif said and self.active:  # the line of the panel is not in view on the page: the banner says it
                    told.append(("status", key, labelled(state["title"], said)))
                if error and text:
                    notes.append(("error", key, labelled(state["title"], text)))
            notes += told  # after what waits for the user
            automatic = [state["title"] for _key, state in states if state["auto"]]
            if automatic and len(automatic) == len(states):
                notes.append(("auto", "", _tr("Applies automatically")))
            elif automatic:
                notes.append(("auto", "", _tr("Applies automatically: {}").format(", ".join(automatic))))
            # What the filter of other blocks keeps of the layers of a block that shows no band for it: once, here
            notes += [(_Note.KEPT, "", text) for text in getattr(window, "kept_notes", ())]
            self._titles = {key: state["title"] for key, state in states}
            if self.editing:  # its actions are those of the page: what waits for Filter waits until « Done »
                notes = [(_Note.HELP, "", text) for text in self._edit_notes()]
            self._say(notes, busy)
            pending = [state["title"] for _key, state in states if state["pending"] and state["valid"]]
            applied = [state["title"] for _key, state in states if state["applied"]]
            menu = self._unfilter_menu()
            choice = menu.choice([_module_id(key) for key, _state in states]) if menu is not None and states else ()
            tips = {
                "filter": (_tr("Filter the panels with changes to apply: {}").format(", ".join(pending)) if pending
                           else _tr("No panel has changes to apply")),
                "unfilter": (unfilter_tip(*choice) if choice else "") or (
                    _tr("Unfilter: {}").format(", ".join(applied)) if applied else _tr("No panel is filtered")),
            }
            enabled = {"filter": bool(pending), "unfilter": bool(applied or menu is not None and menu.filtered)}
            for command, nothing, some in (("undo", _tr("Nothing to undo"), _tr("Undo in {}")),
                                           ("redo", _tr("Nothing to redo"), _tr("Redo in {}"))):
                able = [state["title"] for _key, state in states if state[command]]
                enabled[command] = bool(able)
                tips[command] = some.format(", ".join(able)) if able else nothing
            for command, button in window.action_buttons.items():
                button.setEnabled(enabled[command] and not busy)
                button.setToolTip(tips[command])
                button.setAccessibleName(tips[command])
            self._follow_busy()
        except RuntimeError:  # the window or a panel went away
            pass

    def _say(self, notes: List[Tuple[str, str, str]], busy: bool) -> None:
        """The notes of the banner, made again only when they change: a waiting panel has its Apply beside it."""
        said = (tuple(notes), busy)
        if said == self._said_last:
            return
        self._said_last = said
        layout = self.window.notes.layout()
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                self._drop(item.widget())
        for kind, key, text in notes:
            layout.addWidget(_Note(text, kind, self.window.notes))
            if kind == "pending":
                apply = QPushButton(_tr("Apply"), self.window.notes)
                apply.setObjectName("pushButton_panels_window_apply_" + key)
                apply.setToolTip(_tr("Filter {}").format(self._titles.get(key, key)))
                apply.setAccessibleName(names_joined(apply.text(), self._titles.get(key, key)))
                apply.setEnabled(not busy)
                apply.clicked.connect(lambda _checked=False, name=key: self.run(name, "filter"))
                layout.addWidget(apply)
        layout.addStretch(1)
