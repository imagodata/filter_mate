# -*- coding: utf-8 -*-
"""FilterMate 5 Processing algorithms — audit 2026-10.

* the ``feedback`` (progress bar, Cancel button) reaches the operations;
* ``MAX_PIXELS`` / ``RESOLUTION`` left empty use the FilterMate settings
  instead of overriding them with fixed values;
* ``LAYERS_FILTERED`` / ``LAYERS_FAILED`` are declared outputs (QGIS 3.28+).

The root conftest mocks ``qgis.core`` with MagicMock instances, and a class
deriving from one is a mock too: the algorithms are loaded here against a
small ``qgis.core`` made of real classes, under a synthetic package (their
relative imports reach ``core``); ``operations`` is a recording stand-in.
"""
import importlib
import pathlib
import sys
import types

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_PKG = "fm_processing_test"


class _Parameter:
    def __init__(self, name, description="", *args, **kwargs):
        self._name, self.description, self.args, self.kwargs = name, description, args, kwargs
        self._flags = 0

    def name(self):
        return self._name

    def flags(self):
        return self._flags

    def setFlags(self, flags):
        self._flags = flags


class _Number(_Parameter):
    Type = types.SimpleNamespace(Integer=0, Double=1)


class _Algorithm:
    Flag = types.SimpleNamespace(FlagNoThreading=4)

    def __init__(self):
        self.parameters_declared, self.outputs_declared = {}, {}

    def flags(self):
        return 0

    def addParameter(self, parameter):
        self.parameters_declared[parameter.name()] = parameter

    def addOutput(self, output):
        self.outputs_declared[output.name()] = output

    # parameterAs*: the parameters dict holds ready values.
    def _value(self, parameters, name, default=None):
        value = parameters.get(name)
        if value is None:
            value = self.parameters_declared[name].kwargs.get("defaultValue", default)
        return value

    def parameterAsVectorLayer(self, parameters, name, context):
        return parameters.get(name)

    parameterAsRasterLayer = parameterAsLayer = parameterAsVectorLayer

    def parameterAsLayerList(self, parameters, name, context):
        return list(parameters.get(name) or [])

    def parameterAsBoolean(self, parameters, name, context):
        return bool(self._value(parameters, name, False))

    def parameterAsInt(self, parameters, name, context):
        return int(self._value(parameters, name, 0) or 0)

    def parameterAsDouble(self, parameters, name, context):
        return float(self._value(parameters, name, 0.0) or 0.0)

    def parameterAsEnum(self, parameters, name, context):
        return int(self._value(parameters, name, 0) or 0)

    def parameterAsEnums(self, parameters, name, context):
        return list(self._value(parameters, name, []) or [])

    def parameterAsString(self, parameters, name, context):
        return str(self._value(parameters, name, "") or "")

    def parameterAsGeometry(self, parameters, name, context):
        return parameters.get(name)

    def parameterAsGeometryCrs(self, parameters, name, context):
        return types.SimpleNamespace(isValid=lambda: True)

    def parameterAsSource(self, parameters, name, context):
        return parameters.get(name)


class _Geometry:
    def isEmpty(self):
        return False


def _qgis_core(with_variant_output=True):
    core = types.ModuleType("qgis.core")
    core.QgsProcessing = types.SimpleNamespace(
        SourceType=types.SimpleNamespace(TypeMapLayer=0, TypeVectorAnyGeometry=1, TypeVectorPolygon=2, TypePointCloud=8,
                                     TypeVectorPoint=5))
    core.Qgis = types.SimpleNamespace(ProcessingParameterFlag=types.SimpleNamespace(Advanced=2))
    core.QgsProcessingAlgorithm = _Algorithm
    core.QgsGeometry = _Geometry
    core.QgsProcessingException = type("QgsProcessingException", (Exception,), {})
    core.QgsProcessingParameterNumber = _Number
    core.QgsProcessingParameterDefinition = types.SimpleNamespace(FlagAdvanced=2)
    for name in ("Boolean", "Enum", "MultipleLayers", "String", "Band", "Distance", "Extent", "Geometry",
                 "RasterLayer", "VectorLayer", "PointCloudLayer", "Crs", "FolderDestination", "Expression",
                 "FeatureSource", "FeatureSink", "RasterDestination"):
        setattr(core, f"QgsProcessingParameter{name}", type(name, (_Parameter,), {}))
    core.QgsProcessingOutputMultipleLayers = type("OutputMultipleLayers", (_Parameter,), {})
    core.QgsProcessingOutputNumber = type("OutputNumber", (_Parameter,), {})
    core.QgsProcessingProvider = type("QgsProcessingProvider", (), {})
    core.QgsProcessingModelAlgorithm = type("QgsProcessingModelAlgorithm", (), {})
    core.QgsApplication = types.SimpleNamespace()
    if with_variant_output:
        core.QgsProcessingOutputVariant = type("OutputVariant", (_Parameter,), {})
    return core


class _Recorder(types.ModuleType):
    """``adapters.public_api.operations`` stand-in: records each call, returns an empty report."""

    def __init__(self, name):
        super().__init__(name)
        self.calls = []

    def __getattr__(self, operation):
        if operation.startswith("__"):
            raise AttributeError(operation)
        from fm_processing_test.core.domain.api_requests import OperationReport

        def record(*args, **kwargs):
            self.calls.append((operation, args, kwargs))
            report = OperationReport()
            report.done["L1"] = "parcelle"
            return report
        return record


@pytest.fixture
def load(monkeypatch):
    """``load(with_variant_output)`` -> (common, cross_filter_algorithm, layer_operations, operations recorder)."""
    def _load(with_variant_output=True):
        monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QCoreApplication",
                            types.SimpleNamespace(translate=lambda context, text: text), raising=False)
        monkeypatch.setitem(sys.modules, "qgis.core", _qgis_core(with_variant_output))
        for name in [module for module in sys.modules if module.startswith(_PKG)]:
            monkeypatch.delitem(sys.modules, name)
        for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.domain", _ROOT / "core" / "domain"),
                           (".adapters", _ROOT / "adapters"), (".adapters.public_api", _ROOT / "adapters" / "public_api"),
                           (".adapters.qgis", _ROOT / "adapters" / "qgis"),
                           (".adapters.qgis.coverage_layers", _ROOT / "adapters" / "qgis" / "coverage_layers"),
                           (".infrastructure", _ROOT / "infrastructure"), (".processing", _ROOT / "processing"),
                           (".processing.algorithms", _ROOT / "processing" / "algorithms")):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(path)]
            monkeypatch.setitem(sys.modules, _PKG + name, package)
        recorder = _Recorder(f"{_PKG}.adapters.public_api.operations")
        monkeypatch.setitem(sys.modules, recorder.__name__, recorder)
        sys.modules[f"{_PKG}.adapters.public_api"].operations = recorder
        modules = [importlib.import_module(f"{_PKG}.processing.algorithms.{name}")
                   for name in ("common", "cross_filter_algorithm", "layer_operations_algorithms")]
        return (*modules, recorder)
    return _load


class _Feedback:
    def __init__(self):
        self.info, self.warnings, self.errors = [], [], []

    def pushInfo(self, message):
        self.info.append(message)

    def pushWarning(self, message):
        self.warnings.append(message)

    def reportError(self, message):
        self.errors.append(message)


class _Context:
    def project(self):
        return "project"


def _run(algorithm_class, parameters):
    algorithm = algorithm_class()
    algorithm.initAlgorithm()
    feedback = _Feedback()
    result = algorithm.processAlgorithm(parameters, _Context(), feedback)
    return algorithm, feedback, result


class _VectorSource:
    def selectedFeatureCount(self):
        return 0

    def featureCount(self):
        return 3


class TestFeedbackReachesTheOperations:
    def test_cross_filter_family(self, load):
        _, cross, _, recorder = load()
        for algorithm_class, parameters in (
                (cross.CrossFilterAlgorithm, {"SOURCE": _VectorSource(), "TARGETS": ["t"]}),
                (cross.CrossFilterFromRasterAlgorithm, {"SOURCE": "mnt", "MINIMUM": 1.0}),
                (cross.CrossFilterFromPointCloudAlgorithm, {"SOURCE": "lhd", "CLASSES": "6"}),
                (cross.CrossFilterFromGeometryAlgorithm, {"GEOMETRY": _Geometry(), "TARGETS": ["t"]})):
            _, feedback, _ = _run(algorithm_class, parameters)
            assert recorder.calls[-1][2]["feedback"] is feedback, algorithm_class.__name__

    def test_point_cloud_filter_and_favorite(self, load):
        _, _, layer_operations, recorder = load()
        _, feedback, _ = _run(layer_operations.FilterPointCloudAlgorithm, {"LAYERS": ["lhd"], "CLASSES": "2"})
        assert recorder.calls[-1][0] == "filter_point_clouds" and recorder.calls[-1][2]["feedback"] is feedback
        _, feedback, _ = _run(layer_operations.ApplyFavoriteAlgorithm, {"FAVORITE": "Zone humide"})
        assert recorder.calls[-1][0] == "apply_favorite" and recorder.calls[-1][2]["feedback"] is feedback


class TestSettingsNotOverridden:
    def test_raster_max_pixels_empty_uses_the_setting(self, load):
        _, cross, _, recorder = load()
        algorithm, _, _ = _run(cross.CrossFilterFromRasterAlgorithm, {"SOURCE": "mnt", "MINIMUM": 1.0})
        assert recorder.calls[-1][2]["max_pixels"] is None
        assert algorithm.parameters_declared["MAX_PIXELS"].kwargs.get("optional") is True

    def test_raster_max_pixels_given_is_passed(self, load):
        _, cross, _, recorder = load()
        _run(cross.CrossFilterFromRasterAlgorithm, {"SOURCE": "mnt", "MINIMUM": 1.0, "MAX_PIXELS": 250000})
        assert recorder.calls[-1][2]["max_pixels"] == 250000

    def test_point_cloud_resolution_empty_uses_the_setting(self, load):
        _, cross, _, recorder = load()
        _run(cross.CrossFilterFromPointCloudAlgorithm, {"SOURCE": "lhd", "CLASSES": "6"})
        assert recorder.calls[-1][2]["footprint_resolution"] is None
        _run(cross.CrossFilterFromPointCloudAlgorithm, {"SOURCE": "lhd", "CLASSES": "6", "RESOLUTION": 0.5})
        assert recorder.calls[-1][2]["footprint_resolution"] == 0.5


class TestNamesOutputsDeclared:
    def test_declared_when_qgis_can_describe_a_list(self, load):
        _, cross, _, _ = load()
        algorithm, _, result = _run(cross.CrossFilterAlgorithm, {"SOURCE": _VectorSource(), "TARGETS": ["t"]})
        assert {"OUTPUT", "LAYERS_FILTERED", "LAYERS_FAILED"} <= set(algorithm.outputs_declared)
        assert result["LAYERS_FILTERED"] == ["parcelle"] and result["LAYERS_FAILED"] == []

    def test_older_qgis_keeps_returning_them(self, load):
        _, cross, _, _ = load(with_variant_output=False)
        algorithm, _, result = _run(cross.CrossFilterAlgorithm, {"SOURCE": _VectorSource(), "TARGETS": ["t"]})
        assert set(algorithm.outputs_declared) == {"OUTPUT"}
        assert result["LAYERS_FILTERED"] == ["parcelle"]


class TestSegmentFromFeatures:
    def test_declared_in_the_background(self, load):
        load()
        module = importlib.import_module(f"{_PKG}.processing.algorithms.segmentation_algorithm")
        algorithm = module.SegmentFromFeaturesAlgorithm()
        algorithm.initAlgorithm()
        assert set(algorithm.parameters_declared) == {"RASTER", "FEATURES", "OUTPUT"}
        assert algorithm.parameters_declared["FEATURES"].args[0] == [5, 2]  # points and polygons
        assert not algorithm.flags() & 4  # no FlagNoThreading: the project is not changed
        assert algorithm.name() == "segment_from_features" and algorithm.groupId() == "filtermate"


class TestDetectClasses:
    def test_declared_in_the_background(self, load):
        load()
        module = importlib.import_module(f"{_PKG}.processing.algorithms.class_detection_algorithm")
        algorithm = module.DetectClassesAlgorithm()
        algorithm.initAlgorithm()
        assert set(algorithm.parameters_declared) == {"RASTER", "CLASSES", "EXTENT", "MIN_AREA", "OUTPUT"}
        assert set(algorithm.outputs_declared) == {"OBJECTS", "HIDDEN_PERCENT", "FAILED_TILES", "COARSE_IMAGE"}
        assert not algorithm.flags() & 4 and algorithm.name() == "detect_classes"
        flair = importlib.import_module(f"{_PKG}.adapters.qgis.coverage_layers.flair_model")
        assert len(algorithm.class_names()) == len(flair.CLASSES)  # the index chosen is the class of the model


class TestAccount:
    """2026-12-26: in the published plugin, the algorithms run with an account of FilterMate Cloud."""

    NAMES = ("batch_filter", "class_detection", "cross_filter", "layer_operations", "ndvi", "point_cloud_terrain", "segmentation")

    def _gate(self, monkeypatch, refusal):
        for name in (".adapters.agent", ".core.agent"):
            package = types.ModuleType(_PKG + name)
            package.__path__ = [str(_ROOT / name[1:].replace(".", "/"))]
            monkeypatch.setitem(sys.modules, _PKG + name, package)
        gate = types.ModuleType(_PKG + ".adapters.agent.account_gate")
        gate.algorithms_refusal = lambda: refusal
        analysis = types.ModuleType("qgis.analysis")  # the raster calculator of filtermate:ndvi
        analysis.QgsRasterCalculator = analysis.QgsRasterCalculatorEntry = object
        monkeypatch.setitem(sys.modules, "qgis.analysis", analysis)
        for name in ("QgsRasterFileWriter", "QgsRectangle"):
            monkeypatch.setattr(sys.modules["qgis.core"], name, object, raising=False)
        monkeypatch.setitem(sys.modules, gate.__name__, gate)

    def _classes(self):
        base = importlib.import_module(f"{_PKG}.processing.algorithms.common").AccountAlgorithm
        found = {}
        for stem in {path.stem for path in (_ROOT / "processing" / "algorithms").glob("*_algorithm*.py")}:
            module = importlib.import_module(f"{_PKG}.processing.algorithms.{stem}")
            found.update({name: kind for name, kind in vars(module).items()
                          if isinstance(kind, type) and name.endswith("Algorithm") and issubclass(kind, _Algorithm)
                          and not name.startswith("Qgs") and name not in ("FilterMateAlgorithm", "AccountAlgorithm")})
        return base, found

    def test_every_algorithm_refuses_without_an_account(self, load, monkeypatch):
        load()
        self._gate(monkeypatch, "an account, please")
        base, classes = self._classes()
        assert len(classes) == 13
        refused = sys.modules["qgis.core"].QgsProcessingException
        for name, kind in classes.items():
            assert issubclass(kind, base), name
            algorithm = kind()
            algorithm.initAlgorithm()
            assert algorithm.canExecute() == (False, "an account, please"), name
            assert algorithm.checkParameterValues({}, _Context()) == (False, "an account, please"), name
            # What a model and processing.run call, whatever the parameters: before anything is read.
            with pytest.raises(refused, match="an account, please"):
                algorithm.prepareAlgorithm({}, _Context(), _Feedback())

    def test_they_are_open_with_one(self, load, monkeypatch):
        load()
        self._gate(monkeypatch, "")
        _, classes = self._classes()
        assert all(kind().canExecute() == (True, "") for kind in classes.values())
        assert classes["ClearFiltersAlgorithm"]().prepareAlgorithm({}, _Context(), _Feedback()) is True

    @pytest.mark.parametrize("offered", [True, False])
    def test_the_search_by_class_is_not_in_the_toolbox_of_the_published_plugin(self, load, monkeypatch, offered):
        load()
        self._gate(monkeypatch, "")
        core = sys.modules["qgis.core"]
        added = []
        core.QgsProcessingProvider.addAlgorithm = lambda _self, algorithm: added.append(algorithm.name())
        core.QgsApplication.processingRegistry = lambda: types.SimpleNamespace(
            providerById=lambda name: None, providerAdded=types.SimpleNamespace(connect=lambda slot: None))
        monkeypatch.setattr(sys.modules["qgis.utils"], "iface", object(), raising=False)
        served = importlib.import_module(f"{_PKG}.core.agent.served")
        monkeypatch.setattr(served, "CLASS_DETECTION", offered)
        provider = importlib.import_module(f"{_PKG}.processing.provider")
        provider.FilterMateProcessingProvider().loadAlgorithms()
        assert ("detect_classes" in added) is offered and len(added) == (13 if offered else 12)


class TestTerrainBuildingsTrees:
    def _algorithm(self, load):
        load()
        module = importlib.import_module(f"{_PKG}.processing.algorithms.point_cloud_terrain_algorithm")
        algorithm = module.TerrainBuildingsTreesAlgorithm()
        algorithm.initAlgorithm()
        return algorithm

    def test_declared_in_the_background(self, load):
        algorithm = self._algorithm(load)
        assert set(algorithm.parameters_declared) == {"CLOUD", "WAY", "EXTENT", "MIN_BUILDING", "MIN_TREE", "TERRAIN", "HEIGHTS",
                                                      "BUILDINGS", "TREES"}
        assert set(algorithm.outputs_declared) == {"BUILDING_COUNT", "TREE_COUNT", "CLASSES_USED"}
        assert not algorithm.flags() & 4 and algorithm.name() == "terrain_buildings_trees"
        chain = importlib.import_module(f"{_PKG}.adapters.qgis.coverage_layers.point_cloud_chain")
        assert (chain.AUTO, chain.FROM_CLASSES, chain.WITHOUT_CLASSES) == (0, 1, 2)  # the order of the choices of WAY

    def test_every_reason_has_its_sentence_and_no_path(self, load):
        algorithm = self._algorithm(load)
        chain = importlib.import_module(f"{_PKG}.adapters.qgis.coverage_layers.point_cloud_chain")
        for reason in ("area", "too_large", "too_many_points", "format", "empty", "no_ground", "pdal", "timeout"):
            said = algorithm._said(chain.ChainError(reason, "/home/someone/tile.laz"))
            assert said and "someone" not in said


class TestQgisProcessExit:
    """qgis_process never unloads the plugin: the derived files of the run are purged at exit."""

    def _provider(self, load, monkeypatch, iface):
        load()
        monkeypatch.setattr(sys.modules["qgis.utils"], "iface", iface, raising=False)
        registered = []
        monkeypatch.setattr("atexit.register", registered.append)
        provider = importlib.import_module(f"{_PKG}.processing.provider")
        provider.FilterMateProcessingProvider()
        provider.FilterMateProcessingProvider()  # registered once
        return provider, registered

    def test_headless_registers_the_purge_once(self, load, monkeypatch):
        provider, registered = self._provider(load, monkeypatch, iface=None)
        assert registered == [provider._purge_cache_at_exit]

    def test_gui_leaves_it_to_the_plugin_unload(self, load, monkeypatch):
        _, registered = self._provider(load, monkeypatch, iface=object())
        assert registered == []

    def test_purge_calls_the_cache(self, load, monkeypatch):
        provider, _ = self._provider(load, monkeypatch, iface=None)
        purged = []
        cache = types.SimpleNamespace(purge_session=lambda: purged.append(True))
        for name in (".adapters.qgis", ".adapters.qgis.coverage_layers"):
            package = types.ModuleType(_PKG + name)
            package.__path__ = []
            monkeypatch.setitem(sys.modules, _PKG + name, package)
        sys.modules[f"{_PKG}.adapters.qgis.coverage_layers"].cache = cache
        provider._purge_cache_at_exit()
        assert purged == [True]


class TestResamplingDisclosure:
    @pytest.mark.parametrize("kind", ["raster", "vector", "geometry"])
    def test_cross_filter_reports_target_capture_grid(self, load, monkeypatch, kind):
        _, cross, _, recorder = load()
        from fm_processing_test.core.domain.api_requests import OperationReport
        report = OperationReport()
        report.done["L1"] = "dem"
        report.details["layers"] = {"dem": {"resampled": True, "capture_grid": "256x128"}}
        operation = "cross_filter_by_geometry" if kind == "geometry" else "cross_filter"
        monkeypatch.setattr(recorder, operation, lambda *args, **kwargs: report, raising=False)
        classes = {"raster": (cross.CrossFilterFromRasterAlgorithm, {"SOURCE": "mnt", "MINIMUM": 1.0}),
                   "vector": (cross.CrossFilterAlgorithm, {"SOURCE": _VectorSource(), "TARGETS": ["t"]}),
                   "geometry": (cross.CrossFilterFromGeometryAlgorithm, {"GEOMETRY": _Geometry(), "TARGETS": ["t"]})}
        _, feedback, result = _run(*classes[kind])
        notices = [text for text in feedback.info if "resampled" in text]
        assert len(notices) == 1 and "dem" in notices[0] and "256x128" in notices[0]
        assert result["OUTPUT"] == ["L1"]

    @pytest.mark.parametrize("resampled", [False, True])
    def test_raster_source_discloses_only_actual_resampling(self, load, monkeypatch, resampled):
        _, cross, _, recorder = load()
        from fm_processing_test.core.domain.api_requests import OperationReport
        report = OperationReport()
        report.done["L1"] = "parcelle"
        report.details["source"] = {"capture_resampled": resampled, "capture_grid": "128x64"}
        monkeypatch.setattr(recorder, "cross_filter", lambda *args, **kwargs: report, raising=False)
        _, feedback, _ = _run(cross.CrossFilterFromRasterAlgorithm, {"SOURCE": "mnt", "MINIMUM": 1.0})
        notices = [text for text in feedback.info if "resampled" in text]
        assert len(notices) == int(resampled)
        if resampled:
            assert "Source raster" in notices[0] and "128x64" in notices[0]


class _Shape:
    """A geometry of the SEGMENTS layer: curved until convertToStraightSegment."""

    def __init__(self, wkt):
        self.wkt = wkt

    def isEmpty(self):
        return False

    def transform(self, transform):
        pass

    def convertToStraightSegment(self):
        self.wkt = self.wkt.replace("MULTISURFACE", "MULTIPOLYGON").replace("CURVEPOLYGON", "POLYGON")

    def asWkt(self):
        return self.wkt


class _ShapeSource:
    def __init__(self, shapes, feedback, cancel_after=None):
        self.shapes, self.feedback, self.cancel_after = shapes, feedback, cancel_after

    def sourceCrs(self):
        return "EPSG:4326"

    def getFeatures(self):
        for index, shape in enumerate(self.shapes):
            if self.cancel_after is not None and index >= self.cancel_after:
                self.feedback.canceled = True
            yield types.SimpleNamespace(geometry=lambda shape=shape: shape)


class _CancelFeedback(_Feedback):
    canceled = False

    def isCanceled(self):
        return self.canceled


class _TransformContext(_Context):
    def transformContext(self):
        return None


class TestRasterSegments:
    """2026-11-12: the SEGMENTS layer of cross_filter_from_raster."""

    def _segments(self, load, monkeypatch, source, feedback):
        _, cross, _, _ = load()
        monkeypatch.setattr(sys.modules["qgis.core"], "QgsCoordinateTransform", lambda *args: None, raising=False)
        algorithm = cross.CrossFilterFromRasterAlgorithm()
        algorithm.initAlgorithm()
        raster = types.SimpleNamespace(crs=lambda: "EPSG:2154")
        return algorithm._segments({"SEGMENTS": source}, _TransformContext(), raster, feedback)

    def test_curved_polygons_are_written_with_straight_segments(self, load, monkeypatch):
        feedback = _CancelFeedback()
        source = _ShapeSource([_Shape("CURVEPOLYGON(CIRCULARSTRING(0 0, 1 1, 2 0, 1 -1, 0 0))"),
                               _Shape("MULTISURFACE(CURVEPOLYGON(CIRCULARSTRING(5 5, 6 6, 7 5, 6 4, 5 5)))")], feedback)
        wkts = self._segments(load, monkeypatch, source, feedback)
        assert [wkt.split("(")[0] for wkt in wkts] == ["POLYGON", "MULTIPOLYGON"]
        from fm_processing_test.core.domain.api_requests import segments_from_values
        assert len(segments_from_values(wkts)) == 2  # accepted as segments (a curved WKT was refused)

    def test_a_cancel_request_stops_instead_of_filtering_with_part_of_the_objects(self, load, monkeypatch):
        feedback = _CancelFeedback()
        source = _ShapeSource([_Shape("POLYGON((0 0, 1 0, 1 1, 0 0))") for _ in range(3)], feedback, cancel_after=1)
        with pytest.raises(Exception, match="Canceled") as caught:
            self._segments(load, monkeypatch, source, feedback)
        assert type(caught.value).__name__ == "QgsProcessingException"
