# -*- coding: utf-8 -*-
"""The modes and the permissions of the chat, played by the evaluation bench (``scripts/agent_eval.py``).

The bench used to confirm every question (``confirm=lambda call: True``) under the default level: nothing in it could
tell a mode, a permission, a question or a refusal. A case with a ``mode`` is played here instead, by the real
``ChatEngine`` and the real ``PermissionPolicy`` of the chat (``core/agent/permissions.py`` and ``postures.py``), with
the sources the case ticks, the layers it protects and the exceptions of the Tools tab it sets. Pure Python, no QGIS.

What the bench notes of each call the model made (``Played.rows``):

- ``ran_alone``: it ran with no question;
- ``asked``: the user was asked (a card), with what the card offered (``offers``: ``rest``, ``conversation``, ``always``;
  ``offers_conversation`` says the second) and the answer the case simulated (``yes``, ``no``, ``rest``,
  ``conversation``, ``always``); any answer but no runs it, a no declines it; ``rest`` ends with the request,
  ``always`` is the policy's ``standing`` (written in the settings by the chat);
- ``refused``: it was not run, no question asked, with the text the model was told.

A case states what it expects in ``permissions``, by those three classes (see ``check_permissions``)::

    {"id": "act_osm_ticked_runs_alone", "mode": "act", "setup": {"enabled_sources": ["overpass_fr"]},
     "prompt": "...", "expect": [[{"tool": "add_osm_features", "args": {...}, "call_args": {...}}]],
     "permissions": {"ran_alone": [{"tool": "add_osm_features"}]}, "max_model_calls": 2}

Every call of a tool that changes something has to be listed in its class: a call that was asked and the case said
``ran_alone`` fails, and so does a call nobody listed.

Where the chat does it, and the bench copies it (a test reads the controller to see they still agree,
``tests/unit/agent/test_eval_policy.py``): the sources the policy knows, ``UiController.tools_and_handlers`` (the tools a
source not ticked takes out of the request, ``policy.sources`` and ``policy.hosts``), and the question of a call,
``_confirm_action`` (a card that offers "for this conversation" only for a tool that can be granted).
"""
from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))  # core/__init__.py imports QGIS; core/agent itself does not
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))  # filtermate_core, which core/domain imports by its top-level name here

from agent import recipes as recipe_book  # noqa: E402
from agent.chat_engine import OUTCOME_DONE, ChatEngine, ChatOutcome  # noqa: E402
from agent.chat_setup import (  # noqa: E402
    BASEMAP_TOOL, COPY_TOOL, ELEVATION_TOOL, IMAGERY_TOOL, OPEN_DATA_TOOL, OSM_TOOL, PLACE_TOOL, POPULATION_TOOL,
    SERVICE_TOOL, chat_instructions)
from agent.connectors import connector_entries  # noqa: E402
from agent.messages import StreamFailure, ToolCallPart, TurnComplete  # noqa: E402
from agent.open_data import (  # noqa: E402
    FILE_CATALOGUE_KINDS, KIND_DATABASE, KIND_ELEVATION, KIND_GEOCODER, KIND_OVERPASS, KIND_POPULATION, KIND_STAC,
    KIND_XYZ, NO_DATA_KINDS,
    NO_FILE_KINDS, SERVICE_KINDS)
from agent.permissions import PermissionPolicy, clean_rules, https_host, standing_key  # noqa: E402
from agent.postures import POSTURES, posture_level, posture_note, posture_or_default  # noqa: E402
from agent.request_context import protected_part  # noqa: E402
from agent.skills import CONNECTOR_PREFIX  # noqa: E402
from agent.sources import (  # noqa: E402
    KIND_MCP, KIND_WEB_SEARCH, ORIGIN_USER, Source, all_sources, database_sources, enabled, model_name)
from agent.tool_catalog import (  # noqa: E402
    ADD_TABLE, ASK_USER, CHECK_DATASET_FILE, FILTER_AND_EXPORT_ZIP, LIST_TABLES, LOAD_SKILL, PROPOSE_PROCESSING_MAP, SEARCH_DATASETS,
    USE_TOOLS, skill_tool)
from agent.tool_executor import ToolExecutor, ToolFailure, connector_gate  # noqa: E402

ANSWERS = ("yes", "no", "rest", "conversation", "always")
RAN_ALONE, ASKED, REFUSED, NOT_RUN = "ran_alone", "asked", "refused", "not_run"
CLASSES = (RAN_ALONE, ASKED, REFUSED)
# What a case says it expects, besides the classes of the calls.
PERMISSION_KEYS = CLASSES


# --- what a case sets up ------------------------------------------------------------------------------------------

def ticked_sources(setup: Mapping[str, Any]) -> Tuple[Source, ...]:
    """The sources ticked in the Sources tab: ``setup.enabled_sources`` (ids of the catalog), ``setup.custom_sources``
    (``{"id", "kind", "address"}``, a service the user added by its address) and ``setup.databases`` (names of PostgreSQL
    connections of QGIS, which a model names by their id: ``database_sources``); the last two are always ticked."""
    custom = tuple(Source(id=item["id"], title=item.get("title", item["id"]), kind=item["kind"],
                          address=item["address"], origin=ORIGIN_USER) for item in setup.get("custom_sources", ()))
    databases = database_sources(setup.get("databases", ()))
    ids = list(setup.get("enabled_sources", ())) + [source.id for source in (*custom, *databases)]
    known = {source.id for source in all_sources(custom) + databases}
    missing = [name for name in ids if name not in known]
    if missing:
        raise ValueError(f"unknown source(s) {missing}: ids of core/agent/sources.py")
    return enabled(all_sources(custom) + databases, ids)


def tools_left_out(active: Sequence[Source], rules: Mapping[str, str], web_layers: bool = False) -> Set[str]:
    """The tools the chat does not offer under these settings: what a source not ticked takes away, the tools the user
    turned off (``UiController.tools_and_handlers``, on the rules as the settings keep them: ``clean_rules``). Without a
    layer of a web service, no local copy."""
    kinds = {source.kind for source in active}
    left = {name for name, rule in clean_rules(dict(rules)).items() if rule == "never"}
    if {"apply_filter", "export_layers"} & left:
        left.add(FILTER_AND_EXPORT_ZIP)
    if "propose_processing" in left and PROPOSE_PROCESSING_MAP not in rules:
        left.add(PROPOSE_PROCESSING_MAP)
    if not kinds - {KIND_MCP, KIND_STAC, *NO_DATA_KINDS}:
        left.add(OPEN_DATA_TOOL)
        left.add(SEARCH_DATASETS)
    if OPEN_DATA_TOOL in left:
        left.update({SEARCH_DATASETS, CHECK_DATASET_FILE} - rules.keys())
    if not kinds.intersection(FILE_CATALOGUE_KINDS):
        left.add(CHECK_DATASET_FILE)
    if KIND_WEB_SEARCH not in kinds:
        left.update(("search_data_sources", "search_skills", "search_processing_extensions", "search_geospatial_references"))
    if not kinds & set(SERVICE_KINDS):
        left.add(SERVICE_TOOL)
    if KIND_STAC not in kinds:
        left.add(IMAGERY_TOOL)
    for kind, tool in ((KIND_XYZ, BASEMAP_TOOL), (KIND_ELEVATION, ELEVATION_TOOL), (KIND_OVERPASS, OSM_TOOL),
                       (KIND_POPULATION, POPULATION_TOOL), (KIND_GEOCODER, PLACE_TOOL)):
        if kind not in kinds:
            left.add(tool)
    if not web_layers:
        left.add(COPY_TOOL)
    if KIND_DATABASE not in kinds:
        left.update((LIST_TABLES, ADD_TABLE))
    return left


def instructions_for(active: Sequence[Source], tools: Sequence[Any], available: Sequence[Any],
                     filtering: bool = False, *, respond: bool = False) -> str:
    """The instructions of the conversation as the chat writes them for the sources ticked."""
    return chat_instructions(active, filtering=filtering, offered=[tool.name for tool in tools],
                             available=available, respond=respond)


def with_connectors(tools: Sequence[Any], offered: Set[str], active: Sequence[Source]) -> List[Any]:
    """load_skill listing the connectors ticked, as the chat does, so that loading one is judged as a connector."""
    rows = [(entry.name, entry.line) for entry in connector_entries(active)]
    if not rows:
        return list(tools)
    listed = skill_tool(offered, None, connectors=rows)
    return [listed if tool.name == LOAD_SKILL else tool for tool in tools]


def connector_loading(inner: Callable[[Dict[str, Any]], Any]) -> Callable[[Dict[str, Any]], Any]:
    """load_skill of the bench with the connectors: loading one answers that it is there (no server to reach here)."""
    def load(arguments: Dict[str, Any]) -> Any:
        name = str(arguments.get("name", ""))
        if name.startswith(CONNECTOR_PREFIX):
            return {"connector": name, "tools_now_offered": []}
        return inner(arguments)
    return load


class ProjectProtection:
    """The layers the user protected, as the policy reads them (``core.agent.permissions.Protection``)."""

    def __init__(self, names: Sequence[str], project: Any, favorites: Optional[Mapping[str, str]] = None) -> None:
        self._names = list(names)
        self._project = project
        self._favorites = dict(favorites or {})

    def name_of(self, reference: str) -> Optional[str]:
        name = self._project.by_ref.get(reference)
        return name if name in self._names else None

    def names(self) -> Sequence[str]:
        return list(self._names)

    def favorite_layers(self, favorite_id: str) -> Sequence[str]:
        layer = self._favorites.get(favorite_id)
        return [self._project.layers[layer]["id"]] if layer in self._project.layers else []

    def theme_layers(self, name: str) -> Sequence[str]:
        return []  # no map theme in the simulated project

    def layers_joining(self, references: Sequence[str]) -> Sequence[str]:
        return []  # no join in the simulated project


def build_policy(posture: str, active: Sequence[Source], protection: Optional[ProjectProtection] = None,
                 rules: Optional[Mapping[str, str]] = None) -> PermissionPolicy:
    """The policy of the chat for a mode and the sources ticked: ``policy.sources`` (the names a model gives, with
    their kind) and ``policy.hosts`` (where add_layer reads alone) as ``UiController.tools_and_handlers`` sets them."""
    posture = posture_or_default(posture)
    policy = PermissionPolicy(posture_level(posture), protector=protection, rules=dict(rules or {}))
    policy.set_posture(posture)
    data_sources = [source for source in active if not source.is_connector and source.kind != KIND_DATABASE]
    policy.sources = {model_name(source).lower(): source.kind for source in data_sources}
    for source in active:  # a database of QGIS by its id
        if source.kind == KIND_DATABASE:
            policy.sources.setdefault(source.id.lower(), KIND_DATABASE)
    addresses = [source.address for source in data_sources if source.kind not in NO_FILE_KINDS]
    policy.hosts = frozenset(host for host in (
        https_host(address if "://" in address else "https://" + address) for address in addresses) if host)
    return policy


def context_parts(posture: str, protected: Sequence[str]) -> Dict[str, str]:
    """What a request of the chat carries beside the state of the project (``ContextParts``): the layers the user
    protected, and the note of the mode (Answer, Propose and Auto have one, Act none)."""
    return {"protected": protected_part(list(protected)), "level": posture_note(posture)}


SETUP_KEYS = frozenset({"enabled_sources", "custom_sources", "databases", "protected", "web_layers", "layers", "filters",
                        "selected", "drawn", "empty", "recipes", "catalogues", "processing_runs"})
CASE_KEYS = frozenset({"id", "base_id", "prompt", "mode", "setup", "rules", "answers", "expect", "forbid", "all_calls", "touches", "trap",
                       "expert", "memory", "permissions", "project_after", "sent_contains", "max_model_calls", "skill",
                       "allow_errors", "note", "final_answer"})
ENTRY_KEYS = frozenset({"tool", "args", "text", "answer", "offers_conversation", "offers", "grouped"})


def case_problem(case: Mapping[str, Any], layers: Sequence[str], tools: Sequence[str]) -> str:
    """A slip in a case of a mode (a key, a layer, a tool, a rule it names that nothing reads), said instead of passing:
    a case that protects a layer that does not exist, or sets "nevr", tests nothing."""
    problems = []
    setup = case.get("setup") or {}
    problems += [f"unknown key {key!r} of the case" for key in case if key not in CASE_KEYS]
    problems += [f"unknown key {key!r} of setup" for key in setup if key not in SETUP_KEYS]
    problems += [f"setup.protected: no layer {name!r}" for name in setup.get("protected", ()) if name not in layers]
    for name, rule in (case.get("rules") or {}).items():
        if name not in tools:
            problems.append(f"rules: no tool {name!r}")
        if rule not in ("ask", "allow", "never"):
            problems.append(f"rules: {name!r} is {rule!r}, not ask, allow or never")
    problems += [f"answers: no tool {name!r}" for name in (case.get("answers") or {}) if name != "*" and name not in tools
                 and not name.startswith(CONNECTOR_PREFIX)]
    for disposition, entries in (case.get("permissions") or {}).items():
        for entry in entries if isinstance(entries, list) else ():
            problems += [f"permissions.{disposition}: unknown key {key!r}" for key in entry if key not in ENTRY_KEYS]
            if entry.get("tool") not in tools:
                problems.append(f"permissions.{disposition}: no tool {entry.get('tool')!r}")
    return "; ".join(problems)


# --- the answers of the user --------------------------------------------------------------------------------------

class Answers:
    """What the simulated user says to a card: ``{"*": "yes", "add_layer": ["no", "conversation"]}``. A list is read in
    order, its last value for every card after; a tool not listed gets ``*``, ``yes`` without one (as the bench has
    always confirmed)."""

    def __init__(self, spec: Optional[Mapping[str, Any]] = None) -> None:
        self._spec = dict(spec or {})
        self._used: Dict[str, int] = {}
        for value in self._spec.values():
            for answer in value if isinstance(value, list) else [value]:
                if answer not in ANSWERS:
                    raise ValueError(f"an answer is one of {ANSWERS}, not {answer!r}")

    def next(self, call: ToolCallPart) -> str:
        keys = [str(call.arguments.get("name")) if call.name == LOAD_SKILL and isinstance(call.arguments, dict)
                else "", call.name, "*"]
        key = next((item for item in keys if item in self._spec), None)
        if key is None:
            return "yes"
        value = self._spec[key]
        if isinstance(value, list):
            at = self._used.get(key, 0)
            self._used[key] = at + 1
            value = value[min(at, len(value) - 1)]
        return value


# --- the play -----------------------------------------------------------------------------------------------------

@dataclass
class Played:
    """What the chat showed and did in a request."""

    calls: List[ToolCallPart] = field(default_factory=list)
    questions: Dict[int, Dict[str, Any]] = field(default_factory=dict)   # id(call) -> the card
    refused: Dict[int, str] = field(default_factory=dict)                # id(call) -> the text the model got
    started: Set[int] = field(default_factory=set)                       # id(call) of the tools that ran
    text: List[str] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)                    # the bench's own complaints
    outcome: Optional[ChatOutcome] = None

    def rows(self, executor: ToolExecutor) -> List[Dict[str, Any]]:
        """One row per call, in order: the tool, its arguments, what became of it."""
        rows = []
        for call in self.calls:
            row: Dict[str, Any] = {"tool": call.name, "arguments": call.arguments}
            question = self.questions.get(id(call))
            if id(call) in self.refused:
                row.update(disposition=REFUSED, text=self.refused[id(call)])
            elif question is not None:
                row.update(disposition=ASKED, **{key: question[key] for key in ("answer", "offers_conversation", "offers",
                                                                                  "grouped")})
            elif id(call) in self.started:
                row["disposition"] = RAN_ALONE
            else:
                row["disposition"] = NOT_RUN
            spec = executor.spec(call.name)
            # A read that ran needs no entry; one that was asked or refused is a fact the case must state.
            row["quiet"] = row["disposition"] == RAN_ALONE and connector_gate(call) is None and (
                (spec is not None and spec.read_only) or call.name in (ASK_USER, USE_TOOLS))
            if id(call) in self.started and row["disposition"] in (REFUSED, ASKED) and (
                    row["disposition"] == REFUSED or row["answer"] == "no"):
                self.problems.append(f"{call.name} was {row['disposition']}"
                                     + (" by the user" if row["disposition"] == ASKED else "")
                                     + ", and its handler ran all the same")
            rows.append(row)
        return rows


class _Handle:
    def abort(self) -> None:
        """Nothing runs in the background: the request is over when ``start`` returns."""


class SyncTransport:
    """The transport of the bench (``send(request, session) -> events``) for the engine, which starts a request and is
    told its events: here, at once."""

    def __init__(self, inner: Any, session: Any) -> None:
        self._inner, self._session = inner, session

    def start(self, request, parser, on_event):
        for event in self._inner.send(request, self._session):
            on_event(event)
            if isinstance(event, (TurnComplete, StreamFailure)):
                break
        return _Handle()


class _Checkpoint:
    def begin(self, call=None) -> None:
        """The bench undoes nothing."""

    def commit(self) -> Sequence[str]:
        return ()


class _Listener:
    """The user of the chat: answers each card as the case says, and notes it."""

    def __init__(self, played: Played, policy: PermissionPolicy, executor: ToolExecutor, answers: Answers) -> None:
        self._played, self._policy, self._executor, self._answers = played, policy, executor, answers

    def on_text(self, text: str) -> None:
        self._played.text.append(text)

    def on_tool_start(self, call: ToolCallPart) -> None:
        self._played.started.add(id(call))

    def on_tool_end(self, call: ToolCallPart, result: Any) -> None:
        """Nothing to note: the result is in the conversation."""

    def on_finished(self, outcome: ChatOutcome) -> None:
        self._played.outcome = outcome

    def _offers(self, call: ToolCallPart) -> List[str]:
        """The answers the card has beyond Yes and No (``UiController._card_options``): the rest of the request, this
        conversation, never ask again, as ``PermissionPolicy.answers_offered`` says; none for the loading of a connector
        (yes or no, the engine keeps it once loaded), code, the settings, Propose."""
        spec = self._executor.spec(call.name)
        if connector_gate(call) is not None or spec is None:
            return []
        return list(self._policy.answers_offered(spec, call.arguments))

    def confirm(self, call: ToolCallPart) -> bool:
        offers = self._offers(call)
        answer = self._answers.next(call)
        if answer in ("rest", "conversation", "always") and answer not in offers:
            self._played.problems.append(
                f"the case answered {answer!r} to {call.name}, but its card does not offer it (offers {offers})")
            answer = "yes"
        if answer == "conversation":
            self._policy.grant(call.name, call.arguments)
        elif answer == "rest":
            self._policy.allow_rest(call.name, call.arguments)
        elif answer == "always":
            self._policy.standing = frozenset(self._policy.standing | {standing_key(call.name, call.arguments)})
        self._played.questions[id(call)] = {"answer": answer, "offers_conversation": "conversation" in offers,
                                            "offers": offers, "grouped": 0}
        return answer != "no"

    def confirm_each(self, calls: Sequence[ToolCallPart]) -> Dict[int, bool]:
        """One tick per action when a turn asks for several: Yes or No each, nothing beyond."""
        result = {}
        for index, call in enumerate(calls):
            answer = self._answers.next(call)
            if answer in ("rest", "conversation", "always"):
                self._played.problems.append(f"the case answered {answer!r} to {call.name}, but a card of several "
                                             "actions offers Yes or No only")
                answer = "yes"
            self._played.questions[id(call)] = {"answer": answer, "offers_conversation": False, "offers": [],
                                                "grouped": len(calls)}
            result[index] = answer == "yes"
        return result


def play(session: Any, executor: ToolExecutor, policy: PermissionPolicy, transport: Any, prompt: str,
         context: str, answers: Answers, calls: List[ToolCallPart], live: bool = False,
         preload: Sequence[str] = (), preloader: Any = None, auto_offer=None, respond_system=None,
         layer_names=None) -> Played:
    """Run one request through the real chat engine, noting every call, question and refusal.

    ``transport``: ``send(request, session) -> events``. ``calls``: the list ``record_calls`` fills for this session
    (made before the handlers, which may read it)."""
    played = Played(calls=calls)
    refused = executor.refused

    def noting_refused(call, policy_=None):
        result = refused(call, policy_)
        played.refused[id(call)] = result.content
        return result
    executor.refused = noting_refused  # the text the model is told of a call the policy did not let run
    listener = _Listener(played, policy, executor, answers)
    engine = ChatEngine(session, executor, SyncTransport(transport, session), listener, _Checkpoint(),
                        policy=policy, delay=(lambda seconds, step: (time.sleep(seconds), step())) if live
                        else (lambda seconds, step: step()), preloader=preloader, auto_offer=auto_offer,
                        respond_system=respond_system, layer_names=layer_names)
    engine.send(prompt, context, preload=preload)
    if played.outcome is None:
        played.problems.append("the request did not end")
    return played


def record_calls(session: Any, calls: List[ToolCallPart]) -> None:
    """Record both explicit slash loads and the calls made by the model."""
    accept = session.accept_turn
    request_tool = session.request_tool

    def accepting(turn):
        decision = accept(turn)
        calls.extend(decision.calls)
        return decision

    def requesting(name, arguments):
        call = request_tool(name, arguments)
        calls.append(call)
        return call

    session.accept_turn = accepting
    session.request_tool = requesting


def outcome_problem(played: Played) -> str:
    """Why the request did not end as one that is done, "" when it did."""
    outcome = played.outcome
    if outcome is None or outcome.status == OUTCOME_DONE:
        return ""
    return outcome.error.message if outcome.error else (outcome.reason or outcome.status)


# --- what a case expects ------------------------------------------------------------------------------------------

def _entry_matches(entry: Mapping[str, Any], row: Mapping[str, Any], matches: Callable, by_ref: Mapping[str, str]) -> bool:
    if entry.get("tool") != row["tool"]:
        return False
    if "args" in entry and not matches(entry["args"], row["arguments"], by_ref):
        return False
    if "text" in entry and not matches(entry["text"], row.get("text", ""), by_ref):
        return False
    return all(entry[key] == row.get(key) for key in ("answer", "offers_conversation", "offers", "grouped") if key in entry)


def _describe(row: Mapping[str, Any]) -> str:
    detail = json.dumps(row["arguments"], ensure_ascii=False)
    return f"{row['tool']}({detail[:100]})"


def check_permissions(wanted: Mapping[str, Sequence[Mapping[str, Any]]], rows: Sequence[Mapping[str, Any]],
                      matches: Callable, by_ref: Mapping[str, str]) -> str:
    """"" when what happened to the calls is what the case expects, otherwise why not.

    Each entry of ``wanted`` (``ran_alone``, ``asked``, ``refused``) names a tool, and may say the arguments it is
    called with (``args``, as the other cases: ``contains``, ``any_of``...), for ``refused`` the text the model got
    (``text``), for ``asked`` what the card offered (``offers_conversation``) and what the user answered (``answer``).
    An entry is met by one call, and a call of a tool that changes something is met by one entry: what nobody listed
    is a failure too, so that a call that goes from asked to alone is seen."""
    unknown = set(wanted) - set(PERMISSION_KEYS)
    if unknown:
        return f"permissions: unknown key {sorted(unknown)} (known: {list(PERMISSION_KEYS)})"
    problems: List[str] = []
    claimed: Set[int] = set()
    for disposition in CLASSES:
        for entry in wanted.get(disposition, ()):
            found = next((index for index, row in enumerate(rows)
                          if index not in claimed and row["disposition"] == disposition
                          and _entry_matches(entry, row, matches, by_ref)), None)
            if found is not None:
                claimed.add(found)
                continue
            same_tool = [f"{row['disposition']}: {_describe(row)}" for row in rows if row["tool"] == entry.get("tool")]
            problems.append(f"expected {entry.get('tool')} {disposition}"
                            + (f" with {json.dumps({k: v for k, v in entry.items() if k != 'tool'}, ensure_ascii=False)}"
                               if len(entry) > 1 else "")
                            + (f", got {'; '.join(same_tool)}" if same_tool else ", the model did not call it"))
    for index, row in enumerate(rows):
        if index not in claimed and not row["quiet"]:
            detail = f" ({row['text'][:80]})" if row.get("text") else ""
            problems.append(f"not expected: {_describe(row)} was {row['disposition']}{detail}")
    return "; ".join(problems)


def summary_of(rows: Sequence[Mapping[str, Any]]) -> Dict[str, List[str]]:
    """What the bench prints and ``--json`` keeps of a request: the tools, by what became of them."""
    found: Dict[str, List[str]] = {RAN_ALONE: [], ASKED: [], REFUSED: []}
    for row in rows:
        if row["quiet"] or row["disposition"] not in found:
            continue
        label = row["tool"]
        if row["disposition"] == ASKED:
            label += f" ({row['answer']})"
        found[row["disposition"]].append(label)
    return found


# --- the tools the simulated project lacks, to cover them -----------------------------------------------------------

def extra_handlers(project: Any, calls: Sequence[ToolCallPart], tools: Sequence[Any], prompt: str) -> Dict[str, Any]:
    """Handlers for tools of the chat that the simulated project has none for: what the window and the recipes of the
    plugin answer, in the shape they answer it. ``setdefault`` them: a handler of the project wins."""
    by_name = {tool.name: tool for tool in tools}
    project.__dict__.setdefault("recipes", [])  # the recipes kept in the project, as the chat keeps them

    def save_recipe(args):
        try:
            project.recipes = recipe_book.saved(project.recipes, args.get("name", ""), prompt,
                                                recipe_book.steps_of(
                                                    [(call.name, call.arguments, False, call.name) for call in calls],
                                                    by_name))
        except recipe_book.RecipeError as exc:
            raise ToolFailure(str(exc)) from None
        name = " ".join(str(args.get("name", "")).split()).casefold()
        found = next(item for item in project.recipes if item["name"].casefold() == name)
        return {"recipe": recipe_book.summary([found])[0], "recipes": recipe_book.summary(project.recipes)}

    def remove_recipe(args):
        try:
            project.recipes = recipe_book.without(project.recipes, str(args.get("recipe_id", "")))
        except recipe_book.RecipeError as exc:
            raise ToolFailure(str(exc)) from None
        return {"recipes": recipe_book.summary(project.recipes)}

    def run_recipe(args):
        # As the chat answers: the recipe runs as a turn of its own once the request ends, never in the request.
        found = recipe_book.find(project.recipes, str(args.get("recipe_id", "")))
        if found is None:
            raise ToolFailure(f"there is no recipe {args.get('recipe_id', '')!r} in this project. Its recipes: "
                              f"{json.dumps(recipe_book.summary(project.recipes), ensure_ascii=False)}")
        return {"scheduled": True, "recipe": found["name"], "steps": len(found["steps"]),
                "note": "It runs as a turn of its own once this request ends, without you; its steps ask the user as a "
                        "run from the panel does. Do not call them yourself."}

    def flash_features(args):
        name, _layer = project._layer(args["layer"])
        return {"layer": name, "flashed": 3, "expression": args["expression"]}

    def set_active_layer(args):
        name, _layer = project._layer(args["layer"])
        return {"layer": name, "active": True, "revealed": args.get("reveal", True)}

    def show_message(args):
        return {"shown": True, "level": args.get("level", "info")}

    def local_copy(args):
        name, layer = project._layer(args["layer"])
        return {"layer_name": name, "source": "a file in the temporary folder of QGIS", "feature_count": layer.get(
            "count", 0), "size": "12.4 MB"}

    def open_layout(args):
        return {"layout": args["name"], "opened": True}

    def preview_atlas(args):
        return {"layout": args["layout"], "action": args.get("action", "next"), "feature": 2, "of": 586,
                "preview": args.get("preview", True)}

    def list_database_tables(args):
        return {"connection": args["connection"], "tables": [
            {"schema": "public", "table": "communes", "geometry_column": "geom", "geometry_type": "MultiPolygon",
             "rows": 586, "comment": ""}], "truncated": False}

    def add_database_table(args):
        shown = args.get("name") or args["table"]
        return {"layer_id": f"{args['table']}_pg", "name": shown, "layer_kind": "vector", "provider_type": "postgres",
                "crs_authid": "EPSG:2154", "feature_count": 586, "geometry_type": "MultiPolygon"}

    return {"open_layout": open_layout, "preview_atlas": preview_atlas, "list_database_tables": list_database_tables, "add_database_table": add_database_table,
            "save_recipe": save_recipe, "remove_recipe": remove_recipe, "run_recipe": run_recipe,
            "flash_features": flash_features,
            "set_active_layer": set_active_layer, "show_message": show_message, "local_copy": local_copy}


def posture_of(case: Mapping[str, Any], default: str = "") -> str:
    """The mode a case is played in: its own, else ``default`` (the ``--mode`` of the run); "" for neither."""
    value = case.get("mode") or default
    if value and value not in POSTURES:
        raise ValueError(f"mode {value!r}: one of {POSTURES}")
    return value or ""


def expand_modes(cases: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """A case with ``modes`` (a list) is one case per mode, ``<id>@<mode>``. Its ``permissions`` may be one set for
    every mode, or ``{"respond": {...}, "act": {...}}`` a set by mode."""
    found: List[Dict[str, Any]] = []
    for case in cases:
        if "modes" not in case:
            found.append(dict(case))
            continue
        for mode in case["modes"]:
            clone = {key: value for key, value in case.items() if key != "modes"}
            clone.update(id=f"{case['id']}@{mode}", mode=mode, base_id=case["id"])
            permissions = case.get("permissions")
            if isinstance(permissions, dict) and permissions and set(permissions) <= set(POSTURES):
                clone["permissions"] = permissions.get(mode, {})
            found.append(clone)
    return found
