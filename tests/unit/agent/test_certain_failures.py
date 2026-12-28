# -*- coding: utf-8 -*-
"""A call that is certain to fail is not asked about (2026-11-29): the engine answers the reason, no card is put in the
thread. ``ToolExecutor(checks=...)`` and the sub-folder every export validates before anything is asked or opened."""
import pytest

from core.agent.messages import ToolCallPart
from core.agent.permissions import ASK, REFUSE, RUN, PermissionPolicy
from core.agent.postures import ACT
from core.agent.tool_catalog import chat_tools
from core.agent.tool_executor import ToolExecutor, ToolFailure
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


def test_a_failure_is_told_to_the_model_without_its_secrets():
    """Audit of 2026-12-27: GDAL or a server quote the address they could not open, its key with it."""
    said = "the download failed: https://h/x.tif?sig=abc123 (Authorization: Bearer abcdef1234567890)"

    def refuse(arguments):
        raise ToolFailure(said)

    masked = "the download failed: https://h/x.tif?sig=*** (Authorization: Bearer ***)"
    executor = ToolExecutor(TOOLS, {"export_layers": refuse})
    result = executor.execute(call())
    assert result.is_error and result.content == masked
    foretold = executor_with(said, [])
    assert foretold.execute(call()).content == masked


def test_the_report_of_an_operation_goes_without_its_secrets():
    import types

    from filtermate_api.accessors.qgis import INTERNAL_ERROR, _client_messages
    report = types.SimpleNamespace(error="nothing was filtered: https://h/w?token=ABC123", details={},
                                   failed={"A": "https://u:pa@ss@h/x refused", "B": "raw"})
    error, failed = _client_messages(report)
    assert error == "nothing was filtered: https://h/w?token=***"
    assert failed == {"A": "https://u:***@h/x refused", "B": "raw"}
    report.details = {"internal_error": True, "internal_failures": ["B"]}
    assert _client_messages(report)[0] == INTERNAL_ERROR and _client_messages(report)[1]["B"] == INTERNAL_ERROR
