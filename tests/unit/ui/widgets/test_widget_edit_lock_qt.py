"""The parameters of a widget change in the editing session of its panel only (08/12/2026)."""
import importlib
import sys
import types

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, layout_editor and real_qt are fixtures
    PKG, QtCore, QtWidgets, host, kinds, layout_editor, model, real_qt,
)
from .test_panel_workflow_qt import fake_layers

pytestmark = pytest.mark.unit


@pytest.fixture
def widget_dialogs(monkeypatch):
    editor_module = importlib.import_module(PKG + ".ui.dialogs.module_editor")
    project = fake_layers(monkeypatch, editor_module)
    monkeypatch.setattr(editor_module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(editor_module.store, "layer_of", lambda row, project=None: None)
    return editor_module


def test_adding_a_widget_from_outside_a_session_opens_the_session_of_its_panel(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert not editor.editing
    dialog = ctrl.edit_widget("m1", kind="range")
    assert dialog is not None and editor.is_editing("module_m1")
    dialog.close()


def test_no_editor_of_a_widget_where_the_session_cannot_open(layout_editor, widget_dialogs, monkeypatch):
    editor, ctrl, state, project, dock, entries = layout_editor
    monkeypatch.setattr(editor, "begin_panel", lambda host: False)
    assert ctrl.edit_widget("m1", kind="range") is None
    assert not dock.findChildren(QtWidgets.QDialog, "dialog_module_widget_editor")


def test_the_end_of_the_session_closes_the_editors_of_widgets(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    row_id = ctrl.tab("m1").widgets()[0]["id"]
    dialog = ctrl.edit_widget("m1", row_id)
    dialog.show()
    saved = []
    ctrl.save_widget = lambda *args, **more: saved.append(args)
    editor.finish()
    assert not editor.editing and not dialog.isVisible()
    dialog.submitted.emit()  # a Save that reached it anyway changes nothing
    assert saved == []


def test_a_widget_saved_once_its_panel_is_no_longer_edited_is_refused(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin_panel("module_m1")
    row_id = ctrl.tab("m1").widgets()[0]["id"]
    dialog = ctrl.edit_widget("m1", row_id)
    saved = []
    ctrl.save_widget = lambda *args, **more: saved.append(args)
    editor.editing = False  # ended without the step that closes the editors
    dialog.submitted.emit()
    assert saved == []


def test_a_row_moved_to_another_panel_closes_the_editor_of_the_panel_left(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    ctrl.create("Other", source_id="m1")
    assert editor.begin_panel("module_m1")
    row_id = editor.positions()["module_m1"][0]
    dialog = ctrl.edit_widget("m1", ctrl.tab("m1").widgets()[0]["id"])
    dialog.show()
    assert editor.move_row(row_id, "module_m2", 0) and editor.is_editing("module_m2")
    assert not dialog.isVisible()


def test_a_widget_placed_in_filtering_is_edited_in_the_session_of_filtering(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin() and editor.move_row("m1.w1", "filtering", 0) and editor.finish()
    assert editor.begin_panel("filtering")
    dialog = ctrl.edit_widget("m1", "m1.w1")
    assert dialog is not None
    dialog.show()
    assert editor.is_editing("filtering") and not editor.is_editing("module_m1")  # the session of FILTERING goes on
    assert dialog.parentWidget() is editor.rows["m1.w1"].holder
    assert dialog.isEnabled() and dialog.buttons.isHidden()  # settings are edited here, without a separate Save
    editor.finish()
    assert not dialog.isVisible()


def test_a_widget_placed_in_filtering_opens_the_session_of_filtering(layout_editor, widget_dialogs):
    editor, ctrl, state, project, dock, entries = layout_editor
    assert editor.begin() and editor.move_row("m1.w1", "filtering", 0) and editor.finish()
    dialog = ctrl.edit_widget("m1", "m1.w1")
    assert dialog is not None and editor.is_editing("filtering") and editor.editing_host == "filtering"
    dialog.close()


def shown_form(widget_dialogs, monkeypatch, room):
    monkeypatch.setattr(widget_dialogs.WidgetEditor, "_room", lambda self: room)
    form = widget_dialogs.WidgetEditor(project=widget_dialogs.QgsProject.instance(), kind="spatial")
    form.show()  # measured once shown: the style sheet sets the rows, the padding and a minimum height
    QtWidgets.QApplication.processEvents()
    return form


def test_the_target_layers_of_a_spatial_widget_are_shown_in_height(widget_dialogs, monkeypatch):
    form = shown_form(widget_dialogs, monkeypatch, 3000)
    targets, predicates = form.targets, form.predicates
    assert targets.minimumHeight() >= predicates.sizeHintForRow(0) * widget_dialogs.TARGET_ROWS
    assert targets.maximumHeight() > 10000  # no cap: a taller dialog gives it the height
    assert predicates.verticalScrollBar().maximum() == 0  # every predicate, BBOX included, without a scroll bar
    form.close()


def test_on_a_short_screen_the_lists_give_back_rows_before_save_leaves_it(widget_dialogs, monkeypatch):
    tall = shown_form(widget_dialogs, monkeypatch, 3000)
    heights = tall.targets.minimumHeight(), tall.predicates.minimumHeight(), tall.minimumSizeHint().height()
    tall.close()
    form = shown_form(widget_dialogs, monkeypatch, heights[2] - 150)
    assert form.targets.minimumHeight() < heights[0] or form.predicates.minimumHeight() < heights[1]
    assert form.height() <= heights[2] - 150 or form.predicates.minimumHeight() < heights[1]
    form.close()


def test_on_a_screen_too_short_for_the_form_it_scrolls_and_save_stays_in_view(widget_dialogs, monkeypatch):
    """The spatial form has 13 rows: on a screen of 768 pixels the dialog went past its bottom, Save with it (bench
    of Task 9: 1055 pixels high on a screen of 1000)."""
    form = shown_form(widget_dialogs, monkeypatch, 400)
    save = form.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save)
    assert form.height() <= 400
    assert save.isVisible() and save.mapTo(form, save.rect().bottomLeft()).y() <= form.height()
    assert form._spatial_area.widget() is form.spatial and form._spatial_area.verticalScrollBar().maximum() > 0
    form.close()


def test_grown_to_its_room_the_editor_stays_on_its_screen(widget_dialogs, monkeypatch):
    """Qt places a dialog before it is shown, at the height it had then: grown in showEvent it went past the bottom
    of its screen (bench of Task 9: Save at 1220 on a screen of 1000)."""
    screen = QtWidgets.QApplication.primaryScreen().availableGeometry()
    form = shown_form(widget_dialogs, monkeypatch, screen.height() - 20)
    assert form.height() > 400
    assert screen.top() <= form.frameGeometry().top() and form.frameGeometry().bottom() <= screen.bottom()
    form.close()


def test_on_a_tall_screen_the_spatial_form_is_shown_whole(widget_dialogs, monkeypatch):
    form = shown_form(widget_dialogs, monkeypatch, 3000)
    assert form._spatial_area.verticalScrollBar().maximum() == 0
    form.close()


def test_on_a_tall_screen_the_editor_takes_the_height_of_its_form_not_its_room(widget_dialogs, monkeypatch):
    """The hints of the scroll area are its own (virtual): read through QWidget's, the area counted twice and the
    dialog grew to its room, blank under the form (review of Task 9)."""
    form = shown_form(widget_dialogs, monkeypatch, 3000)
    blank = form._spatial_area.viewport().height() - form.spatial.sizeHint().height()
    assert 0 <= blank < 40, (blank, form.height())
    assert form.height() < 2000
    form.close()


class FieldList(list):
    def lookupField(self, name):  # noqa: N802 - QGIS name
        return next((n for n, field in enumerate(self) if field.name() == name), -1)

    def at(self, index):
        return self[index]


@pytest.fixture
def spatial_form(widget_dialogs, monkeypatch):
    """A form over the fake layers Zones (label, depth), Numbers (count, name) and Bare, and the real create_row."""
    project = widget_dialogs.QgsProject.instance()
    layers = project.mapLayers()
    for layer in layers.values():
        layer._fields = FieldList(layer._fields)
    rows = importlib.import_module(PKG + ".adapters.modules.rows")
    def layer_of(row, project=None):
        return layers.get(row["layer_id"]) or next(
            (layer for layer in layers.values() if layer.name() == row["layer_name"]), None)
    monkeypatch.setattr(rows, "layer_of", layer_of)
    monkeypatch.setattr(widget_dialogs.store, "layer_of", layer_of)
    monkeypatch.setattr(rows, "QgsExpression", lambda text: types.SimpleNamespace(hasParserError=lambda: False))
    monkeypatch.setattr(rows, "quote_field", lambda name: '"' + name + '"')  # QGIS is a stub here
    monkeypatch.setitem(
        sys.modules, PKG + ".adapters.qgis.source_capability_probe", types.SimpleNamespace(
            stable_key_for_layer=lambda layer: types.SimpleNamespace(is_field=True, name=layer.fields()[0].name()),
            capability_for_layer=lambda layer: None))  # create_row's web service guard: a local layer
    exploring = {"Zones": dict(multiple_selection_expression="label", single_selection_expression="depth"),
                 "Numbers": dict(multiple_selection_expression="name", single_selection_expression="count")}

    def make(row=None, **more):
        return widget_dialogs.WidgetEditor(row, project=project, kind="" if row else "spatial",
                                           exploring=lambda layer_id: exploring.get(layer_id, {}), **more)
    make.rows, make.layers = rows, layers
    return make


def items_of(combo):
    return [combo.itemData(n) for n in range(combo.count())]


def check(editor, layer_id, centroid=False):
    for n in range(editor.targets.topLevelItemCount()):
        item = editor.targets.topLevelItem(n)
        if item.data(0, QtCore.Qt.ItemDataRole.UserRole) == layer_id:
            item.setCheckState(0, QtCore.Qt.CheckState.Checked)
            item.setCheckState(1, QtCore.Qt.CheckState.Checked if centroid else QtCore.Qt.CheckState.Unchecked)
            return
    raise AssertionError(layer_id)


def test_in_a_panel_the_settings_few_widgets_change_fold_under_one_line(spatial_form):
    def hidden(form):
        return [control.isHidden() for control in form._more_settings]
    # The dialog shows all its rows; in a panel eight of them fold, unless one was set.
    dialog = spatial_form()
    assert dialog.more.isHidden() and not any(hidden(dialog))
    form = spatial_form(embedded=True)
    assert not form.more.isHidden() and not form.more.isChecked() and all(hidden(form))
    assert form.spatial_form.labelForField(form.buffer).isHidden() and form.more.text().startswith("▸")
    assert not form.predicates.isHidden() and not form.targets.isHidden() and not form.filter_source.isHidden()
    form.more.click()
    assert not any(hidden(form)) and not form.spatial_form.labelForField(form.buffer).isHidden()
    assert form.more.text().startswith("▾")
    form.buffer.setValue(150)
    form.more.click()
    assert all(hidden(form)) and form.description()["settings"]["buffer_value"] == 150  # folded, not forgotten
    form.layer.setCurrentIndex(form.layer.findData("Zones"))
    check(form, "Numbers")
    row = spatial_form.rows.create_row([model.make_module([], "Zones")], "m1", project=object(), **form.description())
    set_before = spatial_form(row, embedded=True)
    assert set_before.more.isChecked() and not any(hidden(set_before))  # a buffer set is never hidden
    plain = spatial_form(dict(row, settings=dict(row["settings"], buffer_value=0.0)), embedded=True)
    assert not plain.more.isChecked() and all(hidden(plain))


def test_the_editor_of_a_spatial_filter_asks_its_settings_in_order(spatial_form):
    editor = spatial_form()
    form = editor.spatial_form
    asked = [form.itemAt(row, QtWidgets.QFormLayout.ItemRole.SpanningRole if form.itemAt(
        row, QtWidgets.QFormLayout.ItemRole.FieldRole) is None else QtWidgets.QFormLayout.ItemRole.FieldRole).widget()
             for row in range(form.rowCount())]
    # ``more`` folds the eight settings after it in a panel; the dialog hides it and shows them all.
    assert asked == [editor.mode, editor.display, editor.targets, editor.predicates, editor.more,
                     editor.source_operator, editor.other_operator, editor.buffer, editor.buffer_type, editor.segments,
                     editor.buffer_expression, editor.centroids, editor.simplify, editor.filter_source]
    assert items_of(editor.mode) == ["single_selection", "multiple_selection", "custom_selection"]
    assert [editor.mode.itemText(n) for n in range(3)] == ["SINGLE SELECTION", "MULTIPLE SELECTION",
                                                           "CUSTOM SELECTION"]
    assert items_of(editor.source_operator) == items_of(editor.other_operator) == ["", "AND", "AND NOT", "OR"]
    assert editor.source_operator.itemText(0) == "\u2014"
    assert items_of(editor.buffer_type) == ["Round", "Flat", "Square"]
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    check(editor, "Numbers", centroid=True)
    asked = editor.description()
    assert asked == dict(kind="spatial", layer="Zones", title="", show_title=False, mode="multiple_selection",
                         expression='"label"', targets=["Numbers"], centroid_targets=["Numbers"],
                         settings=dict(geometric_predicates=["Intersect"], source_layer_combine_operator="",
                                       other_layers_combine_operator="", buffer_value=0.0, buffer_type="Round",
                                       buffer_segments=8, buffer_value_expression="",
                                       use_centroids_source_layer=False, simplify_tolerance=0.0),
                         filter_source=True)
    editor.close()


def test_changing_the_source_empties_the_choice_and_drops_it_from_the_targets(spatial_form):
    editor = spatial_form()
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    assert editor.display.asExpression() == '"label"'  # what EXPLORING keeps for Zones, by the mode
    editor.mode.setCurrentIndex(editor.mode.findData("single_selection"))
    editor.display.setField('"depth" * 2')
    check(editor, "Numbers")
    check(editor, "Bare")
    editor.layer.setCurrentIndex(editor.layer.findData("Numbers"))
    description = editor.description()
    assert description["expression"] == '"count"'  # the single selection of EXPLORING, the mode being single
    assert description["targets"] == ["Bare"] and description["layer"] == "Numbers"
    editor.mode.setCurrentIndex(editor.mode.findData("custom_selection"))
    editor.display.setField('"count" > 3')
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    assert editor.description()["expression"] == ""  # a custom choice is its expression: emptied
    assert "Zones" not in editor.description()["targets"]
    editor.close()


def test_description_round_trips_through_create_row(spatial_form):
    editor = spatial_form()
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    editor.title.setText("Zones")
    editor.show_title.setChecked(True)
    editor.mode.setCurrentIndex(editor.mode.findData("single_selection"))
    editor.display.setField("label")
    check(editor, "Numbers", centroid=True)
    check(editor, "Bare")
    editor.predicates.item(1).setCheckState(QtCore.Qt.CheckState.Checked)
    editor.source_operator.setCurrentIndex(editor.source_operator.findData("AND NOT"))
    editor.other_operator.setCurrentIndex(editor.other_operator.findData("OR"))
    editor.buffer.setValue(-12.5)
    editor.buffer_type.setCurrentIndex(editor.buffer_type.findData("Square"))
    editor.segments.setValue(9)
    editor.buffer_expression.setField('"depth" * 2')
    editor.centroids.setChecked(True)
    editor.simplify.setValue(0.25)
    editor.filter_source.setChecked(False)
    description = editor.description()
    editor.close()
    row = spatial_form.rows.create_row([model.make_module([], "Zones")], "m1", project=object(), **description)
    assert row["kind"] == "spatial" and row["layer_id"] == "Zones" and row["title"] == "Zones"
    assert row["show_title"] is True and row["key"] == "label" and row["chosen"] == [] and row["by_layer"] == {}
    reopened = spatial_form(row)
    assert reopened.description() == dict(description, expression='"label"')  # the field of the display is quoted
    assert description["settings"]["geometric_predicates"] == ["Intersect", "Contain"]
    reopened.close()


def test_no_predicate_checked_saves_an_intersect(spatial_form):
    """Spec §2: no predicate checked is Intersect; Save is not refused for it."""
    editor = spatial_form()
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    check(editor, "Numbers")
    for n in range(editor.predicates.count()):
        editor.predicates.item(n).setCheckState(QtCore.Qt.CheckState.Unchecked)
    save = editor.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save)
    assert editor.is_valid() and save.isEnabled()
    description = editor.description()
    editor.close()
    assert description["settings"]["geometric_predicates"] == []
    row = spatial_form.rows.create_row([model.make_module([], "Zones")], "m1", project=object(), **description)
    assert row["settings"]["geometric_predicates"] == ["Intersect"]


def test_a_web_service_source_cannot_be_saved(spatial_form, widget_dialogs, monkeypatch):
    remote = types.SimpleNamespace(is_remote_service=True)
    local = types.SimpleNamespace(is_remote_service=False)
    monkeypatch.setattr(widget_dialogs, "classify_layer", lambda layer: remote if layer.id() == "Zones" else local)
    editor = spatial_form()
    editor.layer.setCurrentIndex(editor.layer.findData("Numbers"))
    check(editor, "Bare")
    assert editor.is_valid() and editor.error.isHidden()
    editor.layer.setCurrentIndex(editor.layer.findData("Zones"))
    save = editor.buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Save)
    assert not editor.is_valid() and not save.isEnabled()
    assert "web service" in editor.error.text() and not editor.error.isHidden()
    editor.layer.setCurrentIndex(editor.layer.findData("Numbers"))
    assert editor.is_valid() and save.isEnabled() and editor.error.isHidden()
    editor.close()


def spatial_row(**more):
    base = dict(id="m1.w3", kind="spatial", layer_id="Zones", layer_name="Zones", field="", title="Zones",
                show_title=False)
    row = kinds.get("spatial").make(base, mode="multiple_selection", expression='"label"', key="label",
                                    targets=[dict(layer_id="Bare", layer_name="Bare", centroid=False)])
    row.update(chosen=["a", "b"], by_layer={"Zones": {"checked": ["a"]}})
    return dict(row, **more)


@pytest.mark.parametrize("changes, kept", [
    ({}, True), (dict(expression='"depth"', mode="custom_selection"), True),
    (dict(key="depth"), False), (dict(layer_id="Numbers", layer_name="Numbers"), False)])
def test_save_keeps_the_choice_when_source_and_key_stay(host, monkeypatch, changes, kept):
    ctrl, state, *_ = host
    state.data[0]["rows"].append(spatial_row())
    monkeypatch.setattr(ctrl, "_sync", lambda modules: None)  # the control of a spatial row is the task after
    adapters = importlib.import_module(PKG + ".adapters.modules.rows")
    fresh = dict(spatial_row(id="m1.w9", chosen=[], by_layer={}, title="Renamed"), **changes)
    monkeypatch.setattr(adapters, "create_row", lambda modules, module_id, **args: dict(fresh))
    ctrl.save_widget("m1", dict(kind="spatial"), "m1.w3")
    saved = next(row for row in state.data[0]["rows"] if row["id"] == "m1.w3")
    assert saved["title"] == "Renamed"
    assert (saved["chosen"], saved["by_layer"]) == ((["a", "b"], {"Zones": {"checked": ["a"]}}) if kept else ([], {}))


def test_the_editor_reads_what_exploring_keeps_for_a_layer_without_writing_it(host):
    ctrl, state, project, dock, driver = host
    dock.PROJECT_LAYERS = {"L": {"exploring": {"multiple_selection_expression": "name"}}}
    assert ctrl._exploring_of("L") == {"multiple_selection_expression": "name"}
    assert ctrl._exploring_of("L") is not dock.PROJECT_LAYERS["L"]["exploring"]  # a copy: nothing written back
    assert ctrl._exploring_of("other") == {}
    del dock.PROJECT_LAYERS
    assert ctrl._exploring_of("L") == {}
