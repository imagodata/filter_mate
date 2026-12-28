# -*- coding: utf-8 -*-
"""The tools of FilterMate, as data: what the chat offers a model.

``tool_catalog.json`` holds the tools that act on the project through ``filtermate_api/agent_tools.py``; it is edited by
hand, and checked by tests/api/test_agent_tools.py. The tools of the chat alone and of the settings are declared here.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

if __package__ == "agent":  # standalone evaluation scripts put core/ on sys.path, without QGIS
    from modules import icons as module_icons
    from modules import kinds as widget_kinds
    from modules import model as module_model
    from modules.widget_types import CHART_FORMATS, MAX_WIDGET_EXPRESSION, PANEL_AGGREGATES, SUMMARY_SCOPES
    from modules.cross import PREDICATES
else:
    from ..modules import icons as module_icons
    from ..modules import kinds as widget_kinds
    from ..modules import model as module_model
    from ..modules.widget_types import CHART_FORMATS, MAX_WIDGET_EXPRESSION, PANEL_AGGREGATES, SUMMARY_SCOPES
    from ..modules.cross import PREDICATES
from .code_checks import KINDS as CODE_KINDS, MAX_CODE, NAME_PATTERN as CODE_NAME_PATTERN
from .processing_policy import MAX_PROPOSAL_STEPS, SERVICE_AREA_REQUEST_SCHEMA
from .served import CLASS_DETECTION
from .skills import (MAX_BODY, MAX_DESCRIPTION, MAX_TITLE as MAX_SKILL_TITLE, Approved, names as skill_names,
                     skill_list)

CATALOG_PATH = Path(__file__).with_name("tool_catalog.json")
FILTER_AND_EXPORT_ZIP = "filter_and_export_zip"
SEARCH_DATASETS = "search_datasets"
CHECK_DATASET_FILE = "check_dataset_file"
PROPOSE_PROCESSING_MAP = "propose_processing_map"

# Two names of one argument: apply_filter and preview_filter say layer_name where the other tools say layer, and a
# model that wrote layer lost a turn ("$.layer_name: required"). The documented name stays the only one a schema
# says; the calls of a turn are handed with it (AgentSession.accept_turn), so that what reads their arguments (the
# protected layers, the cards, the recipes) reads one name.
ARGUMENT_ALIASES = {"apply_filter": {"layer": "layer_name"}, "preview_filter": {"layer": "layer_name"},
                    # set_module and remove_module say module_id: a model that had just called one wrote it here too
                    "create_widget": {"module_id": "module"},
                    # ... and the other way round: after create_widget(module=...), six remove_module(module=...) of
                    # one turn were answered "$.module_id: required" and made again (26/12/2026)
                    **{name: {"module": "module_id"}
                       for name in ("set_module", "remove_module", "split_module", "describe_module")}}
# A value an argument had under another name, still taken and no longer said: a spatial filter of a panel was made as
# "cross" (the spatial list of 5.1.5) until 21/12/2026, and a model that read it in a thread of before says it again.
# Handed under the name of today with the aliases (``documented_arguments``), before anything judges the call: what is
# judged is what runs. No recipe replays create_widget nor set_widget (recipes.NOT_KEPT), so the executor reads no
# former value.
FORMER_VALUES = {"create_widget": {"kind": {"cross": "spatial"}}, "set_widget": {"kind": {"cross": "spatial"}}}

# The tags of add_osm_features written as a text, mostly before its schema was read ("highway",
# "building=school OR amenity=school"): each cost a turn ("$.tags: expected array"). Read as the list of the schema
# (``documented_arguments``) when nothing has to be guessed; any other text stays, and is refused as it was.
_OSM_BETWEEN = re.compile(r"\s+(?:OR|or)\s+|[|,;]")
_OSM_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_:.-]{0,59}")  # the pattern and the length the schema says for a key
_OSM_VALUE = re.compile(r"[\w:./+-]{1,80}")  # one word: no space, no quote, no bracket, no operator
_OSM_QUOTED = re.compile(r"""(["'])([^"']*)\1""")


def osm_tags_written(text: str) -> Optional[List[Dict[str, str]]]:
    """The tags of ``text`` (``key`` or ``key=value``, several between « OR », |, comma or semicolon), ten at most as the
    schema says; None when it does not read so without a guess. A key alone after a ``key=value`` is one:
    « highway=primary|secondary » may mean two values of ``highway``."""
    tags: List[Dict[str, str]] = []
    valued = False
    for part in _OSM_BETWEEN.split(text.strip()):
        sides = [side.strip() for side in part.split("=")]
        sides = [quoted.group(2) if quoted else side
                 for side, quoted in ((side, _OSM_QUOTED.fullmatch(side)) for side in sides)]
        if len(sides) > 2 or not _OSM_KEY.fullmatch(sides[0]) or sides[0].lower() in ("and", "or", "not"):
            return None
        if len(sides) == 2:
            if not _OSM_VALUE.fullmatch(sides[1]):
                return None
            valued = True
        elif valued:
            return None
        tags.append({"key": sides[0], **({"value": sides[1]} if len(sides) == 2 else {})})
    return tags if len(tags) <= 10 else None


@dataclass(frozen=True)
class ToolSpec:
    """One tool: its JSON description and what it may do."""

    name: str
    description: str
    input_schema: Dict[str, Any] = field(default_factory=dict)
    title: str = ""
    read_only: bool = False
    destructive: bool = False
    idempotent: bool = False
    # Reaches outside QGIS (the network): a read is logged, a change is confirmed by the user.
    open_world: bool = False
    # Walks the history of the agent itself: no undo point is taken for it, or it would undo itself.
    manages_history: bool = False
    # Belongs to the conversation of the chat (its notes): a recipe does not play it again.
    chat_only: bool = False
    # One line for the index of the tools a conversation may add (core/agent/tool_index.py).
    summary: str = ""

    @property
    def requires_confirmation(self) -> bool:
        """Writes outside the project (files), or changes that bring the outside in: the user says yes first."""
        return self.destructive or (self.open_world and not self.read_only)


def tool_from_entry(entry: Dict[str, Any]) -> ToolSpec:
    return ToolSpec(
        name=entry["name"], description=entry["description"], input_schema=entry["input_schema"],
        title=entry.get("title", ""), read_only=bool(entry.get("read_only")),
        destructive=bool(entry.get("destructive")), idempotent=bool(entry.get("idempotent")),
        open_world=bool(entry.get("open_world")))


def load_catalog(path: Optional[Path] = None) -> Tuple[ToolSpec, ...]:
    """Every tool, in a fixed order (a prompt cache needs identical bytes from one request to the next)."""
    with open(path or CATALOG_PATH, encoding="utf-8") as stream:
        return tuple(tool_from_entry(entry) for entry in json.load(stream)["tools"])


def _for_chat(tool: ToolSpec, *, chat_descriptions: bool) -> ToolSpec:
    """The schema a chat client uses for a shared tool."""
    if tool.name == "search_open_data" and chat_descriptions:
        return replace(tool, title="Check a service on an area", description=(
            "Read or render a known WFS, WMS or WMTS layer for the requested area. "
            "When the current request names one namespace:layer WFS ID, set query to @request_layer to use it exactly. "
            "Otherwise give the exact service layer ID. Always give area. Returns availability without adding a layer. "
            "For a portal file use check_dataset_file. For catalogue keywords use search_datasets."))
    if tool.name != "export_layers":
        return tool
    properties = dict(tool.input_schema.get("properties", {}))
    properties["expected_subset"] = {"type": "string", "minLength": 1, "maxLength": 500000,
                                     "description": "Optional exact current filter for one vector layer."}
    if chat_descriptions:
        raster = properties["raster_format"]
        properties["raster_format"] = {
            **raster, "enum": [*raster["enum"], "none"],
            "description": "Omit for a vector-only delivery. The value 'none' is valid only for vector layers.",
        }
    return replace(tool, input_schema={**tool.input_schema, "properties": properties})


def _given(value: Any) -> bool:
    """A null or an empty text is an argument left out, as a model writes one it does not use."""
    return value is not None and value != ""


def alias_conflicts(name: str, arguments: Any) -> List[str]:
    """What is wrong when a call of ``name`` gives one argument under its two names with two values; else nothing."""
    if not isinstance(arguments, dict):
        return []
    return [f"$.{alias}: the same argument as {documented}, with another value: give {documented} only"
            for alias, documented in ARGUMENT_ALIASES.get(name, {}).items()
            if _given(arguments.get(alias)) and _given(arguments.get(documented))
            and arguments[alias] != arguments[documented]]


def current_values(name: str, arguments: Any) -> Any:
    """``arguments`` of a call of ``name`` with each value under the name it has today (``FORMER_VALUES``), in the
    order given; ``arguments`` itself when none had another."""
    former = FORMER_VALUES.get(name)
    if not former or not isinstance(arguments, dict):
        return arguments
    renamed = {key: names[arguments[key]] for key, names in former.items()
               if isinstance(arguments.get(key), str) and arguments[key] in names}
    return {**arguments, **renamed} if renamed else arguments


def documented_arguments(name: str, arguments: Any) -> Any:
    """``arguments`` of a call of ``name`` under the names its schema documents (``ARGUMENT_ALIASES``), in the order
    given, their values under the names of today (``current_values``), the tags of add_osm_features written as a text
    as their list (``osm_tags_written``).

    Unchanged when no alias is given, and when the two names disagree: that call is answered its mistake
    (``alias_conflicts``, checked by the executor), never run on one of the two layers.
    """
    arguments = current_values(name, arguments)
    if name == "add_osm_features" and isinstance(arguments, dict) and isinstance(arguments.get("tags"), str):
        tags = osm_tags_written(arguments["tags"])
        if tags:
            arguments = {**arguments, "tags": tags}
    aliases = ARGUMENT_ALIASES.get(name)
    if not aliases or not isinstance(arguments, dict) or not any(alias in arguments for alias in aliases):
        return arguments
    if alias_conflicts(name, arguments):
        return arguments
    renamed: Dict[str, Any] = {}
    for key, value in arguments.items():
        documented = aliases.get(key)
        if documented is None:  # no alias: kept, unless its other name already gave the value it leaves out
            if key not in renamed or _given(value):
                renamed[key] = value
        elif _given(value) and not _given(renamed.get(documented)):
            renamed[documented] = value
    return renamed


UNDO_AGENT_STEP = "undo_agent_step"
ADD_NOTE = "add_project_note"
REMOVE_NOTE = "remove_project_note"
VIEW_MAP = "view_map"
OPEN_LAYOUT = "open_layout"
OPEN_MODEL = "open_model"
DETECT_OBJECTS = "detect_objects"
# Never offered by the agent nor listed in its settings: the integration of the model designer is unstable (5.1.3), and the
# search by class waits for its model in the published plugin (served.CLASS_DETECTION).
DISABLED_TOOLS = frozenset({OPEN_MODEL} if CLASS_DETECTION else {OPEN_MODEL, DETECT_OBJECTS})
FLASH_FEATURES = "flash_features"
SET_ACTIVE_LAYER = "set_active_layer"
SHOW_MESSAGE = "show_message"
QGIS_CAPABILITIES = 'qgis_capabilities'
CONTROL_QGIS = 'control_qgis'
PREVIEW_ATLAS = "preview_atlas"
RUN_PYTHON = "run_pyqgis"
SHOW_CODE = "show_code"
CREATE_WIDGET = "create_widget"
REMOVE_WIDGET = "remove_widget"
SET_WIDGET = "set_widget"
CREATE_MODULE, SET_MODULE, REMOVE_MODULE = "create_module", "set_module", "remove_module"
PROPOSE_PANELS = "propose_panels"
SHOW_PLAN = "show_plan"  # the plan of the panels to build, on a card with Build (core/agent/plan_card.py)
PROPOSE_SKILL = "propose_skill"  # the form of « Your skills », filled from the conversation; the user saves it
SPLIT_MODULE = "split_module"
DESCRIBE_MODULE = "describe_module"
SHOW_CHART = "show_chart"
EXPORT_CHART = "export_chart"
CHART_TO_LAYOUT = "add_chart_to_layout"
RUN_CHART_CODE = "run_chart_code"
CHART_TOOLS = (SHOW_CHART, EXPORT_CHART, CHART_TO_LAYOUT, RUN_CHART_CODE)
SHOW_INFOGRAPHIC = "show_infographic"
EXPORT_INFOGRAPHIC = "export_infographic"
INFOGRAPHIC_TOOLS = (SHOW_INFOGRAPHIC, EXPORT_INFOGRAPHIC)
SAVE_RECIPE = "save_recipe"
REMOVE_RECIPE = "remove_recipe"
RUN_RECIPE = "run_recipe"
SHOW_SETTINGS_LINK = "show_settings_link"
AGENT_OPTIONS = "agent_options"
TURN_OFF_OPTIONS = "turn_off_agent_options"
TURN_ON_OPTIONS = "turn_on_agent_options"
ASK_USER = "ask_user"
LIST_TABLES = "list_database_tables"
ADD_TABLE = "add_database_table"
# The tabs of the settings dialog of the agent a link may open (ui/widgets/agent_panel.AgentSettingsDialog).
SETTINGS_TABS = ("provider", "sources", "permissions", "memory", "integrations")
# The tabs named as before 5.1.4 (a project or a skill may still say them): where they lead now.
SETTINGS_TAB_ALIASES = {"autonomy": "permissions", "tools": "permissions", "other_applications": "integrations"}
# The forms of the feedback page of the site a link may open (infrastructure/feedback_forms.py).
FEEDBACK_FORMS = ("usage", "feature", "testers", "services")
_PROPOSAL_STEPS = {'type': 'array', 'maxItems': MAX_PROPOSAL_STEPS, 'items': {
    'type': 'object', 'properties': {
        'id': {'type': 'string', 'pattern': '^[A-Za-z][A-Za-z0-9_]{0,39}$'},
        'algorithm_id': {'type': 'string', 'minLength': 1, 'maxLength': 200},
        'parameters': {'type': 'object', 'additionalProperties': True},
        'names': {'type': 'object', 'additionalProperties': True}},
    'required': ['id', 'algorithm_id'], 'additionalProperties': False}}
_PROPOSAL_OBJECTIVE = {'type': 'string', 'maxLength': 250, 'default': ''}
_PROPOSAL_LAYOUT = {'type': 'string', 'maxLength': 100, 'description': 'Exact title as requested, with spaces and accents.'}

# What create_widget takes, and set_widget less its panel and its place (one source: the two never drift apart).
_WIDGET_PROPERTIES = {
    # A spatial filter is asked under its own name since 21/12/2026; "cross", the spatial list of 5.1.5 it
    # was made as, is still taken and no longer said (FORMER_VALUES). Its choice and its other settings go in
    # ``options`` (modules_tools.WIDGET_OPTIONS).
    "kind": {"type": "string", "enum": [name for name in widget_kinds.names() if name != "cross"]},
    "module": {"type": "string", "maxLength": 24, "description": "Panel id (m1) or title"},
    "display": {"type": "string", "maxLength": 1000, "description": "spatial: label"},
    "targets": {"type": "array", "minItems": 1, "maxItems": 50, "description": "spatial: layers to filter",
                "items": {"type": "string", "minLength": 1, "maxLength": 1000}},
    "centroid_targets": {"type": "array", "maxItems": 50,
                         "description": "spatial",
                         "items": {"type": "string", "minLength": 1, "maxLength": 1000}},
    "predicates": {"type": "array", "minItems": 1, "maxItems": len(PREDICATES),
                   "description": "spatial; default Intersect",
                   "items": {"type": "string", "enum": list(PREDICATES)}},
    # "spatial" is two letters more than "cross" five times over: the tool weighs 2000 at most
    # (test_tool_weight.py), and the buffer follows the predicates it goes with
    "buffer": {"type": "number", "minimum": 0, "maximum": 1000000, "description": "metres"},
    "position": {"type": "integer", "minimum": 0, "maximum": 11,
                 "description": "0 top; default last"},
    # No words on the layer: a vector, a raster or a point cloud, and a refusal says what a kind takes.
    "layer": {"type": "string", "minLength": 1, "maxLength": 1000},
    "field": {"type": "string", "maxLength": 200, "description": "Numeric: range, histogram, stat but count"},
    "data_expression": {"type": "string", "maxLength": MAX_WIDGET_EXPRESSION, "description": "chart, stat: QGIS value"},
    "label_expression": {"type": "string", "maxLength": MAX_WIDGET_EXPRESSION, "description": "chart"},
    "shape": {"type": "string", "enum": list(CHART_FORMATS), "description": "chart"},
    "scope": {"type": "string", "enum": list(SUMMARY_SCOPES), "description": "chart, stat"},
    "aggregate": {"type": "string", "enum": list(PANEL_AGGREGATES), "default": "count",
                  "description": "stat"},
    # What the other kinds take (modules_tools.WIDGET_OPTIONS): the skill says it (it names panel-widgets for a raster,
    # a cloud, a photo: no room here for two names), and so does a refusal.
    "options": {"type": "object", "description": "see skill modules"},
    # summary: its keys are in the skill panel-widgets, and a key refused is answered with those of the field (the
    # enum would weigh 260 characters more than a tool may, test_tool_weight.py).
    "statistics": {"type": "array", "items": {"type": "string"}},
    "title": {"type": "string", "maxLength": 60, "description": "User's words"}}
# No default in set_widget: the executor would fill it in, and a title alone would no longer rename (the remade widget
# takes the aggregate create_widget would, modules_tools.ModuleTools._set_widget).
_SET_WIDGET_PROPERTIES = {
    "widget_id": {"type": "string", "minLength": 1, "maxLength": 20, "description": "m1.w1"},
    **{key: {word: said for word, said in value.items() if word != "default"}
       for key, value in _WIDGET_PROPERTIES.items() if key not in ("module", "position", "title")},
    "title": {"type": "string", "maxLength": 60, "description": "User's words; alone, renames"}}


# Tools of the chat alone: the history of the agent lives in QGIS, not behind the accessor.
CHAT_ONLY = (
    ToolSpec(
        SEARCH_DATASETS,
        'Search an enabled catalogue by keywords. Put the subject and place in query. '
        'For a requested second catalogue, give fallback with its platform and the target year in the first call. '
        'The tool reuses the query and reports both catalogues and any unavailable source in this call.',
        {'type': 'object', 'additionalProperties': False, 'required': ['query'], 'properties': {
            'query': {'type': 'string', 'minLength': 1, 'maxLength': 200},
            'platform': {'type': 'string', 'maxLength': 200, 'default': 'datagouv',
                         'description': 'Enabled catalogue, for example datagouv, opendatasoft or ign_wfs.'},
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 20, 'default': 10},
            'fallback': {'type': 'object', 'additionalProperties': False, 'required': ['platform', 'year'], 'properties': {
                'platform': {'type': 'string', 'minLength': 1, 'maxLength': 200, 'description': 'Enabled secondary catalogue.'},
                'year': {'type': 'integer', 'minimum': 1, 'maximum': 9999, 'description': 'The requested four-digit year.'},
            }},
        }}, title='Search dataset catalogues', read_only=True, open_world=True, chat_only=True),
    ToolSpec(
        CHECK_DATASET_FILE,
        'Verify the readability and bounds of one file from a prior search_datasets result. '
        'Give its exact catalogue ID, file URL and requested area. QGIS checks a sample without adding a layer. '
        'Report the exact sampled count from features_read or pixels_read and the observed bounds_relation.',
        {'type': 'object', 'additionalProperties': False,
         'required': ['platform', 'dataset_id', 'resource_url', 'area'], 'properties': {
             'platform': {'type': 'string', 'minLength': 1, 'maxLength': 200,
                          'description': 'The enabled data.gouv.fr, Opendatasoft or CKAN catalogue ID.'},
             'dataset_id': {'type': 'string', 'minLength': 1, 'maxLength': 200,
                            'description': 'The exact id field of the catalogue result.'},
             'resource_url': {'type': 'string', 'minLength': 1, 'maxLength': 2000,
                              'description': 'The exact HTTPS URL of the file in the dataset resources.'},
             'area': {'anyOf': [
                 {'type': 'array', 'minItems': 4, 'maxItems': 4, 'items': {'type': 'number'}},
                 {'type': 'string', 'minLength': 1, 'maxLength': 100000},
             ], 'description': 'Requested [west, south, east, north] in degrees, project layer name or WKT extent.'},
         }}, title='Check a catalogue file', read_only=True, open_world=True, chat_only=True),
    ToolSpec(
        FILTER_AND_EXPORT_ZIP,
        'Filter one vector layer and deliver the filtered features in a GeoPackage ZIP in this call. '
        'Use when the user asks for both actions. Use styles qml for QGIS styles.',
        {'type': 'object', 'additionalProperties': False, 'required': ['layer_name', 'expression'], 'properties': {
            'layer_name': {'type': 'string', 'minLength': 1, 'maxLength': 1000, 'description': 'Vector layer ID or name.'},
            'expression': {'type': 'string', 'minLength': 1, 'maxLength': 500000,
                           'description': 'SQL expression without WHERE. Replaces the current filter.'},
            'styles': {'type': 'string', 'enum': ['none', 'qml'], 'default': 'none'},
            'package_name': {'type': 'string', 'maxLength': 100, 'default': 'export'},
            'subfolder': {'type': 'string', 'maxLength': 300, 'default': 'export'},
        }}, title='Filter and export a ZIP', destructive=True, manages_history=True, chat_only=True),
    ToolSpec(
        'bathymetry_sources',
        'Read local recommendations for bathymetric grids, surveys and WMS sources. Optional bounds describe '
        'a numeric GMRT GeoTIFF request for the public area. Set high_resolution_only for the masked contribution grid. '
        'The tool performs no network request.',
        {'type': 'object', 'properties': {
            'region': {'type': 'string', 'enum': ['world', 'europe', 'france', 'usa'], 'default': 'world'},
            'bbox': {'type': 'array', 'minItems': 4, 'maxItems': 4, 'items': {'type': 'number'},
                     'description': 'West, south, east, north in EPSG:4326'},
            'high_resolution_only': {'type': 'boolean', 'default': False}},
         'additionalProperties': False},
        title='Find bathymetry sources', read_only=True, chat_only=True),
    ToolSpec(
        'search_geospatial_references',
        'Find public scientific or technical references on Crossref, or geospatial software libraries on GitHub. '
        'Search terms are public and web_search must be enabled. Returns metadata and links.',
        {'type': 'object', 'properties': {
            'query': {'type': 'string', 'minLength': 1, 'maxLength': 350},
            'kind': {'type': 'string', 'enum': ['publication', 'software']},
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 8, 'default': 5}},
         'required': ['query', 'kind'], 'additionalProperties': False},
        title='Find geospatial publications and software', read_only=True, open_world=True, chat_only=True),
    ToolSpec(
        'propose_processing_extension',
        'Show a review card for a missing Processing plugin, runtime dependency, published model or script. '
        'Give the verified or declared metadata and the expected Processing algorithm id when known. '
        'The user can open the QGIS Plugin Manager or the resource documentation, then recheck the session.',
        {'type': 'object', 'properties': {
            'kind': {'type': 'string', 'enum': ['plugin', 'python_dependency', 'system_dependency', 'service', 'model', 'script']},
            'name': {'type': 'string', 'minLength': 1, 'maxLength': 120},
            'plugin_id': {'type': 'string', 'maxLength': 120, 'default': ''},
            'algorithm_id': {'type': 'string', 'maxLength': 200, 'default': ''},
            'documentation': {'type': 'string', 'maxLength': 350, 'default': ''},
            'publisher': {'type': 'string', 'maxLength': 120, 'default': ''},
            'version': {'type': 'string', 'maxLength': 50, 'default': ''},
            'qgis_min': {'type': 'string', 'maxLength': 12, 'default': ''},
            'qgis_max': {'type': 'string', 'maxLength': 12, 'default': ''},
            'dependencies': {'type': 'array', 'maxItems': 8, 'items': {'type': 'string', 'maxLength': 120}, 'default': []},
            'expected_output': {'type': 'string', 'maxLength': 200, 'default': ''}},
         'required': ['kind', 'name'], 'additionalProperties': False},
        title='Propose a Processing extension', read_only=True, chat_only=True),
    ToolSpec(
        'processing_history',
        'Give layer (an Agent output name or ID) or run_id to read recorded Processing checks, warnings and source '
        'citations. Omit both to list the ten most recent runs with their IDs and statuses.',
        {'type': 'object', 'properties': {
            'run_id': {'type': 'string', 'maxLength': 64, 'default': '',
                       'description': 'Exact Processing run ID from the journal or processing_run in a layer description.'},
            'layer': {'type': 'string', 'maxLength': 200, 'default': '', 'description': 'Output layer name or layer ID.'}},
         'additionalProperties': False},
        title='Read Processing history', read_only=True, chat_only=True),
    ToolSpec(
        'propose_service_area',
        'Open the review of reachable lines from an exact point on a project network. '
        'Use directly when the network and inputs are known. QGIS resolves the native algorithm and parameters. '
        'Give the origin coordinates and CRS, travel time in minutes, speed in km/h and snap distance in metres.',
        {**SERVICE_AREA_REQUEST_SCHEMA, 'properties': {
            key: value for key, value in SERVICE_AREA_REQUEST_SCHEMA['properties'].items() if key != 'boundary'}},
        title='Prepare a service area', read_only=True, chat_only=True),
    ToolSpec(
        'propose_processing_chain',
        'Review two or more Processing steps before they run. Use the exact output key to link steps, '
        'for example {"INPUT":{"step":"buffer","output":"OUTPUT"}}.',
        {'type': 'object', 'properties': {
            'steps': {**_PROPOSAL_STEPS, 'minItems': 2}, 'objective': _PROPOSAL_OBJECTIVE},
         'required': ['steps'], 'additionalProperties': False},
        title='Prepare a Processing chain', read_only=True, chat_only=True),
    ToolSpec(
        PROPOSE_PROCESSING_MAP,
        'Review one Processing algorithm and a print layout of its output in one editable proposal. '
        'For a spatial intersection, give native:intersection with INPUT and OVERLAY. '
        'The layout uses the output produced after approval.',
        {'type': 'object', 'properties': {
            'algorithm_id': {'type': 'string', 'minLength': 1, 'maxLength': 200},
            'parameters': {'type': 'object', 'additionalProperties': True, 'default': {}},
            'names': {'type': 'object', 'additionalProperties': True, 'default': {}},
            'layout_name': {**_PROPOSAL_LAYOUT, 'minLength': 1},
            'objective': _PROPOSAL_OBJECTIVE},
         'required': ['algorithm_id', 'layout_name'], 'additionalProperties': False},
        title='Prepare a Processing map', read_only=True, chat_only=True),
    ToolSpec(
        'propose_processing',
        'Review one algorithm, a chain or a timed service_area. Link chain inputs as '
        '{"INPUT":{"step":"earlier_id","output":"OUTPUT"}} with the exact output key. '
        'layout_name maps the sole layer output of the final operation.',
        {'type': 'object', 'properties': {
            'algorithm_id': {'type': 'string', 'maxLength': 200, 'default': ''},
            'objective': _PROPOSAL_OBJECTIVE,
            'layout_name': {**_PROPOSAL_LAYOUT, 'default': ''},
            'parameters': {'type': 'object', 'additionalProperties': True, 'default': {},
                           'description': 'Native inputs for algorithm_id. Put service_area at the top level.'},
            'names': {'type': 'object', 'additionalProperties': True, 'default': {}},
            'steps': _PROPOSAL_STEPS,
            'service_area': SERVICE_AREA_REQUEST_SCHEMA},
         'additionalProperties': False},
        title='Prepare a Processing proposal', read_only=True, chat_only=True),
    ToolSpec(
        'processing_catalogue',
        'Browse all registered QGIS Processing algorithms, including unavailable and hidden entries. '
        'Search by intent or id and filter by provider, output geometry and known availability. '
        'An empty geometry search can also show matching algorithms with other declared outputs. '
        'Pass an exact algorithm_id to check its current eligibility and read its inputs and outputs. '
        'Continue a search with its next_offset and revision.',
        {'type': 'object', 'properties': {
            'algorithm_id': {'type': 'string', 'maxLength': 200, 'default': ''},
            'query': {'type': 'string', 'maxLength': 200, 'default': ''},
            'provider': {'type': 'string', 'maxLength': 80, 'default': ''},
            'geometry': {'type': 'string', 'enum': ['', 'point', 'line', 'polygon', 'vector', 'raster', 'table',
                                                   'mesh', 'pointcloud', 'file', 'number'], 'default': ''},
            'status': {'type': 'string', 'enum': ['', 'unchecked', 'eligible', 'unavailable', 'obsolete'], 'default': ''},
            'include_hidden': {'type': 'boolean', 'default': True},
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 20, 'default': 10},
            'offset': {'type': 'integer', 'minimum': 0, 'default': 0},
            'revision': {'type': 'string', 'maxLength': 64, 'default': ''}},
         'additionalProperties': False},
        title='Browse the Processing catalogue', read_only=True, chat_only=True),
    ToolSpec(
        'diagnose_processing',
        'Inspect QGIS version, registered Processing providers and algorithm counts, and known Python plugins. '
        'Pass an exact algorithm_id to check whether it is registered and eligible under the Processing policy. '
        'An eligible result still needs valid inputs and run permissions. Pass a Python plugin_id to read its '
        'known state, version and declared dependencies. Runs no algorithm and changes nothing.',
        {'type': 'object', 'properties': {
            'algorithm_id': {'type': 'string', 'maxLength': 200, 'default': ''},
            'plugin_id': {'type': 'string', 'maxLength': 200, 'default': '',
                          'description': 'Exact Python plugin package ID, including case and digits, such as QNEAT3.'},
            'skill': {'type': 'string', 'maxLength': 40, 'default': ''}},
         'additionalProperties': False},
        title='Diagnose QGIS Processing', read_only=True, chat_only=True),
    ToolSpec(
        'search_processing_extensions',
        'Find candidate plugins, Processing models or scripts from the selected public QGIS catalogue or GitHub '
        'when web_search is enabled. Use public task keywords only. Cite each recommended candidate using its returned URL. '
        'Leave limit unset for the default of 5. Opens no results and installs nothing. '
        'Use processing-diagnostics to compare candidates with this QGIS session.',
        {'type': 'object', 'properties': {
            'query': {'type': 'string', 'minLength': 1, 'maxLength': 350},
            'source': {'type': 'string', 'enum': ['qgis_plugins', 'qgis_hub', 'github']},
            'limit': {'type': 'integer', 'minimum': 1, 'maximum': 8, 'default': 5}},
         'required': ['query', 'source'], 'additionalProperties': False},
        title='Find Processing extensions on the web', read_only=True, open_world=True, chat_only=True),
    ToolSpec(
        'search_skills',
        'Search the web for Agent Skills in GIS, dataviz and related data domains, only when web_search is enabled. '
        'Use public task keywords and SKILL.md, never project data or connection details. Returns unverified '
        'candidate titles, URLs and snippets. Does not visit result sites, install skills or load their instructions. '
        'Load find-skills for local recommendations and the review workflow.',
        {'type': 'object', 'properties': {'query': {'type': 'string', 'minLength': 1, 'maxLength': 400},
                                        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 8, 'default': 5}},
         'required': ['query'], 'additionalProperties': False},
        title='Find GIS and dataviz skills on the web', read_only=True, open_world=True, chat_only=True),
    ToolSpec(
        'search_data_sources',
        'Search the web for candidate data portals and OGC services, only when web_search is enabled. Send a public '
        'topic and place, never private field values or connection details. Returns candidate titles, URLs and '
        'snippets; they are unverified. Visits, adds and enables no result site. Use datasets for the review workflow.',
        {'type': 'object', 'properties': {'query': {'type': 'string', 'minLength': 1, 'maxLength': 400},
                                        'limit': {'type': 'integer', 'minimum': 1, 'maximum': 8, 'default': 5}},
         'required': ['query'], 'additionalProperties': False},
        title='Find data sources on the web', read_only=True, open_world=True, chat_only=True),
    ToolSpec(
        name=OPEN_MODEL, title="Open the Processing model designer",
        description=("Open a registered model by algorithm_id, a new declarative definition, or a blank QGIS model "
                     "designer when both are omitted. Never executes steps or saves a file: the user chooses Save "
                     "or Save in project in the editor. Load processing-models for the definition format."),
        input_schema={"type": "object", "properties": {
            "algorithm_id": {"type": "string", "maxLength": 200, "default": "",
                             "description": "Existing model id from find_algorithms with query model"},
            "definition": {"type": "object", "description": "New draft: name, inputs, steps, outputs; see processing-models"}},
            "additionalProperties": False},
        manages_history=True, chat_only=True),
    # The PostgreSQL connections of QGIS the user ticked.
    ToolSpec(
        name=LIST_TABLES, title="List the tables of a database",
        description=("List the tables of a PostgreSQL connection of QGIS the user enabled: schema, table, whether it "
                     "has a geometry (and in which column, of which types), whether it is a view, and its comment. "
                     "Names only: no row is read. search keeps the tables whose schema, name or comment hold every "
                     "word; schema reads one schema only, which is faster on a large database. Returns tables "
                     "[{schema, table, kind, geometry, geometry_column, geometry_types, comment}], count and "
                     "truncated (50 at most: search to narrow). Then add_database_table."),
        input_schema={"type": "object", "properties": {
            "connection": {"type": "string", "minLength": 1, "maxLength": 100,
                           "description": "A database the user enabled, by its id (db_...)"},
            "search": {"type": "string", "maxLength": 200, "default": "",
                       "description": "Words of the schema, the name or the comment of the tables wanted"},
            "schema": {"type": "string", "maxLength": 200, "default": "", "description": "Only the tables of this schema"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 50}},
            "required": ["connection"], "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=ADD_TABLE, title="Add a table of a database",
        description=("Add a table of a PostgreSQL connection of QGIS the user enabled to the project, as a layer: it "
                     "is then read, filtered and styled like any other layer (filters run in the database). Only a "
                     "table list_database_tables gives. Returns the layer summary."),
        input_schema={"type": "object", "properties": {
            "connection": {"type": "string", "minLength": 1, "maxLength": 100,
                           "description": "A database the user enabled, by its id (db_...)"},
            "schema": {"type": "string", "minLength": 1, "maxLength": 200},
            "table": {"type": "string", "minLength": 1, "maxLength": 200},
            "geometry_column": {"type": "string", "maxLength": 200, "default": "",
                                "description": "For a table with several geometry columns: the one to draw"},
            "name": {"type": "string", "maxLength": 200, "default": "",
                     "description": "Name of the layer in the project (default: the name of the table)"}},
            "required": ["connection", "schema", "table"], "additionalProperties": False},
        open_world=True, chat_only=True),
    ToolSpec(
        name=UNDO_AGENT_STEP, title="Undo the last change of the agent",
        description=("Undo the last request of the agent as a whole (filters, layers added or removed, selections, "
                     "visibility), when the user asks, before any other change; never for filters set by hand."),
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        manages_history=True, chat_only=True),
    ToolSpec(
        name=ADD_NOTE, title="Keep a note for this project",
        description=("Keep a short fact for the next conversations. scope project (default): saved with this project, "
                     "only when the user asks you to remember something or explains a fact to keep. scope user "
                     "(every project: a word or preference) or source (the data source of layer): only proposed on "
                     "a card. Nothing is saved before the user clicks to keep or correct it; the next request says "
                     "what they chose. Propose only after a user explanation or explicit request to remember, never "
                     "just because you searched a layer, field or value. Never for what a tool result, a layer or a "
                     "connector says on its own. One fact per note, 300 characters at most. Returns notes, or proposed."),
        input_schema={"type": "object", "properties": {
            "text": {"type": "string", "minLength": 1, "maxLength": 300, "description": "The fact, in one sentence"},
            "scope": {"type": "string", "enum": ["project", "user", "source"], "default": "project"},
            "layer": {"type": "string", "maxLength": 200, "description": "Scope source: the layer, by name or id"}},
            "required": ["text"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=REMOVE_NOTE, title="Forget a note",
        description=("Forget a note of this project by its number when the user asks or it no longer holds. "
                     "For a note kept across projects, give memory: its id among the notes actually sent with this "
                     "request, never a guessed id. Removal is only proposed on a card; nothing is removed before "
                     "the user clicks. Give number or memory. Returns notes, or proposed."),
        input_schema={"type": "object", "properties": {
            "number": {"type": "integer", "minimum": 1, "maximum": 20,
                       "description": "Number of a note of this project"},
            "memory": {"type": "string", "pattern": "^m[1-9][0-9]{0,12}$", "maxLength": 14,
                       "description": "Id of a cross-project note actually sent with this request"}},
            "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=RUN_PYTHON, title="Run Python code in QGIS (expert)",
        description=("Run Python code in QGIS (PyQGIS), for what no other tool does. Offered only because the user "
                     "turned on the expert mode: they see the whole code and confirm each run, and it is NOT undone "
                     "with the turn. Prefer the other tools; never use it to get around a refusal of another tool. "
                     "iface and project (QgsProject.instance()) are defined; import what you need. Assign result to "
                     "return a value; print() output is returned too. Returns ok, printed, result, and error (a "
                     "traceback) when it raised."),
        input_schema={"type": "object", "properties": {
            "purpose": {"type": "string", "minLength": 1, "maxLength": 300,
                        "description": "What the code does, in one sentence the user reads before saying yes"},
            "code": {"type": "string", "minLength": 1, "maxLength": 20000, "description": "Python code"}},
            "required": ["purpose", "code"], "additionalProperties": False},
        destructive=True, chat_only=True),
    ToolSpec(
        name=SHOW_CODE, title="Show a script or a model as a card",
        description=("Show code the user asked for as a card they install in the Processing toolbox or save as a "
                     "file, instead of writing it in your answer. Checked, never run. kind pyqgis (console script), "
                     "processing_script (QgsProcessingAlgorithm class or @alg function) or model (a JSON definition; "
                     "load processing-models). Do not repeat the code in your answer."),
        input_schema={"type": "object", "properties": {
            "kind": {"type": "string", "enum": list(CODE_KINDS)},
            "name": {"type": "string", "pattern": CODE_NAME_PATTERN, "maxLength": 80,
                     "description": "Letters, digits, underscores; starts with a letter. The file name"},
            "summary": {"type": "string", "maxLength": 200, "description": "What it does, in one sentence"},
            "code": {"type": "string", "maxLength": MAX_CODE, "description": "pyqgis, processing_script: Python code"},
            "definition": {"type": "object", "description": "model: name, inputs, steps, outputs"}},
            "required": ["kind", "name", "summary"], "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=VIEW_MAP, title="Look at the map",
        description=("See the map as an image: the view of the user by default, or an extent, or the whole of a "
                     "layer. Use it to check what a filter, a style or an analysis looks like, to describe the map, or "
                     "to find what the data does not say (the look of an area). It reads, it changes nothing. Returns "
                     "the image and its width, height, extent_wkt, crs and scale. The image is only sent with this "
                     "request: call it again later to look again."),
        input_schema={"type": "object", "properties": {
            "extent_wkt": {"type": "string", "minLength": 1, "maxLength": 10000,
                           "description": "Area to show, as WKT (map_context gives the view as extent_wkt)"},
            "crs": {"type": "string", "maxLength": 200, "description": "CRS of extent_wkt; the CRS of the map by default"},
            "layer": {"type": "string", "minLength": 1, "maxLength": 1000,
                      "description": "Show the whole of this layer instead"},
            "width": {"type": "integer", "minimum": 256, "maximum": 1568, "default": 1024,
                      "description": "Width of the image in pixels"}},
            "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=OPEN_LAYOUT, title="Open a print layout",
        description=("Open a print layout of the project in the layout designer of QGIS, in front, for the user to "
                     "see and finish (create_layout makes one, edit_layout changes it, export_layout writes it). "
                     "It changes nothing: opening it is not undone with the turn. Returns name and opened."),
        input_schema={"type": "object", "properties": {
            "name": {"type": "string", "minLength": 1, "maxLength": 100,
                     "description": "A layout of the project (map_context lists them)"}},
            "required": ["name"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=QGIS_CAPABILITIES, title='Inspect QGIS interface capabilities',
        description=('List native QGIS window actions, map tools and registered dock panels currently available. '
                     'Panel ids come from live object names, including panels registered by plugins. Changes nothing. '
                     'Does not discover or authorize arbitrary plugin execution. Returns available, qgis_version, '
                     'actions, map_tools, panels [{id, title, visible, enabled, available, owner}] and '
                     'project_assets: map_themes and layouts (up to 100 names each, with truncation flags).'),
        input_schema={'type': 'object', 'properties': {}, 'additionalProperties': False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=CONTROL_QGIS, title='Use the QGIS interface',
        description=('Open a layer attribute table (optional QGIS expression affects this table only), open native '
                     'layer properties, show/hide an existing registered panel, select a safe map tool, or navigate '
                     'previous/next map views. Discover live panel ids with qgis_capabilities first. Properties use '
                     'a native modal dialog, scheduled after this request finishes successfully. Returns scheduled '
                     'until the handoff; queued follow-ups wait for the dialog to close. Never fills forms, '
                     'executes arbitrary actions or runs plugin treatments. Opening interfaces is not undone. '
                     'Returns the action and its observable result; requested means an interface action was invoked.'),
        input_schema={'type': 'object', 'properties': {
            'action': {'type': 'string', 'enum': ['attributes', 'properties', 'show_panel', 'hide_panel',
                                               'map_tool', 'previous_view', 'next_view']},
            'layer': {'type': 'string', 'maxLength': 1000, 'default': ''},
            'panel': {'type': 'string', 'maxLength': 300, 'default': '', 'description': 'Exact live panel id'},
            'tool': {'type': 'string', 'enum': ['', 'pan', 'zoom_in', 'zoom_out', 'identify'], 'default': ''},
            'page': {'type': 'string', 'enum': ['information', 'source', 'style', 'metadata'], 'default': 'information'},
            'expression': {'type': 'string', 'maxLength': 2000, 'default': ''}},
            'required': ['action'], 'additionalProperties': False},
        manages_history=True, chat_only=True),
    ToolSpec(
        name=FLASH_FEATURES, title="Flash features on the map",
        description=("Flash the features of a vector layer matching a QGIS expression (not SQL) on the map, a few "
                     "red blinks, selecting nothing: to point at what you mean while the user watches. Only plain "
                     "conditions, as select_features accepts them. At most 500 flash (more is a selection or a "
                     "zoom instead). It changes nothing. Returns layer and flashed."),
        input_schema={"type": "object", "properties": {
            "layer": {"type": "string", "minLength": 1, "maxLength": 1000, "description": "Vector layer, name or id"},
            "expression": {"type": "string", "minLength": 1, "maxLength": 2000,
                           "description": "QGIS expression the features flashed must match"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 500,
                      "description": "At most this many features flash"}},
            "required": ["layer", "expression"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=SET_ACTIVE_LAYER, title="Make a layer the active one",
        description=("Make a layer of the project the active one, and show it unfolded in the layer tree, so the "
                     "user sees which layer you mean and the tools of QGIS act on it. It changes nothing of the "
                     "project. Returns layer, active and revealed."),
        input_schema={"type": "object", "properties": {
            "layer": {"type": "string", "minLength": 1, "maxLength": 1000, "description": "Layer, name or id"},
            "reveal": {"type": "boolean", "default": True,
                       "description": "Also unfold its groups in the tree and scroll to it"}},
            "required": ["layer"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=SHOW_MESSAGE, title="Show a message in QGIS",
        description=("Show a short message in the bar of QGIS, as FilterMate does for its own warnings: to tell the "
                     "user something where they look, while you go on. Never for a question (ask_user asks it with "
                     "choices instead). It changes nothing. Returns shown and level."),
        input_schema={"type": "object", "properties": {
            "text": {"type": "string", "minLength": 1, "maxLength": 500, "description": "The message, one line"},
            "level": {"type": "string", "enum": ["info", "success", "warning", "critical"], "default": "info"},
            "duration": {"type": "integer", "minimum": 1, "maximum": 60, "default": 5,
                         "description": "Seconds the message stays"}},
            "required": ["text"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=PREVIEW_ATLAS, title="Turn an atlas page",
        description=("Turn a page of the atlas preview of a print layout (its atlas set by set_atlas): first, "
                     "previous, next or last feature; in the designer showing the layout, the preview is turned on "
                     "so the user sees the page change. The atlas itself is unchanged. Returns layout, action, page "
                     "(1-based) and pages."),
        input_schema={"type": "object", "properties": {
            "layout": {"type": "string", "minLength": 1, "maxLength": 100,
                       "description": "A layout of the project (map_context lists them)"},
            "action": {"type": "string", "enum": ["first", "previous", "next", "last"], "default": "next"},
            "preview": {"type": "boolean", "default": True,
                        "description": "Turn the preview on in its open designer, when there is one"}},
            "required": ["layout"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=CREATE_WIDGET, title="Make a widget for the user",
        description=("Save one widget in a custom panel: module, else the open one, else new. "
                     "Its choices select; Filter filters. Returns widget, module."),
        input_schema={"type": "object", "properties": _WIDGET_PROPERTIES,
            "required": ["kind", "layer"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=REMOVE_WIDGET, title="Remove a widget",
        description=("Remove a widget of a custom panel. The filter it set stays on its layer until the panel "
                     "filters again. Returns module."),
        input_schema={"type": "object", "properties": {
            "widget_id": {"type": "string", "minLength": 1, "maxLength": 20, "description": "m1.w1"}},
            "required": ["widget_id"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        # 23/12/2026: what its form changes, in its place (lot 6 of the panels). A title alone renames it; anything
        # else remakes it from all create_widget takes, through the form's own saving.
        name=SET_WIDGET, title="Change a widget",
        # 26/12/2026: options of its look alone change how and where it shows, in place too (core/modules/row_look.py).
        # They are named (review: « options alone restyle » was false of lines, sort, look, and position was said
        # nowhere); « of a custom panel » and « Returns » left their words to them: 2000 characters at most
        description=("Change a widget: title alone renames; options show_title, folded, height, icon, card, position "
                     "alone restyle or move; else kind, layer, settings as create_widget. Place, size and, on "
                     "the same field, choice stay, and its filter until the panel filters again."),
        input_schema={"type": "object", "properties": _SET_WIDGET_PROPERTIES,
                      "required": ["widget_id"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=CREATE_MODULE, title="Create a custom panel",
        description=("Create a custom panel (a tab of FilterMate) saved with the project. Add its widgets with "
                     "create_widget(module=id). Filters nothing."),
        input_schema={"type": "object", "properties": {
            "title": {"type": "string", "minLength": 1, "maxLength": 24},
            # No default here: the executor would fill it in, and a panel made with ``duo`` goes facing its mate. With
            # neither place nor duo the panel is made above FILTERING (modules_tools.ModuleTools._above_filtering).
            "place": {"type": "string", "enum": ["top", "bottom"],
                      "description": "a panel on its own there; neither place nor duo: above FILTERING"},
            "icon": {"type": "string", "enum": list(module_icons.WORDS)},
            "layout": {"type": "string", "enum": list(module_model.LAYOUTS), "default": module_model.DEFAULT_LAYOUT,
                       "description": "groups: each widget in a titled card"},
            # No default: it is the option of the whole dock, a panel made would turn it off
            "auto": {"type": "boolean",
                     "description": "Filter directly, for the whole dock (every panel, EXPLORING): true, each choice "
                                    "filters at once; false, a choice selects and Filter filters. Omit to keep it"},
            "duo": {"type": "string", "maxLength": 24,
                    "description": "panel of the other place that opens with it (m1); filtering (the default): "
                                   "FILTERING below, it filters from what is chosen here"}},
            "required": ["title"], "additionalProperties": False}, chat_only=True),
    ToolSpec(
        name=SET_MODULE, title="Change a custom panel",
        description=("Rename or move a custom panel, change its icon, layout, margin buttons or the panel it opens "
                     "with; set the dashboard page. auto is Filter directly of the whole dock; turned on, choices "
                     "that wait are filtered. Filters nothing else."),
        input_schema={"type": "object", "properties": {
            "module_id": {"type": "string", "minLength": 1, "maxLength": 20},
            "title": {"type": "string", "minLength": 1, "maxLength": 24},
            "place": {"type": "string", "enum": ["top", "bottom"]},
            "icon": {"type": "string", "enum": list(module_icons.WORDS)},
            "layout": {"type": "string", "enum": list(module_model.LAYOUTS)},
            "auto": {"type": "boolean", "description": "for the whole dock, not this panel"},
            # 26/12/2026: what the form of a panel sets and the agent could not (core/modules/model.py: _zoom)
            # The map goes there as it is chosen and after Filter; a duo follows while either panel says so
            "zoom": {"type": "boolean", "description": "the map follows its last spatial filter"},
            "duo": {"type": "string", "maxLength": 24,
                    "description": "panel of the other place that opens with it, or filtering; \"\" for none"},
            "position": {"type": "integer", "minimum": 0, "maximum": module_model.MAX_MODULES - 1},
            # 27/12/2026: the buttons of its margin, its place on the page of the panels window and that page (its tiles,
            # its map, kept under a name). Their keys are in the skill, and a refusal names them (margin_tools.asked,
            # page_state.asked): no room here for them
            "margin": {"type": "object", "description": "see panel-design"},
            "dashboard": {"type": "object", "description": "on, tiles, map, show, save, use, rename, forget: see "
                                                           "panel-design"}},
            "required": ["module_id"], "additionalProperties": False}, chat_only=True),
    ToolSpec(
        name=REMOVE_MODULE, title="Remove a custom panel",
        description="Remove a custom panel and take back the filters it still holds. Undone with the turn.",
        input_schema={"type": "object", "properties": {
            "module_id": {"type": "string", "minLength": 1, "maxLength": 20}},
            "required": ["module_id"], "additionalProperties": False}, chat_only=True),
    ToolSpec(
        name=SPLIT_MODULE, title="Split a custom panel",
        description=("Make several custom panels of one, placed after it: each of parts takes the widgets it names, "
                     "the others stay; without parts, the split FilterMate proposes. Undone with the turn. Returns "
                     "created and how."),
        input_schema={"type": "object", "properties": {
            "module_id": {"type": "string", "minLength": 1, "maxLength": 20},
            "parts": {"type": "array", "minItems": 1, "maxItems": module_model.MAX_ROWS - 1, "items": {
                "type": "object", "properties": {
                    "title": {"type": "string", "minLength": 1, "maxLength": 24},
                    "widgets": {"type": "array", "minItems": 1, "maxItems": module_model.MAX_ROWS - 1,
                                "items": {"type": "string", "minLength": 1, "maxLength": 20},
                                "description": "m1.w3"}},
                "required": ["title", "widgets"], "additionalProperties": False}}},
            "required": ["module_id"], "additionalProperties": False}, chat_only=True),
    ToolSpec(
        name=DESCRIBE_MODULE, title="Read a custom panel",
        description=("Read a custom panel as it stands, before saying what would make it better: its widgets in the "
                     "order shown, each with its field and its settings, the panel it opens with (mate), and what "
                     "FilterMate remarks of it (remarks). Changes nothing."),
        input_schema={"type": "object", "properties": {
            # its id, or its title as the user says it: 24 characters, as a title has (the others say an id, 20)
            "module_id": {"type": "string", "minLength": 1, "maxLength": module_model.MAX_TITLE}},
            "required": ["module_id"], "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=PROPOSE_PANELS, title="Propose custom panels for the project",
        description=("Read the project and show the user a card of the dashboards it could have (duos of custom "
                     "panels), created only when they click Create. Creates nothing."),
        input_schema={"type": "object", "properties": {
            "layer": {"type": "string", "maxLength": 1000, "description": "Layer to explore; default the active one"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 8, "default": 3}},
            "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=SHOW_PLAN, title="Show the plan of the panels to build",
        description=("Show the user the plan of the panels you would build, on a card: they tick the panels they "
                     "want and click Build, which sends you their order. Creates nothing."),
        input_schema={"type": "object", "properties": {
            "panels": {"type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "object", "properties": {
                "title": {"type": "string", "minLength": 1, "maxLength": module_model.MAX_TITLE},
                "where": {"type": "string", "maxLength": 80, "description": "Where it opens, in the user's words"},
                "widgets": {"type": "array", "minItems": 1, "maxItems": 8, "items": {"type": "string", "maxLength": 100},
                            "description": "One line each, in the user's words: what it is, its field"}},
                "required": ["title", "widgets"], "additionalProperties": False}}},
            "required": ["panels"], "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        # 27/12/2026: the method of a conversation kept as a skill of the user. It opens the form of « Your skills »
        # filled: the user writes the file, by Save. How to write it is said here and not in a skill of FilterMate,
        # which would add a line to the list of load_skill in every request.
        name=PROPOSE_SKILL, title="Write a skill from this conversation",
        description=("Fill FilterMate's skill form with the method of this conversation; the user reads, corrects, then "
                     "saves or cancels it. Only when they ask to keep the discussion as a skill, never on your own. "
                     "Write it for another project: what to look for and in what order (kinds of layers and fields, "
                     "not their names or values), the tools to use, what to check, the traps met. Leave out the data "
                     "of this project, file paths, addresses, names of people, keys and passwords. In their language."),
        input_schema={"type": "object", "properties": {
            "title": {"type": "string", "minLength": 1, "maxLength": MAX_SKILL_TITLE, "description": "What it does"},
            "when_to_use": {"type": "string", "minLength": 1, "maxLength": MAX_DESCRIPTION,
                            "description": "One line: the requests it serves"},
            # the form takes one character less than a file: its last line break
            "instructions": {"type": "string", "minLength": 1, "maxLength": MAX_BODY - 1,
                             "description": "Short numbered steps, 2000 characters at most unless the method needs more"}},
            "required": ["title", "when_to_use", "instructions"], "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=SHOW_CHART, title="Draw a chart in the chat",
        description=("Draw a Python chart in the thread (QGIS 3/Qt5 and QGIS 4/Qt6) from a layer as filtered now (FilterMate reads it: never type its "
                     "values) or from rows you give. bar, pie, kpi, treemap: field the categories, aggregate of "
                     "value_field (of the values of rows you give, which add up unless aggregate says otherwise); "
                     "histogram: field numeric; line, scatter, area: field the x, value_field the y. Returns "
                     "chart_id, points, features."),
        input_schema={"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["bar", "pie", "histogram", "line", "scatter",
                                                "kpi", "treemap", "area"]},
            "title": {"type": "string", "maxLength": 80},
            "layer": {"type": "string", "maxLength": 1000},
            "field": {"type": "string", "maxLength": 200},
            "value_field": {"type": "string", "maxLength": 200},
            "aggregate": {"type": "string", "enum": ["count", "sum", "mean", "min", "max"],
                          "description": "Layer default count; rows default sum"},
            "series_field": {"type": "string", "maxLength": 200, "description": "line, scatter, area"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30, "description": "bar, pie, treemap: categories kept; kpi: total cards, 1-8 including Others"},
            "bins": {"type": "integer", "minimum": 2, "maximum": 50, "default": 12},
            "sort": {"type": "string", "enum": ["value", "label"], "default": "value"},
            "horizontal": {"type": "boolean"},
            "donut": {"type": "boolean", "default": True},
            "x_type": {"type": "string", "enum": ["number", "time"]},
            "x_label": {"type": "string", "maxLength": 60},
            "y_label": {"type": "string", "maxLength": 60},
            "rows": {"type": "array", "maxItems": 500, "items": {"type": "object"},
                     "description": "[{label, value}] or [{x, y, series}]"},
            "width": {"type": "integer", "minimum": 280, "maximum": 1600, "default": 640},
            "height": {"type": "integer", "minimum": 200, "maximum": 1200, "default": 400}},
            "required": ["kind"], "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=RUN_CHART_CODE, title="Draw a chart with d3 code (expert)",
        description=("Draw a chart of this conversation again with d3 code you write, over its data, for what no kind "
                     "of show_chart draws (stacked bars, a heatmap, annotations). Offered only in the expert mode: "
                     "the user reads the code and confirms each run. code is the body of function(d3, svg, data, "
                     "width, height, palette); SVG shapes and text only. Returns a new chart_id, errors of the page, "
                     "and the image drawn."),
        input_schema={"type": "object", "properties": {
            "chart_id": {"type": "string", "minLength": 1, "maxLength": 20, "description": "Its data, from show_chart"},
            "purpose": {"type": "string", "minLength": 1, "maxLength": 300,
                        "description": "What the code draws, in one sentence the user reads before saying yes"},
            "code": {"type": "string", "minLength": 1, "maxLength": 20000}},
            "required": ["chart_id", "purpose", "code"], "additionalProperties": False},
        # Read only: it changes nothing in the project (no undo point, 2026-11-22 second review); destructive: asked
        # at every run, as code is (permissions.CODE_TOOLS).
        read_only=True, destructive=True, chat_only=True),
    ToolSpec(
        name=EXPORT_CHART, title="Save a chart as a file",
        description=("Write a chart of this conversation (chart_id from show_chart) as PNG, JPG, SVG or vector PDF in a sub-folder "
                     "of the export root, drawn light for paper. A file of the same name there is kept: the new one is "
                     "named <name>_2... Returns path (relative to "
                     "the sub-folder) and bytes."),
        input_schema={"type": "object", "properties": {
            "chart_id": {"type": "string", "minLength": 1, "maxLength": 20},
            "format": {"type": "string", "enum": ["png", "jpg", "svg", "pdf"], "default": "png"},
            "dpi": {"type": "integer", "minimum": 48, "maximum": 600, "default": 192,
                    "description": "png, jpg: 96 is the size of the chart"},
            "name": {"type": "string", "maxLength": 100, "description": "File name; default: the title"},
            "subfolder": {"type": "string", "minLength": 1, "maxLength": 200, "default": "charts",
                          "description": "Sub-folder of the export root (a/b allowed, no ..)"}},
            "required": ["chart_id"], "additionalProperties": False},
        destructive=True, chat_only=True),
    ToolSpec(
        name=CHART_TO_LAYOUT, title="Put a chart in a print layout",
        description=("Put a chart of this conversation (chart_id) in a print layout of the project (create_layout "
                     "makes one), as a picture drawn light: FilterMate draws it again from its layer when the filter "
                     "of that layer changes; export_layout writes the page. Position in millimetres from the top left "
                     "of the first page; default: its bottom right. Undone with the turn. Returns layout, item and its "
                     "place."),
        input_schema={"type": "object", "properties": {
            "chart_id": {"type": "string", "minLength": 1, "maxLength": 20},
            "layout": {"type": "string", "minLength": 1, "maxLength": 100,
                       "description": "A layout of the project (map_context lists them)"},
            "x": {"type": "number", "minimum": 0, "maximum": 2000},
            "y": {"type": "number", "minimum": 0, "maximum": 2000},
            "width": {"type": "number", "minimum": 10, "maximum": 2000, "description": "mm; the height follows"}},
            "required": ["chart_id", "layout"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=SHOW_INFOGRAPHIC, title="Stack charts into an infographic",
        description=("Stack charts of this conversation into one infographic: a title, the charts in order, a "
                     "caption and a source. Draw each part with show_chart first (a kpi strip for the big numbers, "
                     "then the chart that tells the story) and pass their chart_ids. Only when the user asks for an "
                     "infographic, a figure that sums up, or something to share. Always light, made to be shared; "
                     "it stays as composed when the filters change. Returns infographic_id, title, charts, caption "
                     "and source."),
        input_schema={"type": "object", "properties": {
            "title": {"type": "string", "minLength": 1, "maxLength": 80,
                      "description": "What the infographic says, in the words of the user"},
            "charts": {"type": "array", "minItems": 1, "maxItems": 4, "uniqueItems": True, "items": {
                "type": "string", "pattern": "^c[1-9][0-9]*$", "maxLength": 20},
                "description": "chart_ids from show_chart, in order, 4 at most"},
            "caption": {"type": "string", "maxLength": 200,
                        "description": "How to read it, in one sentence"},
            "source": {"type": "string", "maxLength": 200,
                       "description": "Where the numbers come from"}},
            "required": ["title", "charts"], "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=EXPORT_INFOGRAPHIC, title="Save an infographic as a file",
        description=("Write an infographic of this conversation (infographic_id from show_infographic) as a "
                     "standalone HTML page (offline: it opens out of QGIS), PNG, JPG, SVG or vector PDF, in a sub-folder of "
                     "the export root. A file of the same name there is kept: the new one is named <name>_2... "
                     "Returns path (relative to the sub-folder), "
                     "bytes and format."),
        input_schema={"type": "object", "properties": {
            "infographic_id": {"type": "string", "minLength": 1, "maxLength": 20},
            "format": {"type": "string", "enum": ["html", "png", "jpg", "svg", "pdf"], "default": "html"},
            "dpi": {"type": "integer", "minimum": 48, "maximum": 600, "default": 192,
                    "description": "png, jpg: 96 is the size of the infographic"},
            "name": {"type": "string", "maxLength": 100, "description": "File name; default: the title"},
            "subfolder": {"type": "string", "minLength": 1, "maxLength": 200, "default": "infographics",
                          "description": "Sub-folder of the export root (a/b allowed, no ..)"}},
            "required": ["infographic_id"], "additionalProperties": False},
        destructive=True, chat_only=True),
    ToolSpec(
        name=SAVE_RECIPE, title="Keep what was just done as a recipe",
        description=("Keep the changes of a request as a recipe of this project, under a name: the user runs it again "
                     "from the panel (History > Recipes), or asks you to (run_recipe), step by step, without you and "
                     "without sending anything. Only when the user asks to keep, save or reuse what was done (a "
                     "recipe, a routine, a chain to run again). It keeps the changes made so far in this request, or, when this request changed nothing "
                     "yet, those of the last request that did; reads, notes, widgets, code and connectors are not "
                     "kept. The same name replaces the recipe; never run its steps yourself. Returns recipe (its name "
                     "and steps) and recipes."),
        input_schema={"type": "object", "properties": {
            "name": {"type": "string", "minLength": 1, "maxLength": 60,
                     "description": "Short name in the words of the user"}},
            "required": ["name"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=REMOVE_RECIPE, title="Forget a recipe",
        description=("Forget a recipe of this project by its recipe_id (listed with each request), when the user "
                     "asks. Returns recipes."),
        input_schema={"type": "object", "properties": {
            "recipe_id": {"type": "string", "minLength": 1, "maxLength": 20}},
            "required": ["recipe_id"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=RUN_RECIPE, title="Run a recipe again",
        description=("Run a recipe of this project again by its recipe_id (listed with each request), when the user "
                     "asks to run, replay or apply it. It does not run now: once this request ends, the recipe runs as "
                     "a turn of its own, step by step, without you, and asks the user what a run from the panel asks "
                     "(exports, removals, deletions, what reaches outside); a step declined or failed stops it. Never "
                     "call its steps yourself, before or after: say that it will run when you have answered. One "
                     "recipe per request. Returns scheduled, recipe (its name) and steps (how many)."),
        input_schema={"type": "object", "properties": {
            "recipe_id": {"type": "string", "minLength": 1, "maxLength": 20}},
            "required": ["recipe_id"], "additionalProperties": False},
        chat_only=True),
    ToolSpec(
        name=SHOW_SETTINGS_LINK, title="Show the user where a setting is",
        description=("Put a button in the thread that takes the user to a setting they change themselves: a tab of "
                     "the settings of the agent (provider: the model and the agreement to send data; sources: open data and connectors; "
                     "permissions: protected layers, expert mode, always ask, always allow or never by tool; "
                     "memory: the notes kept from one project to the next; integrations: the microphone), or a "
                     "setting of FilterMate in the configuration "
                     "tree (target setting, with its path). Use it with your answer when the user should change "
                     "something you may not (the settings of the agent, APP.OPTIONS.AGENT, a name or a path), or "
                     "asks where a setting is; target feedback: a form of the site, usage (an opinion, a problem), "
                     "feature (an idea), testers (try what comes next), services (training, support), when the user "
                     "wants to say so. With target sources, source prefills an unverified custom-source draft for "
                     "the user to review and add; it never saves, enables or tests it. It changes nothing; the user clicks it. Returns shown."),
        input_schema={"type": "object", "properties": {
            "target": {"type": "string", "enum": list(SETTINGS_TABS) + ["setting", "feedback"]},
            "path": {"type": "string", "maxLength": 200,
                     "description": "For target setting: the path of the setting (from describe_settings)"},
            "form": {"type": "string", "enum": list(FEEDBACK_FORMS), "description": "Target feedback"},
            'source': {'type': 'object', 'description': 'Target sources only: a draft, added only by the user.',
                       'properties': {'address': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
                                      'kind': {'type': 'string', 'enum': ['auto', 'mcp', 'opendatasoft', 'ckan', 'wfs', 'wms',
                                                                        'wmts', 'stac', 'xyz', 'geocoder', 'overpass'],
                                               'default': 'auto'},
                                      'title': {'type': 'string', 'maxLength': 100, 'default': ''}},
                       'required': ['address'], 'additionalProperties': False}},
            "required": ["target"], "additionalProperties": False},
        read_only=True, chat_only=True),
    ToolSpec(
        name=ASK_USER, title="Ask the user",
        description=("Ask the user questions with choices to click, answered in this turn: for a "
                     "decision that is theirs and changes what you do, never for what a reading tool says nor as a "
                     "confirmation (an answer authorizes nothing). Recommended option first, its label ending "
                     "\" (Recommended)\"; the panel adds \"Other\". Declined: say what you would have "
                     "done and stop, or go on with what needs no answer."),
        input_schema={"type": "object", "properties": {
            "questions": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
                "type": "object", "properties": {
                    "question": {"type": "string", "minLength": 1, "maxLength": 300,
                                 "description": "In the language of the user"},
                    "header": {"type": "string", "minLength": 1, "maxLength": 12,
                               "description": "A chip: Roads, Look"},
                    "multi_select": {"type": "boolean", "default": False},
                    "options": {"type": "array", "minItems": 2, "maxItems": 4, "items": {
                        "type": "object", "properties": {
                            "label": {"type": "string", "minLength": 1, "maxLength": 74},  # 60 and its mark
                            "description": {"type": "string", "maxLength": 200}},
                        "required": ["label"], "additionalProperties": False}}},
                "required": ["question", "header", "options"], "additionalProperties": False}}},
            "required": ["questions"], "additionalProperties": False},
        read_only=True, chat_only=True),
    # The options of the agent itself (2026-11-16, core/agent/agent_options.py): what it reaches, read; turned off
    # (that only narrows it) like any other change of the project: run alone from the standard level, asked at the
    # careful one, refused at the advisor one (core/agent/permissions.py: class "project", as set_layer_options);
    # turned on once the user says yes, at every level.
    ToolSpec(
        AGENT_OPTIONS,
        "Read sources, including disabled ones: id, title, group, kind, origin, description, on. Bundled descriptions "
        "explain coverage and use. Reads no source; enables nothing.",
        {"type": "object", "properties": {}, "additionalProperties": False},
        title="Read the options of the agent", read_only=True, chat_only=True),
    ToolSpec(
        TURN_OFF_OPTIONS,
        "Untick sources or MCP connectors (their ids from agent_options), when the user asks. Applies after this "
        "request: the next one runs without their tools. Returns turned_off and already.",
        {"type": "object", "properties": {
            "sources": {"type": "array", "items": {"type": "string", "maxLength": 200}, "maxItems": 100}},
         "required": ["sources"], "additionalProperties": False},
        # destructive: its settings are kept beyond the project, and Undo does not tick a source again (28/12/2026)
        title="Turn options of the agent off", destructive=True, chat_only=True),
    ToolSpec(
        TURN_ON_OPTIONS,
        "Tick sources or MCP connectors (their ids from agent_options). Propose a suitable disabled source when the "
        "task needs it. The user is asked first; respect a refusal. It applies after this request. Never the consent "
        "to send data: it is the user's, in the agent settings. Returns turned_on and already.",
        {"type": "object", "properties": {
            "sources": {"type": "array", "items": {"type": "string", "maxLength": 200}, "maxItems": 100}},
         "required": ["sources"], "additionalProperties": False},
        # destructive: confirmed by the user like a change of this machine (a setting kept beyond the project)
        title="Turn options of the agent on", destructive=True, chat_only=True),
)


DESCRIBE_SETTINGS = "describe_settings"
GET_SETTING = "get_setting"
CHANGE_SETTINGS = "change_settings"
DIAGNOSE_PERFORMANCE = "diagnose_performance"
EXPORT_SETTINGS_PROFILE = "export_settings_profile"
APPLY_SETTINGS_PROFILE = "apply_settings_profile"
_PROFILE_NAME = {"type": "string", "minLength": 1, "maxLength": 60,
                 "description": "Name of the profile: letters, digits, spaces, dots, dashes, underscores"}
_SETTING_PATH = {"type": "string", "minLength": 1, "maxLength": 200,
                 "description": "Path of the setting, e.g. APP.OPTIONS.QUERY_CACHE.enabled (or its last parts)"}
# The settings of FilterMate itself (config.json), read in the plugin.
SETTINGS_TOOLS = (
    ToolSpec(
        name=DESCRIBE_SETTINGS, title="Find settings of FilterMate",
        description=("Find the settings of FilterMate itself (its configuration: interface, language, theme, "
                     "performance, timeouts, caches, raster and point cloud options), with their value, default, "
                     "choices or bounds and what they do. Without arguments: the sections. With query (English words "
                     "of the setting: theme, timeout, cache, language...) or section: the settings found. It reads, "
                     "it changes nothing. Use it when the user asks what a setting does, how FilterMate is set up, or "
                     "how to make it faster or look otherwise; never guess a setting. The settings of the agent "
                     "(model, autonomy, tools) are not here: they are in its own settings dialog. Returns "
                     "sections, or settings (path, value, description, default when changed, choices, min, max) and "
                     "matched."),
        input_schema={"type": "object", "properties": {
            "query": {"type": "string", "maxLength": 200, "description": "Words of the setting, in English"},
            "section": {"type": "string", "maxLength": 200,
                        "description": "Section path (APP.OPTIONS.QUERY_CACHE), name (QUERY_CACHE) or title (Interface)"},
            "changed_only": {"type": "boolean", "default": False,
                             "description": "Only the settings whose value differs from the default"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 60, "default": 25}},
            "additionalProperties": False},
        read_only=True, idempotent=True),
    ToolSpec(
        name=GET_SETTING, title="Read one setting of FilterMate",
        description=("Read one setting of FilterMate by its path (from describe_settings): its value, default, "
                     "choices or bounds, what it does, where it is in the configuration tree (where) and whether the "
                     "user changed it. A name, local paths and folders are only said set or empty. Returns path, "
                     "value, description, where, changed, and default, choices, min, max, section when they apply."),
        input_schema={"type": "object", "properties": {"path": _SETTING_PATH},
                      "required": ["path"], "additionalProperties": False},
        read_only=True, idempotent=True),
    ToolSpec(
        name=CHANGE_SETTINGS, title="Change settings of FilterMate",
        description=("Change settings of FilterMate itself (from describe_settings), all or none: each value is "
                     "checked against the choices or bounds of its setting. The user sees each setting before and "
                     "after and says yes first (in the chat, a card in the thread: the answer is then proposed and "
                     "the next request says what they chose), including in Auto mode. "
                     "Undone with the turn. Propose a change when requested or needed for the user's task; read the setting first "
                     "and say what it changes. The settings of the agent (APP.OPTIONS.AGENT), a name and local paths "
                     "are refused: tell the user where they are. Returns changed (path, before, after, effect: now, "
                     "next use or after restarting QGIS) and unchanged (already set)."),
        input_schema={"type": "object", "properties": {
            "changes": {"type": "array", "minItems": 1, "maxItems": 10, "items": {
                "type": "object", "properties": {
                    "path": _SETTING_PATH,
                    "value": {"type": ["string", "number", "boolean"],
                              "description": "New value, of the type of the setting (one of its choices when it has)"}},
                "required": ["path", "value"], "additionalProperties": False}},
            "reason": {"type": "string", "minLength": 1, "maxLength": 300,
                       "description": "Why, in one sentence the user reads before saying yes"}},
            "required": ["changes", "reason"], "additionalProperties": False}),
    ToolSpec(
        name=DIAGNOSE_PERFORMANCE, title="Read the timings of FilterMate",
        description=("Read the timings FilterMate logged (its log file on this machine): by operation (count, median, "
                     "max, last, in ms) and the slowest ones with their layer, and how many timeouts and errors were "
                     "logged. cascade_filter is a whole filter in the background, layer_filter one layer of it, "
                     "apply_subset_layer and set_subset the main thread (QGIS frozen meanwhile). Use it when the user "
                     "says FilterMate is slow, before proposing a setting. It reads, it changes nothing. Returns "
                     "timings, operations, slowest, timeouts_logged, errors_logged, log_from, log_to."),
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        read_only=True, idempotent=True),
    ToolSpec(
        name=EXPORT_SETTINGS_PROFILE, title="Save the settings of FilterMate as a profile",
        description=("Write the settings of FilterMate the user changed from their default as a profile, a small "
                     "JSON file to share with a team, in the folder profiles of the export folder. Never the settings "
                     "of the agent, a name, a path, a key or an account. Asked like a file (Auto "
                     "writes it alone). An existing profile is replaced only with replace true, once the user agreed. "
                     "Returns file, name and settings (how many)."),
        input_schema={"type": "object", "properties": {
            "name": _PROFILE_NAME,
            "replace": {"type": "boolean", "default": False,
                        "description": "Replace a profile of that name; only once the user agreed"}},
            "required": ["name"], "additionalProperties": False},
        destructive=True),
    ToolSpec(
        name=APPLY_SETTINGS_PROFILE, title="Apply a profile of settings",
        description=("Apply a profile of settings of FilterMate by its name, from the folder profiles of the export "
                     "folder (a profile from a colleague is copied there first). Each setting is checked as with "
                     "change_settings and the user sees each one before and after; 40 changes at most. What the "
                     "profile may not set (the settings of the agent, a name, a path, an unknown setting, a value out "
                     "of bounds) is left out and listed. Returns changed, unchanged and left_out, or proposed when "
                     "the user decides in the thread."),
        input_schema={"type": "object", "properties": {"name": _PROFILE_NAME},
                      "required": ["name"], "additionalProperties": False}),
)

LOAD_SKILL = "load_skill"
# Token diet, lot 1: a request carries the core of the tools (core/agent/families.py); use_tools adds the others the
# instructions list in their index (core/agent/tool_index.py). Offered by the chat when that option is on.
USE_TOOLS = "use_tools"
MAX_USE_TOOLS = 20
USE_TOOLS_TOOL = ToolSpec(
    USE_TOOLS,
    "Add tools of the index, from the next turn on, all the request needs in one call. A task of several steps: "
    "load_skill.",
    {"type": "object", "properties": {"names": {"type": "array", "items": {"type": "string", "maxLength": 100},
                                                "minItems": 1, "maxItems": MAX_USE_TOOLS}},
     "required": ["names"], "additionalProperties": False},
    title="Add tools", read_only=True, chat_only=True, summary="Add tools of this index to the request")


# Instructions for one kind of task, sent when the task comes rather than with every request (skills/<name>/, read by
# core/agent/skills.py).
def skill_tool(offered: Optional[set] = None, approved: Optional[Approved] = None,
               connectors: Sequence[Tuple[str, str]] = (), with_skills: bool = True,
               declined: Optional[Approved] = None) -> ToolSpec:
    """load_skill, listing the skills whose required tools are among ``offered`` (the pyqgis skill:
    the expert mode). ``approved`` tells which skills from elsewhere the user allowed, ``declined`` which they said no
    to: the others are named, and none of their words is in the description (core/agent/skills.skill_list).

    ``connectors``: pairs ``(entry name, line)`` of the MCP connectors the user enabled (core/agent/connectors.py),
    listed after the skills. ``with_skills`` False: the connectors alone."""
    names = list(skill_names(offered)) if with_skills else []
    listed = "; ".join(f"{name}: {line}" for name, line in connectors)
    if with_skills:
        description = ("Load the instructions of a task of several steps, once per task, before doing it, and follow "
                       "them; its tools come with it. Skills: "
                       + skill_list(offered, approved, declined) + ".")
        if connectors:
            description += (" Connectors the user enabled, loaded the same way when the request needs their data (the "
                            "user is asked the first time; their tools come from the next turn on): " + listed + ".")
    else:  # no skill can be loaded here: a description that promised some had the model try their names
        description = ("Load an external connector the user enabled, when the request needs its data: the user is asked "
                       "the first time, and its tools come from the next turn on. Connectors: " + listed + ".")
    names += [name for name, _ in connectors]
    return ToolSpec(
        name=LOAD_SKILL, title="Load the instructions of a task", description=description,
        input_schema={"type": "object", "properties": {"name": {"type": "string", "enum": names}},
                      "required": ["name"], "additionalProperties": False},
        read_only=True, idempotent=True)


def with_skill_tool(tools, offered: Optional[set] = None, approved: Optional[Approved] = None,
                    declined: Optional[Approved] = None) -> List[ToolSpec]:
    """``tools`` with load_skill as ``skill_tool`` makes it, or without it when it would list no skill (skills/ missing
    or unreadable): some providers refuse an empty enum, and the whole request with it (2026-11-13)."""
    listed = skill_tool(offered, approved, declined=declined)
    if not listed.input_schema["properties"]["name"]["enum"]:
        return [tool for tool in tools if tool.name != LOAD_SKILL]
    return [listed if tool.name == LOAD_SKILL else tool for tool in tools]


SKILL_TOOLS = (skill_tool(),)


def chat_tools(path: Optional[Path] = None, *, chat_descriptions: bool = True) -> Tuple[ToolSpec, ...]:
    """The tools of the chat. ``chat_descriptions``: False for a recipe played again, which reads the catalogue as it is."""
    from .tool_index import SUMMARIES
    tools = (tuple(_for_chat(tool, chat_descriptions=chat_descriptions)
                   for tool in load_catalog(path)) + SETTINGS_TOOLS
             + SKILL_TOOLS + CHAT_ONLY)
    offered = with_skill_tool(tools, {tool.name for tool in tools})
    return tuple(replace(tool, summary=SUMMARIES.get(tool.name, tool.summary)) for tool in offered)


# The families of the chat tools (S4): six groups the Tools tab and the cards read instead of a flat list of
# seventy. Assigned by name, by what the tool mainly does: a network lookup that creates a layer is data
# (it ends on the map like add_layer), a pure lookup is outside; the settings of FilterMate live outside QGIS
# files and project, with the network and the code. Unknown tools (a connector ``mcp_*``, a tool added since)
# fall outside too: cautiously grouped, as ``asked_alone`` cautiously asks them alone.
FAMILY_READ = "read"
FAMILY_FILTER = "filter"
FAMILY_STYLE = "style"
FAMILY_DATA = "data"
FAMILY_LAYOUT = "layout"
FAMILY_OUTSIDE = "outside"
TOOL_FAMILIES = (FAMILY_READ, FAMILY_FILTER, FAMILY_STYLE, FAMILY_DATA, FAMILY_LAYOUT, FAMILY_OUTSIDE)

FAMILY_TITLES = {
    FAMILY_READ: "Read",
    FAMILY_FILTER: "Filter",
    FAMILY_STYLE: "Style",
    FAMILY_DATA: "Layers and data",
    FAMILY_LAYOUT: "Layouts and charts",
    FAMILY_OUTSIDE: "Outside QGIS",
}

_FAMILY_OF = {}
for _name in ("list_layers", "filter_state", "list_favorites", "describe_layer", "field_values", "layer_statistics",
              "sample_features", "identify_at", "map_context", "find_algorithms", "describe_algorithm",
              'diagnose_processing', 'processing_catalogue', 'propose_processing', 'propose_processing_chain',
              'propose_service_area', PROPOSE_PROCESSING_MAP, 'processing_history',
              "layer_options", "export_options", "describe_layout", "suggest_crs", "list_style_presets", 'qgis_capabilities',
              "list_palettes", "list_database_tables", "view_map"):
    _FAMILY_OF[_name] = FAMILY_READ
for _name in ("preview_filter", "apply_filter", "cross_filter", "geometry_filter",
              "point_cloud_filter", "clear_filters", "apply_favorite", "save_favorite", "set_exploring",
              "set_layer_options", "zoom_to", "select_features", "set_layers_visibility", "undo_agent_step",
              "ask_user"):
    _FAMILY_OF[_name] = FAMILY_FILTER
for _name in ("set_layer_style", "set_labels", "apply_style_preset", "design_style", "make_cartogram",
              "create_widget", "remove_widget", "set_widget", "create_module", "set_module", "remove_module", "propose_panels",
              "split_module", "describe_module", "show_plan"):
    _FAMILY_OF[_name] = FAMILY_STYLE
for _name in ("update_features", "delete_features", "add_features", "add_field", "join_layers", "set_form",
              "relations", "group_layers", "rename_layer", "duplicate_layer", "local_copy", "remove_layers",
              "run_algorithm", "open_model", "contour_lines", "segment_objects", "similar_objects",
              "detect_objects", "add_layer",
              "add_service_layer", "add_basemap", "add_elevation", "add_population", "add_osm_features",
              "add_database_table", "export_layers", FILTER_AND_EXPORT_ZIP, "add_project_note", "remove_project_note", "save_recipe",
              "remove_recipe", "run_recipe", "bookmark", "map_theme", "set_project_crs", "flash_features", "set_active_layer",
              "show_message", "set_export_options", 'control_qgis'):
    _FAMILY_OF[_name] = FAMILY_DATA
for _name in ("create_layout", "export_layout", "edit_layout", "set_atlas", "open_layout", "preview_atlas",
              "add_chart_to_layout", "show_chart", "export_chart", "show_infographic", "export_infographic"):
    _FAMILY_OF[_name] = FAMILY_LAYOUT
for _name in ("search_open_data", SEARCH_DATASETS, CHECK_DATASET_FILE, "search_imagery", "find_place", "run_pyqgis", "show_code", "run_chart_code",
              "load_skill", PROPOSE_SKILL, "change_settings", "apply_settings_profile", "turn_on_agent_options", "describe_settings",
              "get_setting", "diagnose_performance", "export_settings_profile", "show_settings_link",
              "agent_options", "turn_off_agent_options"):
    _FAMILY_OF[_name] = FAMILY_OUTSIDE
del _name


def family_of(name: str) -> str:
    """The family of a tool (one of ``TOOL_FAMILIES``); connectors and unknown tools fall outside."""
    text = str(name or "")
    if text.startswith("mcp_"):
        return FAMILY_OUTSIDE
    return _FAMILY_OF.get(text, FAMILY_OUTSIDE)


def family_title(family: str) -> str:
    """The English title of a family, for the Tools tab and the cards."""
    return FAMILY_TITLES.get(str(family or ""), str(family or FAMILY_OUTSIDE))


# The tools whose catalog title puzzles users, shown with plainer words in the Tools tab and the cards (S4).
# Keys are tool names, values the display titles (English source, translated where shown).
TOOL_DISPLAY_NAMES = {
    "set_exploring": "Linked preview",
    "cross_filter": "Cross-layer filter",
    "local_copy": "Local copy (detaches from the service)",
    "segment_objects": "AI object selection",
    "similar_objects": "Similar objects (AI)",
    "detect_objects": "Objects by class (AI)",
    "set_layer_options": "Layer panel options",
}


def display_title(name: str, title: str = "") -> str:
    """The title of a tool as the user reads it: the plainer words when it has some, else its catalog title."""
    return TOOL_DISPLAY_NAMES.get(str(name or ""), title or str(name or ""))
