"""The panels window in zones: in each half of a block, the controls of the rows of its panel lent to the figures,
the group of what chooses and the tiles, and always given back to their rows; its banner acts on the panels it
names."""
import importlib
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (BINDING, PKG, QtCore, QtGui, QtWidgets, controller_module,  # noqa: F401
                                 kinds, model, registry, real_qt, tab_module)
from .test_panels_window_qt import _double_click, fake_map

pytestmark = pytest.mark.unit
KEYS = ("module_m1", "module_m2", "module_m3")
TITLES = {"module_m1": "Choose", "module_m2": "Figures", "module_m3": "Mixed"}
STATE = dict(auto=False, pending=False, valid=True, applied=False, undo=False, redo=False, busy=False)


def _app():
    return QtWidgets.QApplication.instance()


def _flush():
    app = _app()
    for _round in range(3):
        app.processEvents()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _row(module_id, number, kind, title, **args):
    base = dict(id=f"{module_id}.w{number}", kind=kind, layer_id="L", layer_name="Layer", title=title, field="f")
    return kinds.get(kind).make(base, **args)


def _module(module_id, title, rows):
    module = dict(model.make_module([], title), id=module_id)
    for row in rows:
        module = model.with_row([module], module_id, row)[0]
    return module


def _modules():
    return {
        "m1": _module("m1", "Choose", [_row("m1", 1, "range", "Age", field="n", minimum=0, maximum=10)]),
        "m2": _module("m2", "Figures", [_row("m2", 1, "stat", "Count", field="")]),
        "m3": _module("m3", "Mixed", [_row("m3", 1, "chart", "Types"), _row("m3", 2, "range", "Height", field="h",
                                                                            minimum=0, maximum=5),
                                      _row("m3", 3, "chart", "Kinds")]),
    }


class FakeModules:
    """What the zones ask of ModulesController: its panels, their state, and to run a command on one of them."""

    def __init__(self, tabs):
        self._tabs = tabs
        self.states = {}
        self.runs = []
        self.acted = []  # asked as the bar of the dock asks: the panel with the one it opens with
        self._feedback = None
        self._confirming = None
        self.on_run = None
        self.series = False  # the passes of a duo, one after the other (DuoActions.running)
        self.duos = {}  # the panel each one opens with

    def panel_state(self, module_id):
        if module_id not in self.states:
            return None
        return dict(STATE, title=TITLES["module_" + module_id], **self.states[module_id])

    def run(self, module_id, command):
        self.runs.append((module_id, command))
        if self.on_run is not None:
            self.on_run(module_id, command)

    def act(self, module_id, command):
        self.acted.append((module_id, command))
        self.run(module_id, command)

    def acting(self, module_id):
        return [module_id] + ([self.duos[module_id]] if module_id in self.duos else [])

    def working(self):
        return self._feedback is not None or self._confirming is not None or self.series


class FakeEditor(QtCore.QObject):
    session_changed = QtCore.pyqtSignal()

    def __init__(self):
        super().__init__()
        self.editing, self.editing_host, self.closed = False, None, False

    def edit(self, host):
        self.editing, self.editing_host = host is not False, (host if host is not False else None)
        self.session_changed.emit()

    def is_editing(self, host):  # what the pencil of a column follows (ui/controllers/layout_editor.py)
        return self.editing and self.editing_host in (None, host)


@pytest.fixture
def registered():
    for key in KEYS:
        registry.REGISTRY.add(registry.Section(key, TITLES[key], "filter_multi.png", "top", custom=True))
    yield
    for key in KEYS:
        registry.REGISTRY.remove(key)


@pytest.fixture
def zoned(registered):
    window_module = importlib.import_module(PKG + ".ui.layout.panels_window")
    icons = types.SimpleNamespace(set_button_icon=Mock())
    tabs = {module_id: tab_module.ModuleTab(module, icons) for module_id, module in _modules().items()}
    modules = FakeModules(tabs)
    dock = types.SimpleNamespace(_fm_modules=modules, _fm_layout_editor=FakeEditor())
    window = window_module.PanelsWindow(None, dock)
    for module_id, tab in tabs.items():
        window.add("module_" + module_id, tab)
    window.resize(1300, 700)
    window.show()
    _flush()
    yield types.SimpleNamespace(window=window, tabs=tabs, modules=modules, dock=dock, zones=window.zones)
    for key in list(window.members):
        page = window.take(key)
        page.setParent(None)
        page.deleteLater()
    window.hide()
    window.deleteLater()
    _flush()


def _settled():
    """What a widget needs told up to its block, one layout a turn of events, and the blocks given their widths."""
    for _round in range(3):
        _flush()


def _view(tab, row_id):
    return tab._views[row_id]


def _in_its_row(tab, row_id):
    _button, control, error, holder = _view(tab, row_id)
    layout = holder.layout()
    return control.parentWidget() is holder and layout.indexOf(control) == 1 and layout.indexOf(error) == 2


@pytest.fixture
def settings(monkeypatch):
    """The lists and the ranges have a button in the margin, as the spatial filters of a panel of nothing else."""
    monkeypatch.setattr(tab_module.model, "keyed", lambda rows: frozenset(
        row["id"] for row in rows if not tab_module.shows_only(row)))


# --- the zones -----------------------------------------------------------------------------------------------------

def test_each_control_is_lent_to_its_zone_the_same_instance(zoned):
    zones, tabs = zoned.zones, zoned.tabs
    assert zoned.window.shows_zones() and zones.active
    figure = _view(tabs["m2"], "m2.w1")[1]
    halves = zones._halves
    assert halves["module_m2"].figures.isAncestorOf(figure) and figure.isVisible()
    # what chooses in a group of its half; a panel that only shows has none
    assert [key for key, half in halves.items() if half.group.isVisible()] == ["module_m1", "module_m3"]
    assert halves["module_m1"].group.isAncestorOf(_view(tabs["m1"], "m1.w1")[1])
    assert halves["module_m3"].group.isAncestorOf(_view(tabs["m3"], "m3.w2")[1])
    for row_id in ("m3.w1", "m3.w3"):
        tile = zones._lent[row_id].frame
        assert tile.objectName() == "frame_panels_window_tile" and tile.isAncestorOf(_view(tabs["m3"], row_id)[1])
        assert halves["module_m3"].tiles.isAncestorOf(tile)
    # each half in the block of its panel, its page hidden there
    for key, half in halves.items():
        column = zoned.window.column(key)
        assert column.zone_area.widget() is half and column.zone_area.isVisible() and column.area.isHidden()
    # No copy: every control of a row is still the one its row has, and is in one place only.
    assert {row_id: lent.control for row_id, lent in zones._lent.items()} == {
        row_id: view[1] for tab in tabs.values() for row_id, view in tab._views.items()}
    assert not any(tab.isVisible() for tab in tabs.values())  # the pages of the panels: not shown in zones


def test_the_figure_is_larger_in_its_tile_and_as_it_was_back_in_its_row(zoned):
    value = _view(zoned.tabs["m2"], "m2.w1")[1].value
    row_size = zoned.tabs["m2"].font().pointSizeF()
    assert value.font().pointSizeF() == pytest.approx(zoned.zones._halves["module_m2"].font().pointSizeF() * 1.5)
    zoned.window.set_layout("columns")
    assert not value.testAttribute(QtCore.Qt.WidgetAttribute.WA_SetFont)
    assert value.font().pointSizeF() == pytest.approx(row_size)


def test_columns_give_every_control_back_to_its_row_in_its_place(zoned):
    chosen = []
    zoned.window.layout_chosen.connect(lambda: chosen.append(zoned.window.chosen_layout))
    zoned.window.layout_buttons["columns"].click()
    assert chosen == ["columns"] and not zoned.zones.active and not zoned.zones._lent
    assert all(zoned.window.column(key).area.isVisibleTo(zoned.window) for key in zoned.window.members)
    assert not zoned.zones._halves
    for tab in zoned.tabs.values():
        for row_id in tab._views:
            assert _in_its_row(tab, row_id)
    _flush()
    assert _view(zoned.tabs["m3"], "m3.w1")[1].isVisible()
    zoned.window.layout_buttons["zones"].click()
    assert zoned.zones.active and set(zoned.zones._lent) == {"m1.w1", "m2.w1", "m3.w1", "m3.w2", "m3.w3"}


def test_a_panel_leaving_takes_all_its_rows_back_in_order(zoned):
    tab = zoned.tabs["m3"]
    page = zoned.window.take("module_m3")
    assert page is tab and tab.placer is None
    assert [tab._values.itemAt(index).widget() for index in range(tab._values.count())
            if tab._values.itemAt(index).widget() is not None] == [_view(tab, row_id)[3] for row_id in
                                                                   ("m3.w1", "m3.w2", "m3.w3")]
    assert all(_in_its_row(tab, row_id) for row_id in tab._views)
    assert "module_m3" not in zoned.zones._halves and not any(lent.owner is tab for lent in zoned.zones._lent.values())
    zoned.window.add("module_m3", page)  # back again: lent again
    assert zoned.zones._lent["m3.w1"].control is _view(tab, "m3.w1")[1]


def test_a_row_built_again_has_its_new_control_lent_and_the_old_one_goes(zoned):
    tab = zoned.tabs["m3"]
    old = _view(tab, "m3.w1")[1]
    old.setObjectName("old_chart")
    module = dict(tab._module)
    module["rows"] = [dict(row, title="Types renamed", mode="pie") if row["id"] == "m3.w1" else row
                      for row in module["rows"]]
    tab.set_module(module)
    new = _view(tab, "m3.w1")[1]
    assert new is not old and zoned.zones._lent["m3.w1"].control is new
    assert zoned.zones._lent["m3.w1"].frame.title.text() == "Types renamed"
    _flush()
    assert not [widget for widget in _app().allWidgets() if widget.objectName() == "old_chart"]


def test_a_row_removed_goes_with_its_control_a_row_added_is_lent(zoned):
    tab = zoned.tabs["m3"]
    _view(tab, "m3.w3")[1].setObjectName("removed_chart")
    module = dict(tab._module)
    module["rows"] = [row for row in module["rows"] if row["id"] != "m3.w3"] + [_row("m3", 4, "stat", "Total",
                                                                                      field="")]
    tab.set_module(module)
    assert "m3.w3" not in zoned.zones._lent and zoned.zones._lent["m3.w4"].zone == "figures"
    assert _shown(zoned.zones, "figures") == ["m2.w1", "m3.w4"]
    _flush()
    assert not [widget for widget in _app().allWidgets() if widget.objectName() == "removed_chart"]


def test_a_layout_session_on_its_panels_shows_columns_and_its_end_zones(zoned):
    editor = zoned.dock._fm_layout_editor
    editor.edit("module_m1")
    assert not zoned.zones.active and all(_in_its_row(tab, row_id) for tab in zoned.tabs.values()
                                          for row_id in tab._views)
    _flush()
    notes = [label.text() for label in zoned.window.notes.findChildren(QtWidgets.QLabel)]
    assert "Columns while the layout of its panels is edited" in notes
    editor.edit(False)
    assert zoned.zones.active
    editor.edit("module_elsewhere")  # a session on a panel of the dock: the window stays in zones
    assert zoned.zones.active
    editor.edit(None)  # every panel edited
    assert not zoned.zones.active


def test_under_the_map_of_the_relations_no_panel_is_in_view_and_what_waited_is_read_back_on_the_dashboard(zoned):
    shown = []
    zoned.modules._driver = types.SimpleNamespace(host_shown=shown.append)
    tab = zoned.tabs["m2"]
    assert zoned.zones.active and zoned.zones.in_view(tab) is True and zoned.window.more_button.isVisible()
    zoned.window.show_tab("relations")
    _flush()
    # The zones stay as they are under the map, and show nothing: no figure is read for them meanwhile
    assert zoned.zones.active and zoned.zones.in_view(tab) is False and not tab.in_view()
    assert shown == [] and zoned.window.more_button.isHidden()
    zoned.window.show_tab("relations")  # already there: nothing more
    assert shown == []
    zoned.window.show_tab("dashboard")
    _flush()
    assert zoned.zones.in_view(tab) is True and zoned.window.more_button.isVisible()
    assert sorted(set(shown)) == ["module_m1", "module_m2", "module_m3"]  # what waited is read
    assert len(shown) == 6  # once: each panel of the window, and each one that lends its controls
    zoned.window.set_layout("columns")
    _flush()
    assert zoned.zones.in_view(tab) is None  # in columns: as in the dock, by what shows of the panel


def test_back_from_the_map_the_columns_show_in_silence_and_read_what_waited(zoned):
    zoned.window.set_layout("columns")
    _flush()
    opened, read = [], []
    for key, tab in zoned.tabs.items():
        tab.shown.connect(lambda key=key: opened.append(key))  # what makes a panel the one the dock acts on
    zoned.modules._driver = types.SimpleNamespace(host_shown=read.append)
    zoned.window.show_tab("relations")
    _flush()
    assert not zoned.tabs["m1"].isVisible() and opened == []
    zoned.window.show_tab("dashboard")
    _flush()
    assert all(tab.isVisible() and not tab.signalsBlocked() for tab in zoned.tabs.values())
    assert opened == []  # no panel is the one of the dock for having been under the map
    assert read == ["module_m1", "module_m2", "module_m3"]  # and what each one waited to read is asked for
    zoned.window.hide()
    zoned.window.show()
    _flush()
    assert sorted(set(opened)) == ["m1", "m2", "m3"]  # the window shown again says so, as it did


def test_narrow_it_shows_columns_and_wide_again_zones(zoned):
    for button in zoned.window.action_buttons.values():
        button.setText("")  # the icons of the buttons of the dock in QGIS, words without them
    _flush()  # the line of the banner is a layout of its own (its notes may go under it): laid out again first
    assert zoned.window.minimumSizeHint().width() < 600  # neither the zones nor the banner keep it wide
    zoned.window.resize(600, 600)
    _flush()
    assert not zoned.zones.active and zoned.window.chosen_layout == "zones"
    zoned.window.resize(1600, 900)
    _flush()
    assert zoned.zones.active
    half = zoned.zones._halves["module_m3"]
    assert half.columns[1] == min(4, max(1, (half.tiles.width() + 12) // 292))


def test_the_tiles_sit_at_the_top_of_their_row_as_high_as_they_need(zoned):
    zones = zoned.zones
    zoned.window.resize(1300, 700)
    _flush()
    first, second = (zones._lent[row].frame for row in ("m3.w1", "m3.w3"))
    assert first.y() == second.y() or first.x() == second.x()
    assert first.height() == first.sizeHint().height()


def test_the_menu_of_a_tile_does_what_its_margin_button_did(settings, zoned):
    tab = zoned.tabs["m3"]
    button = _view(tab, "m3.w1")[0]
    rows = []
    tab.changed.connect(rows.append)
    menu = zoned.zones.menu("module_m3", zoned.zones._lent["m3.w1"])
    use = next(action for action in menu.actions() if action.objectName() == "action_panels_window_use")
    assert use.isCheckable() and use.isChecked() and use.text() == "Use “Types”"
    use.trigger()
    assert not button.isChecked() and rows[-1]["on"] is False
    names = [action.objectName() for action in menu.actions()]
    assert ["action_panels_window_" + name for name in ("filter", "unfilter", "undo", "redo", "reset")] == [
        name for name in names if name.startswith("action_panels_window_")
        and name not in ("action_panels_window_use", "action_panels_window_automatic_size")]
    group = zoned.zones.menu("module_m3")  # the group of what chooses: its filters
    assert [action.text() for action in group.actions() if action.objectName() == "action_panels_window_use"] == [
        "Use “Height”"]


def test_a_figure_folds_from_its_menu(zoned):
    tab = zoned.tabs["m2"]
    menu = zoned.zones.menu("module_m2", zoned.zones._lent["m2.w1"])
    folds = [action for action in menu.actions() if action.objectName() == "action_panels_window_fold"]
    if not hasattr(_view(tab, "m2.w1")[3], "setCollapsed"):  # a plain group box without QGIS: nothing folds
        assert not folds
        return
    fold = folds[0]
    rows = []
    tab.changed.connect(rows.append)
    fold.trigger()
    assert rows and rows[-1].get("collapsed") is True


# --- the banner: named actions -------------------------------------------------------------------------------------

def test_filter_applies_the_panels_that_wait_for_it_one_after_the_other_and_no_other(zoned):
    modules = zoned.modules
    modules.states = {"m1": dict(pending=True), "m2": dict(), "m3": dict(pending=True, auto=False)}
    zoned.zones.refresh_banner()
    button = zoned.window.action_buttons["filter"]
    assert button.isEnabled() and button.toolTip() == "Filter the panels with changes to apply: Choose, Mixed"

    def a_pass(module_id, command):  # the pass of a panel is under way until the next tick
        modules._feedback = object()
        modules.states[module_id]["pending"] = False
        QtCore.QTimer.singleShot(0, lambda: setattr(modules, "_feedback", None))
    modules.on_run = a_pass
    button.click()
    assert modules.runs == [("m1", "filter")]  # the second waits for the first
    for _round in range(20):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.runs == [("m1", "filter"), ("m3", "filter")]


def test_filter_takes_a_panel_with_the_one_it_opens_with_as_the_bar_of_the_dock(zoned):
    """Audit of 21/12/2026: the banner ran each panel alone. The spatial filter below a choice kept the layers around
    on the choice of before, and the band said « + 2 layers ». Filter of the banner is asked as the bar of the dock
    asks it, and the next panel waits for the passes of the duo; the Filter of one panel (its note, its menu),
    Unfilter, Undo and Redo stay those of one panel."""
    modules = zoned.modules
    modules.states = {"m1": dict(pending=True), "m2": dict(), "m3": dict(pending=True, applied=True, undo=True)}

    def a_duo(module_id, command):  # its passes follow each other: nothing else is said of them than ``working``
        modules.series = True
        modules.states[module_id]["pending"] = False
    modules.on_run = a_duo
    zoned.zones.act("filter")
    assert modules.acted == [("m1", "filter")]  # the second waits for the series of the first
    for _round in range(10):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.acted == [("m1", "filter")]
    modules.series = False
    for _round in range(20):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.acted == [("m1", "filter"), ("m3", "filter")]
    modules.on_run, modules.series = None, False
    modules.states["m3"]["pending"] = True
    zoned.zones.refresh_banner()
    apply = zoned.window.notes.findChild(QtWidgets.QPushButton, "pushButton_panels_window_apply_module_m3")
    assert apply.isEnabled()
    apply.click()  # the button of its note: Filter of that panel, and of no other
    assert modules.runs[-1] == ("m3", "filter") and len(modules.acted) == 2
    zoned.zones.act("unfilter")
    zoned.zones.act("undo")
    assert len(modules.acted) == 2 and modules.runs[-2:] == [("m3", "unfilter"), ("m3", "undo")]


def test_a_duo_is_one_entry_of_the_filter_of_the_banner(zoned):
    """Review of 21/12/2026: both halves of a duo waited in the queue. The first asked for the duo; its question on
    large targets refused, or its pass failed, nothing was applied and the second half, still waiting, asked for the
    duo again: the same question, the same error, a second time."""
    modules = zoned.modules
    modules.duos = {"m1": "m2", "m2": "m1"}
    modules.states = {"m1": dict(pending=True), "m2": dict(pending=True), "m3": dict(pending=True)}
    zoned.zones.act("filter")  # nothing applied: the three still wait, as after a question refused
    for _round in range(20):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.acted == [("m1", "filter"), ("m3", "filter")]


def test_filter_leaves_a_panel_that_applies_by_itself_and_a_choice_not_valid(zoned):
    modules = zoned.modules
    modules.states = {"m1": dict(auto=True), "m2": dict(pending=True, valid=False), "m3": dict(pending=True)}
    zoned.zones.act("filter")
    assert modules.runs == [("m3", "filter")]
    zoned.zones.refresh_banner()
    notes = [label.text() for label in zoned.window.notes.findChildren(QtWidgets.QLabel)]
    assert "Applies automatically: Choose" in notes and "Mixed: changes to apply" in notes
    apply = zoned.window.notes.findChild(QtWidgets.QPushButton, "pushButton_panels_window_apply_module_m3")
    modules.runs.clear()
    apply.click()
    assert modules.runs == [("m3", "filter")]


def test_filter_of_the_banner_writes_the_bands_of_the_blocks_first_the_panel_that_waits_then_in_the_pass(zoned):
    """Review of 20/12/2026: the panels that wait were read before what was just set in the band of a block was
    written: the panel that it made wait was left out of that Filter."""
    modules = zoned.modules
    modules.states = {"m1": dict(), "m2": dict(), "m3": dict()}
    zoned.window.flush_bands = lambda: modules.states["m3"].update(pending=True)
    zoned.zones.act("filter")
    del zoned.window.flush_bands
    assert modules.runs == [("m3", "filter")]


def _notes(zoned):
    return zoned.window.notes.findChildren(QtWidgets.QLabel, "label_panels_window_note")


def test_the_banner_says_the_line_of_a_panel_the_zones_do_not_show(zoned):
    modules = zoned.modules
    modules.states = {"m1": dict(auto=True, applied=True), "m2": dict(), "m3": dict(pending=True)}
    zoned.tabs["m1"].set_status("Filter applied · 2 layer(s) · Applies automatically")
    zoned.tabs["m2"].set_status("The layers no longer carry this filter")
    zoned.tabs["m3"].set_status("Changes to apply · click Filter")
    zoned.zones.refresh_banner()
    said = [(note.property("fm_note"), note.text()) for note in _notes(zoned)]
    assert said == [("pending", "Mixed: changes to apply"), ("status", "Choose: Filter applied · 2 layer(s)"),
                    ("status", "Figures: The layers no longer carry this filter"),
                    ("auto", "Applies automatically: Choose")]
    for line, slow, waits in (("Changes to apply · click Filter · 3 bars left out", False,
                               "Mixed: changes to apply · 3 bars left out"),
                              ("Filter applied · 1 layer(s)", False, "Mixed: changes to apply"),  # not said again yet
                              ("Slow on Roads · click Filter", True, "Mixed: Slow on Roads · click Filter")):
        modules.states["m3"] = dict(pending=True, slow=slow)
        zoned.tabs["m3"].set_status(line)
        zoned.zones.refresh_banner()
        assert [note.text() for note in _notes(zoned) if note.property("fm_note") == "pending"] == [waits]
    zoned.window.set_layout("columns")  # each panel shows its own line there
    _flush()
    zoned.zones.refresh_banner()
    assert not [note for note in _notes(zoned) if note.property("fm_note") == "status"]


def test_a_note_without_room_is_cut_with_an_ellipsis_and_the_urgent_one_the_least(zoned):
    modules = zoned.modules
    modules.states = {"m1": dict(auto=True), "m2": dict(auto=True), "m3": dict(pending=True)}
    for button in zoned.window.action_buttons.values():
        button.setText("")  # icons in QGIS, not words: the room they leave is about what « Map » takes
    zoned.window.resize(1600, 700)
    zoned.zones.refresh_banner()
    _flush()
    assert all(note.shown_text() == note.text() for note in _notes(zoned))
    zoned.tabs["m1"].set_status("Filter applied on a great many layers of the project, one after the other")
    zoned.window.resize(1180, 700)  # little is left
    zoned.zones.refresh_banner()
    _flush()
    urgent, *others = _notes(zoned)
    assert any(note.shown_text().endswith("…") for note in others)
    assert all(note.toolTip() == note.text() for note in _notes(zoned))
    assert urgent.property("fm_note") == "pending" and urgent.width() >= urgent.minimumSizeHint().width()
    assert zoned.window.heading.isHidden()  # the name of the window gave its room to the tabs and to what waits
    assert all(tab.shown_text() == tab.text() for tab in zoned.window.tab_buttons.values())


def test_short_of_room_the_notes_go_on_a_line_of_their_own_what_waits_never_cut_away(zoned):
    """A dock whose buttons have no icon: Filter, Undo, Redo and Unfilter in words leave the notes no room in a window
    of 900 px. They go under the line of the banner, as wide as it, what waits for Filter whole; back beside the
    actions once the window is wide again, never under the width what waits is read in."""
    modules, window = zoned.modules, zoned.window
    modules.states = {"m1": dict(auto=True), "m2": dict(auto=True), "m3": dict(pending=True)}
    assert [button.text() for button in window.action_buttons.values()] == ["Filter", "Undo", "Redo", "Unfilter"]
    window.resize(900, 700)
    zoned.zones.refresh_banner()
    _flush()
    urgent = _notes(zoned)[0]
    filter_button = window.action_buttons["filter"]
    assert window.notes_below and urgent.property("fm_note") == "pending" and urgent.isVisible()
    assert urgent.shown_text() == urgent.text() and urgent.width() >= urgent.minimumSizeHint().width()
    assert window.notes.geometry().top() > filter_button.geometry().bottom()
    assert all(tab.shown_text() == tab.text() for tab in window.tab_buttons.values())
    # Their place in the line kept empty: the buttons keep their width (review of 19/12/2026, they stretched)
    assert filter_button.width() <= filter_button.sizeHint().width() + 1
    window.resize(1600, 700)  # room again for what they need beside the actions (cut with « … » there at most)
    _flush()
    assert not window.notes_below and urgent.width() >= urgent.minimumSizeHint().width()
    assert abs(window.notes.geometry().center().y() - filter_button.geometry().center().y()) <= 2
    window.resize(900, 700)
    _flush()
    window.show_tab("relations")  # hidden with the actions: no line of their own
    _flush()
    assert not window.notes_below and window.notes.isHidden()


def test_with_words_on_its_buttons_beside_map_the_note_that_waits_is_never_cut_away(zoned):
    """A dock whose buttons have no icon: Filter, Undo, Redo and Unfilter in words, and « Map », leave the notes
    less room. What waits for Filter is never under its least width, its panel named (on the line of the banner or
    under it); the tabs keep their words."""
    modules, window = zoned.modules, zoned.window
    modules.states = {"m1": dict(auto=True), "m2": dict(auto=True), "m3": dict(pending=True)}
    assert [button.text() for button in window.action_buttons.values()] == ["Filter", "Undo", "Redo", "Unfilter"]
    zoned.tabs["m1"].set_status("Filter applied on a great many layers of the project, one after the other")
    window.resize(1180, 700)
    zoned.zones.refresh_banner()
    _flush()
    assert window.map_button.isVisible() and window.map_button.shown_text() == "Map"
    urgent, *others = _notes(zoned)
    assert urgent.property("fm_note") == "pending" and urgent.isVisible()
    assert urgent.width() >= urgent.minimumSizeHint().width() and urgent.shown_text().startswith("Mixed")
    assert all(note.toolTip() == note.text() for note in _notes(zoned))
    assert all(tab.shown_text() == tab.text() for tab in window.tab_buttons.values())


def test_unfilter_undo_and_redo_name_their_panels(zoned):
    modules = zoned.modules
    modules.states = {"m1": dict(applied=True, undo=True), "m2": dict(), "m3": dict(applied=True, undo=True,
                                                                                   redo=True)}
    zoned.zones.refresh_banner()
    buttons = zoned.window.action_buttons
    assert buttons["undo"].toolTip() == "Undo in Choose, Mixed" and buttons["redo"].toolTip() == "Redo in Mixed"
    buttons["unfilter"].click()
    assert modules.runs == [("m1", "unfilter"), ("m3", "unfilter")]
    modules.runs.clear()
    buttons["redo"].click()
    assert modules.runs == [("m3", "redo")]  # one panel can: it is the one
    modules.runs.clear()
    buttons["undo"].click()  # two can: the user says which, nothing is undone yet
    assert modules.runs == []
    menu = buttons["undo"].findChild(QtWidgets.QMenu, "menu_panels_window_undo")
    assert [action.text() for action in menu.actions()] == ["Choose", "Mixed"]
    menu.actions()[1].trigger()
    assert modules.runs == [("m3", "undo")]
    menu.hide()


def test_nothing_waits_nothing_is_offered(zoned):
    zoned.modules.states = {"m1": dict(), "m2": dict(), "m3": dict()}
    zoned.zones.refresh_banner()
    assert not any(button.isEnabled() for button in zoned.window.action_buttons.values())
    assert zoned.window.action_buttons["undo"].toolTip() == "Nothing to undo"


# --- what the user sets over the automatic arrangement --------------------------------------------------------------

QTest = importlib.import_module(BINDING + ".QtTest").QTest
LEFT = QtCore.Qt.MouseButton.LeftButton
NONE = QtCore.Qt.MouseButton.NoButton
BARS = [dict(value="a", count=4), dict(value="b", count=2), dict(value="c", count=1)]


def _mouse(widget, kind, place, buttons=LEFT, button=LEFT):
    place = QtCore.QPoint(place)
    QtWidgets.QApplication.sendEvent(widget, QtGui.QMouseEvent(
        kind, QtCore.QPointF(place), QtCore.QPointF(widget.mapToGlobal(place)), button, buttons,
        QtCore.Qt.KeyboardModifier.NoModifier))


def _press(widget, place):
    _mouse(widget, QtCore.QEvent.Type.MouseButtonPress, place)


def _move(widget, place):
    _mouse(widget, QtCore.QEvent.Type.MouseMove, place, button=NONE)


def _release(widget, place):
    _mouse(widget, QtCore.QEvent.Type.MouseButtonRelease, place, buttons=NONE)


def _shown(zones, zone):
    """The widgets of ``zone``, half after half."""
    return [row for key in zones.window.members for row, found in zones._arranged.get(key, ()) if found == zone]


def _drag_by_name(zones, frame, onto):
    """``frame`` pressed on its name, dragged onto the middle of ``onto`` (a frame of the same zone)."""
    start = frame.title.geometry().center()
    _press(frame, start)
    _move(frame, start + QtCore.QPoint(QtWidgets.QApplication.startDragDistance() + 2, 0))
    _flush()
    space = frame.parentWidget()
    _move(frame, frame.mapFrom(space, onto.geometry().center()))
    _flush()


def _two_columns(zoned):
    """The window so wide that the block of the third panel holds two columns of tiles."""
    zoned.window.resize(1900, 700)
    _flush()
    assert zoned.zones._halves["module_m3"].columns[1] >= 2


def _columns_chart(zoned, row_id="m3.w1"):
    chart = _view(zoned.tabs[row_id.split(".")[0]], row_id)[1].chart
    chart.shape = "columns"
    chart.set_bars(BARS)
    chart._fit()
    _flush()
    return chart


def test_a_tile_dragged_by_its_name_moves_among_the_tiles_escape_puts_it_back(zoned):
    zones, window = zoned.zones, zoned.window
    said = []
    window.adjusted.connect(lambda: said.append(dict(window.adjustments)))
    first, second = (zones._lent[row].frame for row in ("m3.w1", "m3.w3"))
    assert _shown(zones, "tiles") == ["m3.w1", "m3.w3"]
    _drag_by_name(zones, first, second)
    assert zones.gesture is not None and first.property("fm_moving") is True
    assert _shown(zones, "tiles") == ["m3.w3", "m3.w1"]  # the other made room while it is dragged
    assert window.adjustments == {}  # nothing kept before it is let go
    _release(first, first.title.geometry().center())
    _flush()
    assert zones.gesture is None and not first.property("fm_moving")
    assert window.adjustments["order"] == ["m3.w3", "m3.w1"] and len(said) == 1
    zones.sync()  # arranged again: as the user put them
    assert _shown(zones, "tiles") == ["m3.w3", "m3.w1"]
    # Dragged again, and Escape: back where it was, nothing kept.
    _drag_by_name(zones, first, second)
    assert _shown(zones, "tiles") == ["m3.w1", "m3.w3"]
    QTest.keyClick(first, QtCore.Qt.Key.Key_Escape)
    _flush()
    assert zones.gesture is None and _shown(zones, "tiles") == ["m3.w3", "m3.w1"]
    assert window.adjustments["order"] == ["m3.w3", "m3.w1"] and len(said) == 1


def test_a_widget_never_leaves_its_zone_nor_a_filter_the_group_of_its_panel(zoned):
    zones = zoned.zones
    figure = zones._lent["m2.w1"].frame
    _drag_by_name(zones, figure, zones._lent["m3.w1"].frame)  # onto a tile: another zone
    _release(figure, figure.title.geometry().center())
    assert zoned.window.adjustments == {}
    rail = zones._lent["m3.w2"].frame
    zones.key(rail, "Alt+Up")  # the only filter of its half: it stays, never in the half of another panel
    assert zoned.window.adjustments == {} and [[row for row, zone in zones._arranged[key] if zone == "rail"]
                                               for key in ("module_m1", "module_m3")] == [["m1.w1"], ["m3.w2"]]


def test_a_click_in_a_tile_still_picks_and_a_click_on_its_name_moves_nothing(zoned):
    chart = _columns_chart(zoned)
    frame = zoned.zones._lent["m3.w1"].frame
    QTest.mouseClick(chart, LEFT, QtCore.Qt.KeyboardModifier.NoModifier, chart.bar_rects()[1].center().toPoint())
    assert chart.picked["values"] == ["b"]
    place = frame.title.geometry().center()
    _press(frame, place)
    _move(frame, place + QtCore.QPoint(1, 0))  # under the drag distance
    _release(frame, place)
    assert zoned.zones.gesture is None and zoned.window.adjustments == {}


def test_an_edge_dragged_sets_the_columns_and_the_height_of_a_tile_and_its_chart_follows(zoned):
    zones = zoned.zones
    _two_columns(zoned)
    chart = _columns_chart(zoned)
    frame = zones._lent["m3.w1"].frame
    before = (frame.width(), frame.height(), chart.height())
    corner = next(edge for edge in frame.edges if edge.edges == 3)
    assert corner.cursor().shape() == QtCore.Qt.CursorShape.SizeFDiagCursor
    assert frame.width() - corner.x() <= 6 and not corner.geometry().intersects(chart.geometry())
    start = corner.rect().center()
    _press(corner, start)
    assert zones._band is not None and zones._band.isVisible()
    _move(corner, start + QtCore.QPoint(frame.width() // 2 + 20, 5 * 24))
    preview = zones._band.geometry()
    assert preview.width() > 1.9 * before[0] and preview.height() >= before[1] + 4 * 24
    _release(corner, start + QtCore.QPoint(frame.width() // 2 + 20, 5 * 24))
    _flush()
    sizes = zoned.window.adjustments["tiles"]["m3.w1"]
    assert sizes["span"] == 2 and sizes["height"] % 24 == 0 and zones._band is None
    grid = zones._halves["module_m3"].tiles_grid
    assert grid.getItemPosition(grid.indexOf(frame))[3] == 2 and frame.width() > 1.9 * before[0]
    assert frame.height() >= sizes["height"] - 1 and chart.offered > 0 and chart.height() > before[2]
    # The columns as high as the chart now is, and a click on one picks it.
    rects = chart.bar_rects()
    assert abs(rects[0].height() - (chart._plot())) < 1 and rects[0].bottom() <= chart.height()
    assert abs(rects[1].height() - chart._plot() / 2) < 1
    QTest.mouseClick(chart, LEFT, QtCore.Qt.KeyboardModifier.NoModifier, rects[2].center().toPoint())
    assert chart.picked["values"] == ["c"]
    # Double-clicked, the bottom edge: the height automatic again, the span kept.
    bottom = next(edge for edge in frame.edges if edge.edges == 2)
    QTest.mouseDClick(bottom, LEFT)
    _flush()
    assert zoned.window.adjustments["tiles"]["m3.w1"] == {"span": 2} and chart.offered == 0


def test_a_pie_set_higher_draws_larger_beside_its_whole_legend_and_a_click_finds_its_slice(zoned):
    from math import cos, radians, sin
    zones = zoned.zones
    chart = _view(zoned.tabs["m3"], "m3.w1")[1].chart
    chart.shape = "pie"
    chart.set_bars(BARS)
    chart._fit()
    _flush()
    small = chart._pie_layout()[0].width()
    zones._set_sizes("m3.w1", height=360)  # one column: higher only
    _flush()
    for _again in range(2):  # laid out again (a panel read again, the window resized): the same
        zones.sync()
        _flush()
        circle, angles, legend = chart._pie_layout()
        assert chart.offered > 0 and circle.width() > small and circle.height() <= chart.height() - 4
        assert all(rect.right() <= chart.width() + 1 for rect in legend)  # its legend whole beside it
        assert legend[0].left() >= circle.right()
    for index, (start, end) in enumerate(angles):
        angle = radians((start + end) / 2 / 16)
        radius = circle.width() / 4
        point = QtCore.QPointF(circle.center().x() + radius * sin(angle), circle.center().y() - radius * cos(angle))
        assert chart.bar_at(point.toPoint()) == index
    zones._set_sizes("m3.w1", height=None)
    _flush()
    assert chart.offered == 0 and chart._pie_layout()[0].width() == small


def test_a_few_figures_share_their_row_each_at_most_so_wide_from_the_left(zoned):
    zones, tab = zoned.zones, zoned.tabs["m3"]
    zoned.window.resize(1300, 700)
    _flush()
    alone = zones._lent["m2.w1"].frame
    assert alone.x() == 0 and alone.width() == 320  # one figure: never a banner
    module = dict(tab._module)
    module["rows"] = list(module["rows"]) + [_row("m3", n, "stat", title, field="")
                                             for n, title in ((4, "Total"), (5, "Others"), (6, "More"))]
    tab.set_module(module)
    zoned.window.resize(1900, 700)
    _flush()
    figures = zones._halves["module_m3"].figures
    frames = [zones._lent[row].frame for row in ("m3.w4", "m3.w5", "m3.w6")]
    assert figures.width() < 3 * 320 + 2 * 12  # narrower than three at their widest: they share it
    assert max(frame.width() for frame in frames) - min(frame.width() for frame in frames) <= 1
    assert frames[0].x() == 0 and frames[-1].geometry().right() >= figures.width() - 2
    assert len({frame.y() for frame in frames}) == 1  # one row
    zoned.window.resize(800, 700)  # its block narrower: the row wraps, the figures as wide as each other
    _flush()
    assert len({frame.y() for frame in frames}) >= 2 and frames[2].x() == 0
    assert max(frame.width() for frame in frames) - min(frame.width() for frame in frames) <= 1


def test_the_keys_move_and_size_the_focused_tile(zoned):
    zones = zoned.zones
    _two_columns(zoned)
    frame = zones._lent["m3.w1"].frame
    shortcuts = [item for item in frame.findChildren(QtGui.QShortcut if hasattr(QtGui, "QShortcut")
                                                   else QtWidgets.QShortcut)]
    assert sorted(item.key().toString() for item in shortcuts) == sorted(
        ["Alt+Left", "Alt+Up", "Alt+Right", "Alt+Down", "Alt+Shift+Left", "Alt+Shift+Right", "Alt+Shift+Up",
         "Alt+Shift+Down"])
    assert {item.context() for item in shortcuts} == {QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut}
    zones.key(frame, "Alt+Right")
    assert _shown(zones, "tiles") == ["m3.w3", "m3.w1"]
    zones.key(frame, "Alt+Shift+Right")
    zones.key(frame, "Alt+Shift+Right")
    assert zoned.window.adjustments["tiles"]["m3.w1"]["span"] == min(4, zones._halves["module_m3"].columns[1], 3)
    zones.key(frame, "Alt+Shift+Down")
    height = zoned.window.adjustments["tiles"]["m3.w1"]["height"]
    assert height % 24 == 0 or height == zones._lent["m3.w1"].natural
    zones.key(frame, "Alt+Shift+Down")
    assert zoned.window.adjustments["tiles"]["m3.w1"]["height"] == height + 24


def test_automatic_size_and_reset_the_layout(zoned):
    zones, window = zoned.zones, zoned.window
    zones._set_sizes("m3.w1", span=2, height=240)
    zones._set_order(["m3.w3", "m3.w1"])
    menu = zones.menu("module_m3", zones._lent["m3.w1"])
    automatic = next(action for action in menu.actions()
                     if action.objectName() == "action_panels_window_automatic_size")
    assert automatic.isEnabled() and automatic.text() == "Automatic size"
    automatic.trigger()
    assert "tiles" not in window.adjustments and window.adjustments["order"] == ["m3.w3", "m3.w1"]
    assert window.more_button.isVisible()
    window.more_button.click()
    menu = window.more_button.findChild(QtWidgets.QMenu, "menu_panels_window_more")
    reset = next(action for action in menu.actions() if action.objectName() == "action_panels_window_reset_layout")
    assert reset.isEnabled() and reset.text() == "Reset the layout of the window"
    reset.trigger()
    menu.close()
    assert window.adjustments == {} and _shown(zones, "tiles") == ["m3.w1", "m3.w3"]


def test_what_the_user_set_comes_back_after_the_columns_and_the_dock_sees_nothing_of_it(zoned):
    zones, window = zoned.zones, zoned.window
    chart = _columns_chart(zoned)
    window.set_layout("columns")
    _flush()
    in_dock = chart.height()
    window.set_layout("zones")
    zones._set_sizes("m3.w1", span=2, height=480)
    _flush()
    assert chart.offered > 0 and chart.height() > in_dock
    window.resize(600, 700)  # too narrow: columns, every control as in the dock
    _flush()
    assert not zones.active and chart.offered == 0 and chart.height() == in_dock  # not the height of its tile
    window.resize(1300, 700)
    _flush()
    assert zones.active and chart.offered > 0 and window.adjustments["tiles"]["m3.w1"] == {"span": 2, "height": 480}


# --- what the review of the zones found ----------------------------------------------------------------------------

def _wait_queue(zones):
    for _round in range(10):
        _app().processEvents()
        QtCore.QThread.msleep(zones._wait.interval() + 5)
    _app().processEvents()


def test_a_drag_never_takes_the_keyboard_and_ends_when_the_window_is_deactivated(zoned):
    zones, window = zoned.zones, zoned.window
    first, second = (zones._lent[row].frame for row in ("m3.w1", "m3.w3"))
    _drag_by_name(zones, first, second)
    assert zones.gesture is not None and QtWidgets.QWidget.keyboardGrabber() is None
    assert _shown(zones, "tiles") == ["m3.w3", "m3.w1"]
    QtWidgets.QApplication.sendEvent(window, QtCore.QEvent(QtCore.QEvent.Type.WindowDeactivate))  # Alt+Tab
    assert zones.gesture is None and not first.property("fm_moving") and zones._escape is None
    assert _shown(zones, "tiles") == ["m3.w1", "m3.w3"] and window.adjustments == {}  # put back, nothing kept
    _release(first, first.title.geometry().center())  # its release, come later: nothing
    assert window.adjustments == {}
    # Its frame losing the focus, or Escape of the window, end it the same way.
    _drag_by_name(zones, first, second)
    QtWidgets.QApplication.sendEvent(first, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut))
    assert zones.gesture is None
    _drag_by_name(zones, first, second)
    zones._escape.activated.emit()
    assert zones.gesture is None and _shown(zones, "tiles") == ["m3.w1", "m3.w3"]


def test_a_pass_that_begins_during_a_gesture_cancels_it_before_its_frame_is_disabled(zoned):
    zones, tab = zoned.zones, zoned.tabs["m3"]
    frame = zones._lent["m3.w1"].frame
    corner = next(edge for edge in frame.edges if edge.edges == 3)
    _press(corner, corner.rect().center())
    _move(corner, corner.rect().center() + QtCore.QPoint(40, 60))
    assert zones.gesture is not None and zones._band is not None
    tab.set_busy(True)  # a pass of the panel begins (by itself, or the next of the queue of Filter)
    _flush()
    assert zones.gesture is None and zones._band is None and not frame.isEnabled()
    _release(corner, corner.rect().center())
    assert zoned.window.adjustments == {}
    tab.set_busy(False)
    _flush()
    _drag_by_name(zones, frame, zones._lent["m3.w3"].frame)
    tab.set_busy(True)
    _flush()
    assert zones.gesture is None and not frame.property("fm_moving")
    tab.set_busy(False)


def test_a_panel_that_leaves_during_a_gesture_takes_it_along(zoned):
    zones, window = zoned.zones, zoned.window
    frame = zones._lent["m3.w1"].frame
    corner = next(edge for edge in frame.edges if edge.edges == 3)
    _press(corner, corner.rect().center())
    page = window.take("module_m3")
    assert zones.gesture is None and zones._band is None
    window.add("module_m3", page)
    _flush()
    assert zones.active


def test_a_choice_of_the_menu_made_after_its_row_was_built_again_acts_on_the_new_one(settings, zoned):
    tab = zoned.tabs["m3"]
    menu = zoned.zones.menu("module_m3", zoned.zones._lent["m3.w1"])
    use = next(action for action in menu.actions() if action.objectName() == "action_panels_window_use")
    old = _view(tab, "m3.w1")[0]
    module = dict(tab._module)
    module["rows"] = [dict(row, title="Renamed") if row["id"] == "m3.w1" else row for row in module["rows"]]
    tab.set_module(module)
    _flush()
    assert _view(tab, "m3.w1")[0] is not old
    use.trigger()  # it was checked: unchecked now
    assert not _view(tab, "m3.w1")[0].isChecked()
    module["rows"] = [row for row in module["rows"] if row["id"] != "m3.w1"]
    tab.set_module(module)
    _flush()
    use.trigger()  # its row gone: nothing, no error


def test_the_apply_of_a_waiting_panel_is_named_by_its_title_in_any_language(zoned, monkeypatch):
    zones_module = importlib.import_module(PKG + ".ui.layout.panels_zones")
    words = {"{}: changes to apply": "{}：待应用", "Filter {}": "筛选 {}"}
    monkeypatch.setattr(zones_module, "_tr", lambda text: words.get(text, text))
    zoned.modules.states = {"m3": dict(pending=True)}
    zoned.zones._said_last = None
    zoned.zones.refresh_banner()
    apply = zoned.window.notes.findChild(QtWidgets.QPushButton, "pushButton_panels_window_apply_module_m3")
    assert apply is not None and apply.toolTip() == "筛选 Mixed"


def test_the_queue_of_filter_waits_for_a_question_on_large_targets_and_for_the_busy_plugin(zoned):
    modules, zones = zoned.modules, zoned.zones
    modules.states = {"m1": dict(pending=True), "m3": dict(pending=True)}

    def asks(module_id, _command):  # the first panel asks whether to filter its large targets
        modules.states[module_id]["pending"] = False
        if module_id == "m1":
            modules._confirming = "m1"
    modules.on_run = asks
    zones.act("filter")
    _wait_queue(zones)
    assert modules.runs == [("m1", "filter")]  # the next one waits for the answer
    zoned.dock._plugin_busy = True
    modules._confirming = None  # answered
    _wait_queue(zones)
    assert modules.runs == [("m1", "filter")]  # the plugin busy: it still waits, it is not passed
    zoned.dock._plugin_busy = False
    _wait_queue(zones)
    assert modules.runs == [("m1", "filter"), ("m3", "filter")]


def test_unfilter_leaves_a_panel_that_is_busy_or_edited(zoned):
    zoned.modules.states = {"m1": dict(applied=True, busy=True), "m3": dict(applied=True)}
    zoned.zones.act("unfilter")
    assert zoned.modules.runs == [("m3", "unfilter")]


def test_the_keyboard_in_a_lent_control_names_its_panel(zoned):
    zones, tabs = zoned.zones, zoned.tabs
    control = _view(tabs["m3"], "m3.w1")[1]
    assert not tabs["m3"].isAncestorOf(control)
    assert zones.owner_of(control) is tabs["m3"] and zones.owner_of(zones._lent["m1.w1"].frame) is tabs["m1"]
    assert zones.owner_of(zoned.window.heading) is None
    holds = controller_module.ModulesController._holds
    assert holds(tabs["m3"], control) and not holds(tabs["m1"], control)
    zoned.window.set_layout("columns")
    _flush()
    assert zones.owner_of(control) is None and holds(tabs["m3"], control)


def test_a_lent_control_is_free_as_soon_as_its_panel_is(zoned):
    """The focus it lost with the operation is given back right then: a control still disabled would not take it."""
    tab, lent = zoned.tabs["m3"], zoned.zones._lent["m3.w2"]
    tab.set_busy(True)
    zoned.zones.refresh_banner()
    assert not lent.control.isEnabled()
    tab.set_busy(False)
    assert lent.control.isEnabled()


def test_the_focus_gone_to_the_banner_with_the_operation_is_given_back(zoned, monkeypatch):
    """The frame of a filter disabled, Qt hands its focus to the next widget: there Space would undo once more."""
    lost = controller_module.ModulesController._focus_lost
    owner = types.SimpleNamespace(_tabs=zoned.tabs, _holds=controller_module.ModulesController._holds)
    frame, other = zoned.zones._lent["m3.w2"].frame, zoned.zones._lent["m1.w1"].frame
    elsewhere = QtWidgets.QPushButton()
    for now, expected in ((None, True), (zoned.window.action_buttons["undo"], True), (other, False),
                          (elsewhere, False)):  # the user went to another panel, or window: left there
        monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda now=now: now))
        assert lost(owner, frame) is expected, now


def test_a_folded_tile_is_not_kept_high_and_is_again_unfolded(zoned, monkeypatch):
    zones = zoned.zones
    lent = zones._lent["m3.w1"]
    zones._set_sizes("m3.w1", height=480)
    _flush()
    assert lent.frame.minimumHeight() == 480
    folded = [True]
    monkeypatch.setattr(lent.holder, "isCollapsed", lambda: folded[0], raising=False)
    zones.sync()
    _flush()
    assert lent.frame.minimumHeight() == 0 and zoned.window.adjustments["tiles"]["m3.w1"] == {"height": 480}
    folded[0] = False
    zones.sync()
    _flush()
    assert lent.frame.minimumHeight() == 480


def test_the_keys_of_a_field_stay_its_own(zoned, monkeypatch):
    """Real focus, real keys: Alt+Down is the field's, once, and moves the widget when the focus is on its frame."""
    test = importlib.import_module(BINDING + ".QtTest").QTest
    zones, window = zoned.zones, zoned.window
    frame = zones._lent["m3.w2"].frame  # the range of the rail: its boxes of numbers
    box = frame.findChild(QtWidgets.QAbstractSpinBox)
    window.activateWindow()
    box.setFocus()
    _flush()
    assert QtWidgets.QApplication.focusWidget() is not None and frame.typed_in()
    asked, seen = [], []
    key = zones.key
    monkeypatch.setattr(zones, "key", lambda *args: (asked.append(args[1]), key(*args)))

    class Watch(QtCore.QObject):
        def eventFilter(self, _watched, event):  # noqa: N802 - Qt name
            if event.type() == QtCore.QEvent.Type.KeyPress and event.key() != QtCore.Qt.Key.Key_Alt:
                seen.append((event.key(), event.modifiers()))
            return False
    watch, focus = Watch(), QtWidgets.QApplication.focusWidget()
    focus.installEventFilter(watch)
    alt = QtCore.Qt.KeyboardModifier.AltModifier
    test.keyClick(focus, QtCore.Qt.Key.Key_Down, alt)
    focus.removeEventFilter(watch)
    assert asked == [] and len(seen) == 1 and seen[0][0] == QtCore.Qt.Key.Key_Down and seen[0][1] & alt
    assert window.adjustments == {}
    frame.setFocus()
    _flush()
    assert not frame.typed_in()
    test.keyClick(frame, QtCore.Qt.Key.Key_Down, alt)
    assert asked == ["Alt+Down"]


def test_the_banner_is_offered_again_once_a_question_is_refused(zoned):
    """Nothing tells the panels that a question on large targets was closed, or the plugin free again."""
    modules = zoned.modules
    modules.states = {"m1": dict(), "m2": dict(), "m3": dict(pending=True)}
    modules._confirming = "m3"
    zoned.zones.refresh_banner()
    button = zoned.window.action_buttons["filter"]
    assert not button.isEnabled()
    modules._confirming = None
    for _round in range(60):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert button.isEnabled() and not zoned.zones._again.isActive()


def test_a_panel_that_leaves_is_no_longer_waiting_for_filter(zoned):
    """Its id may be that of a panel of the next project."""
    zones, modules, window = zoned.zones, zoned.modules, zoned.window
    modules.states = {"m1": dict(pending=True), "m2": dict(), "m3": dict(pending=True)}
    modules.on_run = lambda *_args: setattr(modules, "_feedback", object())
    zones.act("filter")
    assert modules.runs == [("m1", "filter")] and zones._queue == ["module_m3"]
    page = window.take("module_m3")
    assert zones._queue == []
    window.add("module_m3", page)
    modules._feedback = None
    for _round in range(20):
        _app().processEvents()
        QtCore.QThread.msleep(10)
    assert modules.runs == [("m1", "filter")]


# --- its map -------------------------------------------------------------------------------------------------------

def _left(window, widget):
    return widget.mapTo(window, QtCore.QPoint(0, 0)).x()


def _blocks(window):
    return [window.block_of(key) for key in ("module_m1", "module_m2", "module_m3")]


def _drag_map(window, left):
    """The user drags the handle at the left of the map so that it starts ``left`` (of the row)."""
    splitter, window_map = window.splitter, window.window_map
    splitter.moveSplitter(left - splitter.handleWidth(), splitter.indexOf(window_map))
    _flush()


def test_in_zones_the_map_stands_in_the_middle_of_the_blocks_and_leaves_them_what_they_need(zoned):
    """Half the room, unless the blocks of both sides no longer hold beside it whole: it gives way first (decided on
    20/12/2026), never narrower than its least; a block never narrower than a tile."""
    zones, window = zoned.zones, zoned.window
    for button in window.action_buttons.values():
        button.setText("")  # the icons of the buttons of the dock in QGIS: the window can be 600 px wide
    made, _let_go = fake_map(window)
    rules = importlib.import_module(PKG + ".core.modules.panels_window")
    window.set_map_shown(True)
    _flush()
    window_map, viewport = window.window_map, window.columns_scroll.viewport()
    first, second, third = _blocks(window)
    assert zones.active and window_map.parentWidget() is window.splitter and window_map.isVisible() and len(made) == 1
    assert _left(window, second) < _left(window, window_map) < _left(window, third)
    assert not window.map_squeezed and window.splitter.width() == viewport.width()  # both sides whole: no scroll
    assert all(block.width() >= rules.ZONE_LEAST for block in (first, second, third))
    assert rules.MAP_LEAST <= window_map.width() < viewport.width() // 2  # three blocks of tiles: it gave way
    window.resize(2400, 900)
    _flush()
    frame = window.splitter.width() - window.splitter.contentsRect().width()
    room = viewport.width() - frame - 3 * window.splitter.handleWidth()
    assert window_map.isVisible() and abs(window_map.width() - round(room / 2)) <= 1  # half the room: they hold
    window.resize(600, 600)  # columns, too narrow for the map: it hides, the banner says why
    _flush()
    assert not zones.active and window_map.isHidden() and window.map_squeezed
    window.resize(1300, 700)
    _flush()
    assert zones.active and window_map.isVisible() and len(made) == 1
    window.set_map_shown(False)
    _flush()
    assert window_map.isHidden() and window.splitter.width() == viewport.width()  # the blocks join, fill the window


def test_the_map_keeps_the_width_its_handle_gave_it_until_the_layout_is_reset(zoned):
    window = zoned.window
    fake_map(window)
    said = []
    window.map_chosen.connect(lambda: said.append(True))
    window.resize(1600, 900)
    window.set_map_shown(True)
    _flush()
    window_map, second = window.window_map, window.block_of("module_m2")
    _drag_map(window, window_map.x() + 100)  # the user drags the handle between the second block and the map
    width = window_map.width()
    assert window.map_width == width and said
    # the block beside it keeps the width it showed, as with the handle between two blocks: nothing jumps
    assert window.adjustments == {"widths": {"module_m2": second.width()}}
    window.resize(2000, 900)
    _flush()
    assert window_map.width() == width  # the other blocks take what the window gains
    window.more_button.click()
    menu = window.more_button.findChild(QtWidgets.QMenu, "menu_panels_window_more")
    reset = next(action for action in menu.actions() if action.objectName() == "action_panels_window_reset_layout")
    assert reset.isEnabled()
    reset.trigger()
    menu.close()
    _flush()
    assert window.map_width is None and window.map_state() == {"shown": True} and window.adjustments == {}
    frame = window.splitter.width() - window.splitter.contentsRect().width()
    room = window.columns_scroll.viewport().width() - frame - 3 * window.splitter.handleWidth()
    assert abs(window_map.width() - round(room / 2)) <= 1


def test_in_zones_the_width_of_the_map_kept_from_its_handle_is_the_one_shown(zoned):
    """Review of 20/12/2026: the splitter lets a block go down to what its widgets need, the layout of zones keeps a
    tile whole in each: 709 px were kept for a map shown 438 px wide at 1300 px. What is kept is what shows, the block
    beside it too."""
    window = zoned.window
    fake_map(window)
    rules = importlib.import_module(PKG + ".core.modules.panels_window")
    window.resize(1300, 700)
    window.set_map_shown(True)
    _flush()
    window_map, second = window.window_map, window.block_of("module_m2")
    _drag_map(window, 0)  # as far as the blocks at its left would be nothing
    assert window.map_width == window_map.width() and window_map.width() >= rules.MAP_LEAST
    assert window.adjustments["widths"]["module_m2"] == second.width() >= rules.ZONE_LEAST
    window.resize(1301, 700)
    _flush()
    assert window_map.width() == window.map_width and second.width() == window.adjustments["widths"]["module_m2"]


def test_a_drag_of_its_handle_across_a_column_of_tiles_takes_the_map_all_the_way(zoned):
    """The tiles laid out again as the drag crosses a column of theirs do not take the map back a step."""
    zones, window = zoned.zones, zoned.window
    fake_map(window)
    window.set_map_shown(True)
    window.resize(2400, 700)  # the blocks at its left wide enough for columns of tiles, fewer as the map widens
    _flush()
    window_map = window.window_map
    columns, missed = {tuple(half.columns for half in zones._halves.values())}, []
    for width in range(300, 1100, 40):
        _drag_map(window, window_map.x() + window_map.width() - width)  # the handle at its left
        columns.add(tuple(half.columns for half in zones._halves.values()))
        if window_map.width() != width or window.map_width != width:
            missed.append((width, window_map.width(), window.map_width))
    assert len(columns) > 1 and missed == []


def test_back_in_columns_a_double_click_on_the_handle_of_the_map_gives_it_its_automatic_width(zoned):
    window = zoned.window
    fake_map(window)
    window.set_map_shown(True)
    _flush()
    window.set_layout("columns", by_user=True)  # the map stays in the middle of the blocks, its handles with it
    _flush()
    window_map, splitter = window.window_map, window.splitter
    assert window_map.parentWidget() is splitter and window_map.isVisible()
    assert splitter.indexOf(window_map) == 2
    _drag_map(window, window_map.x() + 60)
    assert window.map_width == window_map.width()
    handle = splitter.handle(splitter.indexOf(window_map))
    assert handle.toolTip() == "Drag to size the map. Double-click: its automatic width again"
    _double_click(handle)
    _flush()
    assert window.map_width is None and window.map_state() == {"shown": True}


def test_in_a_duo_the_half_above_shows_the_widgets_lent_to_it_since_whole(zoned):
    """Its scroll area keeps the size its widgets had when it was first asked: the half above of a duo is as high as
    what is lent to it since all the same, nothing under its edge."""
    window, tab = zoned.window, zoned.tabs["m1"]
    zoned.dock._fm_sections = types.SimpleNamespace(
        top_rail=types.SimpleNamespace(sections=lambda: ["module_m1", "module_m3"]),
        bottom_rail=types.SimpleNamespace(sections=lambda: ["module_m2"]),
        _mates={"module_m1": "module_m2", "module_m2": "module_m1"})
    window._arrange()
    _flush()
    upper = window.block_of("module_m1").upper
    assert upper.place == "top" and upper.zoned and window.block_of("module_m2") is window.block_of("module_m1")
    module = dict(tab._module)
    module["rows"] = list(module["rows"]) + [_row("m1", number, "range", f"Size {number}", field=f"s{number}",
                                                  minimum=0, maximum=9) for number in (2, 3, 4)]
    tab.set_module(module)
    _flush()
    window.fit_soon()
    _flush()
    area = upper.zone_area
    assert area.widget().sizeHint().height() > 150  # four ranges to choose in
    assert area.verticalScrollBar().maximum() == 0 and upper.height() == upper.maximumHeight() == upper.need()


def test_the_half_above_fits_again_when_what_it_holds_grows_later(zoned):
    """Review of 19/12/2026: in zones only the page of a panel was watched, hidden there: a list filled later, an
    error line or another font left the half above of a duo at its height of before, what it holds under its edge."""
    window = zoned.window
    zoned.dock._fm_sections = types.SimpleNamespace(
        top_rail=types.SimpleNamespace(sections=lambda: ["module_m1", "module_m3"]),
        bottom_rail=types.SimpleNamespace(sections=lambda: ["module_m2"]),
        _mates={"module_m1": "module_m2", "module_m2": "module_m1"})
    window._arrange()
    _flush()
    upper = window.block_of("module_m1").upper
    before = upper.height()
    zoned.zones._lent["m1.w1"].control.setMinimumHeight(before + 120)  # as a list filled once its values are read
    _settled()
    assert upper.need() > before + 120
    assert upper.height() == upper.need() and upper.zone_area.verticalScrollBar().maximum() == 0


def test_a_block_is_never_narrower_than_the_widest_widget_of_its_zones_the_blocks_scroll_across(zoned):
    """Review of 19/12/2026: the least width of a block left out the widgets lent to its halves, four blocks in
    1000 px cut a list or a range wider than 225 px. A block stops at its widest widget; narrower still, the blocks
    scroll across."""
    window = zoned.window
    lent = zoned.zones._lent["m1.w1"]
    lent.control.setMinimumWidth(560)
    _settled()
    block, area = window.block_of("module_m1"), window.column("module_m1").zone_area

    def whole():
        edge = lent.control.mapTo(area.viewport(), QtCore.QPoint(lent.control.width(), 0)).x()
        return lent.control.width() >= 560 and edge <= area.viewport().width()
    assert block.minimumSizeHint().width() > 560 and whole()
    window.resize(1000, 700)
    _settled()
    assert window.shows_zones() and whole()
    assert window.splitter.width() > window.columns_scroll.viewport().width()  # they scroll across, none is cut
    lent.control.setMinimumWidth(0)
    _settled()
    assert window.splitter.width() == window.columns_scroll.viewport().width()  # room enough again: filled


def test_a_tile_set_lays_out_its_half_alone_and_a_half_made_while_shown_is_drawn_by_the_sheet(zoned, monkeypatch):
    """Review of 19/12/2026: a tile set made every block and every half again; a half made while the window shows
    was left as the platform draws it under Qt 5 (``_restyle`` ran only once shown)."""
    window, zones = zoned.window, zoned.zones
    made = []
    zones.sync, window._arrange = lambda: made.append("sync"), lambda: made.append("arrange")
    zones._set_sizes("m3.w1", span=2)
    zones._set_order(["m3.w3", "m3.w1"])
    assert made == [] and window.adjustments["tiles"]["m3.w1"] == {"span": 2}
    _flush()
    places = {zones._lent[row].frame: row for row in ("m3.w1", "m3.w3")}
    grid = zones._halves["module_m3"].tiles_grid
    found = [places[grid.itemAt(index).widget()] for index in range(grid.count())
             if grid.itemAt(index).widget() in places]
    assert found == ["m3.w3", "m3.w1"]  # in the order set, laid out at once
    del zones.sync, window._arrange
    styled = []
    monkeypatch.setattr(zones, "_restyle", lambda: styled.append(True))
    page = window.take("module_m3")
    _flush()
    window.add("module_m3", page)
    _flush()
    assert styled and zones._halves.get("module_m3") is not None


# --- a tile with nothing to show -----------------------------------------------------------------------------------

def test_a_tile_with_nothing_to_show_is_one_line_that_unfolds_and_whole_again_once_it_shows(zoned):
    zones, tab = zoned.zones, zoned.tabs["m3"]
    module = dict(tab._module)
    module["rows"] = list(module["rows"]) + [_row("m3", 4, "results", "Results", key="id", fields=["seats"])]
    tab.set_module(module)
    _flush()
    lent = zones._lent["m3.w4"]
    control, frame = lent.control, lent.frame
    assert control.note.text() == "No feature is left." and control.table.isHidden()
    assert lent.folded and control.isHidden() and frame.title.text() == "Results · No feature is left."
    assert frame.height() < zones._lent["m3.w1"].frame.height()  # one line, not as high as a chart
    button = frame.fold_button
    assert button.isVisible() and button.toolTip() == "Unfold “Results”"
    button.click()
    _flush()
    assert not lent.folded and control.isVisible() and button.toolTip() == "Fold “Results”"
    button.click()
    _flush()
    assert lent.folded and control.isHidden()
    lines = types.SimpleNamespace(lines=[(1, ["Café", 3])], count=1)
    control.set_results(lines, {}, None)  # something to show: whole again by itself
    _flush()
    assert not lent.folded and control.isVisible() and button.isHidden() and frame.title.text() == "Results"
    control.set_results(None, {}, None)  # empty again: one line again
    _flush()
    assert lent.folded
    holder = lent.holder
    holder.isCollapsed = lambda: True  # its row folded meanwhile (QgsCollapsibleGroupBox, in QGIS)
    control.set_results(lines, {}, None)  # something to show: no longer one line, but folded as its row
    _flush()
    assert not lent.folded and control.isHidden()
    del holder.isCollapsed
    control.show()  # its row unfolded (ModuleTab._configure)
    control.set_results(None, {}, None)
    _flush()
    assert lent.folded
    zoned.window.set_layout("columns")  # back in its row as it was there: shown
    assert not control.isHidden() and _in_its_row(tab, "m3.w4")
