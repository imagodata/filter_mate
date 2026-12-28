# -*- coding: utf-8 -*-
"""The context sent with each request of the user (core/agent/request_context.py): composed as the chat did it, then
only what changed (token diet, lot 3)."""
import pytest

from core.agent.request_context import ContextParts, compose, decided_part, protected_part
from core.agent.request_context import modules_part

pytestmark = pytest.mark.unit


def test_module_context_shares_controls_but_no_chosen_values():
    tab = {"id": "m1", "title": "Zones", "place": "bottom", "rows": [
        {"id": "m1.w1", "kind": "cross", "title": "Zone", "layer_name": "Areas", "chosen": ["private"]}]}
    text = modules_part([tab])
    assert '"id": "m1.w1"' in text and '"on": true' in text and "private" not in text
    memory = ContextMemory()
    memory.delta(ContextParts(modules=text), False)
    memory.sent()
    assert memory.delta(ContextParts(), False).modules == "The custom tabs of this project were all removed."


def test_compose_keeps_the_order_and_drops_the_empty():
    parts = ContextParts(summary="S", notes="", modules="W", recipes="R", protected="", decided="D", level="L")
    assert compose(parts) == "S\n\nW\n\nR\n\nD\n\nL"
    assert compose(ContextParts()) == ""


def test_the_parts_read_as_before():
    assert protected_part(["Communes"]) == ("Layers the user protected from the agent (read them, use them as a "
                                            'source, never change them): ["Communes"]')
    assert protected_part([]) == ""
    assert decided_part(["a: yes", "b: no"]) == ("What you proposed on a card, as the user decided it in the "
                                               "thread: a: yes; b: no")
    assert decided_part([]) == ""


def test_a_pass_stopped_by_a_protected_layer_is_told_and_is_no_decision_of_the_user():
    from core.agent.request_context import pass_stopped
    told = pass_stopped("Sites", ["Parcelles", "Bâti"])
    assert '\'Sites\' did not filter' in told and '["Parcelles", "Bâti"], protected from you' in told
    assert decided_part([told]) == told
    assert decided_part(["a: yes", told, "b: no"]) == (
        "What you proposed on a card, as the user decided it in the thread: a: yes; b: no\n" + told)
    assert "could not be read" in pass_stopped("Sites", [])
    linked = pass_stopped("Sites", ["Parcelles"], whole=False)
    assert "filtered at the end of your turn, but not" in linked and "Parcelles" in linked


# --- what changed only (lot 3) --------------------------------------------------------------------------------------

from core.agent.project_summary import UNCHANGED, project_state, project_update  # noqa: E402
from core.agent.request_context import ContextMemory  # noqa: E402

ROWS = [{"layer_id": "c1", "name": "communes", "layer_kind": "vector", "feature_count": 10,
         "active_filter_expression": ""}]


def test_unchanged_project_is_one_line():
    before = project_state(ROWS, [], {})
    assert project_update(ROWS, [], {}, before) == UNCHANGED == "Project unchanged since the last request."


def test_a_changed_layer_is_listed():
    before = project_state(ROWS, [], {})
    now = [dict(ROWS[0], active_filter_expression='"dept" = \'31\'')]
    update = project_update(now, [], {}, before)
    assert update.startswith("Changed in QGIS since your last answer") and "communes" in update


def test_notes_go_once_until_they_change():
    memory = ContextMemory()
    parts = ContextParts(summary="S", notes="N1", modules="W", level="")
    assert memory.delta(parts, full=False) == parts  # nothing sent yet: everything
    memory.sent()
    assert memory.delta(ContextParts(summary="U", notes="N1", modules="W"), full=False) == ContextParts(summary="U")
    memory.sent()
    assert memory.delta(ContextParts(summary="U", notes="N2", modules="W"), full=False).notes == "N2"
    memory.sent()
    gone = memory.delta(ContextParts(summary="U", notes="", modules="W"), full=False)
    assert gone.notes == "The notes of this project were all removed." and gone.modules == ""


def test_a_failed_request_sends_its_parts_again():
    memory = ContextMemory()
    memory.delta(ContextParts(summary="S", notes="N"), full=True)
    memory.sent()
    memory.delta(ContextParts(summary="U", notes="N2"), full=False)  # the request fails: not sent()
    assert memory.delta(ContextParts(summary="U", notes="N2"), full=False).notes == "N2"


def test_a_new_conversation_sends_everything():
    memory = ContextMemory()
    memory.delta(ContextParts(summary="S", notes="N"), full=True)
    memory.sent()
    memory.forget()
    assert memory.empty and memory.delta(ContextParts(summary="S", notes="N"), full=False).notes == "N"


def test_the_active_mode_accompanies_each_request():
    from core.agent.postures import ACT, RESPOND, posture_note
    memory = ContextMemory()
    memory.delta(ContextParts(summary="S", level=posture_note(RESPOND)), full=False)
    memory.sent()
    back = memory.delta(ContextParts(summary="U", level=posture_note(ACT)), full=False)
    assert back.level == posture_note(ACT)
    memory.sent()
    assert memory.delta(ContextParts(summary="U", level=posture_note(ACT)), full=False).level == posture_note(ACT)


def test_drop_keeps_what_the_earlier_requests_sent():
    from core.agent.postures import ACT, RESPOND, posture_note
    memory = ContextMemory()
    memory.delta(ContextParts(summary="S", protected="P", level=posture_note(RESPOND)), full=False)
    memory.sent()
    memory.delta(ContextParts(summary="U", level=posture_note(ACT)), full=False)
    memory.drop()  # the request that carried that delta left the conversation
    assert not memory.empty
    again = memory.delta(ContextParts(summary="U", level=posture_note(ACT)), full=False)
    assert again.level == posture_note(ACT)
    assert again.protected == "No layer is protected from the agent any more."
    memory.forget()
    assert memory.empty


def test_changed_layer_details_and_drawn_objects_reach_the_next_request():
    before = project_state(iter(ROWS), [], {})
    changed = [dict(ROWS[0], feature_count=8, group="Admin", active_filter_expression='"pop" > 10')]
    update = project_update(changed, [], {}, before)
    assert '- communes (vector, 8 features, group: Admin, filter: "pop" > 10)' in update
    counted = project_update([dict(ROWS[0], feature_count=9)], [], {}, before)
    assert '- communes (vector, 9 features)' in counted
    drawn = {"drawn_objects": [{"name": "ortho", "count": 2}]}
    assert "Objects drawn in the dock: ortho (2)" in project_update(ROWS, [], drawn, before)
    assert "Objects drawn in the dock: none" in project_update(ROWS, [], {}, project_state(ROWS, [], drawn))
    assert project_update(changed, [], drawn, project_state(changed, [], drawn)) == UNCHANGED


def test_many_changed_layer_lines_are_bounded_and_say_what_was_left_out():
    from core.agent.project_summary import MAX_LAYERS
    rows = [dict(ROWS[0], layer_id=str(index), name=f"layer{index}") for index in range(MAX_LAYERS + 4)]
    before = project_state(rows)
    update = project_update([dict(row, feature_count=11) for row in rows], before=before)
    assert update.count("(vector, 11 features)") == MAX_LAYERS
    assert "4 more changed layers" in update


def test_layer_updates_keep_the_existing_tolerance_for_map_movement():
    view = {"available": True, "extent": [0, 0, 1000, 1000], "project_crs": "EPSG:2154"}
    before = project_state(ROWS, [], view)
    assert project_update(ROWS, [], {**view, "extent": [0.0001, 0, 1000, 1000]}, before) == UNCHANGED


def test_the_pages_the_project_keeps_are_named_after_its_panels():
    """27/12/2026: the names were told of a panel of the page alone; « show Meeting again » names one of them."""
    tab = {"id": "m1", "title": "Sites", "place": "top", "rows": []}
    assert modules_part([tab], {"Réunion": {}, "Site": {}}).endswith('. Dashboard pages kept: ["Réunion", "Site"]')
    assert modules_part([tab], {}) == modules_part([tab]) and "pages kept" not in modules_part([tab])
    assert modules_part([], {"Réunion": {}}) == ""  # no panel to show there
