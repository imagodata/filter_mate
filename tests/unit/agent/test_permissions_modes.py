# -*- coding: utf-8 -*-
"""The four modes of the chat on one axis (5.1.4): what runs alone, what is asked, what is refused, by mode and by
class of call: (a) the data of a source the user enabled, (b) any other address, (c) a connector, (d) code; and the
rules of the Tools tab, the yes for the conversation and the protected layers over them."""
import pytest

from core.agent.messages import ToolCallPart
from core.agent.permissions import (
    ASK, CODE_TOOLS, NETWORK_TOOLS, PROTECTED, REFUSE, RUN, SETTINGS_TOOLS, SOURCE_KINDS, TURNED_OFF, PermissionPolicy,
)
from core.agent.postures import ACT, AUTO, POSTURES, PROPOSE, RESPOND, posture_level
from core.agent.tool_catalog import ToolSpec, chat_tools
from core.agent.tool_executor import ToolExecutor

pytestmark = pytest.mark.unit

TOOLS = {tool.name: tool for tool in chat_tools()}
CONNECTOR_TOOL = ToolSpec("mcp_osm__query", "[External connector OSM] A query.", {"type": "object"},
                          open_world=True)
CONNECTOR_LOAD = ToolSpec("connector-osm_mcp", "Connect an external connector.", open_world=True)
# What the chat enables (ui/controllers/agent_chat_controller.tools_and_handlers): names in lower case, with a kind.
ENABLED = {"overpass_fr": "overpass", "osm_tiles": "xyz", "ign_wfs": "wfs", "copernicus_dem": "elevation",
           "meta_population": "population", "db_parcels_a1b2c3": "database"}
# The hosts of the sources of data ticked (ign_wfs: https://data.geopf.fr/wfs/ows), where add_layer reads alone.
HOSTS = frozenset({("data.geopf.fr", None)})


def spec(name):
    return CONNECTOR_TOOL if name == CONNECTOR_TOOL.name else CONNECTOR_LOAD if name == CONNECTOR_LOAD.name \
        else TOOLS[name]


def policy_for(posture, rules=None, sources=ENABLED, hosts=HOSTS):
    """The policy of the chat as _on_send sets it: the level of the mode, the mode, the rules, the sources."""
    policy = PermissionPolicy(posture_level(posture), rules=rules)
    policy.set_posture(posture)
    policy.sources = dict(sources) if sources is not None else None
    policy.hosts = frozenset(hosts) if sources is not None else frozenset()
    return policy


@pytest.mark.parametrize("name", ["propose_service_area", "propose_processing_chain", "propose_processing_map"])
def test_specific_reviews_inherit_the_processing_rule_until_configured(name):
    tool = spec(name)
    assert policy_for(PROPOSE).verdict(tool) == RUN
    restricted = policy_for(PROPOSE, rules={"propose_processing": "never"})
    assert not restricted.offers_tool(tool) and restricted.verdict(tool) == TURNED_OFF
    asks = policy_for(PROPOSE, rules={"propose_processing": "ask"})
    assert asks.offers_tool(tool) and asks.verdict(tool) == ASK
    enabled = policy_for(PROPOSE, rules={"propose_processing": "never", name: "allow"})
    assert enabled.offers_tool(tool) and enabled.verdict(tool) == RUN


# (label, tool, arguments): one call of each class.
CALLS = {
    "read": ("list_layers", {}),
    "view": ("zoom_to", {"layer": "Parcels"}),
    "project": ("apply_filter", {"layer_name": "Parcels", "expression": '"a" = 1'}),
    "buffer": ("update_features", {"layer": "Parcels"}),
    "export": ("export_layers", {"layers": ["Parcels"]}),
    "removal": ("remove_layers", {"layers": ["Parcels"]}),
    "deletion": ("delete_features", {"layer": "Parcels", "expression": '"a" = 1'}),
    "layout export": ("export_layout", {"layout": "Map"}),
    # (a) a source the user enabled
    "a: osm": ("add_osm_features", {"tags": ["building"], "platform": "overpass_fr"}),
    "a: osm by default": ("add_osm_features", {"tags": ["building"]}),
    "a: basemap": ("add_basemap", {"platform": "osm_tiles"}),
    "a: basemap, other case": ("add_basemap", {"platform": "OSM_Tiles"}),
    "a: service": ("add_service_layer", {"platform": "ign_wfs", "typename": "BDTOPO:commune"}),
    "a: elevation": ("add_elevation", {"platform": "copernicus_dem"}),
    "a: population": ("add_population", {"platform": "meta_population"}),
    "a: database": ("add_database_table", {"connection": "db_parcels_a1b2c3", "schema": "s", "table": "t"}),
    "a: file on the host of a source": ("add_layer", {"source": "https://data.geopf.fr/telechargement/parcels.gpkg"}),
    "a: file on the host, other case": ("add_layer", {"source": "https://DATA.geopf.fr:443/x.gpkg"}),
    # (b) an address no enabled source gives
    "b: https file": ("add_layer", {"source": "https://example.org/parcels.gpkg"}),
    "b: another host of the same domain": ("add_layer", {"source": "https://evil.geopf.fr/x.gpkg"}),
    "b: a host that only starts like one": ("add_layer", {"source": "https://data.geopf.fr.evil.example/x.gpkg"}),
    "b: the host as a user name": ("add_layer", {"source": "https://data.geopf.fr@evil.example/x.gpkg"}),
    "b: the host, another port": ("add_layer", {"source": "https://data.geopf.fr:8443/x.gpkg"}),
    "b: the host in clear": ("add_layer", {"source": "http://data.geopf.fr/x.gpkg"}),
    "b: local copy": ("local_copy", {"layer": "WFS parcels", "action": "copy"}),
    "b: local file": ("add_layer", {"source": "/data/parcels.gpkg"}),
    "b: osm, source off": ("add_osm_features", {"tags": ["building"], "platform": "overpass_de"}),
    "b: basemap, source off": ("add_basemap", {"platform": "esri_imagery"}),
    "b: basemap named as an osm server": ("add_basemap", {"platform": "overpass_fr"}),
    "b: service named as a basemap": ("add_service_layer", {"platform": "osm_tiles", "typename": "x"}),
    "b: database not ticked": ("add_database_table", {"connection": "db_other_ffffff", "schema": "s", "table": "t"}),
    "b: platform not a string": ("add_basemap", {"platform": ["osm_tiles"]}),
    # (c) connectors, (d) code, the settings of FilterMate
    "c: connector tool": (CONNECTOR_TOOL.name, {"q": "x"}),
    "c: connector load": (CONNECTOR_LOAD.name, {}),
    "d: python": ("run_pyqgis", {"code": "print(1)", "purpose": "x"}),
    "d: chart code": ("run_chart_code", {"code": "x", "chart_id": "c", "purpose": "x"}),
    "settings": ("change_settings", {"changes": [{"path": "APP.OPTIONS.X", "value": 1}]}),
    "settings, panel look": ("change_settings", {"changes": [{"path": "APP.DOCKWIDGET.THEME", "value": "dark"}]}),
    "settings profile": ("apply_settings_profile", {"profile": "x"}),
    "agent options": ("turn_on_agent_options", {"sources": ["osm_tiles"]}),
}

# What each mode does with each class, no rule, nothing allowed for the conversation, nothing protected.
# Auto asks an https address of a site that is not known; an address the tool refuses anyway is left to it.
EXPECTED = {
    #                                      Respond  Propose  Act    Auto
    "read":                               (RUN,    RUN,     RUN,   RUN),
    "view":                               (REFUSE, ASK,     RUN,   RUN),
    "project":                            (REFUSE, ASK,     RUN,   RUN),
    "buffer":                             (REFUSE, ASK,     RUN,   RUN),
    "export":                             (REFUSE, ASK,     ASK,   RUN),
    "removal":                            (REFUSE, ASK,     ASK,   RUN),
    "deletion":                           (REFUSE, ASK,     ASK,   RUN),
    "layout export":                      (REFUSE, ASK,     ASK,   RUN),
    "a: osm":                             (REFUSE, ASK,     RUN,   RUN),
    "a: osm by default":                  (REFUSE, ASK,     RUN,   RUN),
    "a: basemap":                         (REFUSE, ASK,     RUN,   RUN),
    "a: basemap, other case":             (REFUSE, ASK,     RUN,   RUN),
    "a: service":                         (REFUSE, ASK,     RUN,   RUN),
    "a: elevation":                       (REFUSE, ASK,     RUN,   RUN),
    "a: population":                      (REFUSE, ASK,     RUN,   RUN),
    "a: database":                        (REFUSE, ASK,     RUN,   RUN),
    "a: file on the host of a source":    (REFUSE, ASK,     RUN,   RUN),
    "a: file on the host, other case":    (REFUSE, ASK,     RUN,   RUN),
    "b: https file":                      (REFUSE, ASK,     ASK,   ASK),
    "b: another host of the same domain": (REFUSE, ASK,     ASK,   ASK),
    "b: a host that only starts like one": (REFUSE, ASK,    ASK,   ASK),
    "b: the host as a user name":         (REFUSE, ASK,     ASK,   RUN),
    "b: the host, another port":          (REFUSE, ASK,     ASK,   RUN),
    "b: the host in clear":               (REFUSE, ASK,     ASK,   RUN),
    "b: local copy":                      (REFUSE, ASK,     ASK,   RUN),
    "b: local file":                      (REFUSE, ASK,     ASK,   RUN),
    "b: osm, source off":                 (REFUSE, ASK,     ASK,   RUN),
    "b: basemap, source off":             (REFUSE, ASK,     ASK,   RUN),
    "b: basemap named as an osm server":  (REFUSE, ASK,     ASK,   RUN),
    "b: service named as a basemap":      (REFUSE, ASK,     ASK,   RUN),
    "b: database not ticked":             (REFUSE, ASK,     ASK,   RUN),
    "b: platform not a string":           (REFUSE, ASK,     ASK,   RUN),
    "c: connector tool":                  (REFUSE, ASK,     ASK,   ASK),
    "c: connector load":                  (ASK,    ASK,     ASK,   ASK),
    "d: python":                          (REFUSE, ASK,     ASK,   ASK),
    "d: chart code":                      (REFUSE, ASK,     ASK,   ASK),
    "settings":                           (REFUSE, ASK,     ASK,   ASK),
    "settings, panel look":               (REFUSE, ASK,     ASK,   ASK),
    "settings profile":                   (REFUSE, ASK,     ASK,   ASK),
    "agent options":                      (REFUSE, ASK,     ASK,   ASK),
}
MODES = (RESPOND, PROPOSE, ACT, AUTO)


def test_every_class_is_in_the_table():
    assert set(EXPECTED) == set(CALLS) and MODES == POSTURES


@pytest.mark.parametrize("label", sorted(CALLS))
@pytest.mark.parametrize("posture", MODES)
def test_what_each_mode_does_with_each_class(posture, label):
    name, arguments = CALLS[label]
    assert policy_for(posture).verdict(spec(name), arguments) == EXPECTED[label][MODES.index(posture)]


def test_every_network_tool_of_the_plugin_is_in_the_table():
    named = {CALLS[label][0] for label in CALLS if label.startswith(("a:", "b:"))}
    assert NETWORK_TOOLS <= named and set(SOURCE_KINDS) <= NETWORK_TOOLS
    assert not NETWORK_TOOLS & CODE_TOOLS


@pytest.mark.parametrize("label", ["a: osm", "a: basemap", "a: file on the host of a source", "a: database"])
def test_without_the_sources_of_the_chat_a_source_is_an_address_like_any_other(label):
    """A recipe is given no sources (None): what reaches outside is asked, in Act; in Auto too when the mode is not
    given (a recipe runs at the level, never in the mode)."""
    name, arguments = CALLS[label]
    assert policy_for(ACT, sources=None).verdict(spec(name), arguments) == ASK
    other_application = PermissionPolicy(posture_level(AUTO))  # a level without the mode nor the sources
    assert other_application.verdict(spec(name), arguments) == ASK
    recipe = PermissionPolicy(posture_level(ACT))  # agent_chat_controller.run_recipe
    assert recipe.verdict(spec(name), arguments) == ASK


def test_the_chat_without_any_source_enabled_asks_every_address():
    for label in ("a: osm", "a: file on the host of a source", "b: local copy"):
        name, arguments = CALLS[label]
        assert policy_for(ACT, sources={}, hosts=()).verdict(spec(name), arguments) == ASK, label


def test_ign_wfs_ticked_a_file_on_its_host_comes_alone_another_host_is_asked():
    """The audit of 2026-11-29: add_layer reads any https host once a source of data is ticked; Act lets it run alone
    only on the very host of a source ticked."""
    policy = policy_for(ACT, sources={"ign_wfs": "wfs"}, hosts={("data.geopf.fr", None)})
    assert policy.verdict(spec("add_layer"), {"source": "https://data.geopf.fr/wfs/parcels.gpkg"}) == RUN
    assert policy.verdict(spec("add_layer"), {"source": "https://www.data.gouv.fr/r/parcels.gpkg"}) == ASK
    assert policy.verdict(spec("add_layer"), {"source": "/home/user/parcels.gpkg"}) == ASK


def test_the_autonomous_level_alone_keeps_what_it_did():
    """Without the mode Auto (no posture, no sources: what another host would build), the level runs exports and
    removals alone and asks the network, as before 5.1.4. The MCP bridge no longer goes past standard anyway."""
    policy = PermissionPolicy(posture_level(AUTO))
    for label, verdict in (("export", RUN), ("removal", RUN), ("b: https file", ASK), ("c: connector tool", ASK),
                           ("d: python", ASK), ("settings", ASK)):
        name, arguments = CALLS[label]
        assert policy.verdict(spec(name), arguments) == verdict, label


@pytest.mark.parametrize("label", sorted(CALLS))
@pytest.mark.parametrize("posture", MODES)
def test_a_tool_turned_off_is_refused_in_every_mode(posture, label):
    name, arguments = CALLS[label]
    if name == CONNECTOR_LOAD.name:
        return  # "never" for a connector is unticking it in the Sources tab
    assert policy_for(posture, rules={name: "never"}).verdict(spec(name), arguments) == TURNED_OFF


@pytest.mark.parametrize("label", sorted(CALLS))
@pytest.mark.parametrize("posture", MODES)
def test_always_ask_is_asked_in_every_mode_auto_included(posture, label):
    name, arguments = CALLS[label]
    if name == CONNECTOR_LOAD.name:
        return
    policy = policy_for(posture, rules={name: "ask"})
    policy.grant(name, arguments)  # a yes for the conversation does not lift it
    verdict = policy.verdict(spec(name), arguments)
    if posture == RESPOND and not spec(name).read_only:
        assert verdict == REFUSE
    elif posture == RESPOND and name == "run_chart_code":
        assert verdict == REFUSE  # code at the advisor level
    else:
        assert verdict == ASK, (posture, label)


@pytest.mark.parametrize("label", sorted(CALLS))
def test_always_allow_runs_in_act_and_auto_except_code_and_settings(label):
    name, arguments = CALLS[label]
    if name == CONNECTOR_LOAD.name:
        return
    for posture in (ACT, AUTO):
        verdict = policy_for(posture, rules={name: "allow"}).verdict(spec(name), arguments)
        if name in CODE_TOOLS | SETTINGS_TOOLS:
            assert verdict == ASK, (posture, label)
        else:
            assert verdict == RUN, (posture, label)
    assert policy_for(PROPOSE, rules={name: "allow"}).verdict(spec(name), arguments) in (ASK, RUN)
    if not spec(name).read_only:
        assert policy_for(RESPOND, rules={name: "allow"}).verdict(spec(name), arguments) == REFUSE


@pytest.mark.parametrize("label", ["export", "removal", "deletion", "b: https file", "c: connector tool",
                                   "b: osm, source off"])
def test_yes_for_the_conversation_holds_in_act_for_what_it_asks(label):
    name, arguments = CALLS[label]
    policy = policy_for(ACT)
    assert policy.verdict(spec(name), arguments) == ASK and policy.grantable(spec(name))
    policy.grant(name, arguments)
    assert policy.verdict(spec(name), arguments) == RUN


def test_a_yes_for_one_address_is_not_a_yes_for_another():
    policy = policy_for(ACT)
    policy.grant("add_layer", {"source": "https://example.org/a.gpkg"})
    assert policy.verdict(spec("add_layer"), {"source": "https://example.org/b.gpkg"}) == RUN
    assert policy.verdict(spec("add_layer"), {"source": "https://other.example/b.gpkg"}) == ASK


@pytest.mark.parametrize("posture", MODES)
@pytest.mark.parametrize("label", ["d: python", "d: chart code", "settings", "agent options"])
def test_code_and_settings_are_never_allowed_for_the_conversation(posture, label):
    name, arguments = CALLS[label]
    policy = policy_for(posture)
    policy.grant(name, arguments)
    assert not policy.grantable(spec(name))
    assert policy.verdict(spec(name), arguments) in (ASK, REFUSE)


def test_another_mode_asks_again_what_was_allowed():
    name, arguments = CALLS["b: https file"]
    policy = policy_for(ACT)
    policy.grant(name, arguments)
    policy.set_level(posture_level(AUTO))
    policy.set_posture(AUTO)
    policy.set_level(posture_level(ACT))
    policy.set_posture(ACT)
    assert policy.verdict(spec(name), arguments) == ASK


def test_auto_runs_the_network_only_in_the_auto_mode_itself():
    """The level alone is not Auto (a recipe), nor is the mode at another level."""
    name, arguments = CALLS["b: https file"]
    policy = PermissionPolicy(posture_level(ACT))
    policy.set_posture(AUTO)
    policy.sources = {}
    assert policy.verdict(spec(name), arguments) == ASK
    policy = PermissionPolicy(posture_level(AUTO))
    policy.set_posture(ACT)
    policy.sources = {}
    assert policy.verdict(spec(name), arguments) == ASK


class Protection:
    """Parcels and the WFS parcels are protected."""

    PROTECTED = {"Parcels", "WFS parcels"}

    def name_of(self, reference):
        return reference if reference in self.PROTECTED else None

    def names(self):
        return sorted(self.PROTECTED)

    def favorite_layers(self, favorite_id):
        return []

    def theme_layers(self, name):
        return []

    def layers_joining(self, references):
        return []


@pytest.mark.parametrize("posture", MODES)
@pytest.mark.parametrize("name, arguments", [
    ("apply_filter", {"layer_name": "Parcels", "expression": '"a" = 1'}),
    ("delete_features", {"layer": "Parcels", "expression": '"a" = 1', "selected_only": False}),
    ("remove_layers", {"layers": ["Parcels"]}),
    ("local_copy", {"layer": "WFS parcels", "action": "copy"}),
    ("rename_layer", {"layer": "Parcels", "name": "P"}),
])
def test_a_protected_layer_is_refused_in_every_mode(posture, name, arguments):
    policy = policy_for(posture, rules={name: "allow"})
    policy.protector = Protection()
    policy.grant(name, arguments)
    executor = ToolExecutor(list(TOOLS.values()), {})
    assert executor.verdict(ToolCallPart("c1", name, arguments), policy) == PROTECTED
