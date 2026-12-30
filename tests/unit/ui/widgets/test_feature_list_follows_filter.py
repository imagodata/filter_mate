"""The list of several features of EXPLORING is read again once the filter of its layer is another one (25/12/2026:
after Filter then Unfilter it went on offering only what the filter had left), and nothing chosen is lost on the way.
The widget is the real one, on a layer that stands for QGIS. The whole way in QGIS is
tests/qgis_headless/check_several_follows_filter.py."""
import importlib
import re
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from .test_module_tab_qt import BINDING, PKG, QtCore, real_qt  # noqa: F401 - real_qt is a fixture

QTest = importlib.import_module(BINDING + ".QtTest").QTest
pytestmark = pytest.mark.unit
Checked = QtCore.Qt.CheckState.Checked
PLACES = [(1, "Bastille", "square"), (2, "Concorde", "square"), (3, "Invalides", "museum"), (4, "Louvre", "museum"),
          (5, "Orsay", "museum"), (6, "Vosges", "square")]
NAMES = [row[1] for row in PLACES]
MUSEUMS = NAMES[2:5]
TREES = [(number, "Tree %02d" % number, "tree") for number in range(1, 61)]


class Expression:
    def __init__(self, text=""):
        self.text = text or ""

    def isField(self):  # noqa: N802 - QGIS name
        return True

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def needsGeometry(self):  # noqa: N802 - QGIS name
        return False

    def referencedColumns(self):  # noqa: N802 - QGIS name
        return set(re.findall(r'"(\w+)"', self.text))

    @staticmethod
    def quotedColumnRef(name):  # noqa: N802 - QGIS name
        return f'"{name}"'


class Request:
    Flag = SimpleNamespace(NoGeometry=1, NoFlags=0)
    OrderBy = OrderByClause = staticmethod(lambda *_args: None)

    def __init__(self):
        self.search = self.ids = self.limit = None

    def _same(self, *_args):
        return self
    setFlags = setOrderBy = _same

    def setLimit(self, limit):  # noqa: N802 - QGIS name
        self.limit = limit
        return self

    def setFilterExpression(self, text):  # noqa: N802 - QGIS name
        self.search = text
        return self


class Row(dict):
    def attribute(self, index):
        return self[("id", "name")[index]]

    def id(self):
        return self["id"]


class Layer:
    """``subset``: a kind, or the first and last id its filter lets through."""

    def __init__(self, rows=PLACES, provider="ogr"):
        self.rows, self.subset, self.provider = rows, "", provider

    def id(self):
        return "places"

    def name(self):
        return "Places"

    def isValid(self):  # noqa: N802 - QGIS name
        return True

    def providerType(self):  # noqa: N802 - QGIS name
        return self.provider

    def source(self):
        return "places"

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def isEditable(self):  # noqa: N802 - QGIS name
        return False

    def fields(self):
        return SimpleNamespace(indexOf=lambda name: {"id": 0, "name": 1}.get(name, -1),
                               field=lambda _name: SimpleNamespace(isNumeric=lambda: True))

    def lets_through(self, row):
        if "-" in self.subset:
            first, last = self.subset.split("-")
            return int(first) <= row[0] <= int(last)
        return self.subset in ("", row[2])


@pytest.fixture
def offers(real_qt, monkeypatch):  # noqa: F811
    module = importlib.import_module(PKG + ".ui.widgets.custom_widgets")
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    tasks = importlib.import_module(PKG + ".adapters.qgis.async_query")
    cls = module.QgsCheckableComboBoxFeaturesListPickerWidget
    asked, read = [], []

    def features(layer, request=None):
        read.append(layer.subset)
        rows = [row for row in layer.rows if layer.lets_through(row) and (request.ids is None or row[0] in request.ids)
                and (not request.search or request.search in row[1].lower())]
        yield from (Row(id=row[0], name=row[1]) for row in rows[:request.limit])

    def ids(_field, values, _numeric=False):
        request = Request()
        request.ids = {int(value) for value in values}
        return request

    def submit(owner, attribute, layer, _text, compute, deliver, *_args):
        slot = SimpleNamespace(task=object())
        slot.cancel = lambda: setattr(slot, "task", None)
        setattr(owner, attribute, slot)
        task = SimpleNamespace(isCanceled=lambda: False, features=lambda request: features(layer, request))

        def end():
            if slot.task and getattr(owner, attribute) is slot:  # else ended, or another one took its place
                result, slot.task = compute(task), None
                deliver(result)
        asked.append(end)
    for name, value in dict(is_layer_valid=lambda layer: layer is not None, safe_iterate_features=features,
                            QgsExpression=Expression, QgsFeatureRequest=Request).items():
        monkeypatch.setattr(module, name, value)
    monkeypatch.setattr(probe, "counts_cheaply", lambda layer: layer.provider != "WFS")
    monkeypatch.setattr(probe, "capability_for_layer", lambda _layer: SimpleNamespace(is_remote_service=True))
    monkeypatch.setattr(probe, "stable_key_for_layer",
                        lambda _layer, scan=True: SimpleNamespace(name="id", is_field=True))
    monkeypatch.setattr(tasks, "submit_query", submit)
    monkeypatch.setattr(tasks, "read_refusal", lambda *_args: None)
    monkeypatch.setattr(tasks, "expression_refusal", lambda *_args: None)
    for name, value in dict(
            _make_display_evaluator=lambda *_args, **_kwargs: (None, None), _row_attributes=lambda *_args: None,
            _search_expression=lambda _self, _sql, text: text.lower(),
            _combine_filter_expressions=staticmethod(lambda *parts: "".join(part for part in parts if part)),
            _orders_server_side=lambda self: self.layer.provider == "ogr",
            _build_identifier_lookup_request=staticmethod(ids)).items():
        monkeypatch.setattr(cls, name, value)
    made = []

    def make(layer, limit=1000, ticked=()):
        widget = cls({})
        made.append(widget)
        widget.setLayer(layer, {"infos": {"primary_key_name": "id", "primary_key_is_numeric": True},
                                "exploring": {"multiple_selection_expression": "name"}})
        while asked:
            asked.pop(0)()
        widget.list_widgets["places"].setLimit(limit)
        widget._last_populate = (None, 0.0)
        widget._populate_features_sync("name")
        while asked:
            asked.pop(0)()
        widget.setCheckedFeatureIds(list(ticked), emit_signal=False)
        widget.said, widget.asked, widget.read = [], asked, read
        widget.updatingCheckedItemList.connect(lambda *args: widget.said.append(args))
        del read[:]
        return widget
    yield make
    for widget in made:
        # Else a list that waits for the canvas reads 15 s later, in the test of another file: PyQt5 stops the whole run.
        widget._cancel_deferred_populate()
        widget.close()
        widget.deleteLater()


@pytest.fixture
def canvas(monkeypatch):
    """The canvas of QGIS: a list of PostgreSQL waits until it is drawn."""
    found = MagicMock()
    found.isDrawing.return_value = False
    waiting = []
    found.mapCanvasRefreshed.connect.side_effect = waiting.append
    monkeypatch.setattr(sys.modules["qgis.utils"], "iface", SimpleNamespace(mapCanvas=lambda: found), raising=False)

    def drawn():
        found.isDrawing.return_value = False
        waiting.pop(0)()
    return SimpleNamespace(draws=lambda: setattr(found.isDrawing, "return_value", True), drawn=drawn)


def rows(widget):
    listed = widget.list_widgets["places"]
    return [listed.item(index) for index in range(listed.count())]


def shown(widget):
    return [item.text() for item in rows(widget) if not item.isHidden()]


def ticked(widget):
    return [item.text() for item in rows(widget) if item.checkState() == Checked]


def greyed(widget):
    return [item.text() for item in rows(widget) if item.data(4) == "False"]


def typed(widget, text):
    """A text typed above the list, once the short wait is over."""
    widget.filter_le.setText(text)
    widget._filter_debounce_timer.stop()
    widget.filter_items(text)


def test_after_unfilter_the_list_offers_everything_again(offers):
    layer = Layer()
    layer.subset = "museum"
    widget = offers(layer, ticked=[4])
    assert shown(widget) == MUSEUMS
    layer.subset = ""
    assert widget.follow_filter() is True
    assert shown(widget) == NAMES and ticked(widget) == ["Louvre"] and not greyed(widget) and not widget.said


def test_nothing_is_read_for_the_same_filter_nor_twice(offers):
    layer = Layer()
    widget = offers(layer)
    assert widget.follow_filter() is False and not widget.read
    layer.subset = "museum"
    assert widget.follow_filter() is True and widget.follow_filter() is False
    assert widget.read == ["museum"]


def test_a_list_never_read_or_without_a_layer_is_left_alone(offers):
    layer = Layer()
    widget = offers(layer)
    widget.list_widgets["places"] = type(widget.list_widgets["places"])("id", True, widget)
    layer.subset = "museum"
    assert widget.follow_filter() is False  # whoever shows it reads it
    widget.list_widgets["places"].setSubsetString("museum")
    widget.layer = None
    assert widget.follow_filter() is False


def test_a_ticked_row_the_filter_hides_stays_in_its_place_and_nobody_is_told(offers):
    layer = Layer()
    widget = offers(layer, ticked=[1, 4])
    layer.subset = "museum"
    widget.follow_filter()
    assert shown(widget) == ["Bastille", *MUSEUMS] and ticked(widget) == ["Bastille", "Louvre"]
    assert greyed(widget) == ["Bastille"] and not widget.said
    layer.subset = ""
    widget.follow_filter()
    assert shown(widget) == NAMES and ticked(widget) == ["Bastille", "Louvre"] and not greyed(widget)


def test_a_filter_of_filtermate_leaves_in_the_list_what_it_left(offers):
    """It reads the list itself, not through ``follow_filter``."""
    layer = Layer()
    widget = offers(layer, ticked=[1, 4])
    layer.subset = "museum"
    widget._populate_features_sync("name", preserve_checked=True)
    assert shown(widget) == MUSEUMS and ticked(widget) == ["Louvre"]


def test_a_filter_of_filtermate_after_one_followed_lets_the_hidden_rows_go(offers):
    layer = Layer()
    widget = offers(layer, ticked=[1, 4])
    layer.subset = "museum"
    widget.follow_filter()
    layer.subset = "4-6"
    widget._populate_features_sync("name", preserve_checked=True)
    assert shown(widget) == ["Louvre", "Orsay", "Vosges"] and ticked(widget) == ["Louvre"]
    widget.setCheckedFeatureIds([4, 6], emit_signal=False)
    layer.subset = "museum"  # the one followed before, now set by a Filter
    widget._populate_features_sync("name", preserve_checked=True)
    assert shown(widget) == MUSEUMS and ticked(widget) == ["Louvre"]


def test_a_feature_gone_from_the_layer_is_not_kept(offers):
    layer = Layer()
    layer.subset = "square"
    widget = offers(layer, ticked=[1])
    layer.rows, layer.subset = PLACES[1:], ""
    widget.follow_filter()
    assert shown(widget) == NAMES[1:] and not ticked(widget)


def test_all_does_not_tick_a_row_the_filter_hides(offers):
    layer = Layer()
    widget = offers(layer, ticked=[1])
    layer.subset = "museum"
    widget.follow_filter()
    widget.setCheckedFeatureIds([4], emit_signal=False)  # selected on the map
    widget.select_all("Select All")
    assert ticked(widget) == MUSEUMS


def test_a_copy_read_without_the_filter_holds_the_hidden_rows_itself(offers):
    """« Add »: once the lists are read from the layer again, a row it does not offer is not chosen any more."""
    layer, copy = Layer(), Layer()
    layer.subset = "museum"
    widget = offers(layer)
    widget._hidden_rows = lambda _list, read: {row[1] for row in read if row[0] not in MUSEUMS} \
        if widget._read_layer() is copy else set()
    widget.reads = lambda _layer: copy
    widget.read_again()
    widget.setCheckedFeatureIds([1, 4], emit_signal=False)
    assert shown(widget) == NAMES and greyed(widget) == ["Bastille", "Concorde", "Vosges"]
    copy.rows, layer.subset = PLACES[1:], "square"
    widget.follow_filter()
    assert shown(widget) == NAMES[1:]  # what it does not hold is gone from the layer
    copy.rows, layer.subset = PLACES, "museum"
    widget.follow_filter()
    widget.setCheckedFeatureIds([1, 4], emit_signal=False)
    widget.reads = lambda _layer: layer
    widget.read_again()
    assert shown(widget) == MUSEUMS and ticked(widget) == ["Louvre"] and len(widget.said) == 1


@pytest.mark.parametrize("one_by_one", [True, False])
def test_the_rows_of_a_long_list_are_looked_for_in_one_pass_where_qgis_compares_each(offers, monkeypatch, one_by_one):
    """2026-12-27: by 500, each chunk was compared with every feature of a layer in memory: 1.1 s a chunk on 100 000.
    One request, and never by their ids in QGIS: OGR reads a KML from the start for each of them (12 s for 3 000)."""
    choice, passes = importlib.import_module(PKG + ".adapters.native_filter.choice"), []

    class Whole(Request):
        setSubsetOfAttributes = Request._same  # noqa: N815 - QGIS name

        def setFilterFids(self, _ids):  # noqa: N802 - QGIS name
            raise AssertionError("asked for by their ids")

    def whole(layer, _request):
        passes.append(layer)
        return iter([Row(id=row[0], name=row[1]) for row in layer.rows if layer.lets_through(row)])
    monkeypatch.setattr(choice, "compares_each", lambda _layer: one_by_one)
    monkeypatch.setattr(choice, "QgsFeatureRequest", Whole)
    monkeypatch.setattr(Layer, "getFeatures", whole, raising=False)
    monkeypatch.setattr(Layer, "fields", lambda self, fields=Layer.fields: SimpleNamespace(
        at=lambda _index: SimpleNamespace(isNumeric=lambda: True), **vars(fields(self))))
    trees = [(number, "Tree %04d" % number, "tree") for number in range(1, 1201)]
    layer, copy = Layer(trees), Layer(trees)
    layer.subset = "1-600"
    widget = offers(layer, limit=5000)
    widget.reads = lambda _layer: copy
    widget.read_again()
    assert shown(widget) == [row[1] for row in trees] and greyed(widget) == [row[1] for row in trees[600:]]
    assert [row[0] for row in widget.rowsOf(range(101, 1201), copy)] == [row[1] for row in trees[100:]]
    assert passes == ([layer, copy] if one_by_one else [])
    del passes[:]
    assert len(widget.rowsOf(range(1, 501), copy)) == 500 and passes == [], "one chunk is asked as before"


def test_the_ticked_rows_are_read_once_until_a_row_changes(offers, monkeypatch):
    """2026-12-28: the dock asks for them at each refresh: 19 times in a row as a panel was removed, 0.1 s each of 30,000."""
    widget = offers(Layer(), ticked=[3, 4])
    rows, read = widget.list_widgets["places"], []
    monkeypatch.setattr(type(rows), "item", lambda self, index, item=type(rows).item: read.append(index) or item(self, index))

    def asked():
        del read[:]
        found = [row[0] for row in widget.checkedItems()]
        assert sorted(row[1] for row in widget.checkedItems()) == sorted(widget.getCheckedFeatureIds())
        assert len(read) <= rows.count()
        return found, bool(read)
    asked()
    assert asked() == (["Invalides", "Louvre"], False)
    widget.checkedItems()[0][0] = "another"  # what is given is the caller's own
    assert asked() == (["Invalides", "Louvre"], False)
    rows.item(0).setCheckState(Checked)
    assert asked() == (["Bastille", "Invalides", "Louvre"], True)
    blocked = rows.blockSignals(True)  # as while the list follows the map
    rows.item(0).setCheckState(QtCore.Qt.CheckState.Unchecked)
    rows.blockSignals(blocked)
    assert asked() == (["Invalides", "Louvre"], True)
    rows.item(2).setText("Musée")
    assert asked() == (["Louvre", "Musée"], True)
    rows.insertItem(0, rows.takeItem(3))
    assert asked() == (["Louvre", "Musée"], True) and asked()[1] is False
    rows.takeItem(0)
    assert asked() == (["Musée"], True)
    rows.clear()
    assert asked()[0] == []


# --- a text typed above the list ------------------------------------------------------------------------------------

@pytest.mark.parametrize("again", ["follow_filter", "read_again"])
def test_the_text_typed_hides_the_rows_whoever_reads_them(offers, again):
    layer = Layer()
    layer.subset = "museum"
    widget = offers(layer, ticked=[3])
    typed(widget, "o")
    assert shown(widget) == ["Louvre", "Orsay"]
    said = []
    widget.filteringCheckedItemList.connect(lambda: said.append(True))
    layer.subset = ""
    del widget.read[:]
    getattr(widget, again)()
    assert shown(widget) == ["Concorde", "Louvre", "Orsay", "Vosges"] and ticked(widget) == ["Invalides"]
    assert len(widget.read) == 1  # it holds every row: nothing to search the layer for
    assert widget.filter_le.text() == "o" and not said  # nobody typed: the map is not selected again


def test_a_list_now_cut_is_searched_for_the_text_typed_and_keeps_its_ticks(offers):
    layer = Layer(TREES)
    layer.subset = "1-10"
    widget = offers(layer, limit=20, ticked=[5])
    typed(widget, "0")
    layer.subset = "11-60"  # hides the tree ticked, and leaves more than the list holds
    widget.follow_filter()
    assert shown(widget) == ["Tree 05", "Tree 20", "Tree 30", "Tree 40", "Tree 50", "Tree 60"]
    assert ticked(widget) == greyed(widget) == ["Tree 05"]
    typed(widget, "4")
    assert shown(widget) == ["Tree 14", "Tree 24", "Tree 34", *("Tree %d" % number for number in range(40, 50)),
                             "Tree 54"]
    assert ticked(widget) == ["Tree 05"]  # out of sight, still chosen
    typed(widget, "")
    assert len(shown(widget)) == 21 and ticked(widget) == ["Tree 05"]


def test_a_list_searched_is_searched_again(offers):
    layer = Layer(TREES)
    widget = offers(layer, limit=20)
    typed(widget, "4")
    del widget.read[:]
    layer.subset = "31-60"
    widget.follow_filter()
    assert shown(widget) == ["Tree 34"] + ["Tree %d" % number for number in range(40, 50)] + ["Tree 54"]
    assert len(widget.read) == 1  # for its text at once


def test_the_list_of_one_feature_is_told_nothing_of_the_filter_before(offers):
    """``currentVisibleFeatures`` limits it to what a text lets through here."""
    layer = Layer()
    layer.subset = "museum"
    widget = offers(layer)
    typed(widget, "o")
    assert [row[0] for row in widget.currentVisibleFeatures()] == ["Louvre", "Orsay"]
    layer.subset = ""
    assert widget.currentVisibleFeatures() is False  # not read again yet
    widget.follow_filter()
    assert [row[0] for row in widget.currentVisibleFeatures()] == ["Concorde", "Louvre", "Orsay", "Vosges"]
    typed(widget, "")
    assert widget.currentVisibleFeatures() is False  # no text: nothing is held back
    typed(widget, "o")
    widget.filter_le.clear()
    widget._last_populate = (None, 0.0)
    widget.read_again()
    assert widget.currentVisibleFeatures() is False


# --- rows that come later -------------------------------------------------------------------------------------------

def test_while_the_canvas_draws_what_is_ticked_or_typed_meanwhile_stays(offers, canvas):
    layer = Layer(provider="postgres")
    widget = offers(layer, ticked=[4])
    canvas.draws()
    layer.subset = "museum"
    assert widget.follow_filter() is True and shown(widget) == NAMES
    rows(widget)[0].setCheckState(Checked)  # Bastille, that the filter hides
    widget._emit_checked_items_update(force_emit=True)
    typed(widget, "l")
    del widget.said[:]
    canvas.drawn()
    assert shown(widget) == ["Bastille", "Invalides", "Louvre"] and not widget.said
    assert ticked(widget) == ["Bastille", "Louvre"] and greyed(widget) == ["Bastille"]


def test_features_selected_on_the_map_while_the_canvas_draws_are_ticked_once_read(offers, canvas):
    layer = Layer(provider="postgres")
    layer.subset = "museum"
    widget = offers(layer, ticked=[4])
    canvas.draws()
    layer.subset = ""
    widget.follow_filter()
    widget.setCheckedFeatureIds([2, 6], emit_signal=False)
    assert not ticked(widget)  # they have no row yet
    canvas.drawn()
    assert shown(widget) == NAMES and ticked(widget) == ["Concorde", "Vosges"] and not widget.said


def test_a_selection_taken_off_while_the_canvas_draws_does_not_come_back(offers, canvas):
    layer = Layer(provider="postgres")
    layer.subset = "museum"
    widget = offers(layer)
    canvas.draws()
    layer.subset = ""
    widget.follow_filter()
    widget.setCheckedFeatureIds([2, 6], emit_signal=False)
    widget.setCheckedFeatureIds([], emit_signal=False)
    canvas.drawn()
    assert shown(widget) == NAMES and not ticked(widget)


@pytest.mark.parametrize("limit, hidden", [(1000, ["Bastille", "Concorde"]), (2, ["Bastille"])])
def test_a_row_ticked_while_a_service_answers_stays(offers, limit, hidden):
    """``hidden``: on a list cut at its limit, nobody asked whether the filter hides the one ticked since."""
    layer = Layer(provider="WFS")
    widget = offers(layer, limit=limit, ticked=[1])
    layer.subset = "museum"
    assert widget.follow_filter() is True
    assert widget.follow_filter() is False  # asked for since the filter changed
    rows(widget)[1].setCheckState(Checked)
    widget._emit_checked_items_update(force_emit=True)
    del widget.said[:]
    while widget.asked:
        widget.asked.pop(0)()
    assert ticked(widget) == ["Bastille", "Concorde"] and greyed(widget) == hidden and not widget.said
    assert widget._is_feature_in_layer("id", 1) is False and widget._is_feature_in_layer("id", 3) is True


def test_a_feature_selected_on_the_map_while_a_service_answers_is_ticked_beyond_a_list_now_cut(offers):
    """The text typed is then searched for: that second read ended the one that looked for the feature."""
    layer = Layer(TREES, provider="WFS")
    layer.subset = "1-10"
    widget = offers(layer, limit=20, ticked=[5])
    typed(widget, "0")
    layer.subset = "11-60"
    widget.follow_filter()
    widget.setCheckedFeatureIds([55], emit_signal=False)
    while widget.asked:
        widget.asked.pop(0)()
    assert ticked(widget) == ["Tree 55"] and "Tree 60" in shown(widget) and "Tree 11" not in shown(widget)


def test_what_a_service_finds_for_a_text_is_shown_as_it_answers(offers, monkeypatch):
    """It leaves out the accents, or the space typed after a word: the rows it found were hidden at once."""
    monkeypatch.setattr(type(offers(Layer())), "_search_expression",
                        lambda _self, _shown_by, text: text.lower().replace("é", "e"))
    widget = offers(Layer(TREES, provider="WFS"), limit=20)
    for text, found in (("treé 1", 10), ("10 ", 1)):
        typed(widget, text)
        while widget.asked:
            widget.asked.pop(0)()
        assert len(shown(widget)) == found, text
    typed(widget, "10 1")
    assert not shown(widget)  # while it is asked again, the rows of before are not its answer


def test_a_space_typed_after_a_word_hides_nothing_more(offers):
    widget = offers(Layer())
    typed(widget, "louvre ")
    assert shown(widget) == ["Louvre"]


@pytest.mark.parametrize("refusal", ["expression_refusal", "read_refusal"])
def test_a_list_a_service_cannot_read_says_it_once(offers, monkeypatch, refusal):
    tasks = importlib.import_module(PKG + ".adapters.qgis.async_query")
    feedback = importlib.import_module(PKG + ".infrastructure.feedback")
    layer = Layer(provider="WFS")
    widget = offers(layer)
    typed(widget, "o")
    assert widget.currentVisibleFeatures()
    said = []
    monkeypatch.setattr(feedback, "show_warning", lambda *args: said.append(args))
    monkeypatch.setattr(tasks, "refusal_message", str)
    monkeypatch.setattr(tasks, refusal, lambda *_args: "refused")
    layer.subset = "museum"
    widget.follow_filter()
    widget.follow_filter()
    assert len(said) == 1
    assert widget.currentVisibleFeatures() is False  # its rows are those of the filter before


# --- what is chosen: read by the list of one feature, linked to this one, and by « Several » as it opens ---

def chosen(widget):
    return [row[1] for row in widget.currentSelectedFeatures() or []]


def click(widget, *names):
    listed = widget.list_widgets["places"]
    for item in [item for item in rows(widget) if item.text() in names]:
        QTest.mouseClick(listed.viewport(), QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
                         listed.visualItemRect(item).center())


def test_what_is_chosen_is_what_is_ticked_click_after_click(offers):
    """2026-12-26: a click was not kept. The rows unticked one by one stayed what « One » offered, until « None »."""
    widget = offers(Layer())
    widget.resize(300, 400)
    widget.show()
    assert widget.currentSelectedFeatures() is False
    click(widget, "Bastille", "Louvre", "Orsay")
    assert ticked(widget) == ["Bastille", "Louvre", "Orsay"] and chosen(widget) == [1, 4, 5]
    click(widget, "Louvre")
    assert chosen(widget) == [1, 5]
    click(widget, "Bastille", "Orsay")
    assert not ticked(widget) and widget.currentSelectedFeatures() is False


def test_features_selected_on_the_map_then_unticked_are_no_longer_chosen(offers):
    widget = offers(Layer(), ticked=[2, 4, 6])
    widget.resize(300, 400)
    widget.show()
    assert chosen(widget) == [2, 4, 6]
    # Just after the map, an empty list is not announced: it would empty the selection being made there
    widget.setDockwidgetRef(SimpleNamespace(_syncing_from_qgis=False, _sync_protection_until=time.time() + 60))
    click(widget, "Concorde")
    assert chosen(widget) == [4, 6]
    assert widget.uncheck_feature(4) and chosen(widget) == [6]  # its cross, in the band of the duo
    del widget.said[:]
    widget._last_emit_time = 0
    click(widget, "Vosges")
    assert widget.currentSelectedFeatures() is False and not widget.said


def test_all_and_none_are_what_is_chosen_too(offers):
    layer = Layer()
    widget = offers(layer, ticked=[1])
    layer.subset = "museum"
    widget.follow_filter()
    widget.select_all("Select All (subset)")
    assert chosen(widget) == [1, 3, 4, 5]
    widget.deselect_all("De-select All (subset)")
    assert ticked(widget) == ["Bastille"] and chosen(widget) == [1]  # still ticked, though the filter hides it
    widget.deselect_all("De-select All")
    assert widget.currentSelectedFeatures() is False
    widget.setCheckedFeatureIds([4], emit_signal=False)
    widget.setCheckedFeatureIds([], emit_signal=False)
    assert widget.currentSelectedFeatures() is False


def test_what_is_chosen_is_kept_in_the_order_announced(offers):
    """A web service is asked for the rows announced; the same ones in another order would be asked again."""
    widget = offers(Layer([(1, "Vosges", "square"), (2, "Bastille", "square"), (3, "Louvre", "museum")]))
    widget.setSortOrder("DESC")
    while widget.asked:
        widget.asked.pop(0)()
    widget.select_all("Select All")
    assert [row[1] for row in widget.said[-1][0]] == chosen(widget) == [2, 3, 1]


def test_the_list_says_that_it_is_shown(offers):
    widget, said = offers(Layer()), []
    widget.shown.connect(lambda: said.append(True))
    widget.show()
    widget.hide()
    widget.show()
    assert len(said) == 2
