# -*- coding: utf-8 -*-
"""2026-12-23: the filter history binds every value, it never writes one in its SQL.

The id of a layer is whatever its project file says: QGIS reads it from the .qgs, FilterMate did not make it.
The six queries of the repository wrote it between two quotes. An id with a quote broke the history of the
layer (no entry kept, Unfilter went nowhere); an id written for it ran as SQL on the database of FilterMate.

The real module, loaded by its path, on a real sqlite file with the table and the index of ``database_manager``.
That index is why no row was needed: SQLite works out the key it will look up before it looks, on an empty table too.
"""
import importlib.util
import pathlib
import sqlite3

import pytest

pytestmark = pytest.mark.unit

_PATH = pathlib.Path(__file__).resolve().parents[3] / "adapters" / "repositories" / "history_repository.py"

# An id as a project file can carry it: the quote closes the text, the call would run, the rest opens a text again.
CALLING_ID = "x'||fm_probe('called')||'"
EVERY_ROW_ID = "x' OR '1'='1"


@pytest.fixture(scope="module")
def module():
    spec = importlib.util.spec_from_file_location("fm_history_repository_bound_test", _PATH)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.fixture
def calls():
    """What ``fm_probe`` was called with: nothing, as long as no id runs as SQL."""
    return []


@pytest.fixture
def conn(tmp_path, calls):
    connection = sqlite3.connect(str(tmp_path / "filterMate_db.sqlite"))
    connection.execute("""CREATE TABLE fm_subset_history (
        id VARYING CHARACTER(255) NOT NULL PRIMARY KEY, _updated_at DATETIME NOT NULL,
        fk_project VARYING CHARACTER(255) NOT NULL, layer_id VARYING CHARACTER(255) NOT NULL,
        layer_source_id VARYING CHARACTER(255) NOT NULL, seq_order INTEGER NOT NULL,
        subset_string TEXT NOT NULL)""")
    connection.execute("CREATE INDEX idx_subset_history_by_project ON fm_subset_history(fk_project, layer_id)")
    connection.executemany(
        "INSERT INTO fm_subset_history VALUES (?, datetime(), ?, ?, ?, ?, ?)",
        [("a1", "p", "cables", "zones", 1, '"id" > 1'), ("a2", "p", "cables", "zones", 2, '"id" > 2'),
         ("b1", "p", "conduits", "zones", 1, '"id" > 5'), ("c1", "other", "cables", "zones", 1, "x")])
    connection.commit()
    connection.create_function("fm_probe", 1, lambda value: calls.append(value) or "")
    yield connection
    connection.close()


def _ids(conn):
    return [row[0] for row in conn.execute("SELECT id FROM fm_subset_history ORDER BY id")]


def test_the_history_of_a_layer_whose_id_holds_a_quote_is_kept_and_read_back(module, conn):
    repo = module.HistoryRepository(conn)
    layer_id = "Parcelles d'Arles_3f2a"
    entry_id = repo.insert("p", layer_id, "\"nom\" = 'L''Isle'", seq_order=1, source_layer_id="zone d'étude")
    assert entry_id  # it was None: the quote ended the text of the id, the INSERT did not parse
    last = repo.get_last_entry("p", layer_id)
    assert (last.id, last.layer_id, last.source_layer_id, last.seq_order) == (entry_id, layer_id, "zone d'étude", 1)
    assert last.subset_string == "\"nom\" = 'L''Isle'"  # the filter as it was given, its doubled quote too
    assert repo.get_entry_count("p", layer_id) == 1
    assert [entry.id for entry in repo.get_history("p", layer_id)] == [entry_id]
    assert repo.get_last_subset_info("p", layer_id) == (entry_id, 1, "\"nom\" = 'L''Isle'")
    assert repo.delete_entry("p", layer_id, entry_id) is True
    assert repo.get_entry_count("p", layer_id) == 0


def test_an_id_written_to_match_every_row_matches_none(module, conn):
    repo = module.HistoryRepository(conn)
    assert repo.delete_for_layer("p", EVERY_ROW_ID) == 0  # it emptied the history of the project
    assert repo.delete_entry("p", EVERY_ROW_ID, "a1") is False
    assert repo.get_entry_count("p", EVERY_ROW_ID) == 0  # it counted the 3 rows of the project
    assert repo.get_last_entry("p", EVERY_ROW_ID) is None
    assert repo.get_history("p", EVERY_ROW_ID) == []
    assert repo.delete_for_layer(EVERY_ROW_ID, "cables") == 0  # the id of the project is bound too
    assert _ids(conn) == ["a1", "a2", "b1", "c1"]


def test_no_query_runs_what_an_id_carries(module, conn, calls):
    repo = module.HistoryRepository(conn)
    entry_id = repo.insert("p", CALLING_ID, '"id" > 0', seq_order=1, source_layer_id=CALLING_ID)
    repo.insert(CALLING_ID, "cables", '"id" > 0', seq_order=3)
    repo.get_last_entry("p", CALLING_ID)
    repo.get_last_subset_info("p", CALLING_ID)
    repo.get_history("p", CALLING_ID)
    repo.get_entry_count("p", CALLING_ID)
    repo.delete_entry("p", CALLING_ID, CALLING_ID)
    repo.delete_for_layer(CALLING_ID, CALLING_ID)
    assert calls == []  # each of them called fm_probe
    row = conn.execute("SELECT layer_id, layer_source_id FROM fm_subset_history WHERE id = ?", (entry_id,)).fetchone()
    assert row == (CALLING_ID, CALLING_ID)  # kept as the text it is
    assert repo.delete_for_layer("p", CALLING_ID) == 1


def test_reset_on_an_empty_history_runs_nothing_either(module, conn, calls):
    # The project just received, nothing filtered: no row at all. With the index, the id was worked out all the same.
    conn.execute("DELETE FROM fm_subset_history")
    conn.commit()
    repo = module.HistoryRepository(conn)
    assert repo.delete_for_layer("p", CALLING_ID) == 0
    assert repo.get_entry_count("p", CALLING_ID) == 0
    assert repo.get_last_entry("p", CALLING_ID) is None
    assert calls == []  # the DELETE of Reset called fm_probe, on a table with no row


def test_a_filter_text_is_stored_as_given_not_run(module, conn, calls):
    # Kept as it was (the quotes of a filter were doubled already): the same text comes back, bound or not.
    repo = module.HistoryRepository(conn)
    subset = "\"a\" = 'x'); SELECT fm_probe('called'); --"
    entry_id = repo.insert("p", "cables", subset, seq_order=3, source_layer_id="zones")
    assert calls == []
    assert repo.get_last_entry("p", "cables").subset_string == subset
    assert repo.get_last_entry("p", "cables").id == entry_id


def test_an_empty_filter_is_stored_as_an_empty_text(module, conn):
    repo = module.HistoryRepository(conn)
    repo.insert("p", "routes", None, seq_order=1)
    assert repo.get_last_entry("p", "routes").subset_string == ""  # the column is NOT NULL


def test_the_limit_of_a_history_is_a_number(module, conn):
    repo = module.HistoryRepository(conn)
    assert [entry.id for entry in repo.get_history("p", "cables", limit=1)] == ["a2"]
    assert [entry.id for entry in repo.get_history("p", "cables", limit="1")] == ["a2"]
    assert repo.get_history("p", "cables", limit="1 OFFSET 1") == []  # it gave a1: the text was part of the query
    assert _ids(conn) == ["a1", "a2", "b1", "c1"]


def test_the_placeholder_follows_the_driver(module, conn):
    psycopg2_connection = type("connection", (), {"__module__": "psycopg2.extensions"})()
    psycopg_connection = type("Connection", (), {"__module__": "psycopg.connection"})()
    assert module._mark(psycopg2_connection) == "%s"
    assert module._mark(psycopg_connection) == "%s"
    assert module._mark(conn) == "?"


def test_the_source_writes_no_value_between_quotes():
    source = _PATH.read_text(encoding="utf-8")
    assert "'{" not in source and "{seq_order}" not in source and "{limit}" not in source
