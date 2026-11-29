# -*- coding: utf-8 -*-
"""A call that is certain to fail is not asked about (2026-11-29): the engine answers the reason, no card is put in the
thread. ``ToolExecutor(checks=...)`` and the sub-folder every export validates before anything is asked or opened."""
import pytest

from core.agent.messages import ToolCallPart
from core.agent.permissions import ASK, REFUSE, RUN, PermissionPolicy
from core.agent.postures import ACT
from core.agent.tool_catalog import chat_tools
from core.agent.tool_executor import ToolExecutor
from filtermate_api.export_root import valid_subfolder

pytestmark = pytest.mark.unit

TOOLS = chat_tools()


def executor_with(reason, ran):
    reads = []

    def checks(call):
        reads.append(call.call_id)
        if isinstance(reason, Exception):
            raise reason
        return reason

    handlers = {tool.name: (lambda arguments, name=tool.name: ran.append(name) or {"ok": True}) for tool in TOOLS}
    executor = ToolExecutor(TOOLS, handlers, checks=checks)
    executor.reads = reads
    return executor


def call(name="export_layers", **arguments):
    arguments.setdefault("layers", ["A"])
    return ToolCallPart("c1", name, arguments)


def standard():
    policy = PermissionPolicy("standard")
    policy.set_posture(ACT)
    return policy


def test_a_call_that_is_asked_and_certain_to_fail_runs_to_say_why_and_asks_nothing():
    ran = []
    executor = executor_with("Invalid subfolder.", ran)
    assert executor.verdict(call(subfolder="../evil"), standard()) == RUN
    result = executor.execute(call(subfolder="../evil"))
    assert result.is_error and result.content == "Invalid subfolder." and ran == []


def test_a_call_that_may_work_is_asked_and_runs_once_answered():
    ran = []
    executor = executor_with("", ran)
    assert executor.verdict(call(), standard()) == ASK
    assert not executor.execute(call()).is_error and ran == ["export_layers"]


def test_one_reading_serves_every_question_about_a_call_until_it_ran():
    ran = []
    executor = executor_with("", ran)
    same = call()
    for _ in range(3):
        executor.verdict(same, standard())
    assert executor.reads == ["c1"]
    executor.execute(same)
    executor.verdict(same, standard())
    assert executor.reads == ["c1", "c1"]  # read again after the call ran: the project is not the one it was


def test_a_reading_older_than_a_moment_is_made_again(monkeypatch):
    import core.agent.tool_executor as module
    clock = [100.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    executor = executor_with("", [])
    same = call()
    executor.verdict(same, standard())
    clock[0] += module.READ_VALID_SECONDS + 1  # the user took a while to answer a card
    executor.verdict(same, standard())
    assert executor.reads == ["c1", "c1"]


def test_a_reading_that_fails_says_nothing_and_the_call_goes_its_way():
    ran = []
    executor = executor_with(RuntimeError("layer going away"), ran)
    assert executor.verdict(call(), standard()) == ASK
    assert not executor.execute(call()).is_error and ran == ["export_layers"]


def test_what_is_refused_stays_refused_whatever_the_reading_says():
    advisor = PermissionPolicy("advisor")
    executor = executor_with("Invalid subfolder.", [])
    assert executor.verdict(call(), advisor) == REFUSE


def test_a_call_that_runs_alone_is_answered_the_reason_too():
    ran = []
    executor = executor_with("No feature of 'A' matches: nothing to delete.", ran)
    delete = call("delete_features", layer="A", expression="false")
    assert executor.execute(delete).content == "No feature of 'A' matches: nothing to delete." and ran == []


def test_an_executor_without_checks_is_as_before():
    executor = ToolExecutor(TOOLS, {"export_layers": lambda arguments: {"ok": True}})
    assert executor.verdict(call(), standard()) == ASK


@pytest.mark.parametrize("subfolder, valid", (
    ("export", True), ("a/b", True), ("a/b/c/d", True), ("layouts", True), ("out_2026.1", True),
    ("../evil", False), ("a/../b", False), ("..", False), ("/abs", False), ("", False), ("a\n", False),
    ("a/b/c/d/e", False), ("-x", False), ("a b", False), ("a\\b", False), ("x" * 65, False)))
def test_the_subfolder_every_export_validates_first(subfolder, valid):
    assert valid_subfolder(subfolder) is valid
