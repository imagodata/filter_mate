# -*- coding: utf-8 -*-
"""Connects the AGENT section to the conversation: settings, account, tools, undo."""
from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Union
from urllib.parse import urlsplit

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, QObject, QTimer
from qgis.PyQt.QtWidgets import QDialog, QInputDialog, QLineEdit

from ...adapters.agent.qt_transport import QtTransport
from ...core.agent.skill_commands import requested_skill
from ...infrastructure.wording import REDO_KEYS, UNDO_KEYS, keys_said, labelled
from ...adapters.agent.settings import (
    CLOUD_PRESET, AgentSettings, KeyStoreError, load_settings, provider_config, read_key, save_settings, target_of,
    read_posture, write_posture, read_designer_mode, write_designer_mode,
)
from ...adapters.agent import conversation_store, request_log_store, session_store, transcript_store
from ...adapters.agent.memory_store import change_memory, memory_path, project_sources, read_memory, source_signature
from ...adapters.agent.project_notes_store import read_notes, write_notes
from ...adapters.agent.account_gate import recipes_refusal
from ...adapters.agent.recipes_store import approve_live, live_approved, read_recipes, write_recipes
from ...adapters.agent import plugin_settings
from ...adapters.agent.plugin_settings import settings_handlers
from ...adapters.agent.bounded_http import CHAT as CHAT_WAITS, abort_active, on_abort, owned_by
from ...adapters.agent.mcp_connection import McpConnection
from ...adapters.agent.turn_checkpoint import TurnCheckpoint
try:
    from ...filtermate_core.domain.filter_options import COMBINE_OPERATORS
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.filter_options import COMBINE_OPERATORS
from ...core.domain.history_timeline import KIND_AGENT, card_target, changes_map
from ...core.agent.chat_setup import (
    BASEMAP_TOOL, COPY_TOOL, ELEVATION_TOOL, IMAGERY_TOOL, OPEN_DATA_TOOL, OSM_TOOL, PLACE_TOOL, POPULATION_TOOL,
    SERVICE_TOOL, VALUES_TOOLS, chat_instructions, stable_order,
)
from ...core.agent.call_words import SEPARATOR as WORDS_SEPARATOR, named_arguments, plain_number
from ...core.agent.families import CORE
from ...core.agent.chat_engine import OUTCOME_CANCELLED, OUTCOME_DONE, OUTCOME_FAILED, OUTCOME_STOPPED, ChatEngine, ChatOutcome
from ...core.agent.connectors import PREFIX as CONNECTOR_PREFIX, ConnectorLoader, connector_entries, shown_title
from ...core.agent.mcp_client import McpError
from ...core.agent.shown_text import NO_UNDO_POINT, one_line
from ...core.agent.basemaps import shown as basemap_shown
from ...core.agent.elevation import known as elevation_known
from ...core.agent.osm import SERVERS as OVERPASS_SERVERS
from ...core.agent.population import known as population_known
from ...core.agent.open_data import (
    FILE_CATALOGUE_KINDS, KIND_DATABASE, KIND_ELEVATION, KIND_GEOCODER, KIND_OVERPASS, KIND_POPULATION, KIND_STAC,
    KIND_XYZ, NO_DATA_KINDS, NO_FILE_KINDS,
    MAX_SOURCE, SERVICE_KINDS, display_source, geographic_bounds,
    parse_extra_domains,
)
from ...core.agent.work_area import parse_area
from ...core.agent.sites import host_of, site_of, sites_of_layers
from ...core.agent.sources import (
    KIND_MCP, KIND_WEB_SEARCH, ORIGIN_COMMUNITY, ORIGIN_LOCAL, ORIGIN_OFFICIAL, all_sources, custom_from_json, enabled,
    database_sources, model_name, platform_aliases, platform_domains, platform_name,
)
from ...core.agent.modes import ACT, mode_or_default
from ...core.agent import map_advice, undo_report
from ...core.agent.postures import ACT as POSTURE_ACT
from ...core.agent.postures import (
    AUTO, PROPOSE, RESPOND, as_posture, posture_level, posture_note, posture_or_default, posture_to_mode,
)
from ...core.agent.permissions import (
    ADVISOR, AGENT_OWN, ASK, AUTONOMOUS, BUFFER, LOCAL, MAX_ASKED_TOGETHER, OUTSIDE, PROJECT, PROTECTED, REFUSE,
    RULE_NEVER, RUN, STANDARD, TURNED_OFF, PermissionPolicy,
    ANSWER_ALWAYS, ANSWER_REST, KEY_BOUND_TOOLS, asked_alone, grant_key, https_host, risk_of, standing_key,
)
from ...adapters.agent.protected_layers import ProjectProtection, read_ids as read_protected, write_ids as write_protected
from ...core.agent.recipes import (
    MAX_LABEL as RECIPE_MAX_LABEL, MAX_NAME as RECIPE_MAX_NAME, RecipeError, find as find_recipe, followed_sources, live_problem, made_layers,
    missing_layer,
    pair_made, plain as recipe_plain, recipes_block, remap as recipe_remap, saved as recipe_saved,
    stale_reference, steps_of as recipe_steps, summary as recipe_summary, with_live, without as recipe_without,
)
from ...core.agent.messages import (
    ERROR_AUTH, ERROR_QUOTA, ROLE_ASSISTANT, ProviderError, ToolCallPart, ToolResultPart,
)
from ...core.agent.cloud_usage import AUTOMATIC_MODEL, WARNED
from ...core.agent.providers.effort import LEVELS as EFFORT_LEVELS
from ...core.agent.providers import create_provider
from ...adapters.agent.settings import (
    account_first_payment, account_state, account_units, chooses_model, effort_choices, models_offered, offers_are_full,
    offers_automatic, offers_more_power, output_limit, read_effort, sales_are_closed, write_effort,
)
from ...core.agent.conversations import shown_path
from ...core.agent.providers.base import without_credentials
from ...core.agent.providers.filtermate_cloud import MAX_IMAGE_CHARS
from ...core.agent.project_summary import MAX_LAYERS, project_state, project_summary, project_update
from ...core.agent.request_context import (
    ContextMemory, ContextParts, compose, decided_part, modules_part, protected_part,
)
from ...core.agent.messages import request_usage
from ...core.agent.session import (
    CHAT_HISTORY_CHARS, REASON_NO_ANSWER, REASON_REFUSED, REASON_TRUNCATED, REASON_TURN_LIMIT, AgentLimits, AgentSession,
)
from ...core.agent.memory import (
    ADD as MEMORY_ADD, DECLINE as MEMORY_DECLINE, DECLINED as MEMORY_DECLINED, EXPECT as MEMORY_EXPECT, FULL as MEMORY_FULL,
    KEPT as MEMORY_KEPT, REMOVE as MEMORY_REMOVE, RESTORE as MEMORY_RESTORE, SCOPE_SOURCE, SCOPE_USER,
    UNDECLINE as MEMORY_UNDECLINE, UnreadableMemory, chosen as memory_chosen, memory_block, note_of, proposal_problem,
)
from ...core.agent.code_checks import (
    KINDS as CODE_KINDS, MAX_CODE, NAME_PATTERN as CODE_NAME, code_problem, model_outline, reserved_name,
)
from ...core.agent.project_notes import added as note_added, notes_block, removed as note_removed
from ...core.agent.questions import Option, Question, answers_payload, parse_questions
from ...core.agent.tool_catalog import (
    ADD_NOTE, ADD_TABLE, ASK_USER, CHART_TO_LAYOUT, CHECK_DATASET_FILE, CREATE_WIDGET, EXPORT_CHART, FILTER_AND_EXPORT_ZIP,
    PROPOSE_PROCESSING_MAP, RUN_CHART_CODE, SEARCH_DATASETS, SHOW_CHART,
    LIST_TABLES, REMOVE_NOTE, REMOVE_RECIPE, REMOVE_WIDGET, RUN_PYTHON, RUN_RECIPE, SAVE_RECIPE, SHOW_CODE,
    DESCRIBE_MODULE,
    PROPOSE_PANELS, PROPOSE_SKILL, SHOW_PLAN,
    UNDO_AGENT_STEP, LOAD_SKILL, USE_TOOLS, VIEW_MAP, chat_tools, skill_tool, with_skill_tool,
    AGENT_OPTIONS, TURN_OFF_OPTIONS, TURN_ON_OPTIONS, SHOW_SETTINGS_LINK, DISABLED_TOOLS,
)
try:
    from ...filtermate_core.domain.layer_kind import LayerKind
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_kind import LayerKind
from ...core.agent.tool_executor import MAX_SKILL_RESULT_CHARS, ToolExecutor, ToolFailure, bounded_json, connector_gate
from ...core.modules import split as panel_split
from ...core.agent.transcript import entry as transcript_entry, recap as transcript_recap
from ...core.agent.session_io import dump as session_dump, parse as session_parse, resumable as session_resumable
from ...filtermate_api.agent_tools import build_handlers
from ...filtermate_api.accessors import FilterRejected
from ...filtermate_api.config import _default_export_root
from ...filtermate_api.accessors.main_thread import QGISBusy
from ...filtermate_api.accessors.qgis import QGISFilterMateAccessor
from .agent_charts import AgentCharts, file_stem
from . import agent_card_texts as card_texts
from . import agent_skill_names
from ...adapters.agent import card_facts, layer_names
from ...adapters.agent.call_checks import CallChecks
from .agent_error_texts import ACCOUNT_TAB, CONNECT_TAB, MODEL_TAB, NEW, RETRY, SETTINGS, error_words, missing_words, retry_words
from .agent_cloud_cost import CloudCost
from .agent_look import LookTurn
from .history_tips import button_tip
from ..widgets.agent_panel import (
    ANSWER_CONVERSATION, ANSWER_NO, ANSWER_ONCE, MODEL_SUGGESTIONS, AgentPanel, AgentSettingsDialog, ask_code,
    ask_plain, ask_with_conversation, source_group_titles,
)

logger = logging.getLogger("FilterMate.agent")

# « Try it on this project » of the welcome asks for the card of the duos in any language: its words are read in French
# and English only (core/agent/preoffer.py)
WELCOME_RULES = ("dashboard_asked",)
# « Save this conversation as a skill… » of the library, the same way
SKILL_RULES = ("skill_save",)
# What on a layer changes the requests of the welcome: its selection, its filter, its source (a raster or a point cloud
# is filtered by a source cut for the purpose).
FACTS_SIGNALS = ("selectionChanged", "subsetStringChanged", "dataSourceChanged", "nameChanged", "updatedFields")

LIVE_DELAY_MS = 800  # a burst of saves (several layers, or the edits of a script) runs a live recipe once
LIVE_MAX_TRIES = 375  # while FilterMate or the chat works, or a target is edited: about five minutes, then the user is told

# What reads attribute values: not offered when the user chose not to share them.
# The skill whose tools bring into the project what a connector finds (add_layer, add_service_layer...).
DATA_SKILL = "open-data"
ADD_FOUND_NOTE = ("add_layer adds a file this connector finds, by its https URL (geojson or gpkg first; a raster with "
                  "kind raster), when the user enabled an open data platform; the user confirms.")
FIXED_IN_SETTINGS = (ERROR_AUTH, ERROR_QUOTA)
MAX_DETAIL_CHARS = 200
STEP_CHARS = 120  # a step of a turn in one line (the history, a recipe)
MAX_LISTED = 20
ARCHIVE_PAUSE = 1.0  # seconds without asking an archive that did not answer: what the user did waits for it once


def _aside_words() -> str:
    return _tr("What was said could not be saved in the History yet: another QGIS may be using it, or the disk may be "
               "full. It is kept aside and goes there as soon as it can. If the disk is full, make room before you close "
               "QGIS.")


def _deleted_words() -> str:
    return _tr("This conversation was deleted from another QGIS. A new one starts.")


def _tr(text: str) -> str:
    return QCoreApplication.translate("AgentChat", text)


def _split_words(message: str) -> str:
    """A title a split gives a panel (core/modules/split.py) in the words of the user, as the dock gives it."""
    return {
        panel_split.FIGURES_TITLE: QCoreApplication.translate("Modules", "{} · figures"),
        panel_split.NUMBERS_TITLE: QCoreApplication.translate("Modules", "{} · numbers"),
        panel_split.CHARTS_TITLE: QCoreApplication.translate("Modules", "{} · charts"),
        panel_split.VALUES_TITLE: QCoreApplication.translate("Modules", "{} · values"),
    }.get(message, message)


def _service_request_area_text(bbox, *, raster=False):
    label = (_tr("Requested raster area (EPSG:4326) · {}") if raster
             else _tr("Service request area (EPSG:4326) · {}"))
    return label.format(", ".join(map(str, bbox)))


def _with_recorded_run(handler):
    def run(arguments):
        from ...adapters.agent.processing_trace import for_layer
        from ...adapters.public_api.operations import resolve_layer
        from ...core.agent.processing_policy import processing_run_reference

        answer = handler(arguments)
        layer = resolve_layer(answer.get("layer_id") or arguments["layer"])
        if record := for_layer(layer):
            answer["processing_run"] = processing_run_reference(record)
        return answer

    return run


def _toolbox_names(algorithm_ids) -> List[str]:
    """How the toolbox shows each algorithm, "group / name" (the id when the registry cannot say)."""
    names = []
    for algorithm_id in algorithm_ids:
        try:
            from qgis.core import QgsApplication
            algorithm = QgsApplication.processingRegistry().algorithmById(algorithm_id)
            group, name = str(algorithm.group() or ""), str(algorithm.displayName() or "")
        except Exception:  # noqa: BLE001 - no registry, no algorithm: the id still names it
            names.append(algorithm_id)
            continue
        names.append(f"{group} / {name}" if group and name else name or algorithm_id)
    return names


def _agent_script(algorithm_id: str) -> bool:
    """Whether running ``algorithm_id`` runs a script the agent wrote (adapters/public_api/processing_install.py),
    imported when a call is judged. What cannot be read raises: the policy asks it (core/agent/permissions.py)."""
    from ...adapters.public_api.processing_install import is_agent_script
    return is_agent_script(algorithm_id)


def _read_by_processing(path: str) -> bool:
    """Whether Processing would load the file at ``path`` without asking (processing_install.read_by_processing,
    which reads the folders of the Processing options even with the plugin turned off). Without QGIS no folder is
    read; a check that fails otherwise (Processing half loaded) counts as read."""
    try:
        from ...adapters.public_api.processing_install import read_by_processing
        return read_by_processing(path)
    except ImportError:
        return False
    except Exception:  # noqa: BLE001 - the safe side: the file goes elsewhere
        logger.debug("Agent: the folders Processing reads were not read", exc_info=True)
        return True


def _install_failure_words(exc: BaseException) -> str:
    """What the code card says of an Install that failed, in the user's language (the adapter's text stays in the
    log and for the model)."""
    reason = getattr(exc, "reason", "")
    details = getattr(exc, "details", None) or {}
    if reason == "no_folder":
        if details.get("kind") == "processing_script":
            return _tr("Not installed: no scripts folder read by Processing can be written. Choose one in the "
                       "Processing options.")
        return _tr("Not installed: no models folder read by Processing can be written. Choose one in the "
                   "Processing options.")
    if reason == "provider_missing" or isinstance(exc, ImportError):
        return _tr("Not installed: the Processing plugin is not loaded.")
    if reason in ("name_taken", "did_not_load"):
        if reason == "name_taken":
            text = _tr("Not installed: an algorithm named {} is already in the toolbox, from {}.").format(
                details.get("algorithm", ""), details.get("source", ""))
        else:
            text = _tr("Not installed: QGIS could not load {}.").format(details.get("file", ""))
            if details.get("why"):
                text += " " + _tr("QGIS said: {}").format(details["why"])
        return text + " " + (_tr("The file was removed and the previous one put back.") if details.get("restored")
                             else _tr("The file was removed."))
    if isinstance(exc, OSError):
        return _tr("Not installed: the file could not be written ({}).").format(exc.strerror or exc)
    return _tr("Not installed: {}").format(exc)


def _style_of(digest, layer) -> str:
    """How a layer is drawn, in a few words; "" when it cannot be read: one odd layer must not cost the request its
    state of the project."""
    try:
        return digest(layer)
    except Exception:  # noqa: BLE001
        logger.debug("Agent: style of a layer not read", exc_info=True)
        return ""


# The tools after which the map may deserve a suggestion (``_offer_map_suggestions``): they bring a layer in or change
# how the layers are drawn or ordered.
MAP_CHANGING_TOOLS = frozenset({
    "add_layer", "add_service_layer", "add_basemap", "add_elevation", "add_population", "add_osm_features",
    "add_database_table", "contour_lines", "make_cartogram", "run_algorithm", "duplicate_layer", "local_copy",
    "set_layer_style", "design_style", "apply_style_preset", "group_layers", "set_layers_visibility", "map_theme",
    "remove_layers"})
PLACE_TOOLS = (SERVICE_TOOL, OSM_TOOL, ELEVATION_TOOL, POPULATION_TOOL)
"""The tools that add a layer for a place: the map is zoomed on it once the layer is there (``_showing_place``)."""
MAX_SUGGESTED_NAME = 60  # characters of a layer name in a button or in the request it sends


def destination_text(model: str, automatic: bool = False, answered: str = "") -> str:
    """Where the requests go, short, as the mockup heads the section: ``FilterMate Cloud · haiku-5-5``.

    ``automatic``: the service chooses the model, and ``answered`` is the one that answered, "" before any answer."""
    def short(name):
        return name[len("claude-"):] if name.startswith("claude-") else name
    names = [QCoreApplication.translate("AgentPanel", "Automatic"), short(answered)] if automatic else [short(model)]
    return " · ".join(["FilterMate Cloud"] + [name for name in names if name])


def model_why_text(why: str) -> str:
    """Why the service chose the model that answered (``cloud_usage.MODEL_REASONS``), in one sentence; "" without a
    reason."""
    if why == "simple":
        return _tr("This request needs no more than the smaller model.")
    if why in ("skill", "tool"):
        return _tr("This request uses a skill or a tool that asks for the larger model.")
    if why == "level":
        return _tr("The reasoning effort you chose decides the model.")
    if why == "more":
        return _tr("You asked for more power for this request.")
    if why == "stuck":
        return _tr("The smaller model kept failing: the larger one took over.")
    if why in ("balance", "budget"):
        return _tr("The units left, or the budget of the service for this month, do not cover the larger model.")
    return ""


def agent_enabled(config_data) -> bool:
    """``APP.OPTIONS.AGENT.enabled``; on when the section is absent, as in the default configuration."""
    try:
        from ...config.config import _get_option_value
        section = config_data.get("APP", {}).get("OPTIONS", {}).get("AGENT", {})
        return _get_option_value(section.get("enabled"), True) is True
    except Exception:
        logger.debug("AGENT option unreadable", exc_info=True)
        return False


def preferred_source() -> str:
    """``APP.OPTIONS.SOURCES.preferred_source``: where the agent goes first for data OpenStreetMap and the IGN both hold
    (``osm`` by default, ``official``, ``ask``)."""
    try:
        from ...config.config import ENV_VARS
        from ...core.agent.system_prompt import source_preference
        return source_preference(ENV_VARS.get("CONFIG_DATA", {}).get("APP", {}).get("OPTIONS", {})
                                 .get("SOURCES", {}).get("preferred_source"))
    except Exception:
        logger.debug("SOURCES option unreadable", exc_info=True)
        return "osm"


def qgis_databases():
    """The PostgreSQL connections of QGIS, as sources the user can tick; none when they cannot be read."""
    try:
        from ...adapters.public_api.database_tables import connections
        return database_sources(connections())
    except Exception:
        logger.debug("Agent: database connections not read", exc_info=True)
        return ()


def _layer_sites() -> set:
    """The web sites the layers of the open project are read from, or were copied from (core/agent/sites.py)."""
    from qgis.core import QgsProject
    from ...adapters.agent.source_metadata import served_from
    return sites_of_layers((layer.providerType(), layer.source(), served_from(layer))
                           for layer in QgsProject.instance().mapLayers().values())


def _hold_to_known_sites(policy, handlers, data_sources, configured) -> None:
    """Give ``policy`` the sites of every source ticked, and hold add_layer to the known ones in Auto."""
    addresses = [source.address for source in data_sources] + list(configured)
    policy.known_sites = frozenset(filter(None, (
        host_of(address if "://" in address else "https://" + address) for address in addresses)))
    if "add_layer" in handlers:
        handlers["add_layer"] = policy.held_to_known_sites(handlers["add_layer"])


def _holds_web_service_layers() -> bool:
    """Whether the project holds a layer of a web service, or its local copy: what local_copy acts on."""
    try:
        from qgis.core import QgsProject
        from ...adapters.qgis.stream_copy import can_copy, is_local_copy
        return any(can_copy(layer) or is_local_copy(layer) for layer in QgsProject.instance().mapLayers().values())
    except Exception:
        return False


def _own_skills() -> tuple:
    """What tells the skills of the user apart, as last read: a conversation lists them as they were when it was made."""
    from ...core.agent import skills
    return tuple(sorted(skills.fingerprint(skill) for skill in skills.EXTRA.values()))


class AgentChatController(QObject):
    """One panel and its conversation. Also the listener of the conversation."""

    def __init__(self, add_page, plugin, parent_widget=None, ask_user=None, ask_choice=None, ask_name=None) -> None:
        super().__init__(parent_widget)
        self._plugin = plugin
        # The name of a recipe; a test answers it without a dialog.
        self._ask_name = ask_name or (lambda title, text, default: self._name_dialog(parent_widget, title, text, default))
        # The calls of the request under way, and the steps of the last request that changed something: a recipe.
        self._request_calls = []
        self._request_panel = {}  # what the tools of the custom panels keep for the request (ModuleTools.turn)
        self._exploring_offered = False  # the button that opens EXPLORING was put in the thread for this request
        self._joined_skills = set()  # the skills a request joined by its words in this conversation
        self._tuning_offered = set()  # the layers whose threshold the model was told to offer to tune, this conversation
        self._layers_before = ()  # the layer ids of the project when the tool under way started
        self._last_steps, self._last_steps_request = [], ""
        self._replaying = False
        self._replay_stop = False
        # The recipe a request asked the agent to run (run_recipe): (generation of the conversation, recipe id), run
        # as a turn of its own once that request ended well; forgotten when it fails or stops, or the conversation or
        # the project changes first.
        self._recipe_after = None
        self._live_refused = False  # a live recipe that waits for an account was said (_run_live)
        # Live recipes: the source layers followed (layer id -> (layer, slot)), the ones saved since the last run, and
        # a timer that lets a burst of saves end, and waits while something else works.
        self._live_sources = {}
        self._live_pending = set()
        self._live_tries = 0
        self._live_timer = QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.setInterval(LIVE_DELAY_MS)
        self._live_timer.timeout.connect(self._run_live)
        # The questions of the permissions are cards of the thread during a turn of the chat (2026-11-24), dialogs
        # otherwise (the panel is out of view, nothing runs): see _ask_in_thread.
        self._dismiss_permission = None
        self._ask_user = ask_user or self._ask_yes_no
        if ask_choice is None:  # a yes / no given alone answers the questions with three answers too
            ask_choice = ((lambda title, text: ANSWER_ONCE if self._ask_user(title, text) else ANSWER_NO) if ask_user
                          else self._ask_three)
        self._ask_choice = ask_choice
        # The level of the settings, and what the user allowed for the conversation under way.
        # The layers the user protected in the open project: refused to the chat and the recipes.
        self._protection = ProjectProtection()
        self._policy = PermissionPolicy(posture_level(posture_or_default(read_posture())), protector=self._protection,
                                        rules=load_settings().rules)
        self._policy.standing = self._standing_of(load_settings())  # the chat only: recipes read none
        self._policy.agent_script = _agent_script  # each run of a script the agent wrote is asked
        self._policy.replaces_file = self._replaces_file  # and each export over a file it did not write
        self._policy.layer_sites = _layer_sites  # in Auto, the sites it may send an address to without asking
        # Code is read in a dialog of its own; a test that answers the questions gets it in the text.
        self._ask_code = ((lambda title, text, code: ask_code(parent_widget, title, text, code)) if ask_user is None
                          else (lambda title, text, code: ask_user(title, text + "\n\n" + code)))
        self._parent_widget = parent_widget
        self._engine: Optional[ChatEngine] = None
        # The request or recipe under way belongs to a conversation left (another project): what it still reports
        # is not shown, and the engine is let go when it ends (_drop_engine).
        self._abandoned = False
        self._unloaded = False  # the plugin was turned off: its panel is gone, or about to go (_leave_panel)
        self._checkpoint = TurnCheckpoint()
        self._links = []  # what the buttons of show_settings_link do, kept alive with the thread
        # A change of the settings is proposed in the thread (SettingsCard) unless a test answers the questions.
        self._card_questions = ask_user is None
        self._settings_cards = []  # the cards of the thread, kept alive with it
        self._memory_cards = []
        self._memory_proposed = 0
        self._memory_request = 0
        self._memory_generation = 0
        from .setup_wizard import SetupWizard
        self._wizard = SetupWizard(self)  # the setup asked with cards, no model
        from .welcome_tour import WelcomeTour
        self._tour = WelcomeTour(self)  # how FilterMate works, told in the thread, no model
        self._settings_outcomes = []  # what the user chose on a card since the last request, told to the model
        manager = getattr(parent_widget, '_config_model_manager', None)
        self._settings_applier = manager.apply_settings if manager is not None else None
        plugin_settings.set_applier(self._settings_applier)
        self._checkpoint.describe = self.describe_call
        self._checkpoint.on_open = self._read_auto_pin
        self._auto_pin = None  # the map read when the turn under way began to change it, pinned at its end
        self._turn_cards = []  # (card, step of the turn under way): Compare on them once the turn is recorded
        self._action_cards = []  # (card, its line of the transcript): both say when its turn is undone
        self._starter_card = None  # the offer of three sources to start with, while it waits for an answer
        self._request_id = ""  # of the request of the user under way, or the last one (core/agent/request_kind.py)
        self._more_power = False  # ticked in the menu for the next request (_on_more_power_picked)
        self._took_tick = False  # the request under way, or the last one, took the tick with it
        self._queued_before_tick = ()  # the messages that waited already when it was ticked
        self._request_powers = {}  # request identifier -> whether it asked for it; none while the service took no call of it
        self._look = LookTurn(self)  # "look at the map, then propose": a click on the network mark (agent_look.py)
        self._last_request = ""
        self._request_rules = ()  # the rules of core/agent/preoffer.py the last request called for (_on_send)
        self._tools = {tool.name: tool for tool in chat_tools()}
        self._connector_labels = {}
        self._connectors: Optional[ConnectorLoader] = None  # of the conversation: what it loaded, the room left
        self._connectors_shown = set()  # the connectors whose loading is in the thread of this conversation
        self._building = False
        self._settings_open = False  # the settings dialog is open: nothing opens a second one (_build_engine)
        self._transcript = []
        self._seen = None  # project_state when the last answer ended
        self._state_sent = None  # project_state the last request told
        self._suggested = set()  # the keys of the map suggestions offered in this conversation (core/agent/map_advice.py)
        self._layers_before_request = set()
        # Changes of the sources or the model asked for during a request: applied when it ends.
        self._pending_options = []
        self._interface_handoffs = []
        # Token diet, lot 3: what the requests of this conversation sent already (core/agent/request_context.py).
        self._context_memory = ContextMemory()
        self._transcript_key = ""
        self._conversations = None  # the archive of the conversations, opened and asked through _ask_archive only
        self._archive_failed = 0.0
        self._aside = self._aside_told = False  # the archive did not take what was said last (_tell_aside)
        self._conversation_project, self._conversation_id, self._conversation_path = '', '', ''
        self._kept_session = ""  # what the model was told in this conversation, as it was kept last
        self._unread = False  # the archive did not answer when the project opened: it may have its conversation
        self._deleted = False  # another QGIS deleted this conversation: it is not written again
        self._said = False  # something was said since this conversation was shown (_record)
        self._answer = []
        self._header_label = None
        self.panel = AgentPanel(parent_widget)
        self._cloud_cost = CloudCost(self.panel)  # the cost of the last request and the units left (agent_cloud_cost.py)
        self._facts_layers = {}  # layer id -> layer whose selection or filter the requests of the welcome follow
        self.panel.facts_provider = self._read_welcome_facts
        # Layer references in answers and action cards reveal that exact layer in the QGIS tree.
        self.panel.thread.layer_names = self._linked_layer_names
        self.panel.thread.layer_references = self._linked_layers
        self.panel.mention_source = self._layers_in_tree_order
        self.panel.panel_source = self._panels_of_the_project
        self.panel.input.panel_written = self._panel_written
        self.panel.input.skill_rows = self._skill_command_rows
        self.panel.input.skill_family = agent_skill_names.family
        self.panel.input.skill_titled = lambda chosen: not isinstance(chosen, str) or bool(agent_skill_names.title(chosen))
        self.panel.layer_link_clicked.connect(self._on_layer_link)
        self.panel.refresh_examples()  # drawn for an unknown state in the panel: now for the project
        self.panel.activity_proposals = self._map_proposals  # the improvements of the map, in the menu of the mark
        self.panel.look_starter = self._start_look  # and a click on it, at rest, makes the agent look at the map
        self.panel.send_requested.connect(self._on_send)
        self.panel.queued_send_requested.connect(self._on_queued_send)
        self.panel.queued_push_requested.connect(self._on_queued_push)
        # One mode under the line, kept from one session to the next, says what a request may do
        # (core/agent/postures.py): Answer reads, Propose shows each change first, Act changes the project and brings
        # the data of the sources enabled, Auto asks little. It sets the legacy mode
        # (Ask, Plan, Act) and the level of the request together.
        self._posture = posture_or_default(read_posture())
        self._mode = posture_to_mode(self._posture)
        self._request_mode = self._mode
        self._request_posture = self._posture
        self.panel.set_mode(self._posture)
        self._designer_mode = read_designer_mode() is True
        self.panel.set_designer_mode(self._designer_mode)
        self.panel.mode_changed.connect(self._on_mode_changed)
        self.panel.posture_changed.connect(self._on_posture_changed)
        self.panel.effort_changed.connect(self._on_effort_changed)
        self.panel.push_requested.connect(self._on_push)
        self.panel.stop_requested.connect(self._on_stop)
        self.panel.undo_requested.connect(self._on_undo)
        self.panel.redo_requested.connect(self._on_redo)
        self.panel.history_requested.connect(self._show_history)
        self.panel.resend_requested.connect(self._on_resend)
        self.panel.history_clear_requested.connect(self._clear_request_log)
        self.panel.conversation_open_requested.connect(self._open_conversation)
        self.panel.conversation_delete_requested.connect(self._delete_conversation)
        self.panel.conversations_clear_requested.connect(self._delete_conversation)
        self.panel.step_undo_requested.connect(self._on_undo_to_step)
        self.panel.compare_requested.connect(self._on_compare)
        self.panel.card_compare_requested.connect(self._on_card_compare)
        self.panel.settings_requested.connect(self.open_settings)
        self.panel.processing_catalogue_requested.connect(self._open_processing_catalogue)
        self.panel.library_requested.connect(self._open_library)
        # Sources and model from the menu "⋯" (2026-11-16)
        self.panel.options_requested.connect(self._fill_options)
        self.panel.source_toggled.connect(self._on_source_toggled)
        self.panel.model_chosen.connect(self._on_model_chosen)
        self.panel.more_power_picked.connect(self._on_more_power_picked)
        self.panel.settings_tab_requested.connect(lambda tab: self.open_settings(tab=tab))
        self.panel.setup_requested.connect(self.start_setup)
        self._welcome_cloud = None  # « Try it on this project » (agent_welcome_cloud.py): nothing of it before a click
        self.panel.try_cloud_requested.connect(self.try_cloud)
        self.panel.cancel_cloud_requested.connect(lambda: self.welcome_cloud().cancel())
        self.panel.panels_requested.connect(self.build_by_hand)
        self.panel.tour_requested.connect(self.show_tour)
        self.panel.feedback_requested.connect(self._open_feedback)
        self.panel.shown.connect(self._on_panel_shown)
        self.panel.new_conversation_requested.connect(self.new_conversation)
        self._speech = None  # multimedia is optional and loaded only when dictation/settings are opened
        self.panel.microphone_requested.connect(lambda: self._speech_controller().toggle())
        self.panel.microphone_cancel_requested.connect(self._cancel_speech)
        self.panel.recipe_save_requested.connect(self._on_save_recipe)
        self.panel.recipe_run_requested.connect(self.run_recipe)
        self.panel.recipe_remove_requested.connect(self._on_remove_recipe)
        self.panel.recipe_live_toggled.connect(self._on_live_toggled)
        self._charts = AgentCharts(lambda: self.panel._dark(), self)  # the theme of the dock, as the thread draws it
        from .agent_outputs import AgentOutputsController
        self._outputs = AgentOutputsController(self)
        self._code_pending = None  # what show_code checked, drawn as a card when the tool ends (_show_code_card)
        self.panel.thread.on_code = self._code_of_answer  # Copy and Save as of a code block of an answer
        self._restore_transcript()
        self._refresh_history()
        trailer = add_page(self.panel)  # last: a failure before leaves the accordion untouched
        self._header_label = trailer if hasattr(trailer, "setText") else None
        self._refresh_ready()
        # Last: a controller that failed before is never shut down, and must not follow the project.
        QgsProject.instance().cleared.connect(self._on_project_cleared)
        QgsProject.instance().readProject.connect(self._on_project_read)
        QgsProject.instance().fileNameChanged.connect(self._on_file_name_changed)
        QgsProject.instance().layersAdded.connect(self._on_layers_changed)
        QgsProject.instance().layersRemoved.connect(self._on_layers_changed)
        self._follow_welcome_facts()
        self._charts.watch_layers()
        from .agent_data import AgentDataController
        self._data = AgentDataController(self)
        self.panel.save_project_requested.connect(self._data.save)

    # --- the requests of the welcome follow the project ---------------------------

    def _read_welcome_facts(self):
        """The state of QGIS and the project for the requests of the welcome (main thread; counts, no feature read)."""
        from ...adapters.qgis.project_facts import read_facts
        try:
            from qgis.utils import iface
            canvas = iface.mapCanvas() if iface is not None else None
        except (ImportError, AttributeError, RuntimeError):
            canvas = None
        return read_facts(active=self._active_layer(), canvas=canvas)

    @staticmethod
    def _panel_written(title, panel_id):
        """A panel chosen after "@", named as the menu of the panel names it (ModulesController.ask_agent): the tools of
        a panel come with the request by that name (core/agent/preoffer.py, ``panel_named``)."""
        from ...core.modules import agent_ask
        return agent_ask.written(QCoreApplication.translate("Modules", "Panel “{title}” ({id}): "), title, panel_id)

    @staticmethod
    def _panels_of_the_project():
        """The custom panels of the project, which "@" names after the layers."""
        from ...adapters.modules.store import read_modules
        return read_modules()

    @staticmethod
    def _layers_in_tree_order():
        """The layers of the project in the order of its layer tree, then the ones out of it."""
        project = QgsProject.instance()
        in_tree = [node.layer() for node in project.layerTreeRoot().findLayers() if node.layer() is not None]
        ids = {layer.id() for layer in in_tree}
        return in_tree + [layer for layer in project.mapLayers().values() if layer.id() not in ids]

    def _linked_layer_names(self):
        return [layer.name() for layer in self._layers_in_tree_order()]

    def _linked_layers(self):
        from ..widgets.agent_markdown import LayerReference
        project = QgsProject.instance()
        layers, seen = [], set()
        root = project.layerTreeRoot()
        for node in root.findLayers():
            layer = node.layer()
            if layer is None:
                continue
            groups, parent = [], node.parent()
            while parent is not None and parent is not root:
                groups.insert(0, parent.name())
                parent = parent.parent()
            layers.append(LayerReference(layer.id(), layer.name(), ' / '.join(groups)))
            seen.add(layer.id())
        layers.extend(LayerReference(layer.id(), layer.name()) for layer in project.mapLayers().values()
                      if layer.id() not in seen)
        return layers

    def _on_layer_link(self, reference: str) -> None:
        """Reveal the exact linked layer in QGIS, also after renaming or reordering it."""
        project = QgsProject.instance()
        layer = project.mapLayer(reference)
        if layer is None:
            self.panel.set_status(_tr("The linked layer is no longer available in the project."))
            return
        try:
            from ...adapters.public_api.gui_control import set_active_layer
            set_active_layer(layer.id(), reveal=True)
        except Exception:  # an interface closing
            logger.debug("Agent: the linked layer could not be revealed", exc_info=True)
            self.panel.set_status(_tr("The linked layer could not be shown in the Layers panel."))

    @staticmethod
    def _active_layer():
        """The layer selected in the layer tree of QGIS; None without an interface (a script) or without a layer."""
        try:
            from qgis.utils import iface
            return iface.activeLayer() if iface is not None else None
        except Exception:  # an interface closing
            return None

    def _follow_welcome_facts(self) -> None:
        """The welcome draws its requests again when a layer comes or goes, the selection or a filter changes, the
        active layer is another one, or a project opens (the panel reads once the changes stop)."""
        project = QgsProject.instance()
        for signal in (project.layersAdded, project.layersRemoved, project.cleared, project.readProject):
            signal.connect(self._on_welcome_facts_changed)
        try:
            from qgis.utils import iface
            iface.currentLayerChanged.connect(self.panel.facts_changed)
            iface.mapCanvas().extentsChanged.connect(self.panel.facts_changed)
            iface.mapCanvas().destinationCrsChanged.connect(self.panel.facts_changed)
        except Exception:  # no interface (a script)
            logger.debug("Agent: the active layer is not followed", exc_info=True)
        self._follow_facts_layers(project.mapLayers().values())

    def _on_welcome_facts_changed(self, *args) -> None:
        """A layer came or went, or a project opened or closed: follow the selection and filter of the layers there."""
        if args and isinstance(args[0], list) and args[0] and isinstance(args[0][0], str):  # layersRemoved: ids
            for layer_id in args[0]:
                layer = self._facts_layers.pop(layer_id, None)
                if layer is not None:  # taken out of the project, not deleted: it is still connected
                    self._unfollow_facts_layer(layer)
        elif args and isinstance(args[0], list):  # layersAdded: layers
            self._follow_facts_layers(args[0])
        self.panel.facts_changed()

    def _follow_facts_layers(self, layers) -> None:
        for layer in list(layers):
            try:
                layer_id = layer.id()
                if layer_id in self._facts_layers:
                    continue
                for name in FACTS_SIGNALS:
                    emitter = getattr(layer, name, None)
                    if emitter is not None:
                        emitter.connect(self.panel.facts_changed)
                self._facts_layers[layer_id] = layer
            except (RuntimeError, TypeError, AttributeError):  # a layer deleted meanwhile
                continue

    def _unfollow_welcome_facts(self) -> None:
        project = QgsProject.instance()
        for signal in (project.layersAdded, project.layersRemoved, project.cleared, project.readProject):
            try:
                signal.disconnect(self._on_welcome_facts_changed)
            except (RuntimeError, TypeError):  # already done, or never connected
                pass
        try:
            from qgis.utils import iface
            iface.currentLayerChanged.disconnect(self.panel.facts_changed)
            iface.mapCanvas().extentsChanged.disconnect(self.panel.facts_changed)
            iface.mapCanvas().destinationCrsChanged.disconnect(self.panel.facts_changed)
        except (ImportError, AttributeError, RuntimeError, TypeError):  # no interface, or not connected
            pass
        for layer in self._facts_layers.values():
            self._unfollow_facts_layer(layer)
        self._facts_layers = {}
        try:
            self.panel.stop_following()  # a change read 300 ms later would read a project of a controller shut down
        except RuntimeError:  # the panel is gone with its dock
            pass

    def _unfollow_facts_layer(self, layer) -> None:
        for name in FACTS_SIGNALS:
            try:
                getattr(layer, name).disconnect(self.panel.facts_changed)  # our slot: QGIS's own stay connected
            except (RuntimeError, TypeError, AttributeError):  # deleted, or never connected
                pass

    def _refresh_ready(self) -> None:
        """Whether the agent can answer, without opening the key store (it may ask for the master password)."""
        values = load_settings()
        destination, why = self._destination(values), self._why_this_model(values) if values.ready else ""
        if self._header_label is not None:
            try:
                from ..styles.mockup_design import tokens
                muted = tokens(bool(getattr(getattr(self._parent_widget, "_icon_manager", None), "is_dark_mode", False)))
                self._header_label.setStyleSheet(f"color: {muted['fm_text_muted']}; font-weight: normal; font-size: 11px;")
                self._header_label.setText(destination if values.ready else "")
                self._header_label.setToolTip(why)
            except RuntimeError:  # the header is gone with its dock
                self._header_label = None
        self.panel.set_ready(values.ready, "" if self._header_label is not None else destination,
                             missing_words(values) if values.has_key else "")
        if why and self._header_label is None:
            self.panel.set_destination(destination, why)
        self.panel.set_by_hand(self._panels() is not None)
        self.panel.set_effort_options(effort_choices(values) if values.ready else (), read_effort(values),
                                      **({"picks_model": True} if offers_more_power(values) else {}))
        self._show_units(values)

    def _destination(self, values) -> str:
        """Where the requests go, as the section says it: the model, or « Automatic » and the one that answered."""
        destination = destination_text(values.model, chooses_model(values), getattr(self, "_served_model", ""))
        if getattr(self, "_posture", "") == AUTO:  # in view beside the model, as the level of autonomy was
            destination += " · " + QCoreApplication.translate("AgentPanel", "Auto")
        return destination

    def _why_this_model(self, values) -> str:
        """Why the service chose the model said by ``_destination``, for its tooltip; "" when it does not say."""
        return model_why_text(getattr(self, "_served_why", "")) if offers_more_power(values) else ""

    def _answered_by(self, model: str, why: str = "") -> None:
        """The model the service chose for an answer, or for a refusal, and why: said where the model is shown."""
        values = load_settings()
        if (model, why) == (getattr(self, "_served_model", ""), getattr(self, "_served_why", "")) \
                or not chooses_model(values):
            return
        self._served_model, self._served_why = model, why
        if self._header_label is None:
            words = self._why_this_model(values)
            self.panel.set_destination(self._destination(values), *((words,) if words else ()))
            return
        try:
            self._header_label.setText(self._destination(values))
            self._header_label.setToolTip(self._why_this_model(values))
        except RuntimeError:  # the header is gone with its dock
            self._header_label = None

    def on_served(self, served) -> None:
        """What the service says it asked of the model for the answer that begins (the engine's listener)."""
        if self._abandoned:
            return
        self._answered_by(served.model, served.why)
        if served.model and served.model != load_settings().model:
            self._other_model_answered = True  # its reasoning is not kept for the named one (``on_finished``)
        self._say_lower_effort(served)

    def _say_lower_effort(self, served) -> None:
        """A level lower than the one asked, when the units left no longer cover it: said once, until an answer comes
        at the level asked again, and once a thread. Not the ceiling of the model: the levels offered already follow it.
        Not said of an account that had plenty at the last count: the end of the month's budget of the service lowers it
        too (``_few_units``)."""
        if served.asked_effort not in EFFORT_LEVELS or served.effort not in EFFORT_LEVELS:
            return
        if EFFORT_LEVELS.index(served.effort) >= EFFORT_LEVELS.index(served.asked_effort):
            self._effort_said = False
            return
        values = load_settings()
        limit = output_limit(replace(values, model=served.model) if served.model else values)
        ceiling = min((value for value in (limit, served.asked_tokens) if value), default=0)
        if ceiling and served.max_tokens is not None and served.max_tokens >= ceiling:
            return
        left = self.panel.units_gauge.left
        if getattr(self, "_effort_said", False) or (left is not None and left.used < WARNED):
            return
        self._effort_said = True
        note = _tr("The last units no longer cover the reasoning effort “{}”: this answer uses “{}”.").format(
            self.panel._effort_label(served.asked_effort), self.panel._effort_label(served.effort))
        self._flush_answer()
        self.panel.add_note(note)
        self._record("note", note)

    def _show_units(self, values) -> None:
        """The units of the account signed in to, before any request: those of the last reading, whoever made it (the page
        of the account, the request before). Nothing is asked of the service, whose session may need the master password."""
        if not values.has_key:
            self._cloud_cost.stop()
        left, read_at = account_units(values)
        if left != self.panel.units_gauge.left:  # else it is in sight, with what the last request cost
            self.panel.set_units(left, read_at=read_at)

    def _on_effort_changed(self, value: str) -> None:
        """Apply to the next request, preserving the conversation and any turn already under way."""
        values = load_settings()
        if self.chat_busy() or (value and value not in effort_choices(values)):
            self._refresh_ready()
            return
        if value != read_effort(values):
            write_effort(values, value)
            self._restart_engine()  # the saved session resumes with the new configuration
        self._refresh_ready()

    def _on_designer_mode_changed(self, enabled: bool) -> None:
        """The Designer workspace of the settings was ticked or unticked: the conversation starts again with its tools."""
        enabled = bool(enabled)
        if enabled == self._designer_mode:
            return  # nothing asked: saving the settings says nothing of the workspace
        if self.chat_busy():
            self.panel.set_designer_mode(self._designer_mode)
            self._say(_tr('Wait for the current request to finish before changing the Designer workspace.'))
            return
        self._designer_mode = enabled
        write_designer_mode(enabled)
        self.panel.set_designer_mode(enabled)
        self._restart_engine()
        self._say(_tr('Advanced Designer workspace enabled: styles, layouts and QGIS map themes.') if enabled
                  else _tr('Standard conversation workspace enabled.'))

    def stop(self) -> None:
        """The dock closes: it can reopen on this same conversation. A recipe stops before its next step."""
        self._look.cancel()
        self._cancel_speech()  # a dictation under way would go on recording behind a closed dock, then be sent
        abort_active(CHAT_WAITS)
        self._replay_stop = True
        self._recipe_after = None  # a recipe the agent was asked to run does not start either
        welcome = getattr(self, "_welcome_cloud", None)
        if welcome is not None:
            welcome.stop()  # « Try it on this project »: nothing is sent behind a closed dock
        try:
            self.panel.pause_queued()  # the dock closes: a request waiting does not go by itself
        except RuntimeError:  # the panel is gone
            pass
        if self._engine is not None:
            self._engine.cancel()

    @staticmethod
    def _drop_chart_page() -> None:
        from ...adapters.agent.chart_renderer import drop_page
        drop_page()

    def shutdown(self) -> None:
        """The plugin unloads: nothing may arrive afterwards.

        Each step runs even when one before failed.
        """
        for step in (self.stop, self._leave_panel, self._cloud_cost.close, abort_active, self._unfollow_layers,
                     self._unfollow_welcome_facts,
                     self._disconnect_project, self._charts.unwatch_all, self._drop_chart_page,
                     lambda: self._welcome_cloud.close() if self._welcome_cloud is not None else None,
                     lambda: self._data.close(),
                     lambda: self._speech.close() if getattr(self, '_speech', None) is not None else None,
                     lambda: plugin_settings.clear_applier(self._settings_applier)):
            try:
                step()
            except Exception:
                logger.exception("Agent panel: a step of its shutdown failed")

    def _leave_panel(self) -> None:
        """The panel goes with the plugin, while a tool may still wait in an event loop of its own: the conversation is
        kept as it is now, and what ends later writes nothing, in the panel or over what the plugin, loaded again, keeps."""
        try:
            if self.chat_busy() and not self._abandoned:
                self._flush_answer()
                self._save_transcript()
                self._save_session()
        finally:
            self._unloaded = self._abandoned = True
            self._memory_generation += 1
            self._pending_options = []

    def _unfollow_layers(self) -> None:
        self._follow_sources([])
        self._live_timer.stop()

    def _disconnect_project(self) -> None:
        for signal, handler in ((QgsProject.instance().layersAdded, self._on_layers_changed),
                                (QgsProject.instance().layersRemoved, self._on_layers_changed),
                                (QgsProject.instance().cleared, self._on_project_cleared),
                                (QgsProject.instance().readProject, self._on_project_read),
                                (QgsProject.instance().fileNameChanged, self._on_file_name_changed)):
            try:
                signal.disconnect(handler)
            except TypeError:  # already done
                pass

    def _on_file_name_changed(self, *_args) -> None:
        """Saved for the first time, or under another name: the conversation follows the project."""
        if self._transcript and not self._transcript_key:
            self._follow_file()  # at once: a project saved as it closes is cleared next
        else:
            # On the next turn of the event loop. A project that closes loses its name, and is cleared by then; one that
            # opens is read. What writes a copy of the project aside (a plugin) has given the first name back.
            QTimer.singleShot(0, self._follow_file)

    def _follow_file(self) -> None:
        key = transcript_store.project_key()
        if key == self._transcript_key or self._unloaded:
            return
        first, project = not self._transcript_key, self._conversation_project
        if not first:  # the file left keeps what was said, with a request under way
            self._save_transcript()
            self._save_session()
        self._transcript_key, self._conversation_path = key, shown_path(QgsProject.instance().fileName() or '')
        if self._deleted or not self._transcript or not (key or self._said):
            # Nothing said yet: the file may have its own. No file any more: made from a template, which keeps its own.
            if first:
                self._ask_archive(lambda store: store.adopt(key, project))
            self._conversation_project = uuid.uuid4().hex
            self._restore_transcript()
            return
        if not first:  # « Save as »: the first file keeps its conversation, the new one goes on with a copy of it
            copied, self._conversation_id = self._conversation_id, uuid.uuid4().hex
            self._conversation_project = uuid.uuid4().hex
            self._archive_conversation(session=self._kept_session, copy_of=copied)
        self._save_transcript()
        session_store.save(key, self._kept_session)

    def _on_project_read(self, *_args) -> None:
        """Another project is open: its own transcript comes back."""
        welcome = getattr(self, "_welcome_cloud", None)
        if welcome is not None:
            welcome.stop()  # « Try it on this project » was for the project before
        self.panel.hold_examples()  # its active layer is set after it is read: the requests wait for it
        self._restore_transcript()
        self._wizard.offer_back_again()  # the settings are those of every project: what puts them back stays
        self._refresh_history()
        self._charts.forget()
        self._charts.watch_layers()  # the charts of its layouts follow the filters of their layers

    # --- transcript and history -------------------------------------------------

    def _record(self, kind: str, text: str, **fields) -> dict:
        item = transcript_entry(kind, text, **fields)
        self._transcript.append(item)
        self._said = True
        return item

    def _sync_undone_cards(self) -> None:
        """The cards of a turn undone say so, and say so again when the thread is restored (a project reopened): the
        turn each card belongs to is known from the moment it was recorded (``_bind_cards``). A turn that is neither
        applied nor waiting for Redo (a later turn took its place, the history is full) keeps what was shown."""
        try:
            undone, applied = TurnCheckpoint.undone_ids(), {operation.op_id for operation in TurnCheckpoint.applied()}
        except Exception:  # the history is the dock's: a thread never fails for it
            logger.debug("Agent: the turns undone could not be read", exc_info=True)
            return
        cards = {id(item): card for card, item in getattr(self, "_action_cards", ())}
        changed = False
        for item in self._transcript:  # the lines, not only the cards in view: a thread restored has none of the first
            turn, back = item.get("turn"), item.get("back")
            # ``back``: the operation "Undo back to here" made, which took this step back while its turn stays applied.
            if back is not None and back in applied:
                now = True
            elif turn is not None and turn in undone:
                now = True
            elif (turn is not None and turn in applied) or (back is not None and back in undone):
                now = False
            else:
                continue
            if bool(item.get("undone")) == now:
                continue
            item["undone"] = now
            changed = True
            card = cards.get(id(item))
            if card is not None:
                try:
                    card.set_undone(now)
                except RuntimeError:  # the thread was cleared meanwhile
                    pass
        if changed:
            self._save_transcript()

    def _save_transcript(self) -> bool:
        archived = self._archive_conversation()
        if self._transcript_key and not self._deleted:
            transcript_store.save(self._transcript_key, self._transcript)
        return archived

    def _ask_archive(self, ask):
        """``ask(store)`` of the archive of the conversations, None when it does not answer: its file held by another
        QGIS, a full disk, a profile out of reach. The one way to it: whatever calls it goes on, and what it could not
        take goes there first once it answers."""
        if time.monotonic() - self._archive_failed < ARCHIVE_PAUSE:
            return None
        try:
            if self._conversations is None:
                self._conversations = conversation_store.open_store()
            conversation_store.put_back(self._conversations)
            answer = ask(self._conversations)
        except Exception:
            logger.warning('Agent: the archive of the conversations did not answer', exc_info=True)
            self._archive_failed = time.monotonic()
            return None
        self._aside = self._aside_told = False
        return answer

    def _archive_conversation(self, session=None, copy_of="") -> bool:
        """Keep the conversation in the archive; False when it did not take it, which is kept aside until it does."""
        if not self._conversation_project or self._deleted:
            return True  # clearing a project: do not save its old engine into the new project
        if not self._conversation_id:
            if not session and not self._transcript or self._unread and not self._said:
                return True  # nothing said: the conversation this project has in the archive stays its current one
            self._conversation_id = uuid.uuid4().hex
            session = self._kept_session if session is None else session
        entry = {"identifier": self._conversation_id, "project": self._conversation_project,
                 "alias": self._transcript_key, "path": self._conversation_path, "transcript": self._transcript,
                 "session": session, "copy_of": copy_of}
        conversation_store.remember(self._transcript_key, self._conversation_id, session or self._kept_session)
        project = self._ask_archive(lambda store: store.save(**entry))
        if project is None:
            conversation_store.set_aside(entry)
            self._aside = self._aside or bool(self._transcript)
            return False
        self._deleted = not project
        self._conversation_project = project or self._conversation_project
        return True

    def _tell_aside(self, tell) -> None:
        """The user knows of what the archive could not take, once until it answers again; and of a conversation that is
        no longer kept."""
        if self._deleted:
            tell(_deleted_words())
        elif self._aside and not self._aside_told:
            self._aside_told = True
            tell(_aside_words())

    def _catch_up(self) -> None:
        """Before anything more is said or shown: the conversation of a project opened while the archive did not answer
        comes back, and one that another QGIS deleted since leaves an empty thread."""
        if self._unread and not self._conversation_id:
            self._restore_transcript()
        elif self._deleted or self._conversation_id and self._ask_archive(
                lambda store: store.deleted(self._conversation_id)):
            self._deleted = True
            self._start_empty()
            self.panel.add_note(_deleted_words())

    def _start_empty(self) -> None:
        """An empty conversation after one that was deleted: nothing of it is written again."""
        self._drop_engine()
        self._transcript, self._conversation_id, self._kept_session = [], '', ''
        self.new_conversation()

    def _stored_session(self) -> str:
        return self._kept_session

    @staticmethod
    def _session_context(values) -> str:
        """The server, account and sharing choice this conversation belongs to; never the session itself, nor what an
        address may carry of one (``user:password@``, a ``?api-key=``): this text is written in the project and in the
        archive of the conversations."""
        target = without_credentials(values.target).split("?", 1)[0].split("#", 1)[0].rstrip("/")
        return json.dumps([target, getattr(values, "authcfg", ""), bool(values.send_values)], ensure_ascii=False)

    def _save_session(self) -> None:
        """Keep the real conversation for this project, so the discussion can be taken up again after the project
        reopens or QGIS restarts. Under the model it talked to: resumed only for the same destination."""
        if self._engine is None or self._abandoned or self._deleted:  # abandoned: its tool ends, and its project was left
            return
        try:
            session = self._engine.session
            text = session_dump(session.messages, session.usage, session.summarized, CLOUD_PRESET,
                                getattr(self, "_engine_model", ""), context=getattr(self, "_engine_context", ""),
                                writes=session.writes)
            # Nothing said to this model yet, or a request it was made to forget: what was kept before it began
            text = self._kept_session = text or getattr(self, "_session_before", "")
            if self._transcript_key:
                session_store.save(self._transcript_key, text)
            self._archive_conversation(session=text)
        except Exception:  # keeping is a convenience: a request is never failed for it
            logger.debug("Agent: the conversation could not be kept", exc_info=True)

    def _resume_session(self, session: AgentSession, values) -> None:
        """Take up the conversation kept for this project, when it talked to the same model; else the next request
        is told the recap of the thread, as before. Only into a session that sent nothing yet."""
        from ...core.agent import skills as skill_registry
        from ...core.agent.compaction import withdraw_skills
        text = self._session_before = self._stored_session()
        try:
            if not session_resumable(text, CLOUD_PRESET, values.model, context=self._session_context(values)):
                return
            saved = session_parse(text)
            if saved is not None:
                # The skills of the user as ``tools_and_handlers`` read them just before
                session.restore_history(withdraw_skills(saved.messages, skill_registry.EXTRA), saved.usage,
                                        saved.summarized)
        except Exception:  # a kept conversation that cannot be read is simply not resumed
            logger.debug("Agent: the kept conversation could not be taken up again", exc_info=True)

    def _resume_available(self) -> bool:
        """A conversation kept for this project, for the model of the settings: the next request takes it up again."""
        try:
            values = load_settings()
            return session_resumable(self._stored_session(), CLOUD_PRESET, values.model,
                                     context=self._session_context(values))
        except Exception:
            logger.debug("Agent: the kept conversation could not be read", exc_info=True)
            return False

    def _restore_transcript(self) -> None:
        """Show again what this project's conversation looked like; the model takes it up again when it can."""
        self._leave_memory_cards()
        self._memory_generation += 1
        key = self._transcript_key = transcript_store.project_key()
        self._conversation_path = shown_path(QgsProject.instance().fileName() or '')
        # The copies in the settings of QGIS: shown when the archive does not answer, or has nothing of this project
        self._transcript, self._kept_session = transcript_store.load(key), session_store.load(key)
        self._conversation_project = self._conversation_project or uuid.uuid4().hex
        self._conversation_id = conversation_store.copied(key) if key else ''
        self._deleted = self._said = False

        def restore(store):
            project = store.project(key) if key else self._conversation_project
            return project, store.head(project)
        found = self._ask_archive(restore)
        self._unread = found is None
        if found is not None:
            self._conversation_project, archived = found
            if archived is not None:
                self._conversation_id = archived['id']
                self._transcript, self._kept_session = archived['transcript'], archived['session']
            else:
                self._archive_conversation(session=self._kept_session)
                if self._deleted:  # the copies were of a conversation deleted from another QGIS: they go too
                    self._transcript, self._kept_session, self._conversation_id, self._deleted = [], '', '', False
                    self._save_transcript()
                    session_store.save(key, '')
        self._recap_from = 0  # the thread shown again is what the next conversation is told of
        self._drop_engine()
        self.panel.input.forget()
        self.panel.clear_thread()
        self._action_cards = []  # the cards went with the thread
        self._outputs.clear()
        self._starter_card = None  # it went with the thread
        self._wizard.forget()
        if self._unread:
            self._say_unreached()
        if not self._transcript:
            return
        for item in self._transcript:
            kind = item["kind"]
            if kind == "user":
                self.panel.add_user(item["text"])
            elif kind == "action":
                self.panel.add_action(item["text"], item["ok"], item["detail"], item["count"], item.get("strong", ()),
                                      bool(item.get("undone")))
            elif kind == "text":
                self.panel.add_text(item["text"])
                self.panel.end_answer()
            elif kind == 'output':
                self._outputs.show(item['detail'], item['text'], record=False, restore=True,
                                   is_dir=item.get('count') == 'folder')
            else:
                self.panel.add_note(item["text"])
        if not self._resume_available():
            try:
                saved = self._stored_session()
            except Exception:
                saved = 'unavailable'
            if isinstance(saved, str) and saved:
                # An incompatible server/account/sharing context must not be bypassed by
                # sending a transcript recap instead of resuming the saved model messages.
                self._recap_from = len(self._transcript)
            self.panel.add_note(_tr("Earlier conversation: the agent starts afresh from here."))

    def _refresh_history(self) -> None:
        self._charts.watch_layers()  # an undo or a redo may have brought a chart of a layout back
        self._sync_undone_cards()  # before the buttons of the cards are decided
        self._refresh_recipes()
        self.panel.set_can_undo(TurnCheckpoint.can_undo())
        self.panel.set_can_redo(TurnCheckpoint.can_redo())
        self.panel.set_history(TurnCheckpoint.turns(), TurnCheckpoint.can_undo(), TurnCheckpoint.can_redo())
        self._refresh_global_history()
        history = self._history_panel()
        self.panel.set_can_compare(history is not None and history.can_compare)
        self._show_card_compare()
        self._show_undo_state()

    def _log_request(self, outcome: ChatOutcome) -> None:
        """The request that just ended, in the log of every project (the tab "All projects" of the history)."""
        try:
            if not load_settings().keep_request_history:  # the user turned the log off: nothing is recorded
                return
            changed = self._checkpoint.recorded is not None
            layers = []
            if changed:
                applied = [turn for turn in TurnCheckpoint.turns() if turn.get("applied")]
                layers = list(applied[-1].get("layers") or ()) if applied else []
            if outcome.status == OUTCOME_FAILED:
                ended = "failed"
            elif outcome.status in (OUTCOME_CANCELLED, OUTCOME_STOPPED) and not changed:
                ended = "stopped"
            else:
                ended = "changed" if changed else "unchanged"
            request_log_store.record(self._last_request, layers, ended)
        except Exception:  # the log is a convenience: a request is never failed for it
            logger.debug("Agent: the request could not be logged", exc_info=True)

    def _refresh_global_history(self) -> None:
        try:
            self.panel.set_global_history(request_log_store.load(), shown_path(QgsProject.instance().fileName() or ""))
        except Exception:
            logger.debug("Agent: the log of the requests could not be read", exc_info=True)

    def _clear_request_log(self) -> None:
        if not self._ask_user(_tr("FilterMate agent"), _tr("Forget the requests of every project kept on this "
                                                           "computer? The turns of the open project stay.")):
            return
        request_log_store.clear()
        self._refresh_global_history()

    def _history_panel(self):
        """The history of the project of the dock (``HistoryController``), None when the dock has none: read when
        needed, the dock may set it up after the chat."""
        integration = getattr(self._parent_widget, "_controller_integration", None)
        return getattr(integration, "history_controller", None) if integration is not None else None

    def _compare_controller(self):
        """The Compare button of the dock and its pin (``CompareController``), None when the dock has none."""
        integration = getattr(self._parent_widget, "_controller_integration", None)
        return getattr(integration, "compare_controller", None) if integration is not None else None

    def _on_compare(self, turn: int, step: int) -> None:
        """The map before a turn (or one of its steps) left of a line, composed as the history of the project does."""
        history = self._history_panel()
        if history is not None:
            history.compare_agent_turn(turn, step if step >= 0 else None)

    # --- Compare on the cards, and the pin before each request ---------------------

    def _follow_card(self, card, call: ToolCallPart) -> None:
        """A card of the turn under way, for the step begun for its call: it offers Compare once the turn is recorded
        (``_bind_cards``). A card no step was begun for (a read) never does."""
        step = self._checkpoint.step_of(call)
        if card is not None and step is not None:
            self._turn_cards.append((card, step))

    def _bind_cards(self) -> None:
        """The turn was just recorded (``TurnCheckpoint.commit``): each of its cards learns its step in the history.
        A step that changed nothing was not recorded: its card offers no Compare rather than another step's."""
        cards, self._turn_cards = self._turn_cards, []
        recorded = self._checkpoint.recorded
        if recorded is None:
            return
        op_id, ranks = recorded
        entries = {id(card): item for card, item in getattr(self, "_action_cards", ())}
        for card, step in cards:
            if step in ranks:
                try:
                    card.compare_key = (op_id, ranks[step])
                except RuntimeError:  # the thread was cleared meanwhile
                    pass
                if id(card) in entries:  # its line of the transcript knows its turn, to say it when it is undone
                    entries[id(card)]["turn"] = op_id
                    if ranks[step] is not None:  # and its step, for "Undo back to here"
                        entries[id(card)]["step"] = ranks[step]

    def _show_card_compare(self) -> None:
        """Compare on each card whose step is still on the map (``card_target``): before that step for the last
        request, before the whole request for an earlier one; none for a request undone. The panel hides them all
        while the agent works, or when the dock cannot compare."""
        cards = self.panel.thread.compare_cards()
        if not cards:
            return
        stack = TurnCheckpoint.applied()
        for card in cards:
            target = card_target(stack, *card.compare_key)
            card.set_compare(target is not None, target is None or target[2])
        self.panel.thread.refresh_compare()

    def _on_card_compare(self, key) -> None:
        """Compare on a card: the map before its step, by the path of the history page (``compare_agent_turn``)."""
        history = self._history_panel()
        if history is None or self.chat_busy():
            return
        target = card_target(TurnCheckpoint.applied(), *key)
        if target is None:  # undone meanwhile: the card says so by losing its button
            self._show_card_compare()
            return
        history.compare_agent_turn(target[0], target[1])

    def _read_auto_pin(self) -> None:
        """A turn begins to change the project (``TurnCheckpoint.on_open``): the map as it is, pinned once the turn is
        recorded (``_settle_auto_pin``). Read now, before its first change; costs nothing when Compare would not pin
        it (turned off, a pin of the user)."""
        compare = self._compare_controller()
        self._auto_pin = compare.read_automatic_pin() if compare is not None else None

    def _settle_auto_pin(self) -> None:
        """The turn was recorded: the map read when it began is the pin of Compare, in place of the one taken so
        before. A turn that changed nothing of the map leaves that one in place."""
        state, self._auto_pin = self._auto_pin, None
        compare = self._compare_controller()
        recorded = self._checkpoint.recorded
        if state is None or compare is None or recorded is None:
            return
        operation = next((done for done in TurnCheckpoint.applied() if done.op_id == recorded[0]), None)
        if operation is None or not changes_map(operation):
            return
        try:
            compare.pin_automatic(state)
        except Exception:  # the turn is over and recorded all the same
            logger.info("Agent: the map was not pinned before the request", exc_info=True)

    def _show_undo_state(self) -> None:
        """The action bar follows the history of the agent while AGENT is open: nothing to undo while it works."""
        request = getattr(self._parent_widget, "undoRedoStateRequested", None)
        if request is not None:
            try:
                request.emit()
            except (RuntimeError, TypeError):
                pass

    def undo_state(self) -> dict:
        """What the action bar shows for the agent: what Undo and Redo would do, named."""
        turns = TurnCheckpoint.turns()
        applied = [turn for turn in turns if turn.get("applied")]
        undone = [turn for turn in turns if not turn.get("applied")]
        busy = self.chat_busy()
        can_undo, can_redo = TurnCheckpoint.can_undo() and not busy, TurnCheckpoint.can_redo() and not busy
        last = (applied[-1].get("request") or "") if applied and can_undo else ""
        following = (undone[0].get("request") or "") if undone and can_redo else ""
        # Said as Undo and Redo say the other histories (history_tips): the step, the history, how far. The history
        # panel, when set up, says it itself, with its right-click (HistoryController).
        return {"can_undo": can_undo, "can_redo": can_redo,
                "undo_tip": button_tip(True, last, KIND_AGENT, len(applied), available=can_undo, right_click=False,
                                       keys=keys_said(UNDO_KEYS)),
                "redo_tip": button_tip(False, following, KIND_AGENT, len(undone), available=can_redo,
                                       right_click=False, keys=keys_said(REDO_KEYS))}

    def describe_call(self, call: ToolCallPart) -> str:
        """A step of a turn, in the words of the thread, on one line."""
        return one_line(self._describe(call), STEP_CHARS)

    def _on_undo_to_step(self, step: int) -> None:
        """Back to before a step of the last turn: a step of the history of its own, that Undo takes back."""
        if self.chat_busy():
            return
        busy = self._checkpoint.busy()
        if busy:
            self._say(busy, error=True)
            return
        turns = [turn for turn in TurnCheckpoint.turns() if turn.get("applied")]
        steps = turns[-1].get("steps", []) if turns else []
        if not 0 <= step < len(steps):
            return
        turn_op = TurnCheckpoint.applied()[-1].op_id
        restored, skipped = self._checkpoint.undo_to_step(step, _tr("Back to before: {}").format(steps[step]))
        applied = TurnCheckpoint.applied()
        if restored and applied and applied[-1].op_id != turn_op:
            # The turn stays applied and a new operation took the steps from this one back: their cards say so (the
            # refresh below flips them), and say it no more once that operation is undone.
            for item in self._transcript:
                if item.get("turn") == turn_op and item.get("step") is not None and item["step"] >= step:
                    item["back"] = applied[-1].op_id
        message = (_tr("Back to before: {}").format(steps[step]) if restored else _tr("Nothing to restore."))
        self._say(message + card_texts.left_as_is(skipped))
        self._refresh_history()

    def _show_history(self) -> None:
        if not self.chat_busy():
            self._catch_up()
        self._save_transcript()
        self._save_session()
        self._refresh_history()
        self._refresh_conversations()
        self.panel.show_history()

    def _refresh_conversations(self) -> None:
        listed = self._ask_archive(lambda store: store.list())
        if listed is None:
            self._say_unreached()
        else:
            self.panel.set_conversations(listed, self._conversation_project, self._conversation_id)

    def _delete_conversation(self, identifier: str = "") -> None:
        """A conversation of the History deleted for good, or every one without ``identifier``, once the user said yes.
        The one open leaves an empty thread, and nothing writes it again."""
        if self.chat_busy():
            return
        question = _tr("Delete all the conversations kept on this computer, for every project?")
        if identifier:
            entry = self._kept_conversation(identifier)
            if not entry:
                return
            question = _tr("Delete the conversation “{}” from this computer?").format(one_line(entry["title"], 100))
            copies = self._ask_archive(lambda store: store.copies(identifier))
            if copies:
                question += "\n\n" + _tr("“Save as” made a copy of it, which stays in: {}").format(", ".join(
                    one_line(path, 200) or _tr("Project path unavailable") for path in copies))
        if not self._ask_user(_tr("FilterMate agent"), question + "\n\n" + _tr(
                "This cannot be undone. What the agent changed in your projects stays. The requests stay listed in "
                "“This project” until the project closes, and in “All projects” until you empty that list.")):
            return

        def delete(store):
            conversation_store.delete(store, identifier)
            return bool(store.rewritten)
        gone = self._ask_archive(delete)
        if gone is None:
            self._say_unreached()
            return
        if identifier in ("", self._conversation_id):
            self._start_empty()
        self._refresh_conversations()
        if not gone:
            self._say(_tr("Deleted from the History. What was said may stay in its file until FilterMate starts again: "
                          "another QGIS is using it, or the disk is full."), error=True)

    def _kept_conversation(self, identifier: str) -> Optional[dict]:
        """A conversation of the list; empty when another QGIS deleted it, None (and said) when the archive does not
        answer."""
        entry = self._ask_archive(lambda store: store.get(identifier) or {})
        if entry is None:
            self._say_unreached()
        elif not entry:
            self._refresh_conversations()
        return entry

    def _say_unreached(self) -> None:
        self._say(_tr("The history of the conversations could not be reached. Another QGIS may be using it. Try again."),
                  error=True)

    def _open_conversation(self, identifier: str) -> None:
        if self.chat_busy():
            return
        entry = self._kept_conversation(identifier)
        if not entry:
            return
        if entry['project'] != self._conversation_project:
            # Other projects are read-only: no project switch, action replay or context injection.
            # In place of the thread, with its way back to the History: never a window (5.1.4).
            self.panel.show_conversation_reader(
                _tr('Conversation from another project'), entry['path'] or _tr('Project path unavailable'),
                [self._reader_line(item) for item in entry['transcript']])
            return
        if identifier != self._conversation_id:
            if not self._save_transcript():
                self._say(_tr('The conversation could not be archived. It has been kept open.'), error=True)
                return
            self._reset_view()  # saves model context and forgets prior permissions
            self._conversation_id = identifier
            self._transcript, self._kept_session = entry['transcript'], entry['session']
            self._save_transcript()  # it is the one open from now on, with the session it has
            session_store.save(self._transcript_key, self._kept_session)
            self._restore_transcript()
        self.panel.show_thread()

    @staticmethod
    def _reader_line(item) -> str:
        """A line of a conversation read from another project: what was said, and the detail of a card, as text."""
        return f"{item['kind']}: {item['text']}" + (f"\n{item['detail']}" if item.get('detail') else '')

    def chat_busy(self) -> bool:
        look = getattr(self, "_look", None)
        return (self._building or self._replaying or (self._engine is not None and self._engine.busy)
                or (look is not None and look.busy))  # the look at the map is a request: no other runs beside it

    def _on_redo(self) -> bool:
        """Whether the turn was applied again whole (``FilterMateDockWidget._step_agent_from_dock``)."""
        if self.chat_busy():
            return False
        busy = self._checkpoint.busy()
        if busy:
            self._say(busy, error=True)
            return False
        changed, skipped = self._checkpoint.redo()
        message = _tr("Applied again: {}.").format(", ".join(changed)) if changed else _tr("Nothing to redo.")
        self._say(message + card_texts.left_as_is(skipped, undo=False))
        self._refresh_history()
        return bool(changed) and not skipped

    def _on_resend(self, text: str) -> None:
        if text and not self.chat_busy():
            self.panel.show_thread()
            self._on_send(text, queued=self.panel.input.text().strip() != text.strip())

    def _retry_failed(self, text: str, posture: str, request: int, generation: int, selected: str = "",
                      rules: Tuple[str, ...] = ()) -> None:
        if generation != self._memory_generation or request != self._memory_request:
            return
        self._on_send(text, self._posture_again(posture, selected), queued=self.panel.input.text().strip() != text.strip(),
                      continues=True, rules=rules)

    def _on_project_cleared(self) -> None:
        """What was said is about the layers of the project that just went away. What is stored stays."""
        self._look.cancel()  # a look at the map of the project that went: nothing is shown of it
        welcome = getattr(self, "_welcome_cloud", None)
        if welcome is not None:
            welcome.stop()  # « Try it on this project » was for the project that went
        self._save_session()
        self._archive_conversation()
        self._conversation_project, self._conversation_id, self._conversation_path = '', '', ''
        self.panel.hold_examples()
        self._outputs.clear()
        self._charts.forget()  # the charts of a project closed, and their data, go with it
        abort_active(CHAT_WAITS)  # a tool of the chat waiting (Processing, a download) ends: its project is gone
        # The turn under way, ended below, must not be recorded against the closed project, nor the change another
        # application is making (its layers compared with the next project's, an Undo would remove them all).
        self._checkpoint.discard()
        self._turn_cards, self._auto_pin = [], None  # the map read for the pin was the closed project's
        # What the agent queued was asked in the project that went away; a click of the user in the menu was not.
        self._pending_options = [change for change in self._pending_options if not change.by_agent]
        self._replay_stop = True  # a recipe stops before its next step
        self._recipe_after = None  # one the agent was asked to run was of the project closed
        if self._replaying:
            self._abandoned = True
        self._last_request = ""
        self._request_calls, self._last_steps, self._last_steps_request = [], [], ""
        self._live_timer.stop()  # a save asked for on closing must not run a recipe on the next project
        self._live_pending.clear()
        self._live_refused = False  # said once for each project
        self._follow_sources([])
        if self._engine is not None:
            self._engine.cancel()
        self._transcript, self._transcript_key = [], ""
        self.panel.input.forget()
        self._reset_view()
        self._conversation_project = uuid.uuid4().hex  # its own until it has a file, as ConversationStore.project()
        self._wizard.offer_back_again()  # a new project has no thread to read: the link stays within reach
        self._refresh_history()

    # --- settings ---------------------------------------------------------------

    def _approve_skill(self, skill) -> bool:
        """A skill from the profile or the project folder: the user reads all of it before it guides the agent."""
        place = {"user": _tr("your QGIS profile"), "project": _tr("the folder of this project")}.get(skill.trust, "")
        text = _tr("The agent wants to follow the skill \"{}\" ({}). It comes from {}, not from FilterMate: read it "
                   "before. It gives the agent no right: every change stays asked as your settings say. Let the agent "
                   "use it? It is not asked again until it changes.").format(
            one_line(skill.title, 100), one_line(skill.name, 40), place)
        # All of it the model may receive, not the instructions alone: its line in the list of load_skill too.
        from ...core.agent.skills import shown
        return bool(self._ask_code(_tr("A skill for the agent"), text, shown(skill)))

    def plugin_version(self) -> str:
        """The version of metadata.txt of the plugin, "" when it cannot be read (the takes of scripts/ log it)."""
        import configparser
        import os
        folder = getattr(self._plugin, "plugin_dir", "") or os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        parser = configparser.ConfigParser(interpolation=None)
        try:
            parser.read(os.path.join(folder, "metadata.txt"), encoding="utf-8")
            return parser.get("general", "version", fallback="").strip()
        except (configparser.Error, OSError):
            return ""

    def _agent_shown(self) -> bool:
        """Whether the AGENT section is open and on screen: not folded, not in a panel (its own, or the dock)
        behind the tab of another one. A dock without sections to fold hides nothing."""
        sections = getattr(self._parent_widget, "_fm_sections", None)
        if sections is None or not hasattr(sections, "is_open"):
            return True
        try:
            in_view = getattr(sections, "in_view", None)
            return bool(in_view("agent") if callable(in_view) else sections.is_open("agent"))
        except Exception:
            logger.debug("Agent: the state of the section could not be read", exc_info=True)
            return True

    def _agent_apart(self) -> bool:
        """Whether AGENT is in its own panel of QGIS (ui/layout/section_panels.py)."""
        sections = getattr(self._parent_widget, "_fm_sections", None)
        try:
            return "agent" in (getattr(sections, "detached", None) or ())
        except TypeError:
            return False

    def _open_agent(self) -> None:
        """The AGENT section open and in front: what is said in its thread must be in view."""
        sections = getattr(self._parent_widget, "_fm_sections", None)
        if sections is None:
            return
        try:
            bring = getattr(sections, "bring_in_view", None)
            if callable(bring):
                bring("agent")
            elif hasattr(sections, "open_top"):
                sections.open_top("agent")
        except Exception:
            logger.debug("Agent: the section could not be opened", exc_info=True)

    def _show_agent(self) -> None:
        """Open the AGENT section when it is folded or behind a tab: the agent waits there for an answer."""
        if not self._agent_shown():
            self._open_agent()

    def insert_map_coordinates(self, coordinates: str) -> None:
        self._show_agent()
        self.panel.show_thread()
        self.panel.insert_draft_text(coordinates)

    def ask_about(self, words: str) -> bool:
        """« Ask the agent about … » of the menu of a panel or of a widget (ModulesController.ask_agent): AGENT in
        view, the thread shown, and what names it written in the request. Not sent: the user says what they want
        after it, and a request costs them something.

        Returns:
            False when nothing was written: the request cannot be typed in now (no account yet: AGENT is shown, and
            says what to do first).
        """
        self._show_agent()
        self.panel.show_thread()
        field = self.panel.input
        if not field.isEnabled():
            return False
        if words.strip() not in field.text():  # asked twice about the same one: named once
            self.panel.insert_draft_text(words)
        # Asked from the panels window, a window of its own: the keyboard goes where the request is written
        window = self.panel.window()
        if window is not None and not window.isActiveWindow():
            window.raise_()
            window.activateWindow()
        field.setFocus()
        return True

    def _show_agent_soon(self) -> None:
        """The same once Qt has laid the panels out: a section that just moved still reads as where it was."""
        QTimer.singleShot(150, self._show_agent)

    def _speech_controller(self):
        if self._speech is None:
            from .agent_speech import AgentSpeechController
            self._speech = AgentSpeechController(self)
        return self._speech

    def _cancel_speech(self):
        if getattr(self, '_speech', None) is not None:
            self._speech.cancel()

    def _on_panel_shown(self) -> None:
        """The AGENT section opens, or its panel comes forward: the sources to start with are offered, once. Not
        when the panel is shown behind another tab (as QGIS restores it): nobody would see the offer.

        The section opens on its welcome, which has the link of the setup: no card offers the setup in front of it
        any more (2026-12-23; it was offered once for each version installed, since 2026-11-13)."""
        if self._agent_shown():
            self.offer_starter_sources_once()

    STARTER_OFFERED_KEY = "FilterMate/agent/starter_sources_offered"
    STARTER_SOURCES = ("overpass_fr", "osm_tiles", "photon")  # OpenStreetMap data, a basemap without a key, place search

    def offer_starter_sources_once(self) -> bool:
        """The first time the AGENT section is in view with an account set up and no source ticked: a card offers three
        sources in one click (OpenStreetMap, a basemap without a key, the search of places) and says what goes over the
        network. Nothing is ticked without the click; the offer is not made again, whatever the answer. True when made."""
        from qgis.core import QgsSettings
        values = load_settings()
        # Never beside a card of the setup that waits for its answer (a step, or the change to apply), nor while the
        # setup opens the section to put its first card there: one thing asked at a time.
        if (not values.ready or values.enabled_sources or self._transcript or self.chat_busy()
                or self._wizard.asking or getattr(self, "_setup_starting", False)
                or getattr(self, "_starter_card", None) is not None):
            return False
        if str(QgsSettings().value(self.STARTER_OFFERED_KEY, "") or "") == "1":
            return False
        texts = {"heading": _tr("Start with a few sources?"),
                 "note": _tr("Turning them on sends your searches and the places you look up to those servers "
                             "(OpenStreetMap, Photon); nothing is turned on without your click. Settings > Sources "
                             "has the rest of the catalog."),
                 "apply": _tr("Turn them on"), "cancel": _tr("Not now"),
                 "accepted": _tr("Sources turned on."), "declined": _tr("Not now: Settings > Sources when you want.")}
        lines = [_tr("OpenStreetMap: roads, buildings, shops, hospitals, by tags"),
                 _tr("A basemap without a key: the OpenStreetMap tiles"),
                 _tr("Place search, worldwide: Photon")]
        card = self.panel.add_settings_card(texts, lines, "", offer=True)
        QgsSettings().setValue(self.STARTER_OFFERED_KEY, "1")  # once the card is in the thread, not before
        card.apply_requested.connect(self._accept_starter_sources)
        card.cancel_requested.connect(lambda: self._close_starter_card(False, _tr("Not now: Settings > Sources when you want.")))
        self._starter_card = card
        self._settings_cards.append(card)
        return True

    def _accept_starter_sources(self) -> None:
        from ...core.agent.agent_options import Change
        self.apply_agent_options(Change(sources_on=self.STARTER_SOURCES))
        self._close_starter_card(True, _tr("Sources turned on."))

    def _close_starter_card(self, accepted: bool, said: str) -> None:
        """The card answered: out of the thread (the welcome comes back with its requests, a closed card above the line
        would say nothing more), and the status line says what happened."""
        card, self._starter_card = getattr(self, "_starter_card", None), None
        if card is None or card.done:
            return
        card.finish(accepted)
        if not self._transcript and not self._wizard.asking:  # a card of the setup under it stays in the thread
            self.panel.clear_thread()
        self._say(said)

    def start_setup(self) -> bool:
        """Set FilterMate up: the AGENT section opened, and the cards of the setup in its thread (setup_wizard.py),
        with or without a model: no request is sent. True when it started."""
        self._setup_starting = True  # the section opening offers nothing of its own: the cards of the setup come
        try:
            self._open_agent()  # first: what is said below must be in view
            return self._start_setup()
        finally:
            self._setup_starting = False

    def _start_setup(self) -> bool:
        if self.chat_busy():
            self._say(_tr("Wait for the end of the request, then start the setup again."), error=True)
            return False
        self._wizard.start()  # cards of choices: no model, nothing sent
        return True

    def _panels(self):
        """The panels of the dock when it builds them (« + »), else None: a chat alone, a dock closing."""
        controller = getattr(self._parent_widget, "_fm_modules", None)
        return controller if callable(getattr(controller, "add_panels", None)) else None

    def build_by_hand(self) -> bool:
        """« Build a duo by hand » of the welcome: the page of « + », as its button of the dock opens it (the duos
        read in the project, or the dialog of a panel in a dock without tabs). Nothing is sent, no model is needed.
        True when it opened."""
        controller = self._panels()
        if controller is None:
            return False
        ready = getattr(controller, "ready", None)
        try:
            if ready is not None and ready.showing():
                return True  # there already: « + » pressed again would close it
            controller.add_panels()
        except Exception:  # noqa: BLE001 - a page that does not open is no failure of the agent
            logger.exception("Agent: the page of the panels did not open from the welcome")
            return False
        return True

    def welcome_cloud(self):
        """What « Try it on this project » of the welcome does (agent_welcome_cloud.py), made at the first click."""
        if self._welcome_cloud is None:
            from .agent_welcome_cloud import WelcomeCloud
            self._welcome_cloud = WelcomeCloud(self)
        return self._welcome_cloud

    def try_cloud(self) -> bool:
        """« Try it on this project »: sign in to FilterMate Cloud, then the agent proposes the duos of the project once
        the account can be used; or why not, and the way out. True when a sign-in or a request started."""
        return self.welcome_cloud().try_it()

    def cloud_origin(self) -> str:
        """The FilterMate Cloud the welcome signs in to: the one of the settings."""
        return load_settings().target

    def welcome_moment(self) -> tuple:
        """What a click of « Try it on this project » is made in (agent_welcome_cloud.py): its sign-in or its reading
        goes on only while it stays the same. The dock closed, another FilterMate Cloud, a request sent another way, the
        settings open. Another project stops it outright (``WelcomeCloud.stop``)."""
        try:
            shown = bool(self._parent_widget.isVisible()) if self._parent_widget is not None else True
        except (AttributeError, RuntimeError):  # no dock, or the dock is gone
            shown = False
        return shown, self.cloud_origin(), self._memory_request, self._settings_open

    def has_vector_layer(self) -> bool:
        """A valid vector layer with geometries is in the project: the duos the agent proposes are made from them
        (``propose_panels``)."""
        from ...adapters.public_api.operations import layer_kind
        for layer in QgsProject.instance().mapLayers().values():
            try:
                if layer_kind(layer).value == "vector" and layer.isValid() and layer.isSpatial():
                    return True
            except Exception:  # a layer that cannot be read is not one the duos are made from
                logger.debug("Agent: kind of a layer not read", exc_info=True)
        return False

    def send_on_cloud(self, origin: str, text: str, holds: Optional[Callable[[], bool]] = None) -> Tuple[bool, str]:
        """« Try it on this project » once its account can be used: ``text`` sent to FilterMate Cloud at ``origin``,
        with the card of the duos offered whatever the language (the rule ``dashboard_asked`` of
        core/agent/preoffer.py; the thread shows the words as they are). ``(True, "")`` when sent.

        ``holds``: whether the click still holds (``WelcomeCloud``), asked again once the conversation is made, after
        the settings and the session waited for in nested event loops (``_build_engine``); the request goes only to
        FilterMate Cloud at ``origin``. Another address given in the settings meanwhile: the request is put in the line,
        for the user to send.

        Otherwise nothing is sent: ``(False, words)`` for the welcome (a request under way, a project without a vector
        layer, the consent refused), or ``(False, "")`` when the line under the thread already says why
        (``_build_engine``)."""
        if self.chat_busy() or self._settings_open:
            return False, QCoreApplication.translate("AgentChat", "Wait for the end of the request, then try again.")
        if not self.has_vector_layer():
            return False, QCoreApplication.translate("AgentWidgets",
                                                     "Add a vector layer to the project to create a widget.")
        if self._on_send(text, rules=WELCOME_RULES,
                         still=lambda: load_settings().target == origin and (holds is None or holds())):
            return True, ""
        values = load_settings()
        same_address = values.target == origin
        if self._engine is not None and not same_address and not self.panel.input.text().strip():
            # Another address given in the settings the request opened: the request is the user's to send there
            self.panel.input.setText(text)
            self._say(_tr("The request is back in the line below: send it again when you are ready."))
        return False, missing_words(values) if same_address and not values.has_consent else ""

    def show_tour(self) -> bool:
        """How FilterMate works: the AGENT section opened, and the tour told in its thread (welcome_tour.py), with
        or without a model: nothing is sent. An offer of the setup waiting in the thread stays: the tour ends on
        the same setup. True when it was told."""
        self._open_agent()  # first: what is said below must be in view
        return self._tour.show()

    def start_model_setup(self) -> bool:
        """After the setup: the agent looks at the project, asks its own questions and proposes more settings."""
        if self.chat_busy():
            self._say(_tr("Wait for the end of the request, then try again."), error=True)
            return False
        self._on_send(_tr("Help me set FilterMate up for my computer and my data: look at what this project holds, "
                          "ask me a few questions, then propose the settings."))
        return True

    def _settings_link_tool(self, arguments) -> dict:
        """show_settings_link: a button in the thread, to a tab of the agent settings or to a setting."""
        from ...core.agent.settings_reference import get as get_setting
        from ...core.agent.tool_catalog import SETTINGS_TAB_ALIASES, SETTINGS_TABS
        target = str(arguments.get("target", ""))
        target = SETTINGS_TAB_ALIASES.get(target, target)  # a tab named as before 5.1.4
        draft = None
        if arguments.get('source') is not None:
            if target != 'sources' or not isinstance(arguments['source'], dict):
                raise ToolFailure('source is a draft for target sources only')
            from ...core.agent.sources import source_draft
            try:
                draft = source_draft(**arguments['source'])
            except (TypeError, ValueError) as exc:
                raise ToolFailure(str(exc)) from None
        if target == "setting":
            try:
                row = get_setting(plugin_settings.settings_rows(), str(arguments.get("path") or ""))
            except LookupError as exc:
                raise ToolFailure(str(exc)) from None
            from ..widgets.json_view.labels import where  # as the tree writes it
            label = _tr("Show in the configuration: {}").format(one_line(where(row["where"]), 120))
            path = row["path"]
            self._links.append(lambda: self._reveal_setting(path))
        elif target == "feedback":
            from ...core.agent.tool_catalog import FEEDBACK_FORMS
            from ..widgets.agent_panel import FEEDBACK_ENTRIES
            form = str(arguments.get("form") or "")
            if form not in FEEDBACK_FORMS:
                raise ToolFailure(f"form must be one of {', '.join(FEEDBACK_FORMS)}.")
            words = dict(FEEDBACK_ENTRIES)[form]  # the entry of Vector > FilterMate, already translated
            label = _tr("Open the feedback page: {}").format(QCoreApplication.translate("FilterMate", words))
            self._links.append(lambda: self._open_feedback(form, "agent-chat"))
        elif target in SETTINGS_TABS:
            panel_words = {"provider": "Model", "sources": "Sources", "permissions": "Permissions",
                           "memory": "Memory & history",
                           "integrations": "Integrations"}  # the titles of the tabs, already translated
            names = {key: QCoreApplication.translate("AgentPanel", word) for key, word in panel_words.items()}
            label = _tr("Open the settings: {}").format(names[target])
            if draft is not None:
                label = _tr('Review and add source: {}').format(draft['title'] or urlsplit(draft['address']).hostname)
                self._links.append(lambda: self.open_settings(tab='sources', source_draft=draft))
            else:
                self._links.append(lambda: self.open_settings(tab=target))
        else:
            raise ToolFailure(f"Unknown target {target!r}.")
        click = self._links[-1]
        self.panel.add_link(label, click)
        return {"shown": label}

    def _search_data_sources_tool(self, arguments) -> dict:
        return self._web_search_tool(arguments, 'search_data_sources')

    def _search_skills_tool(self, arguments) -> dict:
        return self._web_search_tool(arguments, 'search_skills')

    def _search_processing_extensions_tool(self, arguments) -> dict:
        return self._web_search_tool(arguments, 'search_processing_extensions')

    def _search_geospatial_references_tool(self, arguments) -> dict:
        return self._web_search_tool(arguments, 'search_geospatial_references')

    @staticmethod
    def _diagnose_processing_tool(arguments, *, search_offered=False) -> dict:
        from .agent_processing import diagnose
        return diagnose(arguments, search_offered=search_offered)

    @staticmethod
    def _processing_catalogue_tool(arguments) -> dict:
        from .agent_processing import catalogue_tool
        return catalogue_tool(arguments)

    def _open_processing_catalogue(self) -> None:
        from .agent_processing import open_catalogue
        open_catalogue(self)

    def _open_library(self) -> None:
        from .agent_library import open_library
        open_library(self)

    def _propose_processing_tool(self, arguments, *, require_layout=False) -> dict:
        from .agent_processing import propose
        return propose(self, arguments, require_layout=require_layout)

    def _propose_service_area_tool(self, arguments) -> dict:
        return self._propose_processing_tool({"service_area": arguments})

    def _propose_panels_tool(self, arguments) -> dict:
        from .agent_panels import propose
        return propose(self, arguments)

    def _show_plan_tool(self, arguments) -> dict:
        from .agent_panels import plan
        return plan(self, arguments)

    def _propose_skill_tool(self, arguments) -> dict:
        from .agent_your_skills import propose
        return propose(self, arguments)

    def why_no_skill_from_chat(self) -> str:
        """Why the conversation cannot be kept as a skill now, "" when it can (the menu of « Your skills »)."""
        values = load_settings()
        if not values.ready:
            return QCoreApplication.translate("AgentChat", "Connect to FilterMate in the agent settings.")
        if values.rules.get(PROPOSE_SKILL) == "never":
            return _tr("This needs a tool that is turned off in the Tools tab of the agent settings.")
        if self.chat_busy():
            return QCoreApplication.translate("AgentChat", "Wait for the end of the request, then try again.")
        if not any(item.get("kind") == "user" for item in self._transcript):
            return _tr("Ask the agent something first: this conversation is empty.")
        # what the next request knows of: not a thread the agent starts afresh from, nor a request left unanswered
        since = self._transcript[getattr(self, "_recap_from", 0):]
        asked = next((index for index, item in enumerate(since) if item.get("kind") == "user"), None)
        if asked is None:
            return _tr("The agent no longer remembers the conversation above: ask it something first.")
        if not any(item.get("kind") in ("text", "action") for item in since[asked:]):
            return _tr("The agent has not answered yet: send your request again first.")
        from ...adapters.agent import skill_sources
        from ...core.agent.skills import MAX_EXTRA
        try:
            if skill_sources.full():
                return _tr("You have {limit} skills, the most that are read: remove one first.").format(limit=MAX_EXTRA)
        except OSError:
            pass  # said by the form
        return ""

    def save_chat_as_skill(self) -> bool:
        """The request to write a skill from the conversation: an ordinary one, that brings ``propose_skill``."""
        if self.why_no_skill_from_chat():
            return False
        self.panel.show_thread()
        return self._on_send(_tr("Save this conversation as a skill."), rules=SKILL_RULES)

    def _propose_processing_extension_tool(self, arguments) -> dict:
        from .agent_processing import propose_extension
        return propose_extension(self, arguments)

    @staticmethod
    def _processing_history_tool(arguments) -> dict:
        from .agent_processing import history_tool
        return history_tool(arguments)

    @staticmethod
    def _bathymetry_sources_tool(arguments) -> dict:
        from ...adapters.agent import source_metadata
        from ...core.agent.bathymetry import sources

        try:
            answer = sources(**arguments)
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        grid = answer.get("grid_request")
        if grid:
            source_metadata.remember(grid["source"], "", "grid_download", [{
                "id": "gmrt-" + grid["product"], "title": "GMRT global elevation grid", "publisher": "GMRT Synthesis",
                "page": "https://www.gmrt.org/services/gridserverinfo.php",
                "grid_product": grid["product"], "metadata": {"requested_bbox": grid["bbox"]},
                "resources": [{"url": grid["url"], "format": grid["format"]}],
            }])
        return answer

    def _web_search_tool(self, arguments, tool_name) -> dict:
        from ...core.agent.source_search import SourceSearchError, processing_search_link, search_url
        values = load_settings()
        if not any(source.kind == KIND_WEB_SEARCH for source in enabled(
                all_sources(custom_from_json(values.custom_sources)), values.enabled_sources)):
            raise ToolFailure('Web source search is disabled. The user enables web_search in Sources first.')
        from ...adapters.agent import source_search
        search = getattr(source_search, tool_name)
        query = arguments.get('query')
        limit = arguments.get('limit', 5)
        try:
            processing = tool_name == 'search_processing_extensions'
            source = arguments.get('source')
            url = processing_search_link(query, source) if processing else search_url(query)
        except SourceSearchError as exc:
            raise ToolFailure(str(exc)) from None
        try:
            if processing:
                answer = search(query, limit, source)
                if source == 'qgis_plugins':
                    self._link_qgis_plugin_candidates(answer.get('results', ()))
                return answer
            if tool_name == 'search_geospatial_references':
                return search(query, limit, arguments['kind'])
            return search(query, limit)
        except SourceSearchError as exc:
            self._link_source_page(_tr('Open this search in the browser'), url)
            raise ToolFailure(str(exc)) from None

    def _link_qgis_plugin_candidates(self, candidates):
        from ...core.agent.source_search import qgis_plugin_url
        from .agent_processing import plugin_state_label

        for candidate in candidates:
            plugin_id = candidate.get('plugin_id', '')
            url = qgis_plugin_url(plugin_id)
            if not url or url != candidate.get('url'):
                continue
            title = one_line(candidate.get('title', ''), 100) or plugin_id
            version = one_line(candidate.get('version', ''), 40)
            state = candidate.get('local_plugin')
            status = plugin_state_label(state) if state else ''
            label = ' · '.join(word for word in (title, version, 'plugins.qgis.org', status) if word)
            self._link_source_page(label, url, tooltip=url)

    def _link_source_page(self, label, url, *, tooltip=''):
        def open_page():
            from qgis.PyQt.QtCore import QUrl
            from qgis.PyQt.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl(url))

        self._links.append(open_page)
        self.panel.add_link(label, open_page, tooltip=tooltip)

    @staticmethod
    def _open_feedback(form: str, ref: str) -> None:
        """A form of the feedback page of the site, in the browser: nothing is sent by the plugin itself."""
        from ...infrastructure import feedback_forms
        feedback_forms.open_form(form, ref)

    def _reveal_setting(self, path: str) -> None:
        manager = getattr(self._parent_widget, '_config_model_manager', None)
        if manager is None or not manager.reveal_setting(path):
            self._say(_tr("This setting is not shown in the configuration tree."), error=True)

    def open_settings(self, tab: str = "", source_draft=None) -> bool:
        """Ask for the settings; True when saved.

        Not while a request or a recipe runs, nor while its conversation is made (the link of an earlier error card
        stays clickable): another model would leave that request going on without its conversation, or the
        conversation would be made of the former settings. Nor during a look at the map: it may be renewing the session
        of the account, which the page of the account could then neither read nor change.
        """
        if self._building or self._replaying or self._look.busy or (self._engine is not None and self._engine.busy):
            self._say(_tr("Stop the request, or wait for its end, to open the settings."), error=True)
            return False
        return self._settings_dialog(tab, source_draft=source_draft) if source_draft is not None else self._settings_dialog(tab)

    def _settings_dialog(self, tab: str = "", source_draft=None) -> bool:
        """The settings dialog; True when saved. Not while the account is read, some seconds at most: its page waits for
        the answer in an event loop under the one of the dialog, and could do nothing before it is closed."""
        if self.welcome_cloud().busy:
            self._say(_tr("Stop the request, or wait for its end, to open the settings."), error=True)
            return False
        from .agent_former_keys import offer_to_delete  # here: used once, and the tests load this file alone
        # A dialog, as the settings that follow, never a card of the thread
        offer_to_delete((lambda title, text: ask_plain(self._parent_widget, title, text))
                        if self._ask_user == self._ask_yes_no else self._ask_user, self._say)
        values = load_settings()
        protected = set(read_protected())
        project_layers = sorted(((layer.id(), layer.name(), layer.id() in protected)
                                 for layer in QgsProject.instance().mapLayers().values()), key=lambda row: row[1].lower())
        memory, memory_error = None, ""
        try:
            memory = read_memory()
        except UnreadableMemory as exc:  # the tab says so, and writes nothing
            memory_error = str(exc)
        try:  # the layers a request counts, in its order: the tab then says what a request sends
            active_layer = self._active_layer()
            memory_sources, memory_active = project_sources(
                [row.get("layer_id", "") for row in self._layer_rows()],
                active_layer.id() if active_layer is not None else "")
        except Exception:  # the tab then offers the notes for every project only
            logger.debug("Agent: sources of the project not read for the memory", exc_info=True)
            memory_sources, memory_active = [], ""
        from ..styles import accent_color  # here: the tests of the controller load it without the styles
        dialog = AgentSettingsDialog(values, target_of, self._parent_widget, tester=self._test_source,
                                     databases=qgis_databases(),
                                     project_layers=project_layers,
                                     memory=memory, memory_error=memory_error, memory_sources=memory_sources,
                                     memory_active=memory_active, memory_file=str(memory_path() or ""),
                                     designer=self._designer_mode, followup=self.panel.followup_mode,
                                     accent=accent_color.mode(), auto_accent=accent_color.auto_accent(),
                                     custom_accent=accent_color.custom_color(),
                                     export_folder=str(self._configured_export_folder() or ""),
                                     folder_chooser=self._choose_export_folder,
                                     microphone_setup=lambda: self._speech_controller().settings(),
                                     cloud_library=(self._favorites_service(), self._refresh_recipes),
                                     cloud_account=self.welcome_cloud().account(),
                                     confirm=None if self._ask_user == self._ask_yes_no else self._ask_user,
                                     tools=[(tool.name, tool.title or tool.name, risk_of(tool))
                                            for tool in chat_tools() if tool.name not in AGENT_OWN | DISABLED_TOOLS])
        if tab == CONNECT_TAB:
            tab = MODEL_TAB if values.has_key else ACCOUNT_TAB
        if tab:
            dialog.select_tab(tab)
        if source_draft is not None:
            dialog.prefill_source(source_draft)
        try:
            self._settings_open = True
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            target = dialog.chosen_target()
            # Who the conversation is with: another one cannot continue it. (Another account closes it by itself:
            # ``_cloud_before_change``.)
            same_model = (dialog.chosen_model(), dialog.base_url.text().strip(), dialog.consent.isChecked(), target) == (
                values.model, values.base_url, values.consent, values.consent_target)
            # What it is offered: other tools need another conversation with the model, under the same thread.
            offered = (dialog.send_values.isChecked(), dialog.chosen_sources(), dialog.chosen_custom_sources(),
                       dialog.expert_python.isChecked(), dialog.tool_families.isChecked(),
                       dialog.haiku_optimized.isChecked(), dialog.chosen_automatic())
            same_tools = offered == (values.send_values, values.enabled_sources, values.custom_sources,
                                     values.expert_python, values.tool_families,
                                     getattr(values, 'haiku_optimized', False), getattr(values, 'model_auto', False))
            save_settings(AgentSettings(model=dialog.chosen_model(),
                                        base_url=dialog.base_url.text().strip(), consent=dialog.consent.isChecked(),
                                        send_values=dialog.send_values.isChecked(), enabled_sources=dialog.chosen_sources(),
                                        custom_sources=dialog.chosen_custom_sources(),
                                        consent_target=target,
                                        expert_python=dialog.expert_python.isChecked(),
                                        tool_families=dialog.tool_families.isChecked(),
                                        haiku_optimized=dialog.haiku_optimized.isChecked(),
                                        model_auto=dialog.chosen_automatic(),
                                        tool_rules=json.dumps(dialog.chosen_tool_rules()),
                                        standing=json.dumps(dialog.chosen_standing()),
                                        memory=dialog.memory_enabled.isChecked(),
                                        keep_request_history=dialog.keep_history.isChecked()))
            memory_changes = dialog.memory_changes()
            try:  # on the file as it is now: another QGIS may have written it since the dialog opened
                if memory_changes:  # nothing changed: the file is not read, and one that cannot be is not an error here
                    change_memory(memory_changes)
            except (ValueError, OSError) as exc:  # the other settings are saved; the notes stay as they were
                self._say(_tr("The memory could not be saved: {}").format(exc), error=True)
            self._policy.rules = load_settings().rules
            self._policy.standing = self._standing_of(load_settings())
            if project_layers:
                write_protected(dialog.chosen_protected())
            self.panel.set_followup_mode(dialog.chosen_followup(), persist=True)
            accent_color.set_mode(dialog.chosen_accent(), dialog.chosen_custom_accent())
            self.panel.refresh_accent()  # at once, in the thread that is open
            designer = dialog.chosen_designer()
        finally:
            self._settings_open = False
            self.welcome_cloud().settings_closed()  # before the box goes: its page of the account is not to go with it
            dialog.deleteLater()
        if not same_model:
            self._reset_view()  # another model cannot continue this conversation
        elif not same_tools:
            self._restart_engine()  # the thread stays: a source ticked on the advice of the agent is asked again
        self._on_designer_mode_changed(designer)  # restarts the conversation with other tools, once
        self._refresh_ready()
        return True

    def _cloud_before_change(self, origin: str) -> bool:
        """Archive the old account's conversation before activating a new credential."""
        if load_settings().target == origin:
            if self._cloud_account_in_use(origin):
                return False
            self._reset_view()
            self._cloud_cost.stop()
            self.panel.set_units(None)  # those of the account left
        return True

    def _cloud_account_in_use(self, origin: str) -> bool:
        """Something runs under the account of ``origin``: its conversation cannot be put away before the end. Not a
        request that opened the settings: it waits for them, and goes with what they leave."""
        return load_settings().target == origin and (
            self._replaying or self._look.busy or (self._engine is not None and self._engine.busy)
            or (self._building and not self._settings_open))

    def apply_agent_options(self, change) -> None:
        """Make ``change`` (core/agent/agent_options.Change) to the settings as the settings dialog would: other sources
        start another conversation with the model under the same thread, another model as well."""
        from ...core.agent.agent_options import apply_change
        values = load_settings()
        changes = {"enabled_sources": apply_change(values.enabled_sources, change)}
        if change.model == AUTOMATIC_MODEL:
            changes["model_auto"] = True  # the model stays, to answer when the service does not choose
        elif change.model:
            changes["model"], changes["model_auto"] = change.model, False
        wanted = replace(values, **changes)
        save_settings(wanted)
        if wanted.model != values.model:
            # Another conversation with another model, under the same thread (2026-11-16, review: clearing it
            # wiped the answer that said so): it is not told what came before, and what was allowed is asked again.
            self._restart_engine()
            self._policy.forget()
            self._forget_costs()
            self._recap_from = len(self._transcript)
            self._say(_tr("The conversation goes on with {}; it is not told what came before.").format(
                destination_text(wanted.model)))
        elif (wanted.enabled_sources, wanted.model_auto) != (values.enabled_sources, values.model_auto):
            # Other tools, or the choice of the model given to the service or taken back: another conversation with the
            # model, under the same thread, which takes up the one kept.
            self._restart_engine()
            self._forget_costs()
        self._refresh_ready()

    def _choose_export_folder(self, parent=None):
        """The folder of the exports, asked from the settings (the Permissions tab): its path, None when none was
        chosen. Not while the agent works: an export under way would change folder."""
        if self.chat_busy():
            self.panel.set_status(_tr('Wait for the current request to finish before changing the export folder.'))
            return None
        from .agent_exports import choose_export_folder
        with self.panel.hold_queued():
            path = choose_export_folder(parent if parent is not None else self.panel)
        if path is not None:
            self.panel.set_status(_tr('Default export folder: {}').format(path))
        return path

    @staticmethod
    def _configured_export_folder():
        from ...filtermate_api.config import configured_export_root
        return configured_export_root()

    def _agent_export_root(self):
        """Choose lazily at the first actual export; constructing handlers must never open a dialog."""
        from ...filtermate_api.config import configured_export_root
        path = configured_export_root()
        if path is not None:
            return path
        from .agent_exports import choose_export_folder
        generation = self._memory_generation
        with self.panel.hold_queued(), self._activity('waiting'):
            path = choose_export_folder(self.panel)
        if path is None or generation != self._memory_generation or self._abandoned:
            raise ToolFailure(_tr('Export cancelled. Choose a default export folder in the agent settings (Permissions tab) to export.'))
        return path

    def _fill_options(self) -> None:
        """The menu "⋯" opens: the sources ticked, the models of FilterMate Cloud (once the agent can answer), as the
        settings hold them; Save project and layers when some layers live in the temporary folder of QGIS."""
        values = load_settings()
        sources = [(source.id, source.title)
                   for source in list(all_sources(custom_from_json(values.custom_sources))) + list(qgis_databases())
                   if source.id in values.enabled_sources]
        models, elsewhere = models_offered(values, MODEL_SUGGESTIONS) if values.ready else ([], [])
        automatic = chooses_model(values)
        offered = {"automatic": automatic} if models and offers_automatic(values) else {}
        if offered and offers_more_power(values):
            offered["more_power"] = self._more_power
        self.panel.fill_options(sources, [(model, model == values.model and not automatic) for model in models],
                                elsewhere=elsewhere, **offered)
        try:
            from ...adapters.agent import data_store
            pending = bool(data_store.pending_layers(QgsProject.instance()))
        except Exception:  # the entry stays as it was: a menu never fails to open
            logger.debug("Agent: the layers of the temporary folder could not be counted", exc_info=True)
            pending = True
        self.panel.save_project_action.setEnabled(pending)
        self.panel.save_project_action.setToolTip(
            "" if pending else _tr("No layer of the agent lives in the temporary folder of QGIS."))

    def _click_option(self, change) -> None:
        """A click in the menu: applied at once, or when the request or the recipe under way ends (its tools stay
        meanwhile)."""
        if self.chat_busy():
            self._pending_options.append(change)
            self.panel.set_status(_tr("Applied when the request under way ends."))
            return
        self.apply_agent_options(change)

    def _on_source_toggled(self, source_id: str, on: bool) -> None:
        from ...core.agent.agent_options import Change
        self._click_option(Change(sources_on=(source_id,)) if on else Change(sources_off=(source_id,)))

    def _on_model_chosen(self, model: str) -> None:
        """Another model of FilterMate Cloud, from the menu."""
        from ...core.agent.agent_options import Change
        self._click_option(Change(model=model))

    def _on_more_power_picked(self, on: bool) -> None:
        """More power for the next request, ticked or unticked in the menu: it goes with that request (``_on_send``), and
        is no setting. The messages that wait already were sent without it."""
        self._more_power, self._queued_before_tick = bool(on), self.panel.queued_texts

    def _options_sources(self, values: AgentSettings):
        return list(all_sources(custom_from_json(values.custom_sources))) + list(qgis_databases())

    def _agent_options_tool(self, _arguments) -> dict:
        """agent_options: what the agent reaches, as the settings hold it."""
        from ...core.agent.agent_options import options_view
        values = load_settings()
        return options_view(self._options_sources(values), values.enabled_sources)

    def _turn_off_options_tool(self, arguments) -> dict:
        """turn_off_agent_options: queued, made when the request ends (its tools stay meanwhile)."""
        from ...core.agent.agent_options import Change, plan_off
        if not arguments.get("sources"):
            raise ToolFailure("Name the sources to untick.")
        values = load_settings()
        try:
            change, answer = plan_off(self._options_sources(values), values.enabled_sources,
                                      arguments.get("sources") or [])
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        if change != Change():
            self._pending_options.append(replace(change, by_agent=True))
        return dict(answer, applies="after this request")

    def _turn_on_options_tool(self, arguments) -> dict:
        """turn_on_agent_options, once the user said yes: queued, made when the request ends."""
        from ...core.agent.agent_options import Change, plan_on
        if not arguments.get("sources"):
            raise ToolFailure("Name the sources to tick.")
        values = load_settings()
        try:
            change, answer = plan_on(self._options_sources(values), values.enabled_sources,
                                     arguments.get("sources") or [])
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        if change != Change():
            self._pending_options.append(replace(change, by_agent=True))
        return dict(answer, applies="after this request")

    def _turn_on_question(self, change) -> str:
        """What turning on means, for the user to decide: each source with its group, where a connector sends what
        the agent asks."""
        from ...core.agent.sources import source_group
        values = load_settings()
        sources = {source.id: source for source in self._options_sources(values)}
        titles = dict(source_group_titles())
        lines = []
        for source_id in change.sources_on:
            source = sources.get(source_id)
            if source is None:
                continue
            line = f"• {one_line(source.title, 100)} ({titles.get(source_group(source), '')})"
            if source.is_connector:
                line += " — " + _tr("sends what the agent asks to {}").format(
                    one_line(urlsplit(source.address).netloc or source.address, 100))
            elif source.kind == KIND_WEB_SEARCH:
                line += ' — ' + _tr('sends the search query to DuckDuckGo; result sites are not visited')
            lines.append(line)
        return _tr("The agent wants to turn these on:\n{}\n\nDo you agree?").format("\n".join(lines))

    def _turn_off_question(self, source_ids) -> str:
        """The sources the agent would untick, by their titles."""
        titles = {source.id: source.title for source in self._options_sources(load_settings())}
        return _tr("The agent wants to turn these off:\n{}\n\nDo you agree?").format("\n".join(
            f"• {one_line(titles.get(source_id, source_id), 100)}" for source_id in source_ids))

    def _apply_pending_options(self) -> None:
        """The changes the agent made during the request that ended, over the settings as they are now."""
        pending, self._pending_options = self._pending_options, []
        for change in pending:
            self.apply_agent_options(change)

    def tools_and_handlers(self, values: AgentSettings, for_chat: bool = True):
        """The tools of the plugin under the ticks of the settings, without those of the external connectors.

        ``for_chat``: False for a recipe played again, which gets no connector: in the chat, load_skill lists the
        connectors the user ticked (``connector-...``), and nothing connects before the model loads one.
        """
        active = enabled(all_sources(custom_from_json(values.custom_sources)) + qgis_databases(),
                         values.enabled_sources)
        kinds = {source.kind for source in active}
        accessor = self._accessor()
        configured = accessor.configured_domains()  # portals allowed in the configuration file count as ticked
        configured_kinds = {name: kind for name, (kind, _) in parse_extra_domains(configured).items()}
        configured_names = list(configured_kinds)
        searched = [name for name, kind in configured_kinds.items() if kind not in (KIND_STAC,) + NO_DATA_KINDS]
        data_sources = [source for source in active if not source.is_connector and source.kind != KIND_DATABASE]
        databases = {source.id: source.address for source in active if source.kind == KIND_DATABASE}
        left_out = {name for name, rule in values.rules.items() if rule == "never"} | DISABLED_TOOLS
        if {"apply_filter", "export_layers"} & left_out:
            left_out.add(FILTER_AND_EXPORT_ZIP)
        if "propose_processing" in left_out and PROPOSE_PROCESSING_MAP not in values.rules:
            left_out.add(PROPOSE_PROCESSING_MAP)
        if not values.send_values:
            left_out.update(VALUES_TOOLS)
        if not values.expert_python:
            left_out.update((RUN_PYTHON, RUN_CHART_CODE))
        from ...adapters.agent.chart_renderer import available as charts_available
        if not charts_available():
            left_out.add(RUN_CHART_CODE)
        if not values.send_values:
            left_out.add(VIEW_MAP)  # an image of the map shows its labels and symbols: a value as much as a field
        if not kinds - {KIND_MCP, KIND_STAC, *NO_DATA_KINDS} and not searched:
            left_out.add(OPEN_DATA_TOOL)
            left_out.add(SEARCH_DATASETS)
        if OPEN_DATA_TOOL in left_out:
            left_out.update({SEARCH_DATASETS, CHECK_DATASET_FILE} - values.rules.keys())
        if not (kinds | set(configured_kinds.values())).intersection(FILE_CATALOGUE_KINDS):
            left_out.add(CHECK_DATASET_FILE)
        if KIND_WEB_SEARCH not in kinds or not for_chat:
            left_out.update({'search_data_sources', 'search_skills', 'search_processing_extensions',
                             'search_geospatial_references'})
        if not kinds & set(SERVICE_KINDS) and not set(configured_kinds.values()) & set(SERVICE_KINDS):
            left_out.add(SERVICE_TOOL)
        if KIND_STAC not in kinds:
            left_out.add(IMAGERY_TOOL)
        if KIND_XYZ not in kinds and KIND_XYZ not in configured_kinds.values():
            left_out.add(BASEMAP_TOOL)
        if KIND_ELEVATION not in kinds:
            left_out.add(ELEVATION_TOOL)
        if KIND_OVERPASS not in kinds and KIND_OVERPASS not in configured_kinds.values():
            left_out.add(OSM_TOOL)
        if KIND_POPULATION not in kinds:
            left_out.add(POPULATION_TOOL)
        if KIND_GEOCODER not in kinds and KIND_GEOCODER not in configured_kinds.values():
            left_out.add(PLACE_TOOL)
        if for_chat and not _holds_web_service_layers():
            # Nothing to copy: it would only weigh on every request of the chat. A recipe always has it.
            left_out.add(COPY_TOOL)
        if not databases or not for_chat:
            left_out.update((LIST_TABLES, ADD_TABLE))
        # the tools a setting brings after the others (lot 4 of the token diet: the start stays alike for the cache)
        tools = stable_order([tool for tool in chat_tools(chat_descriptions=for_chat) if tool.name not in left_out])
        offered = {tool.name for tool in tools}
        skill_approved = skill_declined = None
        try:  # the skills of the profile and of the project folder, read again (the project may have changed)
            from ...adapters.agent.skill_sources import (
                approved as skill_approved, declined as skill_declined, refresh as refresh_skills)
            refresh_skills()
        except Exception:
            logger.debug("Agent: skills from elsewhere not read", exc_info=True)
        # load_skill lists the skills the tools offered allow (pyqgis: the expert mode on); of a skill from elsewhere
        # the user has not allowed, its name only (and that they declined it, once they did); no load_skill without
        # a skill to list
        tools = with_skill_tool(tools, offered, skill_approved, declined=skill_declined)
        rows = [(entry.name, entry.line) for entry in connector_entries(active)] if for_chat else []
        if rows:
            # The connectors are loaded through load_skill. Where it is gone (turned off in the Tools tab, no skill to
            # list), it stays for them alone: "never" for a connector is unticking it in the Sources tab.
            if any(tool.name == LOAD_SKILL for tool in tools):
                listed = skill_tool(offered, skill_approved, connectors=rows, declined=skill_declined)
                tools = [listed if tool.name == LOAD_SKILL else tool for tool in tools]
            else:
                tools = list(tools) + [skill_tool(set(), None, connectors=rows, with_skills=False)]
        # A connector alone does not open the web to add_layer, nor does a basemap: only a data source the user
        # ticked does.
        opens_web = (any(source.kind not in NO_FILE_KINDS for source in data_sources)
                     or any(kind not in NO_FILE_KINDS for kind in configured_kinds.values()))
        self._last_opens_web = opens_web  # the engine copies it when it builds its own handlers
        aliases = platform_aliases(data_sources)
        domains = ",".join(item for item in (platform_domains(active), configured) if item)
        if for_chat:
            self._catalogue_sources = aliases, domains
        handlers = build_handlers(accessor, self._agent_export_root, share_values=values.send_values,
                                  allow_remote_sources=opens_web,
                                  # The panel shows a cross filter of a request of the chat only: a recipe (live
                                  # or not) must not change the layer under the user's hands.
                                  follow_panel=for_chat,
                                  request_text=(lambda: getattr(self, "_last_request", "")) if for_chat else None,
                                  # By the names a model knows them by, only: the address of a service the user
                                  # added would come back in the words of a refusal ("Enabled: ...").
                                  platforms=[model_name(source) for source in data_sources] + configured_names,
                                  platform_aliases=aliases, extra_domains=domains)
        if for_chat and any(tool.name == "processing_history" for tool in tools):
            for name in ("describe_layer", "layer_statistics"):
                if name in handlers:
                    handlers[name] = _with_recorded_run(handlers[name])
        policy = getattr(self, "_policy", None)
        if for_chat and policy is not None:
            # What the policy of the chat recognizes as a source the user enabled: the names these handlers accept,
            # with their kind (core/agent/permissions.py, SOURCE_KINDS). A recipe gets none.
            enabled_kinds = {model_name(source).lower(): source.kind for source in data_sources}
            for name, kind in configured_kinds.items():
                enabled_kinds.setdefault(name.lower(), kind)
            for identifier in databases:
                enabled_kinds.setdefault(identifier.lower(), KIND_DATABASE)
            policy.sources = enabled_kinds
            # add_layer reads alone only on the very host of a source of data ticked (not a basemap, a geocoder...):
            # an address a model read in a dataset, a page or a tool result, on another host, stays asked in Act.
            addresses = ([source.address for source in data_sources if source.kind not in NO_FILE_KINDS]
                         + [name for name, kind in configured_kinds.items() if kind not in NO_FILE_KINDS])
            policy.hosts = frozenset(host for host in (
                https_host(address if "://" in address else "https://" + address) for address in addresses) if host)
        if policy is not None and for_chat:
            _hold_to_known_sites(policy, handlers, data_sources, configured_kinds)
        handlers.update(settings_handlers(offered, self._approve_skill))
        profile_export = handlers.get('export_settings_profile')
        if profile_export is not None:
            def export_profile(arguments):
                self._agent_export_root()
                return profile_export(arguments)
            handlers['export_settings_profile'] = export_profile
        handlers[UNDO_AGENT_STEP] = self._undo_tool
        handlers[RUN_PYTHON] = self._python_tool
        handlers[VIEW_MAP] = self._view_map_tool
        if any(tool.name in ("open_layout", "preview_atlas", "flash_features", "set_active_layer", "show_message")
               for tool in tools):
            from ...adapters.public_api.gui_control import chat_handlers as gui_handlers
            handlers.update(gui_handlers())
        if any(tool.name in ('qgis_capabilities', 'control_qgis') for tool in tools):
            from ...adapters.public_api.qgis_interface import chat_handlers as interface_handlers
            controls = interface_handlers(self._schedule_interface_handoff)
            handlers.update(controls)
        handlers[ADD_NOTE] = self._add_note_tool
        handlers[REMOVE_NOTE] = self._remove_note_tool
        handlers[CREATE_WIDGET] = lambda arguments: self._create_widget_tool(arguments,
                                                                                share_values=values.send_values)
        handlers[REMOVE_WIDGET] = lambda arguments: self._remove_widget_tool(arguments,
                                                                              share_values=values.send_values)
        for name in ("create_module", "set_module", "remove_module", "split_module", "set_widget"):
            handlers[name] = lambda arguments, tool=name: self._module_tool(tool, arguments, values.send_values)
        handlers[SHOW_CHART] = lambda arguments: self._charts.show_chart(arguments, share_values=values.send_values)
        handlers[RUN_CHART_CODE] = lambda arguments: self._charts.run_chart_code(arguments,
                                                                                 share_values=values.send_values)
        handlers[EXPORT_CHART] = lambda arguments: self._charts.export_chart(arguments, self._agent_export_root)
        handlers[CHART_TO_LAYOUT] = lambda arguments: self._charts.add_to_layout(arguments)
        handlers["show_infographic"] = lambda arguments: self._charts.show_infographic(
            arguments, share_values=values.send_values)
        handlers["export_infographic"] = lambda arguments: self._charts.export_infographic(arguments, self._agent_export_root)
        handlers[SHOW_CODE] = self._show_code_tool
        handlers[SAVE_RECIPE] = self._save_recipe_tool
        handlers[REMOVE_RECIPE] = self._remove_recipe_tool
        handlers[RUN_RECIPE] = self._run_recipe_tool
        handlers[ASK_USER] = self._ask_user_tool
        handlers["show_settings_link"] = self._settings_link_tool
        handlers['search_data_sources'] = self._search_data_sources_tool
        handlers['search_skills'] = self._search_skills_tool
        handlers['search_processing_extensions'] = self._search_processing_extensions_tool
        handlers['search_geospatial_references'] = self._search_geospatial_references_tool
        extension_search_offered = any(tool.name == 'search_processing_extensions' for tool in tools)
        handlers['diagnose_processing'] = lambda args: self._diagnose_processing_tool(
            args, search_offered=extension_search_offered)
        handlers['processing_catalogue'] = self._processing_catalogue_tool
        handlers['propose_processing'] = self._propose_processing_tool
        handlers[PROPOSE_PANELS] = self._propose_panels_tool
        handlers[SHOW_PLAN] = self._show_plan_tool
        handlers[PROPOSE_SKILL] = self._propose_skill_tool
        handlers[DESCRIBE_MODULE] = lambda arguments: self._describe_module_tool(arguments, values.send_values)
        handlers[PROPOSE_PROCESSING_MAP] = lambda args: self._propose_processing_tool(args, require_layout=True)
        handlers['propose_processing_chain'] = self._propose_processing_tool
        handlers['propose_service_area'] = self._propose_service_area_tool
        handlers['propose_processing_extension'] = self._propose_processing_extension_tool
        handlers['processing_history'] = self._processing_history_tool
        handlers['bathymetry_sources'] = self._bathymetry_sources_tool
        handlers[AGENT_OPTIONS] = self._agent_options_tool
        handlers[TURN_OFF_OPTIONS] = self._turn_off_options_tool
        handlers[TURN_ON_OPTIONS] = self._turn_on_options_tool
        handlers[LIST_TABLES] = lambda arguments: self._list_tables_tool(databases, arguments)
        handlers[ADD_TABLE] = lambda arguments: self._add_table_tool(databases, arguments)
        # The note asks the model to load a skill: not when load_skill is turned off.
        if "apply_filter" in handlers and any(tool.name == LOAD_SKILL for tool in tools):
            handlers["apply_filter"] = self._offering_tuning(handlers["apply_filter"])
        if for_chat and "zoom_to" in handlers:
            basemaps = ([model_name(source) for source in data_sources if source.kind == KIND_XYZ]
                        + [name for name, kind in configured_kinds.items() if kind == KIND_XYZ])
            adding = next((tool for tool in tools if tool.name == BASEMAP_TOOL), None)
            adder = handlers.get(BASEMAP_TOOL) if adding is not None else None
            handlers["zoom_to"] = self._basemap_first("zoom_to", handlers["zoom_to"], adder, adding, basemaps)
            if "bookmark" in handlers:
                handlers["bookmark"] = self._basemap_first("bookmark", handlers["bookmark"], adder, adding, basemaps)
            zooming = next((tool for tool in tools if tool.name == "zoom_to"), None)
            for name in PLACE_TOOLS:
                if name in handlers and zooming is not None:
                    handlers[name] = self._showing_place(name, handlers[name], zooming)
        return tools, handlers, active

    def _showing_place(self, tool, add, zoom_spec):
        """A tool that adds a layer for a place (``PLACE_TOOLS``), zooming the map on that place once the layer is
        there when the map does not show it yet: the user sees the next layers come in, not the map of before
        (2026-12-01). Not when the user turned zoom_to off or has it asked; a zoom that fails leaves the layer and its
        answer as they are. The answer tells the model, which then needs no zoom_to."""
        from ...adapters.public_api.project_control import show_place

        def run(arguments):
            answer = add(arguments)
            if not isinstance(answer, dict) or answer.get("existing") or self._policy.verdict(zoom_spec, {}) != RUN:
                return answer
            try:
                shown = show_place(arguments.get("area"), arguments.get("extent_wkt") or "", arguments.get("crs") or "")
            except Exception:  # noqa: BLE001 - the layer is added: a zoom that fails is no failure of the tool
                logger.exception("Agent zoom on the place of %s failed", tool)
                return answer
            if not shown:
                return answer
            note = f"The map was zoomed on {shown} so the user sees the layers come in: no zoom_to is needed for it."
            return dict(answer, note=" ".join(part for part in (answer.get("note"), note) if part))
        return run

    def _basemap_first(self, tool, zoom, add_basemap, spec, basemaps):
        """zoom_to, or bookmark zoom (``tool``), on a project without any layer: QGIS would show nothing there and move
        to the first layer added.

        The default basemap of those the user enabled is added first when it would run without asking (in Act and
        Auto, a source the user ticked; allowed in the Tools tab or for the conversation), as a step of its own: its card, the history of the turn and a recipe
        name it, and the turn undoes it. Otherwise nothing is added behind the user's back and nothing zoomed: the
        answer says what is needed (2026-11-29). A project whose layers cannot be drawn gets nothing added: zoom_to
        says which layers and why. ``add_basemap`` and ``spec``: None when the chat does not offer that tool.
        """
        from ...adapters.public_api.project_control import (
            NO_LAYER, _settle_canvas, map_crs, project_is_empty, zoom_problem)
        from ...core.agent.basemaps import default_basemap, listed
        empty = NO_LAYER[0].upper() + NO_LAYER[1:] + "."

        def zooms(arguments) -> bool:
            if tool == "bookmark":
                if arguments.get("action") != "zoom":
                    return False
                wanted = " ".join(str(arguments.get("name") or "").split()).casefold()
                names = {mark.name().casefold() for mark in QgsProject.instance().bookmarkManager().bookmarks()}
                return wanted in names  # an unknown bookmark: the tool says which ones there are
            return not arguments.get("layer") and not zoom_problem(arguments.get("extent_wkt"), arguments.get("crs"))

        def run(arguments):
            self._zoom_arguments = None
            if not project_is_empty() or not zooms(arguments):
                return zoom(arguments)
            if add_basemap is None:
                if not basemaps:
                    raise ToolFailure(f"{empty} No basemap source is enabled: ask the user to add a layer, or to "
                                      "enable a basemap such as OpenStreetMap (show_settings_link, target sources).")
                raise ToolFailure(f"{empty} Ask the user to add a layer.")
            choice = default_basemap(basemaps)
            if not choice:
                raise ToolFailure(f"{empty} No worldwide basemap without a key is enabled ({', '.join(basemaps)}): call "
                                  "add_basemap with one that covers this place, then zoom_to again, or ask the user "
                                  "to add a layer.")
            verdict = self._policy.verdict(spec, {"platform": choice})
            if verdict != RUN:
                raise ToolFailure(f"{empty} Call add_basemap with platform {choice} first (the user is asked), then "
                                  f"{tool} again." if verdict == ASK else f"{empty} Ask the user to add a layer.")
            # An extent without its CRS is in the CRS of the map now: the basemap turns it to Web Mercator.
            asked = dict(arguments)
            if tool == "zoom_to" and asked.get("extent_wkt") and not asked.get("crs") and map_crs():
                asked["crs"] = map_crs()
            crs_before = QgsProject.instance().crs().authid()
            added, stopped = self._basemap_step(add_basemap, choice, empty)
            if asked != arguments:
                self._zoom_arguments = dict(asked)  # what a recipe keeps of this call (on_tool_end)
            found = listed(choice)
            told = f"the basemap {added.get('name') or choice}" + (f" ({found.attribution})" if found else "")

            def moved() -> str:
                now = QgsProject.instance().crs().authid()
                return (f" The project CRS changed from {crs_before} to {now} with it; undoing the turn puts "
                        f"{crs_before} back." if crs_before and now and now != crs_before else "")
            if stopped:
                _settle_canvas()  # the CRS the first layer gives the project, now rather than after the answer
                raise ToolFailure(f"Stopped: {told} was added, nothing was zoomed; undoing the turn removes it."
                                  + moved())
            try:
                answer = zoom(asked)
            except Exception as exc:  # whatever stops the zoom, the model is told the basemap is there
                if not isinstance(exc, ToolFailure):
                    logger.exception("Agent %s failed after its basemap was added", tool)
                why = str(exc) if isinstance(exc, ToolFailure) else "Unexpected error in QGIS: see the FilterMate log"
                raise ToolFailure(f"{why} ({told} was added first; undoing the turn removes it).{moved()}") from None
            return dict(answer, note=f"The map had no layer: {told} was added first; undoing the turn removes it."
                        + moved())
        return run

    def _basemap_step(self, add_basemap, choice, empty):
        """add_basemap for a zoom on an empty project, as a step of the turn of its own: its card and the line of the
        journal, a step of the history to undo, a step of a recipe (with the layer it made). ``(its answer, whether
        Stop was pressed meanwhile)``.

        Raises:
            ToolFailure: The basemap could not be added (nothing was).
        """
        from ...core.agent.tool_executor import bounded_json
        call = ToolCallPart(f"basemap-{time.monotonic_ns()}", BASEMAP_TOOL, {"platform": choice, "name": ""})
        stopped = []
        forget = on_abort(lambda: stopped.append(True))
        try:
            end = getattr(self._checkpoint, "end", None)
            if end is not None:
                end()  # the zoom's step ends here: what follows is the basemap's
            try:
                self._checkpoint.begin(call)
            except Exception:
                logger.exception("Agent undo point of a basemap failed")
                raise ToolFailure(f"{empty} The undo point of the basemap {choice} could not be made: nothing "
                                  "was added.") from None
            try:
                self.on_tool_start(call)
            except Exception:  # noqa: BLE001 - the thread only shows it
                logger.exception("Agent basemap step not shown")
            answer, failure = None, ""
            try:
                answer = add_basemap(dict(call.arguments))
            except ToolFailure as exc:
                from ...core.agent.tool_executor import _mask_for_model
                failure = _mask_for_model()(str(exc))
            except Exception:  # noqa: BLE001 - told as any tool would tell it
                logger.exception("Agent add_basemap failed")
                failure = "Unexpected error in QGIS: see the FilterMate log."
            result = ToolResultPart(call.call_id, failure or bounded_json(answer), is_error=bool(failure))
            try:
                self._checkpoint.end_call(call, result)
            except Exception:  # noqa: BLE001
                logger.exception("Agent undo point of a basemap could not close its step")
            try:
                self.on_tool_end(call, result)
            except Exception:  # noqa: BLE001
                logger.exception("Agent basemap step not shown")
            self._layers_before = tuple(self._project_layers())  # the zoom made no layer of its own
        finally:
            forget()
        if failure:
            raise ToolFailure(f"{empty} The basemap {choice} could not be added first: {failure}")
        return answer, bool(stopped)

    def _offering_tuning(self, handler):
        """apply_filter, its answer holding once per layer and conversation the note that has the model offer a
        slider or EXPLORING for a threshold (core/agent/exploring_drive.tuning_offer); never when the user turned
        both ways off in the Tools tab."""
        from ...core.agent.exploring_drive import tuning_offer
        offered = self._tuning_offered  # this conversation's: a call of an engine left that ends later writes there

        def run(arguments):
            result = handler(arguments)
            reference = str(arguments.get("layer_name") or "")
            found = QgsProject.instance().mapLayer(reference) or next(
                iter(QgsProject.instance().mapLayersByName(reference)), None)
            layer = found.id() if found is not None else reference  # a name and an id of one layer are one layer
            note = tuning_offer(arguments.get("expression"))
            ways_off = all(self._policy.turned_off(name) for name in (CREATE_WIDGET, "set_exploring"))
            if note and isinstance(result, dict) and layer not in offered and not ways_off:
                offered.add(layer)
                result = dict(result, offer=note)
            return result
        return run

    @staticmethod
    def _database(databases, arguments) -> str:
        name = databases.get(str(arguments.get("connection", "")).strip().lower())
        if name is None:
            raise ToolFailure("This database is not enabled in the agent sources. Enabled: "
                              f"{', '.join(sorted(databases)) or 'none'}.")
        return name

    def _list_tables_tool(self, databases, arguments):
        """list_database_tables: the names of the tables of a connection the user ticked, never a row."""
        from ...adapters.public_api import database_tables
        try:
            return database_tables.list_tables(self._database(databases, arguments), arguments.get("search", ""),
                                               arguments.get("limit", database_tables.MAX_TABLES),
                                               arguments.get("schema", ""))
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None

    def _add_table_tool(self, databases, arguments):
        """add_database_table: a table of a connection the user ticked, as a layer; the source is QGIS's own."""
        from ...adapters.public_api import database_tables
        from ...adapters.public_api.project_control import _summary
        arranged = []
        try:
            layer = database_tables.add_table(self._database(databases, arguments), arguments["schema"],
                                              arguments["table"], arguments.get("name", ""),
                                              arguments.get("geometry_column", ""), arranged)
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        return {**_summary(layer, count_features=False), "arranged": arranged[0] if arranged else ""}

    @staticmethod
    def _view_map_tool(arguments):
        """view_map: the map rendered as an image (map_images.map_image), sent with this request only."""
        from ...adapters.public_api.map_images import map_image
        from ...adapters.public_api.operations import resolve_layer
        from ...core.agent.tool_executor import WithImages
        extent_wkt, crs = arguments.get("extent_wkt") or "", arguments.get("crs") or ""
        if arguments.get("layer"):
            layer = resolve_layer(arguments["layer"])
            if layer is None:
                raise ToolFailure(f"layer {arguments['layer']!r} not found")
            box = layer.extent()
            if box.isNull():
                raise ToolFailure(f"'{layer.name()}' has no extent to show")
            if box.width() <= 0 or box.height() <= 0:  # one point, or points in a row: a flat extent draws nothing
                box.grow(max(box.width(), box.height(), 1.0) * 0.1)
            else:
                box.scale(1.05)
            extent_wkt, crs = box.asWktPolygon(), layer.crs().authid()
        try:
            image, info = map_image(extent_wkt, crs, arguments.get("width", 1024), MAX_IMAGE_CHARS)
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        return WithImages(info, (("image/jpeg", image),))

    @staticmethod
    def _python_tool(arguments) -> dict:
        """run_pyqgis: code the user read and confirmed (the executor asked before calling this)."""
        from ...adapters.agent.expert_python import run_code
        try:
            return run_code(arguments.get("code", ""), arguments.get("purpose", ""))
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None

    def _add_note_tool(self, arguments) -> dict:
        """add_project_note: a fact kept in the project file for the next conversations (scope project); for every
        project or for a source (scope user or source), a card the user decides on: nothing is written by the model."""
        scope = str(arguments.get("scope") or "project")
        if scope in (SCOPE_USER, SCOPE_SOURCE):
            return self._propose_memory(arguments, scope)
        if scope != "project":
            raise ToolFailure("scope is project, user or source.")
        try:
            notes = note_added(read_notes(), arguments.get("text", ""))
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        write_notes(notes)
        return {"notes": [f"{number}. {note}" for number, note in enumerate(notes, 1)]}

    # --- the memory kept from one project to the next: proposed by the model, decided by the user (lot 2) ---------

    MAX_MEMORY_PROPOSALS = 2  # in one request
    MEMORY_CARD_SEEN_KEY = "filter_mate/agent/memory_card_seen"

    @staticmethod
    def _memory_or_failure():
        """The memory, when the option is on and the file can be read; ``ToolFailure`` saying why not otherwise."""
        if not getattr(load_settings(), "memory", True):
            raise ToolFailure("The user turned off the notes kept from one project to the next (Memory tab of the "
                              "settings of the agent): do not propose any; a note for this project (scope project) "
                              "still works when they ask.")
        try:
            return read_memory()
        except UnreadableMemory as exc:
            raise ToolFailure(f"The file of the notes kept from one project to the next cannot be read ({exc}): the "
                              "user corrects it in the Memory tab of the settings of the agent.") from None

    @staticmethod
    def _memory_layer(reference):
        """The layer a model named for a note of its source: by id, else by a name only one layer has; None."""
        reference = str(reference or "").strip()
        if not reference:
            return None
        project = QgsProject.instance()
        layer = project.mapLayer(reference)
        if layer is not None:
            return layer
        named = project.mapLayersByName(reference)
        return named[0] if len(named) == 1 else None

    def _count_proposal(self) -> None:
        if self._memory_proposed >= self.MAX_MEMORY_PROPOSALS:
            raise ToolFailure(f"{self.MAX_MEMORY_PROPOSALS} notes are proposed in this request already: let the user "
                              "decide on them first.")
        self._memory_proposed += 1

    def _propose_memory(self, arguments, scope: str) -> dict:
        memory = self._memory_or_failure()
        text = " ".join(str(arguments.get("text") or "").split())
        signature, label = "", ""
        if scope == SCOPE_SOURCE:
            layer = self._memory_layer(arguments.get("layer"))
            if layer is None:
                raise ToolFailure("scope source needs layer: a layer of the project, by its id or its exact name.")
            try:
                from ...adapters.qgis.coverage_layers.snapshots import registry
                derived = registry()
            except Exception:  # before the registry exists
                derived = None
            signature, label = source_signature(layer, derived), layer.name()
            if not signature:
                raise ToolFailure(f"The layer {one_line(label, 100)} has no source told again in another project (a "
                                  "layer in memory or made here, a raster, a point cloud, a web service): propose "
                                  "scope user, naming the layer in the text.")
        try:
            problem, kept = proposal_problem(memory, text, scope, signature)
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        if problem == MEMORY_KEPT:
            return {"kept_already": kept}
        if problem == MEMORY_DECLINED:
            return {"declined_before": True,
                    "note": "The user chose once not to keep this note: do not propose it again."}
        if any(not card.done and card.current_text().casefold() == text.casefold() for card in self._live_cards()):
            return {"proposed_already": True, "note": "A card in the thread proposes it already."}
        self._count_proposal()
        try:
            self._memory_keep_card(memory, text, scope, signature, label,
                                   with_values=bool(getattr(load_settings(), "send_values", True)))
        except RuntimeError:  # the panel is gone: nobody to decide
            self._memory_proposed -= 1
            raise ToolFailure("The panel of the agent is closed: nobody can decide on the note now.") from None
        answer = {"proposed": True, "scope": scope,
                  "note": "The user decides on a card in the thread; the next request says what they chose."}
        if problem == MEMORY_FULL:
            answer["full"] = ("That list is full: the user can keep it elsewhere, or remove a note in the Memory "
                              "tab first.")
        return answer

    def _live_cards(self) -> list:
        """The cards of the memory still on screen."""
        alive = []
        for card in self._memory_cards:
            try:
                card.objectName()
                alive.append(card)
            except RuntimeError:
                continue
        return alive

    def _memory_first_note(self) -> str:
        """Said on the first card ever shown: where a note is kept and where it goes (marked seen once shown)."""
        from qgis.core import QgsSettings
        if QgsSettings().value(self.MEMORY_CARD_SEEN_KEY, False, type=bool):
            return ""
        return _tr("A note is kept on this computer, in the Memory tab of the settings of the agent. It goes to "
                   "FilterMate Cloud with the requests of a project it concerns.")

    def _memory_keep_card(self, memory, text: str, scope: str, signature: str, label: str,
                          with_values: bool) -> None:
        """The card of a note proposed: its text to correct, where to keep it (the place proposed first), or not.

        Raises:
            RuntimeError: The panel is gone.
        """
        places = [(SCOPE_USER, _tr("Every project"))]
        if signature:
            places.append((SCOPE_SOURCE, _tr("This source ({})").format(one_line(label, 24))))
        places.sort(key=lambda place: place[0] != scope)
        full = {key: proposal_problem(memory, text, key, signature)[0] == MEMORY_FULL for key, _words in places}
        buttons = [(key, words, not full[key]) for key, words in places]
        buttons += [("project", _tr("This project only"), True), ("decline", _tr("Do not keep"), True)]
        first = self._memory_first_note()
        notes = [_tr("This list is full: remove a note in the Memory tab of the settings of the agent first.")
                 if any(full.values()) else "", first]
        texts = {"heading": _tr("The agent proposes to keep a note"), "undo": _tr("Undo")}
        self._show_agent()
        card = self.panel.add_memory_card(texts, text, True, buttons, notes)
        card.request = self._memory_request
        if first:
            from qgis.core import QgsSettings
            QgsSettings().setValue(self.MEMORY_CARD_SEEN_KEY, True)
        state = {"text": text, "signature": signature, "label": label, "with_values": with_values,
                 "generation": self._memory_generation}
        card.chosen.connect(lambda key, now: self._memory_keep_chosen(card, key, now, state))
        card.undo_requested.connect(lambda: self._memory_undo(card, state))
        self._memory_cards.append(card)

    def _memory_snapshot(self):
        try:
            return read_memory()
        except (ValueError, OSError) as exc:
            self._say(_tr("The memory could not be saved: {}").format(exc), error=True)
            return None

    def _memory_current(self, state: dict) -> bool:
        return state.get("generation") == self._memory_generation

    def _memory_write(self, changes, expected=None):
        """The memory after ``changes``; None when they could not be written (said in the thread)."""
        try:
            if not getattr(load_settings(), "memory", True):
                raise ValueError("The user turned off memory in the agent settings.")
            return change_memory([(MEMORY_EXPECT, expected), *changes] if expected is not None else changes)
        except (ValueError, OSError) as exc:  # UnreadableMemory is a ValueError: the card waits for another click
            self._say(_tr("The memory could not be saved: {}").format(exc), error=True)
            return None

    def _memory_decided(self, card, said: str, told: str, can_undo: bool = True) -> None:
        card.finish(said, can_undo)
        self._settings_outcomes.append(told)
        self._record("note", said)
        self._memory_cards = [other for other in self._memory_cards if other is not card]

    def _memory_keep_chosen(self, card, key: str, text: str, state: dict) -> None:
        """A click on the card of a note proposed: written as chosen, and told to the model with the next request.

        Undo on the card takes back only what this click wrote: a note that was kept already stays."""
        if not self._memory_current(state) or card.done:
            return
        with_values = state["with_values"]
        quoted = json.dumps(text, ensure_ascii=False)
        if key in (SCOPE_USER, SCOPE_SOURCE):
            signature = state["signature"] if key == SCOPE_SOURCE else ""
            before = self._memory_snapshot()
            if before is None:
                return
            after = self._memory_write([(MEMORY_ADD, key, signature, state["label"] if signature else "", text,
                                         with_values)], expected=before)
            if after is None:
                return
            note = next((note for note in after.notes if note.text.casefold() == text.casefold()
                         and note.scope == key and note.signature == signature), None)
            kept = note.id if note is not None else ""
            new = bool(kept) and note_of(before, kept) is None
            state.update(done=key, id=kept if new else "", final=text, note=note)
            if key == SCOPE_USER:
                said = _tr("Kept for every project: {}").format(text)
                told = f"memory note {kept} kept by the user for every project: {quoted}"
            else:
                layer = json.dumps(state["label"], ensure_ascii=False)
                said = _tr("Kept for the source of {}: {}").format(one_line(state["label"], 60), text)
                told = f"memory note {kept} kept by the user for the source of layer {layer}: {quoted}"
            self._memory_decided(card, said, told, can_undo=new)
            return
        if key == "project":
            # Written outside the turn, so that undoing the turn leaves it (turn_effects.rebased_notes).
            if self.chat_busy():
                self._say(_tr("Wait for the end of the request, then click again."), error=True)
                return
            notes = read_notes()
            new = not any(note.casefold() == text.casefold() for note in notes)
            if new:
                try:
                    write_notes(note_added(notes, text))
                except (ValueError, OSError) as exc:
                    self._say(str(exc), error=True)
                    return
            state.update(done=key, final=text if new else "")
            self._memory_decided(card, _tr("Kept for this project only: {}").format(text),
                                 f"note kept by the user for this project only: {quoted}", can_undo=new)
            return
        before = self._memory_snapshot()
        if before is None or self._memory_write([(MEMORY_DECLINE, state["text"])], expected=before) is None:
            return
        state.update(done=key, final=state["text"])
        proposed = json.dumps(state["text"], ensure_ascii=False)
        self._memory_decided(card, _tr("Not kept: {}").format(state["text"]),
                             f"memory note not kept by the user, do not propose it again: {proposed}")

    def _memory_undo(self, card, state: dict) -> None:
        """Undo on a card decided: what the click did is taken back (undoing the turn does not: it was the user's)."""
        if not self._memory_current(state) or state.get("undone"):
            return
        done, final = state.get("done"), state.get("final", "")
        memory = self._memory_snapshot() if done != "project" else None
        if done != "project" and memory is None:
            return
        changes = []
        if done in (SCOPE_USER, SCOPE_SOURCE):
            ok = note_of(memory, state.get("id")) == state.get("note") and bool(state.get("id"))
            changes = [(MEMORY_REMOVE, state["id"])] if ok else []
        elif done == "project":
            if self.chat_busy():
                self._say(_tr("Wait for the end of the request, then click again."), error=True)
                return
            notes = read_notes()
            ok = final in notes
            if ok:
                try:
                    write_notes([note for note in notes if note != final])
                except (ValueError, OSError) as exc:
                    self._say(str(exc), error=True)
                    return
        elif done == "decline":
            ok = final.casefold() in {text.casefold() for text in memory.declined}
            changes = [(MEMORY_UNDECLINE, final)] if ok else []
        elif done == "forget":
            restored = state.get("note")
            ok = restored is not None and note_of(memory, restored.id) is None
            changes = [(MEMORY_RESTORE, restored)] if ok else []
        else:
            return
        if not ok:
            card.finish(_tr("Nothing to take back: the note changed since."), False)
            return
        if changes and self._memory_write(changes, expected=memory) is None:
            return
        card.finish(_tr("Taken back: {}").format(final), False)
        state["undone"] = True
        self._settings_outcomes.append("the user took back their choice on the card of the note "
                                       + json.dumps(final, ensure_ascii=False))
        self._record("note", _tr("Taken back: {}").format(final))

    def _leave_memory_cards(self, request=None) -> None:
        """The cards still waiting (another conversation, another project; with ``request``, those of that request:
        stopped, or its turn undone): left as not kept, without counting as a choice."""
        kept = []
        for card in getattr(self, "_memory_cards", []):
            try:
                if request is not None and getattr(card, "request", None) != request:
                    kept.append(card)
                elif not card.done:
                    card.finish(_tr("Not kept: no answer."), False)
            except RuntimeError:  # it went with the thread
                pass
        self._memory_cards = kept

    def _ask_user_tool(self, arguments) -> dict:
        """ask_user: questions with choices in the thread; the answer comes back in this same turn.

        The wait spins a local event loop, so QGIS stays usable and the thread scrollable; Stop (the waits of
        the chat, ``on_abort``) or the card taken away ends it without an answer. An answer is data: whatever
        the model does with it goes through the permissions as usual.
        """
        try:
            questions = parse_questions(arguments.get("questions"))
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        texts = {"other": _tr("Other"), "answer": _tr("Answer"), "no_answer": _tr("No answer"),
                 "close": _tr("Close without answering"), "recommended": _tr("{} (recommended)")}
        try:
            self._show_agent()  # a question nobody sees would hold the turn until Stop
            card = self.panel.add_question_card(texts, questions)
        except RuntimeError:  # the panel is gone: nobody to ask
            return {"declined": True}
        loop = QEventLoop()
        outcome = {}

        def answered(chosen) -> None:
            outcome["payload"] = answers_payload(questions, chosen)
            loop.quit()

        def declined() -> None:
            outcome.setdefault("payload", {"declined": True})
            loop.quit()

        def stopped() -> None:
            try:
                card.finish(False)
            except RuntimeError:  # the card went with the panel
                pass
            declined()

        card.answered.connect(answered)
        card.declined.connect(declined)
        card.destroyed.connect(lambda *_args: declined())  # a new conversation, the panel taken away
        forget = on_abort(stopped)
        try:
            with self._activity('confirming'):
                loop.exec()
        finally:
            forget()
        return outcome.get("payload", {"declined": True})

    def _remove_note_tool(self, arguments) -> dict:
        """remove_project_note: a note of this project by its number; a note kept from one project to the next by its
        id (memory): a card the user decides on."""
        if arguments.get("memory"):
            return self._propose_forget(str(arguments.get("memory")))
        if not arguments.get("number"):
            raise ToolFailure("Name the note: number for a note of this project, memory for a note kept from one "
                              "project to the next.")
        try:
            notes = note_removed(read_notes(), arguments.get("number", 0))
        except ValueError as exc:
            raise ToolFailure(str(exc)) from None
        write_notes(notes)
        return {"notes": [f"{number}. {note}" for number, note in enumerate(notes, 1)]}

    def _propose_forget(self, note_id: str) -> dict:
        memory = self._memory_or_failure()
        note = note_of(memory, note_id)
        # Only a note the requests of this project carry: the model knows no other, and must not learn which exist.
        read = self._read_project()
        layers, _selections, view = read if read is not None else ([], [], {})
        sources, active = project_sources([row.get("layer_id", "") for row in layers],
                                          str(view.get("active_layer_id") or ""))
        selection = memory_chosen(memory, sources, active, share_values=load_settings().send_values)
        sent = {line.split(":", 1)[0][2:] for line in memory_block(selection).splitlines() if line.startswith("- m")}
        if note is None or note.id not in sent:
            raise ToolFailure(f"No note {one_line(note_id, 20)} is among those sent with this project.")
        if any(not card.done and card.text.isReadOnly() and card.current_text() == note.text
               for card in self._live_cards()):  # a card to forget it waits already
            return {"proposed_already": True, "note": "A card in the thread proposes it already."}
        self._count_proposal()
        texts = {"heading": _tr("The agent proposes to forget a note"), "undo": _tr("Undo")}
        buttons = [("forget", _tr("Forget"), True), ("keep", _tr("Keep"), True)]
        try:
            self._show_agent()
            card = self.panel.add_memory_card(texts, note.text, False, buttons, ())
        except RuntimeError:
            self._memory_proposed -= 1
            raise ToolFailure("The panel of the agent is closed: nobody can decide on the note now.") from None
        card.request = self._memory_request
        state = {"id": note.id, "note": note, "generation": self._memory_generation}
        card.chosen.connect(lambda key, _text: self._memory_forget_chosen(card, key, note.text, state))
        card.undo_requested.connect(lambda: self._memory_undo(card, state))
        self._memory_cards.append(card)
        return {"proposed": True, "note": "The user decides on a card in the thread; the next request says what they "
                                         "chose."}

    def _memory_forget_chosen(self, card, key: str, text: str, state: dict) -> None:
        if not self._memory_current(state) or card.done:
            return
        if key == "forget":
            before = self._memory_snapshot()
            if before is None:
                return
            if note_of(before, state["id"]) != state["note"]:
                card.finish(_tr("Nothing to take back: the note changed since."), False)
                return
            if self._memory_write([(MEMORY_REMOVE, state["id"])], expected=before) is None:
                return
            state.update(done="forget", final=text)
            self._memory_decided(card, _tr("Forgotten: {}").format(text),
                                 f"memory note {state['id']} forgotten by the user")
        else:
            self._memory_decided(card, _tr("Kept: {}").format(text),
                                 f"memory note {state['id']} kept by the user, do not propose to forget it again",
                                 can_undo=False)

    def _create_widget_tool(self, arguments, share_values: bool = True) -> dict:
        """create_widget: a row of a custom panel (the one named, else the one open, else a new one), kept in the
        project and undone with the turn."""
        return self._module_tool("create_widget", arguments, share_values)

    def _remove_widget_tool(self, arguments, share_values: bool = True) -> dict:
        return self._module_tool("remove_widget", arguments, share_values)

    def _module_tool(self, name, arguments, share_values=True):
        from ...adapters.agent.modules_tools import ModuleTools
        made = self._request_panel.get("made")
        answer = ModuleTools(self._parent_widget, self._protection, self._request_panel, _split_words).run(
            name, arguments, share_values)
        # A plan still on its card is being built, by create_widget alone too: its Build would make it twice. A widget
        # added to a panel that was there builds none of it.
        if name == "create_module" or self._request_panel.get("made") != made:
            from . import agent_panels
            agent_panels.close_plans(self)
        return answer

    def _describe_module_tool(self, arguments, share_values=True):
        """describe_module: a custom panel read as it stands, with what FilterMate remarks of it; nothing changes."""
        from ...adapters.agent.modules_tools import ModuleTools
        return ModuleTools(self._parent_widget, self._protection, self._request_panel, _split_words).describe(
            arguments, share_values)

    # --- recipes ----------------------------------------------------------------

    def _steps_to_keep(self):
        """``(steps, request)`` a recipe keeps now: the changes of this request so far, else of the last one."""
        steps = recipe_steps(self._request_calls, self._tools)
        if steps:
            return steps, self._last_request
        return list(self._last_steps), self._last_steps_request

    def _save_recipe_tool(self, arguments) -> dict:
        """save_recipe: the changes of a request kept in the project under a name, to run again without a model."""
        steps, request = self._steps_to_keep()
        try:
            recipes = recipe_saved(read_recipes(), arguments.get("name", ""), request, steps)
        except RecipeError as exc:
            raise ToolFailure(str(exc)) from None
        write_recipes(recipes)
        self._refresh_recipes()
        name = " ".join(str(arguments.get("name", "")).split()).casefold()
        recipe = next(item for item in recipes if item["name"].casefold() == name)
        return {"recipe": recipe_summary([recipe])[0], "recipes": recipe_summary(recipes)}

    def _remove_recipe_tool(self, arguments) -> dict:
        try:
            recipes = recipe_without(read_recipes(), str(arguments.get("recipe_id", "")))
        except RecipeError as exc:
            raise ToolFailure(str(exc)) from None
        write_recipes(recipes)
        self._refresh_recipes()
        return {"recipes": recipe_summary(recipes)}

    def _run_recipe_tool(self, arguments) -> dict:
        """run_recipe: a recipe of this project, run as the panel runs it once this request ended (``_finish_turn_view``).

        Not now: the steps would be calls of this request, under its permissions, and the run cannot start while the
        chat works (``run_recipe``). Its own turn asks what a recipe asks and is undone as one.
        """
        recipe_id = str(arguments.get("recipe_id", ""))
        recipes = read_recipes()
        recipe = find_recipe(recipes, recipe_id)
        if recipe is None:
            raise ToolFailure(f"there is no recipe {recipe_id!r} in this project. Its recipes: "
                              f"{json.dumps(recipe_summary(recipes), ensure_ascii=False)}")
        if self._recipe_after is not None and self._recipe_after[1] != recipe_id:
            raise ToolFailure("one recipe runs per request, and another one already runs once this request ends: "
                              "the user asks for the next one afterwards")
        self._recipe_after = (self._memory_generation, recipe_id)
        return {"scheduled": True, "recipe": recipe["name"], "steps": len(recipe["steps"]),
                "note": "It runs as a turn of its own once this request ends, without you; its steps ask the user as a "
                        "run from the panel does. Do not call them yourself."}

    def _run_recipe_after(self, pending, hold: ExitStack) -> None:
        """The recipe ``pending`` of the request that just ended, unless something came first: another project or
        conversation, Stop, the dock closed, another request. The requests waiting go after it (``hold``)."""
        try:
            if self._recipe_after is not pending:
                return
            self._recipe_after = None
            if pending[0] == self._memory_generation:
                self.run_recipe(pending[1])
        finally:
            hold.close()

    def _recipe_name(self, recipe_id: str) -> str:
        """The name of a recipe for a card, its id when it is not found."""
        try:
            recipe = find_recipe(read_recipes(), recipe_id)
        except Exception:  # a card is never worth a failure
            recipe = None
        return recipe["name"] if recipe is not None else recipe_id

    def _favorites_service(self):
        """The favourites of the project, for the Cloud library; None while the application is not built.

        They live on the application (``plugin.app``), not on the plugin: read from the plugin, the half
        "favourites" of the library was never offered (audit of 2026-12-06).
        """
        plugin = getattr(self, '_plugin', None)
        service = getattr(getattr(plugin, 'app', None), 'favorites_manager', None)
        return service if service is not None else getattr(plugin, 'favorites_manager', None)

    def _refresh_recipes(self) -> None:
        try:
            recipes = read_recipes()
        except Exception:  # the panel works without them
            logger.debug("Agent recipes not read", exc_info=True)
            recipes = []
        # A recipe may come with a project made by someone else: each step is named from what it does.
        shown = [dict(recipe, steps=[dict(step, label=self.describe_call(
            ToolCallPart("", step["tool"], dict(step["arguments"])))) for step in recipe["steps"]])
            for recipe in recipes]
        for recipe in shown:  # ticked: live in the project and approved here; else a project only asks for it
            recipe["live_problem"] = live_problem(recipe)
            recipe["live"] = self._armed(recipe) or (bool(recipe.get("live")) and self._approved(recipe))
        self.panel.set_recipes(shown, bool(self._last_steps), self._last_steps_request)
        self._follow_sources([recipe for recipe in recipes if self._armed(recipe)])

    # --- live recipes -------------------------------------------------------------

    @staticmethod
    def _source_layer(reference: str):
        """The layer a step names, by id first, then by name when one layer only has it."""
        project = QgsProject.instance()
        layer = project.mapLayer(reference)
        if layer is None:
            named = project.mapLayersByName(reference)
            layer = named[0] if len(named) == 1 else None
        return layer

    def _armed(self, recipe) -> bool:
        """A live recipe runs by itself only once the user ticked it here, for these steps, in Act or Auto: a project
        made by someone else may say it is live, it is not enough; Answer and Propose run nothing alone."""
        if not recipe.get("live") or getattr(self, "_posture", POSTURE_ACT) not in (POSTURE_ACT, AUTO):
            return False
        try:
            return live_approved(transcript_store.project_key(), recipe)
        except Exception:
            return False

    @staticmethod
    def _approved(recipe) -> bool:
        try:
            return live_approved(transcript_store.project_key(), recipe)
        except Exception:
            return False

    def _armed_recipes(self):
        try:
            return [recipe for recipe in read_recipes() if self._armed(recipe)]
        except Exception:  # the project is closing
            return []

    def _follow_sources(self, live_recipes) -> None:
        """Follow the saves of the source layers of the live recipes, and no other."""
        wanted = {}
        for recipe in live_recipes:
            for reference in followed_sources(recipe):
                layer = self._source_layer(reference)
                if layer is not None and hasattr(layer, "afterCommitChanges"):
                    wanted[layer.id()] = layer
        for layer_id in list(self._live_sources):
            layer, slot = self._live_sources[layer_id]
            if wanted.get(layer_id) is layer:
                continue  # the same layer object, still followed
            del self._live_sources[layer_id]
            try:
                layer.afterCommitChanges.disconnect(slot)
            except (RuntimeError, TypeError):  # deleted meanwhile, or never connected
                pass
        for layer_id, layer in wanted.items():
            if layer_id not in self._live_sources:
                slot = (lambda followed=layer_id: self._on_source_saved(followed))
                try:
                    layer.afterCommitChanges.connect(slot)
                except (RuntimeError, TypeError):
                    continue
                self._live_sources[layer_id] = (layer, slot)

    def _on_layers_changed(self, *_args) -> None:
        """A layer came or went: a source of a live recipe may be one of them, or of a chart of a layout."""
        self._follow_sources(self._armed_recipes())
        self._charts.watch_layers()

    def followed_layer_ids(self):
        return set(self._live_sources)

    def _on_source_saved(self, layer_id: str) -> None:
        """The edits of a followed source were saved: its live recipes run again once the saves stop."""
        self._live_pending.add(layer_id)
        self._live_tries = 0
        self._live_timer.start()

    def _editing(self, recipe) -> str:
        """A layer a recipe filters that is being edited: its filter cannot change until the edits end."""
        for step in recipe["steps"]:
            arguments = step["arguments"]
            names = [arguments.get(key) for key in ("layer", "layer_name")]  # a cross filter only reads its source
            for key in ("target_layers", "layers"):
                names.extend(arguments.get(key) if isinstance(arguments.get(key), list) else ())
            for name in names:
                layer = self._source_layer(name) if isinstance(name, str) and name else None
                editable = getattr(layer, "isEditable", None)
                if callable(editable) and editable():
                    return layer.name()
        return ""

    def _live_busy(self) -> str:
        if self.chat_busy():
            return "chat"
        try:
            from ...adapters.public_api.operations import busy_reason
            return busy_reason()
        except Exception:
            return ""

    def _run_live(self) -> None:
        """Run again the live recipes whose source was saved; while something else works, later (a few minutes)."""
        if not self._live_pending:
            return
        due = [recipe for recipe in self._armed_recipes() if {layer.id() for layer in (
            self._source_layer(reference) for reference in followed_sources(recipe)) if layer} & self._live_pending]
        if not due:
            self._live_pending.clear()
            return
        refusal = recipes_refusal()
        if refusal:  # signed out since the recipe was made live: said once, not at each save
            self._live_pending.clear()
            if not self._live_refused:
                self._live_refused = True
                self._say(refusal, error=True, offer_settings=ACCOUNT_TAB)
            return
        self._live_refused = False
        for recipe in due:
            if self._live_busy() or self._editing(recipe):
                self._live_tries += 1
                if self._live_tries <= LIVE_MAX_TRIES:
                    self._live_timer.start()
                else:
                    self._live_pending.clear()
                    self.panel.add_note(_tr("A source of a live recipe was saved while FilterMate was busy: run the "
                                            "recipe again from History > Recipes."))
                return
            for reference in followed_sources(recipe):
                layer = self._source_layer(reference)
                if layer is not None:
                    self._live_pending.discard(layer.id())
            self.run_recipe(recipe["id"], live=True)
        self._live_pending.clear()

    def _on_live_toggled(self, recipe_id: str, on: bool) -> None:
        """The user turned a recipe live, or no longer: kept in the project, approved on this computer."""
        if on and self._recipes_closed():
            self._refresh_recipes()  # the button goes back to what the recipe is
            return
        try:
            recipes = with_live(read_recipes(), recipe_id, on)
        except RecipeError as exc:
            self._say(str(exc), error=True)
            self._refresh_recipes()
            return
        write_recipes(recipes)
        recipe = find_recipe(recipes, recipe_id)
        if recipe is not None:
            approve_live(transcript_store.project_key(), recipe, on)
        self._refresh_recipes()
        if recipe is not None:
            if on and getattr(self, "_posture", POSTURE_ACT) not in (POSTURE_ACT, AUTO):
                note = _tr("Live recipe: {} will run by itself in the Act or Auto mode of the agent only.")
                note = note.format(recipe["name"])
            elif on:
                note = _tr("Live recipe: {} runs again when the edits of {} are saved.").format(
                    recipe["name"], ", ".join(followed_sources(recipe)))
            else:
                note = _tr("{} no longer runs by itself.").format(recipe["name"])
            if not self.panel.history_shown:  # a switch in the History leaves the user where it is
                self.panel.show_thread()
            self.panel.add_note(note)
            self._record("note", note)
            self._save_transcript()

    @staticmethod
    def _name_dialog(parent, title: str, text: str, default: str) -> str:
        name, accepted = QInputDialog.getText(parent, title, text, QLineEdit.EchoMode.Normal, default)
        return name if accepted else ""

    def _on_save_recipe(self) -> None:
        """From the menu: the last request that changed something, kept under the name the user types."""
        self._save_recipe_from_steps(self._last_steps, self._last_steps_request)

    def _save_recipe_from_steps(self, steps, request, *, collection=None):
        if not steps or self.chat_busy():
            return
        generation = self._memory_generation
        default = one_line(request, RECIPE_MAX_NAME)
        name = self._ask_name(_tr("Save as a recipe"), _tr("Name of the recipe ({} steps, run again without the "
                                                            "model):").format(len(steps)), default)
        name = recipe_plain(name, RECIPE_MAX_NAME)
        if not name or generation != self._memory_generation:
            return
        try:
            recipes = recipe_saved(read_recipes(), name, request, steps, collection=collection)
        except RecipeError as exc:
            self._say(str(exc), error=True)
            return
        write_recipes(recipes)
        self._refresh_recipes()
        note = _tr("Recipe kept: {} ({} steps). Run it from History > Recipes.").format(
            one_line(name, RECIPE_MAX_NAME), len(steps))
        self.panel.show_thread()
        self.panel.add_note(note)
        self._record("note", note)
        self._save_transcript()

    def _forget_undone_steps(self, request: str) -> None:
        """The request whose changes were just undone is no longer something to keep as a recipe."""
        if request and request == self._last_steps_request:
            self._last_steps, self._last_steps_request = [], ""
            self._refresh_recipes()

    def _on_remove_recipe(self, recipe_id: str) -> None:
        recipe = find_recipe(read_recipes(), recipe_id)
        if recipe is None or self.chat_busy() or not self._ask_user(
                _tr("FilterMate agent"), _tr("Remove the recipe {}?").format(recipe["name"])):
            return
        try:
            write_recipes(recipe_without(read_recipes(), recipe_id))
        except RecipeError:
            pass
        self._refresh_recipes()

    def run_recipe(self, recipe_id: str, live: bool = False) -> bool:
        """Run the steps of a recipe again, in order, without any model: one turn of the history, undone as one.

        A recipe may come with a project made by someone else, so a run asks what the chat would ask in the mode picked
        under the line, but never less than in Act and without the sources of the chat: what cannot be undone here
        (exports, removals, deletions) and what reaches outside are always asked, even in Auto; in Answer every step
        is asked (the user asked for the run). A yes is for this step only, never for the rest of the conversation. The first step declined or
        failed stops the recipe, and Stop stops it between two steps. True when every step ran.

        ``live``: run by itself because a followed source was saved. Only a live recipe runs so (its steps are the
        undoable ones of ``LIVE_TOOLS``), at the usual level whatever the chosen one, and asks nothing: a step that
        would ask stops it.
        """
        if self.chat_busy() or self._recipes_closed():
            return False
        recipe = find_recipe(read_recipes(), recipe_id)
        if recipe is None or (live and not self._armed(recipe)):
            self._refresh_recipes()
            return False
        if recipe.get("collection"):
            from .agent_processing import run_collection_recipe

            return run_collection_recipe(self, recipe)
        return self._run_steps(recipe, live=live)

    def _recipes_closed(self) -> bool:
        """Whether recipes wait for an account of FilterMate Cloud here (``account_gate``): said, with the way to it."""
        refusal = recipes_refusal()
        if refusal:
            self._say(refusal, error=True, offer_settings=ACCOUNT_TAB)
        return bool(refusal)

    def _run_steps(self, recipe, live=False, title="", validate=None) -> bool:
        if self.chat_busy() or self._recipes_closed():
            return False
        busy = self._checkpoint.busy()
        if busy:
            self._say(busy, error=True)
            return False
        recipe_id = recipe["id"]
        strict_mode = validate is not None and not recipe.get("collection")
        values = load_settings()
        # Not the set of the chat, which leaves tools out for the model: no model runs a recipe
        tools, handlers, _active = self.tools_and_handlers(values, for_chat=False)
        # A recipe never runs a tool of the chat alone (the options of the agent, its questions): the recipes of a
        # project made by someone else must not turn its sources off or on. A step that names one stops the run.
        tools = [tool for tool in tools if not tool.chat_only]
        executor = ToolExecutor(tools, self._chat_owned(handlers), pin=self.pin_layers)
        available = {tool.name for tool in tools}
        level = posture_level(getattr(self, "_posture", POSTURE_ACT))
        # Nothing allowed beforehand counts, nor the sources of the chat; the protected layers and the exceptions
        # of the Tools tab do.
        if live:
            level = STANDARD
        if not strict_mode and level == AUTONOMOUS:
            level = STANDARD
        reviewed_rules = dict(values.rules)
        policy = PermissionPolicy(level, protector=self._protection, rules=reviewed_rules)
        policy.agent_script = _agent_script  # a step that runs a script the agent wrote is asked at each run
        policy.replaces_file = self._replaces_file  # and one that exports over a file the agent did not write
        if not title:
            title = (_tr("Live recipe: {} (its source was saved)") if live else _tr("Recipe: {}")).format(recipe["name"])
        steps = recipe["steps"]
        # number: the step at hand; executed: the last step whose tool returned without an error; asking: before any
        # step runs.
        done, stop, number, executed, asking = 0, "", 1, 0, True
        together, agreed = {}, {}  # agreed: the calls of the steps asked together whose layers were fixed
        proposal_calls = []
        proposal_outputs = []
        # The layers earlier steps made the first time (id -> (step, name); name -> step), and those they made in this
        # run instead (id of the first time -> id now; name -> id now, the last layer made under that name).
        made_before, made_names, new_ids, new_names = {}, {}, {}, {}
        # 2026-11-13: everything after this line runs under the finally that frees the panel. The steps asked together
        # were read before the try, and an error there (a recipe is a text of the project) left the panel busy for good.
        self._replaying, self._replay_stop = True, False
        self._request_panel = {}  # the widgets of a recipe without a panel go to one panel, as those of a request
        try:
            self._checkpoint.label = title
            if not live:  # a live run must not pull the user away from the history or the settings
                self.panel.show_thread()
            if live:
                self.panel.add_note(title)
                self._record("note", title)
            else:
                self.panel.add_user(title)
                self._record("user", title)
            self.panel.set_working(True)
            self.panel.set_can_undo(False)
            self.panel.set_can_redo(False)
            self._show_undo_state()
            # The steps the user would be asked about, asked together when there are several: one yes for the recipe.
            asked = []  # (number of the step, its call)
            ahead_ids, ahead_names = set(), set()  # the layers earlier steps made the first time
            for number, step in enumerate(recipe["steps"], 1):
                call = ToolCallPart(f"recipe-{recipe_id}-{number}", step["tool"], dict(step["arguments"]))
                verdict = executor.verdict(call, policy) if call.name in available else RUN
                # A step on a layer an earlier step makes is asked alone, once that layer is there: the question then
                # names the layer it will change, not the one of the first time. So is a step whose question holds
                # more than one line of a list can (the address of a source, the features deleted).
                on_made = stale_reference(call.name, call.arguments, ahead_ids, ahead_names)
                if (verdict == ASK or (not strict_mode and level == ADVISOR and verdict == REFUSE)) and not on_made \
                        and not asked_alone(call.name, executor.spec(call.name)) and len(asked) < MAX_ASKED_TOGETHER \
                        and not policy.runs_agent_script(call.name, call.arguments):  # its question says so
                    asked.append((number, executor.pinned(call)))
                ahead_ids.update(old["id"] for old in step.get("made", ()))
                ahead_names.update(old["name"] for old in step.get("made", ()))
                renamed = self._renamed_to(step["tool"], step["arguments"])
                if renamed:
                    ahead_names.add(renamed)
            if len(asked) > 1 and not live:
                yes = self.confirm_many([call for _number, call in asked], title)
                together = {call.call_id: yes for _number, call in asked}
                agreed = {number: call for number, call in asked if call.written}
                if not yes:
                    # No to the list is no to the recipe: no step runs, and no other question follows.
                    number = asked[0][0]
                    stop = _tr("Step {} was not run: {}.").format(number, steps[number - 1].get("label") or "")
            asking = False
            for number, step in enumerate(() if stop else steps, 1):
                present = set(QgsProject.instance().mapLayers())
                ids_now = {old: new for old, new in new_ids.items() if new in present}
                names_now = {name: layer_id for name, layer_id in new_names.items() if layer_id in present}
                layer_params = self._layer_params(step)
                arguments = recipe_remap(step["tool"], step["arguments"], ids_now, names_now, layer_params)
                before = agreed.get(number)
                call = executor.pinned(before or ToolCallPart(f"recipe-{recipe_id}-{number}", step["tool"], arguments))
                if self._replay_stop:
                    stop = _tr("Stopped before step {}.").format(number)
                    break
                if call.name not in available:
                    stop = _tr("Step {} needs a tool the settings of the agent leave out: {}.").format(
                        number, step["label"])
                    break
                verdict = executor.verdict(call, policy)
                checked = call
                if verdict != PROTECTED and arguments != step["arguments"]:
                    # A layer named as protected in the file stays protected: the layers a step made are written in
                    # the project, and a recipe from someone else could pair a protected name with a copy made here.
                    first = ToolCallPart(call.call_id, call.name, dict(step["arguments"]))
                    if executor.verdict(first, policy) == PROTECTED:
                        verdict, checked = PROTECTED, first
                if verdict == PROTECTED:
                    from ...core.agent.permissions import PROTECTION_UNREADABLE
                    if policy.protection_refusal(checked.name, checked.arguments) == PROTECTION_UNREADABLE:
                        stop = _tr("Step {} was not run: the layers you protected from the agent could not be read ({}).").format(
                            number, step["label"])
                    else:
                        stop = _tr("Step {} was not run: it would change a layer you protected from the agent ({}).").format(
                            number, step["label"])
                    break
                if verdict == TURNED_OFF:
                    stop = _tr("Step {} was not run: you turned its tool off for the agent ({}).").format(
                        number, step["label"])
                    break
                missing = stale_reference(call.name, arguments, set(made_before) - set(ids_now),
                                          set(made_names) - set(names_now), layer_params)
                if missing:
                    made_by, made_name = made_before[missing] if missing in made_before else (
                        made_names[missing], missing)
                    stop = _tr("Step {step} was not run: it works on the layer {layer} that step {maker} made the "
                               "first time, and this run did not make it again.").format(
                        step=number, layer=recipe_plain(made_name, RECIPE_MAX_LABEL), maker=made_by)
                    break
                if not strict_mode and level == ADVISOR and verdict == REFUSE:
                    verdict = ASK
                answered = together.get(call.call_id)
                if answered and policy.runs_agent_script(call.name, call.arguments):
                    answered = None  # installed since the list was asked: asked alone, with what it is
                if before is not None and call.written and call.arguments != before.arguments:
                    answered = None  # a step before it removed or renamed the layer of the list: another has the name
                # A live run asks nothing: a step that would ask stops it.
                if verdict != RUN and (live or verdict == REFUSE or not (
                        answered if answered is not None else self._confirm_as_it_runs(call, title, policy))):
                    stop = _tr("Step {} was not run: {}.").format(number, step["label"])
                    break
                if self._replay_stop or self._abandoned:
                    stop = _tr("Stopped before step {}.").format(number)
                    break
                if validate is not None:
                    try:
                        current_rule = load_settings().rules.get(call.name)
                        if current_rule != reviewed_rules.get(call.name) or executor.verdict(call, policy) == PROTECTED:
                            raise ValueError(_tr("The Agent permissions changed. Review the Processing proposal again."))
                        validate(call)
                    except ValueError as exc:
                        stop = str(exc)
                        break
                try:
                    self._checkpoint.begin(call)
                except Exception:
                    logger.exception("Recipe undo point failed")
                    stop = _tr("The undo point could not be made, so step {} was not run.").format(number)
                    break
                label, names = self._describe(call), self._layer_names(call)  # said before a layer it names goes
                self.panel.add_step(label)
                before = tuple(self._project_layers())
                self._set_activity(self._tool_activity(call))
                result = executor.execute(call)
                if self._abandoned:  # its project closed during the step
                    break
                end_call = getattr(self._checkpoint, 'end_call', None)
                if end_call is not None:
                    end_call(call, result)
                if not result.is_error:
                    executed = number
                    if strict_mode or step.get("made"):
                        made = made_layers(before, self._project_layers(),
                                           result.content if call.name == "run_algorithm" else "")
                    if strict_mode:
                        proposal_calls.append((call.name, dict(call.written or call.arguments), False, label, made))
                        proposal_outputs.extend((number, layer.get("output"), layer["name"]) for layer in made)
                if not result.is_error and step.get("made"):
                    pairs = pair_made(step["made"], made)
                    for old in step["made"]:
                        made_before[old["id"]] = (number, old["name"])
                        if old["id"] in pairs:
                            new_ids[old["id"]] = pairs[old["id"]]
                        if not old.get("output"):
                            made_names[old["name"]] = number
                            if old["id"] in pairs:
                                new_names[old["name"]] = pairs[old["id"]]
                renamed = None if result.is_error else self._renamed_to(call.name, call.arguments)
                if renamed and call.arguments.get("layer") in new_ids.values():
                    # A layer made here, renamed: the later steps name it by its new name.
                    made_names[renamed] = number
                    new_names[renamed] = call.arguments["layer"]
                self.panel.finish_steps(not result.is_error)
                self._log_action(call, result, label, strong=names)
                if result.is_error:
                    # A layer the step names by a name or an id the project no longer has (renamed, added again): the
                    # tool only says "Layer not found", the run says which one.
                    gone = missing_layer(call.name, arguments, self._project_layers())
                    stop = _tr("Step {} failed: {}").format(number, _tr("The layer {} is no longer in the project.").format(
                        recipe_plain(gone, RECIPE_MAX_LABEL)) if gone else one_line(result.content, MAX_DETAIL_CHARS))
                    break
                done += 1
        except Exception:  # the run ends there and says so; why is in the log, as for a tool that fails
            logger.exception("Recipe run failed")
            if not asking and executed == number:  # its tool ran: what the run does after a step failed
                done = number
                if number < len(steps):
                    stop = _tr("Stopped before step {}.").format(number + 1)
            else:
                number = 1 if asking else number
                stop = _tr("Step {} was not run: {}.").format(number, steps[number - 1].get("label") or "")
        finally:
            abandoned, self._abandoned = self._abandoned, False
            self._replaying, self._replay_stop = False, False
            self._request_panel = {}
            if self._pending_options:  # a click in the menu during the recipe
                QTimer.singleShot(0, self._apply_pending_options)
            try:
                self._checkpoint.commit()
            except Exception:
                logger.exception("Recipe undo point could not be closed")
            if abandoned:  # its cards went with the thread, the map read for the pin with the project
                self._turn_cards, self._auto_pin = [], None
            else:
                self._bind_cards()
                self._settle_auto_pin()
            if not self._unloaded:  # else the panel went during the step
                self.panel.set_working(False)
                self.panel.clear_steps()
            if not abandoned:  # its project closed meanwhile: nothing of it goes in the thread of the next one
                self._data.offer_edits(self._checkpoint.pending_edit_commits())
                if proposal_calls:
                    self._last_steps = recipe_steps(proposal_calls, {tool.name: tool for tool in tools})
                    self._last_steps_request = title
                    self._refresh_recipes()
                note = stop or _tr("Recipe done: {} steps, without the model. Undo takes it back as one turn.").format(
                    done)
                if strict_mode and not stop:
                    note = _tr("Processing completed. Undo removes the outputs.")
                if stop and done:
                    note += " " + _tr("The {} steps before stay, and can be undone.").format(done)
                if proposal_outputs:
                    items = "\n".join(" · ".join(str(value) for value in (number, output, recipe_plain(name, RECIPE_MAX_LABEL))
                                                if value) for number, output, name in proposal_outputs)
                    note += "\n" + _tr("Layers produced") + "\n" + items
                self.panel.add_note(note)
                self._record("note", note)
                self._say("")
            if not self._unloaded:
                self._save_transcript()
                self._refresh_history()
        # Not _remember_project: what the recipe changed is the user's doing, and the next request is told so.
        return not stop and not abandoned

    def _undo_tool(self, _arguments) -> dict:
        """undo_agent_step: the last request of the agent taken back, as the Undo of the panel does it."""
        busy = self._checkpoint.busy()
        if busy:
            raise ToolFailure(busy)
        if getattr(self._checkpoint, "_open", False):
            raise ToolFailure("This request already changed something: undo only before any other change.")
        applied = [turn for turn in TurnCheckpoint.turns() if turn.get("applied")]
        if not applied:
            raise ToolFailure("Nothing of the agent to undo in this project.")
        request = applied[-1].get("request") or ""
        try:  # the agent undoing its turn leaves the layers the user protected as they are
            protected = frozenset(self._protection.ids())
        except Exception:
            from ...core.agent.permissions import PROTECTION_UNREADABLE
            raise ToolFailure(PROTECTION_UNREADABLE) from None
        restored, left = self._checkpoint.undo(keep=protected)
        reasons = undo_report.for_model(left)
        if undo_report.held(left):  # still the last request, its steps can still be kept as a recipe
            raise ToolFailure("The request waits, it is not undone: " + "; ".join(
                f"'{row['name']}' {row['reason']}" for row in reasons))
        self._forget_undone_steps(request)
        return {"undone": request, "restored": restored, "left": [row["name"] for row in reasons],
                **({"reasons": reasons} if reasons else {})}

    def _families(self, values: AgentSettings, tools, handlers, active=()):
        """What the conversation adds later. With the option on (token diet, lot 1): the core of the tools at once,
        the others listed in the index of the instructions (``self._index_tools``), added by use_tools or by the
        skill that brings them (core/agent/families.py); and the tools of a connector the user ticked, once the model
        loads its entry (core/agent/connectors.py), option on or off."""
        from ...core.agent import skills as skill_registry
        from ...core.agent.families import bringing, skill_tools, split_tools, use_tools_handler
        self._connectors = None
        self._index_tools = []
        self._known_tools = None
        self._joined_skills = set()  # the skills a request joined by its words in this conversation (_preoffer)
        self._later, self._by_name = {}, {}  # of an earlier conversation, they would offer what these settings left out
        if LOAD_SKILL not in {tool.name for tool in tools}:
            return tools, handlers, set()
        entries = connector_entries(active)
        hidden = {}
        if values.tool_families and values.rules.get(LOAD_SKILL) != RULE_NEVER:  # a skill nobody can load brings nothing
            brought = bringing(tools, skill_registry.SKILLS.values())
            start, self._index_tools = split_tools(tools)
            # every tool of the index, each with the skills that bring it, for the answer of the executor
            hidden = {tool.name: brought.get(tool.name, []) for tool in self._index_tools}
        if not hidden and not entries:
            return tools, handlers, set()
        loader = self._connectors = ConnectorLoader(entries, self._connect, self._offer_connector) if entries else None
        later = {tool.name: tool for tool in tools if tool.name in hidden}
        # What use_tools and load_skill take from; a tool a compaction takes out of the request comes back to it.
        self._later, self._by_name = later, {tool.name: tool for tool in tools}
        load = handlers.get(LOAD_SKILL)
        if hidden:
            def offer(found):
                if self._engine is None:
                    raise ToolFailure("This conversation is over: nothing added.")
                self._engine.offer_tools(found)

            def unavailable(name: str) -> str:
                # the rules as they are now: the user may change them while the conversation goes on
                if self._policy.turned_off(name):
                    return "turned off by the user in the Tools tab of the agent settings"
                spec = self._by_name.get(name) or self._tools.get(name)
                return "unavailable in Respond mode" if spec is not None and not self._policy.offers_tool(spec) else ""
            # Live: local_copy, offered once a web service layer comes in (_offer_local_copy), is added to it.
            self._known_tools = {tool.name for tool in tools} | {USE_TOOLS}
            handlers = dict(handlers, **{USE_TOOLS: use_tools_handler(
                later, offer, known=self._known_tools, refused=unavailable, skills=hidden,
                everything={tool.name for tool in chat_tools()} - DISABLED_TOOLS)})

        def offer_family(skill_name: str):
            """The tools the skill ``skill_name`` brings, offered now; their names, none when already there."""
            skill = skill_registry.all_skills().get(skill_name)
            names = skill_tools(skill, later, self._policy.offers_tool)
            if names and self._engine is not None:
                self._engine.offer_tools([later.pop(name) for name in names])
            return names

        def load_and_offer(arguments):
            name = str(arguments.get("name", ""))
            if loader is not None and name.startswith(CONNECTOR_PREFIX):
                try:
                    answer = loader.load(name)
                finally:
                    if not self._abandoned:  # a conversation left behind writes nothing in the panel
                        self.panel.set_status("")
                if self._policy.posture == RESPOND:
                    visible = [name for name in answer.get("tools_now_offered", ())
                               if name in self._tools and self._policy.offers_tool(self._tools[name])]
                    answer = dict(answer, tools_now_offered=visible)
                # 2026-11-14: a model found a file with a connector, had never loaded the skill open-data that
                # brings add_layer, and answered that its tools add no layer from a URL. What a connector finds
                # is brought in with these tools: they come with it.
                brought = offer_family(DATA_SKILL)
                if not brought:
                    return answer
                return dict(answer, tools_now_offered=list(answer.get("tools_now_offered") or []) + brought,
                            to_add_what_it_finds=ADD_FOUND_NOTE)
            if load is None:
                raise ToolFailure(f"No skill {name!r}.")
            answer = load(arguments)
            if name in self._joined_skills:
                # Joined to a request by its words (core/agent/preoffer.py), which offered the tools of the words and
                # left the others out on purpose (cartography names 18,000 characters of tools): loaded again by the
                # model, it gets the short answer and the names of the tools still to add, not the whole family. A skill
                # loaded by the model itself, or in a conversation taken up again, brings its family as it always did.
                held = skill_tools(skill_registry.all_skills().get(name), later, self._policy.offers_tool)
                return dict(answer, tools_to_add_with_use_tools=held) if held else answer
            names = offer_family(name)
            return dict(answer, tools_now_offered=names) if names else answer
        kept = start if hidden else tools
        return list(kept), dict(handlers, **{LOAD_SKILL: load_and_offer}), hidden or set()

    def _offer_local_copy(self, values: AgentSettings) -> None:
        """A layer of a web service came into the project during the conversation: local_copy is offered from this
        request on (left out at its start, when there was nothing to copy). Its handler is there already.

        2026-11-24: also called when a tool of the agent adds a layer. Before, a WFS layer the agent added waited
        for the next message of the user: the model, refused its statistics, asked use_tools for local_copy in the
        same turn and was told to send the user to the agent settings, where nothing was off."""
        if getattr(self, '_copy_offered', True) or self._engine is None:
            return
        if values.rules.get(COPY_TOOL) == RULE_NEVER or not _holds_web_service_layers():
            return
        spec = self._tools.get(COPY_TOOL)
        if spec is not None:
            self._engine.offer_tools([spec])
            self._copy_offered = True
            known = getattr(self, '_known_tools', None)
            if known is not None:
                known.add(COPY_TOOL)  # use_tools answers "already" instead of "not available"

    def _build_engine(self) -> Optional[ChatEngine]:
        """A conversation from the settings; None, after saying why, when they are not complete."""
        values = load_settings()
        if not values.has_consent or not values.model:
            if getattr(self, "_settings_open", False):  # a request that comes while they are open: never a second box
                self._say(missing_words(values))
                return None
            if not self._settings_dialog():  # asked by the request being sent: not refused as open_settings is
                return None
            values = load_settings()
            if not values.has_consent or not values.model:
                self._say(missing_words(values), offer_settings=True)
                return None
        try:
            # Only the session opened on this server
            key = read_key(values.authcfg) if values.has_key else ""
            if not key:
                self._say(_tr('Connect to FilterMate in the agent settings.'), offer_settings=ACCOUNT_TAB)
                return None
            from ...adapters.agent.cloud_account import access_token_source, refreshed_secret
            config = provider_config(values, refreshed_secret(values, key))
            provider = create_provider(config)
            provider.set_access_token_source(access_token_source(values))
        except (KeyStoreError, ValueError) as exc:
            if getattr(exc, "stopped", False):  # Stop, while the session was renewed: nothing failed
                self._say(str(exc))
            else:
                self._say(str(exc), error=True, offer_settings=ACCOUNT_TAB)
            return None
        if getattr(self, "_unloaded", False):  # the plugin was turned off while the session was renewed
            return None
        tools, handlers, active = self.tools_and_handlers(values)
        # What this conversation starts with, else offered once a web service layer comes in. Not said by
        # tools_and_handlers, that the list of « / » reads too: the conversation in hand gains nothing there.
        self._copy_offered = any(tool.name == COPY_TOOL for tool in tools)
        self._opens_web = getattr(self, "_last_opens_web", False)  # what the checks before a question read (adapters/agent/call_checks.py)
        offered = [tool.name for tool in tools]  # before the families: a tool a skill brings later is offered too
        # Nothing connects here: a connector the user ticked is an entry of load_skill, connected when the model
        # loads it (2026-11-14: each conversation waited for every connector, one that stalled among them).
        plain_handlers = handlers  # load_skill as it answers, before the families wrap it to offer the tools of a skill
        tools, handlers, held = self._families(values, tools, handlers, active)
        configured = parse_extra_domains(self._accessor().configured_domains())
        index = getattr(self, "_index_tools", [])
        basemaps = [name for name, (kind, _) in configured.items() if kind == KIND_XYZ]
        designer = getattr(self, '_designer_mode', False) is True
        prompt = self._prompt(values, active, basemaps, offered, index, designer=designer)
        respond_prompt = self._prompt(values, active, basemaps, offered, index, designer=designer, respond=True)
        limits = AgentLimits(max_history_chars=CHAT_HISTORY_CHARS)
        if getattr(values, 'optimized_haiku', False):
            from ...core.agent.haiku_optimization import MAX_HISTORY_CHARS
            limits = replace(limits, max_history_chars=min(limits.max_history_chars, MAX_HISTORY_CHARS))
        session = AgentSession(provider, tools, prompt, limits, core=CORE if index else ())
        self._resume_session(session, values)
        self._engine_model, self._engine_asks = values.model, config.max_tokens
        self._engine_context = self._session_context(values)
        # A call certain to fail is not asked about (no card before an error): the chat only, a recipe asks as before.
        executor = ToolExecutor(tools, self._chat_owned(handlers), checks=CallChecks(
            lambda: bool(getattr(self, "_opens_web", False)), self._export_root_now,
            getattr(self, "_catalogue_sources", None)), pin=self.pin_layers)
        executor.hold(held)
        return ChatEngine(session, executor, QtTransport(self), self,
                          self._checkpoint, defer=lambda step: QTimer.singleShot(0, step), policy=self._policy,
                          delay=lambda seconds, step: QTimer.singleShot(int(seconds * 1000), self._again(step)),
                          released=self._release_tools, auto_offer=self._auto_offer_held,
                          preloader=self._skill_text(plain_handlers), respond_system=respond_prompt,
                          layer_names=self._project_layers)

    def _auto_offer_held(self, name: str) -> bool:
        """A tool the model called before use_tools offered it: offer its family now so the call runs in this turn.
        Never a tool the user turned off in the Tools tab, never a connector (not held), and never past the rule of
        use_tools: set to ask, it is offered by the question of use_tools only (audit of 2026-11-30, L11)."""
        if self._policy.turned_off(name) or self._needs_a_question(USE_TOOLS):
            return False
        later = getattr(self, "_later", None)
        spec = later.pop(name, None) if later else None
        if spec is None or self._engine is None:
            return False
        self._engine.offer_tools([spec])
        return True

    @staticmethod
    def _skill_text(handlers):
        """What load_skill answers for a skill joined to a request by its words (``core/agent/preoffer.py``): the
        handler of the skills alone, which brings none of the tools the skill names (the tools of the words were
        offered). None when it cannot be loaded now."""
        load = handlers.get(LOAD_SKILL)

        def text(name: str):
            if load is None:
                return None
            try:
                return bounded_json(load({"name": name}), MAX_SKILL_RESULT_CHARS)
            except ToolFailure:
                return None
        return text

    def _preoffer(self, text: str, posture: str, rules: Tuple[str, ...] = ()) -> Tuple[str, ...]:
        """The tools and the skill the words of ``text`` and the project call for, offered before the first request of
        the model (``core/agent/preoffer.py``): the tools now, the skill returned to be joined by the engine. ()
        when the families are off, use_tools is turned off or set to ask (what it offers is then asked first), or the
        words say nothing. ``rules``: those the request calls for whatever its words (``preoffer.decide``). A request
        of the welcome (``AgentPanel.example_in``) brings what its line of the catalog says, in any language: the words
        read are those the user wrote around it."""
        later = getattr(self, "_later", None)
        engine = self._engine
        if not later or engine is None:
            return ()
        if tuple(rules) == SKILL_RULES:  # asked by its entry of the menu: the tool itself, whatever use_tools is set to
            if PROPOSE_SKILL in later and not self._policy.turned_off(PROPOSE_SKILL):
                engine.offer_tools([later.pop(PROPOSE_SKILL)])
            return ()
        if self._needs_a_question(USE_TOOLS):
            return ()
        try:
            from ...core.agent import preoffer
            from ...core.agent import skills as skill_registry
            from ...core.agent.session import tool_weight
            values = load_settings()
            facts = self._preoffer_facts(values, posture)
            joinable = {name for name, skill in skill_registry.all_skills().items()
                        if skill.trust == "builtin"
                        and set(skill.requires) <= set(self._by_name)} if not self._skill_needs_a_question() else set()
            loaded = set(skill_registry.loaded_skills(engine.session.messages))
            held = {name: spec for name, spec in later.items() if not self._policy.turned_off(name)}
            example, words = self.panel.example_in(text)
            asked = tuple(rules) + ((preoffer.EXAMPLE + example,) if example else ())
            offer = preoffer.decide(words, facts, held, skills=joinable, loaded=loaded, weigh=tool_weight, rules=asked)
            if not offer:
                return ()
            now = [later.pop(name) for name in offer.tools if name in later]
            if now:
                engine.offer_tools(now)
            logger.info("Agent: offered beforehand %s, joined %s (%s)", [tool.name for tool in now], list(offer.skills),
                        ", ".join(offer.why))
            self._joined_skills.update(offer.skills)
            return offer.skills
        except Exception:  # the request goes as it did: the model asks for what it needs
            logger.debug("Agent: nothing offered beforehand", exc_info=True)
            return ()

    def _skill_needs_a_question(self) -> bool:
        """load_skill is turned off or set to ask the user: a skill is never joined to a request then (the model asks)."""
        return self._needs_a_question(LOAD_SKILL)

    def _needs_a_question(self, name: str) -> bool:
        """The tool ``name`` is turned off or set to ask the user: what it brings is never brought without it."""
        rule = getattr(self._policy, "rules", {}).get(name)
        return self._policy.turned_off(name) or rule == "ask"

    def _preoffer_facts(self, values: AgentSettings, posture: str):
        """What the project and the dock say besides the words (``preoffer.Facts``)."""
        from ...core.agent import preoffer
        kinds, layers = set(), 0
        for layer in QgsProject.instance().mapLayers().values():
            layers += 1
            try:
                from ...adapters.public_api.operations import layer_kind
                kinds.add(layer_kind(layer).value)
            except Exception:
                logger.debug("Agent: kind of a layer not read", exc_info=True)
        section = ""
        try:
            host = self.parent()
            for key in ("filtering", "exporting"):
                if host is not None and host.section_active(key) and key not in host.detached_sections():
                    section = key
        except Exception:
            section = ""
        return preoffer.Facts(kinds=frozenset(kinds), layers=layers, sources=frozenset(values.enabled_sources),
                              posture=posture, section=section, prefers_osm=preferred_source() == "osm")

    def _release_tools(self, names) -> None:
        """Tools a compaction took out of the request: use_tools may add them again (token diet, lot 1)."""
        later, by_name = getattr(self, "_later", None), getattr(self, "_by_name", {})
        if later is not None:
            for name in names:
                if name in by_name:
                    later[name] = by_name[name]
        if COPY_TOOL in names and COPY_TOOL not in by_name:
            # Offered during the conversation (_offer_local_copy), not from its start: offered again by the next
            # request, use_tools does not know it.
            self._copy_offered = False
            (getattr(self, '_known_tools', None) or set()).discard(COPY_TOOL)
            spec = getattr(self, '_tools', {}).get(COPY_TOOL)
            if later is not None and spec is not None:
                later[COPY_TOOL] = spec  # use_tools adds it again in this request (2026-11-24: it said "not here")

    @staticmethod
    def _chat_owned(handlers) -> dict:
        """The handlers as the chat runs them: what they wait for, the Stop of the chat ends, and nothing else does."""
        def owned(handler):
            def run(arguments):
                with owned_by(CHAT_WAITS):
                    return handler(arguments)
            return run
        return {name: owned(handler) for name, handler in handlers.items()}

    def _accessor(self) -> QGISFilterMateAccessor:
        return QGISFilterMateAccessor(self._plugin.get_public_api(), self._plugin)

    def _connect(self, source) -> McpConnection:
        """The connection the loader lists the tools of; the status is cleared when the loading ends."""
        if self._abandoned:  # the project changed while the user was asked: nothing leaves for a conversation left
            raise McpError(f"{shown_title(source)}: the conversation is over")
        self.panel.set_status(_tr("Connecting to {}…").format(shown_title(source)))
        return McpConnection(source)

    def _offer_connector(self, source, remote_tools, handlers) -> None:
        """The tools of a connector just loaded, offered to the conversation from the next turn on."""
        if self._engine is None:
            raise ToolFailure("The conversation is over.")
        for remote in remote_tools:
            self._tools[remote.spec.name] = remote.spec
            self._connector_labels[remote.spec.name] = labelled(source.title, remote.spec.title)
        # Owned by the chat like the others: its Stop ends what they wait for.
        self._engine.offer_tools([remote.spec for remote in remote_tools], self._chat_owned(handlers))

    def _connector_source(self, name: str):
        return self._connectors.source(name) if self._connectors is not None else None

    def _connector_question(self, name: str) -> str:
        """What the user reads before a connector is loaded: which one, where it is, and what its tools will see."""
        source = self._connector_source(name)
        origins = {ORIGIN_OFFICIAL: _tr("official"), ORIGIN_COMMUNITY: _tr("community"),
                   ORIGIN_LOCAL: _tr("on this computer")}
        title, address = (shown_title(source), source.address) if source is not None else (name, "")
        origin = origins.get(source.origin, _tr("added by you")) if source is not None else _tr("added by you")
        return _tr("The agent wants to use the connector {} ({}):\n{}\n\nIts tools will see of your project only what "
                   "the agent sends them, and what they answer comes back to the agent. Allow it for the rest of this "
                   "conversation?").format(one_line(title, 100), origin, one_line(address, 200))

    @staticmethod
    def _prompt(values: AgentSettings, active, configured_basemaps: Sequence[str] = (),
                offered: Optional[Sequence[str]] = None, available: Sequence = (), *, designer=False,
                respond=False) -> str:
        """``offered``: the tools of the conversation, those a skill brings later among them; None when not known.
        A note that says a tool is missing must be true: a geocoder of the configuration file offers find_place with
        nothing ticked, and a tool turned off in the Tools tab is missing with its source ticked."""
        prompt = chat_instructions(active, send_values=values.send_values,
                                   configured_basemaps=configured_basemaps, offered=offered, available=available,
                                   settings_link=values.rules.get(SHOW_SETTINGS_LINK) != RULE_NEVER,
                                   preferred_source=preferred_source(),
                                   haiku_optimized=getattr(values, 'optimized_haiku', False), respond=respond)
        if designer:
            from ...core.agent.design_workspace import DESIGNER_NOTE
            prompt += DESIGNER_NOTE
        return prompt

    def _test_source(self, source) -> str:
        """For the Sources tab: does it answer, and with what?"""
        try:
            if source.kind == KIND_WEB_SEARCH:
                from ...adapters.agent.source_search import search_data_sources
                from ...core.agent.source_search import SourceSearchError
                try:
                    search_data_sources('public geospatial data portals', 1)
                    return _tr('It answers.')
                except SourceSearchError as exc:
                    return str(exc)[:300]
            if source.is_connector:
                return _tr("{} tools available").format(len(McpConnection(source).list_tools()))
            domains = platform_domains([source])
            if source.kind == KIND_XYZ:
                self._accessor().check_basemap(platform_name(source), extra_domains=domains)
                return _tr("It serves its tiles.")
            if source.kind == KIND_ELEVATION:
                self._accessor().check_elevation(platform_name(source), extra_domains=domains)
                return _tr("It answers.")
            if source.kind == KIND_OVERPASS:
                self._accessor().check_osm(platform_name(source), extra_domains=domains)
                return _tr("It answers.")
            if source.kind == KIND_POPULATION:
                self._accessor().check_population(platform_name(source), extra_domains=domains)
                return _tr("It answers.")
            if source.kind == KIND_DATABASE:
                from ...adapters.public_api import database_tables
                try:
                    database_tables.schemas(source.address)
                except ValueError as exc:
                    return str(exc)[:300]
                return _tr("It answers.")
            if source.kind == KIND_GEOCODER:
                found = self._accessor().find_place("Paris", platform=platform_name(source), limit=1, extra_domains=domains)
                return _tr("It answers.") if found.count else _tr("It answers, but found no place named Paris.")
            if source.kind == KIND_STAC:
                self._accessor().search_imagery(bbox=[1.3, 43.5, 1.5, 43.7], limit=1, platform=platform_name(source),
                                                extra_domains=domains)
            else:
                self._accessor().search_open_data("a", platform=platform_name(source), limit=1, extra_domains=domains)
            return _tr("It answers.")
        except (McpError, FilterRejected, QGISBusy) as exc:
            return str(exc)[:300]

    def _drop_engine(self) -> None:
        """Let go of the conversation; a request still running is stopped, and let go of only once really over.

        ChatEngine.cancel() waits for a tool that spins the event loop: let go of before, the engine went on while
        chat_busy() was false, a second request could start beside it, and its end closed the undo point of the new
        turn. Until it ends, what it reports is not shown (_abandoned).
        """
        self._tuning_offered = set()  # the model of the next conversation has not been told
        self._served_model = self._served_why = ""  # nothing of the next one is known yet
        self._other_model_answered = False
        engine = self._engine
        if engine is not None and engine.busy:
            engine.cancel()
            if engine.busy:
                self._abandoned = True
                return
        self._engine = None

    def _restart_engine(self) -> None:
        """Other sources or tools: the next request starts another conversation with the model, which takes up the
        conversation kept (``_resume_session``) or is told what the thread holds (the recap of ``_on_send``). The thread
        and what the user allowed for the conversation stay."""
        self._save_session()
        self._drop_engine()
        for name in self._connector_labels:  # the tools of the connectors it loaded went with it
            self._tools.pop(name, None)
        self._connector_labels = {}
        self._connectors = None
        self._connectors_shown = set()
        self._seen = self._state_sent = None  # another conversation has seen nothing yet
        self._suggested = set()
        self._context_memory.forget()

    def _forget_costs(self) -> None:
        """Another conversation with the model: what its last request cost says nothing of the next one."""
        costs = getattr(self, "_cloud_cost", None)
        if costs is not None:
            costs.new_conversation()

    def _reset_view(self) -> None:
        self._archive_conversation()
        self._leave_memory_cards()
        self._memory_generation += 1
        self._interface_handoffs = []
        self._recipe_after = None
        # The look at the map goes with the thread: its proposals would come into the next one (audit of 2026-11-30).
        self._look.cancel()
        self._restart_engine()
        # The tick was for the conversation left, and so was the power of a request it gave back in the line
        self._more_power, self._request_powers = False, dict.fromkeys(self._request_powers, False)
        self._effort_said = False  # another thread: its note may be said again
        session_store.save(self._transcript_key, "")  # a reset must not resurrect the conversation just saved
        self._kept_session, self._deleted, self._unread, self._said = "", False, False, False
        aside = self._aside
        if self._conversation_project:
            self._transcript, self._conversation_id = [], uuid.uuid4().hex
            self._save_transcript()  # the current one of the project from now on
        self._policy.forget()  # another conversation, or another project: what was allowed is asked again
        self._forget_costs()
        self._outputs.written.clear()  # and the files written before are no longer those of this conversation
        # What came before was said to another account or model, or under other settings: the next one is not told.
        self._recap_from = len(self._transcript)
        self.panel.clear_thread()
        self._action_cards = []
        self._links, self._settings_cards, self._settings_outcomes = [], [], []
        self._starter_card = None  # it went with the thread
        self._wizard.forget()
        if aside and self._aside:  # said once the thread is cleared, its status with it
            self._aside_told = True
            self._say(_aside_words(), error=True)

    def new_conversation(self) -> None:
        """Archive this conversation and start an empty one, including for an unsaved project."""
        self._save_transcript()
        self._reset_view()
        self._transcript = []
        self._recap_from = 0
        self.panel.input.forget()
        self._charts.forget()
        self._save_transcript()
        session_store.save(self._transcript_key, "")

    # --- what the user does -----------------------------------------------------

    def _on_posture_changed(self, posture: str) -> None:
        """Apply the mode picked under the line to the next step of the running chat as well as future requests."""
        self._posture = posture_or_default(posture)
        self._mode = posture_to_mode(self._posture)
        write_posture(self._posture)
        engine = self._engine
        settling = getattr(engine, "settling", False) is True  # its answer is in: the mode is for the next request
        if (engine is not None and engine.busy and not settling and not self._abandoned
                and self._posture != self._request_posture):
            self._set_request_posture(self._posture)
            self.panel.set_running_posture(self._request_posture)
            engine.update_context(self._level_part() + " Apply this mode to the rest of the current request. "
                                  "Continue from the steps already completed.")
            if self._dismiss_permission is not None:
                self._dismiss_permission()
        self._refresh_ready()  # Auto is said beside the model

    def _on_mode_changed(self, mode: str) -> None:
        """The legacy mode the panel tells with each mode picked (Act for Auto too): nothing to do once the posture
        it came with is set; alone, it is a legacy Ask, Plan or Act."""
        mode = mode_or_default(mode)
        if posture_to_mode(self._posture) == mode:
            return  # Auto stays Auto: its legacy mode is Act
        self._on_posture_changed(as_posture(mode))

    def _posture_again(self, posture: str, selected: str = "") -> str:
        """Use a mode picked since the retry or continue card appeared, or the request's original mode.

        Queued messages keep their mode. Auto only runs while it is still selected.
        """
        posture = as_posture(posture)
        if (selected and selected != self._posture) or (posture == AUTO and self._posture != AUTO):
            return self._posture
        return posture

    def _set_request_posture(self, posture: str) -> None:
        self._request_posture = posture
        self._request_mode = posture_to_mode(posture)
        self._policy.set_level(posture_level(posture))
        self._policy.set_posture(posture)

    def _on_queued_send(self, text: str, posture: str) -> None:
        """A message of the queue goes in the mode it was typed in, except Auto once the user left it
        (``_posture_again``); it keeps its own mode in the queue if it cannot go now."""
        generation = self._memory_generation
        if not self._on_send(text, self._posture_again(posture), queued=True) and generation == self._memory_generation:
            self.panel.restore_queued(text, posture)

    def _on_queued_push(self, text: str, posture: str) -> None:
        generation = self._memory_generation
        now = self._posture_again(posture)
        sent = (self._on_push(text, queued=True, posture=now) if self._engine is not None and self._engine.busy
                else self._on_send(text, now, queued=True))
        if not sent and generation == self._memory_generation:
            self.panel.restore_queued(text, posture)

    def _skill_command_rows(self):
        """The skills load_skill offers now, by family, each with its title in the language of the user (its summary is
        written for the model, in English); without building a model or connecting to an external service."""
        from ...core.agent import skills as skill_registry
        try:
            tools, _handlers, _active = self.tools_and_handlers(load_settings())
            loader = next((tool for tool in tools if tool.name == LOAD_SKILL), None)
            if loader is None:
                return []
            names = loader.input_schema['properties']['name']['enum']
            registry = skill_registry.all_skills()
            rows = []
            for name in names:
                skill = registry.get(name)
                if skill is not None and skill.trust == 'builtin':
                    detail = agent_skill_names.title(name) or skill.title
                elif skill is not None:
                    detail = _tr('Custom skill; review and permissions still apply')
                else:
                    detail = _tr('External connector; permissions still apply')
                rows.append((f'/{name} — {one_line(detail, 180)}', name))
            return sorted(rows, key=lambda row: agent_skill_names.rank(row[1]))
        except Exception:
            logger.debug('Agent: skill command list unavailable', exc_info=True)
            return []

    def _on_push(self, text: str, queued: bool = False, posture: str = "") -> bool:
        """Add instructions to this exchange, keeping its permissions and undo point."""
        if self._abandoned or self._replaying or self._building:
            return False
        if self._look.busy:  # the look at the map takes no message: said, the draft stays in the line
            self._say(_tr("A request is already running: wait for its end, or stop it."))
            return False
        engine = self._engine
        chosen = posture_or_default(posture or self._posture)
        if engine is None or not engine.busy:
            return self._on_send(text, chosen, queued=queued)
        if chosen != self._request_posture or requested_skill(text) is not None:
            self.panel.queue_message(text, chosen, first=queued)
            if not queued and self.panel.input.text().strip() == text.strip():
                self.panel.clear_input()
            self.panel.set_status(_tr('Skill request queued; it will load before the next request.')
                                  if requested_skill(text) is not None else
                                  _tr("Message queued with the selected mode; the running request keeps its permissions."))
            return True
        if getattr(engine, "settling", False) is True:
            # Its answer is in and the passes of its turn end (``ChatEngine.settling``): this one goes next, as a request
            self.panel.queue_message(text, chosen, first=queued)
            if not queued and self.panel.input.text().strip() == text.strip():
                self.panel.clear_input()
            return True
        if not engine.push(text):
            return False
        if queued:
            self.panel.take_request(text, True)  # part of the request under way now: its dictation opens none
        self._flush_answer()
        self.panel.add_user(text)
        self._record("user", text)
        self._last_request += "\n\n" + text
        self._checkpoint.label = self._last_request
        if not queued and self.panel.input.text().strip() == text.strip():
            self.panel.clear_input()
        self.panel.set_status(_tr("Message sent to the running agent; applied at its next step."))
        return True

    def _on_send(self, text: str, mode: str = "", queued: bool = False, preoffer: bool = True,
                 continues: bool = False, rules: Tuple[str, ...] = (),
                 still: Optional[Callable[[], bool]] = None) -> bool:
        """Send ``text`` in the mode picked under the line, or in ``mode``: a posture (that of a message queued, of a
        request sent again) or a legacy mode (the Go of a plan runs in Act).

        ``preoffer=False`` sends the request without the tools and the skill its words call for (``_preoffer``): for a turn
        of its own, which brings its own tools. ``rules``: the rules of core/agent/preoffer.py the request calls for
        whatever its words (« Try it on this project » of the welcome, in the language of QGIS); a Send it again of
        the request keeps them. ``still``: asked once the conversation is made (the settings and the session may have
        waited in nested event loops): nothing is sent when it says no (``send_on_cloud``)."""
        if self.chat_busy():
            return False
        skill = requested_skill(text)
        if skill is not None and skill not in {name for _label, name in self._skill_command_rows()}:
            self._say(_tr('Skill /{} is unavailable. Type / to see the available skills.').format(skill), error=True)
            return False
        self._catch_up()
        values = load_settings()  # however the settings were saved
        # An explicit mode (a message queued, the Go of a plan) carries its posture; otherwise the one under the line.
        self._set_request_posture(as_posture(mode) if mode else self._posture)
        self._policy.rules = values.rules
        self._policy.standing = self._standing_of(values)
        # "The rest of this request" ends with its request; a Continue or a Send it again goes on with the same one.
        self._policy.begin_request(continues)
        if self._engine is not None and getattr(self, "_engine_skills", None) not in (None, _own_skills()):
            self._restart_engine()  # a skill of the user written, changed or turned off since: it lists them as they are
        if self._engine is not None and getattr(self, "_engine_chooses", None) not in (None, chooses_model(values)):
            self._restart_engine()  # the account can, or can no longer, choose the model since the conversation was made
            self._refresh_ready()
        if self._engine is None:
            self._building = True
            try:
                with owned_by(CHAT_WAITS):
                    self._engine = self._build_engine()
                self._engine_skills = _own_skills()
                self._engine_chooses = chooses_model(load_settings())  # the settings may have been saved meanwhile
                # A conversation taken up again remembers: no recap of the thread. One that starts with a thread
                # already shown is told what it asked and did.
                self._recap = "" if self._engine is None or self._engine.session.messages else transcript_recap(
                    self._transcript[getattr(self, "_recap_from", 0):], with_actions=values.send_values)
            finally:
                self._building = False
        if self._engine is None or self._unloaded:  # turned off while the session was renewed: its panel is gone
            self._engine = None
            return False
        if still is not None and not still():
            return False
        # Building the engine may have opened the settings dialog. Refresh settings and the selected mode before
        # sending, keeping any mode explicitly assigned to this request.
        values = load_settings()
        self._set_request_posture(self._request_posture if mode else self._posture)
        self._policy.rules = values.rules
        self._policy.standing = self._standing_of(values)
        self._offer_local_copy(values)
        self._last_request = text
        self._request_rules = tuple(rules)  # a Send it again of this request calls for them too (_retry_failed)
        self._request_calls = []
        self._request_panel = {}
        self._layers_before_request = set(QgsProject.instance().mapLayers())
        self._memory_proposed = 0
        self._skill_form = ""  # propose_skill: one form a request, « saved » once the user saved it
        self._memory_request += 1
        self._exploring_offered = False
        self._checkpoint.label = text
        from_line = not queued and self.panel.input.text().strip() == text.strip()
        # A dictation of FilterMate Cloud opened this request already, or it failed and came back in the line; a Continue or
        # a Send it again is the same one.
        opened = self.panel.take_request(text, queued) if queued or from_line else ""
        earlier = self._request_id if continues else opened
        # More power, ticked, goes with this request alone, whatever becomes of it, unless it waited before the tick. The
        # service chooses the model at the first call of a request and keeps it: one gone on with that did not have it is
        # another one for the service.
        offered = offers_more_power(values)
        ticked = offered and self._more_power
        self._took_tick = ticked and not (queued and text in self._queued_before_tick)
        self._more_power = ticked and not self._took_tick
        had = self._request_powers.get(earlier)
        self._request_id = str(uuid.uuid4()) if not earlier or (self._took_tick and had is False) else earlier
        more_power = self._request_powers[self._request_id] = self._took_tick or (offered and had is True)
        if from_line:
            self.panel.clear_input()
        self.panel.show_thread()
        self.panel.add_user(text)
        self._record("user", text)
        self.panel.set_status(_tr("Thinking…"))
        self.panel.set_running_posture(self._request_posture)
        self.panel.set_working(True)
        self.panel.set_can_undo(False)
        self.panel.set_can_redo(False)
        summarized = self._engine.summarized
        self._usage_before = self._engine.usage
        self._request_started = time.monotonic()
        # With the first request of the conversation only; a request that goes nowhere takes it out of the
        # conversation with itself, so it is kept for the next one (_recap_sent).
        recap, self._recap = getattr(self, "_recap", ""), ""
        self._recap_sent = recap
        self._outcomes_sent = []
        # ``preoffer=False``: a turn of its own (a read-only look at the map) brings its own tools and skills, and the words of
        # its request must not add to them (core/agent/preoffer.py).
        joined = self._preoffer(text, self._request_posture, rules) if preoffer else ()
        self._say_large_request()
        self._engine.send(text, lambda full: "\n\n".join(part for part in (self._project_context(full), recap) if part),
                          preload=joined, request_id=self._request_id,
                          **({"more_power": True} if more_power else {}))
        self._show_undo_state()  # Undo of the action bar and Ctrl+Z wait for the end of the turn
        if self._engine.summarized > summarized:
            note = _tr("The oldest requests of this conversation are now summed up in a few lines, to keep it short.")
            self.panel.add_note(note)
            self._record("note", note)
        return True

    def _say_large_request(self) -> None:
        """One line in the thread when the request that leaves may take a large part of the units left: the last one of
        the conversation did (core/agent/cloud_usage.large_request). Nothing waits for it, nothing is refused."""
        ask = getattr(getattr(self, "_cloud_cost", None), "large_next", None)
        try:  # the panel already says the request is under way: nothing here may keep it from leaving
            large = ask() if ask is not None else None
            if isinstance(large, tuple):
                from ..widgets.agent_panel import qgis_locale
                from ..widgets.agent_units_gauge import cost_words, number_left
                cost, left = large
                self.panel.add_note(_tr("The last request cost {}. Units left: {}. The next one may take a large part "
                                        "of them.").format(cost_words(cost, qgis_locale()), number_left(left.left)))
        except Exception:
            logger.debug("Agent: the large request was not announced", exc_info=True)

    def _read_project(self):
        """``(layers, selections, view)`` now, as plain dicts; None when they cannot be read."""
        try:
            layers = self._layer_rows()
            view = asdict(self._accessor().map_context())
        except Exception:  # the request goes without it: the model reads the project with its tools
            logger.debug("Agent: project summary not read", exc_info=True)
            return None
        view["active_fields"] = self._active_fields(view.get("active_layer_id"))
        try:  # an order of drawing the user set apart from the tree (Layer Order panel)
            view["custom_order"] = bool(QgsProject.instance().layerTreeRoot().hasCustomLayerOrder())
        except Exception:  # noqa: BLE001
            view["custom_order"] = False
        view["links"] = self._layer_links(layers[:MAX_LAYERS])
        return layers, view.get("selections") or [], view

    @staticmethod
    def _layer_links(rows) -> Optional[list]:
        """The links between the layers of ``rows`` (those the state lists), with what says each: those the panels follow
        and those only a form or a join says (adapters/modules/links.py ``told``). No value of a layer is read, no
        database asked. None when they cannot be read."""
        try:
            from ...adapters.modules import links
            project = QgsProject.instance()
            layers = [project.mapLayer(row["layer_id"]) for row in rows if row["layer_kind"] == LayerKind.VECTOR.value]
            found = links.told([layer for layer in layers if layer is not None], project)
            return [dict(link._asdict(), origin=origin) for link, origin in found.items()]
        except Exception:
            logger.debug("Agent: links between the layers not read", exc_info=True)
            return None

    @staticmethod
    def _active_fields(layer_id) -> list:
        """The names of the fields of the active layer when it is a vector layer, for the state sent with a request
        (core/agent/project_summary.py): a small model guessed the name of a field it had not read. Names only, no
        value; [] for another kind of layer or when they cannot be read."""
        try:
            layer = QgsProject.instance().mapLayer(str(layer_id)) if layer_id else None
            fields = layer.fields() if layer is not None and hasattr(layer, "fields") else None
            return [field.name() for field in fields] if fields is not None else []
        except Exception:
            logger.debug("Agent: fields of the active layer not read", exc_info=True)
            return []

    @staticmethod
    def _layer_rows() -> list:
        """What the summary of a request reads of ``list_layers``, in the order of the layer tree.

        Read here, not through the accessor: its list_layers counts every vector layer, and featureCount() of a web
        service or a remote file can be a request to its server, on the main thread, at each request and at the
        end of each turn. Their count is left out (-1).
        """
        from ...adapters.public_api.introspection import tree_places
        from ...adapters.public_api.map_coherence import style_digest
        from ...adapters.public_api.operations import layer_kind
        from ...adapters.qgis.coverage_layers.snapshots import registry
        from ...adapters.qgis.feature_count import COUNT_BUDGET, exact_feature_count, may_try, of_result, table_seconds
        from ...adapters.qgis.source_capability_probe import counts_cheaply
        places, derived = tree_places() or {}, registry()
        rows = []
        deadline = time.monotonic() + COUNT_BUDGET  # one budget for the filtered GeoPackages GDAL reads
        for layer in QgsProject.instance().mapLayers().values():
            try:
                kind = layer_kind(layer)
                if kind not in (LayerKind.VECTOR, LayerKind.RASTER, LayerKind.POINT_CLOUD) or not layer.isValid():
                    continue
                if kind is LayerKind.VECTOR:
                    tables = table_seconds()
                    count = (exact_feature_count(layer, deadline - time.monotonic(), may_try())
                             if counts_cheaply(layer) else None)
                    deadline += table_seconds() - tables  # a whole table counted has a budget of its own
                    count = of_result(layer, count)
                else:
                    count = layer.pointCount() if kind is LayerKind.POINT_CLOUD else None
                subset = (layer.subsetString() or "") if hasattr(layer, "subsetString") else ""
                snapshot = derived.get(layer.id())
                clip = "" if snapshot is None else ("filtermate:clip" if snapshot.geometry_wkt else "filtermate:selection")
                rank, group, visible = places.get(layer.id(), (len(places), "", True))
                rows.append((rank, {"layer_id": layer.id(), "name": layer.name(), "layer_kind": kind.value,
                                    "feature_count": count if isinstance(count, int) else -1,
                                    "crs_authid": layer.crs().authid(), "group": group, "visible": visible,
                                    "active_filter_expression": subset or clip,
                                    "style": _style_of(style_digest, layer)}))
            except (RuntimeError, AttributeError):  # a layer deleted meanwhile: the others are still told
                logger.debug("Agent: a layer left out of the summary", exc_info=True)
        return [row for _rank, row in sorted(rows, key=lambda item: item[0])]

    def _project_context(self, full: bool = True) -> str:
        """The map, the layers, their filters, the selections now and what the user changed since the last answer:
        the whole of it at the first request and after the history was rewritten (``full``), else what changed only,
        and the notes, the memory, the custom panels, recipes and protected layers when they changed (token diet,
        lot 3).

        Sent after the request; empty when the project cannot be read.
        """
        full = full or self._context_memory.empty or self._seen is None
        read = self._read_project()
        if self._engine is not None:
            self._engine.session.other_units = read is not None and bool(read[2].get("project_units"))
        if read is None:
            summary = ""
        else:
            summary = project_summary(*read, before=self._seen) if full else project_update(*read, before=self._seen)
        self._state_sent = None if read is None else project_state(*read, previous=self._seen)
        try:
            notes = notes_block(read_notes())
        except Exception:  # the request goes without them
            logger.debug("Agent: project notes not read", exc_info=True)
            notes = ""
        memory = self._memory_part(read, query=getattr(self, "_last_request", ""))
        try:
            from ...adapters.agent.modules_tools import as_read
            from ...adapters.modules.pages_store import read_pages
            from ...adapters.modules.store import read_modules
            modules = modules_part(as_read(self._parent_widget, read_modules()), read_pages())
        except Exception:
            modules = ""
        try:
            recipes = recipes_block(read_recipes())
        except Exception:  # the request goes without them
            recipes = ""
        try:
            protected = self._protection.names()
        except Exception:  # the request goes without them
            protected = []
        outcomes, self._settings_outcomes = self._settings_outcomes, []  # the cards answered since the last request
        self._outcomes_sent = outcomes  # given back if the request is taken out of the conversation
        return compose(self._context_memory.delta(ContextParts(
            summary=summary, notes=notes, memory=memory, modules=modules, recipes=recipes,
            protected=protected_part(protected), decided=decided_part(outcomes), level=self._level_part()),
            full))

    def _level_part(self) -> str:
        """The current mode of the request as an instruction to the model."""
        return posture_note(getattr(self, "_request_posture", "") or as_posture(self._request_mode))

    @staticmethod
    def _memory_part(read, query: str = "") -> str:
        """The notes kept from one project to the next that are for this project (core/agent/memory.py): those for
        every project, and those of the sources of its layers. "" when the option is off, when none is kept, or when
        the file cannot be read (the Memory tab of the settings says why): the request goes without them.

        ``read``: what ``_read_project`` gave, None when the project could not be read (the notes for every project
        still go)."""
        try:
            values = load_settings()
            if not values.memory:
                return ""
            memory = read_memory()
            if not memory.notes:
                return ""
            layers, _selections, view = read if read is not None else ([], [], {})
            sources, active = (project_sources([row.get("layer_id", "") for row in layers],
                                               str(view.get("active_layer_id") or ""))
                               if any(note.scope == SCOPE_SOURCE for note in memory.notes) else ([], ""))
            return memory_block(memory_chosen(memory, sources, active, share_values=values.send_values, query=query))
        except Exception:  # the request goes without them
            logger.debug("Agent: memory not read", exc_info=True)
            return ""

    def pin_layers(self, tool: str, arguments: Dict[str, Any], before: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """``arguments`` with the layers of a removal, a deletion, an export or a local copy fixed.

        Left as they are when one of the layers they may mean is protected: the call is then refused, as it was."""
        if self.protection_refusal(ToolCallPart("", tool, arguments)):
            return arguments
        made = [layer["id"] for _name, _arguments, _failed, _label, layers in self._request_calls for layer in layers]
        return layer_names.pinned(arguments, tool, before, made)

    def protection_refusal(self, call: ToolCallPart) -> str:
        """What a call that would change a protected layer, or of a tool turned off, is answered; "" otherwise."""
        try:
            if self._policy.turned_off(call.name):
                return self._policy.refusal_text(call.name, call.arguments)
            return self._policy.protection_refusal(call.name, call.arguments)
        except Exception:  # a change of layers is never let through unchecked; a read still runs
            logger.debug("Agent: protected layers not read", exc_info=True)
            from ...core.agent.permissions import PROTECTION_UNREADABLE, changes_layers
            return PROTECTION_UNREADABLE if changes_layers(call.name, call.arguments) else ""

    def _remember_project(self) -> None:
        """The project as the agent leaves it: what differs at the next request is the user's doing.

        But for the links between its layers, those the request told: a key of the database the panels found while the
        answer ran, a link added meanwhile, is news to the agent."""
        read = self._read_project()
        if read is None:
            self._seen = None
            return
        layers, selections, view = read
        self._seen = project_state(layers, selections, dict(view, links=None), previous=self._state_sent or self._seen)

    def _on_stop(self) -> None:
        if self._look.busy:  # the look at the map is the request under way: it ends, nothing of the chat is touched
            self._look.cancel()
            return
        self._set_activity('stopping')
        self.panel.pause_queued()
        self._leave_memory_cards(self._memory_request)
        abort_active(CHAT_WAITS)  # a connector or a platform the chat waits for
        if self._replaying:  # a recipe stops before its next step
            self._replay_stop = True
        self._recipe_after = None  # and one the agent was asked to run does not start
        if self._engine is not None:
            self._engine.cancel()

    def _on_undo(self) -> bool:
        """Whether the turn was undone whole (``FilterMateDockWidget._step_agent_from_dock``)."""
        if self.chat_busy():
            return False
        busy = self._checkpoint.busy()
        if busy:
            self._say(busy, error=True)
            return False
        applied = [turn for turn in TurnCheckpoint.turns() if turn.get("applied")]
        undone = applied[-1].get("request") or "" if applied else ""
        restored, skipped = self._checkpoint.undo()
        if restored:
            self._leave_memory_cards(self._memory_request)
        if not undo_report.held(skipped):
            self._forget_undone_steps(undone)
        message = _tr("Restored: {}.").format(", ".join(restored)) if restored else _tr("Nothing to restore.")
        self._say(message + card_texts.left_as_is(skipped, undo=True))
        self._refresh_history()
        return bool(restored) and not skipped

    def _say(self, text: str, error: bool = False, offer_settings: Union[bool, str] = False) -> None:
        if not getattr(self, "_unloaded", False):  # its panel is gone with the plugin
            self.panel.set_status(text, error, offer_settings)

    def _set_activity(self, phase: str) -> None:
        setter = getattr(self.panel, 'set_activity_phase', None)
        if callable(setter):
            setter(phase)

    def _tool_activity(self, call: ToolCallPart) -> str:
        if call.name in (OPEN_DATA_TOOL, SEARCH_DATASETS, CHECK_DATASET_FILE, 'search_data_sources', 'search_skills', 'search_processing_extensions',
                         'search_imagery', 'find_place', 'find_algorithms', 'list_database_tables'):
            return 'searching'
        if call.name in ('run_algorithm', 'contour_lines', 'make_cartogram', 'cross_filter', 'geometry_filter',
                         'point_cloud_filter', 'apply_filter', 'segment_objects', 'detect_objects'):
            return 'processing'
        if call.name in ('update_features', 'delete_features', 'add_features', 'add_field', 'set_form', 'relations'):
            return 'editing'
        if call.name in ('export_layers', 'export_layout', 'export_chart', 'export_infographic', 'export_settings_profile'):
            return 'exporting'
        if call.name in ('set_layer_style', 'set_labels', 'design_style', 'apply_style_preset', 'create_layout',
                         'edit_layout', 'show_chart', 'show_infographic', 'map_theme'):
            return 'designing'
        if call.name in ('zoom_to', 'flash_features', 'control_qgis', 'set_active_layer', 'set_exploring'):
            return 'navigating'
        spec = self._tools.get(call.name)
        if spec is not None and spec.open_world and call.name not in (RUN_PYTHON, RUN_CHART_CODE):
            return 'fetching'
        return 'reading' if spec is not None and spec.read_only else 'working'

    @contextmanager
    def _activity(self, phase: str):
        """Temporary activity for a real wait; Stop and a new conversation retain their own state."""
        getter = getattr(self.panel, 'activity_phase', None)
        previous = getter() if callable(getter) else 'thinking'
        generation = self._memory_generation
        self._set_activity(phase)
        try:
            yield
        finally:
            if generation == self._memory_generation and (not callable(getter) or getter() == phase):
                self._set_activity(previous)

    # --- what the conversation does (ChatListener) --------------------------------

    def on_text(self, text: str) -> None:
        if self._abandoned:
            return
        self._set_activity('responding')
        self.panel.add_text(text)
        self._answer.append(text)

    def _again(self, step):
        """``step`` (a new try of the model turn), once the status no longer says a new try is coming."""
        def run():
            if not self._abandoned and self.chat_busy():
                self._set_activity('thinking')
                self.panel.set_status(_tr("Thinking…"))
            step()
        return run

    def on_retry(self, seconds: float, error: ProviderError) -> None:
        """The service failed for a moment: the engine asks it again by itself after ``seconds``."""
        if self._abandoned:
            return
        self._set_activity('retry')
        self.count_down(error, max(1, round(seconds)))

    def count_down(self, error: ProviderError, left: int, said: str = "") -> None:
        """The line says in how many seconds the agent goes on, every second, until it holds other words than the ones
        written here (``said``): the new try, Stop, another request."""
        try:
            if said and self.panel.status.text() != said:
                return
            said = retry_words(error, left)
            self.panel.set_status(said)
        except RuntimeError:  # the panel is gone with its dock
            return
        if left > 1:
            QTimer.singleShot(1000, lambda: self.count_down(error, left - 1, said))

    def on_images_left_out(self) -> None:
        """The request was too large for the service with all its images: the agent no longer sees the first ones."""
        if self._abandoned:
            return
        note = _tr("The oldest images of the map were left out of this request: with them it was too large for "
                   "FilterMate Cloud.")
        self.panel.add_note(note)
        self._record("note", note)

    def _flush_answer(self) -> None:
        """What the screen showed of the answer so far goes in the transcript, in its place."""
        if self._answer:
            self._record("text", "".join(self._answer))
            self._answer = []

    @staticmethod
    def _layer_names(call: ToolCallPart) -> Tuple[str, ...]:
        """The layers a call is about, as its card names them (in bold): by their name, the model often names a layer by its
        id (2026-11-22: "Style of Relief__MNS_Copernicus__ada11928_5545_..." beside "Style of Milieux naturels")."""
        args = layer_names.named(call.arguments, call.name)
        names = [args.get(key) for key in ("layer", "layer_name", "source_layer")]
        for key in ("target_layers", "layers"):
            values = args.get(key)
            for value in values if isinstance(values, list) else ():
                names.append(value.get("layer") if isinstance(value, dict) else value)  # set_layer_options
        return tuple(dict.fromkeys(name for name in names if isinstance(name, str) and name.strip()))

    @staticmethod
    def _names(values) -> str:
        listed = values if isinstance(values, (list, tuple)) else [values] if values else []  # what the model wrote
        return ", ".join(str(value) for value in listed)

    def _describe(self, call: ToolCallPart) -> str:
        """What the tool does, in the words of the user."""
        args = layer_names.named(call.arguments, call.name)
        if call.name in self._connector_labels:
            return self._connector_labels[call.name]
        gate = connector_gate(call)
        if gate is not None:
            source = self._connector_source(gate.name)
            return _tr("Connector: {}").format(one_line(shown_title(source) if source is not None else gate.name, 100))
        if call.name == SEARCH_DATASETS and isinstance(args.get("fallback"), dict):
            fallback = args["fallback"]
            return _tr("Searching {} for {} with fallback to {}").format(
                args.get("platform", "datagouv"), one_line(args.get("query", ""), 100), fallback.get("platform", ""))
        layer = str(args.get("layer") or args.get("layer_name") or "")
        return {
            "list_layers": lambda: _tr("Reading the layers"),
            "describe_layer": lambda: _tr("Reading the fields of {}").format(layer),
            "field_values": lambda: _tr("Reading the values of {}").format(args.get("field", "")),
            "layer_statistics": lambda: _tr("Computing statistics on {}").format(layer),
            "sample_features": lambda: _tr("Reading features of {}").format(layer),
            "identify_at": lambda: _tr("Reading the map at a point"),
            VIEW_MAP: lambda: _tr("Looking at the map"),
            "open_layout": lambda: _tr("Layout {}").format(args.get("name", "")),
            'qgis_capabilities': lambda: _tr('Available QGIS interfaces'),
            'control_qgis': lambda: _tr('QGIS interface: {}').format(args.get('action', '')),
            "preview_atlas": lambda: _tr("Atlas of {}").format(args.get("layout", "")),
            "flash_features": lambda: _tr("Flash features of {}").format(layer),
            "set_active_layer": lambda: _tr("Active layer: {}").format(layer),
            "show_message": lambda: _tr("Message in QGIS"),
            "save_favorite": lambda: _tr("Favorite kept: {}").format(args.get("name", "")),
            "find_algorithms": lambda: _tr("Looking for a Processing algorithm"),
            "describe_algorithm": lambda: _tr("Reading the algorithm {}").format(args.get("algorithm_id", "")),
            "run_algorithm": lambda: _tr("Processing: {}").format(args.get("algorithm_id", "")),
            "open_model": lambda: _tr("Opening the Processing model designer"),
            LOAD_SKILL: lambda: _tr("Skill: {}").format(
                one_line(agent_skill_names.title(str(args.get("name", ""))) or str(args.get("name", "")), 60)),
            "set_layer_style": lambda: _tr("Style of {}").format(layer),
            "set_labels": lambda: _tr("Labels of {}").format(layer),
            "list_style_presets": lambda: _tr("Looking for an official style"),
            "apply_style_preset": lambda: _tr("Official style of {}").format(layer),
            "update_features": lambda: _tr("Edit of {} (not saved)").format(layer),
            "delete_features": lambda: _tr("Features deleted from {} (not saved)").format(layer),
            "add_features": lambda: _tr("Features added to {} (not saved)").format(layer),
            "set_project_crs": lambda: _tr("Project CRS: {}").format(args.get("crs", "")),
            "suggest_crs": lambda: _tr("Looking for a projection"),
            "design_style": lambda: _tr("Style of {}").format(layer),
            "list_palettes": lambda: _tr("Reading the palettes"),
            "make_cartogram": lambda: _tr("Cartogram of {}").format(layer),
            "create_layout": lambda: _tr("Layout {}").format(args.get("name", "")),
            "export_layout": lambda: _tr("Layout {} exported").format(args.get("name", "")),
            "describe_layout": lambda: _tr("Reading the layout {}").format(args.get("name", "")),
            "set_atlas": lambda: _tr("Atlas of {}").format(args.get("layout", "")),
            "edit_layout": lambda: _tr("Layout {} changed").format(args.get("layout", "")),
            SHOW_CHART: lambda: _tr("Chart: {}").format(args.get("title") or args.get("field") or layer
                                                        or args.get("kind", "")),
            EXPORT_CHART: lambda: _tr("Chart {} saved as {}").format(args.get("chart_id", ""),
                                                                     str(args.get("format") or "png").upper()),
            RUN_CHART_CODE: lambda: _tr("Chart {} drawn with d3 code (expert)").format(args.get("chart_id", "")),
            CHART_TO_LAYOUT: lambda: _tr("Chart {} put in the layout {}").format(args.get("chart_id", ""),
                                                                                  args.get("layout", "")),
            RUN_PYTHON: lambda: _tr("Python code (expert, not undone)"),
            SHOW_CODE: lambda: _tr("Code: {}").format(one_line(str(args.get("name", "")), 80)),
            ADD_NOTE: lambda: _tr("Note kept for this project"),
            "show_infographic": lambda: _tr("Infographic: {}").format(args.get("title", "")),
            "export_infographic": lambda: _tr("Infographic {} saved as {}").format(
                args.get("infographic_id", ""), str(args.get("format") or "html").upper()),
            REMOVE_NOTE: lambda: _tr("Note {} forgotten").format(args.get("number", "")),
            "add_field": lambda: _tr("Field {} added to {} (not saved)").format(args.get("name", ""), layer),
            "join_layers": lambda: _tr("{} joined to {}").format(args.get("join_layer", ""), layer),
            "set_form": lambda: _tr("Form of {}").format(layer),
            "relations": lambda: _tr("Relations: {} {}").format(args.get("action", ""), args.get("name", "")).strip(),
            "group_layers": lambda: _tr("Layers put in {}").format(args.get("group") or _tr("the top of the tree")),
            "rename_layer": lambda: _tr("{} renamed {}").format(layer, args.get("name", "")),
            "bookmark": lambda: _tr("Bookmark: {} {}").format(args.get("action", ""), args.get("name", "")).strip(),
            "map_theme": lambda: _tr("Map theme: {} {}").format(args.get("action", ""), args.get("name", "")).strip(),
            CREATE_WIDGET: lambda: _tr("Widget: {}").format(args.get("title") or args.get("field") or layer
                                                            or args.get("layer", "")),
            REMOVE_WIDGET: lambda: _tr("Widget {} removed").format(args.get("widget_id", "")),
            "set_widget": lambda: _tr("Widget: {}").format(args.get("title") or args.get("field")
                                                           or args.get("widget_id", "")),
            "create_module": lambda: labelled(QCoreApplication.translate("Modules", "Custom panels"),
                                              args.get("title", "")),
            "set_module": lambda: WORDS_SEPARATOR.join([
                labelled(QCoreApplication.translate("Modules", "Custom panels"),
                         args.get("title") or args.get("module_id", "")),
                *card_texts.page_named(args.get("dashboard"))]),  # what is kept under a name is said by the step
            "remove_module": lambda: labelled(QCoreApplication.translate("Modules", "Delete this panel"),
                                              args.get("module_id", "")),
            "split_module": lambda: _tr("Panel {} split").format(args.get("module_id", "")),
            PROPOSE_PANELS: lambda: _tr("Proposing panels for the project"),
            SHOW_PLAN: lambda: _tr("Showing the plan of the panels"),
            PROPOSE_SKILL: lambda: _tr("Writing a skill from the conversation"),
            DESCRIBE_MODULE: lambda: _tr("Reading the panel {}").format(self._panel_title(args.get("module_id", ""))),
            SAVE_RECIPE: lambda: _tr("Recipe kept: {}").format(args.get("name", "")),
            REMOVE_RECIPE: lambda: _tr("Recipe {} forgotten").format(args.get("recipe_id", "")),
            RUN_RECIPE: lambda: _tr("Recipe: {}").format(self._recipe_name(str(args.get("recipe_id", "")))),
            "preview_filter": lambda: _tr("Trying a filter on {}").format(layer),
            "map_context": lambda: _tr("Reading the map"),
            "filter_state": lambda: _tr("Reading the active filters"),
            "list_favorites": lambda: _tr("Reading the favorites"),
            "apply_filter": lambda: _tr("Filter on {}").format(layer),
            "cross_filter": lambda: _tr("Filter on {} by {}").format(self._names(args.get("target_layers")),
                                                                     args.get("source_layer", "")),
            "geometry_filter": lambda: _tr("Filter on {} by an area").format(self._names(args.get("target_layers"))),
            "point_cloud_filter": lambda: _tr("Filter on the points of {}").format(self._names(args.get("layers"))),
            "clear_filters": lambda: _tr("Filters removed from {}").format(self._names(args.get("layers"))),
            "apply_favorite": lambda: _tr("Favorite applied"),
            "export_layers": lambda: _tr("Export of {}").format(self._names(self._layer_names(call))),
            FILTER_AND_EXPORT_ZIP: lambda: _tr("Filter and export a ZIP for {}").format(layer),
            "zoom_to": lambda: _tr("Zoom on {}").format(layer or (_tr("an area") if args.get("extent_wkt") else _tr("everything"))),
            "select_features": lambda: (_tr("Selection cleared on {}") if args.get("clear") else _tr("Selection on {}")).format(layer),
            "set_layers_visibility": lambda: (_tr("Shown: {}") if args.get("visible") else _tr("Hidden: {}")).format(
                self._names(args.get("layers"))),
            "add_layer": lambda: _tr("Layer added: {}").format(args.get("name") or str(args.get("source", ""))[-60:]),
            # The objects SAM draws are a layer added: the same words, already in every language.
            "segment_objects": lambda: _tr("Layer added: {}").format(
                args.get("name") or "{} (SAM)".format(args.get("guide_layer", ""))),
            "similar_objects": lambda: _tr("Layer added: {}").format(
                args.get("name") or "{} (similar objects)".format(args.get("raster", ""))),
            "detect_objects": lambda: _tr("Layer added: {}").format(
                args.get("name") or "{} ({})".format(args.get("raster", ""), ", ".join(
                    str(item).replace("_", " ") for item in args.get("classes") or ()))),
            "remove_layers": lambda: _tr("Layers removed: {}").format(self._names(args.get("layers"))),
            "search_open_data": lambda: _tr("Searching {} for {}").format(args.get("platform", ""), args.get("query", "")),
            SEARCH_DATASETS: lambda: _tr("Searching {} for {}").format(args.get("platform", ""), args.get("query", "")),
            CHECK_DATASET_FILE: lambda: _tr("Searching {} for {}").format(args.get("platform", ""), args.get("dataset_id", "")),
            "search_imagery": lambda: _tr("Searching satellite imagery on {}").format(args.get("platform", "")),
            "find_place": lambda: _tr("Searching {} for the place {}").format(
                args.get("platform", "ign_geocoder"), args.get("query", "")),
            LIST_TABLES: lambda: _tr("Reading the tables of {}").format(self._database_title(args.get("connection", ""))),
            ADD_TABLE: lambda: _tr("Table added: {}").format(args.get("name") or args.get("table", "")),
            "add_service_layer": lambda: _tr("Layer added: {}").format(args.get("name") or args.get("typename", "")),
            "add_basemap": lambda: _tr("Basemap added: {}").format(
                args.get("name") or self._basemap_label(str(args.get("platform", "")), short=True)),
            # Elevation, contours and a copy are layers added: the same words, already in every language.
            "add_elevation": lambda: _tr("Layer added: {}").format(
                one_line(str(args.get("name") or ""), 100) or self._elevation_label(str(args.get("platform", "")),
                                                                                   short=True)),
            POPULATION_TOOL: lambda: _tr("Layer added: {}").format(
                one_line(str(args.get("name") or ""), 100) or self._population_label(str(args.get("platform", "")),
                                                                                    short=True)),
            # A name is shown as the model sent it, not checked yet: on one line.
            "add_osm_features": lambda: _tr("Layer added: {}").format(
                one_line(str(args.get("name") or ""), 100) or self._osm_tags(args)),
            "contour_lines": lambda: _tr("Layer added: {}").format(
                one_line(str(args.get("name") or ""), 100) or "Contours {}".format(one_line(str(args.get("interval", "")), 20))),
            "duplicate_layer": lambda: _tr("Layer added: {}").format(
                one_line(str(args.get("name") or ""), 100) or "{} (copy)".format(layer)),
            "local_copy": lambda: (_tr("Back to the service: {}") if args.get("action") == "back"
                                   else _tr("Copy again: {}") if args.get("action") == "again"
                                   else _tr("Local copy: {}")).format(layer),
            UNDO_AGENT_STEP: lambda: _tr("Undo of the last request"),
            "describe_settings": lambda: _tr("Reading the settings of FilterMate"),
            "show_settings_link": lambda: _tr("Reading the settings of FilterMate"),
            AGENT_OPTIONS: lambda: _tr("Reading the options of the agent"),
            TURN_OFF_OPTIONS: lambda: _tr("Turning off: {}").format(", ".join(
                str(name) for name in args.get("sources") or [])),
            TURN_ON_OPTIONS: lambda: _tr("Turning on: {}").format(", ".join(
                str(name) for name in args.get("sources") or [])),
            "export_settings_profile": lambda: _tr("Profile of settings saved: {}").format(args.get("name", "")),
            "apply_settings_profile": lambda: _tr("Profile of settings applied: {}").format(args.get("name", "")),
            "get_setting": lambda: _tr("Reading the setting {}").format(args.get("path", "")),
            "change_settings": lambda: _tr("Settings of FilterMate: {}").format(", ".join(
                str(change.get("path", "")).rsplit(".", 1)[-1] for change in (args.get("changes") or [])
                if isinstance(change, dict))),
            "layer_options": lambda: _tr("Reading the panel options"),
            "export_options": lambda: _tr("Reading the panel options"),
            "set_layer_options": lambda: _tr("Panel options of: {}").format(", ".join(
                str(item.get("layer", "")) for item in (args.get("layers") or []) if isinstance(item, dict))),
            "set_export_options": lambda: _tr("Export options of the panel"),
            "set_exploring": lambda: _tr("EXPLORING: {}").format(self._exploring_words(args)),
        }.get(call.name, lambda: call.name.replace("_", " "))()

    @staticmethod
    def _exploring_words(arguments) -> str:
        """What a set_exploring call asks, on one line: the layer, +button turned on, −button turned off, the
        buttons pressed (the short names of the rail, as its setting writes them)."""
        tools = arguments.get("tools") if isinstance(arguments.get("tools"), dict) else {}
        press = arguments.get("press") if isinstance(arguments.get("press"), list) else []
        parts = [str(arguments.get("layer") or "")]
        parts += [f"+{name}" for name, on in tools.items() if on is True]
        parts += [f"\u2212{name}" for name, on in tools.items() if on is False]
        parts += [str(name) for name in press]
        return one_line(", ".join(part for part in parts if part), 120)

    def _offer_exploring(self, call: ToolCallPart, result: ToolResultPart) -> None:
        """EXPLORING was driven while the user cannot see it (folded behind the chat they are in): a button of the
        thread opens it, once per request. Nothing folds the chat by itself."""
        if call.name != "set_exploring" or result.is_error or self._exploring_offered:
            return
        try:
            seen = json.loads(result.content).get("in_view", True)
        except (ValueError, AttributeError):
            return
        if seen is False:
            self._exploring_offered = True
            self.panel.add_link(_tr("Open EXPLORING"), self._open_exploring)

    def _open_exploring(self) -> None:
        from ...adapters.public_api.exploring_drive import bring_in_view
        bring_in_view(self._parent_widget)

    @staticmethod
    def _renamed_to(tool: str, arguments) -> str:
        """The new name a ``rename_layer`` step gives a layer; "" for any other step, or a group renamed."""
        if tool != "rename_layer" or arguments.get("group") or not isinstance(arguments.get("name"), str):
            return ""
        return arguments["name"]

    @staticmethod
    def _layer_params(step):
        """The parameters of the algorithm of a ``run_algorithm`` step that take layers; None for another step, or an
        algorithm Processing does not know here (every parameter is then read as a layer)."""
        if step["tool"] != "run_algorithm":
            return None
        try:
            from qgis.core import QgsApplication
            from ...core.agent.processing_policy import LAYER_INPUTS, MULTI_LAYER_INPUTS
            algorithm = QgsApplication.processingRegistry().algorithmById(str(step["arguments"].get("algorithm_id", "")))
        except Exception:  # Processing missing: read as layers, the safer side
            return None
        if algorithm is None:
            return None
        return frozenset(definition.name() for definition in algorithm.parameterDefinitions()
                         if definition.type() in LAYER_INPUTS | MULTI_LAYER_INPUTS)

    @staticmethod
    def _project_layers() -> dict:
        """``{id: name}`` of the layers of the project, as it lists them (by id): what a step made is what is new after
        it."""
        names = {}
        for layer_id, layer in QgsProject.instance().mapLayers().items():
            try:
                names[layer_id] = layer.name()
            except RuntimeError:  # deleted meanwhile
                continue
        return names

    def on_tool_start(self, call: ToolCallPart) -> None:
        self._layers_before = tuple(self._project_layers())
        if self._abandoned:
            return
        self._set_activity(self._tool_activity(call))
        # The step number of this turn (S5, P6): long turns read as progress, not as a stall.
        label = self._describe(call)
        self._told = (call.call_id, label, self._layer_names(call))
        self.panel.set_status(_tr("Step {} · {}…").format(len(self._request_calls) + 1, label))
        self.panel.add_step(label)

    def _words_of(self, call: ToolCallPart) -> Tuple[str, Tuple[str, ...]]:
        """What the thread writes of a call that ran, and the layers it names: as they were said when it began. A layer
        the call removed has no name left in the project, one it renamed has another."""
        call_id, label, names = getattr(self, "_told", None) or ("", "", ())
        if label and call_id == getattr(call, "call_id", None):
            return label, names
        return self._describe(call), self._layer_names(call)

    def on_tool_end(self, call: ToolCallPart, result: ToolResultPart) -> None:
        if self._abandoned:  # a tool of a conversation left, ending: its card belongs to no thread now
            return
        if result.is_error:
            logger.info("Agent tool %s refused: %s", call.name, result.content[:300])
        self.panel.finish_steps(not result.is_error)
        label, names = self._words_of(call)
        self._log_action(call, result, label, strong=names)
        if call.name == "processing_history" and not result.is_error and (call.arguments.get("layer") or call.arguments.get("run_id")):
            from .agent_processing import show_history
            self._flush_answer()
            show_history(self, result)
        self._show_chart_card(call, result)
        self._show_infographic_card(call, result)
        self._show_code_card(call, result)
        self._offer_exploring(call, result)
        made = [] if result.is_error else made_layers(self._layers_before, self._project_layers())
        arguments = call.written or call.arguments  # a recipe finds the layer by its name again, not by an id gone since
        if call.name == "zoom_to" and getattr(self, "_zoom_arguments", None) is not None:
            arguments, self._zoom_arguments = self._zoom_arguments, None  # with the CRS its extent was asked in
        self._request_calls.append((call.name, arguments, result.is_error, one_line(label, STEP_CHARS), made))
        if made and not getattr(self, '_copy_offered', True):
            self._offer_local_copy(load_settings())  # a web service layer the agent added: copied in this turn
        self.panel.set_status(_tr("Thinking…"))
        self._set_activity('thinking')

    def _show_chart_card(self, call: ToolCallPart, result: ToolResultPart) -> None:
        """A chart show_chart drew, in a card of the thread; the transcript keeps a line of it (an SVG is too large
        for it)."""
        chart, self._charts.pending = self._charts.pending, None
        if call.name not in (SHOW_CHART, RUN_CHART_CODE) or result.is_error or chart is None:
            return
        request = chart.request
        if request.layer:
            caption = _tr("{} · {} features as filtered when drawn").format(
                chart.meta.get("layer_name", ""), chart.meta.get("features", 0))
        else:
            caption = _tr("Data given by the agent")
        if chart.code:
            caption += " · " + _tr("d3 code written by the agent (expert)")
        self._flush_answer()
        self.panel.add_chart(request.title, chart.svg, caption,
                             on_save=lambda file_format, chart_id=chart.chart_id: self._save_chart(chart_id,
                                                                                                  file_format),
                             on_layout=lambda button, chart_id=chart.chart_id: self._chart_layout_menu(chart_id,
                                                                                                      button))
        self._record("note", _tr("Chart: {}").format(request.title or request.kind))

    def _show_infographic_card(self, call: ToolCallPart, result: ToolResultPart) -> None:
        """An infographic show_infographic stacked, in a card of the thread; the transcript keeps its title."""
        if call.name != "show_infographic":
            return
        infographic, self._charts.pending_infographic = self._charts.pending_infographic, None
        if result.is_error or infographic is None:
            return
        request = infographic.request
        caption = request.caption or _tr("{} charts as composed").format(len(request.chart_ids))
        if request.source:
            caption += " · " + request.source
        self._flush_answer()
        self.panel.add_chart(request.title, infographic.svg, caption,
                             on_save=lambda file_format, infographic_id=infographic.infographic_id:
                             self._save_infographic(infographic_id, file_format),
                             on_layout=None)
        self._record("note", _tr("Infographic: {}").format(request.title))

    def _save_infographic(self, infographic_id: str, file_format: str) -> None:
        """PNG, JPG or SVG of an infographic card: where the user chooses."""
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        from qgis.core import QgsSettings
        try:
            infographic = self._charts.infographic(infographic_id)
        except ToolFailure as exc:
            QMessageBox.warning(self.panel, _tr("Infographic"), str(exc))
            return
        settings = QgsSettings()
        folder = settings.value("FilterMate/agent/chart_folder", str(_default_export_root()), type=str)
        names = {"png": _tr("PNG image (*.png)"), "jpg": _tr("JPEG image (*.jpg *.jpeg)"),
                 "svg": _tr("SVG drawing (*.svg)"), "pdf": _tr("PDF document (*.pdf)")}
        default = os.path.join(folder, f"{file_stem(infographic.request.title or infographic_id)}.{file_format}")
        path, _ = QFileDialog.getSaveFileName(self.panel, _tr("Save the infographic"), default,
                                              names[file_format])
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += "." + file_format
        try:
            from ...filtermate_api.export_root import assert_export_destination
            assert_export_destination(path)
            self._charts.save_infographic_as(infographic_id, path)
        except Exception as exc:
            logger.warning("Infographic not saved: %s", exc)
            QMessageBox.warning(self.panel, _tr("Infographic"),
                                _tr("The infographic could not be saved: {}").format(exc))
            return
        settings.setValue("FilterMate/agent/chart_folder", os.path.dirname(path))
        self.panel.add_note(_tr("Infographic saved: {}").format(os.path.basename(path)))
        self._outputs.show(path)
        self._save_transcript()

    def _save_chart(self, chart_id: str, file_format: str) -> None:
        """PNG, JPG or SVG of a card: where the user chooses."""
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        from qgis.core import QgsSettings
        try:
            chart = self._charts.chart(chart_id)
        except ToolFailure as exc:
            QMessageBox.warning(self.panel, _tr("Chart"), str(exc))
            return
        settings = QgsSettings()
        folder = settings.value("FilterMate/agent/chart_folder", str(_default_export_root()), type=str)
        names = {"png": _tr("PNG image (*.png)"), "jpg": _tr("JPEG image (*.jpg *.jpeg)"),
                 "svg": _tr("SVG drawing (*.svg)"), "pdf": _tr("PDF document (*.pdf)")}
        default = os.path.join(folder, f"{file_stem(chart.request.title or chart_id)}.{file_format}")
        path, _ = QFileDialog.getSaveFileName(self.panel, _tr("Save the chart"), default, names[file_format])
        if not path:
            return
        if not os.path.splitext(path)[1]:
            path += "." + file_format
        try:
            from ...filtermate_api.export_root import assert_export_destination
            assert_export_destination(path)
            self._charts.save_as(chart_id, path)
        except Exception as exc:  # a folder that cannot be written, a chart its layer can no longer draw
            logger.warning("Chart not saved: %s", exc)
            QMessageBox.warning(self.panel, _tr("Chart"), _tr("The chart could not be saved: {}").format(exc))
            return
        settings.setValue("FilterMate/agent/chart_folder", os.path.dirname(path))
        self.panel.add_note(_tr("Chart saved: {}").format(os.path.basename(path)))
        self._outputs.show(path)
        self._save_transcript()

    # --- scripts and models the agent shows (show_code) ------------------------------------------------------------

    def _show_code_tool(self, arguments: dict) -> dict:
        """show_code: a script or a Processing model checked without running it, drawn as a card when the tool ends
        (_show_code_card).

        Raises:
            ToolFailure: The code does not compile or defines no algorithm (the line says where), or the model is
                refused: the model fixes it, the user sees no broken card.
        """
        kind, name = str(arguments.get("kind", "")), str(arguments.get("name", ""))
        if kind not in CODE_KINDS:
            raise ToolFailure(f"kind is one of {', '.join(CODE_KINDS)}")
        if not re.fullmatch(CODE_NAME, name):
            raise ToolFailure("name: letters, digits and underscores, starting with a letter, 80 at most")
        if reserved_name(name):
            raise ToolFailure(f"name: {name} is the name of a device on Windows, choose another")
        code, definition = "", None
        if kind == "model":
            definition = arguments.get("definition")
            if not isinstance(definition, dict):
                raise ToolFailure("a model is given as its definition: name, inputs, steps and outputs")
            definition = {**definition, "name": name}  # the name on the card is the name of the model and its file
            if len(json.dumps(definition, ensure_ascii=False, default=str)) > MAX_CODE:
                raise ToolFailure(f"the definition is longer than {MAX_CODE:,} characters")
            from ...adapters.public_api.processing_models import build_model
            try:
                build_model(definition)  # built in memory: no step runs
            except (ValueError, ImportError) as exc:
                raise ToolFailure(f"the model is refused: {exc}") from exc
        else:
            code = arguments.get("code")
            problem = code_problem(kind, code)
            if problem:
                raise ToolFailure(f"the code is not shown: {problem}. Fix it and call show_code again")
        from ...adapters.public_api.processing_install import processing_available, target_path
        installable, why_not = kind != "pyqgis" and processing_available(), ""
        if installable:
            try:
                target_path(kind, name)  # a folder Processing reads can be written: else Install would only fail
            except (ValueError, ImportError) as exc:
                installable, why_not = False, str(exc)
        self._code_pending = {"kind": kind, "name": name, "summary": one_line(str(arguments.get("summary", "")), 200),
                              "code": code, "definition": definition, "installable": installable}
        answer = {"shown": True, "kind": kind, "name": name, "installable": installable,
                  "note": "The card shows it with Install / Save as / Copy: do not repeat the code in your answer."}
        if why_not:
            answer["not_installable"] = why_not
        return answer

    def _show_code_card(self, call: ToolCallPart, result: ToolResultPart) -> None:
        """What show_code checked, in a card of the thread; the transcript keeps a line of it.

        Install, Save as… and Copy find what they need in their closures, never in the state of the turn: the user may
        click long after it ended."""
        shown, self._code_pending = getattr(self, "_code_pending", None), None
        if call.name != SHOW_CODE or result.is_error or shown is None:
            return
        from ..widgets.agent_code import kind_words
        kind, name = shown["kind"], shown["name"]
        if kind == "model":
            definition = shown["definition"]

            def text_of() -> str:
                from ...adapters.public_api.processing_install import model_text
                return model_text(definition)
            outline, suffix = model_outline(definition), ".model3"
        else:
            def text_of() -> str:
                return shown["code"]
            outline, suffix = [], ".py"
        cards = []  # the card, once drawn: Install writes on it
        installing = []  # while an install of this card waits for a question, a second click does nothing

        def install() -> None:
            # A question asked during a turn is a card of the thread in an event loop: Install stays clickable.
            if installing:
                return
            installing.append(True)
            try:
                self._install_code(cards[0], shown)
            finally:
                installing.clear()
        on_install = install if shown["installable"] else None
        self._flush_answer()
        try:
            cards.append(self.panel.add_code(name, kind, shown["summary"], shown["code"], outline, on_install,
                                             lambda: self._save_code(name, suffix, text_of),
                                             lambda: self._copy_code(text_of)))
        except Exception:  # noqa: BLE001 - the model was told the code is shown: it is, as a block of the answer
            logger.exception("Agent: the code card of %s could not be drawn", name)
            self._show_code_as_text(shown)
            return
        self._record("note", _tr("Code: {} ({})").format(name, kind_words(kind)))

    def _show_code_as_text(self, shown: dict) -> None:
        """The code of a card that could not be drawn, as a code block of the answer: its Copy and Save as links stay,
        Install does not (that code is not checked again there)."""
        if shown["kind"] == "model":
            body, language = json.dumps(shown["definition"], ensure_ascii=False, indent=2, default=str), "json"
        else:
            body, language = shown["code"], "python"
        fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", body)), default=0))
        block = f"\n\n**{shown['name']}**\n\n{fence}{language}\n{body.rstrip()}\n{fence}\n"
        self.panel.end_answer()
        self.panel.add_text(block)
        self.panel.end_answer()
        self._record("text", block)

    def _install_code(self, card, shown: dict) -> None:
        """Install of a code card. A script is asked first (the agent wrote it, it runs with the user's rights), a file
        of that name is replaced only on Yes; the model is told on its next request what is in the toolbox now. A
        failure is said on the card, and the model is told nothing."""
        from ...adapters.public_api import processing_install as processing
        kind, name = shown["kind"], shown["name"]
        if kind == "processing_script" and not self._ask_code(
                _tr("Install a script written by the agent"),
                _tr("This Processing script was written by the agent. Once installed, it runs with your rights when "
                    "QGIS loads it and at each run; the agent asks you before each run of it.\n\nInstall it in the "
                    "Processing toolbox?"), shown["code"]):
            return

        def install(replace: bool):
            if kind == "model":
                return processing.install_model(shown["definition"], replace=replace)
            return processing.install_script(name, shown["code"], replace=replace)
        try:
            try:
                installed = install(False)
            except FileExistsError as exc:
                path = str(exc.args[0]) if exc.args else name
                if not self._ask_user(_tr("Install in the toolbox"), _tr("{} is already in {}. Replace it?").format(
                        os.path.basename(path), os.path.dirname(path))):
                    return
                installed = install(True)
        except (ValueError, OSError, ImportError) as exc:
            logger.info("Agent: %s %s not installed: %s", kind, name, exc)
            try:
                card.set_failed(_install_failure_words(exc))
            except RuntimeError:  # the card went with its conversation
                pass
            return
        ids = ", ".join(installed.algorithm_ids)
        try:
            card.set_installed(_tr("In the Processing toolbox: {}").format(", ".join(
                _toolbox_names(installed.algorithm_ids))))
        except RuntimeError:
            pass
        said = _tr("Installed: {}").format(installed.path)
        self.panel.add_note(said)
        self._record("note", said)
        told = f"{kind} {name} installed by the user as {ids}"
        if installed.runnable:
            told += f"; run_algorithm would refuse it: {installed.runnable}"
        self._settings_outcomes.append(told)
        self._save_transcript()

    def _save_code(self, stem: str, suffix: str, text_of) -> None:
        """Save as… of a code card or of a code block of an answer: a file where the user chooses (never inside a QGIS
        profile, nor where Processing would load it unasked), in the folder chosen last time."""
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        from qgis.core import QgsSettings
        settings = QgsSettings()
        folder = settings.value("FilterMate/agent/code_folder", str(_default_export_root()), type=str)
        names = {".py": _tr("Python script (*.py)"), ".model3": _tr("Processing model (*.model3)"),
                 ".txt": _tr("Text file (*.txt)")}
        path, _ = QFileDialog.getSaveFileName(self.panel, _tr("Save the code"), os.path.join(folder, stem + suffix),
                                              names.get(suffix, names[".txt"]))
        if not path:
            return
        completed = not os.path.splitext(path)[1]
        if completed:
            path += suffix
        if _read_by_processing(path):
            # Processing would load it at its next start, unasked: a script there would run with no question and no
            # record of the agent (the top-level code of a pyqgis card or of a code block of an answer as it loads).
            QMessageBox.warning(self.panel, _tr("Save the code"), _tr(
                "Processing reads this folder and would load the file without asking: choose another folder. To add a "
                "script to the toolbox, use Install, which asks first."))
            return
        # The dialog asked about the name without its suffix: a file of the full name is replaced only on Yes.
        if completed and os.path.exists(path) and not self._ask_user(_tr("Save the code"), _tr(
                "{} is already in {}. Replace it?").format(os.path.basename(path), os.path.dirname(path))):
            return
        try:
            from ...filtermate_api.export_root import assert_export_destination
            assert_export_destination(path)
            text = text_of()
            with open(path, "w", encoding="utf-8") as stream:
                stream.write(text)
        except (RuntimeError, ValueError, OSError, ImportError) as exc:  # a profile, a model refused, a disk
            logger.warning("Code not saved: %s", exc)
            QMessageBox.warning(self.panel, _tr("Save the code"), _tr("The code could not be saved: {}").format(exc))
            return
        settings.setValue("FilterMate/agent/code_folder", os.path.dirname(path))
        self.panel.add_note(_tr("Saved: {}").format(os.path.basename(path)))
        self._outputs.show(path)
        self._save_transcript()

    def _copy_code(self, text_of) -> None:
        """Copy of a code card (the code, or the .model3 of a model) or of a code block of an answer."""
        from qgis.PyQt.QtWidgets import QApplication, QMessageBox
        try:
            text = text_of()
        except (ValueError, OSError, ImportError) as exc:
            QMessageBox.warning(self.panel, _tr("Copy"), _tr("The code could not be copied: {}").format(exc))
            return
        QApplication.clipboard().setText(text)
        self.panel.set_status(_tr("Copied"))

    def _code_of_answer(self, action: str, language: str, code: str) -> None:
        """The Copy and Save as links of a code block of an answer (thread.on_code). Never Install: that code was not
        checked."""
        if action == "copy":
            self._copy_code(lambda: code)
        elif action == "save":
            from ..widgets.agent_markdown import code_suffix
            suffix = code_suffix(language, code)
            self._save_code({".py": "script", ".model3": "model"}.get(suffix, "code"), suffix, lambda: code)

    def _chart_layout_menu(self, chart_id: str, button) -> None:
        """The print layouts of the project, to put a chart in one."""
        from qgis.PyQt.QtWidgets import QMenu
        from ...adapters.public_api.layouts import layout_names
        menu = QMenu(self.panel)
        names = layout_names()
        if not names:
            action = menu.addAction(_tr("No print layout in the project: ask the agent for one"))
            action.setEnabled(False)
        for name in names:
            action = menu.addAction(name.replace("&", "&&"))  # shown as named, not as a shortcut
            action.triggered.connect(lambda _checked=False, name=name: self._chart_to_layout(chart_id, name))
        from ..widgets.bubble_menu import bubble
        bubble(menu, button, self.panel._tokens())  # the same bubble as the menus of the panel
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        menu.deleteLater()  # a child of the panel: else one more kept at each click

    def _chart_to_layout(self, chart_id: str, layout_name: str) -> None:
        from qgis.PyQt.QtWidgets import QMessageBox
        try:
            self._charts.put_in_layout(chart_id, layout_name)
        except ToolFailure as exc:
            QMessageBox.warning(self.panel, _tr("Chart"), str(exc))
            return
        self.panel.add_note(_tr("Chart put in the layout {}").format(layout_name))

    def _log_action(self, call: ToolCallPart, result: ToolResultPart, label: str, keep: bool = True,
                    strong: Optional[Tuple[str, ...]] = None) -> None:
        """What changes something, or leaves the machine, stays in the thread. ``strong``: the layers ``label`` names."""
        spec = self._tools.get(call.name)
        if call.name == UNDO_AGENT_STEP:  # not a change to undo again: a note says what came back
            if not result.is_error:
                try:
                    undone = json.loads(result.content).get("undone", "")
                except (ValueError, AttributeError):
                    undone = ""
                self._flush_answer()
                self.panel.add_note(_tr("Undone: {}").format(one_line(undone, 200)))
                if keep:
                    self._record("note", _tr("Undone: {}").format(one_line(undone, 200)))
            return
        gate = connector_gate(call)
        if gate is not None:
            # A connector loaded opens a way out of QGIS, and the user said yes to it: it stays in the thread, once
            # (loaded again, it answers at once and nothing new happened). One that did not load is said each time.
            if result.is_error or gate.name not in self._connectors_shown:
                source = self._connector_source(gate.name)
                detail = one_line(source.address if source is not None else "", MAX_DETAIL_CHARS)
                self._flush_answer()
                self.panel.add_action(label, not result.is_error, detail, "", ())
                if keep:
                    self._record("action", label, ok=not result.is_error, detail=detail, count="", strong=())
                if not result.is_error:
                    self._connectors_shown.add(gate.name)
            return
        if spec is not None and (not spec.read_only or spec.open_world):
            self._flush_answer()
            detail = one_line(self._run_detail(call) or call.arguments.get("expression") or "", MAX_DETAIL_CHARS)
            if call.name in self._connector_labels:
                detail = json.dumps(call.arguments, ensure_ascii=False, default=str)[:MAX_DETAIL_CHARS]
            if result.is_error:
                # Why it failed, as the model was told: the card used to show the expression alone, and the cause
                # was only in the log.
                detail = one_line(result.content, MAX_DETAIL_CHARS) or detail
            elif call.name in ("add_service_layer", OSM_TOOL, ELEVATION_TOOL, POPULATION_TOOL):
                detail = self._service_result_detail(result, raster=call.name in (ELEVATION_TOOL, POPULATION_TOOL)) or detail
            elif call.name in (OPEN_DATA_TOOL, CHECK_DATASET_FILE):
                detail = self._catalogue_check_detail(result) or detail
            elif call.name == SEARCH_DATASETS and call.arguments.get("fallback"):
                detail = self._catalogue_year_detail(result) or detail
            elif call.name == IMAGERY_TOOL:
                detail = self._imagery_search_detail(result) or detail
            if not result.is_error and call.name in ("add_layer", "add_service_layer") and call.arguments.get("fallback_from"):
                detail = self._replacement_result_detail(result, detail if call.name == "add_service_layer" else "") or detail
            count = self._kept_count(result)
            strong = self._layer_names(call) if strong is None else strong
            card = self.panel.add_action(label, not result.is_error, detail, count, strong)
            self._follow_card(card, call)
            if keep:
                item = self._record("action", label, ok=not result.is_error, detail=detail, count=count, strong=strong)
                self._action_cards.append((card, item))
            if call.name == "run_algorithm" and not result.is_error and '"trace_id"' in result.content:
                from .agent_processing import link_trace
                link_trace(self, result)
            qgis_plugins = (call.name == "search_processing_extensions" and call.arguments.get("source") == "qgis_plugins")
            if not result.is_error and (qgis_plugins or call.name == "search_geospatial_references"):
                from .agent_library import offer_search_references

                offer_search_references(self, result.content, qgis_plugins=qgis_plugins)
            self._outputs.from_result(call, result, record=keep)

    def history_changed(self) -> None:
        if not self.chat_busy():
            self._refresh_history()

    def _ask_yes_no(self, title: str, text: str, call=None) -> bool:
        answer = self._ask_in_thread(title, text, with_conversation=False, call=call)
        return ask_plain(self._parent_widget, title, text) if answer is None else answer == ANSWER_ONCE

    def _ask_three(self, title: str, text: str, call=None) -> str:
        answer = self._ask_in_thread(title, text, with_conversation=True, call=call)
        return ask_with_conversation(self._parent_widget, title, text, self._scope_line(call)) \
            if answer is None else answer

    def _scope_line(self, call) -> str:
        """What "Yes for this conversation" covers for ``call``, in a sentence; "" without a call."""
        if call is None:
            return ""
        return card_texts.scope_line(self._reach(grant_key(call.name, call.arguments), call))

    def _reach(self, key: str, call) -> str:
        """What a yes kept under ``key`` covers; the layer of ``delete_features@<layer>`` by its name."""
        tool, _, layer = key.partition("@")
        shown = f"{tool}@{layer_names.shown(layer)}" if tool == "delete_features" and layer else key
        return card_texts.scope_of(shown, call.name, self._connector_labels.get(call.name, ""))

    @contextmanager
    def _permission_wait(self, stop, dismiss=None):
        previous, self._dismiss_permission = self._dismiss_permission, dismiss or stop
        with owned_by(CHAT_WAITS):
            forget = on_abort(stop)
        try:
            with self._activity('confirming'):
                yield
        finally:
            self._dismiss_permission = previous
            forget()

    def _ask_in_thread(self, title: str, text: str, with_conversation: bool, call=None) -> Optional[str]:
        """A question of the permissions as a card of the thread, while the chat runs a request or a recipe: QGIS
        stays usable and the thread readable while it waits (a dialog of the system stopped both).

        Returns ANSWER_ONCE, ANSWER_CONVERSATION or ANSWER_NO; None when the card cannot be seen or does not belong
        in the thread (nothing runs, the panel is closed): the caller asks in a dialog.
        Stop, or the card taken away (a new conversation, another project), answers No.
        """
        if not self.chat_busy():
            return None
        try:
            self._show_agent()  # a question nobody sees would hold the turn until Stop
            if not (self.panel.isVisible() and self._agent_shown()):
                return None
            # The title of the question when it says more than the name of the agent (a recipe, a live recipe).
            heading = title if title and title != _tr("FilterMate agent") else _tr("The agent asks before it acts")
            reversibility = self._reversibility_text(call) if call is not None else ""
            options = self._card_options(call) if with_conversation else []
            # The card writes how reversible the call is on a line of its own: the question, written for a dialog
            # too, ends with the same words (2026-11-29: the card read them twice).
            shown = text[:-len(reversibility)].rstrip() if reversibility and text.endswith(reversibility) else text
            texts = {"chip": _tr("Permission"), "heading": heading,
                     "layers": self._confirm_layers(call) if call is not None else [],
                     "reversibility": reversibility,
                     "yes": _tr("Yes"), "no": _tr("No"),  # The words of the dialog it replaces, already translated.
                     "more": card_texts.more_label(), "options": options, "unanswered": _tr("No answer"),
                     **card_texts.result_words()}
            card = self.panel.add_confirm_card(texts, shown, bool(options))
        except RuntimeError:  # the panel is gone: the dialog asks
            return None
        loop = QEventLoop()
        outcome = {}

        def answered(answer: str) -> None:
            outcome.setdefault("answer", answer)
            loop.quit()

        def refused() -> None:
            outcome.setdefault("answer", ANSWER_NO)
            loop.quit()

        def stopped(answer: str = ANSWER_NO) -> None:
            try:
                card.finish(answer)
            except RuntimeError:  # the card went with the panel
                pass
            refused()

        card.answered.connect(answered)
        card.destroyed.connect(lambda *_args: refused())
        with self._permission_wait(stopped, lambda: stopped("unanswered")):
            if "answer" not in outcome and not card.done:
                loop.exec()
        return outcome.get("answer", ANSWER_NO)

    # The layers the title of a filter names (``_describe``), by tool: told there, so not again in the detail.
    _TITLE_LAYERS = {"cross_filter": ("source_layer", "target_layers"), "geometry_filter": ("target_layers",),
                     "apply_filter": ("layer_name",), "point_cloud_filter": ("layers",), "clear_filters": ("layers",)}
    # The arguments the title and the detail of a tool tell (``_describe``, ``_run_detail``), where the detail does not
    # tell them all: the question writes the others after it.
    _DETAIL_TELLS = {"set_layer_style": ("layer", "mode", "field", "ramp", "classes", "color", "blend", "opacity"),
                     "set_labels": ("layer", "field"), "create_layout": ("name", "title", "page", "orientation"),
                     "export_layout": ("name", "format", "dpi", "subfolder")}
    # The shortest cut of a title among the questions (confirm_many, confirm_each): a longer title loses its end.
    _TITLE_SHOWN = 160
    _OPERATORS = COMBINE_OPERATORS

    def _call_detail(self, call: ToolCallPart) -> str:
        """What a call does beyond its title, on one line, for the question that asks the user about it: what is
        written for its tool (``_run_detail``) then what that leaves out, else its arguments in words
        (``_call_words``). Never cut: the user approves what the question shows, and the end of an expression counts as
        much as its start."""
        detail = self._run_detail(call).strip()
        if not detail:
            detail = self._call_words(call)
        elif call.name in self._DETAIL_TELLS:
            detail = WORDS_SEPARATOR.join([detail, *named_arguments(
                layer_names.named(call.arguments, call.name), self._DETAIL_TELLS[call.name], _tr("Yes"), _tr("No"))])
        if call.name == "add_service_layer" and (preview := self._source_confirmation_text(call)):
            detail = f"{preview}{WORDS_SEPARATOR}{detail}"
        if call.name == "export_layers" and (replaced := self._replaced_words(call)):
            detail = f"{detail}{WORDS_SEPARATOR}{replaced}"
        return one_line(detail, len(detail))

    def _replaced_words(self, call: ToolCallPart) -> str:
        """The files an export of layers replaces, "" when it replaces none for sure (its own question says that)."""
        facts = card_facts.export_layers_facts(call.arguments, self._schema_of(call), self._export_root_now())
        if facts["zipped"] or (facts["predicted"] and not facts["existing"]):
            return ""
        return card_texts.replaced_words(facts["existing"], facts["predicted"], facts["zipped"])

    def _call_words(self, call: ToolCallPart) -> str:
        """The arguments of a call in words, never as JSON (2026-11-29: the card of a cross filter read
        ``{"source_layer": "Urumea", "target_layers": [...], "predicates": ["Intersect"], "buffer": 500}``).

        The user approves what the card shows: every argument the title does not say is written. A filter is told
        in the words of the panel (its predicates, Buffer, Combine with the existing filter, the selected features
        or the whole layer); anything else as its name and its value (``core/agent/call_words.py``). The layers of
        a filter are left to its title only when the title shows them whole: a title cut short (many targets) loses
        the source it ends with, and a title written from another argument does not name the layer filtered.
        """
        arguments = call.arguments if isinstance(call.arguments, dict) else {}
        filter_tool = call.name in self._TITLE_LAYERS
        told = set()
        if filter_tool and len(one_line(self._describe(call), 10 ** 6)) <= self._TITLE_SHOWN and not (
                call.name == "apply_filter" and arguments.get("layer")):  # its title reads "layer" before layer_name
            told.update(self._TITLE_LAYERS[call.name])
        if call.name == "apply_filter":
            told.add("source")  # a tag of the log the chat does not pass on: the filter is the same whatever it says
        parts: List[str] = []
        operator = arguments.get("operator")
        combined = ""
        if filter_tool and isinstance(operator, str) and operator.strip().upper() in self._OPERATORS:
            combined = "{} ({})".format(
                QCoreApplication.translate("FilterMateDockWidget", "Combine with the existing filter"),
                QCoreApplication.translate("FilterMateDockWidgetBase", operator.strip().upper()))
            told.add("operator")
        if call.name == "apply_filter" and isinstance(arguments.get("expression"), str):
            # The operator first: an expression can be long enough to push it past the end of the line.
            parts.extend(part for part in (combined, arguments["expression"].strip()) if part)
            combined = ""
            told.add("expression")
        if call.name in ("cross_filter", "geometry_filter"):
            predicates = arguments.get("predicates")
            if predicates is None or (isinstance(predicates, list) and all(isinstance(p, str) for p in predicates)):
                parts.append(", ".join(predicates) if predicates else "Intersect")  # the one the tool takes without any
                told.add("predicates")
            buffer = arguments.get("buffer")
            if isinstance(buffer, (int, float)) and not isinstance(buffer, bool):
                if buffer:
                    parts.append("{} {}".format(QCoreApplication.translate("FilterMateDockWidgetBase", "Buffer"),
                                                plain_number(buffer)))
                told.add("buffer")
            for name, nothing in (("coverage_min", 0), ("filter_source", False)):  # as the tool does without them
                if name in arguments and arguments[name] == nothing and type(arguments[name]) in (int, float, bool):
                    told.add(name)
        if call.name == "cross_filter" and isinstance(arguments.get("selected_only", True), bool):
            # What the tool reads of a vector source: its selected features (also without the argument), or all the
            # layer shows. A raster or a point cloud has no selection: the argument changes nothing there.
            if self._vector_source(arguments.get("source_layer")):
                parts.append(_tr("(selected features)").strip("()（）") if arguments.get("selected_only", True)
                             else QCoreApplication.translate("CoverageDockExtras", "whole layer"))
            told.add("selected_only")
        if call.name in ("cross_filter", "geometry_filter") and arguments.get("coverage_min") not in (None, "") \
                and "coverage_min" not in told:
            parts.append(card_texts.coverage_words(arguments["coverage_min"], _tr("Yes"), _tr("No")))
            told.add("coverage_min")
        if call.name in ("cross_filter", "point_cloud_filter"):
            # What a raster or a point cloud keeps, in words as the panel says it (never JSON).
            for key, words in (("raster_selection", card_texts.raster_selection_words),
                               ("point_cloud_criteria", card_texts.point_cloud_words),
                               ("criteria", card_texts.point_cloud_words)):
                if key in arguments:
                    if arguments[key] not in (None, "", {}, []):
                        parts.append(words(arguments[key], _tr("Yes"), _tr("No")))
                    told.add(key)
            if arguments.get("filter_source") is True:
                parts.append(card_texts.masked_source_words())
                told.add("filter_source")
        if combined:
            parts.append(combined)
        if call.name == "set_module":
            for key, words in (("dashboard", card_texts.dashboard_words), ("margin", card_texts.margin_words)):
                if isinstance(arguments.get(key), dict):  # an empty margin too: its choice is forgotten
                    parts.append(words(arguments[key], _tr("Yes"), _tr("No")))
                    told.add(key)
        rest = layer_names.named(arguments, call.name)
        if "source_layer" in rest:  # first of what is left: the area of the filter, never past the end of the line
            rest = {"source_layer": rest.pop("source_layer"), **rest}
        parts.extend(named_arguments(rest, told, _tr("Yes"), _tr("No")))
        return WORDS_SEPARATOR.join(part for part in parts if part)

    @staticmethod
    def _vector_source(reference) -> bool:
        """Whether the source of a cross filter is a vector layer (or cannot be told): its selection is what the
        tool reads then."""
        try:
            from qgis.core import QgsVectorLayer

            from ...adapters.public_api.operations import resolve_layer
            layer = resolve_layer(str(reference or ""))
            return layer is None or isinstance(layer, QgsVectorLayer)
        except Exception:  # the question is asked all the same
            return True

    @staticmethod
    def _run_detail(call: ToolCallPart) -> str:
        """The parameters of an algorithm, on one line, for its card."""
        if call.name == "update_features" and isinstance(call.arguments, dict):
            changes = dict(call.arguments.get("values") or {}, **(call.arguments.get("formulas") or {}))
            where = str(call.arguments.get("expression") or "")
            chosen = _tr("(selected features)") if call.arguments.get("selected_only") else ""
            return " · ".join(part for part in (", ".join(f"{name} = {value}" for name, value in changes.items()),
                                                where, chosen) if part)
        if call.name in ("delete_features",) and isinstance(call.arguments, dict):
            return _tr("selection") if call.arguments.get("selected_only") and not call.arguments.get("expression") \
                else ""
        if call.name in ("create_layout", "export_layout") and isinstance(call.arguments, dict):
            keys = ("title", "page", "orientation") if call.name == "create_layout" else ("format", "dpi", "subfolder")
            return " · ".join(str(call.arguments[key]) for key in keys if call.arguments.get(key) not in (None, ""))
        if call.name in (RUN_PYTHON, RUN_CHART_CODE) and isinstance(call.arguments, dict):
            return str(call.arguments.get("purpose", ""))
        if call.name == ADD_NOTE and isinstance(call.arguments, dict):
            return str(call.arguments.get("text", ""))
        if call.name in ("set_layer_style", "set_labels") and isinstance(call.arguments, dict):
            keys = (("mode", "field", "ramp", "classes", "color", "blend", "opacity") if call.name == "set_layer_style"
                    else ("field",))
            return " · ".join(str(call.arguments[key]) for key in keys if call.arguments.get(key) not in (None, ""))
        if call.name != "run_algorithm":
            return ""
        values = layer_names.named(call.arguments, call.name).get("parameters")
        if not isinstance(values, dict):
            return ""
        return ", ".join(f"{name}={json.dumps(value, ensure_ascii=False, default=str)}" for name, value in values.items())

    @staticmethod
    def _kept_count(result: ToolResultPart) -> str:
        """``kept / total`` when the tool said how many features it kept."""
        if result.is_error:
            return ""
        try:
            data = json.loads(result.content)
        except ValueError:
            return ""
        if not isinstance(data, dict):
            return ""
        kept = data.get("kept")
        if isinstance(kept, dict) and kept and all(isinstance(count, int) for count in kept.values()):
            # A cross filter: what each target keeps, summed when there are several.
            return f"{sum(kept.values()):,}"
        if not isinstance(data.get("feature_count"), int) or data["feature_count"] < 0:
            return ""
        total = data.get("total_count")

        def said(key: str) -> str:  # « ≈ » before what PostgreSQL only estimates (tool_executor._estimates_said)
            return f"{'≈ ' if data.get(key + '_estimated') is True else ''}{data[key]:,}"
        return f"{said('feature_count')} / {said('total_count')}" if isinstance(total, int) and total >= 0 \
            else said("feature_count")

    def confirm_many(self, calls, title: str = "") -> bool:
        """One question for several actions of a turn (or of a recipe): all of them, or none."""
        if len(calls) > MAX_ASKED_TOGETHER:  # a yes is for what the question shows, and it lists no more
            logger.error("Agent confirmation: %d actions in one question, %d at most", len(calls), MAX_ASKED_TOGETHER)
            return False
        lines = []
        for number, call in enumerate(calls, 1):
            # As the single question: what is written for the tool, else its arguments in words.
            detail = self._call_detail(call)
            lines.append(f"{number}. {one_line(self._describe(call), 160)}" + (f" — {detail}" if detail else ""))
            if call.name in ("change_settings", "apply_settings_profile"):  # each setting before and after
                lines.extend(f"    {line}" for line in self._settings_lines(call)[0])
        text = _tr("The agent wants to do these {} actions:\n{}\n\nDo you agree to all of them? No runs none of "
                   "them.").format(len(calls), "\n".join(lines))
        with self._activity('confirming'):
            return bool(self._ask_user(title or _tr("FilterMate agent"), text))

    def confirm_each(self, calls) -> Optional[Dict[int, bool]]:
        """One tick per action of a turn, in the thread (S3): Allow or Refuse each, then Answer.

        Returns ``{position in calls: yes}``; None when no card can ask (nothing runs, the panel
        is closed): the engine falls back to ``confirm_many``. ✕ or Stop
        refuses everything.
        """
        if not self.chat_busy() or not self._card_questions:
            return None
        allow = _tr("Yes")  # one vocabulary for the questions of the permissions: Yes and No
        questions = []
        for number, call in enumerate(calls, 1):
            detail = self._call_detail(call)
            reversible = self._reversibility_text(call)
            description = " · ".join(part for part in (detail, reversible) if part)
            questions.append(Question(header=f"{number}/{len(calls)}",
                                      question=one_line(self._describe(call), 160),
                                      options=(Option(allow, description), Option(_tr("No"), ""))))
        texts = {"other": _tr("Other"), "answer": _tr("Answer"), "no_answer": _tr("No answer"),
                 "close": _tr("Close without answering")}
        try:
            self._show_agent()  # a question nobody sees would hold the turn until Stop
            if not (self.panel.isVisible() and self._agent_shown()):
                return None
            card = self.panel.add_question_card(texts, questions, free_other=False)
        except RuntimeError:  # the panel is gone: the grouped question asks
            return None
        loop = QEventLoop()
        outcome = {}

        def answered(chosen) -> None:
            outcome["each"] = {position: allow in selected
                               for position, (selected, _other) in enumerate(chosen)}
            loop.quit()

        def declined() -> None:
            outcome.setdefault("each", {})
            loop.quit()

        def stopped() -> None:
            try:
                card.finish(False)
            except RuntimeError:  # the card went with the panel
                pass
            declined()

        card.answered.connect(answered)
        card.declined.connect(declined)
        card.destroyed.connect(lambda *_args: declined())
        with self._permission_wait(stopped):
            if "each" not in outcome and not card.done:
                loop.exec()
        return outcome.get("each")

    def confirm(self, call: ToolCallPart) -> bool:
        """A call of the chat the level of autonomy does not let run alone; the user may allow the tool for the
        rest of the conversation."""
        with self._activity('confirming'):
            return self._confirm_action(call)

    def _confirm_action(self, call: ToolCallPart) -> bool:
        title = _tr("FilterMate agent")
        if call.name in (TURN_ON_OPTIONS, TURN_OFF_OPTIONS):
            # Nothing already on, or already off, is asked; a call the tool refuses runs to say why.
            from ...core.agent.agent_options import plan_off, plan_on
            values = load_settings()
            try:
                change, _answer = (plan_on if call.name == TURN_ON_OPTIONS else plan_off)(
                    self._options_sources(values), values.enabled_sources, call.arguments.get("sources") or [])
            except ValueError:
                return True
            if not (change.sources_on or change.sources_off):
                return True
            if change.sources_on:
                return bool(self._ask_user(title, self._turn_on_question(change)))
        gate = connector_gate(call)
        if gate is not None:
            loader = self._connectors
            if loader is not None and (loader.loaded(gate.name) or loader.full):
                # Nothing to decide: loaded already (its tools stay, whatever is answered now), or no room left
                # (the loading says so without connecting).
                return True
            # Yes or no, for this connector and this conversation: the engine keeps the yes once the connector is
            # loaded (a failed loading keeps nothing), and "once" would contradict "loaded, not asked again".
            return bool(self._ask_user(title, self._connector_question(gate.name)))
        if call.name in ("change_settings", "apply_settings_profile") and self._card_questions:
            rows, left_out, problem = self._settings_plan(call)
            plugin_settings.freeze(call.name, call.arguments, rows)
            if not problem and any(row["before"] != row["after"] for row in rows):
                self._propose_settings(call, rows, left_out)
                plugin_settings.defer(call.name, call.arguments)  # the tool then says it is proposed
            return True  # nothing changes now: the card applies, or nothing to show (already set, or refused)
        spec = self._tools.get(call.name)
        if spec is None or not self._policy.grantable(spec, call.arguments):  # code, a script: asked at every run
            return bool(self._confirm(call, title))
        if self._policy.unknown_site(call.name, call.arguments):  # a new site of Auto: Yes or No
            return bool(self._confirm(call, title))
        text = self._confirm_text(call)
        if self._card_questions:  # the card shows the layers and how reversible the call is
            answer = self._ask_three(title, text, call)
        else:
            answer = self._ask_choice(title, text)
        if answer == ANSWER_CONVERSATION:
            self._policy.grant(call.name, call.arguments)  # add_layer: for that host; delete_features: that layer
        elif answer == ANSWER_REST:
            self._policy.allow_rest(call.name, call.arguments)  # until the next request
        elif answer == ANSWER_ALWAYS:
            self._allow_for_good(call)
        return answer in (ANSWER_ONCE, ANSWER_CONVERSATION, ANSWER_REST, ANSWER_ALWAYS)

    def _confirm_as_it_runs(self, call: ToolCallPart, title: str, policy) -> bool:
        """``_confirm`` of a step of a recipe, asked again with its warning when Install of the script it runs was
        clicked while its question waited: that yes did not know it runs a script the agent wrote. ``policy``: the one
        the recipe judges its steps with."""
        before = policy.runs_agent_script(call.name, call.arguments)
        yes = self._confirm(call, title)
        if yes and not before and policy.runs_agent_script(call.name, call.arguments):
            yes = self._confirm(call, title)
        return yes

    def _confirm(self, call: ToolCallPart, title: str) -> bool:
        if call.name in ("change_settings", "apply_settings_profile"):
            rows, _left_out, problem = self._settings_plan(call)
            plugin_settings.freeze(call.name, call.arguments, rows)
            if problem or not any(row["before"] != row["after"] for row in rows):
                return True  # nothing to show: every value is already set, or the tool refuses the call and says why
        if call.name == RUN_CHART_CODE:
            text = _tr("The agent wants to draw a chart with this d3 code, over the data of the chart {}. It runs in a "
                       "hidden web page of QGIS that reads no file of yours; a web page can still reach the network."
                       "\n\nWhat for: {}\n\nRun it?").format(str(call.arguments.get("chart_id", "")),
                                                              one_line(str(call.arguments.get("purpose", "")), 300))
            return bool(self._ask_code(title, text, str(call.arguments.get("code", ""))))
        if call.name == RUN_PYTHON:
            text = _tr("The agent wants to run this Python code in QGIS, with your rights: it can read and change "
                       "anything QGIS and your account can, and undoing the turn does not take it back.\n\nWhat for: "
                       "{}\n\nRun it?").format(one_line(str(call.arguments.get("purpose", "")), 300))
            return bool(self._ask_code(title, text, str(call.arguments.get("code", ""))))
        if self._card_questions:  # the card shows the layers and how reversible the call is
            return self._ask_yes_no(title, self._confirm_text(call), call)
        return self._ask_user(title, self._confirm_text(call))

    def _database_title(self, identifier) -> str:
        """The name of a database connection a model named by its id, as the user knows it."""
        identifier = str(identifier).strip().lower()
        return one_line(next((source.title for source in qgis_databases() if source.id == identifier), identifier), 100)

    def _panel_title(self, module_id) -> str:
        """The title of a custom panel a model named by its id, as the user knows it; what the model gave when no
        panel bears it."""
        given = str(module_id).strip()
        try:
            from ...adapters.modules.store import read_modules
            return one_line(next((tab["title"] for tab in read_modules() if tab["id"] == given and tab["title"]),
                                 given), 60)
        except Exception:  # noqa: BLE001 - a label of the thread is never worth a failure
            return one_line(given, 60)

    def _basemap_label(self, platform: str, short: bool = False) -> str:
        """What the user reads of the basemap a model named: one of their own by its title and its server."""
        for source in custom_from_json(load_settings().custom_sources):
            if source.id == platform.strip().lower():
                return one_line(source.title if short else f"{source.title} · {display_source(source.address)}", 300)
        return one_line(basemap_shown(platform, short), 300)

    @staticmethod
    def _elevation_label(platform: str, short: bool = False) -> str:
        """What the user reads of the elevation source a model named: its title, and the server it is read from."""
        source = elevation_known(platform)
        if source is None:
            return one_line(platform, 100)
        return one_line(source.title if short else f"{source.title} · {display_source(source.base)}", 300)

    @staticmethod
    def _population_label(platform: str, short: bool = False) -> str:
        """What the user reads of the population source a model named: its title, and the server it is read from."""
        source = population_known(platform or "meta_population")
        if source is None:
            return one_line(platform, 100)
        return one_line(source.title if short else f"{source.title} · {display_source(source.base)}", 300)

    @staticmethod
    def _osm_tags(arguments) -> str:
        """The tags a call asks OpenStreetMap for, as the user reads them: amenity=hospital, building."""
        tags = arguments.get("tags") if isinstance(arguments, dict) else None
        shown = [f"{tag.get('key', '')}={tag['value']}" if tag.get("value") else str(tag.get("key", ""))
                 for tag in (tags if isinstance(tags, list) else []) if isinstance(tag, dict)]
        # Ten tags at most, a key of 60 characters and a value of 80: all of them are shown, whatever they are.
        return one_line("OpenStreetMap: " + ", ".join(shown), 1500)

    def _osm_label(self, platform: str) -> str:
        """What the user reads of the OpenStreetMap server a model named: its title, and where it is."""
        wanted = platform.strip().lower()
        for server in OVERPASS_SERVERS:
            if server.id == wanted:
                return one_line(f"{server.title} · {display_source(server.url)}", 300)
        for source in custom_from_json(load_settings().custom_sources):
            if source.id == wanted:
                return one_line(f"{source.title} · {display_source(source.address)}", 300)
        return one_line(platform, 100)

    def _osm_other_labels(self, named: str) -> List[str]:
        """The other OpenStreetMap servers a request for ``named`` may be sent to when it cannot answer: those of
        the sources ticked, in the order the tool asks them (``filtermate_api/agent_tools._other_osm_servers``), two
        at most (``osm_features.MAX_FALLBACKS``)."""
        named = named.strip().lower()
        values = load_settings()
        ticked = enabled(all_sources(custom_from_json(values.custom_sources)), values.enabled_sources)
        names = {model_name(source).lower(): source.address for source in ticked if source.kind == KIND_OVERPASS}
        try:  # a server allowed by the configuration file counts as ticked
            for name, (kind, address) in parse_extra_domains(self._accessor().configured_domains()).items():
                if kind == KIND_OVERPASS:
                    names.setdefault(name.lower(), address)
        except Exception:  # the question is asked all the same
            logger.debug("Agent: configured OpenStreetMap servers not read", exc_info=True)
        asked = {names[named]} if named in names else set()
        others = []
        for name in sorted(names):
            if name != named and names[name] not in asked:
                asked.add(names[name])
                others.append(self._osm_label(name))
        return others[:2]

    @staticmethod
    def _previous_copy_line(layer) -> str:
        """What the copy to replace was (its date, features or image, its size on disk): the cost of the new one."""
        if layer is None:
            return ""
        try:
            from ...adapters.qgis.stream_copy import copy_text, record_of
            from ...core.agent.open_data import megabytes
            record = record_of(layer)
            if record is None:
                return ""
            from ...adapters.agent import data_store
            size = data_store.size(record.path) if data_store.exists(record.path) else -1
            return "\n\n" + copy_text(record) + (f" · {megabytes(size)}" if size >= 0 else "")
        except Exception:  # the question is asked all the same
            return ""

    @staticmethod
    def _local_copy_question(arguments) -> str:
        """What a local copy will read and write (its plan, nothing read yet), or the way back to the service."""
        from ...adapters.public_api.operations import resolve_layer
        name = str(arguments.get("layer", ""))
        found = resolve_layer(name)
        shown = one_line(layer_names.told_apart(found) if found is not None else name, 100)
        if arguments.get("action") == "back":
            return _tr("The agent wants the layer {} to read its web service again (its local copy stays on disk). "
                       "Do you agree?").format(shown)
        if arguments.get("action") == "again":
            question = _tr("The agent wants to copy the layer {} again: the same area at the same detail, read anew "
                           "from its web service; the new copy replaces the previous one. Do you agree?").format(shown)
            return question + AgentChatController._previous_copy_line(found)
        detail = ""
        if found is not None:
            try:
                from ...adapters.public_api.stream_copy import plan_for
                plan = plan_for(found, str(arguments.get("extent_wkt") or ""), str(arguments.get("crs") or ""),
                                arguments.get("area"))
                detail = plan.refusal or plan.summary()
                if not plan.refusal and plan.area_words:
                    detail += "\n" + _tr("Area: {}.").format(plan.area_words)
            except (ValueError, RuntimeError) as exc:
                detail = str(exc)
        return _tr("The agent wants to copy the layer {} locally, and the layer then reads the copy:\n{}\n\nThe "
                   "service is read in the background: the copy can be cancelled. Do you agree?").format(
            shown, one_line(detail, 600))

    @staticmethod
    def _confirm_layers(call: ToolCallPart) -> List[str]:
        """The layers a call would change, as the user knows them (at most a few, for the chips of its card)."""
        arguments = layer_names.named(call.arguments, call.name)
        names: List[str] = []
        for key in ("layer", "layer_name", "layers", "target_layers", "parent_layer", "child_layer"):
            value = arguments.get(key)
            if isinstance(value, str) and value.strip():
                names.append(value.strip())
            elif isinstance(value, (list, tuple)):  # set_layer_options: objects that name their layer
                items = [item.get("layer") if isinstance(item, dict) else item for item in value]
                names.extend(str(item).strip() for item in items if str(item or "").strip())
        seen = list(dict.fromkeys(names))
        return seen[:5] + ([f"+{len(seen) - 5}"] if len(seen) > 5 else [])

    def _schema_of(self, call: ToolCallPart):
        """The input schema of the tool of ``call``: its defaults are what the call runs with."""
        spec = self._tools.get(call.name) if getattr(self, "_tools", None) else None
        return getattr(spec, "input_schema", None)

    @staticmethod
    def _export_root_now():
        """The export folder the user chose, None when none is chosen yet (nothing is asked here)."""
        from ...filtermate_api.config import configured_export_root
        return configured_export_root()

    def _replaces_file(self, arguments) -> bool:
        """Whether an export of layers would write over a file the agent did not write in this conversation. True too
        when no export folder is chosen yet: what the folder holds is not known."""
        spec = (getattr(self, "_tools", None) or {}).get("export_layers")
        files = card_facts.replaced_files(arguments, getattr(spec, "input_schema", None), self._export_root_now())
        return files is None or not all(self._outputs.wrote(path) for path in files)

    def _add_layer_kind(self, call: ToolCallPart) -> str:
        """Where an ``add_layer`` leads: a file of this computer, an address on the host of a source ticked, or any
        other address."""
        source = str(call.arguments.get("source") or "").strip() if isinstance(call.arguments, dict) else ""
        if not source.lower().startswith("https://"):
            return card_texts.LOCAL_FILE
        spec = self._tools.get("add_layer") if getattr(self, "_tools", None) else None
        policy = getattr(self, "_policy", None)
        if spec is not None and policy is not None and policy.from_enabled_source(spec, call.arguments):
            return card_texts.ENABLED_SOURCE
        return card_texts.OTHER_ADDRESS

    def _card_options(self, call) -> List[dict]:
        """The answers a card offers beyond Yes and No, each with what it covers written under it: the rest of this
        request, this conversation, never ask again. None for code, the settings of FilterMate, Propose, a tool turned
        to "Always ask" (``PermissionPolicy.answers_offered``)."""
        spec = self._tools.get(call.name) if call is not None and getattr(self, "_tools", None) else None
        if spec is None:
            return []
        options = []
        for key in self._policy.answers_offered(spec, call.arguments):
            kept = standing_key if key == ANSWER_ALWAYS else grant_key
            reach = self._reach(kept(call.name, call.arguments), call)
            options.append({"key": key, "title": card_texts.option_title(key),
                            "note": card_texts.option_note(key, reach, call.name in KEY_BOUND_TOOLS)})
        return options

    @staticmethod
    def _standing_of(values) -> frozenset:
        """What the user allowed for good, from the settings: the keys, none when they cannot be read."""
        return frozenset(getattr(values, "standing_keys", ()) or ())

    def _allow_for_good(self, call: ToolCallPart) -> None:
        """Never ask again: written in the settings (``standing``), seen and removed in the Permissions tab. What could
        not be written is not allowed: the yes is for this call only."""
        key = standing_key(call.name, call.arguments)
        if not key:
            return
        try:
            values = load_settings()
            keys = list(values.standing_keys)
            if key not in keys:
                keys.append(key)
                save_settings(replace(values, standing=json.dumps(keys)))
            self._policy.standing = frozenset(keys)
        except Exception:  # the settings could not be read or written: the call goes on, asked again next time
            logger.exception("Agent: 'never ask again' could not be written")

    def _reversibility_text(self, call: ToolCallPart) -> str:
        """How reversible a call is, in one line for its card (S3): from its risk class, not its wording."""
        spec = self._tools.get(call.name) if getattr(self, "_tools", None) else None
        if call.name == "delete_features":
            return _tr("↩ Undoable until the layer edits are saved.")  # staged in the edit buffer, as its text says
        # What is true of this call, not of its class of risk (2026-11-29): a file of this computer is not "outside
        # QGIS", a layer removed comes back with Undo, a file written does not go away with it.
        if call.name in self._connector_labels:
            return card_texts.connector_undo()
        if call.name == "add_layer":
            return card_texts.add_layer_undo(self._add_layer_kind(call))
        if call.name in (ELEVATION_TOOL, OSM_TOOL, POPULATION_TOOL, "add_basemap", "add_service_layer"):
            return card_texts.network_undo()
        if call.name == "remove_layers":
            memory, _unsaved, found = card_facts.removal_facts(call.arguments.get("layers") or [])
            return card_texts.remove_layers_undo(memory, found)
        if call.name == "export_layers":
            return card_texts.export_undo()
        if call.name == "export_layout":
            return card_texts.export_layout_undo()
        if call.name == TURN_OFF_OPTIONS:  # a setting of the agent, kept beyond the project
            return _tr("⚠ Undo does not take it back. Tick the sources again in the agent settings (Sources tab).")
        policy = getattr(self, "_policy", None)
        if policy is not None and policy.runs_agent_script(call.name, call.arguments):
            return _tr("⚠ Undo removes the layers it made, not what the code of the script did.")
        risk = risk_of(spec) if spec is not None else OUTSIDE
        if risk == PROJECT:
            return _tr("↩ Undoable: Undo this turn takes it back.")
        if risk == BUFFER:
            return _tr("↩ Undoable until the layer edits are saved.")
        if risk == LOCAL:
            return _tr("⚠ Final: cannot be undone here.")
        if risk >= OUTSIDE:
            return _tr("⚠ Reaches outside QGIS (network, file or code).")
        return ""

    def _confirm_text(self, call: ToolCallPart) -> str:
        """The question of a call. Never raises: a card that could not be worded would turn into a silent refusal (the
        engine counts a failed question as No), so it falls back to the generic wording of a tool without text."""
        try:
            return self._confirm_text_of(call)
        except Exception:
            logger.exception("Agent: the question of %s could not be worded", getattr(call, "name", "?"))
            text = _tr("The agent wants to do this:\n{}\n{}\n\nDo you agree?").format(
                one_line(self._describe(call), 200), "")
            return text.replace("\n\n\n", "\n\n")

    @staticmethod
    def _service_result_detail(result, *, raster=False):
        try:
            data = json.loads(result.content)
        except ValueError:
            return ""
        if isinstance(data, dict) and not data.get("existing") and (bbox := geographic_bounds(data.get("requested_bbox"))):
            return _service_request_area_text(bbox, raster=raster)
        return ""

    @staticmethod
    def _catalogue_check_detail(result):
        try:
            data = json.loads(result.content)
        except ValueError:
            return ""
        datasets = data.get("datasets") if isinstance(data, dict) else None
        if not isinstance(datasets, list) or len(datasets) != 1 or not isinstance(datasets[0], dict):
            return ""
        evidence = datasets[0].get("availability")
        metadata = datasets[0].get("metadata")
        if not isinstance(evidence, dict) or evidence.get("status") == "not_checked" or not isinstance(metadata, dict):
            return ""
        bbox = geographic_bounds(metadata.get("requested_bbox"))
        if not bbox:
            return ""

        details = [one_line(datasets[0].get("id", ""), 120)] if data.get("query_corrected_from") else []
        rendered_map = evidence.get("kind") == "rendered_map"
        if rendered_map:
            sample_crs = one_line(evidence.get("sample_crs") or "", 60)
            kind, sample_bounds = parse_area(evidence.get("sample_bounds"))
            if sample_crs and kind == "box":
                details.append(_tr("Map preview area ({}) · {}").format(sample_crs, ", ".join(map(str, sample_bounds))))
            if metadata.get("extent_relation") == "partial":
                details.append(_tr("Map bounds cover part of the requested area"))
        for key, label in (
            ("server_count", _tr("Features reported by the service ({})")),
            ("features_read", _tr("Sampled features ({})") if evidence.get("status") == "sample_readable"
             else _tr("Features read by QGIS ({})")),
            ("pixels_read", _tr("Sampled pixels ({})")),
        ):
            value = evidence.get(key)
            if type(value) is int and value >= 0:
                details.append(label.format(value))
        if evidence.get("bounds_relation") == "partial":
            details.append(_tr("File bounds cover part of the area"))
        elif evidence.get("status") == "sample_readable":
            details.append(_tr("Full coverage unverified"))
        details.append(_tr("Requested area (EPSG:4326) · {}").format(", ".join(map(str, bbox))))
        if evidence.get("status") not in ("sample_readable", "response_verified") and (note := evidence.get("note")):
            details.append(str(note))
        return one_line(" · ".join(details), 2 * MAX_DETAIL_CHARS if rendered_map else MAX_DETAIL_CHARS)

    @staticmethod
    def _catalogue_year_detail(result):
        try:
            data = json.loads(result.content)
        except ValueError:
            return ""
        if not isinstance(data, dict) or not isinstance(data.get("fallback"), dict):
            return ""
        labels = {
            "declared_year": _tr("Declared dates in {}"),
            "year_unverified": _tr("Year {} unverified from catalogue metadata"),
            "no_match_in_results": _tr("Year {} absent from the returned results"),
            "unavailable": _tr("Catalogue unavailable, year {} unverified"),
        }
        year = data.get("requested_year", "")
        main = {"platform": data.get("platform", ""), **data.get("primary", {})}
        details = []
        periods = []
        for catalogue in (main, data["fallback"]):
            if label := labels.get(catalogue.get("status")):
                details.append(f'{catalogue["platform"]} · {label.format(year)}')
            dates = catalogue.get("returned_periods") or []
            if dates and not (catalogue.get("status") == "declared_year" and dates == [str(year)]):
                declared = _tr("Declared dates in {}").format(", ".join(dates))
                periods.append(f'{catalogue["platform"]} · {declared}')
        return one_line(" · ".join(details + periods), MAX_DETAIL_CHARS)

    @staticmethod
    def _imagery_search_detail(result):
        try:
            data = json.loads(result.content)
        except ValueError:
            return ""
        if not isinstance(data, dict) or not (bbox := geographic_bounds(data.get("requested_bbox"))):
            return ""
        detail = _service_request_area_text(bbox)
        if isinstance(fallback := data.get("fallback"), dict) and (name := fallback.get("platform")):
            label = (_tr("Fallback catalogue {} unavailable") if fallback.get("status") == "unavailable"
                     else _tr("Same area sent to fallback catalogue {}"))
            detail = f"{detail} · {label.format(name)}"
        return one_line(detail, MAX_DETAIL_CHARS)

    def _source_confirmation_text(self, call: ToolCallPart) -> str:
        arguments = call.arguments
        reference = arguments.get("fallback_from")
        service = call.name == "add_service_layer"
        aliases, domains = getattr(self, "_catalogue_sources", ({}, ""))
        bbox, comparison = None, []
        if isinstance(reference, dict):
            from .agent_processing import _catalogue_fallback_details

            try:
                source = card_facts.catalogue_replacement_facts(call.name, arguments, aliases, domains)
            except (ValueError, KeyError, TypeError, AttributeError, RuntimeError):
                identifier = one_line(str(reference.get("id", "")), 200)
                comparison = [_tr("Catalogue comparison unavailable for reference {}.").format(identifier)]
            else:
                bbox = source["metadata"].get("requested_bbox") if service else None
                area = source["catalogue_fallback"].get("bbox")
                comparison = [one_line(line, 450) for line in _catalogue_fallback_details(
                    source, show_area=not bbox or (area is not None and area != bbox), before_acquisition=True)]
        elif service:
            try:
                bbox = card_facts.service_request_bounds(arguments, aliases, domains)
            except (ValueError, KeyError, TypeError, AttributeError, RuntimeError):
                pass  # The handler gives the diagnostic for an unreadable scope or service.

        lines = []
        if bbox:
            lines.append(_service_request_area_text(bbox))
        if service and arguments.get("filter"):
            said = str(arguments["filter"])
            lines.append(_tr("Service filter · {}").format(one_line(said, len(said))))
        return "\n".join(lines + comparison)

    @staticmethod
    def _replacement_result_detail(result, request_scope=""):
        from .agent_processing import _catalogue_fallback_details

        try:
            data = json.loads(result.content)
        except ValueError:
            return ""
        source = data.get("replacement_source") if isinstance(data, dict) else None
        if not isinstance(source, dict):
            return ""
        compared = (source.get("catalogue_fallback") or {}).get("bbox")
        requested = (source.get("metadata") or {}).get("requested_bbox")
        lines = _catalogue_fallback_details(source, show_area=not request_scope or compared != requested)
        return one_line(" · ".join(part for part in (request_scope, *lines) if part), 5 * MAX_DETAIL_CHARS)

    def _confirm_text_of(self, call: ToolCallPart) -> str:
        said = layer_names.named(call.arguments, call.name)
        names = [one_line(layer, 100) for layer in (said.get("layers") or [])]
        layers = "\n".join(names[:MAX_LISTED]) + (f"\n(+{len(names) - MAX_LISTED})" if len(names) > MAX_LISTED else "")
        if call.name in self._connector_labels:
            text = _tr("The agent wants to run this action on an external connector:\n{}\n{}\n\nDo you agree?").format(
                self._connector_labels[call.name],
                card_texts.connector_arguments(call.arguments, _tr("Yes"), _tr("No")))
        elif call.name == "local_copy":
            text = self._local_copy_question(call.arguments)
        elif call.name == "add_service_layer":
            shown = one_line(call.arguments.get("typename", ""), 200)
            if comparison := self._source_confirmation_text(call):
                shown = f"{shown}\n{comparison}"
            text = _tr("The agent wants to add this layer of a web service to the project:\n{} · {}\n\nOver the work "
                       "area: the layer is copied to the temporary files when the server holds few features there, "
                       "else it stays on the service, cut to the area. Do you agree?").format(
                one_line(call.arguments.get("platform", ""), 100), shown)
        elif call.name == ADD_TABLE:
            text = _tr("The agent wants to add this table of your database {} to the project:\n{}\n\nIts rows are then "
                       "read by the tools of the agent as those of any layer, and can be sent to FilterMate Cloud. Do "
                       "you agree?").format(
                self._database_title(call.arguments.get("connection", "")),
                one_line("{}.{}".format(call.arguments.get("schema", ""), call.arguments.get("table", "")), 200))
        elif call.name == "add_basemap":
            text = _tr("The agent wants to add this web basemap under the layers of the project:\n{}\n\nIts server "
                       "draws the map as you move it: it sees which areas you look at, and nothing of your layers. "
                       "Do you agree?").format(self._basemap_label(str(call.arguments.get("platform", ""))))
        elif call.name == "add_layer":
            kind = self._add_layer_kind(call)
            source = str(call.arguments.get("source", "")).strip()
            try:
                shown = card_texts.shorten(source, 600) if kind == card_texts.LOCAL_FILE else display_source(source)
            except ValueError:  # an address Python cannot read: the tool refuses it, the card shows it as it is
                shown = card_texts.shorten(source, 600)
            policy = getattr(self, "_policy", None)
            site = policy.unknown_site(call.name, call.arguments) if policy is not None else ""
            if site:  # Auto: the address whole, it is what leaves
                shown = card_texts.shorten(source, MAX_SOURCE)
            if comparison := self._source_confirmation_text(call):
                shown = f"{shown}\n{comparison}"
            text = (card_texts.unknown_site_body if site == site_of(source) else card_texts.redirected_site_body)(site, shown) if site else card_texts.add_layer_body(kind, shown)
        elif call.name in (ELEVATION_TOOL, OSM_TOOL, POPULATION_TOOL):
            # The elevation of an area and the features of OpenStreetMap are layers read from a server too: the same
            # words, already in every language.
            if call.name == ELEVATION_TOOL:
                shown = self._elevation_label(str(call.arguments.get("platform", "")))
            elif call.name == POPULATION_TOOL:
                shown = self._population_label(str(call.arguments.get("platform", "")))
            else:
                shown = "{}\n{}".format(self._osm_tags(call.arguments),
                                        self._osm_label(str(call.arguments.get("platform", OVERPASS_SERVERS[0].id))))
                if others := self._osm_other_labels(str(call.arguments.get("platform", OVERPASS_SERVERS[0].id))):
                    shown = "{}\n{}".format(shown, _tr("If it cannot answer, the same request goes to: {}").format(
                        "; ".join(others)))
            if bbox := card_facts.work_area_bounds(call.arguments):
                shown = f"{shown}\n{_service_request_area_text(bbox, raster=call.name != OSM_TOOL)}"
            text = _tr("The agent wants to add this layer to the project:\n{}\n\nA remote source is read from its "
                       "server by QGIS, and what the layer holds can be sent to FilterMate Cloud. "
                       "Do you agree?").format(shown)
        elif call.name == "export_layout":
            facts = card_facts.export_layout_facts(call.arguments, self._schema_of(call), self._export_root_now())
            text = card_texts.export_layout_body(
                str(call.arguments.get("name", "")), facts["format"],
                card_texts.export_folder_text(facts["folder"], facts["subfolder"]), facts["atlas"])
        elif call.name == "delete_features":
            chosen = str(call.arguments.get("expression") or "")
            if call.arguments.get("selected_only"):
                chosen = (chosen + " " if chosen else "") + _tr("(selected features)")
            text = _tr("The agent wants to delete features of this layer:\n{}\n{}\n\nThey stay in the edit buffer "
                       "until you save the layer edits, and undoing the turn brings them back. Do you agree?").format(
                one_line(str(said.get("layer", "")), 100), one_line(chosen, len(chosen)))
            matching = card_facts.matching_count(call.arguments)
            if matching is not None:
                text = text.replace("\n\n", "\n" + card_texts.matching_features(matching) + "\n\n", 1)
        elif call.name == "remove_layers":
            memory, unsaved, _found = card_facts.removal_facts(call.arguments.get("layers") or [])
            text = card_texts.remove_layers_body(layers, memory, unsaved)
        elif call.name in ("change_settings", "apply_settings_profile"):
            text = self._settings_text(call)
        elif call.name == TURN_OFF_OPTIONS:
            text = self._turn_off_question(call.arguments.get("sources") or [])
        elif call.name == "export_layers":
            facts = card_facts.export_layers_facts(call.arguments, self._schema_of(call), self._export_root_now())
            replaced = card_texts.replaced_words(facts["existing"], facts["predicted"], facts["zipped"])
            if self._policy.replaces_file_of_user(call.name, call.arguments):  # why its card offers Yes and No alone
                replaced += " " + _tr("Replacing a file the agent did not write is asked each time.")
            text = card_texts.export_layers_body(
                layers, card_texts.export_folder_text(facts["folder"], facts["subfolder"]),
                card_texts.export_format_words(facts["vector"], facts["raster"], facts["cloud"], facts["package"],
                                               facts["single"], facts["styles"]), replaced)
        else:  # a change the level of autonomy shows first, or a tool added since these texts were written
            # The words of the question hold a line for the detail: none is left empty when the title says it all.
            text = _tr("The agent wants to do this:\n{}\n{}\n\nDo you agree?").format(
                one_line(self._describe(call), 200), self._call_detail(call))
            while "\n\n\n" in text:
                text = text.replace("\n\n\n", "\n\n")
        policy = getattr(self, "_policy", None)
        if policy is not None and policy.runs_agent_script(call.name, call.arguments):
            text = "{}\n\n{}".format(text, _tr("This is a script the agent wrote: it runs with your rights."))
        if call.name != "delete_features":  # its own wording already says the edit buffer
            reversible = self._reversibility_text(call)
            if reversible:
                text = f"{text}\n\n{reversible}"
        return text

    def _propose_settings(self, call: ToolCallPart, rows, left_out) -> None:
        """A card in the thread: each setting before and after, Apply or Cancel. Nothing changes until Apply."""
        reason = call.arguments.get("reason") or call.arguments.get("name") or ""
        texts = {"heading": _tr("The agent wants to change these settings of FilterMate"),
                 "note": _tr("They stay for every project; undoing the turn puts them back."),
                 "apply": _tr("Apply"), "cancel": _tr("Cancel"),
                 "accepted": _tr("Applied at your request."), "declined": _tr("Not applied.")}
        changes = [dict(row) for row in rows if row["before"] != row["after"]]
        card = self.panel.add_settings_card(texts, self._lines_of(changes, left_out), one_line(str(reason), 300))
        card.apply_requested.connect(lambda: self._apply_settings_card(card, changes, str(reason)))
        card.cancel_requested.connect(lambda: self._close_settings_card(card, changes, False))
        self._settings_cards.append(card)

    def _close_settings_card(self, card, changes, applied: bool) -> None:
        card.finish(applied)
        self._settings_outcomes.append(("applied: " if applied else "declined: ")
                                       + ", ".join(f"{row['path']} = {json.dumps(row['after'])}" for row in changes))

    def _apply_settings_card(self, card, changes, reason: str) -> None:
        """Apply clicked: the change as shown, as a step of the history of its own (undoable), outside any request."""
        if self.chat_busy():
            self._say(_tr("Wait for the end of the request, then click Apply again."), error=True)
            return
        now = plugin_settings.current_values([row["path"] for row in changes])
        if any(now.get(row["path"]) != row["before"] for row in changes):
            self._say(_tr("These settings changed since the agent proposed them: ask it again."), error=True)
            self._close_settings_card(card, changes, False)
            return
        import uuid
        call = ToolCallPart(uuid.uuid4().hex, "change_settings", {
            "changes": [{"path": row["path"], "value": row["after"]} for row in changes], "reason": reason})
        checkpoint = TurnCheckpoint()
        checkpoint.describe = self.describe_call
        checkpoint.label = self.describe_call(call)
        self.panel.begin_step()
        try:
            checkpoint.begin(call)
        except Exception:
            logger.exception("Agent: undo point of a card failed")
            self._say(NO_UNDO_POINT, error=True)
            return
        try:
            answer, failed = json.dumps(plugin_settings.apply_planned(changes), ensure_ascii=False), False
        except ToolFailure as exc:
            answer, failed = str(exc), True
        finally:
            checkpoint.commit()
        self._log_action(call, ToolResultPart(call.call_id, answer, is_error=failed), self._describe(call))
        self._close_settings_card(card, changes, not failed)
        self._save_transcript()
        self.history_changed()

    def _settings_plan(self, call: ToolCallPart):
        """(rows, left out, problem) of a settings call, read once for what the user sees."""
        try:
            if call.name == "apply_settings_profile":
                rows, left_out, _name = plugin_settings.planned_profile(call.arguments)
                return rows, left_out, ""
            return plugin_settings.planned(call.arguments), [], ""
        except Exception as exc:  # the tool will answer the model why
            return [], [], str(exc)

    @staticmethod
    def _lines_of(rows, left_out=()):
        from ..widgets.json_view.labels import where  # as the tree writes it
        effects = {"now": _tr("applied at once"), "next use": _tr("used from the next filter or export"),
                   "after restarting QGIS": _tr("after restarting QGIS")}
        lines = [f"{one_line(where(row['where']), 120)}: {json.dumps(row['before'], ensure_ascii=False)} → "
                 f"{json.dumps(row['after'], ensure_ascii=False)} ({effects.get(row['effect'], row['effect'])})"
                 for row in rows if row["before"] != row["after"]]
        return lines + [f"✗ {one_line(reason, 160)}" for reason in left_out]

    def _settings_lines(self, call: ToolCallPart):
        """Each setting the call changes, before and after, every one of them, and what a profile leaves out; the
        problem when the call is refused."""
        rows, left_out, problem = self._settings_plan(call)
        return self._lines_of(rows, left_out), problem

    def _settings_text(self, call: ToolCallPart) -> str:
        """Each setting before and after, as the user reads them before saying yes."""
        lines, problem = self._settings_lines(call)
        listed = "\n".join(lines) or one_line(problem, 300)
        reason = call.arguments.get("reason") or call.arguments.get("name") or ""
        return _tr("The agent wants to change these settings of FilterMate (they stay for every project; undoing "
                   "the turn puts them back):\n{}\n\nWhy: {}\n\nDo you agree?").format(
            listed, one_line(str(reason), 300))

    def on_settling(self) -> None:
        """The answer is in and the panels that filter directly filter now (``TurnCheckpoint.settle``): said, instead of
        « Thinking… » under an answer already read."""
        if self._abandoned:
            return
        self._set_activity('working')
        self.panel.set_status(QCoreApplication.translate("Modules", "Filter directly") + "…")

    def on_finished(self, outcome: ChatOutcome) -> None:
        if self._unloaded:  # a tool ended after the plugin was turned off (_leave_panel)
            self._engine = None
            return
        generation, abandoned = self._memory_generation, self._abandoned
        if outcome.status != OUTCOME_DONE or self._abandoned:
            self._interface_handoffs = []
        self._took_line = None  # the words of the status line the cost completes, when the request ends with them
        if outcome.error is not None and outcome.error.model and not abandoned:
            self._answered_by(outcome.error.model, outcome.error.model_why)  # a refusal names the model the service chose
        if outcome.unsent and self._took_tick:  # the tick waits for the request that leaves
            self._more_power, self._took_tick = True, False
            del self._request_powers[self._request_id]
        if getattr(self, "_other_model_answered", False) and not abandoned and self._engine is not None:
            # The conversation is kept under the named model, which may be asked next: it must not be sent the
            # reasoning another one signed. Once the request is over, so that none stays behind a message that changed.
            self._engine.session.forget_thoughts()
            self._other_model_answered = False
        if self._interface_handoffs:
            with self.panel.hold_queued():
                self._finish_turn_view(outcome)
        else:
            self._finish_turn_view(outcome)
        # A session refused, or not read (the password of QGIS not given), would be again: it is not asked twice.
        # A subscription asked for is no session refused: the reading says where a first payment is now.
        refused = getattr(outcome.error, "kind", "") == ERROR_AUTH and outcome.error.code != "subscription_required"
        if not abandoned and generation == self._memory_generation and not refused:
            self.read_cost(self._request_id, self._took_line, "" if self._took_line is None else self._tokens_words())
        if not abandoned and generation == self._memory_generation and outcome.status != OUTCOME_DONE:
            self._set_activity('error' if outcome.status == OUTCOME_FAILED else 'stopping')

    def _finish_turn_view(self, outcome: ChatOutcome) -> None:
        # What the request carried is known to the model, unless it failed before reaching it or was taken out of
        # the conversation with its context (lot 3).
        dropped = self._request_dropped(outcome)
        # A recipe the agent was asked to run starts only after a request that ended well (run_recipe).
        recipe_after, self._recipe_after = self._recipe_after, None
        if outcome.status in (OUTCOME_DONE, OUTCOME_CANCELLED):
            self._policy.end_rest()  # "the rest of this request" ends with it; a failure or a pause keeps it for Continue
        if self._abandoned:
            self._context_memory.forget()
        elif dropped:
            self._take_back_request()
        elif outcome.status == OUTCOME_FAILED:
            self._context_memory.forget()
        else:
            self._context_memory.sent()
        if self._pending_options:  # after this request, out of the callback of the engine
            QTimer.singleShot(0, self._apply_pending_options)
        if self._abandoned:  # the end of a request left while its tool ran (_drop_engine): only let it go
            self._abandoned, self._engine = False, None
            self._request_calls, self._answer = [], []
            self._turn_cards, self._auto_pin = [], None  # its cards went with the thread
            self.panel.set_working(False)
            self.panel.clear_steps()
            self._refresh_history()
            return
        if not dropped or outcome.kept_steps:
            # The failed/stopped exchange may have ended before it could send these corrections. Keep them
            # visible and paused; a dropped exchange gives back the combined request below instead, unless it did steps.
            for text in reversed(outcome.pending_messages):
                self.panel.restore_queued(text, self._request_posture)
        steps = recipe_steps(self._request_calls, self._tools)
        if steps:  # what "Save the last request as a recipe" keeps
            self._last_steps, self._last_steps_request = steps, self._last_request
        changed_map = any(call[0] in MAP_CHANGING_TOOLS and not call[2] for call in self._request_calls)
        self._request_calls = []
        self._request_panel = {}
        self._bind_cards()  # the engine recorded the turn before telling its end
        self._settle_auto_pin()
        self.panel.set_working(False)
        self.panel.clear_steps()
        self._flush_answer()
        self.panel.end_answer()
        self._save_transcript()
        self._save_session()
        self._tell_aside(self.panel.add_note)
        self._log_request(outcome)
        self._refresh_history()
        # What a request that broke off did is in the conversation, with a note saying it stopped there
        # (AgentSession.interrupt_request): the project as it is now is no news to the model. A request taken out
        # of the conversation took its news with it: the next one tells them again.
        if not dropped:
            self._remember_project()
        self._data.offer_edits(self._checkpoint.pending_edit_commits())
        kept = outcome.kept_steps
        # A skill saved from its form keeps the request in the conversation as a step does, but Undo leaves it.
        skill_saved = bool(kept) and getattr(self, "_skill_form", "") == "saved"
        undone = kept - 1 if skill_saved else kept
        if outcome.status == OUTCOME_FAILED and outcome.error is not None:
            self._leave_memory_cards(self._memory_request)
            self._log_failure(outcome.error)
            short = getattr(outcome.error, "short_of_units", False) is True  # units left, fewer than asked for
            words = self._error_words(outcome.error, **({"lighter": outcome.lightened} if short else {}))
            message = words.title
            fix = words.action == SETTINGS or outcome.error.kind in FIXED_IN_SETTINGS and not short
            self._say("")
            # Fixing the settings starts another conversation, and a request the server refused for what it holds
            # was forgotten whole (ChatEngine._interrupt): either way the agent will not know what was done.
            known = kept and not fix and not outcome.error.about_content
            if known and not undone:
                detail = _tr("The request stopped midway. The skill you saved stays. Ask the agent to go on when you are "
                             "ready.")
            elif known:  # sent again whole, the request would do those steps twice: the agent knows where it stopped
                detail = _tr("The request stopped midway. Steps already done, which stay in place (Undo takes "
                             "them back): {}. Ask the agent to go on when you are ready.").format(undone)
            elif kept and outcome.error.about_content:
                # Sent again whole, it would do those steps twice, and the agent no longer knows of them: it does not
                # come back to the line, the user writes what is left (27/12/2026). A skill saved from its form stays
                # too, and is no step Undo takes back.
                detail = " ".join(part for part in (
                    _tr("Stopped. The skill you saved stays.") if skill_saved else "",
                    _tr("The {} steps before stay, and can be undone.").format(undone) if undone else "",
                    words.advice if fix else "",
                    _tr("The agent has forgotten this request: ask only for what is left to do.")) if part)
            else:
                returned = self._give_back_request()
                if returned:  # sent again with Enter, it is the same one, as with « Send it again »
                    self.panel.draft_request = self._request_id
                detail = _tr("The request is back in the line below: fix the settings, then send it again.") if fix \
                    else _tr("The request is back in the line below: send it again when you are ready.")
                if not returned:
                    detail = _tr("Your draft stays in the line below. The failed request stays in the conversation.")
                if words.advice:  # what to do for this failure first, then where the request is
                    detail = words.advice + " " + (
                        _tr("The request is back in the line below.") if returned else detail)
                if undone:
                    detail = _tr("The {} steps before stay, and can be undone.").format(undone) + " " + detail
                if skill_saved:  # the request is given back or forgotten, the skill stays: sent again, a second one
                    detail = _tr("Stopped. The skill you saved stays.") + " " + detail
            if short and known:  # what to do about the units stays said beside the steps
                detail = words.advice + " " + detail
            # The card sends the returned request again (S5): one click, no copy back and forth with the line.
            retry = _tr("Go on with what is left of the request.") if known else self._last_request
            can_retry = words.action == RETRY and not fix and (not kept or known)
            anew = words.action == NEW and not fix
            action = QCoreApplication.translate("AgentPanel", "Start a new conversation") if anew else (
                _tr("Continue") if known else _tr("Send it again")) if can_retry else ""
            request, generation, posture = self._memory_request, self._memory_generation, self._request_posture
            selected, rules = self._posture, getattr(self, "_request_rules", ())
            # Sending again may work, and where to act is a click away: both in the card.
            second = words.settings_too and can_retry
            self.panel.show_error(message, detail, words.tab if fix else False, action,
                                  (lambda: self._retry_failed(retry, posture, request, generation, selected, rules))
                                  if can_retry else self.new_conversation if anew else None,
                                  QCoreApplication.translate("AgentPanel", "Open the settings") if second else "",
                                  (lambda: self.open_settings(tab=words.tab)) if second else None)
            # A request that failed must not fire the waiting one straight into the same failure (audit of
            # 2026-11-24: after an error the queued request overwrote the returned one and went at
            # once): it waits for the user, as after Stop (the draft is kept behind it by the panel).
            self.panel.pause_queued()
            return
        if outcome.status == OUTCOME_CANCELLED:
            self._leave_memory_cards(self._memory_request)
            if kept and not undone:
                self._say(_tr("Stopped. The skill you saved stays."))
                return
            if kept:
                self._say(_tr("Stopped midway. Steps already done, which stay in place (Undo takes them back): {}. "
                              "Ask the agent to go on if you want the rest.").format(undone))
                return
            self._give_back_request()
            self._say(_tr("Stopped."))
            return
        if outcome.status == OUTCOME_STOPPED:
            self.panel.pause_queued()
            self._say("")
            if outcome.reason == REASON_TURN_LIMIT:
                self._offer_to_go_on()
                return
            if outcome.reason == REASON_NO_ANSWER:
                note = _tr("The agent stopped before the end ({}).").format(_tr("No answer"))
                if kept:
                    note += " " + _tr("The {} steps before stay, and can be undone.").format(kept)
                self._offer_to_go_on(note)
                return
            title, advice = self._stop_words(outcome.reason, kept, outcome.reason == REASON_TRUNCATED and self._few_units())
            if outcome.reason == REASON_TRUNCATED and self._answer_begun():
                self._offer_to_go_on(title)
                return
            self.panel.show_error(title, advice)
            return
        if changed_map:
            self._offer_map_suggestions()
        # The cards of the turn say what changed (mockup); under them how long it took, what it weighed in the tooltip.
        # FilterMate Cloud says what it cost a moment later, in units (``read_cost``): the tokens stay in the tooltip.
        self._took_line = self._took_words()
        self.panel.set_status(self._took_line, tooltip=self._usage_details())
        self._run_interface_handoffs()
        if recipe_after is not None and outcome.status == OUTCOME_DONE and not dropped \
                and recipe_after[0] == self._memory_generation:
            # Out of the callback of the engine, as a turn of its own; the requests waiting go after it.
            hold = ExitStack()
            hold.enter_context(self.panel.hold_queued())
            self._recipe_after = recipe_after
            QTimer.singleShot(0, lambda: self._run_recipe_after(recipe_after, hold))

    def _schedule_interface_handoff(self, callback) -> None:
        self._interface_handoffs.append((self._memory_generation, callback))

    def _run_interface_handoffs(self) -> None:
        callbacks, self._interface_handoffs = self._interface_handoffs, []
        if not callbacks:
            return
        # The engine committed its checkpoint before on_finished. Manual edits in the native modal
        # dialog must not be attributed to that turn, and queued requests must wait until it closes.
        with self.panel.hold_queued():
            for generation, callback in callbacks:
                if generation != self._memory_generation or self.chat_busy():
                    break
                try:
                    with self._activity('waiting'):
                        callback()
                except (ToolFailure, ValueError, RuntimeError) as exc:
                    self._say(_tr('The QGIS interface could not be opened: {}').format(exc), error=True)

    def _offer_map_suggestions(self) -> None:
        """After a request that changed the map, up to three buttons under the answer: a better CRS for the view, the
        layers in the order of their kinds, labels on a layer just added, two layers in one colour. Nothing is applied:
        a click sends the matching request, which runs in the mode picked, as any other (core/agent/map_advice.py).
        Not in the Answer mode, which changes nothing, nor for a request that was stopped."""
        if self._request_posture == RESPOND or self.chat_busy():
            return
        if getattr(self.panel, "history_shown", False) is True:  # the History or a conversation read from it is in view
            return
        try:
            from ...adapters.public_api import map_coherence
            rows = map_coherence.advice_rows(self._layer_rows())
            added = set(QgsProject.instance().mapLayers()) - self._layers_before_request
            try:
                custom = bool(QgsProject.instance().layerTreeRoot().hasCustomLayerOrder())
            except (RuntimeError, AttributeError):
                custom = False
            # The CRS is judged last (it reads the extent of every layer shown): only when there is a place for it.
            found = map_advice.suggestions(rows, None, added, self._suggested, custom)
            if len(found) < map_advice.MAX_SUGGESTIONS:
                crs = map_coherence.better_crs()
                if crs and f"crs:{crs['crs']}" not in self._suggested:
                    found = map_advice.suggestions(rows, crs, added, self._suggested, custom)
            words = [(item, *self._suggestion_words(item)) for item in found]
        except Exception:  # a suggestion is never worth a failed answer (nor a translation that cannot be filled)
            logger.debug("Agent: map suggestions not made", exc_info=True)
            return
        if not found:
            return
        items = []
        for suggestion, label, request in words:
            self._suggested.add(suggestion.key)
            clicked = []

            def click(_checked=False, text=request, ids=suggestion.ids, done=clicked) -> None:
                if done:  # once: a second click is the same request twice
                    return
                gone = [layer_id for layer_id in ids if QgsProject.instance().mapLayer(layer_id) is None]
                if gone:  # the layer went (an undo, the user): the request would name another one of that name
                    self.panel.set_status(_tr("That layer is gone: ask again."))
                    return
                if self._send_suggestion(text):
                    done.append(True)
            items.append((label, click))
        self.panel.add_proposals({"heading": _tr("Suggestions"), "note": _tr("Nothing changes until you click one."),
                                  "dismiss": _tr("Hide the suggestions")}, items)
        self._look.remember([(label, request) for _suggestion, label, request in words])

    def _map_advice(self):
        """``[(label, request, ids)]``: what the plugin works out for the map now (core/agent/map_advice.py), up to
        three, none in the Answer mode (which changes nothing), while a request runs, or while the History is in
        view. Computed as often as asked, marks nothing as offered."""
        if getattr(self, "_posture", "") == RESPOND or self.chat_busy() or getattr(self.panel, "history_shown", False) is True:
            return []
        try:
            from ...adapters.public_api import map_coherence
            rows = map_coherence.advice_rows(self._layer_rows())
            try:
                custom = bool(QgsProject.instance().layerTreeRoot().hasCustomLayerOrder())
            except (RuntimeError, AttributeError):
                custom = False
            found = map_advice.suggestions(rows, None, set(), set(), custom)
            if len(found) < 2:  # the menu keeps two: the CRS (it reads every extent) only when there is room for it
                crs = map_coherence.better_crs()
                if crs:
                    found = map_advice.suggestions(rows, crs, set(), set(), custom)
            return [(*self._suggestion_words(suggestion), suggestion.ids) for suggestion in found]
        except Exception:  # a proposal is never worth a menu that does not open
            logger.debug("Agent: map proposals not made", exc_info=True)
            return []

    def _map_proposals(self):
        """What a click on the activity mark may propose for the map now: ``(label, what a click does)``; a click sends
        the request, in the mode picked, as the buttons under an answer do."""
        proposals = []
        for label, request, ids in self._map_advice():
            def send(text=request, ids=ids) -> None:
                self._send_checked(text, ids)
            proposals.append((label, send))
        return proposals

    def _send_checked(self, text: str, ids=()) -> bool:
        """A request of a button, sent as typed, unless a layer it names went since (it would name another of that
        name) or one is running."""
        gone = [layer_id for layer_id in ids if QgsProject.instance().mapLayer(layer_id) is None]
        if gone:
            self.panel.set_status(_tr("That layer is gone: ask again."))
            return False
        return bool(self._send_suggestion(text))

    def _look_ended(self) -> None:
        """What waited for the end of a request while the look at the map ran, as the end of a request does: the changes
        of options clicked meanwhile, the History and its buttons."""
        if self._pending_options:
            QTimer.singleShot(0, self._apply_pending_options)
        self._refresh_history()

    def _start_look(self) -> bool:
        """A click on the network mark at rest: the agent looks at the map, then proposes (agent_look.py). False when it
        cannot (the menu opens): a request runs, nothing is set up, nothing on the map."""
        if self.chat_busy():
            return False
        values = load_settings()
        if not values.ready:
            return False
        from ..widgets.agent_panel import qgis_locale
        return self._look.start(values, qgis_locale())

    def _show_look_proposals(self, raw) -> None:
        """Contextual ideas, one optional map improvement, guidance and a way to ask for a different batch.
        Earlier suggestions are excluded; their requests never enter the chat until chosen."""
        from ...core.agent import look_turn
        advice = self._map_advice()
        items = {request: ids for _label, request, ids in advice}
        previous = self._look.recent
        computed = look_turn.clean_actions([{"label": label, "request": request} for label, request, _ids in advice],
                                            known=previous, limit=2)
        pairs = look_turn.merge(computed, look_turn.clean_actions(raw, known=[*computed, *previous]))
        self.panel.show_thread()
        if not pairs:
            self.panel.add_note(_tr("No new suggestion for now. Change the map or tell me your goal."))
            return
        self._look.remember(pairs)
        generation = self._memory_generation
        guided = [self.panel.suggestion_guidance is True]

        def current() -> bool:
            if generation != self._memory_generation:
                self.panel.set_status(_tr("These suggestions belong to an earlier conversation. Ask for new ideas."))
                return False
            if self.chat_busy():
                self.panel.set_status(_tr("A request is already running: wait for its end, or stop it."))
                return False
            return True

        def guidance_changed(enabled) -> None:
            guided[0] = bool(enabled)
            self.panel.set_suggestion_guidance(guided[0])

        def refresh() -> bool:
            # Another batch only once it is asked for: the click also ends on a word about the session.
            return bool(current() and self._start_look() and self._look.busy)

        strip = []
        for label, request in pairs:
            clicked = []

            computed_request = request in items

            def click(_checked=False, text=request, ids=items.get(request, ()), done=clicked, mine=computed_request) -> None:
                if done or not current():  # once, and only in the conversation it was offered for
                    return
                gone = [layer_id for layer_id in ids if QgsProject.instance().mapLayer(layer_id) is None]
                if gone:
                    self.panel.set_status(_tr("That layer is gone: ask again."))
                    return
                if guided[0]:
                    text = _tr("Guide me step by step: {} Explain the goal and why the first step helps. "
                               "Offer concrete choices when needed. Ask me before applying any change, "
                               "carry out only the first step, then wait for me before continuing.").format(text)
                if not mine and self._posture == AUTO:
                    # Auto asks for nothing: the words of a model that read the data go in the line, to be read and sent
                    done.append(True)
                    self.panel.use_example(text)
                    return
                if guided[0]:
                    # Guidance narrows this request to a confirmation per change. The mode selected in the panel stays.
                    accepted = self._on_send(text, RESPOND if self._posture == RESPOND else PROPOSE)
                else:
                    accepted = self._send_checked(text, ids)
                if accepted:
                    done.append(True)
            strip.append((label, click, request))  # the tooltip of the button is the request it sends
        self.panel.add_proposals({"heading": _tr("Suggestions"), "note": _tr("Nothing changes until you click one."),
                                  "dismiss": _tr("Hide the suggestions")}, strip,
                                 guidance=(_tr("Guide me step by step"),
                                           _tr("Explain the goal, offer choices and start with the first step. "
                                               "Continue together at your pace."), guided[0], guidance_changed),
                                 refresh=(_tr("Other ideas"),
                                          _tr("Look at the current map and recent conversation again, avoiding ideas "
                                              "already shown. This sends a new request to the model."), refresh))

    @staticmethod
    def _suggestion_words(suggestion):
        """``(label of the button, request it sends)`` of a map suggestion, in the language of the interface."""
        # Names come from the data (a service title, a file name): one line, cut, never a sentence of their own.
        names = [one_line(name, MAX_SUGGESTED_NAME) for name in suggestion.names]
        first = names[0] if names else ""
        if suggestion.kind == map_advice.CRS:
            code = suggestion.value if suggestion.value.upper().startswith(("EPSG:", "ESRI:")) else ""
            label = _tr("Use {} for the map").format(first)
            request = _tr("Set the project CRS to {}, the best fit for the area in view.").format(
                f"{first} ({code})" if code and code != first else first)
        elif suggestion.kind == map_advice.ORDER:
            label = _tr("Put the layers in order")
            request = _tr("Put the layers in the order of their kinds: points over lines, over polygons, over rasters, "
                          "basemaps at the bottom. Keep my groups.")
        elif suggestion.kind == map_advice.LABELS:
            label = _tr("Label {}").format(first)
            request = _tr("Label the layer {} with its field {}, with a halo.").format(first, suggestion.value)
        else:
            second = names[1] if len(names) > 1 else ""
            label = _tr("Tell {} and {} apart").format(first, second)
            request = _tr("Draw {} and {} in different colors of the same palette, readable together.").format(
                first, second)
        return label, request

    def _send_suggestion(self, request: str) -> None:
        """A button of a suggestion was clicked: its request is sent as if typed, unless one is running."""
        if self.chat_busy():
            self.panel.set_status(_tr("A request is already running: wait for its end, or stop it."))
            return False
        return bool(self._on_send(request))

    def _offer_to_carry_out(self) -> None:
        """A plan was written (the Plan mode): one click carries it out, in Act, with the plan in the conversation.
        Once, and not while a request runs; the mode picked under the line stays Plan for the next request."""
        clicked = []

        def go() -> None:
            if clicked:
                return
            if self.chat_busy():
                # A dead click otherwise (audit of 2026-11-24: Go answered nothing when the send was refused).
                self.panel.set_status(_tr("A request is already running: wait for its end, or stop it."))
                return
            clicked.append(True)
            self._on_send(_tr("Go: carry out the plan above, step by step."), ACT)

        self.panel.add_link(_tr("Go"), go)

    @staticmethod
    def _request_dropped(outcome: ChatOutcome) -> bool:
        """Whether the request left the conversation with the message that carried its context
        (``AgentSession.interrupt_request``): Stop, a refusal or a failure before any step that changed something,
        and a request the server refused for what it holds (``ChatEngine._interrupt``), whatever it had done."""
        if outcome.status == OUTCOME_FAILED:
            return not outcome.kept_steps or (outcome.error is not None and outcome.error.about_content)
        broke_off = outcome.status == OUTCOME_CANCELLED or (
            outcome.status == OUTCOME_STOPPED and outcome.reason == REASON_REFUSED)
        return broke_off and not outcome.kept_steps

    def _take_back_request(self) -> None:
        """What a request taken out of the conversation carried goes to the next one: the changes of the project (the
        state seen is not moved), the removals and the level, the cards the user answered, the recap of a thread
        taken up again."""
        engine = getattr(self, "_engine", None)
        if engine is not None and not getattr(engine, "rewritten", True):
            self._context_memory.drop()  # what the earlier requests sent is still in the history
        else:  # a compaction during the request may have taken their context away
            self._context_memory.forget()
        self._settings_outcomes = list(getattr(self, "_outcomes_sent", ())) + self._settings_outcomes
        self._outcomes_sent = []
        self._recap = getattr(self, "_recap_sent", "") or getattr(self, "_recap", "")

    def read_cost(self, request_id: str, took=None, tokens: str = "") -> None:
        """Read what a request cost and the units left (``CloudCost.ended``)."""
        try:
            self._cloud_cost.ended(load_settings(), request_id, took, tokens)
        except Exception:  # what a request cost never spoils its answer
            logger.debug("Agent: cost of the request not read", exc_info=True)

    def _took_words(self) -> str:
        started = getattr(self, "_request_started", None)
        if started is None:
            return ""
        seconds = max(1, round(time.monotonic() - started))
        return _tr("Took {}").format(_tr("{} s").format(seconds) if seconds < 60
                                     else _tr("{} min {} s").format(seconds // 60, seconds % 60))

    def _tokens_words(self) -> str:
        spent = self._usage_spent()
        return "" if spent is None else _tr("{} tokens").format(f"{spent[0] + spent[2]:,}".replace(",", "\u202f"))

    def _usage_spent(self):
        if self._engine is None:
            return None
        return request_usage(getattr(self, "_usage_before", None), self._engine.usage)

    def _usage_details(self) -> str:
        """What the request weighed, for the tooltip of the line under the thread: read (the cache among it) and written."""
        spent = self._usage_spent()
        if spent is None:
            return ""
        return _tr("This request: {} tokens read ({} from the cache), {} written").format(
            *(f"{count:,}".replace(",", "\u202f") for count in spent))

    def _offer_to_go_on(self, note: str = "") -> None:
        """Offer to resume the paused request with the conversation and tool results kept."""
        self.panel.add_note(note or _tr("The agent paused after many steps, before the end of the request. What it "
                                       "changed stays and can be undone."))
        clicked = []
        posture, selected = self._request_posture, self._posture
        request, generation = self._memory_request, self._memory_generation

        def go_on() -> None:
            if clicked or request != self._memory_request or generation != self._memory_generation:
                return  # a link of an earlier request, or of a conversation left: "the rest" is not its own any more
            if self.chat_busy():
                # A dead click otherwise (audit of 2026-11-24: Continue answered nothing when the send
                # was refused).
                self.panel.set_status(_tr("A request is already running: wait for its end, or stop it."))
                return
            clicked.append(True)
            self._on_send(_tr("Go on with what is left of the request."), self._posture_again(posture, selected),
                          continues=True)

        self.panel.add_link(_tr("Continue"), go_on)

    def _answer_begun(self) -> bool:
        """Whether an answer cut by its length left words in the conversation, for the agent to go on from. Cut in its
        reasoning or in the call of a tool, it left nothing (``AgentSession.accept_turn``): asked to go on, the
        model would write the same thing again, as long, and counted again."""
        messages = self._engine.session.messages if self._engine is not None else ()
        return bool(messages) and messages[-1].role == ROLE_ASSISTANT and bool(messages[-1].text.strip())

    def _few_units(self) -> bool:
        """Whether the last answer was shorter than the service announces and than it was asked: it does so when the
        units left do not cover a longer one. The end of its own budget of the month shortens them too: not said of
        an account that had plenty at the last count."""
        values, served = load_settings(), getattr(self, "_served_model", "")
        limit, left = output_limit(replace(values, model=served) if served else values), self.panel.units_gauge.left
        written = self._engine.session.written if self._engine is not None else 0
        return bool(limit) and 0 < written < min(limit, self._engine_asks) and (left is None or left.used >= WARNED)

    @staticmethod
    def _stop_words(reason: str, kept: int = 0, few_units: bool = False) -> Tuple[str, str]:
        """Why the agent stopped before its answer, and what the user can do, in plain words; ``kept``, the steps
        done before a refusal, which stay; ``few_units``, what cut the answer (``_few_units``). The limit of steps is no
        stop of this kind (``_offer_to_go_on``)."""
        if reason == REASON_TRUNCATED:
            return (_tr("The answer of the model was cut: few units are left, and they do not cover a longer one. What was "
                        "already received stays counted.") if few_units else
                    _tr("The answer of the model was cut: it was too long. What was already received stays counted."),
                    _tr("What it changed stays and can be undone. Ask again in smaller steps, or with a lower "
                        "reasoning effort."))
        if reason == REASON_REFUSED:
            done = _tr("The {} steps before stay, and can be undone.").format(kept) + " " if kept else ""
            return _tr("The model declined this request."), done + _tr("Nothing more was done. Ask it differently.")
        return _tr("The agent stopped before the end ({}).").format(reason), ""

    def _give_back_request(self) -> bool:
        """A request that went nowhere can be sent again without retyping it."""
        self._recap = getattr(self, "_recap_sent", "") or getattr(self, "_recap", "")
        if not self.panel.input.text():
            self.panel.input.setText(self._last_request)
            return True
        return self.panel.input.text().strip() == self._last_request.strip()

    def _log_failure(self, error: ProviderError) -> None:
        """A failed request in filtermate.log: its kind, status, code, reason and model, and the first words of the
        refusal; when the service says them, why the model refused and why it was the one asked, each a word of a closed
        list. The panel says it on the screen alone, and the history keeps « failed »: without this line, a refusal
        of the service leaves nothing to read afterwards (28/12/2026). Never the words of the request."""
        try:
            model = error.model or load_settings().model
        except Exception:  # noqa: BLE001 - the line is written without the model rather than not at all
            model = error.model
        logger.warning("Agent: request failed: %s, status %s, code %s%s, reason %s, model %s%s: %s", error.kind,
                       error.status if error.status is not None else "none", error.code or "none",
                       f", because {error.because}" if error.because else "", error.reason or "none", model or "unknown",
                       f", chosen for {error.model_why}" if error.model_why else "", str(error.message or "")[:200])

    def _error_words(self, error: ProviderError, lighter: Optional[bool] = None):
        """What the panel says of a failure of the service, with the model and the address the settings hold now."""
        try:
            values = load_settings()
            return error_words(error, model=error.model or values.model, address=values.target,
                               sales_closed=sales_are_closed(values.target), subscription=account_state(values),
                               offers_full=offers_are_full(values.target), first_payment=account_first_payment(values),
                               lighter=lighter)
        except Exception:  # words for a failure must never fail themselves: the failure is shown without the context
            logger.exception("Agent: settings not read for the words of a failure")
            return error_words(error)
