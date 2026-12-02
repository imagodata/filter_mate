"""Project tabs use the shared controls, and remain independent of the agent."""
import importlib
import json
from pathlib import Path
import sys
import types
from unittest.mock import Mock

import pytest

QtWidgets = pytest.importorskip("PyQt5.QtWidgets")
from PyQt5 import QtCore, QtGui  # noqa: E402

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[4]
PKG = "fm_module_tab_qt_test"


def _load():
    qt = {"qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui, "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)
    try:
        for suffix in ("", ".core", ".ui", ".ui.widgets", ".ui.styles", ".ui.layout", ".ui.controllers",
                       ".ui.widgets.coverage_panels", ".adapters", ".adapters.modules"):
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


@pytest.fixture(autouse=True)
def real_qt(monkeypatch):
    for name, value in (("QtCore", QtCore), ("QtGui", QtGui), ("QtWidgets", QtWidgets)):
        monkeypatch.setitem(sys.modules, "qgis.PyQt." + name, value)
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


def test_rows_have_checkable_icon_buttons_and_the_shared_controls(tab):
    keys = tab.findChild(QtWidgets.QWidget, "widget_module_keys")
    buttons = keys.findChildren(QtWidgets.QPushButton)
    assert [b.objectName() for b in buttons] == ["pushButton_checkable_module_m1_w1", "pushButton_checkable_module_m1_w2"]
    assert all(b.isCheckable() and b.isChecked() and b.size() == QtCore.QSize(32, 32) for b in buttons)
    assert all(b.focusPolicy() == QtCore.Qt.FocusPolicy.ClickFocus and b.isFlat() for b in buttons)
    assert tab.host_id() == "module_m1" and not tab.immediate()
    assert tab.bar().objectName() == "frame_actions"
    assert list(tab.buttons) == ["filter", "undo", "redo", "unfilter"]
    commands = []
    tab.command.connect(commands.append)
    tab.buttons["filter"].click()
    assert commands == ["filter"]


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


def test_buttons_stay_centered_on_rows_after_the_histogram_grows(tab):
    tab.resize(420, 400)
    tab.show()
    tab.set_bars("m1.w2", {"counts": [1] * 24, "unknown": [], "outside": 0, "empty": 0})
    for _ in range(8):
        _APP.processEvents()
    for row_id in ("m1.w1", "m1.w2"):
        button = tab.findChild(QtWidgets.QPushButton, "pushButton_checkable_module_" + row_id.replace(".", "_"))
        holder = tab.control(row_id).parentWidget()
        center = holder.mapTo(tab, holder.rect().center()).y()
        assert abs(button.mapTo(tab, button.rect().center()).y() - center) <= 1


def test_twelve_rows_remain_reachable_in_a_short_tab(tab):
    state = module(False)
    for number in range(1, 13):
        base = dict(id=f"m1.w{number}", kind="range", layer_id="L", layer_name="Layer", title="Range", field="n")
        row = kinds.get("range").make(base, minimum=0, maximum=10)
        state = model.with_row([state], "m1", row)[0]
    tab.set_module(state)
    tab.resize(420, 200)
    tab.show()
    for _ in range(8):
        _APP.processEvents()
    assert tab._area.verticalScrollBar().maximum() > 0
    last = tab.control("m1.w12")
    tab._area.ensureWidgetVisible(last)
    _APP.processEvents()
    assert tab._area.viewport().rect().intersects(last.rect().translated(last.mapTo(tab._area.viewport(), QtCore.QPoint())))


class Sections:
    def __init__(self):
        self._pages, self.on_reordered = {}, None
        self.top_rail = types.SimpleNamespace(sections=lambda: [], set_sections=Mock())
        self.bottom_rail = types.SimpleNamespace(sections=lambda: [], set_sections=Mock())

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


@pytest.fixture
def host(monkeypatch):
    class Project(QtCore.QObject):
        cleared = QtCore.pyqtSignal()
        readProject = QtCore.pyqtSignal()

    project = Project()
    state = types.SimpleNamespace(data=[module()], writable=True, writes=0)
    monkeypatch.setattr(controller_module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(controller_module.store, "read_modules", lambda: json.loads(json.dumps(state.data)))
    monkeypatch.setattr(controller_module.store, "writable", lambda: state.writable)
    monkeypatch.setattr(controller_module.store, "layer_of", lambda row: types.SimpleNamespace(id=lambda: "L"))

    def save(data):
        state.writes += 1
        state.data = json.loads(json.dumps(data))
        return True
    monkeypatch.setattr(controller_module.store, "write_modules", save)
    dock = QtWidgets.QWidget()
    dock._fm_sections, dock._icon_manager = Sections(), types.SimpleNamespace(set_button_icon=Mock())
    driver = Mock()
    controller = controller_module.ModulesController(dock, driver)
    dock._fm_modules = controller
    yield controller, state, project, dock, driver
    controller.teardown()
    dock.deleteLater()


def test_controller_loads_and_updates_only_changed_tabs(host):
    ctrl, state, project, dock, driver = host
    old = ctrl.tab("m1")
    ctrl.rename("m1", "Other")
    ctrl.move("m1", "top")
    assert ctrl.tab("m1") is old and state.data[0]["title"] == "Other" and state.data[0]["place"] == "top"
    assert registry.REGISTRY.get("module_m1").title == "Other"
    old.findChild(QtWidgets.QPushButton, "pushButton_checkable_module_m1_w2").click()
    assert not state.data[0]["rows"][1]["on"]
    assert driver.refresh.call_args.args == ("module_m1",)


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
    tab.findChild(QtWidgets.QPushButton, "pushButton_checkable_module_m1_w2").click()
    assert state.data[0]["rows"][1]["on"] is True
    assert tab.control("m1.w2").isEnabled()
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
