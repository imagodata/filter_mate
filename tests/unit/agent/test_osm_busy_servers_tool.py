# -*- coding: utf-8 -*-
"""The OpenStreetMap tool of the chat and busy servers (2026-12-14).

A conversation asked buildings, roads and a coast of two Overpass servers that were busy: the model read "busy" eight
times and asked again each time. The tool now goes by itself to the other servers the user enabled (never to one that
is not ticked), and what a model reads names every server as the model knows it, never by an address.
"""
import dataclasses

import pytest

from core.agent.sources import make_source, model_name, platform_aliases, platform_domains, platform_name
from core.agent.tool_executor import ToolFailure
from filtermate_api.accessors import FilterRejected
from tests.memory_accessor import InMemoryAccessor
from filtermate_api.agent_tools import build_handlers

pytestmark = pytest.mark.unit
MINE = make_source("https://overpass.example.org/api/interpreter?key=SECRET", "overpass", "Mine")
ARGUMENTS = {"tags": [{"key": "building"}], "extent_wkt": "", "crs": "", "geometry": "polygons", "name": ""}


class Osm(InMemoryAccessor):
    """An accessor whose OpenStreetMap server named is busy: another one answers, or none does."""

    def __init__(self, answers_from="", refusal=""):
        super().__init__()
        self.answers_from, self.refusal, self.seen = answers_from, refusal, []

    def add_osm_features(self, platform, tags, **options):
        self.seen.append((platform, options.get("fallbacks", "not given")))
        if self.refusal:
            raise FilterRejected(self.refusal.format(platform=platform, others=options.get("fallbacks") or []))
        made = super().add_osm_features(platform, tags, **{key: value for key, value in options.items()
                                                          if key != "fallbacks"})
        gave = self.answers_from or platform
        note = f"{platform}: the server is busy (502); {gave} answered in its place. " if gave != platform else ""
        return dataclasses.replace(made, platform=gave, note=note)


def tool(accessor, enabled):
    return build_handlers(accessor, export_root=None, platforms=enabled, platform_aliases=platform_aliases([MINE]),
                          extra_domains=platform_domains([MINE]))["add_osm_features"]


def test_the_other_servers_enabled_are_given_and_none_that_is_not_ticked():
    accessor = Osm()
    tool(accessor, ["overpass_fr", "overpass_de", "datagouv"])(dict(ARGUMENTS, platform="overpass_fr"))
    assert accessor.seen == [("overpass_fr", ["overpass_de"])]  # a source of another kind is no OpenStreetMap server
    accessor = Osm()
    tool(accessor, ["overpass_fr"])(dict(ARGUMENTS, platform="overpass_fr"))
    assert accessor.seen == [("overpass_fr", "not given")]  # overpass_de is not ticked: never asked
    accessor = Osm()
    tool(accessor, ["overpass_fr", model_name(MINE)])(dict(ARGUMENTS, platform="overpass_fr"))
    assert accessor.seen == [("overpass_fr", [platform_name(MINE)])]


def test_the_answer_names_the_server_that_gave_the_features():
    accessor = Osm(answers_from="overpass_de")
    answer = tool(accessor, ["overpass_fr", "overpass_de"])(dict(ARGUMENTS, platform="overpass_fr"))
    assert answer["platform"] == "overpass_de" and "overpass_de answered in its place" in answer["note"]
    accessor = Osm()
    answer = tool(accessor, ["overpass_fr", "overpass_de"])(dict(ARGUMENTS, platform="overpass_fr"))
    assert answer["platform"] == "overpass_fr" and "note" not in answer


def test_a_server_the_user_added_is_never_told_by_its_address():
    name = model_name(MINE)
    accessor = Osm(answers_from=platform_name(MINE))
    answer = tool(accessor, ["overpass_fr", name])(dict(ARGUMENTS, platform="overpass_fr"))
    assert answer["platform"] == name and f"{name} answered in its place" in answer["note"]
    assert "SECRET" not in str(answer) and "example.org" not in str(answer)
    # Named first and busy: the note names it too.
    accessor = Osm(answers_from="overpass_fr")
    answer = tool(accessor, ["overpass_fr", name])(dict(ARGUMENTS, platform=name))
    assert answer["platform"] == "overpass_fr" and answer["note"].startswith(f"{name}: the server is busy (502)")
    assert "SECRET" not in str(answer) and "example.org" not in str(answer)
    # A refusal that names every server asked.
    accessor = Osm(refusal="{platform}: the server is busy (502); {others[0]}: the server is busy (504).")
    with pytest.raises(ToolFailure) as refused:
        tool(accessor, ["overpass_fr", name])(dict(ARGUMENTS, platform="overpass_fr"))
    assert str(refused.value) == f"overpass_fr: the server is busy (502); {name}: the server is busy (504)."


def test_a_server_that_is_not_enabled_is_still_refused():
    accessor = Osm()
    with pytest.raises(ToolFailure, match="not enabled"):
        tool(accessor, ["overpass_de"])(dict(ARGUMENTS, platform="overpass_fr"))
    assert accessor.seen == []
