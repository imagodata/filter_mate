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
