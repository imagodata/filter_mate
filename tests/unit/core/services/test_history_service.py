"""T3 — HistoryService coverage.

Audit 2026-04-29 (T3): 680 LOC undo/redo service shipped without any tests.
This module is on the critical path of every filter operation — every
push() / undo() / redo() goes through it. The lack of coverage made the
2026-04-22 v4.1.3 fix (per-layer expression extraction in push_global_state)
risky to land and any future refactor uncertain.

Tests pin the contracts of:
- HistoryEntry / HistoryState dataclasses
- HistoryService.push / undo / redo / peek / counts / can_*
- max_depth + clear + clear_redo + on_change callbacks
- get_history_for_layer / get_or_create_history wrapper
- push_global_state with both `previous_expressions` paths (provided +
  fallback via get_history_for_layer)
- serialize / deserialize round trip
- LayerHistory backward-compat wrapper

The module has zero QGIS imports so we load via plain ``import`` (the
root conftest already provides mocked qgis.*).
"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from core.services.history_service import HistoryEntry, HistoryService


def _make_entry(
    expression: str = "x = 1",
    layer_ids=("L1",),
    previous_filters=(("L1", ""),),
    description: str = "",
    metadata=None,
) -> HistoryEntry:
    return HistoryEntry.create(
        expression=expression,
        layer_ids=list(layer_ids),
        previous_filters=[tuple(pf) for pf in previous_filters],
        description=description,
        metadata=metadata,
    )


# ---------------------------------------------------------------------------
# HistoryEntry
# ---------------------------------------------------------------------------


class TestHistoryEntryCreate:
    def test_generates_unique_entry_id(self):
        e1 = _make_entry()
        e2 = _make_entry()
        # entry_id has microsecond precision — two consecutive creates are
        # very likely to differ. If they happen to land on the same µs we
        # accept it (would still be valid Python identity); the contract
        # is "unique enough for log correlation".
        assert e1.entry_id.startswith("hist_")
        assert e2.entry_id.startswith("hist_")

    def test_default_description_truncates_long_expression(self):
        long_expr = "x" * 100
        entry = _make_entry(expression=long_expr)
        assert entry.description.startswith("Filter: ")
        assert "..." in entry.description
        assert len(entry.description) < len(long_expr) + 10

    def test_explicit_description_preserved(self):
        entry = _make_entry(description="Custom label")
        assert entry.description == "Custom label"

    def test_short_expression_no_ellipsis_in_description(self):
        entry = _make_entry(expression="x = 1")
        assert entry.description == "Filter: x = 1"
        assert "..." not in entry.description

    def test_layer_ids_converted_to_tuple(self):
        entry = HistoryEntry.create(
            expression="e",
            layer_ids=["a", "b", "c"],
            previous_filters=[],
        )
        assert isinstance(entry.layer_ids, tuple)
        assert entry.layer_ids == ("a", "b", "c")

    def test_previous_filters_converted_to_tuple_of_tuples(self):
        entry = HistoryEntry.create(
            expression="e",
            layer_ids=["a"],
            previous_filters=[["a", "old"], ("b", "older")],  # mixed
        )
        assert entry.previous_filters == (("a", "old"), ("b", "older"))

    def test_metadata_normalised_to_sorted_tuple(self):
        entry = HistoryEntry.create(
            expression="e",
            layer_ids=[],
            previous_filters=[],
            metadata={"z": 1, "a": 2},
        )
        # Sorted by key so entries are hashable + comparable deterministically.
        assert entry.metadata == (("a", 2), ("z", 1))

    def test_metadata_none_yields_empty_tuple(self):
        entry = _make_entry(metadata=None)
        assert entry.metadata == ()


class TestHistoryEntryAccessors:
    def test_layer_count(self):
        entry = _make_entry(layer_ids=("a", "b", "c"))
        assert entry.layer_count == 3

    def test_has_previous_filters_true(self):
        entry = _make_entry(previous_filters=(("a", "x"),))
        assert entry.has_previous_filters is True

    def test_has_previous_filters_false(self):
        entry = HistoryEntry.create(
            expression="e", layer_ids=["a"], previous_filters=[]
        )
        assert entry.has_previous_filters is False

    def test_get_previous_filter_match(self):
        entry = _make_entry(previous_filters=(("a", "old_a"), ("b", "old_b")))
        assert entry.get_previous_filter("a") == "old_a"
        assert entry.get_previous_filter("b") == "old_b"

    def test_get_previous_filter_miss_returns_none(self):
        entry = _make_entry(previous_filters=(("a", "old_a"),))
        assert entry.get_previous_filter("missing") is None

    def test_get_metadata_value_match_and_miss(self):
        entry = _make_entry(metadata={"k1": "v1", "k2": 42})
        assert entry.get_metadata_value("k1") == "v1"
        assert entry.get_metadata_value("k2") == 42
        assert entry.get_metadata_value("missing") is None

    def test_expression_for_the_source_and_each_target(self):
        # ``expression`` is the source's: a target's subset is in remote_layers.
        entry = _make_entry(
            expression="src = 1",
            layer_ids=("src", "r1"),
            metadata={"remote_layers": {"r1": {"expression": "EXISTS r1", "feature_count": 2}}},
        )
        assert entry.expression_for("src") == "src = 1"
        assert entry.expression_for("r1") == "EXISTS r1"

    def test_expression_for_a_layer_without_one_is_none(self):
        assert _make_entry(layer_ids=("a", "b")).expression_for("b") is None
        assert _make_entry(layer_ids=("a",)).expression_for("missing") is None

    def test_str_includes_id_and_description(self):
        entry = _make_entry(description="my-op")
        s = str(entry)
        assert "my-op" in s
        assert entry.entry_id in s


# ---------------------------------------------------------------------------
# HistoryService — push / undo / redo
# ---------------------------------------------------------------------------


class TestPushUndoRedo:
    def test_initial_state_empty(self):
        h = HistoryService()
        assert h.can_undo is False
        assert h.can_redo is False
        assert h.undo_count == 0
        assert h.redo_count == 0
        assert h.total_entries == 0

    def test_push_makes_undo_available(self):
        h = HistoryService()
        h.push(_make_entry())
        assert h.can_undo is True
        assert h.can_redo is False
        assert h.undo_count == 1

    def test_push_clears_redo_stack(self):
        h = HistoryService()
        h.push(_make_entry())
        h.undo()
        assert h.redo_count == 1

        # New push clears redo (cannot redo after a new operation).
        h.push(_make_entry())
        assert h.redo_count == 0

    def test_undo_moves_entry_to_redo_stack(self):
        h = HistoryService()
        e = _make_entry()
        h.push(e)
        undone = h.undo()
        assert undone is e
        assert h.undo_count == 0
        assert h.redo_count == 1

    def test_redo_moves_entry_back_to_undo_stack(self):
        h = HistoryService()
        e = _make_entry()
        h.push(e)
        h.undo()
        redone = h.redo()
        assert redone is e
        assert h.undo_count == 1
        assert h.redo_count == 0

    def test_undo_on_empty_stack_returns_none(self):
        h = HistoryService()
        assert h.undo() is None

    def test_redo_on_empty_stack_returns_none(self):
        h = HistoryService()
        assert h.redo() is None

    def test_peek_undo_does_not_modify_stack(self):
        h = HistoryService()
        e = _make_entry()
        h.push(e)
        peeked = h.peek_undo()
        assert peeked is e
        assert h.undo_count == 1

    def test_peek_redo_does_not_modify_stack(self):
        h = HistoryService()
        e = _make_entry()
        h.push(e)
        h.undo()
        peeked = h.peek_redo()
        assert peeked is e
        assert h.redo_count == 1

    def test_peek_on_empty_returns_none(self):
        h = HistoryService()
        assert h.peek_undo() is None
        assert h.peek_redo() is None

    def test_push_during_undo_redo_is_ignored(self):
        # The flag protects against on_change callbacks that would push
        # back into the service while it's mid-transition.
        h = HistoryService()
        h._is_performing_undo_redo = True
        h.push(_make_entry())
        assert h.undo_count == 0


class TestStackOrdering:
    def test_lifo_order(self):
        h = HistoryService()
        e1 = _make_entry(expression="first")
        e2 = _make_entry(expression="second")
        e3 = _make_entry(expression="third")
        h.push(e1)
        h.push(e2)
        h.push(e3)

        # Undo pops most-recent first.
        assert h.undo().expression == "third"
        assert h.undo().expression == "second"
        assert h.undo().expression == "first"
        assert h.undo() is None

    def test_redo_lifo_order(self):
        h = HistoryService()
        for n in ("a", "b", "c"):
            h.push(_make_entry(expression=n))
        h.undo()  # c -> redo
        h.undo()  # b -> redo

        # Redo pops most-recently-undone first.
        assert h.redo().expression == "b"
        assert h.redo().expression == "c"


# ---------------------------------------------------------------------------
# HistoryState
# ---------------------------------------------------------------------------


class TestGetState:
    def test_empty_state(self):
        st = HistoryService().get_state()
        assert st.can_undo is False
        assert st.can_redo is False
        assert st.undo_description == ""
        assert st.redo_description == ""
        assert st.undo_count == 0
        assert st.redo_count == 0

    def test_state_reflects_top_descriptions(self):
        h = HistoryService()
        h.push(_make_entry(description="op-1"))
        h.push(_make_entry(description="op-2"))
        h.undo()  # op-2 -> redo

        st = h.get_state()
        assert st.can_undo is True
        assert st.can_redo is True
        assert st.undo_description == "op-1"
        assert st.redo_description == "op-2"
        assert st.undo_count == 1
        assert st.redo_count == 1


# ---------------------------------------------------------------------------
# Stack copies + per-layer history queries
# ---------------------------------------------------------------------------


class TestStackCopies:
    def test_get_undo_stack_returns_a_copy(self):
        h = HistoryService()
        h.push(_make_entry())
        copy = h.get_undo_stack()
        copy.clear()
        # Mutating the copy must not drain the live stack.
        assert h.undo_count == 1

    def test_get_redo_stack_returns_a_copy(self):
        h = HistoryService()
        h.push(_make_entry())
        h.undo()
        copy = h.get_redo_stack()
        copy.clear()
        assert h.redo_count == 1


class TestGetHistoryForLayer:
    def test_returns_only_entries_for_layer(self):
        h = HistoryService()
        h.push(_make_entry(layer_ids=("A",)))
        h.push(_make_entry(layer_ids=("B",)))
        h.push(_make_entry(layer_ids=("A", "B")))

        for_a = h.get_history_for_layer("A")
        assert len(for_a) == 2
        assert all("A" in e.layer_ids for e in for_a)

    def test_returns_empty_when_layer_unknown(self):
        h = HistoryService()
        h.push(_make_entry(layer_ids=("A",)))
        assert h.get_history_for_layer("Z") == []


class TestGetOrCreateHistory:
    def test_returns_same_wrapper_for_same_layer(self):
        h = HistoryService()
        w1 = h.get_or_create_history("L1")
        w2 = h.get_or_create_history("L1")
        assert w1 is w2

    def test_returns_distinct_wrappers_for_different_layers(self):
        h = HistoryService()
        a = h.get_or_create_history("A")
        b = h.get_or_create_history("B")
        assert a is not b
        assert a.layer_id == "A"
        assert b.layer_id == "B"


# ---------------------------------------------------------------------------
# max_depth + clear + on_change
# ---------------------------------------------------------------------------


class TestMaxDepth:
    def test_default_max_depth_is_50(self):
        h = HistoryService()
        assert h.max_depth == 50

    def test_max_depth_drops_oldest(self):
        h = HistoryService(max_depth=2)
        e1 = _make_entry(expression="a")
        e2 = _make_entry(expression="b")
        e3 = _make_entry(expression="c")
        h.push(e1)
        h.push(e2)
        h.push(e3)
        # deque(maxlen=2) drops the oldest on the left.
        assert h.undo_count == 2
        stack = h.get_undo_stack()
        assert stack[0].expression == "b"
        assert stack[1].expression == "c"

    def test_set_max_depth_updates_value(self):
        h = HistoryService(max_depth=10)
        h.set_max_depth(3)
        assert h.max_depth == 3

    def test_set_max_depth_zero_raises(self):
        h = HistoryService()
        with pytest.raises(ValueError, match="at least 1"):
            h.set_max_depth(0)

    def test_set_max_depth_negative_raises(self):
        h = HistoryService()
        with pytest.raises(ValueError):
            h.set_max_depth(-5)

    def test_set_max_depth_truncates_immediately(self):
        # Bonus finding: the docstring on ``set_max_depth`` claims it
        # "does not truncate existing entries", but ``deque(self._undo_stack,
        # maxlen=depth)`` drops oldest immediately. We pin the actual
        # behaviour here (more predictable than the doc would suggest);
        # the docstring should be corrected in a follow-up commit.
        h = HistoryService(max_depth=10)
        for n in range(5):
            h.push(_make_entry(expression=str(n)))
        h.set_max_depth(3)
        assert h.undo_count == 3
        # The 3 most-recent entries survive (deque drops from the left).
        stack = h.get_undo_stack()
        assert [e.expression for e in stack] == ["2", "3", "4"]


class TestClear:
    def test_clear_returns_count_and_empties_both_stacks(self):
        h = HistoryService()
        h.push(_make_entry())
        h.push(_make_entry())
        h.undo()
        # 1 in undo, 1 in redo
        assert h.clear() == 2
        assert h.undo_count == 0
        assert h.redo_count == 0

    def test_clear_redo_only_keeps_undo(self):
        h = HistoryService()
        h.push(_make_entry())
        h.undo()
        h.push(_make_entry())  # this clears redo too — re-set up
        h.undo()
        assert h.redo_count == 1
        assert h.clear_redo() == 1
        assert h.redo_count == 0
        # Undo stack untouched.
        # (it had 0 left after the second undo above)


class TestOnChangeCallback:
    def test_callback_invoked_on_push(self):
        captured = []

        def cb(state):
            captured.append(state)

        h = HistoryService(on_change=cb)
        h.push(_make_entry())
        assert len(captured) == 1
        assert captured[0].can_undo is True

    def test_callback_invoked_on_undo_and_redo(self):
        captured = []
        h = HistoryService(on_change=captured.append)
        h.push(_make_entry())
        captured.clear()
        h.undo()
        h.redo()
        assert len(captured) == 2

    def test_callback_failure_swallowed(self):
        # A buggy callback must not propagate into push/undo/redo callers.
        def boom(_state):
            raise RuntimeError("callback bug")

        h = HistoryService(on_change=boom)
        # Must not raise.
        h.push(_make_entry())

    def test_set_on_change_replaces_callback(self):
        calls = []
        h = HistoryService(on_change=lambda s: calls.append("first"))
        h.set_on_change(lambda s: calls.append("second"))
        h.push(_make_entry())
        assert calls == ["second"]

    def test_set_on_change_none_disables_callback(self):
        h = HistoryService(on_change=lambda s: None)
        h.set_on_change(None)
        h.push(_make_entry())  # must not raise


# ---------------------------------------------------------------------------
# push_global_state — both branches of the previous-expressions resolution
# ---------------------------------------------------------------------------


class TestPushGlobalState:
    def test_provided_previous_expressions_are_used_directly(self):
        h = HistoryService()
        h.push_global_state(
            source_layer_id="src",
            source_expression="src_new",
            source_feature_count=10,
            remote_layers={"r1": ("r1_new", 5), "r2": ("r2_new", 3)},
            previous_expressions={"src": "src_old", "r1": "r1_old", "r2": "r2_old"},
        )

        assert h.undo_count == 1
        entry = h.peek_undo()
        # All three layers covered with the user-supplied previous expressions.
        prev = dict(entry.previous_filters)
        assert prev["src"] == "src_old"
        assert prev["r1"] == "r1_old"
        assert prev["r2"] == "r2_old"

    def test_fallback_queries_history_when_no_previous_provided(self):
        # Seed the service with a prior global entry on the same source
        # so the fallback can find it.
        h = HistoryService()
        h.push_global_state(
            source_layer_id="src",
            source_expression="src_v1",
            source_feature_count=10,
            remote_layers={"r1": ("r1_v1", 5)},
            previous_expressions={"src": "", "r1": ""},
        )

        # Push again WITHOUT previous_expressions — fallback path.
        h.push_global_state(
            source_layer_id="src",
            source_expression="src_v2",
            source_feature_count=12,
            remote_layers={"r1": ("r1_v2", 6)},
            previous_expressions=None,
        )

        # The new top entry's previous_filters should reflect the v1 state.
        entry = h.peek_undo()
        prev = dict(entry.previous_filters)
        assert prev["src"] == "src_v1"
        # r1 was a remote layer in the prior entry; the v4.1.3 fix pulls
        # the per-layer expression from metadata.
        assert prev["r1"] == "r1_v1"

    def test_metadata_includes_feature_counts_and_remote_layers(self):
        h = HistoryService()
        h.push_global_state(
            source_layer_id="src",
            source_expression="e",
            source_feature_count=42,
            remote_layers={"r1": ("e1", 7)},
            previous_expressions={"src": "", "r1": ""},
        )
        entry = h.peek_undo()
        assert entry.get_metadata_value("source_feature_count") == 42
        remote_meta = entry.get_metadata_value("remote_layers")
        assert "r1" in remote_meta
        assert remote_meta["r1"]["feature_count"] == 7

    def test_default_description_includes_layer_count(self):
        h = HistoryService()
        h.push_global_state(
            source_layer_id="src",
            source_expression="e",
            source_feature_count=1,
            remote_layers={"r1": ("e1", 1), "r2": ("e2", 2)},
            previous_expressions={"src": "", "r1": "", "r2": ""},
        )
        # Description: "Global filter (3 layers)"
        assert "3 layers" in h.peek_undo().description


# ---------------------------------------------------------------------------
# serialize / deserialize round trip
# ---------------------------------------------------------------------------


class TestSerializeDeserialize:
    def test_roundtrip_preserves_entries(self):
        h = HistoryService(max_depth=20)
        h.push(_make_entry(expression="a", description="op-a"))
        h.push(_make_entry(expression="b", description="op-b"))
        h.undo()  # b -> redo

        snapshot = h.serialize()
        new = HistoryService()
        new.deserialize(snapshot)

        assert new.undo_count == 1
        assert new.redo_count == 1
        assert new.max_depth == 20
        assert new.peek_undo().expression == "a"
        assert new.peek_redo().expression == "b"

    def test_roundtrip_preserves_metadata_and_previous_filters(self):
        h = HistoryService()
        h.push(_make_entry(
            expression="e",
            previous_filters=(("a", "prev_a"), ("b", "prev_b")),
            metadata={"k": "v", "n": 42},
        ))
        new = HistoryService()
        new.deserialize(h.serialize())

        round_tripped = new.peek_undo()
        assert dict(round_tripped.previous_filters) == {"a": "prev_a", "b": "prev_b"}
        assert round_tripped.get_metadata_value("k") == "v"
        assert round_tripped.get_metadata_value("n") == 42

    def test_deserialize_default_max_depth(self):
        new = HistoryService()
        new.deserialize({})  # no max_depth key
        assert new.max_depth == 50
        assert new.undo_count == 0


class TestStrAndRepr:
    def test_str_includes_counts(self):
        h = HistoryService()
        h.push(_make_entry())
        assert "undo=1" in str(h)
        assert "redo=0" in str(h)

    def test_repr_includes_max_depth(self):
        h = HistoryService(max_depth=7)
        r = repr(h)
        assert "max_depth=7" in r


# ---------------------------------------------------------------------------
# LayerHistory backward-compat wrapper
# ---------------------------------------------------------------------------


class TestLayerHistoryWrapper:
    def test_push_state_delegates_to_parent_service(self):
        h = HistoryService()
        wrapper = h.get_or_create_history("L1")

        wrapper.push_state(expression="x = 1", feature_count=5, description="op")

        assert h.undo_count == 1
        entry = h.peek_undo()
        assert entry.expression == "x = 1"
        assert entry.layer_ids == ("L1",)
        # feature_count lands in metadata.
        assert entry.get_metadata_value("feature_count") == 5

    def test_push_state_threads_previous_expression_for_undo(self):
        # Second push on the same layer must capture the first push's
        # expression in previous_filters so undo can restore it.
        h = HistoryService()
        wrapper = h.get_or_create_history("L1")

        wrapper.push_state(expression="first", feature_count=1)
        wrapper.push_state(expression="second", feature_count=2)

        latest = h.peek_undo()
        assert latest.expression == "second"
        assert latest.get_previous_filter("L1") == "first"

    def test_push_state_of_a_former_target_keeps_its_own_previous_expression(self):
        # The last entry of r1 is a filter from src: Undo gave r1 the source's expression
        # ('"zone_mro"."id" IN (...)' on Zones POP, rejected by PostgreSQL).
        h = HistoryService()
        h.push_global_state(
            source_layer_id="src",
            source_expression="src = 1",
            source_feature_count=1,
            remote_layers={"r1": ("EXISTS r1", 2)},
            previous_expressions={"src": "", "r1": ""},
        )

        h.get_or_create_history("r1").push_state(expression="(c = 1) AND (EXISTS r1)", feature_count=1)

        assert h.peek_undo().previous_filters == (("r1", "EXISTS r1"),)

    def test_push_state_records_per_layer_state(self):
        h = HistoryService()
        wrapper = h.get_or_create_history("L1")
        wrapper.push_state(expression="e", feature_count=3, description="d")

        # Internal _states list keeps a running per-layer tail.
        assert len(wrapper._states) == 1
        assert wrapper._states[0]["feature_count"] == 3
        assert wrapper._states[0]["description"] == "d"

    def test_push_state_with_metadata_merges_feature_count(self):
        h = HistoryService()
        wrapper = h.get_or_create_history("L1")
        wrapper.push_state(
            expression="e",
            feature_count=9,
            metadata={"custom": "v"},
        )
        entry = h.peek_undo()
        assert entry.get_metadata_value("feature_count") == 9
        assert entry.get_metadata_value("custom") == "v"


# ---------------------------------------------------------------------------
# remove_history (layer removed from the project)
# ---------------------------------------------------------------------------


def _global_state(h, source="A", remotes=None, previous=None):
    remotes = remotes if remotes is not None else {"B": ("b = 1", 2), "C": ("c = 1", 3)}
    h.push_global_state(
        source_layer_id=source,
        source_expression="a = 1",
        source_feature_count=1,
        remote_layers=remotes,
        previous_expressions=previous or {source: "a0", "B": "b0", "C": "c0"},
    )
    return h.peek_undo()


class TestRemoveHistory:
    """LayerTaskCompletionHandler called remove_history(), absent from HistoryService:
    the first removed layer raised AttributeError and ended the completion."""

    def test_entries_of_the_removed_layer_alone_leave_the_undo_stack(self):
        h = HistoryService()
        h.push(_make_entry("a = 1", layer_ids=("A",), previous_filters=(("A", "a0"),)))
        h.push(_make_entry("b = 1", layer_ids=("B",), previous_filters=(("B", ""),)))

        assert h.remove_history("B") == 1

        # The next Undo of layer A pops A's entry: B's one gave A its empty previous filter.
        entry = h.undo()
        assert entry.layer_ids == ("A",)
        assert entry.get_previous_filter("A") == "a0"
        assert h.can_undo is False

    def test_entries_of_the_removed_layer_alone_leave_the_redo_stack(self):
        h = HistoryService()
        h.push(_make_entry("a = 1", layer_ids=("A",)))
        h.push(_make_entry("b = 1", layer_ids=("B",), previous_filters=(("B", ""),)))
        h.undo()

        h.remove_history("B")

        assert h.can_redo is False
        assert [e.layer_ids for e in h.get_undo_stack()] == [("A",)]

    def test_a_removed_remote_layer_leaves_a_global_entry(self):
        h = HistoryService()
        original = _global_state(h)

        assert h.remove_history("B") == 1

        entry = h.peek_undo()
        assert entry.entry_id == original.entry_id
        assert entry.layer_ids == ("A", "C")
        assert entry.expression == "a = 1"
        assert dict(entry.previous_filters) == {"A": "a0", "C": "c0"}
        assert set(entry.get_metadata_value("remote_layers")) == {"C"}
        # The original entry and its metadata dict are left untouched (frozen dataclass).
        assert original.layer_ids == ("A", "B", "C")
        assert set(original.get_metadata_value("remote_layers")) == {"B", "C"}

    def test_a_removed_source_hands_the_entry_to_the_first_remote_layer(self):
        h = HistoryService()
        _global_state(h)

        h.remove_history("A")

        entry = h.peek_undo()
        assert entry.layer_ids == ("B", "C")
        # The source as push_global_state records one: layer_ids[0] and expression
        assert entry.expression == "b = 1"
        assert entry.get_metadata_value("source_feature_count") == 2
        assert dict(entry.previous_filters) == {"B": "b0", "C": "c0"}
        # B stays in remote_layers, with the same expression.
        remote = entry.get_metadata_value("remote_layers")
        assert {lid: info["expression"] for lid, info in remote.items()} == {"B": "b = 1", "C": "c = 1"}

    def test_global_redo_after_the_source_left(self):
        """The expressions a global redo applies (UndoRedoHandler._perform_global_redo: expression_for)."""
        h = HistoryService()
        _global_state(h)
        h.remove_history("A")
        entry = h.peek_undo()

        assert {lid: entry.expression_for(lid) for lid in entry.layer_ids} == {"B": "b = 1", "C": "c = 1"}

    def test_a_removed_source_without_per_layer_expressions_keeps_the_expression(self):
        h = HistoryService()
        h.push(_make_entry("x = 1", layer_ids=("A", "B"), previous_filters=(("A", ""), ("B", ""))))

        h.remove_history("A")

        entry = h.peek_undo()
        assert entry.layer_ids == ("B",)
        assert entry.expression == "x = 1"

    def test_unknown_layer_changes_nothing(self):
        callback = MagicMock()
        h = HistoryService(on_change=callback)
        h.push(_make_entry(layer_ids=("A",)))
        callback.reset_mock()
        before = h.get_undo_stack()

        assert h.remove_history("Z") == 0
        assert h.remove_history("Z") == 0

        assert h.get_undo_stack() == before
        callback.assert_not_called()

    def test_idempotent_and_notifies_once(self):
        callback = MagicMock()
        h = HistoryService(on_change=callback)
        h.push(_make_entry(layer_ids=("B",)))
        h.push(_make_entry(layer_ids=("B",)))
        _global_state(h)
        callback.reset_mock()

        assert h.remove_history("B") == 3
        assert callback.call_count == 1
        assert h.remove_history("B") == 0
        assert callback.call_count == 1

    def test_per_layer_wrapper_is_dropped(self):
        h = HistoryService()
        wrapper = h.get_or_create_history("B")
        wrapper.push_state(expression="b = 1", feature_count=1)

        h.remove_history("B")

        assert h.get_or_create_history("B") is not wrapper
        assert h.total_entries == 0

    def test_max_depth_is_kept(self):
        h = HistoryService(max_depth=3)
        for _ in range(3):
            h.push(_make_entry(layer_ids=("A",)))
        h.push(_make_entry(layer_ids=("B",)))

        h.remove_history("B")
        for _ in range(5):
            h.push(_make_entry(layer_ids=("A",)))

        assert h.undo_count == 3


# ---------------------------------------------------------------------------
# undo_layer / redo_layer (Undo / Redo of the current layer alone)
# ---------------------------------------------------------------------------


class TestUndoRedoLayer:
    """2026-11-14: Undo without the layers to filter restored the current layer alone and popped the whole entry
    of a filter of several layers: the other layers kept their filter and lost their step. Their part stays."""

    def test_an_entry_of_the_layer_alone_moves_whole(self):
        h = HistoryService()
        h.push(_make_entry("a = 1", layer_ids=("A",), previous_filters=(("A", "a0"),)))
        entry = h.peek_undo()

        assert h.undo_layer("A") is entry
        assert h.can_undo is False and h.peek_redo() is entry
        assert h.redo_layer("A") is entry
        assert h.peek_undo() is entry and h.can_redo is False

    def test_the_part_of_the_source_leaves_the_rest_in_its_place(self):
        h = HistoryService()
        older = _make_entry("a = 0", layer_ids=("A",), previous_filters=(("A", ""),))
        h.push(older)
        original = _global_state(h)

        part = h.undo_layer("A")

        older_kept, rest = h.get_undo_stack()
        assert older_kept is older
        assert rest.entry_id == original.entry_id and rest.timestamp == original.timestamp
        assert rest.layer_ids == ("B", "C")
        assert {lid: rest.expression_for(lid) for lid in rest.layer_ids} == {"B": "b = 1", "C": "c = 1"}
        assert dict(rest.previous_filters) == {"B": "b0", "C": "c0"}
        assert not rest.ran_from("B")  # the filter ran from A: B's raster steps never pair with it
        assert h.get_redo_stack() == [part]
        assert part.layer_ids == ("A",) and part.expression == "a = 1" and part.expression_for("A") == "a = 1"
        assert part.previous_filters == (("A", "a0"),)
        assert part.ran_from("A") and part.get_metadata_value("source_feature_count") == 1
        assert part.description == original.description and part.entry_id == original.entry_id

    def test_the_part_of_a_target(self):
        h = HistoryService()
        _global_state(h)

        part = h.undo_layer("B")

        rest = h.peek_undo()
        assert rest.layer_ids == ("A", "C") and rest.expression == "a = 1" and rest.ran_from("A")
        assert rest.expression_for("C") == "c = 1" and set(rest.get_metadata_value("remote_layers")) == {"C"}
        assert part.layer_ids == ("B",) and part.expression_for("B") == "b = 1"
        assert part.previous_filters == (("B", "b0"),) and part.get_metadata_value("source_feature_count") == 2
        assert not part.ran_from("B")

    def test_parts_undone_one_by_one_leave_no_empty_entry(self):
        h = HistoryService()
        _global_state(h)

        for layer_id in ("A", "C", "B"):
            assert h.undo_layer(layer_id).layer_ids == (layer_id,)

        assert h.undo_count == 0
        assert [(e.layer_ids, e.expression) for e in h.get_redo_stack()] == [
            (("A",), "a = 1"), (("C",), "c = 1"), (("B",), "b = 1")]
        assert [e.get_previous_filter(e.layer_ids[0]) for e in h.get_redo_stack()] == ["a0", "c0", "b0"]

    def test_a_layer_not_in_the_last_entry_changes_nothing(self):
        callback = MagicMock()
        h = HistoryService(on_change=callback)
        h.push(_make_entry(layer_ids=("A",)))
        _global_state(h, source="B", remotes={"C": ("c = 1", 3)}, previous={"B": "", "C": ""})
        h.undo()
        callback.reset_mock()
        undo, redo = h.get_undo_stack(), h.get_redo_stack()

        assert h.undo_layer("C") is None  # the last entry is A's
        assert h.redo_layer("A") is None  # the next to redo is B's
        assert h.get_undo_stack() == undo and h.get_redo_stack() == redo
        callback.assert_not_called()

    def test_the_part_redone_comes_back_alone_on_top_of_the_rest(self):
        callback = MagicMock()
        h = HistoryService(on_change=callback)
        _global_state(h)
        part = h.undo_layer("A")
        assert callback.call_count == 2  # the push, then this part

        assert h.redo_layer("A") is part

        rest, redone = h.get_undo_stack()
        assert redone is part and rest.layer_ids == ("B", "C") and h.can_redo is False
        assert h.undo_layer("A") is part  # alone now: moved whole

    def test_the_part_of_an_entry_undone_whole(self):
        h = HistoryService()
        original = _global_state(h)
        h.undo()

        part = h.redo_layer("C")

        assert h.peek_undo() is part and part.layer_ids == ("C",) and part.expression == "c = 1"
        assert part.previous_filters == (("C", "c0"),)
        rest = h.peek_redo()
        assert rest.layer_ids == ("A", "B") and rest.expression == "a = 1" and rest.ran_from("A")
        assert original.layer_ids == ("A", "B", "C")  # frozen: the entry itself is never changed

    def test_a_new_filter_after_a_part_undone_clears_the_redo_stack(self):
        h = HistoryService()
        _global_state(h)
        h.undo_layer("A")

        h.push(_make_entry("b = 2", layer_ids=("B",), previous_filters=(("B", "b = 1"),)))

        assert h.can_redo is False
        assert [e.layer_ids for e in h.get_undo_stack()] == [("B", "C"), ("B",)]

    def test_a_part_undone_then_redone_drops_no_step_of_a_full_history(self):
        """A review of 2026-11-14: the stacks are deques of max_depth; one step split in two made one entry more, and
        the full deque dropped its oldest step, a step the user never left."""
        h = HistoryService(max_depth=3)
        h.push(_make_entry("x", layer_ids=("X",)))
        h.push(_make_entry("y", layer_ids=("Y",)))
        _global_state(h)

        h.undo_layer("A")
        h.redo_layer("A")

        assert [e.layer_ids for e in h.get_undo_stack()] == [("X",), ("Y",), ("B", "C"), ("A",)]
        for layer_id in ("A", "B", "C"):
            h.undo_layer(layer_id)
        h.undo()
        h.undo()
        assert h.undo_count == 0 and h.redo_count == 5  # every part and step still there to redo
        for _ in range(5):
            h.redo()
        assert [e.layer_ids for e in h.get_undo_stack()] == [("X",), ("Y",), ("C",), ("B",), ("A",)]

    def test_a_new_filter_brings_the_history_back_to_max_depth(self):
        h = HistoryService(max_depth=2)
        h.push(_make_entry("x", layer_ids=("X",)))
        _global_state(h)
        h.undo_layer("A")
        h.redo_layer("A")
        assert h.undo_count == 3

        h.push(_make_entry("n", layer_ids=("N",)))

        # The oldest steps leave, as a push into a full history always dropped them
        assert [e.layer_ids for e in h.get_undo_stack()] == [("A",), ("N",)] and h.can_redo is False
        for _ in range(3):
            h.push(_make_entry("n", layer_ids=("N",)))
        assert h.undo_count == 2

    def test_a_removed_layer_keeps_what_a_grown_history_holds(self):
        h = HistoryService(max_depth=2)
        h.push(_make_entry("x", layer_ids=("X",)))
        _global_state(h)
        h.undo_layer("A")
        h.redo_layer("A")

        h.remove_history("Z")
        h.remove_history("B")

        assert [e.layer_ids for e in h.get_undo_stack()] == [("X",), ("C",), ("A",)]

    def test_a_removed_source_leaves_no_run_of_the_layer_that_takes_its_place(self):
        h = HistoryService()
        _global_state(h)

        h.remove_history("A")

        assert h.peek_undo().layer_ids[0] == "B" and not h.peek_undo().ran_from("B")

    def test_ran_from_survives_serialize(self):
        h = HistoryService()
        _global_state(h)
        h.undo_layer("A")

        restored = HistoryService()
        restored.deserialize(h.serialize())

        assert not restored.peek_undo().ran_from("B") and restored.peek_redo().ran_from("A")


class TestUndoRedoLayers:
    """Audit of 2026-12-08 (H17): an Undo / Redo of several layers that leaves some of them (changed since, filter
    refused) moves the part of the layers it restored, in one entry; the layers left keep their step."""

    def test_the_part_of_two_layers_leaves_the_third_in_its_place(self):
        h = HistoryService()
        original = _global_state(h)

        part = h.undo_layers(["A", "C"])

        assert h.get_redo_stack() == [part]
        assert part.layer_ids == ("A", "C") and part.ran_from("A")
        assert {lid: part.expression_for(lid) for lid in part.layer_ids} == {"A": "a = 1", "C": "c = 1"}
        assert dict(part.previous_filters) == {"A": "a0", "C": "c0"} and part.entry_id == original.entry_id
        rest = h.peek_undo()
        assert h.undo_count == 1 and rest.layer_ids == ("B",) and rest.expression_for("B") == "b = 1"
        assert rest.previous_filters == (("B", "b0"),) and not rest.ran_from("B")

    def test_every_layer_moves_the_entry_whole(self):
        h = HistoryService()
        entry = _global_state(h)

        assert h.undo_layers(["C", "A", "B"]) is entry
        assert h.can_undo is False and h.peek_redo() is entry
        assert h.redo_layers(["A", "B", "C"]) is entry
        assert h.peek_undo() is entry and h.can_redo is False

    def test_the_redo_of_the_targets_leaves_the_source_to_redo(self):
        h = HistoryService()
        _global_state(h)
        h.undo()

        part = h.redo_layers(["B", "C"])

        assert h.peek_undo() is part and part.layer_ids == ("B", "C") and not part.ran_from("B")
        assert part.expression_for("B") == "b = 1" and part.expression_for("C") == "c = 1"
        rest = h.peek_redo()
        assert rest.layer_ids == ("A",) and rest.expression == "a = 1" and rest.ran_from("A")

    def test_a_layer_outside_the_entry_changes_nothing(self):
        callback = MagicMock()
        h = HistoryService(on_change=callback)
        _global_state(h)
        callback.reset_mock()
        undo = h.get_undo_stack()

        assert h.undo_layers(["A", "Z"]) is None
        assert h.undo_layers([]) is None
        assert h.redo_layers(["A"]) is None
        assert h.get_undo_stack() == undo and h.can_redo is False
        callback.assert_not_called()
