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


class _Session:
    """What Compare draws: ``count`` layers, those of ``refused`` left out."""

    def __init__(self):
        self.active, self.refused, self.count = False, (), 0

    def start(self, before, _layers, keep=False, labels=None):
        self.active = keep or bool(self.count)
        return self.count

    def stop(self):
        self.active = False


@pytest.fixture
def compare():
    """The real comparison (its canvas, its session and what the history reads aside)."""
    project = types.SimpleNamespace(mapLayers=dict, mapLayer=lambda _id: None)
    made = _of("ui/controllers/compare_controller.py", "CompareController",
               ("start", "refresh", "unpin", "compare_pin", "_on_toggled", "_show", "_follow", "_fail", "_names",
                "_pinned_mode", "stop", "_say"),
               QgsProject=types.SimpleNamespace(instance=lambda: project), BeforeMap=_before)
    made.session, made.before = _Session(), _before()
    made._session = lambda _canvas: made.session
    made._pin = made._given = made._shown = None
    made._pin_auto, made._said, made._told = False, (), set()
    made._watch = types.SimpleNamespace(start=lambda _canvas: None, stop=lambda: None, dirty=True, reordered=False)
    made._follow_timer, made.pinChanged = MagicMock(), MagicMock()
    made._canvas, made.before_map, made._labels = MagicMock(), lambda: made.before, lambda _before: ("", "")
    made._sync_button = made._free_line = lambda: None
    made._set_checked = lambda _on: None
    return made


def _before(*missing, empty=True):
    return types.SimpleNamespace(missing=missing, unshown=(), empty=empty)


NO_FILTER = ("warning", "FilterMate", "Nothing to compare: no filter to undo here.")


def test_compare_answers_a_click_and_keeps_quiet_when_it_goes_on_by_itself(compare, bar):
    """Undo of the last filter with Compare on: « Undone: ... » is said already, the comparison ends without a word."""
    compare._on_toggled(True)
    assert bar == [NO_FILTER]
    compare.session.active = True
    compare.refresh()  # what Undo reads changed (undoRedoStateRequested)
    assert not compare.session.active and len(bar) == 1
    compare._pin, compare.session.active = object(), True
    compare.unpin()
    assert not compare.session.active and len(bar) == 1


def test_a_pin_that_follows_the_map_names_once_what_it_cannot_draw(compare, bar):
    compare._pin = object()
    unchanged = ("success", "FilterMate", "Nothing changed since the pin.")
    compare._on_toggled(True)
    assert bar == [unchanged]
    roads = ("warning", "FilterMate", "Not drawn as they were: Roads")
    for state in (_before("Roads", empty=False), _before(), _before("Roads", empty=False), _before()):
        compare.before = state
        compare._follow()  # at most every FOLLOW_DELAY_MS, as long as the map changes
    assert bar == [unchanged, roads]
    compare.before = _before("Roads", "Towns", empty=False)
    compare._follow()
    assert bar[2:] == [("warning", "FilterMate", "Not drawn as they were: Roads, Towns")]
    compare._on_toggled(True)  # asked again: said again
    assert len(bar) == 4


def test_a_pin_that_cannot_be_read_any_more_says_that_compare_stopped(compare, bar):
    compare._pin, compare.session.active = object(), True
    compare.before_map = lambda: 1 / 0
    compare._follow()
    assert bar == [("warning", "FilterMate", "Compare stopped: the map could not be read.")]
    assert not compare.session.active


def test_a_step_of_the_history_that_cannot_be_compared_or_pinned_says_so(bar, monkeypatch):
    history = _of("ui/controllers/history_controller.py", "HistoryController",
                  ("compare_agent_turn", "_compare_item", "pin_selected", "_say"), agent_item=lambda *_args: None,
                  map_before=lambda _items, _item: None, _short=str)
    history._compare = types.SimpleNamespace(compare_with=lambda _before, _labels: 0, named=())
    history.read, history.close_panel, history._canvas = list, lambda: None, lambda: 1 / 0
    history.panel, history._selected = types.SimpleNamespace(items=[]), lambda: types.SimpleNamespace(label="F1")
    monkeypatch.setitem(sys.modules, PKG + ".adapters.agent.turn_checkpoint", types.SimpleNamespace(HISTORY_KEY="k"))
    monkeypatch.setitem(sys.modules, PKG + ".adapters.qgis.compare_swipe", types.SimpleNamespace(map_state=str))
    nothing = ("warning", "FilterMate", "Nothing to compare: nothing this step changed can be drawn.")
    assert history.compare_agent_turn(0) == 0 and bar == [nothing]  # undone meanwhile
    assert history._compare_item([], types.SimpleNamespace(label="F1")) == 0 and bar == [nothing, nothing]
    assert history.pin_selected() is None and bar[2:] == [("warning", "FilterMate", "The map could not be pinned.")]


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


def _out_of_view(duo, monkeypatch, *seen, **result):
    """The panels out of view but ``seen``; Undo and Redo give ``result``, said under the rows as ``_apply_report``."""
    run = duo.ctrl.run

    def said(name, *args, **options):
        report = run(name, *args, **options)
        report.done, report.skipped = {"L": "Roads"}, {}
        for key, value in result.items():
            setattr(report, key, value)
        duo.ctrl.tab(name).set_status("Left as they are: Towns", bool(report.error or report.skipped))
        return report
    monkeypatch.setattr(duo.ctrl, "run", said)
    monkeypatch.setattr(duo.ctrl._duos, "_seen", lambda name: name in seen)
    title = next(module["title"] for module in duo.ctrl.modules() if module["id"] == "m1")
    return f"{title}: Left as they are: Towns"


def test_undo_of_a_panel_out_of_view_says_what_it_left_or_why_it_refused(duo, bar, monkeypatch):
    """The reason was under the rows of a panel nobody sees, and « Undone » in green over it (30/12/2026)."""
    left = _out_of_view(duo, monkeypatch, skipped={"Towns": "Changed since, left as is."})
    duo.history.add("m1")
    duo.ctrl.act("m2", "undo")
    assert bar == [("warning", "FilterMate", f"Undone: step of m1 · {left}")]


def test_a_refusal_of_a_panel_out_of_view_is_said_though_another_one_is_in_view(duo, bar, monkeypatch):
    left = _out_of_view(duo, monkeypatch, "m2", error="Save or discard layer edits first", done={})
    duo.history.add("m1")
    duo.ctrl.act("m2", "undo")
    assert bar == [("warning", "FilterMate", left)]
    monkeypatch.setattr(duo.ctrl._duos, "_seen", lambda _name: True)
    duo.ctrl.act("m2", "redo")
    assert len(bar) == 1  # under its rows


def test_a_panel_that_follows_the_undo_of_unfilter_says_what_it_left(duo, bar, monkeypatch):
    """What the click undid, the history says; what this panel left was said nowhere in view."""
    left = _out_of_view(duo, monkeypatch, skipped={"Towns": "Changed since, left as is."})
    marks = duo.ctrl.marks()
    duo.history.add("m1")
    duo.ctrl.together_since(marks, {"filtermate_unfilter": 99})
    assert [text for _id, text in duo.ctrl.take_with("filtermate_unfilter", 99, True)] == ["step of m1"]
    assert bar == [("warning", "FilterMate", left)]


def test_the_step_of_a_panel_undone_from_the_history_panel_is_said(duo, bar, monkeypatch):
    left = _out_of_view(duo, monkeypatch)
    duo.history.add("m1")
    assert duo.ctrl.undo_alone("m1").done == {"L": "Roads"}
    assert bar == [("success", "FilterMate", "Undone: step of m1")] and left
    duo.history.add("m1")
    monkeypatch.setattr(duo.ctrl, "working", lambda: True)
    assert duo.ctrl.undo_alone("m1") is None
    assert bar[1:] == [("warning", "FilterMate", "Wait for filtering to finish.")]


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
    controller = _of(path, "CoverageModeController", names, _feedback=module._feedback,
                     labelled=lambda label, text: f"{label}: {text}")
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


@pytest.mark.parametrize("asked", [True, False])
def test_a_raster_whose_source_does_not_open_any_more_is_not_called_restored(bar, asked, monkeypatch):
    """« 0 layer(s) restored » did not say that it is still filtered, nor why."""
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtCore", types.SimpleNamespace(
        QCoreApplication=types.SimpleNamespace(translate=lambda _context, text: text)))
    _module, controller = _raster(("_finish_restore",))
    controller._layer_name = lambda _layer: "Height"
    controller.service.last_failed = {"r1": "The saved source could not be opened"}
    controller._finish_restore([], asked=asked)
    assert bar == [("warning", "FilterMate", "Unfilter not done: Height: The saved source could not be opened")]
    assert controller.service.last_failed == {}  # said once


@pytest.mark.parametrize("enabled, word", [(True, "enabled"), (False, "disabled")])
def test_an_option_says_that_it_went_off_as_it_says_that_it_went_on(bar, enabled, word):
    manager = _of("ui/managers/optimization_manager.py", "OptimizationManager", ("toggle_optimization_enabled",))
    manager.dockwidget = types.SimpleNamespace(tr=str, _backend_ctrl=types.SimpleNamespace(
        toggle_optimization_enabled=lambda: enabled))
    manager.toggle_optimization_enabled()
    assert bar == [("success", "FilterMate", f"Auto-optimization {word}")]


# --- what stays quiet -----------------------------------------------------------------------------------------------

QUIET = {  # {file: {function: how many of its calls are a word of detail}}
    "adapters/filter_result_handler.py": {"_show_task_completion_message": 3},  # the counts, behind their own level too
    "core/services/app_initializer.py": {"_initialize_first_run": 1},  # an empty project: the dock says it
    "filter_mate_app.py": {"_show_task_completion_message": 2},  # the counts, behind their own level too
    "filter_mate_dockwidget.py": {"_cleanup_postgresql_schema_if_empty": 2,  # the user has just said No, twice asked
                                  "_on_qgis_theme_changed": 1},  # seen by itself
    "ui/controllers/backend_controller.py": {"run_global_cleanup_with_confirmation": 1},  # the user has just said No
    "ui/controllers/coverage_mode_controller.py": {"_say_started": 1},  # a start: its end is said
    "ui/controllers/favorites_controller.py": {"_show_info": 1},
    "ui/controllers/stream_copy_actions.py": {"_feedback": 0, "copy": 1},  # a start: its end is said
}


def _quiet(part):
    """Whether this call goes to the bar as a word of detail: ``show_info(...)``, or ``_say("info", ...)`` of a file
    that gives the level by its name."""
    if not isinstance(part, ast.Call):
        return False
    name = getattr(part.func, "id", getattr(part.func, "attr", ""))
    return name == "show_info" or name in ("_say", "say") and any(
        isinstance(arg, ast.Constant) and arg.value == "info" for arg in part.args)


def test_nothing_else_goes_through_show_info():
    """Each function above was read on 30/12/2026: it says a start, or what the user sees without it. One more, or one
    more call in one of them? A refusal is a ``show_warning``, a result asked for a ``show_success``; else, add it with
    its reason."""
    found = {}
    folders = ("adapters", "config", "core", "extensions", "filtermate_core", "infrastructure", "processing", "ui")
    for path in [*ROOT.glob("*.py"), *(file for folder in folders for file in (ROOT / folder).rglob("*.py"))]:
        name, text = path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8")
        if ("show_info" not in text and '"info"' not in text and "'info'" not in text
                or name == "infrastructure/feedback/__init__.py"):
            continue
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            parts = list(ast.walk(node))
            count = sum(map(_quiet, parts))
            if count or any(isinstance(part, ast.Name) and part.id == "show_info"
                            or isinstance(part, ast.Attribute) and part.attr == "show_info" for part in parts):
                found.setdefault(name, {})[node.name] = count
    assert found == QUIET
