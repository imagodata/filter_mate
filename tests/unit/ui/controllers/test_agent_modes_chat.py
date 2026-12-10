# -*- coding: utf-8 -*-
"""The four modes under the line of the chat in the controller (5.1.4): the level and the mode a request runs at, what
the model is told, what is saved, and that Auto never comes back on its own (a message queued with another mode, a
request sent again or continued, a recipe, the legacy mode signal)."""
import sys

import pytest

from .test_agent_chat_lifecycle import (  # noqa: F401 (fixtures)
    _PKG, _end_turn, _engine, _failure, _tool_turn, controller, ctrl_module, dock,
)

pytestmark = pytest.mark.unit


def _postures():
    return sys.modules[f"{_PKG}.core.agent.postures"]


def _permissions():
    return sys.modules[f"{_PKG}.core.agent.permissions"]


def _send(ctrl_module, controller, text="what is in the project?", mode=""):  # noqa: F811
    _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send(text, mode)
    return controller._engine._transport.starts


@pytest.fixture
def saved(ctrl_module, monkeypatch):  # noqa: F811
    kept = []
    monkeypatch.setattr(ctrl_module, "write_posture", kept.append)
    return kept


@pytest.mark.parametrize("posture, level", [("respond", "advisor"), ("propose", "careful"), ("act", "standard"),
                                            ("auto", "autonomous")])
def test_each_mode_runs_at_its_level_and_tells_the_model(ctrl_module, controller, saved, posture, level):  # noqa: F811
    controller._on_posture_changed(posture)
    assert saved == [posture]
    _send(ctrl_module, controller)
    assert controller._policy.level == level and controller._policy.posture == posture
    assert controller._request_posture == posture
    assert controller._level_part() == _postures().posture_note(posture)


def test_switching_to_auto_restarts_the_model_and_runs_with_auto_permissions(ctrl_module, controller):
    writes = []
    engine, transport = _engine(ctrl_module, controller, lambda arguments: writes.append(arguments) or {},
                                policy=controller._policy, destructive=True)
    controller.panel.input.text.return_value = ""
    controller._on_send("export the map")
    assert controller._policy.posture == "act"

    controller._on_posture_changed("auto")
    assert controller._policy.posture == "auto" and controller._policy.level == "autonomous"
    controller.panel.set_running_posture.assert_called_with("auto")
    assert len(transport.starts) == 2
    assert engine.session.messages[-1].text.startswith(_postures().AUTO_NOTE)
    transport.starts[0](_tool_turn(ctrl_module))  # the old stream can still signal on abort
    assert writes == []
    transport.starts[1](_tool_turn(ctrl_module))
    assert writes == [{}]


def test_switching_mode_dismisses_a_waiting_confirmation_and_rejudges_the_action(ctrl_module, controller, monkeypatch):
    writes, asked = [], []
    controller._on_posture_changed("auto")
    engine, transport = _engine(ctrl_module, controller, lambda arguments: writes.append(arguments) or {},
                                policy=controller._policy, destructive=True)
    controller._on_send("export the map")
    transport.starts[0](_tool_turn(ctrl_module))
    assert writes == [{}]  # a completed step remains in the request

    controller._on_posture_changed("propose")

    def wait_for_confirmation(call):
        asked.append(call)
        with controller._permission_wait(lambda: None, lambda: asked.append("dismissed")):
            controller._on_posture_changed("respond")
        return False

    monkeypatch.setattr(controller, "confirm", wait_for_confirmation)
    transport.starts[-1](_tool_turn(ctrl_module))
    assert len(asked) == 2 and asked[-1] == "dismissed"
    assert writes == [{}]
    assert engine.session.messages[-1].text.startswith(_postures().posture_note("respond"))
    assert "mode changed" in engine.session.messages[-2].parts[0].content
    transport.starts[-1](_tool_turn(ctrl_module))
    assert writes == [{}] and len(asked) == 2
    assert engine.session.messages[-1].parts[0].is_error


def test_auto_is_said_beside_the_model(ctrl_module, controller, saved):  # noqa: F811
    controller._header_label = None
    shown = []
    controller._refresh_ready = lambda: shown.append(controller._posture)
    controller._on_posture_changed("auto")
    assert shown == ["auto"]


def test_propose_uses_per_action_confirmation_without_a_second_go(ctrl_module, controller):  # noqa: F811
    controller._on_posture_changed("propose")
    starts = _send(ctrl_module, controller, "make a map of the island")
    starts[0](_end_turn(ctrl_module))
    controller.panel.add_link.assert_not_called()
    assert controller._level_part() == _postures().PROPOSE_NOTE


def test_no_go_after_an_answer_in_any_mode(ctrl_module, controller):  # noqa: F811
    for posture in ("respond", "act", "auto"):
        controller.panel.add_link.reset_mock()
        controller._on_posture_changed(posture)
        starts = _send(ctrl_module, controller)
        starts[0](_end_turn(ctrl_module))
        controller.panel.add_link.assert_not_called()


def test_the_legacy_mode_signal_never_takes_auto_away_nor_brings_it(ctrl_module, controller, saved):  # noqa: F811
    """The panel tells the legacy mode after the posture: Act for Auto. It must not set Act over Auto."""
    controller._on_posture_changed("auto")
    controller._on_mode_changed("act")
    assert controller._posture == "auto" and saved == ["auto"]
    controller._on_mode_changed("plan")
    assert controller._posture == "propose"
    controller._on_mode_changed("act")
    assert controller._posture == "act"
    controller._on_mode_changed("auto")  # not a legacy mode: Act, never Auto
    assert controller._posture == "act"


def test_the_go_of_a_plan_keeps_the_mode_picked_for_later(ctrl_module, controller):  # noqa: F811
    controller._on_posture_changed("propose")
    _send(ctrl_module, controller, "carry it out", mode="act")
    assert controller._request_mode == "act" and controller._request_posture == "act"
    assert controller._mode == "plan" and controller._posture == "propose"
    assert controller._policy.level == "standard"


@pytest.mark.parametrize("picked, queued, runs", [("auto", "act", "act"), ("auto", "respond", "respond"),
                                                  ("propose", "act", "act"), ("act", "propose", "propose"),
                                                  ("auto", "auto", "auto"),
                                                  # typed in Auto, the user left Auto since: Auto does not come back
                                                  ("act", "auto", "act"), ("respond", "auto", "respond")])
def test_a_queued_message_runs_in_the_mode_it_was_queued_with_but_auto(ctrl_module, controller, picked, queued,
                                                                       runs):  # noqa: F811
    controller._on_posture_changed(picked)
    _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_queued_send("next", queued)
    assert controller._request_posture == runs
    assert controller._policy.posture == runs
    assert controller._policy.level == _postures().posture_level(runs)
    assert controller._posture == picked  # the line keeps its own mode


@pytest.mark.parametrize("running, pushed", [("auto", "act"), ("act", "auto"), ("propose", "auto")])
def test_a_push_in_another_mode_waits_in_the_queue(ctrl_module, controller, running, pushed):  # noqa: F811
    """Pushed into a request of another mode, it would run with that request's permissions: it is queued instead."""
    controller._on_posture_changed(running)
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("first")
    assert engine.busy
    assert controller._on_push("then this", posture=pushed)
    controller.panel.queue_message.assert_called_with("then this", pushed, first=False)
    assert controller._request_posture == running and len(transport.starts) == 1


def test_a_push_in_the_same_mode_steers_the_request(ctrl_module, controller):  # noqa: F811
    controller._on_posture_changed("auto")
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("first")
    assert controller._on_push("use blue instead")
    controller.panel.queue_message.assert_not_called()


@pytest.mark.parametrize("now, expected", [("auto", "auto"), ("act", "act"), ("respond", "respond")])
def test_continue_after_a_paused_auto_request_follows_the_mode_picked_since(  # noqa: F811
        ctrl_module, controller, now, expected):  # noqa: F811
    controller._on_posture_changed("auto")
    _send(ctrl_module, controller, "map every school")
    controller._offer_to_go_on()
    go_on = controller.panel.add_link.call_args[0][1]
    controller._on_posture_changed(now)
    controller._engine = None
    _engine(ctrl_module, controller, lambda arguments: {})
    go_on()
    assert controller._request_posture == expected


@pytest.mark.parametrize("picked, expected", [("propose", "propose"), ("auto", "auto")])
def test_continue_applies_a_mode_picked_after_the_pause(ctrl_module, controller, picked, expected):  # noqa: F811
    controller._on_posture_changed("propose")
    _send(ctrl_module, controller, "map every school")
    controller._offer_to_go_on()
    go_on = controller.panel.add_link.call_args[0][1]
    controller._on_posture_changed(picked)
    _engine(ctrl_module, controller, lambda arguments: {})
    go_on()
    assert controller._request_posture == expected


@pytest.mark.parametrize("now, expected", [("auto", "auto"), ("act", "act")])
def test_send_it_again_after_a_failed_auto_request_follows_the_mode_picked_since(  # noqa: F811
        ctrl_module, controller, now, expected):  # noqa: F811
    controller._on_posture_changed("auto")
    engine, transport = _engine(ctrl_module, controller, lambda arguments: {})
    controller.panel.input.text.return_value = ""
    controller._on_send("add the parks")
    transport.starts[0](_tool_turn(ctrl_module))
    transport.starts[1](_failure(ctrl_module))
    retry = controller.panel.show_error.call_args[0][4]
    controller._on_posture_changed(now)
    retry()
    assert controller._request_posture == expected


@pytest.mark.parametrize("posture, armed", [("respond", False), ("propose", False), ("act", True), ("auto", True)])
def test_a_live_recipe_runs_by_itself_in_act_and_auto_only(ctrl_module, controller, monkeypatch, posture, armed):  # noqa: F811
    monkeypatch.setattr(ctrl_module, "live_approved", lambda key, recipe: True)
    controller._on_posture_changed(posture)
    assert controller._armed({"live": True, "steps": []}) is armed


def test_a_request_never_goes_in_auto_unless_auto_is_picked_or_named(ctrl_module, controller):  # noqa: F811
    for posture in ("respond", "propose", "act"):
        controller._on_posture_changed(posture)
        for mode in ("", "act", "ask", "plan", "respond", "propose", "careful", "autonomous"):
            controller._engine = None
            _send(ctrl_module, controller, mode=mode)
            assert controller._request_posture != "auto" and controller._policy.level != "autonomous", (posture, mode)
