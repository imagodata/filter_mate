# -*- coding: utf-8 -*-
"""A choice of several in the room of one field (check_field.py), and the layers it lists (layer_list.py): real Qt."""
import importlib
import os
import pathlib
import sys
import functools
import types

import pytest

BINDING = os.environ.get("FILTERMATE_TEST_QT_BINDING", "PyQt5")
QtWidgets = pytest.importorskip(BINDING + ".QtWidgets")
QtCore, QtGui, QtTest = (importlib.import_module(BINDING + "." + name) for name in ("QtCore", "QtGui", "QtTest"))

pytestmark = pytest.mark.unit
Qt = QtCore.Qt
_ROOT = pathlib.Path(__file__).resolve().parents[4]
_PKG = "fm_check_field_qt_test"


def _load():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    qt = {"qgis.PyQt": types.ModuleType("qgis.PyQt"), "qgis.PyQt.QtCore": QtCore, "qgis.PyQt.QtGui": QtGui,
          "qgis.PyQt.QtWidgets": QtWidgets}
    saved = {name: sys.modules.get(name) for name in qt}
    sys.modules.update(qt)  # for the imports only: the modules loaded keep the real Qt classes
    try:
        for suffix in ("", ".core", ".core.domain", ".infrastructure", ".ui", ".ui.widgets", ".ui.styles",
                       ".ui.layout", ".ui.controllers"):
            package = types.ModuleType(_PKG + suffix)
            package.__path__ = [str(_ROOT.joinpath(*suffix.strip(".").split(".")))] if suffix else [str(_ROOT)]
            sys.modules[package.__name__] = package
        utils = types.ModuleType(_PKG + ".infrastructure.utils")
        utils.safe_iterate_features = lambda *args, **kwargs: iter(())
        utils.is_layer_valid = lambda layer: True
        sys.modules[utils.__name__] = utils
        return (app,) + tuple(importlib.import_module(f"{_PKG}.ui.{name}") for name in (
            "widgets.check_field", "widgets.layer_list", "widgets.custom_widgets", "widgets.segments",
            "widgets.export_band", "layout.native_filtering", "layout.native_duo", "controllers.selection_modes",
            "widgets.bubble_menu", "styles.mockup_design"))
    finally:
        for name, previous in saved.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


_APP, check_field, layer_list, custom_widgets, segments, export_band, native_filtering, native_duo, modes, *_others = _load()


def settled():
    for _turn in range(6):
        _APP.processEvents()


def measure(text):
    return 10 * len(text)


@pytest.mark.parametrize("width, said", [
    (500, (3, "Arbres, Lieux, Quartiers")), (170, (2, "Arbres, Lieux +1")), (60, (1, "Arbres +2")),
    (10, (1, "Arbres +2"))])
def test_a_field_names_what_fits_then_counts_the_others(width, said):
    assert check_field.shown_names(["Arbres", "Lieux", "Quartiers"], width, measure) == said


def test_nothing_checked_names_nothing():
    assert check_field.shown_names([], 100, measure) == (0, "")


@pytest.fixture
def layers():
    """Three layers in one coordinate system, in a field: ``(combo, field)``."""
    window = QtWidgets.QWidget()
    combo = custom_widgets.QgsCheckableComboBoxLayer(window)
    combo.set_target_hints(True)
    for name in ("Arbres", "Lieux", "Quartiers"):
        combo.addItem(QtGui.QIcon(), f"{name} [EPSG:2154]",
                      {"layer_id": name.lower(), "layer_geometry_type": "GeometryType.Polygon"})
    field = layer_list.LayersField(combo, window, "comboBox_test", "Layers to filter")
    window.resize(300, 200)
    field.setGeometry(10, 10, 260, 30)
    window.show()
    settled()
    yield combo, field
    window.close()
    window.deleteLater()


def test_the_closed_list_says_there_are_more_names_than_it_shows(layers, monkeypatch):
    """The rows of the sections listed otherwise: its text was cut in the middle of a letter, without a word."""
    combo, _field = layers
    said, write = [], check_field.closed_text
    monkeypatch.setattr(check_field, "closed_text", lambda *given: said.append(write(*given)) or said[-1])
    for row in range(3):
        combo.model().item(row).setCheckState(Qt.CheckState.Checked)
    combo.resize(130, 28)
    combo.grab()
    assert said[-1].startswith("Arbres") and said[-1].endswith(" +2")
    combo.resize(900, 28)
    combo.grab()
    assert said[-1] == "Arbres [EPSG:2154], Lieux [EPSG:2154], Quartiers [EPSG:2154]"


def test_its_tooltip_is_written_as_it_opens(layers):
    """A click on a line emits ``itemChanged`` of the model alone: a tooltip written on a signal told the layers before."""
    combo, _field = layers

    def told():
        spot = QtCore.QPoint(5, 5)
        QtWidgets.QApplication.sendEvent(combo, QtGui.QHelpEvent(QtCore.QEvent.Type.ToolTip, spot, combo.mapToGlobal(spot)))
        QtWidgets.QToolTip.hideText()
        return combo.toolTip()
    combo.setToolTip("before")
    assert told() == "before"
    combo.tip = " / ".join
    combo.model().item(1).setCheckState(Qt.CheckState.Checked)
    assert told() == "Lieux [EPSG:2154]"
    combo.model().item(0).setCheckState(Qt.CheckState.Checked)
    assert told() == "Arbres [EPSG:2154] / Lieux [EPSG:2154]"


def click(field, name):
    model = field.list.model()
    row = next(row for row in range(model.rowCount()) if model.index(row, 0).data().startswith(name))
    QtTest.QTest.mouseClick(field.list.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                            field.list.visualRect(model.index(row, 0)).center())
    settled()


def test_the_field_opens_its_list_and_keeps_it_open_while_layers_are_checked(layers):
    combo, field = layers
    order = []
    field.list.used.connect(lambda: order.append(("used", len(combo.checkedItems()))))
    field.list.checked.connect(lambda: order.append(("checked", len(combo.checkedItems()))))
    assert field.names() == [] and field.text() == "Nothing chosen"
    QtTest.QTest.mouseClick(field, Qt.MouseButton.LeftButton)
    settled()
    assert field.popup.isVisible() and field.list.isVisible() and not field.find.isVisible()
    click(field, "Lieux")
    click(field, "Arbres")
    assert field.popup.isVisible()
    assert order == [("used", 0), ("checked", 1), ("used", 1), ("checked", 2)]  # the key goes on before the box
    assert field.names() == ["Arbres", "Lieux"]  # the order of the list, and no coordinate system they all have
    click(field, "Lieux")
    assert field.names() == ["Arbres"] and combo.checkedItems() == ["Arbres [EPSG:2154]"]
    QtTest.QTest.keyClick(field.list, Qt.Key.Key_Escape)
    settled()
    assert not field.popup.isVisible()


def test_the_list_of_exploring_is_read_again_before_it_is_measured():
    """25/12/2026: opened after Unfilter it was as high as the two rows the filter had left, over the six it read."""
    listed = QtWidgets.QListWidget()
    listed.addItems(["Bastille", "Louvre"])
    picker = types.SimpleNamespace(
        currentLayer=lambda: types.SimpleNamespace(id=lambda: "places"), list_widgets={"places": listed},
        filter_le=QtWidgets.QLineEdit(),
        follow_filter=lambda: listed.addItems(["Concorde", "Invalides", "Orsay", "Vosges"]))
    card = types.SimpleNamespace(_dock=types.SimpleNamespace(**{native_duo.SEVERAL: picker}))
    native_duo.ChoiceCard._fit_list(card)
    assert listed.count() == 6 and listed.height() >= 6 * listed.sizeHintForRow(0)
    native_duo.ChoiceCard._fit_list(types.SimpleNamespace(_dock=types.SimpleNamespace()))  # the list is not made yet


@pytest.mark.parametrize("is_open, text, fits", [(True, "", 1), (False, "", 0), (True, "o", 0)])
def test_the_list_of_exploring_fits_the_features_that_come_once_it_is_open(is_open, text, fits):
    """Read in a task (a web service), or again under the user; a search that finds less leaves it as it is."""
    fitted = []
    picker = types.SimpleNamespace(filter_le=types.SimpleNamespace(text=lambda: text))
    card = types.SimpleNamespace(
        on=True, _dock=types.SimpleNamespace(**{native_duo.SEVERAL: picker}), _fit_list=lambda: fitted.append(True),
        several=types.SimpleNamespace(popup=types.SimpleNamespace(isVisible=lambda: is_open)))
    native_duo.ChoiceCard._fit_open_list(card)
    assert len(fitted) == fits


class Card(types.SimpleNamespace):
    """A signal keeps a method by a weak reference to its owner: a plain SimpleNamespace takes none."""


class Picker(QtWidgets.QWidget):
    populationFinished = QtCore.pyqtSignal()  # noqa: N815 - Qt name
    updatingCheckedItemList = QtCore.pyqtSignal(list, bool)  # noqa: N815 - Qt name

    def __init__(self, checked=()):
        super().__init__()
        self.items_le, self.list_widgets, self.checked = QtWidgets.QLineEdit(self), {}, checked

    def checkedItems(self):  # noqa: N802 - its name in the dock
        return [[name, name] for name in self.checked]

    tickedRows = checkedItems  # noqa: N815 - its name in the dock

    def awaitsTicks(self):  # noqa: N802 - its name in the dock
        return False


def test_the_field_of_exploring_names_the_rows_that_come_ticked():
    """What « Exclude » hid is ticked again as it comes back: no row changes, and it still said « Nothing chosen »."""
    said, picker = [], Picker()
    card = Card(on=True, _fit_open_list=lambda: None, _say_several=lambda: said.append("field"),
                listed=types.SimpleNamespace(emit=lambda: said.append("band")))
    card._rows_came = types.MethodType(native_duo.ChoiceCard._rows_came, card)
    for _turn in range(2):  # placed again: told once
        native_duo.ChoiceCard._shape_list(card, picker)
    picker.populationFinished.emit()
    assert said == ["field", "band"]
    # The dock takes a signal somebody else hears for one it is connected to (``changeSignalState``): it let go of this
    # one at a change of layer, and no row ticked after was the choice any more.
    assert picker.receivers(picker.updatingCheckedItemList) == 0


@pytest.mark.parametrize("checked, hidden, text, lines", [
    ((), (), "Nothing chosen", []),
    ((), ("Bastille",), "One hidden by the filter", ["One hidden by the filter", "Bastille"]),
    ((), ("Bastille", "Louvre"), "2 hidden by the filter", ["2 hidden by the filter", "Bastille", "Louvre"]),
    (("Louvre",), (), "Louvre", ["Louvre"])])
def test_the_field_and_the_band_say_what_the_filter_hides(checked, hidden, text, lines):
    """« Nothing chosen » after « Exclude », while Filter started from what it had hidden (chosen by the user on
    26/12/2026)."""
    field = check_field.CheckField(None, "comboBox_test", "Several")
    field.resize(400, 30)
    whole = types.SimpleNamespace(hidden_choice=lambda: (len(hidden), list(hidden)))
    card = Card(on=True, several=field,
                _dock=types.SimpleNamespace(_fm_whole=whole, **{native_duo.SEVERAL: Picker(checked)}))
    for name in ("hidden", "said_hidden"):
        setattr(card, name, types.MethodType(getattr(native_duo.ChoiceCard, name), card))
    native_duo.ChoiceCard._say_several(card)
    assert field.text() == text and field.toolTip().splitlines() == lines and field.names() == list(checked)
    assert field.accessibleDescription() == ", ".join(lines)
    duo, band = types.SimpleNamespace(counts=None, choice=card), native_duo.NativeDuo.band
    said = {group: band(duo, group, list(checked), len(checked), "", "Places")[0]
            for group in ("multiple_selection", "single_selection")}
    assert said == {"multiple_selection": text, "single_selection": ", ".join(checked) or "Nothing chosen"}


def test_the_tooltip_says_how_many_more_the_filter_hides():
    names = ["Tree %02d" % number for number in range(1, 1 + check_field.HIDDEN_NAMES)]
    lines = check_field.hidden_lines(50, names)
    assert lines == ["50 hidden by the filter", *names, "+32"] == check_field.tooltip_lines(lines).splitlines()
    assert check_field.hidden_lines(18, names)[-1] == "Tree 18" and check_field.hidden_lines(0, []) == []


@pytest.mark.parametrize("on", [False, True])
def test_the_field_is_said_again_each_time_the_card_is_placed(on):
    """The band places it again as it is written: a filter or a layer changed, and no row did."""
    said, picker = [], Picker()
    card = Card(on=on, several=types.SimpleNamespace(holds=lambda _picker: on), _shape_list=lambda _picker: None,
                _dock=types.SimpleNamespace(**{native_duo.SEVERAL: picker}), _say_several=lambda: said.append(True))
    native_duo.ChoiceCard._place_list(card)
    assert said == [True]


def test_the_field_forgets_what_was_hidden_and_cuts_what_is_too_long():
    field = check_field.CheckField(None, "comboBox_test", "Several")
    field.resize(400, 30)
    field.set_names([], ["2 hidden by the filter"], nothing="2 hidden by the filter")
    assert field.text(40).endswith("…") and field.text(40) != field.text() == "2 hidden by the filter"
    field.set_names([])
    assert field.text() == "Nothing chosen" and field.toolTip() == ""


def test_the_coordinate_system_is_said_when_it_tells_layers_apart(layers):
    combo, field = layers
    combo.addItem(QtGui.QIcon(), "Monde [EPSG:4326]", {"layer_id": "monde", "layer_geometry_type": "GeometryType.Polygon"})
    combo.select_all()
    settled()
    assert field.names()[0] == "Arbres [EPSG:2154]" and field.names()[-1] == "Monde [EPSG:4326]"


def test_all_and_none_check_the_rows_the_search_left(layers):
    combo, field = layers
    for number in range(10):
        combo.addItem(QtGui.QIcon(), f"Zone {number} [EPSG:2154]",
                      {"layer_id": f"z{number}", "layer_geometry_type": "GeometryType.Polygon"})
    settled()
    field.showPopup()
    settled()
    assert field.find.isVisible()
    field.find.setText("zone")
    field.popup.buttons[0].click()
    settled()
    assert len(combo.checkedItems()) == 10 and field.names()[0] == "Zone 0"
    field.hidePopup()
    settled()
    field.showPopup()
    settled()
    assert field.find.text() == ""  # every layer again
    field.popup.buttons[1].click()
    settled()
    assert combo.checkedItems() == [] and field.names() == []


def test_the_keyboard_opens_it_and_the_wheel_changes_nothing(layers):
    combo, field = layers
    field.setFocus()
    QtTest.QTest.keyClick(field, Qt.Key.Key_A)
    assert not field.popup.isVisible()
    QtTest.QTest.keyClick(field, Qt.Key.Key_Down)
    settled()
    assert field.popup.isVisible()
    QtTest.QTest.keyClick(field.list, Qt.Key.Key_Space)
    settled()
    assert field.names() == ["Arbres"]


def test_what_is_said_of_a_layer_is_at_its_right_and_in_the_tooltip(layers):
    combo, field = layers
    combo.setItemCheckState(1, Qt.CheckState.Checked)
    field.list.set_figures({"lieux": "12 chosen"})
    settled()
    assert field.toolTip() == "Lieux: 12 chosen"
    assert field.grab().width() > 0 and field.popup.grab().width() > 0  # both are painted


def test_why_a_number_is_not_exact_is_under_the_mouse(layers, monkeypatch):
    """2026-12-27: « ≈ 12 shown », and the distance that was measured short: on the row, and on the closed field."""
    combo, field = layers
    why = "Approximate distance: 100 m measured in EPSG:3857 are 71 m on the ground here."
    combo.setItemCheckState(1, Qt.CheckState.Checked)
    combo.setItemCheckState(2, Qt.CheckState.Checked)
    field.list.set_figures({"lieux": "≈ 12 shown", "quartiers": "≈ 3 shown"}, {"lieux": why, "quartiers": why})
    settled()
    assert field.toolTip() == f"Lieux: ≈ 12 shown\nQuartiers: ≈ 3 shown\n{why}"  # once for both
    said = []
    monkeypatch.setattr(layer_list, "QToolTip", types.SimpleNamespace(showText=lambda _at, text, _view: said.append(text)))
    delegate, model = field.list.itemDelegate(), field.list.model()

    def hovered(row):
        event = QtGui.QHelpEvent(QtCore.QEvent.Type.ToolTip, QtCore.QPoint(5, 5), QtCore.QPoint(5, 5))
        return delegate.helpEvent(event, field.list, QtWidgets.QStyleOptionViewItem(), model.index(row, 0))
    model.item(1).setToolTip("")
    assert hovered(1) and said == [why]
    model.item(2).setToolTip("Quartiers")
    assert hovered(2) and said[1:] == [f"Quartiers\n{why}"]
    hovered(0)  # nothing to say of it: what QStyledItemDelegate does
    assert len(said) == 2
    field.list.set_figures({"lieux": "12 shown"})
    settled()
    assert field.toolTip() == "Lieux: 12 shown\nQuartiers"


class _Noted:
    """A layer with its filter, and what result_notes keeps in it."""

    def __init__(self, name, subset=""):
        self.name = self.id = lambda: name
        self.source, self.isModified, self.subset, self.kept = (lambda: name + ".gpkg"), (lambda: False), subset, {}

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def customProperty(self, key):  # noqa: N802 - QGIS name
        return self.kept.get(key)

    def setCustomProperty(self, key, value):  # noqa: N802 - QGIS name
        self.kept[key] = value


def _target_counts(monkeypatch, layers, way="replace", shown=(), **known):
    """``(the module, TargetCounts of these layers with the numbers of one question, chosen in the first)``. ``shown``:
    ``{layer: the features it shows}``."""
    targets = importlib.import_module(f"{_PKG}.ui.controllers.target_counts")
    monkeypatch.setattr(targets, "_tr", lambda text: text)
    monkeypatch.setattr(targets, "QgsVectorLayer", _Noted)
    monkeypatch.setattr(targets, "QgsProject", types.SimpleNamespace(
        instance=lambda: types.SimpleNamespace(mapLayer=layers.get)))
    names = list(layers)
    counts = types.SimpleNamespace(
        _key=("asked", tuple((name, name + ".gpkg") for name in names[1:]), names[0] + ".gpkg"), _about="",
        pending=lambda: True, _said_for=(names[0], way), _chosen_count=targets.Chosen(2, 2),
        _dock=types.SimpleNamespace(**{targets.TARGETS: types.SimpleNamespace(
            _items=lambda: names[1:] + [None], _item_layer_id=lambda item: item)}))
    counts._answered = counts._key
    counts._native = types.SimpleNamespace(shown=types.SimpleNamespace(
        of=lambda given: {one.id(): shown[one.id()] for one in given}))
    counts._why = lambda *given: targets.TargetCounts._why(counts, *given)
    counts.reasons = lambda: targets.TargetCounts.reasons(counts)
    counts.__dict__.update(known)
    return targets, counts


def test_the_numbers_of_an_approximate_distance_are_said_about(monkeypatch):
    """Before Filter: « ≈ 33 matching », « 45 → ≈ 12 » (2026-12-27). Not the layer chosen in, whose own number is exact."""
    targets, counts = _target_counts(
        monkeypatch, {name: _Noted(name) for name in ("places", "shops")}, _about="short",
        shown={"places": 5, "shops": 45}, _found={"shops": types.SimpleNamespace(count=33, ids={1, 2}, everywhere=33)})
    assert targets.TargetCounts.total(counts) == "≈\u00a033 matching"
    assert targets.TargetCounts.figures(counts)["shops"] == "≈\u00a033 matching"
    said = targets.TargetCounts.outcomes(counts)["replace"]
    assert native_filtering.told(said) == "places: 5 → 2\nshops: 45 → ≈\u00a02"
    counts._about = ""
    assert targets.TargetCounts.total(counts) == targets.TargetCounts.figures(counts)["shops"] == "33 matching"
    assert native_filtering.told(targets.TargetCounts.outcomes(counts)["replace"]) == "places: 5 → 2\nshops: 45 → 2"


@pytest.mark.parametrize("way, about", [("replace", ""), ("refine", "≈\u00a0"), ("add", "≈\u00a0"), ("exclude", "≈\u00a0")])
def test_a_count_made_from_what_an_approximate_filter_shows_is_about_too(monkeypatch, way, about):
    """2026-12-28: the distance asked now is right. That of the filter the layer holds was not, and every word but
    « Replace » starts from what it shows."""
    shops = _Noted("shops", "old")
    targets, counts = _target_counts(monkeypatch, {"places": _Noted("places"), "shops": shops}, way=way,
                                     _found={"shops": types.SimpleNamespace(count=33, ids={1, 2}, everywhere=33)})
    importlib.import_module(f"{_PKG}.adapters.qgis.result_notes").note_result(shops, "old", "set before")
    assert targets.TargetCounts.figures(counts) == {"shops": f"{about}33 matching"}
    assert targets.TargetCounts.total(counts) == f"{about}33 matching"
    assert counts.reasons() == ({"shops": "set before"} if about else {})


def test_a_layer_that_holds_an_approximate_filter_is_counted_about(monkeypatch):
    """After Filter: « ≈ 33 shown » and « ≈ 33 kept », as long as the layer holds that filter."""
    targets = importlib.import_module(f"{_PKG}.ui.controllers.target_counts")
    feature_count = importlib.import_module(f"{_PKG}.adapters.qgis.feature_count")
    probe = importlib.import_module(f"{_PKG}.adapters.qgis.source_capability_probe")
    notes = importlib.import_module(f"{_PKG}.adapters.qgis.result_notes")
    monkeypatch.setattr(probe, "feature_count_or_none", lambda layer: 33)
    monkeypatch.setattr(feature_count, "exact_feature_count", lambda layer, budget=None, again=True: 33)
    layer = _Noted("shops", "new")
    shown = targets.ShownCounts()
    assert not isinstance(shown.of([layer])["shops"], feature_count.Estimate)
    notes.note_result(layer, "new", "short")
    assert isinstance(shown.of(iter([layer]))["shops"], feature_count.Estimate) and shown.of([layer]) == {"shops": 33}
    layer.subset = "another"
    assert not isinstance(shown.of([layer])["shops"], feature_count.Estimate)


def test_why_the_total_is_about_is_said_once(monkeypatch):
    notes = importlib.import_module(f"{_PKG}.adapters.qgis.result_notes")
    layers = {name: _Noted(name, "filter of " + name) for name in ("places", "shops", "roads", "parks", "zones")}
    state = types.SimpleNamespace(pending=True)
    targets, counts = _target_counts(
        monkeypatch, layers, _about="short", pending=lambda: state.pending,
        _found={name: types.SimpleNamespace(count=1) for name in ("shops", "roads")})
    notes.note_result(layers["parks"], "filter of parks", "set before")
    assert counts.reasons() == {"shops": "short", "roads": "short", "parks": "set before"}
    assert targets.TargetCounts.why(counts) == "short"
    notes.note_result(layers["roads"], "filter of roads", "read in part\nshort")
    counts._said_for = "places", "refine"
    assert counts.reasons()["roads"] == "short\nread in part"  # that of the question, then that of its filter, each once
    state.pending = False  # filtered: what is noted of each filter
    assert counts.reasons() == {"roads": "read in part\nshort", "parks": "set before"}
    assert targets.TargetCounts.why(counts) == "read in part\nshort"


def test_the_band_of_exporting_says_why_a_count_is_about(monkeypatch):
    """2026-12-28: « ≈ » was written there too, without its reason."""
    core = types.SimpleNamespace(QgsVectorLayer=_Noted, QgsProject=None)
    monkeypatch.setitem(sys.modules, "qgis.core", core)
    notes = importlib.import_module(f"{_PKG}.adapters.qgis.result_notes")
    layers = {name: _Noted(name, "filter of " + name) for name in ("shops", "roads")}
    core.QgsProject = types.SimpleNamespace(instance=lambda: types.SimpleNamespace(mapLayer=layers.get))
    dock = types.SimpleNamespace(
        _fm_native=types.SimpleNamespace(shown=types.SimpleNamespace(of=lambda given: {one.id(): 3 for one in given})),
        **{export_band.LAYERS: types.SimpleNamespace(
            _items=lambda: [types.SimpleNamespace(name=name, checkState=lambda: Qt.CheckState.Checked) for name in layers],
            _item_layer_id=lambda item: item.name)})
    band = export_band.ExportBand(dock, None)
    band._read()
    said = band.label.full_text()
    assert band.label.toolTip() == said and "shops" in said and "roads" in said
    for name in layers:
        notes.note_result(layers[name], "filter of " + name, "short")
    band._read()
    assert band.label.toolTip() == f"{said}\nshort"  # once for both
    band.deleteLater()


def test_each_word_of_the_segments_has_its_room():
    """Four equal parts cut « Remplacer » in a dock of 325 px."""
    words = ("Remplacer", "Affiner", "Ajouter", "Exclure")
    box = segments.Segments([(word, word, "") for word in words])
    buttons = [box.button(word) for word in words]
    bold = QtGui.QFont(buttons[0].font())
    bold.setWeight(QtGui.QFont.Weight.DemiBold)
    needed = [QtGui.QFontMetrics(bold).horizontalAdvance(word) for word in words]
    box.resize(sum(needed) + 4 * segments.AROUND + 10, 30)  # its margins and the gaps
    box.show()
    _APP.processEvents()
    assert [button.text() for button in buttons] == list(words)
    assert all(button.width() >= width for button, width in zip(buttons, needed))
    assert buttons[0].width() > buttons[1].width()
    box.resize(sum(needed) // 2, 30)
    _APP.processEvents()
    assert buttons[0].text() != "Remplacer" and buttons[0].accessibleName() == "Remplacer"
    box.resize(600, 30)
    _APP.processEvents()
    assert buttons[0].text() == "Remplacer"
    box.hide()


def test_short_of_room_the_segments_tighten_then_cut_the_longest_word_only():
    """At 306 px under QGIS 4.4 the four words of FILTERING in French were cut alike: « Rempla… Affi… Ajou… Excl… »."""
    words = ("Remplacer", "Affiner", "Ajouter", "Exclure")
    box = segments.Segments([(word, word, "") for word in words])
    buttons = [box.button(word) for word in words]
    bold = QtGui.QFont(buttons[0].font())
    bold.setWeight(QtGui.QFont.Weight.DemiBold)
    needed = [QtGui.QFontMetrics(bold).horizontalAdvance(word) for word in words]
    box.resize(sum(needed) + 4 * segments.TIGHT + 10, 30)  # no room for AROUND, enough for TIGHT
    box.show()
    _APP.processEvents()
    assert [button.text() for button in buttons] == list(words), "tighter, all whole"
    box.resize(sum(needed) + 4 * segments.TIGHT + 10 - (needed[0] - needed[1]) // 2, 30)
    _APP.processEvents()
    assert buttons[0].text() != "Remplacer" and buttons[0].text().endswith("…")
    assert [button.text() for button in buttons[1:]] == list(words[1:]), "the short ones whole"
    assert segments._shares([10, 20, 50], 60) == [10, 20, 30] and segments._shares([30, 30], 40) == [20, 20]
    assert segments._shares([10, 20], 50) == [20, 30]
    box.hide()


def test_segments_say_what_the_user_chose_and_not_what_the_dock_set():
    heard = []
    box = segments.Segments((("one", "One", ""), ("two", "Two", "")))
    box.chosen.connect(heard.append)
    box.set_current("two")
    assert box.current() == "two" and heard == []
    box.button("one").click()
    assert box.current() == "one" and heard == ["one"]
    box.set_current("")  # two sides combined in two ways: no word says it
    assert box.current() == ""
    box.set_order(["two", "one"])
    assert box.keys() == ["two", "one"]


# --- what FILTERING and EXPORTING say and lend -----------------------------------------------------------------------

def test_the_band_of_exporting_names_the_layers_and_their_features():
    assert export_band.words([]) == "No layer to export"
    estimate = type("Estimate", (int,), {"estimated": True})  # feature_count.Estimate: what PostgreSQL estimates
    assert export_band.words([("Zones", estimate(1200))]).startswith("To export: ≈\u00a01")
    assert export_band.words([("Arbres", 1500), ("Pente", None)]).endswith("Arbres, Pente")
    assert "1\u202f500" in export_band.words([("Arbres", 1500)]) or "1 500" in export_band.words([("Arbres", 1500)])


def test_the_band_of_exporting_tells_when_there_is_nothing_to_export():
    band = export_band.ExportBand(types.SimpleNamespace(), None)
    heard, layers = [], [("Arbres", 3)]
    band.emptied.connect(heard.append)
    band._layers = lambda: list(layers)
    band._read()
    assert heard == [] and not band.empty
    layers.clear()
    band._read()
    band._read()
    assert heard == [True] and band.empty
    layers.append(("Arbres", 3))
    band._read()
    assert heard == [True, False] and not band.empty


@pytest.fixture
def form():
    window = QtWidgets.QWidget()
    row = QtWidgets.QHBoxLayout(window)
    key, field, other = QtWidgets.QPushButton(window), QtWidgets.QSpinBox(window), QtWidgets.QLabel("m", window)
    key.setCheckable(True)
    for widget in (key, field, other):
        row.addWidget(widget)
    key.toggled.connect(field.setEnabled)  # as the dock does
    field.setEnabled(False)
    window.show()
    settled()
    yield window, row, key, field
    window.close()
    window.deleteLater()


def test_a_field_lent_goes_back_to_the_place_it_had(form):
    window, row, _key, field = form
    elsewhere = QtWidgets.QWidget(window)
    column = QtWidgets.QVBoxLayout(elsewhere)
    field.setMaximumWidth(90)
    loan = native_filtering.Loan()
    loan.take(field, column)
    field.setFixedWidth(40)
    assert column.indexOf(field) == 0 and row.indexOf(field) == -1 and bool(loan)
    loan.give_back()
    assert row.indexOf(field) == 1 and field.maximumWidth() == 90 and not loan


def test_a_live_field_turns_its_key_on_with_its_first_use(form):
    _window, _row, key, field = form
    live = native_filtering.LiveFields(key, [field])
    live.set_on(True)
    assert field.isEnabled() and not key.isChecked()
    QtTest.QTest.keyClick(field, Qt.Key.Key_Tab)  # going through it is no use of it
    assert not key.isChecked()
    QtTest.QTest.keyClick(field, Qt.Key.Key_Up)
    assert key.isChecked() and field.value() == 1
    key.setChecked(False)
    settled()
    assert field.isEnabled()  # greyed by the dock with its key, and live again
    live.set_on(False)
    assert not field.isEnabled()


# --- the rows of FILTERING lent to a band (NativeDuo.lent_rows); in QGIS: check_first_launch.py ----------------------

def _duo_of_rows(holder=None, cards=True, joined=True, strip=None, moved=()):
    """What ``lent_rows`` reads: who holds the fields of the relation and of the distance, the band of EXPLORING
    (None: not built yet, as in a project without a layer), the rows the project shows in another panel."""
    synced = []
    duo = types.SimpleNamespace(
        filtering=types.SimpleNamespace(holder=lambda: duo.holder), holder=holder, cards=cards, joined=joined,
        extras=lambda: types.SimpleNamespace(_strip=duo.strip), strip=strip, _moved=lambda row: row in duo.moved,
        moved=moved, _lent_placed=(), _synced=False, synced=synced,
        _editor=lambda: types.SimpleNamespace(sync=lambda: synced.append(duo.lent_rows())))
    duo._band_to_come = lambda: native_duo.NativeDuo._band_to_come(duo)
    duo.lent_rows = lambda: native_duo.NativeDuo.lent_rows(duo)
    return duo


@pytest.mark.parametrize("state, lent", [
    ({}, True),  # no layer yet: the band comes with the first one, its two rows do not stand alone under the cards
    ({"strip": object(), "holder": object()}, True),  # the band has their fields
    ({"strip": object()}, False),  # a band that gave them back
    ({"joined": False}, False),  # the rows of FILTERING edited, or the sections apart: no band to come
    ({"cards": False}, False),  # the sections stacked, as in 5.1.1
    ({"moved": ("filtering.buffer",)}, False)])  # the project shows one of them in another panel
def test_the_rows_of_the_band_are_lent_to_the_band_to_come_as_well(state, lent):
    duo = _duo_of_rows(**state)
    assert native_duo.NativeDuo.lent_rows(duo) == (native_duo.BAND_ROWS if lent else ())
    duo.filtering = None  # FILTERING not built
    assert native_duo.NativeDuo.lent_rows(duo) == ()


def test_the_rows_are_placed_again_when_what_is_lent_changes_with_nothing_else():
    """The band to come is awaited no longer (the rows of FILTERING edited in a project without a layer, the row of
    the source layer shown in another panel): nothing else asked the editor to place the rows, and the relation and
    the distance stayed out of sight (review of 2026-12-23)."""
    duo = _duo_of_rows()
    native_duo.NativeDuo._place_lent(duo)
    assert duo.synced == [native_duo.BAND_ROWS] and duo._lent_placed == native_duo.BAND_ROWS
    native_duo.NativeDuo._place_lent(duo)
    assert len(duo.synced) == 1  # the same rows: nothing to place

    duo.joined = False  # the rows of FILTERING are edited
    native_duo.NativeDuo._place_lent(duo)
    assert duo.synced == [native_duo.BAND_ROWS, ()]

    duo.joined, duo._synced = True, True  # back, in a refresh that placed the rows already
    native_duo.NativeDuo._place_lent(duo)
    assert len(duo.synced) == 2 and duo._lent_placed == native_duo.BAND_ROWS


# --- whose choice is on the map (NativeDuo.selects); in QGIS: check_native_duo.py -----------------------------------

@pytest.mark.parametrize("tabs, used, panel, in_view, selects", [
    (False, False, True, True, True),  # the rails, the headers stacked: « Select » selects, as in 5.1.1
    (True, False, False, True, False),  # a feature the list fell back on when the project opened: nobody's choice
    (True, True, False, True, True), (True, True, False, False, True),
    (True, False, True, True, False),  # a panel of widgets filtered: EXPLORING read its lists again
    (True, True, True, True, True),  # beside a panel in a window of its own
    (True, True, True, False, False)])  # EXPLORING gave its place to the panel
def test_exploring_selects_what_the_user_chose_there(tabs, used, panel, in_view, selects):
    group = types.SimpleNamespace(isVisible=lambda: in_view)
    duo = types.SimpleNamespace(
        _sections=types.SimpleNamespace(_has_tabs=lambda: tabs), _chosen_here=used,
        _dock=types.SimpleNamespace(_fm_modules=types.SimpleNamespace(shown=lambda: panel)),
        choice=types.SimpleNamespace(group=lambda _key: group, current=lambda: "single_selection"))
    assert native_duo.NativeDuo.selects(duo) is selects


class _Layer(QtCore.QObject):
    selectionChanged = QtCore.pyqtSignal()

    def __init__(self, *ids):
        super().__init__()
        self.ids, self.drawn, self.heard = set(ids), 0, []
        self.selectionChanged.connect(lambda: self.heard.append(1))

    def selectedFeatureIds(self):  # noqa: N802 - QGIS name
        return list(self.ids)

    def removeSelection(self):  # noqa: N802 - QGIS name
        self.ids = set()
        self.selectionChanged.emit()

    def select(self, ids):
        self.ids |= set(ids)
        self.selectionChanged.emit()

    def triggerRepaint(self):  # noqa: N802 - QGIS name
        self.drawn += 1


@pytest.mark.parametrize("before, wanted, drawn", [((), (2, 1), 1), ((1,), (2,), 1), ((2, 1), (1, 2), 0), ((3,), (), 1)])
def test_a_selection_of_exploring_is_drawn_and_not_announced(before, wanted, drawn):
    layer = _Layer(*before)
    modes.select_quietly(layer, wanted)
    assert layer.ids == set(wanted) and layer.drawn == drawn and layer.heard == []


def test_what_filter_would_leave_is_said_for_each_layer():
    card = QtWidgets.QWidget()  # never shown: the lines must not open a window of their own
    outcomes = native_filtering.Outcomes(card)
    assert outcomes.isHidden()
    outcomes.show_lines([("Quartiers", 6, 1), ("Arbres", 12345, 12)])
    assert outcomes.said() == [("Quartiers", "6 → 1"), ("Arbres", "12 345 → 12")] and not outcomes.isHidden()
    many = [(f"Couche {rank}", 10, rank) for rank in range(6)]
    outcomes.show_lines(many)
    assert [name for name, _figure in outcomes.said()] == ["Couche 0", "Couche 1", "Couche 2"]
    assert not outcomes.more.isHidden() and outcomes.more.toolTip().splitlines() == [
        "Couche 3: 10 → 3", "Couche 4: 10 → 4", "Couche 5: 10 → 5"]
    outcomes.show_lines(many[:4])  # as many as there is room for: nothing is left to count
    assert len(outcomes.said()) == 4 and outcomes.more.isHidden()
    outcomes.show_lines([])
    assert outcomes.isHidden() and outcomes.said() == []


def test_what_postgresql_estimates_is_said_so_in_the_layers_to_filter(monkeypatch):
    """The ``reltuples`` of a table without a filter (``feature_count.Estimate``): « ≈ 1 200 → 12 », « ≈ 1 212 kept »
    (23/12/2026). What the choice keeps, counted, is not."""
    estimate = importlib.import_module(f"{_PKG}.adapters.qgis.feature_count").Estimate
    assert native_filtering.number(estimate(1200)) == "≈\u00a01\u202f200" and native_filtering.number(1200) == "1\u202f200"
    card = QtWidgets.QWidget()  # kept: the lines are its children
    outcomes = native_filtering.Outcomes(card)
    outcomes.show_lines([("Zones", estimate(1200), 12), ("Arbres", estimate(1200), estimate(1188))])
    assert outcomes.said() == [("Zones", "≈\u00a01\u202f200 → 12"), ("Arbres", "≈\u00a01\u202f200 → ≈\u00a01\u202f188")]
    targets = importlib.import_module(f"{_PKG}.ui.controllers.target_counts")
    monkeypatch.setattr(targets, "_tr", lambda text: text)
    layers = {"a": types.SimpleNamespace(id=lambda: "a"), "b": types.SimpleNamespace(id=lambda: "b")}
    monkeypatch.setattr(targets, "QgsProject", types.SimpleNamespace(
        instance=lambda: types.SimpleNamespace(mapLayer=layers.get)))
    for shown, said in (({"a": estimate(1200), "b": 12}, "≈\u00a01\u202f212 kept"), ({"a": 1200, "b": 12}, "1\u202f212 kept")):
        counts = types.SimpleNamespace(_key="k", _found={key: types.SimpleNamespace(count=1) for key in layers}, pending=lambda: False,
                                       _native=types.SimpleNamespace(shown=types.SimpleNamespace(
                                           of=lambda found, shown=shown: {layer.id(): shown[layer.id()] for layer in found})))
        assert targets.TargetCounts.total(counts) == said


def test_a_layer_to_filter_without_a_number_is_counted_once_more_a_while_later(monkeypatch):
    """A table counted on a cold disk ran out of its budget: the layers to filter asked nothing more in that state of the
    layer, so it stayed without a number for the whole session (review of the retry of ``_whole_table``). Asked once more
    ``RETRY_AFTER`` seconds later, then no more; a layer QGIS does not count is not asked again."""
    targets = importlib.import_module(f"{_PKG}.ui.controllers.target_counts")
    feature_count = importlib.import_module(f"{_PKG}.adapters.qgis.feature_count")
    probe = importlib.import_module(f"{_PKG}.adapters.qgis.source_capability_probe")
    asked, answers, now = [], {"big": [None, 150_000], "far": [None, None]}, [100.0]
    monkeypatch.setattr(targets.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(probe, "feature_count_or_none", lambda layer: None if layer.id() == "wfs" else 150_000)
    monkeypatch.setattr(feature_count, "exact_feature_count",
                        lambda layer, budget=None, again=True: asked.append(layer.id()) or answers[layer.id()].pop(0))

    def layer(name):
        return types.SimpleNamespace(id=lambda: name, source=lambda: name + ".gpkg", isModified=lambda: False)
    layers = [layer("big"), layer("far"), layer("wfs")]
    shown = targets.ShownCounts()
    assert shown.of(layers) == {"big": None, "far": None, "wfs": None} and asked == ["big", "far"]
    now[0] += feature_count.RETRY_AFTER - 1
    assert shown.of(layers)["big"] is None and asked == ["big", "far"]  # not yet
    now[0] += 1
    assert shown.of(layers) == {"big": 150_000, "far": None, "wfs": None} and asked == ["big", "far"] * 2
    now[0] += 10 * feature_count.RETRY_AFTER
    assert shown.of(layers)["big"] == 150_000 and asked == ["big", "far"] * 2  # once only


def test_the_layers_to_filter_are_read_where_what_they_look_into_lives(monkeypatch):
    """2026-12-28: a target, or its copy without its filter, whose query looks into a memory layer: its source goes
    through ``main_thread_reads.worker_source``."""
    targets = importlib.import_module(f"{_PKG}.ui.controllers.target_counts")
    refusal = importlib.import_module(f"{_PKG}.adapters.backends.source_refusal")
    copy, layer = types.SimpleNamespace(), types.SimpleNamespace(
        id=lambda: "a", source=lambda: "a.gpkg", subsetString=lambda: "x > 1", providerType=lambda: "ogr", crs=lambda: "crs")
    monkeypatch.setattr(refusal, "unfiltered_copy", lambda _layer: copy)
    monkeypatch.setattr(targets, "QgsVectorLayerFeatureSource", lambda one: ("source", one))
    monkeypatch.setattr(targets, "QgsProject", types.SimpleNamespace(
        instance=lambda: types.SimpleNamespace(transformContext=lambda: None)))
    monkeypatch.setattr(targets, "worker_source", lambda source, one: (source, "for a worker", one))
    crs = importlib.import_module(f"{_PKG}.core.geometry.crs_utils")
    monkeypatch.setattr(crs, "is_metric_crs", lambda _crs: True)
    counts = types.SimpleNamespace(_bare={}, _dock=types.SimpleNamespace(
        **{targets.TARGETS: types.SimpleNamespace(centroid_layer_ids=lambda: [])}))
    counts._unfiltered = lambda one: targets.TargetCounts._unfiltered(counts, one)
    source = types.SimpleNamespace(crs=lambda: "crs", geometryType=lambda: 0)
    snapshots, _place = targets.TargetCounts._snapshots(counts, source, [layer], types.SimpleNamespace(distance=0))
    assert [(one.shown, one.whole) for one in snapshots] == [
        ((("source", layer), "for a worker", layer), (("source", copy), "for a worker", copy))]


def test_a_table_whose_server_did_not_answer_is_asked_until_it_does(monkeypatch):
    """PostgreSQL out of reach for longer than a minute: « ≈ 195 » was not said again for the whole session (second
    review of 25/12/2026). A table that has no number is asked once more only, as a table read on a cold disk."""
    targets = importlib.import_module(f"{_PKG}.ui.controllers.target_counts")
    feature_count = importlib.import_module(f"{_PKG}.adapters.qgis.feature_count")
    probe = importlib.import_module(f"{_PKG}.adapters.qgis.source_capability_probe")
    now, server, asked = [1000.0], types.SimpleNamespace(silent=True, number=195), []
    monkeypatch.setattr(targets, "time", types.SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(probe, "feature_count_or_none", lambda layer: 195)
    monkeypatch.setattr(feature_count, "edited_state", lambda layer: False)
    monkeypatch.setattr(feature_count, "may_be_view", lambda layer: server.silent)
    monkeypatch.setattr(feature_count, "exact_feature_count", lambda layer, budget=None, again=True: asked.append(1) or (
        None if server.silent else server.number))
    layer = types.SimpleNamespace(id=lambda: "a", source=lambda: "dbname=wyre", isModified=lambda: False)
    shown = targets.ShownCounts()
    for look in range(1, 6):
        assert [shown.of([layer])["a"] for _twice in range(2)] == [None, None] and len(asked) == look
        now[0] += feature_count.RETRY_AFTER
    server.silent = False
    assert shown.of([layer])["a"] == 195 and len(asked) == 6
    server.number, layer.source = None, lambda: "dbname=wyre table=new"  # never analysed: it answers, with no number
    for _look in range(5):
        assert shown.of([layer])["a"] is None
        now[0] += feature_count.RETRY_AFTER
    assert len(asked) == 8


def test_a_layer_edited_again_after_a_save_is_counted_again(monkeypatch):
    """Saved then edited again between two looks, with the same count of QGIS: its file keeps other features under its
    filter, so the number of before is not said (review of 24/12/2026)."""
    targets = importlib.import_module(f"{_PKG}.ui.controllers.target_counts")
    feature_count = importlib.import_module(f"{_PKG}.adapters.qgis.feature_count")
    probe = importlib.import_module(f"{_PKG}.adapters.qgis.source_capability_probe")
    file, reads = types.SimpleNamespace(state=("file", 1), kept=42), []
    monkeypatch.setattr(probe, "feature_count_or_none", lambda layer: 930)
    monkeypatch.setattr(feature_count, "edited_state", lambda layer: file.state)
    monkeypatch.setattr(feature_count, "exact_feature_count", lambda layer, budget=None, again=True: reads.append(1) or file.kept)
    layer = types.SimpleNamespace(id=lambda: "a", source=lambda: "a.gpkg", isModified=lambda: True)
    shown = targets.ShownCounts()
    assert [shown.of([layer])["a"] for _look in range(2)] == [42, 42] and len(reads) == 1
    file.state, file.kept = ("file", 2), 41
    assert [shown.of([layer])["a"] for _look in range(2)] == [41, 41] and len(reads) == 2


def test_a_layer_with_more_features_deleted_than_its_filter_keeps_is_counted(monkeypatch):
    """QGIS takes off the ones the filter hides too, and says -93: the layer had no number (review of the follow-ups of
    #190). One whose provider does not know (-1) is not asked."""
    targets = importlib.import_module(f"{_PKG}.ui.controllers.target_counts")
    feature_count = importlib.import_module(f"{_PKG}.adapters.qgis.feature_count")
    probe = importlib.import_module(f"{_PKG}.adapters.qgis.source_capability_probe")
    edited = types.SimpleNamespace(state=("file", frozenset(range(100))))
    monkeypatch.setattr(probe, "feature_count_or_none", lambda layer: -93)
    monkeypatch.setattr(feature_count, "edited_state", lambda layer: edited.state)
    monkeypatch.setattr(feature_count, "exact_feature_count", lambda layer, budget=None, again=True: 7)
    layer = types.SimpleNamespace(id=lambda: "a", source=lambda: "a.gpkg", isModified=lambda: True)
    assert targets.ShownCounts().of([layer]) == {"a": 7}
    edited.state = False
    assert targets.ShownCounts().of([layer]) == {"a": None}


def test_a_word_says_what_it_does_to_the_filter_there_is():
    phrase = native_filtering.FilteringCards.phrase
    assert phrase("refine", filtered=False) == phrase("replace", filtered=False) != phrase("replace")
    assert phrase("exclude", filtered=False) != phrase("refine", filtered=False)
    assert phrase("add", offers=True) != phrase("add")
    assert "two ways" in phrase("") and phrase("", filtered=False) == phrase("")


# --- the look of the band of the duo and its link (chosen by the user on 18/12/2026); in QGIS: check_native_duo.py ---

@pytest.mark.parametrize("kept, pending, chosen, filtered, state", [
    (True, False, True, True, "kept"),  # Filter filtered by the choice of now
    (False, True, False, False, "chosen"),  # the whole layer, the layers to filter counted: it waits for Filter
    (False, False, True, True, "chosen"),  # another choice over the filter of before: it waits
    (False, False, True, False, "chosen"),  # a source that is not counted (a service): chosen all the same
    (False, False, False, True, "kept"),  # nothing chosen, a layer filtered by something else: said, with Unfilter
    (False, False, False, False, "rest")])
def test_the_band_of_the_duo_looks_as_the_band_of_the_panels(kept, pending, chosen, filtered, state):
    duo = types.SimpleNamespace(counts=types.SimpleNamespace(pending=lambda: pending), _settle=lambda: None,
                                kept=lambda choice, alone=False: kept and choice == "now")
    assert native_duo.NativeDuo.state(duo, "now", chosen, filtered) == state


def test_kept_while_the_layers_hold_the_filters_filter_left_for_the_choice():
    """Not after Unfilter, Undo nor a filter set by something else; again after Redo; never for another choice."""
    filters = {"Q": "", "P": ""}
    dock = types.SimpleNamespace(_filtering_in_progress=False)
    duo = types.SimpleNamespace(_made={}, _launched=None, _dock=dock, _origin={}, _launched_in=("", ()),
                                _filters=lambda ids: {layer_id: filters.get(layer_id) for layer_id in ids})

    def kept(choice):
        return native_duo.NativeDuo.kept(duo, choice)
    choice = ("Q", "single_selection", ("Centre",), "", "replace", None, ("P",))
    duo._launched = (choice, dict(filters), False)  # Filter clicked
    dock._filtering_in_progress = True
    native_duo.NativeDuo._settle(duo)
    assert duo._launched == (choice, {"Q": "", "P": ""}, True), "the task is seen running"
    filters.update(Q='"id" = 1', P='"fid" IN (3)')
    dock._filtering_in_progress = False
    native_duo.NativeDuo._settle(duo)
    assert duo._launched is None and kept(choice)
    assert not kept(("Q", "single_selection", ("Port",), "", "replace", None, ("P",))), "another choice waits"
    assert not kept(None)
    filters["Q"] = '"id" = 2'  # the agent filters the source
    assert not kept(choice)
    filters["Q"] = '"id" = 1'  # Redo
    assert kept(choice)
    filters.update(Q="", P="")  # Unfilter
    assert not kept(choice)
    duo._launched = (choice, dict(filters), False)  # refused: never running, nothing changed
    native_duo.NativeDuo._settle(duo)
    assert duo._launched is None and duo._made["Q"][1:] == ({"Q": '"id" = 1', "P": '"fid" IN (3)'}, ("Q", "P"))
    filters.update(Q='"id" = 1', P='"fid" IN (3)')
    duo._launched = (choice, dict(filters), True)  # the same choice filtered again: the filters are the same
    native_duo.NativeDuo._settle(duo)
    assert duo._made["Q"][2] == ("Q", "P"), "what Filter set the time before is still its own"
    filters.update(Q="", P='"type" = 3')  # the user filters P in QGIS, then Filter is refused on it
    duo._launched = (choice, dict(filters), False)
    filters.update(Q='"id" = 1')
    native_duo.NativeDuo._settle(duo)
    assert duo._made["Q"][1:] == ({"Q": '"id" = 1', "P": '"type" = 3'}, ("Q",)), "P holds a filter Filter did not set"
    filters.update(Q="", P="")
    duo._launched = (choice, dict(filters), False)  # over before the band looked
    filters.update(Q='"id" = 1')
    native_duo.NativeDuo._settle(duo)
    assert kept(choice) and duo._made["Q"][1] == {"Q": '"id" = 1', "P": ""}


def _panel_duo(filters, said, busy=lambda: False):
    """A duo that knows the filters of its layers and what the panels choose, with the menu that gives back."""
    asked = []
    menu = types.SimpleNamespace(give_back=lambda back: asked.append(back) or list(back), busy=busy)
    dock = types.SimpleNamespace(_filtering_in_progress=False, _unfilter_menu=menu)
    duo = types.SimpleNamespace(_made={}, _launched=None, _dock=dock, _origin={}, _launched_in=("", ()), asked=asked,
                                _cut={}, _filters=lambda ids: {layer_id: filters.get(layer_id) for layer_id in ids},
                                _features_only=lambda asked: "raster" not in asked,
                                _still=lambda host, source, words: said.get(host) == words,
                                _edited=lambda layer_ids: "edited" in layer_ids)
    for name in ("_settle", "_traces", "_added", "made_by", "left_by", "taken_back", "give_back"):
        setattr(duo, name, functools.partial(getattr(native_duo.NativeDuo, name), duo))

    def filtered(choice, host="module_m1", seen=False, **left):
        asked_of = (choice[0], *choice[-1])
        duo._launched = (choice, {layer_id: filters.get(layer_id) for layer_id in asked_of}, seen)
        duo._launched_in = (host, said.get(host, ())) if host and duo._features_only(asked_of) else ("", ())
        filters.update(left)
        duo._settle()
    duo.filtered = filtered
    return duo


SCHOOL, COLLEGE = (("module_m1", "w1", "école"),), (("module_m1", "w1", "collège"),)


def test_a_panel_reads_its_layer_without_what_filter_added_for_its_choice_and_gives_it_back():
    """Decided by the user on 20/12/2026 (« Toutes ses barres »): after Filter, the chart of the panel above
    FILTERING keeps all its bars, to choose another one without unfiltering. The panel reads its layer without the
    conditions Filter added for its choice, and a choice that changes takes that filter back first."""
    filters, said = {"Q": '"open" = 1', "P": "", "R": '"kind" = 2'}, {"module_m1": SCHOOL}
    duo = _panel_duo(filters, said)
    choice = ("Q", "multiple_selection", (3, 5), "", "and", "Intersect", ("P", "R"))
    duo.filtered(choice, Q='"open" = 1 AND "fid" IN (3, 5)', P='"g" = 1', R='"kind" = 2 AND "g" = 1')
    assert duo.left_by("module_m1") == {"Q": ('"fid" IN (3, 5)',)}
    assert duo.left_by("module_m2") == {} and duo.left_by("") == {}, "chosen in another panel, or in EXPLORING"
    assert duo.made_by(["module_m9", "module_m1"]) == {"Q": "module_m1"} and duo.made_by(["module_m2"]) == {}
    # The same choice filtered again, with another distance: what it added the first time is still what it added
    duo.filtered(choice, P='"g" = 2', R='"kind" = 2 AND "g" = 1 AND "g" = 2')
    assert duo.left_by("module_m1") == {"Q": ('"fid" IN (3, 5)',)}
    # The panel chooses something else (Undo of the filter taken back, « Clear », a selection on the map): its chart
    # would put forward a choice the map is not filtered by. Read as filtered; the filter is still the one it made
    said["module_m1"] = COLLEGE
    assert duo.left_by("module_m1") == {} and duo.made_by(["module_m1"]) == {"Q": "module_m1"}
    said["module_m1"] = ()
    assert duo.left_by("module_m1") == {}
    said["module_m1"] = SCHOOL
    assert duo.taken_back(["module_m2"], ["Q"]) == {} and duo.taken_back(["module_m1"], ["P"]) == {}
    filters["P"] = '"mine" = 1'  # filtered by something else since: not given back
    back = duo.taken_back(["module_m1"], ["Q"])
    assert back == {"Q": '"open" = 1', "R": '"kind" = 2'}, "the filter each held before the first Filter"
    assert duo.give_back(back) == ["Q", "R"] and duo.asked == [back]
    filters["Q"] = '"open" = 1'  # given back, Unfilter, Undo, the agent: the panel reads the layer as it is
    assert duo.left_by("module_m1") == {} and duo.made_by(["module_m1"]) == {}
    assert duo.taken_back(["module_m1"], ["Q"]) == {} and duo.give_back({}) == [] and len(duo.asked) == 1
    filters["Q"] = '"open" = 1 AND "fid" IN (3, 5)'  # Redo
    assert duo.left_by("module_m1") == {"Q": ('"fid" IN (3, 5)',)}


def test_the_filter_of_a_panel_is_read_as_soon_as_its_layer_holds_it():
    """Seen in the headless scene of 20/12/2026: the panels read their layer when its filter changes, and the dock
    says its task running a moment longer. The chart was read with one bar, and nothing read it again."""
    filters, said, busy = {"Q": "", "P": ""}, {"module_m1": SCHOOL}, [True]
    duo = _panel_duo(filters, said, busy=lambda: busy[0])
    duo._launched = (("Q", "multiple_selection", (3,), "", "replace", "Intersect", ("P",)), dict(filters), False)
    duo._launched_in = ("module_m1", SCHOOL)
    duo._dock._filtering_in_progress = True
    duo._settle()
    assert duo.left_by("module_m1") == {} and duo.made_by(["module_m1"]) == {}, "nothing filtered yet"
    filters.update(Q='"fid" IN (3)', P='"g" = 1')
    assert duo.left_by("module_m1") == {"Q": ('"fid" IN (3)',)} and duo._made == {}
    assert duo.made_by(["module_m1"]) == {"Q": "module_m1"}
    assert duo.taken_back(["module_m1"], ["Q"]) == {} and duo._launched is not None, "not while its task runs"
    busy[0] = False  # the task is over, the dock still holds its flag: another bar is clicked at once
    assert duo.taken_back(["module_m1"], ["Q"]) == {"Q": "", "P": ""}
    assert duo._launched is None and duo._made["Q"][2] == ("Q", "P")
    assert duo.left_by("module_m1") == {"Q": ('"fid" IN (3)',)}


def test_what_filter_took_away_or_filtered_with_a_raster_is_read_as_it_is_filtered():
    """Review of 20/12/2026. « AND NOT »: what is chosen is what the map hides, the chart would put it forward
    among all its bars. A raster or a point cloud filtered with the layer: its filter is not given back as the one
    of a layer of features is. Chosen in EXPLORING: the panel made nothing of it."""
    filters, said = {"Q": '"open" = 1', "P": "", "raster": ""}, {"module_m1": SCHOOL}
    duo = _panel_duo(filters, said)
    duo.filtered(("Q", "multiple_selection", (3,), "", "and not", "Intersect", ("P",)),
                 Q='"open" = 1 AND NOT "fid" IN (3)', P='"g" = 1')
    assert duo.left_by("module_m1") == {} and duo.made_by(["module_m1"]) == {}
    assert duo.taken_back(["module_m1"], ["Q"]) == {}
    filters.update(Q='"open" = 1', P="")
    duo.filtered(("Q", "multiple_selection", (3,), "", "and", "Intersect", ("raster",)),
                 Q='"open" = 1 AND "fid" IN (3)', raster="clipped")
    assert duo._origin == {} and duo.left_by("module_m1") == {}
    filters.update(Q='"open" = 1', raster="")
    choice = ("Q", "multiple_selection", (3,), "", "and", "Intersect", ("P",))
    duo.filtered(choice, Q='"open" = 1 AND "fid" IN (3)', P='"g" = 1')
    assert duo.left_by("module_m1") == {"Q": ('"fid" IN (3)',)}
    # Filter seen running, cancelled: nothing changed, what the panel made before still holds
    duo.filtered(("Q", "multiple_selection", (9,), "", "and", "Intersect", ("P",)), host="", seen=True)
    assert duo.left_by("module_m1") == {"Q": ('"fid" IN (3)',)} and duo.made_by(["module_m1"]) == {"Q": "module_m1"}
    filters.update(Q='"open" = 1', P="")
    duo.filtered(choice, host="", Q='"open" = 1 AND "fid" IN (3)', P='"g" = 1')  # the same, chosen in EXPLORING
    assert duo._origin == {} and duo.left_by("module_m1") == {} and duo.made_by(["module_m1"]) == {}


def test_a_layer_something_else_filtered_between_two_filters_keeps_what_it_was_given():
    """Review of 20/12/2026: the same choice filtered twice, the layer to filter given a filter by the user between
    the two. It was given back the filter of before the first time, and lost the one of the user."""
    filters, said = {"Q": "", "T": ""}, {"module_m1": SCHOOL}
    duo = _panel_duo(filters, said)
    choice = ("Q", "multiple_selection", (3,), "", "and", "Intersect", ("T",))
    duo.filtered(choice, Q='"fid" IN (3)', T='"g" = 1')
    filters["T"] = '"mine" = 1'
    duo.filtered(choice, T='"mine" = 1 AND "g" = 2')
    assert duo.taken_back(["module_m1"], ["Q"]) == {"Q": "", "T": '"mine" = 1'}
    # A layer being edited: QGIS would refuse its filter, the others would be given back alone
    filters.update(Q="", T="", edited="")
    duo.filtered(("Q", "multiple_selection", (3,), "", "and", "Intersect", ("edited",)), Q='"fid" IN (3)', edited='"g" = 1')
    assert duo.taken_back(["module_m1"], ["Q"]) == {} and duo.made_by(["module_m1"]) == {"Q": "module_m1"}



def test_what_filter_left_on_the_layers_to_filter_is_its_own_and_from_the_source_of_now():
    """Review of 20/12/2026: the band of a panel above FILTERING counted, and its link freed, any filter a layer to
    filter held (the user's in QGIS, another panel's, the agent's), and those left from another source layer."""
    filters = {"Q": "", "P": '"q" IN (1,2)', "R": '"q" IN (1,2)', "E": ""}
    made = ("Q", "multiple_selection", ("Centre",), "", "replace", "Intersect", ("P", "R", "E"))
    left_by_filter = {"Q": '"id" = 1', "P": '"q" IN (1,2)', "R": '"q" IN (1,2)', "E": ""}
    duo = types.SimpleNamespace(_dock=types.SimpleNamespace(current_layer=types.SimpleNamespace(id=lambda: "Q")),
                                _made={"Q": (made, left_by_filter, ("Q", "P", "R"))},
                                _filters=lambda ids: {layer_id: filters.get(layer_id) for layer_id in ids})
    left = native_duo.NativeDuo.left_filtered
    assert left(duo) == ["P", "R"], "the source freed alone: the layers to filter hold what Filter left, E nothing"
    filters["R"] = '"type" = 3'  # filtered in QGIS since: no longer what Filter left
    assert left(duo) == ["P"]
    filters["P"] = ""  # Unfilter
    assert left(duo) == []
    filters["P"] = '"q" IN (1,2)'  # Redo
    assert left(duo) == ["P"]
    duo._made["Q"] = (made, left_by_filter, ("Q", "P"))  # R held that filter before Filter: left as it was
    filters["R"] = '"q" IN (1,2)'
    assert left(duo) == ["P"], "the filter a layer had before is not one Filter left, though it reads the same"
    duo._dock.current_layer = types.SimpleNamespace(id=lambda: "S")  # another source: Filter left nothing from it
    assert left(duo) == []
    duo._dock.current_layer = None
    assert left(duo) == []


def test_a_distance_is_proposed_where_a_duo_proposes_one_and_never_asked_of_a_server(monkeypatch):
    """Review of 20/12/2026: the extent and the count of a layer of a server were read in the middle of the band, and
    polygons that touch nothing were proposed a distance no duo of « + » proposes."""
    asked = []
    stubs = {"adapters": {}, "adapters.modules": {}, "adapters.qgis": {},
             "adapters.modules.project_profile": dict(
                 layer_span=lambda layer: asked.append(layer.id()) or (1150.0, 1060.0)),
             "adapters.qgis.source_capability_probe": dict(counts_cheaply=lambda layer: layer.cheap,
                                                           is_remote_layer=lambda layer: layer.remote)}
    for name, content in stubs.items():
        module = types.ModuleType(f"{_PKG}.{name}")
        module.__path__ = []
        vars(module).update(content)
        monkeypatch.setitem(sys.modules, module.__name__, module)
    near_metres = importlib.import_module(_PKG + ".core.modules.ready_duos").near_metres

    def layer(name, kind=0, cheap=True, remote=False, spatial=True):
        return types.SimpleNamespace(id=lambda: name, source=lambda: name + ".gpkg", geometryType=lambda: kind,
                                     featureCount=lambda: 272, cheap=cheap, remote=remote, isSpatial=lambda: spatial)
    relation = types.SimpleNamespace(distance=0, predicates=["Intersect"])
    counts = types.SimpleNamespace(none=lambda: True)
    duo = types.SimpleNamespace(filtering=types.SimpleNamespace(relation=lambda: relation), counts=counts, _near={},
                                _dock=types.SimpleNamespace(current_layer=layer("points")))
    nearer = native_duo.NativeDuo.nearer
    expected = int(near_metres((1150.0, 1060.0), 272))  # the amenities of La Valette: 150 m
    assert expected == 150 and nearer(duo) == expected and nearer(duo) == expected
    assert asked == ["points"], "read once for a source"
    for other in (layer("polygons", kind=2), layer("served", remote=True), layer("slow", cheap=False),
                  layer("table", kind=4, spatial=False)):
        duo._dock.current_layer = other
        assert nearer(duo) is None, other.id()
    assert asked == ["points"], "neither the extent nor the count of those was read"
    duo._dock.current_layer = layer("lines", kind=1)  # roads, as points: seldom on what is beside them
    assert nearer(duo) == expected and asked == ["points", "lines"]
    duo._dock.current_layer = layer("points")
    counts.none = lambda: False  # something matches
    assert nearer(duo) is None
    counts.none = lambda: True
    relation.distance = 50  # a distance is set already
    assert nearer(duo) is None
    relation.distance, relation.predicates = 0, ["Disjoint"]  # a distance narrows it
    assert nearer(duo) is None


def test_clear_empties_the_list_of_several_features_or_the_one_feature_never_an_expression():
    calls = []
    picker = types.SimpleNamespace(setFeature=calls.append)
    choice = types.SimpleNamespace(_check_features=lambda on: calls.append(("several", on)),
                                   used=types.SimpleNamespace(emit=lambda: calls.append("used")))
    for group in ("multiple_selection", "single_selection", "custom_selection"):
        dock = types.SimpleNamespace(current_exploring_groupbox=group, **{native_duo.PICKER: picker})
        native_duo.NativeDuo.take_back(types.SimpleNamespace(_dock=dock, choice=choice))
    assert calls == [("several", False), "used", native_duo.FID_NULL], calls
    assert native_duo.TAKEN_BACK == ("single_selection", "multiple_selection")


def test_unfilter_frees_the_layers_the_band_says_filtered_in_one_step():
    asked = []
    duo = types.SimpleNamespace(_dock=types.SimpleNamespace(_unfilter_menu=types.SimpleNamespace(unfilter=asked.append)),
                                filtered_layers=lambda alone=False: ["quarters"] if alone else ["quarters", "places"])
    native_duo.NativeDuo.unfilter(duo)
    native_duo.NativeDuo.unfilter(duo, alone=True)
    duo.filtered_layers = lambda alone=False: []
    native_duo.NativeDuo.unfilter(duo)
    assert asked == [["quarters", "places"], ["quarters"]]


# --- alone at the foot of EXPLORING, FILTERING not beside it (« Mêmes règles », 18/12/2026) ---

def test_alone_the_band_is_about_the_source_layer_only():
    """Its layers to filter wait for nothing then: they neither make the choice wait nor are unfiltered by it."""
    duo = types.SimpleNamespace(counts=types.SimpleNamespace(pending=lambda: True, total=lambda kept=None: "43 matching"),
                                _settle=lambda: None, kept=lambda choice, alone=False: False)
    assert native_duo.NativeDuo.state(duo, "now", False, False) == "chosen", "with FILTERING: the whole layer waits"
    assert native_duo.NativeDuo.state(duo, "now", False, False, alone=True) == "rest"
    assert native_duo.NativeDuo.state(duo, "now", True, False, alone=True) == "chosen"
    assert native_duo.NativeDuo.state(duo, "now", False, True, alone=True) == "kept"
    layer = types.SimpleNamespace(id=lambda: "Q")
    duo = types.SimpleNamespace(_dock=types.SimpleNamespace(current_layer=layer), _target_ids=lambda: ["P"],
                                _filters=lambda ids: {layer_id: '"id" = 1' for layer_id in ids})
    assert native_duo.NativeDuo.filtered_layers(duo) == ["Q", "P"]
    assert native_duo.NativeDuo.filtered_layers(duo, alone=True) == ["Q"]
    duo = types.SimpleNamespace(counts=types.SimpleNamespace(total=lambda kept=None: "43 matching"), whole=lambda n: n)
    band = native_duo.NativeDuo.band
    assert band(duo, "multiple_selection", ["Centre", "Port"], 2, "", "Q") == ("Centre, Port", "2 features · 43 matching")
    assert band(duo, "multiple_selection", ["Centre", "Port"], 2, "", "Q", alone=True) == ("Centre, Port", "2 features")


def test_alone_kept_is_the_filter_of_the_source_layer_only():
    """Review of 18/12/2026: blue without a filter on the source layer (Filter set the targets only), yellow while the
    source layer holds the filter of the choice (a target unfiltered elsewhere, another relation)."""
    filters = {"Q": '"id" IN (1,2)', "P": '"q" IN (1,2)'}
    made = ("Q", "multiple_selection", ("Centre", "Port"), "", "way", "Intersect", ("P",))
    duo = types.SimpleNamespace(_made={"Q": (made, dict(filters))},
                                _filters=lambda ids: {layer_id: filters.get(layer_id) for layer_id in ids})
    kept = native_duo.NativeDuo.kept
    assert kept(duo, made) and kept(duo, made, alone=True)
    filters["P"] = ""  # the target freed by the menu of Unfilter
    assert not kept(duo, made) and kept(duo, made, alone=True), "alone: the source layer still holds it"
    other = made[:5] + ("Touch", ())  # another relation, no target, in FILTERING out of the dock
    assert not kept(duo, other) and kept(duo, other, alone=True)
    duo._made = {"Q": (made, {"Q": "", "P": '"q" IN (1,2)'})}  # Filter left the source layer whole
    filters.update(Q="", P='"q" IN (1,2)')
    assert kept(duo, made) and not kept(duo, made, alone=True), "alone: no blue without a filter on the source"
    assert not kept(duo, None, alone=True)


def test_under_a_panel_filtering_is_the_one_of_the_duo_of_the_dock():
    """« utiliser version simplifiée » (18/12/2026): a panel of widgets above FILTERING, its source layer is chosen
    above it, as in the duo of the dock, unless the project shows that row elsewhere."""
    view = types.SimpleNamespace(explorer=lambda: "module_m1", band=object())
    duo = types.SimpleNamespace(cards=True, joined=False, _sections=types.SimpleNamespace(view=view),
                                _rows_edited=lambda: False, _moved=lambda name: False)
    under, holds = native_duo.NativeDuo.under_panel, native_duo.NativeDuo.holds_source
    duo.under_panel = lambda: under(duo)
    assert under(duo) and holds(duo)
    duo._moved = lambda name: name == "filtering.source"
    assert not holds(duo), "the project shows the row of the source layer in another panel"
    duo._moved = lambda name: False
    duo._rows_edited = lambda: True  # its rows edited: all of them where they are
    assert not under(duo) and not holds(duo)
    duo._rows_edited, view.explorer = (lambda: False), (lambda: "")
    assert not under(duo) and not holds(duo), "a panel above another one, or nothing above FILTERING"
    duo.joined = True
    assert holds(duo) and not under(duo)
    duo.joined, view.explorer, duo._sections.detached = False, (lambda: "module_m1"), {"exploring"}
    assert under(duo) and not holds(duo), "EXPLORING in its own panel of QGIS: the chooser stays in FILTERING"


def test_under_a_panel_the_layers_to_filter_are_counted_and_its_choice_is_not_the_one_of_exploring():
    asked, chosen = [], []
    cards = types.SimpleNamespace(holder=lambda: "band", joined=False, sync=lambda: None,
                                  list=types.SimpleNamespace(set_figures=lambda *said: chosen.append(said)),
                                  say_outcomes=lambda outcomes: None)
    counts = types.SimpleNamespace(figures=lambda: {}, reasons=lambda: {}, outcomes=lambda: {},
                                   follow_select=lambda: None,
                                   schedule=lambda: asked.append("counted"))
    duo = types.SimpleNamespace(choice=types.SimpleNamespace(sync=lambda: None), _dock=types.SimpleNamespace(),
                                sync_export_keys=lambda: None, filtering=cards, counts=counts)
    native_duo.NativeDuo.sync(duo)
    assert asked == ["counted"], "the relation in the band of the panels: what the panel chose is counted"
    cards.holder = lambda: None
    native_duo.NativeDuo.sync(duo)
    assert asked == ["counted"]
    button = types.SimpleNamespace(isChecked=lambda: True)
    duo = types.SimpleNamespace(_dock=types.SimpleNamespace(**{native_duo.SELECT: button}), _chosen_here=False,
                                cards=True, choice=types.SimpleNamespace(_covered=lambda: False),
                                under_panel=lambda: True)
    native_duo.NativeDuo._filter_from_here(duo)
    assert duo._chosen_here is False, "the layers to filter opened under a panel: EXPLORING did not choose"


def test_a_refresh_says_the_band_of_the_panels_again_once_over():
    said = []
    sections = types.SimpleNamespace(_has_tabs=lambda: True, together=lambda: False,
                                     view=types.SimpleNamespace(update_criteria=lambda: said.append("criteria")))
    duo = types.SimpleNamespace(_busy=False, _criteria_wanted=False, _sections=sections, _rows_edited=lambda: False,
                                choice=types.SimpleNamespace(set_on=lambda on: None, sync=lambda: None))

    moved = [True]

    def place_filtering():
        assert duo._busy
        duo._criteria_wanted = duo._criteria_wanted or moved.pop() if moved else duo._criteria_wanted
    for name in ("place_coverage", "_place_source", "_tell_exploring", "_place_export", "_place_lent"):
        setattr(duo, name, lambda: None)
    duo._place_filtering = place_filtering
    native_duo.NativeDuo.refresh(duo)
    assert said == ["criteria"] and not duo._criteria_wanted and not duo._busy
    native_duo.NativeDuo.refresh(duo)
    assert said == ["criteria"], "nothing moved: nothing said again"


def test_the_band_of_the_panels_says_the_numbers_of_filtering_it_holds():
    cards = types.SimpleNamespace(joined=False, holder=lambda: "band", way=lambda: "replace",
                                  outcomes_of=lambda way: [("shops", 48, 29), ("trees", 48, 12)] if way == "replace"
                                  else [])
    shops = types.SimpleNamespace(id=lambda: "S")
    counts = types.SimpleNamespace(total=lambda: "12 matching", why=lambda: "")
    duo = types.SimpleNamespace(filtering=cards, counts=counts,
                                _dock=types.SimpleNamespace(current_layer=shops))
    duo.lends_to_panels = lambda: native_duo.NativeDuo.lends_to_panels(duo)
    duo.nearer = lambda: None  # something matches: no distance to try
    matching = native_duo.NativeDuo.matching
    assert matching(duo, ["S", "T"]) == ("12 matching", "shops: 48 → 29\ntrees: 48 → 12", None)
    assert matching(duo, ["T"]) == ("", ""), "the source made another layer since: not the numbers of the panel"
    cards.joined = True  # in the band of EXPLORING, which says them
    assert matching(duo, ["S"]) == ("", "")
    cards.joined, cards.holder = False, (lambda: None)  # on their rows
    assert matching(duo, ["S"]) == ("", "")


def test_the_numbers_come_to_the_band_of_the_panels_once_a_refresh_is_over():
    said = []
    view = types.SimpleNamespace(update_criteria=lambda: said.append("criteria"))
    duo = types.SimpleNamespace(_busy=True, _criteria_wanted=False, _sections=types.SimpleNamespace(view=view))
    native_duo.NativeDuo._say_to_panels(duo)
    assert said == [] and duo._criteria_wanted
    duo._busy = False
    native_duo.NativeDuo._say_to_panels(duo)
    assert said == ["criteria"]


def test_the_cross_of_a_label_takes_that_feature_back_alone():
    calls = []
    picker = types.SimpleNamespace(checkedItems=lambda: [["Centre", 1], ["Port", 2]], uncheck_feature=calls.append)
    choice = types.SimpleNamespace(used=types.SimpleNamespace(emit=lambda: calls.append("used")))
    duo = types.SimpleNamespace(_dock=types.SimpleNamespace(current_exploring_groupbox="multiple_selection",
                                                            **{native_duo.SEVERAL: picker}), choice=choice,
                                take_back=lambda: calls.append("all"))
    native_duo.NativeDuo.drop_feature(duo, "multiple_selection", 2)
    native_duo.NativeDuo.drop_feature(duo, "multiple_selection", 5)  # unchecked meanwhile: nothing
    native_duo.NativeDuo.drop_feature(duo, "single_selection", None)  # shown before EXPLORING chose otherwise
    duo._dock.current_exploring_groupbox = "single_selection"
    native_duo.NativeDuo.drop_feature(duo, "single_selection", None)
    assert calls == ["used", 2, "all"]


def test_the_cross_of_a_label_takes_back_the_feature_it_showed_whatever_the_list_became():
    """Its feature id, not its place: a feature checked since (a remote layer that read late) moves the others."""
    calls = []
    picker = types.SimpleNamespace(checkedItems=lambda: [["Bastide", 7], ["Centre", 1], ["Port", 2]],
                                   uncheck_feature=calls.append)
    choice = types.SimpleNamespace(used=types.SimpleNamespace(emit=lambda: None))
    duo = types.SimpleNamespace(_dock=types.SimpleNamespace(current_exploring_groupbox="multiple_selection",
                                                            **{native_duo.SEVERAL: picker}), choice=choice)
    native_duo.NativeDuo.drop_feature(duo, "multiple_selection", 1)  # the label of « Centre », shown first
    assert calls == [1]


# --- a panel of widgets above FILTERING: the relation and the distance in the band of the panels (18/12/2026) ---

def test_the_relation_goes_to_the_band_of_the_panels_while_a_panel_stands_above_filtering():
    view = types.SimpleNamespace(explorer=lambda: "module_m1", band=types.SimpleNamespace(form=lambda: None))
    duo = types.SimpleNamespace(cards=True, joined=False, _sections=types.SimpleNamespace(view=view),
                                _rows_edited=lambda: False, _moved=lambda name: False)
    duo.under_panel = lambda: native_duo.NativeDuo.under_panel(duo)
    assert native_duo.NativeDuo._panel_band(duo) is view.band
    duo.joined = True  # EXPLORING and FILTERING together: in the band of EXPLORING
    assert native_duo.NativeDuo._panel_band(duo) is None
    duo.joined, view.explorer = False, lambda: ""
    assert native_duo.NativeDuo._panel_band(duo) is None
    view.explorer, duo._moved = (lambda: "module_m1"), (lambda name: name == "filtering.buffer")
    assert native_duo.NativeDuo._panel_band(duo) is None, "a row the project shows elsewhere stays there"
    duo._moved, duo.cards = (lambda name: False), False
    assert native_duo.NativeDuo._panel_band(duo) is None


def test_the_distance_proposed_around_a_layer_comes_from_its_features_read_once_for_its_source(monkeypatch):
    """As the ready duo « around »: 150 m around the 272 amenities of La Valette (1.15 km by 1.06 km)."""
    from importlib import import_module
    base = native_duo.__name__.rsplit(".ui.", 1)[0]
    panel_criteria = import_module(base + ".ui.controllers.panel_criteria")
    read = []

    def layer_span(layer, project=None):
        read.append(layer.id())
        if layer.id() == "broken":
            raise ValueError("no extent")
        return 1150.0, 1060.0
    for name in ("adapters", "adapters.modules"):
        package = types.ModuleType(f"{base}.{name}")
        package.__path__ = []
        monkeypatch.setitem(sys.modules, package.__name__, package)
    profile = types.ModuleType(base + ".adapters.modules.project_profile")
    profile.layer_span = layer_span
    monkeypatch.setitem(sys.modules, profile.__name__, profile)
    criteria = panel_criteria.PanelCriteria(types.SimpleNamespace(_project=None))
    source = ["a.gpkg"]
    amenities = types.SimpleNamespace(id=lambda: "A", source=lambda: source[0], featureCount=lambda: 272)
    assert criteria._near_metres(amenities, 50) == 150.0
    assert criteria._near_metres(amenities, 50) == 150.0 and read == ["A"], "read once for its source"
    source[0] = "b.gpkg"
    assert criteria._near_metres(amenities, 50) == 150.0 and read == ["A", "A"]
    broken = types.SimpleNamespace(id=lambda: "broken", source=lambda: "c", featureCount=lambda: 9)
    assert criteria._near_metres(broken, 50) == 50.0, "its size cannot be told: the distance of before"


def test_a_panel_says_about_what_its_layer_shows_through_an_approximate_filter(monkeypatch):
    """2026-12-28: the panel said « 33 » of a layer FILTERING said « ≈ 33 » of. What is selected is counted, not kept."""
    base = native_duo.__name__.rsplit(".ui.", 1)[0]
    panel_criteria = importlib.import_module(base + ".ui.controllers.panel_criteria")
    notes = importlib.import_module(base + ".adapters.qgis.result_notes")
    monkeypatch.setattr(panel_criteria, "is_raster_layer", lambda layer: False)
    shops = _Noted("shops", "new")
    shops.isValid, shops.featureCount, shops.selectedFeatureCount = (lambda: True), (lambda: 33), (lambda: 4)
    criteria = types.SimpleNamespace(_shows=lambda layer, guess: (33, False), _of=lambda layer, how, count: None)

    def said(how):
        return [entry.count for entry in panel_criteria.PanelCriteria._counted(criteria, [shops], how)]
    exact = said("featureCount")
    notes.note_result(shops, "new", "short")
    assert said("featureCount") == ["≈\u00a0" + exact[0]] and "≈" not in said("selectedFeatureCount")[0]


def test_the_relation_of_a_duo_is_the_one_of_the_spatial_filter_of_its_lower_panel():
    from importlib import import_module
    panel_criteria = import_module(native_duo.__name__.rsplit(".ui.", 1)[0] + ".ui.controllers.panel_criteria")
    spatial = {"id": "m2.w1", "kind": "spatial", "on": True,
               "settings": {"geometric_predicates": ["Intersect"], "buffer_value": 15.0}}
    modules = [{"id": "m1", "rows": [{"id": "m1.w1", "kind": "spatial", "on": True, "settings": {}}]},
               {"id": "m2", "rows": [{"id": "m2.w0", "kind": "chart"}, spatial,
                                     {"id": "m2.w2", "kind": "spatial", "on": True, "settings": {}}]}]
    written = []
    tab = types.SimpleNamespace(flush=lambda: None)
    panels = types.SimpleNamespace(modules=lambda: modules, tab=lambda name: tab, _closed=False, _generation=7,
                                   _row_changed=lambda *told: written.append(told), refresh_status=lambda: None)
    criteria = panel_criteria.PanelCriteria(panels)
    criteria.is_busy = lambda: False
    key = panel_criteria.model.section_key
    assert criteria.relation([key("m1"), key("m2")]) == ("m2", spatial), "the lower one first"
    assert criteria.relation([key("m1")])[0] == "m1"
    assert criteria.set_relation("m2", "m2.w1", "Touch", 40) is True
    assert written[0][:2] == (7, tab) and written[0][2]["settings"] == {"geometric_predicates": ["Touch"],
                                                                         "buffer_value": 40.0}
    assert criteria.set_relation("m2", "m2.w1", "Intersect", 15.0) is False  # what it holds: nothing written
    assert len(written) == 1
    spatial["settings"] = {"geometric_predicates": ["Intersect", "Touch"], "buffer_value": 15.0}
    criteria.set_relation("m2", "m2.w1", None, 40.0)  # the distance alone
    assert written[-1][2]["settings"] == {"geometric_predicates": ["Intersect", "Touch"], "buffer_value": 40.0}
    criteria.set_relation("m2", "m2.w1", None, None, on=False)  # turned off in the band, nothing else
    assert written[-1][2]["on"] is False and written[-1][2]["settings"] == spatial["settings"]
    spatial["on"] = False
    assert criteria.relation([key("m1"), key("m2")]) == ("m2", spatial), "off, the same one: not the next one on"
    criteria.is_busy = lambda: True
    assert criteria.set_relation("m2", "m2.w1", None, 70.0) is False, "a filter running: the band says it back"
    criteria.is_busy = lambda: False
    count = len(written)
    spatial["settings"]["buffer_value_expression"] = '"width" * 2'
    assert criteria.relation([key("m2")]) is None, "a distance by an expression is set in its editor"
    assert criteria.set_relation("m2", "", "Intersect", 20.0) is False  # nothing proposed to it: nothing made
    assert len(written) == count


def test_a_choice_is_told_from_another_one_whose_words_are_the_same():
    """Review of 20/12/2026: three bars chosen, then three others, read « Types: 3 » both times. The panel kept its
    bars over a map filtered by the first three, and gave nothing back. What each widget chooses is told as it is
    stored; those of the panels that choose together, on the layer of the filter or on one that leads to it."""
    from importlib import import_module
    base = native_duo.__name__.rsplit(".ui.", 1)[0]
    panel_criteria = import_module(base + ".ui.controllers.panel_criteria")
    controller = import_module(base + ".ui.controllers.modules_controller").ModulesController
    key = panel_criteria.model.section_key
    modules = [{"id": "m1", "rows": [{"id": "m1.w1", "kind": "chart", "layer_id": "L", "field": "type"},
                                     {"id": "m1.w2", "kind": "values", "layer_id": "M", "values": [1, 2],
                                      "chosen": [1, 2]}]},
               {"id": "m2", "rows": [{"id": "m2.w1", "kind": "values", "layer_id": "D", "values": ["a", "b"],
                                      "chosen": ["a", "b"]}]},
               {"id": "m3", "rows": [{"id": "m3.w1", "kind": "values", "layer_id": "L", "values": [5, 6],
                                      "chosen": [5]}]}]
    picks = {"m1": {"m1.w1": {"values": ["bar", "cafe", "pub"]}}}
    # A chart is read by the bars it shows, whether a condition can say them or not (``ModuleTab.picks``)
    panels = types.SimpleNamespace(
        modules=lambda: modules, _closed=False,
        tab=lambda name: types.SimpleNamespace(picks=lambda: dict(picks.get(name, {}))))
    criteria = panel_criteria.PanelCriteria(panels)
    reading = types.SimpleNamespace(joined=lambda here, there: {here, there} == {"D", "L"}, covers=("D", "L", "M").__contains__)
    panels._view = types.SimpleNamespace(criteria=criteria)
    panels._driver = types.SimpleNamespace(
        facets=types.SimpleNamespace(known=lambda host: reading),
        _together=lambda host: [key("m1"), key("m2")] if host in (key("m1"), key("m2")) else [host])
    for name in ("_choices", "choice_said"):
        setattr(panels, name, functools.partial(getattr(controller, name), panels))

    def still(words):
        return controller.choice_still(panels, words, key("m1"), "L")

    def new(words):
        return controller.choice_new(panels, words, key("m1"), "L")
    said = controller.choice_said(panels, key("m1"), "L")
    # The layers the choice is read on (links lead from D to L), then the chart of the layer: not the list of the
    # mate on a layer that leads to it, which chooses nothing yet, nor the list on another layer, nor the panel
    # that does not choose with them
    assert said[0] == ("D", "L") and said[2] == ()
    assert [(host, row) for host, row, _words in said[1]] == [(key("m1"), "m1.w1")] and "cafe" in said[1][0][2]
    assert still(said) is True and new(said) is False
    modules[0]["rows"][1]["chosen"] = [1]  # a choice on another layer of the panel: the filter still holds
    assert still(said) is True and new(said) is False
    picks["m1"]["m1.w1"] = {"values": ["pub", "bar", "cafe"]}  # the same bars, clicked in another order
    assert still(said) is True
    # The same bars in a chart that shows fewer of them (its layer filtered): the bars named are not the choice
    picks["m1"]["m1.w1"] = {"values": ["bar", "cafe", "pub"], "others": False, "named": ["bar", "cafe", "pub"]}
    assert still(said) is True and new(said) is False
    picks["m1"]["m1.w1"] = {"values": ["restaurant", "toilets", "ice_cream"]}  # three others, the same words
    assert still(said) is False and new(said) is True
    picks["m1"]["m1.w1"] = {"values": ["bar", "cafe", "pub"]}
    modules[1]["rows"][0]["chosen"] = ["a"]  # the mate chooses, on a layer that leads to it
    assert still(said) is False and new(said) is True
    modules[1]["rows"][0]["chosen"] = ["b", "a"]  # every value ticked, in another order: it chooses nothing
    assert still(said) is True
    # Third review of 20/12/2026: a widget added since that chooses there is another choice; one that chooses
    # nothing, added or taken away, is not
    modules[0]["rows"].append({"id": "m1.w3", "kind": "range", "layer_id": "L", "minimum": 0, "maximum": 9,
                               "low": 0, "high": 9})
    assert still(said) is True and new(said) is False
    modules[0]["rows"][-1]["low"] = 4
    assert still(said) is False and new(said) is True
    # Fourth review of 20/12/2026: a choice only taken back is not a new one, whatever the others still choose.
    # The filter made from both stays (« its cross takes the choice back, the filter stays »)
    both = controller.choice_said(panels, key("m1"), "L")
    assert len(both[1]) == 2 and still(both) is True
    picks.clear()  # the cross of the chart: the range still chooses
    assert still(both) is False and new(both) is False
    modules[0]["rows"][-1]["low"] = 5  # then the range chooses something else
    assert new(both) is True
    picks["m1"] = {"m1.w1": {"values": ["bar", "cafe", "pub"]}}
    del modules[0]["rows"][-1]
    del modules[1]["rows"][0]
    assert still(said) is True
    modules[1]["rows"].append({"id": "m2.w1", "kind": "values", "layer_id": "D", "values": ["a", "b"],
                               "chosen": ["a", "b"]})
    modules[0]["rows"][0]["on"] = False  # the chart turned off chooses nothing
    assert still(said) is False and new(said) is False and controller.choice_said(panels, key("m1"), "L") == ()
    modules[0]["rows"][0]["on"] = True
    assert controller.choice_said(panels, key("m3"), "M") == (), "nothing chosen on that layer"
    picks.clear()
    assert controller.choice_said(panels, key("m1"), "L") == (), "the cross: nothing is chosen any more"
    modules[1]["rows"][0]["chosen"] = ["a"]
    assert controller.choice_said(panels, key("m1"), "L") != (), "the mate chooses"
    modules[1]["rows"][0]["chosen"] = ["a", "b"]
    assert controller.choice_said(panels, key("m1"), "L") == () and still(()) is False and new(()) is False
    # Read on the layers of then, the panels are not read again: they ask while they are being read
    panels._driver.facets = None
    picks["m1"] = {"m1.w1": {"values": ["bar", "cafe", "pub"]}}
    assert still(said) is True and controller.choice_said(panels, key("m1"), "L")[0] == ("L",)


def test_a_chart_no_condition_can_say_is_told_as_a_choice_and_one_over_the_extent_as_one_that_passes():
    """Third and fourth reviews of 20/12/2026. A chart over an expression selects all the same, and Filter of
    FILTERING filters by that selection: its bars are read as it shows them, where they were read as Filtrer of the
    panel would write them (never, for those). The choice of a chart over the extent of the map goes when the map
    moves (Filter zooms on what it kept): it passes, and the panel does not lose its bars with it."""
    from importlib import import_module
    base = native_duo.__name__.rsplit(".ui.", 1)[0]
    panel_criteria = import_module(base + ".ui.controllers.panel_criteria")
    controller = import_module(base + ".ui.controllers.modules_controller").ModulesController
    key = panel_criteria.model.section_key
    modules = [{"id": "m1", "rows": [
        {"id": "m1.w1", "kind": "chart", "layer_id": "L", "field": "type", "scope": "extent"},
        {"id": "m1.w2", "kind": "chart", "layer_id": "L", "field": "", "data_expression": "upper(\"type\")",
         "applied_pick": {"values": ["OLD"]}},
        {"id": "m1.w3", "kind": "period", "layer_id": "L", "field": "day", "low": "2026-12-14",
         "high": "2026-12-20", "preset": "30d"},
        {"id": "m1.w4", "kind": "values", "layer_id": "L", "values": [1, 2.5], "chosen": [2.5, 1.0, 1]},
        {"id": "m1.w5", "kind": "spatial", "layer_id": "M", "mode": "custom_selection", "expression": "\"name\"",
         "chosen": [], "targets": []}]}]
    picks = {"m1.w1": {"values": ["cafe"], "others": False, "named": ["bar", "cafe"]}}
    panels = types.SimpleNamespace(modules=lambda: modules, _closed=False,
                                   tab=lambda name: types.SimpleNamespace(picks=lambda: dict(picks)))
    criteria = panel_criteria.PanelCriteria(panels)

    def chosen():
        return criteria.chosen([key("m1")])
    assert chosen()[key("m1"), "m1.w1"] == ("L", '{"values": ["cafe"]}', True), "it passes"
    assert chosen()[key("m1"), "m1.w2"] == ("L", "", False), "what it applied once is not what it shows"
    assert "2026-12-14" in chosen()[key("m1"), "m1.w3"][1], "a period is its dates: tomorrow it is another choice"
    assert chosen()[key("m1"), "m1.w4"][1] == "", "every value ticked, a whole number read as 1.0, one twice"
    assert chosen()[key("m1"), "m1.w5"][1] == "", "a field: the custom filter chooses nothing"
    modules[0]["rows"][4]["expression"] = '"kind" = 3'
    assert "kind" in chosen()[key("m1"), "m1.w5"][1]
    modules[0]["rows"][4]["on"] = False
    assert chosen()[key("m1"), "m1.w5"][1] == ""
    picks["m1.w2"] = {"values": [], "others": False, "named": ["A", "B"]}
    assert chosen()[key("m1"), "m1.w2"][1] == "", "bars named, none chosen"
    picks["m1.w2"] = {"values": [], "others": True, "named": ["A", "B"]}
    assert '"named": ["A", "B"]' in chosen()[key("m1"), "m1.w2"][1], "the others: of the bars named"
    picks["m1.w2"] = {"low": 0, "high": 0, "last": False}  # the first bin of a histogram
    assert chosen()[key("m1"), "m1.w2"] == ("L", '{"high": 0, "low": 0}', False)
    assert criteria.chosen([key("m9")]) == {}
    # A filter is known by what stays: the chart over the extent alone makes none. With another choice, the bar of
    # the extent that goes with the map leaves the choice as it was; another one clicked there is a new choice
    panels._view = types.SimpleNamespace(criteria=criteria)
    panels._driver = types.SimpleNamespace(facets=None, _together=lambda host: [host])
    for name in ("_choices", "choice_said"):
        setattr(panels, name, functools.partial(getattr(controller, name), panels))
    modules[0]["rows"] = modules[0]["rows"][:1]
    del picks["m1.w2"]
    assert controller.choice_said(panels, key("m1"), "L") == ()
    modules[0]["rows"].append({"id": "m1.w6", "kind": "range", "layer_id": "L", "minimum": 0, "maximum": 9,
                               "low": 2, "high": 9})
    said = controller.choice_said(panels, key("m1"), "L")
    assert len(said[1]) == 1 and len(said[2]) == 1
    picks.clear()  # the map moved
    assert controller.choice_still(panels, said, key("m1"), "L") is True
    assert controller.choice_new(panels, said, key("m1"), "L") is False
    picks["m1.w1"] = {"values": ["bar"], "others": False, "named": ["bar"]}
    assert controller.choice_still(panels, said, key("m1"), "L") is True
    assert controller.choice_new(panels, said, key("m1"), "L") is True


def test_a_panel_read_after_filter_is_read_once_and_asks_nobody_to_read_it_again(monkeypatch):
    """Fourth review of 20/12/2026: a panel being read asks what Filter left for its choice, which asked whether it
    still chooses the same, which read the panel again: until Python gave up, 121 readings for one at each refresh
    after Filter. No test wired the reading of the panels to the choice told; this one does, with the real
    ``PanelFacets``, ``NativeDuo.left_by`` and ``ModulesController.choice_still``."""
    from importlib import import_module
    base = native_duo.__name__.rsplit(".ui.", 1)[0]
    panel_criteria = import_module(base + ".ui.controllers.panel_criteria")
    panel_facets = import_module(base + ".ui.controllers.panel_facets")
    controller = import_module(base + ".ui.controllers.modules_controller").ModulesController
    host = panel_criteria.model.section_key("m1")
    modules = [{"id": "m1", "rows": [{"id": "m1.w1", "kind": "chart", "layer_id": "L", "field": "type"}]}]
    picks = {"m1.w1": {"values": ["cafe"], "others": False, "named": ["bar", "cafe", "pub"]}}
    tab = types.SimpleNamespace(picks=lambda: dict(picks), choices=lambda: [dict(row) for row in modules[0]["rows"]])
    filters = {"L": ""}
    dock = types.SimpleNamespace(_filtering_in_progress=False)
    panels = types.SimpleNamespace(modules=lambda: modules, tab=lambda name: tab if name == "m1" else None,
                                   _closed=False, _dock=dock, _project=None,
                                   _duos=types.SimpleNamespace(of=lambda name, every=None: [name]))
    panels._view = types.SimpleNamespace(criteria=panel_criteria.PanelCriteria(panels))
    facets = panel_facets.PanelFacets(panels)
    panels._driver = types.SimpleNamespace(facets=facets, _together=lambda name: [name], stamp=lambda layer: 0)
    for name in ("_choices", "choice_said", "choice_still", "choice_new"):
        setattr(panels, name, functools.partial(getattr(controller, name), panels))
    dock._fm_modules = panels
    duo = types.SimpleNamespace(_made={}, _launched=None, _dock=dock, _origin={}, _launched_in=("", ()), _cut={},
                                _filters=lambda ids: {layer_id: filters.get(layer_id) for layer_id in ids})
    for name in ("_traces", "_added", "left_by", "made_by", "_still", "chosen_anew"):
        setattr(duo, name, functools.partial(getattr(native_duo.NativeDuo, name), duo))
    dock._fm_native = duo
    reads = []

    def read(shown, *_args, **_more):
        reads.append([panel.applied for panel in shown])
        return types.SimpleNamespace(joined=lambda here, there: False)
    monkeypatch.setattr(panel_facets, "read", read)
    said = panels.choice_said(host, "L")
    assert said and len(reads) == 1, "at Filter, the panel is read once to know the layers that lead to its layer"
    # Filter of FILTERING made from that choice: L holds its filter, the trace is known
    filters["L"] = "\"type\" IN ('cafe')"
    duo._made["L"] = (("L", "multiple_selection", (1,), "", "and", "Intersect", ()), dict(filters), ("L",))
    duo._origin["L"] = ({"L": ""}, host, said)
    facets.turn()
    del reads[:]
    assert facets.of(host) is not None
    assert reads == [[{"L": {"conditions": ["\"type\" IN ('cafe')"]}}]], "once, without what Filter added"
    assert duo.left_by(host) == {"L": ("\"type\" IN ('cafe')",)} and duo.chosen_anew("L") is False
    assert len(reads) == 1, "asking again reads nothing"
    picks["m1.w1"] = {"values": ["bar"], "others": False, "named": ["bar", "cafe", "pub"]}
    assert duo.left_by(host) == {} and duo.chosen_anew("L") is True and duo.made_by([host]) == {"L": host}
    picks.clear()  # the cross: nothing new is chosen, the filter stays
    assert duo.left_by(host) == {} and duo.chosen_anew("L") is False and duo.chosen_anew("M") is False
    facets.turn()
    del reads[:]
    facets.of(host)
    assert reads == [[{}]], "read as it is filtered"


def test_filter_of_a_panel_writes_either_end_of_two_links_in_one_condition(monkeypatch):
    """Two relations between the same two layers, the start and the end of a cable: Filter of a panel writes « starts or
    ends at a structure kept » in one condition, without the end that holds no key, and counts the keys of both ends
    before writing them (review of 21/12/2026: only the check in QGIS read these lines)."""
    from importlib import import_module
    base = native_duo.__name__.rsplit(".ui.", 1)[0]
    panel_facets = import_module(base + ".ui.controllers.panel_facets")
    follow = import_module(base + ".core.modules.facets").Follow
    monkeypatch.setattr(panel_facets.agent_widgets, "quote_field", lambda name: f'"{name}"')
    monkeypatch.setattr(panel_facets.agent_widgets, "value_quoter", lambda _layer: repr)
    monkeypatch.setattr(panel_facets, "CHUNK", 2)
    cables = types.SimpleNamespace(providerType=lambda: "memory", storageType=lambda: "", isEditable=lambda: False,
                                   name=lambda: "Cables")
    either = panel_facets.either
    assert either(cables, (("start", (1, 2)), ("end", (3,)))) == '("start" IN (1, 2) OR "end" IN (3))'
    assert either(cables, (("start", (1,)),)) == panel_facets.condition(cables, "start", (1,)) == '"start" IN (1)'
    assert either(cables, (("start", ()), ("end", (3,)))) == '"end" IN (3)'  # no cable starts there: one ends there
    assert either(cables, (("start", ()), ("end", ()))) == panel_facets.NOTHING
    # More keys than one list holds: each end keeps its own brackets
    assert either(cables, (("start", (1, 2, 3)), ("end", (4,)))) == (
        '(("start" IN (1, 2) OR "start" IN (3)) OR "end" IN (4))')

    asked = [follow("c", "start", (1, 2), (("end", (3,)),))]
    panels = types.SimpleNamespace(modules=lambda: [{"id": "m1", "rows": [], "applied": {}}])
    facets = panel_facets.PanelFacets(panels)
    monkeypatch.setattr(facets, "turn", lambda: None)
    monkeypatch.setattr(facets, "of", lambda _host: types.SimpleNamespace(links=lambda _module: list(asked)))
    monkeypatch.setattr(panel_facets.agent_widgets, "widget_layer", lambda _row: cables)
    steps, left = facets.links_of("m1")
    assert [(step.layer_id, step.condition) for step in steps] == [("c", '("start" IN (1, 2) OR "end" IN (3))')]
    assert left == {}
    monkeypatch.setattr(panel_facets, "most_keys", lambda _layer: 2)  # three keys in all: one too many
    assert facets.links_of("m1") == ([], {"Cables": panel_facets.TOO_MANY_KEYS})


@pytest.mark.parametrize("held, selected", [(2001, []), (2000, [1, 2]), (-1, [])])
def test_an_expression_that_reads_its_layer_is_not_run_on_more_features_than_the_limit(monkeypatch, held, selected):
    """``sum("n") > 3`` reads the whole layer, on the main thread: its features are counted as far as the limit, not
    taken from QGIS (125 told by the planner of PostgreSQL for a view of 168 099)."""
    def module(name, **content):
        found = types.ModuleType(_PKG + "." + name)
        found.__path__ = []
        found.__dict__.update(content)
        monkeypatch.setitem(sys.modules, found.__name__, found)

    class Layer:
        def isValid(self):  # noqa: N802 - QGIS name
            return True

        def featureCount(self):  # noqa: N802 - QGIS name
            return 125

        def getFeatures(self, _request):  # noqa: N802 - QGIS name
            read.append(held)
            return [types.SimpleNamespace(id=lambda number=number: number) for number in (1, 2)]

    read, asked, chosen, layer = [], [], [], Layer()
    core = sys.modules["qgis.core"]
    monkeypatch.setattr(core, "QgsVectorLayer", Layer, raising=False)
    monkeypatch.setattr(core, "QgsExpression", lambda text: types.SimpleNamespace(hasParserError=lambda: False),
                        raising=False)
    monkeypatch.setattr(core, "QgsFeatureRequest", lambda: types.SimpleNamespace(setFilterExpression=lambda text: text),
                        raising=False)
    module("adapters")
    module("adapters.backends")
    module("adapters.qgis")
    module("adapters.backends.source_refusal", with_layer_context=lambda request, _layer: request)
    module("adapters.qgis.async_query", submit_query=None)
    module("adapters.qgis.source_capability_probe", counts_cheaply=lambda _layer: True)
    module("adapters.qgis.feature_count", count_up_to=lambda _layer, most, budget: asked.append((most, budget)) or held)
    module("adapters.qgis.target_matches", MOST_CHOSEN=2000, read_request=lambda _layer, _text: None)
    monkeypatch.setattr(modes, "select_quietly", lambda _layer, ids: chosen.append(ids))
    dock = types.SimpleNamespace(current_layer=layer, current_exploring_groupbox="custom_selection", **{
        native_duo.SELECT: types.SimpleNamespace(isChecked=lambda: True),
        native_duo.FIELDS["custom_selection"]: types.SimpleNamespace(expression=lambda: 'sum("n") > 3')})
    duo = types.SimpleNamespace(cards=True, _dock=dock, selects=lambda: True,
                                choice=types.SimpleNamespace(_covered=lambda: False))
    native_duo.NativeDuo.follow_expression(duo)
    assert chosen == [selected] and asked == [(2000, 0)] and bool(read) is bool(selected)
