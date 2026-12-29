"""The map of the relations, in the window of panels: the bands of the duos, the layers they read, what a widget
clicked says."""
import importlib
import types

import pytest

from .test_module_tab_qt import PKG, QtCore, QtGui, QtWidgets, real_qt  # noqa: F401 - fixture

pytestmark = pytest.mark.unit
QtTest = importlib.import_module(QtCore.__name__.replace("QtCore", "QtTest"))
NAMES = {"D": "Districts", "P": "Places", "V": "Visits"}
FIGURES = {"D": "4", "P": "48", "V": "310"}


def _flush():
    app = QtWidgets.QApplication.instance()
    for _round in range(3):
        app.processEvents()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.fixture
def view(real_qt):  # noqa: F811 - fixture
    return importlib.import_module(PKG + ".ui.layout.relations_view")


@pytest.fixture
def pure():
    return importlib.import_module(PKG + ".core.modules.relations_map")


def _row(number, kind, layer, field="", module="m1", title=None, **more):
    return dict(id=f"{module}.w{number}", kind=kind, layer_id=layer, title=title or f"W{number}", field=field, **more)


def _drawn(pure, panels=None, names=NAMES):
    facets = importlib.import_module(PKG + ".core.modules.facets")
    links = [facets.Link("D", "id", "P", "district"), facets.Link("P", "id", "V", "place")]
    panels = panels if panels is not None else [
        dict(id="m1", title="Places", place="top", rows=[_row(1, "values", "D", "name"), _row(2, "stat", "P")]),
        dict(id="m2", title="Kinds", place="bottom",
             rows=[_row(1, "chart", "P", "type", "m2"), _row(2, "values", "V", "status", "m2")]),
    ]
    return pure.build(panels, {"m1": "m2"}, names,
                      lambda layers: [link for link in links if link.parent in layers and link.child in layers])


@pytest.fixture
def page(view, pure):
    page = view.RelationsPage()
    page.resize(1100, 600)
    page.source = lambda: (_drawn(pure), NAMES, FIGURES)
    page.show()
    _flush()
    yield page
    page.hide()
    page.deleteLater()
    _flush()


def test_a_panel_of_the_panels_window_is_named_by_where_it_is_not_by_a_half_of_the_dock(page, pure, view):
    # 23/12/2026: a panel placed « Dashboard » read « Places, bottom » on the map of the window it was in
    drawn = page.map
    kept = drawn.band_labels["m1"]
    panels = [dict(id="m1", title="Places", place="top", rows=[_row(1, "values", "D", "name"), _row(2, "stat", "P")]),
              dict(id="m2", title="Kinds", place="bottom",
                   rows=[_row(1, "chart", "P", "type", "m2"), _row(2, "values", "V", "status", "m2")])]
    facets = importlib.import_module(PKG + ".core.modules.facets")
    links = [facets.Link("D", "id", "P", "district"), facets.Link("P", "id", "V", "place")]

    def read(windowed):
        return pure.build(panels, {"m1": "m2"}, NAMES, lambda layers: [
            link for link in links if link.parent in layers and link.child in layers], windowed=windowed)
    page.source = lambda: (read(["m2"]), NAMES, FIGURES)
    page.refresh()
    _flush()
    assert {key: label.text() for key, label in drawn.band_labels.items()} == {
        "m1": "Places, top", "m2": "Kinds, dashboard"}
    assert drawn.band_labels["m2"].toolTip() == "Kinds, dashboard" and drawn.band_labels["m1"] is kept
    page.source = lambda: (read([]), NAMES, FIGURES)  # back in the dock: named by its half again
    page.refresh()
    _flush()
    assert drawn.band_labels["m2"].text() == "Kinds, bottom"
    assert view.band_name(pure.Band("m9", "Sites", pure.TOP, (), True)) == "Sites, dashboard"


def test_the_panels_of_the_window_are_read_from_the_dock(view):
    import types
    assert view._windowed(None) == [] and view._windowed(object()) == []
    dock = types.SimpleNamespace(_fm_panels=types.SimpleNamespace(
        windowed=lambda: ("module_m2", "exploring", "module_m3")))
    assert view._windowed(dock) == ["m2", "m3"]

    def gone():
        raise RuntimeError("wrapped C/C++ object has been deleted")
    assert view._windowed(types.SimpleNamespace(_fm_panels=types.SimpleNamespace(windowed=gone))) == []


def test_the_page_draws_a_band_for_each_panel_a_card_for_each_layer_and_a_pill_for_each_link(page):
    drawn = page.map
    assert {key: label.text() for key, label in drawn.band_labels.items()} == {
        "m1": "Places, top", "m2": "Kinds, bottom"}
    assert sorted(drawn.node_buttons) == [("m1", "m1.w1"), ("m1", "m1.w2"), ("m2", "m2.w1"), ("m2", "m2.w2")]
    row = drawn.node_buttons["m1", "m1.w1"]
    assert (row.name.text(), row.what.text()) == ("W1", "Values")
    assert row.toolTip() == "W1: Values on Districts" and row.accessibleName() == row.toolTip()
    assert drawn.node_buttons["m1", "m1.w1"].property("fm_relations") == "chooses"
    assert drawn.node_buttons["m1", "m1.w2"].property("fm_relations") == "shows"
    assert list(drawn.cards) == ["D", "P", "V"]
    card = drawn.cards["P"]
    assert (card.name.text(), card.figure.text()) == ("Places", "48")
    assert sorted(card.fields) == ["district", "id", "type"] and list(card.fields)[-1] == "type"  # its keys first
    assert (card.said["district"].text(), card.said["type"].text()) == ("key", "Chart")
    assert [pill.text() for pill in drawn.pills] == ["key district", "key place"]
    assert drawn.pills[0].toolTip() == "Places.district holds Districts.id"
    assert (page.title.text(), page.words.text()) == (
        "What the panels read", "Click a widget to see the layers it reads and those that follow its choice.")


def test_everything_stands_where_the_plan_says_the_upper_panel_at_the_left(page):
    drawn = page.map
    plan = drawn.plan
    assert drawn.width() == plan.size[0] and drawn.minimumHeight() == plan.size[1]
    top, low = drawn.band_labels["m1"].geometry(), drawn.band_labels["m2"].geometry()
    assert top.left() < drawn.cards["D"].geometry().left() < drawn.cards["D"].geometry().right() < low.left()
    for layer, frame in drawn.cards.items():
        assert tuple(frame.geometry().getRect()) == plan.cards[layer]
    for key, row in drawn.node_buttons.items():
        assert tuple(row.geometry().getRect()) == plan.nodes[key]
    assert drawn.cards["D"].geometry().bottom() < drawn.cards["P"].geometry().top()  # each one under those above it
    assert len(plan.wires) == 4 and len(plan.bonds) == 2
    for pill, bond in zip(drawn.pills, plan.bonds):
        assert tuple(pill.geometry().getRect()) == bond.label and pill.width() >= pill.sizeHint().width()
        assert pill.geometry().left() < bond.path[0][0] < pill.geometry().right()  # on its line
        assert not any(pill.geometry().intersects(card.geometry()) for card in drawn.cards.values())
    drawn.grab()  # its boxes, its wires and its links are drawn without a fault


def test_a_widget_clicked_says_what_follows_its_choice_and_the_others_fade(page):
    drawn = page.map
    drawn.node_buttons["m1", "m1.w1"].click()  # the districts, by their name
    assert drawn.focus().row == "m1.w1" and drawn.node_buttons["m1", "m1.w1"].isChecked()
    assert drawn.touched() == ["D", "P", "V"]
    assert (page.title.text(), page.words.text()) == ("W1 chooses in Districts", "Follow: Places, Visits.")
    assert all(drawn.follows(bond.link) for bond in drawn.plan.bonds)  # its choice goes down both links
    drawn.grab()
    assert drawn.node_buttons["m1", "m1.w2"].graphicsEffect() is not None  # faded
    assert drawn.node_buttons["m1", "m1.w1"].graphicsEffect() is None
    assert all(card.graphicsEffect() is None and card.property("fm_touched") for card in drawn.cards.values())
    drawn.node_buttons["m1", "m1.w2"].click()  # a statistic of the places: it only shows
    assert not drawn.node_buttons["m1", "m1.w1"].isChecked()
    assert (page.title.text(), page.words.text()) == ("W2 shows", "It reads Places and changes nothing.")
    assert not any(drawn.follows(bond.link) for bond in drawn.plan.bonds)
    assert drawn.cards["D"].graphicsEffect() is not None and drawn.cards["P"].graphicsEffect() is None
    assert not any(pill.graphicsEffect() for pill in drawn.pills)  # the keys stay, as the lines of their links
    drawn.node_buttons["m1", "m1.w2"].click()  # clicked again: the whole map
    assert drawn.focus() is None and page.title.text() == "What the panels read"
    assert all(card.graphicsEffect() is None and not card.property("fm_touched") for card in drawn.cards.values())
    assert all(button.graphicsEffect() is None for button in drawn.node_buttons.values())


def test_a_choice_under_the_subject_of_its_duo_leads_up_to_it_and_no_higher(page):
    drawn = page.map
    drawn.click(("m2", "m2.w2"))  # the status of the visits, in a duo about the places
    assert drawn.drawn.subjects == {"m1": "P", "m2": "P"}
    assert drawn.touched() == ["V", "P"]
    assert (page.title.text(), page.words.text()) == ("W2 chooses in Visits", "Follow: Places.")
    assert drawn.cards["D"].graphicsEffect() is not None


def test_what_is_read_again_keeps_the_widget_clicked_and_draws_only_what_changed(page, pure):
    drawn = page.map
    drawn.click(("m1", "m1.w1"))
    button = drawn.node_buttons["m1", "m1.w1"]
    page.refresh()  # nothing changed: the same widgets
    assert drawn.node_buttons["m1", "m1.w1"] is button
    card = drawn.cards["P"]
    button.setFocus()
    page.source = lambda: (_drawn(pure), NAMES, dict(FIGURES, P="12"))
    page.refresh()  # the features of a layer only: its figure, on the same map
    assert drawn.cards["P"] is card and card.figure.text() == "12" and drawn.node_buttons["m1", "m1.w1"] is button
    kept = {key: drawn.node_buttons[key] for key in (("m1", "m1.w1"), ("m1", "m1.w2"), ("m2", "m2.w1"))}
    band, gone, pills = drawn.band_labels["m1"], drawn.node_buttons["m2", "m2.w2"], list(drawn.pills)
    other_band = drawn.band_labels["m2"]
    renamed = [dict(id="m1", title="Places", place="top", rows=[_row(1, "values", "D", "name"), _row(2, "stat", "P")]),
               dict(id="m2", title="Sorts", place="bottom", rows=[_row(1, "chart", "P", "type", "m2")])]
    page.source = lambda: (_drawn(pure, renamed), NAMES, dict(FIGURES, P="12"))
    page.refresh()  # a panel changed: only what changed is made again, the widget clicked still the one in view
    assert all(drawn.node_buttons[key] is button for key, button in kept.items())
    assert drawn.band_labels["m1"] is band and drawn.band_labels["m2"] is not other_band
    assert drawn.band_labels["m2"].text() == "Sorts, bottom" and ("m2", "m2.w2") not in drawn.node_buttons
    assert drawn.cards["D"] and "V" not in drawn.cards and drawn.pills == pills[:1]  # the link to Visits is gone
    assert drawn.focus().row == "m1.w1" and drawn.node_buttons["m1", "m1.w1"].isChecked()
    assert page.title.text() == "W1 chooses in Districts" and drawn.cards["P"].figure.text() == "12"
    _flush()
    assert all(child is not gone for child in drawn.findChildren(QtWidgets.QPushButton))  # its row is gone
    if page.isActiveWindow():  # the keyboard stays on the widget it was on (no active window off screen)
        assert drawn.node_buttons["m1", "m1.w1"].hasFocus()
    other = [dict(id="m1", title="Places", place="top", rows=[_row(1, "values", "V", "status")])]
    page.source = lambda: (_drawn(pure, other), NAMES, FIGURES)
    page.refresh()  # another widget under its name, as in another project: nothing clicked any more
    assert drawn.focus() is None and page.title.text() == "What the panels read"
    assert drawn.node_buttons["m1", "m1.w1"] is not button  # it reads another layer: made again
    drawn.click(("m1", "m1.w1"))
    lone = [dict(id="m2", title="Kinds", place="bottom", rows=[_row(1, "chart", "P", "type", "m2")])]
    page.source = lambda: (_drawn(pure, lone), NAMES, FIGURES)
    page.refresh()  # its panel is gone: nothing clicked any more
    assert drawn.focus() is None and list(drawn.cards) == ["P"] and not drawn.pills
    assert page.title.text() == "What the panels read"
    _flush()
    assert len(drawn.findChildren(QtWidgets.QPushButton)) == 1  # those of before are gone


def test_a_layer_renamed_makes_again_what_says_its_name_only(page, pure):
    drawn = page.map
    rows = {key: drawn.node_buttons[key] for key in drawn.node_buttons}
    cards, pills = dict(drawn.cards), list(drawn.pills)
    names = dict(NAMES, V="Calls")
    page.source = lambda: (_drawn(pure, names=names), names, FIGURES)
    page.refresh()
    assert drawn.node_buttons["m2", "m2.w2"] is not rows["m2", "m2.w2"]  # it says « on Calls »
    assert all(drawn.node_buttons[key] is rows[key] for key in rows if key != ("m2", "m2.w2"))
    assert drawn.cards["V"] is not cards["V"] and drawn.cards["V"].name.text() == "Calls"
    assert drawn.cards["D"] is cards["D"] and drawn.pills[0] is pills[0] and drawn.pills[1] is not pills[1]
    assert "Calls" in drawn.pills[1].toolTip()


def test_a_long_name_is_cut_in_its_row_and_in_its_layer_and_said_whole_in_a_tooltip(page, pure):
    long = "The places of the whole commune of the valley, with those of the villages around it"
    panels = [dict(id="m1", title=long, place="top", rows=[
        _row(1, "values", "P", "a_field_with_a_very_long_name_that_no_layer_shows_whole", title=long)])]
    names = dict(NAMES, P=long)
    page.source = lambda: (_drawn(pure, panels, names), names, FIGURES)
    page.refresh()
    _flush()
    drawn = page.map
    row, card, band = drawn.node_buttons["m1", "m1.w1"], drawn.cards["P"], drawn.band_labels["m1"]
    for line in (row.name, card.name, band, card.fields["a_field_with_a_very_long_name_that_no_layer_shows_whole"]):
        assert line.shown_text().endswith("\u2026") and line.shown_text() != line.text(), line.objectName()
    assert long in row.toolTip() and card.name.toolTip() == long and long in band.toolTip()
    assert row.width() == drawn.plan.nodes["m1", "m1.w1"][2] and card.width() == drawn.plan.cards["P"][2]
    drawn.grab()
    least = page.minimumSizeHint().width()
    drawn.click(("m1", "m1.w1"))  # what it says under the map is cut too: the window is no wider for a name
    _flush()
    assert page.title.text().startswith(long) and page.title.toolTip() == page.title.text()
    assert page.title.shown_text().endswith("\u2026") and page.title.width() <= page.told.width()
    assert page.minimumSizeHint().width() == least < 400


def test_a_long_key_is_cut_in_its_label_and_many_layers_under_one_make_the_map_scroll(page, view, pure):
    facets = importlib.import_module(PKG + ".core.modules.facets")
    key = "the_identifier_of_the_district_the_place_stands_in_since_the_last_census"
    layers = ["A"] + [f"C{number:02d}" for number in range(11)]
    links = [facets.Link("A", "id", layer, key) for layer in layers[1:]]
    names = {layer: layer for layer in layers}
    found = pure.build([dict(id="m1", title="All", place="top", rows=[
        _row(index, "stat", layer) for index, layer in enumerate(layers)])], {}, names, lambda asked: links)
    page.source = lambda: (found, names, {})
    page.resize(900, 600)
    page.refresh()
    _flush()
    drawn = page.map
    assert len(drawn.pills) == 11 and all(pill.width() <= view.PILL_MOST for pill in drawn.pills)
    assert drawn.pills[0].text().endswith("\u2026") and key in drawn.pills[0].toolTip()
    assert drawn.minimumWidth() == pure.least_width(found) > page.width()  # wider than the page: it scrolls
    assert drawn.width() == drawn.plan.size[0] == pure.least_width(found)
    assert page.area.horizontalScrollBar().maximum() > 0
    for layer, frame in drawn.cards.items():
        assert tuple(frame.geometry().getRect()) == drawn.plan.cards[layer]
    drawn.grab()


def test_the_padding_the_dock_gives_its_frames_and_labels_does_not_reach_the_map(view, pure):
    holder = QtWidgets.QWidget()
    holder.setObjectName("dockWidgetContents")
    holder.setStyleSheet("#dockWidgetContents QFrame { padding: 6px; border-radius: 6px; margin: 0px; }"
                         " QLabel { padding: 2px; }")  # resources/styles/default.qss
    column = QtWidgets.QVBoxLayout(holder)
    column.setContentsMargins(0, 0, 0, 0)
    page = view.RelationsPage(holder)
    column.addWidget(page)
    page.source = lambda: (_drawn(pure), NAMES, FIGURES)
    holder.resize(1100, 600)
    holder.show()
    _flush()
    try:
        drawn = page.map
        assert page.area.contentsRect() == page.area.rect()  # the map up to the edges of its tab
        card = drawn.cards["P"]
        assert card.contentsRect().adjusted(-1, -1, 1, 1) == card.rect()  # its border only
        line = card.fields["type"].parentWidget()
        assert line.height() == pure.FIELD and line.contentsRect().left() == 0 and line.contentsRect().width() == line.width()
        for text in (card.name, card.fields["type"], drawn.band_labels["m1"], drawn.node_buttons["m1", "m1.w1"].name,
                     page.title, page.words):
            assert text.contentsRect() == text.rect(), text.objectName()
        assert page.told.contentsRect().adjusted(-1, -1, 1, 1) == page.told.rect()
        drawn.grab()
    finally:
        holder.hide()
        holder.deleteLater()
        _flush()


def test_the_theme_of_the_dock_is_that_of_the_map(page, view, monkeypatch):
    light = dict(page.map.colours)
    design = importlib.import_module(PKG + ".ui.styles.mockup_design")
    monkeypatch.setattr(design, "plugin_is_dark", lambda _widget: True)
    page.restyle()
    assert page.map.colours == design.tokens(True) != light
    assert design.tokens(True)["fm_accent"] in page.styleSheet()
    written = []
    monkeypatch.setattr(page, "setStyleSheet", written.append)
    page.restyle()  # nothing changed: its sheet is not written again (each time is a pass over all its widgets)
    assert written == []
    monkeypatch.setattr(design, "plugin_is_dark", lambda _widget: False)
    page.restyle()
    assert len(written) == 1 and design.tokens(False)["fm_accent"] in written[0] and page.map.colours == light
    page.map.grab()


def test_no_panel_is_said_and_a_source_that_fails_leaves_the_map(page, pure):
    drawn = page.map
    cards = dict(drawn.cards)

    def closing():
        raise RuntimeError("the project is closing")
    page.source = closing
    page.refresh()  # what was drawn stays, as it was
    assert drawn.cards == cards and len(drawn.node_buttons) == 4 and page.title.text() == "What the panels read"
    page.source = lambda: None  # the dock without its panels yet
    page.refresh()
    assert drawn.cards == cards
    page.source = lambda: (_drawn(pure, []), NAMES, {})
    page.refresh()
    assert not drawn.node_buttons and not drawn.cards
    assert (page.title.text(), page.words.text()) == (
        "No panel yet", "The panels of the project and the layers they read are drawn here.")

    def broken():
        raise RuntimeError("the project is closing")
    page.source = broken
    page.refresh()
    assert page.title.text() == "No panel yet"
    page.source = lambda: None  # the dock without its panels yet
    page.refresh()
    assert page.title.text() == "No panel yet"


def test_a_link_around_the_layers_says_its_key_at_its_left_clear_of_the_layers_and_of_the_other_keys(page, pure):
    facets = importlib.import_module(PKG + ".core.modules.facets")
    links = [facets.Link("D", "id", "V", "district"), facets.Link("D", "id", "P", "district"),
             facets.Link("P", "id", "V", "place")]
    found = pure.build([dict(id="m1", title="All", place="top", rows=[
        _row(1, "stat", "V"), _row(2, "stat", "P"), _row(3, "values", "D", "name")])], {}, NAMES, lambda asked: links)
    page.source = lambda: (found, NAMES, FIGURES)
    page.refresh()
    _flush()
    drawn = page.map
    assert list(drawn.cards) == ["D", "P", "V"]  # the visits under both the layers they hold a key of
    around = next(index for index, bond in enumerate(drawn.plan.bonds) if len(bond.path) == 4)
    pill, bond = drawn.pills[around], drawn.plan.bonds[around]
    assert pill.toolTip() == "Visits.district holds Districts.id"
    assert tuple(pill.geometry().getRect()) == bond.label and pill.geometry().right() + 1 == bond.path[1][0] + 10
    boxes = [pill.geometry() for pill in drawn.pills]
    assert not [(one, other) for index, one in enumerate(boxes) for other in boxes[index + 1:] if one.intersects(other)]
    assert not [(box, layer) for box in boxes for layer, card in drawn.cards.items() if box.intersects(card.geometry())]
    drawn.click(("m1", "m1.w3"))  # the districts chosen, in a panel about the places: down the three links
    assert drawn.drawn.subjects == {"m1": "P"} and drawn.touched() == ["D", "P", "V"]
    assert all(drawn.follows(bond.link) for bond in drawn.plan.bonds)
    drawn.click(("m1", "m1.w2"))  # a figure of the places: through none
    assert not any(drawn.follows(bond.link) for bond in drawn.plan.bonds)
    drawn.grab()


def test_a_spatial_filter_is_wired_to_the_layers_it_filters_and_says_them(page, pure):
    names = dict(NAMES, B="Buildings")
    zone = dict(id="m1.w1", kind="spatial", layer_id="D", title="Zone", mode="multiple_selection", key="id", chosen=[1],
                targets=[dict(layer_id="B", layer_name="Buildings"), dict(layer_id="V", layer_name="Visits")])
    panels = [dict(id="m1", title="Where", place="top", rows=[zone, _row(2, "values", "P", "type")])]
    page.source = lambda: (_drawn(pure, panels, names), names, FIGURES)
    page.refresh()
    _flush()
    drawn = page.map
    wires = {wire.layer: wire.acts for wire in drawn.plan.wires if wire.row == "m1.w1"}
    assert wires == {"D": True, "B": True, "V": True}  # it chooses in the districts, and filters the two others
    drawn.click(("m1", "m1.w1"))
    assert (page.title.text(), page.words.text()) == ("Zone chooses in Districts", "Follow: Visits, Buildings.")
    assert not any(drawn.follows(bond.link) for bond in drawn.plan.bonds)  # by where they stand: through no link
    assert drawn.cards["P"].graphicsEffect() is not None and drawn.cards["B"].graphicsEffect() is None
    drawn.click(("m1", "m1.w2"))  # its duo is read by QGIS alone: the type of the places leads to no other layer
    assert (page.title.text(), page.words.text()) == ("W2 chooses in Places", "No other layer follows.")
    drawn.grab()


def test_a_map_that_cannot_be_drawn_is_said_once_and_read_again_only_as_it_shows(page, monkeypatch, caplog):
    tried = []

    def broken(*_args):
        tried.append(1)
        raise KeyError("a layer the plan does not know")
    monkeypatch.setattr(page.map, "show_map", broken)
    page.refresh()  # no error out of a slot
    assert "The map of the relations was not drawn" in caplog.text and tried == [1]
    page.changed()
    _wait(page)
    assert tried == [1] and not page._soon.isActive()  # not said again at each change
    page.hide()
    page.show()
    assert tried == [1, 1]  # tried again as it shows


def _wait(page, ms=None):
    QtTest.QTest.qWait(ms if ms is not None else page._soon.interval() + 100)


def test_a_change_of_what_it_draws_reads_the_map_again_once_and_only_while_it_shows(page, view, pure):
    read = []
    page.source = lambda: read.append(1) or (_drawn(pure), NAMES, FIGURES)
    assert view.READ_AFTER_MS <= 200
    for _change in range(3):
        page.changed()
    assert not read  # not at once: once the changes are over
    _wait(page)
    assert read == [1]
    _wait(page, 600)
    assert read == [1]  # no timer reads it again
    page.hide()
    page.changed()
    _wait(page)
    assert read == [1]  # hidden, nothing is read
    page.show()
    assert read == [1, 1]  # it reads as it shows


def test_the_layers_their_names_fields_features_and_the_relations_of_the_project_read_the_map_again(
        page, view, pure, monkeypatch):
    signal = QtCore.pyqtSignal if hasattr(QtCore, "pyqtSignal") else QtCore.Signal

    class Layer(QtCore.QObject):
        nameChanged = signal()
        dataSourceChanged = signal()
        subsetStringChanged = signal()
        dataChanged = signal()
        featureAdded = signal(int)
        featureDeleted = signal(int)
        afterCommitChanges = signal()
        afterRollBack = signal()
        attributeAdded = signal(int)
        attributeDeleted = signal(int)
        updatedFields = signal()

        def __init__(self, key):
            super().__init__()
            self.key = key

        def id(self):
            return self.key

    class Raster(QtCore.QObject):
        nameChanged = signal()

        def id(self):
            return "R"

    class Manager(QtCore.QObject):
        changed = signal()
        relationsLoaded = signal()

    class Project(QtCore.QObject):
        layersAdded = signal(list)
        layersRemoved = signal(list)

        def __init__(self, layers):
            super().__init__()
            self.manager, self.layers = Manager(), layers

        def relationManager(self):  # noqa: N802 - QGIS name
            return self.manager

        def mapLayers(self):  # noqa: N802 - QGIS name
            return {layer.id(): layer for layer in self.layers}

    drawn_layer, hidden, raster = Layer("P"), Layer("X"), Raster()  # P is drawn, X is not
    project = Project([drawn_layer, hidden, raster])
    read = []
    page.source = lambda: read.append(1) or (_drawn(pure), NAMES, FIGURES)
    page.watched = lambda: project
    page.hide()
    page.show()  # it follows the project once it shows
    assert read == [1]
    page.watch(project)  # once only

    def reads(change, wait=None):
        before = len(read)
        change()
        _wait(page, wait if wait is not None else view.READ_DATA_AFTER_MS + 150)
        return len(read) - before
    later = Layer("V")
    assert reads(drawn_layer.nameChanged.emit) == 1
    assert reads(raster.nameChanged.emit) == 1  # a raster is drawn too: its name
    assert reads(drawn_layer.subsetStringChanged.emit) == 1
    assert reads(drawn_layer.dataChanged.emit) == 1
    assert reads(lambda: drawn_layer.featureAdded.emit(3)) == 1  # edited in its buffer
    assert reads(lambda: drawn_layer.featureDeleted.emit(3)) == 1
    assert reads(drawn_layer.afterCommitChanges.emit) == 1
    assert reads(drawn_layer.afterRollBack.emit) == 1
    assert reads(lambda: drawn_layer.attributeDeleted.emit(2)) == 1
    assert reads(drawn_layer.updatedFields.emit) == 1  # out of the buffer: a field the provider gained
    assert reads(lambda: hidden.featureAdded.emit(1)) == 0  # a layer the map does not draw: nothing read
    assert reads(lambda: [drawn_layer.featureAdded.emit(n) for n in range(30)]) == 1  # a paste: once
    assert reads(project.manager.changed.emit) == 1
    assert reads(lambda: project.layersAdded.emit([later])) == 1
    assert reads(later.subsetStringChanged.emit) == 1  # a layer added is followed too (V is drawn)
    assert reads(lambda: project.layersRemoved.emit(["V"])) == 1 and "V" not in page._layers
    assert reads(lambda: (drawn_layer.nameChanged.emit(), drawn_layer.dataChanged.emit(),
                          project.manager.changed.emit())) == 1


def test_the_links_guessed_that_failed_are_read_again_when_they_are_due(page, view, pure, monkeypatch):
    ready_duos = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    due = [0.05]
    monkeypatch.setattr(ready_duos, "next_retry", lambda clock=None: due[0])
    monkeypatch.setattr(ready_duos, "RETRY", 0.05)
    read = []
    page.source = lambda: read.append(1) or (_drawn(pure), NAMES, FIGURES)
    page.refresh()
    assert read == [1]
    due[0] = None
    _wait(page, 300)
    assert read == [1, 1]  # read again once, when due; then nothing waits
    _wait(page, 300)
    assert read == [1, 1]


def test_the_map_never_comes_back_by_itself_sooner_than_it_should(page, view, pure, monkeypatch):
    """Third review of 29/12/2026, A: guesses due that a reading leaves as they are made it read again at once, ten times
    a second, for as long as the map showed."""
    ready_duos = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    monkeypatch.setattr(ready_duos, "next_retry", lambda clock=None: 0.0)
    read = []
    page.source = lambda: read.append(1) or (_drawn(pure), NAMES, FIGURES)
    page.refresh()
    assert page._retry.isActive() and page._retry.interval() >= ready_duos.RETRY * 1000
    _wait(page, 500)
    assert read == [1]
    monkeypatch.setattr(ready_duos, "next_retry", lambda clock=None: 40.0)
    page.refresh()
    assert page._retry.interval() >= 40000


def test_a_hidden_map_does_not_come_back_by_itself(page, view, pure, monkeypatch):
    """Fourth review of 29/12/2026: no test saw its timer go on under another tab, nor start there."""
    ready_duos = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    monkeypatch.setattr(ready_duos, "next_retry", lambda clock=None: 0.0)
    monkeypatch.setattr(ready_duos, "RETRY", 0.05)
    read = []
    page.source = lambda: read.append(1) or (_drawn(pure), NAMES, FIGURES)
    page.refresh()
    assert page._retry.isActive()
    page.hide()
    assert not page._retry.isActive()
    page.refresh()  # as the dock may ask, whatever shows
    assert not page._retry.isActive() and read == [1, 1]
    _wait(page, 400)
    assert read == [1, 1]
    page.show()
    _wait(page, 400)
    assert len(read) > 3  # it reads as it shows, then when it is due


@pytest.mark.parametrize("left", [1, 0])
def test_a_panel_taken_away_leaves_no_guess_to_wait_for(page, view, pure, monkeypatch, left):
    """Third review of 29/12/2026, A, from the panels of the dock to the timer of the page: a reading cut waits for its
    turn, then the map draws one layer, or none."""
    ready_duos = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    core, readings = importlib.import_module("qgis.core"), []

    class Layer:
        def __init__(self, name):
            self.name = lambda: NAMES[name]
            self.id = lambda: name
    layers = {name: Layer(name) for name in NAMES}
    rows = [_row(1, "values", "D", "name"), _row(2, "stat", "P")]
    panels = [dict(id="m1", title="Places", place="top", rows=rows)]
    project = types.SimpleNamespace(mapLayers=lambda: layers)
    dock = types.SimpleNamespace(_fm_modules=types.SimpleNamespace(_project=project, modules=lambda: panels))
    monkeypatch.setattr(core, "QgsVectorLayer", Layer, raising=False)
    monkeypatch.setattr(ready_duos, "_GUESSED", {})
    monkeypatch.setattr(ready_duos, "_state", lambda layer: (layer.id(),))
    monkeypatch.setattr(ready_duos, "_readable", lambda layer: True)
    monkeypatch.setattr(ready_duos.links, "stated", lambda found, project=None: {})
    monkeypatch.setattr(ready_duos.links, "between", lambda found, project=None: [])
    monkeypatch.setattr(ready_duos, "_guessing", lambda *args, **more: readings.append(1) or types.SimpleNamespace(
        sure=(), cut=True, reached=frozenset()))
    monkeypatch.setattr(view, "figures_of", lambda criteria, found: {})
    page.source = lambda: view.read_project(dock)
    page.refresh()
    assert readings == [1] and page._retry.isActive()
    del rows[left:]
    page.refresh()
    assert ready_duos.next_retry() is None and not page._retry.isActive() and readings == [1]


def test_tab_goes_through_the_map_in_the_order_it_is_drawn_after_a_widget_is_put_in_the_middle(editable, pure):
    drawn = editable.map
    panels = [dict(id="m1", title="Places", place="top",
                   rows=[_row(1, "values", "D", "name"), _row(3, "values", "P", "type"), _row(2, "stat", "P")]),
              dict(id="m2", title="Kinds", place="bottom",
                   rows=[_row(1, "chart", "P", "type", "m2"), _row(2, "values", "V", "status", "m2")])]
    editable.source = lambda: (_drawn(pure, panels), NAMES, FIGURES)
    editable.refresh()
    chain, widget = [], drawn.band_labels["m1"]
    for _step in range(6):
        chain.append(widget.objectName())
        widget = widget.nextInFocusChain()
        while not (widget.focusPolicy() & QtCore.Qt.FocusPolicy.TabFocus) or widget.parent() is not drawn:
            widget = widget.nextInFocusChain()
    assert chain == ["label_relations_band_m1", "pushButton_relations_widget_m1_w1", "pushButton_relations_widget_m1_w3",
                     "pushButton_relations_widget_m1_w2", "label_relations_band_m2", "pushButton_relations_widget_m2_w1"]


def test_a_map_that_fails_as_it_is_drawn_leaves_nothing_behind_and_is_drawn_whole_at_the_next_reading(
        page, view, pure, monkeypatch, caplog):
    drawn = page.map
    renamed = [dict(id="m1", title="Lieux", place="top", rows=[_row(1, "values", "D", "name"), _row(2, "stat", "P")])]
    page.source = lambda: (_drawn(pure, renamed), NAMES, FIGURES)
    place = view.relations_map.place

    def broken(*args, **kwargs):
        raise KeyError("a layer the plan does not know")
    monkeypatch.setattr(view.relations_map, "place", broken)
    page.refresh()
    _flush()
    assert "The map of the relations was not drawn" in caplog.text
    assert not drawn.node_buttons and not drawn.findChildren(QtWidgets.QPushButton)
    monkeypatch.setattr(view.relations_map, "place", place)
    page.hide()
    page.show()
    assert set(drawn.node_buttons) == {("m1", "m1.w1"), ("m1", "m1.w2")}
    drawn.resize(drawn.width() + 40, drawn.height())  # placed again: every row is known
    _flush()


def test_a_field_that_gains_or_loses_its_plus_makes_its_layer_again(page, pure):
    drawn = page.map
    takes = {"name"}
    drawn.addable = lambda layer, field: field in takes
    page.refresh()
    assert set(drawn.cards["D"].adds) == {"name"}
    takes.clear()  # the field left the layer: the same panels, the same map
    page.refresh()
    assert not drawn.cards["D"].adds


def test_the_legend_names_the_four_lines(view):
    legend = view.Legend()
    assert [(label.text(), kind) for label, kind in legend.samples] == [
        ("chooses", "chooses"), ("shows", "shows"), ("link of the project", "link"), ("guessed link", "guess")]
    assert legend.samples[3][0].objectName() == "label_relations_legend_guess"
    assert legend.samples[3][0].contentsMargins().left() == 30  # the room of its dotted line
    assert view._guessed_pen({"fm_text_muted": "#777777"}).style() == QtCore.Qt.PenStyle.DashLine
    legend.resize(legend.sizeHint())
    legend.grab()  # its lines are drawn without a fault
    legend.deleteLater()


# --- a link only guessed: dotted, its key a button that adds it to the project --------------------------------------

def _guessing(view, pure, declared):
    """A source whose stops bear the name of their district: a link only guessed, until ``declared`` holds it."""
    facets = importlib.import_module(PKG + ".core.modules.facets")
    links = [facets.Link("D", "id", "P", "district"), facets.Link("P", "id", "V", "place")]
    guess = facets.Link("D", "name", "S", "district")
    names = dict(NAMES, S="Stops")
    panels = [dict(id="m1", title="Places", place="top", rows=[_row(1, "values", "D", "name"), _row(2, "stat", "P")]),
              dict(id="m2", title="Kinds", place="bottom", rows=[_row(1, "chart", "P", "type", "m2"),
                                                                  _row(2, "values", "V", "status", "m2"),
                                                                  _row(3, "values", "S", "line", "m2")])]

    def source():
        every = links + declared
        return pure.build(panels, {"m1": "m2"}, names, lambda layers: [
            link for link in every if link.parent in layers and link.child in layers], None, lambda layers: [guess]), \
            names, dict(FIGURES, S="40")
    return source, guess


@pytest.fixture
def holding(monkeypatch, real_qt):  # noqa: F811 - fixture
    """``still_holds`` and ``still_added`` of the adapter: the links whose values no longer tell them (``stale``), the
    relations of the project (``declared``), those the user changed (``changed``)."""
    adapter = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    said = types.SimpleNamespace(stale=set(), declared=[], changed=set(), asked=[])

    def still_holds(link, project=None):
        said.asked.append(link)
        return link not in said.stale
    monkeypatch.setattr(adapter, "still_holds", still_holds)
    monkeypatch.setattr(adapter, "still_added", lambda link, made, project=None: link in said.declared
                        and link not in said.changed)
    return said


@pytest.fixture
def written(monkeypatch, holding):
    """``add_links`` and ``drop_links`` of the adapter, on a project in memory: (its links, what was asked)."""
    adapter = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    declared, asked = holding.declared, []

    def name(link):
        return f"filtermate_{link.parent}_{link.child}_{link.child_field}"

    def add_links(found, project=None):
        asked.append(("add", list(found), project))
        declared.extend(found)
        return [name(link) for link in found]

    def drop_links(made, project=None):
        asked.append(("drop", list(made), project))
        declared[:] = [link for link in declared if name(link) not in made]
    monkeypatch.setattr(adapter, "add_links", add_links)
    monkeypatch.setattr(adapter, "drop_links", drop_links)
    return declared, asked


def _key_of(drawn, link):
    return next(pill for pill, bond in zip(drawn.pills, drawn.plan.bonds) if bond.link == link)


def _apart(drawn):
    """The next click on a key is one of its own: not the second press of a double click."""
    drawn._pressed = None


def test_a_guessed_link_is_dotted_and_its_key_adds_it_to_the_relations_of_the_project(page, view, pure, written):
    declared, asked = written
    page.source, guess = _guessing(view, pure, declared)
    page.refresh()
    _flush()
    drawn = page.map
    assert drawn.drawn.guessed == (guess,) and guess not in drawn.drawn.links
    bond = drawn.plan.bonds[-1]
    assert bond.link == guess and bond.guessed and len(drawn.plan.bonds) == 3
    key = _key_of(drawn, guess)
    assert isinstance(key, QtWidgets.QPushButton) and key.objectName() == "button_relations_guess"
    assert key.text() == "district ?" and key.property("fm_relations") == "guess"
    assert key.cursor().shape() == QtCore.Qt.CursorShape.PointingHandCursor
    assert key.focusPolicy() == QtCore.Qt.FocusPolicy.TabFocus
    assert key.toolTip() == ("Guessed link: every value of district in Stops is a value of name in Districts. Click to "
                             "add it to the relations of the project.") and key.accessibleName() == key.toolTip()
    assert tuple(key.geometry().getRect()) == bond.label and key.width() >= key.fontMetrics().horizontalAdvance(
        key.text())
    others = [pill for pill in drawn.pills if pill is not key]
    assert [(type(pill).__name__, pill.objectName(), pill.text()) for pill in others] == [
        ("QLabel", "label_relations_key", "key district"), ("QLabel", "label_relations_key", "key place")]
    drawn.click(("m1", "m1.w1"))  # the districts chosen: the guess is not followed
    assert "S" not in drawn.touched() and not drawn.follows(guess)
    drawn.click(None)
    drawn.grab()  # its dotted line is drawn without a fault
    key.click()
    assert asked == []  # once the click is over: the map drawn again replaces the key clicked
    _flush()
    assert asked == [("add", [guess], None)]  # the open project, that of the panels
    assert guess in drawn.drawn.links and drawn.drawn.guessed == () and drawn.added == {
        guess: ["filtermate_D_S_district"]}
    added = _key_of(drawn, guess)
    assert isinstance(added, QtWidgets.QPushButton) and added.objectName() == "button_relations_added"
    assert added.text() == "key district" and not any(bond.guessed for bond in drawn.plan.bonds)
    assert added.toolTip() == ("Stops.district holds Districts.name\n"
                               "Added to the relations of the project. Click to take it back.")
    assert all(isinstance(pill, QtWidgets.QLabel) for pill in drawn.pills if pill is not added)  # not those of before
    drawn.click(("m1", "m1.w1"))
    assert "S" in drawn.touched() and drawn.follows(guess)  # a link of the project: the choice goes through it
    drawn.click(None)
    drawn.grab()
    added.click()  # within the time of a double click: the second press of the same gesture
    _flush()
    assert len(asked) == 1 and drawn.added
    _apart(drawn)
    added.click()
    _flush()
    assert asked[-1] == ("drop", ["filtermate_D_S_district"], None) and declared == [] and drawn.added == {}
    assert drawn.drawn.guessed == (guess,) and _key_of(drawn, guess).objectName() == "button_relations_guess"


def test_a_key_is_clicked_with_the_keyboard_too(page, view, pure, written):
    declared, asked = written
    page.source, guess = _guessing(view, pure, declared)
    page.refresh()
    _flush()
    key = _key_of(page.map, guess)
    key.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    _flush()
    held = key.hasFocus()  # not without an active window, off screen
    QtTest.QTest.keyClick(key, QtCore.Qt.Key.Key_Space)
    _flush()
    assert asked == [("add", [guess], None)]
    added = _key_of(page.map, guess)
    assert added is not key and added.objectName() == "button_relations_added"
    if held:  # the keyboard stays on the key of that link, now one of the project
        assert added.hasFocus()


def test_a_link_the_project_refuses_is_said_under_the_map_and_stays_guessed(page, view, pure, holding, monkeypatch,
                                                                            caplog):
    adapter = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    model = importlib.import_module(PKG + ".core.modules.model")
    page.source, guess = _guessing(view, pure, [])

    def refused(found, project=None):
        raise model.ModuleError("A layer of this link is no longer in the project.")
    monkeypatch.setattr(adapter, "add_links", refused)
    page.refresh()
    _flush()
    _key_of(page.map, guess).click()
    _flush()  # no error out of the slot
    assert (page.title.text(), page.words.text()) == (
        "This link was not added", "A layer of this link is no longer in the project.")
    assert page.map.drawn.guessed == (guess,) and not page.map.added
    assert "not added" not in caplog.text  # what the project refuses says itself: no trace in the log

    def broken(found, project=None):
        raise RuntimeError("wrapped C/C++ object of type QgsRelationManager has been deleted")
    monkeypatch.setattr(adapter, "add_links", broken)
    _apart(page.map)
    _key_of(page.map, guess).click()
    _flush()
    assert page.title.text() == "This link was not added" and "has been deleted" in page.words.text()
    assert "This link was not added" in caplog.text
    page.map.click(("m1", "m1.w1"))  # the next click says the map again
    assert page.title.text() == "W1 chooses in Districts"


@pytest.fixture
def window(view, pure, written):
    """A window of two tabs, the dashboard and the map: (the window, its tabs, the map, the dashboard, the guess)."""
    shown = QtWidgets.QWidget()
    stack = QtWidgets.QStackedWidget(shown)
    column = QtWidgets.QVBoxLayout(shown)
    column.addWidget(stack)
    page, dashboard = view.RelationsPage(stack), QtWidgets.QWidget(stack)
    stack.addWidget(dashboard)
    stack.addWidget(page)
    stack.setCurrentWidget(page)
    page.source, guess = _guessing(view, pure, written[0])
    shown.resize(1100, 600)
    shown.show()
    _flush()
    yield shown, stack, page, dashboard, guess
    shown.hide()
    shown.deleteLater()
    _flush()


def test_a_link_added_from_the_map_is_one_of_the_project_once_its_window_closes(window, written):
    declared, asked = written
    shown, stack, page, dashboard, guess = window
    _key_of(page.map, guess).click()
    _flush()
    assert _key_of(page.map, guess).objectName() == "button_relations_added"
    stack.setCurrentWidget(dashboard)  # the other tab of the window: it can still be taken back
    _flush()
    stack.setCurrentWidget(page)
    _flush()
    assert page.map.added and _key_of(page.map, guess).objectName() == "button_relations_added"
    shown.hide()  # the window closed
    _flush()
    shown.show()
    _flush()
    key = _key_of(page.map, guess)
    assert not page.map.added and isinstance(key, QtWidgets.QLabel) and key.text() == "key district"
    assert declared == [guess] and [kind for kind, *_rest in asked] == ["add"]  # still in the project


def test_a_window_closed_from_its_other_tab_takes_back_nothing_once_open_again(window, written):
    declared, asked = written
    shown, stack, page, dashboard, guess = window
    _key_of(page.map, guess).click()
    _flush()
    stack.setCurrentWidget(dashboard)
    _flush()
    shown.hide()  # closed from the dashboard: the map was not shown
    _flush()
    shown.show()
    stack.setCurrentWidget(page)
    _flush()
    assert not page.map.added and isinstance(_key_of(page.map, guess), QtWidgets.QLabel)
    page._take_back(guess)  # a click on a key drawn before: nothing taken back
    assert declared == [guess] and [kind for kind, *_rest in asked] == ["add"]


def test_a_key_clicked_as_its_window_closes_adds_a_link_it_cannot_take_back(window, written):
    declared, asked = written
    shown, _stack, page, _dashboard, guess = window
    _key_of(page.map, guess).click()
    shown.hide()  # before the click is over
    _flush()
    assert declared == [guess] and not page.map.added
    shown.show()
    _flush()
    assert isinstance(_key_of(page.map, guess), QtWidgets.QLabel)


def test_another_project_takes_back_nothing_the_map_added_to_the_last_one(page, view, pure, written):
    declared, asked = written
    adapter = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    page.source, guess = _guessing(view, pure, declared)
    page.refresh()
    _flush()
    _key_of(page.map, guess).click()
    _flush()
    added = _key_of(page.map, guess)
    assert page.map.added and added.objectName() == "button_relations_added"
    adapter.forget()  # the project cleared, then read: the same one, with this relation saved in it
    _apart(page.map)
    added.click()  # the key drawn before the map is read again
    _flush()
    assert declared == [guess] and [kind for kind, *_rest in asked] == ["add"] and not page.map.added
    assert isinstance(_key_of(page.map, guess), QtWidgets.QLabel)


def test_a_relation_the_user_changed_meanwhile_is_not_taken_back(page, view, pure, written, holding):
    declared, asked = written
    page.source, guess = _guessing(view, pure, declared)
    page.refresh()
    _flush()
    _key_of(page.map, guess).click()
    _flush()
    holding.changed.add(guess)  # another field pair, in the properties of the project
    _apart(page.map)
    _key_of(page.map, guess).click()
    _flush()
    assert declared == [guess] and [kind for kind, *_rest in asked] == ["add"] and not page.map.added
    assert isinstance(_key_of(page.map, guess), QtWidgets.QLabel)  # a link of the project as the others


def test_a_double_click_on_a_guessed_key_adds_the_link_once(window, written):
    declared, asked = written
    _shown, _stack, page, _dashboard, guess = window
    key = _key_of(page.map, guess)
    centre = key.geometry().center()
    key.click()  # the first press and release
    _flush()  # the map is drawn again before the second press comes
    under = page.map.childAt(centre)
    assert under is not key and under.objectName() == "button_relations_added"
    local = QtCore.QPointF(under.mapFrom(page.map, centre))
    seen = QtCore.QPointF(under.mapToGlobal(local.toPoint()))
    left, none = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton
    for kind, held in ((QtCore.QEvent.Type.MouseButtonDblClick, left), (QtCore.QEvent.Type.MouseButtonRelease, none)):
        QtWidgets.QApplication.sendEvent(under, QtGui.QMouseEvent(kind, local, seen, left, held,
                                                                  QtCore.Qt.KeyboardModifier.NoModifier))
    _flush()
    assert [kind for kind, *_rest in asked] == ["add"] and declared == [guess] and page.map.added
    QtTest.QTest.keyClick(_key_of(page.map, guess), QtCore.Qt.Key.Key_Space)  # Space struck again at once
    _flush()
    assert [kind for kind, *_rest in asked] == ["add"]


def test_a_link_its_values_no_longer_tell_is_not_written_and_is_said(page, view, pure, written, holding):
    declared, asked = written
    page.source, guess = _guessing(view, pure, declared)
    page.refresh()
    _flush()
    holding.stale.add(guess)  # a stop edited since: its district is none of the districts
    _key_of(page.map, guess).click()
    _flush()
    assert holding.asked == [guess] and asked == [] and not page.map.added  # read again, nothing written
    assert (page.title.text(), page.words.text()) == ("This link was not added",
                                                      "The values of its two layers no longer tell it.")


def test_a_click_that_adds_nothing_says_so(page, view, pure, holding, monkeypatch):
    adapter = importlib.import_module(PKG + ".adapters.modules.ready_duos")
    page.source, guess = _guessing(view, pure, [])
    monkeypatch.setattr(adapter, "add_links", lambda found, project=None: [])  # its id taken, or declared meanwhile
    page.refresh()
    _flush()
    _key_of(page.map, guess).click()
    _flush()
    assert (page.title.text(), page.words.text()) == ("This link was not added", "Stops.district holds Districts.name")
    assert not page.map.added and page.map.drawn.guessed == (guess,)


def test_without_the_panels_of_the_dock_nothing_is_read(view):
    assert view.read_project(None) is None and view.read_project(object()) is None


# --- its widgets edited, in the panels window (lot 6, Relations palier A) ---------------------------------------------

def _mouse(widget, kind, button=None):
    """A mouse event of the left button in the middle of ``widget``."""
    place = QtCore.QPoint(widget.width() // 2, widget.height() // 2)
    held = QtCore.Qt.MouseButton.NoButton if kind == QtCore.QEvent.Type.MouseButtonRelease else (
        QtCore.Qt.MouseButton.LeftButton)
    QtWidgets.QApplication.instance().sendEvent(widget, QtGui.QMouseEvent(
        kind, QtCore.QPointF(place), QtCore.QPointF(widget.mapToGlobal(place)), button or QtCore.Qt.MouseButton.LeftButton,
        held, QtCore.Qt.KeyboardModifier.NoModifier))


def _double_click(widget):
    """As the window system gives it: pressed, let go, pressed again as a double click, let go."""
    for kind in (QtCore.QEvent.Type.MouseButtonPress, QtCore.QEvent.Type.MouseButtonRelease,
                 QtCore.QEvent.Type.MouseButtonDblClick, QtCore.QEvent.Type.MouseButtonRelease):
        _mouse(widget, kind)
    _flush()


@pytest.fixture
def editable(view, pure):
    """The map edits its widgets, as in the panels window; no panel of a dock behind it here."""
    page = view.RelationsPage()
    page.resize(1100, 600)
    page.edit_with(types.SimpleNamespace(dock=types.SimpleNamespace(), members=[], board=None))
    page.source = lambda: (_drawn(pure), NAMES, FIGURES)
    page.show()
    _flush()
    yield page
    page.hide()
    page.deleteLater()
    _flush()


def test_out_of_the_panels_window_a_widget_has_no_menu_and_a_double_click_clicks_it_twice(page):
    row = page.map.node_buttons["m1", "m1.w1"]
    asked = []
    page.map.edit_asked.connect(asked.append)
    assert row.more is None and page.widget_menu("m1", "m1.w1") is None
    _double_click(row)
    assert asked == [] and page.map.focus() is None  # in view, then the whole map: as before


def test_a_widget_has_its_more_while_pointed_clicked_or_with_the_keyboard_and_it_opens_its_menu(editable):
    drawn = editable.map
    row = drawn.node_buttons["m1", "m1.w1"]
    menus = []
    drawn.menu_asked.connect(lambda key, place: menus.append(key))
    more = row.more
    assert more is not None and more.isHidden() and more.text() == "⋯" and more.toolTip() == "More"
    QtWidgets.QApplication.instance().sendEvent(row, QtCore.QEvent(QtCore.QEvent.Type.Enter))
    assert more.isVisible()
    QtWidgets.QApplication.instance().sendEvent(row, QtCore.QEvent(QtCore.QEvent.Type.Leave))
    assert more.isHidden()
    width = row.name.contentsRect().width()  # its room kept: the name is cut at the same place, shown or not
    row.click()  # in view: its "⋯" stays
    _flush()
    assert drawn.focus().row == "m1.w1" and more.isVisible() and row.name.contentsRect().width() == width
    more.click()
    row.customContextMenuRequested.emit(QtCore.QPoint(4, 4))  # a right click, the key of the menu
    assert menus == [("m1", "m1.w1"), ("m1", "m1.w1")]
    row.click()
    _flush()
    assert drawn.focus() is None and more.isHidden()
    assert editable.widget_menu("m1", "m1.w1") is None  # no panel of the project behind it: nothing to offer


def test_a_double_click_edits_the_widget_and_leaves_it_in_view_a_click_only_brings_it_into_view(editable):
    drawn = editable.map
    asked, focused = [], []
    drawn.edit_asked.connect(asked.append)
    drawn.focus_changed.connect(lambda: focused.append(drawn.focus().row if drawn.focus() else None))
    row = drawn.node_buttons["m2", "m2.w1"]
    _mouse(row, QtCore.QEvent.Type.MouseButtonPress)
    _mouse(row, QtCore.QEvent.Type.MouseButtonRelease)
    _flush()
    assert drawn.focus().row == "m2.w1" and asked == [] and focused == ["m2.w1"]  # a click: as before
    assert editable.title.text() == "W1 chooses in Places"
    _double_click(drawn.node_buttons["m1", "m1.w1"])
    assert asked == [("m1", "m1.w1")] and drawn.focus().row == "m1.w1" and focused == ["m2.w1", "m1.w1"]
    assert drawn.node_buttons["m1", "m1.w1"].isChecked()


# --- its panels, a widget on a field, what the filter of a layer keeps (lot 6, Relations palier A) ------------------------

def _context_key(widget):
    """The key of the menu struck on ``widget``, as the window system gives it."""
    QtWidgets.QApplication.instance().sendEvent(widget, QtGui.QContextMenuEvent(
        QtGui.QContextMenuEvent.Reason.Keyboard, QtCore.QPoint(2, 2), widget.mapToGlobal(QtCore.QPoint(2, 2))))


def test_out_of_the_panels_window_a_panel_has_no_menu_and_a_field_no_plus(page):
    drawn = page.map
    assert not drawn.band_more and page.panel_menu("m1") is None and page.field_menu("D", "name") is None
    assert drawn.band_labels["m1"].focusPolicy() == QtCore.Qt.FocusPolicy.NoFocus
    assert not any(card.adds for card in drawn.cards.values())


def test_a_panel_has_its_more_and_its_name_opens_its_menu_by_a_right_click_and_by_the_key_of_the_menu(editable):
    drawn = editable.map
    asked = []
    drawn.panel_menu_asked.connect(lambda panel, place: asked.append(panel))
    assert sorted(drawn.band_more) == ["m1", "m2"]
    more, label = drawn.band_more["m1"], drawn.band_labels["m1"]
    assert more.text() == "⋯" and more.toolTip() == "More" and more.isVisible()
    assert label.geometry().right() < more.geometry().left() and label.text() == "Places, top"
    assert more.geometry().top() == label.geometry().top() and more.height() == label.height()
    assert label.focusPolicy() == QtCore.Qt.FocusPolicy.TabFocus  # Tab gives it the keyboard, for the key of the menu
    more.click()
    label.customContextMenuRequested.emit(QtCore.QPoint(4, 4))  # a right click on its name
    _context_key(drawn.band_labels["m2"])
    assert asked == ["m1", "m1", "m2"]
    assert editable.panel_menu("m1") is None  # no panel of the project behind it: nothing to offer


def test_the_name_of_a_panel_keeps_the_keyboard_when_the_map_is_drawn_again(editable, pure):
    drawn = editable.map
    drawn.band_labels["m2"].setFocus()
    renamed = [dict(id="m1", title="Places", place="top", rows=[_row(1, "values", "D", "name")]),
               dict(id="m2", title="Sorts", place="bottom", rows=[_row(1, "chart", "P", "type", "m2")])]
    editable.source = lambda: (_drawn(pure, renamed), NAMES, FIGURES)
    editable.refresh()
    assert drawn.band_labels["m2"].text() == "Sorts, bottom" and sorted(drawn.band_more) == ["m1", "m2"]
    if editable.isActiveWindow():  # no active window off screen
        assert drawn.band_labels["m2"].hasFocus()


def test_a_field_that_takes_a_widget_has_its_plus_which_asks_for_one(view, pure):
    page = view.RelationsPage()
    page.resize(1100, 600)
    page.edit_with(types.SimpleNamespace(dock=types.SimpleNamespace(), members=[], board=None))
    assert page.map.addable("P", "type") is False  # no panel of a project behind it: no field takes a widget
    page.map.addable = lambda layer, field: True  # every field takes one, said the panels
    page.source = lambda: (_drawn(pure), NAMES, FIGURES)
    page.show()
    _flush()
    try:
        card = page.map.cards["P"]
        # Not on the keys of the link (P.district, D.id), which a widget would list from the whole table
        assert sorted(card.adds) == ["type"] and sorted(page.map.cards["D"].adds) == ["name"]
        plus = card.adds["type"]
        assert plus.text() == "+" and plus.toolTip() == "Add a widget on type" and plus.accessibleName() == plus.toolTip()
        assert plus.focusPolicy() == QtCore.Qt.FocusPolicy.TabFocus
        assert plus.geometry().left() > card.said["type"].geometry().left()  # at the right of the line
        asked = []
        page.map.field_add_asked.connect(lambda key, place: asked.append(key))
        plus.click()
        _flush()  # its answer waits for the end of the click: nothing to answer here, no panel behind the map
        assert asked == [("P", "type")] and page.map.cards["P"] is card
    finally:
        page.hide()
        page.deleteLater()
        _flush()


def test_a_card_says_what_the_filter_of_its_layer_keeps_of_its_features(view):
    band_words = importlib.import_module(PKG + ".core.modules.band_words")
    told = []

    class Criteria:
        def counted(self, layers):
            told.append(layers)
            return [band_words.Counted("P", "Places", "12", "48"), band_words.Counted("V", "Visits", "310")]
    layers = [object(), object()]
    assert view.figures_of(Criteria(), layers) == {"P": "12 of 48", "V": "310"} and told == [layers]
    assert view.figures_of(None, layers) == {}  # nothing counts them: nothing is said, nothing is asked


def test_the_widget_a_field_suits_is_the_one_the_form_proposes(real_qt):  # noqa: F811 - fixture
    rows = importlib.import_module(PKG + ".adapters.modules.rows")

    class Field:
        def __init__(self, name, numeric=False, days=False):
            self._name, self._numeric, self._days = name, numeric, days

        def name(self):
            return self._name

        def isNumeric(self):  # noqa: N802 - QGIS name
            return self._numeric

        def type(self):
            return 14 if self._days else 6 if self._numeric else 10  # a date, a number, a text

    layer = types.SimpleNamespace(fields=lambda: [Field("depth", numeric=True), Field("opened", days=True),
                                                  Field("label")])
    assert [rows.proposed_kind(layer, name) for name in ("depth", "opened", "label", "gone")] == [
        "range", "period", "values", "values"]


def _pull(widget, by=40):
    """The left button pressed in ``widget``, then the pointer moved ``by`` to the right, the button held."""
    start = QtCore.QPoint(5, widget.height() // 2)
    for kind, place, button in ((QtCore.QEvent.Type.MouseButtonPress, start, QtCore.Qt.MouseButton.LeftButton),
                                (QtCore.QEvent.Type.MouseMove, start + QtCore.QPoint(by, 0),
                                 QtCore.Qt.MouseButton.NoButton)):
        QtWidgets.QApplication.instance().sendEvent(widget, QtGui.QMouseEvent(
            kind, QtCore.QPointF(place), QtCore.QPointF(widget.mapToGlobal(place)), button,
            QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier))


def test_the_other_fields_of_a_layer_are_under_a_fold_each_one_with_its_plus_and_dragged(editable, pure):
    drawn = editable.map
    drawn.others = lambda layer, card: ("kind", "opened") if layer == "P" else ()
    editable.refresh()  # the same panels and layers: a layer with fields more gets its fold
    card = drawn.cards["P"]
    assert card.fold is not None and card.fold.text() == "2 other fields" and "kind" not in card.lines
    assert drawn.cards["D"].fold is None
    tall = card.height()
    card.fold.click()
    _flush()
    card = drawn.cards["P"]
    assert card.unfolded and set(card.adds) >= {"kind", "opened"} and "kind" in card.lines
    assert drawn.plan.cards["P"][3] == tall + 2 * pure.FIELD
    asked = []
    drawn.drag = lambda dragged, source: asked.append((dragged, source))
    line = card.lines["kind"]
    _pull(line)
    _flush()
    assert asked == [(("field", "P", "kind"), line)]
    editable.refresh()  # read again: still unfolded
    assert drawn.cards["P"].unfolded
    drawn.cards["P"].fold.click()
    _flush()
    assert not drawn.cards["P"].unfolded and drawn.plan.cards["P"][3] == tall


def test_a_widget_pressed_and_moved_further_than_a_click_is_dragged_a_click_stays_a_click(editable):
    drawn = editable.map
    asked = []
    drawn.drag = lambda dragged, source: asked.append((dragged, source))
    button = drawn.node_buttons["m1", "m1.w1"]
    QtTest.QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
    assert not asked and drawn.focus().row == "m1.w1"
    _pull(button, 1)
    assert not asked  # not further than a click
    _pull(button)
    _flush()
    assert asked == [(("widget", "m1", "m1.w1"), button)] and not button.isDown()


def _walk(start, count):
    """The widgets Tab goes to from ``start``, ``count`` steps of the chain of Qt."""
    out, widget = [], start
    for _ in range(count):
        widget = widget.nextInFocusChain()
        if widget.focusPolicy() & QtCore.Qt.FocusPolicy.TabFocus and widget.isVisible():
            out.append(widget)
    return out


def test_tab_goes_through_a_layer_unfolded_where_it_stands_on_the_map(editable):
    drawn = editable.map
    drawn.others = lambda layer, card: ("kind", "opened") if layer in ("P", "D") else ()
    editable.refresh()

    def chain():
        out = []
        for band in drawn.drawn.bands():
            out += [drawn.band_labels[band.panel]] if band.panel in drawn.band_labels else []
            out += [drawn.node_buttons[band.panel, node.row] for node in band.nodes]
        for card in drawn.drawn.cards:
            frame = drawn.cards[card.layer]
            out += [frame.adds[field.name] for field in card.fields if field.name in frame.adds]
            out += [frame.fold] if frame.fold is not None else []
            out += [frame.adds[name] for name in frame.others if name in frame.adds]
        out += [pill for pill in drawn.pills if isinstance(pill, QtWidgets.QPushButton)]
        return [widget for widget in out if widget.focusPolicy() & QtCore.Qt.FocusPolicy.TabFocus]
    drawn.cards[drawn.drawn.cards[0].layer].fold.click()  # the first layer: its card made again
    _flush()
    expected = chain()
    walked = []
    for widget in (item for item in _walk(expected[0].previousInFocusChain(), 2000) if item in expected):
        if widget in walked:
            break
        walked.append(widget)
    assert walked == expected


def test_a_button_let_go_drags_nothing_when_the_pointer_moves_on(editable):
    drawn = editable.map
    asked = []
    drawn.drag = lambda dragged, source: asked.append((dragged, source))
    button = drawn.node_buttons["m1", "m1.w1"]
    start = QtCore.QPoint(5, button.height() // 2)
    for kind, place, buttons in ((QtCore.QEvent.Type.MouseButtonPress, start, QtCore.Qt.MouseButton.LeftButton),
                                 (QtCore.QEvent.Type.MouseButtonRelease, start, QtCore.Qt.MouseButton.NoButton),
                                 (QtCore.QEvent.Type.MouseMove, start + QtCore.QPoint(40, 0),
                                  QtCore.Qt.MouseButton.LeftButton)):
        QtWidgets.QApplication.instance().sendEvent(button, QtGui.QMouseEvent(
            kind, QtCore.QPointF(place), QtCore.QPointF(button.mapToGlobal(place)), QtCore.Qt.MouseButton.LeftButton,
            buttons, QtCore.Qt.KeyboardModifier.NoModifier))
    _flush()
    assert not asked and button._pressed_at is None


def test_the_other_fields_of_a_layer_leave_out_its_key_and_what_no_widget_reads(editable, monkeypatch):
    def field(name, kind, type_name):
        return types.SimpleNamespace(name=lambda: name, type=lambda: kind, typeName=lambda: type_name)

    class Fields(list):
        def at(self, index):
            return self[index]
    fields = Fields([field("fid", 4, "Integer64"), field("label", 10, "String"), field("depth", 6, "Real"),
                     field("tags", 11, "StringList"), field("doc", 8, "Map"), field("raw", 12, "Binary"),
                     field("meta", 10, "jsonb"), field("shape", 10, "geography"), field("blob", 10, "BLOB"),
                     field("items", types.SimpleNamespace(value=9), "List"), field("name", 10, "String")])
    layer = types.SimpleNamespace(fields=lambda: fields, primaryKeyAttributes=lambda: [0, 99])
    monkeypatch.setattr(editable, "_vector_layer", lambda key: layer if key == "Zones" else None)
    card = types.SimpleNamespace(fields=[types.SimpleNamespace(name="label")])
    assert editable._others_of("Zones", card) == ("depth", "name")  # not its key, nor what no widget reads
    assert editable._others_of("Gone", card) == ()
    layer.primaryKeyAttributes = lambda: []
    assert editable._others_of("Zones", card) == ("fid", "depth", "name")
    fields[0].isNumeric = lambda: False  # a key that means something (a code of a town): among the others
    layer.primaryKeyAttributes = lambda: [0]
    assert editable._others_of("Zones", card) == ("fid", "depth", "name")


def test_a_field_line_double_clicked_drags_nothing_when_the_pointer_moves_on(editable):
    drawn = editable.map
    drawn.others = lambda layer, card: ("kind", "opened") if layer == "P" else ()
    editable.refresh()
    drawn.cards["P"].fold.click()
    _flush()
    asked = []
    drawn.drag = lambda dragged, source: asked.append((dragged, source))
    line = drawn.cards["P"].lines["kind"]
    start = QtCore.QPoint(5, line.height() // 2)
    left, none = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.NoButton
    for kind, place, button, buttons in (
            (QtCore.QEvent.Type.MouseButtonPress, start, left, left),
            (QtCore.QEvent.Type.MouseButtonRelease, start, left, none),
            (QtCore.QEvent.Type.MouseButtonDblClick, start, left, left),
            (QtCore.QEvent.Type.MouseMove, start + QtCore.QPoint(40, 0), none, left)):
        QtWidgets.QApplication.instance().sendEvent(line, QtGui.QMouseEvent(
            kind, QtCore.QPointF(place), QtCore.QPointF(line.mapToGlobal(place)), button, buttons,
            QtCore.Qt.KeyboardModifier.NoModifier))
    _flush()
    assert not asked
