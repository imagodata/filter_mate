# -*- coding: utf-8 -*-
"""The one construction of the parameters of a native filter task (adapters/native_filter/parameters.py).

FILTERING built them from the dock (FilterMateApp.get_task_parameters, TaskParameterBuilder.build_common_task_params);
a panel builds them from a choice and settings of its own, without the dock and without writing PROJECT_LAYERS
(design of the composite panels, section 9).
"""
import copy
import importlib.util
import pathlib
import sys

import pytest

pytestmark = pytest.mark.unit

_ROOT = pathlib.Path(__file__).resolve().parents[4]
_NAME = "fm_native_filter_parameters_test"


def _load():
    if _NAME not in sys.modules:
        spec = importlib.util.spec_from_file_location(_NAME, _ROOT / "adapters" / "native_filter" / "parameters.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[_NAME] = module
        spec.loader.exec_module(module)
    return sys.modules[_NAME]


class _Feature:
    def __init__(self, fid):
        self._fid = fid

    def id(self):
        return self._fid

    def hasGeometry(self):
        return False


def _section(expression='"pop" > 5', **overrides):
    values = dict(is_selecting=False, options={"LAYERS": {}}, session_id="session", db_file_path="/db",
                  project_uuid="uuid", forced_backends={"t": "ogr"})
    values.update(overrides)
    features = [_Feature(1), _Feature(1), _Feature(2)]
    return _load().task_section(features, expression, [{"layer_id": "t"}], **values)


@pytest.mark.parametrize("expression, kept", [
    ('"id" IN(1,2)', True), ('"id" in (1,2)', True), ('regexp_match("name", \'^A\')', True),
    ('intersects($geometry, @g)', True), ('NOT("closed")', True),
    ('"importance"', False), ('concat("a", \' = \', "b")', False), ("", False),
])
def test_the_expression_is_kept_when_it_selects(expression, kept):
    """2026-12-27: IN( without a space and a function that tests alone were read as displays, and dropped."""
    assert _section(expression)["expression"] == (expression if kept else "")


def test_task_section_matches_the_dock_section():
    section = _section()
    assert [feature.id() for feature in section["features"]] == [1, 2]
    assert section["feature_fids"] == [1, 2]
    assert section["expression"] == '"pop" > 5'
    assert section["layers"] == [{"layer_id": "t"}]
    assert section["options"] == {"LAYERS": {}}
    assert section["is_selecting"] is False
    assert (section["session_id"], section["db_file_path"], section["project_uuid"]) == ("session", "/db", "uuid")
    assert section["forced_backends"] == {"t": "ogr"}
    assert "history_manager" not in section


def test_task_section_drops_a_display_expression():
    assert _section(expression='"nom"')["expression"] == ""


def test_task_section_without_forced_backends_has_no_key():
    assert "forced_backends" not in _section(forced_backends=None)


def _entry():
    return {"infos": {"layer_id": "a", "is_already_subset": False}, "exploring": {"is_selecting": True},
            "filtering": {"buffer_value": 0.0, "geometric_predicates": ["Intersect"]}}


def test_filtering_given_detaches_every_section():
    entry = _entry()
    before = copy.deepcopy(entry)
    result = _load().build_filter_task_parameters(
        entry, {"features": []}, config_data={"APP": {}}, skip_source_filter=False, forced_backends={},
        filtering={"buffer_value": 200.0, "use_centroids_source_layer": True}, source_subset='"x" = 1')
    assert result["filtering"] == {"buffer_value": 200.0, "geometric_predicates": ["Intersect"],
                                   "use_centroids_source_layer": True}
    assert result["infos"]["is_already_subset"] is True
    for section in ("infos", "exploring", "filtering"):
        assert result[section] is not entry[section]
    assert entry == before
    assert result["task"] == {"features": [], "config_data": {"APP": {}}, "skip_source_filter": False}
    assert result["forced_backends"] == {}


def test_filtering_none_keeps_the_live_sections():
    entry, config, task = _entry(), {"APP": {}}, {"features": []}
    result = _load().build_filter_task_parameters(entry, task, config_data=config, skip_source_filter=True)
    for section in ("infos", "exploring", "filtering"):
        assert result[section] is entry[section]
    assert result["task"]["skip_source_filter"] is True
    assert result["task"]["config_data"] is config
    assert "forced_backends" not in result
    assert "task" not in entry


# --- a filter built without the dock (native_filter_parameters) ------------------------------------------------

class _Source:
    def __init__(self, subset=""):
        self._subset = subset

    def id(self):
        return "s"

    def subsetString(self):
        return self._subset


def _settings():
    """FILTERING settings, the secondary ones (centroids, buffer by expression, simplification) included."""
    return {"has_layers_to_filter": True, "layers_to_filter": ["t"], "has_geometric_predicates": True,
            "geometric_predicates": ["Intersect", "BBOX"], "has_buffer_value": True, "buffer_value": 200.0,
            "has_combine_operator": True, "source_layer_combine_operator": "AND",
            "other_layers_combine_operator": "AND", "use_centroids_source_layer": True,
            "use_centroids_distant_layers": False, "centroid_layers": ["t"], "buffer_value_property": True,
            "buffer_value_expression": '"width" * 2', "simplify_tolerance": 2.0}


def _project_layers(filtering):
    return {"s": {"infos": {"layer_id": "s", "layer_name": "s", "is_already_subset": False},
                  "exploring": {"is_selecting": True}, "filtering": dict(filtering)},
            "t": {"infos": {"layer_id": "t", "layer_name": "t"}, "exploring": {}, "filtering": {}}}


@pytest.fixture
def entry(monkeypatch):
    module = _load()
    asked = []

    def targets(source_layer, layer_ids, project_layers, project):
        asked.append(list(layer_ids))
        return [dict(project_layers[layer_id]["infos"]) for layer_id in layer_ids]

    monkeypatch.setattr(module, "_targets", targets)
    module.asked = asked
    return module


def _choice(module, features=None):
    from types import SimpleNamespace
    return SimpleNamespace(features=features or [_Feature(3)], expression='"code" IN (3)', empty=False, refusal=None)


def test_entry_parameters_equal_the_dock_parameters(entry):
    settings = _settings()
    common = dict(options={"LAYERS": {}}, session_id="session", db_file_path="/db", project_uuid="uuid")
    dock_layers, features = _project_layers(settings), [_Feature(3)]
    dock = entry.build_filter_task_parameters(
        dock_layers["s"], entry.task_section(features, '"code" IN (3)', [{"layer_id": "t", "layer_name": "t"}],
                                             is_selecting=False, forced_backends={}, **common),
        config_data={"APP": {}}, skip_source_filter=False, forced_backends={})
    other = _project_layers({"layers_to_filter": [], "geometric_predicates": ["Disjoint"], "buffer_value": 0.0})
    built = entry.native_filter_parameters(_Source('"x" = 1'), _choice(entry, features), settings, project_layers=other,
                                           project=None, config_data={"APP": {}}, forced_backends={}, **common)
    assert built["filtering"] == dict(other["s"]["filtering"], **settings) == dock["filtering"]
    assert built["task"] == dock["task"]
    assert dict(built["infos"], is_already_subset=False) == dock["infos"]
    assert built["infos"]["is_already_subset"] is True
    assert built["forced_backends"] == {}
    assert entry.asked == [["t"]]


def test_entry_writes_nothing(entry):
    project_layers = _project_layers({"buffer_value": 0.0})
    before = copy.deepcopy(project_layers)
    entry.native_filter_parameters(_Source(), _choice(entry), _settings(), project_layers=project_layers,
                                   project=None, config_data={}, options={})
    assert project_layers == before


@pytest.mark.parametrize("empty, refusal", [(True, None), (False, "keeps_nothing")])
def test_entry_refuses_an_empty_or_refused_choice(entry, empty, refusal):
    from types import SimpleNamespace
    reading = SimpleNamespace(features=[], expression="", empty=empty, refusal=refusal)
    with pytest.raises(ValueError):
        entry.native_filter_parameters(_Source(), reading, _settings(), project_layers=_project_layers({}),
                                       project=None, config_data={}, options={})


def test_entry_refuses_a_source_out_of_the_project_layers(entry):
    with pytest.raises(ValueError):
        entry.native_filter_parameters(_Source(), _choice(entry), _settings(), project_layers={}, project=None,
                                       config_data={}, options={})
