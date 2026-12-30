"""What the user asked for and what is refused is read in the message bar of QGIS at the default level of messages.

30/12/2026: ``show_info`` pushes nothing at that level (``MESSAGE_CATEGORIES['info']['normal']`` is False), and
refusals (« Finish editing the layout to... »), results (« Undone: ... », « New layer ... ») went through it: written,
translated, never seen. The tests replaced ``show_info`` with a spy, which hears what the bar does not get. Here the
real ``infrastructure.feedback`` and the real ``should_show_message`` stand between the caller and the bar.
"""
import ast
import importlib
import sys
import types
from unittest.mock import MagicMock

import pytest

from . import test_module_tab_qt as support, test_panel_duo_actions_qt as duo_support
from .test_module_tab_qt import _APP, PKG, ROOT

real_qt, host, passes, layout_editor = support.real_qt, support.host, support.passes, support.layout_editor
duo = duo_support.duo
pytestmark = pytest.mark.unit

FEEDBACK, LEVELS = PKG + ".infrastructure.feedback", PKG + ".config.feedback_config"


@pytest.fixture
def bar(monkeypatch):
    """What the message bar of QGIS was given, ``(level, title, text)``, at the default level of messages."""
    feedback, levels = importlib.import_module(FEEDBACK), importlib.import_module(LEVELS)
    assert feedback.should_show_message is levels.should_show_message  # not the fallback, that shows everything
    assert levels.get_feedback_level() is levels.FeedbackLevel.NORMAL  # what the plugin starts with
    said = []
    shown = types.SimpleNamespace(**{
        "push" + level: lambda title, text, level=level.lower(): said.append((level, title, text))
        for level in ("Info", "Success", "Warning", "Critical")})
    monkeypatch.setitem(sys.modules, "qgis.utils", types.SimpleNamespace(
        iface=types.SimpleNamespace(messageBar=lambda: shown)))
    return said


def _of(path, owner, names, **globals_):
    """An object with the methods ``names`` of the class ``owner`` of ``path`` (None: functions of the module), as they
    are written there, the real feedback behind their relative imports."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    body = tree.body if owner is None else next(
        node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == owner).body
    wanted = [node for node in body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert {node.name for node in wanted} == set(names)
    feedback = importlib.import_module(FEEDBACK)
    namespace = {"logger": MagicMock(), "_tr": str, "_agent_tr": str,
                 "__package__": ".".join([PKG, *path.split("/")[:-1]]),
                 **{name: getattr(feedback, name) for name in ("show_info", "show_success", "show_warning")}, **globals_}
    for node in wanted:
        node.decorator_list, node.returns = [], None
        for arg in node.args.args:
            arg.annotation = None
    exec(compile(ast.Module(body=wanted, type_ignores=[]), path, "exec"), namespace)
    if owner is None:
        return types.SimpleNamespace(**{name: namespace[name] for name in names})
    made = types.SimpleNamespace(tr=str, _tr=str)
    static = {node.name for node in wanted if not node.args.args or node.args.args[0].arg != "self"}
    for name in names:
        setattr(made, name, namespace[name] if name in static else types.MethodType(namespace[name], made))
    return made


def test_show_info_is_for_the_verbose_level_only(bar, monkeypatch):
    """Why nothing the user waits for may go through it; the day it shows at the default level, this file may go."""
    feedback, levels = importlib.import_module(FEEDBACK), importlib.import_module(LEVELS)
    feedback.show_info("Reading")
    assert bar == []
    feedback.show_success("Done")
    feedback.show_warning("Refused")
    assert bar == [("success", "FilterMate", "Done"), ("warning", "FilterMate", "Refused")]
    monkeypatch.setattr(levels, "_current_level", levels.FeedbackLevel.VERBOSE)
    feedback.show_info("Reading")
    assert bar[2:] == [("info", "FilterMate", "Reading")]


# --- refusals -------------------------------------------------------------------------------------------------------

def test_the_chain_and_the_tabs_say_why_they_wait_for_the_layout_session(bar):
    view = _of("ui/layout/duo_view.py", "DuoView", ("pull", "_apart_asked", "_waits", "_editing", "_say_editing"),
               QToolTip=MagicMock(), QPoint=MagicMock())
    view.chain = types.SimpleNamespace(isVisible=lambda: False)
    view._sections = types.SimpleNamespace(_dock=types.SimpleNamespace(_fm_layout_editor=types.SimpleNamespace(
        editing=True, edited_duo=lambda: ("module_a", "module_b"))))
    refused = ("warning", "FilterMate", "Finish editing the layout to link or part the panels.")
    view.pull(True)
    view._apart_asked(True)
    assert bar == [refused, refused]
    assert view._waits("module_a") is True
    assert bar[2:] == [("warning", "FilterMate", "Finish editing the layout to move the tabs.")]


def test_a_chip_dragged_during_the_layout_session_says_why_it_stays(bar, monkeypatch):
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", types.SimpleNamespace(
        QCoreApplication=types.SimpleNamespace(translate=lambda _context, text: text)))
    panels = _of("ui/layout/section_panels.py", "SectionPanels", ("_waits",))
    panels._dock = types.SimpleNamespace(_fm_layout_editor=types.SimpleNamespace(edited_duo=lambda: ("module_a",)))
    assert panels._waits("module_a") is True
    assert bar == [("warning", "FilterMate", "Finish editing the layout to move the tabs.")]


def test_unfilter_with_nothing_filtered_says_so(bar):
    said = _of("ui/controllers/unfilter_menu_controller.py", None, ("_say",))
    mode = types.SimpleNamespace(NONE="none", ACTIVE="active")
    menu = _of("ui/controllers/unfilter_menu_controller.py", "UnfilterMenuController", ("handle_click", "show_menu"),
               UnfilterMode=mode, _say=said._say, decide=lambda *_args, **_more: mode.NONE)
    menu._decision, menu._rows = lambda _panels: (mode.NONE, [], []), list
    menu._panels_hold, menu.refresh_enabled = lambda _panels: False, lambda: None
    assert menu.handle_click() is True
    menu.show_menu()
    assert bar == [("warning", "FilterMate", "No active filter")] * 2


def test_compare_says_what_it_did_and_what_it_cannot(bar):
    compare = _of("ui/controllers/compare_controller.py", "CompareController", ("pin", "start", "_say"),
                  map_state=lambda _canvas: types.SimpleNamespace(taken_at=0), _clock=lambda _at: "12:00")
    compare._canvas, compare.pin_state, compare._set_checked = lambda: None, lambda _state: None, lambda _on: None
    compare.pin()
    assert compare.start() == 0
    assert bar == [("success", "FilterMate", "Map pinned at 12:00: Compare shows it left of the line."),
                   ("warning", "FilterMate", "Nothing to compare: no filter to undo here.")]


def test_a_project_saved_over_another_says_what_went_with_it(bar):
    app = _of("filter_mate_app.py", "FilterMateApp", ("_say_forgotten",),
              QCoreApplication=types.SimpleNamespace(translate=lambda _context, text: text))
    app._database_manager = types.SimpleNamespace(forgotten=("roads.qgz",))
    app._say_forgotten()
    assert [(level, "saved over roads.qgz" in text) for level, _title, text in bar] == [("warning", True)]


# --- results asked for ----------------------------------------------------------------------------------------------

def test_undo_and_redo_of_a_panel_out_of_view_say_what_they_took(duo, bar, monkeypatch):
    run = duo.ctrl.run

    def done(*args, **options):
        result = run(*args, **options)
        result.done = {"L": "Roads"}
        return result
    monkeypatch.setattr(duo.ctrl, "run", done)
    monkeypatch.setattr(duo.ctrl._duos, "_seen", lambda _name: False)
    duo.history.add("m1")
    duo.ctrl.act("m2", "undo")
    duo.ctrl.act("m2", "redo")
    assert bar == [("success", "FilterMate", "Undone: step of m1"), ("success", "FilterMate", "Done again: step of m1")]
    monkeypatch.setattr(duo.ctrl._duos, "_seen", lambda _name: True)
    duo.ctrl.act("m2", "undo")
    assert len(bar) == 2  # the panel in view says it itself


@pytest.mark.parametrize("kept, level", [(0, "success"), (1, "warning")])
def test_the_dashboard_of_a_project_of_5_1_says_which_panel_it_is_now(host, bar, monkeypatch, kept, level):
    _ctrl, _state, project, _converted, said = support.dashboard_conversion(host, monkeypatch, kept=kept, spy=False)
    project.readProject.emit()
    _APP.processEvents()
    ((shown, title, text),) = bar
    assert (shown, title) == (level, "FilterMate") and said[-1] == ("dirty", True)
    assert text.startswith("The dashboard of this project is now the panel “Communes”.")
    assert ("their layer is unavailable" in text) is bool(kept)


def test_a_session_ended_by_another_one_says_its_changes_are_kept(layout_editor, bar):
    editor = layout_editor[0]
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    assert editor.begin_panel("module_m1")
    assert bar == [("success", "FilterMate", "Editing of FILTERING ended: its changes are kept.")]


def test_a_choice_written_to_a_layer_says_which(bar):
    actions = _of("ui/controllers/panel_actions.py", "PanelActions", ("write",), QgsFeatureRequest=MagicMock(),
                  MOST_WRITTEN=10)
    copy = MagicMock(**{"name.return_value": "Roads, choice", "featureCount.return_value": 2})
    roads = MagicMock(**{"selectedFeatureIds.return_value": [1, 2], "materialize.return_value": copy})
    actions._pixels = actions.pictures = lambda _panel: []
    actions.layers, actions._written = lambda _panel: [roads], lambda _panel, layers: layers
    actions._add = lambda _copy, _source: None
    assert actions.write("m1") == [copy]
    assert bar == [("success", "FilterMate", "New layer “Roads, choice”: 2 features.")]


def test_the_history_panel_says_what_it_put_back(bar):
    history = _of("ui/controllers/history_controller.py", "HistoryController", ("_say",))
    history._say("Undone: Unfilter")
    history._say("Nothing to redo.", warning=True)
    assert bar == [("success", "FilterMate", "Undone: Unfilter"), ("warning", "FilterMate", "Nothing to redo.")]


def _raster(names):
    path = "ui/controllers/coverage_mode_controller.py"
    module = _of(path, None, ("_feedback", "_say_started"))
    controller = _of(path, "CoverageModeController", names, _feedback=module._feedback)
    for name in ("_refresh_canvas", "_refresh_counts", "update_undo_redo_buttons", "_schedule_cache_tidy", "_map_layer"):
        setattr(controller, name, lambda *_args: None)
    controller.service, controller._active_layer = types.SimpleNamespace(last_skipped=[]), None
    return module, controller


def test_the_filter_of_a_raster_says_its_result_and_not_its_start(bar):
    module, controller = _raster(("_after_run",))
    module._say_started("FilterMate: filtering from 'Height'…")
    assert bar == []
    controller._after_run(None, [], "Raster filtered: 0 to 5")
    controller._after_run(None, [], "1 target(s) filtered — 1 failed", warning=True)
    assert [level for level, _title, _text in bar] == ["success", "warning"]


def test_rasters_put_back_are_counted_and_those_of_a_vector_source_only_when_there_are_some(bar):
    _module, controller = _raster(("_finish_restore",))
    controller._finish_restore(["r1"])
    controller._finish_restore([])  # asked for on the raster itself: nothing to put back
    assert bar == [("success", "FilterMate", "1 layer(s) restored"), ("warning", "FilterMate", "0 layer(s) restored")]
    controller._finish_restore([], asked=False)  # the targets of a vector source, never filtered
    assert len(bar) == 2
    controller.service.last_skipped = ["Height"]
    controller._finish_restore([])
    assert bar[2:] == [("warning", "FilterMate", "Changed since, left as is: Height")]


@pytest.mark.parametrize("enabled, word", [(True, "enabled"), (False, "disabled")])
def test_an_option_says_that_it_went_off_as_it_says_that_it_went_on(bar, enabled, word):
    manager = _of("ui/managers/optimization_manager.py", "OptimizationManager", ("toggle_optimization_enabled",))
    manager.dockwidget = types.SimpleNamespace(tr=str, _backend_ctrl=types.SimpleNamespace(
        toggle_optimization_enabled=lambda: enabled))
    manager.toggle_optimization_enabled()
    assert bar == [("success", "FilterMate", f"Auto-optimization {word}")]


# --- what stays quiet -----------------------------------------------------------------------------------------------

QUIET = {
    "adapters/filter_result_handler.py": {"_show_task_completion_message"},  # the counts, behind their own level too
    "core/services/app_initializer.py": {"_initialize_first_run"},  # an empty project: the dock says it
    "filter_mate_app.py": {"_show_task_completion_message"},  # the counts, behind their own level too
    "filter_mate_dockwidget.py": {"_cleanup_postgresql_schema_if_empty",  # the user has just said No
                                  "_on_qgis_theme_changed"},  # seen by itself
    "ui/controllers/backend_controller.py": {"run_global_cleanup_with_confirmation"},  # the user has just said No
    "ui/controllers/coverage_mode_controller.py": {"_say_started"},  # a start: its end is said
    "ui/controllers/favorites_controller.py": {"_show_info"},
    "ui/controllers/stream_copy_actions.py": {"_feedback", "copy"},  # a start: its end is said
}


def test_nothing_else_goes_through_show_info():
    """Each function above was read on 30/12/2026: it says a start, or what the user sees without it. One more? A
    refusal is a ``show_warning``, a result asked for a ``show_success``; else, add it with its reason."""
    found = {}
    folders = ("adapters", "config", "core", "extensions", "filtermate_core", "infrastructure", "processing", "ui")
    for path in [*ROOT.glob("*.py"), *(file for folder in folders for file in (ROOT / folder).rglob("*.py"))]:
        name, text = path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8")
        if "show_info" not in text or name == "infrastructure/feedback/__init__.py":
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
                    isinstance(part, ast.Name) and part.id == "show_info"
                    or isinstance(part, ast.Attribute) and part.attr == "show_info" for part in ast.walk(node)):
                found.setdefault(name, set()).add(node.name)
    assert found == QUIET
