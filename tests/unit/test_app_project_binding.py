# -*- coding: utf-8 -*-
"""
2026-11-24 (review): FilterMateApp is bound to the project on screen, or to none.

A project closed (QgsProject.cleared) unbinds the app (unbind_project); the next project is bound once QGIS has read
or created it (filter_mate.py), or when something needs its database first (ensure_project_bound): a favorite added
(FavoritesService), layers registered (add_layers), the panel opened again. Binding keeps a new project with no file
clean; the dirty flag of a project opened from a file is not touched (its reconciled favorites must be saved). The
methods are extracted from filter_mate_app.py with ast, like the other app tests.
"""
import ast
import logging
import os
import re
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

pytestmark = pytest.mark.unit

_APP = Path(__file__).resolve().parents[2] / "filter_mate_app.py"


def _method(name, **namespace):
    tree = ast.parse(_APP.read_text(encoding="utf-8"))
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "FilterMateApp")
    method = next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == name)
    namespace.setdefault("logger", logging.getLogger("test"))
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(_APP), "exec"), namespace)
    return namespace[name]


class Project:
    def __init__(self, file_name="", dirty=False):
        self.file_name, self.dirty, self.set_dirty = file_name, dirty, []

    def fileName(self):  # noqa: N802 - the QGIS name
        return self.file_name

    def isDirty(self):  # noqa: N802 - the QGIS name
        return self.dirty

    def setDirty(self, dirty=True):  # noqa: N802 - the QGIS name
        self.dirty = dirty
        self.set_dirty.append(dirty)


def _app(project):
    app = SimpleNamespace(PROJECT=project, project_uuid=None, favorites_manager=SimpleNamespace(is_bound=False))

    def init():  # writing the id of the project in it makes it dirty
        app.project_uuid = "bound"
        app.favorites_manager.is_bound = True
        project.dirty = True

    app.init_filterMate_db = init
    app.bind_current_project = lambda: _method("bind_current_project")(app)
    return app


class TestBindCurrentProject:

    def test_a_new_project_nobody_changed_stays_clean(self):
        project = Project()
        _method("bind_current_project")(_app(project))
        assert project.set_dirty == [False]

    def test_an_opened_project_keeps_what_the_binding_wrote(self):
        """sync_with_project wrote the favorites reconciled with this computer: the next save must carry them."""
        project = Project("/work/travel.qgz")
        _method("bind_current_project")(_app(project))
        assert project.set_dirty == [] and project.dirty

    def test_a_new_project_already_changed_stays_changed(self):
        project = Project(dirty=True)
        _method("bind_current_project")(_app(project))
        assert project.set_dirty == []

    def test_a_failed_binding_is_logged_not_raised(self):
        app = _app(Project())
        app.init_filterMate_db = MagicMock(side_effect=RuntimeError("locked"))
        _method("bind_current_project")(app)  # a timer slot: no Python error dialog


class TestEnsureProjectBound:

    def test_binds_when_nothing_is_bound(self):
        app = _app(Project())
        assert _method("ensure_project_bound")(app) is True and app.project_uuid == "bound"

    def test_nothing_when_bound(self):
        app = _app(Project())
        app.project_uuid, app.favorites_manager.is_bound = "already", True
        app.init_filterMate_db = MagicMock()
        assert _method("ensure_project_bound")(app) is True
        app.init_filterMate_db.assert_not_called()

    def test_binds_when_the_favorites_were_let_go(self):
        """FavoritesService._on_project_cleared lets go of the favorites even when the app kept an id."""
        app = _app(Project())
        app.project_uuid = "stale"
        _method("ensure_project_bound")(app)
        assert app.project_uuid == "bound"

    def test_false_when_nothing_could_be_bound(self):
        app = _app(Project())
        app.init_filterMate_db = MagicMock()
        assert _method("ensure_project_bound")(app) is False


def test_unbind_project_resets_the_app_and_the_database_manager():
    app = SimpleNamespace(project_uuid="closed", _database_manager=SimpleNamespace(project_uuid="closed"),
                          dockwidget=None, _fresh_reload_pending=True, _binding_failed=True)
    _method("unbind_project")(app)
    assert app.project_uuid is None and app._database_manager.project_uuid is None
    # a fresh reload this project did not use is not the next project's; the next project is tried again
    assert app._fresh_reload_pending is False and app._binding_failed is False


def test_a_database_that_cannot_be_opened_is_not_tried_at_each_favorite():
    """initialize_database failed: not tried again (nor its error shown again) at each favorite, layer added or
    opening of the panel, until the project changes."""
    app = _app(Project())
    calls = []
    app.init_filterMate_db = lambda: calls.append(1)  # binds nothing
    ensure = _method("ensure_project_bound")
    assert ensure(app) is False and ensure(app) is False
    assert calls == [1]
    app._database_manager = app.dockwidget = None
    _method("unbind_project")(app)  # the next project (QgsProject.cleared)
    ensure(app)
    assert calls == [1, 1]


class TestFreshReloadSurvivesASecondBinding:
    """A second init_filterMate_db (the option already put back to False) set _fresh_reload_pending to False."""

    def _init(self, app, flag):
        app.CONFIG_DATA = {"APP": {"OPTIONS": {"FRESH_RELOAD_FLAG": {"value": flag}}}}
        _method("init_filterMate_db", os=__import__("os"), ENV_VARS={"CONFIG_JSON_PATH": "x"},
                _get_option_value=lambda value, default: value.get("value", default))(app)

    def _app(self):
        project = MagicMock()
        project.absoluteFilePath.return_value = "/work/travel.qgz"
        project.absolutePath.return_value = "/work"
        manager = MagicMock()
        manager.initialize_database.side_effect = lambda config_data, **_: (False, config_data)
        return SimpleNamespace(PROJECT=project, _database_manager=manager, _follow_saved_before=lambda: None,
                               _follow_backup=lambda: None)

    def test_the_reset_of_this_opening_is_kept(self):
        app = self._app()
        self._init(app, True)
        assert app._fresh_reload_pending is True
        self._init(app, False)  # bound again: the option is False now
        assert app._fresh_reload_pending is True

    def test_no_reset_no_flag(self):
        app = self._app()
        self._init(app, False)
        assert getattr(app, "_fresh_reload_pending", False) is False


def test_the_panel_opened_again_binds_the_project():
    """Opened again after a project was opened or closed with the panel closed (FilterMateApp.run)."""
    run = _method("run", HEXAGONAL_AVAILABLE=True)
    app = MagicMock()
    app._app_initializer.initialize_application.return_value = True
    run(app)
    app.ensure_project_bound.assert_called_once_with()
    first = MagicMock(dockwidget=None)
    first._app_initializer.initialize_application.return_value = True
    run(first)
    first.ensure_project_bound.assert_not_called()  # the first run binds in init_filterMate_db


def test_layers_registered_bind_the_project_first():
    """Project > Close, then a layer added: its settings go under the project on screen (manage_task add_layers)."""
    order = []
    app = MagicMock(_unloading=False, _removing_all_layers=False, _initializing_project=False, _pending_add_layers_tasks=0,
                    dockwidget=None,
                    tasks_descriptions={"add_layers": "Adding"})
    app.ensure_project_bound.side_effect = lambda: order.append("bind")
    app._task_orchestrator.dispatch_task.side_effect = lambda *a: order.append("dispatch")
    manage_task = _method("manage_task", _api_operation_running=lambda: False,
                          _refuse_during_panel_pass=lambda name: False, perf_elapsed_ms=lambda name: 1,
                          perf_mark_start=lambda name: None, STABILITY_CONSTANTS={})
    manage_task(app, "add_layers", ["layer"])
    assert order == ["bind", "dispatch"]


def test_the_plugin_unloaded_releases_the_favorites():
    app = MagicMock(_unloading=False, _canvas_frozen_token=None)
    _method("cleanup", HEXAGONAL_AVAILABLE=False, POSTGRESQL_AVAILABLE=False, ENV_VARS={})(app)
    app.favorites_manager.teardown.assert_called_once_with()


def test_the_dock_takes_the_export_options_of_the_project_bound():
    """2026-12-24: it kept those of the project before, and wrote them under the next one."""
    exporting, dock = {"HAS_STYLES_TO_EXPORT": True}, MagicMock()
    manager = MagicMock(db_file_path=None, project_uuid="next")
    manager.initialize_database.side_effect = lambda config_data, **_: (
        True, dict(config_data, CURRENT_PROJECT={"EXPORTING": exporting}))
    app = SimpleNamespace(PROJECT=MagicMock(), _database_manager=manager, dockwidget=dock, CONFIG_DATA={"APP": {}},
                          _follow_saved_before=lambda: None, _follow_backup=lambda: None)
    app.PROJECT.absoluteFilePath.return_value = "/work/next.qgz"
    _method("init_filterMate_db", os=__import__("os"), ENV_VARS={"CONFIG_JSON_PATH": "x"},
            _get_option_value=lambda value, default: default)(app)
    dock.take_export_options.assert_called_once_with(exporting)
    assert dock.take_export_options.call_args[0][0] is exporting


def test_a_project_closed_leaves_no_export_line_to_the_next():
    """The database of the next one may not open: the folder of the project before was ticked in it."""
    dock = MagicMock()
    app = SimpleNamespace(project_uuid="before", _database_manager=None, dockwidget=dock)
    _method("unbind_project")(app)
    dock.take_export_options.assert_called_once_with(None)


def _file(name, folder="/work", on_disk=True):
    found = SimpleNamespace(name=name, identity=(name, folder), file_name=f"{folder}/{name}" if name else "",
                            on_disk=on_disk, stamp=1)
    found.written_since = lambda stamp: name.endswith(".qgs") or found.stamp != stamp  # ProjectFile
    return found


class TestSavedInAnotherFile:
    """2026-12-24: after « Save as », the app stayed bound to the first file until the project was opened again."""

    A, B, CLOSED = _file("a.qgz"), _file("b.qgz"), _file("", "", False)
    COPIED = [("database", B, {"of": "dock"}, ["f1"]), ("answers", "/work/a.qgz", "/work/b.qgz", ""),
              ("splitter", A, B, None),
              ("favorites", "/db", "copy", ["f1"]), ("export",)]

    def _app(self, on_disk=("/work/b.qgz",), followed="copied"):
        order, later = [], []
        manager = SimpleNamespace(bound_file=self.A, project_uuid="first", file=self.B, backed_up=None, forgotten=(),
                                  follow_backup=lambda _ids: [])
        manager.project_file, manager.know_backup = lambda: manager.file, lambda: manager.noted.append(manager.file)
        manager.noted = []

        def follow(saved, config_data, favorite_ids, times):
            order.append(("database", saved, config_data, favorite_ids))
            manager.times = times
            if followed:
                manager.bound_file = saved
            if followed == "copied":
                manager.project_uuid = "copy"
            return followed

        manager.follow_saved_file = follow
        app = SimpleNamespace(
            _database_manager=manager, project_uuid="first", db_file_path="/db", CONFIG_DATA={"of": "app"},
            _saved_file=None, _saved_since={}, _wrote={}, level=0, said=[],
            PROJECT=SimpleNamespace(error=lambda: app.error), error="", running=[],
            dockwidget=SimpleNamespace(CONFIG_DATA={"of": "dock"}, take_export_options=lambda _options: None,
                                       manage_output_name=lambda: order.append(("export",)),
                                       _fm_sections=SimpleNamespace(room=SimpleNamespace(
                                           follow_saved_file=lambda *a: order.append(("splitter", *a))))),
            favorites_manager=SimpleNamespace(follow_saved_file=lambda *a: order.append(("favorites", *a)),
                                              file_favorite_ids=lambda: ["f1"]),
            _layer_settings_question=SimpleNamespace(follow_saved_file=lambda *a: order.append(("answers", *a))))
        app._task_running = lambda *names: bool(set(names) & set(app.running))
        path = SimpleNamespace(exists=lambda file: file in on_disk)
        timer = SimpleNamespace(singleShot=lambda delay, slot: later.append((delay, slot)))
        level = {"loop_level": lambda: app.level}  # the boxes open
        for name, namespace in (("_on_project_saved", dict(level)), ("_saved_elsewhere", {}), ("unbind_project", {}),
                                ("_on_project_named", {}),
                                ("_follow_later", {"weakref": SimpleNamespace(ref=lambda found: lambda: found),
                                                   "QTimer": timer, **level}),
                                ("_follow_saved_file", {}), ("_follow_in_database", {}),
                                ("_say_forgotten", {"QCoreApplication": SimpleNamespace(translate=lambda _c, text: text),
                                                    "show_warning": lambda text: app.said.append(text)}),
                                ("_follow_saved_before", {}), ("_follow_backup", {}),
                                ("_start_with_what_is_kept", {}), ("_saved_file_written", {"os": SimpleNamespace(path=path)}),
                                ("init_filterMate_db", {"os": os, "ENV_VARS": {"CONFIG_JSON_PATH": "x"},
                                                        "_get_option_value": lambda _value, default: default}),
                                ("cleanup", {"HEXAGONAL_AVAILABLE": False, "POSTGRESQL_AVAILABLE": False})):
            method = _method(name, **namespace)
            setattr(app, name, lambda *a, _method=method, **k: _method(app, *a, **k))
        app.order, app.later = order, later
        return app

    def _turn(self, app):
        """The next turn of the event loop: the delays asked."""
        slots, app.later[:] = list(app.later), []
        for _delay, slot in slots:
            slot()
        return [delay for delay, _slot in slots]

    def test_what_went_with_a_project_written_over_is_said_once(self):
        """2026-12-28: QGIS keeps no backup of a .qgz, its settings and its favorites went without a word."""
        app = self._app()
        app._on_project_saved()
        self._turn(app)
        assert app.said == []  # nothing was kept of the file
        app = self._app()
        app._database_manager.forgotten = ("b.qgz",)
        app._on_project_saved()
        self._turn(app)
        assert app.said == ["Another project was saved over b.qgz: the FilterMate settings and favorites of the project "
                            "it held are gone."] and app._database_manager.forgotten == ()
        app._say_forgotten()
        assert len(app.said) == 1

    def test_the_copy_is_bound_with_its_favorites_and_its_answers(self):
        app = self._app()
        app._on_project_saved()
        assert app.order == []  # a .qgz is not on the disk yet
        assert self._turn(app) == [0] and app.order == self.COPIED
        assert app.project_uuid == "copy" and app._saved_file is None and app.later == []

    def test_the_project_written_over_goes_to_the_backup_with_its_answers_and_its_places(self):
        app = self._app()
        app._database_manager.backed_up = backup = _file("b.qgs~")
        app._on_project_saved()
        self._turn(app)
        assert app.order[1:3] == [("answers", "/work/a.qgz", "/work/b.qgz", "/work/b.qgs~"),
                                  ("splitter", self.A, self.B, backup)]

    def test_a_first_save_keeps_the_project_bound(self):
        app = self._app(followed="named")
        app._database_manager.bound_file = _file("", "", False)
        app._on_project_saved()
        self._turn(app)
        assert [step[0] for step in app.order] == ["database", "answers", "splitter", "export"]
        assert app.project_uuid == "first"

    def test_a_database_that_refuses_leaves_the_first_file_bound(self):
        app = self._app(followed="")
        app._on_project_saved()
        self._turn(app)
        assert [step[0] for step in app.order] == ["database"] and app.project_uuid == "first"

    def test_a_save_in_the_same_file_does_nothing(self):
        app = self._app()
        app._database_manager.file = self.A
        app._on_project_saved()
        assert app.later == [] and app._saved_file is None and app._database_manager.noted == [self.A]

    def test_how_many_times_qgis_wrote_it_is_told_until_the_project_is_followed(self):
        """Saved twice before it is, the backup of the file has it too: it is not the project written over."""
        app = self._app(on_disk=("/work/b.qgs", "/work/c.qgs"), followed="")
        manager = app._database_manager
        for name in ("b.qgs", "b.qgs", "c.qgs", "b.qgs"):
            manager.file = _file(name)
            app._on_project_saved()
        app._follow_saved_file()
        assert manager.times == 3  # refused: they are kept
        app._on_project_saved()
        manager.follow_saved_file = lambda *given: setattr(manager, "times", given[3]) or "copied"
        app._follow_saved_file()
        assert manager.times == 4 and app._wrote == {_file("c.qgs").identity: 1}
        app.unbind_project()
        assert app._wrote == {} and manager.noted == []

    @pytest.mark.parametrize("on_disk, error", [((), ""), (("/work/b.qgz",), "Unable to save")])
    def test_a_file_qgis_could_not_write_is_not_followed(self, on_disk, error):
        """Measured: QGIS says projectSaved before the archive of a .qgz is written, and when it cannot be; the file
        may be there, the one that was to be written over. Its rows would have gone."""
        app = self._app(on_disk=on_disk)
        app._on_project_saved()
        app.error, app.running = error, ["filter"]  # said at once, whatever runs
        self._turn(app)
        assert app.order == [] and app.project_uuid == "first" and app._saved_file is None and app.later == []

    def test_a_project_written_aside_and_named_back_is_not_followed(self):
        app = self._app()
        app._on_project_saved()
        app._database_manager.file = self.A
        self._turn(app)
        assert app.order == []

    def _aside(self, app, name="aside.qgz", back=None, error=""):
        """An extension, as QGIS says the project saved: it writes a file aside, and names the project back."""
        manager = app._database_manager
        back = back or manager.file
        manager.file = _file(name, "/tmp")
        app._on_project_named()
        app._on_project_saved()
        manager.file, app.error = back, error
        app._on_project_named()

    @pytest.mark.parametrize("closed", (False, True))
    @pytest.mark.parametrize("told_first", (False, True))
    def test_a_file_written_aside_does_not_take_the_place_of_the_copy(self, told_first, closed):
        """26/12/2026: told after FilterMate, the extension left it on the first file."""
        app = self._app()
        if told_first:
            self._aside(app)
        app._on_project_saved()
        if not told_first:
            self._aside(app)
        if closed:
            app._database_manager.file = self.CLOSED
            app._on_project_named()
            app.unbind_project()
        self._turn(app)
        assert app.order == self.COPIED[:3 if closed else None]
        assert app._saved_file is None and app._saved_since == {} and self._turn(app) == []

    @pytest.mark.parametrize("told_first", (False, True))
    @pytest.mark.parametrize("closed", (False, True))
    def test_nor_the_one_of_the_project_saved_in_place(self, told_first, closed):
        """Closed at once, the file aside had a row, and what was kept under its name was gone."""
        app = self._app(on_disk=("/work/b.qgz", "/tmp/aside.qgz"))
        app._database_manager.file = self.A
        if told_first:
            self._aside(app)
        app._on_project_saved()
        if not told_first:
            self._aside(app)
        if closed:
            app._database_manager.file = self.CLOSED
            app._on_project_named()
            app.unbind_project()
        self._turn(app)
        assert app.order == [] and app._saved_file is None and app._saved_since == {}

    def test_saved_in_place_since_nothing_is_left_to_follow(self):
        app = self._app()
        app.running = ["filter"]
        app._on_project_saved()
        app._database_manager.file = self.A
        app._on_project_saved()
        assert app._saved_file is None and app._saved_since == {}

    def test_a_first_save_closed_at_once_is_followed(self):
        """QGIS says the name of the project it closes, as empty as the one of the project bound."""
        app = self._app(followed="named")
        app._database_manager.bound_file = self.CLOSED
        app._on_project_saved()
        app._database_manager.file = self.CLOSED
        app._on_project_named()
        app.unbind_project()
        assert [step[0] for step in app.order] == ["database", "answers", "splitter"]

    def test_named_back_in_other_words_it_is_the_same_file(self):
        app = self._app()
        app._on_project_saved()
        same = _file("b.qgz")
        same.file_name = "./b.qgz"
        self._aside(app, back=same)
        self._turn(app)
        assert app.order == self.COPIED

    @pytest.mark.parametrize("aside", (False, True))
    def test_the_box_of_another_extension_is_waited_for(self, aside):
        """Opened as QGIS says the project saved: the event loop turns before a .qgz is on the disk."""
        on_disk = []
        app = self._app(on_disk=on_disk)
        app._on_project_saved()
        if aside:
            self._aside(app, error="Unable to save")
        app.level = 1
        assert self._turn(app) == ([0, 0] if aside else [0]) and app.order == []
        assert 200 in self._turn(app) and app.order == []
        app.level, app.error = 0, ""
        on_disk.append("/work/b.qgz")
        self._turn(app)
        assert app.order == self.COPIED
        self._turn(app)
        assert app.order == self.COPIED and app.later == []

    @pytest.mark.parametrize("name, written, follows", (
        ("b.qgz", True, True), ("b.qgz", False, False), ("b.qgs", False, True)))  # a .qgs is said saved once it is
    def test_the_error_of_a_file_written_aside_is_not_the_one_of_the_copy(self, name, written, follows):
        app = self._app(on_disk=(f"/work/{name}",))
        app._database_manager.file = saved = _file(name)
        app._on_project_saved()
        self._aside(app, error="Unable to save")
        saved.stamp += written
        self._turn(app)
        assert [step[1] for step in app.order if step[0] == "database"] == ([saved] if follows else [])

    def test_a_project_stored_in_a_database_is_no_file_to_look_for(self):
        app = self._app(on_disk=())
        app._database_manager.file = _file("town", "postgresql:?project=town", False)
        app._on_project_saved()
        self._turn(app)
        assert app.project_uuid == "copy"

    @pytest.mark.parametrize("task", ("filter", "unfilter", "reset", "add_layers", "remove_layers"))
    def test_a_task_running_is_waited_for(self, task):
        """It writes the settings of its layers under the id it was started with."""
        app = self._app()
        app._on_project_saved()
        app.running = [task]
        assert self._turn(app) == [0] and self._turn(app) == [200] and app.order == []
        app.running = ["export"]
        self._turn(app)
        assert app.order == self.COPIED and app.later == []

    def test_saved_twice_while_a_task_runs_only_the_last_file_is_followed(self):
        app = self._app(on_disk=("/work/b.qgz", "/work/c.qgz"))
        app.running = ["filter"]
        app._on_project_saved()
        self._turn(app)
        app._database_manager.file = last = _file("c.qgz")
        app._on_project_saved()
        app.running = []
        self._turn(app)
        assert [step[1] for step in app.order if step[0] == "database"] == [last]

    @pytest.mark.parametrize("running", ([], ["filter"]))
    def test_closed_at_once_the_database_follows_first(self, running):
        """« Save as » asked while QGIS closes the project: the next turn of the event loop is too late."""
        app = self._app()
        app._on_project_saved()
        app._database_manager.file, app.running = self.CLOSED, running  # QgsProject.cleared: it has no file any more
        app.unbind_project()
        assert app.order == self.COPIED[:3] and app.project_uuid is None
        self._turn(app)
        assert len(app.order) == 3

    @pytest.mark.parametrize("file, follows", [(B, True), (A, False)])
    def test_bound_again_at_once_the_database_follows_first(self, file, follows):
        """F5 while a task runs: the copy was bound to a new row, empty, and nothing followed it any more."""
        app = self._app()
        app.running = ["filter"]
        app._on_project_saved()
        manager = app._database_manager
        manager.file, manager.initialize_database = file, lambda config_data, **_: (False, app.order.append("bound"))
        app.PROJECT.absoluteFilePath = app.PROJECT.absolutePath = lambda: "/work"
        app.init_filterMate_db()  # written aside and named back, it is still the first file
        assert app.order == [*(self.COPIED[:3] if follows else []), "bound"] and app._saved_file is None

    def test_unloaded_at_once_the_database_follows_first(self):
        app = self._app()
        app._on_project_saved()
        app._disconnect_all_signals = app._stop_pending_layer_additions = app._safe_cancel_all_tasks = lambda: None
        app._get_layer_lifecycle_service, app.PROJECT_LAYERS, app.project_datasources = lambda: None, {}, {}
        app._get_task_management_service = lambda: None
        app.favorites_manager.teardown = app._layer_settings_question.teardown = lambda: None
        app.cleanup()
        assert app.order == self.COPIED[:3]
        self._turn(app)
        assert len(app.order) == 3

    def test_nothing_bound_nothing_followed(self):
        app = self._app()
        app.project_uuid = None
        app._on_project_saved()
        assert app.later == []
        app.project_uuid, app._unloading = "first", True
        app._on_project_saved()
        assert app.later == []

    def test_an_error_is_logged_not_raised(self):
        app = self._app()
        app.favorites_manager.follow_saved_file = MagicMock(side_effect=RuntimeError("locked"))
        app._layer_settings_question.follow_saved_file = MagicMock(side_effect=RuntimeError("locked"))
        app._on_project_saved()
        self._turn(app)
        app.favorites_manager.follow_saved_file.assert_called_once()
        assert app.project_uuid == "copy" and ("splitter", self.A, self.B, None) in app.order  # as the database

    @pytest.mark.parametrize("dock", (None, SimpleNamespace(CONFIG_DATA={}, manage_output_name=lambda: None)))
    def test_without_a_panel_or_without_its_sections(self, dock):
        app = self._app()
        app.dockwidget = dock
        app._on_project_saved()
        self._turn(app)
        assert app.project_uuid == "copy"

    def test_whether_the_project_was_saved_elsewhere(self):
        app = self._app()
        assert app._saved_elsewhere() is True
        app._database_manager.file = self.A
        assert app._saved_elsewhere() is False
        app._database_manager.file, app._database_manager.bound_file = self.B, self.CLOSED  # a first save
        assert app._saved_elsewhere() is False
        app._database_manager.bound_file = None
        assert app._saved_elsewhere() is False
        app._database_manager = None
        assert app._saved_elsewhere() is False


class TestSavedBeforeFilterMateIsOpened:
    """2026-12-25: a copy made by « Save as » before FilterMate was opened was a project never seen."""

    A, B = _file("a.qgz"), _file("b.qgz")

    def _app(self, monkeypatch, followed=None):
        order = []
        package = ModuleType("fm_saved_before_test")
        package.__path__ = []
        room = ModuleType("fm_saved_before_test.ui.layout.stack_room")
        room.copy_places = lambda files: order.append(("splitter", files))
        for name in ("ui", "ui.layout"):
            holder = ModuleType(f"fm_saved_before_test.{name}")
            holder.__path__ = []
            monkeypatch.setitem(sys.modules, holder.__name__, holder)
        monkeypatch.setitem(sys.modules, package.__name__, package)
        monkeypatch.setitem(sys.modules, room.__name__, room)
        copies, pairs = ["the copies"], [(self.A, self.B), (self.B, self.A)]
        manager = SimpleNamespace(follow_saved_before=lambda *a: order.append(("database", *a)) or (
            pairs if followed is None else pairs[:followed]),
            follow_backup=lambda *a: order.append(("backup", *a)) or pairs[:1 if followed is None else followed])
        question = SimpleNamespace(follow_saved_files=lambda files: order.append(("answers", files)))
        app = SimpleNamespace(
            _database_manager=manager, saved_before=copies, order=order, _layer_settings_question_service=lambda: question,
            _say_forgotten=lambda: None,
            dockwidget=None,
            favorites_manager=SimpleNamespace(file_favorite_ids=lambda: ["f1"]))
        names = {"__package__": package.__name__, "__name__": package.__name__ + ".app"}
        app._start_with_what_is_kept = lambda follow: _method("_start_with_what_is_kept", **names)(app, follow)
        app.follow = lambda: _method("_follow_saved_before")(app)
        app.follow_backup = lambda: _method("_follow_backup")(app)
        return app

    def test_the_copies_have_what_is_kept_of_their_first_files_once(self, monkeypatch):
        app = self._app(monkeypatch)
        copies = app.saved_before
        app.follow()
        assert app.order == [
            ("database", copies, ["f1"]),
            ("answers", [("/work/a.qgz", "/work/b.qgz"), ("/work/b.qgz", "/work/a.qgz")]),
            ("splitter", [(self.A, self.B), (self.B, self.A)])]
        assert app.saved_before is None  # the app follows what is saved from now on
        app.follow()
        assert len(app.order) == 3

    def test_what_the_database_leaves_is_left(self, monkeypatch):
        """Opened since in another window, put back by the user…: its answers and its places are its own too."""
        app = self._app(monkeypatch, followed=1)
        app.follow()
        assert app.order[1:] == [("answers", [("/work/a.qgz", "/work/b.qgz")]), ("splitter", [(self.A, self.B)])]
        app = self._app(monkeypatch, followed=0)
        app.follow()
        assert [step[0] for step in app.order] == ["database"]

    def test_the_backup_of_a_file_has_what_is_kept_of_it(self, monkeypatch):
        """26/12/2026: opened by hand it was a project never seen. The panel is there: the places it read are not those
        of the backup any more."""
        app = self._app(monkeypatch)
        app.dockwidget = SimpleNamespace(_fm_sections=SimpleNamespace(room=SimpleNamespace(
            read_again=lambda: app.order.append(("read again",)))))
        app.follow_backup()
        assert app.order == [("backup", ["f1"]), ("answers", [("/work/a.qgz", "/work/b.qgz")]),
                             ("splitter", [(self.A, self.B)]), ("read again",)]
        app = self._app(monkeypatch, followed=0)
        app.follow_backup()
        assert app.order == [("backup", ["f1"])]
        app._database_manager = None
        app.follow_backup()
        assert len(app.order) == 1

    @pytest.mark.parametrize("copies", (None, []))
    def test_nothing_saved_before(self, monkeypatch, copies):
        app = self._app(monkeypatch)
        app.saved_before = copies
        app.follow()
        assert app.order == []

    def test_it_follows_before_the_project_is_bound(self):
        order, manager = [], MagicMock()
        manager.initialize_database.side_effect = lambda config_data, **_: (False, order.append("bound"))
        app = SimpleNamespace(PROJECT=MagicMock(), _database_manager=manager, CONFIG_DATA={"APP": {}},
                              _follow_saved_before=lambda: order.append("followed"),
                              _follow_backup=lambda: order.append("backup"))
        app.PROJECT.absoluteFilePath.return_value = "/work/b.qgz"
        _method("init_filterMate_db", os=os, ENV_VARS={"CONFIG_JSON_PATH": "x"},
                _get_option_value=lambda _value, default: default)(app)
        assert order == ["followed", "backup", "bound"]

    def test_an_error_does_not_stop_the_opening(self, monkeypatch):
        app = self._app(monkeypatch)
        app.favorites_manager.file_favorite_ids = MagicMock(side_effect=RuntimeError("no project"))
        app.follow()
        assert app.order == [] and app.saved_before is None


@pytest.mark.parametrize("saved, name", [
    (_file("town v1.2.qgz"), "export_town v1.2"), (_file("", "", False), "export"),
    (_file('Plan: a/b "2"', "postgresql://host?project=x", False), "export_Plan_ a_b _2_")])
def test_the_name_export_offers_is_the_one_of_the_project(saved, name):
    """2026-12-24: its whole path was in it: « export_/work/town ». A project of a database may have a name no file
    can have."""
    dock_file = _APP.with_name("filter_mate_dockwidget.py")
    method = next(node for node in ast.walk(ast.parse(dock_file.read_text(encoding="utf-8")))
                  if isinstance(node, ast.FunctionDef) and node.name == "manage_output_name")
    namespace = {"os": os, "re": re, "project_file": lambda _project: saved}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(dock_file), "exec"), namespace)
    dock = SimpleNamespace(PROJECT=SimpleNamespace(homePath=lambda: "/work"))
    namespace["manage_output_name"](dock)
    assert (dock.current_project_path, dock.output_name) == ("/work", name)
