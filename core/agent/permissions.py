# -*- coding: utf-8 -*-
"""How far the agent of the chat goes alone: risk classes of the tools, and the levels the modes of the chat run at.

Plain Python. Each tool falls in one risk class, from what it can break and how it is undone:

- ``READ``: it reads, nothing changes;
- ``VIEW``: the map moves, layers are shown or hidden, features selected;
- ``PROJECT``: filters, styles, layers added, CRS, layouts: undone with the turn;
- ``BUFFER``: data changed in the edit buffer: undone with the turn, gone for good once the user saves;
- ``LOCAL``: what cannot be undone here: files written, layers removed, features deleted once saved;
- ``OUTSIDE``: what brings the outside in or runs code: the network, external connectors, Python.

A level says up to which class a tool runs without asking. Above it the user is asked, except at ``advisor`` where
nothing that changes the project runs at all: the model is told to describe what it would do. The user may also
allow one tool for the rest of a conversation, from the question itself; code is asked again at every run.

Since 5.1.4 the user no longer picks a level: each mode of the chat runs at one (core/agent/postures.py): Respond at
advisor, Propose at careful, Act at standard, Auto at autonomous. Two calls of the class ``OUTSIDE`` are told apart
there, for the chat only (``PermissionPolicy.sources``):

- the data of a source the user enabled (``SOURCE_KINDS``: a basemap, OpenStreetMap, the elevation, the population,
  a service of the Sources tab, a database of QGIS ticked; ``add_layer`` of an https address on the very host of a
  source ticked, ``PermissionPolicy.hosts``): it runs alone in Act and Auto;
- any other address (``add_layer`` elsewhere or of a local file, a platform the user did not enable, a local copy, whose
  size and file only its question shows): asked in Act, alone in Auto, except one thing there: the first https address
  ``add_layer`` sends to a site the conversation does not know (core/agent/sites.py) is asked, the whole address shown:
  a model that reads a hidden instruction could put data of the project in it. A site is known from a source ticked, a
  layer of the project, or a yes of the conversation; a redirection to another one is not followed.

The small copy that comes with a layer added from a service (5.1.4, ``core/agent/work_area.py``): ``add_service_layer`` of
a platform ticked runs alone in Act and Auto, and when the server holds at most ``APP.OPTIONS.STREAM_COPY.auto_features``
features (10,000 by default, never more than ``max_features``) in the work area, the layer is made a copy in the temporary
files of the project with no further question: its data is the one the user already allowed to come in, kept in the
temporary folder, taken back by Undo. An explicit ``local_copy`` stays asked in Act (its size and file are what its
question shows), and so does ``add_service_layer`` of a platform not ticked, whose question says the layer may be copied.
Above the threshold nothing is copied: the layer stays on its service, cut to the area.

Code, the external connectors and the settings of FilterMate are asked in every mode. The recipes are
given no sources: what reaches outside is asked there as before.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, Iterable, List, Optional, Protocol, Sequence, Set, Tuple
from urllib.parse import urlsplit

if __package__ == "agent":  # standalone evaluation scripts put core/ on sys.path, without QGIS
    from modules.call_layers import chooses
else:
    from ..modules.call_layers import chooses
from .open_data import (
    KIND_DATABASE, KIND_ELEVATION, KIND_OVERPASS, KIND_POPULATION, KIND_XYZ, SERVICE_KINDS,
)
from .open_data import redirects_held
from .sites import host_of, site_of
from .skills import CONNECTOR_PREFIX
from .tool_catalog import CHECK_DATASET_FILE, FILTER_AND_EXPORT_ZIP, PROPOSE_PROCESSING_MAP, SEARCH_DATASETS

CONNECTOR_TOOL_PREFIX = "mcp_"  # the names of the tools of the external connectors (mcp_client.PREFIX)

READ, VIEW, PROJECT, BUFFER, LOCAL, OUTSIDE = range(6)
RISK_NAMES = ("read", "view", "project", "edit buffer", "irreversible", "outside")

ADVISOR = "advisor"
CAREFUL = "careful"
STANDARD = "standard"
AUTONOMOUS = "autonomous"
LEVELS = (ADVISOR, CAREFUL, STANDARD, AUTONOMOUS)
DEFAULT_LEVEL = STANDARD

RUN = "run"
ASK = "ask"
REFUSE = "refuse"
# A layer the user protected would change: refused at every level, never turned into a question.
PROTECTED = "protected"
# The user turned this tool off in the Tools tab: refused at every level, never turned into a question.
TURNED_OFF = "off"

# Exceptions of the Tools tab, by tool: they override the level for that tool alone.
RULE_ASK, RULE_ALLOW, RULE_NEVER = "ask", "allow", "never"
RULES = (RULE_ASK, RULE_ALLOW, RULE_NEVER)

# The arguments that name the layers a tool changes (its filter, style, data, name, or the layer itself). A layer only
# read (the source of a cross filter, the table of a join, an input of Processing) or only shown (zoom, selection,
# visibility, place in the tree) is not changed. The source of a cross filter is changed when the call masks it
# (filter_source) or gives it point cloud criteria, which stay in its subset after the run (see changed_layers).
CHANGED_LAYERS = {
    "apply_filter": ("layer_name",), "cross_filter": ("target_layers",), "geometry_filter": ("target_layers",),
    "point_cloud_filter": ("layers",), "clear_filters": ("layers",), "set_layer_style": ("layer",),
    "set_labels": ("layer",), "design_style": ("layer",), "apply_style_preset": ("layer",),
    "update_features": ("layer",), "delete_features": ("layer",),
    "add_features": ("layer",), "add_field": ("layer",), "join_layers": ("layer",), "rename_layer": ("layer",),
    "remove_layers": ("layers",),
    # A copy is a second layer on the same source, and no protected one: what is edited in it is written in the
    # file of the layer copied (2026-11-15: a protected layer was edited through its copy).
    "duplicate_layer": ("layer",),
    # The layer reads a file in place of its service: a protected layer keeps its source.
    "local_copy": ("layer",),
    # The options of the layers in FilterMate's panels: [{"layer": ..., "exploring": ..., "filtering": ...}].
    "set_layer_options": ("layers",),
    # The form of a layer (its lookup layers are only read), and the two layers a relation links: the form of each
    # changes, and a composition deletes the children with their parent. A relation removed names neither: its
    # layers are checked where it is found (QGISFilterMateAccessor.relations).
    "set_form": ("layer",), "relations": ("parent_layer", "child_layer"),
    # The layers a widget of a custom panel filters by itself; its own too when the call chooses in it (see
    # changed_layers). Those its panel filters already are read in the project (PANEL_PASSES).
    "create_widget": ("targets",), "set_widget": ("targets",),
    FILTER_AND_EXPORT_ZIP: ("layer_name",),
}
# Without any layer named, these act on every layer.
ALL_WHEN_NONE = frozenset({"clear_filters"})
# These write in the data of a layer, which every layer on the same source shows: opened twice, a protected layer was
# edited through the other one (28/12/2026). A filter or a style is of the one layer it is put on.
DATA_WRITES = frozenset({"update_features", "delete_features", "add_features", "add_field"})
# QGIS takes a removed layer out of the joins of the layers that join it: those change too. Editing a joined layer
# writes nothing in the layers that join it (an editable join writes from the layer that holds it into the joined one,
# and a cascaded delete goes the same way): they only show its new values, as from a source.
JOINED_CHANGES = frozenset({"remove_layers"})
# What a favorite, a map theme or a call on the custom panels changes is in the project, not in its arguments
# (Protection.favorite_layers, theme_layers, panel_layers). While each choice filters directly, a call that changes a
# panel writes its filter again at the end of the turn; create_module and set_module do with ``auto``, that turns it on.
PANEL_PASSES = frozenset({"set_widget", "remove_widget", "split_module", "remove_module", "create_module", "set_module"})
IN_PROJECT = PANEL_PASSES | {"apply_favorite", "map_theme"}
# Every other tool that writes changes no layer of the project the user has: here with the arguments that name a layer
# it only reads or shows. A tool of the catalogue that is neither here nor above fails
# test_permissions.TestEveryToolSaysWhatItChanges: a new one says which layers it changes, before a protected layer is
# changed through it (2026-12-27: the tools of the panels were missing, and filtered one).
LEFT_AS_IS = {
    # A layer made from others, or brought in
    "run_algorithm": (), "make_cartogram": ("layer",), "contour_lines": ("layer",),
    "segment_objects": ("raster", "guide_layer"), "similar_objects": ("raster", "example_layer"),
    "detect_objects": ("raster",), "add_layer": (), "add_service_layer": (), "add_basemap": (), "add_elevation": (),
    "add_population": (), "add_osm_features": (), "add_database_table": (),
    # Shown, selected, put elsewhere in the tree. set_exploring refuses a protected layer itself: only a part of its
    # options changes one (adapters/public_api/exploring_drive.py)
    "zoom_to": ("layer",), "select_features": ("layer",), "flash_features": ("layer",), "set_active_layer": ("layer",),
    "set_layers_visibility": ("layers",), "group_layers": ("layers", "above"), "control_qgis": ("layer",),
    "set_exploring": ("layer",), "bookmark": (), "show_message": (), "set_project_crs": (), "set_export_options": (),
    # Layouts, files, charts
    "create_layout": ("layers", "extent_layer"), "edit_layout": ("layer", "layers", "extent_layer"),
    "set_atlas": ("coverage_layer",), "export_layout": (), "open_layout": (), "preview_atlas": (),
    "export_layers": ("layers",), "export_chart": (), "add_chart_to_layout": (), "export_infographic": (),
    # What the agent keeps, its options, the settings. A step undone leaves a protected layer as it is
    # (TurnCheckpoint.undo), those of a recipe are each asked here in turn; code is read by the user at each run.
    "save_favorite": (), "add_project_note": ("layer",), "remove_project_note": (), "undo_agent_step": (),
    "save_recipe": (), "remove_recipe": (), "run_recipe": (), "open_model": (), "run_pyqgis": (),
    "turn_off_agent_options": (), "turn_on_agent_options": (), "change_settings": (), "export_settings_profile": (),
    "apply_settings_profile": (),
}

# The highest class that runs without asking, at each level.
_RUNS_ALONE = {ADVISOR: READ, CAREFUL: VIEW, STANDARD: BUFFER, AUTONOMOUS: LOCAL}

# How the project shows, not what it holds: the map, the layer tree, the selection, the map themes. set_exploring is
# of the class project, as set_layer_options: follow and link are options of the layer, the preview of a point cloud is
# its filter, that of a raster its rendering (the panel refuses them on a protected layer itself).
VIEW_TOOLS = frozenset({"zoom_to", "select_features", "set_layers_visibility", "group_layers", "map_theme",
                        "bookmark", "open_layout", "preview_atlas", "flash_features", "set_active_layer",
                        "show_message", "open_model", 'control_qgis'})
BUFFER_TOOLS = frozenset({"update_features", "add_features", "add_field"})
# Code written by the model: outside at every level, and asked at every run (each one is new code).
CODE_TOOLS = frozenset({"run_pyqgis", "run_chart_code"})
# What the user asks of the agent about its own work: its history, its notes and its recipes. And the questions it
# asks them (ask_user): an answer changes nothing and authorizes nothing. They run at every level.
# run_recipe (2026-11-30, audit P13) changes nothing itself: it starts the recipe once the request ended, as the button
# of the panel does, and each step is then asked under the policy of a recipe run (never less than Act, exports,
# removals and deletions asked even in Auto). So it is one of them, not a class of its own: refused in Answer, asked in
# Propose (as every tool that is not a read, by the mode), run in Act and Auto; no rule of the Tools tab, no "never ask
# again" (those of the steps apply to the run).
AGENT_OWN = frozenset({"undo_agent_step", "add_project_note", "remove_project_note", "save_recipe", "remove_recipe",
                       "run_recipe", "ask_user"})
# The settings of FilterMate itself (config.json, a file of this machine, kept beyond the project): always shown to
# the user before and after, at every level, advisor included. Even display settings and tools marked Allow
# require confirmation: the user approves the actual change. The settings of the agent are refused by the tool itself.
# turn_on_agent_options (2026-11-16): ticking a source or a connector widens what the agent reaches:
# the user says yes each time, as for the settings of FilterMate.
SETTINGS_TOOLS = frozenset({"change_settings", "apply_settings_profile", "turn_on_agent_options"})
# Tools whose question holds what the one question for several actions has no room for: the address of a source and
# what reading it implies, the service a layer comes from, the features deleted, the file written, the settings
# before and after (a card, applied by the user). Each is asked alone, in its own words, as code is.
ASKED_ALONE = CODE_TOOLS | SETTINGS_TOOLS | frozenset({
    "add_layer", "add_service_layer", "add_basemap", "add_elevation", "add_population", "add_osm_features",
    "add_database_table", "delete_features", "export_layout", "local_copy", "export_chart", "export_infographic",
    "turn_off_agent_options", FILTER_AND_EXPORT_ZIP})

# The tools of the plugin that bring data from the network into the project, each from one place it names. In Auto
# they run alone, wherever that place is; in Act, only from a source the user enabled (SOURCE_KINDS). Never a connector
# (mcp_...) nor code: they are of the class outside too, and asked in every mode.
NETWORK_TOOLS = frozenset({"add_layer", "add_service_layer", "add_basemap", "add_elevation", "add_population",
                           "add_osm_features", "add_database_table", "local_copy"})
# The tools whose place is a source of the Sources tab, by the argument that names it, and the kinds of source each
# reads (core/agent/open_data.py): the same names the handlers accept (filtermate_api.agent_tools._allowed_platform,
# the databases ticked of the chat). add_layer is not here: its address may be anything, a text read on the web too;
# it is from a source only on the host of one (PermissionPolicy.hosts).
SOURCE_KINDS = {"add_basemap": ("platform", (KIND_XYZ,)), "add_osm_features": ("platform", (KIND_OVERPASS,)),
                "add_elevation": ("platform", (KIND_ELEVATION,)), "add_population": ("platform", (KIND_POPULATION,)),
                "add_service_layer": ("platform", SERVICE_KINDS),
                "add_database_table": ("connection", (KIND_DATABASE,))}


# How many actions one question lists. A yes is for what the question shows: past this number the actions are
# asked one by one (2026-11-13: the 21st action of a turn or of a recipe was approved behind a "(+1)").
MAX_ASKED_TOGETHER = 20


def asked_alone(name: str, spec=None) -> bool:
    """Whether a call the user is asked about gets a question of its own, never one line among several.

    2026-11-13 (review of 5.1.0): the grouped question showed "Layer added: Parks" for a remote source whose
    address and warning only the single question shows. Also every tool that reaches outside (a connector: its
    arguments are what leaves) and a tool this version does not know.
    """
    return name in ASKED_ALONE or spec is None or bool(spec.open_world and not spec.read_only)


PROTECTED_REFUSAL = ("Not done: the user protected {} from the agent in this project. Read them, use them as a source, "
                     "zoom to them, but never change them (filter, style, edit, rename, remove). Tell the user; do not "
                     "try another tool to change them.")
# The layers the user protected cannot be read now (a project closing, favorites unavailable): nothing is changed.
PROTECTION_UNREADABLE = ("Not done: the layers the user protected from the agent could not be read now, so no layer is "
                         "changed. Tell the user; try again once the project is open and ready.")

TURNED_OFF_REFUSAL = ("Not done: the user turned the tool {} off for the agent. Tell them; do not try another tool to "
                      "do the same thing.")

# A connector the user said no to, in this conversation: the next loads are refused without a question.
CONNECTOR_DECLINED = ("Not loaded: the user declined the connector {}; do not ask again in this conversation. Go on "
                      "without it, and tell the user when the request needs it.")

ADVISOR_REFUSAL = ("Not done: the user chose the Answer mode of the FilterMate chat, so nothing that changes the "
                   "project runs. Tell them, step by step, what you would do and with which tools, so they can do it "
                   "themselves or pick Propose, Act or Auto under the line of the chat. Do not try another tool to do "
                   "it.")
# Undoing is a change too: the Answer mode refuses it, and the user has a button for it.
UNDO_REFUSAL = ("Not done: the Answer mode changes nothing, undoing included. Tell the user that Undo under the chat "
                "takes the last request back, or that Act does it when they ask again.")


class Protection(Protocol):
    """The layers the user protected from the agent, in the open project."""

    def name_of(self, reference: str) -> Optional[str]:
        """The name of the layer ``reference`` (an id or a name) when it is protected, else None."""

    def names(self) -> Sequence[str]:
        """The names of every protected layer."""

    def favorite_layers(self, favorite_id: str) -> Sequence[str]:
        """The ids of the layers a favorite would change: they are in the favorite, not in the call."""

    def theme_layers(self, name: str) -> Sequence[str]:
        """The ids of the layers applying the map theme ``name`` would restyle (current style, legend items)."""

    def layers_joining(self, references: Sequence[str]) -> Sequence[str]:
        """The ids of the layers that join one of ``references`` (a vector join)."""

    def same_data(self, references: Sequence[str]) -> Sequence[str]:
        """The ids of the protected layers that read the same data as one of ``references``: a source opened twice."""

    def panel_layers(self, name: str, arguments: Dict[str, Any]) -> Sequence[str]:
        """The ids of the layers the custom panels filter, or stop filtering, once the call ``name`` is done."""


def changed_layers(name: str, arguments: Dict[str, Any]) -> Optional[List[str]]:
    """The layer references a call changes; None when it changes every layer (a clear without layers)."""
    if name == "rename_layer" and arguments.get("group"):
        return []  # a group of the tree, not a layer
    if name == "relations" and arguments.get("action") == "list":
        return []
    references: List[str] = []  # "" too: it resolves to the first layer whose name is empty
    for key in CHANGED_LAYERS.get(name, ()):
        value = arguments.get(key)
        if isinstance(value, str):
            references.append(value)
        elif isinstance(value, list):
            references.extend(item for item in value if isinstance(item, str))
            references.extend(item["layer"] for item in value
                              if isinstance(item, dict) and isinstance(item.get("layer"), str))
    source = arguments.get("source_layer")
    if name == "cross_filter" and isinstance(source, str) and (
            arguments.get("filter_source") or _keeps_points(arguments.get("point_cloud_criteria"))):
        references.append(source)
    layer = arguments.get("layer")
    if name in ("create_widget", "set_widget") and isinstance(layer, str) and _chooses(arguments):
        references.append(layer)
    if not references and name in ALL_WHEN_NONE:
        return None
    return references


def changes_layers(name: str, arguments: Any) -> bool:
    """Whether a call may change a layer: one it names, every layer (a clear without layers), those of a favorite or
    of a map theme applied (its current styles and legend items), those a custom panel filters."""
    arguments = arguments if isinstance(arguments, dict) else {}
    if name == "map_theme":
        return arguments.get("action") == "apply"
    if name in PANEL_PASSES and (name not in ("create_module", "set_module") or arguments.get("auto") is True):
        return True
    return name == "apply_favorite" or changed_layers(name, arguments) != []


def _keeps_points(criteria: Any) -> bool:
    """Point cloud criteria that keep something in particular: a cross filter makes them the subset of its source."""
    if isinstance(criteria, dict):
        return any(value not in (None, [], {}) and (not isinstance(value, str) or value.strip())
                   for value in criteria.values())
    if isinstance(criteria, str):
        return bool(criteria.strip())
    return bool(criteria)


def _chooses(arguments: Dict[str, Any]) -> bool:
    """A widget made with its choice (``options.expression``) filters its own layer by it: a list to choose from, and a
    spatial filter unless it leaves its source as it is (``filter_source`` false), as a cross filter does."""
    return chooses(arguments) and (arguments.get("kind") != "spatial"
                                   or arguments["options"].get("filter_source") is not False)


def clean_rules(rules: Any) -> Dict[str, str]:
    """The exceptions of the Tools tab as ``{tool: rule}``, what cannot be read left out; never allow code."""
    if not isinstance(rules, dict):
        return {}
    cleaned = {str(name): rule for name, rule in rules.items() if rule in RULES and name not in AGENT_OWN}
    for name in CODE_TOOLS:
        if cleaned.get(name) == RULE_ALLOW:
            del cleaned[name]  # code is read and confirmed at every run, whatever the user ticks
    return cleaned


def grant_key(name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
    """What a "yes for this conversation" covers: the tool, and for two tools what the call reaches.

    ``add_layer`` is allowed for the host its address names (or for local files): a yes to one address is not a yes
    to any other, which a text read on the web could ask for with data in it. ``delete_features`` is allowed for the
    layer it empties. Every other tool is allowed as a whole.
    """
    arguments = arguments if isinstance(arguments, dict) else {}
    if name == "add_layer":
        source = str(arguments.get("source") or "").strip()
        try:
            host = (urlsplit(source).hostname or "") if source.lower().startswith("https://") else "local"
        except ValueError:
            host = ""
        return f"{name}@{host.lower()}"
    if name == "delete_features":
        return f"{name}@{str(arguments.get('layer') or '')}"
    return name


# The answers a card offers beyond Yes and No (2026-11-30), from the narrowest to the widest reach:
# - ``rest``: Yes to this question and to the other questions of the request under way (not the next one);
# - ``conversation``: Yes for this conversation, for this tool (or this host, this layer: ``grant_key``);
# - ``always``: Yes in every conversation, written in the settings (``standing``), chat only: recipes never read it.
ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS = "rest", "conversation", "always"
# The tools whose yes is for what the call reaches, not for the tool as a whole: an address read in a dataset must not
# ride a yes given to another one, nor the deletion in a layer a yes given to another layer.
KEY_BOUND_TOOLS = frozenset({"add_layer", "delete_features"})


# Tools that "the rest" and "never ask again" never cover, beyond code, the settings and the connectors: the profile of the
# settings of FilterMate is one of them (it replaces a file of the profile of QGIS, and is of the settings).
NEVER_STANDING_TOOLS = frozenset({"export_settings_profile"})


def standing_key(name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
    """What "never ask again" writes in the settings for a call, "" when it cannot be asked for.

    A tool as a whole (its name), or, for ``add_layer``, the files of this computer (``add_layer@local``). Never an
    address: a host the user allowed would also be where a redirection of its server leads (the tool follows them to any
    public https address), and an address read in a dataset must not ride a durable yes: tick the source of data in the
    Sources tab instead. Never ``delete_features`` (features lost for good once the edits are saved, and a name of layer
    is no identity), code, the settings of FilterMate (the profile of them too), the tools of the connectors."""
    if name in CODE_TOOLS or name in SETTINGS_TOOLS or name in AGENT_OWN or name in NEVER_STANDING_TOOLS \
            or name == "delete_features":
        return ""
    if name.startswith(CONNECTOR_TOOL_PREFIX) or name.startswith(CONNECTOR_PREFIX):
        return ""
    if name == "add_layer":
        source = str((arguments if isinstance(arguments, dict) else {}).get("source") or "").strip()
        return "" if source.lower().startswith("https://") else "add_layer@local"
    return name


def clean_standing(value: Any) -> List[str]:
    """The entries of "never ask again" as the settings keep them (``standing_key`` of each), what cannot be one left
    out, in order."""
    if not isinstance(value, (list, tuple)):
        return []
    kept: List[str] = []
    for item in value:
        if not isinstance(item, str) or item in kept:
            continue
        valid = item == "add_layer@local" or ("@" not in item and item != "add_layer" and standing_key(item) == item)
        if valid:
            kept.append(item)
    return kept


def https_host(address: Any) -> Optional[tuple]:
    """``(host, port)`` of an https address, port None for 443; None for anything else (a local file, http, junk)."""
    if not isinstance(address, str) or not address.strip().lower().startswith("https://"):
        return None
    try:
        parts = urlsplit(address.strip())
        port = parts.port
    except ValueError:
        return None
    if not parts.hostname:
        return None
    return parts.hostname.lower(), None if port in (None, 443) else port


def _https_host(arguments: Any) -> Optional[tuple]:
    return https_host((arguments or {}).get("source")) if isinstance(arguments, dict) else None


def level_or_default(value: Optional[str]) -> str:
    return value if value in LEVELS else DEFAULT_LEVEL


def risk_of(spec) -> int:
    """The risk class of a tool (a ``ToolSpec``), from its name first, then from what its flags say it does."""
    if spec.name in CODE_TOOLS:
        return OUTSIDE
    if spec.name in SETTINGS_TOOLS:
        return LOCAL
    if spec.read_only:
        return READ
    if spec.open_world:
        return OUTSIDE
    if spec.destructive:
        return LOCAL
    if spec.name in VIEW_TOOLS:
        return VIEW
    if spec.name in BUFFER_TOOLS:
        return BUFFER
    return PROJECT


def respond_tool(spec) -> bool:
    """Tools with an allowed use in Respond, including scoped memory proposals."""
    return spec.read_only or spec.name in ("ask_user", "add_project_note", "remove_project_note")


class PermissionPolicy:
    """The level of the chat and what the user allowed for the conversation under way.

    ``sources``: the sources the user enabled, as the chat offers them to its tools, ``{name in lower case: kind}``
    (a platform by the name a model gives, a database of QGIS by its id); ``{}`` when the chat has none. None for
    every other host (a recipe): none of their calls is then the data of an enabled source.
    ``hosts``: ``(host, port)`` of the sources of data ticked (port None for 443), where add_layer may read alone.
    """

    def __init__(self, level: str = DEFAULT_LEVEL, granted: Iterable[str] = (),
                 protector: Optional[Protection] = None, rules: Optional[Dict[str, str]] = None) -> None:
        self.level = level_or_default(level)
        self._granted: Set[str] = set(granted)
        self._declined: Set[str] = set()
        self.protector = protector
        self.rules = clean_rules(rules or {})
        self.posture = ""
        self.sources: Optional[Dict[str, str]] = None
        self.hosts: frozenset = frozenset()
        # The sites of every source ticked, and what reads those of the layers of the project: known in Auto (the chat
        # only). ``_agreed``: those the user said yes to in this conversation.
        self.known_sites: frozenset = frozenset()
        self.layer_sites: Optional[Callable[[], Iterable[str]]] = None
        self._agreed: Set[str] = set()
        self._redirects: Dict[str, str] = {}  # the address of an add_layer -> the site not known it led to
        # What the user allowed beyond a yes (2026-11-30): for the request under way, and for good (the chat only).
        self._rest = False
        self._rest_keys: Set[str] = set()
        # What the user said no to in the request under way: "the rest" never turns one of them into a yes.
        self._refused_keys: Set[str] = set()
        self.standing: frozenset = frozenset()
        # Whether running an algorithm id runs a script the agent wrote (or a model with such a step): set by the
        # hosts that run Processing (adapters/public_api/processing_install.is_agent_script), None elsewhere.
        self.agent_script: Optional[Callable[[str], bool]] = None
        # Whether an export of layers with these arguments would write over a file the agent did not write in this
        # conversation: set by the chat (its files are those of the user), None elsewhere.
        self.replaces_file: Optional[Callable[[Dict[str, Any]], bool]] = None

    def set_posture(self, posture: str) -> None:
        from .postures import posture_or_default
        posture = posture_or_default(posture)
        if posture != self.posture:
            self._granted.clear()
            self.end_rest()
        self.posture = posture

    def _tool_rule(self, name: str) -> Optional[str]:
        if name in ("propose_service_area", "propose_processing_chain", PROPOSE_PROCESSING_MAP) and name not in self.rules:
            return self.rules.get("propose_processing")
        if name in (SEARCH_DATASETS, CHECK_DATASET_FILE) and name not in self.rules:
            return self.rules.get("search_open_data")
        return self.rules.get(name)

    def turned_off(self, name: str) -> bool:
        if name == FILTER_AND_EXPORT_ZIP and RULE_NEVER in (self._tool_rule("apply_filter"), self._tool_rule("export_layers")):
            return True
        return self._tool_rule(name) == RULE_NEVER

    def offers_tool(self, spec) -> bool:
        """Whether to advertise a tool in the current mode. Calls still use verdict with their arguments."""
        return not self.turned_off(spec.name) and (self.posture != "respond" or respond_tool(spec))

    def refusal_text(self, name: str, arguments: Dict[str, Any]) -> str:
        """What the model is told of a call that is not run: a connector declined, a protected layer, a tool turned
        off, the level."""
        if name in self._declined:
            return CONNECTOR_DECLINED.format(repr(name))
        return (self.protection_refusal(name, arguments)
                or (TURNED_OFF_REFUSAL.format(repr(name)) if self.turned_off(name) else "")
                or (UNDO_REFUSAL if name == "undo_agent_step" else ADVISOR_REFUSAL))

    def protection_refusal(self, name: str, arguments: Dict[str, Any]) -> str:
        """What the model is told when the call would change a protected layer; "" when it would not.

        A call that changes layers is refused when the protected layers cannot be read: never let through unchecked.
        """
        if self.protector is None or not changes_layers(name, arguments):
            return ""  # no protection, or nothing changed: nothing to read
        arguments = arguments if isinstance(arguments, dict) else {}
        try:
            references = self._references(name, arguments)
            if references is None:
                protected = list(self.protector.names())
            else:
                protected = [found for found in (self.protector.name_of(reference) for reference in references)
                             if found is not None]  # a protected layer may have an empty name
        except Exception:  # a project closing, favorites that cannot be read: refused rather than unchecked
            return PROTECTION_UNREADABLE
        if not protected:
            return ""
        return PROTECTED_REFUSAL.format(", ".join(repr(item) for item in dict.fromkeys(protected)))

    def _references(self, name: str, arguments: Dict[str, Any]) -> Optional[List[str]]:
        """The layers the call changes, read in the project where the call does not name them: those of a favorite,
        of a map theme, those that join a layer removed, those that read the data edited, those the custom panels
        filter. None: every layer."""
        if name in ("apply_favorite", "map_theme"):
            method, key = ("favorite_layers", "favorite_id") if name == "apply_favorite" else ("theme_layers", "name")
            resolve = getattr(self.protector, method, None)
            return list(resolve(str(arguments.get(key, "")))) if resolve is not None else []
        references = changed_layers(name, arguments)
        joining = getattr(self.protector, "layers_joining", None)
        if references and name in JOINED_CHANGES and joining is not None:
            references = references + list(joining(references))
        twins = getattr(self.protector, "same_data", None)
        if references and name in DATA_WRITES and twins is not None:
            references = references + list(twins(references))
        panels = getattr(self.protector, "panel_layers", None)
        if name in PANEL_PASSES and panels is not None:
            references = references + list(panels(name, arguments))
        return references

    def verdict(self, spec, arguments: Optional[Dict[str, Any]] = None) -> str:
        """``RUN``, ``ASK`` or ``REFUSE`` for a call of the tool ``spec`` with ``arguments``."""
        if spec.name.startswith(CONNECTOR_PREFIX):
            return self._connector_verdict(spec.name)
        if self.turned_off(spec.name):
            return TURNED_OFF
        if self.runs_agent_script(spec.name, arguments):
            # Decided by Simon on 2026-12-01: a script the agent wrote runs with the user's rights, so each run is
            # asked, in Act and Auto too, whatever the Tools tab or a yes given before says; refused at the advisor
            # level, where nothing that changes the project runs.
            return REFUSE if self.level == ADVISOR else ASK
        proposal = (spec.name == "add_project_note" and (arguments or {}).get("scope") in ("user", "source")
                    or spec.name == "remove_project_note" and bool((arguments or {}).get("memory")))
        if proposal:
            return RUN
        if not spec.read_only and spec.name != "ask_user":
            if self.posture == "respond":
                return REFUSE
            if self.posture == "propose":
                return ASK
        if spec.name in AGENT_OWN:
            # Decided with the user on 2026-11-24 (audit, lot 4): undoing a step, the recipes and the notes of
            # the project change something (history, files, project), so in Ask and Plan (the advisor level)
            # they are asked, not run. Only ask_user truly changes nothing and runs at every level.
            if spec.name != "ask_user" and self.level == ADVISOR:
                return ASK
            return RUN
        rule = self._tool_rule(spec.name)
        if rule == RULE_NEVER:
            return TURNED_OFF
        if spec.name in SETTINGS_TOOLS:
            # Each proposed value is approved explicitly, even in Auto or with an Allow rule.
            return ASK
        risk = risk_of(spec)
        if self._advisor_connector_tool(spec.name):
            # Decided by the user on 2026-11-14: at the advisor level a connector can be used, since its tools
            # change nothing in QGIS; but what the agent sends leaves QGIS, so each call is asked, whatever the
            # rule of the Tools tab or what was allowed for the conversation.
            return ASK
        if self.replaces_file_of_user(spec.name, arguments):
            # 2026-12-28: nothing gives back a file replaced, so each one is asked, with the card that names it,
            # whatever the Tools tab or a yes given before for the exports says.
            return REFUSE if self.level == ADVISOR else ASK
        if rule == RULE_ASK:  # at every call, what was allowed for the conversation included
            return REFUSE if self.level == ADVISOR and risk > READ else ASK
        if rule == RULE_ALLOW and spec.name not in CODE_TOOLS and not (self.level == ADVISOR and risk > READ):
            return RUN
        if self.unknown_site(spec.name, arguments):  # a yes given for another site of this call does not cover it
            return ASK
        if risk <= _RUNS_ALONE[self.level] and spec.name not in CODE_TOOLS:
            return RUN
        if self.level == ADVISOR:
            return REFUSE
        if self._network_alone(spec, risk, arguments):
            return RUN
        if grant_key(spec.name, arguments) in self._granted and self.grantable(spec):
            return RUN
        if self._rest_covers(spec, arguments) or self._standing_covers(spec, arguments):
            return RUN
        return ASK

    def runs_agent_script(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> bool:
        """Whether the call runs a Processing script the agent wrote, or a model with such a step (``agent_script``).
        What cannot be told (the check fails) counts as one: asked, never run alone."""
        if name != "run_algorithm" or self.agent_script is None:
            return False
        algorithm_id = (arguments if isinstance(arguments, dict) else {}).get("algorithm_id")
        try:
            return bool(self.agent_script(str(algorithm_id or "")))
        except Exception:  # a registry going away, an algorithm that cannot be read: the safer side
            return True

    def replaces_file_of_user(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> bool:
        """An export of layers over a file the agent did not write in this conversation (``replaces_file``): asked each
        time (27/12/2026: Auto replaced a file of the user and nothing said so). What cannot be told counts as one."""
        if name != "export_layers" or self.replaces_file is None:
            return False
        try:
            return bool(self.replaces_file(arguments if isinstance(arguments, dict) else {}))
        except Exception:  # a layer going away, a folder that cannot be read: the safer side
            return True

    def _network_alone(self, spec, risk: int, arguments: Optional[Dict[str, Any]]) -> bool:
        """A tool of the plugin that brings data in, without a question: anywhere in Auto (the chat only), from a
        source the user enabled in Act and Auto. Neither code nor a connector is ever one of them."""
        if risk != OUTSIDE or spec.name not in NETWORK_TOOLS:
            return False
        if self.posture == "auto" and self.level == AUTONOMOUS:
            return True
        return self.level in (STANDARD, AUTONOMOUS) and self.from_enabled_source(spec, arguments)

    def from_enabled_source(self, spec, arguments: Optional[Dict[str, Any]]) -> bool:
        """Whether the call reads a source the user enabled, as ``sources`` holds them, of the kind the tool reads; or,
        for add_layer, an https address on the very host of a source ticked (another host, a redirect asked by the
        model elsewhere: an unknown address). In doubt (a name not listed, another kind), it does not."""
        if self.sources is None:  # not the chat: a recipe
            return False
        if spec.name == "add_layer":
            return bool(self.hosts) and _https_host(arguments) in self.hosts
        argument, kinds = SOURCE_KINDS.get(spec.name, ("", ()))
        if not argument:
            return False
        arguments = arguments if isinstance(arguments, dict) else {}
        named = arguments.get(argument)
        if named is None:  # the default of the schema, as the call runs (tool_executor._with_defaults)
            named = (spec.input_schema.get("properties", {}).get(argument, {}).get("default")
                     if isinstance(getattr(spec, "input_schema", None), dict) else None)
        return isinstance(named, str) and self.sources.get(named.lower()) in kinds

    def knows_site(self, site: str) -> bool:
        """Whether an address may go to ``site`` without a question in Auto. What cannot be read makes no site known."""
        if (site in self.known_sites or site in self._agreed or f"add_layer@{site}" in self._granted
                or any(host == site for host, _port in self.hosts)):
            return True
        if self.layer_sites is None:
            return False
        try:
            return site in set(self.layer_sites())
        except Exception:  # a project closing: asked
            return False

    def _new_site(self, source: Any) -> str:
        """The site not known that ``source`` goes to: its own, else the one it was seen to lead to."""
        site = site_of(source)
        if not site:
            return ""
        if not self.knows_site(site):
            return site
        led = self._redirects.get(source, "")
        return led if led and not self.knows_site(led) else ""

    def unknown_site(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> str:
        """The site a call of Auto would send an address to for the first time, which its question names; "" for any
        other call, and when a rule of the Tools tab decides."""
        if name != "add_layer" or self.posture != "auto" or self.level != AUTONOMOUS \
                or self._tool_rule(name) in (RULE_ALLOW, RULE_NEVER):
            return ""
        return self._new_site((arguments if isinstance(arguments, dict) else {}).get("source"))

    def accept(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> None:
        """The user said yes to this call: the site it sends to is not asked about again in this conversation."""
        if name == "add_layer":
            source = (arguments if isinstance(arguments, dict) else {}).get("source")
            site = self._new_site(source)
            if site and (site == site_of(source) or self.posture == "auto"):  # a site it led to is named in Auto only
                self._agreed.add(site)

    def held_to_known_sites(self, handler: Callable[[Dict[str, Any]], Any]) -> Callable[[Dict[str, Any]], Any]:
        """``handler`` of add_layer, which in Auto follows no redirection to a site the conversation does not know: the
        server of a known one could send the address, and what it carries, anywhere. The site it leads to is kept: the
        same call made again asks about it. A rule "Always allow" is the user's own word for any address."""
        def run(arguments: Dict[str, Any]) -> Any:
            source = arguments.get("source")
            if self.posture != "auto" or self._tool_rule("add_layer") == RULE_ALLOW:
                return handler(arguments)
            first = site_of(source)

            def allowed(address: str) -> bool:
                site = host_of(address)
                if site == first or self.knows_site(site):
                    return True
                self._redirects[source] = site
                return False
            with redirects_held(source, allowed):
                return handler(arguments)
        return run

    def _connector_verdict(self, name: str) -> str:
        """Loading a connector (``connector-<id>``, see tool_executor.connector_gate): data of QGIS may leave with
        its tools, so it is asked at every level, advisor included (where each call of its tools is asked too), once
        per conversation. The rules of the Tools tab for load_skill do not reach it: "never" for a connector is
        unticking it in the Sources tab."""
        if name in self._declined:
            return REFUSE
        return RUN if name in self._granted else ASK

    def _advisor_connector_tool(self, name: str) -> bool:
        """A tool of an external connector (``mcp_...``) at the advisor level: asked at each call."""
        return self.level == ADVISOR and name.startswith(CONNECTOR_TOOL_PREFIX)

    def grantable(self, spec, arguments: Optional[Dict[str, Any]] = None) -> bool:
        """Can the user allow this tool for the rest of the conversation? Never code, nor a tool always asked (a
        tool of a connector at the advisor level among them, a script the agent wrote when ``arguments`` run one, a
        file of the user when they replace one)."""
        return (spec.name not in CODE_TOOLS and spec.name not in SETTINGS_TOOLS
                and self.posture != "propose"
                and self._tool_rule(spec.name) != RULE_ASK and not self._advisor_connector_tool(spec.name)
                and not self.runs_agent_script(spec.name, arguments)
                and (arguments is None or not self.replaces_file_of_user(spec.name, arguments)))

    def _chat_tool(self, spec) -> bool:
        """A tool that "the rest" and "never ask again" may cover: grantable, and no tool of a connector (what it is
        sent leaves QGIS, each action stays asked)."""
        return (self.grantable(spec) and not spec.name.startswith((CONNECTOR_TOOL_PREFIX, CONNECTOR_PREFIX))
                and spec.name not in NEVER_STANDING_TOOLS)

    def _rest_covers(self, spec, arguments: Optional[Dict[str, Any]]) -> bool:
        if not self._rest or not self._chat_tool(spec):
            return False
        if grant_key(spec.name, arguments) in self._refused_keys:  # a No of this request: asked again, not covered
            return False
        if spec.name in KEY_BOUND_TOOLS:  # only what the user saw on a card: that address, that layer
            return grant_key(spec.name, arguments) in self._rest_keys
        return True

    def _standing_covers(self, spec, arguments: Optional[Dict[str, Any]]) -> bool:
        key = standing_key(spec.name, arguments)
        return bool(key) and key in self.standing and self._chat_tool(spec)

    def answers_offered(self, spec, arguments: Optional[Dict[str, Any]] = None) -> Tuple[str, ...]:
        """The answers a card of this call offers beyond Yes and No, narrowest first: ``rest``, ``conversation``,
        ``always``. None for what is always asked (code, the settings of FilterMate, a tool turned to "Always ask", a
        script the agent wrote, a file of the user replaced) and in Propose (it exists to show everything); only
        ``conversation`` for the tool of a connector and the profile of the settings. (At the advisor level nothing
        that changes the project is asked: it is refused.)"""
        if not self.grantable(spec, arguments) or self.unknown_site(spec.name, arguments):  # yes is for its site
            return ()
        if spec.name.startswith(CONNECTOR_PREFIX):  # loading a connector: yes or no, the engine keeps the yes once loaded
            return ()
        if spec.name.startswith(CONNECTOR_TOOL_PREFIX) or spec.name in NEVER_STANDING_TOOLS:
            return (ANSWER_CONVERSATION,)
        offered = [ANSWER_REST, ANSWER_CONVERSATION]
        if standing_key(spec.name, arguments):
            offered.append(ANSWER_ALWAYS)
        return tuple(offered)

    def allow_rest(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> None:
        """Yes to the other questions of the request under way: until the next request (not a "Continue" of this one),
        another conversation, another mode. For the tools that are allowed by what they reach (an address, a layer),
        only what was on this card."""
        self._rest = True
        self._refused_keys.discard(grant_key(name, arguments))  # a yes on its own card takes an earlier No back
        if name in KEY_BOUND_TOOLS:
            self._rest_keys.add(grant_key(name, arguments))

    def refuse(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> None:
        """The user said no to this call. "The rest of this request", allowed on another card before or after, does not
        cover it (as far as ``grant_key`` says: the tool, or what the call reaches): the model that comes back to it
        is asked again. Forgotten with the request, as the rest is."""
        self._refused_keys.add(grant_key(name, arguments))

    def end_rest(self) -> None:
        self._rest = False
        self._rest_keys.clear()
        self._refused_keys.clear()

    def begin_request(self, continues: bool = False) -> None:
        """A request starts. "The rest" ends with its request: the next one asks again, unless it only goes on with the
        one under way (Continue, Send it again)."""
        if not continues:
            self.end_rest()

    @property
    def rest(self) -> bool:
        return self._rest

    def grant(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> None:
        """Allow ``name`` for the conversation, as far as ``grant_key`` says for a call with ``arguments``."""
        self._granted.add(grant_key(name, arguments))

    @property
    def granted(self) -> frozenset:
        return frozenset(self._granted)

    def decline(self, name: str) -> None:
        """The user said no to loading the connector ``name``: refused without a question until the conversation
        ends."""
        self._declined.add(name)

    @property
    def declined(self) -> frozenset:
        return frozenset(self._declined)

    def forget(self) -> None:
        """A new conversation, another project: what was allowed, or declined, is asked again."""
        self._granted.clear()
        self._declined.clear()
        self._agreed.clear()
        self._redirects.clear()
        self.end_rest()

    def set_level(self, level: str) -> None:
        """Another level in the same conversation: what was allowed is asked again, except the sites the user said
        yes to, known to Auto for the conversation. A connector declined stays declined: the model was told not to ask
        again in this conversation."""
        level = level_or_default(level)
        if level != self.level:
            self.level = level
            self._granted.clear()
            self.end_rest()
