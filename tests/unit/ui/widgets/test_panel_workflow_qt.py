"""Creating and editing a panel: the pencil, the menu of the bar of the session, an empty panel."""
import importlib
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    BINDING, PKG, QtCore, QtWidgets, View, free_ids, host, layout_editor, model, real_qt,
)

pytestmark = pytest.mark.unit
QTest = importlib.import_module(BINDING + ".QtTest").QTest


def actions(menu):
    return {action.objectName(): action for action in menu.findChildren(type(menu.menuAction()))
            if action.objectName()}


def test_the_pencil_edits_the_panel_the_keyboard_is_in(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    line = QtWidgets.QLineEdit(dock.EXPORTING)
    monkeypatch.setattr(QtWidgets.QApplication, "focusWidget", staticmethod(lambda: line))
    editor.toggle.click()
    assert editor.editing_host == "exporting" and editor.is_editing("exporting")
    assert not editor.is_editing("filtering") and not editor.is_editing("module_m1")
    editor.finish_button.click()
    assert not editor.editing


def test_a_click_on_the_pencil_leaves_the_keyboard_where_it_is(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    policy = editor.toggle.focusPolicy()
    assert policy == QtCore.Qt.FocusPolicy.TabFocus  # reached by Tab, not taken by a click


def test_the_bar_of_a_panel_leads_to_every_panel_and_the_bar_of_the_dock_does_not(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    assert not editor.panel_button.isHidden()
    menu = editor.panel_menu()
    assert list(actions(menu)) == ["action_layout_every_panel"]  # a panel of the plugin has no property to change
    actions(menu)["action_layout_every_panel"].trigger()
    assert editor.editing and editor.editing_host is None
    assert all(editor.is_editing(key) for key in ("exploring", "filtering", "exporting", "module_m1"))
    assert editor.panel_button.isHidden() and editor.panel_menu() is None
    assert not editor.widen()  # nothing wider than every panel


def test_widening_keeps_the_history_and_what_discard_puts_back(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("filtering")
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    session = editor.session
    assert editor.widen()
    assert editor.session == session and editor.changed() and editor.undo_button.isEnabled()
    assert editor.move_row("exporting." + next(iter(editor.positions()["exporting"])).split(".", 1)[1], "exporting", 1)
    editor.undo()
    editor.undo()
    assert editor.positions()["filtering"] == names and not editor.changed()
    editor.redo()
    assert editor.positions()["filtering"][1] == names[0]
    editor._confirm_discard = lambda: True
    editor.abandon_button.click()
    assert not editor.editing and editor.positions()["filtering"] == names


def test_widening_leaves_what_the_other_panels_did_meanwhile(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin_panel("module_m1")
    before = list(editor.positions()["module_m1"])
    assert editor.move_row(before[0], "module_m1", 1)
    live = ctrl.tab("m2").control("m2.w2")
    live.low.setValue(7)  # another panel, live during the session of this one
    ctrl.tab("m2").flush()
    assert editor.widen()
    assert not live.isEnabled()  # every panel is held now
    assert len(editor.history.undo_stack) == 1  # the step that only held the value of the other panel is gone
    editor.undo()
    assert editor.positions()["module_m1"] == before
    assert ctrl.tab("m2").widgets()[1]["low"] == 7  # Undo put back the move, not the value of the other panel
    editor.redo()
    editor._confirm_discard = lambda: True
    editor.abandon_button.click()
    assert not editor.editing and editor.positions()["module_m1"] == before
    assert ctrl.tab("m2").widgets()[1]["low"] == 7


def test_widening_does_not_bring_back_a_panel_deleted_during_the_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin_panel("module_m1")
    ctrl.delete("m2")
    assert editor.is_editing("module_m1") and ctrl.tab("m2") is None
    assert editor.widen()
    while editor.history.undo_stack:
        editor.undo()
    assert ctrl.tab("m2") is None and [module["id"] for module in ctrl.modules()] == ["m1"]
    editor.abandon()
    assert ctrl.tab("m2") is None


def test_the_bar_of_a_custom_panel_holds_its_commands(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    menu = editor.panel_menu()
    found = actions(menu)
    assert set(found) == {
        "action_panel_mate_none", "action_panel_mate_new",  # « Opens with »
        "action_layout_panel_add_widget", "action_layout_panel_rename", "action_layout_panel_duplicate",
        "action_panel_roles", "action_panel_role_explore", "action_panel_role_filter",  # « Role ▸ » (lot 3)
        "action_panel_role_read", "action_layout_panel_layout_rows", "action_layout_panel_layout_groups",
        "action_panel_placement", "action_panel_place_alone", "action_panel_place_above",  # « Placement ▸ »
        "action_panel_place_duo", "action_panel_place_window",
        "action_layout_panel_zoom", "action_layout_panel_delete", "action_layout_every_panel"}
    assert found["action_layout_panel_layout_groups"].isChecked()
    found["action_layout_panel_layout_rows"].trigger()
    assert ctrl.modules()[0].get("layout") == "rows" and editor.is_editing("module_m1")
    opened = []
    ctrl.edit_widget = lambda module_id, row_id="", kind="": opened.append((module_id, row_id, kind))
    found["action_layout_panel_add_widget"].trigger()
    assert opened == [("m1", "", "")]
    found["action_layout_panel_delete"].trigger()
    confirm = ctrl._menus[-1].findChild(QtWidgets.QPushButton, "pushButton_module_confirm")
    confirm.click()
    assert not ctrl.modules() and not editor.editing  # the panel of the session went: so did the session


def test_the_menu_of_the_bar_opens_under_its_button_and_never_blocks(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    assert editor.show_panel_menu() is None  # no session: no menu
    assert editor.begin_panel("filtering")
    menu = editor.show_panel_menu()
    assert menu is not None and menu.isVisible()
    menu.close()


def test_the_creation_button_is_there_without_a_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create_button.setParent(dock.dockWidgetContents)  # the rail of the fixture gives it no parent
    ctrl.create_button.show()
    dock.show()
    assert not editor.editing and not ctrl.create_button.isHidden()
    assert editor.begin_panel("filtering") and not ctrl.create_button.isHidden()
    assert editor.finish() and not ctrl.create_button.isHidden()


def test_creation_is_refused_and_said_while_the_layout_cannot_change(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    ctrl._feedback = object()
    try:
        assert ctrl.edit_module() is None and len(said) == 1 and not ctrl._editors
    finally:
        ctrl._feedback = None


def test_creation_during_a_session_ends_it_and_edits_the_new_panel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin()
    names = list(editor.positions()["filtering"])
    assert editor.move_row(names[0], "filtering", 1)
    dialog = ctrl.edit_module()
    dialog.title.setText("New panel")
    dialog.submitted.emit()
    assert editor.editing_host == "module_m2"
    assert editor.positions()["filtering"][1] == names[0]  # what the first session did is kept, as by Done


def test_an_empty_panel_says_what_to_do_and_offers_the_widgets_that_filter(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    dialog = ctrl.edit_module()
    dialog.title.setText("New panel")
    dialog.submitted.emit()
    tab = ctrl.tab("m2")
    assert editor.is_editing("module_m2")
    assert not tab.empty.isHidden() and not tab.add_widget.isHidden() and not tab.starters.isHidden()
    assert editor.inspector.isHidden()  # nothing to say about rows where there is none
    kinds_offered = [button.objectName() for button in tab.starters.findChildren(QtWidgets.QPushButton)]
    assert kinds_offered == ["pushButton_module_start_values", "pushButton_module_start_range",
                             "pushButton_module_start_spatial"]
    # Named as the editor names its lines: a range is of numbers or of days, as its field says
    assert [button.text() for button in tab.starters.findChildren(QtWidgets.QPushButton)] == [
        "Values", "Range", "Spatial filter"]
    opened = []
    ctrl.edit_widget = lambda module_id, row_id="", kind="": opened.append((module_id, row_id, kind))
    tab.findChild(QtWidgets.QPushButton, "pushButton_module_start_range").click()
    tab.add_widget.click()  # the plain button offers no kind
    assert opened == [("m2", "", "range"), ("m2", "", "")]


def test_the_editor_of_a_new_widget_starts_with_the_kind_it_was_asked(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    project = types.SimpleNamespace(mapLayers=lambda: {})
    for kind in ("values", "spatial", "cross"):  # a spatial list of 5.1.5 starts as a spatial filter
        editor = editor_module.WidgetEditor(project=project, kind=kind)
        assert editor.kind.currentData() == ("spatial" if kind == "cross" else kind)
        assert editor.windowTitle() == "Add widget"
        editor.deleteLater()
    plain = editor_module.WidgetEditor(project=project)
    assert plain.kind.currentIndex() == 0
    plain.deleteLater()


def test_a_new_chart_range_or_list_shows_its_name_until_the_box_is_changed(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    project = types.SimpleNamespace(mapLayers=lambda: {})
    for kind, named in (("values", True), ("range", True), ("chart", True), ("spatial", False)):
        editor = editor_module.WidgetEditor(project=project, kind=kind)
        assert editor.show_title.isChecked() is named and editor.description()["show_title"] is named, kind
        editor.deleteLater()
    editor = editor_module.WidgetEditor(project=project, kind="spatial")
    editor.kind.setCurrentIndex(editor.kind.findData("chart"))  # the box follows the kind...
    assert editor.show_title.isChecked()
    editor.show_title.setChecked(False)
    editor.kind.setCurrentIndex(editor.kind.findData("values"))  # ...until it is changed
    assert not editor.show_title.isChecked()
    editor.deleteLater()
    monkeypatch.setattr(editor_module.store, "layer_of", lambda row, project=None: None)
    for stored, named in (({"kind": "chart", "field": "n"}, True), ({"kind": "chart", "show_title": False}, False)):
        editor = editor_module.WidgetEditor(stored, project=project)  # a widget edited keeps what it has
        assert editor.show_title.isChecked() is named
        editor.deleteLater()


def test_a_panel_with_rows_shows_neither_the_empty_words_nor_the_starters(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    tab = ctrl.tab("m1")
    assert tab.empty.isHidden() and tab.starters.isHidden() and tab.add_widget.isHidden()
    assert editor.begin_panel("module_m1")
    assert tab.empty.isHidden() and tab.starters.isHidden() and not tab.add_widget.isHidden()
    assert not editor.inspector.isHidden()
    assert tab._body_layout.contentsMargins().top() == 0


def test_the_words_about_rows_come_with_the_first_row_of_an_empty_panel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    state.data.append(model.make_module(state.data, "Empty"))
    ctrl.reload()
    editor = dock._fm_layout_editor
    assert editor.begin_panel("module_m2") and editor.inspector.isHidden()
    row = dict(state.data[0]["rows"][0], id="m2.w1")
    ctrl.save(model.with_row(ctrl.modules(), "m2", row))
    assert editor.is_editing("module_m2") and not editor.inspector.isHidden()
    assert ctrl.tab("m2").starters.isHidden()


def fake_layers(monkeypatch, editor_module, dated=False):
    """``dated``: a layer « Works » more, with a text, a date and a number, in this order."""
    class Field:
        def __init__(self, name, numeric, days=False):
            self._name, self._numeric, self._days = name, numeric, days

        def name(self):
            return self._name

        def isNumeric(self):  # noqa: N802 - QGIS name
            return self._numeric

        def type(self):
            return 14 if self._days else 6 if self._numeric else 10  # a date, a number, a text

    class Fields(list):
        def lookupField(self, name):  # noqa: N802 - QGIS name
            return next((index for index, field in enumerate(self) if field.name() == name), -1)

        def at(self, index):
            return self[index]

    class Layer:
        def __init__(self, name, fields):
            self._name, self._fields = name, fields

        def attributeDisplayName(self, index):  # noqa: N802 - QGIS name
            return ""

        def id(self):
            return self._name

        def name(self):
            return self._name

        def isValid(self):  # noqa: N802 - QGIS name
            return True

        def fields(self):
            return Fields(self._fields)

    layers = {"Zones": Layer("Zones", [Field("label", False), Field("depth", True)]),
              "Numbers": Layer("Numbers", [Field("count", True), Field("name", False)]),
              "Bare": Layer("Bare", [])}
    if dated:
        layers["Works"] = Layer("Works", [Field("label", False), Field("opened", False, days=True),
                                          Field("cost", True)])
    monkeypatch.setattr(editor_module, "QgsVectorLayer", Layer)
    return types.SimpleNamespace(mapLayers=lambda: layers)


def test_the_order_of_the_form_is_the_layer_its_field_then_the_widget(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    editor = editor_module.WidgetEditor(project=fake_layers(monkeypatch, editor_module))
    order = [editor.form.itemAt(row, QtWidgets.QFormLayout.ItemRole.FieldRole).widget()
             for row in range(editor.form.rowCount())]
    assert order[:3] == [editor.layer, editor.field, editor.entry]  # the line of the catalogue, not the kind kept
    editor.deleteLater()


def test_the_first_field_of_a_layer_proposes_its_widget_without_a_click(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    editor = editor_module.WidgetEditor(project=fake_layers(monkeypatch, editor_module))
    editor.layer.setCurrentIndex(editor.layer.findData("Numbers"))
    assert editor.field.currentData() == "count" and editor.kind.currentData() == "range" and editor.is_valid()
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    assert editor.field.currentData() == "label" and editor.kind.currentData() == "values" and editor.is_valid()
    assert editor.description()["kind"] == "values" and editor.description()["field"] == "label"
    editor.layer.setCurrentIndex(editor.layer.findData("Bare"))
    assert editor.field.count() == 0 and not editor.is_valid()
    editor.deleteLater()


def test_a_kind_asked_by_a_starter_or_held_by_a_row_is_not_replaced_by_the_field(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    project = fake_layers(monkeypatch, editor_module)
    asked = editor_module.WidgetEditor(project=project, kind="range")
    asked.layer.setCurrentIndex(asked.layer.findData("Zones"))
    assert asked.kind.currentData() == "range"
    assert [asked.field.itemData(n) for n in range(asked.field.count())] == ["depth"]
    asked.deleteLater()
    monkeypatch.setattr(editor_module.store, "layer_of", lambda row, project=None: None)
    held = editor_module.WidgetEditor({"kind": "values", "field": "depth", "title": "Depths"}, project=project)
    held.layer.setCurrentIndex(held.layer.findData("Zones"))
    assert held.kind.currentData() == "values" and held.field.currentData() == "depth"
    held.deleteLater()


# --- the catalogue: one line for the kinds that do the same thing but for an option (21/12/2026) --------------------

def lines(editor):
    return [editor.entry.itemData(n) for n in range(editor.entry.count())]


def test_the_editor_lists_ten_widgets_for_the_fourteen_kinds_of_the_project(monkeypatch):
    """A range and a period, the results and the card of a feature, a figure and the statistics of a field were
    listed twice, under near names; a list to choose from and values to tick are « Choose » (lot 5)."""
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    editor = editor_module.WidgetEditor(project=fake_layers(monkeypatch, editor_module))
    assert lines(editor) == ["range", "pick", "results", "spatial", "stat", "chart", "zone_values",
                             "cloud_cut", "clicked_object", "objects_alike"]
    assert editor.kind.count() == 14 and editor.kind.isHidden()  # the kinds of the project, kept as they are
    words = [editor.entry.itemText(n) for n in range(editor.entry.count())]
    assert (words[0], words[1], words[2], words[4]) == ("Range", "Choose", "Results", "Figures")
    assert not {"Numeric range", "Period", "Feature card", "Statistic", "Statistics", "Values",
                "Choice in a list"} & set(words)
    editor.deleteLater()


def test_the_field_of_a_range_says_whether_it_is_of_numbers_or_a_period(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    editor = editor_module.WidgetEditor(project=fake_layers(monkeypatch, editor_module, dated=True), kind="range")
    editor.layer.setCurrentIndex(editor.layer.findData("Works"))
    # Its fields are the numbers and the days, not the texts; a range asked for starts on a number
    assert [editor.field.itemData(n) for n in range(editor.field.count())] == ["opened", "cost"]
    assert editor.field.currentData() == "cost" and editor.kind.currentData() == "range"
    assert editor.entry.currentData() == "range" and editor.is_valid()
    said = []
    editor.edited.connect(lambda: said.append(editor.description()["kind"]))
    editor.field.setCurrentIndex(editor.field.findData("opened"))
    assert editor.kind.currentData() == "period" and editor.entry.currentData() == "range"
    assert (editor.description()["kind"], editor.description()["field"]) == ("period", "opened")
    assert said and set(said) == {"period"} and editor.is_valid()  # said once the kind followed, never between
    assert [editor.field.itemData(n) for n in range(editor.field.count())] == ["opened", "cost"]
    editor.field.setCurrentIndex(editor.field.findData("cost"))
    assert editor.kind.currentData() == "range" and editor.description()["kind"] == "range"
    editor.deleteLater()


def test_a_range_picked_in_the_list_takes_the_days_of_a_layer_without_numbers(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    project = fake_layers(monkeypatch, editor_module, dated=True)
    works = project.mapLayers()["Works"]
    works._fields = works._fields[:2]  # a text and a date
    editor = editor_module.WidgetEditor(project=project)
    editor.layer.setCurrentIndex(editor.layer.findData("Works"))
    assert editor.kind.currentData() == "values"  # what its first field proposes
    editor.entry.setCurrentIndex(editor.entry.findData("range"))
    assert editor.field.currentData() == "opened" and editor.kind.currentData() == "period"
    assert editor.entry.currentData() == "range"
    editor.deleteLater()


def test_a_period_kept_by_the_project_opens_on_the_line_of_the_ranges(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    monkeypatch.setattr(editor_module.store, "layer_of", lambda row, project=None: None)
    project = fake_layers(monkeypatch, editor_module, dated=True)
    held = editor_module.WidgetEditor({"kind": "period", "field": "opened", "title": "Opened"}, project=project)
    held.layer.setCurrentIndex(held.layer.findData("Works"))
    assert (held.kind.currentData(), held.entry.currentData(), held.field.currentData()) == ("period", "range", "opened")
    assert held.settings_line() == "Range · Works · opened"  # folded in a panel: named as its line of the form
    held.deleteLater()
    asked = editor_module.WidgetEditor(project=project, kind="period")  # asked for: it starts on the days
    asked.layer.setCurrentIndex(asked.layer.findData("Works"))
    assert (asked.kind.currentData(), asked.field.currentData()) == ("period", "opened")
    asked.deleteLater()


def test_a_field_of_days_proposes_a_period_shown_on_the_line_of_the_ranges(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    editor = editor_module.WidgetEditor(project=fake_layers(monkeypatch, editor_module, dated=True))
    editor.layer.setCurrentIndex(editor.layer.findData("Works"))
    assert (editor.kind.currentData(), editor.entry.currentData()) == ("values", "pick")  # a text first
    editor.field.setCurrentIndex(editor.field.findData("opened"))
    assert (editor.kind.currentData(), editor.entry.currentData()) == ("period", "range")
    editor.field.setCurrentIndex(editor.field.findData("label"))
    assert (editor.kind.currentData(), editor.entry.currentData()) == ("values", "pick")
    editor.deleteLater()


def test_a_line_is_greyed_when_none_of_its_kinds_suits_the_layer(monkeypatch):
    """The list shown, not only the kinds it stands for: a point cloud takes a range, values and a section."""
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    editor = editor_module.WidgetEditor(project=fake_layers(monkeypatch, editor_module))

    def offered():
        return [editor.entry.itemData(n) for n in range(editor.entry.count()) if editor.entry.model().item(n).isEnabled()]
    assert offered() == ["range", "pick", "results", "spatial", "stat", "chart"]  # a layer of features
    cloud = object()
    monkeypatch.setattr(editor_module.coverage_rows, "is_coverage", lambda layer: layer is cloud)
    monkeypatch.setattr(editor_module.coverage_rows, "kinds", lambda layer: ("cloud_cut", "values", "range"))
    editor._offer_kinds(cloud)
    assert offered() == ["range", "pick", "cloud_cut"]  # the line of the ranges for its range, with no period
    assert editor.variants["pick"].isHidden()  # « Choose » is its values alone: no list to choose between
    editor.deleteLater()


def test_a_line_picked_never_takes_a_kind_that_is_greyed(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    fields_module = importlib.import_module(PKG + ".ui.dialogs.chooser_fields")
    monkeypatch.setattr(fields_module.links, "between", lambda layers, project=None: [])
    editor = editor_module.WidgetEditor(project=fake_layers(monkeypatch, editor_module))
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    editor.kind.model().item(editor.kind.findData("results")).setEnabled(False)  # a layer that took the card alone
    editor.entry.setCurrentIndex(editor.entry.findData("results"))
    assert editor.kind.currentData() == "record"
    editor.deleteLater()


def test_a_list_or_a_card_and_a_figure_or_its_table_are_chosen_under_one_line(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    fields_module = importlib.import_module(PKG + ".ui.dialogs.chooser_fields")
    monkeypatch.setattr(fields_module.links, "between", lambda layers, project=None: [])  # no relation in the project
    editor = editor_module.WidgetEditor(project=fake_layers(monkeypatch, editor_module), kind="results")
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    views, figures = editor.variants["results"], editor.variants["stat"]
    assert views.keys() == ["results", "record"] and figures.keys() == ["stat", "summary"]
    assert editor.entry.currentData() == "results" and not views.isHidden() and figures.isHidden()
    assert views.current() == "results"
    views.button("record").click()
    assert (editor.kind.currentData(), editor.entry.currentData(), views.current()) == ("record", "results", "record")
    assert editor.description()["kind"] == "record"
    editor.entry.setCurrentIndex(editor.entry.findData("stat"))
    assert editor.kind.currentData() == "stat" and views.isHidden() and not figures.isHidden()
    assert figures.current() == "stat"
    figures.button("summary").click()
    assert (editor.kind.currentData(), editor.entry.currentData()) == ("summary", "stat")
    editor.entry.setCurrentIndex(editor.entry.findData("results"))
    assert editor.kind.currentData() == "record", "the view this line showed last"
    editor.entry.setCurrentIndex(editor.entry.findData("pick"))
    lists = editor.variants["pick"]
    assert editor.kind.currentData() == "pick" and views.isHidden() and figures.isHidden() and not lists.isHidden()
    assert lists.keys() == ["pick", "values"] and lists.current() == "pick"
    lists.button("values").click()
    assert (editor.kind.currentData(), editor.entry.currentData()) == ("values", "pick")
    editor.deleteLater()


def test_the_form_finds_what_the_other_view_had_when_it_is_turned(monkeypatch):
    """« List · Card » on the widget keeps beside the row what the view left had of its own (choosers.OTHER_VIEW):
    the form turned to that view starts from it, not from a new card."""
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    fields_module = importlib.import_module(PKG + ".ui.dialogs.chooser_fields")
    monkeypatch.setattr(fields_module.links, "between", lambda layers, project=None: [])
    monkeypatch.setattr(editor_module.store, "layer_of", lambda row, project=None: None)
    held = {"kind": "results", "layer_id": "Zones", "layer_name": "Zones", "field": "label", "title": "Zones",
            "key": "label", "fields": [], "sort": ":title", "descending": False, "lines": 9,
            "other_view": {"fields": ["depth"], "subtitle": '"depth"'}}
    editor = editor_module.WidgetEditor(held, project=fake_layers(monkeypatch, editor_module))
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    assert (editor.kind.currentData(), editor.description()["fields"], editor.description()["lines"]) == (
        "results", [], 9)
    editor.variants["results"].button("record").click()
    described = editor.description()
    assert (described["kind"], described["fields"], described["subtitle"]) == ("record", ["depth"], '"depth"')
    editor.deleteLater()
    card = dict(held, kind="record", fields=["depth"], other_view={"fields": [], "sort": ":title", "descending": True,
                                                                   "lines": 12})
    editor = editor_module.WidgetEditor(card, project=fake_layers(monkeypatch, editor_module))
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    editor.variants["results"].button("results").click()
    described = editor.description()
    assert (described["kind"], described["lines"], described["descending"]) == ("results", 12, True)
    editor.deleteLater()


def test_the_form_turned_reads_the_order_and_the_linked_layer_of_the_other_view(monkeypatch):
    """Review of 21/12/2026: the order was read while the form showed the card (none: « Title »), and the linked
    layer was that of the view the form opened on; saved, the other view had lost both."""
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    fields_module = importlib.import_module(PKG + ".ui.dialogs.chooser_fields")
    monkeypatch.setattr(fields_module.links, "between", lambda layers, project=None: [])
    monkeypatch.setattr(editor_module.store, "layer_of", lambda row, project=None: None)
    numbers = {"layer_id": "Numbers", "layer_name": "Numbers", "fields": ["count"]}
    card = {"kind": "record", "layer_id": "Zones", "layer_name": "Zones", "field": "label", "title": "Zones",
            "key": "label", "fields": ["depth"], "related": numbers,
            "other_view": {"fields": ["depth"], "sort": "depth", "descending": False, "lines": 5}}
    editor = editor_module.WidgetEditor(card, project=fake_layers(monkeypatch, editor_module))
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    assert editor.description()["related"]["fields"] == ["count"]
    editor.variants["results"].button("results").click()
    described = editor.description()
    assert (described["kind"], described["sort"], described["descending"]) == ("results", "depth", False)
    assert "related" not in described, "its results are linked to no layer"
    editor.variants["results"].button("record").click()  # back: the card as it was
    assert editor.description()["related"] == {"layer": "Numbers", "fields": ["count"], "held": True}
    editor.deleteLater()
    results = dict(card, kind="results", sort=":title", descending=False, lines=5, related=None,
                   other_view={"fields": ["depth"], "related": numbers})
    del results["related"]
    editor = editor_module.WidgetEditor(results, project=fake_layers(monkeypatch, editor_module))
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    assert "related" not in editor.description()
    editor.variants["results"].button("record").click()
    assert editor.description()["related"] == {"layer": "Numbers", "fields": ["count"], "held": True}
    editor.deleteLater()


def test_a_widget_whose_source_is_fixed_shows_neither_the_list_nor_its_segments(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    monkeypatch.setattr(editor_module.store, "layer_of", lambda row, project=None: None)
    project = fake_layers(monkeypatch, editor_module)
    held = editor_module.WidgetEditor({"kind": "summary", "field": "depth", "title": "Depths"}, project=project,
                                      fixed_source=True)
    assert held.kind.currentData() == "summary" and held.entry.isHidden()
    assert all(segments.isHidden() for segments in held.variants.values())
    assert held.settings_line().split(" · ")[0] == "Statistics"
    held.deleteLater()
    # Its kind is not a choice of this form: the field of a range stays a number, and never makes it a period
    project = fake_layers(monkeypatch, editor_module, dated=True)
    ranged = editor_module.WidgetEditor({"kind": "range", "field": "cost", "title": "Cost"}, project=project,
                                        fixed_source=True)
    ranged.layer.setCurrentIndex(ranged.layer.findData("Works"))
    assert [ranged.field.itemData(n) for n in range(ranged.field.count())] == ["cost"]
    assert ranged.kind.currentData() == "range"
    dated = editor_module.WidgetEditor({"kind": "period", "field": "opened", "title": "Opened"}, project=project,
                                       fixed_source=True)
    dated.layer.setCurrentIndex(dated.layer.findData("Works"))
    assert [dated.field.itemData(n) for n in range(dated.field.count())] == ["opened"]
    assert dated.kind.currentData() == "period"
    ranged.deleteLater()
    dated.deleteLater()


def test_the_icons_are_a_grid_of_pictures_under_the_title_of_their_theme():
    grid_module = importlib.import_module(PKG + ".ui.widgets.icon_grid")
    library = importlib.import_module(PKG + ".core.modules.icons")
    grid = grid_module.IconGrid()
    assert grid.names() == list(library.OFFERED) and grid.currentData() == model.DEFAULT_ICON
    titles = [grid.item(row) for row in range(grid.count()) if not grid.item(row).data(QtCore.Qt.ItemDataRole.UserRole)]
    assert [title.text() for title in titles] == list(grid_module.theme_titles().values()) and len(titles) == 10
    assert list(grid_module.theme_titles()) == [theme for theme, _names in library.THEMES]
    assert set(grid_module.icon_labels()) == set(library.OFFERED)
    assert grid.select("folder_white.png") and grid.currentData() == "folder_black.png"
    assert not grid.select("nothing.png") and grid.currentData() == "folder_black.png"
    labels = [grid.item(row).toolTip() for row in range(grid.count()) if grid.item(row) not in titles]
    assert "Folder" in labels and len(set(labels)) == len(labels) == 80 and all(labels)
    picked = []
    grid.chosen.connect(picked.append)
    grid.itemClicked.emit(titles[0])  # a title is no icon
    assert picked == [] and not titles[0].flags() & QtCore.Qt.ItemFlag.ItemIsSelectable
    grid.itemClicked.emit(grid.item(1))
    assert picked == [library.OFFERED[0]]
    grid.deleteLater()


def test_an_icon_no_longer_offered_has_a_cell_in_the_grid_of_the_panel_that_holds_it():
    grid_module = importlib.import_module(PKG + ".ui.widgets.icon_grid")
    library = importlib.import_module(PKG + ".core.modules.icons")
    grid = grid_module.IconGrid(rows=0, columns=8)
    height = grid.height()
    assert grid.select("zip.png") and grid.currentData() == "zip.png" and grid.names() == [*library.OFFERED, "zip.png"]
    assert grid.currentItem().toolTip() == "zip" and grid.height() >= height
    assert grid.select("layers.png") and grid.select("zip.png") and len(grid.names()) == 81  # one cell, not two
    grid.deleteLater()


@pytest.mark.parametrize("room, scrolled", [(1080, False), (600, True)])
def test_each_theme_of_the_menu_is_a_title_and_a_line_of_eight(monkeypatch, room, scrolled):
    grid_module = importlib.import_module(PKG + ".ui.widgets.icon_grid")
    screen = types.SimpleNamespace(availableGeometry=lambda: QtCore.QRect(0, 0, 1600, room))
    monkeypatch.setattr(grid_module, "QGuiApplication", types.SimpleNamespace(primaryScreen=lambda: screen))
    grid = grid_module.IconGrid(rows=0, columns=8)
    grid.show()
    QtWidgets.QApplication.processEvents()
    tops = [grid.visualItemRect(grid.item(row)).top() for row in range(grid.count())]
    for first in range(0, 90, 9):
        assert len(set(tops[first + 1:first + 9])) == 1 and tops[first] < tops[first + 1], first
        assert first == 0 or tops[first] > tops[first - 1]
    assert grid.horizontalScrollBar().maximum() == 0
    assert grid.verticalScrollBar().isVisible() is scrolled and (grid.verticalScrollBar().maximum() > 0) is scrolled
    grid.close()
    grid.deleteLater()


def test_the_dialog_of_a_panel_asks_no_icon(layout_editor):
    """« Empty panel… » of the menu of « + » (22/12/2026): a title and what it starts with; no icon to choose, the
    panel takes the one of its subject (``test_a_new_panel_takes_the_icon_of_its_subject``)."""
    editor, ctrl, state, project, dock, entries = layout_editor
    # A dock without its row of tabs has no place above FILTERING to offer (a panel linked to it filters by itself
    # there): the panel goes below, as before 20/12/2026
    plain = ctrl.edit_module()
    assert plain.where.text() == "At the bottom."
    plain.reject()
    ctrl._view = View()
    dialog = ctrl.edit_module()
    save = dialog.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save)
    fields = [dialog.form.itemAt(row, QtWidgets.QFormLayout.ItemRole.FieldRole).widget()
              for row in range(dialog.form.rowCount())]
    assert fields == [dialog.title, dialog.source, dialog.where]  # where it goes: said, not asked; no icon
    labels = [dialog.form.itemAt(row, QtWidgets.QFormLayout.ItemRole.LabelRole) for row in range(dialog.form.rowCount())]
    assert "Icon" not in [item.widget().text() for item in labels if item is not None and item.widget() is not None]
    assert dialog.icon.isHidden(), "the grid stays, hidden: a copy keeps the icon of its panel through it"
    assert [dialog.source.itemData(n) for n in range(dialog.source.count())] == ["__groups__", "__rows__", "m1"]
    # As EXPLORING it stands above and opens with FILTERING (asked on 20/12/2026); as FILTERING, below, as before
    assert dialog.source.currentData() == "__groups__" and dialog.where.text() == "At the top, with FILTERING below."
    described = dialog.description()
    assert (described["place"], described["mate"], described["layout"]) == ("top", "filtering", "groups")
    assert dialog.widget_editor.isHidden() and dialog.fields_area.isHidden() and not save.isEnabled()
    dialog.title.setText("Réseau")
    assert save.isEnabled()
    dialog.source.setCurrentIndex(dialog.source.findData("__rows__"))
    assert dialog.where.text() == "At the bottom."
    assert dialog.description() == dict(title="Réseau", source_id="", icon=model.DEFAULT_ICON, place="bottom",
                                        layout="rows", widget=None)
    dialog.submitted.emit()
    created = ctrl.modules()[-1]
    assert (created["title"], created["icon"], created.get("layout"), created["rows"]) == (
        "Réseau", model.DEFAULT_ICON, "rows", [])  # a title that names no subject: the icon of a panel
    assert editor.is_editing("module_" + created["id"])


def test_a_new_panel_takes_the_icon_of_its_subject(layout_editor):
    """As the panels of the page of « + » and of the agent (core/modules/icon_choice.py): its title says its subject.
    A copy keeps the icon of the panel it copies, whatever its title."""
    editor, ctrl, state, project, dock, entries = layout_editor
    dialog = ctrl.edit_module()
    dialog.title.setText("Arbres")
    dialog.submitted.emit()
    assert editor.finish()
    created = ctrl.modules()[-1]
    assert (created["title"], created["icon"]) == ("Arbres", "theme_tree.svg")
    ctrl.save(model.changed_module(ctrl.modules(), "m1", icon="zip.png"))
    copy = ctrl.edit_module("m1")
    copy.title.setText("Routes")
    copy.submitted.emit()
    assert (ctrl.modules()[-1]["title"], ctrl.modules()[-1]["icon"]) == ("Routes", "zip.png")


def test_a_copy_proposes_its_title_and_never_writes_over_one_typed(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dialog = ctrl.edit_module()
    dialog.source.setCurrentIndex(dialog.source.findData("m1"))
    # « X (copy) » (« Autour », 22/12/2026): a copy proposed under its own title
    assert dialog.title.text() == "Zones (copy)" and dialog.icon.currentData() == ctrl.modules()[0]["icon"]
    dialog.source.setCurrentIndex(dialog.source.findData("__rows__"))
    dialog.title.setText("Mine")
    dialog.source.setCurrentIndex(dialog.source.findData("m1"))
    assert dialog.title.text() == "Mine"
    description = dialog.description()
    assert description["source_id"] == "m1" and description["layout"] is None and description["widget"] is None
    dialog.submitted.emit()
    copy = ctrl.modules()[-1]
    assert copy["title"] == "Mine" and len(copy["rows"]) == len(ctrl.modules()[0]["rows"])


def test_duplicate_from_the_bar_opens_the_dialog_on_the_panel_to_copy(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    actions(editor.panel_menu())["action_layout_panel_duplicate"].trigger()
    dialog = ctrl._editors[-1]
    assert dialog.source.currentData() == "m1" and dialog.title.text() == "Zones (copy)"
    dialog.close()


def test_without_a_layout_editor_the_first_widget_is_still_asked(host):
    ctrl, state, project, dock, driver = host
    dialog = ctrl.edit_module()
    dialog.title.setText("Câbles")
    save = dialog.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save)
    assert not dialog.widget_editor.isHidden() and not save.isEnabled()
    dialog.source.setCurrentIndex(dialog.source.findData("m1"))  # a copy brings its widgets
    assert dialog.widget_editor.isHidden() and save.isEnabled()
    dialog.close()


def test_the_icon_of_a_panel_changes_from_the_bar_of_its_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    menu = editor.panel_menu()
    pictures = menu.findChild(QtWidgets.QMenu, "menu_layout_panel_icon")
    grid = pictures.findChild(QtWidgets.QListWidget, "listWidget_module_icons")
    assert grid.currentData() == ctrl.modules()[0]["icon"]
    grid.chosen.emit("layers.png")
    assert ctrl.modules()[0]["icon"] == "layers.png" and editor.is_editing("module_m1")
    editor.undo()
    assert ctrl.modules()[0]["icon"] != "layers.png"  # a step of the session, as its other changes


def _new_stat(ctrl, module_id):
    kinds = importlib.import_module(PKG + ".core.modules.kinds")
    module = next(item for item in ctrl.modules() if item["id"] == module_id)
    return kinds.get("stat").make(dict(id=model.new_row_id(module), kind="stat", layer_id="L", layer_name="Layer",
                                       title="stat", field=""))


@pytest.mark.parametrize("widened", [False, True])
def test_a_widget_removed_elsewhere_leaves_no_place_behind_after_widening(layout_editor, widened):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin() and editor.move_row("m2.w1", "filtering", 0) and editor.finish()
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w1", "module_m1", 1)
    # A widget of a panel that is live, shown in another one that is live too
    ctrl.widget_command(ctrl._generation, ctrl.tab("m2"), "remove", "m2.w1")
    assert editor.editing
    if widened:
        assert editor.widen()
        assert len(editor.history.undo_stack) == 1  # no step is left that only held the widget removed
    editor.abandon()
    assert not any("m2.w1" in names for names in editor._state["rows"].values())
    row = _new_stat(ctrl, "m2")
    assert row["id"] == "m2.w1"  # the identifier is taken again
    ctrl.save(model.with_row(ctrl.modules(), "m2", row))
    assert editor.host_of("m2.w1") == "module_m2"  # and the new widget is in its own panel


@pytest.mark.parametrize("widened", [False, True])
def test_a_panel_deleted_elsewhere_leaves_no_place_behind_after_widening(layout_editor, widened):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin() and editor.move_row("m2.w1", "module_m1", 0) and editor.finish()
    assert editor.begin_panel("module_m1")
    assert editor.move_row("m1.w1", "module_m1", 2)
    ctrl.delete("m2")
    assert editor.editing
    if widened:
        assert editor.widen()
    editor.abandon()
    assert not any("m2.w1" in names for names in editor._state["rows"].values())
    free_ids()
    ctrl.create("Again", source_id="m1")
    assert editor.host_of("m2.w1") == "module_m2"


def test_widening_keeps_the_place_of_a_row_the_session_removed_and_discard_brings_back(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin() and editor.move_row("m1.w1", "filtering", 0) and editor.finish()
    assert editor.begin_panel("module_m1")
    ctrl.save(model.without_row(ctrl.modules(), "m1.w1"))  # the panel of the session loses a widget
    assert editor.widen()
    editor.abandon()
    assert [row["id"] for row in ctrl.modules()[0]["rows"]][0] == "m1.w1"
    assert editor.host_of("m1.w1") == "filtering"  # back where it was shown


def test_a_panel_is_not_created_while_the_layout_cannot_change(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda words, *_rest: said.append(words))
    dock.show()
    dialog = ctrl.edit_module()
    dock._filtering_in_progress = True  # a filter started while the dialog was open
    try:
        dialog.title.setText("New")
        dialog.submitted.emit()
        assert [module["id"] for module in ctrl.modules()] == ["m1"] and len(said) == 1
        assert dialog.isVisible() and dialog.title.text() == "New"  # what was typed waits with the dialog
    finally:
        dock._filtering_in_progress = False
    dialog.submitted.emit()
    assert editor.is_editing("module_m2")


def test_a_panel_is_not_created_when_the_session_open_cannot_end(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin()
    dialog = ctrl.edit_module()
    dialog.title.setText("New")
    editor.finish = lambda *_args, **_kw: False
    dialog.submitted.emit()
    assert [module["id"] for module in ctrl.modules()] == ["m1"] and editor.editing_host is None


def test_add_widget_of_a_menu_that_outlived_its_panel_does_nothing(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    menu = editor.panel_menu()
    opened = []
    ctrl.edit_widget = lambda *args, **more: opened.append(args)
    ctrl.delete("m1")
    QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    actions(menu)["action_layout_panel_add_widget"].trigger()  # raised on the tab deleted, in a slot
    assert not opened


def test_the_bar_does_not_offer_a_copy_at_the_maximum_number_of_panels(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    assert actions(editor.panel_menu())["action_layout_panel_duplicate"].isEnabled()
    editor.finish()
    for number in range(model.MAX_MODULES - 1):
        ctrl.create("Other %d" % number, source_id="m1")
    assert editor.begin_panel("module_m1")
    assert not actions(editor.panel_menu())["action_layout_panel_duplicate"].isEnabled()  # as the "+" of the rail


def test_a_panel_that_filters_is_deleted_from_its_session_which_ends_first(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    seen = []

    def unfilter(module, project=None, **_asked):
        seen.append((module["id"], editor.editing))  # nothing unfilters during a session
        return types.SimpleNamespace(error="")

    monkeypatch.setattr(runner, "unfilter", unfilter)
    monkeypatch.setattr(runner, "unfilter_refusal", lambda module, project=None: "")
    state.data[0]["applied"] = {"L": dict(print="x", conditions=[])}
    ctrl.reload()
    editor = dock._fm_layout_editor
    assert editor.begin_panel("module_m1")
    names = list(editor.positions()["module_m1"])
    assert editor.move_row(names[0], "module_m1", 2)
    delete = actions(editor.panel_menu())["action_layout_panel_delete"]
    assert delete.isEnabled()
    delete.trigger()
    assert editor.editing and not seen  # the question first: nothing ended, nothing removed
    ctrl._menus[-1].findChild(QtWidgets.QPushButton, "pushButton_module_confirm").click()
    assert seen == [("m1", False)] and not ctrl.modules() and not editor.editing


def test_a_session_of_every_panel_is_not_ended_to_delete_a_panel_that_filters(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "unfilter", lambda *args, **more: pytest.fail("unfiltered during a session"))
    state.data[0]["applied"] = {"L": dict(print="x", conditions=[])}
    ctrl.reload()
    editor = dock._fm_layout_editor
    assert editor.begin()
    with pytest.raises(model.ModuleError, match=r"Finish editing the layout \(Done\)"):
        ctrl.delete("m1")
    assert editor.editing and ctrl.modules()
    editor.finish()
    assert editor.begin_panel("filtering")  # nor the session of another panel
    with pytest.raises(model.ModuleError, match=r"Finish editing the layout \(Done\)"):
        ctrl.delete("m1")
    assert editor.editing_host == "filtering"


def _chip_menu(dock, key):
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    holder = types.SimpleNamespace(_dock=dock, groups=lambda: [], _present=lambda: (), _home={},
                                   can_detach=lambda _key: False, detach=None, detach_all=None, group=None,
                                   attach=None, attach_all=None,
                                   _panel_command_possible=section_panels.SectionPanels._panel_command_possible)
    menu = section_panels.SectionPanels.build_menu(holder, key, dock)
    return [action.objectName() for action in menu.actions() if not action.isSeparator()]


def test_the_chip_of_a_custom_panel_places_it_and_leads_to_its_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    # Deleted from its chip too, not only from its bar; « Opens with » says the panel it makes a duo with, and
    # « Filter directly » whether a choice filters at once.
    placed = ["action_section_delete", "action_section_mates", "action_panel_direct"]
    # « Rename… » first of its commands (23/12/2026), as a double click on its tab: not in its own session, whose
    # bar has it
    named = ["action_section_rename"] + placed
    # First, its role: « Role ▸ » took the place of the one entry that put it above FILTERING (20/12/2026) and of
    # « Move to the top / bottom » (lot 3 of the proposal of 21/12/2026); not while its own session is open
    # and where it opens, drawn; then its icon, out of its own session too (« Autour », 22/12/2026)
    above = ["action_panel_roles", "action_panel_placement", "action_panel_icon"]
    assert _chip_menu(dock, "module_m1") == above + ["action_section_edit_layout"] + named  # no row of tabs too
    ctrl._view = View()
    assert _chip_menu(dock, "module_m1") == above + ["action_section_edit_layout"] + named
    assert editor.begin_panel("module_m1")
    assert _chip_menu(dock, "module_m1") == ["action_section_edit_done", "action_section_edit_discard"] + placed
    editor.finish()
    assert editor.begin_panel("filtering")  # the session of another panel: this one can still have its own
    assert _chip_menu(dock, "module_m1") == above + ["action_section_edit_layout"] + named


def test_the_chip_keeps_the_commands_of_its_panel_where_no_bar_can_offer_them(layout_editor, monkeypatch):
    import json
    editor, ctrl, state, project, dock, entries = layout_editor
    properties = ["action_section_rename", "action_section_duplicate", "action_section_delete",
                  "action_section_mates", "action_panel_direct"]
    ctrl._view = View()  # the dock has its row of tabs: a panel can stand above FILTERING
    assert editor.begin()  # every panel: the bar has no menu of a panel
    assert editor.panel_menu() is None
    # Its role and where it opens stay on the chip too, as its commands (review of lot 3)
    assert _chip_menu(dock, "module_m1") == ["action_panel_roles", "action_panel_placement", "action_panel_icon",
                                             "action_section_edit_done", "action_section_edit_discard"] + properties
    editor.finish()
    entries[("FilterMate", "ui_layout")] = json.dumps({"version": 99})  # a layout this version cannot write
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    monkeypatch.setattr(feedback, "show_warning", lambda *args, **more: None)
    assert not editor.begin_panel("module_m1")
    # No copy there: it would be edited in a session that cannot be had.
    assert _chip_menu(dock, "module_m1") == ["action_panel_roles", "action_panel_placement", "action_panel_icon",
                                             "action_section_edit_layout"] + [
        name for name in properties if name != "action_section_duplicate"]


def test_the_chip_greys_what_cannot_succeed_during_a_session_of_every_panel(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    possible = section_panels.SectionPanels._panel_command_possible
    assert editor.begin()
    assert possible("delete", "module_m1", ctrl, editor) and possible("duplicate", "module_m1", ctrl, editor)
    editor.finish()
    state.data[0]["applied"] = {"L": dict(print="x", conditions=[])}
    ctrl.reload()
    editor = dock._fm_layout_editor
    assert possible("delete", "module_m1", ctrl, editor)  # no session: its filter goes with it
    assert editor.begin()
    assert not possible("delete", "module_m1", ctrl, editor)  # unfiltering waits for the end of the session
    assert possible("rename", "module_m1", ctrl, editor)
    editor.finish()
    for number in range(model.MAX_MODULES - 1):
        ctrl.create("Other %d" % number, source_id="m1")
    assert not possible("duplicate", "module_m1", ctrl, editor)


def test_a_deletion_refused_does_not_end_the_session(layout_editor, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    monkeypatch.setattr(runner, "unfilter_refusal", lambda module, project=None: "FilterMate is busy.")
    monkeypatch.setattr(runner, "unfilter", lambda *args, **more: pytest.fail("tried all the same"))
    state.data[0]["applied"] = {"L": dict(print="x", conditions=[])}
    ctrl.reload()
    editor = dock._fm_layout_editor
    assert editor.begin_panel("module_m1")
    with pytest.raises(model.ModuleError, match="busy"):
        ctrl.delete("m1")
    assert editor.is_editing("module_m1") and ctrl.modules()


def test_a_panel_whose_widgets_are_shown_elsewhere_is_not_offered_its_first_ones(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    dock.show()
    assert editor.begin()
    for name in list(editor.positions()["module_m1"]):
        assert editor.move_row(name, "filtering", 0)
    assert editor.finish()
    tab = ctrl.tab("m1")
    assert not tab.empty.isHidden()  # nothing is shown here
    assert tab.starters.isHidden() and not tab.body_margin  # but it has its widgets
    layout = importlib.import_module(PKG + ".ui.layout.mockup_layout")
    tab.apply_row_layout(layout.SECTION_FILL, force=True)
    body = tab._body_layout
    assert body.stretch(0) == 1 and body.stretch(body.count() - 1) == 1  # what it says is in its middle too
    assert editor.begin() and editor.move_row("m1.w1", "module_m1", 0)
    assert body.stretch(0) == 1 and body.stretch(body.count() - 1) == 0  # a row shown: the rows take the height
    editor.abandon()


def test_what_an_empty_panel_says_stands_in_its_middle_when_it_fills_the_height():
    layout = importlib.import_module(PKG + ".ui.layout.mockup_layout")
    tab_module = importlib.import_module(PKG + ".ui.widgets.module_tab")
    icons = types.SimpleNamespace(set_button_icon=lambda *args, **more: None)
    tab = tab_module.ModuleTab(model.make_module([], "Empty"), icons)
    tab.apply_row_layout(layout.SECTION_FILL, force=True)
    tab.resize(400, 800)
    tab.show()
    QtWidgets.QApplication.processEvents()
    top = tab.empty.mapTo(tab, QtCore.QPoint(0, 0)).y()
    bottom = tab.starters.mapTo(tab, QtCore.QPoint(0, 0)).y() + tab.starters.height()
    assert abs((top + bottom) / 2 - 400) < 80, (top, bottom)  # the words were at y=697 of 800
    tab.close()
    tab.deleteLater()


def test_the_widget_already_shown_picked_by_hand_is_kept(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    form = editor_module.WidgetEditor(project=types.SimpleNamespace(mapLayers=lambda: {}))
    assert not form._kind_chosen
    form.entry.activated.emit(form.entry.currentIndex())  # the user opens the list and picks the one shown
    assert form._kind_chosen
    form.deleteLater()
    form = editor_module.WidgetEditor(project=types.SimpleNamespace(mapLayers=lambda: {}), kind="results")
    form._kind_chosen = False
    form.variants["results"].button("results").click()  # so is the segment already shown
    assert form._kind_chosen
    form.deleteLater()


def test_what_a_copy_proposed_goes_when_the_panel_is_no_longer_a_copy(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    module_editor = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    ctrl.save(model.changed_module(ctrl.modules(), "m1", icon="zip.png"))
    dialog = ctrl.edit_module("m1")
    assert dialog.title.text() == "Zones (copy)" and dialog.icon.currentData() == "zip.png"
    dialog.source.setCurrentIndex(dialog.source.findData(module_editor.ROWS))
    assert dialog.title.text() == "" and dialog.icon.currentData() == model.DEFAULT_ICON
    dialog.title.setText("Mine")
    dialog.icon.select("layers.png")
    dialog.source.setCurrentIndex(dialog.source.findData("m1"))
    assert dialog.icon.currentData() == "layers.png"  # picked: not replaced by the icon of the copy
    dialog.source.setCurrentIndex(dialog.source.findData(module_editor.GROUPS))
    assert dialog.title.text() == "Mine" and dialog.icon.currentData() == "layers.png"  # kept, to a copy and back
    dialog.close()


def test_a_copy_of_a_title_with_emoji_is_still_the_one_proposed(layout_editor):
    """The field counts the length of a title in UTF-16, the title in characters: a proposal it shortened is still the
    one the dialog proposed, replaced when the panel to copy changes, cleared when it is no longer a copy (review of
    PR 4)."""
    editor, ctrl, state, project, dock, entries = layout_editor
    module_editor = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    ctrl.save(model.changed_module(ctrl.modules(), "m1", title="🌳🌳🌳🌳🌳🌳 Arbres"))
    dialog = ctrl.edit_module("m1")
    proposed = dialog.title.text()
    assert proposed and proposed.startswith("🌳")
    dialog.source.setCurrentIndex(dialog.source.findData(module_editor.ROWS))
    assert dialog.title.text() == ""  # what the copy proposed goes with it
    dialog.close()


def test_a_copy_keeps_the_icon_name_of_its_panel_where_a_pair_shows_one_cell(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.save(model.changed_module(ctrl.modules(), "m1", icon="map_white.png"))
    dialog = ctrl.edit_module("m1")
    assert dialog.icon.currentData() == "map_black.png" and dialog.description()["icon"] == "map_white.png"
    dialog.close()


def test_the_grid_always_shows_the_icon_it_holds_and_says_a_click_once():
    grid_module = importlib.import_module(PKG + ".ui.widgets.icon_grid")
    grid = grid_module.IconGrid()
    grid.select("layers.png")
    grid.clearSelection()  # what Ctrl+click on the cell does
    assert [item.data(QtCore.Qt.ItemDataRole.UserRole) for item in grid.selectedItems()] == ["layers.png"]
    said = []
    grid.chosen.connect(said.append)
    grid.itemClicked.emit(grid.currentItem())
    grid.itemActivated.emit(grid.currentItem())  # a desktop where one click activates
    assert said == ["layers.png"]
    QtWidgets.QApplication.processEvents()
    grid.itemClicked.emit(grid.currentItem())
    assert said == ["layers.png", "layers.png"]
    grid.resize(8 * grid_module.CELL, 3 * grid_module.CELL)
    grid.select(grid.item(grid.count() - 1).data(QtCore.Qt.ItemDataRole.UserRole))
    grid.show()
    QtWidgets.QApplication.processEvents()
    assert grid.viewport().rect().intersects(grid.visualItemRect(grid.currentItem()))  # scrolled to, once shown
    grid.close()
    grid.deleteLater()


def test_the_icon_of_the_pair_already_shown_changes_nothing(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.save(model.changed_module(ctrl.modules(), "m1", icon="map_white.png"))
    assert editor.begin_panel("module_m1")
    menu = editor.panel_menu()
    grid = menu.findChild(QtWidgets.QListWidget, "listWidget_module_icons")
    assert grid.currentData() == "map_black.png"
    grid.chosen.emit("map_black.png")
    assert ctrl.modules()[0]["icon"] == "map_white.png" and not editor.changed()


def test_the_chip_of_a_custom_panel_renames_it_with_the_form_of_the_double_click(layout_editor):
    """23/12/2026 (A7): « Rename… » in the right click menu of the tab of a panel, out of its session, opens the very
    form a double click opens (``rename_from_tab``): the title selected, an empty name refused, Undo as the form's."""
    editor, ctrl, state, project, dock, entries = layout_editor
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    holder = types.SimpleNamespace(_dock=dock, groups=lambda: [], _present=lambda: (), _home={},
                                   can_detach=lambda _key: False, detach=None, detach_all=None, group=None,
                                   attach=None, attach_all=None,
                                   _panel_command_possible=section_panels.SectionPanels._panel_command_possible)
    menu = section_panels.SectionPanels.build_menu(holder, "module_m1", dock)
    entry = next(action for action in menu.actions() if action.objectName() == "action_section_rename")
    assert entry.text() == "Rename…" and entry.isEnabled()
    assert not ctrl._menus
    entry.trigger()
    assert not editor.editing  # no session for a title
    form = ctrl._menus[-1]
    field = form.findChild(QtWidgets.QLineEdit)
    assert field.text() == "Zones" and field.selectedText() == "Zones"  # as the double click shows it
    field.setText("Mes zones")
    form.findChild(QtWidgets.QPushButton, "pushButton_module_confirm").click()
    assert ctrl.modules()[0]["title"] == "Mes zones" and not editor.editing
    # The two panels of a duo, each with its own menu (``_on_tab_menu``): each « Rename… » renames its own panel
    ctrl.create("Autre", source_id="m1")
    second = next(module["id"] for module in ctrl.modules() if module["id"] not in ("m1",))
    menus = {key: section_panels.SectionPanels.build_menu(holder, key, dock)
             for key in ("module_m1", "module_" + second)}
    ctrl._menus[:] = []
    next(action for action in menus["module_" + second].actions()
         if action.objectName() == "action_section_rename").trigger()
    form = ctrl._menus[-1]
    assert form.findChild(QtWidgets.QLineEdit).text() == "Autre"
    form.findChild(QtWidgets.QLineEdit).setText("Autre nom")
    form.findChild(QtWidgets.QPushButton, "pushButton_module_confirm").click()
    assert {module["id"]: module["title"] for module in ctrl.modules()} == {"m1": "Mes zones", second: "Autre nom"}
    # Greyed where the double click refuses: no page of that panel here
    holder_gone = section_panels.SectionPanels._panel_command_possible("rename", "module_gone", ctrl, editor)
    assert not holder_gone and section_panels.SectionPanels._panel_command_possible("rename", "module_m1", ctrl, editor)


def test_discard_of_the_chip_is_greyed_while_an_operation_runs(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    holder = types.SimpleNamespace(_dock=dock, groups=lambda: [], _present=lambda: (), _home={},
                                   can_detach=lambda _key: False, detach=None, detach_all=None, group=None,
                                   attach=None, attach_all=None,
                                   _panel_command_possible=section_panels.SectionPanels._panel_command_possible)
    assert editor.begin_panel("module_m1")
    ctrl._feedback = types.SimpleNamespace(cancel=Mock())
    try:
        menu = section_panels.SectionPanels.build_menu(holder, "module_m1", dock)
        actions = {action.objectName(): action for action in menu.actions()}
        assert not actions["action_section_edit_discard"].isEnabled()
        assert actions["action_section_edit_done"].isEnabled()
    finally:
        ctrl._feedback = None


# --- « Autour » (PR 4 of the simplified creation, 22/12/2026) -------------------------------------------------------

def test_a_double_click_on_the_tab_of_a_panel_opens_its_rename_out_of_a_session(layout_editor):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert not ctrl.rename_from_tab("filtering") and not ctrl.rename_from_tab("module_gone")
    assert not ctrl._menus
    assert ctrl.rename_from_tab("module_m1") and not editor.editing  # no session for a title
    field = ctrl._menus[-1].findChild(QtWidgets.QLineEdit)
    assert field.text() == "Zones"
    field.setText("Mes zones")
    ctrl._menus[-1].findChild(QtWidgets.QPushButton, "pushButton_module_confirm").click()
    assert ctrl.modules()[0]["title"] == "Mes zones"


def test_the_icon_of_a_panel_changes_from_its_chip_out_of_a_session(layout_editor):
    """« Icon ▸ » in the menu of a panel (its chip, its tab, its title), out of its session: the grid of its bar."""
    editor, ctrl, state, project, dock, entries = layout_editor
    section_panels = importlib.import_module(PKG + ".ui.layout.section_panels")
    holder = types.SimpleNamespace(_dock=dock, groups=lambda: [], _present=lambda: (), _home={},
                                   can_detach=lambda _key: False, detach=None, detach_all=None, group=None,
                                   attach=None, attach_all=None,
                                   _panel_command_possible=section_panels.SectionPanels._panel_command_possible)
    menu = section_panels.SectionPanels.build_menu(holder, "module_m1", dock)
    pictures = next(action.menu() for action in menu.actions() if action.objectName() == "action_panel_icon")
    assert pictures.title() == "Icon"
    grid = pictures.findChild(QtWidgets.QListWidget, "listWidget_module_icons")
    assert grid.currentData() == ctrl.modules()[0]["icon"]
    grid.chosen.emit("layers.png")
    assert ctrl.modules()[0]["icon"] == "layers.png" and not editor.editing
