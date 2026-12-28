"""Agent tools create the same project descriptions the dock consumes."""
import logging

from ...core.agent.tool_executor import ToolFailure
from ...core.modules.clicked_object import ENGINES
from ...core.modules.similar_objects import LEAST, MOST, NEAR
from ...core.modules import (duos, icon_choice, icons, kinds, margin_tools, model, page_state, panel_layout, panel_review,
                             profile, roles, row_look, split, twins, widget_fit)
from ...core.modules.apply_plan import settings
from ...core.modules.errors import WidgetError
from ...core.modules.ready_duos import ABOVE, DASHBOARD, DUO, FORMS, SINGLE, explained, there
from ...core.modules import choosers
from ...core.modules.spatial import MAX_EXPRESSION, MODES, SETTING_KEYS, fits as setting_fits, is_display_expression
from ..modules import rows, runner, store, twins_store
from ..public_api.panel_options import row_lines, tab_order
from ..qgis.source_capability_probe import reads_beyond_source
from . import dashboard_page

logger = logging.getLogger("FilterMate.agent")
EDITING_REFUSAL = ("The user is rearranging the panels of FilterMate: the custom tabs cannot change until they finish "
                   "editing the layout. Nothing was changed; try again later.")
NEWER_FORMAT = "This project uses a newer custom tab format."
# A chart of a joined or virtual field: it is made, and filters nothing (``rows.pick_field_refusal``)
CHART_BEYOND = ("{field} is a joined or virtual field: a click on this chart selects features, Filter leaves them "
                "out. A list, a range or a period of the same field does filter.")
# Where create_widget without module put the widget, for the model to tell the user: the panel open, the one the
# widgets of this request went to, or a new one.
WIDGET_PLACE = {"open": "Added to the custom panel open, {title} ({id}).",
                "turn": "Added to the custom panel {title} ({id}), with the widgets made before in this request.",
                "new": "Added to a new custom panel, {title} ({id}), above FILTERING (the default): what is chosen "
                       "selects, FILTERING below filters from it. For a panel on its own, make it with create_module "
                       "and place.",
                "alone": "Added to a new custom panel, {title} ({id}), on its own at the bottom ({reason}): a choice "
                         "selects on the map, Filter filters.",
                "own": "Added to a new custom panel, {title} ({id}), which opens on its own, without FILTERING "
                       "under it: this widget filters its targets by itself, and the Filter button runs it."}
# What create_module says of a panel it made above FILTERING because neither place nor duo was given, and of the
# panel it made alone instead when that was refused.
ABOVE_FILTERING = ("Above FILTERING (the default): what is chosen selects, FILTERING below filters from it. For a "
                   "panel on its own, give place.")
ABOVE_REFUSED = "Made on its own at the bottom: it could not be made above FILTERING ({reason})."
NOT_ABOVE = "it could not be made above FILTERING: {reason}"
# Where no panel stands above FILTERING (``ModulesController._has_filtering``): a panel linked to it would filter by
# itself there, under an answer that says FILTERING filters (review of 21/12/2026).
NO_FILTERING = "FILTERING is turned off, or this dock lists its sections without the row of tabs"
# A widget that names the layers it filters (targets) filters them by itself: its panel opens on its own from then
# on, where it stands, though it was made or put above FILTERING (core/modules/roles.py, decided on 21/12/2026). Until
# then FILTERING stayed under it with the Filter button, which never ran the targets of a widget: a panel made there
# by default was moved to the bottom, where it had no margin of buttons, and one put there on purpose was only told.
OWN_FILTER = ("The panel {title} ({id}) opens on its own from now on, without FILTERING under it: this widget filters "
              "its targets by itself, and the Filter button runs the widgets of the panel.")
# set_module asked to put such a panel with FILTERING: the link is written, and waits.
OWN_FILTER_KEPT = ("The panel {title} ({id}) filters its targets by itself: it opens on its own, and FILTERING comes "
                   "under it only once none of its widgets has a target.")
# The other way (remove_widget, set_widget, split_module): the last widget that filtered by itself went, the link kept
# holds again.
UNDER_AGAIN = ("The panel {title} ({id}) opens with FILTERING under it again: none of its widgets filters layers by "
               "itself any more, what is chosen in it selects and FILTERING filters from it.")
# create_widget without module, where it cannot go: the panels full, or the panel it would go to.
WIDGET_PANELS_FULL = ("There are already {count} panels and no custom panel is open: name one with module ({panels}), "
                      "or remove a panel first.")
WIDGET_PANEL_FULL = ("The custom panel {title} ({id}) holds {count} widgets already: name another panel with module, "
                     "or remove a widget first.")
PAGE_BUSY = "The panels are filtering, or wait for an answer of the user: the dashboard page changes once they are done."
UNSCOPED_WIDGET = "A widget id names its custom panel (m1.w1): see the custom tabs of the project."
HIDDEN_ROW = "{id} is the choice drawn on the map of its panel, not a widget: set_widget does not change it."
SET_NOTHING = ("Give what changes: title alone renames the widget; options of its look alone (show_title, folded, "
               "height, icon, card, position) change how and where it shows; kind and layer with the settings remake it.")
SET_WHOLE = ("set_widget renames with title alone, and changes how and where the widget shows with the options of its "
             "look alone (show_title, folded, height, icon, card, position). To change anything else, give the widget "
             "whole as create_widget takes it, kind and layer included (missing: {missing}); its place, size and, on the same "
             "field, what is chosen stay.")
# split_module without parts, on a panel a dock shows whole, or in a project that can take no panel more.
SPLIT_SMALL = ("The custom panel {title} ({id}) holds {count} widgets: a dock shows about {size} without scrolling, so "
               "FilterMate proposes no split. Nothing was changed; to split it anyway, describe parts.")
SPLIT_CHAINED = ("The custom panel {title} ({id}) holds {count} widgets, but a spatial filter chains its filters in one "
                 "pass: FilterMate proposes no split. Nothing was changed; to move what only shows (numbers, charts) "
                 "to another panel, describe parts.")
SPLIT_FULL = f"A project holds at most {model.MAX_MODULES} panels: remove one before splitting this one."
# The refusals of the panels proposed (create_proposed): the card says them in the words of the user.
PROPOSALS_STALE = "The layers of the project changed since these panels were proposed: ask for them again."
PROPOSALS_THERE = "The project has these panels already: ask for the panels again."
PROPOSALS_FULL = f"A project holds at most {model.MAX_MODULES} panels: untick some, or delete a panel."

PROPOSALS_NOTE = ("The user sees these panels on a card and creates the ones they tick with its Create button: nothing "
                  "is created until then. Do not repeat them: one sentence is enough.")
# The duos « + » offers too (core/modules/ready_duos.py), proposed on the card since 18/12/2026: the same list.
OFFERS_NOTE = ("The user sees these dashboards on a card, each made of pairs of panels (above what is chosen, below "
               "what filters), ticks the ones they want and chooses on it what Create makes of a pair: a duo that "
               "opens and filters together, a panel above and one below each chosen on its own, or a single panel. "
               "Nothing is created until then. Do not repeat them: one sentence that asks which one they want, and in "
               "which of these forms, is enough.")
# Where the panels window can take them (26/12/2026): the card has a fourth form, said after the three others
OFFERS_BOARD = (" Here the card has a fourth form, Dashboard: single panels put on the Dashboard page of the panels "
                "window, for a user who wants them beside the map rather than in the dock.")
GUESSED_NOTE = "made without it: the user confirms a guessed link with the + button of the dock"
NO_OFFER = ("No dashboard to offer now: the panels of the project show what could be offered already, or no vector "
            "layer has a field worth a widget. Do not build again what the project has (list_modules); ask the user "
            "what they want to see, then build that with create_module and create_widget.")


PICK_MODES = choosers.MODES
# What create_widget takes in ``options``, beside the arguments of its schema (core/modules/choosers.py, widget_types).
WIDGET_OPTIONS = {
    "pick": ("key", "mode", "expression"), "record": ("key", "fields", "subtitle", "related"),
    "results": ("key", "fields", "related", "sort", "descending", "lines"),
    "stat": ("among", "per", "look"), "values": ("look",),
    # Its choice and the settings create_widget has no argument for (core/modules/spatial.py: SETTING_KEYS)
    "spatial": ("mode", "expression", "settings", "filter_source"),
    "zone_values": ("above", "quantity"), "cloud_cut": ("width", "at"),
    "clicked_object": ("engine",), "objects_alike": ("likeness", "near")}
# How and where any widget shows, beside what it reads (26/12/2026, « plus de personnalisation »): its name shown or
# not, folded or open, taller, its place among the widgets of its panel (core/modules/row_look.py). set_widget takes
# them alone, with ``card``: the widget is changed in its place, nothing is chosen nor read again. Its place goes in
# its options there (its schema has no room for an argument more, test_tool_weight.py); create_widget takes it as its
# argument ``position``, and there too.
LOOK_OPTIONS = row_look.LOOK
# A panel above FILTERING, in the place of EXPLORING (duo filtering): its first widget on a layer tells the agent how
# FILTERING is made ready for it (skills/panels, « A panel of widgets above FILTERING »)
FILTERING_NEXT = ("FILTERING under this panel filters from what is chosen in {layer}: that layer becomes its source, "
                  "and the band of the panels says « → N matching ». To prepare it, call set_layer_options on {layer} "
                  "with layers_to_filter (the layers to filter), geometric_predicates [\"Intersect\"] and buffer_value "
                  "{metres} (twice the distance between its features), unless the user said otherwise.")
RELATED_KEYS = ("layer", "fields", "field", "among", "title")
SETTING_BOUNDS = {"simplify_tolerance": "a number, 0 or more", "use_centroids_source_layer": "true or false",
                  "buffer_value_expression": f"a text of {MAX_EXPRESSION} characters at most"}
NO_TARGETS = ("This spatial filter names no layer to filter (targets): it filters none until the user ticks some in "
              "its row. What is chosen in it selects, and FILTERING under its panel filters from it.")


def widget_options(kind, given):
    """The ``options`` of create_widget as arguments of the row.

    Raises:
        ToolFailure: An option the kind does not take, named with those it takes.
    """
    known = WIDGET_OPTIONS.get(kind, ()) + ("card",)
    refused = sorted(set(given) - set(known) - set(LOOK_OPTIONS))
    if refused:
        raise ToolFailure(f"{kind} takes these options: {', '.join(known)}; not {', '.join(refused)}. Any widget "
                          f"takes {', '.join(LOOK_OPTIONS)} and {row_look.PLACE} too.")
    related = given.get("related")
    if related is not None and (not isinstance(related, dict) or not related.get("layer")
                                or set(related) - set(RELATED_KEYS)):
        raise ToolFailure(f"related takes {', '.join(RELATED_KEYS)}; layer is the linked layer.")
    for name in ("key", "subtitle", "sort", "look", "card", "expression"):
        if name in given and not isinstance(given[name], str):
            raise ToolFailure(f"{name} is a text.")
    modes = PICK_MODES if kind == "pick" else MODES
    if "mode" in given and given["mode"] not in modes:
        raise ToolFailure(f"mode is one of {', '.join(modes)}.")
    if "settings" in given and (not isinstance(given["settings"], dict) or set(given["settings"]) - set(SETTING_KEYS)):
        raise ToolFailure(f"settings takes {', '.join(SETTING_KEYS)}.")
    if kind in ("spatial", "pick") and len(given.get("expression") or "") > MAX_EXPRESSION:
        raise ToolFailure(f"expression is a text of {MAX_EXPRESSION} characters at most.")
    if kind == "pick" and (given.get("mode") == choosers.CUSTOM) != bool((given.get("expression") or "").strip()):
        raise ToolFailure("A pick filters by an expression with mode custom_selection and options.expression "
                          "together.")
    if kind == "pick" and given.get("expression") and is_display_expression(given["expression"]):
        raise ToolFailure("options.expression keeps features by a comparison, such as \"stars\" > 3: a field "
                          "alone keeps all of them.")
    # Those the options of a panel do not check (rows._spatial_options): named here, not refused as a whole later
    for name, bound in SETTING_BOUNDS.items():
        if name in (given.get("settings") or {}) and not setting_fits(name, given["settings"][name]):
            raise ToolFailure(f"settings.{name} is {bound}.")
    if "filter_source" in given and not isinstance(given["filter_source"], bool):
        raise ToolFailure("filter_source is true or false.")
    if "engine" in given and given["engine"] not in ENGINES:
        raise ToolFailure(f"engine is one of {', '.join(ENGINES)}.")
    if "likeness" in given and (isinstance(given["likeness"], bool) or not isinstance(given["likeness"], (int, float))
                                or not LEAST <= given["likeness"] <= MOST):
        raise ToolFailure(f"likeness is a number, in percent ({LEAST} to {MOST}).")
    if "near" in given and (isinstance(given["near"], bool) or given["near"] not in (0, *NEAR)):
        raise ToolFailure(f"near is one of 0, {', '.join(map(str, NEAR))} (metres).")
    for name in ("fields", "among"):
        for holder in (given, related or {}):
            if name in holder and not isinstance(holder[name], list):
                raise ToolFailure(f"{name} is a list.")
    try:
        row_look.checked(given)
    except WidgetError as exc:
        raise ToolFailure(str(exc)) from None
    return dict(given)


def proposals_answer(found):
    """What propose_panels tells the model of ``found`` (``profile.Proposals``): each panel in a few words, or why
    there is none."""
    if not found.proposals:
        return {"proposed": [], "reason": found.reason}
    return {"proposed": [dict(title=proposal.title, reason=proposal.reason,
                              widgets=[profile.row_line(spec) for spec in proposal.rows])
                         for proposal in found.proposals], "note": PROPOSALS_NOTE}


def offers_answer(offers, words=str, dashboard=False):
    """What propose_panels tells the model of the duos offered (``ready_duos.Offer``): each dashboard by the titles the
    card shows, what stands above and below each pair in plain words (``ready_duos.explained``: « the values of Type to
    click », not « Choice », 18/12/2026); what « Create » makes of an offer whose links stay to be confirmed in
    « + ». ``dashboard``: the card offers the form « Dashboard » too (``OFFERS_BOARD``)."""
    if not offers:
        return {"proposed": [], "reason": NO_OFFER}
    return {"proposed": [dict(title=offer.named(words), reason=offer.reason(words), duos=[
        dict(zip(("title", "above", "below"), (duo.named(words), *explained(duo)))) for duo in offer.made()],
        **({"guessed_link": GUESSED_NOTE} if offer.links else {})) for offer in offers],
        "note": OFFERS_NOTE + (OFFERS_BOARD if dashboard else "")}


def offer_layers(offer):
    """The ids of the layers the widgets of an offer read: their own, the one whose features they count beside it
    (``related``, ``per``), those a spatial filter reaches (``targets``)."""
    found = set()
    for widget in (widget for duo in offer.made() for widget in (*duo.above, *duo.below)):
        found.update((widget.get("layer"), widget.get("per"), (widget.get("related") or {}).get("layer")))
        found.update(widget.get("targets") or ())
    return {name for name in found if name}


def as_shown(dock, modules):
    """The panels as the agent reads them and counts ``position``: those of a rail in the order of their tabs, which the
    layout of the dock keeps beside them, each rail in the places of its own."""
    order = tab_order(dock)
    if order is None:
        return modules
    panels = {model.section_key(tab["id"]): tab for tab in modules}
    keys = list(panels)
    for line in order.values():
        keys = panel_layout.in_turn(keys, line)
    return [panels[key] for key in keys]


def as_read(dock, modules):
    """``as_shown``, and the widgets of each panel in the order they are shown in it: what the agent reads, and counts
    ``options.position`` from (``ModuleTools._rank``). The layout of the dock keeps that order beside the panels once
    a widget was moved (a session, set_widget with a position: ``LayoutEditor.place_row``). Never saved as such: a
    session, once done, and the agent move a widget in the project too (the pass follows the order shown,
    ``ModulesController._displayed_order``; what the panel is said to apply, the order of the project). The two still
    differ for a row shown outside its panel, or a panel arranged by a version of before."""
    modules = as_shown(dock, modules)
    lines = row_lines(dock)
    if lines is None:
        return modules
    out = []
    for tab in modules:
        by_id = {row["id"]: row for row in tab["rows"]}
        shown = [name for name in lines.get(model.section_key(tab["id"]), ()) if name in by_id]
        out.append(dict(tab, rows=[by_id[name] for name in panel_layout.in_turn(list(by_id), shown)])
                   if shown else tab)
    return out


def summary(modules, share_values=True, direct=None, page=()):
    """What the agent is told of the panels. ``direct``: « Filter directly » of the dock, what each panel does (its own
    ``auto`` otherwise). ``page``: the panels on the dashboard page of the panels window."""
    # A panel that filters by itself opens alone, whatever link the project keeps for it (core/modules/roles.py)
    mates = {**duos.both_ways(model.duos(modules)), **dict.fromkeys(roles.explorers(modules), duos.FILTERING)}
    # The map follows the choice of a duo when either of its panels says so (PanelActions.follows)
    follow = {tab["id"] for tab in modules if tab.get("zoom") is True}
    return [dict(id=tab["id"], title=tab["title"], place=tab["place"], layout=model.layout_of(tab),
                 **({"icon": word} if (word := icon_choice.word_of(tab.get("icon"))) else {}),
                 auto=(tab.get("auto") if direct is None else direct) is True,
                 **({"zoom": True} if {tab["id"], mates.get(tab["id"])} & follow else {}),
                 **({"dashboard": True} if tab["id"] in page else {}),
                 **({"duo": mates[tab["id"]]} if tab["id"] in mates else {}), rows=[
        dict({key: row.get(key, True if key == "on" else "") for key in
              ("id", "kind", "title", "layer_name", "on")},
             **(kinds.get(row.get("kind")).summary(row, share_values) if kinds.get(row.get("kind")) else {}),
             **row_look.told(row, tab))
        for row in model.widget_rows(tab["rows"])]) for tab in modules]


class ModuleTools:
    def __init__(self, dock, protection, turn=None, words=str):
        """
        Args:
            turn: What the tools keep from one call to the next of a request (the panel create_widget without module
                went to), kept by the caller for the request; None: each call alone.
            words: The titles a split gives its panels (core/modules/split.py) in the words of the user: a
                translation, as the dock gives them; ``str``: in English.
        """
        self.dock, self.protection = dock, protection
        self.turn = {} if turn is None else turn
        self.words = words

    def _filtering_next(self, modules, module_id, row):
        """``FILTERING_NEXT`` for the first widget of a request on a vector layer with geometry, in a panel above
        FILTERING that reads that layer only (FILTERING takes its source from such a panel; one that reads several
        waits for the choice that says which, ``ModulesController.source_follows``); "" otherwise."""
        told = self.turn.get("filtering_told", ())
        if module_id not in roles.explorers(modules) or module_id in told:
            return ""
        read = {item.get("layer_id") for tab in modules if tab["id"] == module_id
                for item in model.widget_rows(tab["rows"]) if item.get("layer_id")}
        if len(read) != 1:
            return ""
        try:
            from qgis.core import QgsProject, QgsVectorLayer
            from ..modules.project_profile import layer_span
            from ...core.modules.ready_duos import near_metres
            layer = QgsProject.instance().mapLayer(row.get("layer_id") or "")
            if not isinstance(layer, QgsVectorLayer) or not layer.isSpatial():
                return ""
            count = layer.featureCount()
            metres = near_metres(layer_span(layer), count if count >= 0 else None)
        except Exception:  # a hint is not worth a failure of the call
            logger.debug("The hint of FILTERING was not made", exc_info=True)
            return ""
        self.turn["filtering_told"] = [*told, module_id]
        return FILTERING_NEXT.format(layer=layer.name(), metres=metres)

    def _has_filtering(self):
        """A panel can stand above FILTERING in this dock (``ModulesController._has_filtering``: FILTERING shown, the
        row of tabs on). A dock that cannot say is taken to."""
        asked = getattr(getattr(self.dock, "_fm_modules", None), "_has_filtering", None)
        try:
            return not callable(asked) or asked() is not False
        except Exception:  # noqa: BLE001 - a dock being closed: the panel is made, as by default
            logger.debug("The dock did not say whether a panel stands above FILTERING", exc_info=True)
            return True

    def _above_filtering(self, modules, title, icon=model.DEFAULT_ICON, layout=model.DEFAULT_LAYOUT):
        """A new panel in the place of EXPLORING, above FILTERING (``duos.FILTERING``): the form the agent makes by
        default. Where no panel stands above FILTERING, or that is refused, it is the panel as it was made before,
        alone at the bottom: the default never fails a call that succeeded.

        Returns:
            (the panels with the new one, the new one, why it is not above FILTERING: "" when it is).
        """
        refused = "" if self._has_filtering() else NO_FILTERING
        if not refused:
            tab = model.make_module(modules, title, "top", icon, layout, retired=store.retired())
            tab["applied_settings"] = settings(tab)  # nothing applied yet, as a panel made in the dock
            try:
                return model.with_duo(model.with_module(modules, tab), tab["id"], duos.FILTERING), tab, ""
            except (model.ModuleError, ValueError) as exc:
                refused = str(exc).rstrip(".")
        tab = model.make_module(modules, title, "bottom", icon, layout, retired=store.retired())
        tab["applied_settings"] = settings(tab)
        return model.with_module(modules, tab), tab, refused

    def _save(self, modules):
        controller = getattr(self.dock, "_fm_modules", None)
        if controller is None:
            raise ToolFailure("The custom tabs of the dock are unavailable.")
        try:
            saved = controller.save(modules)
            if store.read_modules() != (saved if isinstance(saved, list) else modules):
                raise ToolFailure("The custom tabs could not be saved in this project.")
        except model.ModuleError as exc:
            raise ToolFailure(str(exc)) from None

    def _move_tabs(self, modules):
        """The tabs of the panels in the order of ``modules``: the layout of the dock keeps its own, and « put this
        panel first » moved nothing there. The panels are saved: a tab that cannot move fails no call."""
        follow = getattr(getattr(self.dock, "_fm_layout_editor", None), "tabs_follow", None)
        try:
            if callable(follow):
                follow([model.section_key(tab["id"]) for tab in modules])
        except Exception:  # noqa: BLE001
            logger.warning("The tabs of the panels were not put in their order", exc_info=True)

    def _read_line(self, modules, module_id):
        """The ids of the widgets of the panel ``module_id`` in the order the agent reads them (``as_read``)."""
        panel = next(tab for tab in as_read(self.dock, modules) if tab["id"] == module_id)
        return [row["id"] for row in model.widget_rows(panel["rows"])]

    def _can_place(self, widget_id=None):
        """Whether the dock can show the widget elsewhere among those of its panel now (any widget about to be made
        when none is named): ``LayoutEditor.can_place``. True without a dock that keeps a layout: the panel shows the
        order of its rows."""
        can = getattr(getattr(self.dock, "_fm_layout_editor", None), "can_place", None)
        if not callable(can) or row_lines(self.dock) is None:
            return True
        try:
            return can(widget_id) is True
        except Exception:  # noqa: BLE001
            logger.warning("Whether the widget %s can be moved is not known", widget_id, exc_info=True)
            return False

    def _rank(self, modules, module_id, widget_id, place, read):
        """Where the widget goes among the rows of its panel in the project, to stand at ``place`` among those the
        agent read (``read``); None when no place is asked, and when the dock cannot show it there now (shown in
        another section, busy): it then stays where it is in the project too, and ``_placed`` says it. The same rank
        where nobody arranged the panel by hand."""
        if place is None or not self._can_place(widget_id if widget_id in read else None):
            return None
        tab = next(tab for tab in modules if tab["id"] == module_id)
        kept = [row["id"] for row in model.widget_rows(tab["rows"])]
        return panel_layout.beside(kept, read, widget_id, place)

    def _placed(self, module_id, widget_id, place, read):
        """The widget at ``place`` among those the agent read (``read``), where the layout of the dock shows it; a
        word for the model when it does not stand there ("" otherwise, and without a dock that keeps a layout: the
        panel shows the order of its rows). The panels are saved: it fails no call."""
        editor = getattr(self.dock, "_fm_layout_editor", None)
        lines = row_lines(self.dock)
        if place is None or lines is None or not callable(getattr(editor, "place_row", None)):
            return ""
        host = model.section_key(module_id)
        try:
            line = list(lines.get(host, ()))
            if widget_id not in line or not editor.place_row(
                    widget_id, panel_layout.beside(line, read, widget_id, place)):
                return row_look.NOT_MOVED
            rank = getattr(editor, "page_rank", None)
            on_page = row_look.on_page(rank(widget_id) if callable(rank) else None, place, len({widget_id, *read}))
            return " ".join(word for word in (on_page, self._unkept()) if word)
        except Exception:  # noqa: BLE001
            logger.warning("The widget %s was not put at its place", widget_id, exc_info=True)
            return row_look.NOT_MOVED

    def _unkept(self):
        """``row_look.NOT_KEPT`` when the project did not take the layout of the dock just changed; "" otherwise."""
        unsaved = getattr(getattr(self.dock, "_fm_layout_editor", None), "unsaved", None)
        return row_look.NOT_KEPT if callable(unsaved) and unsaved() is True else ""

    def _working(self):
        """Whether a pass, an Undo or a question of the panels is under way (``ModulesController.working``)."""
        working = getattr(getattr(self.dock, "_fm_modules", None), "working", None)
        return callable(working) and working() is True

    def _with_margin(self, modules, module_id, wanted):
        """``modules`` with the buttons ``wanted`` (``margin_tools.asked``) shows or hides in the margin of the panel, as
        the menu of the margin does (``PanelActions.with_buttons``)."""
        change = getattr(getattr(getattr(self.dock, "_fm_modules", None), "_margin", None), "with_buttons", None)
        if not callable(change):
            raise ToolFailure("The custom tabs of the dock are unavailable.")
        return change(modules, module_id, wanted)

    def _margin_shown(self, module_id, wanted):
        """``(the buttons the margin of the panel shows now, a word for the model when they are not as wanted)``."""
        margin = self.dock._fm_modules._margin
        margin.refresh()
        available, visible = margin.buttons(module_id)
        return list(visible), margin_tools.unmet(wanted, available, visible) if visible else margin_tools.NO_MARGIN

    @staticmethod
    def _applies_otherwise(before, modules, module_id):
        """Whether the panel ``module_id`` applies something else than in ``before`` (``apply_plan.settings``)."""
        try:
            was, now = (next(tab for tab in panels if tab["id"] == module_id) for panels in (before, modules))
            return settings(was) != settings(now)
        except Exception:  # noqa: BLE001 - a word for the model: it fails no call
            return False

    def _ask_passes(self, before, *names):
        """The panels ``names`` that apply by themselves take back what the call took away from them, then write it
        where it went (a split: the panel split first), as after the same change in the dock
        (ModulesController.ask_moved). Asked nothing, the condition of a widget removed stayed on the layers. The
        passes wait for the end of the turn (``hold``), whose Undo then takes them back with the call."""
        ask = getattr(getattr(self.dock, "_fm_modules", None), "ask_moved", None)
        if callable(ask):
            ask(before, *names, hold=True)

    def _set_direct(self, on):
        """« Filter directly » of the dock, asked as ``auto`` of a panel: one option for every panel and EXPLORING."""
        controller = getattr(self.dock, "_fm_modules", None)
        if controller is None:
            raise ToolFailure("The custom tabs of the dock are unavailable.")
        if self._direct() != on:
            # A refusal (a pass running, a newer format) is a ModuleError; the passes of what waited start at the end
            # of the turn (``hold``)
            controller.set_direct(on, hold=True)

    def _direct(self):
        """« Filter directly » of the dock, None when the dock does not say it."""
        try:
            on = self.dock._fm_modules.direct()[1]
        except (AttributeError, IndexError, TypeError):
            return None
        return on if isinstance(on, bool) else None

    def _release(self, tab):
        if not tab.get("applied"):
            return
        for layer_id in tab["applied"]:
            name = self.protection.name_of(layer_id)
            if name is not None:
                raise ToolFailure(f"{name!r} is protected from the agent: its tab filter cannot be removed.")
        leave = getattr(getattr(self.dock, "_fm_modules", None), "leave_preview", None)
        if callable(leave):  # as the deletion by the user: the preview of EXPLORING is not a filter of the tab
            leave(tab["id"])
        result = runner.unfilter(tab)
        if result.error:
            raise ToolFailure(result.error)

    @staticmethod
    def _panel(modules, given):
        """The id of the panel ``given`` names: its id, or its title when one panel alone bears it."""
        if any(tab["id"] == given for tab in modules):
            return given
        named = [tab["id"] for tab in modules if tab["title"].casefold() == str(given).strip().casefold()]
        if len(named) == 1:
            return named[0]
        if not modules:
            raise ToolFailure("This project has no custom panel yet: make one with create_module.")
        listed = ", ".join(f"{tab['id']} ({tab['title']})" for tab in (
            [tab for tab in modules if tab["id"] in named] or modules))
        raise ToolFailure((f"Several custom panels are titled {given!r}: give the id of one of " if named else
                           f"No custom panel {given!r}. Give the id of one of ") + listed + ".")

    def _mate(self, modules, given):
        """What a panel opens with: the id of another one, or FILTERING."""
        return duos.FILTERING if str(given).strip().casefold() == duos.FILTERING else self._panel(modules, given)

    def _modules(self):
        """The custom tabs of the project, when they may change now."""
        editor = getattr(self.dock, "_fm_layout_editor", None)
        if editor is not None and editor.editing is True:
            # Any session: its Discard puts the custom tabs back as they were, and its Undo would take this change.
            raise ToolFailure(EDITING_REFUSAL)
        modules = store.read_modules()
        if not store.writable():
            raise ToolFailure(NEWER_FORMAT)
        return modules

    def create_proposed(self, proposals, layer_ids):
        """The panels of ``proposals`` (core/modules/profile.py), all or none, saved as one change.

        Args:
            proposals: The ``profile.Proposal`` the user chose, in order.
            layer_ids: The layers of the project now: a proposal on a layer gone is no longer the one shown.

        Returns:
            The panels made, in order.

        Raises:
            ToolFailure: The refusals of ``run``, and ``PROPOSALS_*``: nothing was changed.
        """
        modules = self._modules()
        if any(not profile.layers_of(proposal) <= set(layer_ids) for proposal in proposals):
            raise ToolFailure(PROPOSALS_STALE)
        if any(profile.already_there(proposal, modules) for proposal in proposals):
            raise ToolFailure(PROPOSALS_THERE)
        if len(modules) + len(proposals) > model.MAX_MODULES:
            raise ToolFailure(PROPOSALS_FULL)
        made = []
        try:
            for proposal in proposals:
                module = profile.to_module(proposal, modules, store.retired())
                # Nothing applied yet, as a panel made in the dock (ModulesController.create) or row by row here.
                module["applied_settings"] = settings(dict(module, rows=[]))
                modules = model.with_module(modules, module)
                made.append(module)
            self._save(modules)
        except (WidgetError, model.ModuleError, ValueError) as exc:
            raise ToolFailure(str(exc)) from None
        return made

    def create_offered(self, offers, layer_ids, words=str, form=DUO):
        """The duos of ``offers`` (core/modules/ready_duos.py), all or none, saved as one change: the panels « + »
        makes of them. A link only guessed stays to be confirmed in « + »: the duos are made without it.

        Args:
            offers: The ``ready_duos.Offer`` the user chose, in order.
            layer_ids: The layers of the project now: an offer on a layer gone is no longer the one shown.
            words: The titles of the panels in the words of the user.
            form: What a pair is made as (``ready_duos.FORMS``): an upper and a lower panel that open together, the
                same two each on its own, or one panel; ``DASHBOARD`` makes the single panels too, which the caller
                then puts on the page of the panels window (the card of the agent, ui/controllers/agent_panels.py).

        Returns:
            (the panels made, in order; the id of the first one of each pair: the upper one, or the only one).

        Raises:
            ToolFailure: The refusals of ``run``, and ``PROPOSALS_*``: nothing was changed.
        """
        from ..modules import ready_duos
        modules = self._modules()
        # « Above FILTERING » is of the page « + », which sets FILTERING for it: a duo here
        form = form if form in FORMS and form != ABOVE else DUO
        if any(not offer_layers(offer) <= set(layer_ids) for offer in offers):
            raise ToolFailure(PROPOSALS_STALE)
        chosen = []
        for duo in (duo for offer in offers for duo in offer.made()):
            if duo not in chosen and not there(duo, modules):
                chosen.append(duo)  # once, for two offers that share it; not again, made since by « + » or a card
        if not chosen:
            raise ToolFailure(PROPOSALS_THERE)
        if len(modules) + (1 if form in (SINGLE, DASHBOARD) else 2) * len(chosen) > model.MAX_MODULES:
            raise ToolFailure(PROPOSALS_FULL)
        try:
            candidates, uppers = ready_duos.panels(modules, chosen, words, form=form)
            self._save(candidates)
        except (WidgetError, model.ModuleError, ValueError) as exc:
            raise ToolFailure(str(exc)) from None
        before = {module["id"] for module in modules}
        return [module for module in candidates if module["id"] not in before], uppers

    def _set_widget(self, modules, module_id, arguments):
        """``(the panels, whether they are saved, whether the widget is remade, a word for the model, the place asked
        or None, the look asked)`` once the widget ``arguments["widget_id"]`` of ``module_id`` is changed in its
        place. A title alone renames it, as its form does; the options of its look alone and its place
        (``row_look.ALONE``, ``row_look.PLACE``) change how and where it shows, as its menu and a layout session do:
        its settings stay. Its place is given in the project (``_rank``) and, once the panels are saved, in the
        layout of the dock (``_placed``): spatial filters moved apply in their new order. Anything else
        remakes it from the whole of what create_widget takes, through the form's own saving
        (``ModulesController.save_widget``): its id, place, size, fold and icon stay, and what it chose when it reads
        the same layer and field. An argument given empty ("", [], {}) is taken as not given. A panel that applies by
        itself is asked its pass, which waits for the end of the turn (``hold``, decision of Simon of 24/12/2026): it
        takes back the condition of the widget as it was and writes the new one, and the Undo of the turn takes both
        back. A rename asks none: it changes no condition."""
        widget_id = arguments["widget_id"]
        options, place = row_look.place_of(arguments.get("options"))
        arguments = dict(arguments, options=options) if "options" in arguments else arguments  # as said: no null
        given = {key: value for key, value in arguments.items()
                 if key != "widget_id" and value is not None and value != "" and value != [] and value != {}}
        if isinstance(given.get("title"), str):
            given["title"] = given["title"].strip()
            if not given["title"]:
                del given["title"]
        if not given and place is None:
            raise ToolFailure(SET_NOTHING)
        old = model.find_row(modules, widget_id)[1]
        if kinds.hidden(old.get("kind")):
            raise ToolFailure(HIDDEN_ROW.format(id=widget_id))
        rank = self._rank(modules, module_id, widget_id, place, self._read_line(modules, module_id))
        named = {"title": given["title"]} if "title" in given else {}  # a row without one keeps none
        if set(given) <= {"title"}:  # renamed, moved among the widgets of its panel, or both
            return model.with_row(modules, module_id, dict(old, **named), rank), False, False, "", place, {}
        if row_look.alone(given):
            # How it shows, alone: in its place, as its menu does. Its settings stay
            if kinds.get(old.get("kind")) is None:
                raise ToolFailure(row_look.UNKNOWN_KIND)
            look = widget_options(old.get("kind"), given["options"])
            row = row_look.shown(dict(old, **named), look)
            return model.with_row(modules, module_id, row, rank), False, False, "", place, look
        missing = [key for key in ("kind", "layer") if key not in given]
        if missing:
            raise ToolFailure(SET_WHOLE.format(missing=", ".join(missing)))
        controller = getattr(self.dock, "_fm_modules", None)
        if controller is None or True in (getattr(controller, "_closed", False), getattr(controller, "_loading", False)):
            raise ToolFailure("The custom tabs of the dock are unavailable.")  # its save would do nothing
        options, look = row_look.apart(widget_options(given["kind"], given.get("options") or {}))
        row_look.refused_before(given["kind"], look)  # before anything is saved
        asked = dict(look)
        description = {**options, **{key: value for key, value in given.items() if key not in ("options", "worth")}}
        description.setdefault("aggregate", "count")  # as create_widget, whose schema gives it
        # What create_widget does not say stays as the form keeps it: the card it stands in (options.card moves it),
        # its title shown or not (shown when it was stored without it, as the form reads it).
        if "card" not in description and old.get("card"):
            description["card"] = old["card"]
        description["show_title"] = look.pop("show_title", bool(old.get("show_title", True)))
        if "look" not in description and old.get("kind") == given["kind"]:
            # The look chosen stays: « List » of a few short values, which a widget made anew draws side by side
            description["look"] = old.get("look") or ""
        same_field, same_reading = self._reading(old, given)
        if "title" not in given and same_reading:
            description["title"] = old.get("title", "")  # a name given to it, still true of what it shows
        # What the agent said wins over what the widget kept (its targets aside: the form keeps their place); the
        # mode of a list goes with its expression (model._CHOICE_MODE): « One » takes the expression away too
        said = (set(options) | set(given)) - {"options", "worth", "targets", "centroid_targets"}
        if given["kind"] == choosers.PICK and said & {"mode", "expression"}:
            said |= {"mode", "expression"}
        try:
            # The field the widget reads already was chosen (by the user, often): not asked again whether it is worth one
            # Its pass at the end of the turn (``hold``): started between two calls, it refused the next one
            controller.save_widget(module_id, description, widget_id, worth=not same_field, said=said, hold=True)
        except RuntimeError as exc:
            if type(exc) is not RuntimeError or "deleted" not in str(exc):
                raise
            raise ToolFailure("The custom tabs of the dock are unavailable.") from None  # its objects of Qt are gone
        modules = store.read_modules()
        row = model.find_row(modules, widget_id)[1]  # saved: a refusal of the project is said
        if look or rank is not None:  # folded, taller, elsewhere: set on the widget remade, saved with the panels
            row, left = row_look.remade(row, look)
            return model.with_row(modules, module_id, row, rank), False, True, left, place, asked
        return modules, True, True, "", place, asked

    @staticmethod
    def _reading(old, given):
        """``(same field, same reading)``: whether the widget remade from ``given`` reads the field ``old`` reads, of
        the same layer, the field as its layer spells it (an alias, another case); and whether it shows what ``old``
        shows, the same way: the same field or none, kind, aggregate and expressions, values among and no count per
        another layer. Its title stays then. A widget of no field (a spatial filter, a count) reads no field the user
        chose: what create_widget refuses is refused (review of 23/12/2026)."""
        reference = given.get("layer")
        field = str(given.get("field") or "")
        try:
            layer = store.layer_of(dict(kind=given.get("kind"), layer_id=reference, layer_name=reference))
            if layer is None or layer.id() != old.get("layer_id"):
                return False, False
            fields = layer.fields() if callable(getattr(layer, "fields", None)) else None
            index = fields.lookupField(field) if field and fields is not None else -1
            if isinstance(index, int) and index >= 0:
                field = fields.at(index).name()
        except (AttributeError, RuntimeError, TypeError):
            return False, False
        was = str(old.get("field") or "")
        same = field == was if fields is not None else field.lower() == was.lower()  # a cloud spells its own
        options = given.get("options") or {}
        shown = (given.get("kind") == old.get("kind")
                 and (given.get("aggregate") or "count") == (old.get("aggregate") or "count")
                 and all(str(given.get(name) or "").strip() == str(old.get(name) or "").strip()
                         for name in ("data_expression", "label_expression"))
                 and (options.get("among") or None) == (old.get("among") or None)
                 and "per" not in options and not old.get("per"))
        return bool(field) and same, same and shown

    @staticmethod
    def _chart_beyond(modules, widget_id):
        """``CHART_BEYOND`` for a chart of a joined or virtual field, else ""."""
        row = model.find_row(modules, widget_id)[1]
        if row.get("kind") != "chart" or not row.get("field"):
            return ""
        layer = store.layer_of(row)
        if layer is None or not reads_beyond_source(layer, [row["field"]]):
            return ""
        return CHART_BEYOND.format(field=row["field"])

    @staticmethod
    def _suits(row, beside):
        """``(flaw, fit)`` of a widget just made or remade in the panel of the rows ``beside`` it: its field is worth
        none (``widget_note``), or another widget shows it better (``widget_fit``); each "" when there is nothing to
        say. The layer is read once for the two."""
        from ..modules import project_profile
        read = project_profile.widget_reading(row)
        flaw = project_profile.widget_note(row, read=read)
        return flaw, "" if flaw else project_profile.widget_fit(row, read, beside)

    def _open_panel(self, modules):
        """The id of the custom panel open in the dock, None when none is: a section of FilterMate is never one. A
        panel that stands above FILTERING is open too, though the dock names no active panel then (the bar serves
        FILTERING under it, ``ModulesController.section_opened``): it is the one the row of tabs shows, or comes
        back to once AGENT closes (``DuoView.showing``)."""
        controller = getattr(self.dock, "_fm_modules", None)
        active = getattr(controller, "active_id", None)
        module_id = active() if callable(active) else None
        if not isinstance(module_id, str):
            view = getattr(controller, "_view", None)
            showing = getattr(view, "showing", None)
            # Turned off (the sections listed the old way), the row keeps what it showed last: nothing is shown by it
            shown = showing() if callable(showing) and getattr(view, "on", False) else None
            if isinstance(shown, tuple) and len(shown) == 2 and shown[1] == duos.FILTERING:
                module_id = next((tab["id"] for tab in modules if model.section_key(tab["id"]) == shown[0]), None)
        return module_id if isinstance(module_id, str) and any(tab["id"] == module_id for tab in modules) else None

    def _show(self, module_id):
        """A panel made for a widget, opened as the dock opens a panel it made (ModulesController.create), and as the
        panels of a card are (ui/controllers/agent_panels.py)."""
        sections, controller = getattr(self.dock, "_fm_sections", None), getattr(self.dock, "_fm_modules", None)
        if sections is None or not hasattr(controller, "section_opened"):
            return
        key = model.section_key(module_id)
        try:  # the widget is made: a panel that does not open is no failure of the tool
            if sections.open_section(key):  # False: AGENT has the whole dock, the panel waits there
                controller.section_opened(key)
        except Exception:  # noqa: BLE001
            logger.exception("Agent: the panel %s made for a widget could not be opened", module_id)

    @staticmethod
    def _split(modules, module_id, parts, order=None):
        """The split of a panel: the ``parts`` the model describes, else the one FilterMate proposes, in the order
        the agent reads its widgets (``order``: the one the dock shows them in, as it proposes it itself,
        ``ModulesController.split_proposal``; None: the order of the panel)."""
        tab = next(tab for tab in modules if tab["id"] == module_id)
        if parts is not None:
            return split.chosen(tab, parts)
        found = split.proposal(tab, order, room=model.MAX_MODULES - len(modules))
        held = len(model.widget_rows(tab["rows"]))
        if found is None and held >= split.SPLIT_FROM and len(modules) >= model.MAX_MODULES:
            raise ToolFailure(SPLIT_FULL)
        if found is None:
            if held >= split.SPLIT_FROM:
                raise ToolFailure(SPLIT_CHAINED.format(title=tab["title"], id=module_id, count=held))
            raise ToolFailure(SPLIT_SMALL.format(title=tab["title"], id=module_id, count=held,
                                                 size=split.PANEL_SIZE))
        return found

    @staticmethod
    def _picked(modules, module_id):
        """``modules`` with the icon of the panel ``module_id`` chosen again from its title and its widgets. The
        icon of a panel still empty is free: that one chooses again once it holds a widget (two panels made, then
        filled: the first one filled keeps the icon of its subject)."""
        tab = next(tab for tab in modules if tab["id"] == module_id)
        said = [other if model.widget_rows(other["rows"]) else dict(other, icon="") for other in modules]
        icon = icon_choice.panel_icon(tab, tab["icon"], icon_choice.siblings(said, module_id))
        return modules if icon == tab["icon"] else model.changed_module(modules, module_id, icon=icon)

    def describe(self, arguments, share_values=True):
        """describe_module (26/12/2026): a custom panel as it stands, and what FilterMate remarks of it
        (core/modules/panel_review.py): its widgets in the order they are shown, each with its field and its settings,
        the panel it opens with. Nothing is written: read during a layout session too.

        Raises:
            ToolFailure: No panel of that id or title; a project of a newer format, whose panels this version does
                not read (told as the tools that write tell it, not as a project without a panel).
        """
        from ..modules import project_profile
        modules = store.read_modules()
        if not modules and not store.writable():
            raise ToolFailure(NEWER_FORMAT)
        module_id = self._panel(modules, arguments.get("module_id", arguments.get("module", "")))
        read = as_read(self.dock, modules)
        page = dashboard_page.shown(self.dock)
        told = {tab["id"]: tab for tab in summary(read, share_values, self._direct(), page)}
        tab = next(tab for tab in read if tab["id"] == module_id)
        mate = next((other for other in read if other["id"] == told[module_id].get("duo")), None)
        states = {store.GONE: set(), store.UNREAD: set()}
        others = {store.GONE: set(), store.UNREAD: set()}
        targets = {store.GONE: {}, store.UNREAD: {}}
        for row in model.widget_rows(tab["rows"]):
            try:
                state = store.layer_state(row)
                if state:
                    states[state].add(row["id"])
                # The other layer it reads: the one a figure is counted per, the related one of a record or a list
                other = row.get("per") or row.get("related")
                state = store.layer_state(other) if other else ""
                if state:
                    others[state].add(row["id"])
                for target in row.get("targets") or ():
                    state = store.layer_state(target)
                    if state:
                        targets[state][row["id"]] = targets[state].get(row["id"], 0) + 1
            except Exception:  # noqa: BLE001 - a layer that cannot be asked for is not said gone
                logger.debug("describe_module: the layer of %s was not read", row.get("id"), exc_info=True)
        answer = {"module": panel_review.with_fields(told[module_id], tab)}
        if mate is not None:
            answer["mate"] = panel_review.with_fields(told[mate["id"]], mate)
        answer["remarks"] = panel_review.remarks(tab, read, states[store.GONE], states[store.UNREAD],
                                                 targets[store.GONE], targets[store.UNREAD],
                                                 others[store.GONE], others[store.UNREAD],
                                                 project_profile.widget_misfits(model.widget_rows(tab["rows"])))
        page = dashboard_page.told(self.dock, tiles=module_id in page)
        if page:
            answer["dashboard"] = page
        return answer

    def run(self, name, arguments, share_values=True):
        # 22/12/2026: a panel the agent makes without naming its icon takes the one of its subject, its title first
        # (icon_choice.py); its widgets of the same request set it again (``_picked``). An icon named is kept.
        picked = name == "create_module" and "icon" not in arguments
        if "icon" in arguments:
            arguments = dict(arguments, icon=icons.file_name(arguments["icon"]))
        elif picked:
            arguments = dict(arguments, icon=icon_choice.title_icon(arguments.get("title"), model.DEFAULT_ICON))
        modules = before = self._modules()
        module_id = arguments.get("module_id", arguments.get("module", ""))
        new_panel, place, rank, read, look = False, "", None, (), {}
        if name == "create_widget" and not module_id:
            # No panel named: the one the widgets of this request went to (whatever the dock shows meanwhile), else
            # the custom panel open, else a new one named after the layer (2026-12-13: the widgets live in the
            # panels, the agent hosts none).
            module_id = self.turn.get("panel")
            place = "turn" if any(tab["id"] == module_id for tab in modules) else ""
            if not place:
                module_id = self._open_panel(modules)
                place = "open" if module_id is not None else "new"
            new_panel = module_id is None
            if new_panel and len(modules) >= model.MAX_MODULES:
                raise ToolFailure(WIDGET_PANELS_FULL.format(count=model.MAX_MODULES, panels=", ".join(
                    f"{tab['id']} ({tab['title']})" for tab in modules)))
            tab = next((tab for tab in modules if tab["id"] == module_id), None)
            if tab is not None and len(model.widget_rows(tab["rows"])) >= model.MAX_ROWS:
                raise ToolFailure(WIDGET_PANEL_FULL.format(title=tab["title"], id=tab["id"], count=model.MAX_ROWS))
        elif name in ("set_module", "remove_module", "create_widget", "split_module"):
            module_id = self._panel(modules, module_id)
        if name in ("remove_widget", "set_widget") and "." not in str(arguments.get("widget_id", "")):
            raise ToolFailure(UNSCOPED_WIDGET)
        made, created, found, flaw, fit, note, reason, saved = None, None, None, "", "", "", "", False
        page, buttons = None, None  # what set_module asks of the dashboard page, of the margin of the panel
        try:
            if new_panel:
                # Above FILTERING, as a panel made by create_module without place nor duo: a panel that cannot be
                # is made as it was before, alone at the bottom
                modules, tab, refused = self._above_filtering(modules, "panel")
                module_id = tab["id"]
                if refused:
                    place, reason = "alone", NOT_ABOVE.format(reason=refused)
            if name == "create_module":
                # The panel does what « Filter directly » of the dock says, as one made in the dock: ``auto`` sets the
                # option of the dock (``_set_direct``), not one of the panel
                beside = self._mate(modules, arguments["duo"]) if arguments.get("duo") else ""
                if not beside and not arguments.get("place"):
                    # Neither place nor duo (asked on 21/12/2026): above FILTERING, as the user prefers. A place
                    # given is a panel on its own, as it always was.
                    modules, tab, refused = self._above_filtering(
                        modules, arguments.get("title", ""), arguments.get("icon", model.DEFAULT_ICON),
                        arguments.get("layout", model.DEFAULT_LAYOUT))
                    module_id = tab["id"]
                    note = ABOVE_REFUSED.format(reason=refused) if refused else ABOVE_FILTERING
                else:
                    # With the panel it opens with and no place, the other stack is the only one there is
                    place_of = {duos.FILTERING: "bottom",
                                **{panel["id"]: panel["place"] for panel in modules}}.get(beside)
                    usual = "top" if place_of == "bottom" else "bottom"
                    tab = model.make_module(modules, arguments.get("title", ""), arguments.get("place", usual),
                                            arguments.get("icon", model.DEFAULT_ICON),
                                            arguments.get("layout", model.DEFAULT_LAYOUT), retired=store.retired())
                    tab["applied_settings"] = settings(tab)  # nothing applied yet, as a panel made in the dock
                    modules = model.with_module(modules, tab)
                    module_id = tab["id"]
                    if beside:
                        modules = model.with_duo(modules, module_id, beside)
            elif name == "set_module":
                if arguments.get("dashboard") is not None:
                    page = dashboard_page.checked(arguments["dashboard"], modules)
                    if self._working():  # as its menu, greyed out then
                        raise ToolFailure(PAGE_BUSY)
                    saved = set(arguments) <= {"module_id", "module", "dashboard"}  # nothing of the panel itself changes
                if arguments.get("margin") is not None:
                    buttons = margin_tools.asked(arguments["margin"])
                if "position" in arguments:
                    modules = as_shown(self.dock, modules)  # the list the agent read
                modules = model.changed_module(modules, module_id, **{
                    key: value for key, value in arguments.items()
                    if key not in ("module_id", "duo", "auto", "dashboard", "margin")})
                if "duo" in arguments:
                    beside = self._mate(modules, arguments["duo"]) if arguments["duo"] else ""
                    modules = model.with_duo(modules, module_id, beside)
                    panel = next(tab for tab in modules if tab["id"] == module_id)
                    if beside == duos.FILTERING and roles.filters(panel):
                        note = OWN_FILTER_KEPT.format(title=panel["title"], id=module_id)
                mate = duos.both_ways(model.duos(modules)).get(module_id)  # the one it stands with once the call is done
                if arguments.get("zoom") is False and any(tab["id"] == mate for tab in modules):
                    # Neither panel of the duo moves the map any more, as its button of the margin leaves them: the
                    # map follows while either says so (PanelActions.follows)
                    modules = model.changed_module(modules, mate, zoom=False)
                if buttons is not None:  # once with the panel it opens with: one choice for the duo
                    modules = self._with_margin(modules, module_id, buttons)
            elif name == "remove_module":
                self._release(next(tab for tab in modules if tab["id"] == module_id))
                modules = model.without_module(modules, module_id)
            elif name == "create_widget":
                # A technical field, or web addresses as names or bars, is refused, said why; a field empty for most
                # features or of one value is taken as asked, and the answer says it (``flaw``)
                # Its place given as set_widget takes it (options.position) is its argument ``position``
                given, rank = row_look.place_of(arguments.get("options") or {})
                if arguments.get("position") is not None:
                    rank = arguments["position"]
                read = self._read_line(modules, module_id)
                options, look = row_look.apart(widget_options(arguments.get("kind"), given))
                row_look.refused_before(arguments.get("kind"), look)  # before its layer is read
                row = row_look.shown(rows.create_row(modules, module_id, worth=True, **{
                    **options, **{key: value for key, value in arguments.items()
                                  if key not in ("module", "position", "options", "worth")}}), look)
                if new_panel:
                    modules = model.changed_module(modules, module_id, title=row.get("layer_name") or "panel")
                opened = module_id in roles.explorers(modules)  # with FILTERING under it, before this widget
                modules = model.with_row(modules, module_id, row,
                                         self._rank(modules, module_id, row["id"], rank, read))
                made = row["id"]
                if row["kind"] == "spatial" and not row.get("targets"):
                    note = NO_TARGETS  # taken, as the form takes it: said, for a model that forgot them
                if opened and module_id not in roles.explorers(modules):
                    # Its first widget that filters other layers by itself: the panel stays where it stands, with
                    # its margin of buttons, and opens on its own (said once)
                    if new_panel:
                        place = "own"
                    else:
                        note = OWN_FILTER
                beside = model.find_row(modules, made)[0]["rows"]
                flaw, fit = self._suits(row, beside)
                fit = fit or widget_fit.piled(beside, row)
            elif name == "remove_widget":
                module_id = arguments["widget_id"].split(".")[0]
                modules = model.without_row(modules, arguments["widget_id"])
            elif name == "set_widget":
                module_id = model.find_row(modules, arguments["widget_id"])[0]["id"]
                opened = module_id in roles.explorers(modules)
                read = self._read_line(modules, module_id)
                modules, saved, remade, left, rank, look = self._set_widget(modules, module_id, arguments)
                made = arguments["widget_id"]
                row = model.find_row(modules, made)[1]
                if remade:  # renamed, it said all it had to: nothing more is read of its layer
                    if row["kind"] == "spatial" and not row.get("targets"):
                        note = NO_TARGETS
                    elif opened and module_id not in roles.explorers(modules):
                        note = OWN_FILTER  # it filters other layers by itself now: the panel opens on its own
                    flaw, fit = self._suits(row, model.find_row(modules, row["id"])[0]["rows"])
                note = " ".join(word for word in (note, left) if word)
            elif name == "split_module":
                modules = as_shown(self.dock, modules)
                found = self._split(modules, module_id, arguments.get("parts"),
                                    self._read_line(modules, module_id))
                modules, created = split.made(modules, module_id, found, self.words, store.retired())
                # Nothing applied yet by the panels it adds, as a panel made in the dock (ModulesController.split)
                modules = [dict(tab, applied_settings=settings(dict(tab, rows=[]))) if tab["id"] in created else tab
                           for tab in modules]
            else:
                raise ToolFailure("Unknown custom tab tool.")
            if name in ("create_module", "set_module") and isinstance(arguments.get("auto"), bool):
                self._set_direct(arguments["auto"])  # before: a refusal leaves the panels as they were
            if picked or new_panel:
                self.turn["picked_icons"] = [*self.turn.get("picked_icons", ()), module_id]
            elif name == "set_module" and "icon" in arguments:  # named by the model: kept
                self.turn["picked_icons"] = [kept for kept in self.turn.get("picked_icons", ()) if kept != module_id]
            if name in ("create_widget", "set_widget") and module_id in self.turn.get("picked_icons", ()):
                picked = self._picked(modules, module_id)
                saved, modules = saved and picked == modules, picked
            if not saved:
                self._save(modules)
            ranked = created or name == "set_module" and "position" in arguments  # those split off go after their panel
            if ranked:
                self._move_tabs(modules)
            said = dashboard_page.set_page(self.dock, modules, module_id, page) if page is not None else []
            if ranked or page is not None:
                note = " ".join(word for word in (note, *said, self._unkept()) if word)
            if name in ("create_widget", "set_widget"):
                # Its place among the widgets shown, once the panel holds it: the layout of the dock keeps it. Then
                # what of its look is kept and shows nothing where it stands now (a card joins neighbours)
                moved = self._placed(module_id, made, rank, read)
                if name == "set_widget" and not remade and rank is not None and self._applies_otherwise(
                        before, modules, module_id):
                    # Spatial filters apply in the order shown, each from what the one above left: said, and its
                    # pass asked below
                    moved = " ".join(word for word in (moved, row_look.STEPS_MOVED) if word)
                panel = next(tab for tab in as_read(self.dock, modules) if tab["id"] == module_id)
                unseen = row_look.unseen(panel, next(row for row in panel["rows"] if row["id"] == made), look)
                note = " ".join(word for word in (note, moved, unseen) if word)
            if name in ("remove_widget", "split_module") or name == "set_widget" and not remade:
                # A widget changed in its place asks its pass too: it does nothing while the panel applies the same
                # (a card given to a list may put it under the one above; a spatial filter moved changes the order of
                # the steps)
                self._ask_passes(before, module_id, *(created or ()))
        except (WidgetError, model.ModuleError, ValueError) as exc:
            raise ToolFailure(str(exc)) from None
        descriptions = summary(as_read(self.dock, modules), share_values, self._direct(), dashboard_page.shown(self.dock))
        answer = {"modules": descriptions}
        if name != "remove_module":
            answer["module"] = next(tab for tab in descriptions if tab["id"] == module_id)
        if made is not None:  # the row this call made: with a position it is not the last of its panel
            answer["widget"] = next(row for row in answer["module"]["rows"] if row["id"] == made)
        if page is not None:
            answer["dashboard"] = dashboard_page.told(self.dock, relations=page.get("show") == page_state.RELATIONS)
        if buttons is not None:
            answer["margin"], unmet = self._margin_shown(module_id, buttons)
            note = " ".join(word for word in (note, unmet) if word)
        if flaw:
            answer["flaw"] = flaw
        elif fit:
            answer["fit"] = fit  # the field is worth a widget, another one shows it better (core/modules/widget_fit.py)
        if made is not None and name == "create_widget":
            row = next((item for tab in modules if tab["id"] == module_id for item in tab["rows"] if item["id"] == made),
                       {})
            hint = self._filtering_next(modules, module_id, row)
            if hint:
                answer["filtering"] = hint
        if created is not None:
            answer.update(created=list(created), how=found.how)
        # A panel made or renamed where one of its title stands: the user is offered to merge them (core/modules/twins)
        if name in ("create_module", "split_module") or new_panel or (
                name == "set_module" and ("title" in arguments or "place" in arguments)):
            # A layout edited and a project of a newer format, which show no note, refused the tool (``_modules``)
            try:  # a word more for the model: the panels are saved, it never fails the tool
                said = twins.agent_notes(modules, [module_id, *(created or ())], twins_store.read_apart())
            except Exception:  # noqa: BLE001
                logger.warning("The twins of a panel made by the agent were not looked for", exc_info=True)
                said = ""
            if said:
                answer["twins"] = said
        said = [WIDGET_PLACE[place].format(reason=reason, **answer["module"])] if place else []
        if note:
            said.append(note.format(**answer["module"]) if made is not None else note)
        if name in ("remove_widget", "set_widget", "split_module") and module_id in set(
                roles.explorers(modules)) - set(roles.explorers(before)) and self._has_filtering():
            said.append(UNDER_AGAIN.format(**answer["module"]))
        if said:
            answer["note"] = " ".join(said)
        if made is not None and name in ("create_widget", "set_widget"):
            beyond = self._chart_beyond(modules, made)
            if beyond:
                answer["note"] = " ".join(filter(None, (answer.get("note"), beyond)))
        if place:
            self.turn["panel"] = module_id  # the next widgets of the request without a panel go there too
            if new_panel:
                self.turn["made"] = module_id  # the last panel create_widget made by itself
                self._show(module_id)
        return answer
