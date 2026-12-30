"""The spatial filter at use time: its choice by mode, its locked summary, the source it proposes after a pass."""
import importlib
import re
import types
from unittest.mock import Mock

import pytest

from .test_module_tab_qt import (  # noqa: F401 - host, passes and real_qt are fixtures
    BINDING, PKG, QtCore, QtWidgets, host, model, passes, real_qt, tab_module,
)

pytestmark = pytest.mark.unit
QtGui = importlib.import_module(BINDING + ".QtGui")
IDS = range(1, 13)  # the twelve features of the source


class FieldList(list):
    def lookupField(self, name):  # noqa: N802 - QGIS name
        return next((n for n, field in enumerate(self) if field == name), -1)


def _keeps(expression, fid):
    """The few expressions of these tests: "id" < n, "id" IN (a, b), "id" = n, or nothing."""
    expression = (expression or "").strip()
    if not expression:
        return True
    if match := re.fullmatch(r'"id" < (\d+)', expression):
        return fid < int(match.group(1))
    if match := re.fullmatch(r'"id" IN \(([^)]*)\)', expression):
        return fid in [int(part) for part in match.group(1).split(",")]
    if match := re.fullmatch(r'"id" = (\d+)', expression):
        return fid == int(match.group(1))
    raise AssertionError("expression of the test: " + expression)


class FakeFeature:
    def __init__(self, fid):
        self._id = fid

    def id(self):
        return self._id

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def attribute(self, name):
        return {"id": self._id, "name": "F%d" % self._id}.get(name)


class FakeRequest:
    class Flag:
        NoGeometry = 1

    def __init__(self):
        self.expression = ""

    def setFilterExpression(self, expression):  # noqa: N802 - QGIS name
        self.expression = expression
        return self

    def setFlags(self, _flags):  # noqa: N802 - QGIS name
        return self

    def setLimit(self, limit):  # noqa: N802 - QGIS name
        self.limit = limit
        return self


class FakeLayer(QtCore.QObject):
    made = 0
    dataChanged = QtCore.pyqtSignal()
    layerModified = QtCore.pyqtSignal()
    willBeDeleted = QtCore.pyqtSignal()

    def __init__(self, name="Zones", layer_id="Z", subset="", fields=("id", "name"), remote=False):
        super().__init__()
        self._name, self._id, self._subset, self._fields = name, layer_id, subset, FieldList(fields)
        self.remote, self.clones = remote, []

    def id(self):
        return self._id

    def name(self):
        return self._name

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def fields(self):
        return self._fields

    def subsetString(self):  # noqa: N802 - QGIS name
        return self._subset

    def setSubsetString(self, subset):  # noqa: N802 - QGIS name
        self._subset = subset
        return True

    def clone(self):
        FakeLayer.made += 1
        copy = FakeLayer(self._name, "%s-clone-%d" % (self._id, FakeLayer.made), self._subset, self._fields,
                         self.remote)
        self.clones.append(copy)
        return copy

    def getFeatures(self, request=None):  # noqa: N802 - QGIS name
        expression = getattr(request, "expression", "")
        return [FakeFeature(fid) for fid in IDS if _keeps(self._subset, fid) and _keeps(expression, fid)]

    def getFeature(self, fid):  # noqa: N802 - QGIS name
        return FakeFeature(fid)

    def featureCount(self):  # noqa: N802 - QGIS name
        return len(self.getFeatures())

    def displayExpression(self):  # noqa: N802 - QGIS name
        return getattr(self, "display", "")


class FakeFeaturePicker(QtWidgets.QWidget):
    featureChanged = QtCore.pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layer, self.display, self.fid, self.null = None, None, None, False
        self.edit = QtWidgets.QLineEdit(self)  # where the user types and clicks
        self.combo = QtWidgets.QComboBox(self)  # whose popup is a window of its own
        self.combo.addItem("a")

    def setAllowNull(self, allowed):  # noqa: N802 - QGIS name
        self.null = allowed

    def setDisplayExpression(self, expression):  # noqa: N802 - QGIS name
        self.display = expression

    def setLayer(self, layer):  # noqa: N802 - QGIS name
        if layer is not None and layer is not self.layer:
            self.display = layer.displayExpression()  # QgsFeaturePickerModelBase::setSourceLayer, whatever was asked
        self.layer = layer

    def setFeature(self, fid):  # noqa: N802 - QGIS name
        self.fid = fid

    def feature(self):
        return FakeFeature(self.fid)

    def defer(self, feature):
        """What a real picker does: report a change later, from its model, when the program set it."""
        QtCore.QTimer.singleShot(0, lambda: self.featureChanged.emit(feature))

    def pick(self, fid):
        """What the user does: choose a feature of the list."""
        self.fid = fid
        self.featureChanged.emit(FakeFeature(fid))


class FakeExpressionWidget(QtWidgets.QWidget):
    # As QgsFieldExpressionWidget: fieldChanged(str), the default overload, comes only when the editing finishes;
    # each key sends fieldChanged(str, bool) alone (expressionEdited).
    fieldChanged = QtCore.pyqtSignal([str], [str, bool])

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layer, self.text = None, ""

    def setLayer(self, layer):  # noqa: N802 - QGIS name
        self.layer = layer

    def setExpression(self, expression):  # noqa: N802 - QGIS name
        self.text = expression

    def expression(self):
        return self.text

    def type(self, text):
        """What the user does: type an expression (and stay in it)."""
        self.text = text
        self.fieldChanged[str, bool].emit(text, True)


class FakeListPicker(QtWidgets.QWidget):
    updatingCheckedItemList = QtCore.pyqtSignal(list, bool)
    populationFinished = QtCore.pyqtSignal()

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self.layout = QtWidgets.QVBoxLayout(self)  # as the real one, which hides QWidget.layout
        self.filter_le, self.items_le = QtWidgets.QLineEdit(self), QtWidgets.QLineEdit(self)
        self.layout.addWidget(self.filter_le)
        self.layout.addWidget(self.items_le)
        self.list_widgets, self.layer, self.props, self.resets = {}, None, None, 0

    def reset(self):
        self.resets += 1
        self.layer = None
        for listing in self.list_widgets.values():
            listing.deleteLater()
        self.list_widgets = {}

    def currentLayer(self):  # noqa: N802 - QGIS name
        return self.layer if self.layer is not None else False

    def setLayer(self, layer, props, skip_task=False, preserve_checked=False):  # noqa: N802 - QGIS name
        self.layer, self.props = layer, props
        listing = QtWidgets.QListWidget(self)
        for feature in layer.getFeatures():
            item = QtWidgets.QListWidgetItem(feature.attribute("name"), listing)
            item.setData(3, feature.attribute(props["infos"]["primary_key_name"]))
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(QtCore.Qt.CheckState.Unchecked)
        self.list_widgets[layer.id()] = listing
        self.layout.addWidget(listing)
        self.populationFinished.emit()

    def setDisplayExpression(self, expression, skip_task=False, preserve_checked=False):  # noqa: N802
        self.populationFinished.emit()

    def setCheckedFeatureIds(self, ids, emit_signal=True):  # noqa: N802 - QGIS name
        listing = self.list_widgets[self.layer.id()]
        for n in range(listing.count()):
            listing.item(n).setCheckState(
                QtCore.Qt.CheckState.Checked if listing.item(n).data(3) in ids else QtCore.Qt.CheckState.Unchecked)

    def getCheckedFeatureIds(self):  # noqa: N802 - QGIS name
        listing = self.list_widgets.get(self.layer.id()) if self.layer is not None else None
        return [] if listing is None else [listing.item(n).data(3) for n in range(listing.count())
                                           if listing.item(n).checkState() == QtCore.Qt.CheckState.Checked]

    def checkedItems(self):  # noqa: N802 - QGIS name
        listing = self.list_widgets.get(self.layer.id()) if self.layer is not None else None
        return [] if listing is None else [[listing.item(n).text(), listing.item(n).data(3)]
                                           for n in range(listing.count())
                                           if listing.item(n).checkState() == QtCore.Qt.CheckState.Checked]

    def shown_keys(self):
        listing = self.list_widgets[self.layer.id()]
        return [listing.item(n).data(3) for n in range(listing.count())]

    def check(self, keys):
        """What the user does: tick these keys."""
        self.setCheckedFeatureIds(keys)
        self.updatingCheckedItemList.emit(self.checkedItems(), True)


class FakeProject(QtCore.QObject):
    layersAdded = QtCore.pyqtSignal(list)
    layersRemoved = QtCore.pyqtSignal(list)

    def __init__(self, layers):
        super().__init__()
        self.layers = layers

    def mapLayer(self, layer_id):  # noqa: N802 - QGIS name
        return self.layers.get(layer_id)


def targets(*names):
    return [dict(layer_id=name, layer_name=name, centroid=False) for name in names]


def make_row(mode="multiple_selection", **more):
    row = dict(id="m1.w1", kind="spatial", layer_id="Z", layer_name="Zones", title="Zones", field="", on=True,
               icon="layers.png", show_title=False, mode=mode, expression="name", key="id", key_numeric=True,
               chosen=[], targets=targets("Roads", "Plots"),
               settings=dict(geometric_predicates=["Intersect"], source_layer_combine_operator="",
                             other_layers_combine_operator="", buffer_value=0.0, buffer_type="Round",
                             buffer_segments=5, buffer_value_expression="", use_centroids_source_layer=False,
                             simplify_tolerance=0.0),
               filter_source=True, by_layer={})
    row.update(more)
    return row


QTest = importlib.import_module(BINDING + ".QtTest").QTest


def press(widget):
    """The user clicks at ``widget``."""
    QTest.mouseClick(widget, QtCore.Qt.MouseButton.LeftButton)


def key(widget, which=QtCore.Qt.Key.Key_A):
    """The user presses a key at ``widget``."""
    QTest.keyClick(widget, which)


@pytest.fixture
def world(monkeypatch):
    """The widgets and the project of QGIS replaced by fakes; ``world.layers`` is the project."""
    module = importlib.import_module(PKG + ".ui.widgets.spatial_row")
    layers = {"Z": FakeLayer(), "Roads": FakeLayer("Roads", "Roads"), "Plots": FakeLayer("Plots", "Plots")}
    project = FakeProject(layers)
    monkeypatch.setattr(module, "QgsProject", types.SimpleNamespace(instance=lambda: project))
    monkeypatch.setattr(module, "layer_of", lambda row, project=None: layers.get(row.get("layer_id")))
    monkeypatch.setattr(module, "QgsFeaturePickerWidget", FakeFeaturePicker)
    monkeypatch.setattr(module, "QgsFieldExpressionWidget", FakeExpressionWidget)
    monkeypatch.setattr(module, "QgsCheckableComboBoxFeaturesListPickerWidget", FakeListPicker)
    monkeypatch.setattr(module, "QgsFeatureRequest", FakeRequest)
    monkeypatch.setattr(module, "apply_feature_picker_fetch_limit", lambda picker: None)
    monkeypatch.setattr(module, "clear_feature_picker_feature", lambda picker: setattr(picker, "fid", None))
    monkeypatch.setattr(module, "classify_layer", lambda layer: types.SimpleNamespace(
        is_remote_service=getattr(layer, "remote", False)))
    # The layers to filter the row lists: those of the project but its source, by name (``target_layers``)
    monkeypatch.setattr(module, "target_layers", lambda project, source_id: sorted(
        (layer for layer in project.layers.values() if layer.id() != source_id),
        key=lambda layer: layer.name().casefold()))
    icon = QtGui.QPixmap(4, 4)
    icon.fill(QtCore.Qt.GlobalColor.black)
    monkeypatch.setattr(module, "target_entry", lambda layer: (
        QtGui.QIcon(icon), "GeometryType.Point" if layer.name() == "Poles" else "GeometryType.Polygon"))
    # The features by name, as QGIS reads them: their ids under the stage, by the name of each (``name_of``)
    names = {}

    def name_of(fid):
        return names.get(fid, "F%d" % fid)

    def ordered(layer, _expression, most):
        fids = sorted((feature.id() for feature in list(layer.getFeatures())[:most + 1]),
                      key=lambda fid: (name_of(fid).casefold(), fid))
        return fids, [name_of(fid) for fid in fids]

    monkeypatch.setattr(module, "QgsApplication", types.SimpleNamespace(nullRepresentation=lambda: "NULL"))
    monkeypatch.setattr(module, "ordered_features", ordered)
    monkeypatch.setattr(module, "display_name", lambda layer, expression, fid: name_of(fid))
    made = []

    def build(row):
        control = module.SpatialRow(row)
        made.append(control)
        return control

    yield types.SimpleNamespace(module=module, layers=layers, project=project, build=build, names=names)
    for control in made:
        try:
            control.deleteLater()
        except RuntimeError:  # deleted by its test
            pass


def collected(control):
    signals = []
    control.changed.connect(signals.append)
    return signals


def settle():
    QtWidgets.QApplication.processEvents()
    QtWidgets.QApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_each_mode_shows_its_control(world):
    single = world.build(make_row("single_selection", expression="name", chosen=[4]))
    assert isinstance(single.control, FakeFeaturePicker) and single.control.display == "name"
    assert single.control.layer is world.layers["Z"] and single.control.null and single.control.fid == 4
    multiple = world.build(make_row("multiple_selection", chosen=[2, 5]))
    assert isinstance(multiple.control, FakeListPicker) and multiple.control.getCheckedFeatureIds() == [2, 5]
    assert multiple.control.props["exploring"]["multiple_selection_expression"] == "name"
    custom = world.build(make_row("custom_selection", expression='"id" < 4'))
    assert isinstance(custom.control, FakeExpressionWidget) and custom.control.text == '"id" < 4'
    assert custom.control.layer is world.layers["Z"]


def test_the_choice_is_emitted_as_the_row_with_the_keys_chosen(world):
    single = world.build(make_row("single_selection"))
    sent = collected(single)
    press(single.control.edit)
    single.control.pick(7)
    assert sent[-1]["chosen"] == [7] and single.applied["chosen"] == [7] and single.widget["chosen"] == [7]
    multiple = world.build(make_row("multiple_selection"))
    sent = collected(multiple)
    multiple.control.check([1, 3])
    assert sent[-1]["chosen"] == [1, 3] and multiple.applied == multiple.widget
    custom = world.build(make_row("custom_selection"))
    sent = collected(custom)
    custom.control.type('"id" IN (2)')
    assert sent == []  # after a pause, as the other controls
    assert custom.flush() is True
    assert sent[-1]["expression"] == '"id" IN (2)' and custom.applied["expression"] == '"id" IN (2)'
    assert custom.flush() is False


def test_the_summary_names_targets_predicates_operator_and_buffer(world):
    settings = dict(make_row()["settings"], geometric_predicates=["Are within", "Intersect"],
                    other_layers_combine_operator="AND", source_layer_combine_operator="AND", buffer_value=50.0)
    control = world.build(make_row(settings=settings))
    text = control.summary.full_text()
    # The layers to filter are said by the list above the line, ticked: not twice
    assert text == "Intersect, Are within · AND · buffer 50 m" and control.targets.checkedItems() == ["Plots", "Roads"]
    assert world.module.summary_text(control.widget) == "Roads, Plots · " + text  # where no list says them
    assert control.summary.toolTip() == text
    assert control.summary.objectName() == "label_spatial_summary"
    plain = world.build(make_row(filter_source=False))
    assert plain.summary.full_text() == "Intersect · source kept"
    assert world.build(make_row(settings=dict(settings, buffer_value=0.0, buffer_value_expression="1 + 1"))
                       ).summary.full_text().endswith("buffer by expression")


def test_the_summary_names_each_side_when_one_replaces_and_the_other_combines(world):
    """« — » beside an operator: « AND » alone read as combining both sides (I1)."""
    def summary(source, others, **more):
        settings = dict(make_row()["settings"], source_layer_combine_operator=source,
                        other_layers_combine_operator=others)
        return world.build(make_row(settings=settings, **more)).summary.full_text()
    assert summary("", "AND") == "Intersect · other layers: AND, source: replace"
    assert summary("OR", "") == "Intersect · other layers: replace, source: OR"
    assert summary("", "") == "Intersect"
    assert summary("AND", "OR") == "Intersect · OR / AND"
    # The source kept: its operator does nothing, the summary says how the other layers combine only.
    assert summary("", "AND", filter_source=False) == "Intersect · AND · source kept"
    assert summary("OR", "", filter_source=False) == "Intersect · source kept"


def test_the_summary_is_one_line_cut_to_the_room_it_has(world):
    settings = dict(make_row()["settings"], geometric_predicates=list(world.module.PREDICATE_LABELS),
                    other_layers_combine_operator="AND", buffer_value=50.0)
    control = world.build(make_row(settings=settings))
    control.resize(200, 30)
    control.show()
    settle()
    assert control.summary.text().endswith("…") and len(control.summary.text()) < len(
        control.summary.full_text())
    assert control.summary.toolTip() == control.summary.full_text()
    control.close()


def test_the_list_made_again_for_a_stage_is_reached_after_its_button(world, monkeypatch):
    """The list of QGIS is a new one at each reading: it was the last Tab stop of the window until then."""
    class Lists(FakeListPicker):
        def setLayer(self, *args, **options):  # noqa: N802 - QGIS name
            super().setLayer(*args, **options)
            self.made = QtWidgets.QListWidget(self)

    monkeypatch.setattr(importlib.import_module(PKG + ".ui.widgets.spatial_row"),
                        "QgsCheckableComboBoxFeaturesListPickerWidget", Lists)
    control = world.build(make_row(chosen=[3]))
    after = QtWidgets.QLineEdit(control)
    for stage in ('"id" < 10', None):
        control.set_stage(stage)
        order, widget = [], control.selection
        while widget is not after:
            order.append(widget)
            widget = widget.nextInFocusChain()
        assert control.control.made in order


def test_after_a_pass_the_list_proposes_the_source_before_its_step(world):
    source = world.layers["Z"]
    source.setSubsetString('"id" IN (3)')  # what the pass left on the source
    control = world.build(make_row(chosen=[3]))
    assert control.control.shown_keys() == [3]
    control.set_stage('"id" < 10')
    assert control.control.shown_keys() == list(range(1, 10))  # the nine features before the step
    assert control.control.layer is source.clones[0] and control.control.layer is not source
    assert source.clones[0].subsetString() == '"id" < 10' and source.subsetString() == '"id" IN (3)'
    assert control.control.getCheckedFeatureIds() == [3]
    control.set_stage(None)
    assert control.control.layer is source and control.control.shown_keys() == [3]


def test_a_stage_without_a_subset_proposes_the_whole_source(world):
    world.layers["Z"].setSubsetString('"id" IN (3)')
    control = world.build(make_row(chosen=[3]))
    control.set_stage("")
    assert control.control.shown_keys() == list(IDS)


def test_the_single_choice_and_the_expression_read_the_stage_too(world):
    source = world.layers["Z"]
    single = world.build(make_row("single_selection", chosen=[4]))
    single.set_stage('"id" < 10')
    assert single.control.layer is source.clones[-1] and single.control.fid == 4
    custom = world.build(make_row("custom_selection"))
    custom.set_stage('"id" < 10')
    assert custom.control.layer is source.clones[-1]


def test_a_key_no_longer_proposed_is_unchecked(world):
    control = world.build(make_row(chosen=[3, 11, 5]))
    sent = collected(control)
    control.set_stage('"id" < 10')
    assert control.widget["chosen"] == [3, 5] and control.control.getCheckedFeatureIds() == [3, 5]
    assert len(sent) == 1 and sent[0]["chosen"] == [3, 5] and control.applied["chosen"] == [3, 5]
    control.set_stage('"id" < 9')  # nothing more to take off: nothing more to say
    assert len(sent) == 1


def test_a_single_key_no_longer_proposed_is_dropped(world):
    control = world.build(make_row("single_selection", chosen=[11]))
    sent = collected(control)
    control.set_stage('"id" < 10')
    assert control.widget["chosen"] == [] and sent[-1]["chosen"] == [] and control.control.fid is None


def test_the_live_source_does_not_drop_the_choice(world):
    world.layers["Z"].setSubsetString('"id" IN (3)')  # filtered elsewhere: the choice is not touched
    control = world.build(make_row(chosen=[3, 11]))
    sent = collected(control)
    control.set_stage(None)
    assert control.widget["chosen"] == [3, 11] and sent == []


def test_the_clone_goes_with_the_stage_and_with_the_row(world):
    source = world.layers["Z"]
    gone = []
    control = world.build(make_row(chosen=[3]))
    control.set_stage('"id" < 10')
    first = source.clones[0]
    first.destroyed.connect(lambda *_args: gone.append(1))
    control.set_stage('"id" < 8')
    settle()
    assert gone == [1] and len(source.clones) == 2  # the second set_stage deleted the first clone
    second = source.clones[1]
    second.destroyed.connect(lambda *_args: gone.append(2))
    control.set_stage(None)
    settle()
    assert gone == [1, 2]
    control.set_stage('"id" < 7')
    third = source.clones[2]
    third.destroyed.connect(lambda *_args: gone.append(3))
    control.setParent(None)
    control.deleteLater()
    settle()
    assert gone == [1, 2, 3]  # the row destroyed took its clone


def test_the_same_stage_is_not_cloned_again(world):
    source = world.layers["Z"]
    control = world.build(make_row())
    control.set_stage('"id" < 10')
    control.set_stage('"id" < 10')
    assert len(source.clones) == 1


def test_the_widget_replaced_by_another_layer_forgets_the_stage(world):
    source = world.layers["Z"]
    other = world.layers["Roads"]
    control = world.build(make_row())
    control.set_stage('"id" < 10')
    first = source.clones[0]
    gone = []
    first.destroyed.connect(lambda *_args: gone.append(1))
    control.set_widget(make_row(layer_id="Roads", layer_name="Roads", targets=targets("Plots")))
    settle()
    assert gone == [1] and control.control.layer is other


def test_no_setting_is_offered_at_use_time(world):
    for mode in ("single_selection", "multiple_selection", "custom_selection"):
        control = world.build(make_row(mode))
        names = [child.objectName().lower() for child in control.findChildren(QtWidgets.QWidget)]
        assert not [name for name in names if "options" in name or "configure" in name], mode
        assert not control.findChildren(QtWidgets.QCheckBox) and not control.findChildren(QtWidgets.QToolButton)


def test_a_key_field_gone_opens_the_row_says_so_and_cannot_filter(world):
    world.layers["Z"]._fields = FieldList(["name"])  # the key "id" was removed from the layer
    states = []
    for mode in ("multiple_selection", "single_selection"):
        control = world.build(make_row(mode, chosen=[3]))  # opens: no exception
        control.validity_changed.connect(states.append)
        assert not control.is_valid() and not control.error.isHidden()
        assert "key field" in control.error.text()
    custom = world.build(make_row("custom_selection", expression='"name" = 1'))
    assert custom.is_valid() and custom.error.isHidden()  # an expression has no key to lose


def test_every_target_gone_cannot_filter_and_a_new_one_can(world):
    control = world.build(make_row())
    states = []
    control.validity_changed.connect(states.append)
    assert control.is_valid() and control.error.isHidden()
    gone = {name: world.layers.pop(name) for name in ("Roads", "Plots")}
    world.project.layersRemoved.emit(list(gone))
    settle()  # the project says its layers lot after lot: the row reads them once, at the next turn
    assert not control.is_valid() and states == [False] and not control.error.isHidden()
    assert "target" in control.error.text()
    world.layers.update(gone)
    world.project.layersAdded.emit(list(gone.values()))
    settle()
    assert control.is_valid() and states == [False, True] and control.error.isHidden()
    world.layers.pop("Roads")  # one target left is enough
    world.project.layersRemoved.emit(["Roads"])
    settle()
    assert control.is_valid()


def test_a_source_gone_cannot_filter(world):
    control = world.build(make_row())
    world.layers.pop("Z")
    world.project.layersRemoved.emit(["Z"])
    settle()
    assert not control.is_valid()
    control.refill()  # nothing to read: no exception
    control.set_stage('"id" < 10')


def taken_out(world, layer_id, deleted=True):
    """The layer leaves the project as QGIS does it: the store deletes it at once, then says it is removed. Deleted
    later, it is out of the project all the same (a layer kept for a task that still reads it)."""
    layer = world.layers.pop(layer_id)
    if deleted:
        layer.willBeDeleted.emit()
    world.project.layersRemoved.emit([layer_id])
    return layer


def test_the_picker_lets_go_of_its_layer_as_it_is_deleted(world):
    """2026-12-30: QGIS 3.22 and 3.28 read the deleted layer as they drew the picker, and died."""
    control = world.build(make_row("single_selection", chosen=[4]))
    held = []
    world.project.layersRemoved.connect(lambda _ids: held.append(control.control.layer))
    taken_out(world, "Z")
    assert held == [None], "let go before the project says the layer is removed: nothing is drawn in between"
    settle()
    assert control.control.layer is None and not control.is_valid()
    assert control.widget["chosen"] == [4] and control.widget["layer_id"] == "Z"  # for the day the layer comes back


def test_the_picker_lets_go_of_a_layer_that_left_the_project_and_is_not_deleted_yet(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    kept = taken_out(world, "Z", deleted=False)
    settle()
    assert control.control.layer is None
    kept.willBeDeleted.emit()
    assert control.control.layer is None


def test_the_picker_lists_its_layer_again_once_it_is_back(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    signals = collected(control)
    taken_out(world, "Z")
    settle()
    back = world.layers["Z"] = FakeLayer()
    world.project.layersAdded.emit([back])
    settle()
    assert control.control.layer is back and control.control.fid == 4 and control.is_valid() and signals == []
    taken_out(world, "Z")
    assert control.control.layer is None


def test_the_copy_of_a_stage_is_let_go_with_the_source_it_copies(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    control.set_stage('"id" < 10')
    copy = control.control.layer
    assert copy is not world.layers["Z"]
    gone = []
    copy.destroyed.connect(lambda *_: gone.append(control.control.layer))
    taken_out(world, "Z")
    settle()
    settle()
    assert control.control.layer is None and gone == [None]


def test_another_layer_that_comes_or_goes_leaves_the_picker_alone(world, monkeypatch):
    control = world.build(make_row("single_selection", chosen=[4]))
    refilled = []  # a name being typed would be lost
    monkeypatch.setattr(control, "refill", lambda: refilled.append(1))
    taken_out(world, "Roads")
    world.layers["Poles"] = FakeLayer("Poles", "Poles")
    world.project.layersAdded.emit([world.layers["Poles"]])
    settle()
    assert refilled == [] and control.control.layer is world.layers["Z"]


def test_a_layer_the_picker_no_longer_lists_may_go(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    control.set_widget(make_row("single_selection", layer_id="Roads", layer_name="Roads", targets=targets("Plots")))
    taken_out(world, "Z")
    assert control.control.layer is world.layers["Roads"]
    before = control.control
    control.set_widget(make_row("multiple_selection", layer_id="Roads", layer_name="Roads", targets=targets("Plots")))
    assert before.layer is None, "deleted later than now, maybe after its layer"
    listing = control.control
    world.layers["Roads"].willBeDeleted.emit()
    assert control.control is listing and listing.layer is world.layers["Roads"]


def _let_go_of(control, world, monkeypatch):
    """What the row asks of its picker from now on, whose entries stay (QGIS keeps them) once it let go of its layer."""
    asked = []
    monkeypatch.setattr(world.module, "clear_feature_picker_feature", asked.append)
    monkeypatch.setattr(control.control, "setFeature", asked.append)
    monkeypatch.setattr(control, "_current_id", lambda: 4)
    return asked


def test_a_picker_that_let_go_keeps_the_name_it_shows(world, monkeypatch):
    control = world.build(make_row("single_selection", chosen=[4]))
    settle()
    asked = _let_go_of(control, world, monkeypatch)
    world.layers["Z"].willBeDeleted.emit()
    control._update_steps()  # its list was being read: the picker says so once it is done
    taken_out(world, "Z")
    settle()
    control._update_steps()
    assert asked == [] and control.control.edit.text() == "F4"


def test_what_a_picker_reports_once_it_let_go_is_no_choice(world):
    """The user had just clicked in it, and its list was being read as the layer went: it comes, and it is empty."""
    control = world.build(make_row("single_selection", chosen=[4]))
    signals = collected(control)
    press(control.control.edit)
    world.layers["Z"].willBeDeleted.emit()
    control.control.featureChanged.emit(None)
    assert control.widget["chosen"] == [4] and signals == []


def test_a_name_half_typed_as_the_layer_goes_is_forgotten(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    signals = collected(control)
    control.control.edit.setText("")
    control._name_typed()
    world.layers["Z"].willBeDeleted.emit()
    QtWidgets.QApplication.sendEvent(control.control.edit, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut))
    assert control.widget["chosen"] == [4] and signals == []


def test_the_empty_entry_is_not_asked_in_the_turn_the_layer_goes(world, monkeypatch):
    """The row knows at once that its picker let go: the next turn of the loop would have told it too late."""
    control = world.build(make_row("single_selection", chosen=[4]))
    asked = _let_go_of(control, world, monkeypatch)
    monkeypatch.setattr(control, "_current_id", lambda: None)
    world.layers["Z"].willBeDeleted.emit()
    control._update_steps()
    assert asked == []


def test_the_picker_names_the_features_as_the_widget_asks_each_time_it_is_given_a_layer(world):
    """2026-12-30: QGIS writes the display of a layer just set over the one asked before it. The list named the features
    as the layer does, the field as the widget asks."""
    control = world.build(make_row("single_selection", expression="upper(name)", chosen=[4]))
    assert control.control.display == "upper(name)"
    taken_out(world, "Z")
    settle()
    back = world.layers["Z"] = FakeLayer()
    world.project.layersAdded.emit([back])
    settle()
    assert control.control.layer is back and control.control.display == "upper(name)"
    control.set_stage('"id" < 10')
    assert control.control.layer is not back and control.control.display == "upper(name)"


def test_a_widget_that_asks_no_expression_names_the_features_as_its_layer_does_now(world):
    """QGIS keeps the names of a layer its picker lists already: the layer named them otherwise since."""
    control = world.build(make_row("single_selection", expression="", chosen=[4]))
    assert control.control.display == ""
    world.layers["Z"].display = "upper(name)"
    control.refill()
    assert control.control.display == "upper(name)"


def test_no_empty_entry_is_asked_of_a_picker_without_a_layer(world, monkeypatch):
    """QGIS makes the empty entry from the fields of the layer of the picker, without asking whether it has one: a
    picker that let go as it read its list died of it, on every version."""
    control = world.build(make_row("single_selection", chosen=[4]))
    world.layers["Z"]._fields = FieldList(["name"])  # the key "id" was removed: the layer is there, not listed
    control.refill()
    assert control.control.layer is None
    asked = _let_go_of(control, world, monkeypatch)
    control._name_typed()
    control._forget_typed()  # Escape
    assert asked == []


def test_a_web_service_source_cannot_filter_and_says_why(world):
    world.layers["Z"].remote = True
    control = world.build(make_row())
    assert not control.is_valid() and not control.error.isHidden()
    assert control.error.text() == world.module.WEB_SERVICE_SOURCE
    assert control.error.objectName() == "label_spatial_error"


def test_an_expression_read_as_a_display_says_the_filter_is_skipped(world):
    """M1: starts_with(...) filters, yet the rule EXPLORING shares reads it as a display: no step, said on the row."""
    control = world.build(make_row("custom_selection", expression='starts_with("name", \'A\')'))
    assert control.is_valid() and not control.error.isHidden()
    assert control.error.text().startswith("Not read as a selection: the filter is skipped.")
    for expression in ('"id" < 4', ""):  # a selection; nothing typed yet (an empty choice is no step, as said)
        control.set_widget(make_row("custom_selection", expression=expression))
        assert control.error.isHidden() and control.error.text() == ""


def test_the_list_is_as_high_as_its_rows_from_three_to_eight(world):
    control = world.build(make_row(chosen=[]))
    listing = control.control.list_widgets["Z"]
    row = listing.sizeHintForRow(0)
    frame = 2 * listing.frameWidth() + 2
    assert listing.maximumHeight() == 8 * row + frame  # twelve features: eight rows in view
    control.set_stage('"id" < 3')
    listing = control.control.list_widgets[control.control.layer.id()]
    assert listing.maximumHeight() == 3 * row + frame  # two features: three rows, no blank under
    control.control.filter_le.setText("F")
    settle()
    assert listing.maximumHeight() == 3 * row + frame


def test_set_widget_replaces_the_widget_and_the_control(world):
    control = world.build(make_row("multiple_selection", chosen=[2]))
    control.set_widget(make_row("custom_selection", expression='"id" < 4'))
    assert isinstance(control.control, FakeExpressionWidget) and control.widget["mode"] == "custom_selection"
    assert control.applied == control.widget
    assert not control.findChildren(FakeListPicker)


def test_the_layer_changed_refills_the_list(world):
    control = world.build(make_row(chosen=[3]))
    world.layers["Z"].setSubsetString('"id" < 5')
    control.refill()
    assert control.control.shown_keys() == [1, 2, 3, 4] and control.control.getCheckedFeatureIds() == [3]


def panel_of(*rows):
    panel = model.make_module([], "Zones")
    panel["rows"] = list(rows)
    return panel


def test_a_panel_hands_its_stages_to_the_spatial_filters_and_to_the_rows_it_builds(world):
    row = make_row()
    tab = tab_module.ModuleTab(panel_of(row), types.SimpleNamespace(set_button_icon=lambda *args: None))
    control = tab.control("m1.w1")
    assert isinstance(control, world.module.SpatialRow) and control.control.layer is world.layers["Z"]
    tab.set_stages({"m1.w1": '"id" < 10'})
    assert control.control.shown_keys() == list(range(1, 10))
    tab.set_module(panel_of(dict(row, title="Renamed", chosen=[2])))  # another row: the view is built again
    again = tab.control("m1.w1")
    assert again is not control and again.control.shown_keys() == list(range(1, 10))
    tab.set_stages(None)
    assert again.control.layer is world.layers["Z"]
    tab.close()
    tab.deleteLater()


def values_of(layer="Z", row_id="m1.w0", **more):
    """Values to tick on a layer: a list a spatial filter of that layer reads (core/modules/shared_choice.py)."""
    row = dict(id=row_id, kind="values", layer_id=layer, layer_name="Zones", title="Types", field="type", on=True,
               icon="filter.png", show_title=False, values=["a", "b"], chosen=["a", "b"])
    row.update(more)
    return row


def test_beside_a_list_of_its_layer_the_row_shows_no_control_and_says_what_it_reads(world):
    control = world.build(make_row(chosen=[2, 5]))
    signals = collected(control)
    assert not control._slot.isHidden() and control.reads.isHidden()
    control.set_reads(["Types"])
    assert control._slot.isHidden() and not control.reads.isHidden()
    assert control.reads.text() == "Reads the choice of « Types »."
    assert control.control.layer is None  # nothing is listed in a control that is away
    control.set_reads(["Types", "", "Zone"])
    assert control.reads.text() == "Reads the choice of « Types, Zone »."
    control.set_stage('"id" < 2')  # the source as a pass left it proposes neither key: none is unchecked
    assert control.widget["chosen"] == [2, 5] and signals == []
    control.set_stage(None)
    control.set_reads([])  # the list went: the row chooses by itself again, by what was chosen in it
    assert not control._slot.isHidden() and control.reads.isHidden()
    assert control.control.getCheckedFeatureIds() == [2, 5] and signals == []


def test_beside_a_list_the_control_of_another_mode_stays_away(world):
    control = world.build(make_row(chosen=[2]))
    control.set_reads(["Types"])
    control.set_widget(make_row("single_selection", chosen=[2]))
    assert isinstance(control.control, FakeFeaturePicker) and control._slot.isHidden()
    assert control.control.layer is None
    control.set_reads(())
    assert not control._slot.isHidden() and control.control.layer is world.layers["Z"] and control.control.fid == 2


def test_beside_a_list_neither_its_key_nor_its_expression_is_what_it_filters_by(world):
    world.layers["Z"]._fields = FieldList(["name"])  # the key "id" was removed from the layer
    control = world.build(make_row(chosen=[3]))
    assert not control.is_valid()
    control.set_reads(["Types"])
    assert control.is_valid() and control.error.isHidden()  # its key is not read
    control.set_reads([])
    assert not control.is_valid() and "key field" in control.error.text()
    display = world.build(make_row("custom_selection", expression="name"))
    assert "Not read as a selection" in display.error.text()
    display.set_reads(["Types"])
    assert display.error.isHidden()
    waiting = world.build(make_row(targets=[]))
    assert "key field" in waiting.error.text()
    waiting.set_reads(["Types"])
    assert waiting.is_valid() and waiting.error.text() == "Tick the layers to filter."  # what it still waits for


def test_a_panel_tells_its_spatial_filters_the_lists_of_their_layer(world):
    icons = types.SimpleNamespace(set_button_icon=lambda *args: None)
    row = make_row(id="m1.w1", chosen=[2])
    tab = tab_module.ModuleTab(panel_of(values_of(), row, make_row(id="m1.w2", layer_id="Roads", key="id")), icons)
    control, other = tab.control("m1.w1"), tab.control("m1.w2")
    assert control.reads.text() == "Reads the choice of « Types »." and control._slot.isHidden()
    assert other.reads.isHidden() and not other._slot.isHidden()  # no list on its layer
    tab._toggled("m1.w0", False)  # the list turned off is read by no filter
    assert control.reads.isHidden() and not control._slot.isHidden()
    assert control.control.getCheckedFeatureIds() == [2]
    tab._toggled("m1.w0", True)
    assert not control.reads.isHidden()
    tab.set_module(panel_of(row))  # the list taken away
    again = tab.control("m1.w1")
    assert again.reads.isHidden() and not again._slot.isHidden()
    tab.set_module(panel_of(values_of(title="", field="type"), row))  # a list without a title is told by its field
    assert tab.control("m1.w1").reads.text() == "Reads the choice of « type »."
    tab.close()
    tab.deleteLater()


def test_a_filter_that_reads_a_list_is_said_by_its_title_and_its_cross_turns_it_off(world, request):
    """What the panel says it filters by is what its pass reads: the list, then the filter by its title while the
    list chooses. Its cross cannot empty the list for it: it turns the filter off, as one that chooses by an
    expression, and its button turns it on again."""
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    world.layers["L"] = FakeLayer("Zones", "L")
    state.data[0]["rows"] += [values_of("L", "m1.w8", chosen=["a"]),
                              make_row(id="m1.w9", layer_id="L", title="Around", chosen=[3])]
    ctrl.reload()
    control = ctrl.tab("m1").control("m1.w9")
    assert control.reads.text() == "Reads the choice of « Types »." and control._slot.isHidden()
    told = importlib.import_module(PKG + ".ui.controllers.panel_criteria").PanelCriteria(ctrl)
    said = {entry.row_id: entry.text for entry in told.every()["module_m1"]}
    assert said["m1.w8"] == "a" and said["m1.w9"] == "Around"
    chosen = told.chosen(["module_m1"])
    assert chosen[("module_m1", "m1.w9")][1] == '{"expression": "\\"type\\" IN (\\"a\\")"}'
    told.drop("module_m1", "m1.w9")
    settle()
    row = next(row for row in ctrl.modules()[0]["rows"] if row["id"] == "m1.w9")
    assert row["on"] is False
    assert row["chosen"] == [3] and row["mode"] == "multiple_selection"  # what it chose by itself is not taken back
    assert "m1.w9" not in {entry.row_id for entry in told.every()["module_m1"]}
    # With every value ticked the list chooses nothing: the filter says nothing, whatever was chosen in its row
    state.data[0]["rows"] = [dict(row, on=True) if row["id"] == "m1.w9"
                             else dict(row, chosen=["a", "b"]) if row["id"] == "m1.w8" else row
                             for row in ctrl.modules()[0]["rows"]]
    ctrl.reload()
    assert {"m1.w8", "m1.w9"}.isdisjoint(entry.row_id for entry in told.every()["module_m1"])
    assert told.chosen(["module_m1"])[("module_m1", "m1.w9")][1] == ""


def test_a_view_made_again_beside_a_list_keeps_what_the_row_chose(world):
    """The view of a filter edited in its form is made again, and told the stage of the last pass: the source as the
    list left it. Beside the list that stage unchecks nothing of the row (review of 22/12/2026: it was told before
    the view knew that it reads a list, and the choice of the row was saved empty)."""
    icons = types.SimpleNamespace(set_button_icon=lambda *args: None)
    row = make_row(id="m1.w1", chosen=[2, 5])
    tab = tab_module.ModuleTab(panel_of(values_of(), row), icons)
    emitted = []
    tab.changed.connect(emitted.append)
    control = tab.control("m1.w1")
    tab.set_stages({"m1.w1": '"id" < 2'})
    assert control.widget["chosen"] == [2, 5] and emitted == []
    assert control._clone is None  # no copy of the source is held for a control that is away
    tab.set_module(panel_of(values_of(), dict(row, title="Renamed")))
    again = tab.control("m1.w1")
    assert again is not control and again._reads == ("Types",)
    assert again.widget["chosen"] == [2, 5] and emitted == [] and again._clone is None
    tab.set_module(panel_of(dict(row, title="Renamed")))  # the list taken away: the row chooses by itself again
    alone = tab.control("m1.w1")
    assert alone.widget["chosen"] == [2, 5] and not alone._slot.isHidden()
    tab.close()
    tab.deleteLater()


def test_a_filter_edited_beside_a_list_keeps_its_own_choice_in_the_project(world, request):
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    world.layers["L"] = FakeLayer("Zones", "L")
    state.data[0]["rows"] += [values_of("L", "m1.w8", chosen=["a"]),
                              make_row(id="m1.w9", layer_id="L", title="Around", chosen=[3, 5])]
    ctrl.reload()
    ctrl._set_stages("m1", {"m1.w9": '"id" < 2'})  # the source as the list left it before the step of the filter
    settle()
    row = next(row for row in ctrl.modules()[0]["rows"] if row["id"] == "m1.w9")
    ctrl.save(model.replaced_row(ctrl.modules(), dict(row, title="Renamed")))  # as its form does
    settle()
    row = next(row for row in ctrl.modules()[0]["rows"] if row["id"] == "m1.w9")
    assert row["title"] == "Renamed" and row["chosen"] == [3, 5]


def test_beside_a_list_no_copy_of_the_source_is_held_for_the_control_that_is_away(world):
    """The copy of the source that holds the stage of the last pass keeps its provider open: it goes while the row
    reads a list, and is made again of the stage when the list goes."""
    source = world.layers["Z"]
    control = world.build(make_row(chosen=[3]))
    control.set_stage('"id" < 10')
    held = control._clone
    assert held is source.clones[0] and control.control.layer is held
    control.set_reads(["Types"])
    assert control._clone is None and control.control.layer is None
    control.set_reads([])
    assert control._clone is not None and control._clone is not held and control.control.layer is control._clone
    assert control._clone.subsetString() == '"id" < 10' and control.control.getCheckedFeatureIds() == [3]


def test_beside_a_list_a_layer_that_comes_makes_no_copy_of_the_source(world):
    source = world.layers["Z"]
    control = world.build(make_row("single_selection", chosen=[4]))
    control.set_stage('"id" < 10')
    control.set_reads(["Types"])
    made = len(source.clones)
    world.layers["Poles"] = FakeLayer("Poles", "Poles")
    world.project.layersAdded.emit([world.layers["Poles"]])
    settle()
    assert len(source.clones) == made and control.control.layer is None


def test_beside_a_list_the_line_says_that_the_source_is_kept(world):
    """The layer is filtered by the list, not by this filter (shared_choice.read): the line under the row says what
    the pass does."""
    control = world.build(make_row(chosen=[2]))
    assert "source kept" not in control.summary.full_text()
    control.set_reads(["Types"])
    assert control.summary.full_text() == "Intersect · source kept"
    control.set_reads([])
    assert control.summary.full_text() == "Intersect"


def test_beside_a_list_nothing_typed_in_the_control_that_is_away_is_written(world):
    typed = "\"name\" = 'x'"
    control = world.build(make_row("custom_selection", expression=typed))
    signals = collected(control)
    control._expression_typed()
    assert control._timer.isActive()  # an expression waits for its pause
    control.set_reads(["Types"])
    assert not control._timer.isActive()
    control.control.setExpression("")  # whatever the control holds and reports once it let go of its layer
    control._timer.start()
    control.flush()
    assert control.widget["expression"] == typed and signals == []
    control.set_reads([])
    assert control.control.expression() == typed  # the list gone, the expression of the row is in its control again


def test_a_layer_ticked_in_a_filter_beside_a_list_is_a_choice_when_the_list_holds_one(world, request):
    """Layers ticked in a filter that chooses nothing are no choice made in the panel: the selection of EXPLORING and
    the shared bar stay where they are. Beside a list, what the filter chooses is what the list holds, not what was
    chosen in its row (shared_choice.ticks_only)."""
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    world.layers["L"] = FakeLayer("Zones", "L")
    state.data[0]["rows"] += [values_of("L", "m1.w8"), make_row(id="m1.w9", layer_id="L", title="Around", chosen=[3])]
    ctrl.reload()
    taken = []
    ctrl._take_map, ctrl._take_bar = lambda: taken.append("map"), lambda tab: taken.append("bar")

    def tick(name):
        row = next(row for row in ctrl.modules()[0]["rows"] if row["id"] == "m1.w9")
        ctrl._row_changed(ctrl._generation, ctrl.tab("m1"), dict(row, targets=row["targets"] + targets(name)))
        settle()
    tick("Rails")
    assert taken == []  # every value ticked: the list holds no choice, whatever the row chose by itself
    listed = next(row for row in ctrl.modules()[0]["rows"] if row["id"] == "m1.w8")
    ctrl.save(model.replaced_row(ctrl.modules(), dict(listed, chosen=["a"])))
    settle()
    tick("Paths")
    assert taken == ["map", "bar"]


def test_what_a_filter_beside_a_list_chose_by_itself_is_nothing_to_reset(world, request, monkeypatch):
    """« Reset all » is offered for a choice the panel shows, and takes back those: not what the row of a filter
    holds while it reads a list (shared_choice.neutral)."""
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    world.layers["L"] = FakeLayer("Zones", "L")
    own = make_row(id="m1.w9", layer_id="L", title="Around", chosen=[3])
    state.data[0]["rows"] = [own]
    ctrl.reload()
    ctrl.refresh_status()
    assert ctrl.tab("m1").resettable()  # alone, the features chosen in the row are a choice to take back
    state.data[0]["rows"] = [values_of("L", "m1.w8"), own]
    ctrl.reload()
    ctrl.refresh_status()
    assert not ctrl.tab("m1").resettable()
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    asked = {}
    monkeypatch.setattr(runner, "unfilter", lambda module, **more: asked.update(more) or runner.RunReport(
        applied={}, stages=None, done={}))
    ctrl.run("m1", "reset")
    assert next(row for row in asked["rows"] if row["id"] == "m1.w9")["chosen"] == [3]


def test_a_panel_starts_a_spatial_filter_by_its_own_name(world):
    tab = tab_module.ModuleTab(panel_of(), types.SimpleNamespace(set_button_icon=lambda *args: None))
    assert [kind for kind, _title in tab_module.STARTERS] == ["values", "range", "spatial"]
    button = tab.findChild(QtWidgets.QPushButton, "pushButton_module_start_spatial")
    assert button is not None and button.text() == "Spatial filter"
    asked = []
    tab.widget_command.connect(lambda command, row_id: asked.append((command, row_id)))
    button.click()
    assert asked == [("add:spatial", "")]
    tab.close()
    tab.deleteLater()


def test_a_pass_hands_each_spatial_filter_the_source_before_its_step(world, request):
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    world.layers["L"] = FakeLayer("Zones", "L", subset='"id" IN (3)')  # what the pass left on the source
    state.data[0]["rows"].append(make_row(id="m1.w3", layer_id="L", chosen=[3]))
    ctrl.reload()
    control = ctrl.tab("m1").control("m1.w3")
    assert control.control.shown_keys() == [3]
    assert ctrl.run("m1", "filter", confirmed=True) is None
    panel.made[0].finish(stages={"m1.w3": '"id" < 10'})
    assert control.control.shown_keys() == list(range(1, 10)) and control.widget["chosen"] == [3]
    assert ctrl._stages["m1"] == {"m1.w3": '"id" < 10'}
    ctrl._set_stages("m1", None)  # what its sources held is no longer what they hold
    assert control.control.layer is world.layers["L"] and "m1" not in ctrl._stages


def test_a_spatial_filter_replaced_on_a_target_names_it_on_its_row(world, request):
    """I3: a later spatial filter of the pass replaced its filter of Roads (« — »)."""
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    world.layers["L"] = FakeLayer("Zones", "L")
    state.data[0]["rows"].append(make_row(id="m1.w3", layer_id="L", chosen=[3]))
    ctrl.reload()
    assert ctrl.run("m1", "filter", confirmed=True) is None
    panel.made[0].finish(applied={"L": {"print": "p", "conditions": [], "base": ""}}, replaced={"m1.w3": ["Roads"]})
    assert ctrl.tab("m1").row_error("m1.w3").text() == "Replaced on Roads by a later filter of this panel."


def _filtered_panel(world, request, monkeypatch):
    """A panel whose spatial filter left its source on the key chosen, from a source that had "id" < 10 before."""
    panel = request.getfixturevalue("passes")
    world.layers["L"] = FakeLayer("Zones", "L", subset='"id" IN (3)')
    monkeypatch.setattr(panel.project, "mapLayer", lambda key: world.layers.get(key))
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")  # the layers found as the pass finds them
    monkeypatch.setattr(panel_pass, "layer_of", lambda row, project=None: world.layers.get(row.get("layer_id")))
    runner = importlib.import_module(PKG + ".adapters.modules.runner")
    module = panel.state.data[0]
    module["rows"].append(make_row(id="m1.w3", layer_id="L", chosen=[3]))
    module["applied"] = {"L": {"print": runner.fingerprint('"id" IN (3)'), "conditions": [], "spatial": True,
                               "base": '"id" < 10'}}
    return panel, runner


def test_a_project_opened_again_proposes_the_source_before_the_step_of_its_filter(world, request, monkeypatch):
    """No stage is known after a reopen: it is worked out from what the panel holds, so the choice can be made
    again (spec §3, anti-goal 5). Before, the list showed the one key chosen."""
    panel, _runner = _filtered_panel(world, request, monkeypatch)
    panel.project.readProject.emit()  # the project read again: nothing of this session explains the source
    control = panel.ctrl.tab("m1").control("m1.w3")
    assert control.control.shown_keys() == list(range(1, 10)) and control.widget["chosen"] == [3]
    world.layers["L"].setSubsetString('"id" IN (3, 4)')  # changed since: the layer is read as it is
    panel.ctrl.reload()
    control = panel.ctrl.tab("m1").control("m1.w3")
    assert control.control.shown_keys() == [3, 4]


def test_a_cascade_opened_again_keeps_the_choice_of_its_later_filter(world, request, monkeypatch):
    """B1: [Spatial Y→L, Spatial L→…] with « — »: the first step replaced what L had before the panel, so the base of
    L is not what the second filter's source held. No stage is handed: the list reads L as it is, the keys chosen
    stay and nothing is saved. The first filter still gets its stage."""
    panel, runner = _filtered_panel(world, request, monkeypatch)
    world.layers["Y"] = FakeLayer("Ys", "Y", subset='"id" IN (2)')
    world.layers["L"].setSubsetString('"id" IN (3, 11)')
    module = panel.state.data[0]
    later = module["rows"].pop()
    module["rows"] += [make_row(id="m1.w4", layer_id="Y", layer_name="Ys", chosen=[2], targets=targets("L")),
                       dict(later, chosen=[3, 11])]
    module["applied"] = {
        "Y": {"print": runner.fingerprint('"id" IN (2)'), "conditions": [], "spatial": True, "base": '"id" < 5'},
        "L": {"print": runner.fingerprint('"id" IN (3, 11)'), "conditions": [], "spatial": True, "base": '"id" < 10'}}
    writes = panel.state.writes
    panel.project.readProject.emit()
    tab = panel.ctrl.tab("m1")
    assert tab.control("m1.w3").widget["chosen"] == [3, 11] and tab.control("m1.w3").control.shown_keys() == [3, 11]
    assert panel.ctrl._stages.get("m1") == {"m1.w4": '"id" < 5'}  # the first step: exact
    assert tab.control("m1.w4").control.shown_keys() == [1, 2, 3, 4]
    assert panel.state.writes == writes and panel.state.data[0]["rows"][-1]["chosen"] == [3, 11]


def test_an_empty_earlier_choice_keeps_the_later_list_open_after_reopen(world, request, monkeypatch):
    panel, _runner = _filtered_panel(world, request, monkeypatch)
    world.layers["Y"] = FakeLayer("Ys", "Y")
    module = panel.state.data[0]
    module["rows"].insert(-1, make_row(id="m1.w4", layer_id="Y", layer_name="Ys", chosen=[], targets=targets("L")))
    writes = panel.state.writes

    panel.project.readProject.emit()

    assert panel.ctrl.tab("m1").control("m1.w3").control.shown_keys() == list(range(1, 10))
    assert panel.ctrl.tab("m1").control("m1.w3").widget["chosen"] == [3]
    assert panel.state.writes == writes


def test_the_source_of_a_stage_is_found_as_the_pass_finds_it(world, request, monkeypatch):
    """B1: a row whose layer id changed (found again by its name, as the pass does) gets the stage of its layer."""
    panel, _runner = _filtered_panel(world, request, monkeypatch)
    panel_pass = importlib.import_module(PKG + ".adapters.modules.panel_pass")
    monkeypatch.setattr(panel_pass, "layer_of", lambda row, project=None: world.layers.get(
        "L" if row.get("layer_id") == "L-before" else row.get("layer_id")))
    panel.state.data[0]["rows"][-1]["layer_id"] = "L-before"
    panel.project.readProject.emit()
    assert panel.ctrl._stages.get("m1") == {"m1.w3": '"id" < 10'}


def test_derived_stages_use_the_value_quoter_of_the_resolved_layer(world, request, monkeypatch):
    panel, _runner = _filtered_panel(world, request, monkeypatch)
    panel.state.data[0]["rows"] = [dict(id="m1.w5", kind="values", layer_id="L", field="id", on=True,
                                      values=[3, 4], chosen=[3]), panel.state.data[0]["rows"][-1]]
    agent_widgets = importlib.import_module(PKG + ".adapters.agent.agent_widgets")
    monkeypatch.setattr(agent_widgets, "quote_field", lambda name: '"' + name + '"')
    monkeypatch.setattr(agent_widgets, "quote_value", repr)
    quote = Mock(return_value="3")
    resolver = Mock(return_value=quote)
    monkeypatch.setattr(agent_widgets, "value_quoter", resolver)

    assert panel.ctrl._derived_stages("m1") == {"m1.w3": '("id" < 10) AND ("id" IN (3))'}
    resolver.assert_called_once_with(world.layers["L"])
    quote.assert_called_once_with(3)


def test_a_redo_hands_back_the_stages_and_notes_of_its_pass(world, request, monkeypatch):
    panel, runner = _filtered_panel(world, request, monkeypatch)
    panel.ctrl.reload()
    redone = runner.RunReport(applied=panel.state.data[0]["applied"], stages={"m1.w3": '"id" < 5'},
                              replaced={"m1.w3": ["Roads"]})
    monkeypatch.setattr(runner, "redo", lambda module_id, project=None: redone)
    panel.ctrl.run("m1", "redo")
    tab = panel.ctrl.tab("m1")
    assert tab.control("m1.w3").control.shown_keys() == [1, 2, 3, 4]
    assert tab.row_error("m1.w3").text() == "Replaced on Roads by a later filter of this panel."
    redone.stages, redone.replaced = None, {}  # its pass is gone: worked out
    panel.ctrl.run("m1", "redo")
    assert tab.control("m1.w3").control.shown_keys() == list(range(1, 10)) and tab.row_error("m1.w3").isHidden()


class NullFeature(FakeFeature):
    def isValid(self):  # noqa: N802 - QGIS name
        return False


def test_a_pass_that_unchecks_a_key_saves_the_row_without_it(world, request):
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    world.layers["L"] = FakeLayer("Zones", "L", subset='"id" IN (3, 11)')
    state.data[0]["rows"].append(make_row(id="m1.w3", layer_id="L", chosen=[3, 11]))
    ctrl.reload()
    assert ctrl.run("m1", "filter", confirmed=True) is None
    applied = {"L": {"print": "p", "conditions": ["n > 1"], "base": ""}}
    panel.made[0].finish(stages={"m1.w3": '"id" < 10'}, applied=applied)
    control = ctrl.tab("m1").control("m1.w3")
    stored = next(row for row in state.data[0]["rows"] if row["id"] == "m1.w3")
    assert control.widget["chosen"] == [3] and control.control.getCheckedFeatureIds() == [3]
    assert stored["chosen"] == [3]  # saved: the next pass does not filter on the key shown unchecked
    assert state.data[0]["applied"] == applied
    assert "Wait" not in ctrl.tab("m1")._status.text()
    assert ctrl._feedback is None


def test_a_prune_after_a_pass_leaves_the_panel_applied_and_a_later_edit_does_not(world, request):
    panel = request.getfixturevalue("passes")
    ctrl, state = panel.ctrl, panel.state
    controller_module = importlib.import_module(PKG + ".ui.controllers.modules_controller")
    world.layers["L"] = FakeLayer("Zones", "L", subset='"id" IN (3, 11)')
    state.data[0]["rows"].append(make_row(id="m1.w3", layer_id="L", chosen=[3, 11]))
    ctrl.reload()
    assert ctrl.run("m1", "filter", confirmed=True) is None
    applied = {"L": {"print": "p", "conditions": ["n > 1"], "base": ""}}
    fingerprint = controller_module.settings(state.data[0])  # what the pass did: the choice as it stood
    panel.made[0].finish(stages={"m1.w3": '"id" < 10'}, applied=applied, settings=fingerprint)
    stored = state.data[0]
    assert next(row for row in stored["rows"] if row["id"] == "m1.w3")["chosen"] == [3]
    assert stored["applied_settings"] == controller_module.settings(stored)  # not "Changes to apply"
    assert "Changes to apply" not in ctrl.tab("m1")._status.text()
    control = ctrl.tab("m1").control("m1.w3")  # an edit at any other time changes the settings
    control.control.check([1])
    assert state.data[0]["applied_settings"] != controller_module.settings(state.data[0])


def test_a_picker_that_reports_later_without_the_user_changes_nothing(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    sent = collected(control)
    control.control.defer(NullFeature(None))  # its model reloads, whenever its source answers: a null feature
    control.control.defer(FakeFeature(9))  # a late answer of an older request
    control.control.defer(FakeFeature(4))  # and its own feature again
    settle()
    assert sent == [] and control.widget["chosen"] == [4] and control.applied["chosen"] == [4]
    control.set_stage('"id" < 10')  # the picker reloads on the clone as well
    control.control.defer(NullFeature(None))
    settle()
    assert sent == [] and control.widget["chosen"] == [4]


def test_the_user_acting_at_the_picker_is_heard_by_a_press_or_a_key(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    sent = collected(control)
    press(control.control.edit)  # the mouse
    control.control.pick(7)
    assert sent[-1]["chosen"] == [7] and control.applied["chosen"] == [7]
    # The keyboard, then a clear (the button of the line edit is one of its children). A key that writes is a name
    # being typed, which waits for Enter (test_panel_gestures_qt): this one moves in the text only.
    key(control.control.edit, QtCore.Qt.Key.Key_End)
    control.control.defer(NullFeature(None))
    settle()
    assert sent[-1]["chosen"] == [] and control.applied["chosen"] == []
    press(control.control)  # the picker itself
    control.control.pick(5)
    assert sent[-1]["chosen"] == [5] and len(sent) == 3


def test_a_choice_made_in_a_popup_is_the_users_even_though_the_popup_is_no_child(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    sent = collected(control)
    popup = control.control.combo.view()
    press(popup.viewport())  # the popup of the combo: a window of its own
    control.control.pick(6)
    assert sent[-1]["chosen"] == [6]
    control.control.combo.activated.emit(0)  # a choice made in it, whatever it was sent by
    control.control.pick(8)
    assert sent[-1]["chosen"] == [8]


def test_a_late_echo_does_not_revert_a_pick_even_with_the_focus_still_in_the_picker(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    sent = collected(control)
    control.control.edit.setFocus()  # the focus stays where the user clicked
    press(control.control.edit)
    control.control.pick(7)  # the user picks B
    control.control.defer(FakeFeature(4))  # the picker reports the old A late
    control.control.defer(NullFeature(None))  # and a null of a slow reload
    settle()
    assert control.widget["chosen"] == [7] and len(sent) == 1
    press(control.control.edit)  # a new action is a new choice
    control.control.pick(4)
    assert control.widget["chosen"] == [4] and len(sent) == 2


def test_a_stage_after_the_user_acted_clears_the_action(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    sent = collected(control)
    control.control.edit.setFocus()
    press(control.control.edit)  # the user clicked, and the pass hands the stage before the picker answers
    control.set_stage('"id" < 10')
    control.control.defer(NullFeature(None))  # the reload on the clone
    settle()
    assert sent == [] and control.widget["chosen"] == [4]


def test_a_widget_the_picker_makes_later_is_watched_too(world):
    control = world.build(make_row("single_selection", chosen=[4]))
    sent = collected(control)
    late = QtWidgets.QLineEdit(control.control)  # a child made after the row was built
    QtWidgets.QApplication.sendPostedEvents(None, 0)
    settle()
    key(late, QtCore.Qt.Key.Key_End)  # a key that writes would be a name being typed, waiting for Enter
    control.control.pick(3)
    assert sent[-1]["chosen"] == [3]


def test_a_combo_of_the_picker_polished_again_is_listened_to_once(world):
    """ChildPolished comes at every polish of a child: its ``activated`` was connected once more each time."""
    control = world.build(make_row("single_selection", chosen=[4]))
    combo = control.control.combo
    heard = combo.receivers(combo.activated)
    for _ in range(3):
        control.eventFilter(control.control, QtCore.QChildEvent(QtCore.QEvent.Type.ChildPolished, combo))
    assert combo.receivers(combo.activated) == heard == 1


def test_a_row_edited_to_another_layer_does_not_get_the_stage_of_the_first(world):
    row = make_row()
    tab = tab_module.ModuleTab(panel_of(row), types.SimpleNamespace(set_button_icon=lambda *args: None))
    tab.set_stages({"m1.w1": '"id" < 10'})
    tab.set_module(panel_of(dict(row, layer_id="Roads", layer_name="Roads", targets=targets("Plots"))))
    control = tab.control("m1.w1")
    assert control.control.layer is world.layers["Roads"] and world.layers["Roads"].clones == []
    assert control.control.shown_keys() == list(IDS)
    tab.close()
    tab.deleteLater()


def test_a_source_gone_leaves_no_clone_and_one_is_made_again_when_it_is_back(world):
    source = world.layers["Z"]
    control = world.build(make_row(chosen=[3]))
    control.set_stage('"id" < 10')
    gone = []
    source.clones[0].destroyed.connect(lambda *_args: gone.append(1))
    world.layers.pop("Z")
    control.refill()
    settle()
    assert gone == [1] and control._clone is None
    world.layers["Z"] = source
    control.refill()
    assert len(source.clones) == 2 and control.control.layer is source.clones[1]
    assert control.control.shown_keys() == list(range(1, 10))


def test_an_expression_typed_for_a_control_that_goes_is_not_read_from_the_next(world):
    control = world.build(make_row("custom_selection"))
    control.control.type('"id" < 3')
    assert control._timer.isActive()
    control.set_widget(make_row("single_selection"))
    assert not control._timer.isActive() and control.flush() is False


# --- The layers to filter, ticked in the row (20/12/2026) --------------------------------------------------------


def ticks(control):
    """What the list of the layers to filter shows: ``{name: ticked}`` in its order."""
    listed = control.targets.model()
    return {listed.item(n).text(): listed.item(n).checkState() == QtCore.Qt.CheckState.Checked
            for n in range(listed.rowCount())}


def tick(control, name, on=True):
    """What the user does: tick or untick a layer of the list."""
    listed = control.targets.model()
    item = next(listed.item(n) for n in range(listed.rowCount()) if listed.item(n).text() == name)
    item.setCheckState(QtCore.Qt.CheckState.Checked if on else QtCore.Qt.CheckState.Unchecked)


def test_the_layers_to_filter_are_listed_as_filtering_lists_its_own_and_the_targets_ticked(world):
    """Asked on 20/12/2026: « proposer dans les duo, liste des calques distants par defaut comme ds filtering ».
    They were chosen behind the pencil only, in the form of the widget."""
    world.layers["Lakes"] = FakeLayer("Lakes", "Lakes")
    control = world.build(make_row())
    assert control.targets.objectName() == "comboBox_spatial_targets"
    assert ticks(control) == {"Lakes": False, "Plots": True, "Roads": True}  # every layer but the source, by name
    assert control.targets.toolTip() == "Layers to filter: Plots, Roads"
    layout = control.layout()
    assert [layout.itemAt(n).widget() for n in range(1, layout.count())] == [
        control.reads, control.targets, control.summary, control.error]  # under the choice, above the rest
    control.set_widget(make_row(targets=targets("Lakes")))
    assert ticks(control) == {"Lakes": True, "Plots": False, "Roads": False}
    settle()
    assert control.flush() is False, "ticked by the row it shows, not by the user: nothing to write"


def test_a_layer_ticked_is_a_target_at_once_and_one_unticked_no_more(world):
    world.layers["Lakes"] = FakeLayer("Lakes", "Lakes")
    control = world.build(make_row())
    sent = collected(control)
    tick(control, "Lakes")
    assert sent == [] and control.flush() is True  # written with what waits, before a Filter reads the row
    # After the targets it had, which do not move: a tick writes what it changes only
    assert sent[-1]["targets"] == targets("Roads", "Plots", "Lakes") and control.applied == control.widget
    assert control.flush() is False and len(sent) == 1
    tick(control, "Roads", False)
    settle()
    assert len(sent) == 2 and sent[-1]["targets"] == targets("Plots", "Lakes")
    assert control.targets.toolTip() == "Layers to filter: Lakes, Plots"
    assert control.is_valid() and control.error.isHidden()


def test_settled_a_row_writes_what_its_timers_hold_and_leaves_an_open_list(world):
    """What a turn of the agent asks before it photographs the panels (``ModulesController.settle_choices``)."""
    world.layers["Lakes"] = FakeLayer("Lakes", "Lakes")
    control = world.build(make_row(targets=[]))
    control.show()
    sent = collected(control)
    assert not control.settle() and sent == []
    tick(control, "Lakes")
    assert control.settle() is True and sent[-1]["targets"] == targets("Lakes") and len(sent) == 1
    control.targets.showPopup()
    settle()
    tick(control, "Roads")
    assert not control.settle() and len(sent) == 1, "the list is still open: nothing chosen yet"
    control.targets.hidePopup()
    settle()
    assert len(sent) == 2
    custom = world.build(make_row("custom_selection"))
    sent = collected(custom)
    custom.control.type('"id" IN (2)')
    assert custom.settle() is True and sent[-1]["expression"] == '"id" IN (2)' and not custom.settle()


def test_the_layers_ticked_in_the_open_list_are_written_when_it_closes(world):
    """Review of 20/12/2026: each tick written at once, a panel that filters by itself ran a pass per layer, and
    drew its row again, closing the list under the hand."""
    world.layers["Lakes"] = FakeLayer("Lakes", "Lakes")
    control = world.build(make_row(targets=[]))
    control.show()
    sent = collected(control)
    control.targets.showPopup()
    settle()
    assert control.targets.is_open()
    tick(control, "Lakes")
    tick(control, "Roads")
    settle()
    assert sent == [], "the list is still open: nothing written"
    control.targets.hidePopup()
    settle()
    assert not control.targets.is_open()
    assert len(sent) == 1 and sent[0]["targets"] == targets("Lakes", "Roads")
    control.targets.showPopup()
    settle()
    tick(control, "Plots")
    assert control.flush() is True and len(sent) == 2, "Filter reads the row: what waits is written first"
    assert sent[-1]["targets"] == targets("Lakes", "Roads", "Plots")
    control.targets.hidePopup()
    settle()
    assert len(sent) == 2, "written once"


def test_every_layer_ticked_at_once_writes_the_row_once(world):
    world.layers["Lakes"] = FakeLayer("Lakes", "Lakes")
    control = world.build(make_row(targets=targets("Roads")))
    sent = collected(control)
    control.targets.select_all()  # the menu of the list, as in FILTERING
    settle()
    assert len(sent) == 1 and sent[0]["targets"] == targets("Roads", "Lakes", "Plots")


def test_no_layer_ticked_is_said_and_the_row_filters_once_one_is(world):
    """Decided on 20/12/2026: a duo filters the layers the user ticks, none by default. With none the row filters
    nothing (``spatial.acts``) and says what it waits for; the panel filters all the same, with its other rows and
    to take off what it held: the last layer unticked, its filter stayed on the layers, and Filter was refused."""
    control = world.build(make_row(targets=[]))
    states = []
    control.validity_changed.connect(states.append)
    assert ticks(control) == {"Plots": False, "Roads": False}
    assert control.is_valid() and control.error.text() == "Tick the layers to filter."
    assert not control.error.isHidden() and control.targets.toolTip() == "Layers to filter"
    sent = collected(control)
    tick(control, "Plots")
    settle()
    assert sent[-1]["targets"] == targets("Plots") and control.is_valid() and control.error.isHidden()
    tick(control, "Plots", False)
    settle()
    assert sent[-1]["targets"] == [] and control.is_valid() and states == []
    assert control.error.text() == "Tick the layers to filter." and not control.error.isHidden()


def test_the_square_of_the_centroids_is_kept_with_the_target(world):
    control = world.build(make_row(targets=[dict(layer_id="Roads", layer_name="Roads", centroid=True),
                                            dict(layer_id="Plots", layer_name="Plots", centroid=False)]))
    assert control.targets.centroid_layer_ids() == ["Roads"]
    sent = collected(control)
    control.targets.set_centroid_layer_ids(["Plots"], emit=True)
    settle()
    assert sent[-1]["targets"] == [dict(layer_id="Roads", layer_name="Roads", centroid=False),
                                   dict(layer_id="Plots", layer_name="Plots", centroid=True)]


def test_a_target_whose_layer_is_away_stays_one_and_the_list_follows_the_project(world):
    control = world.build(make_row(targets=targets("Roads", "Gone")))
    sent = collected(control)
    assert ticks(control) == {"Plots": False, "Roads": True}
    tick(control, "Plots")
    settle()
    assert sent[-1]["targets"] == targets("Roads", "Gone", "Plots")  # kept, where it is, for the day it comes back
    world.layers["Gone"] = FakeLayer("Gone", "Gone")
    world.layers["Lakes"] = FakeLayer("Lakes", "Lakes")
    world.project.layersAdded.emit([world.layers["Gone"]])
    world.project.layersAdded.emit([world.layers["Lakes"]])
    settle()
    assert ticks(control) == {"Gone": True, "Lakes": False, "Plots": True, "Roads": True} and len(sent) == 1
    tick(control, "Lakes")  # ticked, and a layer leaves before the row is written: its tick is not lost
    world.layers.pop("Gone")
    control._layers_changed()
    assert sent[-1]["targets"] == targets("Roads", "Gone", "Plots", "Lakes")
    assert ticks(control) == {"Lakes": True, "Plots": True, "Roads": True}


def test_a_target_the_list_cannot_offer_is_named_in_the_line_and_goes_at_the_next_tick(world, monkeypatch):
    """Review of 20/12/2026: a target whose layer is in the project and is none the list offers (a table without
    geometries kept from an older project) was filtered by the pass, and could be neither seen nor unticked."""
    world.layers["Table"] = FakeLayer("Table", "Table")
    listing = world.module.target_layers
    monkeypatch.setattr(world.module, "target_layers", lambda project, source_id: [
        layer for layer in listing(project, source_id) if layer.id() != "Table"])
    control = world.build(make_row(targets=targets("Roads", "Table", "Gone")))
    sent = collected(control)
    assert ticks(control) == {"Plots": False, "Roads": True}
    assert control.summary.full_text() == "Table · Intersect"  # what the list does not say; not the one away
    tick(control, "Plots")
    settle()
    assert sent[-1]["targets"] == targets("Roads", "Gone", "Plots")
    assert control.summary.full_text() == "Intersect"


def test_a_target_away_whose_name_a_layer_the_list_cannot_offer_bears_is_kept(world, monkeypatch):
    """Third review of 20/12/2026: found by its name alone in a table the list does not offer, a target whose layer
    was away went at the next tick; its layer back, the row no longer filtered it."""
    world.layers["T1"] = FakeLayer("Gone", "T1")  # a table that bears the name of the layer away
    monkeypatch.setattr(world.module, "layer_of", by_id_then_name(world))
    listing = world.module.target_layers
    monkeypatch.setattr(world.module, "target_layers", lambda project, source_id: [
        layer for layer in listing(project, source_id) if layer.id() != "T1"])
    control = world.build(make_row(targets=targets("Roads", "Gone")))
    sent = collected(control)
    # Fourth review of 20/12/2026: the pass filters the table meanwhile, and the line says so
    assert control.summary.full_text() == "Gone · Intersect"
    tick(control, "Plots")
    settle()
    assert sent[-1]["targets"] == targets("Roads", "Gone", "Plots")
    assert control.summary.full_text() == "Gone · Intersect"


def test_the_list_is_read_once_for_the_layers_a_project_says_lot_after_lot(world, monkeypatch):
    control = world.build(make_row())
    read = []
    listing = world.module.target_layers
    monkeypatch.setattr(world.module, "target_layers",
                        lambda project, source_id: read.append(source_id) or listing(project, source_id))
    for name in ("Lakes", "Poles", "Paths"):
        world.layers[name] = FakeLayer(name, name)
        world.project.layersAdded.emit([world.layers[name]])
    settle()
    assert read == ["Z"] and list(ticks(control)) == ["Lakes", "Paths", "Plots", "Poles", "Roads"]


def by_id_then_name(world):
    """``layer_of`` as the pass resolves a row or a target: by its id, else by its name when one layer bears it."""
    def found(row, project=None):
        layer = world.layers.get(row.get("layer_id"))
        if layer is not None:
            return layer
        named = [each for each in world.layers.values() if each.name() == row.get("layer_name")]
        return named[0] if len(named) == 1 else None
    return found


def test_a_target_is_the_layer_the_pass_finds_for_it_whatever_its_id(world, monkeypatch):
    """Review of 20/12/2026: a layer taken away and added again bears another id. Matched by its id alone, it was
    listed unticked while the pass filtered it by its name, a tick made it a target twice, and the source added
    again was offered as a target of itself."""
    monkeypatch.setattr(world.module, "layer_of", by_id_then_name(world))
    stored = [dict(layer_id="roads-before", layer_name="Roads", centroid=True),
              dict(layer_id="Roads", layer_name="Roads", centroid=False),  # the same layer, by its id
              dict(layer_id="gone", layer_name="Gone", centroid=False)]
    control = world.build(make_row(layer_id="zones-before", targets=stored))
    assert ticks(control) == {"Plots": False, "Roads": True}, "the source is not a target of itself"
    assert control.targets.centroid_layer_ids() == ["Roads"] and control.is_valid()
    settle()
    assert control.flush() is False and control.widget["targets"] == stored, "nothing written until the user ticks"
    sent = collected(control)
    tick(control, "Plots")
    settle()
    assert sent[-1]["targets"] == [dict(layer_id="Roads", layer_name="Roads", centroid=True),  # once, by its id now
                                   dict(layer_id="gone", layer_name="Gone", centroid=False),
                                   dict(layer_id="Plots", layer_name="Plots", centroid=False)]
    tick(control, "Roads", False)
    settle()
    assert [target["layer_id"] for target in sent[-1]["targets"]] == ["gone", "Plots"]


def test_no_more_layers_are_ticked_than_a_filter_takes(world, monkeypatch):
    monkeypatch.setattr(world.module, "MAX_TARGETS", 2)
    world.layers["Lakes"] = FakeLayer("Lakes", "Lakes")
    control = world.build(make_row(targets=targets("Roads")))
    sent = collected(control)
    control.targets.select_all()
    settle()
    assert sent[-1]["targets"] == targets("Roads", "Lakes")  # the targets it had stay: the ticks beyond go
    assert ticks(control) == {"Lakes": True, "Plots": False, "Roads": True}, "the list says what the filter does"
    assert control.flush() is False and len(sent) == 1, "unticking the one too many is no tick of the user"


def test_the_menu_and_the_hints_of_the_list_are_in_the_language_of_the_user(world, monkeypatch):
    """PyQt looks a text of ``self.tr`` up under the class of the object: the list of the row is a class of its own,
    under which the catalogs have nothing."""
    control = world.build(make_row())
    asked = []
    monkeypatch.setattr(world.module, "QCoreApplication", types.SimpleNamespace(
        translate=lambda context, text: asked.append(context) or text.upper(),
        instance=QtCore.QCoreApplication.instance))
    assert control.targets.tr("Select All") == "SELECT ALL" and asked == ["QgsCheckableComboBoxLayer"]


def test_a_project_that_cannot_list_its_layers_leaves_the_row_open(world, monkeypatch):
    def broken(project, source_id):
        raise RuntimeError("wrapped C/C++ object has been deleted")
    monkeypatch.setattr(world.module, "target_layers", broken)
    control = world.build(make_row())
    assert ticks(control) == {} and control.widget["targets"] == targets("Roads", "Plots") and control.is_valid()
    world.project.layersAdded.emit([])
    settle()
    assert control.widget["targets"] == targets("Roads", "Plots")
    assert control.flush() is False, "nothing listed is nothing unticked"


def test_the_layers_offered_are_the_vector_layers_with_geometries_but_the_source(monkeypatch):
    module = importlib.import_module(PKG + ".ui.widgets.spatial_row")

    class Layer:
        def __init__(self, name, spatial=True, valid=True):
            self._name, self._spatial, self._valid = name, spatial, valid

        def id(self):
            return self._name.lower()

        def name(self):
            return self._name

        def isValid(self):  # noqa: N802 - QGIS name
            return self._valid

        def isSpatial(self):  # noqa: N802 - QGIS name
            return self._spatial

    class Vector(Layer):
        pass

    class Raster(Layer):
        pass

    monkeypatch.setattr(module, "QgsVectorLayer", Vector)
    layers = [Vector("roads"), Vector("Zones"), Vector("Table", spatial=False), Vector("Broken", valid=False),
              Vector("Lakes"), Raster("Ortho")]
    project = types.SimpleNamespace(mapLayers=lambda: {str(n): layer for n, layer in enumerate(layers)})
    assert [layer.name() for layer in module.target_layers(project, "zones")] == ["Lakes", "roads"]


def test_the_names_of_a_layer_are_asked_no_further_than_the_limit(real_qt, monkeypatch):
    """The planner of PostgreSQL guesses how many features a view holds: the request itself stops (review of #207)."""
    module, asked = importlib.import_module(PKG + ".ui.widgets.spatial_row"), []
    monkeypatch.setattr(module, "_display", lambda layer, expression: (None, None, FakeRequest()))
    monkeypatch.setattr(module, "_by_name", lambda layer, display, context, request: asked.append(request.limit))
    module.ordered_features(None, "name", 5)
    module.ordered_features(None, "name")
    assert asked == [6, module.MAX_ORDERED + 1]
