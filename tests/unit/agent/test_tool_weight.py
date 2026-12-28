# -*- coding: utf-8 -*-
"""What each tool weighs as the model reads it, and the fixed part of a request (token diet, lot 2, 2026-11-16).

The weight of a tool is ``json.dumps({"name", "description", "input_schema"})`` of the form the providers send
(``core/agent/tool_schema.for_model``). cross_filter and set_layer_style keep a larger bound: without any description
their schemas alone weigh 1,687 and 1,464 characters (two nested objects of settings, eighteen arguments).
cross_filter weighs 3,526 since 2026-12-07: BBOX, its ninth predicate, and its words (39 characters); its bound
is set just above.

load_skill has its own bound since 2026-11-29: its description is the list of the skills, a name and a few words
each, and its schema names them again. Twenty-two skills with every tool offered: 2,890 on main that day (2,000
allowed, the test red since 2026-11-27), 2,616 once the summaries of the six skills added on 27 November were cut to
their words as the others are. A skill more costs about 100: the bound is set just above, so that one more is weighed.
3,073 on 2026-12-26 with nine skills more (46), the five trades of a territory sharing one line as the networks do;
3,141 the same day with the review of a panel (47), the bound raised by its 68.
3,216 on 2026-12-27 with four skills more (135): three trades in the line of the territory and the geocoding.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from core.agent.chat_setup import MISSING_SOURCES, chat_instructions
from core.agent.tool_catalog import chat_tools
from core.agent.tool_schema import for_model

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
MAX_TOOL = 2000
LARGER = {"cross_filter": 3530, "set_layer_style": 3200, "load_skill": 3303}


def weight_of(tool) -> int:
    return len(json.dumps({"name": tool.name, "description": tool.description,
                           "input_schema": for_model(tool.input_schema)}, ensure_ascii=False))


@pytest.fixture(scope="module")
def bench():
    spec = importlib.util.spec_from_file_location("agent_request_weight", ROOT / "scripts" / "agent_request_weight.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_request_weight"] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop("agent_request_weight", None)


def test_the_larger_tools_weigh_their_bound_at_most():
    weights = {tool.name: weight_of(tool) for tool in chat_tools() if tool.name in LARGER}
    assert set(weights) == set(LARGER)
    for name, bound in LARGER.items():
        assert weights[name] <= bound, (name, weights[name])


def test_every_chat_tool_weighs_2000_at_most():
    heavy = {tool.name: weight_of(tool) for tool in chat_tools()
             if tool.name not in LARGER and weight_of(tool) > MAX_TOOL}
    assert not heavy, heavy


def test_what_left_cross_filter_is_in_a_skill():
    """The derivatives of a DTM, the objects drawn in the dock and the polygons of segments are told by a skill that
    lists cross_filter, no longer by the description of the tool."""
    skills = {name: (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
              for name in ("terrain", "raster-objects")}
    assert "slope_percent" in skills["terrain"] and "derivative" in skills["terrain"]
    assert '"dock_objects": true' in skills["raster-objects"] and '"segments"' in skills["raster-objects"]
    for text in skills.values():
        assert "cross_filter" in text.split("---")[1]  # among the tools of its front matter
    cross = next(tool for tool in chat_tools() if tool.name == "cross_filter")
    told = " ".join(descriptions(for_model(cross.input_schema))) + cross.description
    assert "slope" not in told and "drew" not in told and "SAM" not in told


def descriptions(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "description" and isinstance(value, str):
                yield value
            else:
                yield from descriptions(value)
    elif isinstance(node, list):
        for item in node:
            yield from descriptions(item)


def test_the_unticked_sources_are_one_paragraph():
    text = chat_instructions([])
    paragraphs = [part for part in text.split("\n\n") if "Sources not ticked" in part]
    assert len(paragraphs) == 1
    for tool in MISSING_SOURCES:
        assert paragraphs[0].count(tool) == 1, tool
    assert "never guess coordinates" in paragraphs[0]


def test_a_source_ticked_leaves_the_paragraph():
    text = chat_instructions([], offered=["find_place", "add_basemap"])
    paragraph = next(part for part in text.split("\n\n") if "Sources not ticked" in part)
    assert "find_place" not in paragraph and "add_basemap" not in paragraph and "add_elevation" in paragraph


def test_the_fixed_part_is_under_23200(bench):
    """Instructions with the index, and the tools of the core, as the default settings send them."""
    instructions, tools, _held = bench.default_setup()
    fixed = len(instructions) + sum(weight_of(tool) for tool in tools)
    # 2026-11-22: 19,968 before the d3 charts; their three lines of the index and the entry of the skill charts in
    # load_skill add 211 (20,179), all of it trimmed to the words that say what each one is.
    # 2026-11-22 (projections): suggest_crs in the index and the skill projections in load_skill add 152 (20,396);
    # the descriptions of the other skills were already cut to their words for the layouts and the charts.
    # 2026-11-22 (cartograms): make_cartogram in the index and the skill cartograms add 140 (20,536).
    # 2026-11-22 (exports): export_layers, a tool of the core sent with every request, gains styles, single_file,
    # zip, package_name and three formats (+493), and the skill deliver its entry in load_skill (+85): 21,117.
    # 2026-11-22 (forms): set_form and relations in the index and the skill forms in load_skill add 140: 21,257.
    # 2026-11-22: design_style and list_palettes with the skill styles, then list_style_presets and
    # apply_style_preset in the index (+108): measured below, the bound set just above.
    # 2026-11-26 (save_favorite): the index line, the filtering set and the "only when the user asks" words (+91).
    # 2026-11-26 (visible automation): the index lines of open_layout, preview_atlas, flash_features,
    # set_active_layer and show_message (+275).
    # 2026-11-27: discovery entries for Designer and Brainstorm, plus read-only design inventory metadata.
    # The workspace note itself is only sent when enabled; no skill body is added to the fixed part.
    # 2026-11-29: the bound was still 22,500 and the test red since 27 November (23,283 measured). Since 5.1.2
    # (21,537): ten skills more in load_skill (basemaps, brainstorm, datasets, designer, qgis-interface, find-skills
    # and the four of the networks, +1,359) and the lines of their tools in the instructions (+387). The summaries of
    # six of them, two to three times as long as the others, were cut to their words (-310): 22,973, the bound set
    # just above. What is left is the price of those skills in every request: taking one out of the list is the
    # next saving, not a longer bound.
    # 2026-11-29 (map coherence, 1 of 3): 22,878 on main. The "Returns ..." sentences of the tools of the core are
    # cut (-1,037: their answers say what they hold) and a line of the instructions tells the agent that what it adds
    # arrives placed and styled, and that the layers of the user are not restyled unasked (+255): 22,096.
    # 2026-11-29 (skills and context, 2 of 2): the list of load_skill, one line of at most 66 characters for each skill:
    # 21,297 before, 20,750 (-547).
    # 2026-12-27 (four skills more): 22,993 on main, +135 for local authority services, mobility, farming and
    # forestry and the geocoding, each listed as shortly as can be: 23,128. The next saving is still to take a skill
    # out of the list.
    # 2026-12-27 (propose_skill): its line of the index (+33) is all a request pays until the words ask for it, the
    # tool carrying its own instructions rather than a skill more in the list of load_skill (about +90): 23,161, the
    # bound raised to 23,200 (28/12).
    assert fixed < 23200, fixed
