# -*- coding: utf-8 -*-
"""SegmentationController: the model FilterMate downloads on request, and what it tells the panel meanwhile.

The controller is loaded by path under a private synthetic package where the adapters
(``segmentation``, ``sam_model``) are stubs; the tool on the map is covered by
``tests/qgis_headless/check_segmentation.py``.
"""
import importlib.util
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_seg_ctrl_test"


class ModelState:
    def __init__(self, runtime, installed, installing_runtime=False, runtime_failed=False):
        self.runtime, self.installed, self.installing_runtime, self.runtime_failed = runtime, installed, installing_runtime, runtime_failed

    @property
    def ready(self):
        return self.runtime and self.installed


class FakeDownloadTask:
    """ModelDownloadTask: records the callback, lets the tests drive progress and the end."""

    made = []

    def __init__(self, directory, callback):
        self.directory, self.callback, self.error = directory, callback, ''
        self.progress_slots = []
        self.progressChanged = types.SimpleNamespace(connect=self.progress_slots.append)
        FakeDownloadTask.made.append(self)

    def finish(self, success, error=''):
        self.error = error
        self.callback(self, success)


class FakeDetectionTask:
    """ClassDetectionTask: records what it is given, the tests drive its end."""

    def __init__(self, source, provider_key, look, model, grid, code, unit, native, callback, existing=None, raster=None):
        self.coarse = False
        self.source, self.grid, self.code, self.native, self.callback, self.existing = source, grid, code, native, callback, existing
        self.wkts, self.hidden_share, self.failed, self.tiles, self.error, self.stopped = [], 0.0, 0, 9, '', False
        self.progressChanged = types.SimpleNamespace(connect=lambda slot: setattr(self, "progress", slot))

    def cancel(self):
        self.stopped = True


class Host:
    def __init__(self):
        self._raster_panel = object()
        self._torn_down = False
        self.calls = []

    def _call(self, target, method, *args):
        self.calls.append((method,) + args)

    def _iface(self):
        return None


@pytest.fixture
def ctrl_module(monkeypatch):
    for name in ("", ".ui", ".ui.controllers", ".adapters", ".adapters.qgis", ".adapters.qgis.coverage_layers"):
        module = types.ModuleType(_PKG + name)
        module.__path__ = []
        monkeypatch.setitem(sys.modules, _PKG + name, module)
    segmentation = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.segmentation")
    segmentation.state = ModelState(True, True)
    segmentation.model_state = lambda: segmentation.state
    segmentation.model_directory = lambda: "/profile/filtermate/models/sam"
    segmentation.ModelDownloadTask = FakeDownloadTask
    monkeypatch.setitem(sys.modules, segmentation.__name__, segmentation)
    detection = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.class_detection")
    detection.missing_reason = lambda: ''
    detection.panel_readiness = lambda: detection.readiness
    detection.readiness = (True, 0)
    detection.find_detector = lambda: "flair"
    detection.model_directory = lambda: "/profile/filtermate/models/flair"
    detection.ground_cell = lambda crs, bounds, context, metres: metres
    detection.plan_grid = lambda bounds, cell: (bounds, cell)
    detection.raster_cells = lambda grid, bounds: bounds
    detection.class_labels = lambda: ["Building", "Greenhouse", "Swimming pool"]
    monkeypatch.setitem(sys.modules, detection.__name__, detection)
    sys.modules[f"{_PKG}.adapters.qgis.coverage_layers"].class_detection = detection
    flair = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.flair_model")
    flair.MODEL_FILE, flair.CELL_METRES = "flair.onnx", 0.2
    monkeypatch.setitem(sys.modules, flair.__name__, flair)
    sys.modules[f"{_PKG}.adapters.qgis.coverage_layers"].flair_model = flair
    searches = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.class_detection_task")
    searches.ClassDetectionTask = FakeDetectionTask
    searches.DetectorDownloadTask = FakeDownloadTask
    monkeypatch.setitem(sys.modules, searches.__name__, searches)
    segmentation.raster_look = lambda layer, alpha=None: {"alpha": alpha}
    dependencies = types.ModuleType(f"{_PKG}.adapters.qgis.python_dependencies")
    dependencies.manual_command = lambda: "python -m pip install --upgrade --target /profile/py312 onnxruntime"
    monkeypatch.setitem(sys.modules, dependencies.__name__, dependencies)
    added = []
    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsApplication", types.SimpleNamespace(
        taskManager=lambda: types.SimpleNamespace(addTask=added.append)), raising=False)
    FakeDownloadTask.made = []
    spec = importlib.util.spec_from_file_location(f"{_PKG}.ui.controllers.segmentation_controller",
                                                  _ROOT / "ui/controllers/segmentation_controller.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    module._segmentation_stub, module._added_tasks, module._detection_stub = segmentation, added, detection
    return module


@pytest.fixture
def controller(ctrl_module):
    controller = ctrl_module.SegmentationController(Host())
    controller.tr = lambda text: text
    return controller


class TestMissingModel:
    def test_after_a_failed_install_the_command_is_told(self, ctrl_module, controller):
        ctrl_module._segmentation_stub.state = ModelState(False, False, False, True)
        assert "pip install --upgrade --target /profile/py312 onnxruntime" in controller._missing_model_text()

    def test_before_any_install_the_button_is_told(self, ctrl_module, controller):
        ctrl_module._segmentation_stub.state = ModelState(False, False)
        assert "Install onnxruntime first" in controller._missing_model_text()

    def test_while_pip_runs_no_command_is_told(self, ctrl_module, controller):
        ctrl_module._segmentation_stub.state = ModelState(False, False, True)
        assert "being installed" in controller._missing_model_text()

    def test_without_the_files_the_download_is_told(self, ctrl_module, controller):
        ctrl_module._segmentation_stub.state = ModelState(True, False)
        assert "Install the segmentation model first" in controller._missing_model_text()

    def test_ready_but_unloadable(self, ctrl_module, controller):
        assert "could not be loaded" in controller._missing_model_text()

    def test_during_the_download_no_install_is_asked(self, ctrl_module, controller):
        ctrl_module._segmentation_stub.state = ModelState(True, False)
        controller.install_model()
        assert "being downloaded" in controller._missing_model_text()


class TestInstallDetector:
    def test_it_goes_to_its_own_folder_once(self, ctrl_module, controller):
        ctrl_module._detection_stub.readiness = (False, 125)
        controller.install_detector()
        controller.install_detector()
        assert len(ctrl_module._added_tasks) == 1 and controller.downloading_detector() and not controller.downloading()
        assert FakeDownloadTask.made[0].directory == "/profile/filtermate/models/flair"
        assert ("set_segmentation_status", "Downloading the FLAIR model… 0 %") in controller._host.calls
        assert ("set_detection_readiness", False, 125, True) in controller._host.calls

    def test_success_shows_the_search(self, ctrl_module, controller):
        controller.install_detector()
        FakeDownloadTask.made[0].progress_slots[0](42.7)
        assert controller._host.calls[-1] == ("set_segmentation_status", "Downloading the FLAIR model… 42 %")
        FakeDownloadTask.made[0].finish(True)
        assert ("set_detection_readiness", True, 0, False) in controller._host.calls
        assert "choose a class" in controller._host.calls[-1][1]

    def test_a_failure_is_told_and_can_be_tried_again(self, ctrl_module, controller):
        ctrl_module._detection_stub.readiness = (False, 125)
        controller.install_detector()
        FakeDownloadTask.made[0].finish(False, "disk full")
        assert controller._host.calls[-1] == ("set_segmentation_status", "The model could not be downloaded: disk full")
        assert ("set_detection_readiness", False, 125, False) in controller._host.calls
        controller.install_detector()
        assert len(ctrl_module._added_tasks) == 2

    def test_the_dock_going_away_cancels_both_downloads(self, ctrl_module, controller):
        controller.install_model()
        controller.install_detector()
        canceled = []
        for task in FakeDownloadTask.made:
            task.cancel = lambda: canceled.append(True)
        controller.cancel_download()
        assert canceled == [True, True] and not controller.downloading() and not controller.downloading_detector()


class TestInstallModel:
    def test_a_download_task_goes_to_the_task_manager(self, ctrl_module, controller):
        controller.install_model()
        assert len(ctrl_module._added_tasks) == 1 and controller.downloading()
        task = FakeDownloadTask.made[0]
        assert task.directory == "/profile/filtermate/models/sam"
        assert ("set_segmentation_status", "Downloading the segmentation model… 0 %") in controller._host.calls
        assert controller._host.calls[-1][0] == "set_segmentation_readiness"  # the button waits for the download

    def test_one_download_at_a_time(self, ctrl_module, controller):
        controller.install_model()
        controller.install_model()
        assert len(ctrl_module._added_tasks) == 1

    def test_progress_reaches_the_panel(self, ctrl_module, controller):
        controller.install_model()
        FakeDownloadTask.made[0].progress_slots[0](42.7)
        assert controller._host.calls[-1] == ("set_segmentation_status", "Downloading the segmentation model… 42 %")

    def test_success_refreshes_the_readiness_and_invites_to_click(self, ctrl_module, controller):
        controller.install_model()
        ctrl_module._segmentation_stub.state = ModelState(True, True)
        FakeDownloadTask.made[0].finish(True)
        assert not controller.downloading()
        assert ("set_segmentation_readiness", True, True, False, False, False) in controller._host.calls
        assert controller._host.calls[-1] == ("set_segmentation_status", "Model installed: left click on an object, or draw a box")

    def test_a_failure_is_told_and_the_button_comes_back(self, ctrl_module, controller):
        controller.install_model()
        ctrl_module._segmentation_stub.state = ModelState(True, False)
        FakeDownloadTask.made[0].finish(False, "disk full")
        assert ("set_segmentation_readiness", True, False, False, False, False) in controller._host.calls
        assert controller._host.calls[-1] == ("set_segmentation_status", "The model could not be downloaded: disk full")
        controller.install_model()
        assert len(ctrl_module._added_tasks) == 2

    def test_success_without_the_runtime_says_what_is_left(self, ctrl_module, controller):
        controller.install_model()
        ctrl_module._segmentation_stub.state = ModelState(False, True)
        FakeDownloadTask.made[0].finish(True)
        assert "Install onnxruntime first" in controller._host.calls[-1][1]

    def test_the_dock_going_away_cancels_it(self, ctrl_module, controller):
        controller.install_model()
        task = FakeDownloadTask.made[0]
        canceled = []
        task.cancel = lambda: canceled.append(True)
        controller.cancel_download()
        assert canceled == [True] and not controller.downloading()
        controller.cancel_download()
        assert canceled == [True]

    def test_a_cancel_is_no_error(self, ctrl_module, controller):
        controller.install_model()
        FakeDownloadTask.made[0].finish(False)
        assert controller._host.calls[-1] == ("set_segmentation_status", "Download canceled")

    def test_a_torn_down_host_hears_nothing(self, ctrl_module, controller):
        controller.install_model()
        controller._host._torn_down = True
        before = list(controller._host.calls)
        FakeDownloadTask.made[0].progress_slots[0](50.0)
        FakeDownloadTask.made[0].finish(True)
        assert controller._host.calls == before and not controller.downloading()


class FakeRenderer:
    def __init__(self, alpha):
        self.alpha = alpha

    def alphaBand(self):
        return self.alpha


class FakeRaster:
    def __init__(self, layer_id, source, alpha=-1):
        self._id, self._source, self._renderer = layer_id, source, FakeRenderer(alpha)

    def id(self):
        return self._id

    def source(self):
        return self._source

    def providerType(self):
        return 'gdal'

    def extent(self):
        return types.SimpleNamespace(width=lambda: 100.0, height=lambda: 50.0)

    def width(self):
        return 400

    def height(self):
        return 200

    def renderer(self):
        return self._renderer


class TestOriginalSource:
    """2026-11-12: a raster filtered by FilterMate was drawn from its original source with the renderer of the derived
    one, whose alpha band (added by FilterMate) the original source has not: an invalid block, a black window."""

    @pytest.fixture
    def alphas(self, ctrl_module, monkeypatch):
        alphas = {}
        snapshots = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.snapshots")
        snapshots.registry = lambda: types.SimpleNamespace(original_alpha_band=alphas.get)
        monkeypatch.setitem(sys.modules, snapshots.__name__, snapshots)
        materialization = types.ModuleType(f"{_PKG}.adapters.qgis.coverage_layers.raster_materialization")
        materialization.raster_reads_remotely = lambda provider, source: False
        monkeypatch.setitem(sys.modules, materialization.__name__, materialization)
        return alphas

    def source_of(self, controller, layer, base):
        controller._host._raster_capability = lambda _layer: types.SimpleNamespace(has_raw_values=True)
        controller._host._base_raster = lambda _layer: base
        return controller._window_source(layer)

    def test_an_unfiltered_raster_keeps_its_renderer(self, controller, alphas):
        layer = FakeRaster('ortho', '/data/ortho.tif', alpha=4)
        assert self.source_of(controller, layer, layer) == ('/data/ortho.tif', 'gdal', 0.25, None)

    def test_the_band_the_layer_had_on_its_original_source(self, controller, alphas):
        layer, base = FakeRaster('ortho', '/cache/ortho.clip.vrt', alpha=4), FakeRaster('ortho', '/data/ortho.tif')
        alphas['ortho'] = -1  # an RGB orthophoto: no alpha band before FilterMate added one to the derived VRT
        assert self.source_of(controller, layer, base) == ('/data/ortho.tif', 'gdal', 0.25, -1)

    def test_unknown_the_band_qgis_gave_the_original(self, controller, alphas):
        layer, base = FakeRaster('ortho', '/cache/ortho.clip.vrt', alpha=5), FakeRaster('ortho', '/data/rgba.tif', alpha=4)
        assert self.source_of(controller, layer, base)[3] == 4


def _real_segmentation():
    """The adapter itself (pure parts: windows, well_inside), loaded by the coverage fakes."""
    if "fm_coverage_fakes" not in sys.modules:
        spec = importlib.util.spec_from_file_location("fm_coverage_fakes", _ROOT / "tests/unit/adapters/qgis/coverage_fakes.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["fm_coverage_fakes"] = module
        spec.loader.exec_module(module)
    fakes = sys.modules["fm_coverage_fakes"]
    fakes.load("adapters.qgis.python_dependencies")
    return fakes, fakes.load("segmentation")


class Point:
    def __init__(self, x, y):
        self._x, self._y = float(x), float(y)

    def x(self):
        return self._x

    def y(self):
        return self._y


class TestReuseOfTheEncodedWindow:
    """2026-11-12: a click 2 pixels inside the encoded window reused it, and the object around the click was cut at its
    edge; the similar objects ask 32 pixels (well_inside). A box running past it was cut by set_box."""

    @pytest.fixture
    def flow(self, ctrl_module, controller, monkeypatch):
        fakes, real = _real_segmentation()
        model = types.SimpleNamespace(input_size=1024, predict=lambda *args: (None, 0.0))
        monkeypatch.setattr(ctrl_module._segmentation_stub, 'find_provider', lambda: model, raising=False)
        monkeypatch.setattr(ctrl_module._segmentation_stub, 'well_inside', real.well_inside, raising=False)
        extent = fakes.FakeRectangle(0.0, 0.0, 10000.0, 10000.0)
        extent.contains = lambda point: True
        layer = types.SimpleNamespace(id=lambda: 'ortho', extent=lambda: extent)
        controller._host._active_layer = layer
        encoded = real.SegmentationWindow(1000.0, 2024.0, 1.0, 1024)  # x 1000..2024, y 1000..2024
        controller._session = real.SegmentationSession(model, encoded, 'embedding')
        controller._session_layer = 'ortho'
        controller._window_source = lambda _layer: ('/data/ortho.tif', 'gdal', 1.0, None)
        controller._plan = lambda _layer, center, native, _model: real.window_at(center.x(), center.y(),
                                                                                  (0.0, 0.0, 10000.0, 10000.0), 1.0, 1024)
        done = []
        controller._encode = lambda *args: done.append('encoded')
        controller._predict = lambda session: done.append('reused')
        return controller, done, fakes

    def test_a_click_well_inside_reuses_it(self, flow):
        controller, done, _fakes = flow
        assert controller._prompt('point', Point(1500.0, 1500.0), True, False) and done == ['reused']

    def test_a_click_near_its_edge_encodes_a_window_around_it(self, flow):
        controller, done, _fakes = flow
        assert controller._prompt('point', Point(2022.0, 1500.0), True, False) and done == ['encoded']

    def test_a_box_running_past_it_encodes_another(self, flow):
        controller, done, fakes = flow
        controller._prompt('box', fakes.FakeRectangle(1900.0, 1400.0, 2100.0, 1600.0), True, False)
        controller._prompt('box', fakes.FakeRectangle(1400.0, 1400.0, 1600.0, 1600.0), True, False)
        assert done == ['encoded', 'reused']


class TestTheMaskOfAClick:
    @pytest.mark.parametrize('target, confirmed', [('object', True), ('similar_objects', False)])
    def test_only_the_clicked_object_takes_the_mask_its_box_confirms(self, controller, target, confirmed):
        """2026-12-16: the similar objects are drawn at the best score, their reference too."""
        seen = []
        session = types.SimpleNamespace(has_prompts=True, confirm_click=False, mask=None, points=[], labels=[], clear=lambda: None)
        session.predict = lambda: seen.append(session.confirm_click)
        controller._geometry = lambda _session: None
        controller._host._raster_panel = types.SimpleNamespace(
            pick_target=lambda: target, set_segment_status=lambda *args: None)
        controller._status = lambda text: None
        controller._predict(session)
        assert seen == [confirmed]


class TestVisibleExtent:
    def test_a_map_past_the_domain_of_the_crs_gives_the_layer_extent(self, controller):
        """2026-11-12: QgsCsException raised out of the callback of the encoding (a virtual method of C++)."""
        settings = types.SimpleNamespace(visibleExtent=lambda: 'the world')
        controller._host._iface = lambda: types.SimpleNamespace(mapCanvas=lambda: types.SimpleNamespace(mapSettings=lambda: settings))
        controller._host._active_layer = types.SimpleNamespace(extent=lambda: 'the raster')

        def fail(_extent):
            raise Exception('forward transform of the world failed')  # QgsCsException is no RuntimeError

        controller._transform = lambda: types.SimpleNamespace(transformBoundingBox=fail)
        assert controller._visible_extent() == 'the raster'
        controller._transform = lambda: types.SimpleNamespace(transformBoundingBox=lambda extent: f'{extent} reprojected')
        assert controller._visible_extent() == 'the world reprojected'


class FakeOutline:
    def __init__(self):
        self.removed = False

    def hide(self):
        pass

    def remove(self):
        self.removed = True


class TestLeftovers:
    """2026-11-12: proposals left on the map once the tool left it; outlines and markers left in the scene of the map."""

    def test_the_proposals_go_with_the_tool(self, controller):
        controller._host._show_picker_state = lambda shown: None
        controller._proposals = [('POLYGON((0 0,1 0,1 1,0 0))', 'POLYGON((5 5,6 5,6 6,5 5))')]
        controller._on_tool_left()
        assert controller.proposal_count() == 0 and ('set_proposal_count', 0) in controller._host.calls

    def test_drop_takes_the_outlines_and_the_markers_out_of_the_scene(self, controller):
        outlines = [FakeOutline(), FakeOutline()]
        controller._outline, controller._proposal_outline = outlines
        removed = []
        controller.tool = types.SimpleNamespace(remove_items=lambda: removed.append('items'), clear_markers=lambda: None,
                                                deleteLater=lambda: removed.append('deleted'))
        controller._host._tool_on_map = lambda tool: False
        controller._host._release_map_tool = lambda tool, previous: None
        controller.drop()
        assert all(outline.removed for outline in outlines) and removed == ['items', 'deleted']
        assert controller._outline is None and controller._proposal_outline is None and controller.tool is None

    def test_the_tool_takes_its_items_out(self, monkeypatch):
        removed = []

        class MapTool:
            def __init__(self, canvas):
                self._canvas = canvas

            def canvas(self):
                return self._canvas

            def setCursor(self, cursor):
                pass

        gui = types.ModuleType("qgis.gui")
        gui.QgsMapTool, gui.QgsRubberBand, gui.QgsVertexMarker = MapTool, object, object
        monkeypatch.setitem(sys.modules, "qgis.gui", gui)
        spec = importlib.util.spec_from_file_location(f"{_PKG}_tool", _ROOT / "ui/tools/segmentation_tool.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        canvas = types.SimpleNamespace(scene=lambda: types.SimpleNamespace(removeItem=removed.append))
        tool = module.SegmentationTool(canvas)
        tool._markers, tool._band, tool._shown = ['cross', 'x'], 'box', 1
        tool.remove_items()
        assert removed == ['cross', 'x', 'box'] and tool._markers == [] and tool._band is None


class FakeTask:
    def __init__(self, status):
        self._status, self.canceled, self.stopped = status, False, False

    def status(self):
        return self._status

    def cancel(self):
        self.canceled = True


class TestQueuedTasks:
    """2026-11-12: a search stopped while queued was never canceled (QGIS 3.22) and ran to its end, some 20 s of CPU."""

    @pytest.fixture(autouse=True)
    def statuses(self, monkeypatch):
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsTask",
                            types.SimpleNamespace(TaskStatus=types.SimpleNamespace(Running='running')), raising=False)

    def test_a_queued_task_is_flagged_not_canceled(self, ctrl_module):
        queued, running = FakeTask('queued'), FakeTask('running')
        ctrl_module.SegmentationController._stop(queued)
        ctrl_module.SegmentationController._stop(running)
        assert (queued.stopped, queued.canceled) == (True, False) and running.canceled

    def test_escape_stops_the_encoding_and_the_search(self, controller):
        encoding, search = FakeTask('queued'), FakeTask('running')
        controller._task, controller._search = encoding, search
        controller.cancel()
        assert encoding.stopped and not encoding.canceled and search.canceled
        assert controller._task is None and controller._search is None

    def test_a_task_flagged_gives_up_as_it_starts(self, monkeypatch):
        _fakes, real = _real_segmentation()
        opened = []
        monkeypatch.setattr(real, 'open_drawing', lambda *args: opened.append(args))
        window = real.SegmentationWindow(0.0, 8.0, 1.0, 8)
        embed = real.SegmentationEmbedTask('/data/ortho.tif', 'gdal', 'renderer', 'crs', window, object(), None)
        search = real.SimilarObjectsTask('/data/ortho.tif', 'gdal', 'renderer', types.SimpleNamespace(toWkt=lambda: ''),
                                         object(), (0.0, 0.0, 8.0, 8.0), 1.0, [(1.0, 1.0)], 'POLYGON EMPTY', (0.5, 2.0),
                                         False, None)
        for task in (embed, search):
            task.stopped = True
            assert task.run() is False
        assert opened == []


class _Box:
    def __init__(self, x_min, y_min, x_max, y_max):
        self.sides = (x_min, y_min, x_max, y_max)

    xMinimum = lambda self: self.sides[0]  # noqa: E731
    yMinimum = lambda self: self.sides[1]  # noqa: E731
    xMaximum = lambda self: self.sides[2]  # noqa: E731
    yMaximum = lambda self: self.sides[3]  # noqa: E731
    width = lambda self: self.sides[2] - self.sides[0]  # noqa: E731
    height = lambda self: self.sides[3] - self.sides[1]  # noqa: E731
    isEmpty = lambda self: self.width() <= 0 or self.height() <= 0  # noqa: E731

    def intersect(self, other):
        low, high = max, min
        return _Box(low(self.sides[0], other.sides[0]), low(self.sides[1], other.sides[1]),
                    high(self.sides[2], other.sides[2]), high(self.sides[3], other.sides[3]))


class _DetectionPanel:
    def __init__(self):
        self._segments, self.running = ["OLD"], []

    def set_detection_running(self, running):
        self.running.append(running)

    def index_of_segment(self, wkt):
        return self._segments.index(wkt) if wkt in self._segments else -1

    def add_segments(self, wkts):
        self._segments.extend(wkts)
        return len(wkts)

    def remove_segment_wkts(self, wkts):
        kept = [wkt for wkt in self._segments if wkt not in wkts]
        removed, self._segments = len(self._segments) - len(kept), kept
        return removed


class TestObjectsOfAClass:
    @pytest.fixture
    def search(self, ctrl_module, controller, monkeypatch):
        host = controller._host
        host._raster_panel = _DetectionPanel()
        crs = types.SimpleNamespace(isValid=lambda: True, isGeographic=lambda: False)
        host._active_layer = types.SimpleNamespace(id=lambda: "R1", crs=lambda: crs, extent=lambda: _Box(0, 0, 5000, 5000))
        controller.view = _Box(0, 0, 1000, 1000)
        controller._visible_extent = lambda: controller.view
        controller._window_source = lambda layer: ("ortho.tif", "gdal", 0.2, None)
        controller.on_map = lambda: True
        shown = []
        controller._set_proposals = lambda proposals: (shown.append(list(proposals)),
                                                       setattr(controller, "_proposals", list(proposals)))
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsProject", types.SimpleNamespace(
            instance=lambda: types.SimpleNamespace(transformContext=lambda: None)), raising=False)
        return controller, ctrl_module._added_tasks, shown

    @staticmethod
    def _told(controller):
        return [call[1] for call in controller._host.calls if call[0] == "set_segmentation_status"][-1]

    def test_the_objects_found_are_proposed_then_kept_and_removed_together(self, search):
        controller, tasks, shown = search
        controller.detect_class(2)
        task = tasks[-1]
        assert (task.source, task.code, task.native, task.existing) == ("ortho.tif", 2, 0.2, ["OLD"])
        assert controller._host._raster_panel.running[-1] is True and "Swimming pool… 0 %" in self._told(controller)
        task.wkts, task.hidden_share, task.failed = ["A", "B", "OLD"], 0.44, 1
        task.callback(task, True)
        assert shown[-1] == [("A", ""), ("B", "")] and controller._host._raster_panel.running[-1] is False
        told = self._told(controller)
        assert "2 objects proposed" in told and "44 % of the view is hidden" in told and "1 of 9 tiles" in told
        controller.accept_proposals()
        assert controller._host._raster_panel._segments == ["OLD", "A", "B"] and self._told(controller) == "2 objects kept"
        controller.clear()
        assert controller._host._raster_panel._segments == ["OLD"]

    def test_escape_stops_it(self, search):
        controller, tasks, shown = search
        controller.detect_class(0)
        task = tasks[-1]
        controller.clear()
        assert task.stopped and controller._host._raster_panel.running[-1] is False
        task.wkts = ["A"]
        before = len(shown)
        task.callback(task, True)
        assert len(shown) == before  # its answer comes too late

    def test_a_view_too_large_or_off_the_raster(self, search):
        controller, tasks, _shown = search
        controller.view = _Box(0, 0, 3000, 2000)
        controller.detect_class(0)
        assert "6.0 km²" in self._told(controller) and tasks == []
        controller.view = _Box(9000, 0, 9100, 100)
        controller.detect_class(0)
        assert "does not cross" in self._told(controller) and tasks == []

    def test_a_failure_is_told(self, search):
        controller, tasks, shown = search
        controller.detect_class(0)
        tasks[-1].error = "no memory"
        tasks[-1].callback(tasks[-1], False)
        assert "no memory" in self._told(controller) and controller._search is None
        controller.detect_class(0)
        tasks[-1].callback(tasks[-1], False)  # canceled from the task manager of QGIS
        assert self._told(controller) == "Search stopped"

    def test_too_many_objects_are_cut_and_told(self, search, ctrl_module, monkeypatch):
        controller, tasks, shown = search
        monkeypatch.setattr(ctrl_module, "MAX_PROPOSALS", 2)
        controller.detect_class(0)
        tasks[-1].wkts, tasks[-1].coarse = ["A", "B", "C"], True
        tasks[-1].callback(tasks[-1], True)
        assert shown[-1] == [("A", ""), ("B", "")]
        assert "1 smaller ones are left out" in self._told(controller) and "plain blocks" in self._told(controller)

    def test_without_the_model_its_file_and_folder_are_told(self, search, monkeypatch):
        controller, tasks, _shown = search
        monkeypatch.setattr(sys.modules[f"{_PKG}.adapters.qgis.coverage_layers.class_detection"], "find_detector", lambda: None)
        controller.detect_class(0)
        assert "flair.onnx" in self._told(controller) and "/models/flair" in self._told(controller) and tasks == []
