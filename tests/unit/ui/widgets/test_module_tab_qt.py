"""Project tabs use the shared controls, and remain independent of the agent."""
import importlib
import json
import os
from pathlib import Path
import sys
import types
from unittest.mock import Mock

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore = importlib.import_module(BINDING + ".QtCore")
QtGui = importlib.import_module(BINDING + ".QtGui")

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_module_tab_qt_test"


def _load():
    qt = {"qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)
    try:
        for suffix in ("", ".core", ".ui", ".ui.widgets", ".ui.styles", ".ui.layout", ".ui.controllers",
                       ".ui.widgets.coverage_panels", ".ui.dialogs", ".adapters", ".adapters.modules"):
            package = types.ModuleType(PKG + suffix)
            package.__path__ = [str(ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(ROOT)]
            sys.modules[package.__name__] = package
        return tuple(importlib.import_module(PKG + "." + name) for name in (
            "ui.widgets.module_tab", "ui.controllers.modules_controller", "core.modules.model", "core.modules.kinds",
            "ui.layout.section_registry"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


tab_module, controller_module, model, kinds, registry = _load()
_APP = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class _FieldPicker(QtWidgets.QComboBox):
    """The native picker's field/expression API for tests that replace QGIS with fake layers."""

    fieldChanged = QtCore.pyqtSignal(str, bool)

    def __init__(self, parent):
        super().__init__(parent)
        self.setEditable(True)
        self._numeric = self._ranged = self._dated = False
        self.editTextChanged.connect(lambda text: self.fieldChanged.emit(text, bool(text)))

    def setFilters(self, flags):
        # 1: numbers; 4: days; 5: numbers and days, the fields of a range of the catalogue (Numeric | Date)
        self._numeric, self._dated, self._ranged = flags == 1, flags == 4, flags == 5

    def setLayer(self, layer):
        self.clear()
        if layer is not None:
            for field in layer.fields():
                days = getattr(field, "type", lambda: 0)() in (14, 16)
                if ((not self._numeric or field.isNumeric()) and (not self._dated or days)
                        and (not self._ranged or field.isNumeric() or days)):
                    self.addItem(field.name(), field.name())

    def setField(self, value):
        candidate = value[1:-1].replace('""', '"') if value.startswith('"') and value.endswith('"') else value
        index = self.findData(candidate)
        self.setCurrentIndex(index)
        if index < 0:
            self.setEditText(value)

    def currentField(self):
        text = self.currentText()
        return text, self.findData(text) == -1, bool(text)

    def asExpression(self):
        text, is_expression, _valid = self.currentField()
        return text if is_expression else '"' + text.replace('"', '""') + '"'

    def setAllowEmptyFieldName(self, _allow):
        pass

    def setExpressionDialogTitle(self, _title):
        pass


@pytest.fixture(autouse=True)
def real_qt(monkeypatch):
    for name, value in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, value)
    monkeypatch.setattr(sys.modules["qgis.gui"], "QgsFieldExpressionWidget", _FieldPicker)
    monkeypatch.setattr(sys.modules["qgis.core"], "QgsFieldProxyModel", types.SimpleNamespace(Numeric=1, AllTypes=2, Date=4))
    yield
    _APP.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    _APP.processEvents()
    _APP.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def module(rows=True):
    tab = model.make_module([], "Zones")
    if rows:
        for name, args in (("stat", {}), ("range", {"field": "n", "minimum": 0, "maximum": 10})):
            base = dict(id=model.new_row_id(tab), kind=name, layer_id="L", layer_name="Layer", title=name, field="")
            base.update({key: value for key, value in args.items() if key == "field"})
            row = kinds.get(name).make(base, **args)
            tab = model.with_row([tab], "m1", row)[0]
    return tab


@pytest.fixture
def tab():
    widget = tab_module.ModuleTab(module(), types.SimpleNamespace(set_button_icon=Mock()))
    yield widget
    widget.close()
    widget.deleteLater()


@pytest.fixture
def series(monkeypatch):
    """A panel whose rows are settings that depend on one another: ranges stand for the spatial filters, whose control
    reads a layer of QGIS."""
    monkeypatch.setattr(kinds, "switched", lambda name: name == "range")
    state = module()
    second = dict(state["rows"][1], id="m1.w1", title="first")
    state = dict(state, rows=[second, state["rows"][1]])
    widget = tab_module.ModuleTab(state, types.SimpleNamespace(set_button_icon=Mock()))
    yield widget
    widget.close()
    widget.deleteLater()


def test_a_panel_of_widgets_has_no_column_of_buttons(tab):
    assert tab.keys.isHidden() and all(view[0].isHidden() for view in tab._views.values())
    tab.resize(420, 400)
    tab.show()
    for _ in range(4):
        _APP.processEvents()
    assert tab.values.width() == tab.width() and tab.values.mapTo(tab, QtCore.QPoint()).x() == 0


def test_linked_settings_keep_their_buttons(series):
    assert not series.keys.isHidden() and not any(view[0].isHidden() for view in series._views.values())
    stat = dict(module()["rows"][0], id="m1.w3")
    series.set_module(dict(series._module, rows=series._module["rows"] + [stat]))  # a count joins them
    assert series.keys.isHidden() and all(view[0].isHidden() for view in series._views.values())
    off = [dict(row, on=False) if row["id"] == "m1.w1" else row for row in series._module["rows"]]
    series.set_module(dict(series._module, rows=off))  # off, its button is the only way to turn it on
    assert not series.keys.isHidden()
    assert [view[0].isHidden() for view in series._views.values()].count(False) == 1


def test_a_card_names_its_widget_and_its_layer_and_folds_from_its_band(tab):
    tab.resize(420, 400)
    tab.show()
    for _ in range(4):
        _APP.processEvents()
    card = tab._views["m1.w2"][3]
    assert card.title() == "range" and card.is_card() and not card.isCheckable()
    assert card.layer_tag.name() == "Layer" and card.layer_tag.isVisible()
    assert card.layer_tag.geometry().right() <= card.width() and card.layer_tag.geometry().bottom() <= 34
    card.setTitle("A widget with a name as long as the panel is wide, and then some more of it")
    card._place_tag()
    assert not card.layer_tag.isVisible()  # no room beside the name: the name stays
    tab.set_editing(True)
    assert not card.is_card() and card.title() == "" and not card.layer_tag.isVisible()


def test_rows_have_checkable_icon_buttons_and_the_shared_controls(tab):
    keys = tab.findChild(QtWidgets.QWidget, "widget_module_keys")
    buttons = keys.findChildren(QtWidgets.QPushButton)
    assert [b.objectName() for b in buttons] == ["pushButton_checkable_module_m1_w1", "pushButton_checkable_module_m1_w2"]
    assert all(b.isCheckable() and b.isChecked() and b.size() == QtCore.QSize(32, 32) for b in buttons)
    assert all(b.focusPolicy() == QtCore.Qt.FocusPolicy.ClickFocus and b.isFlat() for b in buttons)
    assert tab.host_id() == "module_m1" and not tab.immediate()
    assert tab.bar() is None and not tab.buttons
    assert tab.layout().contentsMargins().left() == 0 and tab.layout().contentsMargins().top() == 0
    assert tab._body_layout.itemAt(0).layout().spacing() == tab_module.RAIL_GAP
    assert not tab.findChildren(QtWidgets.QFrame, "frame_actions")
    assert not tab.findChild(QtWidgets.QPushButton, "pushButton_module_filter")


def test_busy_custom_tabs_have_no_internal_progress_or_cancel_controls(tab):
    tab.set_busy(True)
    assert not tab.values.isEnabled() and not tab.keys.isEnabled()
    assert not tab.findChildren(QtWidgets.QProgressBar)
    assert not hasattr(tab, "progress") and not hasattr(tab, "cancel")
    tab.set_busy(False)
    assert tab.values.isEnabled() and tab.keys.isEnabled()


class _Feedback(QtCore.QObject):
    canceled = QtCore.pyqtSignal()

    def cancel(self):
        self.canceled.emit()


class _Pass:
    """The pass of a panel as the controller sees it (adapters/modules/panel_pass.PanelPass)."""
    made = []

    def __init__(self, module, *, project, launch, environment, on_done, order=None, rows_before=None, links=(),
                 unlinked=(), said="", protected=frozenset()):
        self.module, self.project, self.launch, self.environment = module, project, launch, environment
        self.on_done, self.order, self.rows_before = on_done, order, rows_before
        self.links, self.unlinked, self.said, self.protected = links, unlinked, said, protected
        self.running, self.canceled, self.aborted, self.closed = False, False, False, False
        self.refuse, self.fail = False, None
        _Pass.made.append(self)

    def start(self):
        if self.fail is not None:
            raise self.fail
        if self.refuse:
            return False
        self.running = True
        return True

    def cancel(self):
        self.canceled = True

    def abort(self):
        self.aborted, self.running = True, False

    def close(self):
        self.closed, self.running = True, False

    def finish(self, **more):
        # As PanelPass: the charts of the panel with the choice each applies by the pass
        charts = [json.loads(json.dumps(row)) for row in self.module["rows"] if row.get("kind") == "chart"]
        report = types.SimpleNamespace(applied={}, settings=None, error="", skipped={}, stages={}, done={},
                                       charts=charts)
        for key, value in more.items():
            setattr(report, key, value)
        self.running = False
        self.on_done(report)


@pytest.fixture
def passes(host, monkeypatch):
    """The controller of ``host`` with a fake PanelPass and a fake FilterMate app on its dock."""
    ctrl, state, project, dock, driver = host
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    monkeypatch.setattr(panel_pass, "PanelPass", _Pass)
    monkeypatch.setattr(controller_module, "QgsFeedback", _Feedback)
    _Pass.made.clear()
    launched, native = [], types.SimpleNamespace(cancel=Mock())
    dock.filter_mate_app = types.SimpleNamespace(
        PROJECT_LAYERS={"L": {"infos": {}}}, CONFIG_DATA={"APP": {}}, session_id="s1", db_file_path="/db",
        project_uuid="u1", tasks_descriptions={"filter": "Filtering data", "unfilter": "Unfiltering data",
                                               "reset": "Reseting data"},
        appTasks={"native_filter": native}, NATIVE_FILTER_TASK="native_filter",
        run_native_filter=lambda parameters, on_finished: launched.append((parameters, on_finished)) or True)
    dock.project_props, dock.forced_backends = {"OPTIONS": {"zoom": 1}}, {"L": "ogr"}
    dock._filtering_in_progress = dock._plugin_busy = False
    return types.SimpleNamespace(ctrl=ctrl, state=state, project=project, dock=dock, launched=launched,
                                 native=native, made=_Pass.made)


def test_filter_returns_at_once_and_the_panel_is_busy_until_done(passes):
    ctrl, tab = passes.ctrl, passes.ctrl.tab("m1")
    ctrl.section_opened("module_m1")
    assert ctrl.action_states()["filter"] is True
    assert ctrl.run("m1", "filter", confirmed=True) is None
    (run,) = passes.made
    assert run.running and ctrl._feedback is not None
    assert not tab.values.isEnabled() and not tab.keys.isEnabled()
    assert ctrl.action_states()["filter"] is False and not ctrl.create_button.isEnabled()
    assert not tab.findChildren(QtWidgets.QProgressBar)
    run.finish()
    assert ctrl._feedback is None and ctrl._pass is None
    assert tab.values.isEnabled() and tab.keys.isEnabled() and ctrl.create_button.isEnabled()
    assert ctrl.action_states()["filter"] is True


@pytest.mark.parametrize("command, taken, starts, read", [
    ("filter", False, True, ["select_now", "follow_now"]), ("filter", False, False, ["select_now", "follow_now"]),
    ("filter", True, True, []), ("undo", False, True, []), ("export", False, True, [])])
def test_filter_of_filtering_takes_what_was_just_chosen_in_a_panel(passes, monkeypatch, command, taken, starts, read):
    """2026-12-28: a bar clicked while its layer is read selects once it is: Filter clicked meanwhile left without it.
    ``starts``: whether FILTERING still shows the layer it showed at the click (``ChoiceFollower.follow_now``)."""
    ctrl, asked = passes.ctrl, []
    monkeypatch.setattr(controller_module, "take_module_action", lambda dock, given: taken)
    monkeypatch.setattr(ctrl._driver, "select_now", lambda: asked.append("select_now"), raising=False)
    monkeypatch.setattr(ctrl._follower, "follow_now", lambda: asked.append("follow_now") or starts, raising=False)
    assert ctrl.take_action(command) is (taken or not starts) and asked == read


def test_a_second_filter_while_busy_does_nothing(passes):
    ctrl = passes.ctrl
    ctrl.run("m1", "filter", confirmed=True)
    assert ctrl.run("m1", "filter", confirmed=True) is None and ctrl.run("m1", "unfilter") is None
    assert len(passes.made) == 1


def test_done_writes_applied_and_the_stages(passes):
    ctrl, state = passes.ctrl, passes.state
    ctrl.run("m1", "filter", confirmed=True)
    applied = {"L": {"print": "p", "conditions": ["n > 1"], "base": ""}}
    passes.made[0].finish(applied=applied, settings="0123456789abcdef", stages={"m1.w3": '"a" = 1'})
    assert state.data[0]["applied"] == applied and state.data[0]["applied_settings"] == "0123456789abcdef"
    assert ctrl._stages["m1"] == {"m1.w3": '"a" = 1'}
    assert ctrl.tab("m1")._status.text() == "" or "Left" not in ctrl.tab("m1")._status.text()


def test_a_row_whose_filter_a_later_one_replaced_says_so_until_the_next_pass(passes):
    """I3: the pass replaced what the range wrote (« — » of a later spatial filter): its row says why."""
    ctrl = passes.ctrl
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(applied={"L": {"print": "p", "conditions": [], "base": ""}}, replaced={"m1.w2": ["Layer"]})
    tab = ctrl.tab("m1")
    assert tab.row_error("m1.w2").text() == "Replaced by a later filter of this panel."
    assert not tab.row_error("m1.w2").isHidden() and tab.row_error("m1.w1").isHidden()
    tab.set_module(dict(tab._module, title="Renamed"))  # drawn again: still said
    assert tab.row_error("m1.w2").text() == "Replaced by a later filter of this panel."
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[1].finish(applied={"L": {"print": "p", "conditions": ["x"], "base": ""}})
    assert tab.row_error("m1.w2").text() == "" and tab.row_error("m1.w2").isHidden()


def test_a_failed_pass_writes_nothing_and_says_why(passes):
    ctrl, state = passes.ctrl, passes.state
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(error="The filter was refused by Zones.", applied={"L": {"print": "x"}})
    tab = ctrl.tab("m1")
    assert state.data[0]["applied"] == {} and "m1" not in ctrl._stages
    assert tab._status.text() == "The filter was refused by Zones." and tab._status.property("error")
    assert ctrl._feedback is None and tab.values.isEnabled()


def test_a_filter_a_provider_refused_is_said_in_the_words_of_the_panel(passes, monkeypatch):
    ctrl = passes.ctrl
    controller = sys.modules[type(ctrl).__module__]
    monkeypatch.setattr(controller, "_tr", lambda text: {
        "The filter was refused: {reasons}": "Le filtre a été refusé : {reasons}"}.get(text, text))
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(error="The filter was refused: bat: the data provider refused the filter")
    tab = ctrl.tab("m1")
    assert tab._status.text() == "Le filtre a été refusé : bat: the data provider refused the filter"
    assert tab._status.property("error")


def test_the_errors_of_a_pass_are_said_in_the_words_of_the_panel(passes, monkeypatch):
    """I5: the errors of the pass were shown in English; a cancel is no error (M4)."""
    ctrl = passes.ctrl
    controller = sys.modules[type(ctrl).__module__]
    words = {"The filter was refused by {}.": "Le filtre a été refusé par {}.", "Canceled.": "Annulé.",
             "Save or discard the edits of these layers before filtering: {}":
                 "Enregistrez ou annulez les modifications de ces couches avant de filtrer : {}"}
    monkeypatch.setattr(controller, "_tr", lambda text: words.get(text, text))
    tab = ctrl.tab("m1")
    for number, (more, said, error) in enumerate([
            (dict(error="The filter was refused by Zones.", reason=("The filter was refused by {}.", "Zones")),
             "Le filtre a été refusé par Zones.", True),
            (dict(error="Save or discard the edits of these layers before filtering: A, B",
                  reason=("Save or discard the edits of these layers before filtering: {}", "A, B")),
             "Enregistrez ou annulez les modifications de ces couches avant de filtrer : A, B", True),
            # A cancel is no error: the status line says again what the layers carry (here nothing) at once.
            (dict(error="Canceled."), "", False),
            (dict(error="The selection of 'Zones' keeps no feature: nothing was filtered.",
                  reason=("The selection of '{0}' keeps no feature: nothing was filtered.", "Zones")),
             "The selection of 'Zones' keeps no feature: nothing was filtered.", True),
            (dict(error="worker failed"), "worker failed", True)]):
        ctrl.run("m1", "filter", confirmed=True)
        passes.made[number].finish(**more)
        assert tab._status.text() == said and bool(tab._status.property("error")) is error


def test_a_layer_built_on_although_changed_is_not_a_warning_but_a_layer_gone_is(passes):
    ctrl = passes.ctrl
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[0].finish(applied={"L": {"print": "p", "conditions": [], "base": ""}},
                          skipped={"Zones": "Changed since, left as is."})
    assert "Left as they are" not in ctrl.tab("m1")._status.text()
    assert not ctrl.tab("m1")._status.property("error")
    ctrl.run("m1", "filter", confirmed=True)
    passes.made[1].finish(skipped={"Roads": "Its layer is no longer in the project.",
                                   "Zones": "Changed since, left as is."})
    assert ctrl.tab("m1")._status.text() == "Left as they are: Roads"


def test_editing_session_still_refuses_filter(passes, monkeypatch):
    ctrl = passes.ctrl
    said = []
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    monkeypatch.setattr(ctrl, "_panel_editing", lambda host: True)
    assert ctrl.run("m1", "filter", confirmed=True) is None
    assert said == ["This panel is being edited: click Done first."] and not passes.made


def test_a_pass_refused_as_busy_says_to_wait_and_stays_idle(passes, monkeypatch):
    ctrl = passes.ctrl
    monkeypatch.setattr(_Pass, "start", lambda self: False)
    ctrl.run("m1", "filter", confirmed=True)
    tab = ctrl.tab("m1")
    assert tab._status.text() == "Wait for filtering to finish." and ctrl._feedback is None
    assert tab.values.isEnabled() and ctrl._pass is None


def test_a_pass_that_raises_before_it_is_active_leaves_the_panel_idle_with_the_error(passes, monkeypatch):
    ctrl = passes.ctrl

    def start(self):
        ctrl._feedback.cancel()  # Cancel reaches the pass from the start on
        assert self.canceled
        raise ValueError("worker failed")
    monkeypatch.setattr(_Pass, "start", start)
    assert ctrl.run("m1", "filter", confirmed=True) is None
    tab = ctrl.tab("m1")
    assert ctrl._feedback is None and ctrl._pass is None and tab.values.isEnabled() and ctrl.create_button.isEnabled()
    assert tab._status.text() == "worker failed" and tab._status.property("error")


def test_cancel_of_the_panel_cancels_the_pass_and_its_native_task(passes):
    ctrl = passes.ctrl
    ctrl.run("m1", "filter", confirmed=True)
    run = passes.made[0]
    ctrl.cancel()
    assert run.canceled and passes.native.cancel.call_count == 1


def test_a_project_change_ends_the_pass_and_frees_the_panel(passes, monkeypatch):
    ctrl, project, state = passes.ctrl, passes.project, passes.state
    ctrl.run("m1", "filter", confirmed=True)
    run = passes.made[0]
    project.readProject.emit()
    assert run.closed and ctrl._feedback is None and ctrl._pass is None and passes.native.cancel.call_count == 1
    assert ctrl.tab("m1").values.isEnabled() and "m1" not in ctrl._stages
    run.on_done(types.SimpleNamespace(applied={"L": {"print": "late"}}, settings=None, error="", skipped={},
                                      stages={"x": ""}, done={}))  # reports late: nothing is written
    assert state.data[0]["applied"] == {}


def test_teardown_aborts_the_pass_that_waits_for_its_task(passes):
    ctrl = passes.ctrl
    ctrl.run("m1", "filter", confirmed=True)
    run = passes.made[0]
    ctrl.teardown()
    assert run.aborted and ctrl._feedback is None and ctrl._pass is None and passes.native.cancel.call_count == 1


def test_the_pass_is_given_the_order_shown(passes):
    ctrl, dock = passes.ctrl, passes.dock
    dock._fm_layout_editor = types.SimpleNamespace(
        positions=lambda: {"filtering": ["filtering.buffer", "m1.w1"], "module_m1": ["m1.w2"]},
        host_of=lambda row_id: None, is_editing=lambda host: False)
    ctrl.run("m1", "filter", confirmed=True)
    assert passes.made[0].order == ["m1.w2", "m1.w1"]


def test_the_environment_and_launch_come_from_the_app(passes):
    ctrl = passes.ctrl
    ctrl.run("m1", "filter", confirmed=True)
    run = passes.made[0]
    environment = run.environment()
    assert environment == dict(project_layers={"L": {"infos": {}}}, config_data={"APP": {}}, options={"zoom": 1},
                               session_id="s1", db_file_path="/db", project_uuid="u1", forced_backends={"L": "ogr"})
    environment["project_layers"]["M"] = {}  # read again at each step: what changed meanwhile is seen
    assert "M" in run.environment()["project_layers"]
    outcome = []
    assert run.launch({"task": {}}, outcome.append) is True
    parameters, on_finished = passes.launched[0]
    assert parameters["_skip_history"] is True and parameters["task"] == {}  # FILTERING's history is not written
    assert on_finished == outcome.append


@pytest.mark.parametrize("flag", ["_filtering_in_progress", "_plugin_busy"])
def test_the_pass_never_starts_while_filtering_runs(passes, flag):
    ctrl = passes.ctrl
    setattr(passes.dock, flag, True)
    ctrl.run("m1", "filter", confirmed=True)
    assert not passes.made and not passes.launched
    assert ctrl.tab("m1")._status.text() == "Wait for filtering to finish." and ctrl._feedback is None


def test_the_pass_never_starts_while_a_task_of_filtering_is_active(passes, monkeypatch):
    ctrl = passes.ctrl
    task = types.SimpleNamespace(description=lambda: "Filtering data", cancel=Mock())
    monkeypatch.setattr(controller_module, "QgsApplication", types.SimpleNamespace(
        taskManager=lambda: types.SimpleNamespace(activeTasks=lambda: [task])))
    ctrl.run("m1", "filter", confirmed=True)
    assert not passes.made and ctrl.tab("m1")._status.text() == "Wait for filtering to finish."


def test_the_next_step_starts_though_the_task_of_the_step_before_is_still_listed(passes, monkeypatch):
    ctrl = passes.ctrl
    ctrl.run("m1", "filter", confirmed=True)
    task = types.SimpleNamespace(description=lambda: "Filtering data")  # the pass's own, finishing
    monkeypatch.setattr(controller_module, "QgsApplication", types.SimpleNamespace(
        taskManager=lambda: types.SimpleNamespace(activeTasks=lambda: [task])))
    assert passes.made[0].launch({"task": {}}, lambda outcome: None) is True and len(passes.launched) == 1


def test_a_step_of_the_pass_is_refused_when_filtering_started_meanwhile(passes):
    ctrl = passes.ctrl
    ctrl.run("m1", "filter", confirmed=True)
    passes.dock._filtering_in_progress = True
    assert passes.made[0].launch({"task": {}}, lambda outcome: None) is False and not passes.launched


def test_the_confirmation_counts_the_targets_of_the_active_spatial_rows(passes, monkeypatch):
    ctrl = passes.ctrl
    sizes = {"big": 200000, "small": 10, "off": 500000, "none": 500000}
    monkeypatch.setattr(controller_module.store, "layer_of", lambda row: types.SimpleNamespace(
        name=lambda: row["layer_id"], featureCount=lambda: sizes[row["layer_id"]]))

    def row(name, **more):
        return dict(dict(id="m1." + name, kind="spatial", on=True, mode="multiple_selection", key="id",
                         chosen=["1"], expression="", targets=[dict(layer_id=name)]), **more)
    rows = [row("big"), row("small"), row("off", on=False), row("none", chosen=[]),
            dict(id="m1.r", kind="range", on=True, chosen=["1"], targets=[dict(layer_id="big")])]
    assert ctrl._slow_targets(dict(rows=rows)) == ["big"]
    # Its display expression is no choice: a list with nothing checked filters nothing, so it is not counted.
    sizes["shown"] = sizes["custom"] = 500000
    rows = [row("shown", chosen=[], expression='"name"'),
            row("custom", mode="custom_selection", chosen=[], expression='"name"')]
    assert ctrl._slow_targets(dict(rows=rows)) == []
    rows.append(row("custom", mode="custom_selection", chosen=[], expression='"n" > 3'))
    assert ctrl._slow_targets(dict(rows=rows)) == ["custom"]
    # Beside a list of its layer, a filter runs when the list chooses, whatever was chosen in its own row
    sizes["read"] = 500000
    listed = dict(id="m1.v", kind="values", on=True, layer_id="Z", field="t", values=["a", "b"], chosen=["a", "b"])
    assert ctrl._slow_targets(dict(rows=[listed, row("read", layer_id="Z")])) == []
    assert ctrl._slow_targets(dict(rows=[dict(listed, chosen=["a"]), row("read", layer_id="Z", chosen=[])])) == ["read"]


def test_a_filter_asked_again_after_the_confirmation_menu_starts_the_pass(passes, monkeypatch):
    ctrl = passes.ctrl
    asked = []
    monkeypatch.setattr(ctrl, "_slow_targets", lambda module: ["Roads"])
    monkeypatch.setattr(ctrl, "_confirm_filter", lambda module_id, names: asked.append(names))
    ctrl.run("m1", "filter")
    assert asked == [["Roads"]] and not passes.made
    ctrl.run("m1", "filter", confirmed=True)
    assert len(passes.made) == 1


def test_bulk_values_menu_changes_check_states_once_and_keeps_null_and_typed_values():
    row = kinds.get("values").make(dict(id="m1.w1", kind="values", layer_id="L", field="type"),
                                   values=[None, "A", 2])
    row["chosen"] = []
    control = tab_module.row_controls.build(row)
    emitted = []
    control.changed.connect(emitted.append)
    menu = control._values_menu.menu()
    menu.actions()[0].trigger()
    assert control.flush() and len(emitted) == 1
    assert emitted[-1]["chosen"] == row["values"]
    control._values_menu.set_checked(0, True)
    assert not control.flush()  # All checked already: no redundant refresh/filter.
    menu.deleteLater()
    menu = control._values_menu.menu()
    menu.actions()[1].trigger()
    assert control.flush() and len(emitted) == 2 and emitted[-1]["chosen"] == []
    menu.deleteLater()
    control.deleteLater()


def test_unticking_a_row_disables_its_control_and_keeps_pending_values(tab):
    said = []
    tab.changed.connect(said.append)
    control = tab.control("m1.w2")
    control.low.setValue(5)
    tab.findChild(QtWidgets.QPushButton, "pushButton_checkable_module_m1_w2").click()
    assert said[-1]["id"] == "m1.w2" and said[-1]["on"] is False and said[-1]["low"] == 5
    assert not control.isEnabled()
    assert tab.widgets()[1]["low"] == 5 and not tab.widgets()[1]["on"]


def test_an_unknown_row_is_plain_text_and_is_not_lost():
    unknown = {"id": "m1.w1", "kind": "future", "extra": {"x": [1, 2]}}
    tab = tab_module.ModuleTab(dict(module(False), rows=[unknown]), types.SimpleNamespace(set_button_icon=Mock()))
    label = tab.findChild(QtWidgets.QLabel, "label_module_row_m1_w1")
    assert "Unknown kind" in label.text() and label.textFormat() == QtCore.Qt.TextFormat.PlainText
    assert not tab.findChild(QtWidgets.QPushButton, "pushButton_checkable_module_m1_w1").isEnabled()
    assert tab.widgets() == [unknown]
    tab.deleteLater()


def test_metadata_updates_keep_the_controls_and_uncommitted_input(tab):
    control = tab.control("m1.w2")
    control.low.setValue(4)
    renamed = dict(module(), title="Renamed", place="top")
    tab.set_module(renamed)
    assert tab.control("m1.w2") is control and control.low.value() == 4
    assert control.flush() and tab.widgets()[1]["low"] == 4


def test_rows_and_cards_share_controls_values_and_the_button_of_a_setting(series):
    tab = series
    control = tab.control("m1.w2")
    control.low.setValue(4)
    button, _, _, holder = tab._views["m1.w2"]
    tab.set_module(dict(tab._module, layout="groups"))
    assert tab.control("m1.w2") is control and control.low.value() == 4
    assert holder.title() == "range" and not holder.isCheckable()
    assert control.flush()
    changed = []
    tab.changed.connect(changed.append)
    button.click()
    assert not button.isChecked() and not control.isEnabled() and len(changed) == 1
    assert changed[-1]["low"] == 4 and changed[-1]["on"] is False
    button.click()
    assert control.isEnabled() and len(changed) == 2
    tab.set_module(dict(tab._module, layout="rows"))
    assert tab.control("m1.w2") is control and holder.title() == ""
    assert control.low.value() == 4


def test_changing_panel_presentation_is_undoable_without_losing_controls(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    control = ctrl.tab("m1").control("m1.w2")
    control.low.setValue(6)
    ctrl.menu_command("m1", "layout_rows")
    assert state.data[0]["layout"] == "rows"
    assert ctrl.tab("m1").control("m1.w2") is control and control.low.value() == 6
    assert not control.isEnabled()  # Editing keeps business inputs suspended.
    editor.undo()
    assert state.data[0]["layout"] == "groups"
    assert ctrl.tab("m1").control("m1.w2") is control
    editor.redo()
    editor.finish()
    assert not ctrl.tab("m1")._views["m1.w2"][3].is_card() and control.isEnabled()


def test_a_style_change_refreshes_dynamic_row_icons_even_outside_the_main_dock(tab):
    tab._icons.set_button_icon.reset_mock()
    tab.setStyleSheet("QWidget { color: #777777; }")
    _APP.processEvents()
    assert tab._icons.set_button_icon.call_count >= 2


def test_missing_layer_disables_the_row_then_a_restored_layer_reenables_it(tab):
    available = [False]
    tab.layer_resolver = lambda row: types.SimpleNamespace(id=lambda: "new") if available[0] else None
    tab.set_widgets(tab.widgets())
    assert not tab.control("m1.w2").isEnabled()
    assert "no longer" in tab.row_error("m1.w2").text()
    available[0] = True
    tab.set_widgets(tab.widgets())
    assert tab.control("m1.w2").isEnabled() and tab.row_error("m1.w2").isHidden()
    assert tab.widgets()[1]["layer_id"] == "new"


def test_buttons_stay_centered_on_rows_after_the_histogram_grows(series):
    tab = series
    tab.resize(420, 400)
    tab.show()
    tab.set_bars("m1.w2", {"counts": [1] * 24, "unknown": [], "outside": 0, "empty": 0})
    for _ in range(8):
        _APP.processEvents()
    button = tab.findChild(QtWidgets.QPushButton, "pushButton_checkable_module_m1_w2")
    holder = tab.control("m1.w2").parentWidget()
    center = holder.mapTo(tab, holder.rect().center()).y()
    assert abs(button.mapTo(tab, button.rect().center()).y() - center) <= 1
    assert center > tab.control("m1.w1").parentWidget().geometry().bottom()


def test_a_widget_that_only_shows_sits_in_a_card_in_either_layout(tab):
    tab.resize(420, 400)
    tab.show()
    for _ in range(4):
        _APP.processEvents()
    tab.set_module(dict(tab._module, layout="rows"))
    group, row = tab._views["m1.w1"][3], tab._views["m1.w2"][3]
    assert tab_module.shows_only(tab._rows["m1.w1"]) and not tab_module.shows_only(tab._rows["m1.w2"])
    assert not tab_module.shows_only({"kind": "chart"}) and not tab_module.shows_only({"kind": "unknown"})
    assert tab_module.shows_only({"kind": "summary"})
    assert group.title() == "stat" and not group.isFlat() and not group.isCheckable()
    assert row.title() == "" and row.isFlat()
    assert group.property("fm_row_group") is True and row.property("fm_row_group") is False
    assert not group.layout().itemAt(0).layout().itemAt(0).widget().isVisible()  # one title, in the band
    tab.set_module(dict(tab._module, layout="groups"))
    assert not group.isCheckable() and not row.isCheckable() and group.title() == "stat" and row.title() == "range"
    tab.set_module(dict(tab._module, layout="rows"))
    assert not group.isFlat() and row.isFlat()


def test_a_widget_stored_off_is_shown_all_the_same():
    state = module()
    state = dict(state, rows=[dict(row, on=False) for row in state["rows"]])
    state = model.parse(model.dumps([state]))[0][0]
    tab = tab_module.ModuleTab(state, types.SimpleNamespace(set_button_icon=Mock()))
    try:
        # Nothing turns a count nor a range back on: they read as on, the range over its whole field.
        assert tab.control("m1.w1").isEnabled() and tab.control("m1.w2").isEnabled()
    finally:
        tab.close()
        tab.deleteLater()


def test_the_fold_of_a_count_is_kept_in_rows_and_the_one_of_a_filter_only_in_cards(tab):
    tab.set_module(dict(tab._module, layout="rows"))
    said = []
    tab.changed.connect(said.append)
    tab._collapsed("m1.w2", True)
    assert not said and "collapsed" not in tab._rows["m1.w2"]
    tab._collapsed("m1.w1", True)
    assert said[-1]["id"] == "m1.w1" and said[-1]["collapsed"] is True
    tab._collapsed("m1.w1", False)
    assert "collapsed" not in said[-1] and len(said) == 2
    tab.set_module(dict(tab._module, layout="groups"))
    tab._collapsed("m1.w2", True)
    assert said[-1]["id"] == "m1.w2" and said[-1]["collapsed"] is True


def test_only_a_fold_the_user_gave_is_kept(tab):
    said = []
    tab.changed.connect(said.append)
    # A group of QGIS says its state at its first show: unfolded, as the project has it. Nothing to save.
    tab._collapsed("m1.w1", False)
    assert not said
    tab._placing = True  # rows being built: a new group shown before it is given the fold of its row
    tab._collapsed("m1.w1", True)
    tab._placing = False
    assert not said
    tab.set_editing(True)  # an edited row is unfolded to show its form: not a choice either
    tab._collapsed("m1.w1", True)
    assert not said
    tab.set_editing(False)
    tab._collapsed("m1.w1", True)
    tab._collapsed("m1.w1", True)
    assert len(said) == 1 and said[0]["collapsed"] is True
    tab._rows["m1.w1"]["collapsed"] = True
    tab._placing = True
    tab._collapsed("m1.w1", False)  # the first show of the group rebuilt, before _style_rows folds it again
    tab._placing = False
    assert len(said) == 1 and tab._rows["m1.w1"]["collapsed"] is True


def test_twelve_rows_remain_reachable_in_a_short_tab(tab):
    state = module(False)
    for number in range(1, 13):
        base = dict(id=f"m1.w{number}", kind="range", layer_id="L", layer_name="Layer", title="Range", field="n")
        row = kinds.get("range").make(base, minimum=0, maximum=10)
        state = model.with_row([state], "m1", row)[0]
    tab.set_module(state)
    area = QtWidgets.QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(tab)
    area.resize(420, 200)
    area.show()
    for _ in range(8):
        _APP.processEvents()
    assert area.verticalScrollBar().maximum() > 0
    last = tab.control("m1.w12")
    area.ensureWidgetVisible(last)
    _APP.processEvents()
    assert area.viewport().rect().intersects(last.rect().translated(last.mapTo(area.viewport(), QtCore.QPoint())))
    area.takeWidget()
    area.close()
    area.deleteLater()


def test_custom_rows_follow_the_same_fill_and_fit_setting_as_filtering(tab):
    tab.resize(420, 500)
    tab.show()
    tab.apply_row_layout('fit')
    for _ in range(8):
        _APP.processEvents()
    compact = tab.control('m1.w2').mapTo(tab, QtCore.QPoint()).y()
    tab.apply_row_layout('fill')
    for _ in range(8):
        _APP.processEvents()
    spread = tab.control('m1.w2').mapTo(tab, QtCore.QPoint()).y()
    assert spread > compact + 20
    assert tab._title.isHidden()


def test_one_widget_keeps_its_title_and_fields_together_in_a_tall_section(tab):
    tab.set_widgets([tab.widgets()[1]])
    tab.resize(420, 700)
    tab.apply_row_layout('fill')
    tab.show()
    for _ in range(8):
        _APP.processEvents()
    holder = tab.control('m1.w2').parentWidget()
    assert holder.height() == holder.sizeHint().height()
    tab.set_editing(True)
    for _ in range(8):
        _APP.processEvents()
    assert holder.height() == holder.sizeHint().height()


def test_reset_all_is_hidden_while_the_panel_is_edited_and_off_while_it_works(tab):
    tab.set_resettable(True)
    assert not tab.reset_button.isHidden() and tab.reset_button.isEnabled()
    tab.set_editing(True)
    assert tab.reset_button.isHidden()
    tab.set_editing(False)
    assert not tab.reset_button.isHidden()
    tab.set_busy(True)
    assert not tab.reset_button.isEnabled()
    tab.set_busy(False)
    assert tab.reset_button.isEnabled()
    tab.set_resettable(False)
    assert tab.reset_button.isHidden()


def test_moving_a_tab_releases_the_old_toolbox_scroll_area_before_qt_deletes_it(tab):
    chrome = importlib.import_module(PKG + ".ui.layout.dock_chrome")
    box = QtWidgets.QToolBox()
    nothing, owner_widget = QtWidgets.QWidget(), QtWidgets.QWidget()
    box.addItem(nothing, "")
    box.addItem(tab, "Zones")
    area = tab.parentWidget().parentWidget()
    assert area.widget() is tab
    key = tab.host_id()
    registry.REGISTRY.add(registry.Section(key, "Zones", "filter_multi.png", "bottom", custom=True))
    rail = types.SimpleNamespace(sections=lambda: [key], set_sections=Mock())
    owner = types.SimpleNamespace(detached=set(), _pages={key: tab}, _toolbox=box, _nothing=nothing,
                                  _dock=owner_widget, _headers={}, _shown={}, _reopen=set(),
                                  top_rail=rail, bottom_rail=rail, refresh_rails=Mock(), _told_open=Mock())
    chrome.DockSections.remove_section(owner, key)
    # DeferredDelete has not run: the retired area must already stop observing/resizing the moved page.
    assert area.widget() is None
    box.addItem(tab, "Zones")
    assert tab.parentWidget().parentWidget() is not area
    box.removeItem(box.indexOf(tab))
    tab.setParent(None)
    box.deleteLater()
    owner_widget.deleteLater()


def test_empty_original_action_bar_can_be_rebuilt_after_lending_all_its_buttons(monkeypatch):
    monkeypatch.setattr(sys.modules["qgis.PyQt"], "QtWidgets", QtWidgets, raising=False)
    action_bar = importlib.import_module(PKG + ".ui.layout.action_bar_manager")
    # The module binds QtWidgets when it is first imported: a file run before this one may have imported it with the
    # stand-in of qgis.PyQt, whose QWidget takes no layout away (red in a run of several files, green alone).
    monkeypatch.setattr(action_bar, "QtWidgets", QtWidgets)
    frame = QtWidgets.QFrame()
    layout = QtWidgets.QHBoxLayout(frame)
    assert not layout  # PyQt treats an existing layout with no items as false.
    manager = types.SimpleNamespace(dockwidget=types.SimpleNamespace(frame_actions=frame))
    action_bar.ActionBarManager.clear_layout(manager)
    assert frame.layout() is None
    replacement = QtWidgets.QVBoxLayout(frame)
    assert frame.layout() is replacement
    frame.deleteLater()


def test_filter_and_unfilter_follow_agent_having_the_whole_dock(monkeypatch):
    """21/12/2026: not shown under AGENT, back once the panels are back; Undo, Redo and Compare stay."""
    monkeypatch.setattr(sys.modules["qgis.PyQt"], "QtWidgets", QtWidgets, raising=False)
    action_bar = importlib.import_module(PKG + ".ui.layout.action_bar_manager")
    frame = QtWidgets.QFrame()
    dock = types.SimpleNamespace(**{name: QtWidgets.QPushButton(frame) for name in action_bar.ACTION_ORDER})
    under = {"agent": True}
    dock._fm_sections = types.SimpleNamespace(view=types.SimpleNamespace(under_agent=lambda: under["agent"]),
                                              section_shown=lambda _key: True)
    manager = types.SimpleNamespace(dockwidget=dock, _off_sections=lambda: (), _section_bars=None,
                                    _detached_sections=lambda: ())
    frame.show()
    action_bar.ActionBarManager.sync_agent_trim(manager)
    away = {name for name in action_bar.ACTION_ORDER if getattr(dock, name).isHidden()}
    assert away == {"pushButton_action_filter", "pushButton_action_unfilter"}
    under["agent"] = False
    action_bar.ActionBarManager.sync_agent_trim(manager)
    assert not any(getattr(dock, name).isHidden() for name in action_bar.ACTION_ORDER)
    frame.deleteLater()


@pytest.mark.parametrize("owner", ["filtering", "module_m1"])
def test_the_bar_that_went_with_its_section_keeps_filter_and_unfilter_under_agent(monkeypatch, owner):
    """Review of 21/12/2026: FILTERING, or the custom panel that carries Filter, in a panel of its own: AGENT does not
    stand over its bar, the two buttons stay."""
    monkeypatch.setattr(sys.modules["qgis.PyQt"], "QtWidgets", QtWidgets, raising=False)
    action_bar = importlib.import_module(PKG + ".ui.layout.action_bar_manager")
    frame = QtWidgets.QFrame()
    dock = types.SimpleNamespace(**{name: QtWidgets.QPushButton(frame) for name in action_bar.ACTION_ORDER})
    dock._fm_sections = types.SimpleNamespace(view=types.SimpleNamespace(under_agent=lambda: True),
                                              section_shown=lambda _key: True)
    detached = {owner}
    manager = types.SimpleNamespace(dockwidget=dock, _off_sections=lambda: (),
                                    _detached_sections=lambda: tuple(detached),
                                    _section_bars=types.SimpleNamespace(filter_owner=lambda: owner))
    frame.show()
    assert not action_bar.ActionBarManager.sync_agent_trim(manager)
    assert not any(getattr(dock, name).isHidden() for name in action_bar.ACTION_ORDER)
    detached.clear()  # back in the dock: AGENT stands over its bar
    assert action_bar.ActionBarManager.sync_agent_trim(manager)
    assert {name for name in action_bar.ACTION_ORDER if getattr(dock, name).isHidden()} == {
        "pushButton_action_filter", "pushButton_action_unfilter"}
    assert not action_bar.ActionBarManager.sync_agent_trim(manager)  # said again: nothing changes
    frame.deleteLater()


def test_the_rows_of_the_sections_are_said_again_when_the_trim_changed_by_sync_main(monkeypatch):
    """After a path that only calls ``sync_main`` (the rails back), the rows of the sections show the buttons back."""
    action_bar = importlib.import_module(PKG + ".ui.layout.action_bar_manager")
    calls = []
    manager = types.SimpleNamespace(sync_agent_trim=lambda: True, _section_bars=object(),
                                    sync_sections=lambda: calls.append("sections"), _main=None)
    action_bar.ActionBarManager.sync_main(manager)
    assert calls == ["sections"]


class Sections:
    def __init__(self):
        self._pages, self.on_reordered = {}, None
        self.top_rail = types.SimpleNamespace(sections=lambda: [], set_sections=Mock())
        self.bottom_rail = types.SimpleNamespace(sections=lambda: [], set_sections=Mock(),
                                                add_action=lambda text, tip: QtWidgets.QPushButton(text))
        self.open_section, self.set_duos, self.pair, self.halves_changed = Mock(), Mock(), Mock(), Mock()
        self.shown = {}

    def section_shown(self, key):
        return self.shown.get(key, True)

    def add_section(self, section, page):
        registry.REGISTRY.add(section)
        self._pages[section.key] = page

    def change_section(self, key, **options):
        registry.REGISTRY.change(key, title=options.get("title"), stack=options.get("stack"), icon=options.get("icon"))

    def remove_section(self, key):
        self._pages.pop(key, None)
        registry.REGISTRY.remove(key)

    def refresh_rails(self):
        pass


class View:
    """The row of tabs and the band as the controllers read them (ui/layout/duo_view.py): a dock that has its row
    (``on``), where a panel can stand above FILTERING, the chain closed. Nothing else differs from a dock without
    it: no panel is served by a tab, and none shows in the place of EXPLORING until ``above`` names one."""
    on, apart, unchained, band, criteria, lower_row = True, False, False, None, None, None
    above = ""  # the section of the panel that shows above FILTERING, in the place of EXPLORING

    def __init__(self):
        self.row = types.SimpleNamespace(left_creating=None, set_creating=lambda shown: None)

    def working(self, mates):
        return mates

    def served(self):
        return []

    def under_agent(self):
        return False

    def explorer(self):
        return self.above if self.on else ""

    def showing(self):
        return []

    def said(self):
        return []

    def update_criteria(self):
        pass

    def say_bands(self, bands):
        pass

    def set_apart(self, apart):
        self.unchained = bool(apart)


@pytest.fixture
def host(monkeypatch, request):
    class Project(QtCore.QObject):
        aboutToBeCleared = QtCore.pyqtSignal()
        removeAll = QtCore.pyqtSignal()
        cleared = QtCore.pyqtSignal()
        readProject = QtCore.pyqtSignal()

        file_name = "project.qgz"

        def mapLayer(self, _key):
            return None

        def mapLayers(self):
            return {}

        def fileName(self):
            return self.file_name

    project = Project()
    # direct None: no entry for « Filter directly » yet; taken: the project takes what is written of it
    state = types.SimpleNamespace(data=[module()], writable=True, writes=0, direct=None, taken=True)
    monkeypatch.setattr(controller_module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(controller_module.store, "read_modules", lambda: json.loads(json.dumps(state.data)))
    monkeypatch.setattr(controller_module.store, "writable", lambda: state.writable)
    # « Filter directly » of the dock; a project of before, with no entry for it: on when one of its panels had it
    monkeypatch.setattr(controller_module.store, "direct", lambda project=None, modules=None: bool(state.direct) if (
        state.direct is not None) else any(tab.get("auto") for tab in (state.data if modules is None else modules)))
    monkeypatch.setattr(controller_module.store, "set_direct",
                        lambda on, project=None: state.taken and (setattr(state, "direct", bool(on)) or True))
    monkeypatch.setattr(controller_module.store, "layer_of", lambda row, project=None: types.SimpleNamespace(id=lambda: "L"))

    monkeypatch.setattr(controller_module.store, "_RETIRED", set())

    def save(data):
        state.writes += 1
        controller_module.store.retire(state.data, data)
        state.data = json.loads(json.dumps(data))
        return True
    monkeypatch.setattr(controller_module.store, "write_modules", save)
    dock = getattr(request, "param", QtWidgets.QWidget)()  # a dock of QGIS where its panels go apart
    for name in controller_module.MODULE_ACTIONS.values():
        button = QtWidgets.QPushButton(dock)
        button.setObjectName(name)
        setattr(dock, name, button)
    dock._fm_sections, dock._icon_manager = Sections(), types.SimpleNamespace(set_button_icon=Mock())
    driver = Mock()
    controller = controller_module.ModulesController(dock, driver)
    dock._fm_modules = controller
    yield controller, state, project, dock, driver
    controller.teardown()
    dock.deleteLater()


def free_ids():
    """The next panels made take the ids of those deleted, as once QGIS is started again (``store.retired``): what a
    panel leaves behind must not go to another one, whatever gave it the id."""
    controller_module.store._RETIRED.clear()


def test_controller_loads_and_updates_only_changed_tabs(host):
    ctrl, state, project, dock, driver = host
    old = ctrl.tab("m1")
    ctrl.rename("m1", "Other")
    ctrl.move("m1", "top")
    assert ctrl.tab("m1") is old and state.data[0]["title"] == "Other" and state.data[0]["place"] == "top"
    assert registry.REGISTRY.get("module_m1").title == "Other"
    old.control("m1.w2").low.setValue(4)
    old.flush()
    assert state.data[0]["rows"][1]["low"] == 4
    assert driver.refresh.call_args.args == ("module_m1",)


def test_custom_tabs_reference_the_original_actions_and_do_not_create_copies(host):
    ctrl, state, project, dock, driver = host
    ctrl.create("Second", source_id="m1")
    for command, name in controller_module.MODULE_ACTIONS.items():
        original = getattr(dock, name)
        assert ctrl.tab("m1").buttons[command] is original
        assert ctrl.tab("m2").buttons[command] is original
        assert dock.findChildren(QtWidgets.QPushButton, name) == [original]
    assert ctrl.active_id() == "m2"
    ctrl.section_opened("filtering")
    assert ctrl.active_id() is None


def test_shared_button_moves_wait_for_qt_and_do_not_reenter_layout(host):
    ctrl, state, project, dock, driver = host
    dock._action_bar_manager = types.SimpleNamespace(sync_sections=Mock(
        side_effect=lambda: ctrl.section_opened('module_m1')))
    ctrl.section_opened('module_m1')
    dock._action_bar_manager.sync_sections.assert_not_called()
    _APP.processEvents()
    dock._action_bar_manager.sync_sections.assert_called_once_with()
    assert not ctrl._action_timer.isActive()


def test_reorder_is_saved_in_the_project_and_unmentioned_tabs_stay_in_place(host):
    ctrl, state, *_ = host
    modules = [module()]
    for name in ("Second", "Third"):
        modules.append(model.make_module(modules, name))
    ctrl.save(modules)
    ctrl.reorder(["module_m3", "module_m1"])
    assert [m["id"] for m in state.data] == ["m3", "m2", "m1"]


def test_project_reset_unregisters_old_hosts_and_discards_late_edits(host):
    ctrl, state, project, dock, driver = host
    old = ctrl.tab("m1")
    state.data = [dict(module(False), title="Next project")]
    project.readProject.emit()
    assert ctrl.tab("m1") is not old
    old.changed.emit(dict(module()["rows"][1], low=8))
    assert state.writes == 0
    state.data = []
    project.cleared.emit()
    assert not dock._fm_sections._pages and ctrl.tab("m1") is None
    driver.remove_host.assert_called_with("module_m1")


def test_future_project_format_is_never_overwritten(host):
    ctrl, state, *_ = host
    state.writable = False
    with pytest.raises(model.ModuleError):
        ctrl.rename("m1", "Other")
    assert state.writes == 0 and state.data[0]["title"] == "Zones"


def test_failed_row_save_restores_the_stored_state_and_reports_the_error(host, monkeypatch):
    ctrl, state, *_ = host
    tab = ctrl.tab("m1")
    monkeypatch.setattr(controller_module.store, "write_modules", lambda modules: False)
    tab.control("m1.w2").low.setValue(4)
    tab.flush()
    assert state.data[0]["rows"][1]["low"] == 0
    assert tab.control("m1.w2").low.value() == 0
    assert tab._status.text() and tab._status.property("error") is True


def test_confirmation_is_nonmodal_and_cannot_delete_a_new_projects_same_id(host):
    ctrl, state, project, dock, driver = host
    ctrl.menu_command("m1", "delete")
    menu = ctrl._menus[-1]
    button = menu.findChild(QtWidgets.QPushButton, "pushButton_module_confirm")
    assert button is not None and state.writes == 0
    state.data = [dict(module(False), title="Next project")]
    project.readProject.emit()
    button.click()
    assert state.writes == 0 and ctrl.tab("m1") is not None


def test_creation_button_builds_multiple_project_tabs_without_touching_layers(host):
    ctrl, state, project, dock, driver = host
    ctrl.create_button.click()  # « + »: its menu, under it; « Empty panel… », the dialog
    empty = next(action for action in ctrl.create_menu._menu.actions() if action.objectName() == "action_create_empty")
    empty.trigger()
    editor = ctrl._editors[-1]
    assert editor.windowModality() == QtCore.Qt.WindowModality.NonModal
    editor.title.setText("Câbles")
    assert not editor.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save).isEnabled()
    editor.submitted.emit()
    assert len(state.data) == 1 and editor.error.text()
    editor.source.setCurrentIndex(editor.source.findData("m1"))
    editor.title.setText("Câbles")
    editor.submitted.emit()
    assert [tab["title"] for tab in state.data] == ["Zones", "Câbles"]
    assert len(state.data[1]["rows"]) == 2 and state.data[1]["applied"] == {}
    assert ctrl.tab("m1") is not ctrl.tab("m2")
    dock._fm_sections.open_section.assert_called_with("module_m2", by_user=True)  # made from the dialog: a click


def test_the_menus_of_a_tab_open_what_they_link_as_a_click_and_open_pair_passes_it_on(host, monkeypatch):
    """Review of 21/12/2026: ``by_user`` is what lets a panel take the dock from AGENT. The menus of a tab (the mate,
    above FILTERING) are clicks; ``open_pair`` passes the word on to both of its ``open_section``."""
    ctrl, state, project, dock, driver = host
    sections = dock._fm_sections
    ctrl.open_pair("m1", "filtering")
    sections.open_section.assert_called_with("module_m1", by_user=False)  # by the program: it waits under AGENT
    with monkeypatch.context() as patched:
        patched.setattr(ctrl, "_view", types.SimpleNamespace(apart=True, explorer=lambda: ""))  # each half by itself
        sections.open_section.reset_mock()
        ctrl.open_pair("m1", "filtering", by_user=True)
        assert [call.kwargs for call in sections.open_section.call_args_list] == [{"by_user": True}] * 2
    asked = []
    # Only a panel of the upper stack opens with FILTERING
    state.data = model.changed_module(state.data, "m1", place="top")
    ctrl.reload()
    with monkeypatch.context() as patched:
        patched.setattr(ctrl, "open_pair", lambda module_id, mate_id, by_user=False: asked.append(
            (module_id, mate_id, by_user)))
        ctrl.above_filtering("m1")  # an entry of the menu
        assert asked == [("m1", "filtering", True)]
        del asked[:]
        state.data = model.with_duo(state.data, "m1", "")
        ctrl.reload()
        ctrl.set_mate("m1", "filtering")  # the other entry
        assert asked == [("m1", "filtering", True)]


def test_creation_with_a_first_widget_is_atomic_and_rejects_an_invalid_widget(host, monkeypatch):
    ctrl, state, *_ = host
    adapters = importlib.import_module(PKG + ".adapters.modules.rows")
    with pytest.raises(model.ModuleError):
        ctrl.create("Empty")
    assert state.writes == 0 and ctrl.tab("m2") is None
    def failed(*args, **kwargs):
        raise controller_module.WidgetError("Missing field")
    monkeypatch.setattr(adapters, "create_row", failed)
    with pytest.raises(controller_module.WidgetError):
        ctrl.create("Invalid", widget=dict(kind="range", layer="L", field="n"))
    assert state.writes == 0 and ctrl.tab("m2") is None
    monkeypatch.setattr(adapters, "create_row", lambda modules, module_id, **kwargs:
                        kinds.get("stat").make(dict(id=module_id + ".w1", kind="stat", layer_id="L", field="")))
    ctrl.create("Ready", widget=dict(kind="stat", layer="L"))
    assert state.writes == 1 and len(ctrl.tab("m2").widgets()) == 1


def test_dragging_rows_preserves_controls_values_buttons_and_applied_filter_ownership(host):
    ctrl, state, *_ = host
    source = ctrl.tab("m1")
    source.control("m1.w2").low.setValue(6)
    original_button = source._views["m1.w2"][0]
    ctrl.move_row(ctrl._generation, source, source, "m1.w2", 0)
    assert source._views["m1.w2"][0] is original_button
    assert source.widgets()[0]["id"] == "m1.w2" and source.control("m1.w2").low.value() == 6
    ctrl.create("Destination", source_id="m1")
    target = ctrl.tab("m2")
    ctrl.widget_command(ctrl._generation, target, "remove", "m2.w1")
    state.data[0]["applied"] = {"L": dict(print="old", conditions=['"n" >= 6'])}
    assert ctrl.can_move_row(source, target, "m1.w2")
    ctrl.move_row(ctrl._generation, source, target, "m1.w2", 0)
    assert [r["id"] for r in target.widgets()] == ["m2.w1", "m2.w2"]
    assert target.widgets()[0]["low"] == 6 and len(source.widgets()) == 1
    assert state.data[0]["applied"]["L"]["conditions"] == ['"n" >= 6'] and not state.data[1]["applied"]
    assert target._keys.itemAt(1).widget() is target._views["m2.w1"][0]


def test_row_drops_reject_stale_pages_busy_operations_and_readonly_projects(host):
    ctrl, state, project, *_ = host
    old = ctrl.tab("m1")
    assert old.accepts_row(old, "m1.w1")
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    assert not old.accepts_row(old, "m1.w1")
    ctrl._feedback = None
    state.writable = False
    assert not old.accepts_row(old, "m1.w1")
    state.writable = True
    project.readProject.emit()
    current = ctrl.tab("m1")
    assert not current.accepts_row(old, "m1.w1")
    writes = state.writes
    ctrl.move_row(ctrl._generation - 1, old, current, "m1.w1", 0)
    assert state.writes == writes


@pytest.fixture
def layout_editor(host, monkeypatch, request):
    """The real Qt controls, rails and row layouts, with project storage and tasks isolated."""
    ctrl, state, project, dock, driver = host
    if getattr(request, "param", None) == "legacy":
        monkeypatch.setattr(project, "aboutToBeCleared", None)
    editor_module = importlib.import_module(PKG + ".ui.controllers.layout_editor")
    rows_module = importlib.import_module(PKG + ".ui.layout.widget_rows")
    rail_module = importlib.import_module(PKG + ".ui.widgets.section_rail")
    entries = {}
    project.readEntry = lambda scope, key, default="": (entries.get((scope, key), default), (scope, key) in entries)
    project.writeEntry = lambda scope, key, text: (entries.__setitem__((scope, key), text) or True)
    project.removeEntry = lambda scope, key: entries.pop((scope, key), None) is not None
    monkeypatch.setattr(editor_module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.modules.pages_store"), "QgsProject",
                        types.SimpleNamespace(instance=lambda: project))
    dock.dockWidgetContents = QtWidgets.QWidget(dock)
    outer = QtWidgets.QVBoxLayout(dock.dockWidgetContents)
    dock.select_tabTools_index = Mock()
    dock.launchTaskEvent = Mock()
    dock.frame_exploring = QtWidgets.QWidget(dock.dockWidgetContents)
    dock._fm_sections._pages["exploring"] = dock.frame_exploring
    dock._icon_manager.dockwidget = dock
    for zone in ("top", "bottom"):
        rail = rail_module.make_rail(dock.dockWidgetContents, icons=dock._icon_manager)
        setattr(dock._fm_sections, zone + "_rail", rail)
        outer.addWidget(rail)
    dock._fm_rails = [dock._fm_sections.top_rail, dock._fm_sections.bottom_rail]
    dock._fm_sections.top_rail.set_sections(["exploring"])
    for section, pairs in (("filtering", rows_module.FILTERING_PAIRS),
                           ("exporting", rows_module.EXPORTING_PAIRS)):
        page = QtWidgets.QWidget(dock.dockWidgetContents)
        setattr(dock, section.upper(), page)
        dock._fm_sections._pages[section] = page
        content = QtWidgets.QHBoxLayout(page)
        key_widget = QtWidgets.QWidget(page)
        keys = QtWidgets.QVBoxLayout(key_widget)
        values = QtWidgets.QVBoxLayout()
        content.addWidget(key_widget)
        content.addLayout(values, 1)
        setattr(dock, "widget_" + section + "_keys", key_widget)
        setattr(dock, "verticalLayout_" + section + "_keys", keys)
        setattr(dock, "verticalLayout_" + section + "_values", values)
        for n, (button_name, control_name) in enumerate(pairs):
            button = QtWidgets.QPushButton(page)
            button.setObjectName(button_name)
            button.setCheckable(True)
            button.setChecked(True)
            setattr(dock, button_name, button)
            keys.addWidget(button)
            if section == "filtering" and n == 4:
                row = QtWidgets.QHBoxLayout()
                row.setObjectName("horizontalLayout_filtering_values_buttons")
                control = QtWidgets.QDoubleSpinBox(page)
                control.setValue(25)
                setattr(dock, "horizontalLayout_filtering_values_buttons", row)
                row.addWidget(control)
                dock.comboBox_filtering_buffer_type = QtWidgets.QComboBox(page)
                dock.comboBox_filtering_buffer_type.addItems(["Round", "Square"])
                row.addWidget(dock.comboBox_filtering_buffer_type)
                dock.mQgsSpinBox_filtering_buffer_segments = QtWidgets.QSpinBox(page)
                dock.mQgsSpinBox_filtering_buffer_segments.setValue(8)
                row.addWidget(dock.mQgsSpinBox_filtering_buffer_segments)
                values.addLayout(row)
            elif section == "exporting" and n in (4, 5):
                row = QtWidgets.QHBoxLayout()
                suffix = "output_folder" if n == 4 else "zip"
                batch = QtWidgets.QCheckBox(page)
                batch.setChecked(True)
                setattr(dock, "checkBox_batch_exporting_" + suffix, batch)
                row.addWidget(batch)
                control = QtWidgets.QLineEdit(str(n), page)
                row.addWidget(control)
                values.addLayout(row)
            else:
                control = QtWidgets.QLineEdit(str(n), page)
                values.addWidget(control)
            control.setObjectName(control_name)
            setattr(dock, control_name, control)
        outer.addWidget(page)
    dock._fm_sections.bottom_rail.set_sections(["filtering", "module_m1", "exporting"])
    editor = editor_module.LayoutEditor(dock)
    dock._fm_layout_editor = editor
    yield editor, ctrl, state, project, dock, entries
    editor.teardown()
    del dock._fm_layout_editor


def test_widget_editing_is_required_for_rows_but_not_for_panel_drags(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert not editor.editing and not entries
    assert dock._fm_sections.bottom_rail.takes("filtering", dock._fm_sections.bottom_rail)
    assert not editor.move_row("filtering.buffer", "module_m1", 0)
    assert editor.begin()
    assert dock._fm_sections.bottom_rail.takes("filtering", dock._fm_sections.bottom_rail)
    QTest = importlib.import_module(BINDING + ".QtTest").QTest
    button = dock.pushButton_checkable_filtering_buffer_value
    was = button.isChecked()
    QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
    assert button.isChecked() == was
    assert not dock.mQgsDoubleSpinBox_filtering_buffer_value.isEnabled()
    editor.finish()
    assert dock.mQgsDoubleSpinBox_filtering_buffer_value.isEnabled()


def test_pencil_opens_a_session_of_the_panel_in_use_and_done_ends_it(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.toggle.click()
    host = editor.editing_host
    assert editor.toggle.isChecked() and host is not None and host == editor.panel_to_edit()
    assert [key for key in ("exploring", "filtering", "exporting", "module_m1") if editor.is_editing(key)] == [host]
    editor.toggle.click()  # shows the way out, does not leave
    assert editor.toggle.isChecked() and editor.editing
    editor.finish_button.click()
    assert not editor.toggle.isChecked() and not editor.editing


@pytest.mark.parametrize("exit_button", ["finish_button", "abandon_button"])
def test_scoped_exploring_editing_keeps_exit_buttons_enabled(layout_editor, exit_button):
    editor, ctrl, state, project, dock, entries = layout_editor
    page = dock.frame_exploring
    dock._fm_sections._pages["exploring"] = page
    QtWidgets.QVBoxLayout(page)
    active = QtWidgets.QLineEdit(page)
    inactive = QtWidgets.QLineEdit(page)
    inactive.setEnabled(False)
    page.layout().addWidget(active)
    page.layout().addWidget(inactive)
    for _ in range(2):
        assert editor.begin_panel("exploring")
        editor.sync()  # a refresh must keep the controls usable, too
        assert page.isEnabled() and editor.toolbar.isEnabled()
        assert not active.isEnabled() and not inactive.isEnabled()
        getattr(editor, exit_button).click()
        assert not editor.editing
        assert active.isEnabled() and not inactive.isEnabled()


def test_frozen_actions_stay_disabled_and_come_back_as_their_rules_say(layout_editor):
    """Audit 2026-12-06 (E4): business code re-enabled Unfilter and Compare in the middle of a session, and Done put
    back the state they had at its start."""
    editor, ctrl, state, project, dock, entries = layout_editor
    unfilter = dock.pushButton_action_unfilter
    compare = dock.pushButton_action_compare = QtWidgets.QPushButton(dock)
    business = {"filtered": True, "pinned": True}
    dock.select_tabTools_index = Mock(side_effect=lambda: unfilter.setEnabled(business["filtered"]))
    dock._controller_integration = types.SimpleNamespace(compare_controller=types.SimpleNamespace(
        _sync_button=lambda: compare.setEnabled(business["pinned"])))
    assert unfilter.isEnabled() and compare.isEnabled()
    assert editor.begin_panel("filtering")
    assert not unfilter.isEnabled() and not compare.isEnabled()
    for button in (unfilter, compare):  # set_widgets_enabled_state, the unfilter menu, Compare following Undo
        button.setEnabled(True)
        assert not button.isEnabled()
    business.update(filtered=False, pinned=False)  # unfiltered, unpinned: disables no one can see, they already are
    unfilter.setEnabled(False)
    compare.setEnabled(False)
    assert editor.finish()
    assert not unfilter.isEnabled() and not compare.isEnabled()
    assert editor.begin_panel("filtering")
    business.update(filtered=True)
    unfilter.setEnabled(True)
    editor.abandon()
    assert unfilter.isEnabled() and not compare.isEnabled()
    unfilter.setEnabled(False)  # no session: business code is obeyed at once
    assert not unfilter.isEnabled()


def test_a_session_on_a_panel_asks_the_panels_window_for_its_dashboard(layout_editor):
    """In the window of panels, the rows of the panel edited are not left under the map of the relations
    (ui/layout/section_panels.py ``show_dashboard``)."""
    editor, _ctrl, _state, _project, dock, _entries = layout_editor
    asked = []
    dock._fm_panels = types.SimpleNamespace(groups=lambda: (), show_dashboard=asked.append)
    assert editor.begin_panel("module_m1") and asked == ["module_m1"]
    assert editor.begin_panel("module_m1")  # asked for again during its session: its rows in view again
    assert asked == ["module_m1", "module_m1"]
    assert editor.finish()


def test_editing_uses_drag_handles_without_repeated_move_buttons(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert editor.exploring_button.isHidden()
    # In place and greyed until a change (friction 12 of the audit of 2026-12-08).
    assert not editor.undo_button.isEnabled() and not editor.redo_button.isEnabled()
    assert not editor.inspector.findChildren(QtWidgets.QPushButton)
    assert not editor.inspector.findChildren(QtWidgets.QComboBox)
    tools = ctrl.tab("m1").findChildren(QtWidgets.QWidget, "widget_module_row_tools")
    for bar in tools:
        visible = [button for button in bar.findChildren(QtWidgets.QPushButton) if not button.isHidden()]
        assert len(visible) == 3
        assert any("_fold_" in button.objectName() for button in visible)
        assert any("_edit_" in button.objectName() for button in visible)
        assert any("_remove_" in button.objectName() for button in visible)
    grip = editor.rows["m1.w1"].holder.findChild(QtWidgets.QPushButton, "toolButton_layout_row_grip")
    assert not grip.isHidden()
    before = editor.positions()["module_m1"]
    assert editor.move_row("m1.w2", "module_m1", 0)
    assert not editor.undo_button.isHidden()
    assert editor.positions()["module_m1"] == list(reversed(before))
    editor._confirm_discard = lambda: True  # the button asks when something changed
    editor.abandon_button.click()
    assert not editor.editing and editor.positions()["module_m1"] == before


def test_panel_scoped_editing_keeps_other_widgets_live_and_discard_preserves_other_panels(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    first, second = ctrl.tab("m1"), ctrl.tab("m2")
    assert editor.begin_panel("module_m1")
    assert editor.toolbar.parentWidget() is first and editor.inspector.parentWidget() is first
    assert not first.control("m1.w2").isEnabled() and second.control("m2.w2").isEnabled()
    assert dock.mQgsDoubleSpinBox_filtering_buffer_value.isEnabled()
    assert not editor.move_row("filtering.buffer", "module_m1", 0)
    second.control("m2.w2").low.setValue(7)
    second.flush()
    dock._fm_sections.bottom_rail.move("module_m2", 0)
    editor.sections_changed()
    editor.abandon()
    assert ctrl.tab("m2").widgets()[1]["low"] == 7
    assert dock._fm_sections.bottom_rail.sections()[0] == "module_m2"
    assert editor.toolbar.parentWidget() is dock.dockWidgetContents


def test_scoped_row_drop_keeps_edit_controls_with_the_destination_and_discard_restores_placement(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin_panel("module_m1")
    ctrl.tab("m2").control("m2.w2").low.setValue(7)
    ctrl.tab("m2").flush()
    assert editor.move_row("m1.w2", "module_m2", 0)
    assert editor.editing_host == "module_m2" and editor.toolbar.parentWidget() is ctrl.tab("m2")
    assert editor.finish_button.isEnabled() and editor.abandon_button.isEnabled()
    editor._confirm_discard = lambda: True  # the button asks when something changed
    editor.abandon_button.click()
    assert not editor.editing and editor.host_of("m1.w2") == "module_m1"
    assert ctrl.tab("m2").widgets()[1]["low"] == 7


def test_creation_opens_a_scoped_edit_session_on_the_new_panel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    dialog = ctrl.edit_module()
    dialog.title.setText("New panel")
    dialog.submitted.emit()
    assert not dialog.isVisible()
    assert editor.editing_host == "module_m2" and editor.toolbar.parentWidget() is ctrl.tab("m2")
    editor.finish_button.click()
    assert not editor.editing


def test_canceling_panel_creation_opens_no_edit_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dialog = ctrl.edit_module()
    assert not editor.editing
    dialog.reject()
    assert not editor.editing and len(ctrl.modules()) == 1


def test_creation_from_outside_a_session_edits_the_new_empty_panel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dialog = ctrl.edit_module()
    dialog.title.setText("New panel")
    dialog.submitted.emit()
    assert not dialog.isVisible() and not dialog.error.text()
    assert editor.editing_host == "module_m2" and not ctrl.tab("m2").widgets()


def test_configure_of_the_chip_menu_enters_only_its_panel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.menu_command("m1", "configure")
    assert editor.is_editing("module_m1") and not editor.is_editing("filtering")
    editor.finish()
    assert not editor.editing


def test_native_buffer_moves_with_its_original_button_type_segments_and_signals(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    button, spin = dock.pushButton_checkable_filtering_buffer_value, dock.mQgsDoubleSpinBox_filtering_buffer_value
    shape, segments = dock.comboBox_filtering_buffer_type, dock.mQgsSpinBox_filtering_buffer_segments
    said = []
    spin.valueChanged.connect(said.append)
    assert editor.begin()
    assert editor.move_row("filtering.buffer", "module_m1", 0)
    assert editor.positions()["module_m1"][0] == "filtering.buffer"
    assert editor.rows["filtering.buffer"].owner == "filtering"
    assert editor.rows["filtering.buffer"].button is button
    assert editor.rows["filtering.buffer"].control.layout().itemAt(0).layout() is dock.horizontalLayout_filtering_values_buttons
    assert spin is dock.mQgsDoubleSpinBox_filtering_buffer_value
    assert shape is dock.comboBox_filtering_buffer_type and segments.value() == 8
    assert button.parentWidget() is ctrl.tab("m1").keys
    editor.finish()
    spin.setValue(40)
    assert said == [40] and spin.value() == 40
    dock.launchTaskEvent.assert_not_called()
    assert ("FilterMate", "ui_layout") in entries


def test_layout_history_restores_row_and_button_together_without_touching_filter_state(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    original = editor.rows["filtering.buffer"].button
    editor.move_row("filtering.buffer", "exporting", 1)
    assert editor.host_of("filtering.buffer") == "exporting"
    editor.undo()
    assert editor.host_of("filtering.buffer") == "filtering"
    assert editor.rows["filtering.buffer"].button is original
    editor.redo()
    assert editor.host_of("filtering.buffer") == "exporting"
    editor.abandon()
    assert not editor.editing and editor.host_of("filtering.buffer") == "filtering"
    assert editor.rows["filtering.buffer"].button is original
    assert not state.data[0]["applied"]
    dock.launchTaskEvent.assert_not_called()


def test_custom_row_keeps_its_original_layer_values_and_owner_when_shown_in_filtering(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    tab = ctrl.tab("m1")
    control, button = tab.control("m1.w2"), tab._views["m1.w2"][0]
    control.low.setValue(4)
    control.flush()
    editor.begin()
    editor.move_row("m1.w2", "filtering", 0)
    editor.finish()
    assert control is tab.control("m1.w2")
    assert control.low.value() == 4
    assert button.parentWidget() is dock.widget_filtering_keys
    control.low.setValue(7)
    control.flush()
    assert state.data[0]["rows"][1]["low"] == 7
    assert editor.host_of("m1.w2") == "filtering"
    assert editor.rows["m1.w2"].owner == "module_m1"


def test_mixed_tab_order_is_saved_and_survives_module_metadata_updates(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    dock._fm_sections.bottom_rail.move("module_m1", 0)
    editor.sections_changed()
    ctrl.rename("m1", "Renamed")
    assert dock._fm_sections.bottom_rail.sections() == ["module_m1", "filtering", "exporting"]
    stored = json.loads(entries[("FilterMate", "ui_layout")])
    assert stored["rails"]["bottom"] == ["module_m1", "filtering", "exporting"]


def test_module_stack_change_saves_the_resulting_panel_membership(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    groups = [["module_m1"]]
    dock._fm_panels = types.SimpleNamespace(groups=lambda: tuple(tuple(group) for group in groups))
    change = dock._fm_sections.change_section

    def move_section(key, **options):
        # DockSections.change_section brings a detached page home before moving
        # it between stacks. Its panel membership is an output of that change.
        groups.clear()
        return change(key, **options)

    monkeypatch.setattr(dock._fm_sections, "change_section", move_section)
    editor.begin()
    ctrl.move("m1", "top")
    assert editor.capture()["panels"] == []
    assert editor._state["panels"] == []
    assert json.loads(entries[("FilterMate", "ui_layout")])["panels"] == []
    assert "module_m1" in editor._state["rails"]["top"]
    assert "module_m1" not in editor._state["rails"]["bottom"]
    dock.launchTaskEvent.assert_not_called()


def test_project_reload_restores_portals_and_exits_editing_without_business_actions(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    button = dock.pushButton_checkable_filtering_buffer_value
    editor.move_row("filtering.buffer", "module_m1", 0)
    project.readProject.emit()
    assert not editor.editing
    assert editor.host_of("filtering.buffer") == "module_m1"
    assert editor.rows["filtering.buffer"].button is button
    assert button.parentWidget() is ctrl.tab("m1").keys
    dock.launchTaskEvent.assert_not_called()


def test_next_project_does_not_inherit_the_previous_projects_row_placement(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    editor.move_row("filtering.buffer", "module_m1", 0)
    entries.clear()
    state.data = [module()]
    project.readProject.emit()
    assert not editor.editing and editor.host_of("filtering.buffer") == "filtering"
    assert not entries


def test_empty_project_does_not_inherit_native_rail_order_from_the_previous_project(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    dock._fm_sections.bottom_rail.move("exporting", 0)
    editor.sections_changed()
    entries.clear()
    state.data = []
    project.readProject.emit()
    assert dock._fm_sections.bottom_rail.sections() == ["filtering", "exporting"]
    assert not entries and not editor.history.undo_stack


def test_future_project_layout_refuses_editing_and_is_never_overwritten(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    entries[("FilterMate", "ui_layout")] = '{"version":42,"data":"future"}'
    project.readProject.emit()
    assert not editor.begin()
    assert entries[("FilterMate", "ui_layout")] == '{"version":42,"data":"future"}'


def test_editing_blocks_module_execution_and_applied_tab_deletion(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    state.data[0]["applied"] = {"L": {"print": "before", "conditions": ["n > 1"]}}
    editor.begin()
    assert ctrl.run("m1", "filter") is None
    assert ctrl.run("m1", "unfilter") is None
    with pytest.raises(model.ModuleError, match=r"Finish editing the layout \(Done\)"):
        ctrl.delete("m1")
    assert state.data[0]["applied"]["L"]["print"] == "before"


def test_native_context_actions_bypass_the_custom_tabs_dispatch_explicitly(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    context = importlib.import_module(PKG + ".ui.layout.action_context")
    ctrl.section_opened("module_m1")
    dock.launchTaskEvent.side_effect = lambda *_: context.active_module_id(dock)
    editor.begin()
    editor.move_row("filtering.buffer", "module_m1", 0)
    editor.finish()
    observed = []
    dock.launchTaskEvent.side_effect = lambda *_: observed.append(context.active_module_id(dock))
    editor.invoke("filtering", "filter")
    assert observed == [None] and editor._context is None


def test_export_folder_keeps_its_batch_checkbox_and_receives_an_explicit_export_action(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    batch, path = dock.checkBox_batch_exporting_output_folder, dock.lineEdit_exporting_output_folder
    path.setText("/tmp/deliverable.gpkg")
    editor.begin()
    editor.move_row("exporting.folder", "module_m1", 0)
    editor.finish()
    holder = editor.rows["exporting.folder"].holder
    assert holder.isAncestorOf(batch) and holder.isAncestorOf(path)
    assert batch.isChecked() and path.text() == "/tmp/deliverable.gpkg"
    assert ctrl.tab("m1").findChild(QtWidgets.QPushButton, "pushButton_layout_context_exporting_export") is not None
    dock.launchTaskEvent.assert_not_called()


def test_layout_preserves_the_source_chooser_lent_to_exploring_when_filtering_is_off(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    source = editor.rows["filtering.source"]
    lent = QtWidgets.QWidget(dock.frame_exploring)
    line = QtWidgets.QHBoxLayout(lent)
    line.addWidget(source.button)
    line.addWidget(dock.comboBox_filtering_current_layer)
    dock._fm_sections._source_row = lent
    editor.sync()
    editor.move_row("filtering.buffer", "exporting", 0)
    assert source.button.parentWidget() is lent
    assert dock.comboBox_filtering_current_layer.parentWidget() is lent
    assert not editor.move_row("filtering.source", "exporting", 0)
    editor._start_drag("filtering.source")
    assert not editor._dragging
    assert not editor.handle_widget_command("up", "filtering.source")
    dock._fm_sections._source_row = None
    source.control.layout().addWidget(dock.comboBox_filtering_current_layer)
    editor.sync()
    assert source.button.parentWidget() is dock.widget_filtering_keys
    assert editor.host_of("filtering.source") == "filtering"


def test_a_single_section_drag_is_one_layout_undo_even_with_metadata_changes(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    before = editor._snapshot()
    editor.section_drag_started()
    dock._fm_sections.bottom_rail.move("module_m1", 0)
    editor.sections_changed()
    ctrl.rename("m1", "Dragged tab")
    editor.section_drag_finished()
    assert len(editor.history.undo_stack) == 1
    editor.undo()
    assert editor._snapshot() == before


def test_failed_project_write_shows_its_error_then_done_still_ends_the_session(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = []
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_warning_with_action", lambda *args, **_kw: shown.append(args) or object())
    editor.begin()
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    editor.move_row("filtering.buffer", "exporting", 0)
    assert editor._save_error and editor.mode_label.text() == editor._save_error
    assert editor.finish() is True and not editor.editing  # the layout stays on screen, Retry offered
    assert editor.host_of("filtering.buffer") == "exporting" and len(shown) == 1
    assert not entries


def test_failed_discard_ends_the_session_and_retry_saves_the_restored_layout(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    shown = []
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_warning_with_action", lambda *args, **_kw: shown.append(args) or object())
    editor._write()  # a project with a layout of its own: without one, Discard has nothing to write
    editor.begin()
    editor.move_row("filtering.buffer", "exporting", 0)
    saved = entries.copy()
    write = project.writeEntry
    monkeypatch.setattr(project, "writeEntry", lambda *_: False)
    assert editor.abandon() is True and not editor.editing
    assert editor.host_of("filtering.buffer") == "filtering"
    assert entries == saved and len(shown) == 1
    monkeypatch.setattr(project, "writeEntry", write)
    assert shown[0][2]() is True  # Retry
    assert json.loads(entries[("FilterMate", "ui_layout")])["rows"] == {}
    dock.launchTaskEvent.assert_not_called()


def test_project_switch_during_a_section_drag_cancels_its_late_detachment(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    rail = dock._fm_sections.bottom_rail
    detached = Mock()
    rail.dropped_out.connect(detached)
    catcher = types.SimpleNamespace(watch=Mock(), unwatch=Mock(), deleteLater=Mock(),
                                    place=QtCore.QPoint(100, 100))
    monkeypatch.setattr(rail, "catcher", lambda *_: catcher)
    cancelled = Mock()
    monkeypatch.setattr(QtGui.QDrag, "cancel", cancelled)

    def switch_project(_drag, _action):
        project.readProject.emit()

    monkeypatch.setattr(QtGui.QDrag, "exec", switch_project)
    rail._drag(rail.chip("module_m1"))
    cancelled.assert_called_once_with()
    detached.assert_not_called()
    assert not entries and not editor.editing and not rail._row_timer.isActive()
    assert not editor.history.undo_stack
    catcher.unwatch.assert_called_once_with()
    catcher.deleteLater.assert_called_once_with()


def test_removing_a_destination_returns_native_and_custom_guests_to_their_owners(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    ctrl.create("Destination")
    native = editor.rows["filtering.buffer"]
    custom = ctrl.tab("m1").control("m1.w2")
    editor.move_row(native.key, "module_m2", 0)
    editor.move_row("m1.w2", "module_m2", 1)
    ctrl.delete("m2")
    _APP.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert native.button.parentWidget() is dock.widget_filtering_keys
    assert editor.host_of(native.key) == "filtering"
    assert editor.host_of("m1.w2") == "module_m1"
    assert ctrl.tab("m1").control("m1.w2") is custom
    assert native.control.isAncestorOf(dock.comboBox_filtering_buffer_type)
    dock.launchTaskEvent.assert_not_called()


def test_driver_refresh_keeps_a_borrowed_row_attached_to_its_visual_destination(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    editor.move_row("m1.w2", "exporting", 0)
    editor.finish()
    control = ctrl.tab("m1").control("m1.w2")
    ctrl.tab("m1").set_widgets(ctrl.tab("m1").widgets())
    assert ctrl.tab("m1").control("m1.w2") is control
    assert editor.host_of("m1.w2") == "exporting"
    assert editor.rows["m1.w2"].button.parentWidget() is dock.widget_exporting_keys


def test_early_indicator_reset_cannot_write_old_layout_into_the_next_project(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    editor.move_row("filtering.buffer", "module_m1", 0)
    entries.clear()
    editor.before_project_change()  # WidgetsDriver is connected before ModulesController.
    ctrl.tab("m1").set_widgets(ctrl.tab("m1").widgets())
    assert not entries
    project.readProject.emit()
    assert editor.host_of("filtering.buffer") == "filtering" and not entries


@pytest.mark.parametrize("layout_editor", ["modern", "legacy"], indirect=True)
def test_project_clear_is_guarded_before_layer_removal_refreshes_old_hosts(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    editor.move_row("filtering.buffer", "module_m1", 0)
    editor.set_exploring_tools("vector", ["zoom"])
    old_tab = ctrl.tab("m1")
    getattr(project, editor._early_project_signal).emit()
    # QGIS clears custom entries, then removes layers: the driver can refresh an
    # old tab before cleared/readProject tells ModulesController to replace it.
    entries.clear()
    state.data = []
    old_tab.set_widgets(old_tab.widgets())
    assert not entries
    project.cleared.emit()
    assert not entries and editor.exploring_hidden("vector") is None
    assert editor.host_of("filtering.buffer") == "filtering"
    dock.launchTaskEvent.assert_not_called()


@pytest.mark.parametrize("layout_editor", ["legacy"], indirect=True)
def test_legacy_remove_all_layers_releases_its_guard_without_a_project_switch(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    editor.begin()
    editor.move_row("filtering.buffer", "module_m1", 0)
    project.removeAll.emit()
    assert editor._project_changing
    _APP.processEvents()
    assert not editor._project_changing and not editor.editing
    assert editor.host_of("filtering.buffer") == "module_m1"
    assert editor.begin()
    dock.launchTaskEvent.assert_not_called()


@pytest.fixture
def exploring_editor(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    choices = importlib.import_module(PKG + ".ui.controllers.exploring_tool_choice")
    extras = importlib.import_module(PKG + ".ui.controllers.coverage_dock_extras")
    layout_module = importlib.import_module(PKG + ".ui.layout.mockup_layout")
    rail = dock.widget_exploring_keys = QtWidgets.QWidget(dock.frame_exploring)
    column = dock.verticalLayout_exploring_content = QtWidgets.QVBoxLayout(rail)
    for key, name in choices.LAYOUT_BUTTONS["vector"].items():
        button = QtWidgets.QPushButton(key, rail)
        button.setObjectName(name)
        button.setCheckable(key in choices.MODES)
        button.setChecked(key in choices.MODES)
        button.setVisible(key not in choices.SHORTCUTS["vector"] and key != "stream_copy")
        setattr(dock, name, button)
        column.addWidget(button)
    policy = types.SimpleNamespace(dockwidget=dock, _rail_kind="vector", _connect_rail_menu=Mock(),
                                   _guarded=lambda fn, *args: fn(*args), _put_tool_down=Mock(),
                                   _stream_copy_state='')
    policy._tool_button = lambda name: getattr(dock, name, None)
    policy.hidden_tools = types.MethodType(extras.CoverageDockExtras.hidden_tools, policy)
    policy.modes_in_menu = lambda _kind: frozenset()  # the rails: Link has its button
    policy.layout_hidden_tools = types.MethodType(extras.CoverageDockExtras.layout_hidden_tools, policy)
    dock.apply_exploring_tools = types.MethodType(extras.CoverageDockExtras.apply_tool_choice, policy)
    dock._fm_rail_packer = layout_module._RailPacker(rail, column, dock)
    yield editor, ctrl, state, project, dock, entries, choices, policy


def test_exploring_button_choice_preserves_toggle_modes_and_filter_criteria(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    linked = dock.pushButton_checkable_exploring_linking_widgets
    followed = dock.pushButton_checkable_exploring_tracking
    said = []
    linked.toggled.connect(said.append)
    editor.begin()
    assert editor.set_exploring_tools("vector", ["link", "follow", "zoom"])
    assert linked.isHidden() and followed.isHidden() and dock.pushButton_exploring_zoom.isHidden()
    assert linked.isChecked() and followed.isChecked() and not said
    dock.launchTaskEvent.assert_not_called()
    assert not state.data[0]["applied"]
    editor.undo()
    assert not linked.isHidden() and linked.isChecked() and not said


def test_exploring_buttons_can_all_be_hidden_and_recovered_from_the_shared_editor(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    editor.begin()
    names = choices.tools.tools_of("vector")
    editor.set_exploring_tools("vector", names)
    assert all(getattr(dock, name).isHidden() for name in choices.BUTTONS["vector"].values())
    assert editor.toggle.isEnabled()
    dialog = editor.show_exploring_tools()
    zoom = next(editor._tool_list.item(i) for i in range(editor._tool_list.count())
                if editor._tool_list.item(i).data(QtCore.Qt.ItemDataRole.UserRole) == "zoom")
    zoom.setCheckState(QtCore.Qt.CheckState.Checked)
    assert not dock.pushButton_exploring_zoom.isHidden()
    assert dialog.windowModality() == QtCore.Qt.WindowModality.NonModal


def test_exploring_order_is_applied_to_the_original_buttons_and_is_undoable(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    original = dock.pushButton_exploring_reset_layer_properties
    editor.begin()
    editor.set_exploring_tools("vector", [], ["reset", "identify", "zoom"])
    buttons = [dock.verticalLayout_exploring_content.itemAt(i).widget()
               for i in range(dock.verticalLayout_exploring_content.count())
               if dock.verticalLayout_exploring_content.itemAt(i).widget() is not None]
    assert buttons[0] is original
    editor.undo()
    buttons = [dock.verticalLayout_exploring_content.itemAt(i).widget()
               for i in range(dock.verticalLayout_exploring_content.count())
               if dock.verticalLayout_exploring_content.itemAt(i).widget() is not None]
    assert buttons[0] is dock.pushButton_exploring_zoom


def test_moving_a_rail_button_leaves_visibility_inherited(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    choices_by_name = choices.BUTTONS["vector"]
    zoom, identify = choices_by_name["zoom"], choices_by_name["identify"]
    editor.begin()
    assert editor.move_exploring_item("buttons", "vector", identify, zoom, [zoom, identify])
    assert json.loads(entries[("FilterMate", "ui_layout")])["exploring"]["vector"]["order"][0] == "identify"
    project.readProject.emit()
    assert editor.exploring_order("vector")[0] == "identify"
    assert editor.exploring_hidden("vector") is None


@pytest.mark.parametrize("kind, shortcut", [("vector", "polygon"), ("raster", "zone"), ("point_cloud", "view_3d")])
def test_exploring_chooser_pins_optional_tools_and_preserves_legacy_defaults(exploring_editor, monkeypatch, kind, shortcut):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    monkeypatch.setitem(sys.modules, "qgis.PyQt.QtSvg", importlib.import_module(BINDING + ".QtSvg"))
    entries[("FilterMate", "ui_layout")] = json.dumps({"version": 1, "exploring": {kind: {"hidden": []}}})
    project.readProject.emit()
    editor.show_exploring_tools()
    editor._tool_kind.setCurrentIndex(editor._tool_kind.findData(kind))
    items = {editor._tool_list.item(i).data(QtCore.Qt.ItemDataRole.UserRole): editor._tool_list.item(i)
             for i in range(editor._tool_list.count())}
    checked, unchecked = QtCore.Qt.CheckState.Checked, QtCore.Qt.CheckState.Unchecked
    assert set(items) == set(choices.LAYOUT_BUTTONS[kind])
    assert items["zoom"].checkState() == checked and items["more"].checkState() == checked
    assert items["reset"].checkState() == unchecked and items[shortcut].checkState() == unchecked
    assert all(not item.icon().isNull() for item in items.values())
    items[shortcut].setCheckState(checked)
    items["reset"].setCheckState(checked)
    if kind == "vector":
        table = choices.LAYOUT_BUTTONS[kind]
        assert not getattr(dock, table[shortcut]).isHidden()
        assert editor.move_exploring_item("buttons", kind, table[shortcut], table["zoom"],
                                         [table["zoom"], table[shortcut]])
        assert editor.exploring_order(kind)[0] == shortcut
    editor.finish()
    project.readProject.emit()
    assert set(editor.exploring_shortcuts(kind)) == {"reset", shortcut}
    assert "zoom" not in editor.exploring_layout_hidden(kind)
    editor.show_exploring_tools()
    editor._tool_kind.setCurrentIndex(editor._tool_kind.findData(kind))
    editor._default_tools()
    assert shortcut in editor.exploring_layout_hidden(kind) and "reset" in editor.exploring_layout_hidden(kind)


@pytest.mark.parametrize("kind", ["vector", "raster", "point_cloud"])
def test_exploring_group_order_restores_the_original_controls_and_layout(layout_editor, kind):
    editor, ctrl, state, project, dock, entries = layout_editor
    page = dock.frame_exploring
    root = QtWidgets.QVBoxLayout(page)
    dock.verticalLayout_exploring_tabs_content = root
    layout = root
    if kind != "vector":
        panel = QtWidgets.QWidget(page)
        panel.setObjectName(f"widget_{kind}_exploring_panel")
        root.addWidget(panel)
        layout = QtWidgets.QVBoxLayout(panel)
        dock._controller_integration = types.SimpleNamespace(coverage_controller=types.SimpleNamespace(
            rail=lambda: types.SimpleNamespace(rail_kind=lambda: kind)))
    default = editor.exploring_group_order(kind)
    groups = []
    for name in default:
        group = QtWidgets.QGroupBox(name)
        group.setObjectName(name)
        group.setCheckable(True)
        group.setChecked(True)
        groups.append(group)
        layout.addWidget(group, len(groups))
    separator = QtWidgets.QLabel("Fixed item")
    layout.insertWidget(1, separator)
    control = QtWidgets.QLineEdit("Preserved value", groups[-1])
    editor.begin()
    assert groups[-1].isEnabled() and not control.isEnabled()
    assert editor.move_exploring_item("groups", kind, default[-1], default[0], default)
    assert layout.itemAt(0).widget() is groups[-1] and layout.stretch(0) == len(groups)
    assert layout.itemAt(1).widget() is separator
    editor.undo()
    assert layout.itemAt(0).widget() is groups[0]
    editor.redo()
    editor.finish()
    project.readProject.emit()
    assert layout.itemAt(0).widget() is groups[-1]
    assert groups[-1].isChecked() and control.isEnabled() and control.text() == "Preserved value"
    assert editor.exploring_hidden(kind) is None


def test_project_exploring_choices_reopen_without_changing_their_toggle_states(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    editor.begin()
    editor.set_exploring_tools("vector", ["link", "zoom"])
    editor.set_exploring_tools("raster", ["preview", "pipette"])
    editor.finish()
    project.readProject.emit()
    assert not editor.editing and dock.pushButton_exploring_zoom.isHidden()
    assert dock.pushButton_checkable_exploring_linking_widgets.isChecked()
    assert editor.exploring_hidden("raster") == {"preview", "pipette"}
    assert editor.exploring_hidden("point_cloud") is None
    dock.launchTaskEvent.assert_not_called()


@pytest.mark.parametrize("kind", ["vector", "raster", "point_cloud"])
def test_exploring_order_and_visibility_are_independent_for_each_kind(exploring_editor, kind):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    editor.begin()
    order = list(reversed(choices.LAYOUT_BUTTONS[kind]))
    editor.set_exploring_tools(kind, ["zoom", "more"], order)
    stored = json.loads(entries[("FilterMate", "ui_layout")])
    assert stored["exploring"][kind]["order"] == order
    assert set(stored["exploring"][kind]["hidden"]) == {"zoom", "more"}
    for other in ("vector", "raster", "point_cloud"):
        if other != kind:
            assert editor.exploring_hidden(other) is None
    editor.undo()
    assert editor.exploring_hidden(kind) is None
    editor.redo()
    project.readProject.emit()
    assert editor.exploring_order(kind) == order
    assert editor.exploring_hidden(kind) == {"zoom", "more"}
    dock.launchTaskEvent.assert_not_called()


def test_hiding_a_map_tool_calls_the_existing_cleanup_before_hiding_its_button(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    sync = dock.pushButton_checkable_exploring_selecting
    editor.begin()
    policy._put_tool_down.side_effect = lambda kind, key, button: (
        None if not button.isHidden() else pytest.fail("Map tool hidden before cleanup"))
    editor.set_exploring_tools("vector", ["sync", "link", "follow"])
    policy._put_tool_down.assert_called_once_with("vector", "sync", sync)
    assert sync.isHidden() and sync.isChecked()
    assert dock.pushButton_checkable_exploring_linking_widgets.isChecked()
    assert dock.pushButton_checkable_exploring_tracking.isChecked()
    dock.launchTaskEvent.assert_not_called()


def test_discarding_edits_restores_exploring_buttons_and_closes_the_chooser(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    editor.begin()
    dialog = editor.show_exploring_tools()
    editor.set_exploring_tools("vector", ["zoom"])
    editor.abandon()
    assert dialog.isHidden() and not dock.pushButton_exploring_zoom.isHidden()
    assert editor.exploring_hidden("vector") is None


def test_undo_updates_the_open_exploring_chooser(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    editor.show_exploring_tools()
    first = editor._tool_list.item(0)
    name = first.data(QtCore.Qt.ItemDataRole.UserRole)
    first.setCheckState(QtCore.Qt.CheckState.Unchecked)
    assert name in editor.exploring_hidden("vector")
    editor.undo()
    assert editor._tool_list.item(0).checkState() == QtCore.Qt.CheckState.Checked
    assert editor.exploring_hidden("vector") is None


def test_switching_project_does_not_inherit_the_previous_exploring_buttons(exploring_editor):
    editor, ctrl, state, project, dock, entries, choices, policy = exploring_editor
    editor.begin()
    dialog = editor.show_exploring_tools()
    editor.set_exploring_tools("vector", ["zoom"])
    entries.clear()
    project.readProject.emit()
    assert dialog.isHidden() and not dock.pushButton_exploring_zoom.isHidden()
    assert not entries and editor.exploring_hidden("vector") is None


def test_drop_waits_for_the_drag_to_finish_before_a_source_button_can_be_retired(host, monkeypatch):
    ctrl, state, *_ = host
    source = ctrl.tab("m1")
    drag_module = importlib.import_module(PKG + ".ui.widgets.module_rows_drag")
    called = []
    class Drag:
        def __init__(self, _source):
            pass
        def setMimeData(self, _data):
            pass
        def setPixmap(self, _pixmap):
            pass
        def deleteLater(self):
            pass
        def exec(self, _action):
            assert source._row_drag.running
            source._row_drag._handoff = source._row_drag, "m1.w2", 0
            _APP.processEvents()
            assert source.widgets()[0]["id"] == "m1.w1"
            called.append(True)
    monkeypatch.setattr(drag_module, "QDrag", Drag)
    source._row_drag.start("m1.w2")
    assert called and source.widgets()[0]["id"] == "m1.w1"
    _APP.processEvents()
    assert source.widgets()[0]["id"] == "m1.w2"


def test_custom_buttons_copy_the_live_panel_profile_even_when_detached(tab):
    dock = QtWidgets.QWidget()
    reference = QtWidgets.QPushButton(dock)
    reference.setFixedSize(44, 44)
    reference.setIconSize(QtCore.QSize(24, 24))
    dock.pushButton_checkable_filtering_auto_current_layer = reference
    dock.widget_filtering_keys = QtWidgets.QWidget(dock)
    dock.widget_filtering_keys.setFixedWidth(52)
    tab._icons.dockwidget = dock
    tab.set_editing(True)
    tab.refresh_look()
    for view in tab._views.values():
        assert view[0].minimumSize() == reference.minimumSize()
        assert view[0].maximumSize() == reference.maximumSize()
        assert view[0].iconSize() == reference.iconSize()
    assert tab.keys.width() == 52
    dock.deleteLater()


def test_dropping_a_custom_section_on_the_other_stack_saves_its_project_position(host):
    ctrl, state, _project, dock, _driver = host
    chrome = importlib.import_module(PKG + ".ui.layout.dock_chrome")
    sections = dock._fm_sections
    sections._dock, sections.detached = dock, set()
    sections.on_dropped = Mock()
    sections.top_rail.move, sections.bottom_rail.move = Mock(), Mock()
    assert chrome.DockSections._takes_section(sections, 'module_m1', 'top')
    chrome.DockSections._on_dropped_in(sections, 'module_m1', 0, 'top')
    assert state.data[0]['place'] == 'top'
    sections.top_rail.move.assert_called_once_with('module_m1', 0)
    # Refused (the panel would lose the zone it keeps for its duo, audit of 21/12/2026): said in the panel, as from
    # its menu, and neither its tab nor its place moves. It was said in the log alone.
    ctrl.move = Mock(side_effect=model.ModuleError("Not moved: it would lose its zone."))
    chrome.DockSections._on_dropped_in(sections, 'module_m1', 0, 'bottom')
    assert ctrl.tab('m1').status() == ("Not moved: it would lose its zone.", True)
    assert state.data[0]['place'] == 'top' and sections.bottom_rail.move.call_count == 0
    sections.on_dropped.assert_called_once()
    state.writable = False
    assert not chrome.DockSections._takes_section(sections, 'module_m1', 'bottom')


def test_tab_chips_accept_section_drops_and_open_a_destination_for_row_drops(host):
    ctrl, state, _project, dock, _driver = host
    ctrl.create("Destination", source_id="m1")
    source, target = ctrl.tab("m1"), ctrl.tab("m2")
    rail_module = importlib.import_module(PKG + ".ui.widgets.section_rail")
    rows_drag = importlib.import_module(PKG + ".ui.widgets.module_rows_drag")
    icons = types.SimpleNamespace(dockwidget=dock)
    rail = rail_module.make_rail(dock, accepts=lambda key: key == 'module_m1', icons=icons)
    rail.set_sections(['module_m2'])
    chip = rail.chip('module_m2')
    chosen, moved = [], []
    rail.chosen.connect(chosen.append)
    rail.dropped_in.connect(lambda key, index: moved.append(key))
    mime = QtCore.QMimeData()
    mime.setData(rail_module.SECTION_MIME, b'module_m1')
    event = types.SimpleNamespace(type=lambda: QtCore.QEvent.Type.Drop, mimeData=lambda: mime,
                                  source=lambda: object(), pos=lambda: QtCore.QPoint(1, 1),
                                  setDropAction=Mock(), accept=Mock())
    assert rail._on_chip_event(chip, event) and moved == ['module_m1']
    mime.setData(rows_drag.ROW_MIME, b'm1.w1')
    mime.removeFormat(rail_module.SECTION_MIME)
    event.source = lambda: source
    event.type = lambda: QtCore.QEvent.Type.DragEnter
    assert rail._on_chip_event(chip, event)
    rail._open_row_target()
    assert chosen == ['module_m2']
    event.type = lambda: QtCore.QEvent.Type.Drop
    assert rail._on_chip_event(chip, event)
    assert len(source.widgets()) == 2
    _APP.processEvents()
    assert len(source.widgets()) == 1 and len(target.widgets()) == 3
    assert target.widgets()[-1]['id'] == 'm2.w3'


def test_copying_flushes_pending_input_and_keeps_each_tabs_controls_independent(host):
    ctrl, state, *_ = host
    ctrl.tab("m1").control("m1.w2").low.setValue(6)
    ctrl.create("Copy", source_id="m1")
    assert state.data[0]["rows"][1]["low"] == state.data[1]["rows"][1]["low"] == 6
    assert state.data[1]["rows"][1]["id"] == "m2.w2"
    assert not state.data[1]["applied"]
    ctrl.tab("m2").control("m2.w2").low.setValue(8)
    ctrl.tab("m2").flush()
    assert state.data[0]["rows"][1]["low"] == 6 and state.data[1]["rows"][1]["low"] == 8


def test_configure_reorders_and_removes_rows_without_losing_filter_ownership(host):
    ctrl, state, *_ = host
    module = state.data[0]
    module["rows"][1]["low"] = 3
    module["applied"] = {"L": dict(print="old", conditions=['"n" >= 3'])}
    ctrl.save([module])
    tab = ctrl.tab("m1")
    tab.set_editing(True)
    tab.findChild(QtWidgets.QPushButton, "toolButton_module_row_up_m1_w2").click()
    assert [row["id"] for row in state.data[0]["rows"]] == ["m1.w2", "m1.w1"]
    tab.findChild(QtWidgets.QPushButton, "toolButton_module_row_remove_m1_w2").click()
    assert len(state.data[0]["rows"]) == 1 and state.data[0]["applied"] == module["applied"]
    ctrl.refresh_status()
    assert "Changes to apply" in tab._status.text()


def test_a_project_switch_closes_creation_and_rejects_late_submit(host):
    ctrl, state, project, *_ = host
    editor = ctrl.edit_module()
    editor.title.setText("Old project")
    project.readProject.emit()
    editor.submitted.emit()
    assert not editor.isVisible() and state.writes == 0 and len(state.data) == 1


def test_a_readonly_project_keeps_the_editor_open_and_reports_the_error(host):
    ctrl, state, *_ = host
    editor = ctrl.edit_module()
    editor.title.setText("Other")
    state.writable = False
    editor.submitted.emit()
    assert editor.isVisible() and editor.error.text() and state.writes == 0


def test_closing_an_editor_refreshes_uncovered_indicators_but_not_a_replacement_project(host):
    ctrl, state, project, dock, driver = host
    editor = ctrl.edit_module()
    driver.refresh.reset_mock()
    editor.close()
    _APP.processEvents()
    driver.refresh.assert_called_once_with(prompt=True)
    editor = ctrl.edit_module()
    driver.refresh.reset_mock()
    project.readProject.emit()
    _APP.processEvents()
    driver.refresh.assert_not_called()


def test_widget_edit_retains_bounds_and_order_when_only_its_title_changes(host, monkeypatch):
    ctrl, state, *_ = host
    adapters = importlib.import_module(PKG + ".adapters.modules.rows")
    old = state.data[0]["rows"][1]
    old.update(low=3, high=8)
    ctrl.save(state.data)
    monkeypatch.setattr(adapters, "create_row", lambda modules, module_id, **args:
                        dict(old, id="m1.w99", title=args["title"], low=0, high=10))
    ctrl.save_widget("m1", dict(title="Depth"), "m1.w2")
    saved = state.data[0]["rows"][1]
    assert saved["id"] == "m1.w2" and saved["title"] == "Depth"
    assert saved["low"] == 3 and saved["high"] == 8


def test_widget_edit_keeps_the_fold_of_a_count(host, monkeypatch):
    ctrl, state, *_ = host
    adapters = importlib.import_module(PKG + ".adapters.modules.rows")
    old = state.data[0]["rows"][0]
    old.update(collapsed=True)
    ctrl.save(state.data)
    monkeypatch.setattr(adapters, "create_row", lambda modules, module_id, **args:
                        {key: value for key, value in dict(old, id="m1.w99", title=args["title"]).items()
                         if key != "collapsed"})
    ctrl.save_widget("m1", dict(title="Places"), "m1.w1")
    saved = state.data[0]["rows"][0]
    assert saved["id"] == "m1.w1" and saved["title"] == "Places" and saved["collapsed"] is True


def test_the_row_of_a_count_is_reached_with_the_keyboard_on_its_grip(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    count, span = editor.rows["m1.w1"], editor.rows["m1.w2"]

    def grip_of(row):
        return next(handle for handle in row.handles if handle.objectName() == "toolButton_layout_row_grip")

    # A widget has no button: hidden, it cannot hold the keyboard, and Tab skipped its row.
    assert count.button.isHidden() and editor._key_stop(count) is grip_of(count)
    assert grip_of(count).focusPolicy() == QtCore.Qt.FocusPolicy.StrongFocus
    assert span.button.isHidden() and editor._key_stop(span) is grip_of(span)


def test_widget_editor_offers_the_predicates_of_the_catalog(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    monkeypatch.setattr(editor_module, "QgsVectorLayer", object)
    editor = editor_module.WidgetEditor(project=types.SimpleNamespace(mapLayers=lambda: {}))
    names = [editor.predicates.item(n).data(QtCore.Qt.ItemDataRole.UserRole) for n in range(editor.predicates.count())]
    assert names == ["Intersect", "Contain", "Disjoint", "Equal", "Touch", "Overlap", "Are within", "Cross", "BBOX"]
    assert [editor.predicates.item(n).text() for n in range(editor.predicates.count())] == names
    editor.close()


def test_widget_editor_filters_numeric_fields_and_retains_spatial_target_choices(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")

    class Field:
        def __init__(self, name, numeric):
            self._name, self._numeric = name, numeric

        def name(self):
            return self._name

        def isNumeric(self):
            return self._numeric

        def type(self):
            return 6 if self._numeric else 10  # a number, a text

    class Layer:
        def __init__(self, name):
            self._name = name

        def id(self):
            return self._name

        def name(self):
            return self._name

        def isValid(self):
            return True

        def fields(self):
            return [Field("label", False), Field("depth", True)]

    layers = {name: Layer(name) for name in ("Zones", "Chambers", "Cables")}
    monkeypatch.setattr(editor_module, "QgsVectorLayer", Layer)
    project = types.SimpleNamespace(mapLayers=lambda: layers)
    editor = editor_module.WidgetEditor(project=project)
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    # No widget chosen yet: every field is offered, and the field says which widget suits it.
    assert [editor.field.itemData(n) for n in range(editor.field.count())] == ["label", "depth"]
    assert editor.field.currentData() == "label" and editor.kind.currentData() == "values"
    editor.field.setCurrentIndex(editor.field.findData("depth"))
    assert editor.kind.currentData() == "range" and editor.is_valid()
    assert [editor.field.itemData(n) for n in range(editor.field.count())] == ["label", "depth"]
    editor.field.setCurrentIndex(editor.field.findData("label"))
    assert editor.kind.currentData() == "values"
    # A widget chosen is kept, and the fields follow it.
    editor.kind.setCurrentIndex(editor.kind.findData("range"))
    assert [editor.field.itemData(n) for n in range(editor.field.count())] == ["depth"]
    editor.kind.setCurrentIndex(editor.kind.findData("values"))
    assert [editor.field.itemData(n) for n in range(editor.field.count())] == ["label", "depth"]
    editor.field.setCurrentIndex(editor.field.findData("depth"))
    assert editor.kind.currentData() == "values"
    editor.kind.setCurrentIndex(editor.kind.findData("spatial"))
    editor.display.setField("label")
    assert editor.description()["expression"] == '"label"'
    target = next(editor.targets.topLevelItem(n) for n in range(editor.targets.topLevelItemCount())
                  if editor.targets.topLevelItem(n).data(0, QtCore.Qt.ItemDataRole.UserRole) == "Cables")
    target.setCheckState(0, QtCore.Qt.CheckState.Checked)
    target.setCheckState(1, QtCore.Qt.CheckState.Checked)
    editor.layer.setCurrentIndex(editor.layer.findData("Chambers"))
    assert editor.description()["expression"] == ""  # a new source empties the choice: its expression is no more
    editor.display.setField('"label" || \' / \' || "depth"')
    description = editor.description()
    assert description["targets"] == description["centroid_targets"] == ["Cables"]
    assert description["settings"]["geometric_predicates"] == ["Intersect"]
    assert description["expression"] == '"label" || \' / \' || "depth"'
    changes = []
    editor.validity_changed.connect(changes.append)
    menu = editor._targets_menu.menu()
    menu.actions()[0].menu().actions()[0].trigger()
    assert len(changes) == 1 and set(editor.description()["targets"]) == {"Zones", "Cables"}
    assert editor.description()["centroid_targets"] == ["Cables"]
    menu.actions()[1].menu().actions()[0].trigger()
    assert set(editor.description()["centroid_targets"]) == {"Zones", "Cables"}
    menu.deleteLater()
    menu = editor._predicates_menu.menu()
    menu.actions()[1].trigger()
    # None checked is Intersect (spec §2): Save is not refused.
    assert editor.is_valid() and editor.description()["settings"]["geometric_predicates"] == []
    menu.actions()[0].trigger()
    assert editor.is_valid() and editor.description()["settings"]["geometric_predicates"] != []
    menu.deleteLater()
    editor.close()


def test_compare_gets_its_rule_when_the_edited_tab_goes_away(layout_editor):
    """The change of the tabs released the buttons first, then ended the session: the rules never ran."""
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.pushButton_action_compare = QtWidgets.QPushButton(dock)
    synced = []
    dock._controller_integration = types.SimpleNamespace(compare_controller=types.SimpleNamespace(
        _sync_button=lambda: synced.append(1)))
    assert editor.begin_panel("module_m1")
    synced.clear()
    ctrl.save([])  # the tab goes away during its session
    assert not editor.editing and synced and not editor._frozen
    synced.clear()
    ctrl.save([module()])  # outside a session a change of the tabs runs no rule
    assert not synced


def test_a_widget_disabled_through_its_parent_follows_it_after_the_session(layout_editor):
    """Kept as disabled at the freeze, it was put back disabled for itself: its parent enabled, it stayed so."""
    editor, ctrl, state, project, dock, entries = layout_editor
    child = QtWidgets.QWidget(dock.frame_exploring)
    own = QtWidgets.QWidget(dock.frame_exploring)
    own.setEnabled(False)
    dock.frame_exploring.setEnabled(False)
    assert editor.begin_panel("exploring")
    assert editor.finish()
    dock.frame_exploring.setEnabled(True)
    assert child.isEnabled() and not own.isEnabled()


def test_deleting_the_active_panel_gives_the_action_bar_back(host):
    """H9: the shared buttons left in the panel that is deleted go back to the bar, as a section change does."""
    ctrl, state, project, dock, driver = host
    ctrl.create("Second", source_id="m1")
    assert ctrl.active_id() == "m2"
    _APP.processEvents()
    dock._action_bar_manager = types.SimpleNamespace(sync_sections=Mock())
    ctrl.save([m for m in state.data if m["id"] != "m2"])
    assert ctrl.active_id() is None
    _APP.processEvents()
    dock._action_bar_manager.sync_sections.assert_called_once_with()


def test_right_after_a_go_back_undo_and_redo_of_a_panel_are_on_for_it_whatever_the_panel_holds(host, monkeypatch):
    """H7 (rule of 2026-12-10): right after a go-back of the history panel, Undo and Redo of a panel take it, empty
    panels or not (FilterMateDockWidget.undo_walks: the history each walks, and whether it has something to take
    there). A newer step of the dock lights them too (one history, 2026-12-18); else the steps of the panels."""
    ctrl, state, project, dock, driver = host
    ctrl.create("Second", source_id="m1")
    assert ctrl.active_id() == "m2"
    monkeypatch.setattr(ctrl._duos, "steps", lambda names: ([], ["m2"]))  # nothing to undo in the panels, one to redo
    for walks, expected in (
            ((("", None), ("", None)), (False, True)),  # no history read: the panels
            ((("panels", None), ("panels", None)), (False, True)),
            ((("agent", True), ("panels", None)), (True, True)),  # a go-back to take
            ((("agent", False), ("agent", False)), (False, False)),  # a go-back first, with nothing to take
            ((("vector", True), ("vector", False)), (True, True)),  # a newer step of the dock, and the panels still
            ((("vector", False), ("unfilter", True)), (False, True))):
        dock.undo_walks = lambda walks=walks: walks
        states = ctrl.action_states()
        assert (states["undo"], states["redo"]) == expected, walks


def dashboard_conversion(host, monkeypatch, kept=0, spy=True):
    """A conversion of the dashboard of the project read (adapters/modules/dashboard.py) that makes one panel, once;
    what the project is said and what the message bar says, in order (``spy`` False: the real ``feedback``)."""
    ctrl, state, project, dock, driver = host
    said = []
    project.setDirty = lambda dirty: said.append(("dirty", dirty))
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    for kind in ("success", "warning") if spy else ():
        monkeypatch.setattr(feedback, "show_" + kind, lambda text, *args, kind=kind: said.append((kind, text)))
    converted = dict(model.make_module(state.data, "Communes", auto=True), rows=[])
    conversion = importlib.import_module(PKG + ".adapters.modules.dashboard").Conversion

    def convert(given):
        assert given is project
        if project.file_name != "project.qgz" or any(module["id"] == converted["id"] for module in state.data):
            return None
        state.data = state.data + [converted]
        return conversion("Communes", kept)

    monkeypatch.setitem(sys.modules, PKG + ".adapters.modules.dashboard", types.SimpleNamespace(convert=convert))
    return ctrl, state, project, converted, said


def test_the_dashboard_of_a_project_of_5_1_opens_as_a_panel_and_the_project_is_said_changed(host, monkeypatch):
    """PR 5: the panels are read once the dashboard is converted (adapters/modules/dashboard.py); QGIS says a project it
    just read is unchanged once its signals are over, so it is said changed after that, and only when there was
    something to convert; the message bar says once which panel the dashboard is now (review of 2026-12-13)."""
    ctrl, state, project, converted, said = dashboard_conversion(host, monkeypatch)
    project.readProject.emit()
    assert ctrl.tab(converted["id"]) is not None and said == []  # nothing said within the signals of the reading
    project.setDirty(False)  # what QGIS does once it read a project
    _APP.processEvents()
    assert said[-2:] == [("dirty", True), ("success", "The dashboard of this project is now the panel “Communes”.")]
    said.clear()
    project.readProject.emit()  # opened again: nothing more to convert, nothing said
    _APP.processEvents()
    assert said == [] and [module["id"] for module in state.data] == ["m1", converted["id"]]


def test_a_project_read_twice_before_the_event_loop_is_said_changed_once(host, monkeypatch):
    ctrl, state, project, converted, said = dashboard_conversion(host, monkeypatch)
    project.readProject.emit()
    state.data = state.data[:1]  # read again from its file: its dashboard is there again, and converted again
    project.cleared.emit()
    project.readProject.emit()
    _APP.processEvents()
    assert [kind for kind, _value in said] == ["dirty", "success"]


def test_widgets_left_in_the_old_entry_are_said_with_the_panel(host, monkeypatch):
    ctrl, state, project, converted, said = dashboard_conversion(host, monkeypatch, kept=1)
    project.readProject.emit()
    _APP.processEvents()
    assert said[-1][0] == "warning" and "their layer is unavailable" in said[-1][1]


def test_a_project_read_after_the_converted_one_is_not_said_changed(host, monkeypatch):
    """Review of 2026-12-13: the project said changed later is the one QGIS holds then, another project read in the
    meantime (QgsProject.read twice without the event loop between) was said changed with nothing to save."""
    ctrl, state, project, converted, said = dashboard_conversion(host, monkeypatch)
    project.readProject.emit()  # the project of 5.1, converted
    project.file_name = "other.qgz"
    project.cleared.emit()
    project.readProject.emit()  # another one, read before the event loop ran: nothing to convert in it
    _APP.processEvents()
    assert said == []


def test_a_dashboard_that_fails_to_convert_never_keeps_the_panels_from_being_read(host, monkeypatch):
    ctrl, state, project, dock, driver = host

    def convert(_project):
        raise RuntimeError("damaged entry")

    monkeypatch.setitem(sys.modules, PKG + ".adapters.modules.dashboard", types.SimpleNamespace(convert=convert))
    project.readProject.emit()
    assert ctrl.tab("m1") is not None


def _shown(widget):
    area = QtWidgets.QScrollArea()
    area.setWidgetResizable(True)
    area.resize(300, 120)
    area.setWidget(widget)
    area.show()
    _APP.processEvents()
    return area


def test_an_error_leads_to_the_row_it_is_about_and_to_no_other(tab):
    area = _shown(tab)
    tab.set_error("m1.w1", "A note of its own")
    tab.set_status("Wait for filtering to finish.", True)
    assert not tab._status.leads()  # it is about no row
    tab.set_status("The filter was refused by Layer.", True, cause="m1.w2")
    assert tab._status.leads()
    _APP.processEvents()  # its words are laid out: the panel is longer
    tab._status.asked.emit()
    _APP.processEvents()
    holder = tab._views["m1.w2"][3]
    assert not holder.visibleRegion().isEmpty() and area.verticalScrollBar().value() > 0
    tab.set_status("", False)
    assert not tab._status.leads()
    area.takeWidget()


def test_an_error_about_a_row_shown_in_another_panel_goes_there(tab):
    """A session can show a row of a panel in another one: asked of its own scroll area, its place crashed Qt 5."""
    other = tab_module.ModuleTab(module(), types.SimpleNamespace(set_button_icon=Mock()))
    area, elsewhere = _shown(tab), _shown(other)
    holder = tab._views["m1.w2"][3]
    other._values.addWidget(holder)  # with the keys aligned on the rows shown, as LayoutEditor._apply leaves them
    tab._aligner._pairs = [pair for pair in tab._aligner._pairs if pair[1] is not holder]
    holder.show()
    _APP.processEvents()
    tab.set_status("The filter was refused by Layer.", True, cause="m1.w2")
    _APP.processEvents()
    tab._status.asked.emit()
    _APP.processEvents()
    assert area.verticalScrollBar().value() == 0 and elsewhere.verticalScrollBar().value() > 0
    tab._values.addWidget(holder)
    area.takeWidget()
    elsewhere.takeWidget()
    other.close()
    other.deleteLater()


def test_the_row_of_a_refusal_is_found_by_its_layer(host):
    ctrl = host[0]
    tab = ctrl.tab("m1")
    name = tab.widgets()[0]["layer_name"]
    assert ctrl._row_about(tab, [name]) == ctrl._row_about(tab, ["Other, " + name]) != ""
    assert ctrl._row_about(tab, []) == ctrl._row_about(tab, ["Other"]) == ""


# --- « List · Card » on the widget: the results and the card of a feature are one (21/12/2026) ----------------------


def _views_module(*made):
    """A panel of the results of the layer L (m1.w1), then the rows ``made`` as ``(kind, layer)``."""
    panel = model.make_module([], "Places")
    for kind, layer in (("results", "L"), *made):
        base = dict(id=model.new_row_id(panel), kind=kind, layer_id=layer, layer_name="Places", title="", field="name")
        more = dict(sort="stars", descending=True, lines=8, chosen=[7], name="Café") if not panel["rows"] else {}
        panel = model.with_row([panel], "m1", kinds.get(kind).make(base, key="id", fields=["stars"], **more))[0]
    return panel


def _views_tab(panel):
    widget = tab_module.ModuleTab(panel, types.SimpleNamespace(set_button_icon=Mock()))
    widget.show()
    return widget


def test_the_results_of_a_panel_turn_into_a_card_and_back_on_the_widget():
    tab = _views_tab(_views_module())
    said = []
    tab.changed.connect(said.append)
    results = tab.control("m1.w1")
    assert type(results).__name__ == "ResultsControl" and not results.views.isHidden()
    results.views.button("record").click()
    card = tab.control("m1.w1")
    assert type(card).__name__ == "RecordControl" and card is not results, "another control in its place"
    assert not card.views.isHidden() and card.views.current() == "record"
    assert [(row["id"], row["kind"], row["chosen"], row["name"]) for row in said] == [("m1.w1", "record", [7], "Café")]
    assert tab.widgets()[0]["kind"] == "record" and tab.widgets()[0]["other_view"]["sort"] == "stars"
    card.views.button("results").click()
    again = tab.control("m1.w1")
    assert type(again).__name__ == "ResultsControl" and again is not card
    assert [(row["kind"], row.get("sort"), row.get("lines"), row["chosen"]) for row in said[1:]] == [
        ("results", "stars", 8, [7])], "as they were: their order, their lines, the feature chosen"
    tab.close()
    tab.deleteLater()


def test_the_host_gives_the_view_turned_what_it_shows():
    """The row is saved by its host, which hands the panel back and reads its layer for the widgets (``show_read``):
    the panel handed back as it stands keeps the new control, and what is read reaches it."""
    tab = _views_tab(_views_module())
    tab.changed.connect(lambda row: tab.set_module(dict(tab._module)))  # as ModulesController saves and syncs
    tab.control("m1.w1").views.button("record").click()
    card = tab.control("m1.w1")
    assert type(card).__name__ == "RecordControl"
    tab.show_read("m1.w1", "set_unread", "Read by the host")
    assert card.note.text() == "Read by the host" and tab.control("m1.w1") is card
    tab.close()
    tab.deleteLater()


def test_a_row_that_could_not_be_saved_as_its_other_view_stays_the_view_it_was():
    tab = _views_tab(_views_module())
    before = dict(tab._module)
    tab.changed.connect(lambda row: tab.set_module(before))  # refused: the host hands back the panel as saved
    results = tab.control("m1.w1")
    results.views.button("record").click()
    assert type(tab.control("m1.w1")).__name__ == "ResultsControl" and tab.widgets()[0]["kind"] == "results"
    assert tab.control("m1.w1").views.current() == "results"
    tab.close()
    tab.deleteLater()


@pytest.mark.parametrize("beside, where, offered", [
    (("record", "L"), "panel", False),  # the card of the same choice stands under the results
    (("record", "M"), "panel", True),  # the card of another layer
    (("pick", "L"), "panel", True),  # a list to choose from is no view of that choice
    (("record", "L"), "mate", False),  # the card of the same choice is in the other panel of the duo
    (("record", "M"), "mate", True)])
def test_list_card_is_offered_to_the_only_view_of_a_choice(beside, where, offered):
    """Beside the card of the same choice, the results turned into a card would make two alike."""
    panel = _views_module(beside) if where == "panel" else _views_module()
    tab = tab_module.ModuleTab(model.make_module([], "Empty"), types.SimpleNamespace(set_button_icon=Mock()))
    if where == "mate":
        other = _views_module(beside)["rows"][1]
        tab.mate_rows = lambda: [dict(other, id="m2.w1")]
    tab.set_module(panel)
    tab.show()
    assert tab.control("m1.w1").views.isHidden() is not offered
    tab.close()
    tab.deleteLater()


def test_the_card_of_the_same_layer_by_another_key_is_another_choice():
    panel = _views_module(("record", "L"))
    panel["rows"][1]["key"] = "code"
    tab = _views_tab(panel)
    assert not tab.control("m1.w1").views.isHidden() and not tab.control("m1.w2").views.isHidden()
    tab.close()
    tab.deleteLater()


def test_the_panel_beside_is_asked_once_for_all_the_views_and_not_without_one():
    """Review of 21/12/2026: its host reads the project to answer, and was asked once for each view of the panel."""
    asked = []
    tab = tab_module.ModuleTab(model.make_module([], "Empty"), types.SimpleNamespace(set_button_icon=Mock()))
    tab.mate_rows = lambda: asked.append(1) or []
    tab.set_module(_views_module(("results", "M"), ("record", "N")))
    assert len(asked) == 1
    card = _views_module(("record", "L"))["rows"][1]
    tab.show_turns([dict(card, id="m2.w1")])  # its host has them at hand: not asked
    assert len(asked) == 1 and tab.control("m1.w1").views.isHidden() and not tab.control("m1.w2").views.isHidden()
    plain = model.with_row([model.make_module([], "Figures")], "m1", kinds.get("stat").make(
        dict(id="m1.w1", kind="stat", layer_id="L", layer_name="Places", title="", field=""), aggregate="count"))[0]
    tab.set_module(plain)
    assert len(asked) == 1, "no results, no card: nothing to ask"
    tab.close()
    tab.deleteLater()


def test_what_a_panel_is_told_stays_a_while_over_its_status(host, monkeypatch):
    """« + » Explore on a layer that has its panel: « “Aménités” is already there » is read, not replaced at once by
    what the panel says twice a second (``refresh_status``)."""
    ctrl, state, *_ = host
    tab = ctrl.tab("m1")
    now = [100.0]
    monkeypatch.setattr(sys.modules[type(ctrl).__module__].time, "monotonic", lambda: now[0])
    ctrl.tell("m1", "“Aménités” is already there")
    assert tab._status.text() == "“Aménités” is already there"
    ctrl.refresh_status()
    assert tab._status.text() == "“Aménités” is already there"
    now[0] += 10
    ctrl.refresh_status()
    assert tab._status.text() != "“Aménités” is already there"


def test_what_a_panel_is_told_leaves_an_error_it_shows(host):
    """Review of 22/12/2026: « already there » does not wipe an error the panel says (refresh_status keeps errors)."""
    ctrl, *_ = host
    tab = ctrl.tab("m1")
    tab.set_status("FILTERING could not be set for this panel", True)
    ctrl.tell("m1", "“Aménités” is already there")
    assert tab._status.text() == "FILTERING could not be set for this panel" and tab._status.property("error")
