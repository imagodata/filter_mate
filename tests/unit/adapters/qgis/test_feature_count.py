# -*- coding: utf-8 -*-
"""The count of a filtered GeoPackage layer is exact or not told (``adapters/qgis/feature_count.py``).

2026-11-14: on the BD TOPO of the IGN (no ``gpkg_ogr_contents`` table), ``featureCount()`` of the commune layer
answered 930 with the filter ``"population" > 20000``, which keeps 7: QGIS counts such a table without its filter.
The agent showed "Filter on commune · 930 / 930". Such a layer is now counted by reading it with GDAL, as QGIS does,
within a time budget. GDAL is replaced here by a fake one (the unit tests run without it); what GDAL and QGIS read is
checked in ``tests/qgis_headless/check_gpkg_feature_count.py``.
"""
import importlib.util
import os
import pathlib
import sys
import threading
import types

import pytest

pytestmark = pytest.mark.unit

_PATH = pathlib.Path(__file__).resolve().parents[4] / "adapters" / "qgis" / "feature_count.py"


@pytest.fixture
def counts():
    spec = importlib.util.spec_from_file_location("fm_feature_count_test", _PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def gpkg(tmp_path):
    path = tmp_path / "bd topo #1.gpkg"
    path.write_bytes(b"x")
    return str(path)


class _Layer:
    def __init__(self, source, subset="", count=930, provider="ogr", storage="GPKG", modified=False, edits=0,
                 transaction=None, told=None, deleted=(), key="fid"):
        self._deleted, self._key = set(deleted), key
        self._told, self._transaction = count - edits if told is None else told, transaction
        self._source, self._subset, self._count = source, subset, count
        self._provider, self._storage, self._modified = provider, storage, modified

    def providerType(self):
        return self._provider

    def dataProvider(self):
        fields = types.SimpleNamespace(at=lambda index: types.SimpleNamespace(name=lambda: [self._key][index]))
        return types.SimpleNamespace(storageType=lambda: self._storage, featureCount=lambda: self._told,
                                     transaction=lambda: self._transaction, fields=lambda: fields,
                                     pkAttributeIndexes=lambda: [0] if self._key else [])

    def editBuffer(self):
        return types.SimpleNamespace(deletedFeatureIds=lambda: set(self._deleted)) if self._modified else None

    def source(self):
        return self._source + (f"|subset={self._subset}" if self._subset else "")

    def subsetString(self):
        return self._subset

    def isModified(self):
        return self._modified

    def featureCount(self):
        return self._count


class _FakeGdal:
    """What feature_count.py asks of GDAL: a layer of ``features`` features, an error at the end when ``fails``."""
    OF_VECTOR, OF_READONLY, CE_Failure = 4, 0, 3

    def __init__(self, features=7, fails=False, raises=False):
        self.features, self.fails, self.raises = features, fails, raises
        self.opened, self.filters, self.ignored, self.options, self.option_log = [], [], [], {}, []
        self.error, self.given = 0, None  # given: the features deleted in the edits that the file still gives
        self.how = []  # the options of each opening

    def PushErrorHandler(self, name):
        pass

    def PopErrorHandler(self):
        pass

    def ErrorReset(self):
        self.error = 0

    def GetLastErrorType(self):
        return self.error

    def GetThreadLocalConfigOption(self, name, default):
        return self.options.get(name, default)

    def SetThreadLocalConfigOption(self, name, value):
        self.option_log.append(value)
        self.options[name] = value

    def OpenEx(self, path, flags, allowed_drivers, open_options=()):
        self.opened.append((path, allowed_drivers))
        self.how.append(list(open_options))
        return self

    def GetLayerByName(self, name):
        self.layer_asked = name
        return self

    def GetLayer(self, index):
        self.layer_asked = index
        return self

    def SetAttributeFilter(self, subset):
        self.filters.append(subset)
        self.left = self.features if self.given is None or '" IN (' not in subset else self.given
        return 0

    def GetLayerDefn(self):
        names = ("population", "nom")
        field = lambda i: types.SimpleNamespace(GetName=lambda: names[i])  # noqa: E731
        return types.SimpleNamespace(GetFieldCount=lambda: 2, GetFieldDefn=field, GetGeomFieldCount=lambda: 1,
                                     GetGeomFieldDefn=lambda i: types.SimpleNamespace(GetName=lambda: "geom"))

    def SetIgnoredFields(self, names):
        self.ignored = names
        return 0

    def GetNextFeature(self):
        if self.raises:
            raise RuntimeError("failed to prepare SQL")
        if self.left == 0:
            if self.fails:
                self.error = self.CE_Failure
            return None
        self.left -= 1
        return object()


@pytest.fixture
def fake_gdal(monkeypatch):
    gdal = _FakeGdal()
    package = types.ModuleType("osgeo")
    package.gdal = gdal
    monkeypatch.setitem(sys.modules, "osgeo", package)
    monkeypatch.setitem(sys.modules, "osgeo.gdal", gdal)
    return gdal


def test_a_filtered_geopackage_is_counted_by_reading_it(counts, gpkg, fake_gdal):
    layer = _Layer(f"{gpkg}|layername=commune", '"population" > 20000')  # QGIS answers 930, the whole table
    assert counts.exact_feature_count(layer) == 7
    assert fake_gdal.opened == [(gpkg, ["GPKG"])] and fake_gdal.layer_asked == "commune"
    assert fake_gdal.filters == ['"population" > 20000']
    # Only the key is read: every field and the geometry are left out.
    assert {"population", "nom", "geom", "OGR_GEOMETRY"} <= set(fake_gdal.ignored)
    # A locked file is not waited for, and the setting of the thread is given back.
    assert fake_gdal.option_log == ["0", None]


def test_featurecount_is_kept_without_a_subset_and_off_geopackage(counts, gpkg, fake_gdal):
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=batiment", count=930)) == 930
    # From 100 000 features QGIS may answer MAX(fid) - MIN(fid) + 1: the table is counted (test_feature_count_whole_table),
    # and a file that cannot be read gives no number rather than that one.
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=batiment", count=1_173_829)) is None
    assert counts.exact_feature_count(_Layer("/data/communes.shp", '"x" = 1', 12, storage="ESRI Shapefile")) == 12
    assert counts.exact_feature_count(_Layer("dbname='gis' table=\"commune\"", '"x" = 1', 7, "postgres")) == 7
    assert counts.exact_feature_count(_Layer("/data/communes.shp", count=-1, storage="ESRI Shapefile")) is None
    assert counts.exact_feature_count(_Layer("/data/communes.shp", count=-2, storage="ESRI Shapefile")) is None
    assert fake_gdal.opened == []


@pytest.mark.parametrize("source, subset", [
    ("/vsizip//data/x.zip/a.gpkg|layername=commune", "fid < 5"),
    ("/nowhere/x.gpkg|layername=commune", "fid < 5"),
    ("{gpkg}|layername=commune", "SELECT * FROM commune WHERE fid < 5"),
    ("{gpkg}|layername=commune", "  select * FROM commune"),
    ("{gpkg}|layername=commune", "\nWITH c AS (SELECT 1) SELECT * FROM c"),
    ("{gpkg}|layername=commune", "fid < 5 UNION ALL SELECT * FROM commune"),
    ("{gpkg}|layername=commune", "fid IN (SELECT fid FROM a INTERSECT SELECT fid FROM b)"),
    ("{gpkg}|layername=commune", "random() < 0"),
])
def test_what_is_not_counted(counts, gpkg, fake_gdal, source, subset):
    assert counts.exact_feature_count(_Layer(source.format(gpkg=gpkg), subset)) is None
    assert fake_gdal.opened == []


def test_source_parts(counts, gpkg):
    assert counts.source_parts(f"{gpkg}|layername=commune|subset=fid < 3") == (gpkg, "commune", 0)
    assert counts.source_parts(f"{gpkg}|layerid=2") == (gpkg, "", 2)
    assert counts.source_parts(gpkg) == (gpkg, "", 0)  # QGIS opens the first layer
    # The subset is the last option and its text cannot name another table.
    assert counts.source_parts(f"{gpkg}|layername=commune|subset='a|layername=other' = ''") == (gpkg, "commune", 0)
    assert counts.source_parts(f"{gpkg}|layerid=x")[0] is None


def test_a_layer_named_by_its_index(counts, gpkg, fake_gdal):
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layerid=2", "fid < 5")) == 7
    assert fake_gdal.layer_asked == 2


class _Clock:
    """A clock that moves ``step`` seconds each time it is read."""

    def __init__(self, step):
        self.now, self.step, self.reads = 0.0, step, 0

    def __call__(self):
        self.reads += 1
        self.now += self.step
        return self.now


def test_the_clock_is_read_at_the_first_feature_then_every_clock_every(counts, gpkg, fake_gdal, monkeypatch):
    fake_gdal.features = 10_000
    clock = _Clock(0.0)
    monkeypatch.setattr(counts, "_clock", clock)
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid > 0")) == 10_000
    assert clock.reads == 1 + 1 + 10_000 // counts.CLOCK_EVERY  # the deadline, the first feature, then every N


def test_past_the_budget_there_is_no_number(counts, gpkg, fake_gdal, monkeypatch):
    fake_gdal.features = 10_000
    monkeypatch.setattr(counts, "_clock", _Clock(0.3))  # 0.3 s at each look: past the budget at the fourth
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid > 0")) is None
    monkeypatch.setattr(counts, "_clock", _Clock(2.0))  # the first feature came after the budget
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid > 1")) is None
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid > 2"), budget=0) is None
    assert fake_gdal.option_log[-1] is None  # given back on the way out too


def test_a_failed_reading_has_no_number(counts, gpkg, fake_gdal):
    fake_gdal.fails = True
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", '"t".fid < 3')) is None
    fake_gdal.fails, fake_gdal.raises = False, True  # GDAL exceptions turned on elsewhere
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "m.fid < 3")) is None


def test_without_gdal_there_is_no_number(counts, gpkg, monkeypatch):
    monkeypatch.setitem(sys.modules, "osgeo", None)
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid < 3")) is None


def test_old_gdal_without_the_thread_setting_still_counts(counts, gpkg, fake_gdal, monkeypatch):
    monkeypatch.setattr(_FakeGdal, "SetThreadLocalConfigOption", None)
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid < 3")) == 7


def test_the_counts_of_a_file_as_it_is_are_kept(counts, gpkg, fake_gdal):
    layer = _Layer(f"{gpkg}|layername=commune", "fid < 8")
    assert counts.exact_feature_count(layer) == 7
    assert counts.exact_feature_count(layer, budget=0) == 7  # no budget needed: nothing read
    assert len(fake_gdal.opened) == 1
    os.utime(gpkg, ns=(1, 1))  # the file changed: read again
    fake_gdal.features = 5
    assert counts.exact_feature_count(layer) == 5
    with open(gpkg + "-wal", "wb") as wal:  # a write-ahead log appeared: read again
        wal.write(b"w")
    fake_gdal.features = 4
    assert counts.exact_feature_count(layer) == 4
    assert len(fake_gdal.opened) == 3


def test_no_number_is_kept_and_the_cache_is_bounded(counts, gpkg, fake_gdal, monkeypatch):
    fake_gdal.fails = True
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid < 3")) is None
    fake_gdal.fails = False
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid < 3")) == 7  # read again
    monkeypatch.setattr(counts, "CACHE_SIZE", 3)
    for number in range(10):
        counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", f"fid < {number}"))
    assert len(counts._CACHE) == 3


def _in_a_task(work):
    found = []
    task = threading.Thread(target=lambda: found.append(work()))
    task.start()
    task.join(5)
    return found[0]


def test_a_count_in_a_task_does_not_hold_the_file(counts, gpkg, fake_gdal):
    """2026-12-28: setting a filter on a layer of the file waited for the end of the count, QGIS held (0.34 s for 360 000
    features in QGIS 4.4)."""
    layer = _Layer(f"{gpkg}|layername=t", "fid < 1")
    assert _in_a_task(lambda: counts.count_in_file(layer, 1.0)) == 7 and fake_gdal.how == [["NOLOCK=YES"]]
    assert counts.count_in_file(_Layer(f"{gpkg}|layername=t", "fid < 2"), 1.0) == 7 and fake_gdal.how[1:] == [[]]


@pytest.mark.parametrize("found, fails", [(0, False), (3, True)])
def test_what_a_task_finds_empty_or_cannot_read_is_read_again_with_the_lock(counts, gpkg, fake_gdal, monkeypatch, found,
                                                                           fails):
    """Another program may be writing the file: a 0 is believed (``long_reads.read_in``)."""
    fake_gdal.features, fake_gdal.fails, opened = found, fails, fake_gdal.OpenEx

    def written(path, flags, allowed_drivers, open_options=()):
        if not open_options:
            fake_gdal.features, fake_gdal.fails = 5, False
        return opened(path, flags, allowed_drivers, open_options)
    monkeypatch.setattr(fake_gdal, "OpenEx", written)
    layer = _Layer(f"{gpkg}|layername=t", "fid < 1")
    assert _in_a_task(lambda: counts.count_in_file(layer, 1.0)) == 5 and fake_gdal.how == [["NOLOCK=YES"], []]


def test_a_task_out_of_time_does_not_read_the_file_again(counts, gpkg, fake_gdal, monkeypatch):
    monkeypatch.setattr(counts, "_clock", _Clock(1.1))
    layer = _Layer(f"{gpkg}|layername=t", "fid < 1")
    assert _in_a_task(lambda: counts.count_in_file(layer, 1.0)) is None and fake_gdal.how == [["NOLOCK=YES"]]


def test_a_task_that_counts_does_not_take_a_count_from_under_another(counts, gpkg, fake_gdal, monkeypatch):
    """2026-12-28: the panels count in a task too. Its count took the place of the one the interface was about to give:
    a KeyError there, or a reading that failed."""
    kept, other = _Layer(f"{gpkg}|layername=t", "fid < 1"), _Layer(f"{gpkg}|layername=t", "fid < 2")
    monkeypatch.setattr(counts, "CACHE_SIZE", 1)
    tasks = []

    class Kept(type(counts._CACHE)):
        def _task(self):
            if not tasks:
                tasks.append(threading.Thread(target=counts.exact_feature_count, args=(other,)))
                tasks[0].start()
                tasks[0].join(0.3)  # it counts now, or as soon as it may

        def __contains__(self, key):
            found = super().__contains__(key)
            if found:
                self._task()
            return found

        def get(self, key, default=None):
            found = super().get(key, default)
            if found is not None:
                self._task()
            return found
    monkeypatch.setattr(counts, "_CACHE", Kept())
    assert counts.exact_feature_count(kept) == 7 and not tasks
    assert counts.exact_feature_count(kept) == 7 and tasks
    tasks[0].join()
    assert len(counts._CACHE) == 1


def test_features_to_read_never_says_fewer(counts, gpkg, fake_gdal):
    fake_gdal.fails = True
    # Not counted: what QGIS says, the count of the whole table.
    assert counts.features_to_read(_Layer(f"{gpkg}|layername=commune", "fid < 5")) == 930
    assert counts.features_to_read(_Layer("/data/x.shp", count=-1, storage="ESRI Shapefile")) == -1


class _Batches:
    """An Arrow stream of the fake layer: batches of ``size`` features, None at the end."""

    def __init__(self, gdal, size):
        self.gdal, self.size = gdal, size

    def GetNextRecordBatch(self):
        if self.gdal.raises:
            raise RuntimeError("failed to prepare SQL")
        if self.gdal.left == 0:
            if self.gdal.fails:
                self.gdal.error = self.gdal.CE_Failure
            return None
        length = min(self.size, self.gdal.left)
        self.gdal.left -= length
        self.gdal.batches += 1
        return types.SimpleNamespace(GetLength=lambda: length)


@pytest.fixture
def arrow_gdal(fake_gdal, monkeypatch):
    """The fake GDAL, of a version that reads by batches."""
    fake_gdal.batches, fake_gdal.features_read = 0, 0
    fake_gdal.VersionInfo = lambda name: "3120200"
    fake_gdal.ResetReading = lambda: setattr(fake_gdal, "left", fake_gdal.features)
    fake_gdal.GetArrowStream = lambda options: (fake_gdal.stream_options.append(options) or
                                                _Batches(fake_gdal, int(options[0].split("=")[1])))
    fake_gdal.stream_options = []
    read = fake_gdal.GetNextFeature

    def counted():
        fake_gdal.features_read += 1
        return read()
    fake_gdal.GetNextFeature = counted
    return fake_gdal


def test_a_plain_filter_is_read_by_batches(counts, gpkg, arrow_gdal):
    """2026-11-14: 270 000 features took 0.31 s feature after feature from Python, 0.03 s by batches."""
    arrow_gdal.features = 10_000
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", '"population" > 100')) == 10_000
    assert arrow_gdal.batches == 5 and arrow_gdal.features_read == 0
    assert arrow_gdal.stream_options == [[f"MAX_FEATURES_IN_BATCH={counts.ARROW_BATCH}"]]
    assert arrow_gdal.ignored  # the fields and the geometry are still left out of the reading


@pytest.mark.parametrize("subset", [
    "fid < 10 LIMIT 3", "fid < 10 ORDER BY fid LIMIT 2", "1 GROUP BY nom", "fid < 10 group by fid",
    '(SELECT COUNT(*) FROM "t" a WHERE a.fid = m.fid) > 0', "fid < 5 offset 2", "fid = 1; ", "fid = 1 -- x",
    "fid = 1 /* x */", "\"nom\" = 'limit 3'", "fid IN (1, 2) HAVING 1", "fid < 5 WINDOW w AS ()",
])
def test_more_than_a_condition_is_read_feature_after_feature(counts, gpkg, arrow_gdal, subset):
    """By batches GDAL leaves LIMIT, ORDER BY and GROUP BY out, and counts more than QGIS reads."""
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", subset)) == 7
    assert arrow_gdal.batches == 0 and arrow_gdal.features_read == 8  # the seven, and the end


@pytest.mark.parametrize("version, batches", [("3080400", 0), ("3100300", 0), ("3110300", 0), ("3110400", 1)])
def test_a_gdal_wrong_by_batches_reads_feature_after_feature(counts, gpkg, arrow_gdal, version, batches):
    """Before 3.11.4 a batch can be handed over while a thread of GDAL still fills it: 3.10.3 said wrong numbers, and
    crashed once (25/12/2026)."""
    arrow_gdal.VersionInfo = lambda name: version
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid < 8")) == 7
    assert arrow_gdal.batches == batches and arrow_gdal.features_read == (0 if batches else 8)


def test_a_gdal_of_an_unknown_version_reads_feature_after_feature(counts, gpkg, arrow_gdal):
    arrow_gdal.VersionInfo = lambda name: "not a number"
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid < 9")) == 7 and arrow_gdal.batches == 0


def test_no_batches_for_this_layer_falls_back_on_the_features(counts, gpkg, arrow_gdal):
    arrow_gdal.GetArrowStream = lambda options: None
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid < 8")) == 7
    assert arrow_gdal.features_read == 8


def test_batches_keep_the_budget_and_the_failures(counts, gpkg, arrow_gdal, monkeypatch):
    arrow_gdal.features = 10_000
    monkeypatch.setattr(counts, "_clock", _Clock(0.3))  # 0.3 s at each look: past the budget at the fourth
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid > 0")) is None
    assert arrow_gdal.batches == 4  # stopped there, of five: not read to the end
    monkeypatch.setattr(counts, "_clock", _Clock(0.0))
    arrow_gdal.fails = True
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid > 1")) is None
    arrow_gdal.fails, arrow_gdal.raises = False, True  # GDAL exceptions turned on elsewhere
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t", "fid > 2")) is None
    assert arrow_gdal.option_log[-1] is None  # the setting of the thread is given back


def test_a_count_made_on_a_trial_copy_is_kept_for_the_layer_once_filtered(counts, gpkg, fake_gdal):
    """Setting a filter makes QGIS rewrite the header of the file (3.28 and later): the count of the copy, made
    for the file as it was, was read again, and again by who asked next."""
    trial = _Layer(f"{gpkg}|layername=commune", "fid < 8")
    assert counts.exact_feature_count(trial) == 7
    counts.note_trial(trial, 7)
    os.utime(gpkg, ns=(1, 1))  # what setting the filter does to the file
    layer = _Layer(f"{gpkg}|layername=commune", "fid < 8")
    counts.adopt_trial(layer)
    fake_gdal.features = 99  # read again, it would say so
    assert counts.exact_feature_count(layer) == 7 and len(fake_gdal.opened) == 1
    # Once only: the next change of the file is read.
    os.utime(gpkg, ns=(2, 2))
    counts.adopt_trial(layer)
    assert counts.exact_feature_count(layer) == 99


def test_a_trial_is_adopted_for_its_own_filter_and_table_and_not_for_long(counts, gpkg, fake_gdal, monkeypatch):
    clock = _Clock(0.0)
    monkeypatch.setattr(counts, "_clock", clock)
    counts.note_trial(_Layer(f"{gpkg}|layername=commune", "fid < 8"), 7)
    fake_gdal.features = 3
    os.utime(gpkg, ns=(1, 1))
    counts.adopt_trial(_Layer(f"{gpkg}|layername=commune", "fid < 9"))  # another filter
    counts.adopt_trial(_Layer(f"{gpkg}|layername=troncon", "fid < 8"))  # another table
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=commune", "fid < 9")) == 3
    clock.now += counts.TRIAL_WINDOW + 1  # too long ago: anything may have changed the file since
    os.utime(gpkg, ns=(2, 2))
    counts.adopt_trial(_Layer(f"{gpkg}|layername=commune", "fid < 8"))
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=commune", "fid < 8")) == 3


def test_what_was_counted_for_the_file_as_it_is_is_told_without_reading_it(counts, gpkg, fake_gdal):
    """``counted_before``, for a caller that does not read again at each call (the band of the panels after a reading
    past its budget, ``PanelCriteria._shows``): the count made for the file as it is, nothing read; none for the file
    changed since, for another filter, and for what is not counted here."""
    layer = _Layer(f"{gpkg}|layername=commune", "fid < 8")
    assert counts.counted_before(layer) is None and not fake_gdal.opened, "nothing counted yet: nothing read"
    assert counts.exact_feature_count(layer) == 7
    assert counts.counted_before(layer) == 7 and len(fake_gdal.opened) == 1
    assert counts.counted_before(_Layer(f"{gpkg}|layername=commune", "fid < 9")) is None
    edited = _Layer(f"{gpkg}|layername=commune", "fid < 8", modified=True, edits=2)
    assert counts.counted_before(edited) == 9 and len(fake_gdal.opened) == 1, "its edits added"
    assert counts.counted_before(_Layer(f"{gpkg}|layername=commune")) is None, "no filter: its own count"
    assert counts.counted_before(_Layer("/data/communes.shp", "fid < 8", 7, storage="ESRI Shapefile")) is None
    assert counts.counted_before(_Layer(f"{gpkg}|layername=commune", "SELECT * FROM commune")) is None
    os.utime(gpkg, ns=(1, 1))  # written since
    assert counts.counted_before(layer) is None and len(fake_gdal.opened) == 1


def test_the_count_said_of_a_filtered_geopackage_is_the_one_made_or_none(counts, gpkg, fake_gdal):
    """``told_count`` (the badge, the history): ``featureCount()`` can be that of its whole table, 930 for 7."""
    layer = _Layer(f"{gpkg}|layername=commune", "fid < 8")
    assert counts.told_count(layer) is None and not fake_gdal.opened, "nothing counted yet: nothing read"
    assert counts.exact_feature_count(layer) == 7 and counts.told_count(layer) == 7
    assert counts.told_count(_Layer(f"{gpkg}|layername=commune")) == 930
    assert counts.told_count(_Layer("/data/communes.shp", "fid < 8", 7, storage="ESRI Shapefile")) == 7
    os.utime(gpkg, ns=(1, 1))  # written since
    assert counts.told_count(layer) is None and len(fake_gdal.opened) == 1


def test_the_count_said_of_a_large_table_is_not_read_for_it(counts, gpkg, monkeypatch):
    """The BD TOPO of the IGN, 100 000 rows and more: ``SELECT COUNT(*)`` for each layer an Unfilter wrote in the
    history, and « ? » in the badge past its budget (review of the lot)."""
    monkeypatch.setattr(counts, "_count_rows", lambda *_args: pytest.fail("the table was counted"))
    assert counts.told_count(_Layer(f"{gpkg}|layername=commune", count=250_000)) == 250_000


def test_a_limit_reads_a_filtered_geopackage_only_when_its_table_is_over_it(counts, gpkg, fake_gdal):
    """Its ``featureCount()``, 930 here, is never under what its filter keeps: within the limit, nothing is read."""
    layer = _Layer(f"{gpkg}|layername=commune", "fid < 8")
    assert counts.count_up_to(layer, 930) == 930 and not fake_gdal.opened
    assert counts.count_up_to(layer, 930, exact=True) == 7 and len(fake_gdal.opened) == 1, "the number itself serves"
    assert counts.count_up_to(layer, 500) == 7, "the filter of a large table that keeps few features goes through"


@pytest.mark.parametrize("edits, shown", [(0, 7), (2, 9), (-3, 4)])
def test_a_filtered_layer_being_edited_adds_its_edits_to_the_count_of_its_file(counts, gpkg, fake_gdal, edits, shown):
    """Q12 of 24/12/2026: QGIS shows what is added, in its filter or not, until it is saved: the count of the file under
    the filter, and the edits (``featureCount()`` of the layer less that of its provider, wrong both of them here)."""
    layer = _Layer(f"{gpkg}|layername=commune", "fid < 8", 930 + edits, modified=True, edits=edits)
    assert counts.exact_feature_count(layer) == shown
    assert counts.exact_feature_count(layer) == counts.counted_before(layer) == shown and len(fake_gdal.opened) == 1
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=commune", "fid < 8")) == 7, "kept without the edits"


@pytest.mark.parametrize("given", [
    dict(transaction=object()),  # the provider counts the edits on its own connection
    dict(told=-1), dict(count=-1),  # not known
    dict(count=930, edits=-8),  # more taken off than the filter keeps: features it hides, not looked for
])
def test_edits_that_cannot_be_told_give_no_number(counts, gpkg, fake_gdal, given):
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=commune", "fid < 8")) == 7
    layer = _Layer(f"{gpkg}|layername=commune", "fid < 8", modified=True, **given)
    assert counts.exact_feature_count(layer) is None and counts.counted_before(layer) is None


def _deleting(gpkg, *deleted, added=0, subset="fid < 8", told=930, **more):
    """A layer whose edits delete the features ``deleted``; QGIS says ``told`` of its file: 930, or what its filter
    keeps."""
    edits = added - len(deleted)
    return _Layer(f"{gpkg}|layername=commune", subset, told + edits, modified=True, told=told, deleted=deleted, **more)


def test_a_feature_deleted_that_the_file_does_not_give_is_not_taken_off(counts, gpkg, fake_gdal):
    """Hidden by the filter and deleted by its id: QGIS deletes it too, and shows as many as before. So for one another
    layer deleted from the file (left by #190). Read by the ids, once for them and for the file."""
    fake_gdal.given = 1
    for _look in range(2):
        assert counts.exact_feature_count(_deleting(gpkg, 3, 900, added=2)) == 7 + 2 - 1
        assert counts.counted_before(_deleting(gpkg, 3, 900, added=2)) == 7 + 2 - 1
    assert fake_gdal.filters == ["fid < 8", '"fid" IN (3,900) AND (fid < 8\n)'] and "population" in fake_gdal.ignored
    fake_gdal.given = 0
    assert counts.counted_before(_deleting(gpkg, 901, 900)) == 7 and len(fake_gdal.filters) == 3, "other ids"
    fake_gdal.given = 2
    os.utime(gpkg, ns=(1, 1))
    assert counts.exact_feature_count(_deleting(gpkg, 901, 900)) == 5 and len(fake_gdal.filters) == 5, "another file"
    assert counts.exact_feature_count(_deleting(gpkg, added=2)) == 9 and len(fake_gdal.filters) == 5, "none deleted"


def test_a_limit_takes_the_count_of_what_has_no_edits(counts):
    """A source that has no edits to put back: what it says, not « unknown » (four tests of the callers, 25/12/2026)."""
    source = types.SimpleNamespace(featureCount=lambda: 12)
    assert counts._at_most(source) == 12 and counts.features_to_read(source) == 12


@pytest.mark.parametrize("hidden", [6, 7, 8, 100])
def test_more_features_deleted_than_the_filter_keeps(counts, gpkg, fake_gdal, hidden):
    """A small file: QGIS counts it under its filter, and says -1, then -93 (second look at the follow-ups of #190)."""
    fake_gdal.given = 0
    layer = _deleting(gpkg, *range(900, 900 + hidden), told=7)
    assert layer.featureCount() == 7 - hidden and counts.exact_feature_count(layer) == counts.counted_before(layer) == 7
    assert counts.count_up_to(layer, 6) == 7 and counts.count_up_to(layer, 500) == 7, "a limit is not passed by them"
    os.utime(gpkg, ns=(1, 1))
    fake_gdal.fails = True
    assert counts.features_to_read(layer) == 7, "not read: never fewer than are shown"
    assert counts.count_up_to(_deleting(gpkg, 900, added=5, told=-1), 500) == -1, "its edits alone are no count"


@pytest.mark.parametrize("subset", ["\"nature\" = 'Speed limit; a'", "fid IN (SELECT id FROM other)", "fid < 8 -- few"])
def test_the_features_deleted_are_looked_for_under_any_condition(counts, gpkg, fake_gdal, subset):
    """The spatial filters of FilterMate and its long lists of keys hold a query."""
    fake_gdal.given = 0
    assert counts.exact_feature_count(_deleting(gpkg, 900, subset=subset, key='a"b')) == 7
    assert fake_gdal.filters == [subset, f'"a""b" IN (900) AND ({subset}\n)']


def test_no_number_when_the_features_deleted_cannot_be_looked_for(counts, gpkg, fake_gdal, monkeypatch):
    """Exact or not said (decision of 24/12/2026). A file locked for a moment is asked again a minute later, not at each
    feature deleted; one read in time then has its number back."""
    now = [100.0]
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=commune", "fid < 8")) == 7
    fake_gdal.fails, fake_gdal.given = True, 0
    assert counts.exact_feature_count(_deleting(gpkg, 900)) is None and len(fake_gdal.filters) == 2
    fake_gdal.fails = False
    now[0] += counts.RETRY_AFTER - 1
    assert counts.counted_before(_deleting(gpkg, 900, 901)) is None and len(fake_gdal.filters) == 2
    now[0] += 1
    assert counts.counted_before(_deleting(gpkg, 900, 901)) == 7 and len(fake_gdal.filters) == 3
    assert counts.exact_feature_count(_deleting(gpkg, 900, key="")) is None, "its key is not known"


def test_the_features_deleted_are_looked_for_within_the_time_given(counts, gpkg, fake_gdal, monkeypatch):
    now, budgets = [100.0], []
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=commune", "fid < 8")) == 7
    real = counts._read_count
    monkeypatch.setattr(counts, "_read_count", lambda *args: budgets.append(args[4]) or real(*args))
    fake_gdal.given = 0
    assert counts.exact_feature_count(_deleting(gpkg, 900), 0) is None and not budgets
    fake_gdal.fails = True
    assert counts.exact_feature_count(_deleting(gpkg, 900), 0.01) is None and budgets == [0.01]
    fake_gdal.fails = False
    assert counts.exact_feature_count(_deleting(gpkg, 900), 5.0) == 7, "not remembered: it was given less time"
    assert budgets == [0.01, counts.DELETED_BUDGET]


def test_nothing_is_looked_for_without_a_count_of_the_file(counts, gpkg, fake_gdal):
    """Each feature deleted opened the file again, for a number that was not known (review of the follow-ups)."""
    fake_gdal.fails = True
    for fid in range(900, 904):
        assert counts.exact_feature_count(_deleting(gpkg, *range(900, fid + 1)), 0.3) is None
    assert fake_gdal.filters == ["fid < 8"]
    layer = _deleting(gpkg, 900, subset="random() > 0")
    assert counts.exact_feature_count(layer) is None and len(fake_gdal.filters) == 1


def test_too_many_features_deleted_are_not_looked_for(counts, gpkg, fake_gdal, monkeypatch):
    monkeypatch.setattr(counts, "DELETED_MOST", 3)
    fake_gdal.given = 0
    assert counts.exact_feature_count(_deleting(gpkg, 900, 901, 902)) == 7
    assert counts.exact_feature_count(_deleting(gpkg, 900, 901, 902, 903, added=1)) is None
    layer = _deleting(gpkg, 900, 901, 902, 903)
    layer.editBuffer = lambda: pytest.fail("copied")
    assert counts.counted_before(layer) is None and len(fake_gdal.filters) == 2


def test_what_is_kept_of_the_features_deleted_is_bounded_the_last_used_first(counts, gpkg, fake_gdal):
    fake_gdal.given = 0
    for fid in range(900, 900 + counts.DELETED_KEPT + 5):
        counts.exact_feature_count(_deleting(gpkg, 1, 2))  # looked at each turn
        counts.exact_feature_count(_deleting(gpkg, fid))
    assert len(counts._DELETED) == counts.DELETED_KEPT
    assert fake_gdal.filters.count('"fid" IN (1,2) AND (fid < 8\n)') == 1


def test_the_features_deleted_from_a_file_in_memory_are_looked_for_once(counts, fake_gdal):
    """No state of such a file is told: the count of its provider stands for it."""
    def missing(told, subset="fid < 8", table="commune"):
        layer = _Layer(f"/vsimem/a.gpkg|layername={table}", subset, told - 1, modified=True, told=told, deleted=(9,))
        return counts._not_given(layer, 1.0)
    fake_gdal.given, fake_gdal.VSIStatL = 0, lambda *_args: object()
    assert missing(930) == missing(930) == 1 and len(fake_gdal.filters) == 1
    fake_gdal.given = 1
    assert missing(929) == missing(930, "fid < 10") == missing(930, table="other") == 0 and len(fake_gdal.filters) == 4
    assert missing(930, "") == 0 and len(fake_gdal.filters) == 4, "no filter: nothing hidden"


def test_a_count_that_gave_nothing_is_not_tried_again_at_each_edit(counts, gpkg, fake_gdal):
    """A slow filter would hold the interface for the budget at each feature drawn (review of 24/12/2026)."""
    fake_gdal.fails = True

    def edited(edits):
        return _Layer(f"{gpkg}|layername=commune", "fid < 8", 930 + edits, modified=True, edits=edits)
    assert counts.exact_feature_count(edited(1), 0.3) is None
    read = len(fake_gdal.opened)
    assert counts.exact_feature_count(edited(2), 0.3) is None and len(fake_gdal.opened) == read
    assert counts.exact_feature_count(edited(2), 1.0) is None and len(fake_gdal.opened) > read, "more time: tried"
    read = len(fake_gdal.opened)
    assert counts.exact_feature_count(edited(3), 0.3) is None and len(fake_gdal.opened) == read
    fake_gdal.fails = False
    os.utime(gpkg, ns=(1, 1))  # saved
    assert counts.exact_feature_count(edited(3), 0.3) == 10


def test_what_a_count_kept_while_edited_answers_to(counts, gpkg):
    source = f"{gpkg}|layername=commune"
    assert counts.edited_state(_Layer(source, "fid < 8")) is False
    assert counts.edited_state(_Layer(source, modified=True)) is True, "no filter: its own count says its edits"
    before = counts.edited_state(_Layer(source, "fid < 8", modified=True))
    assert before == counts.edited_state(_Layer(source, "fid < 8", modified=True)) and before is not True
    os.utime(gpkg, ns=(1, 1))
    assert counts.edited_state(_Layer(source, "fid < 8", modified=True)) != before
    one, other = (_Layer(source, "fid < 8", 929, modified=True, deleted=(fid,)) for fid in (3, 900))
    assert counts.edited_state(one) != counts.edited_state(other), "as many deleted, not the same ones"


def test_whether_a_filtered_layer_was_read_for_its_file_as_it_is(counts, gpkg, fake_gdal):
    """``was_read`` and ``file_state``, for who does not read again what edits left as it was (review of #187)."""
    source = f"{gpkg}|layername=commune"
    layer, edited = _Layer(source, "fid < 8"), _Layer(source, "fid < 8", 932, modified=True, edits=2)
    assert not counts.was_read(layer, 0.3) and not fake_gdal.opened
    assert counts.file_state(layer) == counts.file_state(edited) is not None
    counts.exact_feature_count(layer, 0.3)
    assert counts.was_read(layer, 0.3) and counts.was_read(edited, 5.0), "it gave a number, whatever the budget"
    assert not counts.was_read(_Layer(source, "fid < 9"), 0.3)
    before = counts.file_state(layer)
    os.utime(gpkg, ns=(1, 1))
    assert counts.file_state(layer) != before and not counts.was_read(layer, 0.3)
    fake_gdal.fails = True
    assert counts.exact_feature_count(layer, 0.3) is None
    assert counts.was_read(edited, 0.3) and not counts.was_read(edited, 1.0), "none in that time"
    for other in (_Layer(source), _Layer(source, "SELECT * FROM commune"),
                  _Layer("/vsimem/a.gpkg|layername=commune", "fid < 8"),
                  _Layer("/data/communes.shp", "fid < 8", 7, storage="ESRI Shapefile")):
        assert counts.file_state(other) is None and not counts.was_read(other, 0.3)


def test_a_layer_of_one_geometry_type_out_of_a_mixed_table_is_read_by_qgis(counts, gpkg, fake_gdal):
    """QGIS counts it by reading, its subset included (QgsOgrProvider): its count is right, told everywhere it is
    counted (the layers to filter, what the agent reads), being edited too; not read here (review)."""
    assert counts.read_by_qgis(_Layer(f"{gpkg}|layername=t|geometrytype=Point", "fid < 3"))
    assert counts.read_by_qgis(_Layer(f"{gpkg}|layerid=0|GeometryType=Point25D", "fid < 3")), "QGIS ignores the case"
    assert not counts.read_by_qgis(_Layer(f"{gpkg}|layername=t", "geometrytype=Point")), "a subset is no option"
    assert not counts.read_by_qgis(_Layer(f"{gpkg}|layername=t"))
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t|geometrytype=Point", "fid < 3", count=2)) == 2
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t|geometrytype=Point", "fid < 3", count=3,
                                             modified=True)) == 3
    assert counts.exact_feature_count(_Layer(f"{gpkg}|layername=t|geometrytype=Point", "fid < 3", count=-1)) is None
    assert not fake_gdal.opened


def test_the_options_of_a_source_are_read_whatever_their_case(counts, gpkg):
    assert counts.source_parts(f"{gpkg}|LayerName=commune|LayerId=2") == (gpkg, "commune", 2)


def test_nothing_is_noted_for_what_is_not_counted_here(counts, gpkg, fake_gdal):
    counts.note_trial(_Layer("/data/communes.shp", '"x" = 1', 12, storage="ESRI Shapefile"), 12)
    counts.note_trial(_Layer(f"{gpkg}|layername=commune"), 930)  # no filter
    counts.note_trial(_Layer(f"{gpkg}|layername=commune", "fid < 8", modified=True), 7)
    counts.note_trial(_Layer(f"{gpkg}|layername=commune", "fid < 8"), -1)
    counts.note_trial(_Layer(f"{gpkg}|layername=commune", "SELECT * FROM commune"), 7)
    assert not counts._TRIALS
    for number in range(counts.TRIALS_KEPT + 5):
        counts.note_trial(_Layer(f"{gpkg}|layername=commune", f"fid < {number + 2}"), number)
    assert len(counts._TRIALS) == counts.TRIALS_KEPT
