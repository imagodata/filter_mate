"""A layer removed while registration runs is left out without hiding other errors."""
from unittest.mock import MagicMock

import pytest

from tests.unit.core.tasks.test_point_cloud_registration_guards import _task, task_mod

pytestmark = pytest.mark.unit


def layer(identifier):
    made = MagicMock()
    made.deleted = False

    def read(value):
        if made.deleted:
            raise RuntimeError("wrapped C/C++ object of type QgsVectorLayer has been deleted")
        return value
    made.id.side_effect = lambda: read(identifier)
    made.name.side_effect = lambda: read(identifier)
    return made


@pytest.fixture
def registration(monkeypatch):
    monkeypatch.setattr(task_mod, "get_filterable_layer_types", lambda: (MagicMock,))
    monkeypatch.setattr(task_mod, "is_point_cloud_layer", lambda _layer: False)
    monkeypatch.setattr(task_mod, "MESSAGE_TASKS_CATEGORIES", {"add_layers": "ManageLayers"})
    task = _task()
    task.task_parameters = {"task": {
        "config_data": task.CONFIG_DATA, "db_file_path": "", "project_uuid": "old-project",
        "layers": [], "project_layers": {}, "reset_all_layers_variables_flag": False,
    }}
    task._safe_spatialite_connect = MagicMock()
    task.settings_to_ask = {}
    task.exception = None
    return task


def test_a_layer_deleted_before_registration_is_skipped(registration):
    gone, kept = layer("gone"), layer("kept")
    gone.deleted = True
    registration.task_parameters["task"]["layers"] = [gone, kept]

    def add(current):
        registration.project_layers[current.id()] = {"infos": {"layer_name": current.name()}}
        return True
    registration.add_project_layer = add
    assert registration.run() is True
    assert registration.exception is None
    assert registration.changed_layer_ids == ["kept"]
    assert set(registration.project_layers) == {"kept"}


def test_deletion_at_the_last_id_read_does_not_abort_the_other_layers(registration):
    gone, kept = layer("gone"), layer("kept")
    registration.task_parameters["task"]["layers"] = [gone, kept]

    def add(current):
        if current is gone:
            registration._deferred_layer_variables.append(("gone", "filterMate_value", True))
            registration.settings_to_ask["gone"] = {"exploring": {}}
            current.deleted = True
        registration.project_layers[current.id()] = {"infos": {"layer_name": current.name()}}
        return True
    registration.add_project_layer = add
    assert registration.run() is True
    assert registration.exception is None
    assert registration.changed_layer_ids == ["kept"]
    assert set(registration.project_layers) == {"kept"}
    assert registration._deferred_layer_variables == []
    assert registration.settings_to_ask == {}


def test_a_late_deletion_drops_a_partially_registered_result(registration):
    gone = layer("gone")
    registration.task_parameters["task"]["layers"] = [gone]

    def add(current):
        registration.project_layers[current.id()] = {"infos": {"layer_name": current.name()}}
        current.deleted = True
        return True
    registration.add_project_layer = add
    registration.run()
    assert registration.exception is None
    assert registration.project_layers == {}
    assert registration.changed_layer_ids == []


def test_a_runtime_error_on_a_living_layer_is_still_reported(registration):
    registration.task_parameters["task"]["layers"] = [layer("live")]
    error = RuntimeError("cannot build layer properties")
    registration.add_project_layer = MagicMock(side_effect=error)
    assert registration.run() is False
    assert registration.exception is error


def test_a_canceled_task_stops_before_reading_the_next_layer(registration):
    pending = layer("pending")
    registration.task_parameters["task"]["layers"] = [pending]
    registration.isCanceled = lambda: True
    registration.add_project_layer = MagicMock()
    assert registration.run() is False
    pending.id.assert_not_called()
    registration.add_project_layer.assert_not_called()


def test_canceled_completion_releases_facts_without_publishing_or_writing(registration, monkeypatch):
    emit = MagicMock()
    monkeypatch.setattr(task_mod, "safe_emit", emit)
    registration.isCanceled = lambda: True
    registration._layer_facts = MagicMock()
    registration.project_layers = {"old": {"infos": {}}}
    registration.changed_layer_ids[:] = ["old"]
    registration._deferred_layer_variables[:] = [("old", "filterMate_value", True)]
    registration._deferred_warnings[:] = ["old warning"]
    registration.settings_to_ask["old"] = {"exploring": {}}
    registration.finished(False)
    registration._layer_facts.release.assert_called_once()
    emit.assert_not_called()
    assert registration.changed_layer_ids == []
    assert registration._deferred_layer_variables == []
    assert registration._deferred_warnings == []
    assert registration.settings_to_ask == {}
