# -*- coding: utf-8 -*-
"""clear_filters tells the model to ask which layers before a vague unfilter (smart unfilter, task 4)."""
import pytest

from core.agent.tool_catalog import chat_tools

pytestmark = pytest.mark.unit


def test_clear_filters_description_asks_which_layers_first():
    description = next(tool.description for tool in chat_tools() if tool.name == "clear_filters")
    assert "filter_state" in description
    assert "ask which" in description
