# -*- coding: utf-8 -*-
"""The options of the agent the user or the agent turns on or off: sources, MCP server, model."""
import pytest

from core.agent.agent_options import PROVIDER, Change, apply_change, options_view, plan_off, plan_on
from core.agent.open_data import (
    KIND_DATABASE, KIND_DATAGOUV, KIND_ELEVATION, KIND_GEOCODER, KIND_POPULATION, KIND_STAC, KIND_WFS, KIND_XYZ)
from core.agent.sources import KIND_MCP, Source, source_group

pytestmark = pytest.mark.unit

SOURCES = [Source("datagouv", "data.gouv.fr", KIND_DATAGOUV, "x"), Source("osm_tiles", "OSM", KIND_XYZ, "x"),
           Source("mcp_osm", "OSM (MCP)", KIND_MCP, "x"), Source("nominatim", "Nominatim", KIND_GEOCODER, "x")]


@pytest.mark.parametrize("kind, group", [
    (KIND_DATAGOUV, "open_data"), (KIND_WFS, "open_data"), (KIND_STAC, "imagery"), (KIND_ELEVATION, "imagery"),
    (KIND_POPULATION, "imagery"), (KIND_XYZ, "basemaps"), (KIND_GEOCODER, "places"), (KIND_DATABASE, "databases"),
    (KIND_MCP, "connectors")])
def test_groups_follow_the_sources_tab(kind, group):
    assert source_group(Source("s", "S", kind, "x")) == group


def test_options_view():
    view = options_view(SOURCES, ("datagouv",), False)
    assert view["provider"] == "FilterMate Cloud" and view["providers"] == ["FilterMate Cloud"]
    assert view["sources"][0] == {"id": "datagouv", "title": "data.gouv.fr", "group": "open_data", "on": True,
                                  'kind': KIND_DATAGOUV, 'origin': 'user', 'description': ''}
    assert view["mcp_server"] is False


def test_disabled_bundled_sources_explain_coverage_without_exposing_endpoints_or_enabling_them():
    from core.agent.sources import all_sources
    sources = all_sources(())
    view = options_view(sources, (), False)
    rows = {row['id']: row for row in view['sources']}
    assert rows['ign_wfs']['on'] is False and rows['ign_wfs']['kind'] == KIND_WFS
    assert 'France' in rows['ign_wfs']['description'] and rows['ign_wfs']['origin'] == 'official'
    assert all('address' not in row for row in rows.values())
    assert not any(row['on'] for row in rows.values())


def test_custom_source_notes_and_database_connection_details_remain_local():
    source = Source('private', 'Company data', KIND_DATABASE, 'postgres://user:secret@host/db',
                    note='private note with a credential')
    view = options_view([source], (), False)
    assert view['sources'][0]['description'] == ''
    assert 'secret' not in str(view) and 'private note' not in str(view)


def test_off_lists_what_was_on():
    change, answer = plan_off(SOURCES, ("datagouv", "osm_tiles"), ["datagouv", "mcp_osm"], None)
    assert change.sources_off == ("datagouv",) and answer == {"turned_off": ["datagouv"], "already": ["mcp_osm"]}


def test_already_on_is_not_asked():
    change, answer = plan_on(SOURCES, ("datagouv",), ["datagouv", "mcp_osm"], None, "")
    assert change.sources_on == ("mcp_osm",) and answer["already"] == ["datagouv"]
    nothing, _ = plan_on(SOURCES, ("datagouv",), ["datagouv"], None, "")
    assert nothing == Change()


def test_unknown_source_is_refused():
    with pytest.raises(ValueError, match="gone"):
        plan_off(SOURCES, (), ["gone"], None)
    with pytest.raises(ValueError, match="gone"):
        plan_on(SOURCES, (), ["gone"], None, "")


def test_filtermate_cloud_is_the_only_provider():
    """The schema of the tool still has ``provider``: another one is refused, the Cloud is on already."""
    with pytest.raises(ValueError, match="openai · gpt-x"):
        plan_on(SOURCES, (), [], None, "openai · gpt-x")
    change, answer = plan_on(SOURCES, (), [], None, PROVIDER)
    assert change == Change() and answer["already"] == [PROVIDER]


def test_the_mcp_server_way_is_checked():
    with pytest.raises(ValueError):
        plan_off(SOURCES, (), [], True)
    change, _ = plan_on(SOURCES, (), [], True, "")
    assert change.mcp_server is True


def test_apply_change_keeps_the_order():
    assert apply_change(("a", "b", "c"), Change(sources_on=("d", "a"), sources_off=("b",))) == ("a", "c", "d")


# --- the tools of the chat ------------------------------------------------------------------------------------------

NAMES = ("agent_options", "turn_off_agent_options", "turn_on_agent_options")


def test_the_tools_are_in_the_chat_with_a_summary_and_come_with_configuration():
    from core.agent import skills
    from core.agent.families import bringing
    from core.agent.tool_catalog import chat_tools
    tools = {tool.name: tool for tool in chat_tools()}
    assert all(name in tools and tools[name].summary for name in NAMES)
    held = bringing(chat_tools(), skills.SKILLS.values())
    assert all("configuration" in held.get(name, []) for name in NAMES)


@pytest.mark.parametrize("level", ["advisor", "standard", "autonomous"])
def test_turning_on_is_asked_at_every_level_turning_off_is_not(level):
    from core.agent.permissions import ASK, READ, LOCAL, PROJECT, PermissionPolicy, risk_of
    from core.agent.tool_catalog import chat_tools
    tools = {tool.name: tool for tool in chat_tools()}
    assert (risk_of(tools["agent_options"]), risk_of(tools["turn_off_agent_options"]),
            risk_of(tools["turn_on_agent_options"])) == (READ, PROJECT, LOCAL)
    policy = PermissionPolicy(level)
    assert policy.verdict(tools["turn_on_agent_options"], {"sources": ["datagouv"]}) == ASK
    if level != "advisor":
        assert policy.verdict(tools["turn_off_agent_options"], {"sources": ["datagouv"]}) != ASK


def test_turning_off_follows_the_other_settings_of_the_project_at_every_level():
    """Audit 2026-11-18: the catalog said "without a question", but the careful level asks and the advisor refuses,
    as for set_layer_options (class project): narrowing what the agent reaches is a change of the project like them,
    and nothing leaves QGIS by it. The skill words it "without a question unless the level asks for every change"."""
    from core.agent.permissions import ASK, REFUSE, RUN, PermissionPolicy
    from core.agent.tool_catalog import chat_tools
    tools = {tool.name: tool for tool in chat_tools()}
    off, same_class = tools["turn_off_agent_options"], tools["set_layer_options"]
    verdicts = {}
    for level in ("advisor", "careful", "standard", "autonomous"):
        policy = PermissionPolicy(level)
        verdicts[level] = policy.verdict(off, {"sources": ["datagouv"]})
        assert verdicts[level] == policy.verdict(same_class, {"layers": [{"layer": "a"}]}), level
    assert verdicts == {"advisor": REFUSE, "careful": ASK, "standard": RUN, "autonomous": RUN}


def test_allowed_always_still_asks_to_turn_on():
    """Turning on widens what the agent reaches: asked at every level, whatever the Tools tab says."""
    from core.agent.permissions import ASK, PermissionPolicy
    from core.agent.tool_catalog import chat_tools
    turn_on = next(tool for tool in chat_tools() if tool.name == "turn_on_agent_options")
    policy = PermissionPolicy("autonomous")
    policy.rules = {"turn_on_agent_options": "allow"}
    assert policy.verdict(turn_on, {"mcp_server": True}) == ASK
