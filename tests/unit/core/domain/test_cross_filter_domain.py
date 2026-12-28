# -*- coding: utf-8 -*-
"""FilterMate 5 pure domain: layer kinds, cross filter rules, filter states, raster selection."""
import pytest

from filtermate_core.domain.layer_kind import LayerKind, kind_label
from filtermate_core.domain.cross_filter import (
    CoverageSide,
    CrossFilterRequest,
    TargetSpec,
    build_in_expression,
    combine_subset,
    coverage_ratio_ok,
    coverage_side_for_predicates,
    predicate_methods,
    selection_subset,
)
from filtermate_core.domain.filter_state import CrossOperation, CrossOperationHistory, LayerSnapshot
from filtermate_core.domain.raster_filter_criteria import RasterSelection, RasterSelectionMode
from filtermate_core.domain.raster_support import (
    RASTER_GEOMETRY_TYPE,
    build_raster_layer_properties,
    ensure_raster_layer_properties,
    supports_raster_filtering,
)
from filtermate_core.domain.point_cloud_support import CLASS_PRESETS, LIDAR_HD_CLASS_NAMES, asprs_class_label

pytestmark = pytest.mark.unit


class TestLayerKind:
    def test_flags(self):
        assert LayerKind.VECTOR.is_vector and not LayerKind.VECTOR.is_coverage
        assert LayerKind.RASTER.is_coverage and LayerKind.POINT_CLOUD.is_coverage
        assert not LayerKind.OTHER.is_coverage

    def test_labels(self):
        assert kind_label(LayerKind.POINT_CLOUD) == "Point cloud"
        assert kind_label(LayerKind.OTHER) == "Other"


class TestPredicates:
    def test_labels_map_to_methods(self):
        assert predicate_methods(["Intersect", "Are within", "Contain"]) == ["intersects", "within", "contains"]

    def test_default_is_intersects(self):
        assert predicate_methods([]) == ["intersects"]
        assert predicate_methods(["nonsense"]) == ["intersects"]

    def test_duplicates_removed(self):
        assert predicate_methods(["Intersect", "intersects"]) == ["intersects"]

    @pytest.mark.parametrize("predicates,side", [
        ([], CoverageSide.INSIDE),
        (["Intersect"], CoverageSide.INSIDE),
        (["Are within", "Touch"], CoverageSide.INSIDE),
        (["Disjoint"], CoverageSide.OUTSIDE),
        (["Disjoint", "Intersect"], CoverageSide.ALL),
    ])
    def test_coverage_side(self, predicates, side):
        assert coverage_side_for_predicates(predicates) is side

    def test_request_side_and_targets(self):
        request = CrossFilterRequest(
            "src", LayerKind.RASTER,
            targets=(TargetSpec("a", LayerKind.VECTOR), TargetSpec("b", LayerKind.POINT_CLOUD), TargetSpec("c", LayerKind.VECTOR)),
            predicates=("Disjoint",),
        )
        assert request.side is CoverageSide.OUTSIDE
        assert [t.layer_id for t in request.targets_of(LayerKind.VECTOR)] == ["a", "c"]
        assert request.methods == ["disjoint"]


class TestCoverage:
    def test_disabled(self):
        assert coverage_ratio_ok(100, 0, 0)
        assert coverage_ratio_ok(100, 0, None)

    def test_threshold(self):
        assert coverage_ratio_ok(100, 50, 50)
        assert not coverage_ratio_ok(100, 49.9, 50)

    def test_zero_area_target_passes(self):
        assert coverage_ratio_ok(0, 0, 50)


class TestSubsets:
    def test_in_expression_numbers(self):
        assert build_in_expression("fid", [3, 1, 3]) == '"fid" IN (3, 1)'

    def test_in_expression_strings_escaped(self):
        assert build_in_expression("code", ["a'b"]) == '"code" IN (\'a\'\'b\')'

    def test_in_expression_raw_field(self):
        assert build_in_expression("FID", [1, 2], raw_field=True) == "FID IN (1, 2)"

    def test_in_expression_empty_is_false(self):
        assert build_in_expression("fid", []) == "1 = 0"

    @pytest.mark.parametrize("previous,operator,expected", [
        ("", "AND", "x"),
        ("", "OR", "x"),
        ("", None, "x"),
        ("", "AND NOT", "NOT (\nx\n)"),   # 2026-11-12: taken out of the whole layer (it kept only x)
        ("a = 1", None, "x"),
        ("a = 1", "AND", "(a = 1) AND (x)"),
        ("a = 1", "OR", "(a = 1) OR (x)"),
        ("a = 1", "AND NOT", "(a = 1) AND NOT (x)"),
        ("a = 1", "XOR", "x"),
    ])
    def test_combine(self, previous, operator, expected):
        assert combine_subset(previous, "x", operator) == expected

    @pytest.mark.parametrize("previous,new,operator,expected", [
        # 2026-11-12: the targets follow the selection, the operator applies to the source only
        ("", "x", "AND NOT", "x"),
        ("a = 1", "x", "AND NOT", "(a = 1) AND (x)"),   # read through the old subset, as the dock selects
        ("a = 1", "x", "AND", "(a = 1) AND (x)"),       # the subset of the source itself
        ("a = 1", "x", "OR", "x"),                      # read on the whole layer
        ("a = 1", "x", None, "x"),
        ("", "x", "AND", "x"),
        ("a = 1", "", "AND NOT", "a = 1"),              # no new criteria: the source is not changed
        ("", "", None, ""),
    ])
    def test_selection(self, previous, new, operator, expected):
        assert selection_subset(previous, new, operator) == expected


class TestSnapshotsAndHistory:
    def _snap(self, layer_id, source, derived=False, original=""):
        return LayerSnapshot(layer_id, "raster", source=source, provider="gdal", derived=derived, original_source=original, original_provider="gdal" if original else "")

    def test_snapshot_roundtrip(self):
        snap = self._snap("r", "/c/cut.vrt", True, "/c/mnt.tif")
        assert LayerSnapshot.from_dict(snap.to_dict()) == snap
        assert snap.base_source == "/c/mnt.tif" and snap.base_provider == "gdal"
        assert self._snap("r", "/c/mnt.tif").base_source == "/c/mnt.tif"

    def test_from_dict_ignores_unknown_keys(self):
        assert LayerSnapshot.from_dict({"layer_id": "x", "kind": "vector", "future": 1}).layer_id == "x"

    def test_undo_redo_per_source(self):
        history = CrossOperationHistory()
        before, after = self._snap("r", "/mnt.tif"), self._snap("r", "/cut.vrt", True, "/mnt.tif")
        op = CrossOperation("src", ((before, after),))
        history.push(op)
        assert history.can_undo("src") and not history.can_undo("other")
        assert history.undo("src") is op
        assert history.can_redo("src") and not history.can_undo("src")
        assert history.redo("src") is op
        history.push(CrossOperation("src", ((after, before),)))
        assert not history.can_redo("src")

    def test_sources_with_a_history(self):
        """The history of the project lists every source: those with an operation to undo or to redo only."""
        history = CrossOperationHistory()
        assert history.sources() == []
        change = ((self._snap("r", "a"), self._snap("r", "b")),)
        for key in ("first", "second", "third"):
            history.push(CrossOperation(key, change))
        history.undo("second")  # to redo: listed
        history.undo("third")
        history.redo("third")
        history.clear_source("first")
        history.undo("third")
        history.redo("third")
        assert history.sources() == ["second", "third"]
        history.push(CrossOperation("emptied", change))
        history.undo("emptied")
        history.push(CrossOperation("emptied", ()))  # ignored: its redo stays
        history.forget_layer("r")  # nothing left anywhere
        assert history.sources() == []

    def test_empty_operation_ignored(self):
        history = CrossOperationHistory()
        history.push(CrossOperation("src", ()))
        assert not history.can_undo("src")

    def test_depth_and_forget(self):
        history = CrossOperationHistory(max_depth=2)
        for i in range(3):
            history.push(CrossOperation("src", ((self._snap(f"r{i}", "a"), self._snap(f"r{i}", "b")),)))
        assert history.peek_undo("src").layer_ids == ("r2",)
        history.forget_layer("r2")
        assert history.peek_undo("src").layer_ids == ("r1",)
        history.clear()
        assert not history.can_undo("src")

    def test_forget_keeps_the_other_layers_of_an_operation(self):
        history = CrossOperationHistory()
        first = CrossOperation("v", ((self._snap("r2", "a"), self._snap("r2", "b")),))
        second = CrossOperation("v", ((self._snap("r1", "a"), self._snap("r1", "b")),
                                      (self._snap("r2", "b"), self._snap("r2", "c"))))
        r1_alone = CrossOperation("v2", ((self._snap("r1", "a"), self._snap("r1", "b")),))
        for operation in (first, second, r1_alone):
            history.push(operation)
        history.undo("v")  # second is on the redo stack
        history.forget_layer("r1")
        kept = history.peek_redo("v")
        assert kept.op_id == second.op_id and kept.layer_ids == ("r2",)
        assert kept.changes == second.changes[1:]
        assert history.peek_undo("v") is first
        assert not history.can_undo("v2")  # nothing left of an operation on the removed layer alone

    def test_forget_keeps_a_turn_that_did_something_else(self):
        """2026-11-12: a turn of the agent that filtered the removed layer and styled another one stays undoable."""
        history = CrossOperationHistory()
        turn = CrossOperation("agent", ((self._snap("a", "x"), self._snap("a", "y")),),
                              effects=(("style", "b", "<old/>", "<new/>", "B"),
                                       ("selection", "a", (1,), (1, 2)), ("notes", "", ("n",), ("n", "m"))))
        history.push(turn)
        history.forget_layer("a")
        kept = history.peek_undo("agent")
        assert kept.op_id == turn.op_id and kept.changes == ()
        # What the turn did to the removed layer goes with it, as its filter did; the rest stays.
        assert kept.effects == (("style", "b", "<old/>", "<new/>", "B"), ("notes", "", ("n",), ("n", "m")))

    def test_forget_drops_a_turn_that_only_touched_the_removed_layer(self):
        history = CrossOperationHistory()
        history.push(CrossOperation("agent", ((self._snap("a", "x"), self._snap("a", "y")),),
                                    effects=(("style", "a", "<old/>", "<new/>", "A"),)))
        history.forget_layer("a")
        assert not history.can_undo("agent")

    def test_forget_keeps_the_layer_a_turn_added(self):
        """Undoing a turn removes the layer it added: the turn, now to redo, must still bring it back.

        2026-11-12: with its filter too. A raster added then clipped in the same turn keeps its derived file alive
        through the changes of the turn (history_sources reads them): dropped, the cache deleted the file and redo
        loaded a layer pointing to nothing.
        """
        history = CrossOperationHistory()
        clipped = LayerSnapshot("new", "raster", source="/cache/cut.vrt", provider="gdal", derived=True,
                                original_source="/data/dem.tif", original_provider="gdal")
        turn = CrossOperation("agent", ((self._snap("new", "/data/dem.tif"), clipped),),
                              effects=(("added", "new", "<qlr/>", ((), 0), "New"), ("style", "new", "<a/>", "<b/>", "New")))
        history.push(turn)
        history.undo("agent")
        history.forget_layer("new")  # what removing the added layer on undo triggers
        assert history.peek_redo("agent") is turn  # nothing of the layer is forgotten
        assert "/cache/cut.vrt" in {after.source for _before, after in history.peek_redo("agent").changes}

    def test_forget_keeps_the_layer_a_turn_removed(self):
        """2026-12-28: a turn that copied a layer of a service then removed it. Its Redo removes it again: what it had
        done to it before was forgotten there, and the next Undo brought it back on its copy, without its filter."""
        history = CrossOperationHistory()
        turn = CrossOperation("agent", ((self._snap("a", "x"), self._snap("a", "y")),),
                              effects=(("removed", "a", "<qlr/>", ((), 0), "A"), ("local_copy", "a", "{}", "{}", "A")))
        history.push(turn)
        history.forget_layer("a")
        assert history.peek_undo("agent") is turn
        history.forget_layer("b")
        assert history.peek_undo("agent") is turn


class TestRasterSelection:
    def test_segmentation_settings_survive_serialization(self):
        selection = RasterSelection(minimum=0, seeds=((1, 2),), object_opening=3, fill_holes=False)
        assert RasterSelection.from_dict(selection.to_dict()) == selection
        legacy = RasterSelection.from_dict({"minimum": 0})
        assert legacy.object_opening == 1 and legacy.fill_holes

    @pytest.mark.parametrize("opening", [-1, 5, 1.5, True, "2", None])
    def test_invalid_separation_is_rejected(self, opening):
        with pytest.raises(ValueError, match="opening"):
            RasterSelection(minimum=0, object_opening=opening)

    def test_unbounded_seed_still_selects_a_spatial_object(self):
        assert not RasterSelection(seeds=((1, 2),)).is_empty

    @pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
    def test_nonfinite_values_and_ratios_are_rejected(self, value):
        assert not RasterSelection(minimum=0).keeps(value)
        with pytest.raises(ValueError):
            RasterSelection(minimum=0, seeds=((1, 2),), similar=(0.5, value))

    def test_seeds_are_points_in_order_without_duplicates(self):
        sel = RasterSelection(minimum=1, seeds=[[1, 2], (3.5, 4), (1.0, 2.0)])
        assert sel.seeds == ((1.0, 2.0), (3.5, 4.0))
        with pytest.raises(ValueError):
            RasterSelection(minimum=1, seeds=[(1, float("nan"))])
        with pytest.raises(ValueError):
            RasterSelection(minimum=1, seeds=[(1, 2, 3)])

    def test_seeds_round_trip_and_older_dicts(self):
        sel = RasterSelection(mode=RasterSelectionMode.EXPRESSION, expression='"o@1" > 3', seeds=((10.0, 20.0),))
        assert sel.to_dict()["seeds"] == [[10.0, 20.0]]
        assert RasterSelection.from_dict(sel.to_dict()) == sel
        assert "seeds" not in RasterSelection(minimum=1).to_dict()  # same dict as before without detection
        assert RasterSelection.from_dict({"mode": "range", "minimum": 1}).seeds == ()

    def test_objects_have_one_seed_each_and_give_the_seeds(self):
        pool = RasterSelection(mode=RasterSelectionMode.CLASSES, classes=frozenset({1}), seeds=((1, 2),))
        roof = RasterSelection(mode=RasterSelectionMode.CLASSES, classes=frozenset({2}), seeds=((3, 4),))
        both = RasterSelection(mode=RasterSelectionMode.CLASSES, classes=frozenset({1, 2}), objects=(pool, roof))
        assert both.seeds == ((1.0, 2.0), (3.0, 4.0))
        assert RasterSelection.from_dict(both.to_dict()) == both
        with pytest.raises(ValueError):
            RasterSelection(minimum=1, objects=(RasterSelection(minimum=1),))  # an object without its seed

    def test_seeds_are_described(self):
        sel = RasterSelection(minimum=1, maximum=2, seeds=((0, 0), (1, 1)))
        assert sel.describe() == "band 1 in [1 ; 2] · object(s) under 2 click(s)"

    def test_similar_objects_ratios(self):
        # 2026-10-18: "similar objects" keeps every patch whose area is like the clicked objects'.
        sel = RasterSelection(minimum=1, seeds=((0, 0),), similar=(2, 0.5))
        assert sel.similar == (0.5, 2.0)  # ordered
        assert sel.to_dict()["similar"] == [0.5, 2.0]
        assert RasterSelection.from_dict(sel.to_dict()) == sel
        assert "similar" not in RasterSelection(minimum=1, seeds=((0, 0),)).to_dict()
        # The shape (compactness within the ratios) only applies to similar objects.
        shaped = RasterSelection(minimum=1, seeds=((0, 0),), similar=(0.5, 2), shape=True)
        assert shaped.shape and shaped.to_dict()["shape"] is True and "and in shape" in shaped.describe()
        assert RasterSelection.from_dict(shaped.to_dict()) == shaped
        assert "shape" not in sel.to_dict() and "in shape" not in sel.describe()
        assert not RasterSelection(minimum=1, seeds=((0, 0),), shape=True).shape
        assert sel.describe().endswith("objects like the one(s) under 1 click(s), ×0.5 to ×2 in area")
        with pytest.raises(ValueError):
            RasterSelection(minimum=1, similar=(0.5, 2))  # without a clicked object
        with pytest.raises(ValueError):
            RasterSelection(minimum=1, seeds=((0, 0),), similar=(0, 2))
        with pytest.raises(ValueError):
            RasterSelection(minimum=1, seeds=((0, 0),), similar=(1,))

    def test_range_formula_and_keeps(self):
        sel = RasterSelection(band=2, minimum=200.0, maximum=260.5)
        assert sel.to_calc_formula("mnt") == '("mnt@2" >= 200 AND "mnt@2" <= 260.5)'
        assert sel.keeps(200) and sel.keeps(260.5) and not sel.keeps(261)

    def test_open_range(self):
        assert RasterSelection(minimum=10).to_calc_formula("r") == '("r@1" >= 10)'
        assert RasterSelection().is_empty
        assert RasterSelection().to_calc_formula("r") == "1"

    def test_classes(self):
        sel = RasterSelection(mode=RasterSelectionMode.CLASSES, classes=frozenset({6, 2}))
        assert sel.to_calc_formula("ocs") == '("ocs@1" = 2 OR "ocs@1" = 6)'
        assert sel.keeps(2.0) and not sel.keeps(3)
        assert RasterSelection(mode=RasterSelectionMode.CLASSES).is_empty

    def test_expression(self):
        sel = RasterSelection(mode=RasterSelectionMode.EXPRESSION, expression=' "a@1" > 3 ')
        assert sel.to_calc_formula("ignored") == '("a@1" > 3)'
        with pytest.raises(ValueError):
            sel.keeps(1)

    def test_validation(self):
        with pytest.raises(ValueError):
            RasterSelection(band=0)
        with pytest.raises(ValueError):
            RasterSelection(minimum=5, maximum=1)

    def test_roundtrip_and_describe(self):
        sel = RasterSelection(mode=RasterSelectionMode.CLASSES, classes=frozenset({1, 3}))
        assert RasterSelection.from_dict(sel.to_dict()) == sel
        assert "classes 1, 3" in sel.describe()
        assert "[200 ; +∞]" in RasterSelection(minimum=200.0).describe()


class TestRasterSupport:
    def test_supports(self):
        assert supports_raster_filtering(32200, True)
        assert not supports_raster_filtering(32199, True)
        assert not supports_raster_filtering(34000, False)
        assert not supports_raster_filtering(True, True)
        assert not supports_raster_filtering(34000, True, has_raster_type=False)

    def test_template_and_ensure(self):
        props = build_raster_layer_properties("id1", "mnt", "EPSG:2154", "gdal", True)
        assert props["infos"]["layer_geometry_type"] == RASTER_GEOMETRY_TYPE
        assert props["infos"]["raster_provider"] == "gdal"
        assert props["exploring"]["is_linking"] is True
        assert props["filtering"]["geometric_predicates"] == []
        stored = {"infos": {"layer_id": "id1"}, "exploring": "broken"}
        assert ensure_raster_layer_properties(stored, props)
        assert stored["exploring"]["is_tracking"] is False
        assert stored["filtering"]["buffer_type"] == "Round"
        assert not ensure_raster_layer_properties(stored, props)


class TestLidarHdClasses:
    def test_labels(self):
        assert asprs_class_label(66) == "66 - Virtual point"
        assert asprs_class_label(2) == "2 - Ground"
        assert asprs_class_label(200) == "200 - Class 200"
        assert set(LIDAR_HD_CLASS_NAMES) == {64, 65, 66, 67}
        assert CLASS_PRESETS["Buildings"] == (6,)


class TestHistoryTrimming:
    def _op(self, source, layer, name):
        snap = LayerSnapshot(layer, "raster", source=f"/c/{name}.vrt", provider="gdal")
        return CrossOperation(source, ((snap, snap),), description=name)

    def _names(self, history):
        return sorted(op.description for op in history.operations())

    def test_operations_lists_undo_and_redo(self):
        history = CrossOperationHistory()
        history.push(self._op("a", "r", "1"))
        history.push(self._op("a", "r", "2"))
        history.undo("a")
        assert self._names(history) == ["1", "2"]

    def test_drop_oldest_across_sources(self):
        history = CrossOperationHistory()
        for source, name in (("a", "1"), ("b", "2"), ("a", "3")):
            history.push(self._op(source, "r", name))
        assert history.oldest().description == "1"
        step = history.drop_oldest()
        assert step.operation.description == "1" and step.from_undo
        assert history.drop_oldest().operation.description == "2"
        assert not history.can_undo("b")
        assert history.drop_oldest().operation.description == "3"
        assert history.drop_oldest() is None and history.oldest() is None

    def test_drop_keeps_undo_and_redo_order(self):
        history = CrossOperationHistory()
        for name in ("1", "2", "3"):
            history.push(self._op("a", "r", name))
        history.undo("a")  # 3 to redo
        history.undo("a")  # 2 to redo
        assert history.drop_oldest().operation.description == "1"
        assert history.redo("a").description == "2"
        assert history.redo("a").description == "3"

    def test_redo_bottom_is_the_furthest_step(self):
        history = CrossOperationHistory()
        history.push(self._op("a", "r", "1"))
        history.push(self._op("a", "r", "2"))
        history.undo("a")
        history.undo("a")  # redo stack: [2, 1]
        step = history.drop_oldest()
        assert step.operation.description == "2" and not step.from_undo
        assert history.redo("a").description == "1"

    def test_holds_limits_the_stacks_considered(self):
        history = CrossOperationHistory()
        history.push(self._op("a", "r", "1"))
        history.push(self._op("b", "p", "2"))
        holds = lambda op: op.description == "2"  # noqa: E731
        assert history.oldest(holds).description == "2"
        assert history.drop_oldest(holds).operation.description == "2"
        assert history.drop_oldest(holds) is None and history.can_undo("a")


def test_bbox_is_tested_by_bounding_boxes():
    assert predicate_methods(["BBOX"]) == ["boundingBoxIntersects"]


def test_bbox_keeps_the_inside_of_a_coverage_and_with_disjoint_all_of_it():
    assert coverage_side_for_predicates(["BBOX"]) is CoverageSide.INSIDE
    assert coverage_side_for_predicates(["BBOX", "Disjoint"]) is CoverageSide.ALL
