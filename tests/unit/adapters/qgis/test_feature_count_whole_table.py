# -*- coding: utf-8 -*-
"""2026-11-18: a GeoPackage table of 100 000 rows or more without ``gpkg_ogr_contents`` is counted, not told as
``MAX(fid) - MIN(fid) + 1`` (``adapters/qgis/feature_count.py``: "exact, or not told")."""
import importlib.util
import pathlib
import sqlite3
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


def test_a_virtual_file_being_edited_adds_its_edits_to_what_gdal_reads_of_it(monkeypatch):
    monkeypatch.setattr(counts, "source_parts", lambda source: ("/vsimem/holes.gpkg", "troncon", 0))
    monkeypatch.setattr(counts, "_read_count", lambda *args: 1499)
    counts.APPROX_FROM = 1000
    assert counts.exact_feature_count(_layer("/vsimem/holes.gpkg", 1502, modified=True, told=1500)) == 1501
    monkeypatch.setattr(counts, "_read_count", lambda *args: None)
    assert counts.exact_feature_count(_layer("/vsimem/holes.gpkg", 1502, modified=True, told=1500)) is None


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
    counts._SLOW.clear()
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
    assert counts.exact_feature_count(_layer(path, 1500)) is None and _Cut.opened == 3
    now[0] += counts.RETRY_AFTER
    assert counts.exact_feature_count(_layer(path, 1500)) is None and _Cut.opened == 3
    monkeypatch.setattr(counts.sqlite3, "connect", real)  # counted at last
    _rewrite(path, 9)
    assert counts.exact_feature_count(_layer(path, 1500)) == 1497 and not counts._SLOW


def test_a_second_try_that_could_not_be_made_is_spent_all_the_same(tmp_path, monkeypatch):
    """The table no longer read at the second try (``_NOT_TRIED``): not tried again at each call from then on."""
    path = str(tmp_path / "odd.gpkg")
    _gpkg(path, 1500)
    counts.APPROX_FROM = 1000
    counts._CACHE.clear()
    counts._SLOW.clear()
    answers, calls, now = [None, counts._NOT_TRIED], [], [1000.0]
    monkeypatch.setattr(counts, "_count_rows", lambda *a: calls.append(a) or answers.pop(0))
    monkeypatch.setattr(counts, "_clock", lambda: now[0])
    layer = _layer(path, 1500)
    assert counts.exact_feature_count(layer) is None
    now[0] += counts.RETRY_AFTER
    assert counts.exact_feature_count(layer) is None and len(calls) == 2
    now[0] += 10 * counts.RETRY_AFTER
    assert counts.exact_feature_count(layer) is None and len(calls) == 2
