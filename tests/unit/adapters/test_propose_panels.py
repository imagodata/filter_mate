# -*- coding: utf-8 -*-
"""The panels the agent proposes for a project: what the model reads of them, and Create on their card (2026-12-13).

propose_panels changes nothing: the model reads each panel in a few words, the user creates those they tick. Create
goes through the checks of the tools of the custom panels (ModuleTools): the same refusals, the same ceiling of 8
panels, all or none, and nothing made twice from a card clicked again. The real tools, loaded as in
test_layout_edit_guards; the store of the tabs is a stand-in.
"""
from unittest.mock import MagicMock

import pytest

from core.modules import profile

from .test_layout_edit_guards import TAB, ToolFailure, dock, model, modules_tools  # noqa: F401 - dock is a fixture
from ..core.modules.test_profile import fibre

pytestmark = pytest.mark.unit

LAYERS = ("nro", "sro", "zapbo", "pbo", "cables", "bati", "cadastre")


def tools(dock):  # noqa: F811 - the fixture
    return modules_tools.ModuleTools(dock, MagicMock())


@pytest.fixture
def proposals():
    return profile.propose(fibre()).proposals


# --- what the model reads -------------------------------------------------------------------------------------------

def test_the_model_reads_each_panel_in_a_few_words(proposals):
    answer = modules_tools.proposals_answer(profile.Proposals(proposals))
    assert [panel["title"] for panel in answer["proposed"]] == ["Zones", "By code_nro", "Explore Bâtiments"]
    zones_panel = answer["proposed"][0]
    assert zones_panel["reason"] == "NRO → SRO → ZAPBO → 4 network layers."
    assert zones_panel["widgets"] == ["spatial: NRO → SRO, ZAPBO, Bâtiments (+3)",
                                      "spatial: SRO → ZAPBO, Bâtiments, Câbles (+2)",
                                      "spatial: ZAPBO → Bâtiments, Câbles, Points de branchement (+1)"]
    assert set(zones_panel) == {"title", "reason", "widgets"}  # never the options of the rows
    assert "Create" in answer["note"] and "Do not repeat" in answer["note"]
    assert len(str(answer)) < 1200


def test_nothing_to_propose_is_said_with_its_reason_and_no_card_note():
    answer = modules_tools.proposals_answer(profile.propose(profile.ProjectProfile()))
    assert answer == {"proposed": [], "reason": "The project has no vector layer to make a panel from."}


def test_the_limit_bounds_the_proposals_and_the_room_left():
    assert len(profile.propose(fibre(), limit=1).proposals) == 1
    full = [dict(TAB, id=f"m{n}") for n in range(1, model.MAX_MODULES)]
    assert len(profile.propose(fibre(), full, limit=8).proposals) == 1


# --- Create on the card ---------------------------------------------------------------------------------------------

def test_create_makes_the_panels_ticked_at_once(dock, proposals):  # noqa: F811
    made = tools(dock).create_proposed(proposals[:2], LAYERS)
    assert [module["id"] for module in made] == ["m2", "m3"]
    assert [tab["title"] for tab in dock.saved["modules"]] == ["Zones", "Zones", "By code_nro"]
    dock._fm_modules.save.assert_called_once()
    assert all(module["applied_settings"] for module in made)  # nothing applied yet, as a panel made by hand
    assert [len(tab["rows"]) for tab in dock.saved["modules"]] == [0, 3, 6]
    assert dock.saved["modules"][1]["rows"][0]["kind"] == "spatial"


def test_the_panels_ticked_take_no_id_of_a_panel_gone(dock, proposals, monkeypatch):  # noqa: F811
    monkeypatch.setattr(modules_tools.store, "_RETIRED", {"m2", "m4"})
    assert [module["id"] for module in tools(dock).create_proposed(proposals[:2], LAYERS)] == ["m3", "m5"]


def test_a_card_clicked_again_makes_nothing_twice(dock, proposals):  # noqa: F811
    tools(dock).create_proposed(proposals[:1], LAYERS)
    with pytest.raises(ToolFailure) as refused:
        tools(dock).create_proposed(proposals[:1], LAYERS)
    assert str(refused.value) == modules_tools.PROPOSALS_THERE
    assert len(dock.saved["modules"]) == 2 and dock._fm_modules.save.call_count == 1


def test_a_proposal_on_a_layer_gone_is_refused(dock, proposals):  # noqa: F811
    with pytest.raises(ToolFailure) as refused:
        tools(dock).create_proposed(proposals, [layer for layer in LAYERS if layer != "cables"])
    assert str(refused.value) == modules_tools.PROPOSALS_STALE
    dock._fm_modules.save.assert_not_called()


def test_the_ceiling_refuses_them_all(dock, proposals):  # noqa: F811
    dock.saved["modules"] = [dict(TAB, id=f"m{n}", title=f"Tab {n}") for n in range(1, model.MAX_MODULES - 1)]
    with pytest.raises(ToolFailure) as refused:
        tools(dock).create_proposed(proposals, LAYERS)
    assert str(refused.value) == modules_tools.PROPOSALS_FULL and str(model.MAX_MODULES) in str(refused.value)
    dock._fm_modules.save.assert_not_called()
    assert len(tools(dock).create_proposed(proposals[:2], LAYERS)) == 2  # the room left, once unticked
    assert len(dock.saved["modules"]) == model.MAX_MODULES


def test_create_is_refused_while_the_layout_is_edited_or_in_a_newer_format(dock, proposals, monkeypatch):  # noqa: F811
    dock._fm_layout_editor.editing = True
    with pytest.raises(ToolFailure, match="rearranging the panels"):
        tools(dock).create_proposed(proposals, LAYERS)
    dock._fm_layout_editor.editing = False
    monkeypatch.setattr(modules_tools.store, "writable", lambda project=None: False)
    with pytest.raises(ToolFailure) as refused:
        tools(dock).create_proposed(proposals, LAYERS)
    assert str(refused.value) == modules_tools.NEWER_FORMAT
    dock._fm_modules.save.assert_not_called()
    assert dock.saved["modules"] == [TAB]


def test_a_panel_the_model_refuses_leaves_the_others_unmade(dock, proposals, monkeypatch):  # noqa: F811
    real = modules_tools.profile.to_module

    def to_module(proposal, *others):
        if proposal is proposals[1]:
            raise model.ModuleError("Invalid values row m3.w1.")
        return real(proposal, *others)

    monkeypatch.setattr(modules_tools.profile, "to_module", to_module)
    with pytest.raises(ToolFailure, match="Invalid values row"):
        tools(dock).create_proposed(proposals, LAYERS)
    dock._fm_modules.save.assert_not_called()
    assert dock.saved["modules"] == [TAB]
