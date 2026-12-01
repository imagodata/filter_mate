# -*- coding: utf-8 -*-
"""A Processing script the agent wrote, installed by the user from its card, runs with the user's rights: every
``run_algorithm`` of it, or of a model with such a step, is asked, in every mode (Act and Auto included), and refused at
the advisor level. No rule of the Tools tab, no yes for the conversation, for the rest of the request or for good covers
it (decided by Simon, 2026-12-01). What cannot be told counts as such a script: asked, never run."""
import pytest

from core.agent.messages import ToolCallPart
from core.agent.permissions import (
    ADVISOR, ASK, AUTONOMOUS, CAREFUL, REFUSE, RUN, STANDARD, PermissionPolicy,
)
from core.agent.postures import ACT, AUTO, RESPOND, posture_level
from core.agent.tool_catalog import chat_tools
from core.agent.tool_executor import ToolExecutor

from .test_permissions import ManyListener, YesTogetherNoAlone, run_tools

pytestmark = pytest.mark.unit

RUN_ALGORITHM = next(tool for tool in chat_tools() if tool.name == "run_algorithm")
APPLY_FILTER = next(tool for tool in chat_tools() if tool.name == "apply_filter")
MINE = {"algorithm_id": "script:mine", "parameters": {}}
BUFFER = {"algorithm_id": "native:buffer", "parameters": {}}


def written_by_the_agent(algorithm_id):
    return algorithm_id in ("script:mine", "model:wrap")


def broken(algorithm_id):
    raise RuntimeError("wrapped C/C++ object has been deleted")


@pytest.fixture
def policy():
    def make(level=STANDARD, rules=None, check=written_by_the_agent):
        made = PermissionPolicy(level, rules=rules)
        made.agent_script = check
        return made
    return make


@pytest.mark.parametrize("level", [STANDARD, AUTONOMOUS])
def test_an_agent_script_is_asked_at_every_level(policy, level):
    assert policy(level).verdict(RUN_ALGORITHM, MINE) == ASK


@pytest.mark.parametrize("posture", [ACT, AUTO])
def test_an_agent_script_is_asked_in_act_and_auto(policy, posture):
    chat = policy(posture_level(posture))
    chat.set_posture(posture)
    assert chat.verdict(RUN_ALGORITHM, MINE) == ASK


def test_allow_in_the_tools_tab_and_a_grant_do_not_cover_it(policy):
    allowed = policy(AUTONOMOUS, rules={"run_algorithm": "allow"})
    allowed.grant("run_algorithm", MINE)
    allowed.allow_rest("run_algorithm", MINE)
    allowed.standing = frozenset({"run_algorithm"})
    assert allowed.verdict(RUN_ALGORITHM, MINE) == ASK
    assert allowed.verdict(RUN_ALGORITHM, BUFFER) == RUN  # what they cover still runs


def test_its_card_offers_no_wider_yes(policy):
    """A "yes for this conversation" the verdict then ignores would mislead: the card offers Yes and No only."""
    chat = policy(STANDARD)
    assert not chat.grantable(RUN_ALGORITHM, MINE)
    assert chat.answers_offered(RUN_ALGORITHM, MINE) == ()
    assert chat.grantable(RUN_ALGORITHM, BUFFER) and chat.answers_offered(RUN_ALGORITHM, BUFFER) != ()


def test_at_the_advisor_level_it_is_refused(policy):
    assert policy(ADVISOR).verdict(RUN_ALGORITHM, MINE) == REFUSE
    answer = policy(posture_level(RESPOND))
    answer.set_posture(RESPOND)
    assert answer.verdict(RUN_ALGORITHM, MINE) == REFUSE


def test_a_model_with_an_agent_script_step_is_asked(policy):
    assert policy(AUTONOMOUS).verdict(RUN_ALGORITHM, {"algorithm_id": "model:wrap"}) == ASK


def test_other_algorithms_keep_their_verdict(policy):
    for level in (CAREFUL, STANDARD, AUTONOMOUS, ADVISOR):
        assert policy(level).verdict(RUN_ALGORITHM, BUFFER) == PermissionPolicy(level).verdict(RUN_ALGORITHM, BUFFER)
    assert policy(STANDARD).verdict(APPLY_FILTER, {"layer_name": "a", "expression": "1"}) == RUN


def test_a_failing_agent_script_callable_asks(policy):
    assert policy(AUTONOMOUS, rules={"run_algorithm": "allow"}, check=broken).verdict(RUN_ALGORITHM, MINE) == ASK
    assert policy(ADVISOR, check=broken).verdict(RUN_ALGORITHM, MINE) == REFUSE


def test_a_tool_turned_off_stays_turned_off(policy):
    from core.agent.permissions import TURNED_OFF
    assert policy(rules={"run_algorithm": "never"}).verdict(RUN_ALGORITHM, MINE) == TURNED_OFF


def test_without_a_check_nothing_changes():
    """Another host (a recipe of an older build, a test) that sets no check keeps the verdict it had."""
    assert PermissionPolicy(STANDARD).verdict(RUN_ALGORITHM, MINE) == RUN


def test_the_executor_asks_it_too(policy):
    executor = ToolExecutor(chat_tools(), {})
    call = ToolCallPart("c", "run_algorithm", MINE)
    assert executor.verdict(call, policy(AUTONOMOUS)) == ASK


def test_it_is_asked_alone_never_in_the_question_for_several_actions(policy):
    """The question for several actions has no room for "a script the agent wrote": it gets its own."""
    listener = ManyListener(True)
    tools = [RUN_ALGORITHM, APPLY_FILTER]
    seen, _ = run_tools(listener, policy(CAREFUL), tools,
                        ToolCallPart("c1", "run_algorithm", MINE),
                        ToolCallPart("c2", "run_algorithm", BUFFER),
                        ToolCallPart("c3", "apply_filter", {"layer_name": "a", "expression": "1"}))
    assert listener.many == [["run_algorithm", "apply_filter"]]
    assert [entry for entry in listener.log if entry[0] == "confirm"] == [("confirm", "run_algorithm")]
    assert seen == ["run_algorithm", "run_algorithm", "apply_filter"]


def test_a_script_installed_while_the_list_was_asked_is_asked_again_alone(policy):
    """The user clicked Install while the question for several actions waited: the yes to the list did not say what
    the call is, so it is asked alone, in its own words, before it runs."""
    installed = []
    chat = policy(CAREFUL, check=lambda algorithm_id: bool(installed) and algorithm_id == "script:mine")

    class InstallsMeanwhile(YesTogetherNoAlone):
        def confirm_many(self, calls):
            installed.append(True)
            return super().confirm_many(calls)

    listener = InstallsMeanwhile(True)
    seen, _ = run_tools(listener, chat, [RUN_ALGORITHM, APPLY_FILTER],
                        ToolCallPart("c1", "run_algorithm", MINE),
                        ToolCallPart("c2", "apply_filter", {"layer_name": "a", "expression": "1"}))
    assert listener.many == [["run_algorithm", "apply_filter"]]
    assert [entry for entry in listener.log if entry[0] == "confirm"] == [("confirm", "run_algorithm")]
    assert seen == ["apply_filter"]  # the script was declined on its own question; the other kept its yes


@pytest.mark.parametrize("second, ran", [(False, []), (True, ["run_algorithm"])])
def test_a_script_installed_while_its_own_question_waited_is_asked_again(policy, second, ran):
    """Install clicked while the question of a run waited: that question had no warning (the algorithm was not yet a
    script of the agent), so its yes is not taken; the run is asked again, now in the words of a script the agent
    wrote, and that answer decides."""
    installed = []
    chat = policy(CAREFUL, check=lambda algorithm_id: bool(installed) and algorithm_id == "script:mine")

    class InstallsMeanwhile(ManyListener):
        def confirm(self, c):
            super().confirm(c)
            if not installed:
                installed.append(True)
                return True
            return second

    listener = InstallsMeanwhile(True)
    seen, _ = run_tools(listener, chat, [RUN_ALGORITHM], ToolCallPart("c1", "run_algorithm", MINE))
    assert [entry for entry in listener.log if entry[0] == "confirm"] == [("confirm", "run_algorithm")] * 2
    assert seen == ran


def test_a_question_that_was_already_about_a_script_of_the_agent_is_asked_once(policy):
    listener = ManyListener(True)
    seen, _ = run_tools(listener, policy(CAREFUL), [RUN_ALGORITHM], ToolCallPart("c1", "run_algorithm", MINE))
    assert [entry for entry in listener.log if entry[0] == "confirm"] == [("confirm", "run_algorithm")]
    assert seen == ["run_algorithm"]
