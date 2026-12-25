"""A project's custom tab: shared row controls and the dock's original actions."""
from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from ...core.modules import choosers, kinds, model, row_shape, shared_choice
from ...core.modules.clicked_object import SHOWN as OBJECT_SHOWN
from ...core.modules.similar_objects import SHOWN as ALIKE_SHOWN
from ...core.modules.model import _copy
from ..layout.mockup_layout import RAIL_GAP, ROW_GAP, _collapse_button, _ColumnAligner, _ScrollBarMargin, fit_group
from . import row_controls
from .action_margin import ActionMargin
from .height_grip import HeightGrip
from .module_rows_drag import RowDrag
from .panel_footer import PanelFooter
from .panel_room import PanelRoom
from .row_card import RowCard, layer_icon, layer_name
from .scroll_anchor import ScrollAnchor
from .scroll_cues import cue_area
from .shared_card import SharedCards
from .tab_chain import KeyedButton, chain
from .wheel_guard import guard_input_wheel

KEYS_NAME = "widget_module_keys"
# The widgets an empty panel offers at once: those that filter, named as the editor of a widget names them.
STARTERS = (("values", "Values"), ("range", "Range"), ("spatial", "Spatial filter"))
# A range is of numbers or of days, as its field says (core/modules/catalogue.py): the word EXPLORING has for it
STARTER_CONTEXTS = {"range": "RasterExploringPanel"}
ROW_BUTTON_PREFIX = "pushButton_checkable_module_"
BAR_NAME = "frame_actions"
RESET_NAME = "pushButton_module_reset"
STEP_REST = 300  # ms without an arrow on the grip of a widget before the session keeps its height
# The icons of the buttons a row control holds (spatial_row.STEP_BUTTONS), drawn by the theme as the row tools are.
STEP_ICONS = {"pushButton_spatial_previous": "layout_up.svg", "pushButton_spatial_next": "layout_down.svg"}
# The fold button of an edited row, by whether its settings are unfolded: the arrows of the groups.
FOLD_ICONS = {False: "row_unfold.svg", True: "row_fold.svg"}


def _tr(text):
    return QCoreApplication.translate("Modules", text)


def _same_chart(row, shown):
    """Whether ``row`` is the chart ``shown`` with only the choice it applies changed (a pass, Undo, Redo, Unfilter):
    its control is not built again, it keeps its bars (``set_module`` shows it the choice it applies)."""
    def criteria(item):
        return {key: value for key, value in item.items() if key != "applied_pick"}
    return row.get("kind") == "chart" and shown is not None and criteria(row) == criteria(shown)


def _takes(control, row, shown):
    """Whether ``control`` can show ``row`` as it is, another choice alone changed (``take_row``): a line clicked in
    the results changes the card beside them, Undo a list, an object clicked in an orthophoto its card, and none is
    built again."""
    def definition(item):
        return {key: value for key, value in item.items()
                if key not in model.choice_keys(item) + ("collapsed",) + OBJECT_SHOWN + ALIKE_SHOWN}
    return callable(getattr(control, "take_row", None)) and shown is not None and definition(row) == definition(shown)


def _of_another_kind(control, row):
    """Whether ``control`` was made for a row of another kind than ``row``: it cannot show it."""
    made_for = getattr(control, "widget", None)
    return isinstance(made_for, dict) and "kind" in made_for and made_for["kind"] != row.get("kind")


def _resized(row, shown):
    """Whether ``row`` is ``shown`` with another height alone (``row_shape``): its control is not built again, it is
    given that height (``ModuleTab._grow``)."""
    def rest(item):
        return {key: value for key, value in item.items() if key != "height"}
    return shown is not None and row != shown and rest(row) == rest(shown)


def shows_only(row) -> bool:
    """Whether the widget of a row only shows figures: a card that folds, in either layout."""
    return kinds.shows_only(row.get("kind"))


def _rows_edited(editor, host):
    """Whether the rows of ``host`` show what edits them (their tools, their settings, a plain row each): in its layout
    session, not in that of the page of the panels window, whose tiles keep showing the widgets
    (``LayoutEditor.edits_rows``)."""
    edits_rows = getattr(editor, "edits_rows", None)
    return edits_rows(host) if callable(edits_rows) else editor.is_editing(host)


class ModuleTab(QWidget):
    changed = pyqtSignal(dict)
    validity_changed = pyqtSignal()
    shown = pyqtSignal()
    widget_command = pyqtSignal(str, str)
    form_folded = pyqtSignal(str)  # the row whose settings were unfolded while the panel is edited, "" for none
    row_dropped = pyqtSignal(object, str, int)
    picks_changed = pyqtSignal(str)
    reset_asked = pyqtSignal()
    feature_asked = pyqtSignal(str, object, str)  # a line of the results: its row, the key and the name; None for none
    need_changed = pyqtSignal(bool)  # its widgets are others, or one of its groups was folded (True) by the user

    def __init__(self, module, icons, parent=None):
        super().__init__(parent)
        self.setObjectName("widget_module_" + module["id"])
        self.setProperty("fm_module_page", True)
        self._icons, self._module, self._rows, self._views = icons, {}, {}, {}
        self._forms = {}  # row id -> its persistent embedded settings form, outside the frozen use-time control
        self._grips = {}  # row id -> the handle at its foot that sets its height, shown while it is edited
        # The arrows on a grip show the height at once; the session keeps it once they rest (``_steps_rest``).
        self._stepped = {}  # row id -> the row as the arrows make it, not yet kept
        self._step_timer = QTimer(self)
        self._step_timer.setSingleShot(True)
        self._step_timer.setInterval(STEP_REST)
        self._step_timer.timeout.connect(self._steps_rest)
        self.layer_resolver = None
        self.mate_rows = None  # the rows of the panel that opens with this one, given by its host; none without it
        self.row_acceptor = None
        # The page of the panels window (ui/layout/panels_board.py), while this panel is there or lends it a widget:
        # it shows its controls elsewhere, the rows stay here. Told when its rows are built again and when what it
        # says changes; asked whether it is in view.
        self.placer = None
        self._row_layout_mode = None
        self._row_order, self._availability = (), ()
        self._placing = False  # while the rows are built (_set_widgets)
        # The row whose settings are unfolded while the panel is edited: one at a time, the others show a line.
        # None: not chosen yet (a panel of one widget shows its settings); "": all folded by the user.
        self._open_form = None
        self._stages = {}  # row id -> the subset its source had just before its step in the last pass
        self._notes = {}  # row id -> what the last pass says of the row (its filter replaced by a later one)
        self._stage_layers = {}  # row id -> the layer that subset was read on
        self.body_margin = False  # the body of an empty panel stands off the edges
        self._nothing_shown = False  # no row is shown here: what the panel says stands in its middle
        self._look_timer = QTimer(self)
        self._look_timer.setSingleShot(True)
        self._look_timer.setInterval(0)
        self._look_timer.timeout.connect(self.refresh_look)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(ROW_GAP)
        # No edit button of its own (audit of 2026-12-07): a custom panel is edited as the native ones, from the
        # pencil of the title bar, Ctrl+Shift+E or the menu of its chip.
        self._local_editing = False  # without the layout editor of the dock (a panel alone, in tests)
        self._title = QLabel(self)
        self._title.setTextFormat(Qt.TextFormat.PlainText)
        self._title.setWordWrap(True)
        self._title.hide()  # The section rail/header already names the tab, just as it names FILTERING.
        # QToolBox and detached section panels already provide the same scroll host as FILTERING.
        body = QWidget(self)
        body.setObjectName("widget_module_body")
        body_layout = QVBoxLayout(body)
        self._body_layout = body_layout
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(ROW_GAP)
        columns = self._columns = QHBoxLayout()
        columns.setSpacing(RAIL_GAP)
        self.keys = QWidget(body)
        self.keys.setObjectName(KEYS_NAME)
        self.keys.setFixedWidth(44)
        self._keys = QVBoxLayout(self.keys)
        self._keys.setContentsMargins(0, 0, 0, 0)
        self._keys.setSpacing(0)
        self._keys.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.values = QWidget(body)
        self.values.setObjectName("widget_module_values")
        self._values = QVBoxLayout(self.values)
        self._values.setContentsMargins(0, 0, 0, 0)
        self._values.setSpacing(6)
        # What can be done on the map with its choice, in an upper panel; in a duo, in the half that explores
        # (``PanelActions.place``)
        self.actions = ActionMargin(self)
        self._margin_here = None  # as its place says, until the controller says where the margin of its duo stands
        columns.addWidget(self.actions.room)
        columns.addWidget(self.keys)
        columns.addWidget(self.values, 1)
        body_layout.addLayout(columns)
        # A panel with no widget yet: what to do is in its middle, where the eye is, and one click from the
        # three widgets that filter.
        self.empty = QLabel(_tr("Add the widgets this panel needs."), body)
        self.empty.setObjectName("label_module_empty")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        body_layout.addWidget(self.empty)
        self.add_widget = KeyedButton(_tr("Add widget"), body)
        self.add_widget.setObjectName("pushButton_module_add_widget")
        self.add_widget.clicked.connect(lambda: self.widget_command.emit("add", ""))
        body_layout.addWidget(self.add_widget)
        self.starters = QWidget(body)
        self.starters.setObjectName("widget_module_starters")
        starters = QHBoxLayout(self.starters)
        starters.setContentsMargins(0, 0, 0, 0)
        starters.setSpacing(RAIL_GAP)
        for kind, title in STARTERS:
            if kinds.get(kind) is None:
                continue
            word = QCoreApplication.translate(STARTER_CONTEXTS.get(kind, "Modules"), title)
            button = KeyedButton(word, self.starters)
            button.setObjectName("pushButton_module_start_" + kind)
            button.setToolTip(_tr("Add widget") + " · " + word)
            button.setAccessibleName(_tr("Add widget") + " · " + word)
            # Three in a row share the width of a narrow dock: their words may be cut, the dock is not widened.
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _checked=False, name=kind: self.widget_command.emit("add:" + name, ""))
            starters.addWidget(button)
        body_layout.addWidget(self.starters)
        body_layout.addStretch(1)
        # A panel of many widgets, while it is edited: the split proposed for it, above its rows (``set_split``).
        self._split_text = ""
        self.split_button = QPushButton(self)
        self.split_button.setObjectName("pushButton_module_split")
        self.split_button.clicked.connect(lambda: self.widget_command.emit("split", ""))
        self.split_button.hide()
        layout.addWidget(self.split_button)
        layout.addWidget(body, 1)
        # What the panel says, and « Reset all » beside it while there is something to take back (``set_resettable``):
        # a panel at rest shows neither. In view wherever the panel is scrolled (``PanelFooter``).
        self.footer = PanelFooter(self, ROW_GAP)
        self._status = self.footer.status
        self._errors_said = 0  # the same refusal said twice is two: the map of Relations tells each (errors_said)
        self._status.asked.connect(self._show_cause)
        self._cause = ""  # the row what the panel says is about, when it is told
        self.reset_button = KeyedButton(self.footer)
        self.reset_button.setObjectName(RESET_NAME)
        self.reset_button.setFlat(True)
        self.reset_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_button.setToolTip(_tr("Reset all: unfilter the layers of this panel and clear its choices. "
                                         "Undo puts both back."))
        self.reset_button.setAccessibleName(_tr("Reset all"))
        self.reset_button.setText("⟲")
        self.reset_button.clicked.connect(self.reset_asked.emit)
        self.reset_button.hide()
        self.footer.add_button(self.reset_button)
        layout.addWidget(self.footer.room)
        self._resettable = False
        self.buttons = {}
        self._aligner = _ColumnAligner(self, self._keys, [], self._values)
        self._scroll_margin = _ScrollBarMargin(self, layout, (0, 0, 0))
        self._row_drag = RowDrag(self)
        self._anchor = ScrollAnchor(self, self._held_rows, self._covered, self._rows_elsewhere)
        self._anchor.watch(body)
        self._anchor.watch(self.values)
        self.cards = SharedCards(self)
        self._room = PanelRoom(self, self._shown_controls, lambda: self._editing() or self._rows_elsewhere())
        self.set_module(module)
        self._configure()

    def module_id(self):
        return self._module["id"]

    def accepts_row(self, source, row_id):
        if getattr(self, "_layout_editor", None) is not None:
            return False  # The shared editor moves native and custom rows without changing their owner.
        return bool(callable(self.row_acceptor) and self.row_acceptor(source, row_id))

    def retire(self):
        self._row_drag.retire(self.deleteLater)

    def host_id(self):
        return model.section_key(self.module_id())

    def immediate(self):
        return False

    def in_view(self):
        placer = self.placer
        shown = placer.in_view(self) if placer is not None else None
        if shown is not None:
            return shown
        editor = getattr(self, "_layout_editor", None)
        if editor is not None and editor.owner_in_view(self.host_id()):
            return True
        return self.isVisible() and not self.visibleRegion().isEmpty()

    def widgets(self):
        return model.widget_rows(self.choices())

    def choices(self):
        """Its widgets and what was chosen on the map for it, that no widget shows (``core/modules/map_choice.py``)."""
        rows = _copy(self._module["rows"])
        if self.layer_resolver is not None:
            for row in rows:
                if kinds.get(row.get("kind")) is not None:
                    layer = self.layer_resolver(row)
                    if layer is not None:
                        row["layer_id"] = layer.id()
        return rows

    def picks(self):
        """The transient choices of the chart controls currently built in this panel."""
        return {key: _copy(view[1].picked) for key, view in self._views.items()
                if self._rows.get(key, {}).get("kind") == "chart" and getattr(view[1], "picked", None) is not None}

    def waiting(self, layer, pointed=False):
        """What the lists, the ranges and the spatial filters of the panel ask of ``layer`` while they wait for Filter
        (``choice_selection.waiting``): what the map selects with the choices of its charts."""
        from ...adapters.modules.choice_selection import waiting
        return waiting(dict(self._module, rows=self.choices()), layer, pointed)

    def clear_picks(self, layer_id, *, scope=None):
        """A selection made elsewhere takes back the choices of the charts of ``layer_id`` that wait for Filtrer; a
        choice Filtrer applied, which filters the layer, is a criterion: it stays, or comes back (spec § 3).

        So it does while a pass of a panel runs, when the chart shows it: the pass first writes its layers without
        the conditions of its panel (``PanelPass._start_layers``), and QGIS empties their selection with each filter.
        Nobody chose anything there, and the end of the pass shows only the choices it changed
        (``_show_applied_picks``). Before 19/12/2026, the bar was lost at the second Filtrer and left the filter at
        the third. A click waiting for that pass, or a bar unticked, goes as before."""
        from ...adapters.agent.agent_widgets import filters_now
        from ...adapters.modules.runner import pass_running
        from ...core.modules.widget_types import clean_chart_filter
        passing = pass_running()
        for row in self.widgets():
            if (row.get("kind") == "chart" and row["id"] in self._views
                    and (layer_id is None or row.get("layer_id") == layer_id)
                    and (scope is None or row.get("scope") == scope)):
                control = self.control(row["id"])
                shown = clean_chart_filter(control.picked) if passing else None
                control.clear_pick()
                applied = row.get("applied_pick")
                if applied and (shown is not None and shown == clean_chart_filter(applied) or filters_now(row)):
                    control.chart.set_picked(row["applied_pick"])

    def show_picks(self, picks):
        """Show ``{row id: choice}`` on charts again, over what a result drew: choices made while it was saved."""
        for row_id, picked in picks.items():
            if row_id in self._views and self._rows.get(row_id, {}).get("kind") == "chart":
                self.control(row_id).chart.set_picked(picked)

    def set_module(self, module):
        before = {row["id"]: row.get("applied_pick") for row in self._module.get("rows", ())
                  if row.get("kind") == "chart"}
        self._module = _copy(module)
        self._title.setText(module["title"])
        self.set_widgets(self.widgets())
        self._show_applied_picks(before)
        self._configure()

    def _show_applied_picks(self, before):
        """A chart whose applied choice changed (a pass, Undo, Redo, Unfilter) shows the choice its row applies now,
        as a list shows its ticks, whatever selection the layers took meanwhile; the others keep what they show (a
        click that selects, ``widget_types.pick_refusal``).

        Args:
            before: ``{row id: the choice it applied}`` of the charts as the panel had them.
        """
        for row in self.widgets():
            if (row.get("kind") == "chart" and row["id"] in self._views and row["id"] in before
                    and row.get("applied_pick") != before[row["id"]]):
                control = self.control(row["id"])
                control.clear_pick()
                control.chart.set_picked(row.get("applied_pick"))

    def flush(self):
        for row_id in list(self._views):
            control = self.control(row_id)
            if hasattr(control, "flush"):
                control.flush()

    def settle(self):
        """The choices whose pause is not over, written now; what is being typed or dragged is left alone."""
        for row_id in list(self._views):
            control = self.control(row_id)
            if hasattr(control, "settle"):
                control.settle()

    def is_valid(self):
        return all(not self._rows[key].get("on", True) or not hasattr(view[1], "is_valid") or view[1].is_valid()
                   for key, view in self._views.items())

    def _configure(self, *_args):
        with self._anchor.steady():
            self._show_as_is()

    def _show_as_is(self):
        """What shows, as the panel is now: edited or not, with rows or none."""
        editor = getattr(self, "_layout_editor", None)
        editing = self._editing()
        apart = editing or self._rows_elsewhere() or model.layout_of(self._module) != "groups"
        if apart and self.cards.part():
            self.apply_row_layout(force=True)
        for view in self._views.values():
            tools = view[3].findChild(QWidget, "widget_module_row_tools")
            if tools is not None:
                tools.setVisible(editing)
                for button in tools.findChildren(QPushButton):
                    button.setVisible(editor is None or any("_" + name + "_" in button.objectName()
                                                           for name in ("fold", "edit", "remove")))
        self._style_rows(editing)
        if not apart and self.cards.join():
            self.apply_row_layout(force=True)
        # No button, no margin: a panel of charts and lists takes the whole width (``model.keyed``). A session may
        # have put a row of FILTERING here, with its button.
        self.keys.setVisible(any(not button.isHidden() for button in self.keys.findChildren(
            QPushButton, options=Qt.FindChildOption.FindDirectChildrenOnly)))
        has_rows = bool(editor.positions().get(self.host_id())) if editor is not None else bool(self._rows)
        # In the head of the panel on the page of the panels window (ActionMargin.seat): no column of buttons beside
        # it there, and greyed rather than hidden while the page is edited (LayoutEditor._freeze), as its tiles
        self.actions.set_shown(self.holds_margin() and bool(self._rows) and (self.actions.seated() or (
            not editing and self.keys.isHidden() and not self._rows_elsewhere())))
        self._stretch_body()
        self.empty.setVisible(not has_rows)
        self.add_widget.setVisible(editing or not has_rows)
        self.split_button.setVisible(editing and bool(self._split_text))
        # A panel whose widgets are all shown elsewhere is not a new panel: only one with no widget of its own
        # is offered the first ones, in its middle.
        new = not has_rows and not self._rows
        self.starters.setVisible(new)
        self.reset_button.setVisible(self._resettable and not editing and bool(self._rows))
        self.footer.refresh()
        if self.body_margin != new:
            self.body_margin = new
            self._body_layout.setContentsMargins(*((12, 24, 12, 12) if new else (0, 0, 0, 0)))
        if self._nothing_shown != (not has_rows):
            self._nothing_shown = not has_rows
            self._stretch_body()
        self._aligner.reset()
        self.order_tab_stops()

    def order_tab_stops(self):
        """Tab goes down the panel as it is shown, then to its footer. A widget lent to the page of the panels window
        has its order there, as the margin of buttons in the head of a panel; an edited panel, that of its session
        (``LayoutEditor._order_tab_stops``)."""
        if self._editing():
            return
        buttons = {at: button for button, at in self._aligner._pairs}
        roots = [self.split_button] + ([] if self.actions.seated() else [self.actions])
        for _name, holder in self._held_rows():
            # The button of a row of FILTERING is aligned on its field (LayoutEditor._aligned_on); a card of several
            # widgets has none
            inside = [holder] if holder in buttons else holder.findChildren(QWidget)
            roots += [buttons[at] for at in inside if at in buttons] + [holder]
        chain(self, roots + [self.add_widget, self.starters, self.footer])

    def holds_margin(self):
        """Whether the margin of buttons stands in this panel, when it has widgets to act for: an upper panel, unless
        the controller said which half of its duo holds it (``set_margin``)."""
        return self._module.get("place") == "top" if self._margin_here is None else self._margin_here

    def set_margin(self, here):
        """The margin of buttons stands in this panel, or in the other half of its duo (``roles.margin``). Its height
        goes with it: the handle between the two panels is placed again."""
        changed = bool(here) != self.holds_margin()
        self._margin_here = bool(here)
        if changed:
            self._configure()
            self.need_changed.emit(False)

    def margin_room(self):
        """Whether a margin would show in this panel now: in the head of the panel on the page of the panels window,
        while that page is in view (not under the relations, nor with the window hidden); else on screen (Qt says so of
        a window that is minimized), its widgets in place (not on that page), and without a column of buttons of its
        own, beside which no margin shows (``model.keyed``: a spatial filter turned off, or a series of them)."""
        if self.actions.seated():
            return bool(self.in_view())
        return (self.isVisible() and not self.hidden_by_window() and not self._rows_elsewhere()
                and self.keys.isHidden())

    def has_widgets(self):
        """Whether it shows a widget: what the margin of buttons acts for (``_configure``)."""
        return bool(self._rows)

    def hidden_by_window(self):
        """Whether the panels window holds this panel and does not show it now: the window hidden or minimized, the map
        of its relations over its page or its columns. Not a panel of the dock that lends it a row."""
        window = getattr(self.placer, "window", None)
        if window is None or self.host_id() not in window.members:
            return False
        return not window.isVisible() or window.isMinimized() or window.tab() == "relations"

    def _editing(self):
        editor = getattr(self, "_layout_editor", None)
        return _rows_edited(editor, self.host_id()) if editor is not None else self._local_editing

    def set_editing(self, editing):
        """Show the tools of the rows without the layout editor of the dock (a panel alone)."""
        self._local_editing = bool(editing)
        self._configure()

    def _style_rows(self, editing=False):
        cards = model.layout_of(self._module) == "groups"
        for row_id, (button, control, error, holder) in self._views.items():
            editor = getattr(self, "_layout_editor", None)
            row_editing = _rows_edited(editor, editor.host_of(row_id)) if editor is not None else editing
            row = self._rows[row_id]
            title = str(row.get("title") or row.get("field") or row.get("layer_name") or "")
            # Edited, each is a plain row: its name and its tools on one line, its settings under them.
            grouped = not row_editing and (cards or shows_only(row))
            holder.blockSignals(True)
            holder.setFlat(not grouped)
            holder.setTitle(title if grouped else "")
            collapsed, arrow = False, None
            if hasattr(holder, "setCollapsed"):
                arrow = _collapse_button(holder)
                if arrow is not None:
                    arrow.setVisible(grouped and not row_editing)
                collapsed = grouped and not row_editing and row.get("collapsed", False)
                holder.setCollapsed(collapsed)
            holder.setProperty("fm_row_group", grouped)
            holder.say_name(title)
            button.setAccessibleName(title)
            if button.property("fm_layout_focus_policy") is None:  # else that of the layout session
                # Nothing else turns the widget of a button that shows on and off: Tab reaches it.
                button.setFocusPolicy(Qt.FocusPolicy.ClickFocus if button.property("fm_keyless")
                                      else Qt.FocusPolicy.StrongFocus)
            if hasattr(control, "name_fields"):
                control.name_fields(title)
            layer = self.layer_resolver(row) if self.layer_resolver is not None else None
            name = layer_name(layer, row)
            holder.say_layer(self._tag(row_id, name, title), layer_icon(layer))
            # Native group styling supplies the title band and insets; adding layout margins doubles them.
            holder.layout().setContentsMargins(0, 0, 0, 0)
            heading = holder.layout().itemAt(0).layout()
            # A row shows its name where its widget says to; a group is always titled. Edited, every row is
            # named: folded, its name and a line of its settings are all it shows.
            form = self._forms.get(row_id) if row_editing else None
            unfolded = form is not None and row_id == self._unfolded()
            named = not grouped and bool(title) and (row.get("show_title", True) or form is not None)
            heading.itemAt(0).widget().setVisible(named)
            if form is not None:
                form.setVisible(unfolded)
            self._style_fold(row_id, holder, form, unfolded)
            holder.layout().setSpacing(ROW_GAP if row_editing or named else 0)
            holder.blockSignals(False)
            available = self.layer_resolver is None or layer is not None
            holder.setEnabled(available or (row_editing and row_id in self._forms))
            control.setEnabled(not row_editing and available and bool(row.get("on", True)))
            # In a card it shares with others, the widget is folded with them (``SharedCards``)
            folded = collapsed and self.cards.of(row_id) is None
            # Its height is set at its foot while it is edited, in the dock and in the panels window alike; not while
            # its settings are unfolded in its place.
            grip = self._grips.get(row_id)
            if grip is not None:
                grip.setVisible(row_editing and editor is not None and not folded and not unfolded
                                and row_shape.resizable(row))
            control.setVisible(not folded and (row_id not in self._forms or self._peeking(row_id)))
            error.setVisible(not folded and bool(error.text()))
            holder.style().unpolish(holder)
            holder.style().polish(holder)
            if arrow is not None:
                # Its size and padding hang on the property of the group (mockup.qss): a child is not polished
                # again with its parent, and the arrow of a row turned into a group stayed out of sight.
                arrow.style().unpolish(arrow)
                arrow.style().polish(arrow)

    def _stretch_body(self):
        """Who takes the height left: the rows of a panel that fills, the end of one that fits.

        A panel that shows no row has none to stretch: the room is shared above and below what it says, which
        stands in the middle (the empty columns took it all, and the words were at the very bottom).
        """
        from ..layout.mockup_layout import SECTION_FILL
        fill = self._row_layout_mode == SECTION_FILL
        # Shorter than the margin of actions, the cards keep their height, at the top
        self._columns.setAlignment(self.values, Qt.AlignmentFlag(0) if fill or self.actions.isHidden()
                                   or self.actions.seated() else Qt.AlignmentFlag.AlignTop)
        self._body_layout.setStretch(0, 1 if fill else 0)
        self._body_layout.setStretch(self._body_layout.count() - 1, 1 if not fill or self._nothing_shown else 0)

    def apply_row_layout(self, mode=None, force=False):
        from ..layout.mockup_layout import ROW_GAP, SECTION_FILL, SECTION_FIT, row_items, rows_mode
        dock = getattr(self._icons, "dockwidget", None)
        wanted = rows_mode(dock)
        mode = SECTION_FIT if wanted == SECTION_FIT else mode or wanted
        if not force and mode == self._row_layout_mode:
            return
        self._row_layout_mode = mode
        self._values.setSpacing(ROW_GAP)
        for index in reversed(range(self._values.count())):
            if self._values.itemAt(index).spacerItem() is not None:
                self._values.takeAt(index)
        count = self._values.count()
        items = [None, 0, None] if count == 1 and mode == SECTION_FILL else row_items(count, mode)
        for position, item in enumerate(items):
            if item is None:
                self._values.insertStretch(position, 1)
        self._stretch_body()
        policy = self.sizePolicy()
        policy.setVerticalPolicy(QSizePolicy.Policy.Preferred if mode == SECTION_FILL else QSizePolicy.Policy.Fixed)
        self.setSizePolicy(policy)
        self._aligner.reset()

    def bar(self):
        return None  # SectionBars places the original buttons according to the dock's layout setting.

    def bind_actions(self, buttons):
        self.buttons = dict(buttons)

    # --- its height --------------------------------------------------------------------

    def _shown_controls(self):
        """The controls of its rows that show: not those folded in their group, nor the rows edited or elsewhere."""
        shown = []
        for row_id, (_button, control, _error, holder) in self._views.items():
            card = self.cards.of(row_id)
            if card is not None:
                if not card.body.isHidden():
                    shown.append(control)
            elif holder.parentWidget() is self.values and not holder.isHidden() and not control.isHidden():
                shown.append(control)
        return shown

    def natural_height(self):
        """The height that shows the whole panel, whatever its lists and its charts were given beyond their need."""
        return self._room.natural()

    def more_height(self):
        """What its lists and its charts can use beyond that: the values a list hides, a larger histogram."""
        return self._room.more()

    # --- scrolled ----------------------------------------------------------------------

    def _held_rows(self):
        """``[(name, widget)]`` of the rows shown here, those of other panels included, in their order."""
        rows = (self._values.itemAt(index).widget() for index in range(self._values.count()))
        return [(row.objectName(), row) for row in rows if row is not None]

    def _covered(self):
        """The height of the bar of the layout session pinned over the top of this panel; 0 without one."""
        editor = getattr(self, "_layout_editor", None)
        viewport = self.parentWidget()
        if editor is None or viewport is None or getattr(editor, "_pinned", None) is not viewport:
            return 0
        return editor.toolbar.height()

    def jump_rows(self):
        """``[(title, holder)]`` of the rows shown here, in their order: what the menu of the scroll bar and that of
        the panel go to (ui/widgets/scroll_cues.py)."""
        return [(holder.accessibleName(), holder) for _name, holder in self._held_rows() if holder.isVisibleTo(self)]

    def cue_insets(self):
        """``(top, bottom)``: what covers the edges of the view of this panel, the bar of the layout session at its
        top, the footer floating over its last rows at its bottom. The shades of the scroll area go inside them."""
        viewport, footer, bottom = self.parentWidget(), self.footer, 0
        if viewport is not None and footer.isVisible() and footer.y() < footer.room.y():
            bottom = max(0, viewport.height() - (self.y() + footer.y()))
        return self._covered(), bottom

    def _rows_elsewhere(self):
        """The zones of the panels window show the rows of this panel: it has none to keep in place."""
        placer = self.placer
        return bool(placer is not None and placer.active and self.host_id() in placer.window.members)

    def steady(self):
        """Keeps the panel in place while its widgets change (``ScrollAnchor.steady``)."""
        return self._anchor.steady()

    def _hold_row(self, row_id):
        """Hold the row, in the panel that shows it: a session may have put it in another one."""
        if row_id not in self._views:
            return
        holder = self._views[row_id][3]
        page = holder.parentWidget()
        while page is not None and not isinstance(page, ModuleTab):
            page = page.parentWidget()
        if page is not None:
            page._anchor.hold((self.cards.of(row_id) or holder).objectName())

    def _show_cause(self):
        """Bring into view the row what the panel says is about."""
        row_id = self._cause
        if row_id not in self._views:
            return
        # The area of the row, not of this panel: a session may have put the row in another one.
        holder = area = self._views[row_id][3]
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is None or not holder.isVisible():
            return
        # From its name down: centred, a row taller than the view would show its middle.
        top = holder.mapTo(area.widget(), holder.rect().topLeft()).y()
        area.verticalScrollBar().setValue(max(0, top - ROW_GAP - self._covered()))
        target = self.control(row_id)
        inside = next((child for child in target.findChildren(QWidget)
                       if child.isVisible() and child.isEnabled() and child.focusPolicy() != Qt.FocusPolicy.NoFocus),
                      None)
        (inside or target).setFocus(Qt.FocusReason.OtherFocusReason)

    def set_status(self, text, error=False, cause="", quiet=False):
        """Say ``text`` at the bottom of the panel. An error about a row leads to it, by a click.

        Args:
            cause: The id of the row it is about, when it is about one.
            quiet: It is true of the panel at rest: said under the last row, not over those in view.
        """
        said = (text, bool(error)) != (self._status.text(), bool(self._status.property("error")))
        if error and text:
            self._errors_said += 1
        repolish = bool(error) != bool(self._status.property("error"))
        self._status.setText(text)
        self._status.setProperty("error", bool(error))
        if repolish:
            self._status.style().unpolish(self._status)
            self._status.style().polish(self._status)
        self._cause = cause if error and cause in self._views else ""
        self._status.set_leads(bool(text) and bool(self._cause))
        self._status.setVisible(bool(text))
        self.footer.set_quiet(quiet)
        if error:
            self.footer.set_elsewhere(False)  # the band over the splitter does not say it
        self.footer.refresh()
        if said:
            self._tell_placer()

    def status(self):
        """What the panel says under its rows, and whether it is an error."""
        return self._status.text(), bool(self._status.property("error"))

    def errors_said(self):
        """How many errors the panel has said: one said again counts again, though its words stay the same."""
        return self._errors_said

    def _tell_placer(self):
        if self.placer is not None:
            self.placer.said(self)

    def set_split(self, text, reason=""):
        """Say the split proposed for this panel (shown while it is edited); "" when it has none."""
        self._split_text = text
        self.split_button.setText(text)
        self.split_button.setToolTip(reason)
        self.split_button.setAccessibleName(text)
        self.split_button.setVisible(bool(text) and self._editing())

    def set_resettable(self, resettable):
        """Offer « Reset all » (a filter on the layers of the panel, or a choice of its rows to take back)."""
        if bool(resettable) != self._resettable:
            self._resettable = bool(resettable)
            self.reset_button.setVisible(self._resettable and not self._editing() and bool(self._rows))
            self.footer.refresh()
            self._tell_placer()

    def resettable(self):
        return self._resettable

    def set_busy(self, busy):
        self.reset_button.setEnabled(not busy)
        self.add_widget.setEnabled(not busy)
        self.split_button.setEnabled(not busy)
        self.starters.setEnabled(not busy)
        self.keys.setEnabled(not busy)
        self.actions.set_busy(busy)
        self.values.setEnabled(not busy)
        self._tell_placer()  # the controls shown elsewhere are not children of ``values``: they follow it there

    def control(self, row_id):
        return self._views[row_id][1]

    def set_editor(self, row_id, form):
        """Keep a settings form with its row while the use-time control is refreshed or moved."""
        if form is None:
            previous = self._forms.pop(row_id, None)
            if previous is not None:
                previous.hide()
                previous.setParent(self)
            if not self._forms:
                self._open_form = None  # the next session starts folded again
            if row_id in self._views:
                self.control(row_id).show()
        else:
            self._forms[row_id] = form
            guard_input_wheel(form, lists=True)
            self._attach_editor(row_id)
        self._aligner.reset()

    def _unfolded(self):
        """The row whose settings are shown while the panel is edited: the one chosen, else the only one."""
        if self._open_form is None:
            return next(iter(self._forms)) if len(self._forms) == 1 and len(self._views) == 1 else ""
        return self._open_form if self._open_form in self._forms else ""

    def open_form(self, row_id):
        """Unfold the settings of one row of the panel being edited, and fold those of the others: one form at
        a time, so that a panel of nine widgets is nine lines and one form, not nine forms to scroll."""
        row_id = row_id if row_id in self._forms else ""
        if row_id == self._unfolded() and self._open_form is not None:
            return
        self._hold_row(row_id or self._unfolded())  # its name stays under the pointer, the form above it folds
        self._open_form = row_id
        self._configure()
        self._aligner.reset()
        self.form_folded.emit(row_id)

    def toggle_form(self, row_id):
        self.open_form("" if row_id == self._unfolded() else row_id)

    def _style_fold(self, row_id, holder, form, unfolded):
        """The fold button of a row and the line that stands for its folded settings."""
        suffix = row_id.replace(".", "_")
        fold = holder.findChild(QPushButton, "toolButton_module_row_fold_" + suffix)
        if fold is not None:
            tip = _tr("Hide the settings") if unfolded else _tr("Show the settings")
            fold.setEnabled(form is not None)
            if fold.toolTip() != tip:
                fold.setToolTip(tip)
                fold.setAccessibleName(tip)
                if self._icons is not None:
                    self._icons.set_button_icon(fold, FOLD_ICONS[unfolded])
                if fold.icon().isNull():
                    fold.setText("▾" if unfolded else "▸")
        settings = holder.findChild(QLabel, "label_module_row_settings_" + suffix)
        if settings is not None:
            folded = form is not None and not unfolded
            if folded:
                text = form.settings_line() if hasattr(form, "settings_line") else ""
                settings.setText(text)
                settings.setToolTip(text)
            settings.setVisible(folded and bool(settings.text()))

    def _attach_editor(self, row_id):
        form = self._forms.get(row_id)
        if form is None or row_id not in self._views:
            return
        holder = self._views[row_id][3]
        if form.parentWidget() is not holder:
            focused = QApplication.focusWidget()
            if focused is not None and form.isAncestorOf(focused):
                form._parked_focus = focused
            holder.layout().insertWidget(1, form)
        self.control(row_id).hide()
        form.setVisible(row_id == self._unfolded())
        focused = getattr(form, "_parked_focus", None)
        if focused is not None:
            form._parked_focus = None

            def restore_focus():
                try:
                    if self._forms.get(row_id) is form and form.isVisible():
                        focused.setFocus()
                except RuntimeError:  # removed or closed before the queued focus restoration
                    pass
            QTimer.singleShot(0, restore_focus)

    def add_editor(self, form):
        """A new widget's incomplete form stays below the existing rows, in the panel's scroll host."""
        self._body_layout.insertWidget(self._body_layout.indexOf(self.add_widget), form)
        guard_input_wheel(form, lists=True)
        form.show()

    def row_error(self, row_id):
        return self._views[row_id][2]

    def _emit_row(self, row):
        row = _copy(row)
        self._rows[row["id"]] = row
        self._module["rows"] = [_copy(row) if old["id"] == row["id"] else old for old in self._module["rows"]]
        self.changed.emit(_copy(row))

    def _changed(self, row_id, row):
        current = self._rows[row_id]
        updated = dict(row, on=current.get("on", True), icon=current.get("icon", model.DEFAULT_ICON))
        if current.get("collapsed"):
            updated["collapsed"] = True
        # The height given in a session: the control was not built again for it, and holds the row of before.
        updated.pop("height", None)
        if current.get("height"):
            updated["height"] = current["height"]
        if updated.get("chosen") != current.get("chosen"):
            # Another district chosen: the place chosen under it in the same card is not of that one
            for under in choosers.under(updated, [self._rows[key] for key in self._row_order if key in self._rows]):
                if under["chosen"]:
                    self._emit_row(choosers.choose(under))
                    self.control(under["id"]).take_row(self._rows[under["id"]])
        self._emit_row(updated)

    def _turned(self, row_id, row):
        """« List · Card » clicked on the results, or on the card of a feature (``choosers.switched``): the row is
        saved as its other view, as any change of it, and the control of that view takes the place of this one. The
        host reads its layer for it right after (``show_read``)."""
        if row_id not in self._views or row_id not in self._rows:
            return
        self._changed(row_id, row)
        self.set_widgets(self.widgets())  # the row as it stands now: turned, or as before where it could not be saved

    def show_turns(self, beside=None):
        """« List · Card » on the results and the cards that are the only view of their choice, as the panels stand
        now (``_turns``). Its host says it again when another panel changed: a card made beside these results.

        Args:
            beside: The rows of the panel it works with, when its host has them at hand; None: asked of
                ``mate_rows``, once for all its rows and only when one of them is a view (the project is read for it).
        """
        views = [(row_id, row) for row_id, row in self._rows.items()
                 if row_id in self._views and hasattr(self.control(row_id), "set_turns")]
        if not views:
            return
        if beside is None:
            beside = self.mate_rows() if callable(self.mate_rows) else ()
        for row_id, row in views:
            self.control(row_id).set_turns(self._turns(row, beside))

    def show_reads(self):
        """Each spatial filter starts from what the lists of its layer choose, those the panel holds and that are on
        (``shared_choice.lists``), and shows no selector of its own beside them."""
        for row_id in self._rows:
            self._show_reads(row_id)

    def _show_reads(self, row_id):
        control = self.control(row_id) if row_id in self._views else None
        if control is not None and hasattr(control, "set_reads"):
            control.set_reads([other.get("title") or other.get("field") or ""
                               for other in shared_choice.lists(self._rows[row_id], list(self._rows.values()))])

    def _turns(self, row, beside=()):
        """Whether the widget of ``row`` shows « List · Card »: the only view of its choice in this panel and in the
        one beside it (``beside``). Beside the card of the same choice, the results turned would make two cards."""
        if row.get("kind") not in choosers.CARDS:
            return False
        return not any(other.get("id") != row.get("id") and choosers.same_choice(row, other)
                       for other in (*self._rows.values(), *beside))

    def _row_editing(self, row_id):
        editor = getattr(self, "_layout_editor", None)
        return _rows_edited(editor, editor.host_of(row_id)) if editor is not None else self._local_editing

    def _collapsed(self, row_id, collapsed):
        """Keep the fold the user gave a group. A group of QGIS also says its state at its first show, and a row
        being built or edited is unfolded without being asked: neither is a choice, and saving them forgot the
        fold of every count rebuilt in a panel on screen, and wrote the project at the first show of each one."""
        stored = self._rows.get(row_id)
        if (stored is None or self._placing or bool(collapsed) == bool(stored.get("collapsed"))
                or self._row_editing(row_id)):
            return
        self._hold_row(row_id)  # its arrow stays under the pointer
        if self.folds(row_id):
            row = dict(self._rows[row_id])
            row.pop("collapsed", None)
            if collapsed:
                row["collapsed"] = True
            self._emit_row(row)
            self.need_changed.emit(True)

    def folds(self, row_id):
        """Whether the row is in a card, that folds."""
        return model.layout_of(self._module) == "groups" or shows_only(self._rows.get(row_id, {}))

    # --- the height given to a widget in a layout session (core/modules/row_shape.py) ---------------------------

    def _grow(self, row_id, extra=None):
        """Give the control of ``row_id`` the height of its row, or ``extra`` pixels while its foot is pulled."""
        grow = getattr(self.control(row_id), "grow", None)
        if callable(grow):
            row = self._rows.get(row_id, {})
            grow(row_shape.size_of(row) if extra is None and row_shape.grows(row) else extra or 0)

    def _peeking(self, row_id):
        """Whether the grip of ``row_id`` is held: its widget shows, at the height it is given, over its settings."""
        grip = self._grips.get(row_id)
        return grip is not None and not grip.isHidden() and grip.active()

    def _peek(self, row_id):
        if row_id in self._views and row_id in self._forms:
            self.control(row_id).setVisible(self._peeking(row_id))

    def _pulled(self, row_id, moved):
        """The foot of a widget pulled ``moved`` pixels: a chart or a range shows the height it would have; the
        results wait to be let go, they are read again for their lines."""
        row = self._rows.get(row_id)
        if row is not None and row_id in self._views and row_shape.grows(row):
            self._grow(row_id, row_shape.size_of(row_shape.with_height(row, row_shape.size_of(row) + moved)))

    def _let_go(self, row_id, moved):
        row = self._rows.get(row_id)
        if row is None:
            return
        if row.get("kind") == "results":
            from .results_control import LINE
            size = row_shape.size_of(row) + int(round(moved / LINE))
        else:
            size = row_shape.size_of(row) + moved
        self._ask_height(row_id, size=size)

    def _step(self, row_id, steps):
        """An arrow on the grip of ``row_id``: a chart or a range shows the height it would have at once, and the
        session keeps it once the arrows rest: one save, one step of its history, for a key held down."""
        row = self._stepped.get(row_id) or self._rows.get(row_id)
        shown = row_shape.resized(row, steps) if row is not None else None
        if shown is None:
            return
        self._stepped[row_id] = shown
        if row_shape.grows(shown):
            self._grow(row_id, row_shape.size_of(shown))
        self._step_timer.start()

    def rest_steps(self):
        """The steps the arrows of a grip wait to make (``_step``), made now: Done, Discard, Undo and Redo of the
        session come after them. Left to the timer, one was lost when the session ended first, and another one was
        made on the state Undo had put back."""
        self._step_timer.stop()
        self._steps_rest()

    def drop_steps(self):
        """The steps the arrows of a grip wait to make, forgotten: Discard, the panel gone, another project. The
        widgets show their own height again."""
        self._step_timer.stop()
        stepped, self._stepped = self._stepped, {}
        for row_id in stepped:
            if row_id in self._views:
                self._grow(row_id)

    def _steps_rest(self):
        stepped, self._stepped = self._stepped, {}
        for row_id, shown in stepped.items():
            if row_id in self._views:
                self._ask_height(row_id, size=row_shape.size_of(shown))

    def _ask_height(self, row_id, size=None, steps=0):
        """The layout session keeps the height asked for (one step of its history), or the widget shows its own
        again."""
        editor = getattr(self, "_layout_editor", None)
        if editor is None or not editor.size_row(row_id, size=size, steps=steps):
            if row_id in self._views:
                self._grow(row_id)

    def _toggled(self, row_id, on):
        control = self.control(row_id)
        if hasattr(control, "flush"):
            control.flush()
        row = dict(self._rows[row_id], on=on)
        if hasattr(control, "widget"):
            control.widget["on"] = on
            control.applied["on"] = on
        control.setEnabled(on)
        self._emit_row(row)
        self.show_reads()  # a list turned off is read by no spatial filter

    def _make_view(self, row):
        row_id = row["id"]
        suffix = row_id.replace(".", "_")
        button = KeyedButton(self.keys)
        button.setObjectName(ROW_BUTTON_PREFIX + suffix)
        button.setCheckable(True)
        button.setFlat(True)
        button.setFixedSize(32, 32)
        button.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        holder = RowCard(self.values)
        holder.setObjectName("groupBox_module_row_" + suffix)
        if hasattr(holder, "setSaveCollapsedState"):
            holder.setSaveCollapsedState(False)  # Collapse belongs to the project, not global QGIS settings.
        if hasattr(holder, "collapsedStateChanged"):
            fit_group(holder)  # Size and tint the native disclosure button before QGIS lays out the title.
            holder.collapsedStateChanged.connect(lambda value, key=row_id: self._collapsed(key, value))
        holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        heading = QHBoxLayout()
        title = QLabel(str(row.get("title") or row.get("field") or row.get("layer_name") or ""), holder)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setProperty("fm_row_name", True)  # drawn as the title of a group (mockup.qss)
        title.setWordWrap(True)
        title.setMinimumWidth(0)
        title_policy = title.sizePolicy()
        title_policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        title.setSizePolicy(title_policy)
        title.setVisible(bool(title.text()))
        heading.addWidget(title, 1)
        tools = QWidget(holder)
        tools.setObjectName("widget_module_row_tools")
        tools.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        buttons = QHBoxLayout(tools)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(2)
        for command, text, tip in (("fold", "▸", "Show the settings"), ("up", "↑", "Move up"),
                                   ("down", "↓", "Move down"), ("edit", "⋯", "Edit widget"),
                                   ("remove", "×", "Remove widget")):
            action = QPushButton(text, tools)
            action.setObjectName("toolButton_module_row_" + command + "_" + suffix)
            action.setToolTip(_tr(tip))
            action.setAccessibleName(_tr(tip))
            action.setFixedWidth(26)
            if self._icons is not None and command != "edit":
                filename = {"up": "layout_up.svg", "down": "layout_down.svg", "fold": FOLD_ICONS[False],
                            "edit": "layout_edit.svg", "remove": "layout_remove.svg"}[command]
                self._icons.set_button_icon(action, filename)
                if not action.icon().isNull():
                    action.setText("")
            if command == "fold":
                action.clicked.connect(lambda _checked=False: self.toggle_form(row_id))
            else:
                action.clicked.connect(lambda _checked=False, cmd="options" if command == "edit" else command:
                                       self.widget_command.emit(cmd, row_id))
            if command == "edit":
                action.setEnabled(kinds.get(row.get("kind")) is not None)
            buttons.addWidget(action)
        tools.setVisible(self._editing())
        heading.addStretch(1)
        heading.addWidget(tools, 0, Qt.AlignmentFlag.AlignRight)
        column.addLayout(heading)
        control = row_controls.build(row, holder)
        control.setObjectName(("widget_module_row_" if kinds.get(row.get("kind")) else "label_module_row_") + suffix)
        column.addWidget(control)
        error = QLabel(holder)
        error.setObjectName("label_module_error_" + suffix)
        error.setTextFormat(Qt.TextFormat.PlainText)
        error.setWordWrap(True)
        error.hide()
        column.addWidget(error)
        # What an edited row says of its settings while they are folded: its kind, its layer, its field.
        settings = QLabel(holder)
        settings.setObjectName("label_module_row_settings_" + suffix)
        settings.setTextFormat(Qt.TextFormat.PlainText)
        settings.setProperty("fm_muted", True)
        settings.setMinimumWidth(0)
        settings_policy = settings.sizePolicy()
        settings_policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
        settings.setSizePolicy(settings_policy)
        settings.hide()
        column.addWidget(settings)
        grip = self._grips[row_id] = HeightGrip(holder)
        grip.setObjectName("widget_module_row_height_grip_" + suffix)
        grip.hide()
        grip.dragged.connect(lambda moved, key=row_id: self._pulled(key, moved))
        grip.dropped.connect(lambda moved, key=row_id: self._let_go(key, moved))
        grip.stepped.connect(lambda steps, key=row_id: self._step(key, steps))
        grip.peeked.connect(lambda key=row_id: self._peek(key))
        column.addWidget(grip)
        if kinds.get(row.get("kind")) is not None:
            control.changed.connect(lambda value, key=row_id: self._changed(key, value))
            if hasattr(control, "picked_changed"):
                control.chart.set_picked(row.get("applied_pick"))  # the choice Filtrer applied, shown as chosen
                control.picked_changed.connect(lambda _picked, key=row_id: self.picks_changed.emit(key))
            if hasattr(control, "asked"):
                control.asked.connect(lambda chosen, name, key=row_id: self.feature_asked.emit(key, chosen, name))
                control.sorted.connect(lambda value, key=row_id: self._changed(key, value))
            if hasattr(control, "turned"):
                control.turned.connect(lambda value, key=row_id: self._turned(key, value))
            if hasattr(control, "validity_changed"):
                control.validity_changed.connect(lambda _valid: self.validity_changed.emit())
        button.toggled.connect(lambda on, key=row_id: self._toggled(key, on))
        for handle in (button, holder, title):
            self._row_drag.watch(handle, row_id)
        guard_input_wheel(holder, lists=True)
        return button, control, error, holder

    def _drop_view(self, row_id):
        button, control, error, holder = self._views.pop(row_id)
        grip = self._grips.pop(row_id, None)
        if grip is not None:
            grip.blockSignals(True)  # hidden with its row while it is held: nothing to give back to a row gone
        form = self._forms.get(row_id)
        if form is not None:
            focused = QApplication.focusWidget()
            if focused is not None and form.isAncestorOf(focused):
                form._parked_focus = focused
            form.hide()
            form.setParent(self)  # holder is retired below; its form survives its own saved refresh
        button.blockSignals(True)
        control.blockSignals(True)
        for name in ("_timer", "_targets_timer", "_layers_timer"):  # what a row gone still waited to say
            timer = getattr(control, name, None)
            if timer is not None:
                timer.stop()
        self._keys.removeWidget(button)
        self._values.removeWidget(holder)
        button.hide()
        holder.hide()
        button.deleteLater()
        holder.deleteLater()

    def set_widgets(self, rows):
        editor = getattr(self, "_layout_editor", None)
        managed = (editor is not None and not editor.closed and not editor.restoring
                   and not editor._updating_modules and not editor._project_changing)
        if managed:
            editor.before_modules_change()
        try:
            with self._anchor.steady():
                self._set_widgets(rows)
        finally:
            if managed:
                editor.modules_changed()
            if self.placer is not None:
                self.placer.placed(self)

    def _set_widgets(self, rows):
        order = tuple(row["id"] for row in rows)
        availability = tuple(self.layer_resolver is None or kinds.get(row.get("kind")) is None
                             or self.layer_resolver(row) is not None for row in rows)
        if (order == self._row_order and availability == self._availability
                and list(rows) == [self._rows.get(row_id) for row_id in order]
                and not any(_of_another_kind(self.control(row["id"]), row) for row in rows if row["id"] in self._views)):
            return  # Keep layouts intact during metadata refreshes and Qt show/reparent passes.
        others = order != self._row_order
        self._row_order, self._availability = order, availability
        self._placing = True  # a group shown here says a state that _style_rows has not given it yet
        try:
            self._place_widgets(rows)
        finally:
            self._placing = False
        if others:
            self.need_changed.emit(False)

    def _place_widgets(self, rows):
        wanted = {row["id"]: row for row in rows}
        dropped = []
        for row_id in self._views:
            incoming, control = wanted.get(row_id), self.control(row_id)
            if incoming is None or _of_another_kind(control, incoming):
                dropped.append(row_id)  # the results made a card (``_turned``): another control, for the same row
            elif _takes(control, incoming, self._rows.get(row_id)):
                control.take_row(incoming)
            elif (incoming != self._rows.get(row_id) and incoming != getattr(control, "applied", None)
                    and not _same_chart(incoming, self._rows.get(row_id))
                    and not _resized(incoming, self._rows.get(row_id))):
                dropped.append(row_id)
        self.cards.part_of(dropped)  # a control goes with its own card
        for row_id in dropped:
            self._drop_view(row_id)
        self._rows = _copy(wanted)
        # Spacers of the old order belong to the aligner; remove them before rebuilding that order.
        while self._keys.count():
            self._keys.takeAt(0)
        while self._values.count():
            self._values.takeAt(0)
        keyed = model.keyed(rows)
        for row in rows:
            row_id = row["id"]
            if row_id not in self._views:
                self._views[row_id] = self._make_view(row)
                # Before its stage: beside a list, a stage unchecks nothing of what the row chose by itself (review
                # of 22/12/2026: a filter edited in its form lost its own choice, saved empty)
                self._show_reads(row_id)
                self._stage_row(row_id)
                self._step_icons(self._views[row_id][1])
            button, control, error, holder = self._views[row_id]
            self._attach_editor(row_id)
            self._grow(row_id)
            known = kinds.get(row.get("kind"))
            button.blockSignals(True)
            button.setChecked(bool(row.get("on", True)))
            button.blockSignals(False)
            button.setToolTip(str(row.get("title") or row.get("field") or row.get("layer_name") or ""))
            if self._icons is not None:
                self._icons.set_button_icon(button, model.row_icon(row))
            available = self.layer_resolver is None or known is None or self.layer_resolver(row) is not None
            button.setEnabled(known is not None and available)
            control.setEnabled(known is not None and available and bool(row.get("on", True)))
            if not available:
                from qgis.PyQt.QtCore import QCoreApplication
                self.set_error(row_id, QCoreApplication.translate("AgentChat", "Its layer is no longer in the project."))
            else:
                self.set_error(row_id, self._notes.get(row_id, ""))
            self._keys.addSpacing(0)
            self._keys.addWidget(button, 0, Qt.AlignmentFlag.AlignHCenter)
            self._values.addWidget(holder)
            # Most widgets have no button (the layout editor and the panels window read the property).
            button.setProperty("fm_keyless", row_id not in keyed)
            button.setVisible(row_id in keyed)
            holder.show()
        self.show_turns()
        self.show_reads()
        self._aligner._pairs = [(view[0], view[3]) for view in self._views.values()]
        self._aligner._top_spacer()
        self._aligner.reset()
        self.apply_row_layout(force=True)
        self._configure()
        self._look_timer.start()

    def set_stages(self, stages):
        """Hand each spatial filter the source as it was before its step in the last pass (None: no pass).

        Args:
            stages: ``{row id: the subset its source had just before its step}``; None or empty without a pass.
        """
        self._stages = dict(stages or {})
        self._stage_layers = {row_id: self._rows.get(row_id, {}).get("layer_id") for row_id in self._stages}
        for row_id in self._views:
            self._stage_row(row_id)

    def set_notes(self, notes):
        """Say on each row what the last pass did with its filter, in the words given (None or {}: nothing).

        A row whose layer is gone keeps saying so.
        """
        self._notes = dict(notes or {})
        for row_id in self._views:
            row = self._rows.get(row_id, {})
            if (self.layer_resolver is None or kinds.get(row.get("kind")) is None
                    or self.layer_resolver(row) is not None):
                self.set_error(row_id, self._notes.get(row_id, ""))

    def _stage_row(self, row_id):
        if row_id in self._stages and self._stage_layers.get(row_id) != self._rows.get(row_id, {}).get("layer_id"):
            del self._stages[row_id]  # the row reads another layer now: what the first one held says nothing of it
        set_stage = getattr(self.control(row_id), "set_stage", None)
        if callable(set_stage):
            set_stage(self._stages.get(row_id))

    def set_error(self, row_id, text):
        if row_id in self._views:
            label = self.row_error(row_id)
            label.setText(text)
            label.setVisible(bool(text) and not label.parentWidget().property("collapsed"))
            self._aligner.reset()

    def set_value(self, row_id, value):
        if row_id in self._views and hasattr(self.control(row_id), "set_value"):
            self.control(row_id).set_value(value)

    def set_figure(self, row_id, figure):
        """The number of a widget on what the other choices leave, and on its whole layer (``facet_rows.Figure``)."""
        if row_id in self._views and hasattr(self.control(row_id), "set_figure"):
            self.control(row_id).set_figure(figure)

    def set_counts(self, row_id, counts):
        """How many features each value of a list still gives, in their order."""
        if row_id in self._views and hasattr(self.control(row_id), "set_counts"):
            self.control(row_id).set_counts(counts)

    def show_read(self, row_id, method, *values):
        """What the host read for a widget that chooses one feature or shows it (``set_options``, ``set_dates``,
        ``set_record``, ``set_results``, or ``set_unread``)."""
        if row_id in self._views and hasattr(self.control(row_id), method):
            getattr(self.control(row_id), method)(*values)
            if hasattr(self.control(row_id), "counted"):
                holder, row = self._views[row_id][3], self._rows[row_id]
                layer = self.layer_resolver(row) if self.layer_resolver is not None else None
                holder.say_layer(self._tag(row_id, layer_name(layer, row), holder.title()), layer_icon(layer))
            self._aligner.reset()

    def _tag(self, row_id, name, title):
        """What the right of a card says: its layer, when its title does not; before it, how many features the results
        list (« 20 Places »)."""
        counted = getattr(self.control(row_id), "counted", None)
        count = counted() if callable(counted) else ""
        return " ".join(part for part in (count, name if count or name != title else "") if part)

    def set_bars(self, row_id, bars):
        if row_id in self._views and hasattr(self.control(row_id), "set_bars"):
            self.control(row_id).set_bars(bars)
            self._aligner.reset()

    def set_colors(self, row_id, colors):
        """The colours the map draws the bars of a chart or the values of a list with, in their order."""
        if row_id in self._views and hasattr(self.control(row_id), "set_colors"):
            self.control(row_id).set_colors(colors)

    def set_statistics(self, row_id, shown):
        """What the summary widget ``row_id`` shows (``SummaryControl.set_statistics``)."""
        if row_id in self._views and hasattr(self.control(row_id), "set_statistics"):
            self.control(row_id).set_statistics(shown)
            self._aligner.reset()

    def set_selection(self, row_id, counts=None, note=""):
        if row_id in self._views:
            self.control(row_id).set_selection(counts, note)
            self._aligner.reset()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        area = cue_area(self)  # shades at the edges beyond which there is more, wherever the panel is shown
        if area is not None:
            area.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Tab goes to what the panel holds, not to its frame
        self.refresh_look()
        self.shown.emit()

    def _step_icons(self, control):
        """The icons of the buttons a row control holds (the previous and next of a spatial filter), from the theme;
        their arrow characters stay where no icon is found."""
        if self._icons is None:
            return
        for button in control.findChildren(QPushButton):
            filename = STEP_ICONS.get(button.objectName())
            if filename is not None:
                self._icons.set_button_icon(button, filename)
                if not button.icon().isNull():
                    button.setText("")

    def refresh_look(self):
        # Detached tabs are no longer descendants of the dock: its global icon scan cannot reach their buttons.
        if self._icons is not None:
            for row_id, view in self._views.items():
                row = self._rows[row_id]
                self._icons.set_button_icon(view[0], model.row_icon(row))
                self._step_icons(view[1])
            self.actions.refresh_icons()
            self._icons.set_button_icon(self.reset_button, "reset_properties.png")
            if not self.reset_button.icon().isNull():
                self.reset_button.setText("")
        dock = getattr(self._icons, "dockwidget", None)
        reference = getattr(dock, "widget_filtering_keys", None)
        if reference is not None:
            self.keys.setFixedWidth(reference.width())
        button = getattr(dock, "pushButton_checkable_filtering_auto_current_layer", None)
        if button is not None:
            for view in self._views.values():
                view[0].setMinimumSize(button.minimumSize())
                view[0].setMaximumSize(button.maximumSize())
                view[0].setIconSize(button.iconSize())
                view[0].setSizePolicy(button.sizePolicy())
                for tool in view[3].findChildren(QPushButton):
                    if tool.objectName().startswith("toolButton_module_row_"):
                        tool.setFixedSize(button.height(), button.height())
            self.reset_button.setFixedSize(button.height(), button.height())
        if dock is not None:
            from ..styles.mockup_design import content_font
            self.setFont(content_font(dock))
        values = getattr(getattr(self._icons, "dockwidget", None), "verticalLayout_filtering_values", None)
        if values is not None:
            self._values.setSpacing(values.spacing())
        self.apply_row_layout(self._row_layout_mode)

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange) and hasattr(self, "_look_timer"):
            self._look_timer.start()  # the icon manager finishes changing its theme after the stylesheet's event
