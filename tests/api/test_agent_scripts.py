# -*- coding: utf-8 -*-
"""A Processing script the agent wrote runs only from the Processing toolbox, or from the chat, where the user is asked
before each run (decided by Simon, 2026-12-01): the accessor refuses it to a caller that does not say it asked. What
cannot be told is refused too."""
from __future__ import annotations

import types
from unittest.mock import MagicMock

import pytest

from filtermate_api.accessors import qgis as qgis_accessor
from filtermate_api.accessors import FilterRejected
from filtermate_api.agent_tools import build_handlers
from filtermate_api.accessors.qgis import QGISFilterMateAccessor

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


@pytest.mark.parametrize("algorithm_id", ["script:mine", "model:wrap"])
def test_a_script_of_the_agent_is_refused_before_it_runs(plugin, accessor, algorithm_id):
    with pytest.raises(FilterRejected) as refused:
        accessor.run_algorithm(algorithm_id)
    said = str(refused.value)
    assert algorithm_id in said and "script the agent wrote" in said
    assert "Processing toolbox" in said and "asked before each run" in said
    assert not plugin.tools.run_algorithm.called


def test_what_cannot_be_told_is_refused(plugin, accessor):
    plugin.install.is_agent_script = unreadable
    with pytest.raises(FilterRejected, match="script the agent wrote"):
        accessor.run_algorithm("script:other")
    assert not plugin.tools.run_algorithm.called


def test_any_other_algorithm_runs(plugin, accessor):
    assert accessor.run_algorithm("native:buffer", parameters={"INPUT": "a"}).algorithm == "native:buffer"
    plugin.tools.run_algorithm.assert_called_once_with("native:buffer", parameters={"INPUT": "a"}, names=None,
                                                       share_values=True)


def test_a_caller_that_asked_runs_the_script(plugin, accessor):
    assert accessor.run_algorithm("script:mine", agent_scripts_asked=True).algorithm == "script:mine"


def test_the_tools_of_the_chat_say_the_user_was_asked(tmp_path):
    """The policy of the chat judged the call first, and asks for such a script."""
    seen = {}

    class Recording:
        def run_algorithm(self, algorithm_id, **kwargs):
            seen.update(kwargs, algorithm_id=algorithm_id)
            return qgis_accessor.AlgorithmRun(algorithm=algorithm_id)

    build_handlers(Recording(), tmp_path)["run_algorithm"]({"algorithm_id": "script:mine", "parameters": {}})
    assert seen["algorithm_id"] == "script:mine" and seen["agent_scripts_asked"] is True
