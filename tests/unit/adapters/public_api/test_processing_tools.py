# -*- coding: utf-8 -*-
"""How the parameters of a Processing algorithm reach QGIS (``adapters.public_api.processing_tools``).

The module is loaded for real under a synthetic package (its relative imports reach ``core`` and ``adapters``);
QGIS stays mocked by the root conftest, layers and parameter definitions are small stand-ins.
"""
import importlib
import pathlib
import sys
import types
import os
import tempfile
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_processing_tools_test"


def _load():
    for name, path in (("", _ROOT), (".core", _ROOT / "core"), (".core.agent", _ROOT / "core" / "agent"),
                       (".core.domain", _ROOT / "core" / "domain"), (".core.services", _ROOT / "core" / "services"),
                       (".adapters", _ROOT / "adapters"), (".adapters.public_api", _ROOT / "adapters" / "public_api"),
                       (".adapters.qgis", _ROOT / "adapters" / "qgis"),
                       (".adapters.qgis.coverage_layers", _ROOT / "adapters" / "qgis" / "coverage_layers")):
        package = types.ModuleType(_PKG + name)
        package.__path__ = [str(path)]
        sys.modules[_PKG + name] = package
    return (importlib.import_module(f"{_PKG}.adapters.public_api.processing_tools"),
            importlib.import_module(f"{_PKG}.filtermate_core.domain.layer_kind").LayerKind)


tools, LayerKind = _load()
OPTIONAL, HIDDEN = 8, 2


def layer(layer_id, name, kind, fields=3):
    return SimpleNamespace(id=lambda: layer_id, name=lambda: name, kind=kind,
                           fields=lambda: SimpleNamespace(count=lambda: fields))


@pytest.fixture
def project(monkeypatch):
    """Two vector layers and a raster; a path, a URI or a URL is no layer of the project."""
    layers = {"points": layer("points_1a2b", "points", LayerKind.VECTOR),
              "lines": layer("lines_3c4d", "lines", LayerKind.VECTOR),
              "mnt": layer("mnt_5e6f", "mnt", LayerKind.RASTER)}
    by_id = {item.id(): item for item in layers.values()}
    monkeypatch.setattr(tools, "resolve_layer", lambda reference: by_id.get(reference) or layers.get(reference))
    monkeypatch.setattr(tools, "layer_kind", lambda item: item.kind, raising=False)
    monkeypatch.setattr(tools, "_flag", lambda scope, new, old: {"Optional": OPTIONAL, "Hidden": HIDDEN}.get(new, 0))
    return layers


def definition(name, kind, optional=False):
    return SimpleNamespace(name=lambda: name, type=lambda: kind, description=lambda: name.lower(),
                           flags=lambda: OPTIONAL if optional else 0, defaultValue=lambda: None,
                           createByDefault=lambda: True, defaultFileExtension=lambda: "tif",
                           clone=lambda: definition(name, kind, optional))


INTERPOLATION = definition("INTERPOLATION_DATA", "idw_interpolation_data")


class TestInterpolationRows:
    def test_each_source_becomes_the_id_of_a_vector_layer_of_the_project(self, project):
        value = "points::~::0::~::2::~::0::|::lines_3c4d::~:: 1 ::~::-1::~::1"
        assert tools._value(INTERPOLATION, value) == \
            "points_1a2b::~::0::~::2::~::0::|::lines_3c4d::~::1::~::-1::~::1"

    @pytest.mark.parametrize("value", [
        "/vsicurl/http://example.com/a.shp::~::0::~::0::~::0",  # QGIS would open it (variantToSource)
        "/home/user/secret.gpkg|layername=a::~::0::~::0::~::0",
        "points::~::0::~::0::~::0::|::/etc/passwd::~::0::~::0::~::0",  # a second row, smuggled
    ])
    def test_a_path_or_a_url_is_never_a_source(self, project, value):
        with pytest.raises(ValueError, match="not a layer of the project"):
            tools._value(INTERPOLATION, value)

    @pytest.mark.parametrize("value, message", [
        ("mnt::~::0::~::0::~::0", "not a vector layer"),
        ("points::~::0::~::0", "rows"),
        ("points::~::0::~::0::~::0::~::x", "rows"),
        ("points::~::attribute::~::0::~::0", "rows"),
        ("points::~::0.5::~::0::~::0", "rows"),
        ("points::~::3::~::0::~::0", "value source"),  # 0 a field, 1 the Z, 2 the M
        ("points::~::-1::~::0::~::0", "value source"),
        ("points::~::0::~::0::~::3", "source type"),  # 0 points, 1 structure lines, 2 break lines
        ("points::~::0::~::3::~::0", "field index"),  # points has 3 fields: 0 to 2, or -1
        ("points::~::0::~::-2::~::0", "field index"),
        ("", "rows"),
        (["points", 0, 0, 0], "rows"),
    ])
    def test_anything_else_is_refused(self, project, value, message):
        with pytest.raises(ValueError, match=message):
            tools._value(INTERPOLATION, value)

    def test_a_layer_id_holding_a_separator_is_refused(self, project, monkeypatch):
        odd = layer("a::|::b", "odd", LayerKind.VECTOR)  # ids come from the project file, written by anyone
        monkeypatch.setattr(tools, "resolve_layer", lambda reference: odd)
        with pytest.raises(ValueError, match="cannot be written"):
            tools._value(INTERPOLATION, "odd::~::0::~::0::~::0")


class TestTypesNotKnownAsSafe:
    def test_a_value_of_an_unknown_type_is_refused(self, project):
        grid = "+proj=pipeline +step +proj=hgridshift +grids=/vsicurl/http://example.com/g.tif"
        with pytest.raises(ValueError, match="cannot be given"):
            tools._value(definition("OPERATION", "coordinateoperation", optional=True), grid)

    def test_a_plain_value_passes_as_given(self, project):
        assert tools._value(definition("DISTANCE", "distance"), 12.5) == 12.5

    def test_an_optional_unknown_parameter_stays_unset(self, project):
        algorithm = SimpleNamespace(id=lambda: "native:reprojectlayer", parameterDefinitions=lambda: [
            definition("INPUT", "source"), definition("OPERATION", "coordinateoperation", optional=True)])
        values, made = tools._parameters(algorithm, {"INPUT": "points"})
        assert values == {"INPUT": "points_1a2b"} and made == []
        with pytest.raises(ValueError, match="cannot be given"):
            tools._parameters(algorithm, {"INPUT": "points", "OPERATION": "+proj=noop"})

    def test_describe_leaves_it_out_and_tells_how_to_write_the_rows(self, project, monkeypatch):
        algorithm = SimpleNamespace(
            id=lambda: "qgis:idwinterpolation", displayName=lambda: "IDW", group=lambda: "Interpolation",
            shortHelpString=lambda: "", shortDescription=lambda: "", flags=lambda: 0,
            provider=lambda: SimpleNamespace(id=lambda: "qgis", name=lambda: 'QGIS', isActive=lambda: True), outputDefinitions=lambda: [],
            parameterDefinitions=lambda: [INTERPOLATION, definition("OPERATION", "coordinateoperation", optional=True),
                                          definition("OUTPUT", "rasterDestination")])
        monkeypatch.setattr(tools, "_registry", lambda: SimpleNamespace(algorithmById=lambda _id: algorithm))
        answer = tools.describe_algorithm("qgis:idwinterpolation")
        assert [row["name"] for row in answer["parameters"]] == ["INTERPOLATION_DATA", "OUTPUT"]
        assert "::|::" in answer["parameters"][0]["value"] and answer["left_out"] == ["OPERATION"]


class TestValuesSetByFilterMate:
    """native:mergevectorlayers writes the source of each layer in its output unless ADD_SOURCE_FIELDS is off."""

    @staticmethod
    def _merge():
        definitions = [definition("LAYERS", "multilayer"), definition("ADD_SOURCE_FIELDS", "boolean", optional=True),
                       definition("OUTPUT", "sink")]
        return SimpleNamespace(
            id=lambda: "native:mergevectorlayers", displayName=lambda: "Merge", group=lambda: "Vector general",
            shortHelpString=lambda: "", shortDescription=lambda: "", flags=lambda: 0,
            provider=lambda: SimpleNamespace(id=lambda: "native", name=lambda: 'QGIS', isActive=lambda: True), outputDefinitions=lambda: [],
            parameterDefinitions=lambda: definitions)

    @pytest.mark.parametrize("given", [{"LAYERS": ["points"]}, {"LAYERS": ["points"], "ADD_SOURCE_FIELDS": True}])
    def test_the_source_fields_are_off_whatever_the_model_gives(self, project, monkeypatch, given):
        monkeypatch.setattr(tools, "_destination_path", lambda item: "/tmp/output.gpkg")
        values, _made = tools._parameters(self._merge(), given)
        assert values["ADD_SOURCE_FIELDS"] is False

    def test_describe_does_not_offer_what_the_model_cannot_set(self, project, monkeypatch):
        monkeypatch.setattr(tools, "_registry", lambda: SimpleNamespace(algorithmById=lambda _id: self._merge()))
        answer = tools.describe_algorithm("native:mergevectorlayers")
        assert [row["name"] for row in answer["parameters"]] == ["LAYERS", "OUTPUT"]


def test_stored_model_layer_defaults_cannot_open_a_file(project):
    source = definition('INPUT', 'source')
    source.defaultValue = lambda: '/private/not_a_project_layer.gpkg'
    algorithm = SimpleNamespace(id=lambda: 'model:example', parameterDefinitions=lambda: [source])
    with pytest.raises(ValueError, match='not a layer of the project'):
        tools._parameters(algorithm, {})


def test_extra_command_line_options_are_never_forwarded(project):
    algorithm = SimpleNamespace(id=lambda: 'gdal:example', parameterDefinitions=lambda: [
        definition('EXTRA', 'string', optional=True)])
    with pytest.raises(ValueError, match='command-line'):
        tools._parameters(algorithm, {'EXTRA': '-sql dangerous'})
    assert tools._parameters(algorithm, {})[0] == {'EXTRA': None}


def test_inactive_and_unavailable_providers_are_not_executable(project):
    provider = SimpleNamespace(id=lambda: 'custom', isActive=lambda: False)
    algorithm = SimpleNamespace(id=lambda: 'custom:example', provider=lambda: provider, flags=lambda: 0,
                                parameterDefinitions=lambda: [definition('OUTPUT', 'sink')])
    assert 'not active' in tools._why_not(algorithm)
    provider.isActive = lambda: True
    algorithm.canExecute = lambda: (False, 'Missing external executable')
    assert tools._why_not(algorithm) == 'Missing external executable'


def test_provider_scratch_environment_is_restored_after_failure(tmp_path):
    previous = {key: os.environ.get(key) for key in ('TMPDIR', 'TMP', 'TEMP')}
    previous_python = tempfile.tempdir
    with pytest.raises(RuntimeError, match='provider failure'):
        with tools._working_folder(str(tmp_path)):
            assert tempfile.gettempdir() == str(tmp_path)
            assert all(os.environ[key] == str(tmp_path) for key in previous)
            raise RuntimeError('provider failure')
    assert tempfile.tempdir == previous_python
    assert {key: os.environ.get(key) for key in previous} == previous


# --- what reaches a program outside QGIS (audit of 2026-11-30) ---------------------------------------------------------

def provided(provider_id, algorithm_id, definitions):
    return SimpleNamespace(id=lambda: algorithm_id, provider=lambda: SimpleNamespace(id=lambda: provider_id),
                           parameterDefinitions=lambda: definitions)


class TestOutsideQgis:
    """GRASS, GDAL, SAGA, a script: the parameters go to a command line or a shell script. A text written by a model
    would be part of it (grass:v.extract and its "where", gdal:contour and its FIELD_NAME)."""

    @pytest.mark.parametrize("kind, value", [
        ("string", "1=1$(touch /tmp/pwn)"), ("string", "ELEV --config GDAL_HTTP_PROXY x"), ("field", "a b"),
        ("string", '" ; id ; "'), ("expression", '"pop" > 100'), ("matrix", [1, "2; id"]), ("number", "1;id"),
        ("geometry", "POINT(1 2)"), ("range", "1,2 --x"),
    ])
    def test_a_text_a_command_would_read_is_not_given(self, project, kind, value):
        with pytest.raises(ValueError, match="outside QGIS"):
            tools._value(definition("P", kind), value, True)
        assert tools._value(definition("P", kind), value) == value  # inside QGIS, as before

    @pytest.mark.parametrize("kind, value", [
        ("string", "ELEV"), ("field", "pop_2020"), ("number", 12.5), ("boolean", True), ("band", 1),
        ("matrix", [0, 10, 1, 10, 20, 2]), ("expression", "elevation"), ("datetime", "2026-11-30T10:00:00"),
    ])
    def test_a_number_a_flag_or_a_simple_name_is(self, project, kind, value):
        assert tools._value(definition("P", kind), value, True) == value

    def test_what_filtermate_writes_itself_goes_as_before(self, project):
        assert tools._value(definition("INPUT", "source"), "points", True) == "points_1a2b"
        assert tools._value(definition("EXTENT", "extent"), [0, 1, 2, 3], True) == "0,2,1,3"
        assert tools._value(definition("CRS", "crs"), "EPSG:2154", True) == "EPSG:2154"

    @pytest.mark.parametrize("kind, value", [("extent", [0, 1, 2, "3 $(id)"]), ("point", ["1", 2]),
                                             ("extent", [0, 1, 2, True])])
    def test_an_extent_or_a_point_given_as_a_list_is_made_of_numbers(self, project, kind, value):
        with pytest.raises(ValueError, match="numbers"):
            tools._value(definition("P", kind), value)

    def test_the_parameters_of_a_run_follow_the_provider(self, project):
        contour = [definition("INPUT", "raster"), definition("FIELD_NAME", "string", optional=True)]
        with pytest.raises(ValueError, match="FIELD_NAME: .*outside QGIS"):
            tools._parameters(provided("gdal", "gdal:contour", contour), {"INPUT": "mnt", "FIELD_NAME": "E --optfile x"})
        assert tools._parameters(provided("gdal", "gdal:contour", contour), {"INPUT": "mnt", "FIELD_NAME": "ELEV"})[0] == \
            {"INPUT": "mnt_5e6f", "FIELD_NAME": "ELEV"}
        native = provided("native", "native:x", [definition("TEXT", "string")])
        assert tools._parameters(native, {"TEXT": "any text, with $(this)"})[0] == {"TEXT": "any text, with $(this)"}

    def test_an_algorithm_with_no_provider_counts_as_outside(self):
        assert tools._runs_outside(SimpleNamespace(id=lambda: "x", provider=lambda: None))
        assert tools._runs_outside(provided("script", "script:mine", []))
        assert not tools._runs_outside(provided("filtermate", "filtermate:filter", []))


def _child(algorithm, sources):
    return SimpleNamespace(algorithm=lambda: algorithm, algorithmId=lambda: algorithm.id(), isActive=lambda: True,
                           parameterSources=lambda: sources)


def _source(kind, **values):
    return SimpleNamespace(kind=kind, **{name: (lambda value=value: value) for name, value in values.items()})


class TestModelStepsOutsideQgis:
    @pytest.fixture(autouse=True)
    def kinds(self, monkeypatch, project):
        monkeypatch.setattr(tools, "_model_source_kind", lambda source, name: source.kind == name)

    def _model(self, children, inputs=()):
        return SimpleNamespace(id=lambda: "model:m", childAlgorithms=lambda: children,
                               parameterDefinitions=lambda: list(inputs),
                               parameterDefinition=lambda name: next((item for item in inputs if item.name() == name), None),
                               provider=lambda: SimpleNamespace(id=lambda: "model"))

    def _extract(self):
        where = definition("where", "string", optional=True)
        where.defaultValue = lambda: ""
        return provided("grass", "grass:v.extract", [definition("input", "source"), where])

    def _problem(self, source, inputs=(), others=None):
        grass = self._extract()
        child = _child(grass, {"where": [source]})
        children = dict(others or {}, extract=child)
        return tools._model_sources_problem(child, grass, self._model(children, inputs))

    def test_a_model_runs_outside_when_one_of_its_steps_does(self):
        native = provided("native", "native:buffer", [])
        assert not tools._runs_outside(self._model({"a": _child(native, {})}))
        assert tools._runs_outside(self._model({"a": _child(native, {}), "b": _child(self._extract(), {})}))
        nested = self._model({"b": _child(self._extract(), {})})
        assert tools._runs_outside(self._model({"a": _child(nested, {})}))

    def test_a_fixed_text_of_a_step_outside_is_a_simple_name(self):
        assert "outside QGIS" in self._problem(_source("StaticValue", staticValue="1=1$(touch /tmp/pwn)"))
        assert self._problem(_source("StaticValue", staticValue="cat")) == ""
        assert self._problem(_source("StaticValue", staticValue="")) == ""  # nothing given

    def test_the_own_default_of_the_provider_is_kept(self):
        grass = self._extract()
        grass.parameterDefinitions()[1].defaultValue = lambda: "cat > 0"
        child = _child(grass, {"where": [_source("StaticValue", staticValue="cat > 0")]})
        assert tools._model_sources_problem(child, grass, self._model({"extract": child})) == ""

    def test_an_expression_cannot_feed_a_step_outside(self):
        problem = self._problem(_source("ExpressionText", expressionText="[% @text %]"))
        assert "computed by an expression" in problem and "outside QGIS" in problem

    def test_a_model_input_feeds_it_when_it_is_checked_at_the_run(self):
        assert self._problem(_source("ModelParameter", parameterName="text"), [definition("text", "string")]) == ""
        assert "plain value" in self._problem(_source("ModelParameter", parameterName="zone"),
                                              [definition("zone", "extent")])
        assert "plain value" in self._problem(_source("ModelParameter", parameterName="missing"))

    def test_the_text_of_another_step_cannot_feed_it(self):
        def maker(kind):
            output = SimpleNamespace(type=lambda: kind)
            algorithm = provided("native", "native:calculateexpression", [])
            algorithm.outputDefinition = lambda name: output
            return {"calc": _child(algorithm, {})}
        source = _source("ChildOutput", outputChildId="calc", outputName="OUTPUT")
        assert "computed by another step" in self._problem(source, others=maker("outputVariant"))
        assert "computed by another step" in self._problem(source, others=maker("outputString"))
        assert self._problem(source, others=maker("outputNumber")) == ""

    def test_the_inputs_of_a_model_with_a_step_outside_are_checked_at_the_run(self):
        text = definition("text", "string")
        model = self._model({"extract": _child(self._extract(), {})}, [text])
        with pytest.raises(ValueError, match="text: .*outside QGIS"):
            tools._parameters(model, {"text": "1=1$(id)"})
        assert tools._parameters(model, {"text": "roads"})[0] == {"text": "roads"}
        text.defaultValue = lambda: "a b; id"
        with pytest.raises(ValueError, match="text: its default"):
            tools._parameters(model, {})


@pytest.mark.parametrize("provider_id, noted", [("grass", True), ("native", False)])
def test_describe_says_when_an_algorithm_runs_outside_qgis(project, monkeypatch, provider_id, noted):
    algorithm = SimpleNamespace(
        id=lambda: f"{provider_id}:x", displayName=lambda: "X", group=lambda: "G",
        shortHelpString=lambda: "", shortDescription=lambda: "", flags=lambda: 0,
        provider=lambda: SimpleNamespace(id=lambda: provider_id, name=lambda: provider_id, isActive=lambda: True,
                                         supportsNonFileBasedOutput=lambda: True),
        outputDefinitions=lambda: [],
        parameterDefinitions=lambda: [definition("INPUT", "source"), definition("OUTPUT", "sink")])
    monkeypatch.setattr(tools, "_registry", lambda: SimpleNamespace(algorithmById=lambda _id: algorithm))
    answer = tools.describe_algorithm(f"{provider_id}:x")
    assert ("outside_note" in answer) is noted
    assert not noted or "simple name" in answer["outside_note"]


# --- metres: the reprojection and the defaults (audit of 2026-11-30, T5 and T11) ---------------------------------------

@pytest.fixture
def store(monkeypatch, tmp_path):
    """The project's store: a folder of the test, through a stand-in of ``adapters.agent.data_store``."""
    @contextmanager
    def native_outputs(paths, feedback):
        yield
    data_store = types.ModuleType(_PKG + ".adapters.agent.data_store")
    data_store.store_for = lambda: SimpleNamespace(new_path=lambda name: str(tmp_path / name),
                                                   native_outputs=native_outputs)
    agent = types.ModuleType(_PKG + ".adapters.agent")
    agent.__path__ = []
    agent.data_store = data_store
    monkeypatch.setitem(sys.modules, _PKG + ".adapters.agent", agent)
    monkeypatch.setitem(sys.modules, _PKG + ".adapters.agent.data_store", data_store)
    return tmp_path


class _Feedback:
    def __init__(self, canceled=False):
        self.canceled, self.messages = canceled, []

    def isCanceled(self):
        return self.canceled


class TestReprojectionToMetres:
    """A buffer on a WFS layer in EPSG:4326 read the whole service on the main thread: QGIS froze, Stop did nothing."""

    def _reproject(self, monkeypatch, store, ok=True, canceled=False, write=True):
        reproject = SimpleNamespace(id=lambda: "native:reprojectlayer")  # no run(): never run on the main thread
        monkeypatch.setattr(tools, "_registry", lambda: SimpleNamespace(createAlgorithmById=lambda _id: reproject))
        runs = []

        def run(algorithm, values, context, feedback):
            runs.append((algorithm, dict(values)))
            if write:
                open(values["OUTPUT"], "w").close()
            return ok, {"OUTPUT": values["OUTPUT"]}
        monkeypatch.setattr(tools, "_run", run)
        layer = SimpleNamespace(name=lambda: "communes")
        monkeypatch.setattr(tools.measures, "crs_label", lambda crs: str(crs), raising=False)
        feedback = _Feedback(canceled)
        return runs, reproject, (lambda: tools._reprojected("communes_1", layer, "EPSG:2154", "context", feedback))

    def test_it_runs_as_the_algorithm_does(self, monkeypatch, store):
        runs, reproject, call = self._reproject(monkeypatch, store)
        path = call()
        assert runs == [(reproject, {"INPUT": "communes_1", "TARGET_CRS": "EPSG:2154", "OUTPUT": path})]
        assert path.startswith(str(store))

    def test_stop_during_it_stops_the_run(self, monkeypatch, store):
        _runs, _reproject, call = self._reproject(monkeypatch, store, ok=False, canceled=True, write=False)
        with pytest.raises(ValueError, match="^stopped$"):
            call()

    def test_a_copy_not_made_is_said(self, monkeypatch, store):
        _runs, _reproject, call = self._reproject(monkeypatch, store, ok=False, write=False)
        with pytest.raises(ValueError, match="could not be reprojected"):
            call()

    def _run_algorithm(self, monkeypatch, store, measure):
        core = sys.modules["qgis.core"]
        monkeypatch.setattr(core, "QgsProject", SimpleNamespace(instance=lambda: None), raising=False)
        monkeypatch.setattr(core, "QgsProcessingContext", lambda: SimpleNamespace(setProject=lambda project: None),
                            raising=False)
        algorithm = SimpleNamespace(id=lambda: "native:buffer", displayName=lambda: "Buffer",
                                    checkParameterValues=lambda values, context: (True, ""),
                                    parameterDefinitions=lambda: [definition("INPUT", "source")], outputDefinitions=lambda: [])
        monkeypatch.setattr(tools, "busy_reason", lambda: "")
        monkeypatch.setattr(tools, "_algorithm", lambda _id: SimpleNamespace(create=lambda: algorithm))
        monkeypatch.setattr(tools, "_needs_disk", lambda item: False)
        monkeypatch.setattr(tools, "_is_model", lambda item: False)
        monkeypatch.setattr(tools, "_parameters", lambda item, given, disk=False: ({"INPUT": "communes_1"}, []))
        monkeypatch.setattr(tools, "_feedback_class", lambda: _Feedback)
        monkeypatch.setattr(tools, "_measure_in_metres", measure)
        monkeypatch.setattr(tools, "_run", lambda *args: (True, {}))
        return tools.run_algorithm("native:buffer", {"INPUT": "communes"})

    def test_the_busy_guard_is_held_while_it_runs(self, monkeypatch, store):
        seen = []

        def measure(algorithm, values, context, feedback):
            seen.append(list(tools._RUNNING))
            return None, set()
        self._run_algorithm(monkeypatch, store, measure)
        assert seen == [[tools.RUNNING_LABEL]] and tools._RUNNING == []

    def test_the_busy_guard_is_released_when_it_fails(self, monkeypatch, store):
        def measure(algorithm, values, context, feedback):
            raise ValueError("stopped")
        with pytest.raises(ValueError, match="stopped"):
            self._run_algorithm(monkeypatch, store, measure)
        assert tools._RUNNING == []


class TestDefaultDistance:
    """native:buffer without DISTANCE on a layer in degrees buffered by its default, 10, in degrees."""

    def _measure(self, monkeypatch, given):
        distance = definition("DISTANCE", "distance")
        distance.defaultValue = lambda: 10.0
        distance.parentParameterName = lambda: "INPUT"
        algorithm = SimpleNamespace(parameterDefinitions=lambda: [definition("INPUT", "source"), distance])
        layer = SimpleNamespace(name=lambda: "communes", crs=lambda: "EPSG:4326")
        monkeypatch.setattr(tools, "_vector_inputs", lambda item, values, context: {"INPUT": layer})
        for name, value in (("needs_metric_crs", lambda crs: crs == "EPSG:4326"),
                            ("metric_crs_for", lambda item, why: "EPSG:32631"), ("crs_label", str),
                            ("is_web_mercator", lambda crs: False), ("measure_ellipsoid", lambda crs, project: "WGS84"),
                            ("metres", lambda: "m"), ("square_metres", lambda: "m2"),
                            ("measure_scope", lambda crs, project: None)):
            monkeypatch.setattr(tools.measures, name, value, raising=False)
        moved = []
        monkeypatch.setattr(tools, "_reprojected",
                            lambda value, item, crs, context, feedback: moved.append((value, crs)) or "/store/metres.gpkg")
        values = {"INPUT": "communes_1", **given}
        context = SimpleNamespace(project=lambda: object(), setEllipsoid=lambda value: None,
                                  setExpressionContext=lambda value: None)
        answer, files = tools._measure_in_metres(algorithm, values, context, _Feedback())
        return answer, values, moved

    @pytest.mark.parametrize("given", [{}, {"DISTANCE": 250}])
    def test_the_layer_is_reprojected_whether_the_distance_is_given_or_not(self, monkeypatch, given):
        answer, values, moved = self._measure(monkeypatch, given)
        assert moved == [("communes_1", "EPSG:32631")] and values["INPUT"] == "/store/metres.gpkg"
        assert answer["reprojected"][0]["to"] == "EPSG:32631"


# --- the model designer of QGIS 4.4 (audit of 2026-11-30, T13) -----------------------------------------------------------

def test_the_save_actions_are_taken_over_when_nothing_was_connected_to_them(monkeypatch):
    """disconnect() of a signal with no connection raises TypeError (PyQt5 and PyQt6)."""
    from unittest.mock import MagicMock
    models = importlib.import_module(f"{_PKG}.adapters.public_api.processing_models")
    actions = {}

    def action(_class, name):
        found = actions[name] = MagicMock()
        found.triggered.disconnect.side_effect = TypeError("disconnect() failed between 'triggered' and all its connections")
        return found
    editor = MagicMock()
    editor.findChild.side_effect = action
    face = SimpleNamespace(openModelDesigner=lambda model: editor)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtGui", SimpleNamespace(QAction=object))
    answer = models._open_native_model(None, face, None)
    assert answer["opened"] and set(actions) == {"mActionSave", "mActionSaveAs"}
    assert all(item.triggered.connect.call_count == 1 for item in actions.values())


def test_the_errors_of_a_run_go_without_the_password_nor_the_home_folder(monkeypatch):
    """GDAL quotes the whole connection it could not open: the agent read the password of a PostgreSQL layer."""
    importlib.import_module(f"{_PKG}.infrastructure.logging.redaction")  # its package needs the QtCore replaced below
    base = type("Feedback", (), {"reportError": lambda self, error, fatal=False: None,
                                 "pushWarning": lambda self, warning: None, "cancel": lambda self: None})
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsProcessingFeedback", base, raising=False)
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore",
                        SimpleNamespace(pyqtSignal=lambda: SimpleNamespace(connect=lambda slot: None)))
    feedback = tools._feedback_class()()
    feedback.reportError("Unable to open datasource `PG:dbname='gis' host=db.town.example user='ana' password='s3cret'' "
                         "with the following drivers.")
    feedback.pushWarning(os.path.join(os.path.expanduser("~"), "town", "plan.gpkg") + " is read-only")
    assert "password='***'" in feedback.messages[0] and "s3cret" not in feedback.messages[0]
    assert feedback.messages[1] == os.path.join("~", "town", "plan.gpkg") + " is read-only"
    feedback.reportError("Cannot open /vsicurl/https://h/dem.tif?sv=2026&sig=abc123 (Authorization: Bearer abcdef123456)")
    assert feedback.messages[2] == "Cannot open /vsicurl/https://h/dem.tif?sv=2026&sig=*** (Authorization: Bearer ***)"


def test_an_output_in_words_goes_without_the_key_of_its_source():
    algorithm = SimpleNamespace(outputDefinitions=lambda: [
        SimpleNamespace(name=lambda: "REPORT", type=lambda: "outputString")])
    answer = tools._values(algorithm, {"REPORT": "read https://h/ows?token=abc123", "OTHER": 1}, set())
    assert answer == {"REPORT": "read https://h/ows?token=***"}


# --- the layers an algorithm adds to the project itself (2026-12-28) ----------------------------------------------------

class _Task:
    """QgsProcessingAlgRunnerTask stand-in: it runs as the event loop turns."""

    def __init__(self, algorithm, _values, _context, _feedback):
        self.algorithm, self.slots = algorithm, []
        self.executed = SimpleNamespace(connect=self.slots.append)


class TestTheLayersAnAlgorithmAdds:
    """The undo of the turn takes them away with those of the tools: they came by code FilterMate did not write. Those of
    the user, loaded while an algorithm of QGIS computes, stay."""

    def _run(self, monkeypatch, provider, threaded=True, fails=False):
        layers, noted = {"there": layer("there", "there", LayerKind.VECTOR)}, []
        project = SimpleNamespace(mapLayers=lambda: dict(layers), mapLayer=layers.get)

        def ran(*_args):
            layers["came"] = layer("came", "came", LayerKind.VECTOR)
            if fails:
                raise RuntimeError("a script that fails after its layer")
            return {}, True
        algorithm = SimpleNamespace(id=lambda: f"{provider}:x", flags=lambda: 0 if threaded else 64, run=ran,
                                    provider=lambda: SimpleNamespace(id=lambda: provider) if provider else None)
        started = []
        loop = SimpleNamespace(quit=lambda: None, exec=lambda: [slot(True, ran()[0]) for slot in started[0].slots])
        for name, value in {"QgsProject": SimpleNamespace(instance=lambda: project), "QgsProcessingAlgRunnerTask": _Task,
                            "QgsApplication": SimpleNamespace(taskManager=lambda: SimpleNamespace(addTask=started.append))
                            }.items():
            monkeypatch.setattr(sys.modules["qgis.core"], name, value, raising=False)
        monkeypatch.setattr(sys.modules["qgis.PyQt.QtCore"], "QEventLoop", lambda: loop, raising=False)
        http = types.ModuleType(_PKG + ".adapters.agent.bounded_http")
        http.on_abort = lambda call: lambda: None
        monkeypatch.setitem(sys.modules, _PKG + ".adapters.agent", types.ModuleType(_PKG + ".adapters.agent"))
        monkeypatch.setitem(sys.modules, _PKG + ".adapters.agent.bounded_http", http)
        monkeypatch.setattr(tools, "_flag", lambda scope, new, old: 64)
        monkeypatch.setattr(tools, "_is_model", lambda item: False)
        monkeypatch.setattr(tools.map_coherence, "note_added", lambda item: noted.append(item.id()))
        try:
            tools._run(algorithm, {}, "context", SimpleNamespace(cancel=lambda: None))
        except RuntimeError:
            assert fails
        return noted

    @pytest.mark.parametrize("provider", ["script", "another_plugin", "grass"])
    def test_a_script_or_another_plugin_run_in_a_task_may_add_some(self, monkeypatch, provider):
        assert self._run(monkeypatch, provider) == ["came"]

    @pytest.mark.parametrize("provider", ["native", "qgis", "gdal", "pdal", ""])
    def test_the_algorithms_of_qgis_add_none(self, monkeypatch, provider):
        assert self._run(monkeypatch, provider) == []

    @pytest.mark.parametrize("provider", ["script", "native"])
    def test_all_of_them_while_qgis_is_held(self, monkeypatch, provider):
        assert self._run(monkeypatch, provider, threaded=False) == ["came"]

    @pytest.mark.parametrize("threaded", [True, False])
    def test_also_when_it_fails_after(self, monkeypatch, threaded):
        assert self._run(monkeypatch, "script", threaded=threaded, fails=True) == ["came"]
