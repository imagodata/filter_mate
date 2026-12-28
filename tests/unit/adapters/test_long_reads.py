# -*- coding: utf-8 -*-
"""The long layers of the panels, read in a task (adapters/modules/long_reads.py, adapters/modules/facets.py ``Tables``).

2026-12-27: the first view of a panel read up to 500 000 features on the thread of the interface, and so did each filter
of FILTERING: QGIS stood still for seconds. The real classes; a task is run by the test, when it says. With QGIS and its
real tasks: tests/qgis_headless/check_facets.py.
"""
import importlib
import types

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
    """A feature request that asks for nothing in particular, but for a part of the map (``rect``) or a limit."""

    class Flag:
        NoGeometry = 1

    def __init__(self, rect=None):
        self.rect, self.most = rect, -1

    def setLimit(self, most):  # noqa: N802 - QGIS name
        self.most = most
        return self

    def limit(self):
        return self.most

    def filterRect(self):  # noqa: N802 - QGIS name
        return types.SimpleNamespace(isNull=lambda: self.rect is None)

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
    made = []

    def submit(owner, attribute, layer, _words, compute, deliver, quiet=False):
        task = Task(layer, compute, deliver)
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
    return made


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
    assert layer.reads == 4 and not Opened.made, "the part and one feature, twice"


def test_a_part_of_the_map_read_without_the_tables_is_read_again(tasks):
    """The first feature found elsewhere came after the bad reading: it says nothing of it."""
    layer = Layer("L", 20)
    layer.bad = 1
    assert len(read_part(layer, tasks)) == 20 and layer.reads == 3


def test_two_widgets_that_ask_for_what_cannot_be_read_do_not_ask_for_ever(tasks):
    reads, layer = LongReads(lambda: None), Layer("L", 20)
    with pytest.raises(Waits):
        reads.read("minimum", layer, lambda _task: int("no number"))
    tasks[0].run()
    for _widget in range(2):
        with pytest.raises(Unread):
            reads.read("minimum", layer, None)
    assert len(tasks) == 1


def test_a_value_the_project_changes_without_a_word_is_read_at_once(tables, tasks, monkeypatch):
    """A joined field, an expression with a variable: a task cannot read the project, and they are read at each turn."""
    monkeypatch.setattr(facets, "_stored", lambda _layer, column: column != HEIGHT)
    layer = Layer("L", 20)
    assert asked(tables, layer, [KIND, HEIGHT]).columns[HEIGHT][7] == 7 and not tasks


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
    monkeypatch.setattr(facets, "QgsVectorLayerFeatureSource", lambda given: given)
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
    """2026-12-28: the source of the copy too goes through main_thread_reads.worker_source."""
    given = []
    monkeypatch.setattr(facets, "worker_source", lambda source, layer: given.append((source, layer)) or source)
    assert copied.ask() is None and len(tasks) == 1
    tasks[0].run()
    assert len(copied.ask().ids) == 40 and [layer.key for _source, layer in given] == ["copy"]


def test_a_long_file_is_opened_by_the_task_that_reads_it(tables, tasks, copied, monkeypatch):
    monkeypatch.setattr(facets, "long_file", lambda _layer: ("/tmp/file.geojson", "", 0, 1, 1))
    assert copied.ask() is None and copied.ask() is None
    assert not copied.made and not copied.opened and not copied.counted and len(tasks) == 1
    tasks[0].run()
    assert len(copied.ask().ids) == 40 and copied.opened == ["B"] and not copied.made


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
