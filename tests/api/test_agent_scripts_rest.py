# -*- coding: utf-8 -*-
"""A Processing script the agent wrote is refused to the REST API, and so to the MCP server built on it (``python -m
filtermate_api.mcp``): it runs only from the Processing toolbox, or from the chat, where the user is asked before each
run (decided by Simon, 2026-12-01). What cannot be told is refused too. The chat's tools still reach it: their policy
asked first (core/agent/permissions.py)."""
from __future__ import annotations

import types
from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from filtermate_api.accessors import qgis as qgis_accessor  # noqa: E402
from filtermate_api.accessors import FilterRejected  # noqa: E402
from filtermate_api.agent_tools import build_handlers  # noqa: E402
from filtermate_api.accessors.qgis import QGISFilterMateAccessor  # noqa: E402
from filtermate_api.server import create_app  # noqa: E402

RUN = {"algorithm": "script:mine", "name": "Mine", "layers": []}


def written_by_the_agent(algorithm_id):
    return algorithm_id in ("script:mine", "model:wrap")


def unreadable(algorithm_id):
    raise RuntimeError("wrapped C/C++ object has been deleted")


@pytest.fixture
def plugin(monkeypatch):
    """The two plugin modules the run reads: the scripts of the agent, and Processing (a recorder)."""
    install = types.SimpleNamespace(is_agent_script=written_by_the_agent)
    tools = MagicMock()
    tools.run_algorithm.side_effect = lambda algorithm_id, **kwargs: dict(RUN, algorithm=algorithm_id)
    modules = {"adapters.public_api.processing_install": install, "adapters.public_api.processing_tools": tools}
    monkeypatch.setattr(qgis_accessor, "_plugin_module", lambda name: modules[name])
    return types.SimpleNamespace(install=install, tools=tools)


@pytest.fixture
def accessor():
    return QGISFilterMateAccessor(public_api=MagicMock(), plugin=types.SimpleNamespace(app=None))


@pytest.fixture
def client(accessor):
    return TestClient(create_app(accessor=accessor), base_url="http://127.0.0.1:8000")


@pytest.mark.parametrize("algorithm_id", ["script:mine", "model:wrap"])
def test_the_route_refuses_a_script_of_the_agent_before_it_runs(plugin, client, algorithm_id):
    response = client.post("/processing/run", json={"algorithm_id": algorithm_id, "parameters": {}})
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert algorithm_id in detail and "script the agent wrote" in detail
    assert "Processing toolbox" in detail and "asked before each run" in detail
    assert not plugin.tools.run_algorithm.called


def test_the_route_refuses_what_cannot_be_told(plugin, client):
    plugin.install.is_agent_script = unreadable
    response = client.post("/processing/run", json={"algorithm_id": "script:other", "parameters": {}})
    assert response.status_code == 400 and "script the agent wrote" in response.json()["detail"]
    assert not plugin.tools.run_algorithm.called


def test_the_route_runs_any_other_algorithm(plugin, client):
    response = client.post("/processing/run", json={"algorithm_id": "native:buffer", "parameters": {"INPUT": "a"}})
    assert response.status_code == 200, response.text
    assert response.json()["algorithm"] == "native:buffer"
    plugin.tools.run_algorithm.assert_called_once_with("native:buffer", parameters={"INPUT": "a"}, names=None,
                                                       share_values=True)


def test_the_accessor_refuses_it_unless_the_caller_asked(plugin, accessor):
    with pytest.raises(FilterRejected, match="script the agent wrote"):
        accessor.run_algorithm("script:mine")
    assert accessor.run_algorithm("script:mine", agent_scripts_asked=True).algorithm == "script:mine"


def test_the_tools_of_the_chat_say_the_user_was_asked(tmp_path):
    """The chat and the MCP server of the plugin judge the call with their policy, which asks for such a script."""
    seen = {}

    class Recording:
        def run_algorithm(self, algorithm_id, **kwargs):
            seen.update(kwargs, algorithm_id=algorithm_id)
            return qgis_accessor.AlgorithmRun(algorithm=algorithm_id)

    build_handlers(Recording(), tmp_path)["run_algorithm"]({"algorithm_id": "script:mine", "parameters": {}})
    assert seen["algorithm_id"] == "script:mine" and seen["agent_scripts_asked"] is True
