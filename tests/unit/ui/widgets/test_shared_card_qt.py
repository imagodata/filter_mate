"""Several widgets of a panel in one card (ui/widgets/shared_card.py)."""
import types
from unittest.mock import Mock

import pytest

from . import test_module_tab_qt as support

real_qt = support.real_qt
QtCore, QtWidgets, kinds, model = support.QtCore, support.QtWidgets, support.kinds, support.model
pytestmark = pytest.mark.unit


def _row(number, kind="stat", title="", card="", **args):
    base = dict(id=f"m1.w{number}", kind=kind, layer_id=args.pop("layer", "L"), layer_name="Places", title=title,
                field=args.pop("field", ""), show_title=True)
    if card:
        base["card"] = card
    return kinds.get(kind).make(base, **args)


def _figures(count=4, card="In figures", **args):
    return [_row(number, title=f"n{number}", card=card, **args) for number in range(1, count + 1)]


def _panel(rows):
    return dict(model.make_module([], "Places"), rows=rows)


@pytest.fixture
def show():
    made = []

    def show(rows, width=320):
        tab = support.tab_module.ModuleTab(_panel(rows), types.SimpleNamespace(set_button_icon=Mock()))
        tab.resize(width, 500)
        tab.show()
        _turn()
        made.append(tab)
        return tab
    yield show
    for tab in made:
        tab.close()
        tab.deleteLater()


def _turn():
    for _ in range(4):
        support._APP.processEvents()


def _column(tab):
    return [tab._values.itemAt(index).widget() for index in range(tab._values.count())
            if tab._values.itemAt(index).widget() is not None]


def _labels(widget):
    return [label.text() for label in widget.findChildren(QtWidgets.QLabel)
            if label.isVisibleTo(widget) and label.text()]


def test_the_rows_of_a_card_follow_one_another():
    rows = [dict(id="a", card="X"), dict(id="b", card="X"), dict(id="c"), dict(id="d", card="X"),
            dict(id="e", card="Y")]
    assert model.shared_cards(rows) == [("X", ["a", "b"]), ("X", ["d"]), ("Y", ["e"])]


def test_the_name_of_a_card_is_kept_with_its_row():
    def read(row):
        return model.parse(model.dumps([_panel([row])]))[0][0]["rows"][0]
    assert read(_row(1, card="  In figures "))["card"] == "In figures"
    assert "card" not in read(dict(_row(1), card=3)) and "card" not in read(_row(1))


def test_a_code_is_not_the_title_of_a_card():
    """2026-12-18: an agent named its cards « a », « b », « c », and the letter stood above the figures."""
    assert [model.card_title(name) for name in ("a", "C", "1", "12", " b ", "", None)] == [""] * 7
    for name in ("In figures", "CO2", "ab", "Été", "a b", "2026", "A7", "Q1", "100", "é", "水", "Ω"):
        assert model.card_title(name) == name


def test_a_card_named_by_a_code_has_the_title_of_what_it_holds(show):
    rows = _figures(3, card="c") + [_row(4, "range", title="Rating", card="b", field="n", minimum=0, maximum=5),
                                    _row(5, title="Places", card="b")]
    tab = show(rows)
    figures, mixed = _column(tab)
    assert figures.title() == "In figures" and figures.accessibleName() == "In figures"
    assert [tab.control(f"m1.w{n}").name.text() for n in range(1, 4)] == ["n1", "n2", "n3"]
    assert mixed.title() == "" and mixed.accessibleName() == "Rating, Places"  # its widgets say what they are
    assert figures.isAncestorOf(tab.control("m1.w3")) and mixed.isAncestorOf(tab.control("m1.w5"))
    assert [name for name, _holder in tab.jump_rows()] == ["In figures", "Rating, Places"]
    tab.set_module(_panel(rows))
    assert _column(tab) == [figures, mixed]  # asked again, the same cards


def test_figures_of_one_card_stand_under_its_name_in_two_columns(show):
    tab = show(_figures() + [_row(5, "range", title="Rating", field="n", minimum=0, maximum=5)])
    card, rating = _column(tab)
    assert card.title() == "In figures" and card.is_card() and card.isVisible()
    assert rating is tab._views["m1.w5"][3] and rating.title() == "Rating"
    assert all(tab._views[f"m1.w{n}"][3].isHidden() for n in range(1, 5))
    figures = [tab.control(f"m1.w{n}") for n in range(1, 5)]
    assert all(card.isAncestorOf(control) and control.isVisible() for control in figures)
    places = [control.mapTo(card, QtCore.QPoint()) for control in figures]
    assert places[0].y() == places[1].y() < places[2].y() == places[3].y()
    assert places[0].x() == places[2].x() < places[1].x() == places[3].x()
    assert [control.name.text() for control in figures] == ["n1", "n2", "n3", "n4"]
    assert [name for name, _widget in tab._held_rows()] == [card.objectName(), rating.objectName()]
    assert tab.jump_rows()[0] == ("In figures", card)


def test_three_figures_stand_in_one_line_where_they_have_the_room(show):
    tab = show(_figures(3))
    tops = {tab.control(f"m1.w{n}").mapTo(tab, QtCore.QPoint()).y() for n in range(1, 4)}
    assert len(tops) == 1
    tab.resize(200, 500)
    _turn()
    tops = {tab.control(f"m1.w{n}").mapTo(tab, QtCore.QPoint()).y() for n in range(1, 4)}
    assert len(tops) == 2


def test_another_widget_takes_the_width_its_name_above_it(show):
    tab = show([_row(1, "range", title="Rating", card="Quality", field="n", minimum=0, maximum=5),
                _row(2, title="Places", card="Quality")])
    (card,) = _column(tab)
    assert "Rating" in _labels(card) and "Places" in _labels(card)
    assert tab.control("m1.w1").width() > 250


def test_a_choice_keeps_the_controls_where_they_are(show):
    rows = [_row(1, "range", title="Rating", card="Quality", field="n", minimum=0, maximum=5), *_figures(0),
            _row(2, title="Places", card="Quality")]
    tab = show(rows)
    card, control = _column(tab)[0], tab.control("m1.w1")
    chosen = dict(rows[0], low=2)
    control.applied = chosen
    tab.set_module(_panel([chosen, rows[1]]))
    assert _column(tab) == [card] and tab.control("m1.w1") is control and card.isAncestorOf(control)


def test_the_widgets_are_apart_while_the_panel_is_edited(show):
    tab = show(_figures())
    card = _column(tab)[0]
    tab.set_editing(True)
    assert _column(tab) == [tab._views[f"m1.w{n}"][3] for n in range(1, 5)] and not tab.cards.cards()
    for number in range(1, 5):
        _button, control, error, holder = tab._views[f"m1.w{number}"]
        assert holder.isVisible() and holder.layout().indexOf(control) >= 0
        assert holder.layout().indexOf(error) == holder.layout().indexOf(control) + 1
        assert control.name.isHidden()  # the row says it
    assert card.isHidden()
    tab.set_editing(False)
    (card,) = _column(tab)
    assert card.title() == "In figures" and tab.control("m1.w4").isVisible()


def test_a_panel_in_rows_has_no_shared_card(show):
    tab = show(_figures())
    tab.set_module(dict(_panel(_figures()), layout="rows"))
    assert not tab.cards.cards() and all(view[3].isVisible() for view in tab._views.values())
    tab.set_module(_panel(_figures()))
    assert len(tab.cards.cards()) == 1


def test_a_widget_that_leaves_the_card_goes_back_to_its_own(show):
    rows = _figures()
    tab = show(rows)
    tab.set_module(_panel(rows[:3] + [_row(4, title="n4")]))
    card, alone = _column(tab)
    assert tab.cards.rows_of(card) == ["m1.w1", "m1.w2", "m1.w3"]
    assert alone is tab._views["m1.w4"][3] and alone.isVisible() and alone.title() == "n4"
    assert alone.isAncestorOf(tab.control("m1.w4")) and tab.control("m1.w4").isVisible()


def test_a_removed_or_changed_widget_leaves_the_others_in_the_card(show):
    rows = _figures()
    tab = show(rows)
    tab.set_module(_panel(rows[1:]))
    (card,) = _column(tab)
    assert tab.cards.rows_of(card) == ["m1.w2", "m1.w3", "m1.w4"]
    changed = dict(rows[1], title="Places")
    tab.set_module(_panel([changed] + rows[2:]))
    (card,) = _column(tab)
    assert tab.control("m1.w2").name.text() == "Places" and card.isAncestorOf(tab.control("m1.w2"))


def test_the_card_folds_and_the_panel_keeps_it(show):
    tab = show(_figures())
    card, told = _column(tab)[0], []
    if not hasattr(card, "setCollapsed"):
        pytest.skip("a group box without a fold: the bench checks it")
    tab.changed.connect(told.append)
    card.setCollapsed(True)
    assert told and told[-1]["id"] == "m1.w1" and told[-1]["collapsed"]


def test_a_folded_card_hides_its_widgets(show):
    rows = _figures(2)
    tab = show([dict(rows[0], collapsed=True), rows[1]])
    (card,) = _column(tab)
    assert not tab.control("m1.w1").isVisible() and not tab.control("m1.w2").isVisible()
    assert tab._shown_controls() == []
    tab.set_module(_panel(rows))
    assert tab.control("m1.w1").isVisible() and len(tab._shown_controls()) == 2


def test_a_setting_with_its_button_stays_out_of_the_card(show, monkeypatch):
    monkeypatch.setattr(kinds, "switched", lambda name: name == "range")
    rows = [_row(n, "range", title=f"r{n}", card="Both", field=f"f{n}", minimum=0, maximum=5) for n in (1, 2)]
    tab = show(rows)
    assert not tab.cards.cards() and len(_column(tab)) == 2


def test_an_error_is_said_under_its_widget_in_the_card(show):
    tab = show(_figures(2))
    tab.set_error("m1.w2", "Its layer is gone")
    _turn()
    (card,) = _column(tab)
    assert "Its layer is gone" in _labels(card)


def test_the_card_names_the_layer_all_its_widgets_read(show):
    layers = {"L": types.SimpleNamespace(id=lambda: "L", name=lambda: "Places"),
              "V": types.SimpleNamespace(id=lambda: "V", name=lambda: "Visits")}
    tab = show(_figures(2))
    tab.layer_resolver = lambda row: layers.get(row["layer_id"])
    tab._configure()
    assert _column(tab)[0].layer_tag.name() == "Places"
    tab.set_module(_panel([_row(1, card="In figures"), _row(2, card="In figures", layer="V")]))
    assert _column(tab)[0].layer_tag.name() == ""


def test_the_controls_lent_to_the_panels_window_are_not_taken_back(show):
    tab = show(_figures(2))
    tab.cards.part()
    _button, control, _error, holder = tab._views["m1.w1"]
    holder.layout().removeWidget(control)
    elsewhere = QtWidgets.QWidget()
    control.setParent(elsewhere)
    tab._configure()
    assert control.parentWidget() is elsewhere
    assert [tab.cards.rows_of(card) for card in tab.cards.cards()] == [["m1.w2"]]
    elsewhere.deleteLater()
