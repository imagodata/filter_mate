# -*- coding: utf-8 -*-
"""The widgets of a duo that choose one thing, or show it: their lists, segments, dates, card and lines."""
import collections
import importlib
import re
import types

import pytest

from . import test_module_tab_qt as support

real_qt = support.real_qt  # Qt 5 or Qt 6: the late controls import it when they are built
pytestmark = pytest.mark.unit
QtCore, QtGui, QtWidgets, kinds = support.QtCore, support.QtGui, support.QtWidgets, support.kinds
_APP, _PKG = support._APP, support.PKG


def _module(name):
    return importlib.import_module(f"{_PKG}.{name}")


@pytest.fixture(autouse=True)
def english():
    """The figures and the days in English, whatever the language of the machine."""
    before = QtCore.QLocale()
    QtCore.QLocale.setDefault(QtCore.QLocale(QtCore.QLocale.Language.English, QtCore.QLocale.Country.UnitedStates))
    yield
    QtCore.QLocale.setDefault(before)


def row(kind, field="name", **args):
    return kinds.get(kind).make(dict(id="m1.w1", kind=kind, layer_id="L", layer_name="Places", title="", field=field),
                                **args)


def build(kind, field="name", **args):
    control = _module("ui.widgets.row_controls").build(row(kind, field, **args), None)
    control.resize(300, 200)
    control.told = []
    control.changed.connect(control.told.append)
    return control


# --- a list to choose from -------------------------------------------------------------------------

PLACES = [(7, "Café"), (3, "Gare"), (9, "Port")]


def test_a_list_offers_all_of_them_first_with_how_many_they_are():
    control = build("pick", key="id")
    control.set_options(PLACES)
    assert [control.list.itemText(index) for index in range(control.list.count())] == [
        "All (3)", "Café", "Gare", "Port"]
    assert control.list.currentIndex() == 0 and not control.previous.isEnabled() and control.next.isEnabled()


def test_a_choice_keeps_the_key_and_the_name_and_the_steps_follow_the_list():
    control = build("pick", key="id")
    control.set_options(PLACES)
    control.next.click()
    assert control.widget["chosen"] == [7] and control.widget["name"] == "Café"
    control.next.click()
    control.next.click()
    assert control.widget["chosen"] == [9] and not control.next.isEnabled()
    control.previous.click()
    assert control.list.currentText() == "Gare" and control.told[-1]["chosen"] == [3]
    control.list.setCurrentIndex(0)
    control.list.activated.emit(0)
    assert control.widget["chosen"] == [] and "name" not in control.widget


def test_a_choice_left_out_by_another_one_is_still_said():
    control = build("pick", key="id", chosen=[12], name="Musée")
    control.set_options(PLACES)
    assert control.list.currentText() == "Musée" and control.widget["chosen"] == [12]


def test_the_options_given_again_do_not_move_what_is_being_typed():
    control = build("pick", key="id")
    control.set_options([(index, f"Place {index:03}") for index in range(80)])
    assert control.list.isEditable()
    control.list.lineEdit().setText("Place 01")
    control.set_options([(index, f"Place {index:03}") for index in range(80)])
    assert control.list.lineEdit().text() == "Place 01"
    control.list.lineEdit().setText("place 012")
    control.list.lineEdit().editingFinished.emit()
    assert control.widget["chosen"] == [12]
    control.list.lineEdit().setText("nothing")
    control.list.lineEdit().editingFinished.emit()
    assert control.list.currentText() == "Place 012" and control.widget["chosen"] == [12]


def test_a_layer_not_read_leaves_only_the_choice_to_give_up():
    control = build("pick", key="id", chosen=[3], name="Gare")
    control.set_unread("")
    assert control.list.currentText() == "Gare" and not control.next.isEnabled()
    control.previous.click()
    assert control.widget["chosen"] == []


# --- one or several (lot 5) ------------------------------------------------------------------------


def ticked(control):
    return [control.ticks.item(index).text() for index in range(control.ticks.count())
            if control.ticks.item(index).checkState() == QtCore.Qt.CheckState.Checked]


def tick(control, text, on=True):
    item = next(control.ticks.item(index) for index in range(control.ticks.count())
                if control.ticks.item(index).text() == text)
    item.setCheckState(QtCore.Qt.CheckState.Checked if on else QtCore.Qt.CheckState.Unchecked)


def test_a_list_of_before_chooses_one_with_one_pressed():
    control = build("pick", key="id")
    control.set_options(PLACES)
    assert control.modes.current() == "single_selection" and not control.modes.isHidden()
    assert control.several.isHidden() and not control.list.isHidden() and not control.next.isHidden()


def test_one_becomes_several_with_its_choice_ticked_and_asks_no_other_filter():
    control = build("pick", key="id", chosen=[3], name="Gare")
    control.set_options(PLACES)
    control.modes.button("multiple_selection").click()
    assert control.widget["mode"] == "multiple_selection" and control.widget["chosen"] == [3]
    assert control.told[-1]["chosen"] == [3] and control.told[-1]["mode"] == "multiple_selection"
    assert control.list.isHidden() and control.next.isHidden() and not control.several.isHidden()
    assert ticked(control) == ["Gare"] and control.several.names() == ["Gare"]


def test_several_are_ticked_and_said_the_first_with_its_name():
    control = build("pick", key="id", mode="multiple_selection")
    control.set_options(PLACES)
    assert control.several.names() == ["All (3)"] and ticked(control) == []
    tick(control, "Port")
    tick(control, "Café")
    assert control.widget["chosen"] == [9, 7]
    assert control.widget["chosen"][0] == 9 and control.widget["name"] == "Port"  # the first ticked stays first
    assert control.flush() and control.told[-1]["chosen"] == [9, 7]
    assert control.several.names() == ["Port", "Café"]
    tick(control, "Port", False)
    assert control.widget["chosen"] == [7] and control.widget["name"] == "Café"


def test_all_unticks_them_which_keeps_all_of_them():
    """Nothing ticked keeps all of them, as « All (N) » of a list of one: « None » would say the same, and is not
    shown."""
    control = build("pick", key="id", mode="multiple_selection", chosen=[7, 9], name="Café")
    control.set_options(PLACES)
    assert control.several.popup.buttons[1].isHidden()
    control.several.all_wanted.emit(True)
    assert control.widget["chosen"] == [] and ticked(control) == [] and control.several.names() == ["All (3)"]


def test_a_search_comes_with_many_and_the_keyboard_goes_to_it():
    control = build("pick", key="id", mode="multiple_selection")
    control.set_options(PLACES)
    assert control.search.isHidden() and control.several._focus is control.ticks
    control.set_options([(index, f"Place {index:03}") for index in range(10)])
    assert not control.search.isHidden() and control.several._focus is control.search
    control.search.setText("place 001")
    assert [control.ticks.item(index).isHidden() for index in range(3)] == [True, False, True]


def test_more_ticked_than_a_list_holds_are_not_taken(monkeypatch):
    monkeypatch.setattr(_module("ui.widgets.pick_control"), "MOST_SEVERAL", 2)
    control = build("pick", key="id", mode="multiple_selection", chosen=[7, 3], name="Café")
    control.set_options(PLACES)
    tick(control, "Port")
    assert control.widget["chosen"] == [7, 3] and ticked(control) == ["Café", "Gare"]


def test_boxes_ticked_and_not_sent_stay_when_another_row_changes():
    control = build("pick", key="id", mode="multiple_selection")
    control.set_options(PLACES)
    tick(control, "Gare")
    control.take_row(dict(control.applied, title="Places"))  # another row of the panel saved meanwhile
    assert control.widget["chosen"] == [3] and ticked(control) == ["Gare"] and control.flush()
    assert control.told[-1]["chosen"] == [3]


def test_several_become_one_with_the_first_and_its_name():
    control = build("pick", key="id", mode="multiple_selection", chosen=[9, 7], name="Port")
    control.set_options(PLACES)
    control.modes.button("single_selection").click()
    assert control.widget["chosen"] == [9] and control.widget["name"] == "Port" and "mode" not in control.widget
    assert control.list.currentText() == "Port" and control.several.isHidden()


def test_a_choice_left_out_by_another_one_stays_ticked():
    control = build("pick", key="id", mode="multiple_selection", chosen=[12, 3], name="Musée")
    control.set_options(PLACES)
    assert ticked(control) == ["Musée", "Gare"] and control.several.names() == ["Musée", "Gare"]


def test_undo_gives_several_back_without_building_the_list_again():
    control = build("pick", key="id", chosen=[3], name="Gare")
    control.set_options(PLACES)
    control.take_row(dict(control.widget, mode="multiple_selection", chosen=[3, 9]))
    assert control.modes.current() == "multiple_selection" and ticked(control) == ["Gare", "Port"]
    control.take_row(dict(control.widget, chosen=[3], mode="single_selection"))
    assert control.modes.current() == "single_selection" and control.list.currentText() == "Gare"


def test_a_list_in_a_card_of_lists_shows_its_name_and_the_modes_of_several_alone():
    control = build("pick", key="id")
    control.set_name("District")
    assert control.modes.isHidden() and not control.name.isHidden()
    several = build("pick", key="id", mode="multiple_selection", chosen=[3])
    several.set_name("District")
    assert not several.modes.isHidden()  # to bring it back to one
    several.modes.button("single_selection").click()
    assert several.modes.isHidden()
    control.set_name("")
    assert not control.modes.isHidden()


def test_the_card_of_exploring_on_three_lines_the_modes_the_list_and_shown_by():
    control = build("pick", key="id")
    control.set_options(PLACES)
    control.layout().activate()
    assert control.modes.keys() == ["single_selection", "multiple_selection", "custom_selection"]
    assert [control.modes.button(key).text() for key in control.modes.keys()] == ["One", "Several", "Expression"]
    tops = [part.mapTo(control, QtCore.QPoint(0, 0)).y() for part in (control.modes, control.list, control.shown)]
    assert tops == sorted(tops) and len(set(tops)) == 3
    assert control.shown_label.text() == "Shown by" and control.shown.currentText() == "name"
    lefts = [part.mapTo(control, QtCore.QPoint(0, 0)).x() for part in (control.previous, control.list, control.next)]
    assert lefts == sorted(lefts)  # ◀ the list ▶
    control.set_name("District")
    assert control.shown_by.isHidden()  # in a card of lists, in its form


def test_an_expression_is_typed_and_kept_beside_what_was_chosen():
    control = build("pick", key="id", chosen=[3], name="Gare")
    control.set_options(PLACES)
    control.modes.button("custom_selection").click()
    assert control.told[-1]["mode"] == "custom_selection" and control.told[-1]["chosen"] == [3]
    assert not control.expression.isHidden() and control.list.isHidden() and control.shown_by.isHidden()
    control.expression.setEditText("\"n\" > 2")
    control.flush()
    assert control.told[-1]["expression"] == "\"n\" > 2"
    control.expression.setEditText("x" * 1001)  # longer than a project keeps
    assert not control.flush() and control.widget["expression"] == "\"n\" > 2" and control.expression.toolTip()
    control.expression.setEditText("\"n\" > 3")
    told = len(control.told)
    control.modes.button("single_selection").click()  # before the pause: one change, the expression left
    assert len(control.told) == told + 1 and control.told[-1]["chosen"] == [3] and "expression" not in control.told[-1]
    control.modes.button("custom_selection").click()  # its field kept it, as in EXPLORING
    assert control.told[-1]["expression"] == "\"n\" > 3"


def test_the_field_of_the_expression_says_what_filters():
    control = build("pick", key="id", mode="custom_selection", expression="\"n\" > 2")
    assert control.expression.currentText() == "\"n\" > 2"
    control.take_row(dict(control.widget, expression="\"n\" < 9"))
    assert control.expression.currentText() == "\"n\" < 9"


def test_shown_by_another_field_writes_the_features_with_it_and_keeps_the_choice():
    control = build("pick", key="id", chosen=[3], name="Gare")
    control.shown.addItem("kind", "kind")
    control.shown.setCurrentIndex(control.shown.findData("kind"))
    told = control.told[-1]
    assert (told["field"], told["key"], told["chosen"]) == ("kind", "id", [3]) and "name" not in told
    assert len(control.told) == 1


def test_a_list_of_values_changes_its_field_in_its_form():
    by_value = build("pick", key="name", chosen=["Gare"], name="Gare")
    assert not by_value.shown.isEnabled() and by_value.shown.toolTip()
    by_value.shown.addItem("kind", "kind")
    by_value.shown.setCurrentIndex(by_value.shown.findData("kind"))
    assert by_value.told == [] and by_value.widget["field"] == "name"


def test_an_expression_is_not_a_field_to_show_the_list_by():
    control = build("pick", key="id")
    control.shown.setEditText("upper(\"name\")")
    assert control.told == [] and control.widget["field"] == "name"


# --- a few values side by side ---------------------------------------------------------------------


def segments(values=("Yes", "No"), chosen=None):
    stored = row("values", "open", values=list(values), look="segments")
    if chosen is not None:
        stored["chosen"] = list(chosen)
    control = _module("ui.widgets.row_controls").build(stored, None)
    control.resize(300, 60)
    return control


def words_of(control):
    return [button.accessibleName() for button in control.choices._buttons.values()]


def pressed(control):
    return [button.accessibleName() for button in control.choices._buttons.values() if button.isChecked()]


def test_two_values_stand_side_by_side_with_their_counts():
    control = segments((True, False))
    assert type(control).__name__ == "SegmentsControl" and pressed(control) == ["All"]
    assert control.widget["values"] == [False, True]
    control.set_counts([6, 14])
    assert words_of(control) == ["All", "Yes · 14", "No · 6"]
    control.choices._buttons["1"].click()
    assert control.widget["chosen"] == [True] and pressed(control) == ["Yes · 14"]
    control.choices._buttons["all"].click()
    assert control.widget["chosen"] == [False, True] and pressed(control) == ["All"]


def test_ctrl_adds_a_value_or_takes_it_out(monkeypatch):
    control = segments(("a", "b", "c"))
    control.choices._buttons["0"].click()
    module = _module("ui.widgets.segments_control")
    monkeypatch.setattr(module.QApplication, "keyboardModifiers",
                        staticmethod(lambda: QtCore.Qt.KeyboardModifier.ControlModifier))
    control.choices._buttons["2"].click()
    assert control.widget["chosen"] == ["a", "c"] and pressed(control) == ["a", "c"]
    control.choices._buttons["0"].click()
    assert control.widget["chosen"] == ["c"] and pressed(control) == ["c"]
    control.choices._buttons["2"].click()  # the last one out: all of them again
    assert control.widget["chosen"] == ["a", "b", "c"] and pressed(control) == ["All"]


def test_too_many_values_stay_a_list():
    assert row("values", "s", values=["a", "b", "c", "d"], look="segments").get("look") is None
    assert row("values", "s", values=["a long name of a value", "another one"], look="segments").get("look") is None
    assert row("values", "s", values=["only"], look="segments").get("look") is None


# --- a period --------------------------------------------------------------------------------------


def dates(values):
    periods, facets = _module("core.modules.periods"), types.SimpleNamespace
    found = periods.spans(values)
    counts, older = periods.count(found, values)
    return facets(spans=found, counts=counts, older=older)


def test_a_period_is_chosen_by_a_preset_a_bar_or_a_day():
    control = build("period", "seen")
    control.set_dates(dates(["2026-01-05", "2026-01-20", "2026-03-02"]))
    view = control.bars_view
    assert view.counts and view.kept == [True] * len(view.counts) and not view.isHidden()
    control._preset("year")
    assert control.widget["preset"] == "year" and control.widget["low"].endswith("-01-01")
    control._preset("all")
    assert (control.widget["low"], control.widget["high"]) == (None, None) and "preset" not in control.widget
    control._bar(0)
    low, high = control.widget["low"], control.widget["high"]
    assert low and high and view.kept.count(True) == 1 and control.told[-1]["low"] == low
    control._bar(0)
    assert control.widget["low"] is None and control.widget["high"] is None
    control.last.setDate(QtCore.QDate(2026, 1, 31))
    assert control.widget["high"] == "2026-01-31" and control.widget["low"] is None


def test_a_day_typed_leaves_the_other_end_open_when_the_field_is_not_read():
    """The layer is not read (too many features): no first nor last day to show. The end nobody touched is no day,
    not the one the box of Qt starts with (1 January 2000 would be written in the filter)."""
    control = build("period", "seen")
    control.set_unread("")
    assert control.first.text() == control.last.text() == "—" and control.first.day() is None
    control.last.setDate(QtCore.QDate(2026, 1, 31))
    assert (control.widget["low"], control.widget["high"]) == (None, "2026-01-31")
    control.first.setDate(QtCore.QDate(1650, 6, 1))  # before the first day Qt takes by itself (1752)
    assert (control.widget["low"], control.widget["high"]) == ("1650-06-01", "2026-01-31")
    control.first.setDate(control.first.NONE)  # no day again
    assert (control.widget["low"], control.widget["high"]) == (None, "2026-01-31")


def test_a_step_of_the_keyboard_from_no_day_goes_to_today():
    """Arrow up or Page up on « — »: the day after the one that stands for none (2 January 100) is never written."""
    control = build("period", "seen")
    control.set_unread("")
    today = QtCore.QDate.currentDate().toString(QtCore.Qt.DateFormat.ISODate)
    control.first.stepBy(-1)
    assert control.first.day() is None and control.widget["low"] is None
    control.first.stepBy(1)
    assert control.first.day() == today and control.widget["low"] == today
    control.last.stepBy(10)
    assert control.widget["high"] == today
    control.first.setDate(QtCore.QDate(2026, 1, 30))
    control.first.setCurrentSection(control.first.sectionAt(0))
    control.first.stepBy(1)  # a day shown steps as any other
    assert control.first.date() != QtCore.QDate(2026, 1, 30) and control.first.date().year() >= 2026


def test_a_step_from_no_day_stays_on_its_side_of_the_other_end():
    """The last day chosen is past: the first day goes to it, not to today (the two ends changed places)."""
    control = build("period", "seen")
    control.set_unread("")
    control.last.setDate(QtCore.QDate(2025, 1, 31))
    control.first.stepBy(1)
    assert (control.widget["low"], control.widget["high"]) == ("2025-01-31", "2025-01-31")
    control = build("period", "seen")
    control.set_unread("")
    control.first.setDate(QtCore.QDate(2999, 1, 1))
    control.last.stepBy(1)
    assert (control.widget["low"], control.widget["high"]) == ("2999-01-01", "2999-01-01")


def test_a_click_on_the_bars_takes_the_one_under_it():
    control = build("period", "seen")
    control.set_dates(dates(["2026-01-05", "2026-01-20"]))
    view = control.bars_view
    view.resize(len(view.counts) * 10 - 2, 60)
    assert view.bar_at(0) == 0 and view.bar_at(11) == 1 and view.bar_at(10_000) == -1
    assert control.grab().width() > 0  # drawn


def test_the_two_days_are_shown_whole_in_a_narrow_tile():
    """In the third of a panels window of 1 140 px, the last day read « 11 Dec 202 » (25/12/2026)."""
    control = build("period", "seen")
    control.set_dates(dates(["2025-01-05", "2025-12-11"]))
    control.show()
    needs = control.first.needs() + control.last.needs()
    word = control.until.fontMetrics().horizontalAdvance("until")

    def shown(width):
        control.resize(width, control.sizeHint().height())
        _module("ui.widgets.period_control")  # laid out at once
        control.layout().activate()
        return control.until.text()

    assert shown(needs + word + 40) == "until" and control.days.spacing() == 6
    dash = control.until.fontMetrics().horizontalAdvance("–")
    assert shown(needs + dash + 2 * 3 + 2) == "–"
    for day in (control.first, control.last):
        text = day.fontMetrics().horizontalAdvance(day.text())
        assert day.lineEdit().contentsRect().width() - 4 >= text, (day.text(), day.width())
    assert shown(needs + word + 40) == "until"
    beside = control.sizeHint().height()
    shown(needs)  # no room for the dash: one under the other, each whole
    assert control.until.isHidden() and control.sizeHint().height() > beside
    shown(control.first.needs() + 2)
    assert control.last.y() > control.first.y() and control.last.x() == control.first.x()
    for day in (control.first, control.last):
        assert day.lineEdit().contentsRect().width() - 4 >= day.fontMetrics().horizontalAdvance(day.text())
    assert shown(needs + word + 40) == "until" and not control.until.isHidden()
    assert control.last.y() == control.first.y() and control.sizeHint().height() == beside
    control.close()


def test_a_field_without_a_date_says_so():
    control = build("period", "seen")
    control.set_dates(None)
    assert not control.note.isHidden() and "date" in control.note.text() and control.bars_view.isHidden()


# --- the card of a feature -------------------------------------------------------------------------

Record = collections.namedtuple(
    "Record", "key title subtitle values place count before after linked linked_count among")
Results = collections.namedtuple("Results", "lines count")


def words(**fields):
    return {name: _module("core.modules.choosers").FieldWords(label, date) for name, (label, date) in fields.items()}


RELATED = dict(layer_id="V", layer_name="visits", fields=["day", "state"], field="state", among=["To do", "Again"])


def test_a_card_shows_one_feature_and_goes_to_the_one_beside_it():
    control = build("record", key="id", fields=["kind", "stars"], related=RELATED)
    control.set_record(Record(7, "Café", "Port district", [("kind", "Bar"), ("stars", 3.5)], 1, 18, (3, "Gare"),
                              (9, "Port"), [["2026-01-05", "To do"], ["2025-11-02", "Done"]], 5, 3),
                       words(kind=("Type", False), stars=("Rating", False)), words(day=("Day", True)))
    texts = [label.text() for label in control.findChildren(QtWidgets.QLabel) if not label.isHidden() and label.text()]
    assert texts[:3] == ["Café", "Port district", "2 / 18"]
    assert "Type" in texts and "Bar" in texts and "5 visits, 3 To do / Again" in texts
    assert "2026-01-05" not in texts and any("2026" in text for text in texts)  # a day in the order of the language
    control.next.click()
    assert control.widget["chosen"] == [9] and control.told[-1]["name"] == "Port"


def test_the_fields_of_the_last_feature_do_not_stay_under_the_next_one():
    control = build("record", key="id", fields=["kind"])
    for title in ("Café", "Gare"):
        control.set_record(Record(1, title, None, [("kind", "Bar")], 0, 2, None, (3, "x"), [], None, None), {}, {})
        _APP.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert len(control.findChildren(QtWidgets.QLabel, "label_record_value")) == 1
    assert not control.previous.isEnabled() and control.linked.isHidden()
    control.set_record(None, {}, {})
    assert control.title.isHidden() and not control.note.isHidden()


def test_a_whole_number_that_names_a_feature_keeps_its_figures_together():
    """A code or a year is no quantity: « 75001 », not « 75 001 »; a field counts with its thousands apart from five
    figures on, « 2026 » and « 12 000 »."""
    control = build("record", key="id", fields=["year", "seats"])
    control.set_record(Record(1, 75001, None, [("year", 2026), ("seats", 12000)], 0, 1, None, None, [], None, None),
                       {}, {})
    texts = [label.text() for label in control.findChildren(QtWidgets.QLabel) if not label.isHidden() and label.text()]
    assert "75001" in texts and "2026" in texts and "12\u202f000" in texts
    pick = build("pick", key="id")
    pick.set_options([(1, 75001), (2, 75002)])
    assert pick.list.itemText(1) == "75001"
    results = build("results", key="id", fields=["seats"])
    results.set_results(Results([(1, [75001, 12000])], 1), {}, None)
    assert results.table.lines == [["75001", "12\u202f000"]]


# --- the features left -----------------------------------------------------------------------------


def test_the_lines_say_what_is_left_and_one_is_asked_for():
    control = build("results", key="id", fields=["stars"], related=RELATED)
    control.set_results(Results([(7, ["Café", 3.5, 3]), (3, ["Gare", None, 1])], 20), words(stars=("Rating", False)), 3)
    table = control.table
    assert table.headings == ["name", "Rating", "To do / Again"] and table.lines[1] == ["Gare", "—", "1"]
    assert table.sorted_by == 2 and table.descending and table.current == 1
    assert control.more.text() == "and 18 more" and not control.more.isHidden()
    asked = []
    control.asked.connect(lambda key, name: asked.append((key, name)))
    table.line_clicked.emit(0)
    table.line_clicked.emit(1)  # the one shown: none
    assert asked == [(7, "Café"), (None, "")]
    assert table.grab().width() > 0


def test_a_heading_sorts_then_turns_the_order_and_more_lines_are_asked_for():
    control = build("results", key="id", fields=["stars"])
    control.set_results(Results([(7, ["Café", 3.5])], 20), {}, None)
    shown = []
    control.sorted.connect(shown.append)
    control.table.heading_clicked.emit(1)
    control.table.heading_clicked.emit(1)
    control.table.heading_clicked.emit(0)
    control.more.click()
    assert [(one["sort"], one["descending"], one["lines"]) for one in shown] == [
        ("stars", True, 5), ("stars", False, 5), (":title", False, 5), (":title", False, 15)]
    assert control.told == []  # how it is shown is no choice


def test_the_names_keep_a_third_of_a_narrow_table():
    control = build("results", key="id", fields=["a", "b", "c"])
    line = ["A long name of a place", "some words", "some words", "some words"]
    control.set_results(Results([(1, line)], 1), {}, None)
    control.table.resize(150, 48)
    columns = control.table.columns()
    assert columns[0].width() >= (150 - 8) / 3 - 1 and columns[-1].right() <= 150


# --- « List · Card »: the results and the card of a feature are one widget (21/12/2026) -----------------------------


def test_the_results_and_the_card_turn_into_each_other_with_the_feature_chosen():
    results = build("results", key="id", fields=["stars"], chosen=[7], name="Café", lines=8)
    assert results.views.isHidden(), "until the panel says it is the only view of its choice"
    results.set_turns(True)
    assert not results.views.isHidden() and results.views.keys() == ["results", "record"]
    assert [results.views.button(key).text() for key in results.views.keys()] == ["List", "Card"]
    assert results.views.current() == "results"
    turned = []
    results.turned.connect(turned.append)
    results.views.button("results").click()  # the one it shows: nothing
    assert turned == []
    results.views.button("record").click()
    assert [(row["kind"], row["chosen"], row["name"], row["fields"]) for row in turned] == [
        ("record", [7], "Café", ["stars"])]
    assert turned[0]["other_view"]["lines"] == 8
    assert results.views.current() == "results", "this control shows the results until the card takes its place"
    assert results.told == [], "nothing is chosen"
    card = _module("ui.widgets.row_controls").build(turned[0], None)
    card.set_turns(True)
    assert card.views.current() == "record"
    back = []
    card.turned.connect(back.append)
    card.views.button("results").click()
    assert [(row["kind"], row["chosen"], row["lines"]) for row in back] == [("results", [7], 8)]
    card.set_turns(False)
    assert card.views.isHidden()


def test_a_field_alone_in_the_expression_says_it_filters_nothing():
    control = build("pick", key="id", mode="custom_selection", expression="")
    control.expression.setEditText("name")
    assert control.expression.toolTip().startswith("Not read as a selection")
    control.expression.setEditText("\"n\" > 2")
    assert control.expression.toolTip() == ""


# --- a layer too large to read: searched as in EXPLORING (PR 0 of the simplified creation) --------------------------


class _Field:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name

    def isNumeric(self):  # noqa: N802 - QGIS name
        return self._name == "id"


class _Feature:
    def __init__(self, fid):
        self._id = fid

    def id(self):
        return self._id

    def isValid(self):  # noqa: N802 - QGIS name
        return self._id is not None

    def attribute(self, name):
        return {"id": self._id - 100, "name": "Place %d" % (self._id - 100)}.get(name)


class _Request:
    class Flag:
        NoGeometry = 1

    def __init__(self):
        self.expression, self.limit = "", -1

    def setFilterExpression(self, expression):  # noqa: N802 - QGIS name
        self.expression = expression
        return self

    def setFlags(self, _flags):  # noqa: N802 - QGIS name
        return self

    def setLimit(self, limit):  # noqa: N802 - QGIS name
        self.limit = limit
        return self


class _BigLayer:
    """25 000 features: their ids 100 and on, their key ``id`` 0 and on, their name « Place <id> »."""

    def __init__(self, subset="", provider="memory"):
        self.requests, self.subset, self.copies, self.provider = [], subset, [], provider

    def providerType(self):  # noqa: N802 - QGIS name
        return self.provider

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def clone(self):
        copy = _BigLayer(self.subset)
        self.copies.append(copy)
        return copy

    def setSubsetString(self, subset):  # noqa: N802 - QGIS name
        self.subset = subset
        return True

    def setParent(self, parent):  # noqa: N802 - Qt name
        self.parent = parent

    def deleteLater(self):  # noqa: N802 - Qt name
        self.deleted = True

    def fields(self):
        return [_Field("id"), _Field("name")]

    def getFeature(self, fid):  # noqa: N802 - QGIS name
        return _Feature(fid)

    def getFeatures(self, request=None):  # noqa: N802 - QGIS name
        self.requests.append(request)
        found = re.fullmatch(r'"id" = (\d+)', getattr(request, "expression", ""))
        key = int(found.group(1)) if found else -1
        return iter([_Feature(key + 100)] if 0 <= key < 25_000 else [])


class _Picker(QtWidgets.QWidget):
    """QgsFeaturePickerWidget as the control uses it."""
    featureChanged = QtCore.pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.layer, self.display, self.fid, self.null = None, None, None, False
        line = QtWidgets.QHBoxLayout(self)
        self.edit = QtWidgets.QLineEdit(self)  # where the user types and clicks
        self.combo = QtWidgets.QComboBox(self)  # whose popup is a window of its own
        self.combo.addItem("a")
        line.addWidget(self.edit)
        line.addWidget(self.combo)

    def setAllowNull(self, allowed):  # noqa: N802 - QGIS name
        self.null = allowed

    def setDisplayExpression(self, expression):  # noqa: N802 - QGIS name
        self.display = expression

    def setLayer(self, layer):  # noqa: N802 - QGIS name
        self.layer = layer

    def setFeature(self, fid):  # noqa: N802 - QGIS name
        self.fid = None if fid is None or fid < 0 else fid

    def feature(self):
        return _Feature(self.fid)

    def defer(self, feature):
        """What a real picker does: report a change later, from its model, when the program set it."""
        QtCore.QTimer.singleShot(0, lambda: self.featureChanged.emit(feature))

    def pick(self, fid):
        """What the user does: choose a feature of the list."""
        self.fid = fid
        self.featureChanged.emit(_Feature(fid))


class _Expression:
    @staticmethod
    def quotedColumnRef(name):  # noqa: N802 - QGIS name
        return '"' + name.replace('"', '""') + '"'

    @staticmethod
    def quotedValue(value):  # noqa: N802 - QGIS name
        return str(value) if isinstance(value, int) else "'" + str(value).replace("'", "''") + "'"


@pytest.fixture
def big(monkeypatch):
    layer = _BigLayer()
    monkeypatch.setattr(support.sys.modules["qgis.gui"], "QgsFeaturePickerWidget", _Picker, raising=False)
    monkeypatch.setattr(support.sys.modules["qgis.core"], "QgsFeatureRequest", _Request, raising=False)
    monkeypatch.setattr(support.sys.modules["qgis.core"], "QgsExpression", _Expression, raising=False)
    monkeypatch.setattr(_module("ui.widgets.pick_control").PickControl, "_layer", lambda self: layer)
    return layer


def _press(widget):
    QtWidgets.QApplication.sendEvent(widget, real_qt_mouse_press(widget))


def real_qt_mouse_press(widget):
    point = QtCore.QPointF(2, 2)
    return support.QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonPress, point, QtCore.QPointF(widget.mapToGlobal(point.toPoint())),
                                     QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.LeftButton,
                                     QtCore.Qt.KeyboardModifier.NoModifier)


def test_a_layer_too_large_is_searched_in_place_of_the_list(big):
    control = build("pick", key="id")
    assert control.picker is None and not control.searching
    control.set_searched()
    assert control.searching and not control.picker.isHidden()
    assert control.picker.objectName() == "mFeaturePickerWidget_widget_pick"
    copy = big.copies[-1]  # never the layer of the project: its filter changes under the picker as it reads
    assert control.picker.layer is copy and copy.subset == big.subset
    assert control.picker.display == '"name"' and control.picker.null
    assert control.list.isHidden() and not control.previous.isHidden() and not control.next.isHidden()
    assert not control.previous.isEnabled() and control.next.isEnabled()  # nothing chosen: « All » is first
    assert not control.modes.isHidden() and not control.shown_by.isHidden()


def test_the_search_of_a_large_layer_is_reached_between_the_arrows_of_the_list(big):
    """Made once the layer is read, after the order of Tab: it was the last stop of the window."""
    window = QtWidgets.QWidget()
    column = QtWidgets.QVBoxLayout(window)
    control, after = build("pick", key="id"), QtWidgets.QLineEdit(window)
    column.addWidget(control)
    column.addWidget(after)
    _module("ui.widgets.tab_chain").chain(window, [control, after])  # as its panel does
    control.set_searched()
    order, widget = [], control.previous
    while widget is not after:
        order.append(widget)
        widget = widget.nextInFocusChain()
    stops = (control.previous, control.picker.edit, control.picker.combo, control.next)
    assert [stop for stop in order if stop in stops] == list(stops)
    window.deleteLater()


def test_a_feature_found_is_chosen_by_its_key_and_its_name(big):
    control = build("pick", key="id")
    control.set_searched()
    _press(control.picker.edit)
    control.picker.pick(112)
    assert control.told[-1]["chosen"] == [12] and control.told[-1]["name"] == "Place 12"
    assert control.widget["chosen"] == [12]


def test_what_the_picker_says_by_itself_is_no_choice(big):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched()
    control.picker.defer(None)
    _APP.processEvents()
    control.picker.featureChanged.emit(_Feature(140))
    assert control.told == [] and control.widget["chosen"] == [3]


def test_the_list_comes_back_once_the_layer_is_read(big):
    control = build("pick", key="id", chosen=[3], name="Gare")
    control.set_searched()
    control.set_options(PLACES)
    assert not control.searching and control.picker.isHidden()
    assert not control.list.isHidden() and control.list.currentText() == "Gare"


def test_several_on_a_layer_too_large_says_so_and_one_searches_again(big):
    control = build("pick", key="id")
    control.set_searched()
    control.modes.button("multiple_selection").click()
    assert not control.several.isHidden() and not control.several.isEnabled()
    assert control.several.toolTip() == "This layer has too many features to list them."
    assert control.picker.isHidden()
    control.modes.button("single_selection").click()
    assert control.searching and not control.picker.isHidden() and control.several.isHidden()


def test_the_chosen_feature_is_shown_in_the_search(big):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched()
    assert control.picker.fid == 103
    asked = big.copies[-1].requests[-1]  # in the copy the picker reads
    assert asked.expression == '"id" = 3' and asked.limit == 1
    gone = build("pick", key="id", chosen=[99_999], name="Gone")
    gone.set_searched()
    assert gone.picker.fid is None and gone.widget["chosen"] == [99_999] and gone.told == []


def test_a_name_being_typed_is_no_choice_until_an_entry_is_taken(big):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched()
    _press(control.picker.edit)
    control.picker.edit.textEdited.emit("Place 1")  # the picker shows the first that contains it
    control.picker.featureChanged.emit(_Feature(101))
    assert control.told == []
    control.picker.edit.editingFinished.emit()  # left: the picker back on the choice
    _APP.processEvents()
    assert control.picker.fid == 103 and control.told == []
    control.picker.edit.textEdited.emit("Place 12")
    control.picker.fid = 112
    control.picker.combo.activated.emit(0)  # an entry of its list taken
    _APP.processEvents()
    assert control.told[-1]["chosen"] == [12] and control.told[-1]["name"] == "Place 12"


def test_the_search_reads_a_copy_of_the_layer_without_what_its_panel_wrote(big):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched('"type" = 1')
    copy = big.copies[-1]
    assert control.picker.layer is copy and copy.subset == '"type" = 1' and control.picker.fid == 103
    assert copy.requests and not big.requests  # the chosen feature is found in the copy
    control.set_searched('"type" = 1')
    assert len(big.copies) == 1  # the same filter: the same copy
    control.set_searched(None)  # the layer as it is filtered
    assert control.picker.layer is big.copies[-1] and big.copies[-1].subset == "" and getattr(copy, "deleted", False)
    control.set_searched('"type" = 2')
    control.set_options(PLACES)
    assert control.picker.layer is None and big.copies[-1].deleted  # out of the search, nothing is held


def test_the_arrows_of_a_search_go_to_the_next_name_through_the_layer(big, monkeypatch):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched()
    control.layout().activate()
    lefts = [part.mapTo(control, QtCore.QPoint(0, 0)).x() for part in (control.previous, control.picker, control.next)]
    assert lefts == sorted(lefts) and not control.previous.isHidden() and not control.next.isHidden()
    asked = []
    monkeypatch.setattr(control, "_neighbour", lambda forward: asked.append(forward) or (
        True, _Feature(104) if forward else None))
    assert control.next.isEnabled() and control.previous.isEnabled()
    control.next.click()
    assert asked == [True] and control.told[-1]["chosen"] == [4] and control.told[-1]["name"] == "Place 4"
    assert control.picker.fid == 104
    control.previous.click()  # before the first one: « All »
    assert control.told[-1]["chosen"] == [] and not control.previous.isEnabled()
    assert control.picker.fid is None  # the picker says it too


def test_an_arrow_that_cannot_read_the_layer_keeps_the_choice(big, monkeypatch):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched()
    monkeypatch.setattr(control, "_neighbour", lambda forward: (False, None))
    control.previous.click()
    control.next.click()
    assert control.told == [] and control.widget["chosen"] == [3]


def test_the_wheel_over_the_search_does_not_choose(big, monkeypatch):
    guarded = []
    monkeypatch.setattr(_module("ui.widgets.wheel_guard"), "guard_input_wheel",
                        lambda root, lists=False: guarded.append((root, lists)))
    control = build("pick", key="id")
    control.set_searched()
    assert (control.picker, True) in guarded


def test_a_geopackage_is_searched_in_a_bare_copy_not_a_clone(big, monkeypatch):
    big.provider, bare = "ogr", _BigLayer()
    monkeypatch.setattr(_module("adapters.qgis.whole_layer"), "_bare_ogr", lambda layer: bare)
    control = build("pick", key="id")
    control.set_searched('"type" = 1')
    assert control.picker.layer is bare and bare.subset == '"type" = 1' and not big.copies


def test_a_press_left_behind_does_not_let_the_picker_clear_the_choice(big):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched()
    _press(control.picker.edit)  # a click in its field, nothing taken
    control.picker.featureChanged.emit(None)  # its model read again: a feature not read yet is none
    control.picker.featureChanged.emit(_Feature(None))
    assert control.told == [] and control.widget["chosen"] == [3]


def test_a_popup_over_the_name_being_typed_does_not_forget_it(big):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched()
    edit = control.picker.edit
    edit.textEdited.emit("Place 1")
    control.picker.fid = 101  # what the picker shows of the name typed
    QtWidgets.QApplication.sendEvent(edit, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut,
                                                             QtCore.Qt.FocusReason.PopupFocusReason))
    _APP.processEvents()
    assert control.picker.fid == 101 and control._typing
    QtWidgets.QApplication.sendEvent(edit, QtGui.QFocusEvent(QtCore.QEvent.Type.FocusOut,
                                                             QtCore.Qt.FocusReason.TabFocusReason))
    _APP.processEvents()
    assert control.picker.fid == 103 and not control._typing and control.told == []


def test_the_next_name_is_asked_after_the_one_chosen_then_by_its_key():
    neighbour = _module("ui.widgets.pick_control").neighbour_expression
    quote_field = _Expression.quotedColumnRef
    quote_value = _Expression.quotedValue
    assert neighbour("name", "id", "Place 3", 3, True, quote_field, quote_value) == (
        "\"name\" > 'Place 3' OR (\"name\" = 'Place 3' AND \"id\" > 3)")
    assert neighbour("name", "id", "Place 3", 3, False, quote_field, quote_value) == (
        "\"name\" < 'Place 3' OR (\"name\" = 'Place 3' AND \"id\" < 3)")
    assert neighbour("name", "id", None, None, True, quote_field, quote_value) == ""


def test_the_picker_read_again_comes_back_to_the_choice(big):
    control = build("pick", key="id", chosen=[3], name="Place 3")
    control.set_searched()
    control.picker.fid = 101  # QGIS read its list again and stands on another entry
    control._hold_choice()
    assert control.picker.fid == 103 and control.told == []
    control.picker.edit.textEdited.emit("Place 1")  # a name being typed: what it shows is the search
    control.picker.fid = 101
    control._hold_choice()
    assert control.picker.fid == 101


@pytest.mark.parametrize("style", ["", "QPushButton { min-height: 12px; max-height: 14px; padding: 0px; }"])
def test_at_the_height_it_asks_for_no_line_covers_another(style):
    """Simon's capture of 22/12/2026: the list drawn over the foot of « One · Several · Expression », whose words lost
    their bottom. The segments are 30 px high whatever their buttons ask (``setFixedHeight``): the height the control
    asks for counts what each line takes, not its size hint."""
    control = build("pick", key="id")
    control.setStyleSheet(style)
    control.set_options(PLACES)
    control.resize(300, control.minimumSizeHint().height())
    control.layout().activate()
    lines = [part for part in (control.modes, control.list, control.shown_by) if not part.isHidden()]
    spans = [(part.mapTo(control, QtCore.QPoint(0, 0)).y(), part.height()) for part in lines]
    assert all(top + height <= after for (top, height), (after, _h) in zip(spans, spans[1:])), spans
    assert spans[-1][0] + spans[-1][1] <= control.height(), (spans, control.height())


@pytest.mark.parametrize("name", ["frame_widget_pick_modes", "frame_similar_near"])
def test_a_choice_of_words_renamed_keeps_its_look_in_the_dock(name):
    """Simon's capture of 22/12/2026: « One · Several · Expression » of a panel lost the foot of its words. Its frame,
    renamed, no longer took the rule of mockup.qss written for ``#frame_segments`` (no padding), but the padding of a
    frame: 18 px left in 30 for buttons of 24. The rule reads a property every choice of words carries."""
    import os
    import re
    path = os.path.join(os.path.dirname(_module("ui.widgets.segments").__file__), "..", "..", "resources", "styles",
                        "mockup.qss")
    with open(path, encoding="utf-8") as stream:
        sheet = stream.read()
    start = sheet.index("/* A choice among a few words (ui/widgets/segments.py). */")
    rules = re.sub(r"\{fm_[a-z_]+\}", "#808080", sheet[start:sheet.index("/* Group check boxes", start)])
    host = QtWidgets.QWidget()
    host.setObjectName("dockWidgetContents")
    host.setStyleSheet("#dockWidgetContents QFrame { padding: 3px; border: 1px solid black; }\n" + rules)
    column = QtWidgets.QVBoxLayout(host)
    words = _module("ui.widgets.segments").Segments((("a", "One", ""), ("b", "Several", ""), ("c", "Expression", "")),
                                                     host)
    words.setObjectName(name)
    column.addWidget(words)
    host.resize(300, 60)
    host.show()
    _APP.processEvents()
    for key in words.keys():
        button = words.button(key)
        assert button.geometry().bottom() < words.height() - 1, (name, button.geometry(), words.contentsRect())
    host.close()
