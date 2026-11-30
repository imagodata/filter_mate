# -*- coding: utf-8 -*-
"""The answers of a card beyond Yes and No (2026-11-30): "the rest of this request", "this conversation", "never ask
again". By mode, by answer, by class of tool: what each covers, what it never covers (code, the settings of FilterMate,
the connectors, a protected layer, a tool turned to Never or Always ask), what Propose offers (nothing), what ends
each one (the next request, a new conversation, another mode), and that nothing of it reaches recipes or the MCP server."""
import importlib.util
import pathlib

import pytest

from core.agent.messages import ToolCallPart
from core.agent.permissions import (
    ANSWER_ALWAYS, ANSWER_CONVERSATION, ANSWER_REST, ASK, KEY_BOUND_TOOLS, PROTECTED, RUN, TURNED_OFF, PermissionPolicy,
    clean_standing, standing_key,
)
from core.agent.postures import ACT, AUTO, PROPOSE, posture_level
from core.agent.tool_catalog import chat_tools
from core.agent.tool_executor import ToolExecutor

pytestmark = pytest.mark.unit

_modes = importlib.util.spec_from_file_location("fm_modes_matrix", pathlib.Path(__file__).parent / "test_permissions_modes.py")
modes = importlib.util.module_from_spec(_modes)
_modes.loader.exec_module(modes)
CALLS, EXPECTED, MODE_ORDER = modes.CALLS, modes.EXPECTED, modes.MODES

HOST = "https://data.example.org/files/a.gpkg"


def policy_for(posture, **kwargs):
    return modes.policy_for(posture, **kwargs)


def verdict(policy, label):
    name, arguments = CALLS[label]
    return policy.verdict(modes.spec(name), arguments)


def asked_in_act():
    return [label for label in CALLS if EXPECTED[label][MODE_ORDER.index(ACT)] == ASK]


# --- what a card offers ---------------------------------------------------------------------------------------------------

OFFERED = {
    "export": (ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS), "removal": (ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS),
    "layout export": (ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS),
    "b: local copy": (ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS),
    "b: local file": (ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS),
    "b: https file": (ANSWER_REST, ANSWER_CONVERSATION),  # an address: never a durable yes (a redirection leads anywhere)
    "b: osm, source off": (ANSWER_REST, ANSWER_CONVERSATION, ANSWER_ALWAYS),
    "deletion": (ANSWER_REST, ANSWER_CONVERSATION),  # features lost for good once saved, a name of layer is no identity
    "c: connector tool": (ANSWER_CONVERSATION,),
    "c: connector load": (), "d: python": (), "d: chart code": (), "settings": (), "settings profile": (),
    "agent options": (),
}


@pytest.mark.parametrize("label", sorted(OFFERED))
def test_what_a_card_offers_in_act(label):
    name, arguments = CALLS[label]
    assert policy_for(ACT).answers_offered(modes.spec(name), arguments) == OFFERED[label]


@pytest.mark.parametrize("label", sorted(CALLS))
def test_propose_offers_nothing_it_exists_to_show_everything(label):
    name, arguments = CALLS[label]
    assert policy_for(PROPOSE).answers_offered(modes.spec(name), arguments) == ()


def test_never_ask_again_is_offered_for_the_files_of_this_computer_and_never_for_an_address():
    policy = policy_for(ACT)
    spec = modes.spec("add_layer")
    assert ANSWER_ALWAYS in policy.answers_offered(spec, {"source": "/data/a.gpkg"})
    for source in (HOST, "https://example.org:8443/x.gpkg", "https://[::1/x.gpkg", "https://data.geopf.fr/x.gpkg"):
        assert ANSWER_ALWAYS not in policy.answers_offered(spec, {"source": source}), source
        assert standing_key("add_layer", {"source": source}) == ""


def test_the_profile_of_the_settings_is_asked_like_the_settings():
    policy = policy_for(ACT)
    spec = modes.spec("export_settings_profile")
    assert policy.answers_offered(spec, {"name": "team"}) == (ANSWER_CONVERSATION,)
    policy.allow_rest("export_layers", {"layers": ["A"]})
    policy.standing = frozenset({"export_settings_profile"})
    assert policy.verdict(spec, {"name": "team"}) == ASK


def test_a_tool_turned_to_always_ask_offers_nothing():
    policy = policy_for(ACT, rules={"remove_layers": "ask"})
    assert policy.answers_offered(modes.spec("remove_layers"), {"layers": ["A"]}) == ()


# --- the rest of this request ---------------------------------------------------------------------------------------------

def test_the_rest_covers_what_can_be_allowed_and_nothing_else():
    """After a yes to the rest on any card, every other question of the request that can be allowed is a yes."""
    for label in asked_in_act():
        policy = policy_for(ACT)
        policy.allow_rest("export_layers", {"layers": ["Parcels"]})
        name, arguments = CALLS[label]
        excluded = name in KEY_BOUND_TOOLS or ANSWER_REST not in policy.answers_offered(modes.spec(name), arguments)
        assert verdict(policy, label) == (ASK if excluded else RUN), label


def test_the_rest_never_covers_code_the_settings_or_a_connector():
    policy = policy_for(ACT)
    policy.allow_rest("export_layers", {"layers": ["Parcels"]})
    for label in ("d: python", "d: chart code", "settings", "settings profile", "agent options", "c: connector tool",
                  "c: connector load"):
        assert verdict(policy, label) == ASK, label


def test_the_rest_for_an_address_or_a_layer_is_for_that_one_only():
    policy = policy_for(ACT)
    other, local = {"source": "https://evil.example/x.gpkg"}, {"source": "/data/a.gpkg"}
    policy.allow_rest("add_layer", {"source": HOST})
    spec = modes.spec("add_layer")
    assert policy.verdict(spec, {"source": HOST}) == RUN
    assert policy.verdict(spec, {"source": "https://data.example.org/files/b.gpkg"}) == RUN  # the same host
    assert policy.verdict(spec, other) == ASK and policy.verdict(spec, local) == ASK
    delete = modes.spec("delete_features")
    policy.allow_rest("delete_features", {"layer": "Parcels", "expression": "1"})
    assert policy.verdict(delete, {"layer": "Parcels", "expression": "x"}) == RUN
    assert policy.verdict(delete, {"layer": "Roads", "expression": "x"}) == ASK


def test_the_rest_ends_with_its_request_but_not_with_a_continue():
    policy = policy_for(ACT)
    policy.allow_rest("export_layers", {"layers": ["Parcels"]})
    policy.begin_request(continues=True)  # Continue, Send it again: the same request goes on
    assert verdict(policy, "removal") == RUN
    policy.begin_request(continues=False)  # the next request asks again
    assert verdict(policy, "removal") == ASK and not policy.rest


@pytest.mark.parametrize("end", ("forget", "another mode", "another level"))
def test_the_rest_ends_with_the_conversation_or_a_change_of_mode(end):
    policy = policy_for(ACT)
    policy.allow_rest("export_layers", {"layers": ["Parcels"]})
    if end == "forget":
        policy.forget()
    elif end == "another mode":
        policy.set_posture(AUTO)
        policy.set_posture(ACT)
    else:
        policy.set_level("careful")
        policy.set_level(posture_level(ACT))
    assert verdict(policy, "removal") == ASK


def test_the_rest_given_in_act_does_nothing_in_propose():
    policy = policy_for(ACT)
    policy.allow_rest("export_layers", {"layers": ["Parcels"]})
    policy.set_posture(PROPOSE)  # a request in Propose: every change is shown
    policy.set_level(posture_level(PROPOSE))
    assert all(verdict(policy, label) != RUN or EXPECTED[label][MODE_ORDER.index(PROPOSE)] == RUN for label in CALLS)


def test_the_rest_does_not_change_the_mode():
    policy = policy_for(ACT)
    policy.allow_rest("export_layers", {"layers": ["Parcels"]})
    assert policy.posture == ACT and policy.level == posture_level(ACT)


# --- never ask again ------------------------------------------------------------------------------------------------------

def test_a_standing_tool_runs_in_every_conversation_and_only_that_tool():
    policy = policy_for(ACT)
    policy.standing = frozenset({"remove_layers"})
    assert verdict(policy, "removal") == RUN and verdict(policy, "export") == ASK
    policy.forget()  # a new conversation, another project: a standing answer stays
    policy.begin_request(continues=False)
    assert verdict(policy, "removal") == RUN


def test_the_files_of_this_computer_are_a_standing_entry_and_an_address_never_is():
    policy = policy_for(ACT)
    spec = modes.spec("add_layer")
    policy.standing = frozenset({"add_layer@local"})
    assert policy.verdict(spec, {"source": "/data/x.gpkg"}) == RUN
    for source in (HOST, "https://data.geopf.fr:8443/x.gpkg"):
        assert policy.verdict(spec, {"source": source}) == ASK, source
    # An entry written by hand for a host is not read: a host is where a redirection of its server leads.
    policy.standing = frozenset({"add_layer@data.example.org"})
    assert policy.verdict(spec, {"source": HOST}) == ASK


def test_standing_for_every_call_of_the_table_runs_what_can_be_but_never_code_settings_connectors_or_deletions():
    for label in asked_in_act():
        name, arguments = CALLS[label]
        policy = policy_for(ACT)
        key = standing_key(name, arguments)
        policy.standing = frozenset({key}) if key else frozenset()
        assert verdict(policy, label) == (RUN if key else ASK), label
    for name in ("run_pyqgis", "run_chart_code", "change_settings", "apply_settings_profile", "turn_on_agent_options",
                 "delete_features", "mcp_osm__query", "connector-osm_mcp"):
        assert standing_key(name) == "", name


def test_standing_does_nothing_in_propose_where_everything_is_shown():
    policy = policy_for(PROPOSE)
    policy.standing = frozenset({"remove_layers", "export_layers", "add_layer@local"})
    for label in CALLS:
        assert verdict(policy, label) == EXPECTED[label][MODE_ORDER.index(PROPOSE)], label


def test_what_is_turned_to_never_or_always_ask_is_not_overridden_by_either_answer():
    for rule, expected in (("never", TURNED_OFF), ("ask", ASK)):
        policy = policy_for(ACT, rules={"remove_layers": rule})
        policy.allow_rest("export_layers", {"layers": ["Parcels"]})
        policy.standing = frozenset({"remove_layers"})
        assert verdict(policy, "removal") == expected, rule


def test_a_protected_layer_is_refused_whatever_was_allowed():
    class Protector:
        def name_of(self, reference):
            return reference if reference == "Parcels" else None

        def names(self):
            return ["Parcels"]

        def favorite_layers(self, favorite_id):
            return []

        def theme_layers(self, name):
            return []

        def layers_joining(self, references):
            return []

    policy = policy_for(ACT)
    policy.protector = Protector()
    policy.allow_rest("export_layers", {"layers": ["Parcels"]})
    policy.standing = frozenset({"remove_layers"})
    executor = ToolExecutor(chat_tools(), {})
    assert executor.verdict(ToolCallPart("1", "remove_layers", {"layers": ["Parcels"]}), policy) == PROTECTED
    assert executor.verdict(ToolCallPart("2", "remove_layers", {"layers": ["Roads"]}), policy) == RUN


# --- what never receives them ----------------------------------------------------------------------------------------------

def test_a_policy_made_for_a_recipe_or_the_mcp_server_has_neither():
    policy = PermissionPolicy("standard")
    assert not policy.rest and policy.standing == frozenset()
    assert policy.verdict(modes.spec("remove_layers"), {"layers": ["A"]}) == ASK


def test_recipes_and_the_mcp_bridge_never_read_the_chat_s_answers():
    root = pathlib.Path(__file__).resolve().parents[3]
    bridge = (root / "ui/controllers/agent_mcp_bridge.py").read_text(encoding="utf-8")
    assert "standing" not in bridge and "allow_rest" not in bridge
    controller = (root / "ui/controllers/agent_chat_controller.py").read_text(encoding="utf-8")
    recipe = controller[controller.index("policy = PermissionPolicy(STANDARD if level == AUTONOMOUS else level"):]
    recipe = recipe[:recipe.index("title = (")]
    assert "standing" not in recipe and "allow_rest" not in recipe


# --- what the settings keep ---------------------------------------------------------------------------------------------

def test_the_entries_the_settings_keep_are_cleaned():
    kept = clean_standing(["remove_layers", "add_layer@local", "add_layer@data.gouv.fr", "add_layer@x.org:8443",
                           "add_layer", "run_pyqgis", "delete_features", "mcp_x_y", "add_layer@a b", "ask_user",
                           "add_layer@https://x/y", 5, "remove_layers", "change_settings", "export_settings_profile"])
    assert kept == ["remove_layers", "add_layer@local"]
    assert clean_standing("remove_layers") == [] and clean_standing(None) == []


def test_the_key_of_a_call():
    assert standing_key("add_layer", {"source": "/home/u/a.gpkg"}) == "add_layer@local"
    assert standing_key("add_layer", ["not", "a", "dict"]) == "add_layer@local"  # never raises
    assert standing_key("remove_layers") == "remove_layers"


def test_the_rest_does_not_cover_what_was_refused_in_the_request():
    """A No is for the call; the rest allowed on another card, before or after, leaves it asked. The next request
    starts clean, and a yes with the rest on the card of the refused call itself takes the No back."""
    policy = policy_for(ACT)
    policy.refuse("remove_layers", {"layers": ["Parcels"]})
    policy.allow_rest("export_layers", {"layers": ["Parcels"]})
    assert verdict(policy, "removal") == ASK
    assert policy.verdict(modes.spec("export_layers"), {"layers": ["Parcels"]}) == RUN
    policy.allow_rest("remove_layers", {"layers": ["Parcels"]})
    assert verdict(policy, "removal") == RUN
    policy.refuse("remove_layers", {"layers": ["Parcels"]})
    policy.begin_request()
    policy.allow_rest("export_layers", {"layers": ["Parcels"]})
    assert verdict(policy, "removal") == RUN
