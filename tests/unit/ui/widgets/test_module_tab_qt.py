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
    assert tab.bar() is None and not tab.buttons
    assert tab.layout().contentsMargins().left() == 0 and tab.layout().contentsMargins().top() == 0
    assert tab._body_layout.itemAt(0).layout().spacing() == tab_module.RAIL_GAP
    assert not tab.findChildren(QtWidgets.QFrame, "frame_actions")
    assert not tab.findChild(QtWidgets.QPushButton, "pushButton_module_filter")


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
    assert tab._title.isHidden() and tab.configure.isHidden()


def test_one_widget_keeps_its_title_and_fields_together_in_a_tall_section(tab):
    tab.set_widgets([tab.widgets()[1]])
    tab.resize(420, 700)
    tab.apply_row_layout('fill')
    tab.show()
    for _ in range(8):
        _APP.processEvents()
    holder = tab.control('m1.w2').parentWidget()
    assert holder.height() == holder.sizeHint().height()
    tab.configure.click()
    for _ in range(8):
        _APP.processEvents()
    assert holder.height() == holder.sizeHint().height()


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
    frame = QtWidgets.QFrame()
    layout = QtWidgets.QHBoxLayout(frame)
    assert not layout  # PyQt treats an existing layout with no items as false.
    manager = types.SimpleNamespace(dockwidget=types.SimpleNamespace(frame_actions=frame))
    action_bar.ActionBarManager.clear_layout(manager)
    assert frame.layout() is None
    replacement = QtWidgets.QVBoxLayout(frame)
    assert frame.layout() is replacement
    frame.deleteLater()


class Sections:
    def __init__(self):
        self._pages, self.on_reordered = {}, None
        self.top_rail = types.SimpleNamespace(sections=lambda: [], set_sections=Mock())
        self.bottom_rail = types.SimpleNamespace(sections=lambda: [], set_sections=Mock(),
                                                add_action=lambda text, tip: QtWidgets.QPushButton(text))
        self.open_section = Mock()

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

        def mapLayer(self, _key):
            return None

        def mapLayers(self):
            return {}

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


def test_creation_button_builds_multiple_project_tabs_without_touching_layers(host):
    ctrl, state, project, dock, driver = host
    ctrl.create_button.click()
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
    dock._fm_sections.open_section.assert_called_with("module_m2")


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
    tab.configure.setChecked(True)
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
    tab.configure.click()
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
    old.update(low=3, high=8, on=False)
    ctrl.save(state.data)
    monkeypatch.setattr(adapters, "create_row", lambda modules, module_id, **args:
                        dict(old, id="m1.w99", title=args["title"], low=0, high=10))
    ctrl.save_widget("m1", dict(title="Depth"), "m1.w2")
    saved = state.data[0]["rows"][1]
    assert saved["id"] == "m1.w2" and saved["title"] == "Depth"
    assert saved["low"] == 3 and saved["high"] == 8 and saved["on"] is False


def test_widget_editor_filters_numeric_fields_and_retains_spatial_target_choices(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")

    class Field:
        def __init__(self, name, numeric):
            self._name, self._numeric = name, numeric

        def name(self):
            return self._name

        def isNumeric(self):
            return self._numeric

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
    assert [editor.field.itemData(n) for n in range(editor.field.count())] == ["depth"]
    editor.kind.setCurrentIndex(editor.kind.findData("values"))
    assert [editor.field.itemData(n) for n in range(editor.field.count())] == ["label", "depth"]
    editor.kind.setCurrentIndex(editor.kind.findData("cross"))
    target = next(editor.targets.topLevelItem(n) for n in range(editor.targets.topLevelItemCount())
                  if editor.targets.topLevelItem(n).data(0, QtCore.Qt.ItemDataRole.UserRole) == "Cables")
    target.setCheckState(0, QtCore.Qt.CheckState.Checked)
    target.setCheckState(1, QtCore.Qt.CheckState.Checked)
    editor.layer.setCurrentIndex(editor.layer.findData("Chambers"))
    description = editor.description()
    assert description["targets"] == description["centroid_targets"] == ["Cables"]
    assert description["predicates"] == ["Intersect"]
    editor.close()
