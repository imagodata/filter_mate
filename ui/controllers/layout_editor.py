"""One edit session for the dock, its tabs, detached panels and complete widget rows."""
from __future__ import annotations

import contextlib
import copy
import logging
import weakref

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QMimeData, QObject, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QContextMenuEvent, QCursor, QDrag, QPalette
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox, QDialog, QDialogButtonBox, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSplitter, QTextEdit, QVBoxLayout, QWidget,
)

try:
    from qgis.PyQt.QtGui import QAction
except ImportError:  # Qt 5: QAction is in QtWidgets
    from qgis.PyQt.QtWidgets import QAction

from ...adapters.modules import layout_store
from ...core.modules import model as module_model
from ...core.modules import kinds, panel_layout, row_shape, window_grid
from ...core.modules.model import section_key as model_section_key
from ...infrastructure.wording import EDIT_KEYS, REDO_KEYS, UNDO_KEYS, with_keys
from ..layout.exploring_layout import BESIDE_THE_CHOICE, GROUPS, ExploringDrag, alt_alone as _alt_alone, arrange_groups
from ..layout.section_registry import REGISTRY
from ..layout.mockup_layout import BAND as ROW_BAND
from ..layout.widget_rows import NATIVE_KEYS, module_host, module_rows, native_hosts, tr
from ..widgets.module_rows_drag import ROW_MIME, RowDrag
from ..widgets.checkable_menu import CheckableMenu

# The focus came by the keyboard: Tab, Shift+Tab, a shortcut.
_KEYBOARD_FOCUS = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
                   Qt.FocusReason.ShortcutFocusReason)


def _busy_words():
    return tr("Wait for the current operation to finish, or open a supported project.")


def _inspector_hint():
    """What the inspector says with no row selected: the commands of a row are hidden in a session (friction 7)."""
    return tr("Select a row to move it. Right-click a row for its commands; Alt+Up and Alt+Down move it.")


def _typing(widget):
    """Whether ``widget`` is a field the user types in (Escape there is not a way out of the session)."""
    return isinstance(widget, (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit))


def _in_form(widget):
    """Whether ``widget`` is in the form of a widget open in its panel (ui/dialogs/module_editor.py, embedded): Escape
    there is not a way out of the session either, whatever the control (its kind, its layer and its field are
    lists)."""
    while widget is not None:
        if getattr(widget, "_embedded", None) is True:
            return True
        widget = widget.parentWidget()
    return False


def _alive(widget):
    """Whether Qt still has the object behind this name."""
    try:
        widget.objectName()
        return True
    except RuntimeError:
        return False


def _policy_value(policy):
    """A focus policy as a number a Qt property can hold: PyQt6 enums are not integers."""
    return int(getattr(policy, "value", policy))


def _style_pencil(button, icons):
    """The pencil of the title of the dock, or of the head of a panel of the panels window: a badge of the title."""
    from ..styles.mockup_design import render_icon, TITLE_BADGE_PRESSED, TITLE_BADGE_TEXT, title_badge_colors
    background, hover = title_badge_colors(bool(getattr(icons, "is_dark_mode", False)))
    icon = render_icon("edit", False, TITLE_BADGE_TEXT)
    if icon is not None:
        button.setIcon(icon)
    elif icons is not None:
        icons.set_button_icon(button, "layout_edit.svg")
    button.setStyleSheet(
        "QPushButton { background: %s; color: %s; border: 1px solid transparent;"
        " border-radius: 4px; padding: 0px; } QPushButton:hover { background: %s; }"
        " QPushButton:checked { background: %s; } QPushButton:checked, QPushButton:focus { border-color: %s; }"
        % (background, TITLE_BADGE_TEXT, hover, TITLE_BADGE_PRESSED, TITLE_BADGE_TEXT))


WINDOW_PENCIL = "pushButton_panels_window_edit"
# The pencils of the heads of the panels window: each session tells them (``_pencils_follow``), whichever was made first,
# the pencil or the layout editor.
_PENCILS = weakref.WeakSet()
# The ``editing_host`` of the session of the page of the panels window (« Edit the page », ui/layout/panels_board.py):
# it edits the panels the window holds (``_window``), and has no bar in the dock: its commands are in the banner.
WINDOW_SESSION = "panels_window"


def _pencils_follow(dock):
    for pencil in list(_PENCILS):
        if pencil._dock is dock:
            pencil.follow()


def window_pencil(dock, key, parent):
    """The pencil of the head of a panel of the panels window (ui/layout/panels_window.py), beside ⧉: the session of
    that panel, of its duo with it, in place in the window. None for a section that has no layout to edit."""
    if not (key.startswith("module_") or key in ("exploring", "filtering", "exporting")):
        return None
    return _WindowPencil(dock, key, parent)


class _WindowPencil(QPushButton):
    """Checked while its panel is edited; clicked then, it shows the way out of the session, as the pencil of the
    dock."""

    def __init__(self, dock, key, parent):
        from ..layout.dock_chrome import TITLE_BUTTON
        super().__init__(parent)
        self._dock, self.key = dock, key
        self.setObjectName(WINDOW_PENCIL)
        self.setCheckable(True)
        self.setFixedSize(TITLE_BUTTON, TITLE_BUTTON)
        self.setIconSize(QSize(14, 14))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(edit_tip())
        self.setAccessibleName(tr("Edit panel layout"))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.clicked.connect(self._clicked)
        _style_pencil(self, getattr(dock, "_icon_manager", None))
        _PENCILS.add(self)
        self.follow()

    def _editor(self):
        editor = getattr(self._dock, "_fm_layout_editor", None)
        return None if editor is None or editor.closed else editor

    def _clicked(self, *_args):
        editor = self._editor()
        if editor is not None:
            editor.show_exit() if editor.is_editing(self.key) else editor.begin_panel(self.key)
        self.follow()

    def follow(self):
        editor = self._editor()
        try:
            self.setChecked(bool(editor is not None and editor.is_editing(self.key)))
        except RuntimeError:  # deleted with its column
            pass


def _now(step):
    step()


def _later(step):
    """Run ``step`` once the menu it was chosen in is closed, and what its closing saved is saved."""
    QTimer.singleShot(0, step)


def _type_name(name):
    """A type of ``row_shape.changes`` as the editor of widgets names it."""
    from ..widgets.row_controls import chart_formats
    if name in (row_shape.BARS, row_shape.HISTOGRAM):
        return dict(chart_formats())[name]
    return QCoreApplication.translate("Modules", {row_shape.VALUES: "Values", row_shape.PICK: "Choice in a list",
                                                  row_shape.RANGE: "Numeric range"}[name])


logger = logging.getLogger("FilterMate")
BAR_MOST = 56  # px: the bar of a session is one line of buttons, beside two lines of words at most
MODE_MARK = "\u270e"  # ✎: what the bar says where « EDIT LAYOUT » itself has no room (``LayoutEditor._say_mode``)


def edit_tip() -> str:
    """The tooltip of a pencil: what it opens, and the keys that open it from the panel the keyboard is in."""
    return with_keys(tr("Edit panel layout"), EDIT_KEYS)


def _group_of(widget):
    """The group box that can be ticked ``widget`` is a direct child of, None when it is in none."""
    parent = widget.parentWidget()
    return parent if isinstance(parent, QGroupBox) and parent.isCheckable() else None


_GROUP_MARK = "widget_layout_group_mark"  # the child the guard gives a followed group box: never held


class _FreezeGuard(QObject):
    """Holds the widgets of an edit session disabled while business code enables them (Unfilter, Compare, Filter).

    Such an enable is what that code wants once the session is over: it replaces the state kept at the freeze.
    A disable that follows goes unseen (the widget already is, Qt sends nothing): the action buttons get their
    state from their own rules when the session ends (``_rule_states``), a widget with no rule comes back enabled.

    A group box that can be ticked rules what it holds: unticked, it disables its enabled children and clears
    the attribute that says "disabled on purpose"; ticked, it enables those without that attribute. A held
    widget has the attribute, so Qt passes it by, and the group is followed here instead. ``_ticked`` says, for
    a held child of such a group that is to come back enabled, whether an untick of the group is still ahead of
    it (True: unticked at the end, the group has it disabled) or behind it (False: enabled in a group that was
    already unticked, as its fold button is, or a field the dock enabled there).

    A tick is read from a child of the group made for it (``_GROUP_MARK``), hidden and never held: Qt enables it
    at each tick, with or without the signals of the group (the raster and point cloud panels tick theirs with
    the signals blocked).
    """

    def __init__(self, frozen, parent):
        super().__init__(parent)
        self._frozen = frozen
        self._ticked = {}
        self._groups = {}  # group box followed -> its mark

    def hold(self, widget):
        """Keep the state of ``widget`` and watch it; the caller disables it, again when it is held already."""
        if widget in self._frozen:
            self._enabled_unseen(widget)  # before the caller sets the attribute again
            return
        forced = widget.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled)
        # Its own state, not the one it has from a disabled parent: put back as False, that one would keep it
        # disabled once the parent is enabled again.
        self._frozen[widget] = not forced
        group = _group_of(widget)
        if group is not None:
            # Disabled without the attribute in an unticked group: the group did it, an untick is ahead of it
            # again as soon as the group is ticked. Enabled there: the untick is behind it.
            self._ticked[widget] = group.isChecked() or not widget.isEnabled()
            self._follow(group)
        widget.installEventFilter(self)

    def _follow(self, group):
        if group in self._groups:
            return
        mark = QWidget(group)
        mark.setObjectName(_GROUP_MARK)
        mark.setGeometry(0, 0, 0, 0)
        mark.hide()
        mark.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._as_its_group(mark, group)
        mark.installEventFilter(self)
        group.installEventFilter(self)
        self._groups[group] = mark

    @staticmethod
    def _as_its_group(mark, group):
        """``mark`` as Qt leaves a child of ``group``: disabled without the attribute when the group is unticked."""
        if group.isChecked():
            mark.setEnabled(True)
        elif mark.isEnabled() or mark.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled):
            mark.setEnabled(False)
            mark.setAttribute(Qt.WidgetAttribute.WA_ForceDisabled, False)

    @staticmethod
    def is_mark(widget):
        return widget.objectName() == _GROUP_MARK

    def _ahead(self, group):
        """What ``group`` holds enabled is disabled by its next untick, as Qt does to an enabled child."""
        for widget in list(self._ticked):
            try:
                if widget.parentWidget() is group:
                    self._ticked[widget] = True
            except RuntimeError:  # deleted meanwhile
                pass

    def _enabled_unseen(self, widget):
        """Take an enable Qt said nothing of: under a disabled parent it only clears the attribute a held
        widget has. The widget is enabled as soon as that parent is, its group allowing."""
        if not widget.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled):
            self._frozen[widget] = True
            if widget in self._ticked:
                self._ticked[widget] = True

    def release(self, widget):
        """Give ``widget`` the state it would have had, had it not been held (RuntimeError: it was deleted)."""
        enabled = self._frozen.pop(widget)
        ticked = self._ticked.pop(widget, False)
        if not widget.testAttribute(Qt.WidgetAttribute.WA_ForceDisabled):
            enabled = ticked = True  # as _enabled_unseen
        if widget not in self._groups:  # a group that is followed keeps being so
            widget.removeEventFilter(self)
        group = _group_of(widget) if enabled and ticked else None
        if group is not None and not group.isChecked():
            # As Qt leaves it: disabled, without the attribute, so that ticking the group enables it.
            widget.setEnabled(False)
            widget.setAttribute(Qt.WidgetAttribute.WA_ForceDisabled, False)
        else:
            widget.setEnabled(enabled)

    def forget_idle_groups(self):
        """Stop following the groups that hold nothing held any more."""
        used = set()
        for widget in self._ticked:
            try:
                used.add(widget.parentWidget())
            except RuntimeError:
                pass
        for group in [group for group in self._groups if group not in used]:
            mark = self._groups.pop(group)
            try:
                mark.removeEventFilter(self)
                mark.setParent(None)  # out of its group at once: nothing that lists its children meets it
                mark.deleteLater()
            except RuntimeError:  # deleted with its group
                pass
            try:
                if group not in self._frozen:
                    group.removeEventFilter(self)
            except RuntimeError:
                pass

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() != QEvent.Type.EnabledChange or not watched.isEnabled():
            return False
        if watched in self._frozen:
            self._frozen[watched] = True
            if watched in self._ticked:
                group = _group_of(watched)
                # Enabled in an unticked group: Qt leaves it so. In a ticked one: its untick will disable it.
                self._ticked[watched] = group is not None and group.isChecked()
            watched.setEnabled(False)
        elif self.is_mark(watched):
            group = watched.parentWidget()
            if group in self._groups:
                if group.isChecked():
                    self._ahead(group)  # ticked: Qt enabled what the group holds, the held ones excepted
                else:
                    self._as_its_group(watched, group)  # enabled by another hand: the next tick must show
        if watched in self._groups and not watched.isChecked():
            self._ahead(watched)  # an unticked group that comes back enabled disables what it holds again
        return False


class _OrderList(QListWidget):
    order_changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def dropEvent(self, event):  # noqa: N802
        super().dropEvent(event)
        if event.isAccepted():
            QTimer.singleShot(0, self._say_order)

    def _say_order(self):
        self.order_changed.emit()


class LayoutEditor(QObject):
    """The layout entry owns placement; the original row owner keeps every business signal."""

    # A session began, changed panel, or ended: the panels window shows the panels edited in columns (ui/layout/
    # panels_board.py), where their rows are, as in the dock; the session of its page keeps the page. Said before
    # anything of the session is placed.
    session_changed = pyqtSignal()
    # Undo, Redo or Discard of the session of the page may have changed: the banner of the window says them again.
    steps_changed = pyqtSignal()

    def __init__(self, dock):
        super().__init__(dock)
        self.dock = dock
        self.project = QgsProject.instance()
        self.editing = False
        self.editing_host = None
        # The session of a duo: (upper panel, lower panel), both edited, the bar on ``editing_host``, one of them.
        self._duo = ()
        # The session of the page of the panels window (``begin_window``): the panels it held when it began, all
        # edited; the window; its page as the last step left it (the tiles, the zones, the map), in each snapshot.
        self._window = ()
        self._page_window = None
        self._page = None
        self.session = 0  # counts the sessions: what opened one can tell it from a later one
        self._edited_hosts = set()
        self._pending_place = None  # (row, panel, index): where the row a move gives the other half of a duo goes
        # The widgets the session moved by hand, the lines of the panels as it began, and the panels whose rows are then
        # put in the order shown once it is over (``_order_panels``).
        self._moved, self._lines_at_start, self._to_order = set(), {}, set()
        # The panels as the session has them, and as the file being written takes them (``_order_in_file``)
        self._in_file = None
        # What the project showed without a layout of its own, and what the profile kept then, before each call of the
        # agent that gave it one (``layout_of_turn``)
        self._found = []
        # The two panels the session of a duo began with: Discard puts back the link between them, even once an agent
        # undid it; Undo and Redo do not (``_carry_live_changes``).
        self._halves = ()
        self.session_changed.connect(self._links_follow)
        self.session_changed.connect(lambda: _pencils_follow(self.dock))
        self.restoring = False
        self._lent_at = ()  # the rows lent when they were last placed (``_place``)
        self.closed = False
        self._generation = 0
        self._dragging = False
        self._section_dragging = False
        self._drag_row = None
        self._press = None
        self._second_press = False  # the press of a double click: its release toggles nothing
        self._selected = None
        self._pending_drop = None
        self._frozen = {}
        self._rules_due = False
        self._stops_due = False  # a refresh of the Tab stops is queued
        self._freeze_guard = _FreezeGuard(self._frozen, self)
        self._context = None
        self._save_error = ""
        self._section_drag_before = None
        self._tool_dialog = None
        self._roomed = None
        self._room_moved = False
        self._restore_failed = False
        self._save_message = None  # the warning with Retry of a layout that could not be saved
        self._filling_tools = False
        self._lines = {}
        self._watched = set()
        self._context_bars = {}
        self._native_hosts, self._native_rows = native_hosts(dock)
        self.hosts, self.rows = {}, {}
        self.history = panel_layout.History()
        self._state, self._version = layout_store.read(self.project)
        self._last_modules = []
        self._project_changing = False
        self._updating_modules = False
        self._baseline = None
        self._profile = None  # what the profile keeps of the sections, as the last step of the session left it
        self._follows = None  # the layout as the session began, in a project that has none of its own
        self._profile_due = False  # the project was cleared: a new one has its sections where the profile has them
        self._to_forget = set()  # panels deleted in the session: their history goes when it ends (M10)
        self._clean_at_start = False  # the project was saved when the session began (M7)
        self._marked_elsewhere = False  # something other than the panels marked it modified since
        self._start = None  # the panels and their layout when the session began, as the project file has them
        self._dirty_watched = False
        self._session_writable = True
        # During a session, Discard follows whether an operation runs: greyed with the reason, never refused
        # in silence (no signal says when an operation ends, hence a light check).
        self._busy_timer = QTimer(self)
        self._busy_timer.setInterval(500)
        self._busy_timer.timeout.connect(self._refresh_discard)
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.timeout.connect(self.sync)
        self._profile_timer = QTimer(self)  # a project cleared by a script: nothing says it is a new one
        self._profile_timer.setSingleShot(True)
        self._profile_timer.setInterval(1000)
        self._profile_timer.timeout.connect(self._follow_profile)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(60)
        self._scroll_timer.timeout.connect(self._autoscroll)
        self._hover = None
        self._session_page = None  # the page of the session, pinned or not: where it goes, the bar follows
        self._follow_timer = QTimer(self)  # the page of the session went to another panel: the bar follows it
        self._follow_timer.setSingleShot(True)
        self._follow_timer.setInterval(0)
        self._follow_timer.timeout.connect(self._follow_page)
        self._order_timer = QTimer(self)  # a pass runs, or another session is open: the rows are ordered after it
        self._order_timer.setSingleShot(True)
        self._order_timer.setInterval(200)
        self._order_timer.timeout.connect(self._order_panels)
        self._build_ui()
        self._exploring_drag = ExploringDrag(self)
        self._theme_manager = getattr(dock, "_theme_manager", None)
        if self._theme_manager is not None:
            self._theme_manager.add_theme_changed_callback(self._theme_changed)
        # cleared/readProject arrive after layer removal. A driver refresh in
        # between must not save the old placement into the newly emptied project.
        self._early_project_signal = ("aboutToBeCleared" if getattr(self.project, "aboutToBeCleared", None) is not None
                                      else "removeAll")
        early_signal = getattr(self.project, self._early_project_signal, None)
        self._early_project_connected = early_signal is not None
        if self._early_project_connected:
            early_signal.connect(self._project_clearing)
        # A new project, once QGIS says so: it clears the project before it reads another one too, and runs its events
        # between the two.
        from qgis.utils import iface
        self._new_project_signal = getattr(iface, "newProjectCreated", None)
        if self._new_project_signal is not None:
            self._new_project_signal.connect(self._follow_profile)
        # A layout that could not be saved is written again before the project is: it leaves with the file.
        self._write_signal = getattr(self.project, "writeProject", None)
        if self._write_signal is not None:
            self._write_signal.connect(self._before_project_write)
        self._saved_signal = getattr(self.project, "projectSaved", None)
        if self._saved_signal is not None:
            self._saved_signal.connect(self._project_written)
        self._collect()
        if not self._version:
            self._state = self.capture()
        self._last_modules = self._modules_data()
        for widget in (dock, self.toolbar):  # the dock closed, Escape on the bar of the session
            widget.installEventFilter(self)
            self._watched.add(widget)
        dock._fm_layout_editor = self
        self._apply(panels=self._version == 1)
        self._set_editing(False)

    def _build_ui(self):
        from ..layout.dock_chrome import TITLE_BUTTON
        bar = getattr(self.dock, "_fm_title_bar", None)
        self.toggle = QPushButton(self.dock)
        self.toggle.setObjectName("pushButton_layout_edit")
        self.toggle.setCheckable(True)
        self.toggle.setFixedSize(TITLE_BUTTON, TITLE_BUTTON)
        self.toggle.setIconSize(QSize(14, 14))
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setAccessibleName(tr("Edit panel layout"))
        self.toggle.setToolTip(edit_tip())
        # By Tab, not by a click: the panel the keyboard is in is the one the click edits.
        self.toggle.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.toggle.clicked.connect(self.pencil_clicked)
        if bar is not None:
            bar.hold(self.toggle)
        else:
            self.dock.dockWidgetContents.layout().insertWidget(0, self.toggle, 0, Qt.AlignmentFlag.AlignRight)
        self.toolbar = QWidget(self.dock.dockWidgetContents)
        self.toolbar.setObjectName("widget_layout_edit_bar")
        # One line: the name of the session, then its buttons. On two, the bar took 66 px of a small dock.
        row = QHBoxLayout(self.toolbar)
        row.setContentsMargins(6, 6, 6, 6)
        row.setSpacing(4)
        self.mode_label = QLabel(tr("EDIT LAYOUT"), self.toolbar)
        self.mode_label.setObjectName("label_layout_mode")
        self.mode_label.setTextFormat(Qt.TextFormat.PlainText)
        self.mode_label.setWordWrap(True)
        row.addWidget(self.mode_label, 1)
        self.exploring_button = QPushButton("EXPLORING…", self.toolbar)
        self.exploring_button.setObjectName("pushButton_layout_exploring")
        from .exploring_tool_choice import menu_title
        self.exploring_button.setToolTip(menu_title())
        self.exploring_button.setAccessibleName(menu_title())
        self.exploring_button.clicked.connect(self.show_exploring_tools)
        row.addWidget(self.exploring_button)
        # What the session of one panel can do with that panel, and the way to every panel.
        self.panel_button = QPushButton("⋯", self.toolbar)
        self.panel_button.setObjectName("pushButton_layout_panel")
        self.panel_button.setToolTip(tr("Panel options"))
        self.panel_button.setAccessibleName(tr("Panel options"))
        self.panel_button.clicked.connect(self.show_panel_menu)
        row.addWidget(self.panel_button)
        self.undo_button = QPushButton(self.toolbar)
        self.redo_button = QPushButton(self.toolbar)
        self.abandon_button = QPushButton(tr("Discard"), self.toolbar)
        self.finish_button = QPushButton(tr("Done"), self.toolbar)
        for button, name, tip, keys, callback in (
            (self.undo_button, "undo", "Undo layout change", UNDO_KEYS, self.undo),
            (self.redo_button, "redo", "Redo layout change", REDO_KEYS, self.redo),
            (self.abandon_button, "discard", "Discard layout edits", "", self._discard_clicked),
            (self.finish_button, "done", "Finish editing layout", "", self.finish),
        ):
            button.setObjectName("pushButton_layout_" + name)
            button.setToolTip(with_keys(tr(tip), keys) if keys else tr(tip))
            button.setAccessibleName(tr(tip))
            button.clicked.connect(callback)
            row.addWidget(button)
        self.dock.dockWidgetContents.layout().insertWidget(0, self.toolbar)
        # Holds, at the top of a page that scrolls, the height of the bar pinned over it.
        self._bar_room = QWidget(self.dock.dockWidgetContents)
        self._bar_room.setObjectName("widget_layout_edit_bar_room")
        self._bar_room.hide()
        self._pinned = None
        self._pinned_page = None
        self.inspector = QWidget(self.dock.dockWidgetContents)
        self.inspector.setObjectName("widget_layout_row_inspector")
        inspector_column = QVBoxLayout(self.inspector)
        inspector_column.setContentsMargins(6, 6, 6, 6)
        inspector_column.setSpacing(4)
        self.selection = QLabel(_inspector_hint(), self.inspector)
        self.selection.setWordWrap(True)
        self.selection.setTextFormat(Qt.TextFormat.PlainText)
        inspector_column.addWidget(self.selection)
        self.dock.dockWidgetContents.layout().addWidget(self.inspector)
        # In the session of a duo, each half says which it is above its rows: the bar is on one of them only.
        self._half_tags = {}
        for half, words in (("upper", tr("Upper half · what you choose")), ("lower", tr("Lower half · what filters"))):
            tag = self._half_tags[half] = QLabel(words, self.dock.dockWidgetContents)
            tag.setObjectName("label_layout_duo_half")
            tag.setProperty("fm_half", half)
            tag.setTextFormat(Qt.TextFormat.PlainText)
            tag.setWordWrap(True)
            tag.hide()
        self.toolbar.hide()
        self.inspector.hide()
        self._refresh_edit_icons()

    def _refresh_edit_icons(self):
        icons = getattr(self.dock, "_icon_manager", None)
        if icons is not None:
            for button, name in ((self.undo_button, "undo.png"), (self.redo_button, "redo.png"),
                                 (self.finish_button, "layout_done.svg")):
                icons.set_button_icon(button, name)
        from ..styles.mockup_design import render_icon
        dark = bool(getattr(icons, "is_dark_mode", False))
        # « EXPLORING… » was cut at both ends in a dock of 400 px, and squeezed the name of the session to three lines.
        tools = render_icon("settings", dark)
        if tools is not None:
            self.exploring_button.setIcon(tools)
        self.exploring_button.setText("" if tools is not None else "EXPLORING…")
        _style_pencil(self.toggle, icons)
        window = getattr(getattr(self.dock, "_fm_panels", None), "_panels_window", None)
        try:
            for pencil in window.findChildren(QPushButton, WINDOW_PENCIL) if window is not None else ():
                _style_pencil(pencil, icons)
        except RuntimeError:  # the window went
            pass

    def _theme_changed(self, _theme):
        # Other theme callbacks rebuild button styles and icons; apply after they finish.
        QTimer.singleShot(0, self._apply_editor_theme)

    def _apply_editor_theme(self):
        if self.closed:
            return
        self._refresh_edit_icons()
        icons = getattr(self.dock, "_icon_manager", None)
        if icons is not None:
            for row in self.rows.values():
                for button in [row.button] + row.holder.findChildren(QPushButton):
                    name = button.property("icon_name")
                    if name:
                        icons.set_button_icon(button, name)
        from ..styles.editor_style import style_editor
        for dialog in self.dock.findChildren(QDialog):
            if dialog.property("fm_own_style") and dialog.objectName() in (
                    "dialog_layout_exploring_tools", "dialog_module_editor", "dialog_module_widget_editor"):
                style_editor(dialog)
        if self._tool_dialog is not None:
            self._fill_tools()

    def exploring_group_layout(self, kind):
        if kind == "vector":
            return getattr(self.dock, "verticalLayout_exploring_tabs_content", None)
        page = self.dock._fm_sections._pages.get("exploring")
        panel = page.findChild(QWidget, f"widget_{kind}_exploring_panel") if page is not None else None
        return panel.layout() if panel is not None else None

    def exploring_group_order(self, kind):
        return panel_layout.ordered(self._state.get("groups", {}).get(kind, ()), GROUPS[kind])

    def chosen_group_order(self, kind):
        """The order the user gave the groups, empty when they never moved one."""
        return tuple(self.exploring_group_order(kind)) if self._state.get("groups", {}).get(kind) else ()

    def _usual_groups(self, kind):
        """The order of the groups nobody moved. () when it has no one answer: the words of a raster start with
        « Values », or with « Classes » for a land cover (``RasterExploringPanel._card_words``)."""
        native = getattr(self.dock, "_fm_native", None)
        return () if kind == "raster" and native is not None and native.cards is True else tuple(GROUPS[kind])

    def apply_exploring_groups(self):
        for kind in GROUPS:
            self.arrange_exploring_groups(kind)

    def arrange_exploring_groups(self, kind):
        layout = self.exploring_group_layout(kind)
        if layout is not None:
            native = getattr(self.dock, "_fm_native", None)
            order = self.exploring_group_order(kind)
            if native is not None and native.cards:  # what goes with the choice comes after it
                order = sorted(order, key=lambda name: name in BESIDE_THE_CHOICE)
            arrange_groups(layout, order)
            if native is not None and native.cards:
                native.order_words(kind)

    def exploring_panels_ready(self):
        self.apply_exploring_groups()
        if self.is_editing("exploring"):
            self._freeze()

    def exploring_words_changed(self):
        """The words of a raster or of a cloud were written again (it has other groups): these are handles too."""
        if self.is_editing("exploring"):
            QTimer.singleShot(0, self._hold_new_words)  # once the panel has all its groups

    def _hold_new_words(self):
        if self.is_editing("exploring"):
            self._freeze()

    def exploring_kind(self):
        coverage = getattr(getattr(self.dock, "_controller_integration", None), "coverage_controller", None)
        rail = coverage.rail() if coverage is not None else None
        return rail.rail_kind() if rail is not None else "vector"

    def set_exploring_groups(self, kind, order):
        if not self.is_editing("exploring") or kind not in GROUPS or self._busy():
            return False
        order = panel_layout.ordered(order, GROUPS[kind])
        if tuple(order) != (self.chosen_group_order(kind) or self._usual_groups(kind)):
            state = copy.deepcopy(self._state)
            state.setdefault("groups", {})[kind] = order
            self._record(state)
            self.apply_exploring_groups()
        return True

    def move_exploring_item(self, category, kind, name, before, visible):
        if self.exploring_kind() != kind or not self.is_editing("exploring") or name not in visible or self._busy():
            return False
        target = [item for item in visible if item != name]
        target.insert(target.index(before) if before in target else len(target), name)
        if target == visible:
            return False
        if category == "groups":
            order = self.exploring_group_order(kind)
        else:
            from .exploring_tool_choice import LAYOUT_BUTTONS
            names = {button: key for key, button in LAYOUT_BUTTONS[kind].items()}
            order = self.exploring_order(kind)
            visible, target = [names[item] for item in visible], [names[item] for item in target]
        replacements = iter(target)
        order = [next(replacements) if item in visible else item for item in order]
        if category == "groups":
            return self.set_exploring_groups(kind, order)
        moved = self._set_exploring_order(kind, order)
        if self._tool_dialog is not None:
            self._fill_tools()
        return moved

    def _modules_data(self):
        modules = getattr(self.dock, "_fm_modules", None)
        return modules.modules() if modules is not None else []

    def _collect(self):
        if "filtering.source" not in self._native_rows and not self._source_is_lent():
            _hosts, added = native_hosts(self.dock, skip=self._native_rows)
            self._native_rows.update(added)
            self._native_rows = {section + "." + key: self._native_rows[section + "." + key]
                                 for section, names in NATIVE_KEYS.items() for key in names
                                 if section + "." + key in self._native_rows}
        self.hosts = dict(self._native_hosts)
        self.rows = dict(self._native_rows)
        self._watched = {widget for widget in self._watched if _alive(widget)}  # tabs that went away
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            for module in modules.modules():
                tab = modules.tab(module["id"])
                if tab is None:
                    continue
                tab._layout_editor = self
                self.hosts[tab.host_id()] = module_host(tab)
                self.rows.update(module_rows(tab))
        for host in self.hosts.values():
            host.page.setAcceptDrops(True)
            if host.page not in self._watched:
                host.page.installEventFilter(self)
                self._watched.add(host.page)
        for row in self.rows.values():
            for handle in row.handles:
                handle.setProperty("fm_layout_row", row.key)
                if handle not in self._watched:
                    handle.installEventFilter(self)
                    self._watched.add(handle)

    def owners(self):
        lent = self._lent()
        return {key: [row.key for row in self.rows.values() if row.owner == key and row.key not in lent]
                for key in self.hosts}

    def _lent(self):
        """The rows whose field stands elsewhere for now: the source layer at the top of EXPLORING, the relation and
        the distance in the band over the splitter (ui/layout/native_duo.py). They keep their place in the layout."""
        native = getattr(self.dock, "_fm_native", None)
        return (("filtering.source",) if self._source_is_lent() else ()) + (
            native.lent_rows() if native is not None else ())

    def _source_is_lent(self):
        return getattr(self.dock._fm_sections, "_source_row", None) is not None

    def positions(self):
        """Where each row is shown: as the layout says, but a row lent to a section turned off goes home.

        FILTERING or EXPORTING turned off hid the row of a panel placed there, and it still filtered with its
        panel (M2). Its place stays in the layout, for the day the section comes back.
        """
        owners = self.owners()
        state = self._state
        hidden = self._hidden_hosts()
        if hidden:
            rows = dict(state.get("rows", {}))
            for key in hidden:
                if key in rows:
                    rows[key] = [name for name in rows[key] if name in owners.get(key, ())]
            state = dict(state, rows=rows)
        return panel_layout.placements(state, owners)

    def _section_shown(self, key):
        shown = getattr(self.dock._fm_sections, "section_shown", None)
        return shown(key) is not False if callable(shown) else True

    def _hidden_hosts(self):
        """FILTERING and EXPORTING when turned off: no row is shown there, none can go there."""
        return [key for key in ("filtering", "exporting") if key in self.hosts and not self._section_shown(key)]

    def destinations(self, row_id):
        """The panels a row can be moved to from its menu: not where it is, nor a section turned off; in the session
        of a duo, the other half; in that of the page of the panels window, the other panels of the window."""
        host, hidden = self.host_of(row_id), self._hidden_hosts()
        return [key for key in self._window or self._duo or self.hosts if key != host and key not in hidden]

    def host_of(self, row_id):
        return next((key for key, names in self.positions().items() if row_id in names), None)

    def capture(self):
        state = copy.deepcopy(self._state)
        sections = self.dock._fm_sections
        for zone, rail in (("top", sections.top_rail), ("bottom", sections.bottom_rail)):
            existing = state["rails"][zone]
            state["rails"][zone] = list(rail.sections()) + [key for key in existing if REGISTRY.get(key) is None]
        panels = getattr(self.dock, "_fm_panels", None)
        if panels is not None:
            state["panels"] = self._panels_apart(state["panels"])
            self._capture_window(state, panels)
        return state

    def _panels_apart(self, kept):
        """The panels of QGIS as the project keeps them: as they are, and the sections ``kept`` as apart that are
        turned off, which are apart again the day they are turned on."""
        panels = self.dock._fm_panels
        apart = getattr(panels, "apart", None)
        return [list(group) for group in (apart(kept) if callable(apart) else panels.groups())]

    def tab_order(self):
        """``{"top" or "bottom": the sections of that rail in their order}``, those of FilterMate and the panels. It is
        kept beside the panels, whose own order in the project is not that of their tabs once one was dragged."""
        sections = self.dock._fm_sections
        return {"top": list(sections.top_rail.sections()), "bottom": list(sections.bottom_rail.sections())}

    def tabs_back(self, here, changes, kept=()):
        """The tabs as changes of the agent taken back, or made again, one after the other leave them (``tab_order`` for
        each: ``here`` before the panels came back or went, ``(was, wanted)`` of each change); those the user moved
        since stay (``panel_layout.back_in_order``, ``kept`` too)."""
        pages = self.dock._fm_sections._pages
        self._set_tabs({zone: panel_layout.back_in_order(
            here[zone], [(was[zone], wanted[zone]) for was, wanted in changes],
            [key for key in REGISTRY.keys(stack=zone) if key in pages], kept) for zone in ("top", "bottom")})

    def tabs_follow(self, names):
        """The tabs of the panels ``names`` in that order, each in its rail; the others, of FilterMate, do not move."""
        self._set_tabs({zone: panel_layout.in_turn(line, names) for zone, line in self.tab_order().items()})

    def _set_tabs(self, order):
        if self.closed or self.editing or self._project_changing:
            return
        # What the project keeps of a section this FilterMate does not have goes last, as in ``capture``. So does a
        # panel gone: one made under its id, once QGIS was started again, took its place
        rails = {zone: line + [key for key in self._state["rails"][zone]
                               if key not in line and REGISTRY.get(key) is None] for zone, line in order.items()}
        if order == self.tab_order() and rails == self._state["rails"]:
            return  # saved so too: a panel that came back last is at its place in no layout
        state = self.capture()
        state["rails"] = rails
        self._record(state)
        self._apply()

    def row_lines(self):
        """``{panel or section: the rows shown there, in their order}``: what a turn of the agent keeps beside the
        panels, whose own order is not that of their widgets once one was moved (a session, ``place_row``)."""
        return {host: list(names) for host, names in self.positions().items()}

    def place_row(self, row_id, index):
        """A widget at ``index`` among the rows shown in its panel, outside any session (the agent: set_widget and
        create_widget with a position), as Move up and Move down of a session leave it: the layout keeps its place.
        True when it stands there, already or now; False when it is shown elsewhere than in its panel, or cannot move
        now (a session open, the dock busy)."""
        if self.closed or row_id not in self.rows:
            return False
        host = self.host_of(row_id)
        if host is None or host != self.rows[row_id].owner:
            return False
        line = list(self.positions()[host])
        line.remove(row_id)
        line.insert(max(0, min(index, len(line))), row_id)
        if line == self.positions()[host]:
            return True  # there already (made at its place in a panel nobody arranged): nothing to keep
        if self.editing or self._project_changing or self._busy():
            return False
        return self._set_line(host, line)

    def can_place(self, row_id=None):
        """Whether ``place_row`` can move a widget now, shown in its own panel (any widget of a panel when none is
        named: one about to be made)."""
        if self.closed or self.editing or self._project_changing or self._busy():
            return False
        return row_id is None or row_id in self.rows and self.host_of(row_id) == self.rows[row_id].owner

    ROWS_BACK, ROWS_LEFT = "back", "left"

    def rows_back(self, host, left, wanted):
        """The widgets shown in ``host`` as a move of the agent taken back, or made again, leaves them (``wanted``),
        while those it moved stand as it left them (``left``). ``ROWS_BACK`` when some moved; ``ROWS_LEFT`` when they
        are not as wanted and stay: moved by the user since (``panel_layout.stands``), or a session is open; "" when
        there is nothing to do (so already, the panel gone)."""
        if self.closed or host not in self.hosts:
            return ""
        shown = self.positions()[host]
        line = panel_layout.back_in_line(shown, wanted)
        if line is None:
            return ""
        if self.editing or self._project_changing or not panel_layout.stands(shown, left):
            return self.ROWS_LEFT
        return self.ROWS_BACK if self._set_line(host, line) and self.positions()[host] != shown else self.ROWS_LEFT

    def page_rank(self, row_id):
        """The rank of a widget among those of its panel as the page of the panels window is read, from 0: the page
        arranges its tiles itself, a widget placed in its panel may not stand there where it was asked. None when it
        shows no tile of it."""
        board, row = self._page_board(), self.rows.get(row_id)
        if board is None or row is None:
            return None
        names = {name for name, other in self.rows.items() if other.owner == row.owner}
        read = [name for name in window_grid.reading(board.cells()) if name in names]
        return read.index(row_id) if row_id in read else None

    def unsaved(self):
        """Whether the project did not take the layout as it is now (``_write``): what was moved is so on screen only."""
        return bool(self._save_error) and not self.closed

    def _page_board(self):
        """The page of the panels window while it shows its tiles; None otherwise."""
        window = getattr(getattr(self.dock, "_fm_panels", None), "_panels_window", None)
        board = getattr(window, "board", None)
        return board if board is not None and getattr(board, "active", False) is True else None

    def _set_line(self, host, line):
        """The rows shown in ``host`` in the order ``line``, kept by the layout; False when it could not be."""
        if line == self.positions()[host]:
            return True
        owners = self.owners()
        state = self._state
        if line and sorted(panel_layout.placements(state, owners).get(host, ())) != sorted(line):
            # Rows sent home (their section turned off, M2) are placed there for good once the panel they are shown
            # in is arranged anew, as in ``move_row``
            state = copy.deepcopy(state)
            for key in self._hidden_hosts():
                if key in state["rows"]:
                    state["rows"][key] = [name for name in state["rows"][key] if name not in line]
        try:
            state = panel_layout.with_line(state, host, line, owners)
        except panel_layout.LayoutError:
            return False
        self._record(state)
        self._apply()
        board = self._page_board()
        if board is not None and not self._window and getattr(board, "gesture", None) is None:
            self._quietly(board.decide)  # the page follows the rows of its panels: ``_apply`` tells it in a session
        return True

    @staticmethod
    def _capture_window(state, panels):
        """The panels window as it is, kept beside the panels of QGIS (ui/layout/section_panels.window_state)."""
        window_state = getattr(panels, "window_state", None)
        kept = window_state() if callable(window_state) else None
        if kept is not None:
            state["window"] = kept

    def _snapshot(self):
        snapshot = {"layout": copy.deepcopy(self._state), "modules": copy.deepcopy(self._last_modules)}
        if self._page is not None:  # the session of the page of the panels window: its page too
            snapshot["page"] = copy.deepcopy(self._page)
        snapshot["profile"] = self._profile
        return snapshot

    def _profile_now(self):
        """What the profile keeps for the projects without a layout of their own: the sections apart, the order of the
        tabs."""
        from ..layout.dock_chrome import saved_orders
        kept = getattr(getattr(self.dock, "_fm_panels", None), "kept_apart", None)
        return {"panels": kept() if callable(kept) else (), "rails": saved_orders(),
                # The tools of the rail the session ticked by right-click, ``{(kind, name): shown}``
                "tools": dict((self._profile or {}).get("tools", {}))}

    def _profile_back(self, snapshot):
        """Undo and Discard give the profile back what it kept before the moves they take back, not the layout of this
        project; Redo, what the move had written there."""
        kept, now = snapshot.get("profile"), self._profile
        if kept is None or kept == now:
            return
        from ..layout.dock_chrome import save_order
        self._profile = kept
        if kept["panels"] != now["panels"]:
            self.dock._fm_panels.keep_apart(kept["panels"])
        for stack, order in kept["rails"].items():
            if order != now["rails"][stack]:
                save_order(stack, order)
        for (kind, name), shown in kept.get("tools", {}).items():
            if now.get("tools", {}).get((kind, name)) != shown:
                self._keep_tool(kind, name, shown)

    def _snapshot_now(self):
        """The same, with the page as it is now: between two steps its columns follow the width of the window."""
        self._page = self._page_now()
        return self._snapshot()

    def _page_now(self):
        """The page of the panels window whose session is open, as it is now (``Board.page_state``); None for another
        session."""
        page_state = getattr(getattr(self._page_window, "board", None), "page_state", None)
        return page_state() if self._window and callable(page_state) else None

    def _record(self, state, profile=None):
        before = self._snapshot()
        self._state = panel_layout.clean(state)
        if profile is not None:  # a section moved: what the profile keeps since (``_profile_now``)
            self._profile = profile
        self._last_modules = self._modules_data()
        self._page = self._page_now()  # what the change did to the page (a tile kept by a widget gone elsewhere)
        if self.editing and self._section_drag_before is None:
            self.history.record(before, self._snapshot())
        self._write()
        self._buttons()

    def _write(self):
        if self.restoring or self.closed:
            return
        try:
            layout_store.write(self._state, self.project)
            self._version = layout_store.read(self.project)[1]
            had_error, self._save_error = bool(self._save_error), ""
            self._drop_save_message()
            if had_error and self.editing:
                self._buttons()  # the bar of the session kept the error after a Retry that worked (M8)
            return True
        except panel_layout.LayoutError as exc:
            self._save_error = tr("The panel layout could not be saved in this project.")
            logger.warning("Panel layout not saved: %s", exc)
            return False

    def sections_changed(self):
        if not self.restoring and not self.closed and not self._project_changing and not self._updating_modules:
            if self.editing and self._window and set(self._window_members()) != set(self._window):
                # A panel came into the panels window, or left it: the session of its page edits the panels it held,
                # and ends as by Done, saying what is kept
                self.finish(say=True)
            captured, profile = self.capture(), self._profile_now()
            if self.editing and self.editing_host is not None:
                tidying = self._only_tidying(captured)
                self._state, self._profile = captured, profile
                snapshots = [self._baseline] + self.history.undo_stack + self.history.redo_stack
                for snapshot in snapshots:
                    if snapshot is not None:
                        for key in ("rails", "panels", "window"):
                            if key in captured:
                                snapshot["layout"][key] = copy.deepcopy(captured[key])
                        self._snapshot_profile(snapshot, profile)
                if not tidying:
                    self._write()
            elif self._only_tidying(captured):
                self._state, self._profile = panel_layout.clean(captured), profile
            else:
                self._record(captured, profile)
        self._set_rails_editing()

    def _only_tidying(self, captured):
        """Sections and tabs of FilterMate moved in a project that has no layout of its own: the profile keeps all of
        it and the project shows what the profile keeps, so nothing is written in it, nor asked to be saved. A session
        of every panel is a layout wanted in the project: it is written."""
        if self._version == 1 or (self.editing and self.editing_host is None):
            return False
        kept = getattr(getattr(self.dock, "_fm_panels", None), "kept_apart", None)
        if not callable(kept):
            return False
        after = panel_layout.clean(captured)
        if set(map(tuple, after["panels"])) != set(map(tuple, kept())):
            return False  # apart here otherwise than the profile says: a custom panel, which it never holds
        from ..layout.dock_chrome import kept_order
        for zone, rail in after["rails"].items():
            known = [key for key in REGISTRY.keys(stack=zone) if key in self.dock._fm_sections._pages]
            if self._rail_order(rail, known) != self._rail_order(kept_order(zone), known):
                return False  # the tab of a custom panel dragged: an order of this project alone
        before = panel_layout.clean(self._state)
        for layout in (before, after):
            del layout["panels"], layout["rails"]
        return before == after

    @staticmethod
    def _snapshot_profile(snapshot, profile):
        """``profile`` in a step of the session, which keeps its own tools of the rail."""
        tools = (snapshot.get("profile") or {}).get("tools", {})
        snapshot["profile"] = dict(profile, tools=tools)

    def sections_merged(self):
        """Every section was put back in the dock. None had to move when the one kept apart is turned off: the project
        forgets it all the same, as the profile does. None at all was apart here: only the profile changed, no step of a
        session, and Discard gives it back."""
        if self._panels_apart(self._state["panels"]) != self._state["panels"]:
            self.sections_changed()
        elif self.editing:
            self._profile = self._profile_now()
            if self.editing_host is not None:  # what the sections do meanwhile is not of the session of one panel
                for snapshot in [self._baseline] + self.history.undo_stack + self.history.redo_stack:
                    self._snapshot_profile(snapshot, self._profile)

    def section_drag_started(self):
        if not self.closed:
            self._section_dragging = True
            self._section_drag_before = self._snapshot() if self.editing and self.editing_host is None else None

    def section_drag_finished(self):
        self._section_dragging = False
        before, self._section_drag_before = self._section_drag_before, None
        if before is not None and self.editing and not self.closed and not self._project_changing:
            self._state = self.capture()
            self._last_modules = self._modules_data()
            self.history.record(before, self._snapshot())
            self._write()
            self._buttons()

    def before_modules_change(self):
        """Put borrowed widgets home before their original ModuleTab updates or retires them."""
        if self.closed or self.restoring or self._project_changing:
            return
        self._updating_modules = True
        self._park_edit_ui()
        self._thaw()
        self._place(self.owners())

    def modules_changed(self):
        self._updating_modules = False
        if self.closed or self.restoring or self._project_changing:
            return
        self._collect()
        if self.editing_host is not None and self.editing_host != "exploring" and any(
                key not in self.hosts for key in self._window or self._duo or (self.editing_host,)):
            self._end_session("panel_removed")
        elif self._duo and self.duo_of(self.editing_host) != self._duo:
            # No longer a duo (``links_change`` ended the session of the ways the user has): the panel with the bar
            # goes on alone; Discard still puts both back.
            self._duo = ()
            self._tag_halves()
            self._quietly(self.session_changed.emit)  # the pencils of the panels window, the chain, the zones
        state = copy.deepcopy(self._state)
        # ModulesController reconstructs its default rails. Keep the project's mixed order around new tabs.
        for zone, rail in (("top", self.dock._fm_sections.top_rail), ("bottom", self.dock._fm_sections.bottom_rail)):
            state["rails"][zone] = panel_layout.ordered(state["rails"][zone], rail.sections())
        panels = getattr(self.dock, "_fm_panels", None)
        if panels is not None:
            # Changing a tab's stack attaches its page before moving it. Save
            # that resulting membership along with the updated module/rails.
            state["panels"] = self._panels_apart(state["panels"])
            self._capture_window(state, panels)  # a panel deleted there left it
        # What is kept of a panel goes with it. A panel made takes nothing of one that had its id: an Undo of the agent
        # reads the project again, and leaves there the places of what it removes, which its Redo finds
        changed = {"module_" + module["id"] for module in self._last_modules} ^ {
            "module_" + module["id"] for module in self._modules_data()}
        if changed:
            for names in state["rows"].values():
                names[:] = [name for name in names if "module_" + name.split(".", 1)[0] not in changed]
            for key in changed:
                state["rows"].pop(key, None)
        # A widget that was removed leaves its place: the next one created takes the same identifier, and
        # would appear where the old one had been moved (another tab, the middle of a panel). One made finds none.
        gone = ({row["id"] for module in self._last_modules for row in module.get("rows", ())}
                ^ {row["id"] for module in self._modules_data() for row in module.get("rows", ())})
        if gone:
            for names in state["rows"].values():
                names[:] = [name for name in names if name not in gone]
        pending = self._pending_place
        if pending is not None and self.editing:
            owners = self.owners()
            if pending[1] in owners and any(pending[0] in names for names in owners.values()):
                # The row given the other half of a duo is placed where it was dropped: one step with the move. Not
                # before its panel has it: a choice saved while the panels are drawn again comes here first.
                self._pending_place = None
                state = panel_layout.moved_row(state, *pending, owners)
        now = self._modules_data()
        if now != self._last_modules:
            if self.editing and self._carry_live_changes(now):
                if self._modules_data() != self._last_modules:  # the session's own part makes a step
                    self._record(state)
                else:
                    self._state = panel_layout.clean(state)
                    self._write()
                    self._buttons()
            else:
                self._record(state)
        self._apply()
        keep = getattr(panels, "keep_one_in_dock", None)
        if callable(keep) and keep():  # the panel deleted was the last one of the dock
            self._state = self.capture()
            self._write()

    def _shown_in(self, row_id, module_id):
        """The panel a row of ``module_id`` is shown in, by the layout as it stood before the change.

        A row removed or added has no place in ``positions()`` any more or yet: the layout still names the
        first, the second is at home. A row lent to a section turned off is at home too (M2).
        """
        hidden = self._hidden_hosts()
        for host, names in self._state.get("rows", {}).items():
            if row_id in names and host not in hidden and host in self.hosts:
                return host
        return model_section_key(module_id)

    def _carry_live_changes(self, now):
        """Take what is not the session's into every snapshot of the session; False when nothing is live.

        A value set in a row is the session's when the panel the row is shown in is edited, whatever panel it
        belongs to (a row of m1 lent to the FILTERING being edited); a row added or removed is when that panel
        or its own is; the title, the order of rows and the other keys of a panel are when that panel is. A value set in a live panel made an Undo step that put nothing back (M4),
        and Discard took it back with the start of the session (M1). What is live is taken into every
        snapshot and into the state the next step starts from; the session's part, if any, still makes a step.
        A panel added or removed is left to a step.
        """
        before = {module["id"]: module for module in self._last_modules}
        after = {module["id"]: module for module in now}
        if set(before) != set(after):
            return False
        changed = [key for key in after if after[key] != before[key]]
        # What no widget shows goes with the last one of its duo that reads it (the zone of a raster,
        # ``module_model.settled``): with a row of the session, it is the session's too.
        touched = {key for key in changed if self._touches(before[key], after[key])}
        live = {}
        for key in changed:
            module_live = not self.is_editing(model_section_key(key))
            zones = set()
            if touched & {key, module_model.mate(self._last_modules, key)}:
                kept = {row["id"] for row in after[key].get("rows", ())}
                zones = {row["id"] for row in before[key].get("rows", ())
                         if row["id"] not in kept and kinds.hidden(row.get("kind"))}

            def row_live(row_id, key=key, zones=zones):
                return row_id not in zones and not self.is_editing(self._shown_in(row_id, key))
            partial = self._carried(before[key], before[key], after[key], row_live, module_live)
            if partial != before[key]:
                live[key] = (row_live, module_live)
        if not live:
            return False
        gone = set()
        for key, (row_live, _module_live) in live.items():
            kept = {row["id"] for row in after[key].get("rows", ())}
            gone |= {row["id"] for row in before[key].get("rows", ())
                     if row["id"] not in kept and live[key][1] and row_live(row["id"])}
        for snapshot in [self._baseline] + self.history.undo_stack + self.history.redo_stack:
            if snapshot is None:
                continue
            # The start of the session of a duo keeps the link of its two halves: Discard puts it back. Undo and Redo
            # do not, they would give back a duo the session no longer edits (``modules_changed`` parted it).
            start = snapshot is self._baseline
            snapshot["modules"] = [self._carried(module, before[module["id"]], after[module["id"]], *live[module["id"]],
                                                 keep_link=start and model_section_key(module["id"]) in self._halves)
                                   if module["id"] in live else module for module in snapshot["modules"]]
            for names in snapshot["layout"]["rows"].values():
                names[:] = [name for name in names if name not in gone]
        self._last_modules = [self._carried(before[key], before[key], after[key], *live[key]) if key in live
                              else before[key] for key in before]
        return True

    def _touches(self, before, now):
        """Whether a row of a panel, shown in one the session edits, was changed or removed from ``before`` to ``now``."""
        new = {row["id"]: row for row in now.get("rows", ())}
        return any(row != new.get(row["id"]) and self.is_editing(self._shown_in(row["id"], now["id"]))
                   for row in before.get("rows", ()))

    @staticmethod
    def _carried(module, before, now, row_live, module_live, keep_link=False):
        """``module`` as a snapshot holds it, with the live part of what changed from ``before`` to ``now``.
        ``keep_link``: its link stays as ``module`` holds it (a half of a duo, at the start of the session of the duo)."""
        out = copy.deepcopy(module)
        for key in (set(before) | set(now)) - {"rows"}:
            if key == "duo" and keep_link:
                continue
            # What the panel filtered (its stamps) is no layout: no session puts it back. Nor does one part two panels
            # that open together: the link is written on one of them, which may not be the one edited.
            if (module_live or key in ("applied", "applied_settings", "duo")) and before.get(key) != now.get(key):
                if key in now:
                    out[key] = copy.deepcopy(now[key])
                else:
                    out.pop(key, None)
        if before.get("applied") != now.get("applied"):
            # What its charts applied is a stamp too: a panel filters while it lends one of them to a panel edited
            out = module_model.with_applied_picks(out, now.get("rows", ()))
        old = {row["id"]: row for row in before.get("rows", ())}
        new = {row["id"]: row for row in now.get("rows", ())}
        rows = []
        for row in out.get("rows", ()):
            row_id = row["id"]
            if row_id in old and row_id not in new and module_live and row_live(row_id):
                continue  # removed with neither its panel nor the one showing it edited
            rows.append(copy.deepcopy(new[row_id]) if row_id in new and old.get(row_id) != new[row_id]
                        and row_live(row_id) else row)
        held = {row["id"] for row in rows}
        rows += [copy.deepcopy(row) for row in now.get("rows", ())
                 if row["id"] not in old and row["id"] not in held and module_live and row_live(row["id"])]
        shared = [row["id"] for row in now.get("rows", ()) if row["id"] in old]
        if module_live and shared != [row["id"] for row in before.get("rows", ()) if row["id"] in new]:
            # Rows put in another order in a live panel keep it; one the session removed keeps its slot.
            rank = {row_id: index for index, row_id in enumerate(shared)}
            slots = iter(sorted((row for row in rows if row["id"] in rank), key=lambda row: rank[row["id"]]))
            rows = [next(slots) if row["id"] in rank else row for row in rows]
        out["rows"] = rows
        return out

    def _without_gone_rows(self, snapshot):
        """The layout of ``snapshot`` without the place of what was removed since it was taken.

        A snapshot put back (Undo, Discard) names again a widget or a tab removed meanwhile, while the tabs of
        another panel are not put back: the next widget created takes the identifier, and would appear where the
        old one had been moved. Only what the snapshot knew and the project no longer has is dropped: a name
        this version does not know (a project saved by a newer one) keeps its place, as the format wants.
        """
        state = copy.deepcopy(snapshot["layout"])
        now = self._modules_data()
        gone_tabs = ({"module_" + module["id"] for module in snapshot["modules"]}
                     - {"module_" + module["id"] for module in now})
        gone_rows = ({row["id"] for module in snapshot["modules"] for row in module.get("rows", ())}
                     - {row["id"] for module in now for row in module.get("rows", ())})
        for host in gone_tabs:
            state["rows"].pop(host, None)
        for names in state["rows"].values():
            names[:] = [name for name in names if name not in gone_rows]
        return state

    def _project_clearing(self):
        self._found = []  # not as the panels alone are read again (``before_project_change``), which an Undo does
        self.before_project_change()
        if self._early_project_signal == "removeAll":
            # QGIS 3.22 has no aboutToBeCleared. removeAll precedes layer
            # removal, but also fires when layers are removed without closing
            # the project. Let cleared/readProject handle real project changes;
            # otherwise release this temporary guard once removal has finished.
            generation = self._generation
            QTimer.singleShot(0, lambda: self._after_remove_all(generation))

    def _after_remove_all(self, generation):
        if not self.closed and self._project_changing and self._generation == generation:
            self.project_reloaded()

    def before_project_change(self):
        if self.closed or self._project_changing:
            return
        self._project_changing = True
        self._park_edit_ui()
        self._section_drag_before = None
        if self._tool_dialog is not None:
            self._tool_dialog.close()
        self._generation += 1
        self._profile_due = False  # the project that comes says where its sections are
        self._stop_drag()
        self._drop_steps()  # a height still waiting belongs to the project that leaves
        self._order_timer.stop()
        self._to_order.clear()  # as the order of the rows of its panels
        self._in_file = None
        self._sync_timer.stop()
        self._busy_timer.stop()
        self._thaw()
        self._rules_due = False  # the project that comes sets the buttons itself
        self._exploring_drag.clear_handles()
        self._place(self.owners())
        self._lines.clear()
        self.editing = False
        self.editing_host, self._duo, self._halves = None, (), ()
        self._window, self._page_window, self._page = (), None, None
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            self._quietly(modules.close_widget_editors)
        self._quietly(self.session_changed.emit)
        self.toggle.setChecked(False)
        self._set_rails_editing()
        self.toolbar.hide()
        self.inspector.hide()
        panels = getattr(self.dock, "_fm_panels", None)
        self.restoring = True
        try:
            if panels is not None:
                # The custom panels go with their project. The sections of FilterMate stay where they are until the one
                # that comes says otherwise (``project_reloaded``), as they did before a project had a layout.
                for key in panels.detached():
                    if REGISTRY.get(key).custom:
                        panels.attach(key, remember=False)
        finally:
            self.restoring = False

    def project_reloaded(self, cleared=False):
        """The layout of the project that came. ``cleared``: QGIS emptied the last one, and maybe reads another one next
        (``cleared``, then ``readProject``): the sections of FilterMate wait for it where they are."""
        if self.closed:
            return
        self._project_changing = False
        self._collect()
        self._state, self._version = layout_store.read(self.project)
        own = self._version == 1  # a newer format is not read: the project shows what the profile keeps
        if not own:
            from ..layout.dock_chrome import kept_order
            # The rails still belong to the previous project when the new one has no tabs.
            # Start from the native order the profile keeps, followed by this project's modules.
            for zone in ("top", "bottom"):
                available = [key for key in REGISTRY.keys(stack=zone) if key in self.dock._fm_sections._pages]
                self._state["rails"][zone] = self._rail_order(kept_order(zone), available)
        self._last_modules = self._modules_data()
        self.history = panel_layout.History()
        self._baseline = None
        self._save_error = ""
        self._drop_save_message()  # Retry would write this project's layout into the one that came
        self._selected = None
        forget_window = getattr(getattr(self.dock, "_fm_panels", None), "forget_window", None)
        if callable(forget_window):
            forget_window()  # where the panels window of the project that left stood is not this one's
        if not own:
            self._state["panels"] = self._kept_panels(move=not cleared)
        self._apply(panels=own)
        self._end_session("project")
        if cleared and not own:
            self._profile_due = True
            self._profile_timer.start()

    def _follow_profile(self):
        """The project cleared is a new one: its sections go where the profile has them. Under its name already, one that
        is long to read is being read: ``readProject`` comes next, and the dock is only not left empty meanwhile."""
        if not self._profile_due or self.closed or self._project_changing:
            return
        if self.project.fileName():
            keep = getattr(getattr(self.dock, "_fm_panels", None), "keep_one_in_dock", None)
            if callable(keep):
                keep()
            return
        self._profile_due = False
        self._state["panels"] = self._kept_panels()
        self._set_rails_editing()

    def sync(self):
        """The rows placed again. False when this is not the moment: they are not."""
        if self.closed or self.restoring or self._project_changing:
            return False
        if self.editing and self.editing_host in self._hidden_hosts():
            self.finish(say=True)  # its section was turned off: nothing of it can be seen or edited (M2)
        self._collect()
        self._apply()
        return True

    def native_order(self, stack):
        """The sections of FilterMate of a rail in the order of the layout: before the drag of a chip that
        ``sections_changed`` is about to take note of."""
        known = [key for key in REGISTRY.keys(stack=stack, custom=False) if key in self.dock._fm_sections._pages]
        return self._rail_order(self._state["rails"][stack], known)

    @staticmethod
    def _rail_order(saved, available):
        """The chips of a rail: ``saved`` first, and what it does not name where it usually is.

        AGENT joins its rail after the dock is built, hence after the order was read: sent to the end
        with the tabs of a project, it lost its first place at the first change of project or of layout.
        A section of the plugin goes before those that usually follow it; a tab of a project goes last.
        """
        usual = list(available)
        order = [key for key in dict.fromkeys(saved) if key in usual]
        for index, key in enumerate(usual):
            section = REGISTRY.get(key)
            if key in order or section is None or section.custom:
                continue
            following = [name for name in usual[index + 1:] if name in order]
            order.insert(order.index(following[0]) if following else len(order), key)
        return panel_layout.ordered(order, usual)

    @staticmethod
    def _empty(layout):
        while layout.count():
            layout.takeAt(0)

    def _place(self, placements):
        """Reparent only the button and row holder; every named input remains the same object."""
        for host in self.hosts.values():
            self._empty(host.keys)
            self._empty(host.values)
        self._lent_at = self._lent()
        for name in self._lent_at:
            if name in self.rows:
                self.rows[name].holder.hide()
                if name != "filtering.source":  # its button went with the chooser
                    self.rows[name].button.hide()
        for key, names in placements.items():
            host = self.hosts.get(key)
            if host is None:
                continue
            pairs = []
            for row_id in names:
                row = self.rows.get(row_id)
                if row is None:
                    continue
                host.keys.addSpacing(0)
                host.keys.addWidget(row.button, 0, Qt.AlignmentFlag.AlignHCenter)
                host.values.addWidget(row.holder)
                # A widget that only shows figures has no key (module_tab.shows_only): its place stays empty.
                row.button.setVisible(not row.button.property("fm_keyless"))
                row.holder.show()
                pairs.append((row.button, self._aligned_on(row)))
            for widget in host.extras:
                host.values.addWidget(widget)
            if host.aligner is not None:
                host.aligner._pairs = pairs
                host.aligner._top_spacer()
                host.aligner.reset()
            host.page.updateGeometry()

    def _apply(self, panels=False):
        if self.closed:
            return
        with self._steady_panels():
            self._apply_state(panels)
            if self._lent() != self._lent_at:
                self._apply_state(False)  # a card took or gave back rows meanwhile: they are placed as they are lent now
        board = getattr(self._page_window, "board", None)
        if self._window and board is not None and getattr(board, "gesture", None) is None:  # never under a held tile
            self._quietly(board.decide)  # each widget under the panel it is placed in now (Move to, Undo)

    def _apply_state(self, panels):
        self.restoring = True
        try:
            self._place(self.positions())
            sections = self.dock._fm_sections
            for zone, rail in (("top", sections.top_rail), ("bottom", sections.bottom_rail)):
                known = [key for key in REGISTRY.keys(stack=zone) if key in sections._pages]
                rail.set_sections(self._rail_order(self._state["rails"][zone], known))
            if panels:
                self._restore_panels()
            sections.refresh_rails()
            from ..layout.mockup_layout import lay_out_rows
            lay_out_rows(self.dock)
            # ModuleTab.apply_row_layout refreshes its own rows; the aligner must follow its visual guests too.
            for key, names in self.positions().items():
                host = self.hosts[key]
                if host.aligner is not None:
                    host.aligner._pairs = [(self.rows[name].button, self._aligned_on(self.rows[name]))
                                           for name in names if name in self.rows]
                    host.aligner.reset()
                configure = getattr(host.page, "_configure", None)
                apply_rows = getattr(host.page, "apply_row_layout", None)
                if callable(apply_rows):
                    apply_rows(force=True)  # _place removed the stretches, even if the height mode stayed the same.
                if callable(configure):
                    configure()
            self._freeze() if self.editing else self._thaw()
            self._refresh_handles()
            self._set_rails_editing()
            self._update_inspector()
            self._update_context_bars()
            self._place_edit_ui()
            apply_tools = getattr(self.dock, "apply_exploring_tools", None)
            if callable(apply_tools):
                apply_tools()
            self.apply_exploring_groups()
            spreader = getattr(self.dock, "_fm_rail_packer", None)
            if spreader is not None:
                spreader.reset()
        finally:
            self.restoring = False

        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            modules._inline.refresh()

    def _restore_panels(self):
        panels = getattr(self.dock, "_fm_panels", None)
        if panels is None:
            return
        window = self._state.get("window")
        show_only = getattr(panels, "show_only", None)
        if callable(show_only):
            show_only(self._state["panels"], (window or {}).get("members", ()))
        restore_window = getattr(panels, "restore_window", None)
        if callable(restore_window):
            restore_window(window)

    def _kept_panels(self, move=True):
        """The sections apart in a project without a layout of its own (every new one, those of 5.1.4): those the
        profile keeps, as at the start. What this project is given for itself later (a tool of the rail, a row moved)
        is written with them. ``move``: they go there now, else they stay as they are."""
        panels = getattr(self.dock, "_fm_panels", None)
        restore = getattr(panels, "restore_kept", None)
        if not callable(restore):
            return []
        if move:
            self.restoring = True
            try:
                restore()
            finally:
                self.restoring = False
        return self._panels_apart(panels.kept_apart())

    def own_panels(self):
        """The sections apart of a project that has a layout of its own; None for one that shows those of the profile."""
        return self._state["panels"] if self._version == 1 else None

    def restore_panels(self):
        """The start, or AGENT installed: the sections apart of the project, those of the profile when it has no
        layout of its own."""
        if self.closed:
            return
        self.restoring = True
        try:
            if self._version == 1:
                self._restore_panels()
            else:
                panels = self.dock._fm_panels
                panels.restore()
                if not self.editing:  # a session took note of the layout when it began
                    self._state["panels"] = self._panels_apart(panels.kept_apart())
                    self._state = self.capture()
            self._set_rails_editing()
        finally:
            self.restoring = False

    def _busy(self):
        modules = getattr(self.dock, "_fm_modules", None)
        return (getattr(modules, "_feedback", None) is not None
                or getattr(self.dock, "_filtering_in_progress", False) is True
                or getattr(self.dock, "_plugin_busy", False) is True)

    def pencil_clicked(self, *_args):
        """The pencil of the title bar opens the session of the panel in use; during one it shows the way out.

        It ended the session in silence, as Done, while Done and Discard were on the bar (audit of 2026-12-07).
        Ctrl+Shift+E keeps the toggle (``toggle_editing``) for the keyboard.
        """
        if self.editing and not (self._window and self.panel_to_edit() not in self._window):
            self.toggle.setChecked(not self._window)  # the pencil of the dock edits no panel of the window
            self.show_exit()
        else:  # during the session of the page of the panels window, a panel of the dock: its own session
            self.begin_panel(self.panel_to_edit())
            self.toggle.setChecked(self.editing and not self._window)

    def show_exit(self):
        """Bring the edited panel into view, flash the bar of the session and put the keyboard on Done.

        Another section opened in the same stack hid the page, and the bar with it. The session of the page of the
        panels window has its Done in the banner of the window: the window comes in front, the keyboard on it.
        """
        if self._window:
            window = self._page_window
            self._quietly(window.bring_forward)
            self._quietly(lambda: window.edit_button.setFocus(Qt.FocusReason.OtherFocusReason))
            return
        for key in self._session_keys():
            self._quietly(lambda key=key: self.dock._fm_sections.open_section(key))
        self._quietly(lambda: self.finish_button.setFocus(Qt.FocusReason.OtherFocusReason))
        if self.toolbar.property("fm_flash") is True:
            return
        previous = self.toolbar.styleSheet()
        colour = self.toolbar.palette().color(QPalette.ColorRole.Highlight).name()
        self.toolbar.setProperty("fm_flash", True)
        self.toolbar.setStyleSheet(previous + " QWidget#widget_layout_edit_bar { border: 2px solid %s;"
                                              " border-radius: 4px; }" % colour)

        def back():
            try:
                self.toolbar.setStyleSheet(previous)
                self.toolbar.setProperty("fm_flash", False)
            except RuntimeError:  # the dock went meanwhile
                pass
        QTimer.singleShot(600, back)

    def toggle_editing(self):
        """The pencil and its shortcut: the panel in use, where the whole dock held back every action.

        Every panel is one step further, on the bar of the session (``widen``).
        """
        self.finish() if self.editing else self.begin_panel(self.panel_to_edit())
        self.toggle.setChecked(self.editing)

    def begin(self):
        if self.closed or self._project_changing:
            return False
        if self.editing:
            return True
        if not self._may_edit():
            return False
        self._follow_profile()  # a project cleared just now
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            modules._flush_tabs()
        self._state = self.capture()
        self._follows = None if self._version else panel_layout.clean(self._state)
        self._last_modules = self._modules_data()
        self._profile = None  # the tools ticked in the session before are not of this one
        self._profile = self._profile_now()
        self._baseline = self._snapshot()
        self._moved, self._lines_at_start = set(), self._home_lines()
        self._start = self._entries()
        self._clean_at_start = self._project_clean()
        self._session_writable = layout_store.writable(self.project)
        self._marked_elsewhere = False
        self._watch_dirty(True)
        self._edited_hosts = set(self._window) or set(self._duo) or (
            {self.editing_host} if self.editing_host is not None else set())
        self._selected = None  # the row of the last session, maybe of another panel, is not this one's (M9)
        self.toggle.setToolTip(edit_tip())
        self.history.begin(self._baseline)
        self.session += 1
        self._set_editing(True)
        return True

    def _project_clean(self):
        is_dirty = getattr(self.project, "isDirty", None)
        return callable(is_dirty) and is_dirty() is False

    def _watch_dirty(self, on):
        """Follow what marks the project modified during a session (QgsProject.dirtySet, QGIS 3.20)."""
        signal = getattr(self.project, "dirtySet", None)
        if signal is None or on == self._dirty_watched:
            return
        try:
            signal.connect(self._dirty_set) if on else signal.disconnect(self._dirty_set)
            self._dirty_watched = on
        except (TypeError, RuntimeError):
            self._dirty_watched = False

    def _dirty_set(self, *_args):
        if not layout_store.writing():
            self._marked_elsewhere = True

    def _entries(self):
        """The text of the project entries of the panels and their layout, as the project holds them now."""
        from ...adapters.modules import store
        texts = []
        for scope, key in ((layout_store.SCOPE, layout_store.KEY), (store.SCOPE, store.KEY)):
            try:
                texts.append(self.project.readEntry(scope, key, "")[0])
            except Exception:  # noqa: BLE001 - unreadable: never said saved
                return None
        return texts

    def _back_as_saved(self):
        """Whether Discard left the project as its file has it (M7: QGIS asked to save a project the same as its
        file): saved at the start and not since, nothing else marked it modified, the layout written, and the
        entries of the panels and their layout the same text as at the start."""
        if not self._clean_at_start or self._marked_elsewhere or self._save_error or self._start is None:
            return False
        return self._entries() == self._start

    def forget_later(self, module_ids):
        """Keep the history of panels deleted in a session until it ends: Discard or Undo may bring them back
        (M10). False outside a session: their history goes at once."""
        if not self.editing or self.closed:
            return False
        self._to_forget.update(module_ids)
        return True

    def panels_came(self, module_ids):
        """Panels appeared: brought back by Undo or Discard, they keep their history; made anew under the id of
        one deleted in the session, they must not inherit it, which goes now (review of 2026-12-08)."""
        came = set(module_ids) & self._to_forget
        if not came:
            return
        self._to_forget -= came
        if not self.restoring:
            from ...adapters.modules.runner import forget
            for module_id in sorted(came):
                forget(module_id)

    def _forget_deleted(self, reason):
        """Forget the history of the panels deleted in the session that did not come back."""
        deleted, self._to_forget = self._to_forget, set()
        present = set() if reason == "project" else {module["id"] for module in self._modules_data()}
        from ...adapters.modules.runner import forget
        for module_id in sorted(deleted - present):
            forget(module_id)
        room = getattr(getattr(self.dock, "_fm_sections", None), "room", None)
        if room is not None and reason != "project" and deleted - present:
            room.forget(model_section_key(module_id) for module_id in deleted - present)

    def may_edit(self):
        """Whether the layout can change now; says why not where it can be read (for what opens no session)."""
        return self._may_edit()

    def can_edit(self):
        """Whether the layout can change now, said nowhere: asked at each move of what is dragged on the map of the
        relations (``may_edit`` says why not)."""
        return not self._busy() and layout_store.writable(self.project)

    def _may_edit(self):
        """Whether the layout can change now; says why not where it can be read.

        The tooltip of the title button alone was missed, and a session may be asked from elsewhere (the menu
        of a section, the rail of EXPLORING, a shortcut).
        """
        if self.can_edit():
            return True
        words = _busy_words()
        self.toggle.setChecked(self.editing and not self._window)  # the session of the page edits no panel of it
        from ...infrastructure.feedback import show_warning
        show_warning(words)
        return False

    def panel_to_edit(self):
        """The panel a shortcut edits: the one the keyboard is in when it has rows, else the one open."""
        key = self.active_panel()
        return key if key in self.hosts or key == "exploring" else self._open_panel()

    def active_panel(self):
        focus = QApplication.focusWidget()
        if focus is not None:
            # The bar is pinned over the page, not in it: Ctrl+Z from Undo of the bar undid a filter.
            if self.editing and self.editing_host is not None and (
                    focus is self.toolbar or self.toolbar.isAncestorOf(focus)):
                return self.editing_host
            for key, page in self.dock._fm_sections._pages.items():
                if focus is page or page.isAncestorOf(focus):
                    return key
        return self._open_panel()

    def _open_panel(self):
        modules = getattr(self.dock, "_fm_modules", None)
        active = modules.active_id() if modules is not None else None
        if active:
            return "module_" + active
        sections = self.dock._fm_sections
        current = getattr(sections, "bottom_key", None)
        key = current() if callable(current) else None
        return key if key in self.hosts else "exploring"

    def offers_panel_menu(self, key):
        """Whether the bar of a session can hold the commands of the panel ``key``.

        Not where its session cannot be had (a layout this version cannot write, a panel with no page here),
        nor during a session of every panel, whose bar has no menu of a panel, nor during that of the page of the
        panels window, which has no bar: the menu of the chip keeps the commands then, or the panel could not be
        renamed or deleted at all.
        """
        return (not self.closed and key in self.hosts and layout_store.writable(self.project)
                and not (self.editing and (self.editing_host is None or self._window)))

    def is_editing(self, host):
        return self.editing and (self.editing_host is None or self.editing_host == host or host in self._duo
                                 or host in self._window)

    def gives_back(self, module_id):
        """Whether Discard would put back something of the panel ``module_id``: the panel itself, edited now or earlier
        in the session, which followed a row moved to another panel (``_follow_editing``); a row it lends, or lent when
        the session began, to a panel of the session, even removed since."""
        if not self.editing:
            return False
        if self.editing_host is None or model_section_key(module_id) in self._edited_hosts:
            return True
        return any(name.split(".", 1)[0] == module_id
                   for name in self._lent_rows(self._baseline["layout"], self._state))

    def edits_rows(self, host):
        """Whether the rows of ``host`` show what edits them (their tools, their settings, a plain row each): in its
        session, but not in that of the page of the panels window, whose tiles keep showing the widgets."""
        return self.is_editing(host) and not self._window

    def edits_window(self):
        """Whether the session open is that of the page of the panels window (« Edit the page »)."""
        return self.editing and bool(self._window)

    def page_window(self):
        """The panels window whose page is edited (« Edit the page »): its drawer shows the settings of a widget
        (ui/controllers/module_editors.py). None in any other session, and without one."""
        return self._page_window if self.edits_window() else None

    def _window_members(self):
        try:
            return tuple(self._page_window.members) if self._page_window is not None else ()
        except RuntimeError:  # the window went with the main window of QGIS
            return ()

    def edited_duo(self):
        """The two panels of the session of a duo, the upper one first; () for any other session, and without one."""
        return self._duo if self.editing else ()

    def _links_follow(self):
        """A session began or ended: the chain of the splitter says again what a click on it does."""
        view = getattr(getattr(self.dock, "_fm_sections", None), "view", None)
        if view is not None:
            view.editing_changed()

    def duo_of(self, host):
        """The two panels of the duo ``host`` is in, the upper one first: what its pencil edits together. () for a
        panel alone, for one that opens with FILTERING, for a section of FilterMate, and when the other one has no
        page here."""
        if not isinstance(host, str) or not host.startswith("module_"):
            return ()
        for upper, lower in module_model.duos(self._modules_data()).items():
            pair = (model_section_key(upper), model_section_key(lower))
            if host in pair and all(key in self.hosts for key in pair):
                return pair
        return ()

    def _primary(self, duo):
        """The half of ``duo`` that holds the bar of its session: the one in the panels window when the other one is not
        (the window then shows its panels in columns, ui/layout/panels_board.py); else the one in a panel of QGIS of
        its own when the other one is in the dock; else the upper one."""
        panels = getattr(self.dock, "_fm_panels", None)
        in_window = getattr(panels, "in_window", None)
        windowed = [key for key in duo if callable(in_window) and in_window(key)]
        if len(windowed) == 1:  # the other one in the dock or in a panel of QGIS: the window shows columns for it
            return windowed[0]
        detached = getattr(self.dock._fm_sections, "detached", ())
        apart = [key for key in duo if key in detached]
        return apart[0] if len(apart) == 1 else duo[0]

    def _session_keys(self):
        """The panels of the session, the one with the bar last: each is opened, the last one in front."""
        if self._duo:
            return [key for key in self._duo if key != self.editing_host] + [self.editing_host]
        return [self.editing_host] if self.editing_host is not None else []

    def section_opened(self):
        """Another panel came into view during a session: freeze the actions of the one open now.

        The actions held back are those of the panel open at the last freeze: in the session of m1, FILTERING
        opened kept its Filter greyed, and m1 opened again under a session of FILTERING got it back (M5).
        """
        if self.editing and not self.closed and not self.restoring and not self._updating_modules:
            self._freeze()

    def blocks_action(self, command):
        from ..layout.action_context import active_module_id
        active = active_module_id(self.dock)
        host = "exporting" if command == "export" else "module_" + active if active else "filtering"
        return self.is_editing(host)

    def begin_panel(self, host):
        """The session of ``host``; of its duo with it when it is in one (asked on 18/12/2026): one session for the
        panel above and the one below, the bar on one of them, Done, Discard, Undo and Redo for both."""
        if host not in self.hosts and host != "exploring":
            return False
        shown = getattr(getattr(self.dock, "_fm_panels", None), "show_dashboard", None)
        duo = self.duo_of(host)
        if self.editing and (self.editing_host == host or (duo and duo == self._duo)):
            if callable(shown):
                for key in duo or (host,):
                    shown(key)
            return True
        if not self._may_edit():  # before the session that is open is closed and the section opened
            return False
        if self.editing and not self.finish(say=True):
            return False
        duo = self.duo_of(host)  # the session that ended may have changed the panels
        primary = self._primary(duo) if duo else host
        sections = self.dock._fm_sections
        if getattr(sections, "agent_has_the_dock", lambda: False)():
            sections.give_back_dock()  # the session is not editing yet: a panel opened under AGENT would wait unseen
        for key in [key for key in duo if key != primary] + [primary]:
            sections.open_section(key)  # both halves: they open together only outside a session
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            modules.section_opened(primary)
        self.editing_host, self._duo = primary, duo
        if not self.begin():
            self.editing_host, self._duo, self._halves = None, (), ()
            return False
        self._halves = duo
        if callable(shown):
            for key in duo or (host,):
                shown(key)  # in the panels window, its rows in view: not under the map of the relations
        self._update_inspector()
        self._place_edit_ui()
        return True

    def begin_window(self, window):
        """« Edit the page » of the panels ``window`` (decided on 22/12/2026): one session of every panel it holds, and
        of its page. The page stays as it is, its tiles moved and sized; Undo, Redo, Discard and Done are in the
        banner of the window (ui/layout/panels_board.py), each step of the page a step of the session, with those of
        the widgets (Change to, Move to, Remove). The session open is ended first, as by Done. A panel whose other
        half is in the dock is edited alone: the other half stays as it is. False when it cannot open."""
        if self.closed or self._project_changing:
            return False
        if self.edits_window() and self._page_window is window:
            return True
        if not self._may_edit():  # before the session that is open is closed
            return False
        if self.editing and not self.finish(say=True):
            return False
        try:
            members = tuple(key for key in window.members if key in self.hosts)
        except RuntimeError:  # the window went
            return False
        if not members:
            return False
        self.editing_host, self._window, self._page_window = WINDOW_SESSION, members, window
        self._page = self._page_now()
        if not self.begin():
            self.editing_host, self._window, self._page_window, self._page = None, (), None, None
            return False
        return True

    def step_page(self, change):
        """``change`` made to the page of the panels window whose session is open: one step of the session (the tiles,
        the zones, the map), put back by Undo and by Discard; done as it is without that session."""
        if not self.edits_window():
            change()
            return
        before = self._snapshot_now()
        change()
        self.history.record(before, self._snapshot_now())
        self._buttons()

    def widen(self):
        """Open the session of one panel to every panel; False when it stays as it is.

        The same session: what it changed, its history and what Discard puts back are kept. The tabs of the
        other panels were live until now, so every snapshot takes them as they are today: the whole dock
        puts back every tab, and would undo what these did meanwhile. Not the session of the page of the panels
        window, whose page stays as it is.
        """
        if not self.editing or self.editing_host is None or self._window or self.closed or self._project_changing:
            return False
        if not self._may_edit():
            return False
        self._stop_drag()
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            modules._flush_tabs()
        current = self._modules_data()
        kept = {host[7:] for host in self._edited_hosts if host.startswith("module_")}
        tabs_now = {module["id"] for module in current}
        rows_now = {row["id"] for module in current for row in module.get("rows", ())}
        for snapshot in [self._baseline] + self.history.undo_stack + self.history.redo_stack:
            if snapshot is not None:
                saved = {module["id"]: module for module in snapshot["modules"]}
                lent = self._lent_rows(snapshot["layout"], self._state)
                taken = [copy.deepcopy(saved[module["id"]]) if module["id"] in kept and module["id"] in saved
                         else self._lent_back(module, saved.get(module["id"]), lent) for module in current]
                held = rows_now | {row["id"] for module in taken for row in module.get("rows", ())}
                # A snapshot is how _without_gone_rows knows what was removed since: once it takes the tabs of
                # today, the place of what the live panels removed meanwhile has to go with them, or it comes
                # back with Undo or Discard for the next widget that takes the identifier. A tab of the
                # session keeps its own: Discard brings its rows back, and their place with them.
                replaced = [module for module in snapshot["modules"]
                            if module["id"] not in kept or module["id"] not in tabs_now]
                gone = {row["id"] for module in replaced for row in module.get("rows", ())} - held
                rows = snapshot["layout"]["rows"]
                for module in replaced:
                    if module["id"] not in tabs_now:
                        rows.pop("module_" + module["id"], None)
                for names in rows.values():
                    names[:] = [name for name in names if name not in gone]
                snapshot["modules"] = taken
        self._last_modules = current
        # A step that only held what another panel did puts nothing back now: Undo would do nothing, once
        # per value changed elsewhere.
        for stack in (self.history.undo_stack, self.history.redo_stack):
            steps, beside = [], self._snapshot()
            for snapshot in reversed(stack):
                if snapshot != beside:
                    steps.append(snapshot)
                    beside = snapshot
            stack[:] = reversed(steps)
        self.editing_host, self._duo, self._halves = None, (), ()
        self._set_editing(True)
        return True

    def panel_menu(self, parent=None):
        """The commands of the panel of the session, for its bar; None when the session is of every panel, or of the
        page of the panels window. The session of a duo has those of each of its two panels, under its name."""
        key = self.editing_host
        if not self.editing or key is None or self._window:
            return None
        menu = QMenu(parent if parent is not None else self.toolbar)
        if self._duo:
            for half, place in zip(self._duo, ("top", "bottom")):
                section = REGISTRY.get(half)
                commands = menu.addMenu(section.title.replace("&", "&&") if section is not None else half)
                commands.setObjectName("menu_layout_panel_" + half)
                self._panel_commands(commands, half, root=menu, suffix="_" + place)
            menu.addSeparator()
        else:
            self._panel_commands(menu, key)
        every = menu.addAction(tr("Edit every panel"))
        every.setObjectName("action_layout_every_panel")
        every.triggered.connect(lambda _checked=False: self.widen())
        return menu

    def _panel_commands(self, menu, key, root=None, suffix=""):
        """The commands of the custom panel ``key`` in ``menu``; none for a section of FilterMate. ``root``: the menu
        ``menu`` is a submenu of, closed with it; ``suffix``: what tells the menus of the two halves of a duo apart."""
        root = root or menu
        section = REGISTRY.get(key)
        modules = getattr(self.dock, "_fm_modules", None)
        tab = modules.tab(key[len("module_"):]) if modules is not None and key.startswith("module_") else None
        if section is not None and section.custom and tab is not None:
            from .modules_controller import menu_label
            module_id = tab.module_id()

            def entry(owner, name, label, run):
                action = owner.addAction(label)
                action.setObjectName("action_layout_panel_" + name)
                action.triggered.connect(lambda _checked=False: run())
                return action

            def add_widget():
                page = modules.tab(module_id)  # looked up when asked: the menu may outlive the tab
                if page is not None:
                    modules.widget_command(modules._generation, page, "add", "")

            from ...core.modules import model
            entry(menu, "add_widget", QCoreApplication.translate("Modules", "Add widget"), add_widget)
            menu.addSeparator()
            for command in ("rename", "duplicate"):
                action = entry(menu, command, menu_label(command, section.stack),
                               lambda cmd=command: modules.menu_command(module_id, cmd))
                if command == "duplicate":
                    action.setEnabled(len(modules.modules()) < model.MAX_MODULES)
            # « Role ▸ » where « Move to the top / bottom » stood (lot 3 of the proposal of 21/12/2026)
            roles = modules.fill_roles(menu, module_id)
            if roles is not None:
                roles.setObjectName("menu_layout_panel_roles" + suffix)
            placed = modules.fill_placement(menu, module_id)  # where it opens, after its role
            if placed is not None:
                placed.setObjectName("menu_layout_panel_placement" + suffix)
            if modules.split_proposal(module_id) is not None:  # a panel of many widgets
                entry(menu, "split", menu_label("split", section.stack),
                      lambda: modules.menu_command(module_id, "split"))
            mates = menu.addMenu(QCoreApplication.translate("Modules", "Duo with"))
            mates.setObjectName("menu_layout_panel_mates" + suffix)
            modules.fill_mates(mates, module_id)
            presentation = menu.addMenu(QCoreApplication.translate("SetupWizard", "Layout"))
            shown = next((model.layout_of(module) for module in modules.modules()
                          if module["id"] == module_id), model.DEFAULT_LAYOUT)
            for value, word, reference in (("groups", "Groups", "EXPLORING"), ("rows", "Rows", "FILTERING")):
                action = entry(presentation, "layout_" + value,
                               QCoreApplication.translate("SetupWizard", word) + " · " + reference,
                               lambda mode=value: modules.menu_command(module_id, "layout_" + mode))
                action.setCheckable(True)
                action.setChecked(value == shown)
            # « Apply automatically » of one panel is « Filter directly » of the dock now (18/12/2026): in the menu of
            # each panel, out of a session
            # The map goes to the choice each time it changes, and to what a pass kept (the button of the margin too).
            zoom = entry(menu, "zoom", QCoreApplication.translate("DockChrome", "Follow the choice"),
                         lambda: modules.menu_command(module_id, "zoom_on" if zoom.isChecked() else "zoom_off"))
            zoom.setCheckable(True)
            zoom.setChecked(any(module["id"] == module_id and module.get("zoom") for module in modules.modules()))
            pictures = modules.fill_icon(menu, module_id, root=root)  # the grid, shared with the menu of a panel
            if pictures is not None:
                pictures.setObjectName("menu_layout_panel_icon" + suffix)
            menu.addSeparator()
            entry(menu, "delete", menu_label("delete", section.stack),
                  lambda: modules.menu_command(module_id, "delete"))
            menu.addSeparator()

    def show_panel_menu(self, *_args):
        """The menu of the panel under its button of the bar; never modal, as the menu of a chip."""
        try:
            menu = self.panel_menu()
            if menu is None:
                return None
            menu.aboutToHide.connect(menu.deleteLater)
            from ..widgets.bubble_menu import bubble
            bubble(menu, self.panel_button)
            menu.popup(self.panel_button.mapToGlobal(QPoint(0, self.panel_button.height())))
            return menu
        except RuntimeError:
            return None

    def _rows_to_select(self):
        """Whether the panel of the session has a row to select: the words about rows are for them."""
        positions = self.positions()
        return self.editing_host is None or any(positions.get(key) for key in self._duo or (self.editing_host,))

    def _park_edit_ui(self):
        self._release_room()
        self._follow_timer.stop()
        self._pinned = self._pinned_page = self._session_page = None
        for widget in [self.toolbar, self.inspector, self._bar_room] + list(self._half_tags.values()):
            try:
                widget.hide()
                widget.setParent(self.dock.dockWidgetContents)
            except RuntimeError:  # deleted with a panel that went: nothing here may keep the session from ending
                logger.warning("A widget of the layout session was deleted with its panel")

    def _unpin_bar(self):
        """Take the bar out of the viewport it is pinned to, before that viewport goes with its panel.

        The page of the session is taken out of its scroll area when its section is attached, detached,
        merged or moved; the panel it leaves is then deleted, and the bar pinned to its viewport with it.
        """
        self._pinned = self._pinned_page = None
        try:
            self.toolbar.hide()
            self.toolbar.setParent(self.dock.dockWidgetContents)
        except RuntimeError:
            pass
        self._follow_timer.start()

    def _follow_page(self):
        if self.editing and not (self.closed or self.restoring or self._project_changing or self._updating_modules):
            self._place_edit_ui()

    def _say_mode(self, width=0):
        """What is edited, at the left of the bar. In a bar ``width`` wide where the name of the panel would not leave
        it one line of buttons high, it goes to the tooltip: it was cut, or the bar took 80 px of a small dock."""
        sections = [REGISTRY.get(key) for key in self._duo or (self.editing_host,)]
        short = tr("EDIT LAYOUT")
        named = " + ".join(section.title for section in sections if section is not None)
        whole = self._save_error or (short + " · " + named if named else short)
        if self.mode_label.text() != whole:
            self.mode_label.setText(whole)
        row = self.toolbar.layout()
        if width and not self._save_error and (row.heightForWidth(width) > BAR_MOST or self._mode_cut(whole, width)):
            self.mode_label.setText(short)
            # In French « MODIFIER LA DISPOSITION » took three lines and touched « ⋯ » at 394 px (audit of
            # 23/12/2026, B7): where its longest word has no room, or the bar is still too high, a pencil says it
            if self._mode_cut(short, width) or row.heightForWidth(width) > BAR_MOST:
                self.mode_label.setText(MODE_MARK)
        self.mode_label.setToolTip(whole)
        self.mode_label.setAccessibleName(whole)

    def _mode_cut(self, words, width):
        """The bar ``width`` wide leaves the name of the session less room than its longest word: a label that wraps
        cannot break a word, it would run under the buttons beside it."""
        row = self.toolbar.layout()
        margins = row.contentsMargins()
        taken = margins.left() + margins.right()
        for index in range(row.count()):
            widget = row.itemAt(index).widget()
            if widget is None or widget is self.mode_label or widget.isHidden():
                continue
            taken += widget.sizeHint().width() + row.spacing()
        metrics = self.mode_label.fontMetrics()
        return max((metrics.horizontalAdvance(word) for word in words.split()), default=0) > width - taken

    def _pin_bar(self):
        """Keep the bar of the session at the top of the page that scrolls, whatever is scrolled.

        Laid out in the page, it left the view with the first row moved down a long panel, and Done and
        Discard with it. The viewport moves only the page: another child of it stays where it is put.
        """
        viewport = self._pinned
        if viewport is None or not self.editing:
            return
        try:
            width = viewport.width()
            self._say_mode(width)
            height = max(self.toolbar.minimumSizeHint().height(), self.toolbar.heightForWidth(width))
            self._bar_room.setFixedHeight(height)
            self.toolbar.setGeometry(0, 0, width, height)
            self.toolbar.raise_()
        except RuntimeError:
            self._pinned = None

    def _make_room(self, page):
        """Let the page of the session grow to hold the bar of the session.

        A page with a height of its own (EXPLORING: 80 px when compact) hides what it needs from the
        splitter above it: the bar was squeezed to 12 px, Done and Discard out of reach.
        """
        if self._roomed is not None and self._roomed[0] is not page:
            self._release_room()
        try:
            layout = page.layout()
            layout.activate()
            floor = self._roomed[1] if self._roomed is not None else page.minimumHeight()
            need = layout.minimumSize().height()
            if not 0 < floor < need:
                return
            if self._roomed is None:
                splitter = page.parentWidget()
                # The splitter of the dock or of a panel of QGIS; not those of the panels window (its columns, its zones),
                # nor anything past the window the page is in.
                while splitter is not None and not (isinstance(splitter, QSplitter)
                                                    and not splitter.objectName().startswith("splitter_panels_window")):
                    splitter = None if splitter.isWindow() else splitter.parentWidget()
                self._roomed = (page, floor, splitter, splitter.sizes() if splitter is not None else None)
                self._room_moved = False
                if splitter is not None:
                    splitter.splitterMoved.connect(self._room_was_moved)
            page.setMinimumHeight(need)
        except RuntimeError:
            self._roomed = None

    def _release_room(self):
        roomed, self._roomed = self._roomed, None
        if roomed is None:
            return
        page, floor, splitter, sizes = roomed
        try:
            page.setMinimumHeight(floor)
            if splitter is not None:
                try:
                    splitter.splitterMoved.disconnect(self._room_was_moved)
                except TypeError:
                    pass
                # What the user set with the handle during the session stays as they set it.
                if not self._room_moved and len(sizes) == splitter.count():
                    splitter.setSizes(sizes)
        except RuntimeError:
            pass

    def _room_was_moved(self, *_args):
        self._room_moved = True

    def _place_edit_ui(self):
        if not self.editing:
            return
        if self._window:
            self._park_edit_ui()  # no bar in the dock: its commands are in the banner of the panels window
            return
        host = self.hosts.get(self.editing_host)
        page = host.page if host is not None else self.dock._fm_sections._pages.get(self.editing_host)
        if page is None:
            page = self.dock.dockWidgetContents
        layout = page.layout()
        if layout is None:
            layout = QVBoxLayout(page)
        elif not isinstance(layout, QVBoxLayout):
            body = QWidget(page)
            body.setLayout(layout)
            layout = QVBoxLayout(page)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(body)
        self._session_page = page
        if page not in self._watched:
            page.installEventFilter(self)  # moved out of the dock: the bar is placed again where it went
            self._watched.add(page)
        viewport = page.parentWidget()
        area = viewport.parentWidget() if viewport is not None else None
        exploring = self.dock._fm_sections._pages.get("exploring")
        if self.is_editing("exploring") and exploring is not None and exploring not in self._watched:
            exploring.installEventFilter(self)  # no host of rows: Escape from it, from its handles too
            self._watched.add(exploring)
        if isinstance(area, QScrollArea) and area.widget() is page:
            layout.insertWidget(0, self._bar_room)
            self._bar_room.show()
            self.toolbar.setParent(viewport)
            self._pinned, self._pinned_page = viewport, page
            if viewport not in self._watched:
                viewport.installEventFilter(self)
                self._watched.add(viewport)
        else:
            self._pinned = self._pinned_page = None
            self._bar_room.hide()
            layout.insertWidget(0, self.toolbar)
        layout.addWidget(self.inspector)
        self.toolbar.show()
        # EXPLORING has no row to select, nor has a panel still empty: the words about rows were shown to nobody.
        self.inspector.setVisible(self.editing_host != "exploring" and self._rows_to_select())
        self._tag_halves()
        self._pin_bar()
        self._make_room(page)

    def _tag_halves(self):
        """Above the rows of each half of the duo of the session, which half it is: under the bar on the one that
        holds it."""
        halves = dict(zip(("upper", "lower"), self._duo))
        for half, tag in self._half_tags.items():
            host = self.hosts.get(halves.get(half))
            layout = host.page.layout() if host is not None else None
            if layout is None:  # no duo edited (any more: every panel is, since « Edit every panel »)
                tag.hide()
                continue
            above = next((layout.indexOf(widget) for widget in (self._bar_room, self.toolbar)
                          if layout.indexOf(widget) >= 0), -1)
            layout.insertWidget(above + 1, tag)
            tag.show()

    def _end_if_hidden(self):
        # The session of the page of the panels window is seen there: the dock hidden leaves it open
        if self.editing and not self.closed and not self._window and not self.dock.isVisible():
            self.finish(say=True)

    def can_discard(self):
        """Whether Discard can put the start of the session back now (no operation, a project it can write).

        During a session the format of the project is the one read when it began: it was read every 500 ms (M8).
        """
        writable = self._session_writable if self.editing else layout_store.writable(self.project)
        return not self._busy() and writable

    def discard_refusal(self):
        """Why Discard cannot run now, or nothing."""
        return "" if self.can_discard() else _busy_words()

    def _refresh_discard(self):
        if self.closed or not self.editing:
            return
        able = self.can_discard()
        self.abandon_button.setEnabled(able)
        self.abandon_button.setToolTip("" if able else _busy_words())
        if self._window:
            self.steps_changed.emit()  # the Discard of the banner of the panels window

    def _end_session(self, reason):
        """End the session whatever happens, the dock thawed; never raises (audit of 2026-12-07).

        Every way out comes here (``reason``: done, discard, escape, dock, project, panel_removed). A widget of
        the session deleted with its panel, or any step that fails, is logged and skipped: a session that could
        not end left Filter, Export and Undo greyed for good.
        """
        self._drop_steps()  # Done made them already; the panel gone or another project: never on what comes
        self._quietly(self._order_back)  # Done right after a save finds what it has to order, and to ask
        if reason in ("done", "panel_removed"):  # the session keeps what it did
            self._quietly(lambda: self._to_order.update(self._reordered_panels()))
        self._moved = set()
        with self._steady_panels():
            self._run_end(reason)
        if reason == "panel_removed":  # told from within a save of the panels: once it is over
            self._order_timer.start()
        elif reason == "done":
            self._quietly(self._order_panels)

    def _home_lines(self):
        """``{panel: its own widgets shown in it, in their order}``: not those lent to another section, nor the rows of
        another panel or of FILTERING shown there."""
        return {host: [name for name in names if name in self.rows and self.rows[name].owner == host]
                for host, names in self.positions().items() if host.startswith("module_")}

    def _reordered_panels(self):
        """The ids of the panels where a widget moved by hand in the session stands otherwise than at its start."""
        if not self._moved:
            return set()
        return {host[len("module_"):] for host, line in self._home_lines().items()
                if self._moved.intersection(line) and line != self._lines_at_start.get(host)}

    def _order_panels(self):
        """The rows of the panels ``_to_order`` in the project, in the order their widgets are shown: the pass of a
        panel runs in the order shown, while what it is said to apply, and what the agent and an export read, follow
        the rows of the project. As the agent orders them (``modules_tools.as_read``): counted among the widgets the
        panel shows itself, one shown elsewhere keeps its place. Saved as any change of the panels: spatial filters
        that changed order leave the panel with something else to apply, and one that filters by itself is asked its
        pass."""
        modules = getattr(self.dock, "_fm_modules", None)
        if not self._to_order or modules is None or self.closed or self._project_changing:
            return
        if self.editing or getattr(modules, "_feedback", None) is not None:  # a save is refused while a pass runs
            self._order_timer.start()
            return
        self._order_back()  # a project saved meanwhile: what it has to order is what the session left
        wanted, self._to_order = self._to_order, set()
        before = modules.modules()
        after, changed = self._as_shown(before, wanted)
        if not changed:
            return
        try:
            modules.save(after)
        except ValueError as exc:  # a ModuleError: the project did not take them; they stay shown as the user put them
            from ...infrastructure.feedback import show_warning
            show_warning(str(exc))
            return
        modules.ask_moved(before, *changed)

    def _as_shown(self, modules, wanted):
        """``modules`` with the rows of the panels ``wanted`` in the order their widgets are shown, and the ids of those
        this changed."""
        lines, after, changed = self._home_lines(), [], []
        for module in modules:
            if module["id"] in wanted:
                rows = {row["id"]: row for row in module["rows"]}
                order = panel_layout.in_turn(list(rows), lines.get("module_" + module["id"], ()))
                if order != list(rows):
                    module = dict(module, rows=[rows[name] for name in order])
                    changed.append(module["id"])
            after.append(module)
        return after, changed

    def _order_in_file(self):
        """The project saved before Done: its file takes the rows in the order shown, as it takes the layout, and as Done
        would leave them. QGIS closed without Done is asked nothing (the project is saved): the file then showed the
        widgets in one order and said another one of the panel (29/12/2026). The session goes on as it was: the rows
        are put back once the file is written (``_project_written``), for Done to order them, or Discard to have
        nothing to."""
        from ...adapters.project_identity import loop_level
        from ...adapters.modules import store
        from ...core.modules.apply_plan import settings
        self._order_back()
        wanted = self._to_order | (self._reordered_panels() if self.editing else set())
        if not wanted or self.closed or self._project_changing or not store.writable(self.project):
            return
        held = store.read_modules(self.project)
        after, changed = self._as_shown(held, wanted)
        if not changed:
            return
        # What the panel applied, as a save of the panels says it: two spatial filters swapped are something to apply
        before = {module["id"]: settings(module) for module in held}
        after = [dict(module, applied_settings=before[module["id"]]) if module["id"] in changed
                 and "applied_settings" not in module and before[module["id"]] != settings(module) else module
                 for module in after]
        if store.write_modules(after, self.project):
            self._in_file = (held, store.read_modules(self.project))
            self._order_back_later(loop_level())

    def _project_written(self):
        """QgsProject.projectSaved: the file holds the project, a .qgz too (its archive takes what is written)."""
        self._quietly(self._order_back)

    def _order_back_later(self, level, delay=0):
        """A project that could not be saved says nothing: its rows go back a turn of the event loop later. Not in the box
        another one opens before QGIS writes the file (AGENT asks what to do of its layers): it runs a loop of its own,
        deeper than the ``level`` of the save."""
        from ...adapters.project_identity import loop_level

        def back():
            if self._in_file is None:
                return
            if loop_level() > level:
                self._order_back_later(level, 200)
            else:
                self._quietly(self._order_back)
        QTimer.singleShot(delay, back)

    def _order_back(self):
        """The rows as the session has them again, the project as saved as it was; not when the panels changed since."""
        from ...adapters.modules import store
        kept, self._in_file = self._in_file, None
        if kept is None or self.closed or self._project_changing or store.read_modules(self.project) != kept[1]:
            return
        saved = self._project_clean()
        store.write_modules(kept[0], self.project)
        if saved:
            self.project.setDirty(False)

    @contextlib.contextmanager
    def _steady_panels(self):
        """The custom panels keep in view what they show while rows, tools and bars come and go."""
        modules = getattr(self.dock, "_fm_modules", None)
        with contextlib.ExitStack() as held:
            for tab in list(getattr(modules, "_tabs", {}).values()):
                try:
                    held.enter_context(tab.steady())
                except (AttributeError, RuntimeError):  # deleted with its panel
                    pass
            yield

    def _run_end(self, reason):
        logger.debug("Layout session ends: %s", reason)
        self.editing = False
        self.editing_host, self._duo, self._halves = None, (), ()
        self._window, self._page_window, self._page = (), None, None
        steps = (
            self._busy_timer.stop,
            self._edited_hosts.clear,
            lambda: setattr(self, "_restore_failed", False),
            self._park_edit_ui,
            self._exploring_drag.clear_handles,
            lambda: self.toggle.setChecked(False),
            lambda: self.toggle.setToolTip(edit_tip()),
            lambda: self.exploring_button.setVisible(False),
            lambda: self.panel_button.setVisible(False),
            lambda: self.toolbar.setVisible(False),
            lambda: self.inspector.setVisible(False),
            lambda: self._tool_dialog is not None and self._tool_dialog.close(),
            # The parameters of a widget change only while its panel is edited: its editor goes with the session.
            lambda: getattr(self.dock, "_fm_modules", None) is not None and self.dock._fm_modules.close_widget_editors(),
            self._place_edit_ui,
            lambda: self._watch_dirty(False),
            lambda: self._forget_deleted(reason),
        )
        try:
            for step in steps:
                self._quietly(step)
        finally:
            self._quietly(self._thaw)
        for step in (self._refresh_handles, self._configure_tabs, self._set_rails_editing, self._buttons,
                     self._update_context_bars, self._place_edit_ui, self.dock.select_tabTools_index,
                     self.session_changed.emit, self._share_height):
            self._quietly(step)
        if reason == "panel_removed":
            from ...infrastructure.feedback import show_warning
            show_warning(tr("The panel being edited was removed: its editing has ended."))

    def _share_height(self):
        """The two panels open have the widgets they will keep: the handle between them goes where they ask for it."""
        room = getattr(getattr(self.dock, "_fm_sections", None), "room", None)
        if room is not None:
            room.again()

    @staticmethod
    def _quietly(step):
        try:
            step()
        except Exception:  # noqa: BLE001 - nothing may keep a session from ending
            logger.warning("A step of the end of the layout session failed", exc_info=True)

    def _configure_tabs(self):
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            for tab in modules._tabs.values():
                tab._configure()
            modules._inline.refresh()

    def _set_editing(self, enabled):
        if not enabled:
            self._end_session("done")
            return
        self.editing = True
        self._quietly(self.session_changed.emit)  # the panels window in columns first: the rows are edited there
        self._busy_timer.start()
        self._refresh_discard()
        if not self.is_editing("exploring"):
            self._exploring_drag.clear_handles()
        self.toggle.setChecked(self.editing and not self._window)  # the pencil of the dock: no panel of the window
        self.toggle.setToolTip(edit_tip())  # it never ends the session: Done and Discard do
        self.exploring_button.setVisible(self.is_editing("exploring"))
        self.panel_button.setVisible(self.editing and self.editing_host is not None)
        self.toolbar.setVisible(self.editing)
        self.inspector.setVisible(self.editing and self.editing_host != "exploring" and self._rows_to_select())
        self._place_edit_ui()
        self._freeze()
        self._refresh_handles()
        self._configure_tabs()
        self._set_rails_editing()
        self._buttons()
        self._update_context_bars()
        self._place_edit_ui()

    def _refresh_handles(self):
        self._refresh_edit_icons()
        for row in self.rows.values():
            editing = self.is_editing(self.host_of(row.key))
            selected = editing and row.key == self._selected
            for widget in (row.button, row.holder):
                if widget.property("fm_layout_selected") != selected:
                    widget.setProperty("fm_layout_selected", selected)
                    widget.style().unpolish(widget)
                    widget.style().polish(widget)
                    widget.update()
            if row.heading is not None:
                row.heading.setVisible(editing or self._named(row))
            for handle in row.handles:
                if handle.objectName() == "toolButton_layout_row_grip":
                    handle.setVisible(editing)
                    # A grip is for the pointer, unless the button of its row is disabled, or is not shown (a count
                    # has none), and cannot hold the keyboard.
                    handle.setFocusPolicy(Qt.FocusPolicy.StrongFocus if editing and not self._has_key(row)
                                          else Qt.FocusPolicy.NoFocus)
            row.button.setCursor(Qt.CursorShape.OpenHandCursor if editing else Qt.CursorShape.PointingHandCursor)
            # One Tab stop per row while it is edited; what the button had before comes back after.
            kept = row.button.property("fm_layout_focus_policy")
            if editing and kept is None:
                row.button.setProperty("fm_layout_focus_policy", _policy_value(row.button.focusPolicy()))
                row.button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            elif not editing and kept is not None:
                row.button.setFocusPolicy(Qt.FocusPolicy(kept))
                row.button.setProperty("fm_layout_focus_policy", None)
        # Once every stop has its focus policy: a grip chained while it could not take the keyboard was not
        # where Tab looked, and Tab left the panel from the row above a disabled button.
        self._order_tab_stops()

    @staticmethod
    def _aligned_on(row):
        """What the button of ``row`` is centred on: the band of its card, else its fields. Not the whole row of
        FILTERING or EXPORTING, whose name may be written above its fields (``_named``): the button stood between
        the name and the field, 8 to 10 px above the field (Simon, 2026-12-17)."""
        return row.anchor or (row.control if row.native and row.control is not None else row.holder)

    def _named(self, row):
        """Whether a row says its name above its fields, with the row of tabs: those of EXPORTING, and those of
        FILTERING that are not a card."""
        return row.native and row.anchor is None and getattr(
            getattr(self.dock, "_fm_sections", None), "headers", None) == "rail"

    def name_rows(self):
        """The sections are listed another way: the rows of EXPORTING are named, or not any more."""
        if not self.closed:
            for row in self.rows.values():
                if row.heading is not None:
                    row.heading.setVisible(self.is_editing(self.host_of(row.key)) or self._named(row))

    def _refresh_stops(self):
        self._stops_due = False
        if self.editing and not self.closed:
            try:
                self._refresh_handles()
            except RuntimeError:  # the dock went away meanwhile
                pass

    @staticmethod
    def _key_stops(row):
        """What can hold the keyboard for a row: its button, and its grip (used when the button is disabled)."""
        return [row.button] + [handle for handle in row.handles
                               if handle.objectName() == "toolButton_layout_row_grip"]

    @staticmethod
    def _has_key(row):
        """Whether the button of a row can hold the keyboard: enabled, and shown (module_tab.shows_only)."""
        return row.button.isEnabled() and not row.button.property("fm_keyless")

    def _key_stop(self, row):
        stops = self._key_stops(row)
        return stops[0] if self._has_key(row) or len(stops) < 2 else stops[1]

    def _order_tab_stops(self):
        """Tab goes down the rows of an edited panel as they are shown.

        Qt follows the order the buttons were made in, which no move changes: Tab skipped the row just moved.
        Done at every refresh, a row placed again may have lost its place in the chain.
        """
        if not self.editing:
            return
        for host, names in self.positions().items():
            if not self.is_editing(host):
                continue
            stops = [self._key_stop(self.rows[name]) for name in names if name in self.rows]
            try:
                for above, below in zip(stops, stops[1:]):
                    QWidget.setTabOrder(above, below)
            except RuntimeError:
                pass

    def _set_rails_editing(self):
        for rail in getattr(self.dock, "_fm_rails", ()):
            rail.set_editing(self.editing)

    def _freeze(self):
        widgets = [widget for row in self.rows.values() if self.is_editing(self.host_of(row.key))
                   for widget in (row.control, row.card) if widget is not None]
        native = getattr(self.dock, "_fm_native", None)
        if native is not None and native.filtering is not None and self.is_editing("filtering"):
            widgets.append(getattr(native.filtering, "options", None))  # none without the cards
        if self.is_editing("exploring"):
            widgets.extend(self._exploring_drag.frozen_widgets(self.toolbar, self.inspector))
        # The margin of each panel of the page, in its head (ui/layout/panels_board.py): greyed as the controls of its
        # tiles, never hidden (the head would change its height under the hands of the one who moves it)
        margins = [getattr(getattr(self.hosts.get(key), "page", None), "actions", None) for key in self._window]
        widgets += [margin for margin in margins if hasattr(margin, "seat")]  # not QWidget.actions of another page
        widgets += [getattr(self.dock, name, None) for name in (
            "pushButton_action_filter", "pushButton_action_export", "pushButton_action_unfilter",
            "pushButton_action_undo_filter", "pushButton_action_redo_filter", "pushButton_action_compare",
            "pushButton_action_qfieldcloud") if self.blocks_action("export" if name in (
                "pushButton_action_export", "pushButton_action_qfieldcloud") else "filter")]
        self._release([widget for widget in self._frozen if widget not in widgets], rules=True)
        for widget in widgets:
            if widget is None or self._freeze_guard.is_mark(widget):
                continue
            if widget not in self._frozen:
                self._rules_due = True
            self._freeze_guard.hold(widget)
            widget.setEnabled(False)

    def _thaw(self):
        # Still editing: a module or project change that freezes again right after, or the dock going away.
        ended = not self.editing and not self.closed
        released = list(self._frozen)
        self._release(released, rules=False)
        if ended and (released or self._rules_due):
            # Also when a change of the tabs or of project released them first and then ended the session.
            self._rules_due = False
            self._rule_states()

    def _release(self, widgets, rules):
        """Give ``widgets`` back their state: kept at the freeze (or enabled since), then what the rules say now."""
        for widget in widgets:
            try:
                self._freeze_guard.release(widget)
                if hasattr(widget, "seat") and widget.busy():
                    # The margin of a panel whose operation started during the session and runs still: greyed by
                    # set_busy unseen (it already was), it is so until the operation is over (ModuleTab.set_busy)
                    widget.setEnabled(False)
            except RuntimeError:  # deleted meanwhile
                pass
        self._freeze_guard.forget_idle_groups()
        if rules and widgets:
            self._rule_states()

    def _rule_states(self):
        """The action buttons as their own rules set them: what was kept at the freeze may be stale by now.

        Business code that disabled one during the session went unseen (it already was), and Unfilter or Compare
        depend on what was filtered or pinned meanwhile.
        """
        select = getattr(self.dock, "select_tabTools_index", None)
        if callable(select):
            select()  # Filter, Undo, Redo, Unfilter, Export, QFieldCloud and the actions of a custom tab
        integration = getattr(self.dock, "_controller_integration", None)
        sync = getattr(getattr(integration, "compare_controller", None), "_sync_button", None)
        if callable(sync):
            sync()  # Compare follows Undo and the pin

    def _buttons(self):
        # Greyed, never hidden: shown at the first change, they moved the other buttons (friction 12).
        self.undo_button.setEnabled(bool(self.history.undo_stack))
        self.redo_button.setEnabled(bool(self.history.redo_stack))
        self._say_mode(self.toolbar.width() if self._pinned is None and self.toolbar.isVisible() else 0)
        self._pin_bar()  # the words wrap: the bar may need another height
        if self._window:
            self.steps_changed.emit()  # the Undo and Redo of the banner of the panels window

    def finish(self, *_signal, say=False, leaving=""):
        """Done: end the session and keep what it did; always True (audit of 2026-12-07).

        A layout that cannot be saved no longer holds the session: it stays on screen, and a warning offers
        Retry; it is also written again before the project is saved. ``say``: the session ends because
        something else happened (another panel edited, the dock hidden or closed, its section turned off): it says
        its changes are kept, once they are written (a layout that could not be saved says so instead).
        ``leaving``: a panel of the session the user deletes, not named among those whose changes are kept.
        """
        kept = []
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None and self.editing:
            self._rest_steps()
            self._quietly(lambda: modules._inline.flush(say=True))
        if say and self.editing:
            self._quietly(lambda: self.changed(but=leaving) and kept.append(self._session_panels(leaving)))
        try:
            self._stop_drag()
            if self._save_error and not self._write():
                self._say_not_saved()
        except Exception:  # noqa: BLE001 - the session ends whatever the write did
            logger.exception("The panel layout could not be written at the end of the session")
            self._say_not_saved()
        finally:
            self._end_session("done")
        if kept and not self._save_error:
            self._quietly(lambda: self._say_kept(kept[0]))
        return True

    def _say_not_saved(self):
        if self._save_message is not None and _alive(self._save_message):
            return  # already on the message bar; closed by its cross, it is shown again
        from ...infrastructure import feedback
        self._save_message = feedback.show_warning_with_action(
            tr("The panel layout could not be saved in this project."), tr("Retry"), self.retry_clicked)

    def retry_save(self):
        """Write the layout again (Retry, the project being saved); True once it is written."""
        return bool(self._write())

    def retry_clicked(self):
        """Retry of the message bar: a failure is said again (M8: it said nothing)."""
        if self.retry_save():
            return True
        self._drop_save_message()  # the message bar keeps the item its Retry was clicked in
        self._say_not_saved()
        return False

    def _drop_save_message(self):
        item, self._save_message = self._save_message, None
        if item is None:
            return
        try:
            from qgis.utils import iface
            iface.messageBar().popWidget(item)
        except Exception:  # noqa: BLE001 - closed by the user, or no QGIS window
            logger.debug("The warning of the layout save was already gone")

    def _before_project_write(self, *_args):
        self._keep_window_place()
        if self.editing:
            modules = getattr(self.dock, "_fm_modules", None)
            if modules is not None:
                self._quietly(lambda: modules._inline.flush(say=True))
            self._clean_at_start = False  # the file holds what the session did by now: Discard differs from it
        self._quietly(self._order_in_file)
        if self._save_error and not self.closed:
            self.retry_save()

    def _keep_window_place(self):
        """Where the panels window stands and the widths of its columns leave with the project file.

        They change with no step of the layout (a window moved, a column made wider): written with the next one,
        and here, as the project is written, without marking it modified for that alone.
        """
        panels = getattr(self.dock, "_fm_panels", None)
        if panels is None or self.closed or self.restoring or self._project_changing or self._save_error:
            return
        state = copy.deepcopy(self._state)
        self._capture_window(state, panels)
        if "window" in state and panel_layout.clean(state) != panel_layout.clean(self._state):
            self._state["window"] = state["window"]
            self._quietly(self._write)

    def _restore_snapshot(self, snapshot):
        self.restoring = True
        self._restore_failed = False
        self._quietly(self._order_back)
        try:
            self._thaw()
            self._place(self.owners())
            modules = getattr(self.dock, "_fm_modules", None)
            if modules is not None and modules.modules() != snapshot["modules"]:
                restored = copy.deepcopy(snapshot["modules"])
                if self.editing_host is not None:
                    targets = {host[7:] for host in self._edited_hosts if host.startswith("module_")}
                    current = modules.modules()
                    saved = {module["id"]: module for module in restored}
                    lent = self._lent_rows(snapshot["layout"], self._state)
                    restored = [saved[module["id"]] if module["id"] in targets and module["id"] in saved
                                else self._lent_back(module, saved.get(module["id"]), lent) for module in current]
                try:
                    modules.save(restored)
                except Exception as exc:  # the tabs stay as they are; the placement still goes back
                    self._restore_failed = True
                    logger.warning("Custom tabs not restored: %s", exc)
            self._collect()
            self._state = self._without_gone_rows(snapshot)
            self._last_modules = self._modules_data()
        finally:
            self.restoring = False
        self._apply(panels=True)
        restore_page = getattr(getattr(self._page_window, "board", None), "restore_page", None)
        if "page" in snapshot and self._window and callable(restore_page):
            # Once the widgets are back: a tile is put back where the step found it, under the name it had then
            self._quietly(lambda: restore_page(snapshot["page"]))
            self._page = self._page_now()
        self._quietly(lambda: self._profile_back(snapshot))  # the next start shows the sections as before too (M6)
        if self._tool_dialog is not None:
            self._fill_tools()
        if not self._forget_layout(snapshot):
            self._write()
        self._buttons()

    def _forget_layout(self, snapshot):
        """Undo and Discard back at the start of the session of a project that had no layout of its own: it has none
        again, and its sections follow the profile as before. False when ``snapshot`` is another one, or holds what was
        done meanwhile beside the session."""
        if self._follows is None or panel_layout.clean(snapshot["layout"]) != self._follows:
            return False
        layout_store.remove(self.project)
        self._version, self._save_error = 0, ""
        self._drop_save_message()
        return True

    def without_layout(self):
        """What a project that has no layout of its own shows now, for a call of the agent to tell what it found
        (``layout_of_turn``); None in one that has a layout, and while a session or a change of project is under way."""
        if self._version or self.closed or self.editing or self._project_changing:
            return None
        return self._arrangement(self.capture())

    def layout_of_turn(self, found):
        """A call of the agent, or the Redo of its turn, just ran in a project that showed ``found`` (``without_layout``):
        kept when that gave the project a layout, for an Undo to take away (``follow_again``), with what the profile kept
        then: what the project would show without a layout."""
        entry = (found, self._followed())
        if found is not None and self._version and entry not in self._found:
            self._found = self._found[-19:] + [entry]

    def _followed(self):
        """What a project without a layout of its own follows: the sections apart and the order of the tabs."""
        kept = self._profile_now()
        return {"panels": kept["panels"], "rails": kept["rails"]}

    def follow_again(self):
        """A turn of the agent was undone (29/12/2026: any change of the panels gives a project its layout, and Undo left
        it there): once everything stands as before the call that made it, the project has none again and follows the
        profile, as after a Discard (``_forget_layout``). Anything placed otherwise since, there or in the profile, keeps
        the layout."""
        if (not self._found or self._version != panel_layout.VERSION or self._save_error or self.closed
                or self.editing or self.restoring or self._project_changing
                or (self._arrangement(self.capture()), self._followed()) not in self._found):
            return
        layout_store.remove(self.project)
        self._version = 0

    @staticmethod
    def _arrangement(layout):
        """``layout`` without what stays in it of nothing the user did: the tabs of the panels gone, and of the panels
        window what it has when it was only opened (where it stood, unless he sized it, and its page, which is how it
        opens). Its tiles, its map, its columns and its size are his, though it holds no panel any more."""
        shown = panel_layout.clean(layout)
        shown["rails"] = {zone: [key for key in line if REGISTRY.get(key) is not None]
                          for zone, line in shown["rails"].items()}
        groups = [[key for key in group if REGISTRY.get(key) is not None] for group in shown["panels"]]
        shown["panels"] = [group for group in groups if group]
        window = {name: value for name, value in shown.pop("window", {}).items() if value}
        if not window.get("sized"):
            window.pop("geometry", None)
        if window.get("layout") == "grid":
            del window["layout"]
        if window:
            shown["window"] = window
        return shown

    def changed(self, but=""):
        """Whether the session moved, added or removed anything Discard would put back. ``but``: a panel of the
        session left out, the one the user deletes: whether the others changed."""
        if not self.editing or self._baseline is None:
            return False
        now = self._snapshot()
        return (self._layout_effect(now["layout"]) != self._layout_effect(self._baseline["layout"])
                or self._session_modules(now, but) != self._session_modules(self._baseline, but)
                or self._session_lent(now, but) != self._session_lent(self._baseline, but)
                or now.get("page") != self._baseline.get("page"))  # the page of the panels window, in its session

    def _layout_effect(self, layout):
        """``layout`` with the orders of EXPLORING as they are applied.

        An order that is not written is the usual one: a button moved and moved back wrote the usual order
        where there was none, and Discard asked about a change nobody could see.
        """
        from .exploring_tool_choice import usual_order
        effect = copy.deepcopy(layout)
        exploring, groups = dict(effect.get("exploring") or {}), dict(effect.get("groups") or {})
        for kind in GROUPS:
            settings = dict(exploring.get(kind) or {})
            settings["order"] = list(panel_layout.ordered(settings.get("order", ()), usual_order(kind)))
            exploring[kind] = settings
            moved = groups.get(kind)
            groups[kind] = list(panel_layout.ordered(moved, GROUPS[kind]) if moved else self._usual_groups(kind))
        effect["exploring"], effect["groups"] = exploring, groups
        # Of the panels window, the panels it holds: where it stands and the widths of its columns are no change of
        # a session (no step puts them back).
        window = effect.pop("window", None)
        if isinstance(window, dict) and window.get("members"):
            effect["window"] = list(window["members"])
        return effect

    def _session_modules(self, snapshot, but=""):
        """The tabs a snapshot puts back: all of them for the whole dock, those of the edited panels otherwise.

        The tab of another panel renamed, or a value kept by a live tab, is no change of this session:
        Discard asked about it, wrote the project, and found the same difference again afterwards.
        """
        if self.editing_host is None:
            return snapshot["modules"]
        targets = {host[7:] for host in self._edited_hosts if host.startswith("module_") and host != but}
        return [module for module in snapshot["modules"] if module["id"] in targets]

    def _session_lent(self, snapshot, but=""):
        """The rows other panels lend to those of the session, by id, as ``snapshot`` holds them: Discard puts them
        back."""
        if self.editing_host is None:
            return {}
        lent = self._lent_rows(self._baseline["layout"], self._state, but=but)
        return {row["id"]: row for module in snapshot["modules"]
                if model_section_key(module["id"]) not in self._edited_hosts
                for row in module.get("rows", ()) if row["id"] in lent}

    def _lent_rows(self, *layouts, but=""):
        """The rows shown in the panels of the session by any of ``layouts``, with those another panel lends them.
        ``but``: a panel of the session left out."""
        return {name for layout in layouts for host in self._edited_hosts if host != but
                for name in layout["rows"].get(host, ())}

    @staticmethod
    def _lent_back(now, saved, lent):
        """The panel ``now``, that the session does not edit, with its rows ``lent`` to a panel it edits as a snapshot
        holds them (``saved``, None when it had no such panel): the form or the menu of a row changes or removes it
        where it is shown, whatever panel it belongs to. The rest of the panel is live (``_carry_live_changes``), but
        what no widget shows and went with one of them."""
        out = copy.deepcopy(now)
        if saved is None:
            return out
        present = {row["id"] for row in now.get("rows", ())}
        held = {row["id"]: row for row in saved.get("rows", ())
                if row["id"] in lent or (row["id"] not in present and kinds.hidden(row.get("kind")))}
        rows = [copy.deepcopy(held.get(row["id"], row)) for row in now.get("rows", ())
                if row["id"] not in lent or row["id"] in held]
        before = set()
        for row in saved.get("rows", ()):
            if row["id"] in held and row["id"] not in present:  # removed in the session: after those it followed
                rows.insert(1 + max((index for index, other in enumerate(rows) if other["id"] in before), default=-1),
                            copy.deepcopy(row))
            before.add(row["id"])
        out["rows"] = rows
        return out

    def abandon(self, confirm=False):
        """Discard: put back what the session began with and end it; False only when it stays open.

        It stays open when the user answers Cancel, or when an operation runs (or the project cannot be
        written): that refusal is said. A restored layout that cannot be saved ends the session anyway, the
        start of the session on screen, with Retry on the message bar (audit of 2026-12-07).
        """
        self._stop_drag()
        if not self.editing:
            return True
        self._drop_steps()  # Discard puts back the start of the session: a step still waiting is no change to ask about
        if self.changed():
            if not self.can_discard():
                from ...infrastructure.feedback import show_warning
                show_warning(_busy_words())
                return False
            baseline = self._baseline
            if confirm and not self._confirm_discard():
                return False
            if not self.editing or self._baseline is not baseline:
                # The session ended, or its project went, while the question was asked: what Done kept
                # stays kept, and the tabs of the project that left are not written into the one that came.
                return not self.editing
            try:
                self._restore_snapshot(baseline)
            except Exception:  # noqa: BLE001 - the session ends whatever the restore did
                logger.exception("The start of the session could not be put back")
                self._restore_failed = True
            if self._restore_failed:  # Retry would write the layout again, not the tabs
                from ...infrastructure.feedback import show_warning
                show_warning(tr("The custom panels could not be put back as they were."))
            if self._save_error:
                self._say_not_saved()
        elif not self._forget_layout(self._baseline) and self._save_error and not self._write():
            self._say_not_saved()
        # A section moved, then moved back by hand: nothing to put back in the layout, but the profile holds both moves
        self._quietly(lambda: self._profile_back(self._baseline))
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            modules._inline.discard_pending()
        saved = self._back_as_saved()
        self._end_session("discard")
        set_dirty = getattr(self.project, "setDirty", None)
        if saved and callable(set_dirty):
            self._quietly(lambda: set_dirty(False))
        return True

    def module_at_start(self, module_id):
        """Panel ``module_id`` as the session began, that Discard gives back; None for one made since."""
        modules = self._baseline["modules"] if self._baseline is not None else ()
        return next((module for module in modules if module["id"] == module_id), None)

    def _session_panels(self, leaving=""):
        """The titles of the panels of the session, as the rails name them, but ``leaving``; None for every panel."""
        if self.editing_host is None:
            return None
        keys = [key for key in list(self._duo) + [key for key in list(self.hosts) + ["exploring"]
                                                  if key in self._edited_hosts and key not in self._duo]
                if key != leaving]
        return ", ".join(REGISTRY.get(key).title if REGISTRY.get(key) is not None else key for key in keys)

    def discard_question(self):
        """The question of Discard, naming what it puts back (it said "this panel" for every panel: friction 11)."""
        panels = self._session_panels()
        if panels is None:
            return tr("Discard the changes made to every panel?")
        return tr("Discard the changes made to {panels}?").format(panels=panels)

    @staticmethod
    def _say_kept(panels):
        """A session ended by something else than Done says that what it did stays (friction 8); ``panels``: its
        panels (``_session_panels``), None for every panel."""
        from ...infrastructure.feedback import show_success
        show_success(tr("Editing of every panel ended: its changes are kept.") if panels is None
                     else tr("Editing of {panels} ended: its changes are kept.").format(panels=panels))

    def _discard_clicked(self, *_args):
        self.abandon(confirm=True)

    def _confirm_discard(self):
        # Over the panels window for the session of its page: the user is there, not at the dock
        box = QMessageBox(self._page_window if self._window else self.toolbar.window())
        box.setObjectName("messageBox_layout_discard")
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(tr("Discard layout edits"))
        box.setText(self.discard_question())
        discard = box.addButton(tr("Discard"), QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(box.addButton(QMessageBox.StandardButton.Cancel))
        box.exec()
        answer = box.clickedButton() is discard
        box.deleteLater()  # parented to the main window: one stayed there per question
        return answer

    def undo(self):
        modules = getattr(self.dock, "_fm_modules", None)
        if self.editing and modules is not None and not self._busy():
            self._rest_steps()
            modules._inline.flush()
        if self.editing and self.history.undo_stack and not self._busy():
            self._restore_snapshot(self.history.undo(self._snapshot_now()))

    def redo(self):
        modules = getattr(self.dock, "_fm_modules", None)
        if self.editing and modules is not None and not self._busy():
            self._rest_steps()
            modules._inline.flush()
        if self.editing and self.history.redo_stack and not self._busy():
            self._restore_snapshot(self.history.redo(self._snapshot_now()))

    def _rest_steps(self):
        """The heights the arrows of a grip wait to keep (``ModuleTab.rest_steps``), kept now: one step each. Silent
        about incomplete settings: Done says it once after them, Undo and Redo never did."""
        modules = getattr(self.dock, "_fm_modules", None)
        self._resting = True
        try:
            for tab in list(getattr(modules, "_tabs", {}).values()):
                self._quietly(tab.rest_steps)
        finally:
            self._resting = False

    def _drop_steps(self):
        """The heights the arrows of a grip wait to keep, forgotten (``ModuleTab.drop_steps``): Discard, and a session
        ended by its panel gone or by another project."""
        modules = getattr(self.dock, "_fm_modules", None)
        for tab in list(getattr(modules, "_tabs", {}).values()):
            self._quietly(tab.drop_steps)

    def move_row(self, row_id, destination, index):
        if (not self.is_editing(self.host_of(row_id)) or self._busy() or row_id not in self.rows or destination not in self.hosts
                or not any(row_id in names for names in self.owners().values())):
            return False
        if destination in self._hidden_hosts() or (self._duo and destination not in self._duo) or (
                self._window and destination not in self._window):
            # The session of a duo moves the rows of its two panels between them, nowhere else; that of the page of the
            # panels window, between the panels of the window
            return False
        modules = getattr(self.dock, "_fm_modules", None)
        # A scoped session follows the row: keep pending edits in the panel left
        ready = modules._inline.flush() if modules is not None else True
        owner = self.rows[row_id].owner
        if self._duo and owner in self._duo and destination != owner and destination != self.host_of(row_id):
            return self._give_to_mate(row_id, destination, index, ready)
        if not ready:
            modules._inline.say_unsaved()
        owners = self.owners()
        # The index is where the row is shown; the layout may still hold a row sent home (M2) elsewhere.
        shown = [name for name in self.positions().get(destination, ()) if name != row_id]
        stored = [name for name in panel_layout.placements(self._state, owners).get(destination, ()) if name != row_id]
        state = self._state
        if shown != stored:
            # Rows sent home are placed there for good once the panel they are shown in is arranged anew.
            state = copy.deepcopy(state)
            for key in self._hidden_hosts():
                if key in state["rows"]:
                    state["rows"][key] = [name for name in state["rows"][key] if name not in shown]
        state = panel_layout.moved_row(state, row_id, destination, index, owners)
        self._selected = row_id
        self._moved.add(row_id)
        self._record(state)
        self._follow_editing(destination)
        self._apply()
        if not self._window:  # on the page of the panels window, the widget keeps its tile, in view
            self.dock._fm_sections.open_section(destination)
            QTimer.singleShot(0, self._reveal_selected)
        return True

    def _give_to_mate(self, row_id, destination, index, ready=True):
        """Move a widget of one half of the duo of the session to the other half, where the user put it: it is that
        panel's from now on (top chooses, bottom filters), under a new id. One step of the session: Undo gives it back
        to the panel it came from. Refused, and said, when that panel has no room for it, or filters its field
        already, or when the settings of the widget could not be kept. ``ready``: ``move_row`` kept the settings
        typed in every widget; else this says why, once."""
        modules = self.dock._fm_modules
        target_id = destination[len("module_"):]
        inline = modules._inline
        # Settings typed that could not be kept (``move_row`` tried): under its new id they would be lost
        if any(key[1] == row_id for key in inline._pending):  # valid, the project did not take them (Retry)
            self._say_row(row_id, tr(
                "The settings of this widget could not be saved in this project: it stays in its panel."))
            return False
        form = inline.form(row_id)
        if form is not None and form._dirty:  # not complete
            self._say_row(row_id, tr("Complete or put back the settings of this widget first: it stays in its panel."))
            return False
        if not ready:
            inline.say_unsaved()  # those of another widget, as any move says them
        modules._flush_tabs()  # before the place is kept for the move: a choice saved now is no move
        current = modules.modules()
        refusal = self._mate_refusal(current, row_id, target_id)
        if refusal:
            self._say_row(row_id, refusal)
            return False
        target = next((module for module in current if module["id"] == target_id), None)
        if target is None:
            return False  # the panel went meanwhile: the session ends with it (``modules_changed``)
        new_id = module_model.new_row_id(target)
        source_id = next((module["id"] for module in current if any(row["id"] == row_id for row in module["rows"])), "")
        before = [name for name in self.positions().get(destination, ()) if name != row_id][:max(0, index)]
        position = sum(1 for name in before if name in self.rows and self.rows[name].owner == destination)
        self._pending_place = (new_id, destination, index)
        try:
            modules.save(module_model.moved_row(current, row_id, target_id, position))
        except ValueError as exc:  # a ModuleError, a WidgetError: said where the widget is
            self._say_row(row_id, str(exc))
            return False
        finally:
            self._pending_place = None
        if new_id not in self.rows:
            return False  # the project loads or closes: nothing was saved
        # The panels that apply by themselves write again what moved, at the end of the session (``ask_moved``)
        modules.ask_moved(current, source_id, target_id)
        self._selected = new_id
        self._update_inspector()
        self.dock._fm_sections.open_section(destination)
        QTimer.singleShot(0, self._reveal_selected)
        return True

    def _mate_refusal(self, modules, row_id, target_id):
        """Why the panel ``target_id`` cannot take the widget ``row_id`` (``model.moved_row``); "" when it can."""
        target = next((module for module in modules if module["id"] == target_id), None)
        try:
            _module, row = module_model.find_row(modules, row_id)
        except ValueError:
            return ""  # gone meanwhile: the move says it (``model.moved_row``)
        if target is None:
            return ""
        section = REGISTRY.get(model_section_key(target_id))
        panel = section.title if section is not None else target["title"]
        if len(module_model.widget_rows(target["rows"])) >= module_model.MAX_ROWS:
            return tr("“{panel}” is full: a panel holds {count} widgets at most.").format(
                panel=panel, count=module_model.MAX_ROWS)
        kind = kinds.get(row.get("kind"))
        if kind is not None and kind.role == kinds.FIELD and any(
                kinds.get(other.get("kind")) is not None and kinds.get(other["kind"]).role == kinds.FIELD
                and (other.get("layer_id"), other.get("field")) == (row.get("layer_id"), row.get("field"))
                for other in target["rows"]):
            return tr("“{panel}” already filters “{field}” of this layer: the widget stays where it is.").format(
                panel=panel, field=row.get("title") or row.get("field"))
        return ""

    def _say_row(self, row_id, text):
        """Say ``text`` at the foot of the panel a widget belongs to, leading to it."""
        modules = getattr(self.dock, "_fm_modules", None)
        row = self.rows.get(row_id)
        tab = modules.tab(row.owner[len("module_"):]) if modules is not None and row is not None and \
            row.owner.startswith("module_") else None
        if tab is not None:
            tab.set_status(text, error=True, cause=row_id)
        else:
            from ...infrastructure.feedback import show_warning
            show_warning(text)

    def _follow_editing(self, host):
        """Keep the session controls with a row moved to another panel; the session of a duo keeps to its two, that of
        the page of the panels window to the panels of the window."""
        if self.editing_host is None or self.editing_host == host or self._duo or self._window:
            return
        if host not in self._edited_hosts:
            # Other panels were live until the drop: keep their intervening value changes on Discard, but for the
            # rows they lent to a panel already edited.
            if host.startswith("module_"):
                current = next((module for module in self._modules_data() if module["id"] == host[7:]), None)
                if current is not None:
                    for snapshot in [self._baseline] + self.history.undo_stack + self.history.redo_stack:
                        if snapshot is not None:
                            lent = self._lent_rows(snapshot["layout"], self._state)
                            saved = [self._lent_back(current, module, lent) if module["id"] == current["id"]
                                     else module for module in snapshot["modules"]]
                            if not any(module["id"] == current["id"] for module in saved):
                                saved.append(copy.deepcopy(current))
                            snapshot["modules"] = saved
            self._edited_hosts.add(host)
        self.editing_host = host
        self._set_editing(True)
        # The panel left is no longer edited: the editor of one of its widgets goes, as at the end of a session.
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None:
            self._quietly(modules.close_widget_editors)

    def _update_inspector(self):
        row = self.rows.get(self._selected)
        self.selection.setText(_inspector_hint() if row is None else
                               tr("{title} · button and widgets").format(title=row.title))
        self._refresh_handles()

    def _ask_menu(self, watched, event):
        """Out of a session, a right click on a widget of a custom panel (its name, its card, its button; the Menu key
        on it) offers to ask the agent about it (26/12/2026): no menu stood there. False, and the click is Qt's, for a
        row of FilterMate, in a dock without AGENT, or for a widget that is gone."""
        # Asked from the keyboard (Menu key, Shift+F10), the event has no pointer position worth using.
        by_key = event.reason() == QContextMenuEvent.Reason.Keyboard
        return self.ask_menu(watched.property("fm_layout_row"), watched, None if by_key else event.globalPos())

    def ask_menu(self, row_id, anchor, place=None):
        """The menu of the widget ``row_id`` out of a session: « Ask the agent about “…” ». Also asked by the card
        several widgets share, where the card of each is hidden (``SharedCard.contextMenuEvent``).

        Args:
            anchor: The widget that was clicked.
            place: Where the pointer was, None for a menu asked from the keyboard: it opens on ``anchor``.

        Returns:
            True when a menu was shown.
        """
        row = self.rows.get(row_id)
        modules = getattr(self.dock, "_fm_modules", None)
        if self.editing or row is None or not row.owner.startswith("module_") or modules is None:
            return False
        label = getattr(modules, "ask_label", None)
        text = label(row.key) if callable(label) else ""
        if not isinstance(text, str) or not text:
            return False
        # In the window that was clicked (the dock, the panels window, a panel of its own); not the row as parent,
        # which may be built again under the open menu
        menu = QMenu(anchor.window() if anchor is not None else self.dock)
        menu.setObjectName("menu_module_widget_ask")
        action = menu.addAction(text)
        action.setObjectName("action_module_widget_ask_agent")
        action.triggered.connect(lambda _checked=False, key=row.key: modules.ask_agent(key))
        menu.aboutToHide.connect(menu.deleteLater)
        try:
            from ..widgets.bubble_menu import CURSOR, bubble
            bubble(menu, CURSOR if place is not None else anchor)
        except Exception:  # noqa: BLE001 - the look of the menu is not what it is for
            logger.debug("The menu of a widget was not dressed", exc_info=True)
        menu.popup(place if place is not None else anchor.mapToGlobal(anchor.rect().center()))
        return True

    def row_menu(self, row_id, position):
        """Secondary commands stay available without repeating buttons on every row."""
        host = self.host_of(row_id)
        # host is None for a row no panel shows (the source row lent to EXPLORING): a session of the whole dock
        # edits it too, and it has no place to move in.
        if row_id not in self.rows or host is None or not self.is_editing(host):
            return
        self._selected = row_id
        self._update_inspector()
        # Not the row as parent: « Change to » and « Move to the lower panel » build it again under the open menu
        menu = QMenu(self.dock)
        for label, delta in (("Move up", -1), ("Move down", 1)):
            action = menu.addAction(QCoreApplication.translate("Modules", label))
            action.setEnabled(self._step_target(row_id, delta) is not None)
            action.triggered.connect(lambda _checked=False, step=delta: self._step_row(row_id, step))
        if self._duo:
            self._add_half_move(menu, row_id)
        else:
            destinations = menu.addMenu(tr("Move the selected row to a panel"))
            for key in self.destinations(row_id):
                section = REGISTRY.get(key)
                action = destinations.addAction(section.title if section is not None else key)
                action.triggered.connect(lambda _checked=False, target=key:
                                         self.move_row(row_id, target, len(self.positions().get(target, ()))))
        self.add_shape_commands(menu, row_id)
        owner = self.rows[row_id].owner
        if owner.startswith("module_"):
            modules = self.dock._fm_modules
            tab = modules.tab(owner[7:])
            menu.addSeparator()
            for command, label in (("edit", "Edit widget"), ("remove", "Remove widget")):
                action = menu.addAction(QCoreApplication.translate("Modules", label))
                action.triggered.connect(lambda _checked=False, cmd=command:
                                         modules.widget_command(modules._generation, tab, cmd, row_id))
        try:
            menu.exec(position)
        finally:
            menu.deleteLater()

    def _reveal_selected(self):
        if self.closed or self._project_changing:
            return
        row = self.rows.get(self._selected)
        if row is None:
            return
        area = row.holder.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            # Clear of the bar of the session pinned over the top of the page.
            margin = max(50, self.toolbar.height() + 8 if self._pinned is not None else 0)
            content = area.widget()
            if content is not None and row.holder.height() + 2 * margin > area.viewport().height():
                # Taller than what the panel shows (its settings unfolded): from its name down. Centred, as
                # ensureWidgetVisible does, its name and its first settings were above the view.
                top = row.holder.mapTo(content, QPoint(0, 0)).y()
                area.verticalScrollBar().setValue(max(0, top - margin))
            else:
                area.ensureWidgetVisible(row.holder, 50, margin)

    def owner_in_view(self, owner):
        if self.closed or self._project_changing:
            return False
        try:
            return any(row.owner == owner and row.holder.isVisible() and not row.holder.visibleRegion().isEmpty()
                       for row in self.rows.values())
        except RuntimeError:
            return False

    def handle_widget_command(self, command, row_id):
        if command not in ("up", "down") or row_id not in self.rows:
            return False
        if self.host_of(row_id) is None:
            return False
        self._step_row(row_id, -1 if command == "up" else 1)
        return True

    def _step_target(self, row_id, delta):
        """(panel, index) where Move up (``delta`` -1) or Move down (1) puts a row: a place up or down in its panel;
        past the last one of the upper half of a duo, the first place of the lower half, and back. None for none."""
        host = self.host_of(row_id)
        if host is None:
            return None
        names = self.positions()[host]
        index = names.index(row_id) + delta
        if 0 <= index < len(names):
            return host, index
        if host in self._duo:
            upper, lower = self._duo
            if delta > 0 and host == upper:
                return lower, 0
            if delta < 0 and host == lower:
                return upper, len(self.positions().get(upper, ()))
        return None

    def _step_row(self, row_id, delta):
        target = self._step_target(row_id, delta)
        return target is not None and self.move_row(row_id, *target)

    def _add_half_move(self, menu, row_id, run=None):
        """« Move to the lower panel » or « Move to the upper panel », in the session of a duo: to the place nearest
        the half it comes from."""
        host = self.host_of(row_id)
        if host not in self._duo:
            return
        upper, lower = self._duo
        down = host == upper
        action = menu.addAction(tr("Move to the lower panel") if down else tr("Move to the upper panel"))
        action.setObjectName("action_layout_row_to_" + ("lower" if down else "upper"))

        def move():
            self.move_row(row_id, lower, 0) if down else self.move_row(
                row_id, upper, len(self.positions().get(upper, ())))
        action.triggered.connect(lambda _checked=False: (run or _now)(move))

    def add_shape_commands(self, menu, row_id, later=False):
        """What the menu of a widget being edited changes of it without the editor of widgets: its height, its type;
        its half, in the session of a duo, when ``later`` (the menu of its « ⋯ », whose closing saves its settings
        first: the command waits for it). Nothing for a row of FilterMate."""
        row = self._edited_row(row_id)
        if row is None:
            return
        run = _later if later else _now
        options = self._types(row)
        if not (row_shape.resizable(row) or options or (later and self._duo)):
            return
        menu.addSeparator()
        if later:
            self._add_half_move(menu, row_id, run)
        if row_shape.resizable(row):
            for label, steps, name in ((tr("Taller"), 1, "taller"), (tr("Shorter"), -1, "shorter")):
                action = menu.addAction(label)
                action.setObjectName("action_layout_row_" + name)
                action.setEnabled(row_shape.resized(row, steps) is not None)
                action.triggered.connect(lambda _checked=False, count=steps:
                                         run(lambda: self.size_row(row_id, steps=count)))
        if options:
            menu.addMenu(self._type_menu(menu, row_id, row, options, run))

    def _type_menu(self, parent, row_id, row, options, run):
        """« Change to ▸ »: the types ``options`` the row ``row_id`` can take (``retype_row``), the one it has ticked, one
        another widget of its panel refuses greyed with why."""
        types = QMenu(tr("Change to"), parent)
        types.setObjectName("menu_layout_row_type")
        types.setToolTipsVisible(True)
        current = row_shape.type_of(row)
        for name in options:
            action = types.addAction(_type_name(name))
            action.setObjectName("action_layout_row_type_" + name)
            action.setCheckable(True)
            action.setChecked(name == current)
            refusal = "" if name == current else self._type_refusal(row, name)
            action.setEnabled(name != current and not refusal)
            action.setToolTip(refusal)
            action.triggered.connect(lambda _checked=False, to=name: run(lambda: self.retype_row(row_id, to)))
        return types

    def page_row_actions(self, menu, row_id):
        """What the "⋯" of a tile of the page of the panels window offers while its session is open (ui/layout/
        panels_board.py): « Edit widget », its settings in the drawer at the right of the page, each one saved a step
        of the session; « Change to ▸ », « Move to ▸ » the other panels of the window, « Remove widget », each a step
        of the session, as in the menu of a row of the dock (``row_menu``, ``add_shape_commands``). The actions, made
        in ``menu``; none for a row this session does not edit, nor out of it."""
        if not self.edits_window() or row_id not in self.rows or not self.is_editing(self.host_of(row_id)):
            return []
        actions = []
        row = self._edited_row(row_id)  # of a panel of the window: Discard puts its panel back
        options = self._types(row) if row is not None else []
        if options:
            actions.append(self._type_menu(menu, row_id, row, options, _now).menuAction())
        moves = QMenu(tr("Move to"), menu)
        moves.setObjectName("menu_layout_row_move")
        for key in self.destinations(row_id):
            section = REGISTRY.get(key)
            action = moves.addAction(section.title.replace("&", "&&") if section is not None else key)
            action.setObjectName("action_layout_row_move_" + key)
            action.triggered.connect(lambda _checked=False, target=key:
                                     self.move_row(row_id, target, len(self.positions().get(target, ()))))
        moves.setEnabled(not moves.isEmpty())
        actions.append(moves.menuAction())
        modules = getattr(self.dock, "_fm_modules", None)
        owner = self.rows[row_id].owner
        if row is not None and modules is not None:
            tab = modules.tab(owner[len("module_"):])
            edit = QAction(QCoreApplication.translate("Modules", "Edit widget"), menu)
            edit.setObjectName("action_layout_row_edit")
            edit.triggered.connect(lambda _checked=False: tab is not None and modules.widget_command(
                modules._generation, tab, "edit", row_id))
            actions.insert(0, edit)
            remove = QAction(QCoreApplication.translate("Modules", "Remove widget"), menu)
            remove.setObjectName("action_layout_row_remove")
            remove.triggered.connect(lambda _checked=False: tab is not None and modules.widget_command(
                modules._generation, tab, "remove", row_id))
            actions.append(remove)
        return actions

    def _edited_row(self, row_id):
        """The row of a custom panel ``row_id`` is, as the project holds it, while it is edited; None otherwise. Not
        the row another panel lends to one edited: its settings change there, not its type nor its height."""
        row = self.rows.get(row_id)
        modules = getattr(self.dock, "_fm_modules", None)
        if row is None or modules is None or not row.owner.startswith("module_") or not self.is_editing(
                self.host_of(row_id)) or (self.editing_host is not None and row.owner not in self._edited_hosts):
            return None
        try:
            return module_model.find_row(modules.modules(), row_id)[1]
        except ValueError:
            return None

    @staticmethod
    def _numeric(row):
        """Whether the field of ``row`` holds numbers; None when its layer is no layer of features, or lacks it."""
        from qgis.core import QgsVectorLayer
        from ...adapters.modules import store
        layer = store.layer_of(row)
        if not isinstance(layer, QgsVectorLayer) or not row.get("field"):
            return None
        index = layer.fields().lookupField(row["field"])
        return layer.fields().at(index).isNumeric() if index >= 0 else None

    def _types(self, row):
        """The types ``row`` can take from its menu: none on a raster, a point cloud, a layer gone."""
        numeric = self._numeric(row)
        return [] if numeric is None else row_shape.changes(row, numeric)

    def _panel_rows(self, row_id):
        try:
            return module_model.find_row(self.dock._fm_modules.modules(), row_id)[0]["rows"]
        except ValueError:
            return []

    def _type_refusal(self, row, to):
        """Why ``row`` cannot become a widget of type ``to``, in words; "" when it can. A widget that filters its field
        cannot where another one of its panel filters that field already (``rows.create_row`` refuses it)."""
        kind = kinds.get(row_shape.described(row, to)["kind"])
        if kind is None or kind.role != kinds.FIELD:
            return ""
        from ...adapters.modules import store
        layer = store.layer_of(row)
        layer_id = layer.id() if layer is not None else row.get("layer_id")
        if any(other["id"] != row["id"] and kinds.get(other.get("kind")) is not None
               and kinds.get(other["kind"]).role == kinds.FIELD
               and (other.get("layer_id"), other.get("field")) == (layer_id, row["field"])
               for other in self._panel_rows(row["id"])):
            return tr("Another widget of this panel filters “{field}” already.").format(field=row["field"])
        return ""

    @staticmethod
    def _range_refusal(layer, field):
        """Why the values of ``field`` make no range, in words; "" when they make one (``widget_types.make_range``)."""
        index = layer.fields().lookupField(field)

        def number(value):
            try:
                return float(value)
            except (TypeError, ValueError):  # NULL, a text
                return None
        low, high = (number(value(index)) for value in (layer.minimumValue, layer.maximumValue))
        if low is None or high is None:
            return tr("“{field}” has no numbers to choose from: a range needs them.").format(field=field)
        if low == high:
            return tr("Every feature has the same “{field}”: a range would have nothing to choose.").format(field=field)
        return ""

    @staticmethod
    def _type_names():
        """Each type of the menu as it is named, then as the editor of widgets names it in English: a widget named
        so is named after its new type (``row_shape.described``)."""
        english = {row_shape.BARS: "Horizontal bars", row_shape.HISTOGRAM: "Histogram", row_shape.VALUES: "Values",
                   row_shape.PICK: "Choice in a list", row_shape.RANGE: "Numeric range"}
        return {name: (_type_name(name), english[name]) for name in row_shape.SHOWN + row_shape.NUMBERS}

    def size_row(self, row_id, size=None, steps=0):
        """Make a widget being edited taller or shorter: to ``size`` (pixels beyond its own, lines of the results), or
        by ``steps`` clicks (core/modules/row_shape.py). One step of the session; False when nothing changed."""
        if self._edited_row(row_id) is None or self._busy():
            return False
        # What is typed in its settings first: not lost with them (said once by Done, not by a step it rests first)
        self.dock._fm_modules._inline.flush(say=not getattr(self, "_resting", False))
        row = self._edited_row(row_id)
        if row is None or not row_shape.resizable(row):
            return False
        changed = row_shape.resized(row, steps) if size is None else row_shape.with_height(row, size)
        if changed is None or row_shape.size_of(changed) == row_shape.size_of(row) or not self._save_row(row_id, changed):
            return False
        QTimer.singleShot(0, lambda: self._show_height(row_id))
        return True

    def _show_height(self, row_id):
        """The grip of a widget given a height takes the keyboard: the widget shows over its settings, at that height
        (``ModuleTab._peek``), and the arrows go on."""
        row = self.rows.get(row_id)
        modules = getattr(self.dock, "_fm_modules", None)
        if self.closed or row is None or modules is None or not self.is_editing(self.host_of(row_id)):
            return
        tab = modules.tab(row.owner[len("module_"):])
        grip = getattr(tab, "_grips", {}).get(row_id) if tab is not None else None
        try:
            if grip is not None and grip.isVisible() and not grip.hasFocus():
                grip.setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:  # its panel went meanwhile
            pass

    def retype_row(self, row_id, to):
        """Make a widget being edited a widget of type ``to`` (``row_shape.changes``): the same layer, field and name,
        without the editor of widgets. One step of the session; a refusal is said at the foot of its panel."""
        row = self._edited_row(row_id)
        if row is None or self._busy() or to == row_shape.type_of(row) or to not in self._types(row):
            return False
        modules = self.dock._fm_modules
        modules._inline.flush(say=True)  # what is typed in its settings first
        row = self._edited_row(row_id)
        if row is None:
            return False
        from ...adapters.modules import store
        from ...core.modules.errors import WidgetError
        layer = store.layer_of(row)  # found by its name when its id is stale: the new widget takes the id of now
        refusal = self._type_refusal(row, to) or (
            self._range_refusal(layer, row["field"]) if to == row_shape.RANGE and layer is not None else "")
        if refusal:
            self._say_row(row_id, refusal)
            return False
        description = row_shape.described(row, to, layer=layer.id() if layer is not None else "",
                                          rows=self._panel_rows(row_id), names=self._type_names())
        try:
            modules.save_widget(self.rows[row_id].owner[len("module_"):], description, row_id)
        except WidgetError as exc:  # what the factory of widgets says is for the agent, in English
            logger.info("A widget could not become %s: %s", to, exc)
            self._say_row(row_id, tr("“{name}” cannot become “{type}” here.").format(
                name=row.get("title") or row["field"], type=_type_name(to)))
            return False
        except ValueError as exc:  # a ModuleError: said in the words of the panels
            self._say_row(row_id, str(exc))
            return False
        self._selected = row_id
        self._update_inspector()
        return True

    def _save_row(self, row_id, row):
        modules = self.dock._fm_modules
        try:
            modules.save(module_model.replaced_row(modules.modules(), row))
        except ValueError as exc:
            self._say_row(row_id, str(exc))
            return False
        self._selected = row_id
        self._update_inspector()
        return True

    def links_change(self, *module_ids):
        """The panels ``module_ids`` open with others from now on: the session of a duo one of them is in ends first, as
        Done, and says its changes are kept; the session of one panel goes on (the link is no part of it)."""
        if self.editing and self._duo and any(
                model_section_key(name) in self._duo for name in module_ids if name and name != module_model.FILTERING):
            self.finish(say=True)

    def exploring_hidden(self, kind):
        """None inherits the workstation configuration; a project list is an explicit choice."""
        hidden = self._state.get("exploring", {}).get(kind, {}).get("hidden")
        if hidden is None:
            return None
        from .exploring_tool_choice import LAYOUT_BUTTONS
        return frozenset(name for name in hidden if name in LAYOUT_BUTTONS.get(kind, ()))

    def exploring_shortcuts(self, kind):
        return self._state.get("exploring", {}).get(kind, {}).get("shortcuts", ())

    def exploring_layout_hidden(self, kind):
        from ...core.domain.exploring_tools import hidden_in_config
        from .exploring_tool_choice import layout_hidden
        hidden = self.exploring_hidden(kind)
        if hidden is None:
            hidden = hidden_in_config(getattr(self.dock, "CONFIG_DATA", None), kind)
        return layout_hidden(kind, hidden, self.exploring_shortcuts(kind))

    def exploring_order(self, kind):
        """The names of the rail of ``kind`` in the order shown: the saved one, then the usual one of the rail."""
        from .exploring_tool_choice import usual_order
        saved = self._state.get("exploring", {}).get(kind, {}).get("order", ())
        return panel_layout.ordered(saved, usual_order(kind))

    def _set_exploring_order(self, kind, order):
        """Record the order of the rail of ``kind``; False when it could not be taken now."""
        if not self.is_editing("exploring") or self._busy():
            return False
        if order == self.exploring_order(kind):
            return True
        state = copy.deepcopy(self._state)
        state.setdefault("exploring", {}).setdefault(kind, {})["order"] = order
        self._record(state)
        spreader = getattr(self.dock, "_fm_rail_packer", None)
        if spreader is not None:
            spreader.reset()
        return True

    def choose_exploring_tool(self, kind, name, shown):
        """A tool of the rail ticked or unticked by the right-click of the rail, a choice of the person: kept in the
        configuration, which every project without a choice of its own follows (as in 5.1.4), and in the project too
        when it has a layout. What the configuration cannot say (« More », Reset, a command pinned to the rail) is of
        the project alone. False when it could not be applied."""
        from ...core.domain import exploring_tools as choice
        hidden = set(self.exploring_layout_hidden(kind))
        hidden.discard(name) if shown else hidden.add(name)
        if name not in choice.tools_of(kind) or name in choice.LOCKED | choice.IN_MORE:
            return self.change_exploring_tools(kind, hidden)
        was = name not in choice.hidden_in_config(getattr(self.dock, "CONFIG_DATA", None), kind)
        if self.is_editing("exploring"):  # a step of the session: Undo and Discard give the configuration back
            for snapshot in [self._baseline] + self.history.undo_stack + self.history.redo_stack:
                if snapshot is not None and snapshot.get("profile") is not None:
                    snapshot["profile"].setdefault("tools", {}).setdefault((kind, name), was)
            self._profile.setdefault("tools", {}).setdefault((kind, name), was)
            profile = dict(self._profile, tools={**self._profile["tools"], (kind, name): shown})
            return self.set_exploring_layout_tools(kind, hidden, profile=profile) and self._keep_tool(kind, name, shown)
        if self._version == 1 or self.exploring_hidden(kind) is not None:
            if not self.change_exploring_tools(kind, hidden):
                return False
            return self._keep_tool(kind, name, shown)
        if not self._keep_tool(kind, name, shown):
            return False
        self._apply_tools()
        return True

    def _keep_tool(self, kind, name, shown):
        """``name`` of the rail of ``kind`` shown or hidden in the configuration; the others stay as they are there."""
        from ...core.domain import exploring_tools as choice
        apply_settings = getattr(getattr(self.dock, "_config_model_manager", None), "apply_settings", None)
        if apply_settings is None:
            return False
        hidden = set(choice.hidden_in_config(getattr(self.dock, "CONFIG_DATA", None), kind))
        hidden.discard(name) if shown else hidden.add(name)
        try:
            apply_settings({choice.SETTING_PATHS[kind]: choice.format_hidden(kind, hidden)})
        except RuntimeError as exc:
            logger.warning("Tools of the rail not kept: %s", exc)
            return False
        return True

    def set_exploring_tools(self, kind, hidden, order=None, *, shortcuts=None, profile=None):
        from .exploring_tool_choice import LAYOUT_BUTTONS
        if not self.is_editing("exploring") or kind not in LAYOUT_BUTTONS or self._busy():
            return False
        self._record(self._tools_state(kind, hidden, order, shortcuts), profile)
        self._apply_tools()
        return True

    def change_exploring_tools(self, kind, hidden, order=None):
        """Show or hide tools of the rail from outside a session of EXPLORING (the menu of the rail).

        One change, saved at once: opening a session for it left the dock in editing, the actions held
        back, with nobody having asked to edit. A session of another panel keeps it out of its history.
        A shortcut shown this way is pinned to the rail, as ``set_exploring_layout_tools`` pins it.

        ``hidden`` is the whole list, as ``exploring_layout_hidden`` gives it: a command of More tools it
        leaves out is pinned to the rail.
        """
        from .exploring_tool_choice import LAYOUT_BUTTONS, SHORTCUTS
        if kind not in LAYOUT_BUTTONS:
            return False
        if self.is_editing("exploring"):
            return self.set_exploring_layout_tools(kind, hidden, order)
        if self.closed or self._project_changing or not self._may_edit():
            return False
        self._state = panel_layout.clean(
            self._tools_state(kind, hidden, order, SHORTCUTS[kind].keys() - set(hidden)))
        for snapshot in [self._baseline] + self.history.undo_stack + self.history.redo_stack if self.editing else ():
            if snapshot is not None:
                snapshot["layout"]["exploring"] = copy.deepcopy(self._state.get("exploring", {}))
        if not self._write() and not self.editing:  # no bar of a session to show it on
            from ...infrastructure.feedback import show_warning
            show_warning(self._save_error)
            self._save_error = ""
        self._apply_tools()
        if self.editing:
            self._buttons()
        return True

    def _tools_state(self, kind, hidden, order=None, shortcuts=None):
        from .exploring_tool_choice import BUTTONS, SHORTCUTS, usual_order
        state = copy.deepcopy(self._state)
        settings = state.setdefault("exploring", {}).setdefault(kind, {})
        settings["hidden"] = [name for name in (*BUTTONS[kind], "stream_copy") if name in hidden]
        settings["order"] = panel_layout.ordered(
            order if order is not None else self.exploring_order(kind), usual_order(kind))
        if shortcuts is not None:
            settings["shortcuts"] = [name for name in SHORTCUTS[kind] if name in shortcuts]
        return state

    def _apply_tools(self):
        apply_tools = getattr(self.dock, "apply_exploring_tools", None)
        if callable(apply_tools):
            apply_tools()
        spreader = getattr(self.dock, "_fm_rail_packer", None)
        if spreader is not None:
            spreader.reset()

    def set_exploring_layout_tools(self, kind, hidden, order=None, *, profile=None):
        """The rail of ``kind`` with ``hidden`` off it: the whole list, the commands of More tools included
        (one it leaves out is pinned to the rail)."""
        from .exploring_tool_choice import SHORTCUTS
        return self.set_exploring_tools(kind, hidden, order, shortcuts=SHORTCUTS[kind].keys() - set(hidden),
                                        profile=profile)

    def exploring_rank(self, names, usual):
        if not self._state.get("exploring"):
            return usual
        from .exploring_tool_choice import LAYOUT_BUTTONS
        kind = self.exploring_kind()
        if kind not in self._state.get("exploring", {}):
            return usual
        table = LAYOUT_BUTTONS[kind]
        preferred = [table[key] for key in self.exploring_order(kind) if key in table]
        ranks = {name: index for index, name in enumerate(preferred)}
        return sorted(usual, key=lambda index: (0, ranks[names[index]]) if names[index] in ranks
                      else (1, usual.index(index)))

    def show_exploring_tools(self):
        if not self.is_editing("exploring") and not self.begin_panel("exploring"):
            return None
        from .exploring_tool_choice import menu_title
        if self._tool_dialog is None:
            self._tool_dialog = QDialog(self.dock)
            self._tool_dialog.setObjectName("dialog_layout_exploring_tools")
            from ..styles.editor_style import style_editor
            style_editor(self._tool_dialog)
            self._tool_dialog.setWindowTitle(menu_title())
            self._tool_dialog.setWindowModality(Qt.WindowModality.NonModal)
            column = QVBoxLayout(self._tool_dialog)
            self._tool_kind = QComboBox(self._tool_dialog)
            from ...core.domain.exploring_tools import KINDS
            names = {"vector": QCoreApplication.translate("CoverageDockExtras", "Vector"),
                     "raster": QCoreApplication.translate("CoverageDockExtras", "Raster"),
                     "point_cloud": QCoreApplication.translate("CoverageDockExtras", "Point cloud")}
            for kind in KINDS:
                self._tool_kind.addItem(names[kind], kind)
            column.addWidget(self._tool_kind)
            self._tool_list = _OrderList(self._tool_dialog)
            self._tool_list.setObjectName("listWidget_layout_exploring_tools")
            self._tool_list.setAccessibleName(menu_title())
            self._tool_list.setToolTip(tr("Drag a tool to change its place. Untick it to hide it."))
            self._tool_list.itemChanged.connect(self._tools_changed)
            self._tool_list.order_changed.connect(self._tools_changed)
            self._tool_menu = CheckableMenu(self._tool_list, self._tools_changed)
            column.addWidget(self._tool_list)
            reset = QPushButton(QCoreApplication.translate("FilterMateDockWidgetBase", "Reset"), self._tool_dialog)
            reset.setObjectName("pushButton_layout_tools_defaults")
            reset.setAutoDefault(False)
            reset.clicked.connect(self._default_tools)
            column.addWidget(reset)
            # Close, not Done: Done is the button of the session, and this one only closes the list.
            close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self._tool_dialog)
            close.setObjectName("buttonBox_layout_tools")
            close.rejected.connect(self._tool_dialog.close)
            close.button(QDialogButtonBox.StandardButton.Close).setDefault(True)
            column.addWidget(close)
            self._tool_kind.currentIndexChanged.connect(self._fill_tools)
            self._tool_dialog.resize(460, 360)
        self._fill_tools()
        kind = self.exploring_kind()
        index = self._tool_kind.findData(kind)
        if index >= 0:
            self._tool_kind.setCurrentIndex(index)
        self._tool_dialog.show()
        self._tool_dialog.raise_()
        return self._tool_dialog

    def _fill_tools(self, *_args):
        from .exploring_tool_choice import project_labels, tool_icon
        self._filling_tools = True
        try:
            kind = self._tool_kind.currentData()
            hidden = self.exploring_layout_hidden(kind)
            self._tool_list.clear()
            words = project_labels(kind)
            for name in self.exploring_order(kind):
                # The shared edit command remains available even when every EXPLORING button is hidden.
                label = words.get(name, name)
                item = QListWidgetItem(label)
                item.setData(Qt.ItemDataRole.UserRole, name)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked if name in hidden else Qt.CheckState.Checked)
                dark = bool(getattr(getattr(self.dock, "_icon_manager", None), "is_dark_mode", False))
                icon = tool_icon(kind, name, dark)
                if icon is not None:
                    item.setIcon(icon)
                self._tool_list.addItem(item)
        finally:
            self._filling_tools = False

    def _default_tools(self):
        from ...core.domain.exploring_tools import DEFAULT_HIDDEN
        from .exploring_tool_choice import usual_order
        kind = self._tool_kind.currentData()
        if self.set_exploring_tools(kind, DEFAULT_HIDDEN[kind], usual_order(kind), shortcuts=()):
            self._fill_tools()

    def _tools_changed(self, *_args):
        if self._filling_tools or not self.editing:
            return
        order = [self._tool_list.item(index).data(Qt.ItemDataRole.UserRole) for index in range(self._tool_list.count())]
        hidden = {name for index, name in enumerate(order)
                  if self._tool_list.item(index).checkState() != Qt.CheckState.Checked}
        kind = self._tool_kind.currentData()
        if hidden == self.exploring_layout_hidden(kind):
            taken = self._set_exploring_order(kind, order)
        else:
            taken = self.set_exploring_layout_tools(kind, hidden, order)
        if not taken:
            # The list as it is kept, not as it was just dragged; once its own signal is over (rows of a list
            # removed while it tells of one of them is not something Qt promises to survive).
            QTimer.singleShot(0, self._refill_tools)

    def _refill_tools(self):
        if self._tool_dialog is None or self.closed:
            return
        try:
            self._fill_tools()
        except RuntimeError:  # the dock went away meanwhile
            pass

    def _update_context_bars(self):
        for bar in self._context_bars.values():
            bar.hide()
            bar.deleteLater()
        self._context_bars.clear()
        for host_key, names in self.positions().items():
            owners = list(dict.fromkeys(self.rows[name].owner for name in names if self.rows[name].owner != host_key))
            if not owners:
                continue
            host = self.hosts[host_key]
            bar = QWidget(host.page)
            bar.setObjectName("widget_layout_context_actions")
            column = QVBoxLayout(bar)
            column.setContentsMargins(0, 4, 0, 0)
            column.setSpacing(4)
            for owner in owners:
                section = REGISTRY.get(owner)
                name = section.title if section is not None else owner
                for command in (("export",) if owner == "exporting" else ("filter",)):
                    label = tr("Export: {name}").format(name=name) if command == "export" else tr("Filter: {name}").format(name=name)
                    button = QPushButton(label, bar)
                    button.setObjectName("pushButton_layout_context_" + owner + "_" + command)
                    button.setEnabled(not self.is_editing(host_key) and not self.is_editing(owner))
                    button.clicked.connect(lambda _checked=False, key=owner, action=command: self.invoke(key, action))
                    column.addWidget(button)
            host.page.layout().addWidget(bar)
            bar.show()
            self._context_bars[host_key] = bar

    def invoke(self, owner, command):
        if self.is_editing(owner) or self.closed:
            return
        if owner.startswith("module_"):
            self.dock._fm_modules.run(owner[7:], command)
            return
        self._context = owner
        try:
            self.dock.launchTaskEvent(True, command)
        finally:
            self._context = None

    def can_drop_row(self, source, row_id, host):
        return (self.editing and not self.closed and not self._busy() and source is self.dock
                and row_id == self._drag_row and row_id in self.rows and host in self.hosts
                and host not in self._hidden_hosts() and (not self._duo or host in self._duo)
                and (not self._window or host in self._window))

    def accept_rail_row(self, event, key):
        row_id = RowDrag.row_id(event.mimeData())
        if not self.can_drop_row(event.source(), row_id, key):
            return False
        if event.type() == QEvent.Type.Drop:
            self.queue_drop(row_id, key, len(self.positions()[key]))
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        return True

    def queue_drop(self, row_id, host, index):
        self._pending_drop = (self._generation, row_id, host, index)

    def _commit_drop(self):
        pending, self._pending_drop = self._pending_drop, None
        if pending is not None and pending[0] == self._generation and self.editing and not self.closed:
            self.move_row(*pending[1:])

    def eventFilter(self, watched, event):  # noqa: N802
        if self.closed:
            return False
        kind = event.type()
        if watched is self.dock and self._window:
            return False  # the session of the page: ended from the panels window, not from the dock
        if watched is self.dock:
            if kind == QEvent.Type.Close and self.editing:
                self.finish(say=True)  # a session nobody sees would keep the actions held back
            elif kind == QEvent.Type.Hide and self.editing:
                # Hidden for good, as Done; floating or docking the dock hides and shows it in one go.
                QTimer.singleShot(0, self._end_if_hidden)
            elif (kind == QEvent.Type.KeyPress and self.editing and event.key() == Qt.Key.Key_Escape
                  and not _typing(QApplication.focusWidget()) and not _in_form(QApplication.focusWidget())):
                # A key no widget took (a chip of a rail, the pencil): Escape ends the session from anywhere,
                # except from a text field, which lets it through without using it (final review), and from the
                # form of a widget (21/12/2026).
                self.finish()
                return True
            return False
        if watched is self._pinned_page and kind == QEvent.Type.ParentChange:
            self._unpin_bar()
            return False
        if watched is self._session_page and kind == QEvent.Type.ParentChange:
            # Not pinned (EXPLORING does not scroll in the dock): it may now be in a panel that scrolls.
            self._follow_timer.start()
            return False
        host = next((key for key, value in self.hosts.items() if value.page is watched), None)
        if host is None and self.is_editing("exploring") and watched is self.dock._fm_sections._pages.get(
                "exploring"):
            host = "exploring"
        if (kind == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape and self.editing
                and (watched is self.toolbar or (host is not None and self.is_editing(host)))
                and not _typing(QApplication.focusWidget()) and not _in_form(QApplication.focusWidget())):
            # Escape from anywhere in the panel, not only from the button of a row; not from a text field, as in the
            # rest of the dock, nor from the form of a widget: typed in the title of a new widget, or on the list of
            # its fields, it ended the session and added the widget (21/12/2026)
            self.finish()
            return True
        if watched is self.toolbar:
            if kind == QEvent.Type.Resize and self._pinned is None and event.size().width() != event.oldSize().width():
                self._say_mode(event.size().width())  # in the page of EXPLORING, not pinned
            return False
        if watched is self._pinned:
            if kind == QEvent.Type.Resize:
                self._pin_bar()
            return False
        if host == "exploring":
            return False  # no row to show or to drop there
        if host is not None and kind == QEvent.Type.Show and not self._project_changing:
            modules = getattr(self.dock, "_fm_modules", None)
            if modules is not None:
                for owner in dict.fromkeys(self.rows[name].owner for name in self.positions()[host]
                                           if self.rows[name].owner.startswith("module_")):
                    generation = self._generation
                    QTimer.singleShot(0, lambda key=owner, token=generation: self._read_owner(key, token))
        if host is not None and kind in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            row_id = RowDrag.row_id(event.mimeData())
            if not self.can_drop_row(event.source(), row_id, host):
                return False
            point = event.position().toPoint() if hasattr(event, "position") else event.pos()
            names = [name for name in self.positions()[host] if name != row_id]
            index = sum(self.rows[name].holder.mapTo(watched, self.rows[name].holder.rect().center()).y() < point.y()
                        for name in names)
            if kind == QEvent.Type.Drop:
                self.queue_drop(row_id, host, index)
                self._clear_drag_mark()
            else:
                self._hover = host, row_id
                self._indicate(host, names, index)
                self._scroll_timer.start()
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return True
        if kind in (QEvent.Type.DragLeave, QEvent.Type.Hide) and host is not None:
            self._clear_drag_mark()
        if not self.editing:
            return kind == QEvent.Type.ContextMenu and self._ask_menu(watched, event)
        row_id = watched.property("fm_layout_row")
        if row_id not in self.rows:
            return False
        if not self.is_editing(self.host_of(row_id)):
            return False
        if kind == QEvent.Type.ContextMenu:
            # Asked from the keyboard (Menu key, Shift+F10), the event has no pointer position worth using.
            by_key = event.reason() == QContextMenuEvent.Reason.Keyboard
            self.row_menu(row_id, watched.mapToGlobal(watched.rect().center()) if by_key else event.globalPos())
            return True
        stops = self._key_stops(self.rows[row_id])
        if kind == QEvent.Type.EnabledChange and watched is stops[0]:
            # A rule of the panel turned the button of the row on or off: its grip takes the keyboard when the
            # button cannot, and gives it back. Left as it was, Tab skipped the row and went out of the panel.
            if not self._stops_due:
                self._stops_due = True
                QTimer.singleShot(0, self._refresh_stops)
            return False
        if kind == QEvent.Type.FocusIn and watched in stops and event.reason() in _KEYBOARD_FOCUS:
            # Tab reached the row: selecting it is what shows where the keyboard is.
            self._selected = row_id
            self._update_inspector()
            return False
        if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self._press = watched, event.pos(), row_id
            return True
        if kind == QEvent.Type.MouseButtonDblClick:  # else the button keeps the press and looks held down
            if event.button() == Qt.MouseButton.LeftButton:
                self._press = watched, event.pos(), row_id  # a drag may start from the second press
                self._second_press = True  # its release is not a second click: the settings would fold back
            return True
        if kind == QEvent.Type.MouseMove and self._press is not None and self._press[0] is watched:
            if (event.pos() - self._press[1]).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self._start_drag(row_id)
            return True
        if kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            clicked = self._press is not None and self._press[0] is watched  # no drag started from this press
            clicked, self._second_press = clicked and not self._second_press, False
            self._press = None
            self._selected = row_id
            self._update_inspector()
            # The button of a row, its name or the band of its name, the line that sums its settings up: the
            # settings of the row unfold, or fold back.
            if clicked and self._on_heading(self.rows[row_id], watched, event.pos()):
                self._toggle_settings(row_id)
            return True
        if (kind == QEvent.Type.KeyPress and watched in stops and not event.isAutoRepeat()
                and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)):
            # On the button or the grip of the row only: Enter typed in a field of its settings comes up to the
            # group of the row, and folded the form being filled (review of 2026-12-14).
            self._selected = row_id
            self._update_inspector()
            self._toggle_settings(row_id)
            return True
        if kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and watched in stops:
            return self._row_key(row_id, event, kind == QEvent.Type.KeyPress)
        return False

    @staticmethod
    def _on_heading(row, watched, place):
        """Whether a click on ``watched`` at ``place`` is on what names the row: its button, its name, the band of
        its name in its group, or the line that sums its settings up while they are folded."""
        if watched is row.button:
            return True
        if watched is not row.holder:
            return isinstance(watched, QLabel)  # the labels of its heading are handles of the row
        if place.y() <= ROW_BAND:
            return True
        under = row.holder.childAt(place)
        return under is not None and under.objectName().startswith("label_module_row_settings")

    def _toggle_settings(self, row_id):
        """Unfold the settings of a row of a custom panel being edited, or fold them back (ModuleTab.toggle_form).
        The rows of FILTERING and of EXPORTING have no settings form: nothing to do."""
        modules = getattr(self.dock, "_fm_modules", None)
        for tab in list(getattr(modules, "_tabs", {}).values()) if modules is not None else ():
            if row_id in getattr(tab, "_forms", {}):
                tab.toggle_form(row_id)
                QTimer.singleShot(0, self._reveal_selected)
                return True
        return False

    def _row_key(self, row_id, event, pressed):
        """A key on the button (or the grip) of a row being edited; True when it must not see it.

        Tab and Shift+Tab pass: swallowed with the rest, they kept the keyboard on the row for good. Alt+Up and
        Alt+Down move the row as the menu does, Escape ends the session and keeps what was done (as Done). Every
        other key is held back: the button would run what it does outside editing.
        """
        key = event.key()
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            return False
        if not pressed:
            return True
        if key == Qt.Key.Key_Escape:
            row = self.rows[row_id]
            if self.finish():
                # Left on the button, the next Space would run what it does outside editing.
                row.holder.setFocus(Qt.FocusReason.OtherFocusReason)
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and _alt_alone(event.modifiers()):
            if self._step_row(row_id, -1 if key == Qt.Key.Key_Up else 1):
                # Placing the rows again took the focus; given to the other half of a duo, the row has a new id.
                moved = self._selected or row_id
                QTimer.singleShot(0, lambda: self._focus_row(moved))
        return True

    def _focus_row(self, row_id):
        row = self.rows.get(row_id)
        if self.closed or row is None or not self.is_editing(self.host_of(row_id)):
            return
        try:
            self._key_stop(row).setFocus(Qt.FocusReason.OtherFocusReason)
        except RuntimeError:
            pass

    def _read_owner(self, owner, generation):
        if self.closed or self.restoring or self._project_changing or generation != self._generation:
            return
        modules = getattr(self.dock, "_fm_modules", None)
        if modules is not None and owner in self.hosts:
            modules._driver.host_shown(owner)

    def _start_drag(self, row_id):
        if not self.is_editing(self.host_of(row_id)) or self._busy():
            return
        host_key = self.host_of(row_id)
        if host_key is None:
            return
        host = self.hosts[host_key]
        row = self.rows[row_id]
        # A button that is not shown (a count has none) is not laid out: it stayed at the top of its column.
        parts = [row.holder] + ([] if row.button.property("fm_keyless") else [row.button])
        top = min(part.mapTo(host.page, QPoint()).y() for part in parts)
        bottom = max(part.mapTo(host.page, part.rect().bottomLeft()).y() for part in parts)
        mime = QMimeData()
        mime.setData(ROW_MIME, row_id.encode("utf-8"))
        drag = QDrag(self.dock)
        drag.setMimeData(mime)
        drag.setPixmap(host.page.grab(QRect(0, top, host.page.width(), bottom - top + 1)))
        row.button.setDown(False)
        self._dragging = True
        self._drag_row = row_id
        # The pinned bar covers the top of the page: let the drag reach the page under it, else it left the
        # page there and the panel no longer scrolled up.
        self.toolbar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        try:
            run = getattr(drag, "exec", None) or drag.exec_
            run(Qt.DropAction.MoveAction)
        finally:
            self._dragging = False
            self._drag_row = None
            self._clear_drag_mark()
            drag.deleteLater()
            try:
                self.toolbar.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            except RuntimeError:
                pass
        QTimer.singleShot(0, self._commit_drop)

    def _indicate(self, host, names, index):
        page = self.hosts[host].page
        line = self._lines.get(host)
        try:
            stale = line is None or line.parent() is not page
        except RuntimeError:  # the page it was on was rebuilt (a tab created again): Qt deleted the line with it
            stale = True
        if stale:
            line = self._lines[host] = QFrame(page)
            line.setObjectName("frame_layout_drop_indicator")
            line.setFrameShape(QFrame.Shape.HLine)
            line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        y = (self.rows[names[index]].holder.mapTo(page, QPoint()).y() if index < len(names) else
             self.rows[names[-1]].holder.mapTo(page, self.rows[names[-1]].holder.rect().bottomLeft()).y() + 2
             if names else 2)
        line.setGeometry(0, max(0, y - 2), page.width(), 3)
        line.show()
        line.raise_()

    def _clear_drag_mark(self):
        self._scroll_timer.stop()
        self._hover = None
        for line in self._lines.values():
            try:
                line.hide()
            except RuntimeError:
                pass

    def _autoscroll(self):
        if self._hover is None:
            return
        host, row_id = self._hover
        page = self.hosts[host].page
        area = page.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None:
            return
        point = area.viewport().mapFromGlobal(QCursor.pos())
        covered = self.toolbar.height() if self._pinned is area.viewport() else 0  # by the bar of the session
        direction = -1 if point.y() < covered + 28 else 1 if point.y() > area.viewport().height() - 28 else 0
        if direction:
            bar = area.verticalScrollBar()
            bar.setValue(bar.value() + direction * bar.singleStep())
            names = [key for key in self.positions()[host] if key != row_id]
            y = page.mapFromGlobal(QCursor.pos()).y()
            index = sum(self.rows[key].holder.mapTo(page, self.rows[key].holder.rect().center()).y() < y for key in names)
            self._indicate(host, names, index)

    def _stop_drag(self):
        self._press = None
        self._pending_drop = None
        self._exploring_drag.stop()
        if self._dragging or self._section_dragging:
            QDrag.cancel()
        self._section_dragging = False
        self._clear_drag_mark()

    def teardown(self):
        if self.closed:
            return
        self._park_edit_ui()
        if self._theme_manager is not None:
            self._theme_manager.remove_theme_changed_callback(self._theme_changed)
        if self._early_project_connected:
            try:
                getattr(self.project, self._early_project_signal).disconnect(self._project_clearing)
            except (RuntimeError, TypeError):
                pass
            self._early_project_connected = False
        if self._write_signal is not None:
            try:
                self._write_signal.disconnect(self._before_project_write)
            except (RuntimeError, TypeError):
                pass
            self._write_signal = None
        if self._saved_signal is not None:
            try:
                self._saved_signal.disconnect(self._project_written)
            except (RuntimeError, TypeError):
                pass
            self._saved_signal = None
        if self._new_project_signal is not None:
            try:
                self._new_project_signal.disconnect(self._follow_profile)
            except (RuntimeError, TypeError):
                pass
            self._new_project_signal = None
        self._quietly(lambda: self._watch_dirty(False))
        self._quietly(lambda: self._forget_deleted("project"))  # the plugin goes: nothing brings them back
        self._generation += 1
        self._stop_drag()
        self._sync_timer.stop()
        self._order_timer.stop()
        self._profile_timer.stop()
        self._follow_timer.stop()
        self._busy_timer.stop()
        self._drop_save_message()  # its Retry could no longer write anything
        self._exploring_drag.clear_handles()
        if self._tool_dialog is not None:
            self._tool_dialog.close()
        self._rules_due = False  # the dock goes: no rule to run on it
        self._thaw()
        self._place(self.owners())
        self.editing, self.editing_host, self._duo, self._halves = False, None, (), ()
        self._window, self._page_window, self._page = (), None, None
        self.closed = True
        for watched in self._watched:
            try:
                watched.removeEventFilter(self)
            except RuntimeError:
                pass
        self._watched.clear()
