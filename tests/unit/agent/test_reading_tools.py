# -*- coding: utf-8 -*-
"""The reading tools return less by default, and say what they left out (token diet, lot 3, 2026-11-16)."""
import pytest

from core.agent.field_rows import field_row
from core.agent.tool_catalog import chat_tools

pytestmark = pytest.mark.unit


def test_describe_layer_writes_alias_and_filterable_only_when_they_say_something():
    assert field_row("nom", "String", "", True) == {"name": "nom", "type": "String"}
    assert field_row("pop", "Integer", "Population", True) == {"name": "pop", "type": "Integer", "alias": "Population"}
    assert field_row("double_pop", "Real", "", False) == {"name": "double_pop", "type": "Real", "filterable": False}


def test_describe_layer_marks_a_field_worth_no_widget():
    """2026-12-18: the model charted « osm_type » and « Photo de couverture » (25 empty), as « + » did."""
    assert field_row("osm_id", "String", "", True, "technical") == {"name": "osm_id", "type": "String",
                                                                    "avoid": "technical"}
    assert field_row("nom", "String", "", True, "") == {"name": "nom", "type": "String"}


def test_describe_layer_says_why_a_field_is_not_filterable():
    assert field_row("total", "Real", "", False, "", "virtual") == {
        "name": "total", "type": "Real", "filterable": False, "origin": "virtual"}
    assert "origin" not in field_row("nom", "String", "", True, "", "")


@pytest.mark.parametrize("name, default", [("field_values", 20), ("layer_statistics", 10), ("sample_features", 3)])
def test_the_reading_tools_return_less_by_default(name, default):
    tool = next(tool for tool in chat_tools() if tool.name == name)
    assert tool.input_schema["properties"]["limit"]["default"] == default


def test_the_agent_reads_short_rows_and_the_accessor_keeps_complete_ones(tmp_path):
    from filtermate_api.accessors import LayerDetails
    from tests.memory_accessor import InMemoryAccessor
    from filtermate_api.agent_tools import build_handlers

    whole = [{"name": "nom", "type": "String", "alias": "", "filterable": True},
             {"name": "double_pop", "type": "Real", "alias": "Pop x2", "filterable": False},
             {"name": "photo", "type": "String", "alias": "", "filterable": True, "avoid": "empty"}]

    class Fields(InMemoryAccessor):
        def describe_layer(self, layer):
            return LayerDetails(layer_id="c1", name="communes", layer_kind="vector", fields=whole)

    accessor = Fields()
    rows = build_handlers(accessor, export_root=tmp_path)["describe_layer"]({"layer": "communes"})["fields"]
    assert rows == [{"name": "nom", "type": "String"},
                    {"name": "double_pop", "type": "Real", "alias": "Pop x2", "filterable": False},
                    {"name": "photo", "type": "String", "avoid": "empty"}]
    assert accessor.describe_layer("communes").fields == whole


def test_an_algorithm_description_keeps_its_parameters_but_data_stays_bounded():
    import json
    from core.agent.messages import ToolCallPart
    from core.agent.tool_executor import MAX_RESULT_CHARS, ToolExecutor

    tools = [tool for tool in chat_tools() if tool.name in ("describe_algorithm", "sample_features")]
    parameters = [{"name": f"P{index}", "description": "a parameter " * 30} for index in range(30)]
    executor = ToolExecutor(tools, {tool.name: lambda args: {"parameters": parameters} for tool in tools})
    described = executor.execute(ToolCallPart("c1", "describe_algorithm", {"algorithm_id": "native:complex"}))
    sampled = executor.execute(ToolCallPart("c2", "sample_features", {"layer": "communes"}))
    assert not described.is_error and json.loads(described.content)["parameters"] == parameters
    assert len(sampled.content) <= MAX_RESULT_CHARS and json.loads(sampled.content)["parameters_omitted"] > 0
    parameters *= 3
    oversized = executor.execute(ToolCallPart("c3", "describe_algorithm", {"algorithm_id": "native:complex"}))
    assert len(oversized.content) <= 20_000 and json.loads(oversized.content)["parameters_omitted"] > 0
