# -*- coding: utf-8 -*-
"""FilterMate 5 operations (``adapters.public_api.operations``) — audit 2026-10.

The module is loaded for real under a synthetic package (its relative
imports reach ``core`` and ``adapters``); QGIS stays mocked by the root
conftest, layers are small stand-ins.
"""
import importlib
import os
import pathlib
import sys
import types
import zipfile
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_operations_test"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.domain", _ROOT / "core" / "domain"),
                       (".core.services", _ROOT / "core" / "services"), (".adapters", _ROOT / "adapters"),
                       (".adapters.public_api", _ROOT / "adapters" / "public_api"),
                       (".adapters.qgis", _ROOT / "adapters" / "qgis"),
                       (".adapters.qgis.coverage_layers", _ROOT / "adapters" / "qgis" / "coverage_layers"),
                       (".infrastructure", _ROOT / "infrastructure"),
                       (".infrastructure.logging", _ROOT / "infrastructure" / "logging")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return (importlib.import_module(f"{_PKG}.adapters.public_api.operations"),
            importlib.import_module(f"{_PKG}.core.services.cross_filter_service"))


operations, service_mod = _load()
_SOURCE_JOB = operations._source_job


@pytest.fixture
def idle(monkeypatch):
    """No FilterMate task of the dock runs."""
    monkeypatch.setattr(operations, "_background_tasks_running", lambda: False)
    yield
    operations._RUNNING.clear()


class TestOneAtATime:

    def test_idle_means_not_busy(self, idle):
        assert operations.busy_reason() == ""

    def test_an_operation_refuses_another_one_while_it_runs(self, idle):
        # e.g. a REST call re-entering through processEvents during an export.
        seen = {}

        @operations._exclusive(tidy=False)
        def outer():
            seen["reason"] = operations.busy_reason()
            seen["inner"] = operations.clear_filters(["parcelle"], project=MagicMock())
            return operations.OperationReport()

        outer()
        assert "already running outer" in seen["reason"]
        assert seen["inner"].details["busy"] is True
        assert "already running" in seen["inner"].error
        assert operations.busy_reason() == ""  # released once over

    def test_lock_released_when_the_operation_raises(self, idle):
        @operations._exclusive(tidy=False)
        def broken():
            raise RuntimeError("boom")

        with pytest.raises(RuntimeError):
            broken()
        assert operations.busy_reason() == ""

    def test_export_is_exclusive_too(self, idle):
        operations._RUNNING.append("cross_filter")
        report = operations.export_layers(["parcelle"], "/tmp/x", project=MagicMock())
        assert report.details.get("busy") is True

    @pytest.mark.parametrize("call", [
        lambda: operations.cross_filter("src", ["t"], project=MagicMock()),
        lambda: operations.cross_filter_by_geometry(MagicMock(), None, ["t"], project=MagicMock()),
        lambda: operations.filter_point_clouds(["t"], "Classification = 2", project=MagicMock()),
        lambda: operations.clear_filters(["t"], project=MagicMock()),
        lambda: operations.apply_favorite("fav", service=MagicMock(), project=MagicMock()),
    ])
    def test_every_operation_refused_while_busy(self, monkeypatch, call):
        monkeypatch.setattr(operations, "_background_tasks_running", lambda: True)
        report = call()
        assert report.error == operations.BACKGROUND_BUSY
        assert report.details["busy"] is True


class TestPanelBeingRearranged:
    """Audit 2026-12-06 (E3): an operation waits while the user rearranges the panel of the dock it acts for, as the
    dock's own buttons do; scripts, REST, MCP and the agent read why."""

    @pytest.fixture
    def edited(self, idle, monkeypatch):
        panels = set()
        editor = types.SimpleNamespace(is_editing=lambda panel: panel in panels or "*" in panels)
        panel_options = importlib.import_module(f"{_PKG}.adapters.public_api.panel_options")
        monkeypatch.setattr(panel_options, "running_dock", lambda: types.SimpleNamespace(_fm_layout_editor=editor))
        return panels

    @pytest.mark.parametrize("call", [
        lambda: operations.cross_filter("src", ["t"], project=MagicMock()),
        lambda: operations.cross_filter_by_geometry(MagicMock(), None, ["t"], project=MagicMock()),
        lambda: operations.filter_point_clouds(["t"], "Classification = 2", project=MagicMock()),
        lambda: operations.clear_filters(["t"], project=MagicMock()),
        lambda: operations.apply_favorite("fav", service=MagicMock(), project=MagicMock()),
    ])
    def test_filters_wait_while_filtering_is_edited(self, edited, call):
        edited.add("filtering")
        report = call()
        assert report.details["busy"] is True and "FILTERING" in report.error

    def test_export_waits_while_exporting_is_edited(self, edited):
        edited.add("exporting")
        report = operations.export_layers(["parcelle"], "/tmp/x", project=MagicMock())
        assert report.details["busy"] is True and "EXPORTING" in report.error

    def test_only_the_panel_edited_holds_its_operations(self, edited):
        @operations._exclusive(tidy=False)
        def a_filter():  # no ``panel`` parameter: the keyword never reaches the operation
            return operations.OperationReport()

        @operations._exclusive(tidy=False, panel="exporting")
        def an_export():
            return operations.OperationReport()

        assert operations.editing_reason("filtering") == ""
        edited.add("exporting")
        assert not a_filter().error and an_export().details["busy"] is True
        edited.clear()
        edited.add("filtering")
        assert a_filter().details["busy"] is True and not an_export().error
        # A custom tab's runner acts for its own tab: FILTERING under edit does not hold it.
        assert not a_filter(panel="module_m1").error
        edited.add("module_m1")
        assert "a custom tab" in a_filter(panel="module_m1").error
        edited.clear()
        edited.add("*")  # a session over the whole dock
        assert a_filter().details["busy"] is True and an_export().details["busy"] is True

    def test_a_session_nobody_sees_holds_nothing(self, idle, monkeypatch):
        # The dock closed during a session kept every filter of a script, of REST or of the agent waiting,
        # with nothing on screen to end it.
        shown = [True]
        editor = types.SimpleNamespace(is_editing=lambda panel: True, editing_host="filtering")
        dock = types.SimpleNamespace(_fm_layout_editor=editor, isVisible=lambda: shown[0])
        panel_options = importlib.import_module(f"{_PKG}.adapters.public_api.panel_options")
        monkeypatch.setattr(panel_options, "running_dock", lambda: dock)
        assert "FILTERING" in operations.editing_reason("filtering")
        shown[0] = False
        assert operations.editing_reason("filtering") == ""

    def test_a_session_of_the_whole_dock_is_named_as_such(self, idle, monkeypatch):
        editor = types.SimpleNamespace(is_editing=lambda panel: True, editing_host=None)
        panel_options = importlib.import_module(f"{_PKG}.adapters.public_api.panel_options")
        monkeypatch.setattr(panel_options, "running_dock", lambda: types.SimpleNamespace(_fm_layout_editor=editor))
        for panel in ("filtering", "module_m1"):
            reason = operations.editing_reason(panel)
            assert "the panels" in reason and "FILTERING" not in reason and "custom tab" not in reason

    def test_without_the_dock_nothing_is_held(self, idle, monkeypatch):
        panel_options = importlib.import_module(f"{_PKG}.adapters.public_api.panel_options")
        monkeypatch.setattr(panel_options, "running_dock", lambda: None)
        assert operations.editing_reason("filtering") == ""


class _Task:
    def __init__(self, description, status=2):  # QgsTask.TaskStatus.Running
        self._description = description
        self._status = status

    def description(self):
        return self._description

    def status(self):
        return self._status


class TestDockTasksDetected:
    """``_busy`` only saw the cross filter service: a vector filter task of the dock went unnoticed."""

    @pytest.fixture
    def tasks(self, monkeypatch):
        active = []
        manager = MagicMock()
        manager.tasks.side_effect = lambda: list(active)
        qgis_core = sys.modules["qgis.core"]
        monkeypatch.setattr(qgis_core, "QgsApplication", MagicMock(taskManager=MagicMock(return_value=manager)),
                            raising=False)
        monkeypatch.setattr(qgis_core, "QgsTask", types.SimpleNamespace(
            TaskStatus=types.SimpleNamespace(Complete=3, Terminated=4)), raising=False)
        monkeypatch.setattr(service_mod, "_service", None)
        return active

    def test_no_task(self, tasks):
        assert operations.busy_reason() == ""

    def test_vector_filter_task_of_the_dock(self, tasks):
        task_class = type("FilterEngineTask", (_Task,), {})
        tasks.append(task_class("Filtering data"))  # translated description, no "FilterMate" prefix
        assert operations.busy_reason() == operations.BACKGROUND_BUSY

    @pytest.mark.parametrize("class_name", ["CrossFilterTask", "CoverageExportTask", "HeightAboveGroundTask"])
    def test_dock_tasks_changing_the_filters(self, tasks, class_name):
        tasks.append(type(class_name, (_Task,), {})("FilterMate: something"))
        assert operations.busy_reason() == operations.BACKGROUND_BUSY

    @pytest.mark.parametrize("class_name, description", [
        ("ExpressionEvaluationTask", "FilterMate: Evaluating on communes"),  # review 2026-10: no filter
        ("LayersManagementEngineTask", "FilterMate: adding layers"),
    ])
    def test_filtermate_tasks_that_do_not_filter_are_ignored(self, tasks, class_name, description):
        tasks.append(type(class_name, (_Task,), {})(description))
        assert operations.busy_reason() == ""

    def test_other_plugin_task_is_ignored(self, tasks):
        tasks.append(_Task("Rendering"))
        assert operations.busy_reason() == ""

    @pytest.mark.parametrize("status, busy", [(1, True), (2, True), (3, False), (4, False)])
    def test_a_finishing_task_applies_its_own_filters(self, tasks, monkeypatch, status, busy):
        # QGIS lists a task in tasks() while its finished() runs on the
        # main thread: the dock then applies the server subsets of that very
        # task, which a busy guard must not refuse (2026-10-20).
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsTask", types.SimpleNamespace(
            TaskStatus=types.SimpleNamespace(Complete=3, Terminated=4)), raising=False)
        task = type("FilterEngineTask", (_Task,), {"status": lambda self: status})("Filtering data")
        tasks.append(task)
        assert operations._background_tasks_running(allow_finishing=True) is busy
        # An API call still waits for the end of finished() (test_busy_guard_finishing.py).
        assert operations.busy_reason() == operations.BACKGROUND_BUSY


# ---------------------------------------------------------------------------
# Stand-ins: signals, feedback, layers, project, cross filter task
# ---------------------------------------------------------------------------

class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot, *connection_type):
        self.slots.append(slot)

    def disconnect(self, slot):
        self.slots.remove(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


@pytest.fixture(autouse=True)
def qt_wait_loop(monkeypatch):
    import threading
    import time

    timers = []

    class Loop:
        def __init__(self):
            self.stopped = False

        def quit(self):
            self.stopped = True

        def exec(self):
            self.stopped = False
            deadline = time.monotonic() + 5
            while not self.stopped:
                assert time.monotonic() < deadline, "worker did not complete"
                for timer in list(timers):
                    timer.timeout.emit()
                time.sleep(0.001)

    class Timer:
        def __init__(self):
            self.timeout = _Signal()

        def start(self, interval):
            timers.append(self)

        def stop(self):
            if self in timers:
                timers.remove(self)

    qthreads = []

    class Thread:
        """QThread: ``run`` in a thread of its own, ``wait`` joins it."""

        def start(self):
            self._thread = threading.Thread(target=self._run)
            self._thread.start()

        def _run(self):
            qthreads.append(threading.get_ident())
            self.run()

        def wait(self, *args):
            self._thread.join()
            return True

        def isRunning(self):
            return self._thread.is_alive()

        def isFinished(self):
            return not self._thread.is_alive()

    qt = sys.modules["qgis.PyQt.QtCore"]
    monkeypatch.setattr(qt, "QEventLoop", Loop, raising=False)
    monkeypatch.setattr(qt, "QTimer", Timer, raising=False)
    monkeypatch.setattr(qt, "QThread", Thread, raising=False)
    monkeypatch.setattr(qt, "Qt", types.SimpleNamespace(DirectConnection=1), raising=False)
    yield types.SimpleNamespace(timers=timers, main_thread=threading.get_ident(), qthreads=qthreads)
    assert not timers, "poll timer leaked"


class _Feedback:
    """QgsProcessingFeedback stand-in: progress log, Cancel button."""

    def __init__(self):
        self.canceled = _Signal()
        self._canceled = False
        self.progress = []

    def isCanceled(self):
        return self._canceled

    def cancel(self):
        self._canceled = True
        self.canceled.emit()

    def setProgress(self, value):
        self.progress.append(value)


class _Layer:
    def __init__(self, layer_id, name):
        self._id, self._name = layer_id, name

    def id(self):
        return self._id

    def name(self):
        return self._name

    def crs(self):
        return "EPSG:2154"


class _Project:
    def __init__(self, *layers):
        self.layers = {layer.id(): layer for layer in layers}

    def mapLayer(self, layer_id):
        return self.layers.get(layer_id)

    def mapLayersByName(self, name):
        return [layer for layer in self.layers.values() if layer.name() == name]

    def transformContext(self):
        return None


class _CrossTask:
    """CrossFilterTask stand-in: three steps, checks cancellation between them."""

    def __init__(self, source_id, target_ids, cancel_with=None, cancel_at=None):
        self.progressChanged = _Signal()
        self._canceled = False
        self.cancel_with, self.cancel_at = cancel_with, cancel_at
        self.error, self.changes = "", []
        self.source_job = types.SimpleNamespace(layer_id=source_id, kind=operations.LayerKind.VECTOR, details={})
        self.target_ids = target_ids
        self.outcomes = []
        self.steps = 0

    def cancel(self):
        self._canceled = True

    def isCanceled(self):
        return self._canceled

    def run(self):
        for step in range(3):
            if self.isCanceled():
                return False
            if step == self.cancel_at:
                self.cancel_with.cancel()  # the user clicks Cancel while the task runs
                continue
            self.steps += 1
            self.progressChanged.emit(100.0 * (step + 1) / 3)
        return True

    def apply_results(self, result):
        # Like CrossFilterTask: each job's outcome comes from its compute step;
        # with result False nothing is applied, but computed jobs still say success.
        self.outcomes = [types.SimpleNamespace(layer_id=layer_id, success=index < self.steps, kept_count=1,
                                               elapsed=0.0, message="", details={})
                         for index, layer_id in enumerate(self.target_ids)]


class _Service:
    def __init__(self, task):
        self.task = task
        self.ran_synchronously = False
        self._running = []

    def build_task(self, request, source_job, project=None):
        self.request = request
        self.project = project
        return self.task

    def run(self, request, source_job, synchronous=False):
        self.request, self.ran_synchronously = request, synchronous
        self.task.apply_results(self.task.run())
        return self.task


@pytest.fixture
def vector_world(idle, monkeypatch):
    """A vector source and target; the source job and the registry hook stubbed."""
    source, target = _Layer("S", "communes"), _Layer("T", "batiment")
    monkeypatch.setattr(operations, "layer_kind", lambda layer: operations.LayerKind.VECTOR)
    monkeypatch.setattr(operations, "_install_registry", lambda project: None)
    monkeypatch.setattr(operations, "_source_job", lambda layer, kind, report, **kwargs: types.SimpleNamespace(
        before=None, layer_id=layer.id(), kind=kind, details={}))
    tidied = []
    monkeypatch.setattr(service_mod, "tidy_cache", lambda project=None: tidied.append(project))
    return types.SimpleNamespace(source=source, target=target, project=_Project(source, target), tidied=tidied)


class TestFeedbackRelayed:
    """Processing's progress bar and Cancel button reach the cross filter task."""

    def test_progress_reaches_the_feedback(self, vector_world):
        feedback = _Feedback()
        task = _CrossTask("S", ["T"])
        service = _Service(task)
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=service, feedback=feedback)
        assert report.ok and report.done == {"T": "batiment"}
        assert feedback.progress[-1] == pytest.approx(100.0)
        assert task.progressChanged.slots == [] and feedback.canceled.slots == []  # disconnected
        assert service.project is vector_world.project

    def test_cancel_stops_the_task_and_reports_it(self, vector_world):
        feedback = _Feedback()
        task = _CrossTask("S", ["T"], cancel_with=feedback, cancel_at=1)
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=_Service(task), feedback=feedback)
        assert task.steps == 1  # stopped at the next check
        assert report.error == "canceled"
        # Review 2026-10: a target computed before the cancel was not applied: not "done".
        assert report.done == {} and report.failed == {}

    def test_source_only_canceled_before_it_is_applied(self, vector_world, monkeypatch):
        calls = []
        job = types.SimpleNamespace(before=None, layer_id="S", kind=operations.LayerKind.RASTER, details={},
                                    apply=lambda layer: calls.append("apply"), release=lambda: calls.append("release"))
        monkeypatch.setattr(operations, "_source_job", lambda layer, kind, report, **kwargs: job)
        feedback = _Feedback()
        feedback.cancel()
        service = _Service(_CrossTask("S", []))
        service.history = MagicMock()
        report = operations.cross_filter(vector_world.source, [], project=vector_world.project, service=service,
                                         feedback=feedback)
        assert report.error == "canceled"
        assert calls == ["release"]
        service.history.push.assert_not_called()

    def test_canceled_before_the_start(self, vector_world):
        feedback = _Feedback()
        feedback.cancel()
        task = _CrossTask("S", ["T"])
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=_Service(task), feedback=feedback)
        assert task.steps == 0 and report.error == "canceled"

    def test_without_feedback_builds_task_instead_of_inline_service_run(self, vector_world):
        service = _Service(_CrossTask("S", ["T"]))
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project, service=service)
        assert report.ok and service.task.steps == 3
        assert service.ran_synchronously is False

    def test_point_cloud_filter_stops_before_the_next_layer(self, idle, monkeypatch):
        feedback = _Feedback()
        feedback.cancel()
        report = operations.filter_point_clouds(["dalle_1", "dalle_2"], "Classification = 2",
                                                project=_Project(), feedback=feedback)
        assert report.error == "canceled" and not report.skipped


class TestUnexpectedErrorsFlagged:
    def test_internal_source_error_survives_collection_with_its_classification(self):
        task = types.SimpleNamespace(error='/private/capture.tif failed', internal_error=True)
        report = operations._collect(task, _Project(), operations.OperationReport())
        assert report.details['internal_error'] and '/private/' in report.error

    def test_internal_target_error_is_classified_separately_from_validation(self):
        outcome = types.SimpleNamespace(layer_id='T', success=False, message='/private/target.gpkg failed',
                                        details={'internal_error': True})
        task = types.SimpleNamespace(error='', isCanceled=lambda: False, changes=[], outcomes=[outcome],
                                     source_job=types.SimpleNamespace(layer_id='S', kind=operations.LayerKind.VECTOR, details={}))
        report = operations._collect(task, _Project(_Layer('T', 'target')), operations.OperationReport())
        assert report.details['internal_failures'] == ['target']

    def test_source_conflict_prevents_point_cloud_rollback_over_newer_work(self, vector_world, monkeypatch):
        monkeypatch.setattr(operations, 'layer_kind', lambda layer: operations.LayerKind.POINT_CLOUD)
        task = _CrossTask('S', ['T'])
        task.error, task.source_conflict = 'source changed while running', True
        rollback = MagicMock()
        monkeypatch.setattr(operations, '_restore_point_cloud_source', rollback)
        report = operations.cross_filter(vector_world.source, ['batiment'], project=vector_world.project, service=_Service(task))
        assert report.error and report.details['source_conflict']
        rollback.assert_not_called()

    """Review 2026-10: kept for the local caller, flagged so REST hides them (paths, SQL)."""

    def test_operation_error(self, vector_world):
        class _Failing(_Service):
            def build_task(self, request, source_job, project=None):
                raise OSError("[Errno 13] Permission denied: '/home/u/.local/share/QGIS/cache/session_1/x.vrt'")

        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=_Failing(_CrossTask("S", ["T"])))
        assert "Permission denied" in report.error
        assert report.details["internal_error"] is True

    def test_validation_error_is_not_flagged(self, vector_world):
        report = operations.cross_filter(vector_world.source, ["batiment"], buffer=float("nan"),
                                         project=vector_world.project)
        assert report.error and "internal_error" not in report.details

    def test_export_layer_failure(self, vector_world, tmp_path, monkeypatch):
        def broken(*args, **kwargs):
            raise RuntimeError("sqlite3: no such table gpkg_contents in /srv/qgis/private.gpkg")

        monkeypatch.setattr(operations, "_export_vector", broken)
        layer = _Layer("A", "parcelle")
        report = operations.export_layers([layer], str(tmp_path), project=_Project(layer))
        assert "no such table" in report.failed["parcelle"]
        assert report.details["internal_failures"] == ["parcelle"]


class TestExportPackages:
    """2026-11-22: style files, one GeoPackage, one zip (the real files: tests/qgis_headless/check_agent_export.py)."""

    @staticmethod
    def _writer(written, cancel=None):
        def write(layer, path, driver, crs, project, feedback=None, table="", append=False):
            written.append((layer.name(), os.path.basename(path), driver, table, append))
            with open(path, "a") as handle:
                handle.write(layer.name())
            if cancel is not None:
                cancel.cancel()
            return True, path, ""
        return write

    @staticmethod
    def _styles(monkeypatch):
        """save_layer_style writes ``<stem>.<format>`` as the real one does."""
        def save(layer, path, style_format, datatype=None):
            with open(os.path.splitext(path)[0] + f".{style_format}", "w") as handle:
                handle.write(layer.name())
            return True
        module = importlib.import_module(f"{_PKG}.core.export.style_exporter")
        monkeypatch.setattr(module, "save_layer_style", save)

    def test_zip_never_overwrites_nor_touches_the_folder(self, vector_world, tmp_path, monkeypatch):
        monkeypatch.setattr(operations, "_export_vector", self._writer([]))
        (tmp_path / "parcelle.gpkg").write_text("keep")
        (tmp_path / "export.zip").write_text("older")
        layers = [_Layer("A", "parcelle"), _Layer("B", "route")]
        report = operations.export_layers(layers, str(tmp_path), project=_Project(*layers), zip_archive=True)
        assert report.ok and report.package == str(tmp_path / "export_2.zip")
        assert report.outputs == {"parcelle": "parcelle.gpkg", "route": "route.gpkg"}
        assert sorted(zipfile.ZipFile(report.package).namelist()) == ["parcelle.gpkg", "route.gpkg"]
        assert sorted(os.listdir(tmp_path)) == ["export.zip", "export_2.zip", "parcelle.gpkg"]  # no hidden folder left
        assert (tmp_path / "parcelle.gpkg").read_text() == "keep" and (tmp_path / "export.zip").read_text() == "older"

    def test_a_canceled_zip_keeps_nothing(self, vector_world, tmp_path, monkeypatch):
        feedback = _Feedback()
        monkeypatch.setattr(operations, "_export_vector", self._writer([], cancel=feedback))
        layers = [_Layer("A", "parcelle"), _Layer("B", "route")]
        report = operations.export_layers(layers, str(tmp_path), project=_Project(*layers), zip_archive=True,
                                          feedback=feedback, package_name="lot")
        assert report.error == "canceled" and not report.done and not report.outputs and not report.package
        assert report.failed == {"parcelle": "not kept: canceled"}
        assert os.listdir(tmp_path) == []

    def test_single_file_one_table_each(self, vector_world, tmp_path, monkeypatch):
        written = []
        monkeypatch.setattr(operations, "_export_vector", self._writer(written))
        layers = [_Layer("A", "parcelle"), _Layer("B", "PARCELLE"), _Layer("C", "gpkg_x"), _Layer("D", "layer_styles")]
        report = operations.export_layers(layers, str(tmp_path), project=_Project(*layers), single_file=True,
                                          package_name="lot.gpkg")
        assert [row[1:] for row in written] == [
            ("lot.gpkg", "GPKG", "parcelle", False), ("lot.gpkg", "GPKG", "PARCELLE_2", True),
            ("lot.gpkg", "GPKG", "t_gpkg_x", True), ("lot.gpkg", "GPKG", "layer_styles_2", True)]
        assert report.ok and report.package == str(tmp_path / "lot.gpkg") and not report.outputs
        assert report.tables == {"parcelle": "parcelle", "PARCELLE": "PARCELLE_2", "gpkg_x": "t_gpkg_x",
                                 "layer_styles": "layer_styles_2"}
        assert report.to_dict()["tables"] == report.tables and "styles" not in report.to_dict()

    def test_styles_beside_each_file_but_a_spreadsheet(self, vector_world, tmp_path, monkeypatch):
        monkeypatch.setattr(operations, "_export_vector", self._writer([]))
        self._styles(monkeypatch)
        (tmp_path / "out").mkdir()
        (tmp_path / "out" / "parcelle.sld").symlink_to(tmp_path / "victim.sld")
        layers = [_Layer("A", "parcelle"), _Layer("B", "route")]
        report = operations.export_layers(layers, str(tmp_path / "out"), project=_Project(*layers),
                                          vector_format="ESRI Shapefile", styles="sld")
        assert report.styles == {"parcelle": str(tmp_path / "out" / "parcelle.sld"),
                                 "route": str(tmp_path / "out" / "route.sld")}
        assert not (tmp_path / "out" / "parcelle.sld").is_symlink() and not (tmp_path / "victim.sld").exists()
        report = operations.export_layers(layers, str(tmp_path / "csv"), project=_Project(*layers),
                                          vector_format="CSV", styles="qml")
        assert report.ok and not report.styles and sorted(os.listdir(tmp_path / "csv")) == ["parcelle.csv", "route.csv"]

    def test_a_style_not_written_is_a_note(self, vector_world, tmp_path, monkeypatch):
        monkeypatch.setattr(operations, "_export_vector", self._writer([]))
        module = importlib.import_module(f"{_PKG}.core.export.style_exporter")
        monkeypatch.setattr(module, "save_layer_style", lambda *args, **kwargs: False)
        layer = _Layer("A", "parcelle")
        report = operations.export_layers([layer], str(tmp_path), project=_Project(layer), styles="qml")
        assert report.ok and not report.styles
        assert report.details["notes"] == {"parcelle": "its QML style could not be written"}

    @pytest.mark.parametrize("options", [
        {}, {"styles": "qml"}, {"styles": "sld"}, {"vector_format": "CSV", "styles": "qml"}, {"single_file": True},
        {"vector_format": "ESRI Shapefile", "styles": "sld"}, {"single_file": True, "styles": "sld", "package_name": "lot.gpkg"},
        {"point_cloud_format": "COPC"}])
    def test_the_files_replaced_are_told_as_the_export_names_them(self, vector_world, tmp_path, monkeypatch, options):
        """27/12/2026: Auto asks before an export replaces a file: the same export again replaces every file of the first."""
        card_facts = importlib.import_module(f"{_PKG}.adapters.agent.card_facts")
        exporters = importlib.import_module(f"{_PKG}.adapters.qgis.coverage_layers.exporters")
        capability = importlib.import_module(f"{_PKG}.adapters.qgis.point_cloud_capability")
        writer_module = importlib.import_module(f"{_PKG}.core.export.gpkg_layer_tree_writer")
        kinds = {"R": operations.LayerKind.RASTER, "W": operations.LayerKind.RASTER, "P": operations.LayerKind.POINT_CLOUD}
        layers = [_Layer("A", "parcelle"), _Layer("R", "parcelle"), _Layer("B", "PARCELLE"), _Layer("P", "lidar: 2024"),
                  _Layer("W", "osm")]
        project, folder = _Project(*layers), tmp_path / "out"

        def written(layer, path, *args, **kwargs):
            self._writer([])(layer, path, "", None, None)
            return types.SimpleNamespace(success=True, path=path, message="")
        monkeypatch.setattr(operations, "layer_kind", lambda layer: kinds.get(layer.id(), operations.LayerKind.VECTOR))
        monkeypatch.setattr(operations, "_project", lambda given=None: given or project)
        monkeypatch.setattr(operations, "_export_vector", self._writer([]))
        monkeypatch.setattr(exporters, "export_raster", written)
        monkeypatch.setattr(exporters, "export_point_cloud", written)
        monkeypatch.setattr(capability, "is_non_analysis_raster", lambda layer: layer.id() == "W")  # a web basemap
        monkeypatch.setattr(writer_module, "write_layer_styles_to_gpkg", lambda path, pairs: True)
        monkeypatch.setattr(card_facts, "export_folder", lambda root, subfolder: str(folder) if root else None)
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", types.SimpleNamespace(instance=lambda: project))
        self._styles(monkeypatch)
        call = dict(options, layers=["A", "R", "B", "P", "W", "gone"])
        assert card_facts.replaced_files(call, None, tmp_path) == []  # an empty folder
        report = operations.export_layers(layers, str(folder), project=project, **options)
        assert report.ok, report.to_dict()
        (folder / "of the user.gpkg").write_text("kept")
        found = card_facts.replaced_files(call, None, tmp_path)
        assert sorted(os.path.basename(path) for path in found) == sorted(set(os.listdir(folder)) - {"of the user.gpkg"})
        facts = card_facts.export_layers_facts(call, None, tmp_path)  # what the card says: each file, by its name
        assert facts["predicted"] and facts["existing"] == [os.path.basename(path) for path in found]
        assert card_facts.replaced_files(dict(call, zip=True), None, tmp_path) == []
        assert card_facts.replaced_files(call, None, None) is None  # no export folder chosen yet
        assert not card_facts.export_layers_facts(call, None, None)["predicted"]

    @pytest.mark.parametrize("options, layers, replaced", [
        ({}, ["A", "R"], ["roads.tif"]),  # roads.gpkg is the data of a layer of the project: the export refuses it
        ({"package_name": "roads", "single_file": True}, ["A"], []),
        ({"package_name": "roads", "single_file": True}, ["A", "R"], []),  # and the raster with it
        ({"single_file": True}, ["R"], ["roads.tif"]),  # no vector layer: export.gpkg is not written
        ({"single_file": True}, ["A", "R"], ["export.gpkg", "roads.tif"]),
        ({"single_file": True, "vector_format": "CSV"}, ["A", "R"], [])])  # refused whole
    def test_a_file_the_export_does_not_write_is_not_told_replaced(self, vector_world, tmp_path, monkeypatch, options,
                                                                   layers, replaced):
        """28/12/2026: the question of an export named a file it then refused to write, or did not write at all."""
        card_facts = importlib.import_module(f"{_PKG}.adapters.agent.card_facts")
        exporters = importlib.import_module(f"{_PKG}.adapters.qgis.coverage_layers.exporters")
        capability = importlib.import_module(f"{_PKG}.adapters.qgis.point_cloud_capability")
        for name in ("roads.gpkg", "roads.csv", "roads.tif", "export.gpkg"):
            (tmp_path / name).write_text("kept")
        project = _Project(_Layer("A", "roads"), _Layer("R", "roads"))
        sources = types.SimpleNamespace(layer_using=lambda path: "x" if os.path.basename(path) == "roads.gpkg" else None)

        def written(layer, path, *args, **kwargs):
            self._writer([])(layer, path, "", None, None)
            return types.SimpleNamespace(success=True, path=path, message="")
        monkeypatch.setattr(operations, "layer_kind", lambda layer: (
            operations.LayerKind.RASTER if layer.id() == "R" else operations.LayerKind.VECTOR))
        monkeypatch.setattr(operations, "_project", lambda given=None: given or project)
        monkeypatch.setattr(operations, "_export_vector", self._writer([]))
        monkeypatch.setattr(exporters, "export_raster", written)
        monkeypatch.setattr(exporters, "export_sources", lambda layers=(), project=None: sources)
        monkeypatch.setattr(capability, "is_non_analysis_raster", lambda layer: False)
        monkeypatch.setattr(card_facts, "export_folder", lambda root, subfolder: str(tmp_path))
        found = card_facts.replaced_files(dict(options, layers=layers), None, tmp_path)
        assert [os.path.basename(path) for path in found] == replaced
        operations.export_layers([project.layers[layer_id] for layer_id in layers], str(tmp_path), project=project,
                                 **options)
        assert sorted(name for name in os.listdir(tmp_path) if (tmp_path / name).read_text() != "kept") == replaced

    @pytest.mark.parametrize("options, words", [
        ({"single_file": True, "vector_format": "GeoJSON"}, "vector_format must be GPKG"),
        ({"styles": "lyrx"}, "unknown style format"),
        ({"vector_format": "DXF"}, "unknown vector format"),
    ])
    def test_refused(self, vector_world, tmp_path, options, words):
        layer = _Layer("A", "parcelle")
        report = operations.export_layers([layer], str(tmp_path / "out"), project=_Project(layer), **options)
        assert words in report.error and not (tmp_path / "out").exists()

    def test_a_single_geopackage_read_by_a_layer_is_refused_by_its_name(self, vector_world, tmp_path, monkeypatch):
        written = []
        monkeypatch.setattr(operations, "_export_vector", self._writer(written))
        source = tmp_path / "export.gpkg"
        source.write_bytes(b"precious")
        layer = _Layer("A", "parcelle")
        layer.source = lambda: f"{source}|layername=parcelle"
        project = _Project(layer)
        project.mapLayers = lambda: project.layers
        report = operations.export_layers([layer], str(tmp_path), project=project, single_file=True)
        assert report.error == "not written: export.gpkg is the data source of the layer 'parcelle'"
        assert not written and source.read_bytes() == b"precious"

    def test_a_folder_that_cannot_hold_the_zip_is_an_error(self, vector_world, tmp_path, monkeypatch):
        def refused(**kwargs):
            raise PermissionError(13, "Permission denied")

        monkeypatch.setattr(operations.tempfile, "mkdtemp", refused)
        layer = _Layer("A", "parcelle")
        report = operations.export_layers([layer], str(tmp_path), project=_Project(layer), zip_archive=True)
        assert report.error == "the export folder cannot be written (Permission denied)" and not report.done

    def test_a_driver_this_qgis_lacks_is_refused_in_words(self, vector_world, tmp_path, monkeypatch):
        written = []
        monkeypatch.setattr(operations, "_export_vector", self._writer(written))
        monkeypatch.setattr(operations, "_available_driver", lambda candidates: "")
        layer = _Layer("A", "parcelle")
        report = operations.export_layers([layer], str(tmp_path), project=_Project(layer), vector_format="GeoParquet")
        assert report.error == "GeoParquet cannot be written: the GDAL of this QGIS has no Parquet driver"
        assert not written and os.listdir(tmp_path) == []

    def test_kml_falls_back_on_the_older_driver(self, vector_world, tmp_path, monkeypatch):
        written = []
        monkeypatch.setattr(operations, "_export_vector", self._writer(written))

        class _Writer:
            @staticmethod
            def supportedFiltersAndFormats():
                return [types.SimpleNamespace(driverName=name) for name in ("GPKG", "KML")]

        monkeypatch.setattr(sys.modules["qgis.core"], "QgsVectorFileWriter", _Writer, raising=False)
        layer = _Layer("A", "parcelle")
        report = operations.export_layers([layer], str(tmp_path), project=_Project(layer), vector_format="KML")
        assert report.ok and written == [("parcelle", "parcelle.kml", "KML", "", False)]

    def test_a_sidecar_keeps_two_layers_of_one_name_apart(self):
        used = set()
        assert operations._unique_path("/o/mnt.gpkg", used, ".qml") == "/o/mnt.gpkg"
        assert operations._unique_path("/o/mnt.tif", used, ".qml") == "/o/mnt_2.tif"  # mnt.qml is the vector's
        assert operations._unique_path("/o/mnt.laz", used) == "/o/mnt.laz"  # no style: as before

    @pytest.mark.parametrize("name, stem", [("export", "export"), ("Lot 31.zip", "Lot 31"), ("a/b.gpkg", "a_b"),
                                            ("", "export"), ("..", "export")])
    def test_package_stem(self, name, stem):
        assert operations._package_stem(name) == stem


class TestHomonymsEverywhere:
    def test_cross_filter_targets(self, vector_world):
        twin = _Layer("T2", "batiment")
        project = _Project(vector_world.source, vector_world.target, twin)
        task = _CrossTask("S", ["T", "T2"])
        task.steps = 2
        task.run = lambda: True
        report = operations.cross_filter(vector_world.source, ["T", "T2"], project=project, service=_Service(task))
        assert report.done == {"T": "batiment", "T2": "batiment (T2)"}
        assert set(report.details["layers"]) == {"batiment", "batiment (T2)"}

    def test_clear_filters(self, vector_world):
        twin = _Layer("T2", "batiment")
        service = MagicMock()
        service.unfilter.return_value = ["T"]
        report = operations.clear_filters(["T", "T2"], project=_Project(vector_world.target, twin), service=service)
        assert report.done == {"T": "batiment"}
        assert report.skipped == {"batiment (T2)": "not filtered"}

    def test_clear_filters_says_which_layer_is_still_filtered(self, vector_world):
        """Its source did not open again: not « not filtered » (30/12/2026)."""
        service = MagicMock(last_failed={"T": "The saved source could not be opened"})
        service.unfilter.return_value = []
        report = operations.clear_filters(["T"], project=_Project(vector_world.target), service=service)
        assert report.done == {} and report.skipped == {}
        assert report.failed == {"batiment": "The saved source could not be opened"}

    def test_clear_filters_gives_back_the_filter_a_layer_held(self, vector_world):
        """A filter of FILTERING taken back when the choice it was made from changes (20/12/2026): each layer gets
        back the filter it held before, not none."""
        service = MagicMock()
        service.unfilter.return_value = ["T"]
        project = _Project(vector_world.source, vector_world.target)
        operations.clear_filters(["S", "T"], project=project, service=service, history_key="k", said="Unfilter: a",
                                 subsets={"S": "", "T": '"kind" = 2'})
        assert service.unfilter.call_args.kwargs == dict(project=project, description="Unfilter: a",
                                                         subsets={"S": "", "T": '"kind" = 2'})
        operations.clear_filters(["S", "T"], project=project, service=service, subsets={"S": "", "T": ""})
        assert "subsets" not in service.unfilter.call_args.kwargs, "none to give back: a plain Unfilter"


class TestCacheTidied:
    """The derived files of automation runs are removed (the dock only tidied after its own runs)."""

    def test_tidied_after_a_filter(self, vector_world):
        operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                service=_Service(_CrossTask("S", ["T"])))
        assert vector_world.tidied == [vector_world.project]

    def test_tidied_after_a_failed_filter(self, vector_world):
        operations.cross_filter(vector_world.source, ["ghost"], project=vector_world.project)
        assert vector_world.tidied == [vector_world.project]

    def test_not_tidied_when_refused_busy(self, vector_world):
        operations._RUNNING.append("export_layers")
        operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project)
        assert vector_world.tidied == []

    def test_not_tidied_after_an_export(self, vector_world, tmp_path):
        operations.export_layers([], str(tmp_path), project=vector_world.project)
        assert vector_world.tidied == []

    def test_tidy_failure_does_not_break_the_operation(self, vector_world, monkeypatch):
        def broken(project=None):
            raise OSError("cache folder gone")
        monkeypatch.setattr(service_mod, "tidy_cache", broken)
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=_Service(_CrossTask("S", ["T"])))
        assert report.ok


class TestNumbersChecked:
    """Python API / Processing: NaN or infinite buffer refused with a message, never run."""

    @pytest.mark.parametrize("buffer, coverage", [(float("nan"), 0), (float("inf"), 0), (0, float("nan")), (0, 150)])
    def test_cross_filter(self, vector_world, buffer, coverage):
        service = _Service(_CrossTask("S", ["T"]))
        report = operations.cross_filter(vector_world.source, ["batiment"], buffer=buffer, coverage_min=coverage,
                                         project=vector_world.project, service=service)
        assert report.error and not report.done
        assert service.task.steps == 0


class _Geometry:
    """QgsGeometry stand-in whose reprojection fails (QgsCsException)."""

    def __init__(self, other=None):
        pass

    def isNull(self):
        return False

    def isEmpty(self):
        return False

    def transform(self, transform):
        raise RuntimeError("forward transform of (1e+20, 0): latitude or longitude exceeded limits")


class TestGeometryFilterErrors:
    @pytest.fixture
    def geometry(self, monkeypatch):
        qgis_core = sys.modules["qgis.core"]
        monkeypatch.setattr(qgis_core, "QgsGeometry", _Geometry, raising=False)
        monkeypatch.setattr(qgis_core, "QgsCoordinateTransform", lambda *args: "transform", raising=False)
        return _Geometry()

    def test_transform_failure_is_a_report_error(self, vector_world, geometry):
        crs = MagicMock()
        crs.isValid.return_value = True
        report = operations.cross_filter_by_geometry(geometry, crs, ["batiment"], project=vector_world.project)
        assert "latitude or longitude" in report.error

    def test_nan_buffer_is_a_report_error(self, vector_world, geometry):
        report = operations.cross_filter_by_geometry(geometry, None, ["batiment"], buffer=float("nan"),
                                                     project=vector_world.project)
        assert "finite" in report.error


class TestExportReport:
    def test_homonym_layers_both_reported(self, vector_world, tmp_path, monkeypatch):
        first, second = _Layer("A", "parcelle"), _Layer("B", "parcelle")
        monkeypatch.setattr(operations, "_export_vector",
                            lambda layer, path, driver, crs, project, feedback=None: (True, path, ""))
        report = operations.export_layers([first, second], str(tmp_path), project=_Project(first, second))
        assert report.done == {"A": "parcelle", "B": "parcelle (B)"}
        assert sorted(report.outputs) == ["parcelle", "parcelle (B)"]
        assert report.outputs["parcelle"] != report.outputs["parcelle (B)"]

    @pytest.mark.skipif(sys.platform.startswith("win"), reason="symbolic links need privileges on Windows")
    def test_symlinked_output_file_is_not_written(self, vector_world, tmp_path, monkeypatch):
        # Audit 2026-10: a link planted as the output file would make the writer write anywhere.
        written = []
        monkeypatch.setattr(operations, "_export_vector",
                            lambda layer, path, driver, crs, project, feedback=None: (written.append(path) or
                                                                                      (True, path, "")))
        victim = tmp_path / "victim.txt"
        victim.write_text("keep")
        (tmp_path / "out").mkdir()
        (tmp_path / "out" / "parcelle.gpkg").symlink_to(victim)
        layer = _Layer("A", "parcelle")
        report = operations.export_layers([layer, _Layer("B", "route")], str(tmp_path / "out"),
                                          project=_Project(layer))
        assert "symbolic link" in report.failed["parcelle"]
        assert written == [str(tmp_path / "out" / "route.gpkg")]
        assert victim.read_text() == "keep"

    def test_output_file_that_is_the_source_of_a_layer_is_not_written(self, vector_world, tmp_path, monkeypatch):
        # A layer stored in out/parcelle.gpkg: the writer would overwrite the file and lose it.
        written = []
        monkeypatch.setattr(operations, "_export_vector",
                            lambda layer, path, driver, crs, project, feedback=None: (written.append(path) or
                                                                                      (True, path, "")))
        (tmp_path / "out").mkdir()
        source = tmp_path / "out" / "parcelle.gpkg"
        source.write_bytes(b"precious")
        exported, other = _Layer("A", "parcelle"), _Layer("B", "route")
        exported.source = lambda: f"{source}|layername=parcelle"
        other.source = lambda: "/data/route.shp"
        project = _Project(exported, other)
        project.mapLayers = lambda: project.layers
        report = operations.export_layers([exported, other], str(tmp_path / "out"), project=project)
        assert "data source of the layer 'parcelle'" in report.failed["parcelle"]
        assert written == [str(tmp_path / "out" / "route.gpkg")]
        assert source.read_bytes() == b"precious"

    def test_vector_writer_gets_a_child_feedback(self, vector_world, tmp_path, monkeypatch):
        captured = {}

        class _Writer:
            class WriterError:
                NoError = 0

            class SaveVectorOptions:
                feedback = None

            @staticmethod
            def writeAsVectorFormatV3(layer, path, context, options):
                captured["feedback"] = options.feedback
                options.feedback.progressChanged.emit(50.0)
                return (0, "", path)

        class _ChildFeedback(_Feedback):
            def __init__(self):
                super().__init__()
                self.progressChanged = _Signal()

        qgis_core = sys.modules["qgis.core"]
        monkeypatch.setattr(qgis_core, "QgsVectorFileWriter", _Writer, raising=False)
        monkeypatch.setattr(qgis_core, "QgsFeedback", _ChildFeedback, raising=False)
        feedback = _Feedback()
        layer = _Layer("A", "parcelle")
        report = operations.export_layers([layer, _Layer("B", "route")], str(tmp_path), feedback=feedback,
                                          project=_Project(layer))
        assert report.ok
        assert isinstance(captured["feedback"], _ChildFeedback)
        # 50 % of the first of two layers = 25 % of the export.
        assert 25.0 in feedback.progress
        assert feedback.canceled.slots == []


class TestWorkerExecution:
    @pytest.mark.parametrize("with_feedback", [False, True])
    def test_compute_worker_apply_and_progress_main(self, qt_wait_loop, with_feedback):
        import threading
        threads = {}
        feedback = _Feedback() if with_feedback else None
        task = _CrossTask("S", ["T"])
        original_run, original_apply = task.run, task.apply_results

        def run():
            threads["compute"] = threading.get_ident()
            return original_run()

        def apply(result):
            threads["apply"] = threading.get_ident()
            original_apply(result)

        task.run, task.apply_results = run, apply
        if feedback is not None:
            def progress(value):
                threads.setdefault("progress", []).append(threading.get_ident())
                feedback.progress.append(value)
            feedback.setProgress = progress
        assert operations._run_task(_Service(task), None, None, feedback) is task
        assert threads["compute"] != qt_wait_loop.main_thread
        assert threads["apply"] == qt_wait_loop.main_thread
        # 2026-10-20: a QThread, not a Python thread: the WCS provider starts Qt
        # timers in the reading thread ("Timers can only be used with threads
        # started with QThread", then a native crash in QGIS 3.44).
        assert qt_wait_loop.qthreads == [threads["compute"]]
        if feedback is not None:
            assert threads["progress"] and set(threads["progress"]) == {qt_wait_loop.main_thread}
            assert feedback.progress[-1] == 100.0
            assert not feedback.canceled.slots and not task.progressChanged.slots

    def test_main_event_loop_can_cancel_busy_worker(self, qt_wait_loop):
        import threading
        import time
        started = threading.Event()
        feedback = _Feedback()
        task = _CrossTask("S", ["T"])
        applied = []

        def run():
            started.set()
            deadline = time.monotonic() + 3
            while not task.isCanceled() and time.monotonic() < deadline:
                time.sleep(0.001)
            assert task.isCanceled(), "main event loop never canceled worker"
            return False

        original_progress = feedback.setProgress
        def cancel_on_main(value):
            assert threading.get_ident() == qt_wait_loop.main_thread
            original_progress(value)
            feedback.cancel()
        feedback.setProgress = cancel_on_main
        def computing():
            task.progressChanged.emit(10)
            return run()
        task.run = computing
        task.apply_results = lambda result: applied.append((result, threading.get_ident()))
        operations._run_task(_Service(task), None, None, feedback)
        assert started.is_set()
        assert applied == [(False, qt_wait_loop.main_thread)]
        assert not feedback.canceled.slots and not task.progressChanged.slots

    def test_worker_exception_releases_results_once_on_main(self, qt_wait_loop):
        import threading
        task = _CrossTask("S", ["T"])
        feedback = _Feedback()
        applied = []
        def broken():
            raise RuntimeError("worker failure")
        task.run = broken
        task.apply_results = lambda result: applied.append((result, threading.get_ident()))
        with pytest.raises(RuntimeError, match="worker failure"):
            operations._run_task(_Service(task), None, None, feedback)
        assert applied == [(False, qt_wait_loop.main_thread)]
        assert not feedback.canceled.slots and not task.progressChanged.slots


class TestCancelWhileApplying:
    def test_cancel_during_apply_keeps_the_applied_targets(self, vector_world):
        """Review 2026-10-20: applying waits for server filters in nested loops; a Cancel there
        cannot undo what is applied, the report must not say "canceled" with nothing done."""
        feedback = _Feedback()
        task = _CrossTask("S", ["T"])
        original_apply = task.apply_results

        def apply(result):
            feedback.cancel()  # Processing's Cancel button, clicked while a WFS filter installs
            original_apply(result)

        task.apply_results = apply
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=_Service(task), feedback=feedback)
        assert not task.isCanceled()
        assert report.done == {"T": "batiment"} and not report.error


class TestCaptureDetails:
    def test_resampled_target_metadata_survives_worker_and_collection(self, vector_world):
        task = _CrossTask("S", ["T"])
        original_apply = task.apply_results
        def apply(result):
            original_apply(result)
            task.outcomes[0].details.update(capture_resampled=True, capture_grid="128x128")
        task.apply_results = apply
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=_Service(task))
        assert report.ok
        assert report.details["layers"]["batiment"]["resampled"] is True
        assert report.details["layers"]["batiment"]["capture_grid"] == "128x128"

    @pytest.mark.parametrize("why", ["Approximate distance: 100 m measured in EPSG:3857 are 71 m on the ground here.", ""])
    def test_why_what_is_kept_is_not_exact_reaches_the_caller(self, vector_world, monkeypatch, why):
        """2026-12-28: the number of features kept was answered as an exact one."""
        notes = importlib.import_module(operations.__name__.rsplit(".public_api.", 1)[0] + ".qgis.result_notes")
        monkeypatch.setattr(notes, "result_note", lambda layer: why if layer.id() == "T" else "of the source")
        monkeypatch.setattr(_Layer, "subsetString", lambda self: "", raising=False)
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=_Service(_CrossTask("S", ["T"])))
        layer = report.details["layers"]["batiment"]
        assert layer["kept"] == 1 and layer.get("approximate", "") == why and ("approximate" in layer) is bool(why)

    def test_pixels_or_points_kept_survive_collection_apart_from_features(self, vector_world):
        """2026-11-30 (audit P11): what a raster or a point cloud keeps reaches the caller in its own unit."""
        task = _CrossTask("S", ["T"])
        original_apply = task.apply_results

        def apply(result):
            original_apply(result)
            task.outcomes[0].kept_count = None
            task.outcomes[0].details["measure"] = {"unit": "points", "kept": 1234, "of": 5000}
        task.apply_results = apply
        report = operations.cross_filter(vector_world.source, ["batiment"], project=vector_world.project,
                                         service=_Service(task))
        layer = report.details["layers"]["batiment"]
        assert layer["kept"] is None and layer["measure"] == {"unit": "points", "kept": 1234, "of": 5000}


class TestWorkerServiceLease:
    @pytest.fixture(params=["dock", "api"])
    def service(self, monkeypatch, request):
        # Use the real service cancellation and status checks, with a task that
        # stays Queued because the API computes it outside QgsTaskManager.
        service = service_mod.CrossFilterService()
        monkeypatch.setattr(service_mod, "_service", service if request.param == "dock"
                            else service_mod.CrossFilterService())
        monkeypatch.setattr(operations, "_API_SERVICE", service if request.param == "api" else None)
        core = sys.modules["qgis.core"]
        monkeypatch.setattr(core, "QgsTask", types.SimpleNamespace(
            TaskStatus=types.SimpleNamespace(Complete=3, Terminated=4)), raising=False)
        monkeypatch.setattr(core, "QgsApplication", types.SimpleNamespace(
            taskManager=lambda: types.SimpleNamespace(tasks=lambda: [], activeTasks=lambda: [])), raising=False)
        return service

    def test_unload_cancels_worker_while_main_loop_reports_background_busy(self, service, qt_wait_loop,
                                                                        monkeypatch):
        import threading
        import time
        task = _CrossTask("S", ["T"])
        task.status = lambda: 0
        callbacks = []
        task.on_done = lambda: callbacks.append("done")
        feedback = _Feedback()
        applied = []
        monkeypatch.setattr(service, "build_task", lambda *args, **kwargs: task)
        registered_after_unload = object()

        def computing():
            task.progressChanged.emit(10)
            deadline = time.monotonic() + 3
            while not task.isCanceled() and time.monotonic() < deadline:
                time.sleep(0.001)
            assert task.isCanceled(), "cancel_all did not reach the worker"
            return False

        def unload(value):
            assert threading.get_ident() == qt_wait_loop.main_thread
            assert service._running == [task]
            assert operations._background_tasks_running()
            assert operations.busy_reason() == operations.BACKGROUND_BUSY
            service.cancel_all()
            assert task.on_done is None
            # Final cleanup must use the current list, not its old reference.
            service._running.append(registered_after_unload)

        def apply(result):
            applied.append((result, threading.get_ident()))
            if task.on_done is not None:
                task.on_done()

        task.run, task.apply_results = computing, apply
        feedback.setProgress = unload
        operations._run_task(service, None, None, feedback)
        assert applied == [(False, qt_wait_loop.main_thread)]
        assert callbacks == []
        assert service._running == [registered_after_unload]
        service._running.clear()
        assert not operations._background_tasks_running()
        assert not feedback.canceled.slots and not task.progressChanged.slots

    @pytest.mark.parametrize("failure", [None, "compute", "apply"])
    def test_service_lease_is_removed_on_success_or_exception(self, service, qt_wait_loop,
                                                            monkeypatch, failure):
        task = _CrossTask("S", ["T"])
        task.status = lambda: 0
        unrelated = object()
        service._running.append(unrelated)
        monkeypatch.setattr(service, "build_task", lambda *args, **kwargs: task)
        applied = []
        feedback = _Feedback()

        def compute():
            assert service._running == [unrelated, task]
            if failure == "compute":
                raise RuntimeError("compute failed")
            return True

        def apply(result):
            # 2026-10-20: no longer "reading" while its results are applied: applying
            # a WFS key list starts a server filter, refused while a FilterMate task reads.
            assert task not in service._running
            assert not operations._background_tasks_running()
            applied.append(result)
            if failure == "apply":
                raise RuntimeError("apply failed")

        task.run, task.apply_results = compute, apply
        if failure:
            with pytest.raises(RuntimeError, match=failure + " failed"):
                operations._run_task(service, None, None, feedback)
        else:
            operations._run_task(service, None, None, feedback)
        assert applied == [failure != "compute"]
        assert service._running == [unrelated]
        assert not feedback.canceled.slots and not task.progressChanged.slots
        service._running.clear()


class TestSourceOnlyProject:
    def test_clipped_source_uses_explicit_project(self, qt_wait_loop, monkeypatch):
        import threading
        layer = _Layer("S", "raster")
        project = _Project(layer)
        after = types.SimpleNamespace(layer_id="S")
        applied = []
        def apply(current):
            assert threading.get_ident() == qt_wait_loop.main_thread
            assert current is layer
            applied.append(True)
            return after
        job = types.SimpleNamespace(layer_id="S", kind=operations.LayerKind.RASTER,
                                    clips_source=True, details={}, message="", before=object(),
                                    apply=apply, release=MagicMock())
        task = _CrossTask("S", [])
        task.source_job = job
        task._unchanged = lambda source_job, current: True
        task.apply_results = MagicMock(side_effect=AssertionError("must not resolve singleton project"))
        service = _Service(task)
        service.history = MagicMock()
        cache = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.cache")
        cache.is_closed = lambda: False
        cache.settle = MagicMock()
        monkeypatch.setitem(sys.modules, cache.__name__, cache)
        report = operations._source_only(layer, operations.LayerKind.RASTER, job,
                                         operations.OperationReport(), service, True, project=project)
        assert report.ok and report.done == {"S": "raster"}
        assert applied == [True]
        job.release.assert_called_once_with()
        service.history.push.assert_called_once()
        assert not service._running

    def test_detached_source_is_released_without_compute_or_apply(self, monkeypatch):
        job = types.SimpleNamespace(clips_source=True, release=MagicMock(), apply=MagicMock())
        service = _Service(_CrossTask("S", []))
        monkeypatch.setattr(service, "build_task", MagicMock())
        report = operations._source_only(_Layer("S", "detached"), operations.LayerKind.RASTER, job,
                                         operations.OperationReport(), service, False, project=_Project())
        assert report.error and not report.done
        job.release.assert_called_once_with()
        job.apply.assert_not_called()
        service.build_task.assert_not_called()


class TestDiagnosticTranslation:
    def test_new_diagnostics_use_operations_translation_context(self, monkeypatch):
        translate = MagicMock(side_effect=lambda context, text: "translated: " + text)
        monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                            types.SimpleNamespace(translate=translate), raising=False)
        message = "rendered or unsupported raster: cannot be a filter target"
        assert operations._tr(message) == "translated: " + message
        translate.assert_called_once_with("FilterMateOperations", message)


class TestGuiReentry:
    @pytest.mark.parametrize("method", ["manage_task", "_execute_filter_task"])
    @pytest.mark.parametrize("task_name", ["filter", "unfilter", "reset", "export"])
    def test_gui_launch_is_refused_during_api_nested_loop(self, qt_wait_loop, monkeypatch, method, task_name):
        import ast
        import threading
        tree = ast.parse((_ROOT / "filter_mate_app.py").read_text())
        app_class = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                         and node.name == "FilterMateApp")
        function = next(node for node in app_class.body if isinstance(node, ast.FunctionDef) and node.name == method)
        running = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                       and node.name == "_api_operation_running")
        warnings = MagicMock()
        namespace = {"__package__": _PKG, "__name__": _PKG + ".filter_mate_app", "sys": sys, "logger": MagicMock(),
                     "iface": types.SimpleNamespace(messageBar=lambda: warnings),
                     "QCoreApplication": types.SimpleNamespace(translate=lambda context, text: text)}
        exec(compile(ast.Module(body=[running, function], type_ignores=[]), str(_ROOT / "filter_mate_app.py"), "exec"),
             namespace)
        # Any attempt to prepare a layer/task after the gate hits missing app
        # attributes and fails the regression, before it can mutate a target.
        gui_app = types.SimpleNamespace()
        task = _CrossTask("S", ["T"])
        release = threading.Event()
        feedback = _Feedback()
        monkeypatch.setattr(operations, "_background_tasks_running", lambda: False)

        def compute():
            task.progressChanged.emit(10)
            assert release.wait(3), "nested main loop did not handle GUI launch"
            return True

        def gui_launch(value):
            assert operations._RUNNING
            assert not release.is_set()
            assert threading.get_ident() == qt_wait_loop.main_thread
            try:
                arguments = (task_name, {}) if method == "_execute_filter_task" else (task_name,)
                namespace[method](gui_app, *arguments)
            finally:
                release.set()
        task.run = compute
        feedback.setProgress = gui_launch

        @operations._exclusive(tidy=False)
        def api_operation():
            return operations._run_task(_Service(task), None, None, feedback)

        assert api_operation() is task
        warnings.pushWarning.assert_called_once()
        assert not operations._RUNNING


class TestVectorTiles:
    """2026-10-20: the class-based kind saw no vector tiles, the API skipped them as unfilterable."""

    @pytest.fixture
    def tiles(self, idle, monkeypatch):
        tile_class = type("QgsVectorTileLayer", (_Layer,), {})
        layers = types.SimpleNamespace(tiles=tile_class("V", "plan_ign"), zone=_Layer("Z", "zone"))
        layers.project = _Project(layers.tiles, layers.zone)
        layers.project.mapLayers = lambda: dict(layers.project.layers)
        monkeypatch.setattr(operations, "_install_registry", lambda project: None)
        return layers

    def test_class_based_kind_of_a_tile_layer(self, tiles):
        assert operations.layer_kind(tiles.tiles) is operations.LayerKind.VECTOR_TILE

    def test_tiles_are_a_target(self, tiles):
        report = operations.OperationReport()
        specs, kept = operations._project_targets([tiles.tiles], tiles.project, "Z", report)
        assert [(spec.layer_id, spec.kind) for spec in specs] == [("V", operations.LayerKind.VECTOR_TILE)]
        assert kept == [tiles.tiles] and not report.skipped

    def test_tiles_are_never_a_source(self, tiles, monkeypatch):
        monkeypatch.setattr(operations, "_source_job", MagicMock(side_effect=AssertionError("tile source job")))
        report = operations.cross_filter(tiles.tiles, [tiles.zone], project=tiles.project)
        assert "filter targets only" in report.error and not report.done

    def test_clear_filters_hands_tiles_to_the_service(self, tiles):
        service = MagicMock()
        service.unfilter.return_value = ["V"]
        report = operations.clear_filters([tiles.tiles], project=tiles.project, service=service)
        assert service.unfilter.call_args.args[2] == {"V": operations.LayerKind.VECTOR_TILE}
        assert report.done == {"V": "plan_ign"}

    def test_filter_state_lists_a_filtered_tile_layer(self, tiles, monkeypatch):
        snapshots = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.snapshots")
        snapshot = types.SimpleNamespace(subset="", derived=True, tile_filter="intersects($geometry, @zone)")
        snapshots.take_snapshot = lambda layer, kind: (snapshot if kind is operations.LayerKind.VECTOR_TILE
                                                       else types.SimpleNamespace(subset="", derived=False))
        monkeypatch.setitem(sys.modules, snapshots.__name__, snapshots)
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsVectorLayer", type("QgsVectorLayer", (), {}), raising=False)
        rows = operations.filter_state(project=tiles.project)
        assert rows == [{"id": "V", "name": "plan_ign", "kind": "vector_tile",
                         "subset": "intersects($geometry, @zone)", "derived": False, "source": ""}]


class TestFavoriteClips:
    """2026-10-20: a favorite's WCS clip ran on the main thread, failed, and was reported done."""

    @pytest.fixture
    def favorite_world(self, idle, monkeypatch):
        dem = _Layer("DEM", "mnt_wcs")
        project = _Project(dem)
        project.mapLayers = lambda: dict(project.layers)
        monkeypatch.setattr(operations, "_install_registry", lambda project: None)
        signature = types.ModuleType(f"{_PKG}.core.domain.layer_signature")
        signature.LayerSignature = types.SimpleNamespace(compute=lambda layer: layer.id())
        monkeypatch.setitem(sys.modules, signature.__name__, signature)
        favorite = types.SimpleNamespace(id="f1", name="toulouse", expression="", remote_layers={}, layer_id=None,
                                         layer_name=None, spatial_config={"coverage_layers": [{"layer_id": "DEM"}]})
        monkeypatch.setattr(operations, "find_favorite", lambda name, service, project: favorite)
        bridge = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.favorites_bridge")
        bridge.COVERAGE_KEY = "coverage_layers"
        calls = []

        def apply(entries, service=None, project=None, synchronous=False, kind_of=None, applied=None, **hooks):
            # The real bridge: with ``run`` the clip is computed and waited for, without it queued and counted.
            calls.append(dict(synchronous=synchronous, hooks=sorted(hooks)))
            request = types.SimpleNamespace(targets=(types.SimpleNamespace(layer_id="DEM"),))
            reason = hooks["run"]("bridge service", request, "clip job") if "run" in hooks else ""
            if reason:
                hooks["failed"]["DEM"] = reason
                return 0
            applied.append("DEM")
            return 1

        bridge.apply = apply
        monkeypatch.setitem(sys.modules, bridge.__name__, bridge)
        return types.SimpleNamespace(project=project, calls=calls)

    @staticmethod
    def _task(success, message=""):
        return types.SimpleNamespace(error="", isCanceled=lambda: False, outcomes=[
            types.SimpleNamespace(layer_id="DEM", success=success, message=message, details={})])

    def test_failed_clip_is_a_failure(self, favorite_world, monkeypatch):
        ran = []
        monkeypatch.setattr(operations, "_run_task", lambda service, request, job, feedback=None, project=None: (
            ran.append((service, job)) or self._task(False, "remote raster target must run in a worker thread")))
        report = operations.apply_favorite("toulouse", service=MagicMock(), project=favorite_world.project)
        assert ran == [("bridge service", "clip job")]
        assert "DEM" not in report.done
        assert report.failed == {"mnt_wcs": "remote raster target must run in a worker thread"}
        assert "coverage_layers_missing" not in report.details

    def test_clip_runs_in_the_api_worker(self, favorite_world, monkeypatch):
        monkeypatch.setattr(operations, "_run_task", lambda service, request, job, feedback=None, project=None: self._task(True))
        report = operations.apply_favorite("toulouse", service=MagicMock(), project=favorite_world.project)
        assert report.ok and report.done == {"DEM": "mnt_wcs"}
        assert favorite_world.calls == [dict(synchronous=False, hooks=["canceled", "failed", "run"])]


class TestPointCloudAndNotWithoutFilter:
    """2026-11-12: AND NOT on a point cloud without a filter keeps every point but the criteria.

    It was refused ("AND NOT needs an existing filter"), the source as the layers of filter_point_clouds.
    """

    class _Cloud:
        def __init__(self, subset=""):
            self.subset = subset

        def id(self):
            return "pc"

        def name(self):
            return "dalle"

        def subsetString(self):
            return self.subset

        def setSubsetString(self, subset):
            self.subset = subset
            return True

        def triggerRepaint(self):
            pass

    @pytest.fixture
    def snapshots(self, monkeypatch):
        module = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.snapshots")

        def take_snapshot(layer, kind):
            subset = layer.subsetString()
            return types.SimpleNamespace(layer_id=layer.id(), subset=subset,
                                         same_state=lambda other: other.subset == subset)

        module.take_snapshot = take_snapshot
        monkeypatch.setitem(sys.modules, module.__name__, module)
        return module

    @pytest.mark.parametrize("previous, operator, expected", [
        ("", "AND NOT", "NOT (\nClassification = 2\n)"),
        ("Z > 5", "AND NOT", "(Z > 5) AND NOT (Classification = 2)"),
        ("", "AND", "Classification = 2"),
    ])
    def test_filter_point_clouds(self, idle, snapshots, monkeypatch, previous, operator, expected):
        cloud = self._Cloud(previous)
        monkeypatch.setattr(operations, "resolve_layer", lambda reference, project: cloud)
        monkeypatch.setattr(operations, "layer_kind", lambda layer: operations.LayerKind.POINT_CLOUD)
        service = types.SimpleNamespace(history=MagicMock())
        report = operations.filter_point_clouds(["dalle"], "Classification = 2", operator=operator,
                                                project=_Project(), service=service)
        assert report.failed == {} and report.done == {"pc": "dalle"}
        assert cloud.subset == expected

    @pytest.mark.parametrize("previous, operator, subset, selection", [
        ("", "AND NOT", "NOT (\nClassification = 6\n)", "Classification = 6"),
        ("Z > 5", "AND NOT", "(Z > 5) AND NOT (Classification = 6)", "(Z > 5) AND (Classification = 6)"),
        ("Z > 5", "OR", "(Z > 5) OR (Classification = 6)", "Classification = 6"),
        ("Z > 5", "AND", "(Z > 5) AND (Classification = 6)", "(Z > 5) AND (Classification = 6)"),
        ("Z > 5", None, "Classification = 6", "Classification = 6"),
    ])
    def test_point_cloud_source(self, snapshots, monkeypatch, previous, operator, subset, selection):
        # 2026-11-12: the footprint sent to the targets is read on the criteria (the selection),
        # not on the subset the source operator sets (NOT (criteria) under AND NOT)
        cloud = self._Cloud(previous)
        jobs = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.source_jobs")
        jobs.PointCloudSourceJob = lambda layer, resolution, before=None, selection=None: types.SimpleNamespace(
            details={}, selection=selection)
        monkeypatch.setitem(sys.modules, jobs.__name__, jobs)
        monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.coverage_layers"], "source_jobs", jobs,
                            raising=False)
        job = operations._source_job(cloud, operations.LayerKind.POINT_CLOUD, operations.OperationReport(),
                                     selected_only=True, raster_selection=None,
                                     point_cloud_criteria="Classification = 6", source_operator=operator,
                                     filter_source=True, footprint_resolution=2.0, max_pixels=None)
        assert cloud.subset == subset
        assert job.details["subset"] == subset
        assert job.selection == selection


class TestFailuresAreSaidInError:
    """Audit P1 (2026-11-29): a cross filter whose every target failed answered ``error: null``, the cause only in
    ``failed``: read as a success by whoever looks at ``error``."""

    def _report(self, **fields):
        from core.domain.api_requests import OperationReport
        return OperationReport(**fields)

    def test_every_target_failed_says_it_in_error_with_the_reasons(self):
        report = operations._say_failures(self._report(failed={"Cours d'eau": "subset rejected by the provider",
                                                               "Bâtiments": "the service did not answer"}))
        assert report.error.startswith("nothing was filtered, 2 target layer(s) failed")
        assert "Cours d'eau: subset rejected by the provider" in report.error and "Bâtiments:" in report.error
        assert not report.ok

    def test_some_filtered_leaves_error_empty(self):
        report = operations._say_failures(self._report(done={"a": "A"}, failed={"B": "refused"}))
        assert report.error == "" and report.failed == {"B": "refused"}

    def test_an_error_already_there_is_kept(self):
        report = operations._say_failures(self._report(error="canceled", failed={"B": "x"}))
        assert report.error == "canceled"

    def test_many_failures_are_cut_to_three(self):
        report = operations._say_failures(self._report(failed={f"L{n}": "no" for n in range(5)}))
        assert "(and 2 more)" in report.error and "L3" not in report.error

    def test_what_an_exception_said_stays_in_the_log(self):
        """The text of an internal failure (a path, SQL, a module) is not sent to a REST client nor to the model."""
        report = operations._say_failures(self._report(
            failed={"A": "/home/u/.cache/x.gpkg: boom"}, details={"internal_failures": ["A"]}))
        assert "boom" not in report.error and "/home/u" not in report.error and "internal error" in report.error

    def test_nothing_failed_nothing_said(self):
        assert operations._say_failures(self._report(done={"a": "A"})).error == ""


@pytest.fixture
def explicit_source(vector_world, monkeypatch):
    """Use the real source choice, with a job recording what would reach the worker."""
    monkeypatch.setattr(operations, '_source_job', _SOURCE_JOB)
    source = vector_world.source
    source.selectedFeatureIds = lambda: [3]
    source.selectedFeatureCount = MagicMock(side_effect=AssertionError('selection must not be read'))
    source.getSelectedFeatures = MagicMock(side_effect=AssertionError('selection must not be read'))
    source.getFeatures = MagicMock(side_effect=AssertionError('layer must not be read'))
    source.featureCount = MagicMock(side_effect=AssertionError('layer must not be counted'))
    jobs = types.ModuleType(f'{_PKG}.adapters.qgis.coverage_layers.source_jobs')
    made = []

    def vector_job(layer, features):
        geometries = [feature.geometry() if hasattr(feature, 'geometry') else feature for feature in features]
        job = types.SimpleNamespace(before=None, layer_id=layer.id(), kind=operations.LayerKind.VECTOR,
                                    details={}, geometries=geometries)
        made.append(job)
        return job
    jobs.VectorSourceJob = vector_job
    monkeypatch.setitem(sys.modules, jobs.__name__, jobs)
    monkeypatch.setattr(sys.modules[f'{_PKG}.adapters.qgis.coverage_layers'], 'source_jobs', jobs, raising=False)
    vector_world.jobs = made
    return vector_world


class TestExplicitCrossSource:
    def test_given_features_leave_the_selection_and_layer_reads_alone(self, explicit_source):
        world = explicit_source
        feature = types.SimpleNamespace(geometry=lambda: 'geometry 1')
        service = _Service(_CrossTask('S', ['T']))
        report = operations.cross_filter(world.source, [world.target], source_features=[feature],
                                         service=service, project=world.project)
        assert report.ok and world.jobs[0].geometries == ['geometry 1']
        assert world.source.selectedFeatureIds() == [3]
        world.source.selectedFeatureCount.assert_not_called()
        world.source.getFeatures.assert_not_called()

    def test_geometry_values_are_passed_to_the_source_job_too(self, explicit_source):
        world = explicit_source
        geometry = object()
        report = operations.cross_filter(world.source, [world.target], source_features=[geometry], selected_only=False,
                                         service=_Service(_CrossTask('S', ['T'])), project=world.project)
        assert report.ok and world.jobs[0].geometries == [geometry]

    def test_an_explicit_empty_source_never_falls_back_to_the_layer(self, explicit_source):
        world = explicit_source
        service = _Service(_CrossTask('S', ['T']))
        report = operations.cross_filter(world.source, [world.target], source_features=[],
                                         service=service, project=world.project)
        assert report.error == "'communes' has no feature to use"
        assert world.jobs == [] and not hasattr(service, 'request')

    @pytest.mark.parametrize('kind', [operations.LayerKind.RASTER, operations.LayerKind.POINT_CLOUD,
                                      operations.LayerKind.VECTOR_TILE, operations.LayerKind.OTHER])
    def test_explicit_features_require_a_vector_source(self, explicit_source, monkeypatch, kind):
        world = explicit_source
        monkeypatch.setattr(operations, 'layer_kind', lambda layer: kind if layer is world.source else operations.LayerKind.VECTOR)
        service = _Service(_CrossTask('S', ['T']))
        report = operations.cross_filter(world.source, [world.target], source_features=[object()],
                                         service=service, project=world.project)
        assert report.error == 'source_features needs a vector source'
        assert not hasattr(service, 'request') and not world.jobs

    @pytest.mark.parametrize('reference', ['T', 'batiment', None])
    def test_centroid_targets_resolve_by_id_name_or_layer(self, explicit_source, reference):
        world = explicit_source
        other = _Layer('T2', 'Structures')
        world.project.layers[other.id()] = other
        service = _Service(_CrossTask('S', ['T', 'T2']))
        report = operations.cross_filter(world.source, [world.target, other], source_features=[object()],
                                         centroid_targets=[world.target if reference is None else reference],
                                         service=service, project=world.project)
        assert report.ok
        assert {spec.layer_id: spec.use_centroids for spec in service.request.targets} == {'T': True, 'T2': False}

    def test_a_centroid_target_outside_the_actual_targets_is_refused_before_running(self, explicit_source):
        world = explicit_source
        other = _Layer('T2', 'Structures')
        world.project.layers[other.id()] = other
        service = _Service(_CrossTask('S', ['T']))
        report = operations.cross_filter(world.source, [world.target], source_features=[object()], centroid_targets=[other],
                                         service=service, project=world.project)
        assert report.error == 'centroid target not among the targets: Structures'
        assert not hasattr(service, 'request') and not world.jobs

    def test_a_missing_centroid_target_is_reported_by_its_reference(self, explicit_source):
        world = explicit_source
        report = operations.cross_filter(world.source, [world.target], source_features=[object()], centroid_targets=['missing'],
                                         service=_Service(_CrossTask('S', ['T'])), project=world.project)
        assert report.error == 'centroid target not among the targets: missing'
