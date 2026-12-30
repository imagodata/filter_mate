# -*- coding: utf-8 -*-
"""The long layers of the panels, read in a task (adapters/modules/long_reads.py, adapters/modules/facets.py ``Tables``).

2026-12-27: the first view of a panel read up to 500 000 features on the thread of the interface, and so did each filter
of FILTERING: QGIS stood still for seconds. The real classes; a task is run by the test, when it says. With QGIS and its
real tasks: tests/qgis_headless/check_facets.py.
"""
import importlib
import re
import threading
import types
import weakref

import pytest

from .test_layout_edit_guards import _PKG

pytestmark = pytest.mark.unit

facets = importlib.import_module(_PKG + ".adapters.modules.facets")
long_reads = importlib.import_module(_PKG + ".adapters.modules.long_reads")
async_query = importlib.import_module(_PKG + ".adapters.qgis.async_query")
feature_count = importlib.import_module(_PKG + ".adapters.qgis.feature_count")
introspection = importlib.import_module(_PKG + ".adapters.public_api.introspection")
Waits, Unread, LongReads, Tables = long_reads.Waits, long_reads.Unread, long_reads.LongReads, facets.Tables
KIND, HEIGHT = (False, "kind"), (False, "height")


class Request:
    """A feature request that asks for nothing in particular, but for a part of the map (``rect``), some features
    (``fids``), those an expression keeps (``text``) or a limit."""

    class Flag:
        NoGeometry = 1

    def __init__(self, rect=None, fids=(), text=None):
        self.rect, self.fids, self.text, self.most = rect, fids, text, -1

    def setLimit(self, most):  # noqa: N802 - QGIS name
        self.most = most
        return self

    def limit(self):
        return self.most

    def filterRect(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(isNull=lambda: self.rect is None)

    def filterFids(self):  # noqa: N802 - QGIS name
        return self.fids

    def filterExpression(self):  # noqa: N802 - QGIS name
        return self.text

    def __getattr__(self, _name):
        return lambda *_args: self


class Layer:
    """``count`` features of a GeoPackage, their id as their height; ``reads``: how many times it was read, a task or not.

    ``bad``: how many of the next readings open the file without its tables, then give none of its features; ``True``:
    all of them, as long as the connection QGIS keeps on the file is not let go (``Opened``). ``added``: the features of
    the edits, which the file does not hold; ``elsewhere``: no feature is in the part of the map asked for."""

    storage = "GPKG"

    def __init__(self, key, count):
        self.key, self.count, self.reads, self.subset, self.bad = key, count, 0, "", 0
        self.added, self.elsewhere = 0, False

    def id(self):
        return self.key

    name = id

    def subsetString(self):  # noqa: N802 - QGIS name
        return self.subset

    def isEditable(self):  # noqa: N802 - QGIS name
        return False

    def providerType(self):  # noqa: N802 - QGIS name
        return "ogr"

    def source(self):
        return f"/tmp/file.gpkg|layername={self.key}"

    def dataProvider(self):  # noqa: N802 - QGIS name
        """``invalidateConnections`` does nothing: QgsOgrProvider has none of its own (QGIS 3.28 to 4.4)."""
        return types.SimpleNamespace(storageType=lambda: self.storage, invalidateConnections=lambda _source: None)

    def fields(self):
        names = ["kind", "height"]
        return types.SimpleNamespace(lookupField=lambda name: names.index(name) if name in names else -1,
                                     fieldOrigin=lambda _index: 1)

    def allFeatureIds(self):  # noqa: N802 - QGIS name
        return [feature.id() for feature in self._features()]

    def _features(self, bad=False):
        return [types.SimpleNamespace(id=lambda key=key: key,
                                      attribute=lambda index, key=key: ("house", "shop")[key % 2] if index == 0 else key)
                for key in [*range(-2, -2 - self.added, -1), *range(0 if bad else self.count)]]

    def getFeatures(self, request=None):  # noqa: N802 - QGIS name
        self.reads += 1
        bad = bool(self.bad)
        if bad and self.bad is not True:
            self.bad -= 1
        return iter(self._features(bad or self.elsewhere and getattr(request, "rect", None) is not None))


class Opened:
    """A second layer on the file, as ``_let_go`` makes one: QGIS lets go of the connections it keeps on a file when
    the provider of a layer on it goes (the destructor of QgsOgrProvider), and not before. ``on``: those of the file."""

    on, made = {}, []

    class LayerOptions:
        def __init__(self, *_options):
            pass

    def __init__(self, source, _name, provider, _options):
        assert provider == "ogr"
        self.layer = self.on.get(source)
        self.made.append(source)

    def __del__(self):
        if self.layer is not None and self.layer.bad is True:
            self.layer.bad = 0


class Task:
    """What ``submit_query`` makes, run when the test says so."""

    def __init__(self, layer, compute, deliver):
        self.layer, self.compute, self.deliver = layer, compute, deliver
        self.error, self.over, self.cancelled, self.after, self.quiet = None, False, False, [], False

    def features(self, request, source=None):
        for feature in (self.layer if source is None else source).getFeatures(request):
            if self.cancelled:
                return
            yield feature

    def own_source(self, layer):
        return layer

    def isCanceled(self):  # noqa: N802 - QGIS name
        return self.cancelled

    def when_settled(self, callback):
        self.after.append(callback)

    def cancel(self):
        self.cancelled = True
        self.finish()

    def run(self):
        """The task reads, then the main thread is told, as QGIS does."""
        assert not self.over
        try:
            found = self.compute(self)
        except (ValueError, Unread) as error:
            self.error = error
        else:
            if not self.cancelled:
                self.deliver(found)
        self.finish()

    def finish(self):
        if not self.over:
            self.over = True
            for callback in self.after:
                callback()


class Sliced(Task):
    """The same on the thread of the interface, a part at a time: ``run`` goes on until the end."""

    def __init__(self, layer, compute, deliver):
        super().__init__(layer, lambda read: long_reads.whole(compute)(read), deliver)


@pytest.fixture
def clock(monkeypatch):
    """The time it is for the readings, and the timers they start: ``[(seconds, what is called then)]``."""
    found = types.SimpleNamespace(now=1000.0, timers=[])
    monkeypatch.setattr(long_reads, "time", types.SimpleNamespace(sleep=lambda _seconds: None,
                                                                  monotonic=lambda: found.now))
    monkeypatch.setattr(long_reads, "QTimer", types.SimpleNamespace(
        singleShot=lambda ms, call: found.timers.append((ms / 1000, call))), raising=False)
    return found


@pytest.fixture
def tasks(clock, monkeypatch):
    """The tasks submitted, the last one last; the features of a layer past ten make it a long one."""
    made, turn = [], threading.Lock()
    monkeypatch.setattr(long_reads, "OPENING", turn)  # a test that fails may keep it: the next would wait

    def submit(owner, attribute, layer, _words, compute, deliver, quiet=False, in_slices=False, given_up_by=()):
        task = (Sliced if in_slices else Task)(layer, compute, deliver)
        task.quiet = quiet
        made.append(task)
        setattr(owner, attribute, types.SimpleNamespace(cancel=task.cancel))
        return task
    monkeypatch.setattr(async_query, "submit_query", submit)
    monkeypatch.setattr(long_reads, "MOST_AT_ONCE", 10)
    monkeypatch.setattr(facets, "QgsFeatureRequest", Request)
    monkeypatch.setattr(long_reads, "QgsFeatureRequest", Request)
    monkeypatch.setattr(long_reads, "QgsVectorLayer", Opened)
    monkeypatch.setattr(Opened, "on", {})
    monkeypatch.setattr(Opened, "made", [])
    monkeypatch.setattr(feature_count, "features_to_read", lambda layer, budget=None: layer.count)
    monkeypatch.setattr(feature_count, "exact_feature_count", lambda layer, budget=None: layer.count)
    monkeypatch.setattr(feature_count, "count_in_file", lambda _file, _seconds: None)
    monkeypatch.setattr(introspection, "_refuse_web_service", lambda _layer: None)
    monkeypatch.setattr(facets.agent_widgets, "filter_of", lambda layer: layer.subsetString())
    yield made
    assert not turn.locked(), "the turn of the long files is kept: no other task would open one"


@pytest.fixture
def tables(tasks):
    """The tables of the panels in view: a long layer waits; ``told``: how many times they were told to ask again."""
    told = []
    found = Tables(LongReads(lambda: told.append(1)))
    found.in_tasks, found.told = True, told
    return found


def asked(tables, layer, columns=(KIND,), stamp=1, **more):
    """The table of ``layer``, None while it waits."""
    try:
        return tables.table(layer, (), columns, stamp, **more)
    except Waits:
        return None


def test_a_long_layer_is_read_in_a_task_and_a_short_one_at_once(tables, tasks):
    short, long = Layer("S", 10), Layer("L", 11)
    assert asked(tables, short).columns[KIND][1] == "shop" and not tasks
    assert asked(tables, long) is None and long.reads == 0, "nothing was read on the thread of the interface"
    assert asked(tables, long) is None and len(tasks) == 1, "asked again while it is read: the same reading"
    tasks[0].run()
    assert tables.told == [1]
    table = asked(tables, long)
    assert table.ids == frozenset(range(11)) and table.columns[KIND][3] == "shop"
    assert asked(tables, long) is table and long.reads == 1 and len(tasks) == 1
    assert tables.shown(long, 1) == table.ids and long.reads == 1, "what it shows was read with it"


def test_what_a_task_reads_is_dropped_when_the_filter_of_the_layer_changes(tables, tasks):
    """``submit_query`` cancels the task on the signal of the layer (tests/unit/adapters/qgis/test_async_query.py)."""
    layer = Layer("L", 20)
    assert asked(tables, layer) is None
    layer.subset, layer.count = "kind = 'shop'", 15
    tasks[0].cancel()
    assert tables.told == [1] and not tables._kept
    assert asked(tables, layer) is None and len(tasks) == 2, "it is read again, under the filter of now"
    tasks[1].run()
    assert asked(tables, layer).ids == frozenset(range(15))


def test_what_was_read_before_an_edit_is_never_shown(tables, tasks):
    """An edit gives the layer another stamp, without a signal that cancels the task."""
    layer = Layer("L", 20)
    assert asked(tables, layer, stamp=1) is None
    tasks[0].run()
    layer.count = 21
    assert asked(tables, layer, stamp=2) is None and not tables._kept
    tasks[1].run()
    assert len(asked(tables, layer, stamp=2).ids) == 21


def test_filter_reads_a_long_layer_at_once_and_gives_up_the_task(tables, tasks):
    """What Filter writes on the linked layers is worked out on the values of now (``PanelFacets.links_of``)."""
    layer = Layer("L", 20)
    assert asked(tables, layer) is None
    tables.in_tasks = False
    assert len(asked(tables, layer).ids) == 20 and tasks[0].cancelled
    tables.in_tasks = True
    assert asked(tables, layer) is not None and len(tasks) == 1


def test_long_layers_are_read_one_after_the_other(tables, tasks):
    first, second = Layer("A", 20), Layer("B", 30)
    assert asked(tables, first) is None and asked(tables, second) is None and len(tasks) == 1
    tasks[0].run()
    assert len(asked(tables, first).ids) == 20 and asked(tables, second) is None and len(tasks) == 2
    tasks[1].run()
    assert len(asked(tables, second).ids) == 30


def test_a_reading_no_panel_asks_for_any_more_is_given_up(tables, tasks):
    """A panel closed, or another tab in its place: ``settle`` ends each refresh of the panels in view."""
    layer = Layer("L", 20)
    assert asked(tables, layer) is None
    tables.reads.settle()
    assert not tasks[0].cancelled
    asked(tables, layer)
    tables.reads.settle()
    assert not tasks[0].cancelled, "still wanted"
    tables.reads.settle()
    assert tasks[0].cancelled and not tables._kept


def test_a_layer_that_cannot_be_read_does_not_make_its_panel_wait_for_ever(tables, tasks):
    layer = Layer("L", 20)
    assert asked(tables, layer) is None
    tasks[0].compute = lambda _task: int("no number")
    tasks[0].run()
    assert tables.table(layer, (), [KIND], 1) is None and tables.table(layer, (), [KIND], 1) is None
    assert len(tasks) == 1, "not tried again at each refresh"


def refreshed(tables, layer):
    """What a panel shows of ``layer`` at another refresh."""
    tables.turn()
    found = asked(tables, layer)
    tables.reads.settle()
    return found


def test_a_layer_that_could_not_be_read_is_read_again_later(tables, tasks, clock):
    """2026-12-28: another program held the file for a second, the database was away: the panel said nothing of its layer
    until the next edit or the next filter."""
    layer = Layer("L", 20)
    refreshed(tables, layer)
    layer.bad = True
    tasks[0].run()
    assert refreshed(tables, layer) is None and len(tasks) == 1
    layer.bad, told = 0, len(tables.told)
    (seconds, call), = clock.timers
    assert long_reads.RETRY_AFTER * 1.05 < seconds < long_reads.RETRY_AFTER * 1.2, "a timer of Qt may come 5 % too soon"
    clock.now += seconds * 0.95
    call()
    assert len(tables.told) == told + 1, "the panels in view are refreshed by it, nothing else may do so"
    assert refreshed(tables, layer) is None and len(tasks) == 2
    tasks[1].run()
    assert len(refreshed(tables, layer).ids) == 20 and len(clock.timers) == 1


def test_a_layer_that_is_never_read_is_tried_less_and_less(tables, tasks, clock):
    layer, waits = Layer("L", 20), []
    layer.bad = True
    for _failure in range(4):
        assert refreshed(tables, layer) is None
        tasks[-1].run()
        waits.append(clock.timers[-1][0])
        clock.now += waits[-1] * 0.8
        assert refreshed(tables, layer) is None and not tables.reads.busy, "too soon"
        clock.now += waits[-1] * 0.2
    assert len(tasks) == 4 and [round(wait / waits[0]) for wait in waits] == [1, 2, 4, 8]


def test_a_layer_to_be_read_again_once_the_plugin_is_gone_is_not(tasks, clock):
    """Unloaded meanwhile: the timer of Qt still comes, and what it told of is deleted."""
    told, layer = [], Layer("L", 20)

    def over():
        told.append(1)
        if len(told) > 1:
            raise RuntimeError("wrapped C/C++ object of type QTimer has been deleted")
    reads = LongReads(over)
    with pytest.raises(Waits):
        reads.read("mean", layer, lambda _task: int("no number"))
    tasks[-1].run()
    (_seconds, call), = clock.timers
    call()
    assert len(told) == 2


def test_the_user_is_told_once_that_a_layer_is_not_read(tasks, clock):
    """Each widget that reads it by itself had its own « Read failed », then one more at each try."""
    reads, layer, other = LongReads(lambda: None), Layer("L", 20), Layer("other", 20)

    def fails(key, given, fail=True):
        with pytest.raises(Waits):
            reads.read(key, given, lambda _task: int("no number" if fail else "7"))
        tasks[-1].run()
        return not tasks[-1].quiet  # what ``submit_query`` says of the failure
    assert [fails(key, layer) for key in ("mean", "minimum", "maximum")] == [True, False, False]
    clock.now += 40
    assert not fails("mean", layer) and fails("mean of the other", other)
    layer.subset = "kind = 'shop'"
    assert fails("mean, shops", layer), "filtered otherwise, it is another state"
    clock.now += 100
    fails("mean, shops", layer, fail=False)
    reads.settle()
    assert fails("minimum, shops", layer), "it was read since"


def test_what_could_not_be_read_is_not_remembered_without_end(tasks, clock):
    """The map moves over a layer that is not read: another part of it each time."""
    reads, layer = LongReads(lambda: None), Layer("L", 20)
    for part in range(long_reads.MOST_FAILED + 5):
        with pytest.raises(Waits):
            reads.read(part, layer, lambda _task: int("no number"))
        tasks[-1].run()
    assert len(reads._failed) == long_reads.MOST_FAILED and reads.taken(0) is None


# --- no feature: the file has none, or QGIS opened it without its tables ----------------------------------------------


def waits_told(monkeypatch):
    waited = []
    monkeypatch.setattr(long_reads.time, "sleep", waited.append)
    return waited


def test_a_file_opened_without_its_tables_is_not_a_layer_without_features(tables, tasks, monkeypatch):
    """The iterator of QGIS ends there without a word: the panel would say 0."""
    waited, layer = waits_told(monkeypatch), Layer("L", 20)
    assert asked(tables, layer) is None
    layer.bad = 2
    tasks[0].run()
    assert len(asked(tables, layer).ids) == 20 and layer.reads == 3 and waited == list(long_reads.ASKED_AGAIN[:3])


def test_a_connection_qgis_keeps_without_its_tables_is_let_go(tables, tasks):
    """Twice in a thousand it stays, for the map too: another layer of the file is opened and dropped, in the task."""
    layer = Layer("L", 20)
    Opened.on[layer.source()] = layer
    assert asked(tables, layer) is None
    layer.bad = True
    tasks[0].run()
    assert Opened.made == [layer.source()] and layer.bad == 0
    assert len(asked(tables, layer).ids) == 20 and layer.reads == 3 and len(tasks) == 1


def test_a_layer_that_gives_nothing_without_a_reason_is_never_said_empty(tables, tasks):
    """No figure rather than 0; nothing is read on the thread of the interface, but what Filter writes."""
    layer = Layer("L", 20)
    assert asked(tables, layer) is None
    layer.bad = True  # and no other layer cures it
    tasks[0].run()
    assert isinstance(tasks[0].error, Unread) and layer.reads == len(long_reads.ASKED_AGAIN)
    for _refresh in range(3):
        tables.turn()
        assert tables.table(layer, (), [KIND], 1) is None
        tables.reads.settle()
    assert layer.reads == len(long_reads.ASKED_AGAIN) and len(tasks) == 1
    layer.bad, tables.in_tasks = 0, False
    assert len(tables.table(layer, (), [KIND], 1).ids) == 20, "Filter reads it all the same"


def test_a_long_layer_whose_features_are_all_gone_is_read_as_empty(tables, tasks, monkeypatch):
    """GDAL counts the file by itself: 0 is what it holds."""
    asked_of = []
    monkeypatch.setattr(feature_count, "count_in_file", lambda file, seconds: asked_of.append(
        (file.source(), file.subsetString(), file.isModified(), seconds)) or 0)
    layer = Layer("L", 20)
    layer.subset = "kind = 'shop'"
    assert asked(tables, layer) is None
    layer.count = 0
    tasks[0].run()
    assert asked(tables, layer).ids == frozenset() and len(tasks) == 1 and layer.reads == 1
    assert asked_of == [(layer.source(), layer.subset, False, budget)
                        for budget in (feature_count.COUNT_BUDGET, long_reads.FILE_BUDGET)]


def test_a_filter_on_a_long_table_is_counted_in_the_task(tables, tasks, monkeypatch):
    """2026-12-28: GDAL before 3.11.4 reads the features one by one to count them: 0.7 s for 360 000 of them, on the
    thread of the interface at each filter, to know whether they were many."""
    layer, budgets, counted, known = Layer("L", 20), [], [], []
    layer.subset = "kind = 'shop'"
    monkeypatch.setattr(feature_count, "features_to_read", lambda layer, budget=None: budgets.append(budget) or 20)
    monkeypatch.setattr(feature_count, "exact_feature_count", lambda layer, budget=None: known[0] if known else None)
    monkeypatch.setattr(feature_count, "count_in_file", lambda file, seconds: counted.append(
        (file.subsetString(), seconds)) or 4)
    assert asked(tables, layer) is None and len(tasks) == 1 and counted == [] and set(budgets) == {0}
    layer.count = 4
    tasks[0].run()
    assert len(asked(tables, layer).ids) == 4 and counted == [(layer.subset, feature_count.COUNT_BUDGET)]
    known.append(20)  # counted since, for the band
    assert long_reads.to_read(layer) == 20 and set(budgets) == {0}
    layer.subset = ""
    assert long_reads.to_read(layer) == 20 and budgets[-1] is None, "QGIS knows how many a table has"


def test_a_filter_that_keeps_too_many_features_is_not_read(tables, tasks, monkeypatch):
    layer = Layer("L", 20)
    layer.subset = "kind = 'shop'"
    monkeypatch.setattr(feature_count, "exact_feature_count", lambda layer, budget=None: None)
    monkeypatch.setattr(feature_count, "count_in_file", lambda _file, _seconds: 16)
    assert asked(tables, layer, most=15) is None
    tasks[0].run()
    assert tables.table(layer, (), [KIND], 1, most=15) is None and layer.reads == 0 and len(tasks) == 1
    assert asked(tables, layer, most=16) is None and len(tasks) == 2
    tasks[1].run()
    assert layer.reads == 1


def test_a_layer_of_any_other_format_is_believed(tables, tasks):
    layer = Layer("L", 20)
    layer.storage = "GeoJSON"
    assert asked(tables, layer) is None
    layer.count = 0
    tasks[0].run()
    assert asked(tables, layer).ids == frozenset() and layer.reads == 1 and not Opened.made


def test_the_features_of_the_edits_say_nothing_of_the_file(tables, tasks):
    """A feature added and not saved is given by QGIS itself, whatever the file gives: 1 was shown for 21."""
    layer = Layer("L", 20)
    layer.isEditable, layer.added = lambda: True, 1
    assert asked(tables, layer) is None
    layer.bad = 1
    tasks[0].run()
    assert len(asked(tables, layer).ids) == 21 and layer.reads == 2


def test_the_features_selected_are_read_whatever_the_filter_keeps(tasks, monkeypatch):
    """2026-12-28: the summary of 20,000 features selected in a GeoPackage filtered by 600,000 said that they were too
    many: the filter keeps more than are read of a layer, but it asks for these alone."""
    monkeypatch.setattr(feature_count, "count_in_file", lambda _file, _seconds: 600_000)
    layer = Layer("L", 20)
    layer.subset = "kind = 'house'"
    file, task = long_reads.geopackage(layer), Task(layer, None, None)
    assert len(long_reads.read_in(task, Request(fids=range(20)).setLimit(500_001), list, file)) == 20
    linked = Request().setLimit(500_001)
    linked.filterExpression = lambda: "the ones linked to a feature"
    assert len(long_reads.read_in(task, linked, list, file)) == 20 and layer.reads == 2
    assert long_reads.read_in(task, Request().setLimit(500_001), list, file) is None and layer.reads == 2


def test_a_reading_given_up_is_not_tried_again(tasks, monkeypatch):
    """It gave nothing because it was cancelled: neither the file nor its connections are looked at."""
    waited, layer = waits_told(monkeypatch), Layer("L", 20)
    monkeypatch.setattr(feature_count, "count_in_file", None)  # not to be called
    task = Task(layer, None, None)
    task.cancelled = True
    assert long_reads.read_in(task, Request(), list, long_reads.geopackage(layer)) == []
    assert layer.reads == 1 and waited == [0.0] and not Opened.made


def read_part(layer, tasks_made):
    """What a task reads of ``layer`` in a part of the map, and the task."""
    reads, part = LongReads(lambda: None), Request(rect="the map")
    file = long_reads.geopackage(layer)
    with pytest.raises(Waits):
        reads.read("part", layer, lambda task: long_reads.read_in(task, part, list, file))
    tasks_made[-1].run()
    return reads.read("part", layer, None)


def test_a_part_of_the_map_without_a_feature_is_believed_from_a_file_that_answers(tasks):
    """The map moved where the layer has nothing: a feature of elsewhere, before and after, says that the file was read.
    The whole part was read again on the thread of the interface, at each move."""
    layer = Layer("L", 20)
    layer.elsewhere = True
    assert read_part(layer, tasks) == []
    # What the first and the third evaluate, a calculated field, is read from a source of its own each time: QGIS 4.4 would
    # crash (test_worker_reads_no_memory_layer.py, on the real sources)
    assert layer.reads == 4 and not Opened.made, "the part and one feature, twice"


def test_a_part_of_the_map_read_without_the_tables_is_read_again(tasks):
    """The first feature found elsewhere came after the bad reading: it says nothing of it."""
    layer = Layer("L", 20)
    layer.bad = 1
    assert len(read_part(layer, tasks)) == 20 and layer.reads == 3


@pytest.mark.parametrize("ids", [range(-60, -2), (), range(-60, 1)], ids=["not saved yet", "all hidden", "one saved"])
@pytest.mark.parametrize("by_id", [True, False], ids=["asked for by their ids", "those selected"])
def test_features_the_file_does_not_hold_are_believed_from_a_file_that_answers(tasks, monkeypatch, ids, by_id):
    """2026-12-29: more than 5,000 features pasted in a GeoPackage, not saved yet: neither the zoom nor « Several » had
    them, for the file gave none of them."""
    monkeypatch.setattr(feature_count, "count_in_file", lambda _file, _seconds: 20)
    layer = Layer("L", 20)
    source = types.SimpleNamespace(getFeatures=lambda _request: iter(
        [types.SimpleNamespace(id=lambda key=key: key) for key in ids]))
    request = Request(fids=list(ids) or [1]) if by_id else Request()
    found = long_reads.read_in(Task(layer, None, None), request, list, long_reads.geopackage(layer), source, some=not by_id)
    assert len(found) == len(ids) and not Opened.made and layer.reads == (0 if 0 in ids else 2)


def test_a_text_no_feature_holds_is_believed_from_a_file_that_answers(tasks, monkeypatch):
    """2026-12-30: searched in « Several », or the expression of its link: read four times, the file let go of twice, then
    the 5,000 selected were read on the thread of the interface."""
    monkeypatch.setattr(feature_count, "count_in_file", lambda _file, _seconds: 20)
    layer = Layer("L", 20)
    nothing = types.SimpleNamespace(getFeatures=lambda _request: iter(()))
    task, request = Task(layer, None, None), Request(text="\"name\" ILIKE '%nowhere%'")
    task.features = lambda asked, source=None: (nothing if asked is request else layer).getFeatures(asked)
    assert long_reads.read_in(task, request, list, long_reads.geopackage(layer)) == []
    assert layer.reads == 2 and not Opened.made, "one feature, twice"


def test_the_layers_beside_another_are_those_of_its_file(monkeypatch):
    """2026-12-29: those QGIS writes in the file for, as another is read in slices."""
    def layer(key, provider, **parts):
        return types.SimpleNamespace(providerType=lambda: provider, source=lambda: parts, name=key)
    read = layer("read", "ogr", path="/data/a.gpkg", layerName="one")
    there = [read, layer("another table", "ogr", path="/data/x/../a.gpkg", layerName="two"),
             layer("by SpatiaLite", "spatialite", path="/data/a.gpkg"), layer("another file", "ogr", path="/data/b.gpkg"),
             layer("in memory", "memory"), layer("not known", "")]
    raster = object()
    monkeypatch.setattr(long_reads, "QgsVectorLayer", types.SimpleNamespace)
    monkeypatch.setattr(long_reads, "QgsProject", types.SimpleNamespace(instance=lambda: types.SimpleNamespace(
        mapLayers=lambda: dict(enumerate([*there, raster])))))
    monkeypatch.setattr(long_reads, "QgsProviderRegistry", types.SimpleNamespace(instance=lambda: types.SimpleNamespace(
        decodeUri=lambda provider, source: source if provider != "" else None)))
    assert [other.name for other in long_reads.beside(read)] == ["another table", "by SpatiaLite"]
    assert long_reads.beside(there[4]) == []  # in memory: no file


def test_who_waits_for_the_reading_of_another_is_told_once_it_is_over(tasks):
    told, layer = [], Layer("L", 20)
    reads = LongReads(lambda: told.append("asked again"))
    with pytest.raises(Waits):
        reads.read("minimum", layer, lambda _task: 5)
    assert reads.is_reading(layer)
    reads.then(lambda: told.append(reads.is_reading(layer)))
    tasks[0].run()
    assert told == ["asked again", False]


def test_two_widgets_that_ask_for_what_cannot_be_read_do_not_ask_for_ever(tasks):
    reads, layer = LongReads(lambda: None), Layer("L", 20)
    with pytest.raises(Waits):
        reads.read("minimum", layer, lambda _task: int("no number"))
    tasks[0].run()
    for _widget in range(2):
        with pytest.raises(Unread):
            reads.read("minimum", layer, None)
    assert len(tasks) == 1


def test_a_value_the_project_changes_without_a_word_is_read_a_part_at_a_time(tables, tasks, monkeypatch):
    """A joined field, an aggregate: a task cannot read the project. They were read at once, at each turn: QGIS stood
    still for a second each time. What was read before is shown while it is read again."""
    monkeypatch.setattr(facets, "variables_of", lambda _layer, column, _moved=None: None if column == HEIGHT else ())
    layer = Layer("L", 20)
    assert asked(tables, layer, [KIND, HEIGHT]) is None and layer.reads == 0
    task, = tasks
    assert isinstance(task, Sliced)
    task.run()
    table = asked(tables, layer, [KIND, HEIGHT])
    assert table.columns[HEIGHT][7] == 7 and not table.behind and len(tasks) == 1
    tables.reads.settle()
    tables.turn()
    assert asked(tables, layer, [KIND, HEIGHT]) is None, "who chooses or filters waits for the values of now"
    tables.of_before = True
    before = asked(tables, layer, [KIND, HEIGHT])
    assert before is table and before.behind and len(tasks) == 2
    tasks[1].run()
    now = asked(tables, layer, [KIND, HEIGHT])
    assert now.columns[HEIGHT][7] == 7 and not now.behind and len(tasks) == 2


# --- a value the project has a part in ---------------------------------------------------------------------------------


class Expression:
    """What QGIS says of a text of fields, variables and functions; its value: the text, each of them replaced."""

    def __init__(self, text):
        self.text = text

    def hasParserError(self):  # noqa: N802 - QGIS name
        return False

    def referencedColumns(self):  # noqa: N802 - QGIS name
        return set(re.findall(r'"(\w+)"', self.text))

    def referencedVariables(self):  # noqa: N802 - QGIS name
        return set(re.findall(r"@(\w+)", self.text))

    def referencedFunctions(self):  # noqa: N802 - QGIS name
        return set(re.findall(r"(\w+)\(", self.text))

    def needsGeometry(self):  # noqa: N802 - QGIS name
        return "$geometry" in self.text

    def prepare(self, _context):
        return True

    def evaluate(self, context):
        given = re.sub(r"@(\w+)", lambda found: str(context.values.get(found[1])), self.text)
        return re.sub(r'"height"', lambda _found: str(context.feature.id()), given)


class Context:
    """A context, or one of its scopes: the variables they hold, and the feature it is set on."""

    def __init__(self, _scopes=()):
        self.values = {}

    def setVariable(self, name, value, _steady):  # noqa: N802 - QGIS name, of a scope
        self.values[name] = value

    def appendScope(self, scope):  # noqa: N802 - QGIS name
        self.values.update(scope.values)

    def setFields(self, _fields):  # noqa: N802 - QGIS name
        pass

    def setFeature(self, feature):  # noqa: N802 - QGIS name
        self.feature = feature


@pytest.fixture
def project(monkeypatch):
    """The variables of the project, ``{name: value}``: read by the thread of the interface alone."""
    values = {"zone": "north"}

    def context(_layer, _fields):
        found = Context()
        found.values, found.variable = dict(values), values.get
        return found
    monkeypatch.setattr(facets, "QgsExpression", Expression)
    monkeypatch.setattr(facets, "QgsExpressionContext", Context)
    monkeypatch.setattr(facets, "QgsExpressionContextScope", Context, raising=False)
    monkeypatch.setattr(facets, "_context", context)
    monkeypatch.setattr(Request, "ALL_ATTRIBUTES", "#!allattributes!#", raising=False)
    return values


def test_a_variable_of_the_project_is_read_before_the_task_leaves(tables, tasks, project):
    """2026-12-28: an expression with ``@zone`` was read on the thread of the interface, at each turn: 1.7 s for a click
    among 300 000 places."""
    layer, column = Layer("L", 20), (True, "@zone \"height\"")
    assert asked(tables, layer, [column]) is None and layer.reads == 0
    task, = tasks
    assert not isinstance(task, Sliced)
    project["zone"] = "south"  # in the meantime: the task reads nothing of the project
    task.run()
    assert asked(tables, layer, [column]) is None and len(tasks) == 2, "it is not the variable of now"
    tasks[1].run()
    table = asked(tables, layer, [column])
    assert table.columns[column][7] == "south 7"
    for _refresh in range(3):
        tables.reads.settle()
        tables.turn()
        assert asked(tables, layer, [column]) is table
    assert len(tasks) == layer.reads == 2, "read once for a variable that stays"
    project["zone"] = "west"
    tables.turn()
    assert asked(tables, layer, [column]) is None
    tasks[2].run()
    assert asked(tables, layer, [column]).columns[column][7] == "west 7"


@pytest.mark.parametrize("text, held", [("aggregate(\"height\")", {}), ("now()", {}), ("@layer", {"layer": object()})])
def test_what_only_the_project_can_tell_is_read_a_part_at_a_time(tables, tasks, project, text, held):
    project.update(held)
    layer = Layer("L", 20)
    assert asked(tables, layer, [(True, text)]) is None and layer.reads == 0
    assert isinstance(tasks[0], Sliced)
    tasks[0].run()
    assert asked(tables, layer, [(True, text)]) is not None and layer.reads == 1


def fields_of(layer, origins, expressions):
    """``layer`` with fields that come from elsewhere: 2 for a join, 4 for an expression of the project."""
    names = ["kind", "height", *origins]
    layer.fields = lambda: types.SimpleNamespace(
        lookupField=lambda name: names.index(name) if name in names else -1,
        fieldOrigin=lambda index: origins.get(names[index], 1))
    layer.expressionField = lambda index: expressions[names[index]]


def test_a_virtual_field_is_read_in_a_task_and_again_when_its_expression_changes(tables, tasks, project):
    """QGIS says nothing when it does."""
    layer, column, expressions = Layer("L", 20), (False, "twice"), {"twice": '2 * "height"'}
    fields_of(layer, {"twice": 4}, expressions)
    assert asked(tables, layer, [column]) is None and layer.reads == 0
    assert not isinstance(tasks[0], Sliced)
    tasks[0].run()
    table = asked(tables, layer, [column])
    tables.turn()
    assert table is not None and asked(tables, layer, [column]) is table and layer.reads == 1
    expressions["twice"] = '3 * "height"'
    tables.turn()
    assert asked(tables, layer, [column]) is None and len(tasks) == 2


@pytest.mark.parametrize("text", ['"label"', '2 * @zone', 'mean("height")', '"itself"'])
def test_a_virtual_field_a_task_cannot_read_is_read_a_part_at_a_time(tables, tasks, project, text):
    """Of a joined field, a variable (QGIS evaluates it in the project), an aggregate, or of itself."""
    layer = Layer("L", 20)
    fields_of(layer, {"label": 2, "itself": 4}, {"itself": text})
    assert asked(tables, layer, [(False, "itself")]) is None and layer.reads == 0
    assert isinstance(tasks[0], Sliced)


def test_a_joined_field_is_read_a_part_at_a_time_at_each_change(tables, tasks, project):
    """Its table says nothing to the layer when it changes: read at each turn, as before, and QGIS answers."""
    layer, column = Layer("L", 20), (False, "label")
    fields_of(layer, {"label": 2}, {})
    for turn in range(1, 3):
        assert asked(tables, layer, [column]) is None and layer.reads == turn - 1 and len(tasks) == turn
        assert isinstance(tasks[-1], Sliced)
        tasks[-1].run()
        assert asked(tables, layer, [column]) is not None and layer.reads == turn
        tables.reads.settle()
        tables.turn()


def test_a_layer_edited_sooner_than_it_is_read_is_shown_as_it_was(tables, tasks):
    """2026-12-28: each edit dropped what was read and gave the task up: « Loading values… » stayed as long as someone
    edited the layer, and no figure followed."""
    layer = Layer("L", 20)
    assert asked(tables, layer, stamp=0) is None
    tasks[0].run()
    tables.of_before, shown = True, []
    asked(tables, layer, stamp=0)
    for stamp in range(1, 5):  # two edits for each reading
        layer.count += 1
        table = asked(tables, layer, stamp=stamp)
        assert table is not None and table.behind
        shown.append(len(table.ids))
        if not stamp % 2:
            assert not tasks[-1].cancelled
            tasks[-1].run()
    assert shown == [20, 20, 22, 22], "it follows, a little late"
    asked(tables, layer, stamp=4)
    if not tasks[-1].over:
        tasks[-1].run()
    table = asked(tables, layer, stamp=4)
    assert len(table.ids) == 24 and not table.behind


def test_more_long_layers_than_are_kept_are_not_read_for_ever(tables, tasks):
    """The table let go for the last one was the first one the next refresh asks for."""
    layers = [Layer(f"L{number}", 20) for number in range(facets.MOST_TABLES + 3)]
    for _refresh in range(3 * len(layers)):
        tables.turn()
        found = [asked(tables, layer) for layer in layers]
        tables.reads.settle()
        if None not in found:
            break
        tasks[-1].run()
    assert None not in found and len(tasks) == len(layers)
    tables.turn()
    assert asked(tables, Layer("last", 5)) is not None and len(tables._kept) == facets.MOST_TABLES


def test_the_tables_of_short_layers_are_kept_as_few_as_before(tables, tasks):
    """They are read again at once: only those a task read are held as long as a panel in view asks for them."""
    for number in range(facets.MOST_TABLES + 3):
        assert asked(tables, Layer(f"S{number}", 5)) is not None
    assert len(tables._kept) == facets.MOST_TABLES and not tasks


def test_a_guess_of_postgresql_is_not_a_short_layer(tables, tasks, monkeypatch):
    """125 for the 168 099 features of a view."""
    layer = Layer("V", 5)
    monkeypatch.setattr(feature_count, "features_to_read", lambda layer, _budget=None: feature_count.Estimate(
        layer.count))
    assert asked(tables, layer) is None and len(tasks) == 1 and layer.reads == 0


def test_a_database_that_writes_beside_its_file_is_another_file(tmp_path, monkeypatch):
    """SQLite keeps what was just written in ``-wal``: the total of the band stayed the one of before."""
    monkeypatch.setattr(long_reads, "LONG_FILE", 10)
    path = tmp_path / "places.sqlite"
    layer = types.SimpleNamespace(providerType=lambda: "ogr", source=lambda: str(path) + "|layername=places",
                                  dataProvider=lambda: types.SimpleNamespace(storageType=lambda: "SQLite"))
    assert long_reads.long_file(layer) is None, "no such file"
    path.write_bytes(b"x" * 10)
    assert long_reads.long_file(layer) is None, "a short one"
    path.write_bytes(b"x" * 11)
    alone = long_reads.long_file(layer)
    (tmp_path / "places.sqlite-wal").write_bytes(b"w")
    written = long_reads.long_file(layer)
    assert alone[:3] == written[:3] == (str(path), "places", 0) and alone != written


# --- a layer its own panel filters: it is read without that filter, from a copy ---------------------------------------


@pytest.fixture
def copied(tables, monkeypatch):
    """A long layer filtered by its panel, read on a copy without that filter: ``made``, the copies made on the thread of
    the interface; ``opened``, those a task opened; ``counted``, the layers counted."""
    layer = Layer("B", 30)
    layer.subset = "kind = 'shop'"
    state = types.SimpleNamespace(layer=layer, made=[], opened=[], counted=[], stamp=1)

    def copy(kept):
        def of(given, base=""):
            kept.append(given.name())
            whole = Layer("copy", 40)
            whole.subset = base
            whole.setSubsetString = lambda text: setattr(whole, "subset", text) or True
            return whole
        return of
    monkeypatch.setattr(facets, "_copy_of", copy(state.made))
    monkeypatch.setattr(importlib.import_module(_PKG + ".adapters.backends.source_refusal"), "unfiltered_copy",
                        copy(state.opened))
    monkeypatch.setattr(facets, "keeps_ids", lambda _layer: True)
    monkeypatch.setattr(facets, "_without", lambda _text, _parts: "")
    monkeypatch.setattr(facets, "task_source", lambda given: given)
    monkeypatch.setattr(feature_count, "features_to_read",
                        lambda given, _budget=None: state.counted.append(given.key) or given.count)

    def ask():
        tables.turn()
        try:
            return tables.table(layer, (layer.subset,), (KIND,), state.stamp)
        except Waits:
            return None
        finally:
            tables.reads.settle()
    state.ask = ask
    return state


def test_a_copy_is_made_once_while_another_layer_is_read(tables, tasks, copied):
    """One was at each refresh, and QGIS reads the whole of a GeoJSON to open it."""
    other = Layer("A", 20)
    assert asked(tables, other) is None
    for _refresh in range(6):
        assert asked(tables, other) is None and copied.ask() is None
    assert len(copied.made) == 1 and copied.counted.count("copy") == 1
    tasks[0].run()
    assert asked(tables, other) is not None and copied.ask() is None and len(tasks) == 2
    tasks[1].run()
    assert len(copied.ask().ids) == 40 and len(copied.made) == 2


def test_a_copy_that_looks_into_a_memory_layer_is_read_where_it_lives(tables, tasks, copied, monkeypatch):
    """2026-12-28: the source of the copy too is one a task may read (async_query.task_source)."""
    given = []
    monkeypatch.setattr(facets, "task_source", lambda layer: given.append(layer) or layer)
    assert copied.ask() is None and len(tasks) == 1
    tasks[0].run()
    assert len(copied.ask().ids) == 40 and [layer.key for layer in given] == ["copy"]


def test_a_long_file_is_opened_by_the_task_that_reads_it(tables, tasks, copied, monkeypatch):
    monkeypatch.setattr(facets, "long_file", lambda _layer: ("/tmp/file.geojson", "", 0, 1, 1))
    assert copied.ask() is None and copied.ask() is None
    assert not copied.made and not copied.opened and not copied.counted and len(tasks) == 1
    tasks[0].run()
    assert len(copied.ask().ids) == 40 and copied.opened == ["B"] and not copied.made


@pytest.mark.parametrize("kept", ["the values", "the count"])
def test_one_task_at_a_time_opens_a_long_file_and_lets_go_of_it(tables, tasks, copied, monkeypatch, kept):
    """QGIS closes all it keeps open of a file as a layer of it is opened, counted or let go: what another task opened for
    the thread of the interface too, which would open it again (0.6 s in a row for 300 000 places, 2026-12-28)."""
    source_refusal = importlib.import_module(_PKG + ".adapters.backends.source_refusal")
    opens, turns = source_refusal.unfiltered_copy, []

    def opened(file):
        turns.append(long_reads.OPENING.locked())
        copy = opens(file)
        copy.featureCount, copy.setSubsetString = lambda: 12, lambda _text: True  # nothing else holds it
        weakref.finalize(copy, lambda: turns.append(long_reads.OPENING.locked()))
        return copy
    monkeypatch.setattr(source_refusal, "unfiltered_copy", opened)
    if kept == "the values":
        monkeypatch.setattr(facets, "long_file", lambda _layer: ("/tmp/file.geojson", "", 0, 1, 1))
        assert copied.ask() is None
        tasks[0].run()
    else:
        long_reads.count_filtered(Task(copied.layer, None, None), ("its file",), copied.layer)
        assert long_reads._COUNTED.pop(("its file",)) == 12
    assert turns == [True, True] and not long_reads.OPENING.locked()


OPENS = {
    "the values": lambda task, layer: facets._in_task_apart(layer, [KIND], 100, (), "")(task),
    "the file, for a joined field": lambda task, layer: facets._opened_apart(layer, "")(task),
    "the first feature": lambda task, _layer: long_reads.open_first(task),
    "the count": lambda task, layer: long_reads.count_filtered(task, ("its file",), layer),
}


@pytest.mark.parametrize("given_up", ["as it waits", "as its turn comes"])
@pytest.mark.parametrize("opens", OPENS)
def test_a_task_given_up_neither_waits_to_open_a_long_file_nor_opens_it(tasks, copied, monkeypatch, opens, given_up):
    """2026-12-28: clicks one after the other on the panels of a long GeoJSON: each task waited in a thread of QGIS, then
    opened the file for nobody before the one of the last click."""
    monkeypatch.setattr(long_reads, "LOOKS_AGAIN", 0.02 if given_up == "as it waits" else 5)
    layer, over = copied.layer, []
    layer.thread = lambda: None
    task = Task(layer, None, None)

    def run():
        try:
            OPENS[opens](task, layer)
        except Unread:
            over.append(long_reads.OPENING.locked())
    worker = threading.Thread(target=run)
    with long_reads.OPENING:
        worker.start()
        worker.join(0.1)
        assert worker.is_alive() and not over, "one at a time"
        task.cancelled = True
        if given_up == "as it waits":
            worker.join(5)
            assert over == [True], "it holds a thread of QGIS until the file of another is read"
    worker.join(5)
    assert len(over) == 1 and not long_reads.OPENING.locked()
    assert not copied.opened and not layer.reads and ("its file",) not in long_reads._COUNTED


@pytest.mark.parametrize("fails", ["its filter", "its reading"])
def test_a_file_opened_for_the_interface_is_let_go_where_it_was_opened_when_it_fails(tasks, copied, monkeypatch, fails):
    """The error is kept until the read is over, on the thread of the interface, and with it all that its call held."""
    source_refusal = importlib.import_module(_PKG + ".adapters.backends.source_refusal")
    opens, gone, layer = source_refusal.unfiltered_copy, [], copied.layer
    layer.thread = lambda: None

    def opened(file):
        copy = opens(file)
        copy.setSubsetString = lambda _text: fails != "its filter"  # nothing else holds it
        weakref.finalize(copy, lambda: gone.append((threading.current_thread().name, long_reads.OPENING.locked())))
        return copy

    def unread(*_args):
        raise Unread
    monkeypatch.setattr(source_refusal, "unfiltered_copy", opened)
    monkeypatch.setattr(facets, "read_in", unread)
    errors = []

    def run():
        try:
            facets._opened_apart(layer, "kind = 'shop'")(Task(layer, None, None))
        except Unread as error:
            errors.append(error)
    worker = threading.Thread(target=run, name="the worker")
    worker.start()
    worker.join(5)
    assert errors and gone == [("the worker", True)]


def test_a_task_has_qgis_open_a_long_file_with_one_feature(tasks):
    layer, asked_for = Layer("B", 30), []
    read = layer.getFeatures
    layer.getFeatures = lambda request: asked_for.append((request.most, long_reads.OPENING.locked())) or read(request)
    let_go = long_reads.open_first(Task(layer, None, None))
    assert asked_for == [(1, True)] and long_reads.OPENING.locked(), "another task would take what it opened"
    let_go()
    assert not long_reads.OPENING.locked()
    layer.count = 0  # its filter keeps nothing: opened all the same
    long_reads.open_first(Task(layer, None, None))()
    assert len(asked_for) == 2 and not long_reads.OPENING.locked()


def test_what_a_task_opens_of_a_long_file_never_leaves_it(tasks):
    """2026-12-30: kept for its reader, then closed on the thread of the interface, it left in the thread of the task what
    QGIS has GDAL ask for an address with, gone by then: the next task there to open a WFS by GDAL crashed QGIS (-11, 3.44
    and 4.4)."""
    layer, gone, given = Layer("B", 30), [], []
    read = layer.getFeatures

    class Features:
        """As QgsFeatureIterator: over once it is closed, or once nothing holds it."""

        def __init__(self, request):
            self.features = read(request)
            weakref.finalize(self, lambda: gone.append(threading.current_thread().name))

        def __iter__(self):
            return self

        def __next__(self):
            return next(self.features)
    layer.getFeatures = Features

    def run():
        given.append(long_reads.open_first(Task(layer, None, None)))
        given.append(list(gone))
    worker = threading.Thread(target=run, name="the task")
    worker.start()
    worker.join(5)
    let_go, before = given
    assert before == ["the task"], "whatever is given back, nothing of what QGIS reads is held by it"
    let_go()
    assert not long_reads.OPENING.locked()


def test_a_long_file_with_a_joined_field_is_opened_by_a_task_and_read_a_part_at_a_time(tables, tasks, copied, project,
                                                                                       monkeypatch):
    """Its joined table is read on the thread of the interface; opening the file there held QGIS for 1.5 s."""
    monkeypatch.setattr(facets, "long_file", lambda _layer: ("/tmp/file.geojson", "", 0, 1, 1))
    names, given, homes = ["kind", "height", "label", "twice"], [], []
    source_refusal = importlib.import_module(_PKG + ".adapters.backends.source_refusal")
    opens = source_refusal.unfiltered_copy

    def fields(upto):
        return types.SimpleNamespace(
            count=lambda: upto(), at=lambda index: types.SimpleNamespace(name=lambda: names[index]),
            lookupField=lambda name: names.index(name) if name in names else -1,
            fieldOrigin=lambda index: {"label": 2, "twice": 4}.get(names[index], 1))

    def opened(file):
        copy = opens(file)
        copy.fields, copy.moveToThread = lambda: fields(lambda: 2 + len(given)), homes.append
        copy.addJoin = given.append
        copy.addExpressionField = lambda text, field: given.append((text, field.name()))
        return copy
    monkeypatch.setattr(source_refusal, "unfiltered_copy", opened)
    monkeypatch.setattr(facets, "QgsField", lambda field: field)
    layer = copied.layer
    layer.fields, layer.thread = lambda: fields(lambda: 4), lambda: "the thread of the interface"
    layer.vectorJoins, layer.expressionField = lambda: ["the join"], lambda _index: '2 * "height"'

    def ask():
        tables.turn()
        try:
            return tables.table(layer, (layer.subset,), ((False, "label"),), 1)
        except Waits:
            return None
        finally:
            tables.reads.settle()
    assert ask() is None and ask() is None and len(tasks) == 1 and not isinstance(tasks[0], Sliced)
    assert not copied.made and not copied.opened
    tasks[0].run()
    assert copied.opened == ["B"] and homes == ["the thread of the interface"] and not given and layer.reads == 1
    assert ask() is None and ask() is None and len(tasks) == 2 and isinstance(tasks[1], Sliced)
    assert given == ["the join", ('2 * "height"', "twice")]  # once
    layer.allFeatureIds = None  # not to be called: QGIS 4.4 opens the file once more to read it, 0.6 s
    tasks[1].run()
    assert len(ask().ids) == 40 and len(tasks) == 2 and not copied.made
    assert tables.shown(layer, 1) == frozenset(range(30)) and layer.reads == 1, "the task read what it shows"


def test_what_the_layer_shows_is_never_read_again_on_the_thread_of_the_interface(tables, tasks, copied):
    """Its filter keeps nothing: that is what the task read of it, not what it could not read."""
    copied.layer.storage, copied.layer.count = "GeoJSON", 0
    copied.layer.allFeatureIds = None  # not to be called
    assert copied.ask() is None
    tasks[0].run()
    assert len(copied.ask().ids) == 40 and tables.shown(copied.layer, 1) == frozenset()


def test_a_layer_that_changed_without_a_signal_is_read_again_whole(tables, tasks):
    layer = Layer("L", 20)
    asked(tables, layer)
    tasks[0].run()
    assert asked(tables, layer) is not None
    layer.count = 25
    assert asked(tables, layer, [KIND, HEIGHT]) is None
    tasks[1].run()
    assert asked(tables, layer, [KIND, HEIGHT]) is None and len(tasks) == 3, "its first values are not those of now"
    tasks[2].run()
    table = asked(tables, layer, [KIND, HEIGHT])
    assert set(table.columns) == {KIND, HEIGHT} and all(len(values) == 25 for values in table.columns.values())


def test_a_layer_too_many_with_those_read_before_it_is_not_read(tasks, monkeypatch):
    """``MOST_TOGETHER`` was looked at once the second layer had been read whole: for nothing."""
    monkeypatch.setattr(facets, "MOST_TOGETHER", 25)
    monkeypatch.setattr(facets, "_readable", lambda _layer, _column: True)
    layers = {"A": Layer("A", 20), "B": Layer("B", 9)}
    rows = [dict(id=f"w{key}", kind="chart", layer_id=key, field="kind", mode="categories", on=True) for key in layers]
    reading = facets.read([facets.Panel("m1", rows, {}, {})], layers.get, lambda _layers: [], Tables(), lambda _key: 1,
                          lambda _row: False, lambda _row, _pick: False)
    assert reading.layers == ("A",) and layers["B"].reads == 0
