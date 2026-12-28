# -*- coding: utf-8 -*-
"""
2026-10-17: a canceled filter task applies nothing and reports nothing, even when its run() completed.

A second click on Filter cancels the running task; it completed anyway and
its finished() applied the subsets it had queued (before or after the new
task's), and showed its success message. A PostgreSQL query interrupted by
the cancel is no error to show either.
"""
import ast
import importlib.util
import logging
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

PLUGIN_ROOT = Path(__file__).resolve().parents[4]
ROOT = "filter_mate"


def _package(name):
    module = types.ModuleType(name)
    module.__path__ = []
    return module


def _load():
    log_module = types.ModuleType(f"{ROOT}.infrastructure.logging")
    log_module.setup_logger = lambda *args, **kwargs: logging.getLogger("fm_test_finished_canceled")
    config_module = types.ModuleType(f"{ROOT}.config.config")
    config_module.ENV_VARS = {}
    completion = types.ModuleType(f"{ROOT}.core.tasks.task_completion_handler")
    for name in ("display_warning_messages", "should_skip_subset_application", "apply_pending_subset_requests",
                 "schedule_canvas_refresh", "cleanup_memory_layer"):
        setattr(completion, name, MagicMock())
    stubs = {
        ROOT: _package(ROOT),
        f"{ROOT}.core": _package(f"{ROOT}.core"),
        f"{ROOT}.core.tasks": _package(f"{ROOT}.core.tasks"),
        f"{ROOT}.core.tasks.task_completion_handler": completion,
        f"{ROOT}.infrastructure": _package(f"{ROOT}.infrastructure"),
        f"{ROOT}.infrastructure.logging": log_module,
        f"{ROOT}.config": _package(f"{ROOT}.config"),
        f"{ROOT}.config.config": config_module,
    }
    saved = {key: sys.modules.get(key) for key in stubs}
    sys.modules.update(stubs)
    try:
        spec = importlib.util.spec_from_file_location(
            f"{ROOT}.core.tasks._fm_test_finished_canceled", PLUGIN_ROOT / "core" / "tasks" / "finished_handler.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value


@pytest.fixture
def finished(monkeypatch):
    module = _load()
    apply = MagicMock(return_value=1)
    monkeypatch.setattr(module, "apply_pending_subset_requests", apply)
    iface = MagicMock()
    qgis_utils = types.ModuleType("qgis.utils")
    qgis_utils.iface = iface
    monkeypatch.setitem(sys.modules, "qgis.utils", qgis_utils)
    handler = module.FinishedHandler()
    for name in ("_release_task_caches", "_log_task_bridge_metrics"):
        monkeypatch.setattr(handler, name, MagicMock())

    cleanup_mv, cleanup_canceled = MagicMock(), MagicMock()

    project = MagicMock()
    project.mapLayer.side_effect = lambda layer_id: MagicMock()  # every target still in the project
    monkeypatch.setattr(module, "QgsProject", MagicMock(instance=MagicMock(return_value=project)))
    monkeypatch.setattr(module, "QCoreApplication",
                        types.SimpleNamespace(translate=lambda context, text: text), raising=False)
    # 2026-11-18: a sibling suite may leave the MagicMock class itself as qgis.core's QgsMessageLog / Qgis
    monkeypatch.setattr(module, "QgsMessageLog", MagicMock())
    monkeypatch.setattr(module, "Qgis", MagicMock())

    def run(canceled, result=True, exception=None, task_action="filter", pending=None, task_parameters=None,
            restore_history_fn=None, discard_history_fn=None, warning_messages=None, close_connections_fn=None,
            restore_deferred_history_fn=None, note_results_fn=None, follow_filters_fn=None):
        handler.handle_finished(
            result=result, task_action=task_action, message_category="FilterLayers",
            is_canceled_fn=lambda: canceled, warning_messages=warning_messages or [],
            pending_subset_requests=pending if pending is not None else [(MagicMock(), '"id" > 3')],
            safe_set_subset_fn=MagicMock(), is_complex_filter_fn=MagicMock(), single_canvas_refresh_fn=MagicMock(),
            cleanup_mv_fn=cleanup_mv, ogr_source_geom=None, exception=exception, task_message=None,
            source_layer=MagicMock(), task_parameters=task_parameters or {}, failed_layer_names=[], layers_count=1,
            task_description="Filtering data", restore_selection_fn=MagicMock(), task_bridge=None,
            cleanup_safe_intersect_fn=MagicMock(), cleanup_canceled_mv_fn=cleanup_canceled,
            restore_history_fn=restore_history_fn, discard_history_fn=discard_history_fn,
            restore_deferred_history_fn=restore_deferred_history_fn, close_connections_fn=close_connections_fn,
            note_results_fn=note_results_fn, follow_filters_fn=follow_filters_fn,
        )

    return types.SimpleNamespace(run=run, apply=apply, iface=iface, handler=handler, cleanup_mv=cleanup_mv,
                                 cleanup_canceled=cleanup_canceled, project=project, module=module)


def test_a_completed_task_applies_its_subsets(finished, monkeypatch):
    monkeypatch.setattr(finished.handler, "_display_success_message", MagicMock())
    finished.run(canceled=False)
    finished.apply.assert_called_once()
    finished.handler._display_success_message.assert_called_once()


def test_a_canceled_task_that_completed_applies_nothing(finished, monkeypatch):
    monkeypatch.setattr(finished.handler, "_display_success_message", MagicMock())
    finished.run(canceled=True, result=True)
    finished.apply.assert_not_called()
    finished.handler._display_success_message.assert_not_called()


def test_an_interrupted_query_of_a_canceled_task_is_no_error(finished):
    finished.run(canceled=True, result=False, exception=RuntimeError("canceling statement due to user request"))
    finished.apply.assert_not_called()
    finished.iface.messageBar.return_value.pushMessage.assert_not_called()


def _task_scoped_parameters():
    tree = ast.parse((PLUGIN_ROOT / "core" / "tasks" / "filter_task.py").read_text(encoding="utf-8"))
    nodes = [node for node in tree.body
             if (isinstance(node, ast.FunctionDef) and node.name == "task_scoped_parameters")
             or (isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "_SHARED_TASK_PARAMETER_KEYS"
                                                      for t in node.targets))]
    assert len(nodes) == 2
    namespace = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "filter_task.py", "exec"), namespace)
    return namespace["task_scoped_parameters"]


def test_each_task_owns_its_parameters():
    """The worker writes into the task's parameters; the PROJECT_LAYERS entry stays as it was."""
    copy = _task_scoped_parameters()
    feature, layer, config = object(), object(), {"APP": {"OPTIONS": {}}}
    live = {"infos": {"layer_id": "zones"}, "filtering": {"layers_to_filter": ["roads"]},
            "task": {"features": [feature], "layers": [{"layer_id": "roads", "layer": layer}],
                     "config_data": config}}
    params = copy(live)
    params["_subset_queue_callback"] = print
    params["infos"]["source_geom_wkt"] = "POINT(0 0)"
    params["filtering"]["layers_to_filter"].append("rivers")
    params["task"]["layers"][0]["layer_name"] = "roads"
    assert live == {"infos": {"layer_id": "zones"}, "filtering": {"layers_to_filter": ["roads"]},
                    "task": {"features": [feature], "layers": [{"layer_id": "roads", "layer": layer}],
                             "config_data": config}}
    assert params["task"]["features"][0] is feature  # QGIS objects are shared, never copied
    assert params["task"]["layers"][0]["layer"] is layer
    assert params["task"]["config_data"] is config  # the app's settings, read only


@pytest.mark.parametrize("task_action", ["reset", "unfilter"])
def test_a_canceled_reset_keeps_the_views_the_layers_read(finished, monkeypatch, task_action):
    """2026-10-17 review: its subsets were not applied, the layers still read those views."""
    monkeypatch.setattr(finished.handler, "_display_success_message", MagicMock())
    finished.run(canceled=True, result=True, task_action=task_action)
    finished.cleanup_mv.assert_not_called()
    finished.cleanup_canceled.assert_called_once_with()  # only its own unused views


@pytest.mark.parametrize("task_action", ["reset", "unfilter"])
def test_a_completed_reset_drops_the_views(finished, monkeypatch, task_action):
    monkeypatch.setattr(finished.handler, "_display_success_message", MagicMock())
    finished.run(canceled=False, task_action=task_action)
    finished.cleanup_mv.assert_called_once_with()
    finished.cleanup_canceled.assert_not_called()


def test_a_completed_filter_keeps_its_views(finished, monkeypatch):
    monkeypatch.setattr(finished.handler, "_display_success_message", MagicMock())
    finished.run(canceled=False, task_action="filter")
    finished.cleanup_mv.assert_not_called()
    finished.cleanup_canceled.assert_not_called()


def test_a_target_removed_during_the_filter_is_left_out_with_a_warning(finished, monkeypatch):
    """2026-10-17 review: the filter depends on its source only; the other targets get their subsets."""
    monkeypatch.setattr(finished.handler, "_display_success_message", MagicMock())
    kept, removed = MagicMock(), MagicMock()
    removed.id.side_effect = RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
    finished.project.mapLayer.side_effect = lambda layer_id: None if layer_id == "rivers" else MagicMock()
    finished.run(canceled=False, pending=[(kept, '"id" > 3'), (removed, '"id" < 2')],
                 task_parameters={"task": {"layers": [{"layer_id": "roads", "layer_name": "roads"},
                                                      {"layer_id": "rivers", "layer_name": "rivers"}]}})
    applied = finished.apply.call_args.args[0]
    assert applied == [(kept, '"id" > 3')]
    warning = finished.iface.messageBar.return_value.pushWarning.call_args.args[1]
    assert "rivers" in warning and "roads" not in warning


def test_a_refused_filter_shows_no_success(finished):
    """2026-11-16: the server gone, every unfilter refused, yet "Filter task : Layer(s) filtered
    to precedent state" came next to "Filter not applied, previous filter kept"."""
    _refuse(finished)
    params = {"task": {}}
    finished.run(canceled=False, task_action="unfilter", task_parameters=params)
    assert params["_apply_failures"] == ["Cables: lost"]
    bar = finished.iface.messageBar.return_value
    bar.pushMessage.assert_not_called()
    bar.pushWarning.assert_called_once()


def test_filters_applied_everywhere_still_say_success(finished):
    params = {"task": {}}
    finished.run(canceled=False, task_action="unfilter", task_parameters=params)
    assert params["_apply_failures"] == []
    finished.iface.messageBar.return_value.pushMessage.assert_called_once()


def _refuse(finished, refused=(("cables_id", "Cables", "lost"),), applied=0):
    def apply(requests, fn, failures=None, refusals=None, **kwargs):
        for layer_id, name, reason in refused:
            failures.append(f"{name}: {reason}")
            refusals.append((layer_id, name, reason))
        return applied
    finished.apply.side_effect = apply


def _warning(finished):
    return finished.iface.messageBar.return_value.pushWarning.call_args.args[1]


def test_the_warning_groups_the_layers_by_reason(finished):
    """2026-11-16: 9 layers refused for the server gone repeated the same long reason."""
    names = ["Cables", "Conduites", "Structures", "Zones MRO", "Zones POP"]
    _refuse(finished, [(f"{n}_id", n, "connection lost") for n in names] + [("t_id", "Tranchees", "bad column")])
    finished.run(canceled=False, task_action="unfilter")
    assert _warning(finished) == ("Filter not applied, previous filter kept: "
                                  "Cables, Conduites, Structures (+2): connection lost; Tranchees: bad column")


def test_the_history_of_refused_layers_is_put_back(finished):
    """2026-11-16: run() deleted the last history entry of the unfilter, the layer kept its filter."""
    _refuse(finished)
    restore = MagicMock()
    params = {"task": {}}
    finished.run(canceled=False, task_action="unfilter", task_parameters=params, restore_history_fn=restore)
    restore.assert_called_once_with(["cables_id"])
    assert params["_apply_applied"] == 0


def test_no_history_put_back_when_everything_applied(finished):
    restore = MagicMock()
    finished.run(canceled=False, task_action="unfilter", restore_history_fn=restore)
    restore.assert_not_called()


def test_a_failing_restore_does_not_break_finished(finished):
    _refuse(finished)
    finished.run(canceled=False, task_action="unfilter", restore_history_fn=MagicMock(side_effect=OSError("locked")))
    finished.iface.messageBar.return_value.pushWarning.assert_called_once()


@pytest.mark.parametrize("action", ["unfilter", "reset"])
def test_views_kept_when_a_filter_is_refused(finished, action):
    """The refused layers keep their filter, which may read the session views."""
    _refuse(finished)
    finished.run(canceled=False, task_action=action)
    finished.cleanup_mv.assert_not_called()


@pytest.mark.parametrize("action", ["unfilter", "reset"])
def test_views_dropped_when_every_filter_is_removed(finished, action):
    finished.run(canceled=False, task_action=action)
    finished.cleanup_mv.assert_called_once()


def test_a_canceled_task_takes_back_the_history_its_run_wrote(finished):
    """2026-11-18: canceled by a second click after its run() inserted its entry: the entry stayed,
    and the next unfilter applied a filter that was never set."""
    discard, restore = MagicMock(), MagicMock()
    finished.run(canceled=True, result=True, restore_history_fn=restore, discard_history_fn=discard)
    discard.assert_called_once_with()
    restore.assert_not_called()


def test_a_completed_task_keeps_its_history(finished):
    discard = MagicMock()
    finished.run(canceled=False, discard_history_fn=discard)
    discard.assert_not_called()


def test_a_failing_discard_does_not_break_finished(finished):
    finished.run(canceled=True, discard_history_fn=MagicMock(side_effect=OSError("locked")))
    finished.apply.assert_not_called()


def test_the_warnings_of_the_run_come_after_the_subsets_without_the_refused_layers(finished, monkeypatch):
    """2026-11-18: "Cables: Cut by the extent of the source…" was shown, then the same filter refused."""
    order = []
    display = MagicMock(side_effect=lambda messages: order.append(("warnings", list(messages))))
    monkeypatch.setattr(finished.module, "tch_display_warnings", display)
    _refuse(finished)
    refuse = finished.apply.side_effect
    finished.apply.side_effect = lambda *args, **kwargs: (order.append(("apply",)), refuse(*args, **kwargs))[1]
    finished.run(canceled=False, warning_messages=["Cables: Cut by the extent of the source", "Conduites: Cut by the extent"])
    assert order == [("apply",), ("warnings", ["Conduites: Cut by the extent"])]


def test_no_warning_left_nothing_is_shown(finished, monkeypatch):
    display = MagicMock()
    monkeypatch.setattr(finished.module, "tch_display_warnings", display)
    _refuse(finished)
    finished.run(canceled=False, warning_messages=["Cables: Cut by the extent of the source"])
    display.assert_not_called()


def _defer(finished, layer_id="parcels_id"):
    """The apply loop leaves one subset over 1 MB to its timer; the test plays the timer."""
    held = {}

    def apply(requests, fn, failures=None, refusals=None, deferred=None, on_deferred_done=None):
        deferred.append(layer_id)
        held["done"] = on_deferred_done
        return 0
    finished.apply.side_effect = apply
    return held


def test_a_deferred_filter_counts_as_applied_until_it_is_set(finished):
    """2026-11-18: a filter over 1 MB (the long list of keys of a PostgreSQL source) is set by a timer after
    finished(); with nothing else applied, "nothing was applied" came before it was set."""
    held = _defer(finished)
    params = {"task": {}}
    finished.run(canceled=False, task_action="filter", task_parameters=params)
    assert params["_apply_applied"] == 1
    held["done"]([])
    finished.cleanup_mv.assert_not_called()   # a filter never drops the views its layers read


def test_a_deferred_subset_refused_deletes_the_rows_of_its_task_not_the_whole_snapshot(finished):
    """2026-11-19: the timer put back the snapshot of the task, which deleted the row of a task started since
    ([F0, FA, FB] -> [F0]): the deferred refusal now gets the ids of the layers only, for their own rows."""
    held = _defer(finished)
    restore, restore_deferred = MagicMock(), MagicMock()
    finished.run(canceled=False, task_action="filter", restore_history_fn=restore,
                 restore_deferred_history_fn=restore_deferred)
    restore_deferred.assert_not_called()
    held["done"]([("parcels_id", "Parcels", "connection lost"), ("", "Gone", "deleted")])
    restore_deferred.assert_called_once_with(["parcels_id"])
    restore.assert_not_called()
    finished.cleanup_mv.assert_not_called()


def test_a_failing_deferred_deletion_does_not_raise_from_the_timer(finished):
    held = _defer(finished)
    finished.run(canceled=False, task_action="filter",
                 restore_deferred_history_fn=MagicMock(side_effect=OSError("locked")))
    held["done"]([("parcels_id", "Parcels", "lost")])


def test_the_views_of_a_reset_wait_for_a_deferred_subset_when_there_is_one(finished):
    """Not reachable today (a reset and an unfilter queue empty subsets only); kept harmless."""
    held = _defer(finished)
    close = MagicMock()
    finished.run(canceled=False, task_action="reset", close_connections_fn=close)
    finished.cleanup_mv.assert_not_called()
    held["done"]([])
    finished.cleanup_mv.assert_called_once_with()
    close.assert_called_once_with()


def test_a_deferred_filter_keeps_its_views(finished):
    held = _defer(finished)
    finished.run(canceled=False, task_action="filter")
    held["done"]([])
    finished.cleanup_mv.assert_not_called()


def _named(name, layer_id):
    layer = MagicMock()
    layer.name.return_value, layer.id.return_value = name, layer_id
    return layer


def _warned(finished, monkeypatch, warnings, layers, refused, canceled=False):
    display = MagicMock()
    monkeypatch.setattr(finished.module, "tch_display_warnings", display)
    _refuse(finished, refused=refused)
    finished.run(canceled=canceled, warning_messages=warnings,
                 pending=[(layer, '"id" > 3') for layer in layers])
    return display


def test_two_layers_of_one_name_keep_the_warning_when_only_one_is_refused(finished, monkeypatch):
    """2026-11-19: the prefix "Cables: " hid the warning of the filtered one."""
    layers = [_named("Cables", "cables_1"), _named("Cables", "cables_2")]
    display = _warned(finished, monkeypatch, ["Cables: Cut by the extent"], layers, (("cables_1", "Cables", "lost"),))
    display.assert_called_once_with(["Cables: Cut by the extent"])


def test_two_layers_of_one_name_both_refused_lose_the_warning(finished, monkeypatch):
    layers = [_named("Cables", "cables_1"), _named("Cables", "cables_2")]
    display = _warned(finished, monkeypatch, ["Cables: Cut by the extent"], layers,
                      (("cables_1", "Cables", "lost"), ("cables_2", "Cables", "lost")))
    display.assert_not_called()


def test_a_name_holding_a_colon_is_not_taken_for_the_refused_layer_before_it(finished, monkeypatch):
    """"A: B" filtered, "A" refused: "A: B: Cut by the extent" is the warning of "A: B"."""
    layers = [_named("A", "a"), _named("A: B", "ab")]
    display = _warned(finished, monkeypatch, ["A: B: Cut by the extent"], layers, (("a", "A", "lost"),))
    display.assert_called_once_with(["A: B: Cut by the extent"])


def test_the_warning_of_a_refused_layer_with_a_colon_in_its_name_is_left_out(finished, monkeypatch):
    layers = [_named("A: B", "ab"), _named("C", "c")]
    display = _warned(finished, monkeypatch, ["A: B: Cut by the extent", "C: Read up to its budget"], layers,
                      (("ab", "A: B", "lost"),))
    display.assert_called_once_with(["C: Read up to its budget"])


def test_a_canceled_task_shows_no_warning(finished, monkeypatch):
    """2026-11-19: its filters are never set, a newer task reports."""
    display = _warned(finished, monkeypatch, ["Cables: Cut by the extent"], [_named("Cables", "cables")], (),
                      canceled=True)
    display.assert_not_called()


def test_the_filter_a_timer_sets_after_the_run_is_given_to_the_history(finished):
    """Review of 2026-12-08 (L2): the history read a deferred layer before its timer set the filter. The step held the
    filter it replaced, and Undo then found the layer "changed since" and left it."""
    _defer(finished)
    big, other = MagicMock(), MagicMock()
    big.id.return_value, other.id.return_value = "parcels_id", "roads_id"
    params = {"task": {}}
    finished.run(canceled=False, task_action="filter", task_parameters=params,
                 pending=[(other, '"id" > 3'), (big, "BIG")])
    assert params["_deferred_subsets"] == {"parcels_id": "BIG"}


def test_the_history_gets_the_filter_the_timer_sets_when_a_layer_has_two_requests(finished):
    _defer(finished)
    big = MagicMock()
    big.id.return_value = "parcels_id"
    params = {"task": {}}
    finished.run(canceled=False, task_action="filter", task_parameters=params,
                 pending=[(big, "B" * 2_000_000), (big, '"id" > 3')])
    assert params["_deferred_subsets"] == {"parcels_id": "B" * 2_000_000}


def test_what_is_not_exact_is_noted_before_the_filters_are_set(finished):
    """2026-12-28: noted after, what reads a count as soon as the filter changes wrote it as an exact one. The layers that
    refused theirs and those whose filter a timer sets are said once they are set."""
    shops, roads, told = MagicMock(), MagicMock(), []

    def apply(requests, _set, failures, refusals, deferred, on_deferred_done):
        refusals.append(("shops", "Shops", "no such column"))
        deferred.append("roads")
        told.append("set")
        return 0
    finished.apply.side_effect = apply
    pending = [(shops, "a"), (roads, "b")]
    finished.run(canceled=False, pending=pending, note_results_fn=lambda filters: told.append(list(filters)),
                 follow_filters_fn=lambda not_set: told.append(not_set))
    assert told == [pending, "set", ["shops", "roads"]]


def test_a_canceled_task_notes_nothing_and_a_note_that_fails_stops_nothing(finished):
    note, follow = (MagicMock(side_effect=RuntimeError("deleted")) for _ in range(2))
    finished.run(canceled=True, note_results_fn=note, follow_filters_fn=follow)
    note.assert_not_called()
    follow.assert_not_called()
    finished.run(canceled=False, note_results_fn=note, follow_filters_fn=follow)
    note.assert_called_once()
    follow.assert_called_once()
    finished.apply.assert_called_once()
    finished.handler._log_task_bridge_metrics.assert_called()  # what follows it went on
