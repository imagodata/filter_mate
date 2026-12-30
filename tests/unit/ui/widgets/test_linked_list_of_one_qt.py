"""What the list of one feature of EXPLORING offers, linked to the list of several (26/12/2026): the features ticked
there as they are now. Unticked one by one, they stayed the only ones offered.

The list of several is the real widget; the linking is the method of the controller, on a layer that stands for QGIS.
The whole way in QGIS is tests/qgis_headless/check_several_follows_filter.py."""
import ast
import importlib
import re
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock

import pytest

from .test_feature_list_follows_filter import (  # noqa: F401 - offers is a fixture
    MUSEUMS, NAMES, Expression, Layer, click, offers, rows, ticked, typed,
)
from .test_module_tab_qt import PKG, ROOT, real_qt  # noqa: F401 - real_qt is a fixture

pytestmark = pytest.mark.unit
SOURCE = ROOT / "ui" / "controllers" / "exploring_controller.py"


class Text(Expression):
    def isField(self):  # noqa: N802 - QGIS name
        return " " not in self.text


class Request:
    """Neither geometry nor field, and no more rows than needed: what the link may ask of a layer."""
    Flag = SimpleNamespace(NoGeometry=1)

    def __init__(self):
        self.text, self.limit, self.light, self.ids = "", None, [], None

    def setFilterExpression(self, text):  # noqa: N802 - QGIS name
        self.text = text
        return self

    def setFilterFids(self, ids):  # noqa: N802 - QGIS name
        self.ids = ids
        return self

    def setFilterFid(self, fid):  # noqa: N802 - QGIS name
        return self.setFilterFids([fid])

    def setSubsetOfAttributes(self, indexes):  # noqa: N802 - QGIS name
        assert indexes == [0]  # the key alone
        self.light.append("no field")

    def setFlags(self, flags):  # noqa: N802 - QGIS name
        self.light.append(flags)

    def setNoAttributes(self):  # noqa: N802 - QGIS name
        self.light.append("no field")

    def setLimit(self, limit):  # noqa: N802 - QGIS name
        self.limit = limit


class Places(Layer):
    """Counts the rows it gives. ``selected``: the ids in QGIS of what is selected on the map, hidden or not, as a file
    gives a feature asked by its id."""
    given, selected, file = 0, (), None

    def selectedFeatureIds(self):  # noqa: N802 - QGIS name
        return list(self.selected)

    def selectedFeatures(self):  # noqa: N802 - QGIS name
        return [self.feature(fid) for fid in self.selected]

    def fields(self):
        return SimpleNamespace(indexOf=lambda name: {"id": 0, "name": 1}.get(name, -1),
                               field=lambda _name: SimpleNamespace(isNumeric=lambda: True))

    def kept(self, text):
        """The names an expression of the link keeps, of what the filter lets through."""
        keys = [int(key) for key in re.findall(r"\d+", text)]
        return [row[1] for row in self.rows if self.lets_through(row) and (not keys or row[0] in keys)]

    def getFeatures(self, request):  # noqa: N802 - QGIS name
        assert self.provider != "WFS", "a web service is not read to link two lists"
        assert request.light == [1, "no field"]
        found = self.kept(request.text)[:request.limit] if request.ids is None else [
            self.feature(fid) for fid in request.ids]
        self.given += len(found)
        return iter(found)

    def getFeature(self, fid):  # noqa: N802 - QGIS name
        assert self.provider != "WFS", "a web service is not read to link two lists"
        return self.feature(fid)

    def feature(self, fid):
        """Its id in QGIS is not its key: 100 more."""
        row = next((row for row in self.rows if row[0] + 100 == fid), None)
        return SimpleNamespace(id=lambda: fid, isValid=lambda: row is not None, attribute=lambda index: row[index])


class Link(SimpleNamespace):
    """The controller: a timer of Qt keeps no hold on it."""


@pytest.fixture
def linked(offers, monkeypatch):  # noqa: F811
    """``make(layer, ticked, group)``: the list of several, and what « One » offers once linked."""
    choice = importlib.import_module(PKG + ".adapters.native_filter.choice")
    monkeypatch.setattr(choice, "QgsFeatureRequest", Request)
    monkeypatch.setattr(choice, "_with_layer_context", lambda request, _layer: request)
    probe = importlib.import_module(PKG + ".adapters.qgis.source_capability_probe")
    monkeypatch.setattr(probe, "capability_for_layer",
                        lambda _layer: SimpleNamespace(is_remote_service=True, key_list_limit=4, in_list_max=None))
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.modules.long_reads"), "long_file", lambda layer: layer.file)
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
    controller = next(node for node in tree.body if getattr(node, "name", "") == "ExploringController")
    space = {"__package__": PKG + ".ui.controllers", "logger": MagicMock(), "QgsExpression": Text,
             "QgsFeatureRequest": Request, "MOST_LINKS_KNOWN": 2}
    names = ("exploring_link_widgets", "_expression_of_rows", "_multiple_filter", "_chosen_apart", "forget_ticks",
             "_keys_of", "_link_read", "_link_again", "_cancel_remote_reads")
    found = [node for node in controller.body if getattr(node, "name", "") in names]
    assert len(found) == len(names)
    exec(compile(ast.Module(body=found, type_ignores=[]), str(SOURCE), "exec"), space)

    def make(layer, chosen=(), group="single_selection", custom="name", whole=None):
        several = offers(layer, ticked=chosen)
        several.resize(300, 400)
        several.show()
        one = SimpleNamespace(text="", filterExpression=lambda: one.text,
                              setFilterExpression=lambda text: setattr(one, "text", text),
                              feature=lambda: layer.feature(dock._last_single_selection_fid))
        props = {"infos": {"primary_key_name": "id", "primary_key_is_numeric": True},
                 "exploring": {"is_linking": True, "custom_selection_expression": custom,
                               "single_selection_expression": "name", "multiple_selection_expression": "name"}}
        dock = SimpleNamespace(
            widgets_initialized=True, current_layer=layer, current_exploring_groupbox=group,
            _last_single_selection_fid=None, _last_single_selection_layer_id=None,
            PROJECT_LAYERS={"places": props},
            widgets={"EXPLORING": {"SINGLE_SELECTION_FEATURES": {"WIDGET": one},
                                   "MULTIPLE_SELECTION_FEATURES": {"WIDGET": several}}})
        link = Link(
            _dockwidget=dock, _link_reads=None, _link_known={}, _choice_layer=lambda: whole or layer, _remote_selection_plan=lambda _layer, items: (
                None, '"id" IN (%s)' % ", ".join(str(row[1]) for row in items)))
        for name in names:
            setattr(link, name, MethodType(space[name], link))
        dock._exploring_ctrl = link

        def offered():
            link.exploring_link_widgets()
            return layer.kept(one.text)

        def choose(name, where="places"):
            """In « One »; without a name, what is kept as its choice."""
            if name is not None:
                one.dock._last_single_selection_fid = 101 + NAMES.index(name)
                one.dock._last_single_selection_layer_id = where
            fid = one.dock._last_single_selection_fid
            return None if fid is None else NAMES[fid - 101]
        one.dock, one.choose = dock, choose
        return several, offered, one
    return make


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_one_offers_what_is_ticked_now(linked, provider):
    several, offered, _one = linked(Places(provider=provider))
    assert offered() == NAMES
    click(several, "Bastille", "Louvre", "Orsay")
    assert offered() == ["Bastille", "Louvre", "Orsay"]
    click(several, "Louvre")
    assert offered() == ["Bastille", "Orsay"]
    click(several, "Orsay")
    assert offered() == NAMES  # a single one, as a feature clicked on the map: another can be chosen
    click(several, "Bastille")
    assert offered() == NAMES


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_one_ticked_is_what_it_offers_while_several_is_open(linked, provider):
    _several, offered, _one = linked(Places(provider=provider), [4], "multiple_selection")
    assert offered() == ["Louvre"]


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
@pytest.mark.parametrize("group", ["single_selection", "multiple_selection"])
def test_a_filter_that_hides_all_that_is_ticked_does_not_leave_it_empty(linked, provider, group):
    layer = Places(provider=provider)
    several, offered, _one = linked(layer, [1, 2], group)
    assert offered() == ["Bastille", "Concorde"]
    layer.subset = "museum"
    assert offered() == MUSEUMS  # before the list of several is read again
    several.follow_filter()
    while several.asked:
        several.asked.pop(0)()
    assert ticked(several) == ["Bastille", "Concorde"] and offered() == MUSEUMS
    layer.subset = ""
    several.follow_filter()
    while several.asked:
        several.asked.pop(0)()
    assert offered() == ["Bastille", "Concorde"]


def filtermate(several, layer, subset):
    """Filter: the rows are read again at once, and those it hides go."""
    layer.subset = subset
    several._last_populate = (None, 0.0)
    several.setDisplayExpression("name", preserve_checked=True)
    while several.asked:
        several.asked.pop(0)()


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_rows_that_filtermate_took_away_are_offered_as_they_are_ticked(linked, provider):
    """A filter that hides them all leaves « One » every feature; shown again, they are ticked, and offered alone."""
    layer = Places(provider=provider)
    several, offered, _one = linked(layer, [1, 2])
    assert offered() == ["Bastille", "Concorde"]
    filtermate(several, layer, "museum")
    assert not ticked(several) and offered() == MUSEUMS
    typed(several, "or")
    assert offered() == ["Orsay"]
    typed(several, "")
    filtermate(several, layer, "")
    assert ticked(several) == offered() == ["Bastille", "Concorde"]


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_a_feature_chosen_while_the_ones_ticked_are_hidden_stays(linked, provider):
    """The filter taken off, « One » went down to the ones ticked, and to one of them, without a gesture."""
    layer = Places(provider=provider)
    several, offered, one = linked(layer, [1, 2])
    layer.subset = "museum"
    assert offered() == MUSEUMS
    one.choose("Orsay")
    layer.subset = ""
    assert offered() == NAMES and one.choose(None) == "Orsay"
    one.dock.current_exploring_groupbox = "multiple_selection"  # « Several » opened: the ones ticked are the choice
    assert offered() == ["Bastille", "Concorde"] and one.choose(None) is None


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_a_feature_chosen_alone_is_let_go_once_others_are_ticked(linked, provider):
    """« One » showed one of these, and the one chosen before was selected on the map and used by Filter."""
    several, offered, one = linked(Places(provider=provider), group="multiple_selection")
    one.choose("Orsay")
    click(several, "Orsay")
    assert offered() == ["Orsay"] and one.choose(None) == "Orsay"
    click(several, "Bastille")
    assert offered() == ["Bastille", "Orsay"] and one.choose(None) == "Orsay"
    click(several, "Orsay")
    assert offered() == ["Bastille"] and one.choose(None) is None


@pytest.mark.parametrize("name, where", [("Bastille", "places"), ("Orsay", "others")])
def test_a_feature_ticked_or_chosen_in_another_layer_does_not_hold_the_list(linked, name, where):
    _several, offered, one = linked(Places(), [1, 2])
    one.choose(name, where)
    assert offered() == ["Bastille", "Concorde"] and one.choose(None) == name


def test_a_choice_that_is_not_known_does_not_hold_the_list(linked):
    layer = Places(provider="WFS")
    _several, offered, one = linked(layer, [1, 2])
    one.choose("Orsay")
    one.feature = lambda: layer.feature(103)  # « One » reads its list again: it shows another one for now
    assert offered() == ["Bastille", "Concorde"]
    gone = Places()
    _several, offered, one = linked(gone, [1, 2])
    one.dock._last_single_selection_fid, one.dock._last_single_selection_layer_id = 999, "places"
    assert offered() == ["Bastille", "Concorde"]


@pytest.mark.parametrize("cut", ["setTruncated", "setSearchText", "setSubsetString"])
def test_a_list_that_lacks_some_rows_does_not_say_what_is_ticked(linked, cut):
    several, offered, _one = linked(Places(), [1, 2])
    listed = several.list_widgets["places"]
    getattr(listed, cut)({"setTruncated": True, "setSearchText": "orsay", "setSubsetString": None}[cut])
    for item in rows(several):
        item.setCheckState(type(item.checkState()).Unchecked)
    assert offered() == ["Bastille", "Concorde"]


def test_adding_to_the_filter_the_ones_it_hides_can_be_chosen(linked):
    """« Add »: the two lists, and what is chosen, are read on the layer without its filter (``_choice_layer``)."""
    layer = Places()
    several, offered, one = linked(layer, [1, 2], whole=Places())
    layer.subset = "museum"
    several.follow_filter()
    offered()
    assert ticked(several) == ["Bastille", "Concorde"] and one.text == '"id" IN (1, 2)'


def test_the_custom_expression_stays_when_the_ones_ticked_are_hidden(linked):
    layer = Places()
    _several, offered, one = linked(layer, [1, 2], custom='"id" > 0')
    offered()
    assert one.text == '("id" > 0) AND ("id" IN (1, 2))'
    layer.subset = "museum"
    offered()
    assert one.text == '"id" > 0'


def test_two_rows_are_read_however_many_are_ticked(linked):
    layer = Places()
    several, offered, _one = linked(layer)
    several.select_all("Select All")
    assert offered() == NAMES and layer.given == 2


@pytest.mark.parametrize("provider", ["ogr", "WFS"])
def test_a_text_typed_lets_its_rows_through_and_nothing_is_read_of_a_service(linked, provider):
    several, offered, _one = linked(Places(provider=provider))
    typed(several, "o")
    assert offered() == ["Concorde", "Louvre", "Orsay", "Vosges"]
    typed(several, "zzz")
    assert offered() == NAMES


def test_rows_gone_from_the_layer_since_do_not_leave_it_empty(linked):
    layer = Places()
    several, offered, _one = linked(layer)
    typed(several, "bas")
    assert offered() == ["Bastille"]
    layer.rows = layer.rows[1:]
    assert offered() == NAMES[1:]


def test_more_than_a_service_can_be_sent_does_not_limit_it(linked):
    several, offered, one = linked(Places(provider="WFS"), [1, 2, 3, 4])
    assert offered() == NAMES[:4]
    click(several, "Orsay")
    assert offered() == NAMES and one.text == ""


def test_rows_that_cannot_be_read_do_not_limit_it(linked, monkeypatch):
    layer = Places()
    _several, offered, _one = linked(layer, [1, 2])
    assert offered() == ["Bastille", "Concorde"]
    monkeypatch.setattr(layer, "getFeatures", MagicMock(side_effect=RuntimeError("the connection is lost")))
    assert offered() == NAMES


# --- a long file ----------------------------------------------------------------------------------------------------

class Filed(Places):
    """A GeoJSON of 300 000 places: QGIS opens it again after each filter, and goes through it to find one of them."""
    file, here, edits = ("places.geojson", 1), True, (0, 0)

    def undoStack(self):  # noqa: N802 - QGIS name
        return SimpleNamespace(index=lambda: self.edits[0], count=lambda: self.edits[1])

    def getFeatures(self, request):  # noqa: N802 - QGIS name
        assert not self.here, "read on the thread of the interface"
        reads = importlib.import_module(PKG + ".adapters.modules.long_reads")
        assert reads.OPENING.locked(), "opened as another task opens it, that QGIS may close it for"
        return super().getFeatures(request)

    def getFeature(self, fid):  # noqa: N802 - QGIS name
        raise AssertionError("read on the thread of the interface")


class Reading:
    """What ``submit_query`` makes, run when the test says so."""
    error = None

    def __init__(self, layer, compute, deliver):
        self.layer, self.compute, self.deliver, self.settled = layer, compute, deliver, []
        self.when_settled = self.settled.append

    def isCanceled(self):  # noqa: N802 - QGIS name
        return False

    def features(self, request):
        return self.layer.getFeatures(request)

    def end(self, fails=False):
        self.layer.here = False
        found = self.compute(self)
        self.layer.here = True
        if fails:
            self.error = OSError("the file is held")
        else:
            self.deliver(found)
        for tell in self.settled:
            tell()


@pytest.fixture
def filed(linked, monkeypatch):
    """``linked``, on a long file: ``tasks``, those that read it; ``again``, each time the lists are told to follow."""
    at = SimpleNamespace(tasks=[], again=[])

    def submit(_owner, _attribute, layer, _description, compute, deliver, **_options):
        at.tasks.append(Reading(layer, compute, deliver))
        return at.tasks[-1]
    monkeypatch.setattr(importlib.import_module(PKG + ".adapters.qgis.async_query"), "submit_query", submit)
    monkeypatch.setattr(importlib.import_module(PKG + ".ui.controllers.whole_choices"), "whole_choices",
                        lambda _dock: SimpleNamespace(schedule=lambda: at.again.append(1)))
    at.layer = Filed()
    at.several, at.offered, at.one = linked(at.layer, [1, 2], "multiple_selection")
    return at


def test_a_long_file_is_read_in_a_task(filed):
    """2026-12-29: after each filter QGIS was held 1.3 s by the link of the two lists, for 300 000 places of a GeoJSON."""
    filed.one.text = '"id" IN (5)'
    assert filed.offered() == ["Orsay"]  # as it was, until the task has read it
    filed.tasks[0].end()
    assert filed.again == [1] and filed.offered() == ["Bastille", "Concorde"]
    assert filed.offered() == ["Bastille", "Concorde"] and len(filed.tasks) == 1  # nothing changed: nothing is read
    filed.layer.subset = "museum"
    filed.offered()
    assert filed.one.text == '"id" IN (1, 2)' and len(filed.tasks) == 2
    filed.tasks[1].end()
    assert filed.offered() == MUSEUMS
    filed.layer.subset = ""
    assert filed.offered() == ["Bastille", "Concorde"] and len(filed.tasks) == 2  # read before, in the same file


@pytest.mark.parametrize("chosen, kept", [("Orsay", None), ("Bastille", "Bastille")])
def test_so_is_the_feature_chosen_in_one(filed, chosen, kept):
    filed.one.choose(chosen)
    for turn in range(2):
        filed.offered()
        assert not filed.one.text and filed.one.choose(None) == chosen and len(filed.tasks) == turn + 1
        filed.tasks[turn].end()
    assert filed.offered() == ["Bastille", "Concorde"] and filed.one.choose(None) == kept


def test_a_long_file_that_cannot_be_read_does_not_limit_it(filed):
    filed.one.text = '"id" IN (5)'
    filed.offered()
    filed.tasks[0].end(fails=True)
    assert filed.offered() == NAMES and len(filed.tasks) == 1  # it is tried again later


@pytest.mark.parametrize("change", [{"file": ("places.geojson", 2)}, {"edits": (1, 1)}, {"edits": (0, 1)}],
                         ids=["written since", "edited", "an edit undone"])
def test_a_long_file_that_is_no_longer_the_same_is_read_again(filed, change):
    filed.offered()
    filed.tasks[0].end()
    filed.offered()
    for name, value in change.items():
        setattr(filed.layer, name, value)
    filed.offered()
    assert len(filed.tasks) == 2


def test_the_link_of_a_layer_left_meanwhile_is_no_longer_read(filed):
    """Its file stays open as long as a task reads it, for a layer that is not shown."""
    filed.offered()
    link, slot = filed.one.dock._exploring_ctrl, MagicMock()
    link._link_reads._slot = slot
    link._cancel_remote_reads()
    slot.cancel.assert_called_once_with()
    assert not link._link_reads.busy
