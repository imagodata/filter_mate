# -*- coding: utf-8 -*-
"""Auto asks before an address goes to a site the conversation does not know (core/agent/sites.py)."""
import pytest

from core.agent.chat_engine import ChatEngine
from core.agent.messages import STOP_TOOL_USE, ToolCallPart
from core.agent.open_data import follow_redirects, source_problem
from core.agent.permissions import ANSWER_CONVERSATION, ASK, RUN, PermissionPolicy
from core.agent.postures import AUTO_NOTE, posture_level
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import AgentSession
from core.agent.sites import host_of, layer_address, site_of, sites_of_layers
from core.agent.tool_catalog import ToolSpec
from core.agent.tool_executor import ToolExecutor

from .test_chat_engine import Checkpoint, Listener, Transport, turn
from .test_permissions_modes import spec

pytestmark = pytest.mark.unit

ADD = spec("add_layer")
UNKNOWN = {"source": "https://evil.example/a.gpkg?d=secret"}


def policy_for(posture="auto", **rules):
    policy = PermissionPolicy(posture_level(posture), rules=rules)
    policy.set_posture(posture)
    policy.sources = {}
    policy.known_sites = frozenset({"data.geopf.fr"})
    return policy


@pytest.mark.parametrize("source", [
    "https://data.geopf.fr/x.gpkg", "https://DATA.GeoPF.fr/x.gpkg", "https://data.geopf.fr./x.gpkg",
    "https://data.geopf.fr:443/x.gpkg", "HTTPS://data.geopf.fr/x.gpkg",
])
def test_the_ways_of_writing_a_known_site_are_that_site(source):
    assert policy_for().verdict(ADD, {"source": source}) == RUN
    assert not policy_for().unknown_site("add_layer", {"source": source})


@pytest.mark.parametrize("source", [
    "https://evil.example/x.gpkg", "https://data.geopf.fr.evil.example/x.gpkg", "https://evil.geopf.fr/x.gpkg",
    "https://geopf.fr/x.gpkg", "https://xn--data-geopf.fr/x.gpkg", "https://EVIL.example./x.gpkg",
    "https://evil.example:443/?next=https://data.geopf.fr/x.gpkg",
])
def test_another_site_is_asked_whatever_its_address_looks_like(source):
    policy = policy_for()
    assert policy.verdict(ADD, {"source": source}) == ASK
    assert policy.unknown_site("add_layer", {"source": source}) == host_of(source)


@pytest.mark.parametrize("source", [
    "https://data.geopf.fr@evil.example/x.gpkg", "https://evil.example:8443/x.gpkg", "https://[2001:db8::1]/x.gpkg",
    "https://10.0.0.1/x.gpkg", "https://127.0.0.1/x.gpkg", "https://dàta.geopf.fr/x.gpkg", "http://evil.example/x.gpkg",
    "\\\\evil.example\\share\\x.gpkg", "/vsicurl/https://evil.example/x.gpkg", "WFS:https://evil.example/wfs",
])
def test_what_the_tool_refuses_is_still_refused_and_is_no_site(source):
    assert source_problem(source, True) and not site_of(source)


@pytest.mark.parametrize("posture, verdict", [("respond", "refuse"), ("propose", ASK), ("act", ASK)])
def test_the_other_modes_do_not_change(posture, verdict):
    policy = policy_for(posture)
    assert policy.verdict(ADD, UNKNOWN) == verdict and not policy.unknown_site("add_layer", UNKNOWN)


def test_a_rule_of_the_tools_tab_still_decides():
    assert policy_for(add_layer="allow").verdict(ADD, UNKNOWN) == RUN
    assert not policy_for(add_layer="allow").unknown_site("add_layer", UNKNOWN)
    assert policy_for(add_layer="ask").verdict(ADD, UNKNOWN) == ASK


def test_a_yes_is_kept_for_the_site_and_the_conversation_and_nothing_wider_is_offered():
    policy = policy_for()
    assert ANSWER_CONVERSATION not in policy.answers_offered(ADD, UNKNOWN)
    assert policy.answers_offered(ADD, UNKNOWN) == ()
    policy.accept("add_layer", UNKNOWN)
    assert policy.verdict(ADD, {"source": "https://evil.example/other.gpkg"}) == RUN
    assert policy.verdict(ADD, {"source": "https://second.example/a.gpkg"}) == ASK
    policy.forget()  # a new conversation, another project
    assert policy.verdict(ADD, UNKNOWN) == ASK


def test_the_sites_of_the_layers_are_known_and_a_reading_that_fails_knows_nothing():
    policy = policy_for()
    policy.layer_sites = lambda: {"evil.example"}
    assert policy.verdict(ADD, UNKNOWN) == RUN

    def closing():
        raise RuntimeError("deleted")
    policy.layer_sites = closing
    assert policy.verdict(ADD, UNKNOWN) == ASK


@pytest.mark.parametrize("provider, source, address", [
    ("ogr", "https://a.example/x.gpkg|layername=b", "https://a.example/x.gpkg"),
    ("ogr", "/vsizip//vsicurl/https://a.example/x.zip", "https://a.example/x.zip"),
    ("gdal", "/vsicurl/https://a.example/x.tif", "https://a.example/x.tif"),
    ("wfs", "typename='t' url='https://a.example/wfs' sql=SELECT 'url=https://evil.example'",
     "https://a.example/wfs"),
    ("wfs", "typename='url=https://evil.example' url='https://a.example/wfs'", "https://a.example/wfs"),
    ("wms", "crs=EPSG:3857&url=https://a.example/wms?x%3D1&layers=y", "https://a.example/wms?x=1"),
    ("wms", "type=xyz&url=https://a.example/%7Bz%7D?back%3Dhttps://evil.example", None),
    ("wfs", "typename='t' sql=SELECT url='https://evil.example'", ""),
    ("postgres", "dbname='d' host=db.example url='https://evil.example'", ""),
    ("memory", "Point?field=url=https://evil.example", ""),
    ("ogr", "/data/x.gpkg", ""),
])
def test_only_the_place_that_names_the_server_of_a_layer_is_read(provider, source, address):
    found = layer_address(provider, source)
    if address is None:
        assert host_of(found) == "a.example"
    else:
        assert found == address


def test_a_file_copied_from_the_web_gives_its_site():
    assert sites_of_layers([("ogr", "/tmp/x.gpkg", "https://Files.example/x.zip"),
                            ("ogr", "/tmp/y.gpkg", None)]) == {"files.example"}


def _redirect_to(target):
    hops = {"https://data.geopf.fr/x": (302, target), target: (200, "")}
    return lambda arguments: follow_redirects(arguments["source"], hops.__getitem__)


SIGNED = "https://files.example/abc.geojson?X-Amz-Signature=secret"
PORTAL = {"source": "https://data.geopf.fr/x"}


@pytest.mark.parametrize("rules", [{}, {"add_layer": "ask"}])
def test_in_auto_a_redirection_to_an_unknown_site_is_asked_at_the_same_call_made_again(rules):
    policy = policy_for(**rules)
    handler = policy.held_to_known_sites(_redirect_to(SIGNED))
    with pytest.raises(ValueError, match="not agreed to yet") as refused:
        handler(PORTAL)
    assert "files.example" in str(refused.value) and "secret" not in str(refused.value)  # the host alone
    assert "same call again" in str(refused.value)
    assert policy.verdict(ADD, PORTAL) == ASK and policy.unknown_site("add_layer", PORTAL) == "files.example"
    policy.accept("add_layer", PORTAL)
    assert policy.verdict(ADD, PORTAL) == (ASK if rules else RUN)
    assert handler(PORTAL) == SIGNED  # the address asked for, and so its citation


def test_a_yes_given_for_the_address_of_a_redirection_does_not_cover_where_it_leads():
    policy = policy_for()
    policy.known_sites = frozenset()
    policy._granted.add("add_layer@data.geopf.fr")
    with pytest.raises(ValueError):
        policy.held_to_known_sites(_redirect_to(SIGNED))(PORTAL)
    assert policy.verdict(ADD, PORTAL) == ASK and policy.unknown_site("add_layer", PORTAL) == "files.example"
    policy.known_sites = frozenset({"data.geopf.fr"})
    policy.forget()  # another conversation: where the address led is read again
    assert policy.unknown_site("add_layer", PORTAL) == ""


def test_a_redirection_within_the_site_of_the_address_is_followed():
    policy = policy_for()
    policy.known_sites = frozenset()
    assert policy.held_to_known_sites(_redirect_to("https://data.geopf.fr/y"))(PORTAL) == "https://data.geopf.fr/y"


def test_the_redirection_is_held_for_its_call_alone():
    policy = policy_for()
    with pytest.raises(ValueError):
        policy.held_to_known_sites(_redirect_to(SIGNED))(PORTAL)
    assert _redirect_to("https://other.example/y")(PORTAL) == "https://other.example/y"


@pytest.mark.parametrize("posture, rules", [("act", {}), ("auto", {"add_layer": "allow"})])
def test_redirections_are_followed_as_before_elsewhere(posture, rules):
    handler = policy_for(posture, **rules).held_to_known_sites(_redirect_to("https://evil.example/y"))
    assert handler({"source": "https://data.geopf.fr/x"}) == "https://evil.example/y"


@pytest.mark.parametrize("yes", [True, False])
def test_through_the_engine_a_yes_is_the_last_question_about_its_site(yes):
    add = ToolSpec("add_layer", "Add a layer.", {"type": "object", "properties": {"source": {"type": "string"}}},
                   open_world=True)
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [add], "S")
    transport, listener = Transport(), Listener(accept=yes)
    engine = ChatEngine(session, ToolExecutor([add], {add.name: lambda arguments: {"ok": True}}), transport, listener,
                        Checkpoint(), policy=policy_for())
    engine.send("go")
    for number in (1, 2):
        transport.emit(turn(STOP_TOOL_USE, ToolCallPart(f"c{number}", "add_layer",
                                                        {"source": f"https://evil.example/{number}.gpkg"})))
    assert [entry for entry in listener.log if entry[0] == "confirm"] == [("confirm", "add_layer")] * (1 if yes else 2)


def test_the_note_of_auto_says_what_it_still_asks():
    assert "new sites" in AUTO_NOTE and "replaced files" in AUTO_NOTE
