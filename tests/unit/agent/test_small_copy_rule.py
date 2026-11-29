# -*- coding: utf-8 -*-
"""The rule of the small copy (5.1.4): the layer a service gives in few features becomes a copy with no question in Act
when its platform is ticked; an explicit local_copy and an unticked platform are still asked; a big area is never copied."""
import pytest

from core.agent import work_area
from core.agent.permissions import ASK, REFUSE, RUN, PermissionPolicy
from core.agent.postures import ACT, AUTO, PROPOSE, RESPOND, posture_level
from core.agent.tool_catalog import chat_tools

pytestmark = pytest.mark.unit

TOOLS = {tool.name: tool for tool in chat_tools()}
TICKED = {"ign_wfs": "wfs"}
SERVICE = {"platform": "ign_wfs", "typename": "CADASTRALPARCELS.PARCELLAIRE_EXPRESS:parcelle", "area": "Albi"}


def verdict(posture, name, arguments, sources=TICKED):
    policy = PermissionPolicy(posture_level(posture))
    policy.set_posture(posture)
    policy.sources = dict(sources)
    return policy.verdict(TOOLS[name], arguments)


@pytest.mark.parametrize("posture, expected", [(ACT, RUN), (AUTO, RUN), (PROPOSE, ASK), (RESPOND, REFUSE)])
def test_a_service_layer_of_a_ticked_platform_with_its_area_and_filter(posture, expected):
    assert verdict(posture, "add_service_layer", SERVICE) == expected


def test_the_small_copy_asks_nothing_more_than_the_layer_added():
    """No tool of its own: the copy is part of add_service_layer, which is what the verdict above covers; the
    layer the copy makes is a step of the turn, undone with it."""
    assert "auto_copy" not in TOOLS and "copy_service_layer" not in TOOLS
    assert verdict(ACT, "add_service_layer", {"platform": "ign_wfs", "typename": "x"}) == RUN


def test_a_platform_not_ticked_is_still_asked_in_act():
    assert verdict(ACT, "add_service_layer", SERVICE, sources={"ign_wms": "wms"}) == ASK
    assert verdict(ACT, "add_service_layer", SERVICE, sources={}) == ASK


@pytest.mark.parametrize("area", [None, "Albi", "1.0, 43.0, 2.0, 44.0"])
def test_an_explicit_local_copy_is_asked_in_act_and_runs_in_auto(area):
    call = {"layer": "Parcelles", "action": "copy", **({"area": area} if area else {})}
    assert verdict(ACT, "local_copy", call) == ASK
    assert verdict(AUTO, "local_copy", call) == RUN
    assert verdict(PROPOSE, "local_copy", call) == ASK


def test_the_threshold_is_the_bound_of_what_is_copied_alone():
    assert work_area.DEFAULT_AUTO_FEATURES == 10_000
    assert work_area.decide(10_000) == work_area.COPY
    assert work_area.decide(10_001) == work_area.STREAM
    # raised by the user, never past the most a copy may hold
    assert work_area.decide(250_000, auto_features=1_000_000, max_features=200_000) == work_area.STREAM
    assert work_area.decide(150_000, auto_features=1_000_000, max_features=200_000) == work_area.COPY
    # the server did not count: nothing is copied alone
    assert work_area.decide(None) == work_area.UNKNOWN and work_area.decide(-1) == work_area.UNKNOWN
