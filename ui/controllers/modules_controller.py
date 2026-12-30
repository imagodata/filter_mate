"""Project tabs in the dock; their edits are saved without applying filters."""
import logging
import time

from qgis.core import QgsApplication, QgsFeedback, QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, Qt, QTimer
from qgis.PyQt.QtGui import QCursor
from qgis.PyQt.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QVBoxLayout, QWidget, QWidgetAction

from ...adapters.modules import store
from ...infrastructure.wording import labelled
from ...core.modules import (choosers, duo_links, duos, icon_choice, model, roles, row_shape, similar_objects,
                             split)
from ...core.modules.apply_plan import follows, last_spatial, settings
from ...core.modules.clicked_object import CLICKED_OBJECT, SHOWN as OBJECT_SHOWN
from ...core.modules.similar_objects import CHOICES as ALIKE_CHOICES, SHOWN as ALIKE_SHOWN, SIMILAR_OBJECTS
from ...core.modules.cloud_cut import CLOUD_CUT
from ...core.modules.criteria import criteria
from ...core.modules.errors import WidgetError
from ...core.modules import agent_ask, shared_choice
from ...core.modules.spatial import chooses, form_targets, takes_over
from ...core.modules.widget_types import pick_criterion, pick_refusal
from ..layout.section_registry import REGISTRY, Section
from ..layout.action_context import MODULE_ACTIONS, take_module_action
from .link_undo import offer as offer_link_undo
from ..widgets.module_tab import ModuleTab
from ..widgets.row_controls import APPLY_DELAY_MS
from ..widgets.section_rail import RAIL_HEIGHT
from ..widgets.tab_chain import opener
from ..widgets.wheel_guard import forget_use

logger = logging.getLogger("FilterMate.Modules")
# A panel that applies by itself (``auto``) and finds FilterMate busy asks again after this pause (ms).
AUTO_RETRY_MS = 500
# Its passes refused in a row because FilterMate had not read a layer yet or was busy: then it says to click Filter.
AUTO_TRIES = 5


def _tr(text):
    return QCoreApplication.translate("Modules", text)


def menu_label(command, place=None):
    """The text of a command of the menu of a panel. « Move to the top / bottom » is « Role ▸ » since lot 3 of the
    proposal of 21/12/2026 (ui/controllers/role_menu.py); ``place`` is kept for the callers of before."""
    return {"configure": _tr("Configure"), "duplicate": _tr("Duplicate panel"), "rename": _tr("Rename…"),
            "delete": _tr("Delete this panel"), "split": _tr("Split into panels…")}[command]


class _Refused(Exception):
    """What a dialog asked cannot be done now, and the reason was already said: the dialog stays open."""


def _edits_widget(editor):
    return editor.objectName() == "dialog_module_widget_editor"


def _row_ids(module):
    return {row["id"] for row in module["rows"]}


def _queue(queue, names, value):
    """``names`` in ``queue`` (an ordered dict of passes), each with ``value(name)``, the first one before the others:
    it keeps its place when it waits already, and one of the others goes to the end only when it waits before it.

    The panel a widget left, or that lost one, takes it back before the one it went to writes it: put at the end each
    time, the panel left by a move and then losing another widget in the same session passed after the one it went to,
    which then lost the widget given (third review of the follow-ups of #162)."""
    first = names[0]
    queue[first] = value(first)
    for name in names[1:]:
        given = value(name)  # from what it holds before it moves
        if name not in queue or list(queue).index(name) < list(queue).index(first):
            queue.pop(name, None)
        queue[name] = given


class ModulesController(QObject):
    def __init__(self, dock, driver):
        super().__init__(dock)
        self._dock, self._driver = dock, driver
        self._tabs, self._menus, self._rendered = {}, [], {}
        self._editors = []
        self._generation, self._loading, self._closed = 0, False, False
        self._read_once = None  # the panels of the project while refresh_status says them all (modules)
        self._view = None  # the row of tabs and the band (ui/layout/duo_view.py), set below
        # The panels whose role changed while the layout was edited: their tab follows once the session is over
        self._role_waits, self._role_editor = set(), None
        self._feedback = None
        self._confirming = None  # the panel whose question on large targets is open (_confirm_filter)
        self._pass = None  # the PanelPass under way (adapters/modules/panel_pass.py): the panel is busy meanwhile
        self._stages = {}  # panel id -> {row id: the subset its source had just before its step}, in memory only
        self._handing_stages = None  # the panel whose stages are being handed to its rows right after its pass
        self._active = None
        self._told = {}  # module id: (what it was told, until when), over its status (``tell``)
        self._syncing_actions = False
        self._needs_select = False
        self._action_timer = QTimer(self)
        self._action_timer.setSingleShot(True)
        self._action_timer.setInterval(0)
        self._action_timer.timeout.connect(self._sync_actions)
        # The panels that apply by themselves (``auto``): a choice that changes what they write asks for their
        # pass, started once the controls are read and the operation under way is over (``_auto_apply``).
        # The panels whose pass is asked, in the order they asked it; with the steps of the passes one gesture asks
        # of several panels ({panel: operation id}, ``DuoActions.asked``), None for a pass alone
        self._auto = {}
        # The passes a split, a merge or a move asked in an editing session, by panel, with what lets it start at its
        # end, one is enough: a panel still there (its id: those the split made; the panel itself), or a widget the
        # split took from it, that it had when the session began and Undo did not give back: ``(its id, the settings of
        # the panel then)``. Another one has its id: ``(None, those settings)``, that the panel no longer has
        # (``_rows_changed``)
        self._deferred = {}
        # panel id -> [(the panel as it was, its entry)] of those deleted in a session of every panel while their pass
        # waited there: its Undo gives one back with its pass; another panel given its id takes none (``_found_again``)
        self._gone = {}
        # The panels whose pass a move or a split asked out of a session (``ask_moved``): a session opened before it
        # starts makes it wait for its end, where the pass of a choice is dropped (``_auto_apply``)
        self._owed = set()
        # The panels whose pass a call of the agent asked (``hold``): it waits in ``_auto`` for the end of the turn,
        # whose record then holds it (``release_turn``, ``adapters/agent/turn_checkpoint.py``; Simon, 24/12/2026)
        self._turn_held = set()
        self._turn_open = False  # between ``begin_turn`` and ``release_turn``: only then is a pass held
        # The panels whose pass, of those asked, a call of the agent asked last: it filters no layer the user protected
        # from it (``PanelPass``), where the user filters any. Each ask says whose it is (``_let_go``: the user's)
        self._by_agent = set()
        self._agent_run = None  # the panel whose pass under way, or last started by itself, was one of those
        self._owed_run = None  # the panel whose pass under way was owed: asked again, it stays owed (``_pass_done``)
        self._held = {}  # panel id -> {row id: row} changed while an operation ran: saved when it is over
        self._held_picks = {}  # panel id -> the charts clicked while an operation ran: they keep the choice they show
        self._slow = {}  # panel id -> (target names, settings) of a choice not applied by itself: Filter applies it
        self._tries = {}  # panel id -> its automatic passes refused in a row (``AUTO_TRIES``)
        # The panels whose pass follows that of the other panel of their duo, asked with it (``_followers``): run even
        # when their own choice did not change
        self._following = set()
        self._focus = None  # the field the keyboard was in when an operation started: it has the focus back after it
        self._focus_from = (False, None)  # that operation: by itself or not, and the panel the bar served then
        self._giving_back = False  # it has it back now: nobody opens its section, the bar stays with the one it serves
        self._drawing = False  # the tabs draw saved descriptions (``_sync``): what their rows say meanwhile is no choice
        self._auto_timer = QTimer(self)
        self._auto_timer.setSingleShot(True)
        self._auto_timer.timeout.connect(self._auto_apply)
        from .panel_duos import DuoActions
        self._duos = DuoActions(self)  # the buttons of the bar, for both panels of a duo
        from .ready_duos import ReadyDuos
        self.ready = ReadyDuos(self)  # « + »: the duos read in the links of the project
        from .panel_twins import PanelTwins
        self.twins = PanelTwins(self)  # two panels of one title in one stack: merged, or both kept
        from .panel_actions import PanelActions
        from .panel_facets import PanelFacets
        self._facets = PanelFacets(self)  # what the choices of the panels leave: their figures, the links Filter writes
        driver.facets = self._facets
        driver.shares = lambda host_id: host_id[len("module_"):] in self._tabs  # one choice for all the panels
        self._passes = 0  # started since the dock opened
        self._margin = PanelActions(self)  # the margin of the upper panels: what they do on the map
        from .choice_follower import ChoiceFollower
        self._follower = ChoiceFollower(self)  # the active layer, EXPLORING and FILTERING follow what is chosen
        driver.worked.connect(self._follower.chosen)
        self._beside = None  # (the mate of the panel that filters, the choices its charts showed): given back after
        self._application = QApplication.instance()
        self._application.focusChanged.connect(self._focus_changed)
        self._project = QgsProject.instance()
        from .module_editors import ModuleEditors
        self._inline = ModuleEditors(self)
        self._project.cleared.connect(self._cleared)
        self._project.readProject.connect(self.reload)
        for name in ("layersAdded", "layersRemoved"):
            signal = getattr(self._project, name, None)
            if signal is not None:
                signal.connect(self._inline_layers_changed)
        driver.layer_changed.connect(self._layer_changed)
        dock._fm_sections.on_reordered = self.reorder
        self.create_button = dock._fm_sections.bottom_rail.add_action("+", _tr("Add panels"))
        self.create_button.setObjectName("pushButton_module_create")
        self.create_button.setFixedSize(RAIL_HEIGHT, RAIL_HEIGHT)
        from .create_menu import CreateMenu
        self.create_menu = CreateMenu(self)
        self.create_button.clicked.connect(lambda: self.open_create(self.create_button))
        self._view, self._criteria = getattr(dock._fm_sections, "view", None), None
        if self._view is not None:
            from .panel_criteria import PanelCriteria
            criteria = self._criteria = PanelCriteria(self)
            self._view.set_panels(criteria, self.create_button, self.link, open_at=self.open_create)
            self._view.on_explorer = self._explorer_chosen
            band = getattr(self._view, "band", None)
            if callable(getattr(band, "set_unfilter", None)):  # replaces the one of a controller gone: no signal left
                band.set_unfilter(lambda: criteria.unfilter(self._view.said()),
                                  lambda layer_id: criteria.unfilter_layer(self._view.said(), layer_id))
        self.reload()
        self._status_timer = QTimer(self)
        self._status_timer.setInterval(500)
        self._status_timer.timeout.connect(self.refresh_status)
        self._status_timer.start()

    def modules(self):
        modules = store.read_modules() if self._read_once is None else self._read_once
        # Each panel filters by itself as « Filter directly » of the dock says: one truth, whatever it was given
        return store.with_direct(modules, store.direct(modules=modules))

    def _inline_layers_changed(self, *_args):
        if not self._closed and not self._loading:
            self._inline.layers_changed()

    def _layer_changed(self, layer_id):
        for tab in list(self._tabs.values()):
            for row in tab.widgets():
                if row.get("kind") == "spatial" and row.get("layer_id") == layer_id:
                    refill = getattr(tab.control(row["id"]), "refill", None)
                    if callable(refill):
                        refill()
        self.refresh_status()

    def tab(self, module_id):
        return self._tabs.get(module_id)

    def shown(self):
        """Whether the user sees a panel of widgets, in the dock, a panel of QGIS or the window of panels (whose zones
        borrow the widgets: the panel itself is hidden then)."""
        return any(tab.isVisible() or any(view[1].isVisible() for view in tab._views.values())
                   for tab in self._tabs.values())

    def choice_host(self, layer, group="", count=None):
        """The panel above FILTERING what EXPLORING and FILTERING hold of ``layer`` was chosen in, "" for none
        (``ChoiceFollower.given_by``): Filter of FILTERING under that panel filters by its choice. ``group`` and
        ``count``: the group of EXPLORING that chooses and how many features, when they are known."""
        return "" if self._closed or layer is None else self._follower.given_by(layer, group, count)

    def _choices(self, host_id, layer_id, layers=None):
        """``(layers, choices, passing choices)``: what the widgets of the panel ``host_id`` and of the panels that
        choose with it (its mate, the tabs that share their choices) choose on ``layers``, each as ``(panel, widget,
        what it chooses)``, in one order whatever that of the panels. ``layers``: ``layer_id`` and the layers links
        lead to it from, as the panels were last read, when they are not given.

        Given, nothing is read: the panels ask while they are being read (``PanelFacets._applied`` →
        ``NativeDuo.left_by``), and reading them there read them again, a hundred times over (fourth review of
        20/12/2026)."""
        criteria = getattr(self._view, "criteria", None)
        if self._closed or criteria is None or not host_id or not layer_id:
            return (), (), ()
        driver = self._driver
        chosen = criteria.chosen(driver._together(host_id))
        if layers is None:
            facets, others = getattr(driver, "facets", None), {row_layer for row_layer, _words, _passes in chosen.values()}
            reading = facets and facets.known(host_id)
            if facets and (reading is None or not all(map(reading.covers, {layer_id, *others} - {""}))):
                reading = facets.of(host_id)  # or it was read before a widget was put
            joined = getattr(reading, "joined", None)
            layers = {layer_id, *(other for other in others if other and callable(joined) and joined(other, layer_id))}
        layers = tuple(sorted(layers))
        found = sorted((passes, host, row_id, words) for (host, row_id), (row_layer, words, passes) in chosen.items()
                       if words and row_layer in layers)
        return (layers, tuple(entry[1:] for entry in found if not entry[0]),
                tuple(entry[1:] for entry in found if entry[0]))

    def choice_said(self, host_id, layer_id, layers=None):
        """What the panel ``host_id`` and those that choose with it choose on ``layer_id`` or on a layer links lead
        to it from (``_choices``): the choice a filter of FILTERING is made from, told from another one made since
        (``NativeDuo.left_by``, ``choice_still``, ``choice_new``). Empty when none of them chooses there anything
        that stays: a choice that passes (a chart over the extent of the map) is not one a filter is known by."""
        said = self._choices(host_id, layer_id, layers)
        return said if said[1] else ()

    def choice_still(self, said, host_id, layer_id):
        """Whether the panel ``host_id`` and those that choose with it choose now on ``layer_id`` what they chose
        then (``said``, from ``choice_said``), the choices that pass aside. Read again as a whole, on the layers of
        then: a widget added since that chooses there, one taken away that chose count as another choice; one that
        chooses nothing, added or taken away, does not (third review of 20/12/2026: the first was never compared,
        the second always told as a change)."""
        return bool(said) and self.choice_said(host_id, layer_id, said[0])[:2] == tuple(said[:2])

    def choice_new(self, said, host_id, layer_id):
        """Whether they choose now something they did not choose then: another bar, another value, a widget that
        chose nothing. Not when choices were only taken back, whatever the other widgets still choose (the cross of
        a criterion in the band, a bar clicked again): the filter made from them stays, « its cross takes the choice
        back, the filter stays » (``check_choice_follow``; fourth review of 20/12/2026: it stayed only when nothing
        else chose)."""
        if not said:
            return False
        _layers, stay, passing = self._choices(host_id, layer_id, said[0])
        known = {*said[1], *said[2]}
        return any(entry not in known for entry in (*stay, *passing))

    def _take_map(self):
        """The user chose or filtered in a panel: EXPLORING leaves its selection alone (``NativeDuo.selects``)."""
        native = getattr(self._dock, "_fm_native", None)
        if native is not None:
            native.leave_map()

    def leave_preview(self, module_id):
        """EXPLORING previews a point cloud in its very filter: the preview is taken back before a panel filters or
        unfilters that cloud (a deletion too), or the panel would keep it as a filter of the user, and the end of the
        preview would put back the filter of a panel taken away."""
        coverage = getattr(getattr(self._dock, "_controller_integration", None), "coverage_controller", None)
        leave = getattr(coverage, "leave_preview", None)
        module = next((item for item in self.modules() if item["id"] == module_id), None)
        if callable(leave) and module is not None:
            leave({row.get("layer_id") for row in module["rows"]} | set(module.get("applied") or ()))

    def active_id(self):
        if self._closed or self._loading or self._active not in self._tabs:
            return None
        sections = self._dock._fm_sections
        shown = getattr(sections, "is_open", None)
        key = model.section_key(self._active)
        if self._in_window(key):
            return None  # sent there since it took the bar: the banner of the window has its buttons
        if key in getattr(sections, "detached", ()):
            return self._active if self._tabs[self._active].isVisible() else None
        if callable(shown) and not shown(key) and key not in self._served():
            return None
        return self._active

    def _in_window(self, key):
        """The panel of the section ``key`` is in the panels window, or shows there already while it is being put in
        it: its Filter, Unfilter, Undo and Redo are those of the banner of the window (ui/layout/panels_banner.py)."""
        panels = getattr(self._dock, "_fm_panels", None)
        inside = getattr(panels, "in_window", None)
        if callable(inside) and inside(key):
            return True
        window, tab = getattr(panels, "_panels_window", None), self._tabs.get(str(key)[len("module_"):])
        try:
            return window is not None and tab is not None and tab.window() is window
        except RuntimeError:  # gone with its panel, or with the window
            return False

    def _served(self):
        """The panels the bar serves though one is folded, or AGENT over them (ui/layout/duo_view.py)."""
        return self._view.served() if self._view is not None else []

    def owns_actions(self):
        return self.active_id() is not None

    def working(self):
        """A pass, an Unfilter, an Undo or a question of a panel under way: a button of the bar can take nothing now
        (``DuoActions.act``)."""
        return self._feedback is not None or self._confirming is not None or self._duos.running

    def under_agent(self):
        """AGENT is open over the panels the bar serves: Undo and Redo walk its steps and theirs as one history."""
        return self._view is not None and self._view.under_agent() and self.active_id() is not None

    def take_action(self, command):
        taken = take_module_action(self._dock, command)
        if command == "filter" and not taken:  # Filter of FILTERING: by what was just chosen in a panel
            self._driver.select_now()
            return not self._follower.follow_now()
        return taken

    def act(self, module_id, command):
        """A button of the action bar: the panel it serves and the one it opens with act as one
        (``panel_duos.DuoActions``); ``run`` is one panel alone."""
        self._flush_bands()  # the distance just set in the band is in this pass
        return self._duos.act(module_id, command)

    def undo_alone(self, module_id):
        """Undo of the last step of a panel, asked from the history panel (``DuoActions.undo_alone``)."""
        return self._duos.undo_alone(module_id)

    def _flush_bands(self):
        """What was just set in the band (a distance, a relation, once its arrows are let go), or in that of a block of
        the panels window, written now in the spatial filter of its panel."""
        band = getattr(self._view, "band", None)
        if band is not None and hasattr(band, "flush"):
            band.flush()
        self._tell_window("flush_bands")

    def acting(self, module_id):
        """The panels a button of the bar acts on for ``module_id``: itself and the one it opens with, unless one of
        them is edited (``DuoActions.acting``)."""
        return self._duos.acting(module_id)

    def release(self, layer_ids, whole=False, names=None):
        """Unfilter of some layers: the panels served (or ``names``) take back what they wrote on them, in one step
        of their Undo. The ids of the layers they held (``DuoActions.release``)."""
        return self._duos.release(layer_ids, whole, names)

    def marks(self):
        """The last step of each panel, for ``together_since``."""
        return self._duos.marks()

    def together_since(self, marks, also=None):
        """The steps made since ``marks`` are those of one click: one step of Undo (``DuoActions.together_since``)."""
        self._duos.together_since(marks, also)

    def ready_with(self, key, op_id):
        """Whether the panels can follow Undo or Redo of the operation ``op_id`` of the history ``key``
        (``DuoActions.ready_with``); said when they cannot."""
        return self._duos.ready_with(key, op_id)

    def take_with(self, key, op_id, undo):
        """The steps of the panels made with the operation ``op_id`` of the history ``key`` follow its Undo or Redo
        (``DuoActions.take_with``)."""
        if self._closed or self._loading:
            return []
        return self._duos.take_with(key, op_id, undo)

    def joined(self, key):
        """The operations of the history ``key`` counted with a step of the panels (``DuoActions.joined``)."""
        if self._closed or self._loading:
            return (), ()
        return self._duos.joined(key, self.active_id())

    def said_with(self, key, op_id, undo):
        """The words of the steps of the panels taken with the operation ``op_id`` of the history ``key``
        (``DuoActions.said_with``)."""
        if self._closed or self._loading:
            return []
        return self._duos.said_with(key, op_id, undo)

    def click_of(self, key, op_ids):
        """The operation of the history ``key`` made with the steps ``op_ids`` of the panels (``DuoActions.click_of``),
        None without one."""
        return None if self._closed or self._loading else self._duos.click_of(key, op_ids)

    def steps(self, anywhere=False):
        """What Undo and Redo of the bar take now among the filters of the panels, one history for them all:
        ``(operations undone, operations redone, clicks of Undo left, clicks of Redo left, what names them)``; None
        when the bar serves no panel (``anywhere``: even then, EXPLORING and FILTERING being open)."""
        module_id = self.active_id()
        if (module_id is None and not anywhere) or self._closed or self._loading:
            return None
        return (*self._duos.operations(module_id), *self._duos.clicks(module_id), _tr("filters of the panels"))

    def filtering(self, names=None):
        """The panels served (or ``names``) that filter their layers."""
        module_id = self.active_id()
        if names is None:
            names = self._duos.acting(module_id, self.modules()) if module_id is not None else []
        return [module["id"] for module in self.modules() if module["id"] in names and module.get("applied")]

    def holding(self, layer_ids):
        """The panels, open or not, that filter one of these layers."""
        return [module["id"] for module in self.modules() if set(layer_ids) & set(module.get("applied") or ())]

    def served_titles(self):
        """The titles of the panels a button of the bar acts on, the upper one first; none for a section."""
        module_id = self.active_id()
        if module_id is None:
            return []
        modules = self.modules()
        titles = {module["id"]: module["title"] for module in modules}
        return [titles[name] for name in self._duos.acting(module_id, modules) if titles.get(name)]

    @staticmethod
    def can_filter(module):
        return bool(module.get("applied")) or any(model.kinds.filters(row.get("kind")) for row in module["rows"])

    def halves_changed(self):
        """The panels that work together are others (``DuoActions.mates``): another one shows above or below, the two
        halves of the dock chosen separately."""
        if not self._closed and not self._loading:
            self._driver.set_mates(self._duos.mates())
            self._margin.place()
            self._show_turns()

    def view_changed(self):
        """The panels of the panels window came into view or left it (PanelsWindow._seen): the margin of a duo with a
        half there is placed again (PanelActions.place: in the half of the dock while the other one is out of view)."""
        if not self._closed and not self._loading:
            self._margin.place()

    def section_opened(self, key):
        if self._closed or self._loading:
            return
        self._margin.place()  # a half folded or shown again: the margin of a duo stays in view
        self._follower.look()
        if isinstance(key, str) and key.startswith("module_") and key[7:] in self._tabs:
            if self._in_window(key):
                # Each column of the panels window that shows said so here, and took the bar of the dock from what the
                # dock shows: its Filter, Unfilter and Undo went to a panel of the window (audit of 21/12/2026)
                return
            active = key[7:]
            if self._view is not None and self._view.explorer() == key:
                active = None  # it stands in the place of EXPLORING: FILTERING filters from what is chosen in it
        elif key == "exploring" and self.active_id() is not None:
            return
        elif (key in ("agent", None) or key == "exploring" and self._view is not None and self._view.apart) \
                and self._served():
            served = self._served()  # the bar filters by the criteria the band keeps in view
            active = self._active if "module_" + str(self._active) in served else served[-1][7:]
        else:
            active = None
        changed = active != self._active
        self._active = active
        self._needs_select = self._needs_select or changed
        self.update_actions()
        layout_editor = getattr(self._dock, "_fm_layout_editor", None)
        if changed and layout_editor is not None:
            layout_editor.section_opened()
        if not self._syncing_actions:
            self._action_timer.start()

    def _sync_actions(self):
        """Move the original controls after Qt finishes its current show/layout pass."""
        if self._closed or self._loading or self._syncing_actions:
            return
        self._syncing_actions = True
        select_needed, self._needs_select = self._needs_select, False
        try:
            manager = getattr(self._dock, "_action_bar_manager", None)
            if manager is not None:
                manager.sync_sections()
            if select_needed:
                select = getattr(self._dock, "select_tabTools_index", None)
                if callable(select):
                    select()
            self.update_actions()
        finally:
            self._syncing_actions = False
            if self._needs_select:
                self._action_timer.start()

    @staticmethod
    def _holds(tab, widget):
        """``widget`` is in the panel ``tab``: in its page, or in a control of it lent to the page of the panels
        window (ui/layout/panels_board.py), which is no longer in its page; or in the list one of its fields opened."""
        widget = opener(widget)
        if widget is tab or tab.isAncestorOf(widget):
            return True
        owner = getattr(getattr(tab, "placer", None), "owner_of", None)
        return callable(owner) and owner(widget) is tab

    def _focus_changed(self, _before, widget):
        if self._closed or self._loading or self._giving_back or widget is None:
            return
        for module_id, tab in list(self._tabs.items()):
            # A control lent to the zones of the panels window does not count: the section of the dock, whose bar
            # carries Filter, Undo, Redo and Unfilter, stays what it is (the banner of the window has its own).
            if widget is tab or tab.isAncestorOf(widget):
                self.section_opened(model.section_key(module_id))
                return
        for key in ("filtering", "agent", "exporting", "configuration"):
            page = getattr(self._dock._fm_sections, "_pages", {}).get(key)
            if page is not None and (widget is page or page.isAncestorOf(widget)):
                self.section_opened(key)
                return

    def action_states(self):
        module_id = self.active_id()
        if module_id is None:
            return None
        modules = self.modules()
        held = {item["id"]: item for item in modules}
        if module_id not in held:
            return None
        busy = (self._feedback is not None or self._duos.running
                or getattr(self._dock, "_filtering_in_progress", False) is True
                or getattr(self._dock, "_plugin_busy", False) is True
                or self._panel_editing(model.section_key(module_id)))
        # The panel and its mate: the bar is there once, and lit when either has something to do
        names = self._duos.acting(module_id, modules)
        # Undo and Redo: the filters of all the panels, and those of the dock when they are newer
        steps = [bool(found) for found in self._duos.steps(self._duos.walked(module_id, modules))]
        walks = getattr(self._dock, "undo_walks", None)
        for side, (where, takes) in enumerate(walks() if callable(walks) else ()):
            if where not in ("", "panels") and takes is not None:
                # H7: right after a go-back of the history panel, Undo and Redo take it, whatever the panels hold
                # (HistoryController.focus): on while they have it to take
                steps[side] = takes if where == "agent" else takes or steps[side]
        return dict(filter=not busy and any(self.can_filter(held[name]) and self._tabs[name].is_valid()
                                            and self._has_to_filter(held[name]) for name in names),
                    undo=not busy and steps[0], redo=not busy and steps[1],
                    unfilter=not busy and (any(held[name].get("applied") for name in names)
                                           or getattr(getattr(self._dock, "_unfilter_menu", None), "filtered", False)
                                           is True))

    def _has_to_filter(self, module):
        """Whether Filter has something to do for ``module``: always in a panel that waits for it; in one that filters
        at each choice (« Filter directly »), only while a choice waits (held as slow, refused, or made before the
        option was ticked) or while its layers lost its filter. The mockup has no Filter there: « rien à valider »."""
        if not module.get("auto") or self._duos._waits(module):
            return True
        # Its layers no longer hold what it left on them (FILTERING, the agent, a spatial filter of the other panel
        # took it off): Filter gives it back, as it always did (``DuoActions._filter``).
        from ...adapters.modules import runner
        return runner.state_of(module, self._project) == "changed"

    def direct_idle(self):
        """Whether Filter is off because the panels that have the bar filter at each choice and none waits: what its
        tooltip then says (ui/controllers/action_tips.py). EXPLORING and FILTERING when they have it."""
        module_id = self.active_id()
        if self._closed or self._loading:
            return False
        if module_id is None:
            native = getattr(self._dock, "_fm_direct", None)  # ui/controllers/native_direct.py
            return native is not None and native.idle()
        modules = self.modules()
        held = {item["id"]: item for item in modules}
        if module_id not in held:
            return False
        names = [name for name in self._duos.acting(module_id, modules) if name in held and name in self._tabs
                 and self.can_filter(held[name])]
        return bool(names) and not any(self._has_to_filter(held[name]) for name in names)

    def panel_state(self, module_id):
        """What the banner of the panels window says of a panel and offers for it (ui/layout/panels_banner.py), named:
        it acts on that panel only, whichever has the focus. Its title; whether it applies by itself; a choice that
        waits for Filter (a panel that does not apply by itself, or one held as slow); a filter it applied; its own
        Undo and Redo (the history of each panel is its own); busy. None for a panel the project does not have.
        """
        if self._closed or self._loading:
            return None
        tab = self.tab(module_id)
        module = next((item for item in self.modules() if item["id"] == module_id), None)
        if tab is None or module is None:
            return None
        from ...adapters.modules import runner
        shown = settings(self._picked(module, tab))
        changed = "applied_settings" in module and module["applied_settings"] != shown
        slow = self._slow.get(module_id)
        held = slow is not None and slow[1] == shown
        auto = bool(module.get("auto"))
        busy = (self._feedback is not None
                or getattr(self._dock, "_filtering_in_progress", False) is True
                or getattr(self._dock, "_plugin_busy", False) is True
                or self._panel_editing(model.section_key(module_id)))
        return dict(title=module["title"], auto=auto, pending=(changed and not auto) or held, valid=tab.is_valid(),
                    applied=bool(module.get("applied")), slow=held, undo=runner.can_undo(module_id),
                    redo=runner.can_redo(module_id), busy=busy)

    def update_actions(self):
        states = self.action_states()
        if states is None:
            # EXPLORING and FILTERING have the bar, set by the dock: Filter off there too while nothing waits for it
            native = getattr(self._dock, "_fm_direct", None)  # ui/controllers/native_direct.py
            if native is not None:
                native.sync_filter()
            return False
        for command, name in MODULE_ACTIONS.items():
            button = getattr(self._dock, name, None)
            if button is not None:
                button.setEnabled(states[command])
        tips = getattr(self._dock, "refresh_undo_tips", None)
        if callable(tips):
            tips(getattr(self._dock, MODULE_ACTIONS["undo"], None), getattr(self._dock, MODULE_ACTIONS["redo"], None))
        return True

    def _widget_host(self, module_id, row_id=""):
        """The panel a widget is shown in: a row of a panel may be placed in another one (FILTERING, another tab),
        whose session is the one that edits it."""
        layout_editor = getattr(self._dock, "_fm_layout_editor", None)
        host = layout_editor.host_of(row_id) if layout_editor is not None and row_id else None
        return host or model.section_key(module_id)

    def _editing(self, host):
        """Whether the widgets shown in ``host`` may change: in its editing session, or with no layout editor (a
        panel alone, in tests)."""
        layout_editor = getattr(self._dock, "_fm_layout_editor", None)
        return layout_editor is None or layout_editor.is_editing(host)

    def close_widget_editors(self):
        """Close the editors of widgets whose panel is no longer edited.

        Called when the session ends and when it follows a row moved to another panel: a Save there would be
        refused, and what was typed lost without a word.
        """
        self._inline.close_inactive()
        for editor in list(self._editors):
            try:
                if _edits_widget(editor) and not self._editing(editor.property("fm_host") or ""):
                    editor.close()
            except RuntimeError:  # deleted with the dock
                if editor in self._editors:
                    self._editors.remove(editor)
        self._resume_auto()

    def _resume_auto(self):
        """The passes a split, a merge of twins or a move asked during an editing session start when their panel is no
        longer edited, in the order they were asked: one waits behind a panel asked before it and still edited (a
        move asks for the panel it left before the one it went to, ``ask_moved``). Those that start together are one
        step of Undo.

        Only those: a value changed during a session is saved and never applied by itself, at its end either
        (``_auto_apply``). A split taken back (Undo, Discard) asks nothing: its panels are gone, its widgets back in the
        panel split; nor a panel that holds what it applied again (a move or a merge taken back). A panel made by a
        split then deleted leaves the pass of the panel split: the condition that went with it is on the layers.
        """
        if self._closed or self._loading:
            return
        editor = getattr(self._dock, "_fm_layout_editor", None)
        session = editor is not None and editor.editing
        if not session:
            self._gone.clear()  # no Undo gives back a panel deleted in a session over
        if not self._deferred:
            return
        present = {module["id"]: module for module in self.modules()}
        released, behind = [], False
        for module_id, made in list(self._deferred.items()):
            module = present.get(module_id)
            if module is None and module_id in self._gone and session:
                behind = True
                continue  # deleted in the session, which its Undo may give back: those after it wait for its end
            if module is not None and (behind or self._in_session(module_id)):
                behind = True
                continue  # Discard may still give back something of it, or of one before it: at the end of the session
            del self._deferred[module_id]
            if (module is not None and module.get("applied_settings") != settings(module)
                    and any(item in present if isinstance(item, str)
                            else item[1] != settings(module) if item[0] is None else item[0] not in _row_ids(module)
                            for item in made)):
                released.append(module_id)
        lot = next((self._auto[name] for name in released if self._auto.get(name) is not None),
                   {} if len(released) > 1 else None)
        for name in released:
            self._tries.pop(name, None)
            self._auto.pop(name, None)  # in the order asked
            self._auto[name] = lot
            self._owed.add(name)
        agents = self._by_agent.intersection(released)
        self._let_go(released)
        self._by_agent |= agents  # it waited for the end of the session: still not a choice of the user
        self._forget_asks()
        if self._auto:
            self._auto_timer.start(0)

    def _close_menus(self):
        self._inline.close_all()
        for editor in list(self._editors):
            editor.close()
        self._editors.clear()
        for menu in list(self._menus):
            try:
                menu.close()
            except RuntimeError:
                pass
        self._menus.clear()
        self._confirming = None  # its question gone with the menus

    def _panel_editing(self, host):
        editor = getattr(self._dock, "_fm_layout_editor", None)
        return editor is not None and editor.is_editing(host) is True

    def _in_session(self, module_id):
        """Whether the Discard of the session open would give back something of the panel ``module_id``
        (``LayoutEditor.gives_back``): the pass a change of it asks waits for the end of the session. Started before, the
        layers held the change that Discard then took back, or no longer the condition of a widget it gave back."""
        editor = getattr(self._dock, "_fm_layout_editor", None)
        return editor is not None and editor.gives_back(module_id) is True

    def _remove(self, module_id):
        if not self._loading:
            self._driver.drop_selection(model.section_key(module_id))  # what its choices selected goes with it
        tab = self._tabs.pop(module_id)
        if self._active == module_id:
            # H9: the shared buttons shown in this panel go back to the bar (a reload starts the timer itself)
            self._active = None
            self._needs_select = True
            if not self._loading:
                self._action_timer.start()
        if module_id in self._deferred:
            editor = getattr(self._dock, "_fm_layout_editor", None)
            if editor is not None and editor.editing and editor.editing_host is None:
                # Deleted in a session of every panel while its pass waits there (its own session would have ended
                # first): the Undo of the session may give it back, its pass with it; meanwhile its entry keeps its
                # place, and one still gone at its end asks nothing (``_resume_auto``)
                self._gone.setdefault(module_id, []).append((self._rendered.get(module_id), self._deferred[module_id]))
            else:
                del self._deferred[module_id]  # the Undo of a session of some panels gives back none deleted
        self._rendered.pop(module_id, None)
        self._stages.pop(module_id, None)
        self._auto.pop(module_id, None)
        self._following.discard(module_id)
        self._owed.discard(module_id)
        self._forget_asks()
        self._held.pop(module_id, None)
        self._held_picks.pop(module_id, None)
        self._slow.pop(module_id, None)
        self._tries.pop(module_id, None)
        self._margin.forget(module_id)
        tab.blockSignals(True)
        self._driver.remove_host(tab.host_id())
        self._dock._fm_sections.remove_section(tab.host_id())
        tab.hide()
        tab.retire()

    def _cleared(self, *_args):
        self.reload(cleared=True)

    def reload(self, *_args, cleared=False):
        """The panels of the project as it is now. ``cleared``: QGIS emptied it, and reads the one it opens next, if
        any."""
        if self._closed:
            return
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None:
            editor.before_project_change()
        self._generation += 1
        self._action_timer.stop()
        self._auto_timer.stop()  # nothing asked of the old project is applied to the next one
        self._auto.clear()
        self._following.clear()
        self._deferred.clear()
        self._gone.clear()
        self._owed.clear()
        self._turn_held.clear()
        self._by_agent.clear()
        self._turn_open = False
        self._owed_run = None
        self._held.clear()
        self._held_picks.clear()
        self._slow.clear()
        self._tries.clear()
        self._duos.forget()
        self._facets.forget()
        self._margin.forget()
        self._follower.forget()
        self._beside = None
        self._loading = True
        room = getattr(self._dock._fm_sections, "room", None)
        if room is not None:
            room.project_changed()
        self.ready.close()  # the duos offered were those of the last project
        try:
            self._end_pass(restore=False)  # the layers of the old project are not put back into the next one
            if self._feedback is not None:
                self._feedback.cancel()
            self._stages.clear()
            self._close_menus()
            for module_id in list(self._tabs):
                self._remove(module_id)
            self._convert_dashboard()
            self._sync(self._applied_picks_only())
        finally:
            self._loading = False
            self._needs_select = True
            self._action_timer.start()
            if editor is not None:
                editor.project_reloaded(cleared)
        self._say_splits(self.modules())  # nothing was proposed while the project was read
        for module_id in list(self._tabs):
            # No pass of this session explains the sources of the project read: worked out from what it holds
            # (a choice made before saving can be made again after the project is opened, spec §3).
            self._hand_stages(module_id, None)

    def _convert_dashboard(self):
        """The dashboard of AGENT a project of 5.1 kept becomes a custom panel (adapters/modules/dashboard.py). The
        project is said changed, and the panel made said in the message bar, once its signals are over: QGIS says a
        project it just read is unchanged. Not when another project was read meanwhile: it is not the one changed."""
        try:
            from ...adapters.modules.dashboard import convert
            converted = convert(self._project)
        except Exception:  # the panels of the project are read whatever happens to its dashboard
            logger.warning("The dashboard of this project was not made a custom panel", exc_info=True)
            return
        if converted is None:
            return
        project, file_name = self._project, self._project.fileName()
        self._converted = token = object()

        def changed():
            if self._closed or token is not self._converted or project.fileName() != file_name:
                return
            if callable(getattr(project, "setDirty", None)):
                project.setDirty(True)
            if converted.title:
                from ...infrastructure.feedback import show_success, show_warning
                text = _tr("The dashboard of this project is now the panel “{title}”.").format(title=converted.title)
                if converted.kept:
                    text += " " + _tr("Some of its widgets stay as they were: their layer is unavailable, or this "
                                      "version cannot read them.")
                (show_warning if converted.kept else show_success)(text)

        QTimer.singleShot(0, changed)

    def _sync(self, modules):
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None:
            editor.before_modules_change()
        drawing, self._drawing = self._drawing, True
        try:
            self._sync_modules(modules)
        finally:
            self._drawing = drawing
            if editor is not None:
                editor.modules_changed()
            self._inline.refresh()
            self.twins.changed()
            self._tell_window("follow_panels")  # its blocks follow a duo made or undone, once the change is over

    def _tell_window(self, name):
        """``name`` of the panels window (ui/layout/panels_window.py) called, when there is one: nothing once it went
        with the main window of QGIS, before the plugin unloads."""
        window = getattr(getattr(self._dock, "_fm_panels", None), "_panels_window", None)
        if window is not None:
            try:
                getattr(window, name)()
            except RuntimeError:
                pass

    def _need_changed(self, host, folded):
        """Another height suits the panel: its widgets are others, or one of its groups was folded."""
        room = getattr(self._dock._fm_sections, "room", None)
        if room is not None:
            room.changed(host, folded)

    def _sync_modules(self, modules):
        wanted = {module["id"] for module in modules}
        sections = self._dock._fm_sections
        pairs = {model.section_key(upper): model.section_key(lower) for upper, lower in model.duos(modules).items()}
        # A panel that filters by itself opens alone, though the project links it to FILTERING (core/modules/roles.py)
        explorers = [model.section_key(name) for name in roles.explorers(modules)]
        own = [model.section_key(name) for name in roles.own(modules)]
        sections.set_duos(pairs, explorers, own=own)  # before a panel opens, or one that went leaves its place
        for module_id in set(self._tabs) - wanted:
            self._remove(module_id)
        for module in modules:
            module_id, key = module["id"], model.section_key(module["id"])
            tab = self._tabs.get(module_id)
            if tab is None:
                if module_id in self._gone:
                    self._found_again(module_id, module)
                tab = ModuleTab(module, self._dock._icon_manager, self._dock)
                tab.bind_actions({key: getattr(self._dock, name) for key, name in MODULE_ACTIONS.items()
                                  if getattr(self._dock, name, None) is not None})
                tab.layer_resolver = store.layer_of
                tab.mate_rows = lambda name=module_id: self._mate_rows(name)
                tab.set_module(module)
                self._tabs[module_id] = tab
                tab.row_acceptor = lambda source, row_id, page=tab: self.can_move_row(source, page, row_id)
                generation = self._generation
                tab.row_dropped.connect(lambda source, row_id, index, page=tab, token=generation:
                                        self.move_row(token, source, page, row_id, index))
                tab.changed.connect(lambda row, token=generation, page=tab: self._row_changed(token, page, row))
                tab.picks_changed.connect(lambda row_id, token=generation, page=tab:
                                          self._pick_changed(token, page, row_id))
                tab.feature_asked.connect(lambda row_id, chosen, name, token=generation, page=tab:
                                          self._feature_asked(token, page, row_id, chosen, name))
                tab.validity_changed.connect(self.update_actions)
                tab.shown.connect(lambda host=key: self._driver.host_shown(host))
                tab.shown.connect(lambda host=key: self.section_opened(host))
                tab.widget_command.connect(lambda command, row_id, token=generation, page=tab:
                                           self.widget_command(token, page, command, row_id))
                tab.reset_asked.connect(lambda token=generation, page=tab: self._reset_asked(token, page))
                tab.need_changed.connect(lambda folded, host=key: self._need_changed(host, folded))
                self._margin.watch(tab)
                sections.add_section(Section(key, module["title"], module["icon"], module["place"], custom=True), tab)
                self._driver.add_host(tab)
            elif self._rendered.get(module_id) != module:
                heights = row_shape.only_heights(self._rendered.get(module_id), module)
                tab.set_module(module)
                section = REGISTRY.get(key)
                if (section.title, section.stack, section.icon) != (module["title"], module["place"], module["icon"]):
                    sections.change_section(key, title=module["title"], stack=module["place"], icon=module["icon"])
                if not heights:  # a widget given a height in a layout session draws taller: nothing to read again
                    self._driver.refresh(key)
            self._rendered[module_id] = model._copy(module)
        sections.set_duos(pairs, explorers, own=own)  # each chip names the other panel, under the titles of now
        self._show_turns(modules)
        self._driver.set_mates(self._duos.mates(modules))
        self._margin.place(modules)  # in a duo, in the half that explores: never in both (core/modules/roles.py)
        self._order(modules)
        self._say_splits(modules)
        self.update_actions()
        self.create_button.setEnabled(store.writable() and len(modules) < model.MAX_MODULES and self._feedback is None)

    def _say_splits(self, modules):
        """Each panel of many widgets says, while it is edited, the split proposed for it (``ModuleTab.set_split``)."""
        for module in modules:
            tab = self._tabs.get(module["id"])
            if tab is None:
                continue
            found = self.split_proposal(module["id"], modules)
            if found is None:
                tab.set_split("")
            else:
                tab.set_split(_tr("{count} widgets · split into {panels} panels…").format(
                    count=len(model.widget_rows(module["rows"])), panels=len(found.parts)), _tr(split.REASONS[found.how]))

    def _order(self, modules):
        keys = [model.section_key(module["id"]) for module in modules]
        REGISTRY.reorder(keys)
        sections = self._dock._fm_sections
        for rail, stack in ((sections.top_rail, "top"), (sections.bottom_rail, "bottom")):
            plugin = [key for key in rail.sections() if REGISTRY.get(key) is not None and not REGISTRY.get(key).custom]
            rail.set_sections(plugin + [model.section_key(m["id"]) for m in modules if m["place"] == stack])
        sections.refresh_rails()

    def save(self, modules, exact=False):
        """``exact``: the panels as they are given, none stamped with what it applied (Undo of a merge of twins)."""
        if self._closed or self._loading:
            return
        self._read_once = None  # what is said from here on is what is saved
        if self._feedback is not None and not getattr(self, "_saving_result", False):
            raise model.ModuleError(_tr("Wait for the filtering operation of this panel to finish."))
        if not store.writable():
            raise model.ModuleError(_tr("This project uses a newer custom panel format."))
        previous = {module["id"]: module for module in self.modules()}
        checked = []
        for module in modules:
            before = previous.get(module["id"])
            if not exact and before is not None and "applied_settings" not in module \
                    and settings(before) != settings(module):
                module = dict(module, applied_settings=settings(before))
            checked = model.with_module(checked, module)
        # A panel does what « Filter directly » of the dock says (a panel made later too): written so, an agent, a
        # session undone or a version of before reads it as it is
        checked = store.with_direct(checked, store.direct())
        checked = model.settled(checked)
        if not store.write_modules(checked) and store.read_modules() != checked:
            raise model.ModuleError(_tr("The custom panels could not be saved in this project."))
        retired = set(previous) - {module["id"] for module in checked}
        came = {module["id"] for module in checked} - set(previous)
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None:
            editor.panels_came(came)
        later = bool(retired) and editor is not None and editor.forget_later(retired)
        if retired and not later:
            from ...adapters.modules.runner import forget
            for module_id in retired:
                forget(module_id)
            room = getattr(self._dock._fm_sections, "room", None)
            if room is not None:
                room.forget(model.section_key(module_id) for module_id in retired)
        fresh = not (exact or getattr(editor, "restoring", False))  # not brought back by Undo, Discard
        self._forget_in_window(previous, checked, set() if later else retired, came if fresh else (), fresh)
        if fresh:
            self._rows_changed(previous, checked)
        self._sync(checked)
        if not exact:
            self._lead_first(previous, checked)
        self._role_follows(previous, checked)
        return checked

    def _rows_changed(self, previous, modules):
        """A widget a split took from a panel, in a session, takes the split back when Undo gives it back
        (``_resume_auto``). Come otherwise, given back by hand or another one with its id, free since, it leaves the pass
        of the panel asked, unless the panel holds what it applied again, or ends the session with the settings it began
        it with. Taken away once back, it is no longer of the split: no Redo makes it again, and what takes it away asks
        by itself (``ask_moved``; reviews of 24/12/2026)."""
        for module in modules:
            name = module["id"]
            if name not in self._deferred or name not in previous:
                continue
            was, now = _row_ids(previous[name]), _row_ids(module)
            came = now - was if module.get("applied_settings") != settings(module) else ()
            kept = [item for item in self._deferred[name] if isinstance(item, str) or item[0] not in was - now]
            self._deferred[name] = tuple(
                item if isinstance(item, str) or item[0] not in came else (None, item[1]) for item in kept)

    def _role_follows(self, previous, modules):
        """A panel the project links to FILTERING began to filter by itself by this save, or stopped (a layer ticked
        in its spatial filter, the last one unticked: ``roles.explorers``): its tab follows (``_roles_shown``).

        Not for a link the user writes or takes away (``set_mate``, ``above_filtering``, the chain: each opens what
        it links). While the layout is edited the panels stay as the session shows them, and follow once it is over:
        the parameters of a widget change there (review of 21/12/2026)."""
        if self._view is None:
            return
        try:
            before = list(previous.values())
            linked = set(model.explorers(before)) & set(model.explorers(modules))
            changed = linked & (set(roles.explorers(before)) ^ set(roles.explorers(modules)))
            editor = getattr(self._dock, "_fm_layout_editor", None)
            if editor is not None and editor.editing:
                self._role_waits ^= changed  # changed back before the session ends (Undo, Discard): nothing to follow
                if editor is not self._role_editor and hasattr(editor, "session_changed"):
                    self._role_editor = editor
                    editor.session_changed.connect(self._roles_after_session)
                return
            self._roles_shown(changed)
        except Exception:  # noqa: BLE001 - the panels are saved: a tab that did not open again is no failure of it
            logger.warning("The tab of a panel did not follow its role", exc_info=True)

    def _roles_after_session(self):
        """The layout session is over: the panels whose role changed in it follow, once the dock is back."""
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if self._closed or not self._role_waits or (editor is not None and editor.editing):
            return
        waiting, self._role_waits = self._role_waits, set()

        def follow():
            if self._closed or self._loading:
                return
            try:
                self._roles_shown(waiting)
            except Exception:  # noqa: BLE001 - a slot run later: a panel may have gone meanwhile
                logger.warning("The tab of a panel did not follow its role", exc_info=True)
        QTimer.singleShot(0, follow)

    def _roles_shown(self, module_ids):
        """The panels ``module_ids`` filter by themselves from now on, or no longer do. The one in view, above, has
        its tab opened again: FILTERING leaves from under it, and the bar is its own; or FILTERING comes back there
        with the bar, and takes the layer the panel reads as its source (``source_follows``), as when its tab is
        clicked.

        Only what the role decides is moved: FILTERING under a panel that filters by itself, an empty half under one
        that explores again. Another panel open below, by the user or by the agent, stays. With the halves chosen
        separately nothing moves, the user put them so: FILTERING left under the panel, the bar still goes to the one
        that filters (``DuoView.explorer``). Not for a panel that is not the one in view, out of the dock, or in the
        panels window, nor in a dock without its row of tabs."""
        view = self._view
        if view is None or not view.on:
            return
        sections = self._dock._fm_sections
        explorers = set(roles.explorers(self.modules()))
        for module_id in sorted(module_ids):
            key = model.section_key(module_id)
            if (self.tab(module_id) is None or not sections._open_in_stack(key)
                    or key in getattr(sections, "detached", ()) or self._in_window(key)):
                continue
            explores, below = module_id in explorers, sections.bottom_key()
            follows = not view.apart and below == (None if explores else duos.FILTERING)
            if follows:
                view.open_tab(key)
            if follows or below == duos.FILTERING:
                self.section_opened(key)
            if follows and explores:
                self.source_follows(module_id)

    def _lead_first(self, previous, modules):
        """The panel that shows above FILTERING reads one layer, by this save: that layer is the source of FILTERING,
        before anything is chosen there (``source_follows``). Its first widget, whoever wrote it (the form in place,
        a row dropped in it, the agent), the layer of its only widget changed, or the panel linked to FILTERING by
        the chain or by the agent. A widget more leaves the source, and the active layer of QGIS, where the user has
        them; a panel just made is led when it opens (``create``, ``ReadyDuos.create``). Not when Undo, Redo or
        Discard of a session bring rows back: nothing was added (review of 20/12/2026)."""
        if getattr(getattr(self._dock, "_fm_layout_editor", None), "restoring", False):
            return
        try:
            were = set(roles.explorers(list(previous.values())))
            for module_id in roles.explorers(modules):
                before = previous.get(module_id)
                if before is None:
                    continue
                was, now = self._read_layers([before], module_id), self._read_layers(modules, module_id)
                if len(now) == 1 and (module_id not in were or (len(was) <= 1 and was != now)):
                    self.source_follows(module_id)
        except Exception:  # noqa: BLE001 - the panels are saved: a source that does not follow is no failure of it
            logger.warning("The source of FILTERING did not follow the panel", exc_info=True)

    def _forget_in_window(self, previous, checked, gone, came, fresh=True):
        """What the user set in the panels window goes with the panels ``gone`` (deleted, their history going too),
        and is never inherited by the panels ``came`` nor by the widgets made by this save (``fresh``), each under the
        name of one deleted (the first free one): not those that Undo or Discard brings back. A widget that went to
        another panel keeps its tile under its new id (``model.renamed_rows``), Undo of its move too."""
        holder = getattr(self._dock, "_fm_panels", None)
        moved = model.renamed_rows(list(previous.values()), checked)
        forget = getattr(holder, "forget_panels", None)
        if callable(forget):
            rows = set()
            if fresh:
                def rows_of(modules):
                    return {row.get("id") for module in modules for row in module.get("rows", ())}
                rows = rows_of(checked) - rows_of(previous.values()) - {None}
            panels = set(gone) | set(came)
            if panels or rows:  # first: what a widget deleted left under the id a widget moved takes now
                forget([model.section_key(module_id) for module_id in sorted(panels)], sorted(rows))
        follow = getattr(holder, "follow_rows", None)
        if moved and callable(follow):
            follow(moved)

    def create(self, title, source_id="", place="bottom", icon=model.DEFAULT_ICON, widget=None, layout=None,
               allow_empty=False, mate="", by_user=False, subject_icon=False):
        """Create a panel and open it. ``allow_empty``: with no widget yet, for what edits it right after. ``mate``:
        the panel of the other stack it opens with. ``by_user``: made from a dialog the user filled, the panel takes the
        dock from AGENT; made by the program (the agent), it waits there. ``subject_icon``: a new panel left with the
        default icon takes the one of its subject, its title then its widget (``icon_choice.panel_icon``), as the
        panels of « + » and of the agent (22/12/2026); a copy keeps the one of its panel."""
        if not store.writable():
            raise model.ModuleError(_tr("This project uses a newer custom panel format."))
        self._flush_tabs()
        modules = self.modules()
        # A new panel does what « Filter directly » of the dock says (``save``): a choice selects on the map and Filter
        # filters (2026-12-16), or each choice filters by itself.
        module = (model.copy_module(modules, source_id, title, place, icon, self._shown_order(source_id),
                                    store.retired()) if source_id
                  else model.make_module(modules, title, place, icon, layout or model.DEFAULT_LAYOUT,
                                         retired=store.retired()))
        if layout is not None:
            module = model.changed_module([module], module["id"], layout=layout)[0]
        candidates = model.with_module(modules, module)
        if widget is not None:
            from ...adapters.modules.rows import create_row
            if not widget.get("layer"):
                raise model.ModuleError(_tr("Select a layer"))
            row = create_row(candidates, module["id"], project=self._project, **widget)
            candidates = model.with_row(candidates, module["id"], row)
            module = candidates[-1]
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if not module["rows"] and not allow_empty and not (editor is not None and editor.editing):
            raise model.ModuleError(_tr("Add the widgets this panel needs."))
        if subject_icon and not source_id and module["icon"] == model.DEFAULT_ICON:
            below = place == "bottom" and bool(mate)  # the panel below of a duo shows its icon on no tab
            taken = () if below else icon_choice.siblings(modules, module["id"], mate)
            module["icon"] = icon_choice.panel_icon(module, module["icon"], taken) or module["icon"]
        module["applied_settings"] = settings(dict(module, rows=[]))
        candidates = model.with_module(candidates, module)
        if mate:
            candidates = model.with_duo(candidates, module["id"], mate)
            self._zone_kept(modules, candidates)  # the panel it takes ``mate`` from may keep a zone for it
        self.save(candidates)
        if self._dock._fm_sections.open_section(model.section_key(module["id"]), by_user=by_user):
            self.section_opened(model.section_key(module["id"]))
        if mate == duos.FILTERING:
            try:
                self.open_pair(module["id"], mate, by_user=by_user)
            except Exception:  # noqa: BLE001 - the panel is made and saved: asked again, it would be made twice
                logger.warning("The panel %s did not open with FILTERING", module["id"], exc_info=True)
        return module["id"]

    def _shown_order(self, module_id):
        """The rows of a panel in the order it shows them (M10): a session may have moved them."""
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is None:
            return ()
        return [name for name in editor.positions().get(model.section_key(module_id), ())
                if name.startswith(module_id + ".")]

    def _flush_tabs(self):
        for tab in list(self._tabs.values()):
            tab.flush()

    def _edit(self, editor, apply, module_id=""):
        generation, page = self._generation, self.tab(module_id)
        host = editor.property("fm_host") or ""  # set by edit_widget: only the editor of a widget has one
        self._editors.append(editor)

        def accepted():
            if (self._closed or generation != self._generation or (module_id and self.tab(module_id) is not page)
                    or (_edits_widget(editor) and not self._editing(host))):
                editor.close()
                return
            try:
                if self._feedback is not None:
                    raise model.ModuleError(_tr("Wait for filtering to finish."))
                apply(editor.description())
            except _Refused:  # said by who refused
                return
            except (model.ModuleError, WidgetError, ValueError, RuntimeError) as exc:
                editor.show_error(str(exc))
                return
            editor.accept()

        def closed(*_args):
            if editor in self._editors:
                self._editors.remove(editor)
            # A dialog can entirely cover the tab while its data timer fires. Uncovering a widget does not
            # emit showEvent; restart the readings after Qt has actually hidden the editor.

            def refresh():
                if not self._closed and generation == self._generation:
                    self._driver.refresh(prompt=True)
            QTimer.singleShot(0, refresh)

        editor.submitted.connect(accepted)
        editor.finished.connect(closed)
        editor.show()
        return editor

    def open_create(self, anchor):
        """« + »: the menu of what to do with the active layer, under ``anchor``; the page of proposed panels closed
        when it is the one shown, as before."""
        if self._closed:
            return
        if self.ready.showing():
            self.ready.close()
            return
        self.create_menu.popup(anchor)

    def add_panels(self):
        """« + »: the duos read in the links of the project, on a page of the dock; the dialog that builds a panel by
        hand when the dock has no row of tabs to show it under."""
        if not self._closed and not self.ready.toggle():
            self.edit_module()

    def edit_module(self, source_id="", mate=""):
        """The dialog that creates a panel; ``mate``: the panel it will open with, in the other stack."""
        if self._closed:
            return None
        self._flush_tabs()
        # No session for the dialog: opened from anywhere, it held back the whole dock for a title to type.
        # The panel it creates is what gets edited, once it exists.
        layout_editor = getattr(self._dock, "_fm_layout_editor", None)
        if layout_editor is not None and not layout_editor.may_edit():
            return None
        from ..dialogs.module_editor import ModuleEditor
        editor = ModuleEditor(self.modules(), self._dock._icon_manager, source_id, self._dock, project=self._project,
                              allow_empty=layout_editor is not None, exploring=self._exploring_of, mate=mate,
                              filtering=self._has_filtering())

        def create(description):
            if layout_editor is not None:
                # The dialog holds nothing back: a filter may have started, or a session may fail to end,
                # since it opened. Asked before the panel exists, so that it is never left empty and unedited
                # behind a message that says to wait; the dialog stays open, with what was typed.
                if not layout_editor.may_edit() or (layout_editor.editing and not layout_editor.finish(say=True)):
                    raise _Refused()
            module_id = self.create(allow_empty=layout_editor is not None, by_user=True, subject_icon=True,
                                    **description)
            if layout_editor is not None and layout_editor.begin_panel(model.section_key(module_id)):
                # Its session opens with it: the handle, placed for the panel as it opened and frozen by the
                # session, left it 48 px under the bar of the session (audit of 21/12/2026)
                room = getattr(getattr(self._dock, "_fm_sections", None), "room", None)
                if room is not None:
                    room.opens_edited()

        return self._edit(editor, create, source_id)

    def _has_filtering(self):
        """A panel can stand above FILTERING in the place of EXPLORING here: FILTERING is a section of this dock,
        not turned off, and the dock has its row of tabs (``DuoView.explorer``: without it, a panel linked to
        FILTERING filters by itself, FILTERING folded under it)."""
        return (REGISTRY.get(duos.FILTERING) is not None
                and self._dock._fm_sections.section_shown(duos.FILTERING)
                and self._view is not None and bool(self._view.on))

    def _exploring_of(self, layer_id):
        """The options of EXPLORING the project keeps for a layer (read only: a panel never writes them)."""
        layers = getattr(self._dock, "PROJECT_LAYERS", None)
        return dict(((layers or {}).get(layer_id) or {}).get("exploring") or {})

    def edit_widget(self, module_id, row_id="", kind=""):
        """The editor of the widget ``row_id``, or of a new one (of ``kind`` when the panel offered one).

        The parameters of a widget change only in the editing session of the panel it is shown in (a row placed in
        FILTERING is edited in the session of FILTERING): asked from outside one (the starters of an empty panel,
        the menu of its chip), the session opens first, and the editor is not shown
        when it cannot. The session that ends closes the editors still open (``close_widget_editors``).
        """
        self._flush_tabs()
        row = model.find_row(self.modules(), row_id)[1] if row_id else None  # a row gone opens no session
        layout_editor = getattr(self._dock, "_fm_layout_editor", None)
        host = self._widget_host(module_id, row_id if row is not None else "")
        if layout_editor is not None and not layout_editor.is_editing(host) and not layout_editor.begin_panel(host):
            return None
        if layout_editor is None:
            self.tab(module_id).set_editing(True)
        return self._inline.open(module_id, row_id if row is not None else "", kind)

    def _prepared_widget(self, module_id, description, row_id="", worth=False, said=()):
        """Validate settings through the same row factory, keeping a widget's runtime choices when possible.
        ``worth``: a field worth no widget is refused, as the agent asks (``rows.create_row``). ``said``: the settings
        the agent gave (set_widget), which win over what the widget kept (a mode, a likeness, where a cut stands)."""
        from ...adapters.modules.rows import create_row
        from ...core.modules.domains import refreshed_domain
        self._flush_tabs()
        modules = self.modules()
        old = model.find_row(modules, row_id)[1] if row_id else None
        form = self._inline.form(row_id)
        if old is not None and form is not None:
            def parameters(data):
                return {name: value for name, value in data.items() if name not in ("title", "show_title")}
            if parameters(description) == parameters(form._saved_description):
                # Naming a widget does not reread distinct values/extrema from its source.
                return modules, dict(old, title=description.get("title", ""),
                                     show_title=bool(description.get("show_title", False)))
        candidates = model.without_row(modules, row_id) if old else modules
        row = create_row(candidates, module_id, project=self._project, worth=worth, **description)
        # What the agent gave, and what it left out of the row it made (« One », a list without an expression)
        given = {name: model._copy(row[name]) for name in said if name in row}
        unsaid = [name for name in said if name not in row]
        if old is not None:
            # The icon somebody chose stays; the one of its kind goes with the kind (a range made a chart kept
            # the funnel, taken from then on for a choice: its button no longer showed the shape of the chart).
            was = model.kinds.get(old.get("kind"))
            chosen = old.get("icon") if was is None or old.get("icon") != was.icon else None
            row.update(id=old["id"], on=old.get("on", True), icon=chosen or row.get("icon"))
            if old.get("collapsed") is True:
                row["collapsed"] = True  # the fold of a group is not a setting of the form: it stays
            if old.get("height") and row_shape.grows(row):
                row["height"] = old["height"]  # given in a layout session, as long as it draws larger with it
            if old["kind"] == row["kind"] == CLICKED_OBJECT:  # what outlines is chosen on the card; its object stays
                row.update({name: old[name] for name in OBJECT_SHOWN  # with its photo
                            if name in old and (name == "engine" or old["layer_id"] == row["layer_id"])})
            if old["kind"] == row["kind"] == SIMILAR_OBJECTS and old["layer_id"] == row["layer_id"]:
                row.update({name: old[name] for name in ALIKE_SHOWN + ALIKE_CHOICES if name in old})  # its search stays
            if old["kind"] == row["kind"] == "spatial":
                # Those it had keep their place, one whose layer is away stays (``form_targets``)
                row["targets"] = form_targets(old.get("targets", ()), row.get("targets", ()), self._stands_for,
                                              row["layer_id"])
            if (old["kind"], old["layer_id"], old["field"]) == (row["kind"], row["layer_id"], row["field"]):
                if row["kind"] in ("range", "values"):
                    row = refreshed_domain(old, row)
                elif row["kind"] == "spatial" and old.get("key") == row["key"]:
                    # The same source and key: what the user chose, and what the layer selector keeps, stay.
                    row.update(chosen=model._copy(old.get("chosen", [])), by_layer=model._copy(old.get("by_layer", {})))
                elif "quantity" in old:
                    row["quantity"] = old["quantity"]  # the value or the slope: picked on the widget, not in the form
                elif row["kind"] == CLOUD_CUT:
                    row.update(at=old["at"], width=old["width"])  # where its handle is left
                elif row["kind"] in choosers.CHOOSE_ONE and old.get("key") == row["key"]:
                    # With what its other view keeps beside it (« List · Card »): the form does not hold it
                    # and its mode, One or Several, clicked on the widget
                    # A list by an expression keeps it with its mode (model._CHOICE_MODE): the form says neither
                    row.update({name: model._copy(old[name]) for name in ("chosen", "name", "mode",
                                                                          choosers.OTHER_VIEW) if name in old})
                    if row["kind"] == choosers.PICK and "expression" in old:
                        row["expression"] = old["expression"]
                elif row["kind"] == choosers.PERIOD:
                    row.update({name: old[name] for name in ("low", "high", "preset") if name in old})
            elif old["kind"] != row["kind"] and choosers.same_choice(old, row):
                # The results made a card, or a card the results (one line of the form, « List · Card » under it,
                # core/modules/catalogue.py): the feature chosen, by the same key of the same layer, stays
                row.update({name: model._copy(old[name]) for name in ("chosen", "name") if name in old})
                row[choosers.OTHER_VIEW] = model._copy(choosers.own(old))  # found again when it is turned back
            row.update(given)  # what the agent said (set_widget), never taken back by what the widget kept
            for name in unsaid:
                row.pop(name, None)
            if old.get("applied_pick") and pick_criterion(old) == pick_criterion(row):
                # The same condition (its shape, its labels changed): the choice it applied stays its own. Else the
                # condition left on the layer is the panel's change to apply: the next Filter takes it back.
                row["applied_pick"] = model._copy(old["applied_pick"])
        return modules, row

    def _stands_for(self, target):
        """The id of the layer of the project a target of a spatial filter stands for now, None when it is away: as
        well when a layer no list offers (a table without geometries) only bears its name, so that the form keeps it
        as its row does (``SpatialRow._unlisted``; fourth review of 20/12/2026: the form dropped it)."""
        layer = store.layer_of(target, self._project)
        if layer is None:
            return None
        spatial = getattr(layer, "isSpatial", None)
        if layer.id() != target.get("layer_id") and callable(spatial) and not spatial():
            return None
        return layer.id()

    def save_widget(self, module_id, description, row_id="", worth=False, said=(), ask=True, hold=False):
        """The widget ``description`` saved in the panel ``module_id``, in the place of ``row_id`` when given (its
        form, the agent's set_widget): its id, place, size and what it chose stay as ``_prepared_widget`` keeps them.
        ``ask``: a widget changed in its place asks the pass of a panel that applies by itself (``ask_moved``);
        ``hold``: set_widget of the agent, whose pass waits for the end of its turn (``ask_moved``)."""
        modules, row = self._prepared_widget(module_id, description, row_id, worth, said)
        old = next((item for module in modules for item in module["rows"] if row_id and item["id"] == row_id), None)
        self.save(model.with_row(modules, module_id, row))
        if ask and old is not None:
            # A widget changed in its place (the settings of its tile, its form saved again): a panel that applies by
            # itself takes back the condition it wrote and writes the new one, at the end of the session
            # (``ask_moved``). Asked nothing, the condition of the widget as it was stayed on the layers until the next
            # choice (review of #176). A name changed changes no condition: nothing is asked.
            self.ask_after_save(modules, module_id, hold=hold)
        was = old is not None and old.get("kind") == SIMILAR_OBJECTS and bool(old.get("near"))
        if was and not row.get("near"):  # another photo, another kind: what « Keep nearby » chose goes
            self._margin.near_soon(module_id, cleared=True, hold=hold)
        elif row.get("kind") == SIMILAR_OBJECTS and similar_objects.near_moved(old if was else None, row):
            self._margin.near_soon(module_id, hold=hold)
        return row

    def widget_command(self, generation, tab, command, row_id):
        if self._closed or generation != self._generation or self.tab(tab.module_id()) is not tab:
            return
        try:
            editor = getattr(self._dock, "_fm_layout_editor", None)
            if editor is not None and editor.handle_widget_command(command, row_id):
                return
            tab.flush()
            if command == "options":
                return self._inline.menu(row_id)
            if command == "edit":
                return self.edit_widget(tab.module_id(), row_id)
            if command == "add" or command.startswith("add:"):  # "add:values": a kind the empty panel offered
                return self.edit_widget(tab.module_id(), kind=command[4:])
            if command == "split":  # the split its panel proposes while it is edited
                return self.menu_command(tab.module_id(), "split")
            modules = self.modules()
            if command == "remove":
                gone = model.find_row(modules, row_id)[1]
                self.save(model.without_row(modules, row_id))
                self.ask_moved(modules, tab.module_id())  # a panel that applies by itself takes its condition back
                if gone.get("kind") == SIMILAR_OBJECTS and gone.get("near"):
                    self._margin.near_soon(tab.module_id(), cleared=True)  # what « Keep nearby » chose goes with it
            elif command in ("up", "down"):
                module, row = model.find_row(modules, row_id)
                index = next(n for n, item in enumerate(module["rows"]) if item["id"] == row_id)
                self.save(model.with_row(modules, module["id"], row, max(0, index + (-1 if command == "up" else 1))))
        except (model.ModuleError, WidgetError) as exc:
            tab.set_status(str(exc), error=True)

    def _take_bar(self, tab):
        """The user chooses in ``tab`` while the bar serves the section of FilterMate in the other half of the dock
        (each half chosen separately): Filter is for this choice. A click in a chart does not take the focus, which
        tells it otherwise (``_focus_changed``)."""
        if self._active is None and self._view is not None and self._view.apart:
            host = tab.host_id()
            if host in self._view.showing() and self._dock._fm_sections.is_open(host):
                self.section_opened(host)

    def _show_turns(self, modules=None):
        """« List · Card » on the results and the cards of every panel, as the panels work together now: not beside
        the card of the same choice, in the panel it works with too. The project is read once for them all."""
        modules = self.modules() if modules is None else modules
        for module_id, tab in self._tabs.items():
            tab.show_turns(self._mate_rows(module_id, modules))

    def _mate_rows(self, module_id, modules=None):
        """The rows of the panel ``module_id`` works with; none for a panel on its own. The results of one and the
        card of the other show one choice: neither offers to be turned into the other. The panel it works with is the
        one a feature chosen in it goes to (``_one_choice``, ``PanelDuos.of``): its mate in a duo, or the panel shown
        in the other half of the dock when the halves are chosen separately."""
        modules = self.modules() if modules is None else modules
        beside = [name for name in self._duos.of(module_id, modules) if name != module_id]
        return [row for module in modules if module["id"] in beside for row in module["rows"]]

    def _row_changed(self, generation, tab, row, ask=True, hold=False):
        """Save a row its tab changed; for a panel that applies by itself, a choice that changes what it writes asks
        for its pass (``_auto_apply``).

        Args:
            ask: False for a choice saved without asking for a pass (held during a pass that was canceled).
            hold: A call of the agent made this choice (« Keep nearby », ``PanelActions.near``), not the user.
        """
        if self._closed or self._loading or generation != self._generation or self._tabs.get(tab.module_id()) is not tab:
            return
        module_id = tab.module_id()
        before = next((module for module in self.modules() if module["id"] == module_id), None)
        result = getattr(self, "_saving_result", False) or self._drawing
        saved = next((item for item in before["rows"] if item.get("id") == row.get("id")), None) if before else None
        # The handle of a section, a segment of the values of a zone, the layers to filter ticked in a spatial filter
        # that holds no choice: saved, but no choice made in this panel. The selection of EXPLORING and the shared
        # bar stay where they are.
        # So are the results made a card, or a card the results (« List · Card », ``choosers.switched``).
        if not result and not (saved is not None and (
                model.shows_only(saved, row) or shared_choice.ticks_only(saved, row, before["rows"])
                or choosers.turned(saved, row))):
            self._take_map()
            self._take_bar(tab)
        if self._feedback is not None and not result and before is not None and before.get("auto"):
            # A panel that applies by itself loses no choice to an operation under way: the row is saved when it is
            # over (with its result, ``_apply_report``), the last value of each row only, and its pass follows.
            held = self._held.setdefault(module_id, {})
            held.pop(row["id"], None)  # in the order of the last gesture on each row (``_apply_report``)
            held[row["id"]] = model._copy(row)
            if row.get("kind") == SIMILAR_OBJECTS and similar_objects.near_moved(saved, row):
                # « Keep nearby » made again once the operation is over and this row saved (``near_soon`` waits)
                self._margin.near_soon(module_id, cleared=bool(saved and saved.get("near")) and not row.get("near"))
            return
        if not result:
            self._held.get(module_id, {}).pop(row["id"], None)  # the last gesture on a row wins
        if (not result and before is not None and before.get("auto") and self._handing_stages != module_id
                and before.get("applied_settings") == settings(before)):
            from ...adapters.modules import runner
            if not runner.can_undo(module_id):
                # What its layers hold, said by its rows before this choice: Undo of its first pass gives them back
                runner.hold_first_rows(module_id, before["rows"])
        try:
            modules = model.replaced_row(self.modules(), row)
            followers = [] if result else self._one_choice(modules, module_id, before, row)
            for other in followers:
                modules = model.replaced_row(modules, other)
            if self._handing_stages == module_id:
                modules = self._keep_applied(modules, module_id)
            self.save(modules)
        except model.ModuleError as exc:
            saved = next((module for module in self.modules() if module["id"] == module_id), None)
            if saved is not None:
                drawing, self._drawing = self._drawing, True
                try:
                    tab.set_module(saved)
                finally:
                    self._drawing = drawing
            tab.set_status(str(exc), error=True)
            return
        if not result and row.get("kind") == SIMILAR_OBJECTS and similar_objects.near_moved(saved, row):
            # « Keep nearby »: the features near the objects kept are the choice of the duo, made again
            self._margin.near_soon(module_id, cleared=bool(saved and saved.get("near")) and not row.get("near"))
        after = next((module for module in modules if module["id"] == module_id), None)
        # Only a choice of the user that changes what the panel writes: neither a row folded or titled, nor what a
        # pass, an Undo or an Unfilter hands back to the rows (their stages, an operation's own result, a saved
        # description drawn again).
        if (not ask or before is None or after is None or self._handing_stages == module_id or result
                or settings(before) == settings(after)):
            return
        self._follower.chosen(tab.host_id(), row.get("layer_id") or "")
        mates = {module["id"] for module in modules if module.get("auto") and module["id"] != module_id
                 and any(other["id"] in {item["id"] for item in module["rows"]} for other in followers)}
        names = (module_id, *mates) if before.get("auto") else tuple(mates)
        # One choice that asks for the pass of several panels: their steps are one for Undo (``DuoActions.asked``).
        # With those of a gesture still waiting, when there is one: both were asked before any pass ran.
        lot = next((self._auto[name] for name in names if self._auto.get(name) is not None),
                   {} if len(names) > 1 else None)
        for name in names:
            self._tries.pop(name, None)
            self._auto[name] = lot
            self._auto_timer.start(0)
        if hold:
            self._hold(names)
        else:
            self._let_go(names)
        if not before.get("auto"):  # it waits for Filter: the map shows what it would keep
            self._driver.select_waiting(tab.host_id(), store.layer_of(row))
        else:  # it filters by itself: what the other panels wait for is selected with its new choice
            self._driver.reselect()

    @staticmethod
    def _held_choice(row, began, before):
        """A row held during a pass is a copy of all it said then. Sorted or shown otherwise without another choice,
        the results and a card say again the feature they held when the pass began: it may have gone since with a
        choice made in the other one, and would come back in its place.

        Args:
            began: The row when the pass began.
            before: The panel now, with the rows held before this one.
        """
        now = next((item for item in (before or {}).get("rows", ()) if item["id"] == row["id"]), None)
        if (row.get("kind") not in choosers.CARDS or began is None or now is None
                or row.get("chosen") != began.get("chosen") or row.get("chosen") == now.get("chosen")):
            return row
        chosen = now.get("chosen") or []
        return choosers.choose(row, *((chosen[0], now.get("name", "")) if chosen else ()))

    def _one_choice(self, modules, module_id, before, row):
        """The results and the cards of the duo that show the choice of ``row``, without the one they held: a feature
        chosen in one of them is the only one asked, or the filter would keep what both chose, nothing."""
        if row.get("kind") not in choosers.CARDS:
            return []
        was = next((item for item in (before or {}).get("rows", ()) if item["id"] == row["id"]), None)
        if was is None or was.get("chosen") == row.get("chosen"):
            return []  # sorted, or shown otherwise: no other choice
        panels = self._duos.of(module_id, modules)
        return [choosers.choose(other) for module in modules if module["id"] in panels
                for other in choosers.other_views(row, module["rows"])]

    def _feature_asked(self, generation, tab, row_id, key, name):
        """A line of the results clicked: the card of a feature beside them shows it, in this panel or in the one it
        works with; without one, the results choose it themselves."""
        if self._closed or generation != self._generation or self._tabs.get(tab.module_id()) is not tab:
            return
        modules = {module["id"]: module for module in self.modules()}
        asking = next((row for row in modules[tab.module_id()]["rows"] if row["id"] == row_id), None)
        if asking is None:
            return
        views = [(self._tabs[panel], row) for panel in self._duos.of(tab.module_id(), list(modules.values()))
                 if panel in self._tabs for row in modules[panel]["rows"] if choosers.same_choice(asking, row)]
        if key is None:  # clicked again: none, whichever of them held it (``_one_choice`` takes the others back)
            page, row = next((view for view in views if view[1].get("chosen")), (None, None))
            if row is not None:
                self._row_changed(generation, page, choosers.choose(row))
            return
        page, row = next((view for view in views if view[1]["kind"] == choosers.RECORD), (tab, asking))
        self._row_changed(generation, page, choosers.choose(row, key, name))

    def _pick_changed(self, generation, tab, row_id):
        """A bar clicked in a chart of a panel that applies by itself is a choice as any other: it asks for the pass,
        after the pause of the other rows (clicks close together make one pass). Clicked again, no choice: the pass
        takes its condition back. A chart whose choice stays a selection (``pick_refusal``) asks nothing, and a panel
        without the option waits for Filter, as before.

        During an operation, the chart keeps the choice it shows, over what the result draws, and the pass follows
        it (``_apply_report``, ``_release``): the last gesture wins, as for a row.
        """
        if (self._closed or self._loading or self._drawing or generation != self._generation
                or self._tabs.get(tab.module_id()) is not tab):
            return
        self._take_map()
        self._take_bar(tab)
        module_id = tab.module_id()
        module = next((item for item in self.modules() if item["id"] == module_id), None)
        row = next((item for item in (module or {}).get("rows", ()) if item["id"] == row_id), None)
        if module is None or not module.get("auto") or row is None or not row.get("on", True):
            return
        from ...adapters.modules.rows import pick_field_refusal
        if pick_refusal(row, lambda item: pick_field_refusal(item, self._project)):
            return  # its click selects
        if self._feedback is not None:
            self._held_picks.setdefault(module_id, set()).add(row_id)
            return
        self._tries.pop(module_id, None)
        self._auto.setdefault(module_id, None)
        self._let_go((module_id,))
        self._auto_timer.start(APPLY_DELAY_MS)

    def _auto_apply(self):
        """Start the pass of the panels that apply by themselves and asked for it, as Filter would.

        One pass at a time: the others wait for it (``_release``), as a pass asked while FilterMate is busy waits
        for it to be free. Never during the editing session of the panel, nor for a panel whose choice is invalid,
        nor for what its layers already hold.
        """
        if self._closed or self._loading or not any(name not in self._turn_held for name in self._auto):
            return  # none, or only passes that wait for the end of a turn of the agent (``release_turn``)
        from ...adapters.modules import runner
        from ...adapters.public_api import operations
        # What PanelPass.start and run_native_filter refuse too (an operation of the API, a server filter prepared)
        # and between the two passes of a duo, that one of another panel would part; nor while a click on the map is
        # heard, the loop of Qt turning (a remote cloud read): the pass would write the filter of the cloud read
        if (self._feedback is not None or self._duos.running or self._margin.reading or self._filtering_busy()
                or operations.busy_reason()):
            self._auto_timer.start(AUTO_RETRY_MS)
            return
        behind = False  # a pass a move or a split owes waits for a session: those it owes after it wait behind it
        for module_id in list(self._auto):
            if self._feedback is not None:
                return  # a pass started: the next ones when it is over
            if module_id not in self._auto:
                continue  # dropped meanwhile: the follower of a pass refused at once (``_release``)
            if module_id in self._turn_held:
                continue  # asked by a call of the agent: at the end of its turn (``release_turn``)
            lot = self._auto.pop(module_id)
            owed, agent = module_id in self._owed, module_id in self._by_agent
            self._owed.discard(module_id)
            self._forget_asks()
            module = next((item for item in self.modules() if item["id"] == module_id), None)
            if self._tabs.get(module_id) is None or module is None or not module.get("auto"):
                continue
            if module_id in self._deferred:  # it waits for the end of a session behind a panel asked before it, or after
                if owed:  # its split: its pass is then, whatever becomes of that split; those asked after it too
                    self._deferred[module_id] = (*self._deferred[module_id], module_id)
                    behind = True
                continue
            hosts = {model.section_key(module_id)} | {self._widget_host(module_id, row["id"]) for row in module["rows"]}
            if (owed and (behind or self._in_session(module_id))) or any(self._panel_editing(host) for host in hosts):
                if owed:  # a session opened before the pass a move or a split asked: at its end (``_resume_auto``)
                    self._deferred[module_id] = (*self._deferred.pop(module_id, ()), module_id)
                    behind = True
                    if agent:
                        self._by_agent.add(module_id)
                continue
            following = module_id in self._following
            self._following.discard(module_id)
            picked = settings(self._picked(module, self._tabs[module_id]))
            if (not following and module.get("applied_settings") == picked
                    and runner.state_of(module, self._project) == "applied"):
                continue  # changed and changed back meanwhile (a choice its charts show too): a pass would write it
            followers = self._followers(module_id)
            if followers:
                # The spatial filter of the other panel reads what this one keeps: its pass again, right after, in
                # the same step of Undo (``apply_plan.follows``, as Filter of the bar runs them, ``DuoActions``)
                lot = {} if lot is None else lot
                for name in followers:
                    if not agent:
                        self._by_agent.discard(name)
                    elif name not in self._auto:  # else asked already, by who asked it
                        self._by_agent.add(name)
                    self._auto.pop(name, None)
                    self._auto[name] = lot
                    self._following.add(name)
                    self._turn_held.discard(name)  # with the pass it follows, even one the agent asked
            self._owed_run = module_id if owed else None  # asked again when not ready, it stays owed
            self._agent_run = module_id if agent else None  # and the agent's
            self.run(module_id, "filter", auto=True, lot=lot)

    def _followers(self, module_id):
        """The panel of the duo of ``module_id`` that applies by itself and whose spatial filter reads what it keeps
        (``apply_plan.follows``): its pass follows each of ``module_id``."""
        modules = {module["id"]: module for module in self.modules()}
        if module_id not in modules:
            return []
        return [name for name in self._duos.of(module_id, list(modules.values()))
                if name != module_id and name in modules and modules[name].get("auto") and self._tabs.get(name)
                and follows(modules[name]["rows"], modules[module_id]["rows"])]

    def can_move_row(self, source, target, row_id):
        if (self._closed or self._loading or self._feedback is not None or not store.writable()
                or source not in self._tabs.values() or target not in self._tabs.values()):
            return False
        try:
            module, _ = model.find_row(self.modules(), row_id)
            if module["id"] != source.module_id():
                return False
            model.moved_row(self.modules(), row_id, target.module_id(), 0)
            return True
        except model.ModuleError:
            return False

    def move_row(self, generation, source, target, row_id, index):
        if generation != self._generation or not self.can_move_row(source, target, row_id):
            return
        try:
            self._flush_tabs()
            before = self.modules()
            self.save(model.moved_row(before, row_id, target.module_id(), index))
        except (model.ModuleError, WidgetError) as exc:
            target.set_status(str(exc), error=True)
            return
        self.ask_moved(before, source.module_id(), target.module_id())

    def ask_moved(self, before, *names, hold=False):
        """A widget given from the panel ``names[0]`` to ``names[1]`` (« Move to ▸ », a drop on the map of the
        relations, the other half of a duo); ``before``: the panels just before the move. Those of them that apply by
        themselves and whose conditions the move changed take back what went away, then write it again where it went,
        the one it left first, in one step of Undo, as after a split (``split``): the other one would start from the
        condition it still holds there, the same text, which its pass then took off (two reviews of #162, by passes;
        not the order of Filter of the bar, ``apply_plan.pass_order``). Asked nothing, the condition of the widget
        stayed on the layers of the panel it left, and no choice there took it back (follow-up of lot 6, 23/12/2026).
        Asked too for a widget removed or changed in its place (``names``: its panel alone; its form, the settings of its
        tile) and for a split made by the agent (the panel split, then those it made): their condition stayed on the
        layers as well. A panel back at the end of the session to what it held before asks nothing, unless it held a
        value it had not applied (a choice whose pass a session dropped): its pass applies it too (left, see the plan
        of lot 6).

        In a layout session whose Discard would give back something of either of them (``_in_session``) no pass starts:
        both wait for its end, in this order (``_resume_auto``); one taken back by Undo or Discard asks nothing. Only what the move changed asks: a
        value changed in the session stays unapplied, as it would without the move (review of lot 6).

        ``hold``: asked by a call of the agent, the pass waits for the end of its turn (``release_turn``): started in the
        middle of it, it refused the next call (« Wait for the filtering operation… ») and ended after the record of the
        turn, whose Undo then left the panel as changed by the user (decision of Simon of 24/12/2026)."""
        if self._closed or self._loading:
            return
        was = {module["id"]: module for module in before}
        present = {module["id"]: module for module in self.modules()}
        asked = []
        for name in names:
            module = present.get(name)
            if module is None or not module.get("auto") or self._tabs.get(name) is None:
                continue  # a panel that waits for Filter
            now = settings(module)
            if (name in was and settings(was[name]) == now) or module.get("applied_settings") == now:
                continue  # a widget that chose nothing, or a panel that holds what it applied: nothing to write
            asked.append(name)
        if not asked:
            return
        if any(self._in_session(name) for name in asked):
            # With what a split, a merge or a move of the session asked first, at its end, in this order
            # Once each: the form of a widget asks again after each pause in typing
            _queue(self._deferred, asked, lambda name: tuple(dict.fromkeys((*self._deferred.get(name, ()), name))))
            if hold:
                self._by_agent.update(asked)
            else:
                self._by_agent.difference_update(asked)
            return
        # With the steps of a gesture still waiting, when there is one, as a choice that asks several passes
        lot = next((self._auto[name] for name in asked if self._auto.get(name) is not None),
                   {} if len(asked) > 1 else None)
        for name in asked:
            self._tries.pop(name, None)
            self._owed.add(name)
        _queue(self._auto, asked, lambda _name: lot)
        if hold:
            self._hold(asked)
        else:
            self._let_go(asked)
        self._auto_timer.start(APPLY_DELAY_MS)

    def _hold(self, names):
        """A call of the agent asks the passes of ``names``: at the end of its turn, and none of them filters a layer
        protected from it."""
        self._by_agent.update(names)
        if self._turn_open:
            self._turn_held.update(names)

    def _let_go(self, names):
        """The user asks the passes of ``names``: at once, though a call of the agent asked them before (``hold``), with
        those held that wait before them. The panel a widget left passes before the one it went to (``ask_moved``): a
        choice in the second one alone made it pass first, and the condition moved was lost (review of 24/12/2026)."""
        self._by_agent.difference_update(names)
        if self._turn_held.isdisjoint(names):
            return
        order = list(self._auto)
        last = max((order.index(name) for name in names if name in self._auto), default=-1)
        self._turn_held.difference_update(names, order[:last + 1])

    def _forget_asks(self):
        """A pass that waits no more, done or dropped, leaves nothing of who asked it: the next one of its panel, asked
        by the user, was refused the layers protected from the agent."""
        self._by_agent.intersection_update({*self._auto, *self._deferred})

    def settle_choices(self):
        """The choices of the user whose pause is not over, written now, as their timers would in an instant: a turn of
        the agent photographs the panels (``TurnCheckpoint.begin``), and what it does not find there is taken for its
        own. A value typed without Enter, a handle of a histogram still held are no choice yet, and the call may well
        be refused: they are left alone."""
        self._flush_bands()
        for tab in list(self._tabs.values()):
            tab.settle()

    def begin_turn(self):
        """A turn of the agent opens (``TurnCheckpoint.begin``): the passes its calls ask (``hold``) wait for its end.
        Out of one (a script, a bench that runs the tools alone), they start at once: nothing would let them go."""
        self._turn_open = True

    def release_turn(self, start=True):
        """The turn of the agent is over: the passes its calls asked (``hold``) start now, in the order they were
        asked, as one asked at the time. True when one waits for it (``passes_pending`` then says when they are over).
        ``start`` False: its project closes, they go with it."""
        self._turn_open = False
        held, self._turn_held = self._turn_held, set()
        held = {name for name in held if name in self._auto}
        if not start:
            for name in held:
                del self._auto[name]
                self._owed.discard(name)
            self._forget_asks()
            return False
        if held and not (self._closed or self._loading):
            self._auto_timer.start(0)
        return bool(held)

    def passes_pending(self):
        """A pass of a panel that applies by itself runs, or waits for its turn: the end of a turn of the agent waits
        for those its calls asked (``adapters/agent/turn_checkpoint.py``)."""
        return not (self._closed or self._loading) and (self._feedback is not None or any(
            name not in self._turn_held for name in self._auto))

    def ask_after_save(self, before, module_id, hold=False):
        """``ask_moved`` for a widget saved in its place: the save is done, so a pass that cannot be asked is only
        logged, never said as a save that failed (review: the form then kept a write already made as pending)."""
        try:
            self.ask_moved(before, module_id, hold=hold)
        except Exception:  # noqa: BLE001 - saved: the panel waits for its next choice, as before
            logger.warning("No pass asked for the panel %s after a widget saved", module_id, exc_info=True)

    def _found_again(self, module_id, module):
        """A panel with the id of one deleted in the session of every panel while its pass waited there (``_remove``):
        the same one given back by Undo finds its pass again, in its place while it is still there; another one made
        with that id (ids are used again) takes none, which stays aside for the one deleted."""
        kept = self._gone[module_id]
        index = next((index for index, (was, _made) in enumerate(kept) if was == module), None)
        if index is None:
            self._deferred.pop(module_id, None)
            return
        self._deferred[module_id] = kept.pop(index)[1]
        if not kept:
            del self._gone[module_id]

    # --- « Ask the agent about … » (26/12/2026) -----------------------------------------------------------------------

    def asks_agent(self):
        """Whether the menu of a panel and of a widget offers to ask the agent about it: this dock has AGENT, and no
        layout is being edited (the agent changes no panel during a session: adapters/agent/modules_tools.py)."""
        if self._closed or getattr(self._dock, "_agent_chat", None) is None:
            return False
        editor = getattr(self._dock, "_fm_layout_editor", None)
        return not (editor is not None and editor.editing)

    def ask_label(self, row_id):
        """The entry of the menu of the panel, or of the widget, ``row_id`` (``m1``, ``m1.w3``); "" when there is nobody
        to ask or nothing to name."""
        found = agent_ask.named(self.modules(), *agent_ask.parts(row_id)) if self.asks_agent() else None
        if found is None:
            return ""
        name = found[0].replace("&", "&&")  # a menu reads one « & » as the mark of a shortcut
        try:
            return _tr("Ask the agent about “{}”…").format(name)
        except (IndexError, KeyError, ValueError):  # a translation whose mark is broken
            return "Ask the agent about “{}”…".format(name)

    def ask_agent(self, row_id):
        """AGENT in view with the panel, or the widget, ``row_id`` named in the request: its title for the user, its id
        for the agent (core/modules/agent_ask.py). Written, not sent: the user types what they want after it."""
        module_id, widget_id = agent_ask.parts(row_id)
        found = agent_ask.named(self.modules(), module_id, widget_id) if self.asks_agent() else None
        if found is None:
            return False
        words = _tr("Widget “{title}” ({id}): ") if widget_id else _tr("Panel “{title}” ({id}): ")
        try:
            text = words.format(title=found[0], id=found[1])
        except (IndexError, KeyError, ValueError):
            text = ""
        if "(" + found[1] + ")" not in text:  # a translation that lost the id: the agent would not know which is meant
            text = "“{}” ({}): ".format(*found)
        try:
            return bool(self._dock._agent_chat.ask_about(text))
        except Exception:  # noqa: BLE001 - an entry of a menu never raises into Qt
            logger.warning("The agent could not be asked about %s", row_id, exc_info=True)
            return False

    def split_proposal(self, module_id, modules=None):
        """The split proposed for a panel of many widgets (``core/modules/split.py``), in the order it shows them;
        None for a panel a dock shows whole, a project that can take no panel more, or one that cannot be written.

        Args:
            modules: The panels of the project when the caller has just read them (``_say_splits``).
        """
        if self._closed or self._loading or not store.writable():
            return None
        modules = self.modules() if modules is None else modules
        module = next((item for item in modules if item["id"] == module_id), None)
        if module is None or len(model.widget_rows(module["rows"])) < split.SPLIT_FROM:
            return None
        try:
            return split.proposal(module, self._shown_order(module_id) or None,
                                  room=model.MAX_MODULES - len(modules))
        except Exception:  # noqa: BLE001 - a proposal is an offer: a panel it cannot read is not offered a split
            logger.debug("split proposal of %s", module_id, exc_info=True)
            return None

    def split_words(self, module_id, found):
        """What a split would make of the panel, said before it is made: how it cuts, then a line per panel."""
        module = next(item for item in self.modules() if item["id"] == module_id)
        lines = [_tr(split.REASONS[found.how])] if split.REASONS.get(found.how) else []
        for index, part in enumerate(found.parts):
            title = split.titled(part, _tr) if index else module["title"]
            lines.append(_tr("• {title} · {count} widget(s)").format(title=title, count=len(part.rows)))
        return "\n".join(lines)

    def split(self, module_id, parts=None, shown=None):
        """Make several panels of one: the split proposed for it, or the ``parts`` a caller describes
        (``split.chosen``). The new panels come right after it, with its place, its icon and its options; their
        widgets keep their choices.

        ``shown`` is the proposal the user was shown and confirmed: another one is not made in its place (a panel
        made or a widget moved meanwhile changes what is proposed).

        With the layout editor, the split is a step of a session of every panel: Undo and Discard take it back, and
        the widgets are moved from a panel to the other before Done.

        Returns:
            The ids of the panels made; empty when the session could not be had (said there).

        Raises:
            ModuleError: Nothing to split, parts that cannot be had, a project that is full or cannot be written.
        """
        tab = self.tab(module_id)
        if tab is None:
            raise model.ModuleError(f"No module {module_id!r} in this project.")
        if not store.writable():
            raise model.ModuleError(_tr("This project uses a newer custom panel format."))
        self._flush_tabs()
        found = (split.chosen(next(item for item in self.modules() if item["id"] == module_id), parts)
                 if parts is not None else self.split_proposal(module_id))
        if found is None:
            raise model.ModuleError(_tr("A dock shows this panel whole: there is nothing to split."))
        if shown is not None and found != shown:
            raise model.ModuleError(_tr("The panel changed: look at its split again."))
        split.made(self.modules(), module_id, found, _tr)  # what cannot be made is said before a session opens
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None and not (editor.editing and editor.editing_host is None):
            if not editor.begin_panel(tab.host_id()) or not editor.widen():
                return ()
        modules, created = split.made(self.modules(), module_id, found, _tr, store.retired())
        for index, module in enumerate(modules):
            if module["id"] in created:  # nothing applied yet, as a panel made in the dock (``create``)
                modules[index] = dict(module, applied_settings=settings(dict(module, rows=[])))
        left = _row_ids(next(item for item in self.modules() if item["id"] == module_id))
        saved = self.save(modules) or ()
        # The panels that apply by themselves take back what moved away, then write it again where it went: the
        # layers end with the filter they had (a pass at a time, the source first). In an editing session no pass
        # starts (``_auto_apply``): these wait for its end (``_resume_auto``). Dropped, they left the condition of a
        # widget moved away with the panel it came from, a filter nobody could take back (review of 2026-12-14).
        waits = editor is not None and editor.editing
        for module in saved:
            if (module["id"] == module_id or module["id"] in created) and module.get("auto") \
                    and module.get("applied_settings") != settings(module):
                if waits:  # with what a move of the session asked first, in its place (``ask_moved``)
                    asked = created
                    if module["id"] == module_id:
                        start = editor.module_at_start(module_id) or {"rows": ()}  # made since, it applied nothing
                        asked = [(row_id, settings(start)) for row_id in (left & _row_ids(start)) - _row_ids(module)]
                    self._deferred[module["id"]] = (*self._deferred.get(module["id"], ()), *asked)
                    self._by_agent.discard(module["id"])
                else:
                    self._auto[module["id"]] = None
                    self._owed.add(module["id"])
                    self._let_go((module["id"],))
        if self._auto:
            self._auto_timer.start(APPLY_DELAY_MS)
        return created

    def rename(self, module_id, title):
        self.save(model.changed_module(self.modules(), module_id, title=title))

    def rename_from_tab(self, key):
        """A double click on the tab or the chip of a section (22/12/2026, « Autour »): for a custom panel, the little
        form of « Rename… » under the pointer, out of a session as in one. False for a section that is no panel here."""
        if self._closed or not str(key).startswith("module_"):
            return False
        module_id = str(key)[len("module_"):]
        if self.tab(module_id) is None or not any(module["id"] == module_id for module in self.modules()):
            return False
        self.menu_command(module_id, "rename")
        return True

    def set_icon(self, module_id, icon):
        self.save(model.changed_module(self.modules(), module_id, icon=icon))

    def move(self, module_id, place):
        editor = getattr(self._dock, "_fm_layout_editor", None)
        module = next((item for item in self.modules() if item["id"] == module_id), None)
        if module is None:
            raise model.ModuleError(_tr("This panel no longer exists."))
        if module.get("place") != place:  # the other stack parts its duo
            self._zone_kept(self.modules(), model.changed_module(self.modules(), module_id, place=place), moved=True)
            if editor is not None:
                editor.links_change(module_id)  # the session of the duo ends first
                self._zone_kept(self.modules(), model.changed_module(self.modules(), module_id, place=place),
                                moved=True)  # as the session left them
        self.save(model.changed_module(self.modules(), module_id, place=place))

    @staticmethod
    def _with_mate(modules, module_id, mate_id):
        """The panels once ``module_id`` and ``mate_id`` open together (``model.with_duo``). A partner of the same stack
        goes to the other one first, in the same step: « Move to the top / bottom » is gone from the menu since lot 3
        of the proposal of 21/12/2026, and the row of tabs, where the halves open together, moves no panel."""
        if ModulesController._moves(modules, module_id, mate_id):
            place = next(module["place"] for module in modules if module["id"] == module_id)
            modules = model.changed_module(modules, mate_id, place="bottom" if place == "top" else "top")
        return model.with_duo(modules, module_id, mate_id)

    @staticmethod
    def _moves(modules, module_id, mate_id):
        """Whether ``mate_id`` is a panel of the stack of ``module_id``, which goes to the other one to open with it."""
        places = {module["id"]: module["place"] for module in modules}
        return bool(mate_id and mate_id != duos.FILTERING and module_id in places
                    and places.get(mate_id) == places[module_id])

    def set_mate(self, module_id, mate_id=""):
        """``module_id`` and ``mate_id``, another panel or FILTERING, open together from now on, and now; with no
        ``mate_id``, ``module_id`` opens alone again. A panel of the same stack goes to the other one (``_with_mate``)."""
        modules = self.modules()
        moved = self._moves(modules, module_id, mate_id)
        if moved and self.working():  # a panel that changes its stack, as the chain and « Above FILTERING »
            raise model.ModuleError(_tr("Wait for filtering to finish."))
        self._zone_kept(modules, self._with_mate(modules, module_id, mate_id), moved=moved)
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None and self._with_mate(modules, module_id, mate_id) != modules:  # refused before it ends
            editor.links_change(module_id, mate_id, model.mate(modules, module_id))
            modules = self.modules()
            self._zone_kept(modules, self._with_mate(modules, module_id, mate_id), moved=moved)  # as left
        self.save(self._with_mate(self.modules(), module_id, mate_id))
        if mate_id:
            self.open_pair(module_id, mate_id, by_user=True)  # a menu of the tab

    def open_pair(self, module_id, mate_id, by_user=False):
        """``module_id`` and ``mate_id``, which open together from now on, show together now. ``by_user``: asked by a
        click, they take the dock from AGENT; opened by the program, they wait there."""
        sections = self._dock._fm_sections
        # The one asked from stays, or opens: the other one comes beside it, even when it was open already
        sections.open_section(model.section_key(module_id), by_user=by_user)
        if self._view is not None and self._view.apart:  # each half is opened by itself
            sections.open_section(mate_id if mate_id == duos.FILTERING else model.section_key(mate_id),
                                  by_user=by_user)
        sections.pair(model.section_key(module_id))
        # What stands beside it is open now: FILTERING takes its short form under the panel at once, the relation
        # and the distance in the band (it kept its long one, on the active layer, until the first choice)
        sections.halves_changed()
        if mate_id == duos.FILTERING:
            self.source_follows(module_id)

    @staticmethod
    def _read_layers(modules, module_id):
        """The layers the widgets of ``module_id`` read, each once, in the order of its rows."""
        module = next((item for item in modules if item["id"] == module_id), None)
        if module is None:
            return []
        return list(dict.fromkeys(row.get("layer_id") for row in model.widget_rows(module["rows"])
                                  if row.get("layer_id")))

    def source_follows(self, module_id):
        """FILTERING under ``module_id`` takes the layer its widgets read as its source before anything is chosen
        there, as it does at the first choice (``ChoiceFollower``): its layers to filter are then set for that layer,
        not for the one that happened to be active, which the first choice left behind with what was set for it
        (audit of 20/12/2026). A panel that reads several layers waits for the choice that says which."""
        if self._view is None or self._view.explorer() != model.section_key(module_id):
            # Not the panel that shows above FILTERING now (closed, out of the dock, FILTERING folded, a dock without
            # its row of tabs): the active layer and the source do not move under the hands of the user for it
            return
        tab = self.tab(module_id)
        layers = self._read_layers(self.modules(), module_id)
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None and any(editor.is_editing(key) for key in ("exploring", duos.FILTERING)):
            return  # their rows are being rearranged: another layer would rebuild them under the session
        if tab is not None and len(layers) == 1:
            self._follower.leads(tab.host_id(), layers[0])

    def _explorer_chosen(self, key):
        """The user put the panel of the section ``key`` above FILTERING by its tab, in the place of another one or of
        EXPLORING: FILTERING takes the layer it reads as its source at once (``source_follows``), with the layers to
        filter, the relation and the distance it was set to under the panel of before where that layer has none of
        its own (``ChoiceFollower._keep_filtering``; decided on 20/12/2026, « Tout garder »). Until then it waited
        for the first choice made in the panel, and showed the options of another layer under it."""
        if self._closed or self._loading or not isinstance(key, str) or not key.startswith("module_"):
            return
        self.source_follows(key[7:])

    def link(self, above, below):
        """The chain of the splitter closes on the two panels that show (``DuoView.pull``): the project says they open
        together from now on. ``above``: the section of a panel of the upper stack; ``below``: the one of a panel of
        the lower stack, or FILTERING. Each leaves the duo it was in. True when they are a duo.

        Refused, with the reason said in the panel above and the chain left as it is: while a panel works or asks,
        and when a panel would lose the zone it keeps for a raster, that only the panel it leaves reads (``settled``
        takes such a zone out, and no Undo brings it back). Nothing is said while the project loads or closes."""
        prefix = len("module_")
        module_id, mate_id = above[prefix:], below if below == duos.FILTERING else below[prefix:]
        modules = self.modules()
        if (module_id in model.explorers(modules) if mate_id == duos.FILTERING
                else model.mate(modules, module_id) == mate_id):
            return True
        try:
            if self.working():
                raise model.ModuleError(_tr("Wait for the filtering operation of this panel to finish."))
            wanted = model.with_duo(modules, module_id, mate_id)
            self._zone_kept(modules, wanted)
            saved = self.save(wanted)
            # A duo it undid: « Duo undone: Undo » in the upper panel for a few seconds (Simon, 18/12/2026)
            try:
                offer_link_undo(self, module_id, modules, saved, duo_links.broken_by(modules, module_id, mate_id))
            except Exception:  # the duo is written: a line that cannot show does not make the link fail
                logger.warning("No « Duo undone » line after the chain", exc_info=True)
            return saved is not None
        except (model.ModuleError, WidgetError) as exc:
            tab = self.tab(module_id)
            if tab is not None:
                tab.set_status(str(exc), error=True)
            return False

    @staticmethod
    def _zone_left(modules, wanted):
        """(the panel that would lose a zone, the one it opens with now) once the panels are ``wanted``; None when
        every zone keeps a widget that reads its raster."""
        rows = {module["id"]: len(module["rows"]) for module in model.settled(modules)}
        titles = {module["id"]: module["title"] for module in modules}
        for module in model.settled(wanted):
            if len(module["rows"]) < rows.get(module["id"], 0):
                return module["title"], titles.get(model.mate(modules, module["id"]), "")
        return None

    def _zone_kept(self, modules, wanted, moved=False):
        """Refuses the panels ``wanted`` when one of them would lose the zone it keeps for a raster (``_zone_left``):
        ``settled`` takes out the zone no widget of its duo reads any more, and no Undo brings it back. Asked by every
        gesture that parts a duo: the chain, « Open with FILTERING », and since the audit of 21/12/2026 « Move to the
        top / bottom » (``moved``), « Opens with » and « New panel below… », which took the zone without a word."""
        left = self._zone_left(modules, wanted)
        if left is not None:
            text = (_tr("Not moved: “{panel}” would lose its zone, which “{mate}” reads.") if moved
                    else _tr("Not linked: “{panel}” would lose its zone, which “{mate}” reads."))
            raise model.ModuleError(text.format(panel=left[0], mate=left[1]))

    def fill_mates(self, menu, module_id):
        """The panels ``module_id`` can open with, in ``menu`` (« Opens with »), the one it has checked; a panel taken by
        another duo says so, and is taken from it when chosen. Those of the other stack first, then those of its own,
        which go to the other stack when chosen (``_with_mate``): « Move to the top / bottom » is gone (lot 3)."""
        modules = self.modules()
        module = next((item for item in modules if item["id"] == module_id), None)
        if module is None:
            return
        mates, titles = duos.both_ways(model.duos(modules)), {item["id"]: item["title"] for item in modules}
        # Not while a panel works or asks: a panel of the same stack would change its stack under it (review of lot 3)
        possible, explores = store.writable() and not self.working(), module_id in roles.explorers(modules)
        generation = self._generation  # a menu left open while another project is read does nothing there

        def entry(name, text, run, checked=None, enabled=None):
            action = menu.addAction(text)
            action.setObjectName("action_panel_mate_" + name)
            action.setEnabled(possible if enabled is None else enabled)
            if checked is not None:
                action.setCheckable(True)
                action.setChecked(checked)
            if action.isEnabled():  # Qt 5 says « triggered » of a greyed entry asked by code: it does nothing then
                action.triggered.connect(lambda _checked=False: self._ask_mate(module_id, run, generation))

        alone = module_id not in mates and not explores
        # Checked for a panel that filters by itself, which opens alone: a click on it takes nothing away, and the
        # link to FILTERING the project keeps for it holds again once no layer is ticked (review of 21/12/2026)
        kept = alone and module_id in model.explorers(modules)
        entry("none", _tr("No other panel"), (lambda: None) if kept else (lambda: self.set_mate(module_id)),
              checked=alone)
        # FILTERING is not a partner here: « Placement ▸ Above FILTERING » puts a panel above it (lot 3, decision 2 of
        # 21/12/2026). The panels of its own stack come after, and say they change their stack; only those of the dock:
        # out of it (the panels window, a panel of QGIS), a panel that changes its stack comes back to it first.
        others = [other for other in modules if other["place"] != module["place"]]
        if not self.out_of_dock(module_id):
            others += [other for other in modules if other["place"] == module["place"] and other["id"] != module_id
                       and not self.out_of_dock(other["id"])]
        moves = _tr("{title} (comes below)") if module["place"] == "top" else _tr("{title} (comes above)")
        for other in others:
            taken = mates.get(other["id"], module_id)
            text = moves.format(title=other["title"]) if other["place"] == module["place"] else other["title"]
            if taken != module_id:  # taken from its duo when chosen: said, as it changes its stack (review of lot 3)
                text = _tr("{title} (now with “{mate}”)").format(title=text, mate=titles[taken])
            entry(other["id"], text.replace("&", "&&"), lambda name=other["id"]: self.set_mate(module_id, name),
                  checked=mates.get(module_id) == other["id"])
        menu.addSeparator()
        # A new panel moves none: it waits only for a pass, as the button that makes one (``_feedback``)
        entry("new", _tr("New panel below…") if module["place"] == "top" else _tr("New panel above…"),
              lambda: self.edit_module(mate=module_id), enabled=store.writable() and self._feedback is None)

    def out_of_dock(self, module_id):
        """The panel ``module_id`` is in the panels window or in a panel of QGIS (``DockSections.detached``): a gesture
        that changes its stack would bring it back to the dock first, so none is offered for it (review of lot 3)."""
        detached = getattr(getattr(self._dock, "_fm_sections", None), "detached", ())
        return model.section_key(module_id) in detached

    def _ask_mate(self, module_id, run, generation=None):
        """What an entry of « Opens with » does, its refusal said where the panel says its errors; nothing from a menu
        made in the project read before (``generation``), whose panels may bear the same ids."""
        if generation is not None and generation != self._generation:
            return
        tab = self.tab(module_id)  # looked up when asked: the menu may outlive the panel
        if tab is None:
            return
        try:
            run()
        except (model.ModuleError, WidgetError) as exc:
            tab.set_status(str(exc), error=True)

    def fill_roles(self, menu, module_id):
        """« Role ▸ Explore · Filter · Read », first in the menu of a panel of widgets (ui/controllers/role_menu.py).
        It took the place of « Open with FILTERING », asked on 20/12/2026 (« filtering doit venir souvent avec des
        pannels optimisé spé widgets (mode exploring en haut), donc faciliter duo avec filtering en bas »): « Explore »
        puts a panel that only reads above FILTERING, and a panel that explores already stays where it is; where it
        opens is « Placement ▸ » (``fill_placement``), whose « Above FILTERING » does what « Open with FILTERING » did.
        « Move to the top / bottom » is gone (decision 2 of 21/12/2026). The submenu, or None."""
        from .role_menu import fill
        return fill(self, menu, module_id)

    def fill_icon(self, menu, module_id, root=None):
        """« Icon ▸ » of the panel ``module_id`` in ``menu``: the grid of icons on the one it has; a click changes it, a
        step of its session when one is open (the bar of a session, and the menu of a panel out of it since
        22/12/2026). ``root``: the menu ``menu`` is a submenu of, closed with it. None when the panel is gone."""
        module = next((item for item in self.modules() if item["id"] == module_id), None)
        if module is None:
            return None
        pictures = menu.addMenu(_tr("Icon"))
        from ..widgets.icon_grid import IconGrid
        grid = IconGrid(getattr(self._dock, "_icon_manager", None), pictures, rows=0, columns=8)
        held = module["icon"]
        grid.select(held)
        generation = self._generation

        def set_icon(name):
            for owner in (menu, root):  # the whole menu, as a click on any other command
                if owner is not None:
                    try:
                        owner.close()
                    except RuntimeError:  # gone with its parent
                        pass
            page = self.tab(module_id)  # looked up when asked, as Add widget
            if page is None or generation != self._generation or grid.shown_name(held) == name:
                return  # the panel went, or its icon is this one already (its pair shows the same cell)
            try:
                self.set_icon(module_id, name)
            except ValueError as exc:  # a ModuleError: said where the panel says its errors
                page.set_status(str(exc), error=True)

        grid.chosen.connect(set_icon)
        # A widget of a menu gets no key unless it holds the keyboard: the arrows and Enter pick an icon.

        def to_grid():
            try:
                grid.setFocus()
            except RuntimeError:  # the menu closed meanwhile
                pass

        pictures.aboutToShow.connect(lambda: QTimer.singleShot(0, to_grid))
        holder = QWidgetAction(pictures)
        holder.setDefaultWidget(grid)
        pictures.addAction(holder)
        return pictures

    def fill_placement(self, menu, module_id):
        """« Placement ▸ Alone · Above FILTERING · Duo · Dashboard », after « Role ▸ » in the menu of a panel of widgets
        (ui/controllers/placement_menu.py, lot 3 of the proposal of 21/12/2026). The submenu, or None."""
        from .placement_menu import fill
        return fill(self, menu, module_id)

    def above_filtering(self, module_id):
        """``module_id`` stands above FILTERING from now on, and now: in the upper stack, where it is moved when it was
        below, and FILTERING beside it. Written at once (one step of the project, not a panel moved and left without
        FILTERING when the second half is refused), and refused as the chain is (``link``): while a panel works or
        asks, and when a panel would lose the zone it keeps for a raster."""
        modules = self.modules()
        module = next((item for item in modules if item["id"] == module_id), None)
        if module is None or module_id in model.explorers(modules):
            return
        if self.working():
            raise model.ModuleError(_tr("Wait for filtering to finish."))
        moved = module["place"] != "top"
        wanted = model.changed_module(modules, module_id, place="top") if moved else modules
        wanted = model.with_duo(wanted, module_id, duos.FILTERING)
        self._zone_kept(modules, wanted)
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None:  # the session of a duo it leaves ends first, as for a panel moved or linked
            editor.links_change(module_id, model.mate(modules, module_id))
            modules = self.modules()  # the session that ended wrote its rows: they are not written over
            wanted = model.changed_module(modules, module_id, place="top") if moved else modules
            wanted = model.with_duo(wanted, module_id, duos.FILTERING)
            self._zone_kept(modules, wanted)  # as the session left them
        self.save(wanted)
        self.open_pair(module_id, duos.FILTERING, by_user=True)  # a menu of the tab

    # --- « Filter directly », one option for the whole dock ---------------------------------------------------------

    def direct(self):
        """``(the panels of widgets, whether « Filter directly » is on)``. One option for the dock, as the mockup has it
        (Simon, 18/12/2026): on, each choice filters by itself (``auto``) in every panel of widgets, and in EXPLORING
        while FILTERING is beside it (ui/controllers/native_direct.py). It is the project's; a project of before, whose
        panels had it one by one, says on when one of them had it (``store.direct``), and then all of them have it."""
        return [module["id"] for module in self.modules()], store.direct()

    def _direct_refusal(self):
        """Why « Filter directly » cannot change now, "" when it can."""
        if not store.writable():
            return _tr("This project uses a newer custom panel format.")
        if self.working():
            return _tr("Wait for filtering to finish.")
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is not None and editor.editing:
            # A value changed in a layout session is never applied by itself, at its end either (``_resume_auto``);
            # and the option is the one of every panel
            return _tr("Finish editing the panel first.")
        return ""

    def can_set_direct(self):
        return not self._closed and not self._loading and not self._direct_refusal()

    def set_direct(self, on, quiet=False, hold=False):
        """« Filter directly » ticked or not, in the options of a panel or of EXPLORING and FILTERING (the mockup of
        2026-12-16): from now on each choice in every panel filters by itself, without the Filter button, and so does a
        choice in a panel made later or in EXPLORING; unticked, a choice selects on the map again and waits for Filter.

        Ticked while choices of the panels wait, they are filtered now, in one step of Undo: the panels say what their
        layers hold, as after each choice from then on. What waits in EXPLORING waits for the next choice made there,
        or for Filter: nobody chose it there since (it may be the feature EXPLORING fell on). Unticked, the layers keep
        the filter they have. It took the place of « Apply automatically » of the bar of a layout session, that was the
        option of one panel. ``quiet``: an undo or a redo of a turn of the agent puts it back, and what waits keeps
        waiting, no pass in the middle of it (``adapters/agent/turn_effects.py``). ``hold``: ticked by a call of the
        agent, the passes of what waits start at the end of its turn (``ask_moved``, ``release_turn``).

        Raises:
            ModuleError: While a panel works or a layout is edited, or in a project that cannot be written.
        """
        if self._closed or self._loading:
            return
        refusal = self._direct_refusal()
        if refusal:
            raise model.ModuleError(refusal)
        if not hold:
            # Asked by the agent, what waits was written when its call began (``settle_choices``). A value being typed
            # stays typed: written here, the panels the tool read before and saves after took it back at once.
            self._flush_tabs()
        names, was = self.direct()
        if not store.set_direct(bool(on)):
            raise model.ModuleError(_tr("The custom panels could not be saved in this project."))
        if names:
            try:
                self.save(self.modules())  # what they do is written too, for a version of before
            except model.ModuleError:
                store.set_direct(was)
                raise
        for name in names:
            if on:
                self._driver.drop_selection(model.section_key(name))  # its choices filter, they select no more
            else:
                self._slow.pop(name, None)  # Filter is clicked again as before: no word of its own
                self._auto.pop(name, None)  # a pass that waited its turn: its choice waits for Filter now
                self._owed.discard(name)
                self._forget_asks()
        if on and not quiet:
            held = {module["id"]: module for module in self.modules()}
            waiting = [name for name in names if self._tabs.get(name) is not None and self._duos._waits(held[name])]
            # A spatial filter takes its targets over: first, the conditions of the other panel are added to it, as
            # Filter of the bar orders them (``DuoActions._filter``); last, it would take them off without a word.
            waiting.sort(key=lambda name: not takes_over(held[name]["rows"]))
            # One that reads what the other keeps goes after it (``apply_plan.pass_order``)
            waiting.sort(key=lambda name: any(follows(held[name]["rows"], held[other]["rows"])
                                              for other in waiting if other != name))
            # The passes of one click: one step for Undo (``DuoActions.asked``), that of a pass already waiting
            lot = next((self._auto[name] for name in waiting if self._auto.get(name) is not None), None)
            if lot is None and len(waiting) > 1:
                lot = {}
            for name in waiting:
                self._tries.pop(name, None)
                self._auto.pop(name, None)  # asked again, in this order
                self._auto[name] = lot
            if hold:
                self._hold(waiting)
            else:
                self._let_go(waiting)
            if waiting:
                self._auto_timer.start(0)
        elif not on and not quiet:  # an undo puts back the selection of the map itself
            self._driver.reselect()  # what waits for Filter again is selected on the map again
        whole = getattr(self._dock, "_fm_whole", None)
        if whole is not None:
            whole.schedule()  # « Replace » reads what the filter hides while each choice filters (whole_choices.py)
        self.refresh_status()
        self.update_actions()

    def fill_direct(self, menu, module_id=""):
        """« Filter directly » in ``menu``, the options of the panel ``module_id``, or of EXPLORING and FILTERING
        without one: the same option everywhere, ticked while it is on; greyed, with the reason as its tooltip, while
        it cannot change."""
        _names, on = self.direct()
        action = menu.addAction(_tr("Filter directly"))
        action.setObjectName("action_panel_direct")
        action.setCheckable(True)
        action.setChecked(on)
        refusal = self._direct_refusal()
        action.setEnabled(not refusal and not self._closed and not self._loading)
        action.setToolTip(refusal or _tr("Each choice filters at once, without the Filter button: in the panels, and in "
                                         "EXPLORING while FILTERING is beside it."))
        menu.setToolTipsVisible(True)
        action.triggered.connect(lambda checked=False: self._ask_direct(module_id, checked))
        return action

    def _ask_direct(self, module_id, on):
        """A click on « Filter directly »: a refusal met then (the menu was opened before a pass started) is said by
        the panel whose menu it was, in the message bar from EXPLORING and FILTERING."""
        if module_id:
            self._ask_mate(module_id, lambda: self.set_direct(on))
            return
        try:
            self.set_direct(on)
        except model.ModuleError as exc:
            from ...infrastructure.feedback import show_warning
            show_warning(str(exc))

    def can_move_section(self, key):
        return (not self._closed and not self._loading and self._feedback is None and store.writable()
                and key in self._dock._fm_sections._pages and key.startswith("module_"))

    def delete(self, module_id):
        module = next(item for item in self.modules() if item["id"] == module_id)
        editor = getattr(self._dock, "_fm_layout_editor", None)
        # The session of this panel, or of its duo (``LayoutEditor.duo_of``): not one of every panel
        edited = (editor is not None and editor.editing and editor.editing_host is not None
                  and editor.is_editing(model.section_key(module_id)))
        if not module.get("applied") and edited:
            # Its own deletion, asked by the user: no warning that the panel went. The session of its duo ends as by
            # Done, and says so: what was done in the other half is kept.
            editor.finish(say=bool(editor.edited_duo()), leaving=model.section_key(module_id))
        if module.get("applied"):
            from ...adapters.modules import runner
            editor = getattr(self._dock, "_fm_layout_editor", None)
            if editor is not None and editor.editing:
                # Nothing filters or unfilters during a session. The session of this panel alone ends with
                # its panel, as by Done: it ends first, so that the filter of the panel can go with it. A
                # session of every panel is not ended for one of them.
                if not edited:
                    # Unfilter is held back by that session too: the way out comes first (friction 13).
                    raise model.ModuleError(_tr("Finish editing the layout (Done), then delete this filtered panel."))
                # Asked before the session ends: a deletion refused must not have ended it.
                refusal = runner.unfilter_refusal(module, self._project)
                if refusal:
                    raise model.ModuleError(self._words(refusal))
                # Always ends; a layout not saved is said with Retry
                editor.finish(say=bool(editor.edited_duo()), leaving=model.section_key(module_id))
                module = next(item for item in self.modules() if item["id"] == module_id)
            self.leave_preview(module_id)
            result = runner.unfilter(module)
            if result.error:
                raise model.ModuleError(self._words(result.error, result.reason))
        self.save(model.without_module(self.modules(), module_id))

    def cancel(self):
        if self._feedback is not None:
            self._feedback.cancel()

    def _app(self):
        return getattr(self._dock, "filter_mate_app", None) or getattr(self._dock, "app", None)

    def _native_task(self):
        """The native task the pass has under way (FilterMateApp.run_native_filter), if any."""
        app = self._app()
        return (getattr(app, "appTasks", None) or {}).get(getattr(app, "NATIVE_FILTER_TASK", "native_filter"))

    def _cancel_native(self):
        task = self._native_task()
        if task is not None:
            try:
                task.cancel()
            except RuntimeError:  # deleted with the task manager
                pass

    def _filtering_busy(self, scan=True):
        """Whether FILTERING (or an operation of the dock) works: run_native_filter would cancel its task.

        Args:
            scan: Whether to look for a task of FILTERING in the task manager too (its flags only otherwise: the
                task of the step before, which the manager may still list, is the pass's own).
        """
        dock = self._dock
        if getattr(dock, "_filtering_in_progress", False) is True or getattr(dock, "_plugin_busy", False) is True:
            return True
        if not scan:
            return False
        descriptions = getattr(self._app(), "tasks_descriptions", None) or {}
        names = {descriptions.get(key) for key in ("filter", "unfilter", "reset")} - {None}
        try:
            return any(task.description() in names for task in QgsApplication.taskManager().activeTasks())
        except Exception:  # a task manager already gone, or deleted tasks
            return False

    def _launch(self, parameters, on_finished):
        """Start a native filter task for the pass: never while FILTERING works, and without its history.

        Returns:
            True when the task started; else why not, as FilterMateApp says it (``native_filter_refusal``), or False.
        """
        app = self._app()
        if app is None or self._filtering_busy(scan=False):
            return False
        if app.run_native_filter(dict(parameters, _skip_history=True), on_finished) is True:
            return True
        return getattr(app, "native_filter_refusal", "") or False

    def _environment(self):
        """What native_filter_parameters reads from the plugin, as it is when a step starts."""
        app, dock = self._app(), self._dock
        return dict(project_layers=getattr(app, "PROJECT_LAYERS", None) or {},
                    config_data=getattr(app, "CONFIG_DATA", None) or {},
                    options=(getattr(dock, "project_props", None) or {}).get("OPTIONS", {}),
                    session_id=getattr(app, "session_id", "") or "",
                    db_file_path=getattr(app, "db_file_path", "") or "",
                    project_uuid=getattr(app, "project_uuid", "") or "",
                    forced_backends=getattr(dock, "forced_backends", None))

    def _displayed_order(self, module):
        """The ids of the rows of ``module`` in the order the dock shows them (its own panel first)."""
        editor = getattr(self._dock, "_fm_layout_editor", None)
        if editor is None:
            return None
        placed = editor.positions()
        key = model.section_key(module["id"])
        hosts = [key] + [host for host in placed if host != key]
        ids = {row["id"] for row in module["rows"]}
        return [name for host in hosts for name in placed.get(host, ()) if name in ids]

    TOLD_SECONDS = 4.0

    def tell(self, module_id, text):
        """Say ``text`` in the status of panel ``module_id`` for ``TOLD_SECONDS``, over what it says at rest."""
        tab = self.tab(module_id)
        if tab is None or tab._status.property("error"):
            return  # an error it says stays: refresh_status keeps errors, and so does this
        self._told[module_id] = (text, time.monotonic() + self.TOLD_SECONDS)
        tab.set_status(text)

    def refresh_status(self):
        if self._closed or self._feedback is not None:
            return
        self._read_once = self.modules()  # twice a second, with many panels: the project is read once for all of it
        try:
            self._say_status()
        finally:
            self._read_once = None

    def _say_status(self):
        from ...adapters.modules import runner
        said = self._view.said() if self._view is not None else []
        for module in self.modules():
            tab = self.tab(module["id"])
            if tab is None:
                continue
            # Its own conditions still standing: a filter another panel or FILTERING added to is still applied.
            state = runner.state_of(module, self._project)
            picked = self._picked(module, tab)
            elsewhere = False
            if not tab._status.property("error"):
                # A choice a chart shows and does not apply yet is a change to apply, as a list ticked
                shown, quiet = settings(picked), False
                pending = "applied_settings" in module and module["applied_settings"] != shown
                slow = self._slow.get(module["id"])
                if slow is not None and slow[1] == shown:
                    text = _tr("Slow on {names} · click Filter").format(names=", ".join(dict.fromkeys(slow[0])))
                elif pending:
                    text = _tr("Changes to apply · click Filter")
                else:
                    # A spatial filter under the conditions another panel added since still holds its layers, as the
                    # bands of the panels window say (``runner.standing``): said applied, though Filter runs it again
                    held = state == "applied" or state == "changed" and set(module["applied"]) <= runner.standing(
                        module, self._project)
                    text = (_tr("Filter applied · {count} layer(s)").format(count=len(module["applied"]))
                            if held else _tr("The layers no longer carry this filter")
                            if state == "changed" else "")
                    quiet = not text
                    if module.get("auto"):
                        text = " · ".join(part for part in (text, _tr("Applies automatically")) if part)
                left = self._left_out_pick(module, tab)
                if left:  # its click selects, as before Filtrer took choices: said, not as an error
                    text = " · ".join(part for part in (text, QCoreApplication.translate("AgentWidgets", left)) if part)
                told = self._told.get(module["id"])
                if told is not None and told[1] > time.monotonic():
                    text, quiet = told[0], False
                elif told is not None:
                    del self._told[module["id"]]
                elif self._driver.loads(tab.host_id()) is True:  # a task reads its layers: it shows those of before
                    text, quiet = QCoreApplication.translate("FilterMateDockWidget", "Loading values…"), False
                tab.set_status(text, quiet=quiet and not left)
                # Without a criterion, the band names nothing to apply: the panel says that a filter waits to go
                elsewhere = (model.section_key(module["id"]) in said and not left
                             and not (pending and not criteria(picked)) and not (slow is not None and slow[1] == shown)
                             and (state != "changed" or pending))
            tab.footer.set_elsewhere(elsewhere)
            # « Reset all » while there is something to take back: a filter on the layers, or a choice of a row that
            # is on (a row turned off chooses nothing)
            rest = shared_choice.neutral(picked)["rows"]  # not what a filter beside a list chose by itself
            tab.set_resettable(bool(module.get("applied")) or any(
                row.get("on", True) and row != still for row, still in zip(picked["rows"], rest)))
        self._say_criteria()
        self._margin.refresh()
        self.update_actions()

    def _say_criteria(self):
        """The numbers of the tabs of the dock and the band over its splitter, as the panels are now; the band of each
        duo of the panels window at the same time (``say_window_bands``)."""
        if self._view is not None and not self._closed and not self._loading:
            self._view.update_criteria()
            self.say_window_bands()

    def say_window_bands(self):
        """The band of each duo of the panels window (ui/layout/panels_window.py), said and set by the dock as its own
        (DuoView.say_bands): twice a second, and as soon as the window shows, makes or undoes a block."""
        window = getattr(getattr(self._dock, "_fm_panels", None), "_panels_window", None)
        if window is None or self._view is None or self._closed or self._loading:
            return
        once = False
        try:
            bands = window.bands()
            if not bands:  # hidden, minimized, under the map of the relations: nothing read for it
                return
            once = self._read_once is None  # out of ``refresh_status``: the project read once for all the blocks too
            if once:
                self._read_once = self.modules()
            self._view.say_bands(bands)
            told = getattr(window, "bands_told", None)
            if callable(told):
                told()  # each block shows its band or not, the banner says once what the others keep
        except RuntimeError:  # the window gone with the main window of QGIS, before the plugin unloads
            pass
        finally:
            if once:
                self._read_once = None

    def run(self, module_id, command, confirmed=False, auto=False, only=None, whole=(), lot=None, released=None):
        """Filter, Unfilter, Undo, Redo or « Reset all » (``reset``) of a panel.

        « Reset all » is Unfilter and the choices of the rows taken back (``model.neutral``), with the bars its charts
        show and do not apply yet, in one step that Undo takes back whole, its layers and its choices, even when no
        layer changed; no pass follows it, even in a panel that applies by itself.

        Args:
            only, whole: Of Unfilter: some of its layers, and those left without any filter (``runner.unfilter``).
            released: Of Unfilter and « Reset all »: the other panels unfiltered in the same click, as they were
                before it (``runner.unfilter``).
            auto: Asked by the panel itself (``auto``): no dialog ever. A pass on large targets is not started, and the
                panel says to click Filter.
            lot: Of such a pass: the steps of the passes the same gesture asked (``DuoActions.asked``).
        """
        if self._panel_editing(model.section_key(module_id)):
            from ...infrastructure.feedback import show_warning
            show_warning(_tr("This panel is being edited: click Done first."))
            return None
        if self._closed or self._feedback is not None or command not in ("filter", "unfilter", "undo", "redo", "reset"):
            return None
        from ...adapters.modules import runner
        tab = self.tab(module_id)
        if tab is None:
            return None
        self._take_map()
        self.leave_preview(module_id)
        for row in tab.widgets():
            control = tab.control(row["id"])
            if hasattr(control, "flush"):
                control.flush()
        # What the controls held is in this operation: no pass of its own after it (an Undo is not undone by one).
        self._auto.pop(module_id, None)
        self._owed.discard(module_id)
        self._forget_asks()
        if command == "filter" and not tab.is_valid():
            return None
        module = next(item for item in self.modules() if item["id"] == module_id)
        if command == "filter":
            self._slow.pop(module_id, None)
            slow = [] if confirmed else self._slow_targets(module)
            if slow and auto:
                self._slow[module_id] = (slow, settings(self._picked(module, tab)))
                tab.set_status("", False)
                self.refresh_status()
                return None
            if slow:
                if self._confirming is None:  # one question at a time
                    self._confirm_filter(module_id, slow)
                return None
            # The choices the charts show travel with the pass: saved with its result only (``_apply_report``)
            return self._start_pass(self._picked(module, tab), tab, auto, rows_before=module["rows"], lot=lot)
        generation = self._generation
        self._feedback = QgsFeedback()
        result, handed = None, False
        try:
            self._hold_beside(module_id)
            self._set_busy()
            if command == "reset":
                self._slow.pop(module_id, None)
                result = runner.unfilter(module, rows=shared_choice.neutral(module)["rows"], picks=tab.picks(),
                                         said=labelled(module['title'], _tr('Reset all')), released=released)
            else:
                result = (runner.unfilter(module, only=only, whole=whole, said=self._said_unfilter(module, only),
                                          released=released)
                          if command == "unfilter" else getattr(runner, command)(module_id))
            if self._closed or generation != self._generation or self.tab(module_id) is not tab:
                return result
            self._apply_report(module_id, tab, result)
            handed = not result.error
            picks = getattr(result, "picks", None)
            if handed and picks is not None:
                # « Reset all » takes back a bar clicked and not applied yet, a choice too; its Undo shows it again
                tab.clear_picks(None)
                tab.show_picks(picks)
                if command == "reset":
                    self._driver.drop_selection(tab.host_id())  # the selection those choices made goes with them
            return result
        finally:
            self._release()
            if handed and not self._closed and generation == self._generation and self.tab(module_id) is tab:
                # What the sources held before their steps: of the pass Undo or Redo went to, else worked out
                # from what the panel holds now (None); Unfilter put the layers back, they are read as they are.
                cleared = command in ("unfilter", "reset")
                stages = None if cleared else getattr(result, "stages", None)
                self._set_notes(module_id, None if cleared else getattr(result, "replaced", None))
                self._hand_stages(module_id, stages)

    @staticmethod
    def _said_filter(module):
        """A pass in the words of its history: "Places: Port, cafe", by what the band over the splitter says."""
        from ...adapters.qgis.point_cloud_classes import class_name
        from ..widgets.period_control import said_period
        try:
            chosen = [criterion.text for criterion in criteria(module, class_name, said_period, labelled)]
        except Exception:  # the words of its history are a help: a row they cannot read does not keep it from filtering
            logger.debug("A pass not put into words", exc_info=True)
            return module["title"]
        return labelled(module['title'], ', '.join(chosen) or _tr('no choice'))

    def _said_unfilter(self, module, only=None):
        """"Places: Unfilter", with the layers when they are not all those the panel filters."""
        held = list(module.get("applied") or ())
        layers = [self._project.mapLayer(key) for key in held if only is not None and key in only]
        names = [layer.name() for layer in layers if layer is not None] if len(layers) < len(held) else []
        return labelled(module['title'], _tr('Unfilter') + (f" {', '.join(names)}" if names else ""))

    def _reset_asked(self, generation, tab):
        """« Reset all » clicked in a panel (``ModuleTab.reset_asked``)."""
        if not self._closed and generation == self._generation and self.tab(tab.module_id()) is tab:
            self.run(tab.module_id(), "reset")

    def _slow_targets(self, module):
        """The names of the targets of the spatial filters that run, holding more features than ``SLOW_KEPT``.

        A filter runs when it is on and its choice selects (``spatial.chooses``): the display expression of a list
        with nothing checked is no choice.
        """
        from ...adapters.modules import runner
        targets = [store.layer_of(target) for row in shared_choice.as_read(module["rows"])
                   if row.get("kind") == "spatial" and row.get("on", True) and chooses(row)
                   for target in row["targets"]]
        return [layer.name() for layer in targets if layer is not None and layer.featureCount() > runner.SLOW_KEPT]

    def _set_busy(self, auto=False):
        focus = QApplication.focusWidget()
        # The field the keyboard is in loses it with its disabled panel: given back when the operation is over, a pass
        # it started or a Ctrl+Z typed in it. The next Ctrl+Z or Ctrl+Y is for the same panel, Tab goes on from there.
        self._focus = focus if focus is not None and any(
            self._holds(page, focus) for page in self._tabs.values()) else None
        self._focus_from = (auto, self.active_id())
        self.update_actions()
        self.create_button.setEnabled(False)
        for page in self._tabs.values():
            page.set_busy(True)
        self._say_criteria()

    def _focus_lost(self, focus):
        """The focus that was in ``focus`` is nowhere since; or, lent to the zones of the panels window, on what Qt gave
        it to there when its frame was disabled (a button of the banner: Space would press it)."""
        now = QApplication.focusWidget()
        if now is None:
            return True
        tabs, field = self._tabs.values(), opener(focus)
        lent = any(self._holds(tab, field) and not tab.isAncestorOf(field) for tab in tabs)
        return lent and now.window() is field.window() and not any(self._holds(tab, now) for tab in tabs)

    def _hold_beside(self, module_id):
        """A filter empties the selection of its layers, and the charts that made it forget their choice: those of the
        mate of ``module_id`` still wait for their own pass (``_give_beside``)."""
        names = self._duos.of(module_id)
        self._beside = (names, {name: self._tabs[name].picks() for name in names if name != module_id})

    def _give_beside(self):
        beside, self._beside = self._beside, None
        if beside is None:
            return
        names, shown = beside
        for name, picks in shown.items():
            tab = self._tabs.get(name)
            if tab is not None:
                now = tab.picks()
                tab.show_picks({row_id: picked for row_id, picked in picks.items() if row_id not in now})
        if not self._duos.running:
            self.show_waiting(names)  # else once, at the end of what the two panels do together

    def show_waiting(self, names):
        """What the panels ``names`` choose and no Filter has applied is selected on the map, as the choices were when
        they were made: an operation that changes the filter of a layer empties its selection, and Undo or Unfilter
        leave choices that wait again."""
        modules = {module["id"]: module for module in self.modules()}
        hosts = {}
        for name in names:
            tab = self._tabs.get(name)
            if tab is None or name not in modules or modules[name].get("auto"):
                continue
            picks = tab.picks()
            for row in tab.choices():
                layer = self._project.mapLayer(row.get("layer_id") or "")
                if layer is not None and (row["id"] in picks or tab.waiting(layer) or tab.waiting(layer, pointed=True)):
                    hosts.setdefault(layer.id(), (tab.host_id(), layer))
        for host_id, layer in hosts.values():  # once for a layer: the choices of both panels are crossed
            self._driver.select_waiting(host_id, layer, quiet=True)  # an Undo moves no map
        # What the other panels wait for too: their choices count in these, and the operation emptied their selection
        self._driver.reselect()

    def _release(self, canceled=False, failed=False):
        """The operation of the panel is over: the panel is free again.

        Args:
            canceled: The user canceled it: the choices made meanwhile are saved, and no pass follows by itself.
            failed: It did nothing, and the panel says why: the panel it makes a duo with does not go on alone.
        """
        self._pass = self._feedback = None
        focus, self._focus = self._focus, None
        if self._closed or self._loading:
            return
        self.create_button.setEnabled(store.writable() and len(self.modules()) < model.MAX_MODULES)
        for page in self._tabs.values():
            page.set_busy(False)
        if focus is not None:
            try:
                auto, served = self._focus_from
                # Another section opened meanwhile keeps the bar, and the keys go to it: in the field, they would act
                # there, and a click in it could not open its panel again, since it has the focus already.
                lost = self._focus_lost(focus) and self.active_id() == served
                if not focus.isVisible():
                    focus = opener(focus)  # the list of a field closes with it
                if lost and focus.isVisible() and focus.isEnabled():
                    self._giving_back = True
                    focus.setFocus()
                    if not auto:  # else it goes on, a notch of the wheel after the other
                        forget_use(focus)
            except RuntimeError:  # drawn again meanwhile
                pass
            finally:
                self._giving_back = False
        if canceled:
            # Not those the agent asked, which wait for the end of its turn: the condition of a widget it removed
            # would stay on the layers without a word
            for name in [name for name in self._auto if name not in self._turn_held]:
                del self._auto[name]
            self._owed.intersection_update(self._auto)
            self._following.clear()
        elif failed:
            for name in self._following:  # the pass it followed did nothing: neither does its own
                self._auto.pop(name, None)
                self._owed.discard(name)
            self._following.clear()
        self._forget_asks()
        for module_id in list(self._held_picks):  # charts clicked meanwhile that its own result did not take
            del self._held_picks[module_id]
            if not canceled and module_id in self._tabs:
                self._auto.setdefault(module_id, None)
                self._let_go((module_id,))
        for module_id, rows in list(self._held.items()):  # those its own result did not take (``_apply_report``)
            del self._held[module_id]
            tab = self._tabs.get(module_id)
            for row in rows.values():
                if tab is not None:
                    self._row_changed(self._generation, tab, row, ask=not canceled)
        self._give_beside()
        self._duos.over(canceled or failed)
        self.refresh_status()
        request = getattr(self._dock, "undoRedoStateRequested", None)
        if request is not None:
            request.emit()
        if self._auto:
            self._auto_timer.start(0)  # what was asked during the operation, once: after its result is handed

    def _apply_report(self, module_id, tab, report, built_on=()):
        """Save what an operation of the panel left (its ``applied``, its settings) and say how it went.

        Args:
            built_on: The reasons in ``report.skipped`` of layers the operation did filter: not a warning.
        """
        if not report.error:
            current = next((item for item in self.modules() if item["id"] == module_id), None)
            if current is None:
                return
            held, merged, followed = self._held.get(module_id), False, set()
            # The charts clicked during the operation keep the choice they show: the result draws its own
            clicked = {row_id: tab.picks().get(row_id) for row_id in self._held_picks.pop(module_id, ())}
            self._saving_result = True
            try:
                updated = dict(current, applied=report.applied)
                if getattr(report, "settings", None) is not None:
                    updated["applied_settings"] = report.settings
                charts = getattr(report, "charts", None)
                if charts is not None:
                    # What its charts apply now, in the same save, whether the panel applies by itself or not: a
                    # choice is kept only once its pass is done, and an Undo, a Redo or an Unfilter hands it back.
                    updated = model.with_applied_picks(updated, charts)
                rows = getattr(report, "rows", None)
                if rows is not None and getattr(report, "choices", False):
                    # « Reset all », its Undo or its Redo: the choices of the step, even those not applied yet
                    updated = model.with_choices(updated, rows)
                elif rows is not None and current.get("auto"):
                    # Undo or Redo of a panel that applies by itself: its rows say again what its layers hold, or
                    # the next choice would apply the step undone with it.
                    restored = model.with_choices(updated, rows)
                    if settings(restored) == updated.get("applied_settings"):
                        updated = restored
                modules = model.with_module(self.modules(), updated)
                if held:
                    # The choices made during the operation, in the same save: no row is drawn back meanwhile.
                    try:
                        began = {item["id"]: item for item in current["rows"]}
                        for row in held.values():
                            before = next((item for item in modules if item["id"] == module_id), None)
                            row = self._held_choice(row, began.get(row["id"]), before)
                            modules = model.replaced_row(modules, row)
                            # One feature asked by the results and the cards, as for a choice saved at once
                            # (``_row_changed``): the last one clicked meanwhile
                            for other in self._one_choice(modules, module_id, before, row):
                                modules = model.replaced_row(modules, other)
                                followed.add(other["id"])
                        merged = True
                    except model.ModuleError:
                        modules = model.with_module(self.modules(), updated)  # said when saved alone (``_release``)
                        followed = set()
                self.save(modules)
            finally:
                self._saving_result = False
            if clicked:
                tab.show_picks(clicked)
                self._auto.setdefault(module_id, None)  # its pass follows (``_release``), unless it would write what is there
                self._let_go((module_id,))
            if merged:
                del self._held[module_id]
                saved = next((item for item in modules if item["id"] == module_id), None)
                lot = {}  # the passes that follow are those of the choices made meanwhile: one step for Undo
                if current.get("auto") and saved is not None and settings(saved) != settings(updated):
                    self._tries.pop(module_id, None)
                    self._auto[module_id] = lot  # its pass follows (``_release``)
                    self._let_go((module_id,))
                for module in modules:  # so does that of the panel it works with, whose card follows the choice
                    if (module.get("auto") and module["id"] != module_id
                            and any(item["id"] in followed for item in module["rows"])):
                        self._tries.pop(module["id"], None)
                        self._auto[module["id"]] = lot
                        self._let_go((module["id"],))
        from ...adapters.modules.panel_pass import CANCELED, LINKED_EDITED, LINKED_PROTECTED, REFUSED, TOO_MANY_KEYS
        left = [name for name, reason in report.skipped.items() if reason not in built_on]
        linked = {reason: [name for name, why in report.skipped.items() if why == reason]
                  for reason in (TOO_MANY_KEYS, LINKED_EDITED, LINKED_PROTECTED)}
        text, reason = report.error, getattr(report, "reason", None) or (report.error,)
        if text and text.startswith(REFUSED):  # the reasons are the provider's
            text = _tr("The filter was refused: {reasons}").format(reasons=text[len(REFUSED):])
        elif text:
            text = self._words(text, reason)
        for said, names in (
                (_tr("Left as they are: {names}"), [name for name in left if name not in sum(linked.values(), [])]),
                (_tr("Too many linked features to filter these layers with the others: {names}"), linked[TOO_MANY_KEYS]),
                (_tr("Not filtered with the others, being edited: {names}"), linked[LINKED_EDITED]),
                (_tr("Not filtered with the others, protected from the agent: {names}"), linked[LINKED_PROTECTED])):
            if names:
                text = (text + " " if text else "") + said.format(names=", ".join(names))
        # A cancel (the user's: Cancel, the dialog of the layers in edit mode) is said, not as an error.
        blamed = left + ([str(value) for value in reason[1:]] if report.error else [])
        tab.set_status(text, bool(text) and (bool(left) or reason[0] != CANCELED), cause=self._row_about(tab, blamed))

    def _row_about(self, tab, names):
        """The first row of a panel, among those that are on, that reads or filters a layer of ``names``; ""."""
        if not names:
            return ""
        for row in tab.widgets():
            layer = self._project.mapLayer(row.get("layer_id") or "")
            known = {row.get("layer_name"), layer.name() if layer is not None else None}
            known |= {target.get("layer_name") for target in row.get("targets") or () if isinstance(target, dict)}
            # Several layers being edited come as one value, « a, b » (panel_pass)
            if row.get("on", True) and any(name in names or any(name in said.split(", ") for said in names)
                                           for name in known if name):
                return row["id"]
        return ""

    @staticmethod
    def _words(error, reason=()):
        """An error of a pass, an Unfilter, an Undo or a Redo in the words of the panel.

        Args:
            error: The error, in English.
            reason: ``(message, *values)`` when it is one of the panel's (``runner.Said``); else the error is read
                as such a message, without values.

        Returns:
            The message translated, with its values; ``error`` as it is when it is not one of the panel's.
        """
        from ...adapters.modules import panel_pass, runner
        message, *values = reason or (error,)
        said = {
            panel_pass.CANCELED: _tr("Canceled."),
            panel_pass.LAYERS_CHANGED: _tr("The project layers changed during filtering."),
            panel_pass.EDITING: _tr("Save or discard the edits of these layers before filtering: {}"),
            panel_pass.NOT_READY: _tr("FilterMate has not read the layer {} yet: filter again in a moment."),
            panel_pass.PROTECTED: _tr(
                "The agent cannot filter the layers you protected from it: {}. Click Filter to do it yourself."),
            panel_pass.WEB_SERVICE_SOURCE: QCoreApplication.translate("Modules", panel_pass.WEB_SERVICE_SOURCE),
            panel_pass.KEEPS_NOTHING: QCoreApplication.translate("SourceSelection", panel_pass.KEEPS_NOTHING),
            panel_pass.NO_KEY: QCoreApplication.translate("VectorTargetJob", panel_pass.NO_KEY),
            panel_pass.TOO_MANY_LISTED: QCoreApplication.translate("AgentWidgets", panel_pass.TOO_MANY_LISTED),
            runner.REFUSED_BY: _tr("The filter was refused by {}."),
            runner.BUSY: _tr("FilterMate is busy."),
            runner.EDITS_FIRST: _tr("Save or discard layer edits before removing this filter."),
        }.get(message)
        if said is None:
            return error
        try:
            return said.format(*values)
        except (IndexError, KeyError, ValueError):  # a translation that lost its place for a value
            return error

    def _start_pass(self, module, tab, auto=False, rows_before=None, lot=None):
        """Filtrer: the pass starts and the panel stays busy until it reports (``_pass_done``).

        Args:
            auto: Asked by the panel itself (``run``).
            rows_before: The rows as the panel holds them, when ``module`` has its charts' choices (``_picked``).
            lot: The steps of the passes the same gesture asked (``DuoActions.asked``).
        """
        from ...adapters.agent.protected_layers import read_ids
        from ...adapters.modules import panel_pass
        if self._filtering_busy():  # run_native_filter would cancel the task of FILTERING
            tab.set_status(_tr("Wait for filtering to finish."), True)
            return None
        module_id, generation, run, error = module["id"], self._generation, None, None
        self._passes += 1
        self._feedback = QgsFeedback()
        self._duos.asked(module_id, lot)  # read when the pass is over (``_release``), started or not
        try:
            links, unlinked = self._facets.links_of(module_id)
            protected = frozenset()
            if auto and self._agent_run == module_id:
                try:
                    protected = frozenset(read_ids(self._project, strict=True))
                except ValueError as exc:  # an entry that cannot be read: nothing is filtered
                    self._tell_agent(module["title"], [])
                    raise ValueError(_tr("The layers protected from the agent could not be read. Click Filter to do it "
                                         "yourself.")) from exc
            run = panel_pass.PanelPass(
                module, project=self._project, launch=self._launch, environment=self._environment,
                on_done=lambda report: self._pass_done(run, generation, module_id, tab, report, auto, ran=module),
                order=self._displayed_order(module), rows_before=rows_before, links=links, unlinked=unlinked,
                said=self._said_filter(module), protected=protected)
            self._pass = run
            self._hold_beside(module_id)
            self._feedback.canceled.connect(lambda: self._cancel_pass(run))
            self._set_busy(auto)
            tab.set_status("", False)
            started = run.start()
        except Exception as exc:  # before the pass was active: layers read, steps, snapshots
            logger.warning(f"Panel '{module['title']}' not filtered: {exc}", exc_info=True)
            started, error = False, str(exc) or exc.__class__.__name__
            if run is not None and run.running:
                run.abort()
        if not started:
            self._release(failed=True)
            tab.set_status(error or _tr("Wait for filtering to finish."), error is not None)
        return None

    def _tell_agent(self, title, layers, whole=True):
        """A pass a call of the agent asked, that a layer protected from it stopped: said under the panel to the user,
        and to the agent with their next request (``request_context.pass_stopped``)."""
        from ...core.agent.request_context import pass_stopped
        chat = getattr(self._dock, "_agent_chat", None)
        if chat is not None:
            chat._settings_outcomes.append(pass_stopped(title, layers, whole))

    def _cancel_pass(self, run):
        run.cancel()
        if run.running:  # waiting for its task: it ends the pass when it is over
            self._cancel_native()

    def _pass_done(self, run, generation, module_id, tab, report, auto=False, ran=None):
        """The pass reported: its result is applied to the panel, which is free again.

        Args:
            auto: The panel asked for the pass itself: refused because FilterMate had not read a layer yet or was
                busy, it is asked again a few times (``AUTO_TRIES``), without a word; then the panel says to click
                Filter.
            ran: The panel as the pass ran it (« Follow the choice » goes to that of its last spatial filter).
        """
        from ...adapters.modules import runner
        from ...adapters.modules.panel_pass import CANCELED, CHANGED, LINKED_PROTECTED, NOT_READY, PROTECTED
        if self._pass is not run:
            return
        owed = self._owed_run == module_id
        if owed:
            self._owed_run = None
        handed = False
        reason = (getattr(report, "reason", None) or (report.error,))[0] if report.error else ""
        again = auto and reason in (NOT_READY, runner.BUSY)
        lot = self._duos.lot(module_id)  # asked again, it stays a pass of the same gesture
        try:
            if not (self._closed or generation != self._generation or self.tab(module_id) is not tab):
                if reason == PROTECTED:  # a pass of the agent: one of the user is given no protected layer
                    self._tell_agent(ran["title"], report.reason[1:])
                elif not report.error:
                    left = [name for name, why in report.skipped.items() if why == LINKED_PROTECTED]
                    if left:
                        self._tell_agent(ran["title"], left, whole=False)
                if not report.error:
                    self._stages[module_id] = dict(getattr(report, "stages", None) or {})
                    handed = True
                    self._set_notes(module_id, getattr(report, "replaced", None))
                try:
                    self._apply_report(module_id, tab, report, built_on=(CHANGED,))
                except (model.ModuleError, WidgetError) as exc:
                    tab.set_status(str(exc), True)
                if again:
                    tab.set_status("", False)  # nobody clicked: « Changes to apply · click Filter » says the rest
        finally:
            self._release(canceled=reason == CANCELED, failed=bool(reason))
        if self._closed or generation != self._generation or self.tab(module_id) is not tab:
            return
        if auto:
            tries = self._tries.pop(module_id, 0) + 1
            if again and tries < AUTO_TRIES and module_id not in self._auto:
                self._tries[module_id] = tries
                # First again: it ran before those asked after it (the panel a move left before the one it went
                # to); what a move or a split owes stays owed (review of lot 6)
                self._auto = {module_id: lot, **self._auto}
                if owed:
                    self._owed.add(module_id)
                if self._agent_run == module_id:
                    self._by_agent.add(module_id)
                self._auto_timer.start(AUTO_RETRY_MS)
        if handed:
            self._hand_stages(module_id, self._stages.get(module_id))
            if ran is not None:
                self._zoom_to_result(module_id, ran, report)

    def _zoom_to_result(self, module_id, ran, report):
        """« Follow the choice » (``zoom``): after a pass that changed its layers, the map goes to the features the
        last spatial filter of the pass chose (``result_zoom``), else to what the pass left. Never after a pass that changed nothing, nor after
        Unfilter, Undo, Redo or « Reset all »: the map stays where the user put it."""
        current = next((item for item in self.modules() if item["id"] == module_id), None)
        if current is None or not self._margin.follows(module_id) or not getattr(report, "done", None):
            return
        from ...adapters.agent import agent_widgets
        # In the quotes of QGIS: a filter that reads the list of its layer chooses by an expression written with them
        row = last_spatial(ran, self._displayed_order(ran), agent_widgets.quote_field, agent_widgets.quote_value)
        from ...adapters.modules.result_zoom import zoom_to_choice
        try:
            if row is not None:
                zoom_to_choice(row, self._project)
            else:
                self._margin.zoom(module_id)
        except Exception as exc:  # the filter is applied: a map that could not move is not an error of the panel
            logger.warning(f"Panel '{current['title']}': no zoom to the result: {exc}", exc_info=True)

    def _hand_stages(self, module_id, stages):
        """Hand the stages to the spatial filters of a panel that is free again (``_set_stages``): a key the stage no
        longer proposes is unchecked, and that is saved without offering « Changes to apply »."""
        self._handing_stages = module_id
        try:
            self._set_stages(module_id, stages)
        finally:
            self._handing_stages = None

    def _set_notes(self, module_id, replaced):
        """Say on the rows of a panel which of their filters a later filter of the pass replaced (« — »).

        Args:
            replaced: ``{row id: names of the layers}`` of the pass that just ended; None or {}: nothing to say.
        """
        tab = self._tabs.get(module_id)
        if tab is None:
            return
        rows = {row["id"]: row for row in tab.widgets()}
        notes = {}
        for row_id, names in (replaced or {}).items():
            if rows.get(row_id, {}).get("kind") == "spatial":
                notes[row_id] = _tr("Replaced on {names} by a later filter of this panel.").format(
                    names=", ".join(names))
            elif row_id in rows:
                notes[row_id] = _tr("Replaced by a later filter of this panel.")
        tab.set_notes(notes)

    def _keep_applied(self, modules, module_id):
        """The panel that was applied as it stood stays applied after a choice is pruned by its own pass.

        A key the stage does not propose was not in the source before the step of its filter: the pass did the same
        as it would have with the choice pruned, so the panel is not offered "Changes to apply".
        """
        before = next((item for item in self.modules() if item["id"] == module_id), None)
        after = next((item for item in modules if item["id"] == module_id), None)
        if before is None or after is None or before.get("applied_settings") != settings(before):
            return modules
        return model.with_module(modules, dict(after, applied_settings=settings(after)))

    def _set_stages(self, module_id, stages):
        """Keep what the sources of a panel held before their steps, and hand it to its spatial filters.

        Args:
            stages: ``{row id: subset}`` of the pass that just ended; None when no pass of this session explains the
                sources (a project opened again, an Undo or a Redo whose pass is not known): worked out from what
                the panel holds (``pass_state.derived_stages``), so that a choice can always be made again.
        """
        if stages is None:
            stages = self._derived_stages(module_id)
        if stages:
            self._stages[module_id] = dict(stages)
        else:
            self._stages.pop(module_id, None)
        tab = self._tabs.get(module_id)
        if tab is not None:
            tab.set_stages(self._stages.get(module_id))

    def _derived_stages(self, module_id):
        """The stages of a panel worked out from its ``applied``, for the sources that still hold it."""
        from ...adapters.modules import panel_pass, runner
        module = next((item for item in self.modules() if item["id"] == module_id), None)
        held = runner.carried(module, self._project) if module is not None else set()
        if not held:
            return {}
        from ...adapters.agent import agent_widgets
        from ...core.modules.pass_state import derived_stages
        # The layers of the rows found as the pass finds them (by id, else by a name alone in the project)
        prepared = panel_pass._prepared(module, self._project, runner.RunReport())
        return derived_stages(prepared, agent_widgets.quote_field, agent_widgets.quote_value, held,
                              order=self._displayed_order(module),
                              quote_value_for_layer=lambda key: agent_widgets.value_quoter(self._project.mapLayer(key)))

    def _end_pass(self, restore):
        """The pass under way ends at once: its task is canceled, and the panel and the runner are free again.

        The pass reports nothing more once the plugin unloads or the project changes while it waits for a task.
        """
        run = self._pass
        if run is None:
            return
        self._cancel_native()
        try:
            run.abort() if restore else run.close()
        finally:
            if self._pass is run:
                self._release()

    def _picked(self, module, tab):
        """The panel with the choice each of its charts shows as the one it applies (spec § 3): what Filtrer writes.
        A choice no condition can say stays a selection (``rows.with_picks``)."""
        from ...adapters.modules.rows import with_picks
        return dict(module, rows=with_picks(module["rows"], tab.picks(), self._project))

    def _left_out_pick(self, module, tab):
        """Why the choice a chart of the panel shows is left out by Filtrer (``rows.left_out_pick``), "" for none."""
        picks = tab.picks()
        if not picks:
            return ""
        from ...adapters.modules.rows import left_out_pick
        return left_out_pick(module["rows"], picks, self._project)

    def _applied_picks_only(self):
        """The panels of the project read, without the chart choices that their applied conditions do not hold
        (spec § 3 bis): the project entry is written again only when one is taken out."""
        from ...adapters.modules.rows import applied_picks_only
        modules = self.modules()
        kept = applied_picks_only(modules, self._project)
        if kept != modules:
            store.write_modules(kept)
        return self.modules()

    def _confirm_filter(self, module_id, names):
        generation = self._generation
        menu = QMenu(self._dock)
        form = QWidget(menu)
        layout = QVBoxLayout(form)
        label = QLabel(_tr("This may take a while on {names}. Filter?").format(names=", ".join(dict.fromkeys(names))), form)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        confirm = QPushButton(QCoreApplication.translate("FilterMateDockWidget", "Filter"), form)
        cancel = QPushButton(_tr("Cancel"), form)
        layout.addWidget(confirm)
        layout.addWidget(cancel)
        action = QWidgetAction(menu)
        action.setDefaultWidget(form)
        menu.addAction(action)

        answered = []

        def accepted():
            answered.append(True)
            menu.close()
            if generation == self._generation:
                before = self._passes
                self.run(module_id, "filter", confirmed=True)
                if self._passes == before:  # refused before it started: as a pass that failed (``PanelDuos.over``)
                    self._duos.over(canceled=True)

        def closed():
            if self._confirming == module_id:
                self._confirming = None  # answered either way: the next panel of a queue may go
                if not answered:  # refused: the other panel of the duo does not filter alone
                    self._duos.over(canceled=True)
        # Open: the queue of the panels window waits for the answer (ui/layout/panels_banner.py, _running).
        self._confirming = module_id
        menu.aboutToHide.connect(closed)
        menu.aboutToHide.connect(lambda: self._drop_menu(menu))
        confirm.clicked.connect(accepted)
        cancel.clicked.connect(menu.close)
        self._menus.append(menu)
        menu.popup(QCursor.pos())

    def reorder(self, keys):
        if self._closed or self._loading:
            return
        modules = self.modules()
        by_key = {model.section_key(module["id"]): module for module in modules}
        order = list(dict.fromkeys(key for key in keys if key in by_key))
        if not order:
            return
        indices = [index for index, module in enumerate(modules) if model.section_key(module["id"]) in order]
        for index, key in zip(indices, order):
            modules[index] = by_key[key]
        self.save(modules)

    def menu_command(self, module_id, command):
        tab = self.tab(module_id)
        if tab is None:
            return
        if command in ("layout_rows", "layout_groups", "zoom_on", "zoom_off"):
            editor = getattr(self._dock, "_fm_layout_editor", None)
            if editor is not None and not editor.begin_panel(tab.host_id()):
                return
            self._flush_tabs()
            if command.startswith("layout_"):
                change = dict(layout=command[7:])
            else:
                change = {command.split("_")[0]: command.endswith("_on")}
            try:
                self.save(model.changed_module(self.modules(), module_id, **change))
            except model.ModuleError as exc:
                tab.set_status(str(exc), error=True)
            return
        if command == "configure":
            editor = getattr(self._dock, "_fm_layout_editor", None)
            if editor is None:
                tab.set_editing(True)
                self._dock._fm_sections.open_section(tab.host_id())
            elif editor.begin_panel(tab.host_id()):  # it opens the section; a refusal is said there
                self._dock._fm_sections.open_section(tab.host_id())
            return
        if command == "duplicate":
            self.edit_module(module_id)
            return
        if command not in ("rename", "delete", "split"):
            return
        generation = self._generation
        module = next(item for item in self.modules() if item["id"] == module_id)
        proposed = self.split_proposal(module_id) if command == "split" else None
        if command == "split" and proposed is None:
            tab.set_status(_tr("A dock shows this panel whole: there is nothing to split."))
            return
        menu = QMenu(self._dock)
        form = QWidget(menu)
        column = QVBoxLayout(form)
        label = QLabel(_tr("Rename…") if command == "rename" else
                       _tr("Split “{title}” into {count} panels?").format(title=module["title"],
                                                                         count=len(proposed.parts))
                       + "\n" + self.split_words(module_id, proposed) if command == "split" else
                       _tr("Delete “{title}”? Its filter is removed from the layers.").format(title=module["title"]), form)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        column.addWidget(label)
        field = QLineEdit(module["title"], form) if command == "rename" else None
        if field is not None:
            field.setMaxLength(model.MAX_TITLE)
            field.selectAll()
            column.addWidget(field)
        buttons = QHBoxLayout()
        cancel = QPushButton(_tr("Cancel"), form)
        confirm = QPushButton(_tr("Rename…") if command == "rename" else _tr("Split") if command == "split"
                              else _tr("Delete"), form)
        confirm.setObjectName("pushButton_module_confirm")
        buttons.addWidget(cancel)
        buttons.addWidget(confirm)
        column.addLayout(buttons)
        action = QWidgetAction(menu)
        action.setDefaultWidget(form)
        menu.addAction(action)

        refused = []

        def accepted():
            if field is not None and not field.text().strip():
                return
            if not self._closed and generation == self._generation and self.tab(module_id) is tab:
                try:
                    if command == "split":
                        menu.close()  # before the session of the split places its bar
                        self.split(module_id, shown=proposed)
                        return
                    self.rename(module_id, field.text()) if command == "rename" else self.delete(module_id)
                except (model.ModuleError, WidgetError) as exc:
                    tab.set_status(str(exc), error=True)
                    refused.append(str(exc))
                    return
                # Taken at a later try: the refusal of an earlier one, still said in the panel, is answered now
                now = self.tab(module_id)
                if refused and now is not None and now.status() == (refused[-1], True):
                    now.set_status("")
                    self.refresh_status()
            menu.close()

        confirm.clicked.connect(accepted)
        cancel.clicked.connect(menu.close)
        if field is not None:
            field.returnPressed.connect(accepted)
            field.textChanged.connect(lambda text: confirm.setEnabled(bool(text.strip())))
        self._menus.append(menu)
        menu.aboutToHide.connect(lambda: self._drop_menu(menu))
        from ..widgets.bubble_menu import CURSOR, bubble
        bubble(menu, CURSOR)
        menu.popup(QCursor.pos())
        if field is not None:
            field.setFocus()

    def _drop_menu(self, menu):
        """A question closed: the menu that held it goes."""
        if menu in self._menus:
            self._menus.remove(menu)
        menu.deleteLater()

    def teardown(self):
        if self._closed:
            return
        self._closed, self._loading = True, True
        self._action_timer.stop()
        self._auto_timer.stop()
        native = getattr(self._dock, "_fm_direct", None)  # « Filter directly » of EXPLORING: its ties to the project
        if native is not None:
            native.retire()
        self._duos.forget()
        self.ready.shutdown()
        self.twins.shutdown()
        self._driver.facets = None
        self._facets.forget()
        if self._criteria is not None:
            self._criteria.forget_files()
        self._margin.teardown()
        self._follower.forget()
        try:  # none of what follows may be skipped for a signal already cut
            self._driver.worked.disconnect(self._follower.chosen)
        except (RuntimeError, TypeError):
            pass
        room = getattr(self._dock._fm_sections, "room", None)
        if room is not None:
            try:
                room.project_changed()  # a handle just dragged is written
            except RuntimeError:  # the dock went first: the rest is undone all the same
                logger.debug("The splitter was gone before the panels", exc_info=True)
        try:
            self._application.focusChanged.disconnect(self._focus_changed)
        except (RuntimeError, TypeError):
            pass
        self._end_pass(restore=True)
        self.cancel()
        self._stages.clear()
        self._status_timer.stop()
        self._generation += 1
        try:
            self._driver.layer_changed.disconnect(self._layer_changed)
        except (RuntimeError, TypeError):
            pass
        self._close_menus()
        for module_id in list(self._tabs):
            self._remove(module_id)
        for name, slot in (("cleared", self._cleared), ("readProject", self.reload)):
            try:
                getattr(self._project, name).disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        for name in ("layersAdded", "layersRemoved"):
            signal = getattr(self._project, name, None)
            if signal is not None:
                try:
                    signal.disconnect(self._inline_layers_changed)
                except (RuntimeError, TypeError):
                    pass
        self._dock._fm_sections.on_reordered = None
        if self._view is not None and getattr(self._view, "on_explorer", None) == self._explorer_chosen:
            self._view.on_explorer = None
