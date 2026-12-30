# -*- coding: utf-8 -*-
"""
2026-10-17: after an unload, QGIS no longer calls the unloaded instance.

The dock is removed and deleted without a closeEvent: the layer tree view's
currentLayerChanged, the current layer's selectionChanged and the theme
watcher (a singleton) kept the old dock's slots, its debounce timers could
fire and the module kept it as the active dock. The app's fileNameChanged
slot stayed connected (save_project_variables had no unloading guard), a
canvas frozen by a canceled filter stayed frozen until the task ended, and
the dependency check cleared the whole message bar. Methods are extracted
with ast; the plugin modules are never imported.
"""
import ast
import importlib.util
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot):
        if slot not in self.slots:
            raise TypeError("not connected")
        self.slots.remove(slot)


def _extract(relative, class_name, names, namespace):
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == class_name)
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(methods) == len(names)
    exec(compile(ast.Module(body=methods, type_ignores=[]), relative, "exec"), namespace)
    return namespace


def _dock():
    namespace = _extract("filter_mate_dockwidget.py", "FilterMateDockWidget",
                         ["release_qgis_connections", "_disconnect_layer_selection_signal"],
                         {"logger": MagicMock(), "_MAX_SELECTION_CONNECTIONS": 32})
    dock = types.SimpleNamespace(
        _feature_picker_debounce_timer=MagicMock(), _expression_debounce_timer=MagicMock(), _held_back_timer=MagicMock(),
        _theme_watcher=MagicMock(), _disconnect_feature_picker_layer_deletion=MagicMock(),
        current_layer=types.SimpleNamespace(selectionChanged=_Signal()), current_layer_selection_connection=True,
        _layer_tree_view_signal_connected=True,
    )
    dock._on_qgis_theme_changed = lambda theme: None
    dock.on_layer_selection_changed = lambda *args: None
    view = types.SimpleNamespace(currentLayerChanged=_Signal())
    tree_slot = lambda layer: None  # noqa: E731 - the configured lambda of ConfigurationManager
    dock.widgets = {"QGIS": {"LAYER_TREE_VIEW": {"WIDGET": view, "SIGNALS": [("currentLayerChanged", tree_slot)]}}}
    for name in ("release_qgis_connections", "_disconnect_layer_selection_signal"):
        setattr(dock, name, types.MethodType(namespace[name], dock))
    namespace["_active_dockwidget"] = dock
    return dock, namespace, view, tree_slot


def test_the_dock_releases_what_ties_it_to_qgis():
    dock, namespace, view, tree_slot = _dock()
    view.currentLayerChanged.connect(tree_slot)
    view.currentLayerChanged.connect(tree_slot)  # connected twice by a reconfiguration
    view.currentLayerChanged.connect(print)  # QGIS's own receiver stays
    dock.current_layer.selectionChanged.connect(dock.on_layer_selection_changed)

    dock.release_qgis_connections()

    assert view.currentLayerChanged.slots == [print]
    assert dock.current_layer.selectionChanged.slots == []
    dock._theme_watcher.remove_callback.assert_called_once_with(dock._on_qgis_theme_changed)
    dock._feature_picker_debounce_timer.stop.assert_called_once_with()
    dock._expression_debounce_timer.stop.assert_called_once_with()
    dock._held_back_timer.stop.assert_called_once_with()
    dock._disconnect_feature_picker_layer_deletion.assert_called_once_with()
    assert namespace["_active_dockwidget"] is None
    assert dock._layer_tree_view_signal_connected is False and dock.current_layer_selection_connection is None


@pytest.mark.parametrize("name, method", [("_cursor_policy", "close"), ("_fm_layout_editor", "teardown"),
                                          ("_fm_modules", "teardown"), ("_fm_widgets_driver", "teardown"),
                                          ("_unfilter_menu", "teardown")])
def test_one_part_that_fails_leaves_none_of_the_others_connected(name, method):
    """2026-12-30: a list deleted with its layer made the cursor policy raise. The rest was skipped: QGIS kept calling the
    unloaded dock at each change of layer, until it was closed."""
    dock, namespace, view, tree_slot = _dock()
    view.currentLayerChanged.connect(tree_slot)
    dock.current_layer.selectionChanged.connect(dock.on_layer_selection_changed)
    parts = {part: MagicMock() for part in ("_cursor_policy", "_fm_layout_editor", "_fm_modules", "_fm_widgets_driver",
                                            "_unfilter_menu")}
    getattr(parts[name], method).side_effect = RuntimeError("wrapped C/C++ object has been deleted")
    for part, mock in parts.items():
        setattr(dock, part, mock)

    dock.release_qgis_connections()

    assert view.currentLayerChanged.slots == [] and dock.current_layer.selectionChanged.slots == []
    dock._feature_picker_debounce_timer.stop.assert_called_once_with()
    dock._theme_watcher.remove_callback.assert_called_once_with(dock._on_qgis_theme_changed)
    for part, mock in parts.items():
        getattr(mock, "close" if part == "_cursor_policy" else "teardown").assert_called_once_with()
    assert namespace["_active_dockwidget"] is None


def test_a_dock_never_configured_is_released_too():
    dock, namespace, view, tree_slot = _dock()
    del dock.widgets
    dock.current_layer = None
    dock._theme_watcher = None
    dock.release_qgis_connections()
    assert namespace["_active_dockwidget"] is None


def _app():
    namespace = _extract("filter_mate_app.py", "FilterMateApp",
                         ["save_project_variables", "_disconnect_all_signals", "_disconnect_layer_store_slots",
                          "cleanup"],
                         {"logger": MagicMock(), "ENV_VARS": {}, "HEXAGONAL_AVAILABLE": False,
                          "POSTGRESQL_AVAILABLE": False})
    project = types.SimpleNamespace(fileNameChanged=_Signal())
    app = types.SimpleNamespace(
        PROJECT=project, dockwidget=MagicMock(), _database_manager=MagicMock(), MapLayerStore=None,
        _signals_connected=False, _dockwidget_signals_connected=False, PROJECT_LAYERS={}, project_datasources={},
        _stop_pending_layer_additions=MagicMock(), _safe_cancel_all_tasks=MagicMock(),
        _get_layer_lifecycle_service=lambda: None, _unfreeze_canvas_after_task=MagicMock(),
        _get_task_management_service=lambda: None,
    )
    for name in ("save_project_variables", "_disconnect_all_signals", "_disconnect_layer_store_slots", "cleanup"):
        setattr(app, name, types.MethodType(namespace[name], app))
    app._project_filename_slot = lambda: app.save_project_variables()
    project.projectSaved = _Signal()
    app._on_project_named, app._on_project_saved, app._note_saved_views = MagicMock(), MagicMock(), MagicMock()
    project.fileNameChanged.connect(app._project_filename_slot)
    project.fileNameChanged.connect(app._on_project_named)
    project.projectSaved.connect(app._on_project_saved)
    project.projectSaved.connect(app._note_saved_views)
    app.session_id, app.app_postgresql_temp_schema, app.db_file_path = "ab12cd34", "filter_mate_temp", "/db"
    return app, project


def test_the_unloaded_app_no_longer_saves_on_file_name_changes():
    app, project = _app()
    app.cleanup()
    assert project.fileNameChanged.slots == project.projectSaved.slots == []
    app.save_project_variables()  # a late call: nothing saved
    app._database_manager.save_project_variables.assert_not_called()


def test_every_save_of_the_project_is_noted_for_the_end_of_the_session():
    """2026-12-27: what keeps the PostgreSQL views a saved project reads when the session ends. Without the
    connection made in __init__, nothing fails but the bench on a real PostGIS."""
    tree = ast.parse((ROOT / "filter_mate_app.py").read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    init = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__")
    calls = {ast.unparse(node) for node in ast.walk(init) if isinstance(node, ast.Call)}
    assert "self.PROJECT.projectSaved.connect(self._note_saved_views)" in calls
    namespace = _extract("filter_mate_app.py", "FilterMateApp", ["_note_saved_views"], {})
    service = MagicMock()
    app = types.SimpleNamespace(PROJECT=object(), _get_layer_lifecycle_service=lambda: service)
    namespace["_note_saved_views"](app)
    service.note_project_saved.assert_called_once_with(app.PROJECT)


def test_the_cleanup_of_the_session_knows_the_database_of_the_favorites():
    """2026-12-27: a favorite may read a PostgreSQL view of the session."""
    app, project = _app()
    service = MagicMock()
    app._get_layer_lifecycle_service = lambda: service
    app.cleanup()
    assert service.cleanup.call_args.kwargs["db_file_path"] == "/db"


def test_cleanup_thaws_the_canvas_a_canceled_filter_froze():
    app, project = _app()
    app._canvas_frozen_token = 7
    app.cleanup()
    app._safe_cancel_all_tasks.assert_called_once_with()
    app._unfreeze_canvas_after_task.assert_called_once_with(7)


def test_the_dependency_check_replaces_only_its_own_message():
    """2026-10-17 review: messages were removed by a match on the layer names; only FilterMate's go."""
    source = (ROOT / "filter_mate.py").read_text(encoding="utf-8")
    body = source[source.index("    def _install_message_filter(self):"):source.index("    def _note_invalid_features")]
    assert ".clearWidgets()" not in body and "remove_message_bar_items" not in body
    assert "bar.popWidget(previous)" in body and "self._dependency_message_item = bar.pushWidget(" in body

