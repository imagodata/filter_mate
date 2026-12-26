# -*- coding: utf-8 -*-
"""2026-11-18: a GeoPackage table of 100 000 rows or more without ``gpkg_ogr_contents`` is counted, not told as
``MAX(fid) - MIN(fid) + 1`` (``adapters/qgis/feature_count.py``: "exact, or not told")."""
import importlib.util
import pathlib
import sqlite3
import sys
import time
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

_PATH = pathlib.Path(__file__).resolve().parents[4] / "adapters" / "qgis" / "feature_count.py"
_SPEC = importlib.util.spec_from_file_location("fm_feature_count_whole_table", _PATH)
counts = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(counts)


def _gpkg(path, rows, holes=(), contents=False, row=True):
    database = sqlite3.connect(path)
    database.execute("CREATE TABLE troncon (fid INTEGER PRIMARY KEY AUTOINCREMENT, nom TEXT)")
    database.executemany("INSERT INTO troncon (fid, nom) VALUES (?, 'x')", [(fid,) for fid in range(1, rows + 1)])
    database.executemany("DELETE FROM troncon WHERE fid = ?", [(fid,) for fid in holes])
    if contents:
        database.execute("CREATE TABLE gpkg_ogr_contents (table_name TEXT, feature_count INTEGER)")
        if row:
            database.execute("INSERT INTO gpkg_ogr_contents VALUES ('troncon', ?)", (rows,))
        elif row is None:
            database.execute("INSERT INTO gpkg_ogr_contents VALUES ('troncon', NULL)")
    database.commit()
    database.close()


def _layer(path, said, modified=False, told=None, transaction=None):
    """A GeoPackage layer as QGIS tells it: no subset, and the count it estimated from the fids, ``said``; that of its
    provider, ``told``, leaves its edits out (``said`` by default)."""
    provider = SimpleNamespace(storageType=lambda: "GPKG", featureCount=lambda: said if told is None else told,
                               transaction=lambda: transaction)
    return SimpleNamespace(
        providerType=lambda: "ogr", dataProvider=lambda: provider,
        subsetString=lambda: "", featureCount=lambda: said, isModified=lambda: modified,
        source=lambda: f"{path}|layername=troncon")


def test_holes_in_the_fids_do_not_make_the_count(tmp_path):
    path = str(tmp_path / "holes.gpkg")
    _gpkg(path, 1500, holes=range(5, 1001, 5))  # 200 deleted
    counts.APPROX_FROM = 1000
    assert counts.exact_feature_count(_layer(path, 1500)) == 1300


def test_a_table_below_the_threshold_keeps_the_count_of_qgis(tmp_path):
    path = str(tmp_path / "small.gpkg")
    _gpkg(path, 50)
    counts.APPROX_FROM = 1000
    assert counts.exact_feature_count(_layer(path, 50)) == 50


@pytest.mark.parametrize("row", [False, None])
def test_the_table_of_counts_needs_a_number_for_this_table(tmp_path, row):
    """QGIS falls back on its fids when ``gpkg_ogr_contents`` has no row for the table, or a NULL one."""
    path = str(tmp_path / "contents.gpkg")
    _gpkg(path, 1500, holes=range(5, 1001, 5), contents=True, row=row)
    counts.APPROX_FROM = 1000
    assert counts.exact_feature_count(_layer(path, 1500)) == 1300


def test_a_layer_being_edited_adds_its_edits_to_the_count_of_its_file(tmp_path, monkeypatch):
    """QGIS says ``MAX(fid) - MIN(fid) + 1`` with its edit buffer: 1 500 + 3 added - 1 deleted. Its file holds 1 499
    features and not the edits: 1 501, the table counted once for the file as it is (review of #180: 1 502 was
    said)."""
    path = str(tmp_path / "holes.gpkg")
    _gpkg(path, 1500, holes=[7])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    read, real = [], counts._count_rows
    monkeypatch.setattr(counts, "_count_rows", lambda *args: read.append(args) or real(*args))
    assert counts.exact_feature_count(_layer(path, 1502, modified=True, told=1500)) == 1501
    assert counts.exact_feature_count(_layer(path, 1504, modified=True, told=1500)) == 1503 and len(read) == 1, \
        "one more feature drawn: the count of the file is kept"
    assert counts.exact_feature_count(_layer(path, 1500)) == 1499 and len(read) == 1, "the edits undone"
    assert counts.exact_feature_count(_layer(path, 999, modified=True, told=1500)) == 998 and len(read) == 1, \
        "501 deleted: the count of the layer under the threshold, that of its provider still the fids"
    assert counts.exact_feature_count(_layer(path, 1502, modified=True, told=-1)) is None, "a provider that does not know"
    assert counts.exact_feature_count(_layer(path, 1502, modified=True, told=1500, transaction=object())) is None, \
        "in a transaction the provider counts edits the file does not show another reader"
    assert len(read) == 1


def test_a_layer_being_edited_that_qgis_counted_itself_keeps_its_count_without_reading(tmp_path, monkeypatch):
    """Its provider says fewer than ``APPROX_FROM``: QGIS counted the table itself, and its count with the edits is
    right, past the threshold too (review: the file was read, and said no number when that reading was cut)."""
    path = str(tmp_path / "holes.gpkg")
    _gpkg(path, 1500, holes=[7])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    read = []
    monkeypatch.setattr(counts, "_count_rows", lambda *args: read.append(args))
    assert counts.exact_feature_count(_layer(path, 1003, modified=True, told=998)) == 1003
    assert counts.exact_feature_count(_layer(path, 900, modified=True, told=899)) == 900
    assert not read


def test_a_layer_being_edited_in_a_transaction_keeps_a_count_that_needs_no_edit_added(tmp_path, monkeypatch):
    """Its row of counts, or a layer of one geometry type out of a mixed table: what QGIS says is right (review)."""
    path = str(tmp_path / "contents.gpkg")
    _gpkg(path, 1200, contents=True)
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    assert counts.exact_feature_count(_layer(path, 1203, modified=True, told=1200, transaction=object())) == 1203
    monkeypatch.setattr(counts, "source_parts", lambda source: (None, "", 0))
    assert counts.exact_feature_count(_layer(path, 1203, modified=True, told=1200, transaction=object())) == 1203


def test_a_layer_being_edited_with_its_row_of_counts_keeps_the_count_of_qgis(tmp_path):
    path = str(tmp_path / "contents.gpkg")
    _gpkg(path, 1200, contents=True)
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    assert counts.exact_feature_count(_layer(path, 1203, modified=True, told=1200)) == 1203


def test_a_virtual_file_being_edited_adds_its_edits_to_what_gdal_counts_in_it(monkeypatch):
    """GDAL says what ``gpkg_ogr_contents`` holds, or counts the rows: not read feature after feature, for a budget that a
    large table with its right count went past (review of the follow-ups of #187)."""
    asked, held = [], {"count": 1499}
    table = SimpleNamespace(GetFeatureCount=lambda: held["count"])

    class Dataset:
        def GetLayerByName(self, name):
            asked.append(name)
            return table if name == "troncon" else None

        def GetLayer(self, index):
            asked.append(index)
            return table

    def opened(path, flags, allowed_drivers):
        assert path == "/vsimem/holes.gpkg" and flags == 4 and allowed_drivers == ["GPKG"], "read only"
        if held["count"] is None:
            raise RuntimeError("not a database")
        return Dataset()
    handlers = []
    gdal = SimpleNamespace(OF_VECTOR=4, OF_READONLY=0, OpenEx=opened, PushErrorHandler=handlers.append,
                                 PopErrorHandler=lambda: handlers.pop())
    monkeypatch.setitem(sys.modules, "osgeo", SimpleNamespace(gdal=gdal))
    where = ["/vsimem/holes.gpkg", "troncon", 0]
    monkeypatch.setattr(counts, "source_parts", lambda source: tuple(where))
    counts.APPROX_FROM = 1000

    def said(count=1502, **edits):
        return counts.exact_feature_count(_layer("/vsimem/holes.gpkg", count, **edits))
    assert said(modified=True, told=1500) == 1501 and said() == 1499 and asked == ["troncon"] * 2
    where[1:] = "", 2
    assert said() == 1499 and asked[-1] == 2, "the layer QGIS opens"
    where[1:] = "other", 0
    assert said() is None
    where[1:], held["count"] = ("troncon", 0), None
    assert said() is None and said(modified=True, told=1500) is None and handlers == []


def test_the_table_of_counts_of_gdal_is_trusted(tmp_path):
    path = str(tmp_path / "contents.gpkg")
    _gpkg(path, 1200, contents=True)  # a row of counts for the table
    counts.APPROX_FROM = 1000
    assert counts.exact_feature_count(_layer(path, 1234)) == 1234  # what QGIS read from it


def test_no_number_when_the_budget_is_spent_or_the_file_cannot_be_read(tmp_path, monkeypatch):
    path = str(tmp_path / "holes.gpkg")
    _gpkg(path, 1500, holes=[7])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    monkeypatch.setattr(counts, "TABLE_BUDGET", 0)
    assert counts.exact_feature_count(_layer(path, 1500)) is None
    assert not counts._CACHE  # nothing was tried: nothing is remembered
    gone = str(tmp_path / "gone.gpkg")
    assert counts._count_rows(gone, "troncon", 0, 1.0) is None
    assert counts._count_rows(path, "nope", 0, 1.0) is None


def test_the_statement_is_interrupted_once_the_budget_is_spent(tmp_path, monkeypatch):
    """COUNT(*) cannot be cut by a progress handler: the connection is interrupted from a timer, and no number
    comes of it."""
    path = str(tmp_path / "holes.gpkg")
    _gpkg(path, 1500, holes=[7])
    seen = []

    class Slow:
        """A connection whose first statement lasts longer than the budget; it ends when interrupted."""

        def __init__(self, database):
            self.database, self.interrupted = database, False

        def execute(self, *arguments):
            time.sleep(0.4)
            if self.interrupted:
                raise sqlite3.OperationalError("interrupted")
            return self.database.execute(*arguments)

        def interrupt(self):
            self.interrupted = True
            seen.append("interrupt")

        def close(self):
            self.database.close()

    real = sqlite3.connect
    monkeypatch.setattr(counts.sqlite3, "connect", lambda *a, **k: Slow(real(*a, **k)))
    assert counts._count_rows(path, "troncon", 0, 0.05) is None and seen == ["interrupt"]


class _Cut:
    """A connection whose statements end 'interrupted' at once, counting how many times the file was opened."""

    opened = 0

    def __init__(self, real):
        type(self).opened += 1
        self.real = real

    def execute(self, *arguments):
        raise sqlite3.OperationalError("interrupted")

    def interrupt(self):
        pass

    def close(self):
        self.real.close()


def test_a_count_cut_by_the_budget_is_not_tried_again_until_the_file_changes(tmp_path, monkeypatch):
    path = str(tmp_path / "cold.gpkg")
    _gpkg(path, 1500, holes=[7])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    _Cut.opened = 0
    real = sqlite3.connect
    monkeypatch.setattr(counts.sqlite3, "connect", lambda *a, **k: _Cut(real(*a, **k)))
    layer = _layer(path, 1500)
    assert counts.exact_feature_count(layer) is None and counts.exact_feature_count(layer) is None
    assert _Cut.opened == 1  # the file is opened once, not at every call
    # Tried once more a while later (a disk cold at the first count), then no more
    now = [counts._clock() + counts.RETRY_AFTER]
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    assert counts.exact_feature_count(layer) is None and _Cut.opened == 2
    now[0] += 10 * counts.RETRY_AFTER
    assert counts.exact_feature_count(layer) is None and _Cut.opened == 2
    # The file changes: counted again (here with a connection that answers).
    monkeypatch.setattr(counts.sqlite3, "connect", real)
    database = sqlite3.connect(path)
    database.execute("DELETE FROM troncon WHERE fid = 8")
    database.commit()
    database.close()
    assert counts.exact_feature_count(_layer(path, 1500)) == 1498


def test_a_whole_table_has_a_budget_of_its_own_and_tells_how_long_it_took(tmp_path, monkeypatch):
    path = str(tmp_path / "holes.gpkg")
    _gpkg(path, 1500, holes=[7])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    seen = []
    real = counts._count_rows
    monkeypatch.setattr(counts, "_count_rows", lambda *arguments: seen.append(arguments[3]) or real(*arguments))
    before = counts.table_seconds()
    # The budget of the caller is nearly spent: the table is counted all the same, with the budget of tables.
    assert counts.exact_feature_count(_layer(path, 1500), budget=0.001) == 1499
    assert seen == [counts.TABLE_BUDGET] and counts.table_seconds() > before


def test_the_row_of_counts_of_gdal_is_kept_for_the_file_as_it_is(tmp_path, monkeypatch):
    """A table with its row in ``gpkg_ogr_contents``: the file is opened once to see it, not at each call (the panels
    ask twice a second, review of 23/12/2026)."""
    path = str(tmp_path / "contents.gpkg")
    _gpkg(path, 1200, contents=True)
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    opened = []
    real = sqlite3.connect
    monkeypatch.setattr(counts.sqlite3, "connect", lambda *a, **k: opened.append(1) or real(*a, **k))
    assert [counts.exact_feature_count(_layer(path, 1234)) for _call in range(3)] == [1234] * 3
    assert len(opened) == 1


def test_a_path_the_system_refuses_gives_no_number(tmp_path, monkeypatch):
    path = str(tmp_path / "refused.gpkg")
    _gpkg(path, 1500, holes=[7])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    monkeypatch.setattr(counts, "pathname2url", lambda path: (_ for _ in ()).throw(OSError("Bad path")))
    assert counts.exact_feature_count(_layer(path, 1500)) is None


def test_a_count_that_failed_on_a_cold_disk_is_told_once_tried_again(tmp_path, monkeypatch):
    """The first count of a table cut by its budget (a cold disk) left the layer without a number for the whole session,
    out of the band and the map of the panels (review of #180): tried again ``RETRY_AFTER`` seconds later, it is told,
    and nothing is tried before."""
    path = str(tmp_path / "cold.gpkg")
    _gpkg(path, 1500, holes=[7])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    _Cut.opened = 0
    real = sqlite3.connect
    monkeypatch.setattr(counts.sqlite3, "connect", lambda *a, **k: _Cut(real(*a, **k)))
    layer = _layer(path, 1500)
    now = [1000.0]
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    assert counts.exact_feature_count(layer) is None
    monkeypatch.setattr(counts.sqlite3, "connect", real)  # warm now
    now[0] += counts.RETRY_AFTER - 1
    assert counts.exact_feature_count(layer) is None  # not yet
    now[0] += 1
    assert counts.exact_feature_count(layer) == 1499
    assert counts.exact_feature_count(layer) == 1499  # kept


def _rewrite(path, fid):
    """QGIS writes the file (a filter set, a feature deleted): another state of it."""
    with sqlite3.connect(path) as database:
        database.execute("DELETE FROM troncon WHERE fid = ?", (fid,))


def test_a_table_a_second_try_could_not_count_gets_one_try_in_the_next_states_of_its_file(tmp_path, monkeypatch):
    """Too big for the budget even on a warm disk: the next states of its file (QGIS writes it when a filter is set)
    try it once, not twice (review of the retry); counted again some day, it gets its second try back."""
    path = str(tmp_path / "big.gpkg")
    _gpkg(path, 1500, holes=[7])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    _Cut.opened = 0
    real = sqlite3.connect
    # The counts are cut (they open the file read only, by an URI); the writes of QGIS are not
    monkeypatch.setattr(counts.sqlite3, "connect", lambda *a, **k: _Cut(real(*a, **k)) if a and a[0].startswith(
        "file:") else real(*a, **k))
    now = [1000.0]
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    assert counts.exact_feature_count(_layer(path, 1500)) is None
    now[0] += counts.RETRY_AFTER
    assert counts.exact_feature_count(_layer(path, 1500)) is None and _Cut.opened == 2
    _rewrite(path, 8)
    assert counts.exact_feature_count(_layer(path, 1500)) is None and _Cut.opened == 2, "no sooner than a minute later"
    now[0] += counts.RETRY_AFTER
    assert counts.exact_feature_count(_layer(path, 1500)) is None and _Cut.opened == 3
    now[0] += counts.RETRY_AFTER
    assert counts.exact_feature_count(_layer(path, 1500)) is None and _Cut.opened == 3
    monkeypatch.setattr(counts.sqlite3, "connect", real)  # counted at last
    _rewrite(path, 9)
    assert counts.exact_feature_count(_layer(path, 1500)) == 1497
    assert (path, "troncon", 0) not in counts._FAILED


def _cold(monkeypatch, answers):
    """The counts of whole tables answer ``answers`` in turn, None for one cut by its budget; ``[now]`` and the calls."""
    now, calls = [1000.0], []
    monkeypatch.setattr(counts, "_count_rows", lambda *arguments: calls.append(arguments) or answers.pop(0))
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    counts._FAILED.clear()
    return now, calls


def test_a_failure_is_not_forgotten_when_the_filters_of_the_layers_fill_the_cache(tmp_path, monkeypatch):
    """The counts of filters, 64 of them, dropped the failure of a table: tried again at once, then once more a minute
    later, though its second try had failed (review of #185)."""
    path = str(tmp_path / "big.gpkg")
    _gpkg(path, 1500)
    now, calls = _cold(monkeypatch, [None, None])

    def others_are_counted():
        for index in range(counts.CACHE_SIZE + 1):
            counts._CACHE[("other.gpkg", (), "t", 0, f"n = {index}")] = index
            while len(counts._CACHE) > counts.CACHE_SIZE:
                counts._CACHE.popitem(last=False)
    assert counts.exact_feature_count(_layer(path, 1500)) is None
    others_are_counted()
    assert counts.exact_feature_count(_layer(path, 1500)) is None and len(calls) == 1
    now[0] += counts.RETRY_AFTER
    assert counts.exact_feature_count(_layer(path, 1500)) is None and len(calls) == 2
    others_are_counted()
    now[0] += counts.RETRY_AFTER
    assert counts.exact_feature_count(_layer(path, 1500)) is None and len(calls) == 2


def test_the_failures_kept_are_bounded_the_last_ones(tmp_path, monkeypatch):
    path = str(tmp_path / "big.gpkg")
    _gpkg(path, 1500)
    now, _calls = _cold(monkeypatch, [None, None])
    counts.exact_feature_count(_layer(path, 1500))
    for index in range(counts.CACHE_SIZE - 1):
        counts._FAILED[(f"{index}.gpkg", "t", 0)] = counts._Failed(("k",))
    monkeypatch.setattr(counts, "FAILED_KEPT", counts.CACHE_SIZE)
    now[0] += counts.RETRY_AFTER
    counts.exact_feature_count(_layer(path, 1500))  # its last failure is the last of all
    monkeypatch.setattr(counts, "_count_rows", lambda *arguments: None)
    other = str(tmp_path / "other.gpkg")
    _gpkg(other, 1500)
    assert counts.exact_feature_count(_layer(other, 1500)) is None
    assert len(counts._FAILED) == counts.FAILED_KEPT and ("0.gpkg", "t", 0) not in counts._FAILED
    assert (path, "troncon", 0) in counts._FAILED and (other, "troncon", 0) in counts._FAILED


def test_the_first_other_state_of_a_file_is_tried_at_once_not_the_next_ones(tmp_path, monkeypatch):
    """A filter set on a layer of the file writes it, its disk warm by then: tried at once. Failed again within the
    minute, on the same cold disk maybe, it still has the try of a minute later; each state has one, until the table is
    found too long."""
    path = str(tmp_path / "cold.gpkg")
    _gpkg(path, 1500)
    now, calls = _cold(monkeypatch, [None] * 20)
    fids = iter(range(1, 100))

    def tries(*steps):
        del calls[:]
        counts._FAILED.clear()
        made = []
        for wait, written in steps:
            if written:
                _rewrite(path, next(fids))
            now[0] += wait
            assert counts.exact_feature_count(_layer(path, 1500)) is None
            made.append(len(calls))
        return made
    minute = counts.RETRY_AFTER
    assert tries((0, False), (5, True), (5, True), (minute, False), (minute, False), (minute, False)) == [1, 2, 2, 3, 4, 4]
    assert tries((0, False), (60 * minute, True), (minute, False), (minute, False)) == [1, 2, 3, 3], "an hour later"
    assert tries((0, False), (minute, False), (minute, True), (minute, False)) == [1, 2, 3, 3], "too long: one a state"
    assert tries((0, False), (5, True), (minute - 1, False), (1, False), (minute, False)) == [1, 2, 2, 3, 3]


def test_a_try_can_be_left_for_a_later_call(tmp_path, monkeypatch):
    path = str(tmp_path / "cold.gpkg")
    _gpkg(path, 1500)
    now, calls = _cold(monkeypatch, [None, 1500])
    assert counts.exact_feature_count(_layer(path, 1500), again=False) is None and len(calls) == 1, "its first try"
    now[0] += counts.RETRY_AFTER
    assert counts.exact_feature_count(_layer(path, 1500), again=False) is None and len(calls) == 1
    assert counts.exact_feature_count(_layer(path, 1500)) == 1500 and len(calls) == 2
    assert counts.exact_feature_count(_layer(path, 1500), again=False) == 1500, "counted: said whatever is asked"


def test_the_table_of_a_filtered_layer_is_counted_in_its_file_which_is_left_as_it_is(tmp_path):
    """What the panels say « of » (``PanelCriteria._total``): the rows of the table, its filter aside; the number of
    GDAL when it holds a large one, not a small one, that a COUNT(*) tells as fast."""
    counts.APPROX_FROM = 1000
    for name, rows, contents, wanted in (("plain", 1500, False, 1499), ("small", 30, False, 29), ("held", 1500, True, 1500),
                                         ("held_small", 30, True, 29)):
        path = str(tmp_path / f"{name}.gpkg")
        _gpkg(path, rows, holes=[7], contents=contents)
        layer = _layer(path, 5)
        layer.subsetString = lambda: "nom = 'x'"
        layer.source = lambda path=path: f"{path}|layername=troncon|subset=nom = 'x'"
        before = (pathlib.Path(path).read_bytes(), pathlib.Path(path).stat().st_mtime_ns)
        where = counts.table_of(layer)
        assert where == (path, "troncon", 0) and [counts.count_table(where) for _twice in range(2)] == [wanted] * 2
        assert (pathlib.Path(path).read_bytes(), pathlib.Path(path).stat().st_mtime_ns) == before


def test_a_table_locked_by_another_program_is_not_asked_at_each_call(tmp_path, monkeypatch):
    path = str(tmp_path / "locked.gpkg")
    _gpkg(path, 1500)
    now, opened, real = [1000.0], [], sqlite3.connect
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    writer = real(path, isolation_level=None)
    writer.execute("BEGIN EXCLUSIVE")
    monkeypatch.setattr(counts.sqlite3, "connect", lambda *a, **k: opened.append(1) or real(*a, **k))
    where = counts.table_of(_layer(path, 1500))
    assert [counts.count_table(where) for _call in range(5)] == [None] * 5 and len(opened) == 1
    writer.execute("ROLLBACK")
    writer.close()
    now[0] += counts.RETRY_AFTER
    assert counts.count_table(where) == 1500 and len(opened) == 2


def test_a_layer_that_shows_no_whole_table_of_a_geopackage_has_none_to_count(tmp_path, monkeypatch):
    far = SimpleNamespace(providerType=lambda: "WFS", source=lambda: "url='https://x'")
    path = str(tmp_path / "mixed.gpkg")
    _gpkg(path, 10)
    mixed = _layer(path, 10)
    mixed.source = lambda: f"{path}|layername=troncon|geometrytype=Point"
    gone = SimpleNamespace(providerType=lambda: (_ for _ in ()).throw(RuntimeError("deleted")))
    assert [counts.table_of(layer) for layer in (far, mixed, gone)] == [None] * 3
    monkeypatch.setattr(counts, "source_parts", lambda source: ("/vsimem/a.gpkg", "troncon", 0))
    assert counts.table_of(_layer("/vsimem/a.gpkg", 10)) is None


def test_a_table_cut_by_its_budget_says_the_number_gdal_holds(tmp_path, monkeypatch):
    """Under ``APPROX_FROM`` the table is counted; cut on a cold disk, it said nothing though GDAL holds its number
    (second review of the follow-ups of #185: 95 000 rows, 0.44 s). Not for a layer without a filter, of which QGIS says
    more than that number: one of them is wrong."""
    path = str(tmp_path / "held.gpkg")
    _gpkg(path, 900, contents=True)
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()

    class CutAfterTheNumber:
        def __init__(self, database):
            self.database = database

        def execute(self, statement, *arguments):
            if "COUNT(*)" in statement:
                raise sqlite3.OperationalError("interrupted")
            return self.database.execute(statement, *arguments)

        def interrupt(self):
            pass

        def close(self):
            self.database.close()
    real = sqlite3.connect
    monkeypatch.setattr(counts.sqlite3, "connect", lambda *a, **k: CutAfterTheNumber(real(*a, **k)))
    assert counts.count_table((path, "troncon", 0)) == 900 and (path, "troncon", 0) not in counts._FAILED
    assert counts.exact_feature_count(_layer(path, 1500)) is None


def test_a_table_whose_name_cannot_be_read_is_a_count_that_failed(tmp_path, monkeypatch):
    """A layer opened by its path alone, that GDAL does not open: the file was opened again at each call."""
    path = str(tmp_path / "odd.gpkg")
    _gpkg(path, 1500)
    now, asked = [1000.0], []
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    monkeypatch.setattr(counts, "_table_name", lambda *arguments: asked.append(arguments) or "")
    counts._FAILED.clear()
    for _call in range(5):
        assert counts.count_table((path, "", 0)) is None
    assert len(asked) == 1
    now[0] += counts.RETRY_AFTER
    assert counts.count_table((path, "", 0)) is None and len(asked) == 2


def test_a_file_left_with_a_write_ahead_log_is_counted_once(tmp_path, monkeypatch):
    """Reading it makes an empty log beside it: another state of the file, whose count was made again."""
    path = str(tmp_path / "wal.gpkg")
    _gpkg(path, 1500)
    with counts.closing(sqlite3.connect(path)) as database:
        assert database.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    calls, real = [], counts._count_rows
    monkeypatch.setattr(counts, "_count_rows", lambda *arguments: calls.append(1) or real(*arguments))
    where = (path, "troncon", 0)
    assert [counts.count_table(where) for _call in range(3)] == [1500] * 3 and len(calls) == 1
    with counts.closing(sqlite3.connect(path)) as database:  # another program writes, its log not in the file yet
        database.execute("DELETE FROM troncon WHERE fid = 9")
        database.commit()
        assert pathlib.Path(path + "-wal").stat().st_size and counts.count_table(where) == 1499


def _view(path, sql):
    """A table of 40 rows and the view ``v`` of it, which may call a function that sqlite3 has not (GDAL gives it)."""
    with counts.closing(sqlite3.connect(path)) as database:
        database.execute("CREATE TABLE troncon (fid INTEGER PRIMARY KEY, geom BLOB, n INTEGER)")
        database.executemany("INSERT INTO troncon VALUES (?, x'00', ?)", [(fid, fid % 7) for fid in range(1, 41)])
        database.execute(f"CREATE VIEW v AS {sql}")
        database.commit()
    counts._CACHE.clear()
    counts._FAILED.clear()
    return counts.count_table((path, "v", 0))


@pytest.mark.parametrize("sql, count", [
    ("SELECT fid, geom, ST_Area(geom) AS area FROM troncon", 40),
    ("SELECT fid, st_length(geom) AS l, ST_AREA(geom) AS a FROM troncon WHERE n = 1", 6),
    ("SELECT a.fid, ST_Area(a.geom) AS area FROM troncon a JOIN troncon b ON b.fid = a.fid + 30", 10),
    ("SELECT fid, geom FROM troncon WHERE ST_Area(geom) > 0", None),  # its rows depend on it
    ("SELECT DISTINCT ST_Area(geom) AS area FROM troncon", None),
    ("SELECT 1 AS fid, ST_Union(geom) AS geom FROM troncon", None),  # one row: 40 if the function were a plain one
    ("SELECT 1 AS fid, max(ST_Area(geom)) AS area FROM troncon", None),
    ("SELECT fid, unheard_of(geom) AS x FROM troncon", None),
])
def test_a_view_that_calls_a_function_of_gdal_is_counted_or_has_no_number(tmp_path, sql, count):
    """sqlite3 refused such a view for a column the count does not read: the total of a layer of it met under its filter
    was not said any more (review of #218)."""
    assert _view(str(tmp_path / "views.gpkg"), sql) == count


def test_an_interruption_that_came_between_two_statements_still_stops_the_count(tmp_path, monkeypatch):
    """SQLite forgets it when no statement runs: a view refused once, its function given, was counted without a limit
    (review of the follow-ups of #218: 10.9 s for a budget of 0.25)."""
    late = [1000.0]
    monkeypatch.setattr(counts, "_clock", lambda: late[0])
    monkeypatch.setattr(counts, "_not_here", None)

    class Refused:
        asked = 0

        def execute(self, _query):
            Refused.asked += 1
            late[0] += counts.TABLE_BUDGET
            raise sqlite3.OperationalError("no such function: ST_Area")

        def create_function(self, *_arguments):
            pass
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        counts._count_of(Refused(), "v", 1000.0 + counts.TABLE_BUDGET)
    assert Refused.asked == 1


def test_more_tables_that_fail_than_the_counts_kept_are_not_read_again_and_again(tmp_path, monkeypatch):
    """With 65 of them each failure dropped another one from the 64 places, and all were read at each look."""
    now, calls = _cold(monkeypatch, [None] * 1000)
    paths = [str(tmp_path / f"{index}.gpkg") for index in range(counts.CACHE_SIZE + 6)]
    for path in paths:
        pathlib.Path(path).write_bytes(b"")
    for _look in range(5):
        for path in paths:
            assert counts.count_table((path, "t", 0), counts.may_try()) is None
        now[0] += 1
    assert len(calls) == len(paths)


def test_the_tries_of_tables_that_failed_stop_at_their_budget_in_each_second(tmp_path, monkeypatch):
    """Theirs only: two tables of a file written all the time, counted at each turn, left none to a third (review of the
    follow-ups of #218)."""
    now, _calls = _cold(monkeypatch, [])
    took, answers = counts.TABLE_BUDGET / 2, []

    def count_rows(*_arguments):
        now[0] += took
        return answers.pop(0)
    monkeypatch.setattr(counts, "_count_rows", count_rows)
    monkeypatch.setattr(counts, "_tries", (float("-inf"), 0.0))
    tables = []
    for name in ("a", "b", "c", "d", "e"):
        (tmp_path / f"{name}.gpkg").write_bytes(b"")
        tables.append((str(tmp_path / f"{name}.gpkg"), "t", 0))
    answers[:] = [None] * 3
    assert [counts.count_table(table) for table in tables[:3]] == [None] * 3 and counts.may_try(), "the first counts"
    now[0] += counts.RETRY_AFTER
    answers[:] = [7, 8, 1, 2, 3]
    assert counts.may_try()
    assert [counts.count_table(table, counts.may_try()) for table in (*tables[3:], *tables[:3])] == [7, 8, 1, 2, None]
    assert not counts.may_try()
    now[0] += counts.TRIES_EVERY
    assert counts.may_try() and counts.count_table(tables[2], counts.may_try()) == 3


def test_only_a_whole_table_of_a_geopackage_says_itself_when_it_is_tried_again(tmp_path):
    (tmp_path / "a.gpkg").write_bytes(b"")
    layer = _layer(str(tmp_path / "a.gpkg"), 1500)
    assert counts.counts_table(layer)
    layer.subsetString = lambda: "nom = 'x'"
    assert not counts.counts_table(layer)
    assert not counts.counts_table(_layer("/vsimem/a.gpkg", 1500))
    layer = _layer(str(tmp_path / "a.gpkg"), 1500)
    layer.providerType = lambda: "postgres"
    assert not counts.counts_table(layer)


def test_the_state_of_a_file_is_asked_once_in_a_look_and_again_after_it(tmp_path):
    """Whatever ends the look, one within another, and not for another thread, which would read a state of before."""
    import threading
    path = tmp_path / "a.gpkg"
    path.write_bytes(b"")
    states = [counts._file_times(str(path))]

    def written_and_asked(size):
        path.write_bytes(b"x" * size)
        return counts._file_times(str(path))
    with pytest.raises(KeyError), counts.one_look():
        assert counts._file_times(str(path)) == states[0]
        with counts.one_look():
            assert written_and_asked(1) == states[0]
        assert written_and_asked(2) == states[0]
        other = []
        thread = threading.Thread(target=lambda: other.append(counts._file_times(str(path))))
        thread.start()
        thread.join()
        assert other[0] != states[0]
        raise KeyError
    assert counts._file_times(str(path)) == other[0]


def test_what_is_no_file_has_no_state(tmp_path):
    assert counts._file_times(str(tmp_path)) is None  # a folder
    assert counts._file_times(str(tmp_path / "none.gpkg")) is None
    assert counts._file_times("a\0b.gpkg") is None and counts._file_times("") is None
    assert counts.source_parts(f"{tmp_path}|layername=t")[0] is None
