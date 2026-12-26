# -*- coding: utf-8 -*-
"""The agent tells how many features a filtered GeoPackage keeps, in a real (headless) QGIS. Run inside a qgis/qgis
image:

    docker run --rm --init -e DBUS_SESSION_BUS_ADDRESS=disabled: -v "$PWD":/src:ro qgis/qgis:stable \\
        python3 /src/tests/qgis_headless/check_gpkg_feature_count.py

2026-11-14: ``featureCount()`` of the commune layer of the BD TOPO (a GeoPackage without ``gpkg_ogr_contents``)
answered 930 under ``"population" > 20000``, which keeps 7, and the agent showed "930 / 930". QGIS counts such a
table without its filter, and from QGIS 3.26 any GeoPackage table of 100 000 features or more
(``QgsOgrLayer::GetApproxFeatureCount``). The files are built here to reproduce both. With FM_BDTOPO (the path of a
BD TOPO GeoPackage in the container), its commune and batiment layers are checked too.

Prints one PASS / FAIL line per check, INFO lines for what QGIS itself counts; exits with 1 when one failed.
"""
import json
import os
import shutil
import sys
import tempfile
import time
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from osgeo import gdal, ogr, osr  # noqa: E402
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer  # noqa: E402

gdal.UseExceptions()
RESULTS = []


def check(label, condition, detail=""):
    RESULTS.append(bool(condition))
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" -- {detail}" if not condition else ""))


def make_gpkg(path, table, count, contents=True, delete=None):
    """``count`` points, ``population`` = fid * 100, ``usage`` 'Industriel' one fid in 100 and ``nom`` École, école,
    ECOLE or Ecole; written by GDAL, without ``gpkg_ogr_contents`` when ``contents`` is False (the BD TOPO has
    none)."""
    options = [] if contents else ["ADD_GPKG_OGR_CONTENTS=NO"]
    dataset = ogr.GetDriverByName("GPKG").CreateDataSource(path, options=options)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(2154)
    layer = dataset.CreateLayer(table, srs, ogr.wkbPoint)
    layer.CreateField(ogr.FieldDefn("population", ogr.OFTInteger))
    layer.CreateField(ogr.FieldDefn("usage", ogr.OFTString))
    layer.CreateField(ogr.FieldDefn("nom", ogr.OFTString))
    layer.StartTransaction()
    definition = layer.GetLayerDefn()
    for fid in range(1, count + 1):
        feature = ogr.Feature(definition)
        feature.SetField("population", fid * 100)
        feature.SetField("usage", "Industriel" if fid % 100 == 0 else "Résidentiel")
        feature.SetField("nom", ("École", "école", "ECOLE", "Ecole")[fid % 4])
        feature.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT ({600000 + fid % 1000} {6200000 + fid // 1000})"))
        layer.CreateFeature(feature)
    layer.CommitTransaction()
    if delete:
        dataset.ExecuteSQL(f'DELETE FROM "{table}" WHERE {delete}')
    dataset = None
    return f"{path}|layername={table}"


def band(work, add):
    """What the band of the panels says of a filtered GeoPackage it reads late (``PanelCriteria._left``), and of a
    GeoPackage of ``/vsimem/``: how often each is read (follow-ups of #187)."""
    from filter_mate.adapters.qgis import feature_count
    from filter_mate.ui.controllers import panel_criteria, target_counts
    if not hasattr(panel_criteria, "LATE_SHARE"):
        return
    path = os.path.join(work, "band.gpkg")
    roads = add(make_gpkg(path, "troncon", 5000), "band roads")
    dataset = ogr.Open(path, 1)
    dataset.ExecuteSQL('CREATE TABLE copy_of AS SELECT * FROM "troncon"')
    dataset = None
    other = add(f"{path}|layername=copy_of", "band other")
    reads, clock = [], [1000.0]
    read, in_memory, now = feature_count._read_count, feature_count._count_in_memory, panel_criteria._now

    def counted(*args):
        reads.append(args[0])
        clock[0] += 1.0  # late each time
        return read(*args[:4], 30.0)

    def rows(*args):
        reads.append(args[0])
        return in_memory(*args)
    feature_count._read_count, feature_count._count_in_memory = counted, rows
    panel_criteria._now = lambda: clock[0]
    told = panel_criteria.PanelCriteria(None)

    def said(layer):
        """What it says, twice the same, and the readings of the file that took."""
        before = len(reads)
        shown = [told._shows(layer)[0] for _turn in range(3)]
        return (shown[0] if len(set(shown)) == 1 else shown), len(reads) - before

    def state(layer):
        return feature_count.file_state(layer)
    try:
        roads.setSubsetString('"population" <= 5000')
        check("band: a layer read late says its count, read once", said(roads) == (50, 1), said(roads))
        was = state(roads)
        roads.startEditing()
        opened = state(roads) == was
        added = QgsFeature(roads.fields())
        added.setAttribute("population", 1)
        added.setGeometry(QgsGeometry.fromWkt("POINT (600001 6200000)"))
        roads.addFeature(added)
        editing, edited = said(roads), state(roads) == was
        roads.rollBack()
        back, left = said(roads), state(roads) == was
        print(f"INFO band: a filtered layer late, its file the same once edits begin: {opened}, with a feature added: "
              f"{edited}, taken back: {left}; readings {editing[1]} then {back[1]}")
        check("band: its edits added, then taken back", (editing[0], back[0]) == (51, 50), (editing, back))
        check("band: its file is the same meanwhile, and is not read again", opened and edited and left
              and (editing[1], back[1]) == (0, 0), (editing, back, opened, edited, left))
        roads.startEditing()
        added = QgsFeature(roads.fields())
        added.setAttribute("population", 2)
        added.setGeometry(QgsGeometry.fromWkt("POINT (600002 6200000)"))
        roads.addFeature(added)
        said(roads)
        saved = roads.commitChanges()
        check("band: once saved, its new count at once", saved and said(roads)[0] == 51, (saved, said(roads)))
        was = state(roads)
        other.setSubsetString('"population" <= 100')
        written = state(roads) != was
        print(f"INFO band: a filter set on another table of the file changes the file: {written}")
        if not written:  # by another program then
            dataset = ogr.Open(path, 1)
            dataset.ExecuteSQL('DELETE FROM "copy_of" WHERE fid > 4000')
            dataset = None
        meanwhile = said(roads)
        clock[0] += feature_count.RETRY_AFTER + panel_criteria.LATE_SHARE
        after = said(roads)
        check("band: its file written by another layer: no number, then its count again a while after",
              state(roads) != was and meanwhile == (-1, 0) and after == (51, 1), (meanwhile, after))
        # The layers to filter: the same file written again by another program, in the table of the layer this time
        target_counts.time = types.SimpleNamespace(monotonic=lambda: clock[0])
        to_filter = target_counts.ShownCounts()

        def number():
            before = len(reads)
            return [to_filter.of([roads])[roads.id()] for _look in range(3)], len(reads) - before
        first, own = number(), roads.featureCount()
        dataset = ogr.Open(path, 1)
        dataset.ExecuteSQL('DELETE FROM "troncon" WHERE fid = 1')
        dataset = None
        clock[0] += panel_criteria.LATE_SHARE
        again, kept = number(), sum(1 for _feature in roads.getFeatures())
        print(f"INFO layers to filter: QGIS featureCount() {own} then {roads.featureCount()}, reads {kept}")
        check("layers to filter: their file written by another program, its new count", first == ([51] * 3, 0)
              and again == ([50] * 3, 1) and kept == 50, (first, again, kept))
        check("band: has that count at once, its file not read again", said(roads) == (50, 0), said(roads))
        asked, real = [], feature_count.os.stat
        feature_count.os = types.SimpleNamespace(**{**vars(feature_count.os), "stat": lambda name: asked.append(name)
                                                    or real(name)})
        try:
            looked = [told_of.count for told_of in told.counted([roads, other])]
        finally:
            feature_count.os = os
        check("band: the state of a file asked once for its two layers", len(looked) == 2 and sorted(asked) == [
            path, path + "-wal"], (looked, asked))
        # A file of GDAL in memory, whose state is not told: 130 000 features, MAX(fid) - MIN(fid) + 1 = 150 000
        memory = add(make_gpkg("/vsimem/band.gpkg", "route", 150_000, contents=False,
                               delete="fid % 5 = 0 AND fid <= 100000"), "band memory")
        started = time.perf_counter()
        whole = said(memory)
        print(f"INFO band: 130 000 features of a file in memory counted in {time.perf_counter() - started:.3f} s")
        check("band: a large table in memory without gpkg_ogr_contents: its features, not the fids, read once",
              memory.featureCount() == 150_000 and whole == (130_000, 1), (memory.featureCount(), whole))

        def one_more(layer):
            new = QgsFeature(layer.fields())
            new.setAttribute("population", 1)
            new.setGeometry(QgsGeometry.fromWkt("POINT (600001 6200000)"))
            return layer.addFeature(new)
        memory.startEditing()
        check("band: one added to it: not counted again", one_more(memory) and said(memory) == (130_001, 0), said(memory))
        saved = memory.commitChanges()
        check("band: then saved", saved and said(memory) == (130_001, 1), (saved, said(memory)))
        memory.setSubsetString('"population" <= 5000')
        check("band: the same filtered, read once", said(memory) == (41, 1), said(memory))
        memory.startEditing()
        check("band: filtered, one added to it: not read again", one_more(memory) and said(memory) == (42, 0),
              said(memory))
        memory.rollBack()
        check("band: then taken back", said(memory) == (41, 1), said(memory))
        # The files GDAL writes there hold their count: the number of QGIS was right, it stays so
        usual = add(make_gpkg("/vsimem/usual.gpkg", "route", 110_000, delete="fid > 105000"), "band memory")
        check("band: a table in memory with gpkg_ogr_contents", said(usual) == (105_000, 1), said(usual))
    finally:
        feature_count._read_count, feature_count._count_in_memory, panel_criteria._now = read, in_memory, now
        target_counts.time = time
        QgsProject.instance().removeMapLayers([layer.id() for layer in QgsProject.instance().mapLayers().values()
                                               if layer.name() == "band memory"])
        gdal.Unlink("/vsimem/band.gpkg")
        gdal.Unlink("/vsimem/usual.gpkg")


def totals_of_views(work):
    """The totals of views that call functions GDAL adds to SQLite, met under their filter: what QGIS counts without it, or
    no number, never another one (follow-ups of #218). A view QGIS cannot read, GDAL having no such function, is said."""
    from filter_mate.adapters.qgis import feature_count
    path = os.path.join(work, "views.gpkg")
    make_gpkg(path, "troncon", 500)
    views = {"area": ("SELECT fid, geom, population, ST_Area(geom) AS area FROM troncon", 500),
             "place": ("SELECT fid, geom, population, ST_MinX(geom) AS x, ST_GeometryType(geom) AS t FROM troncon", 500),
             "some": ("SELECT fid, geom, population FROM troncon WHERE ST_MinX(geom) IS NOT NULL", None),
             "one": ("SELECT 1 AS fid, 100 AS population, ST_Union(geom) AS geom FROM troncon", None)}
    dataset = ogr.Open(path, 1)
    for name, (statement, _total) in views.items():
        for command in (f"CREATE VIEW {name} AS {statement}",
                        "INSERT INTO gpkg_contents (table_name, identifier, data_type, srs_id) "
                        f"SELECT '{name}', '{name}', data_type, srs_id FROM gpkg_contents WHERE table_name = 'troncon'",
                        "INSERT INTO gpkg_geometry_columns SELECT "
                        f"'{name}', column_name, geometry_type_name, srs_id, z, m FROM gpkg_geometry_columns"
                        " WHERE table_name = 'troncon'"):
            dataset.ExecuteSQL(command)
    del dataset
    for name, (_statement, total) in views.items():
        bare = QgsVectorLayer(f"{path}|layername={name}", name, "ogr")
        layer = QgsVectorLayer(f'{path}|layername={name}|subset="population" <= 5000', name, "ogr")
        whole = sum(1 for _feature in bare.getFeatures()) if bare.isValid() else None
        said = feature_count.count_table(feature_count.table_of(layer) or (path, name, 0))
        print(f"INFO the view {name}: QGIS opens it: {bare.isValid()}, reads {whole}, count_table says {said}")
        check(f"the total of the view {name}, met under its filter: {'500' if total else 'no number'}",
              said == total and (said is None or not whole or said == whole), (said, whole, layer.isValid()))


def deleted_not_given(work, told_and_shown, holes):
    """The features deleted in the edits that the file does not give under the filter (left by #190): hidden by the
    filter, or deleted from the file by another layer meanwhile. ``holes``, filtered, keeps « population » <= 5000."""
    kept = [feature.id() for feature in holes.getFeatures()]
    clean = told_and_shown()
    subset = holes.subsetString()
    holes.selectByIds(kept[:2])
    emptied = holes.setSubsetString("") and holes.setSubsetString(subset)
    print(f"INFO 2 features selected, then a filter set ({emptied}): {holes.selectedFeatureCount()} still selected")
    holes.selectByIds([kept[0], 900, 901])  # QGIS keeps the ids its filter hides
    picked = holes.selectedFeatureCount()
    holes.startEditing()
    done = holes.deleteSelectedFeatures()
    looks = [told_and_shown() for _look in range(2)]
    check("a selection made by ids, the filter hides 2 of 3, deleted: what QGIS shows", picked == 3 and not
          {900, 901, 902} & set(kept) and looks == [(clean[0] - 1,) * 2] * 2,
          (picked, done, clean, looks, holes.editBuffer().deletedFeatureIds()))
    holes.deleteFeature(902)
    looks = told_and_shown()
    check("a hidden feature deleted by its id: what QGIS shows", looks == (clean[0] - 1,) * 2, looks)
    started = time.perf_counter()
    holes.deleteFeatures(list(range(1000, 9000)))
    took = time.perf_counter() - started
    started = time.perf_counter()
    first = told_and_shown()[0]
    print(f"INFO 8 000 hidden ones deleted in {took:.3f} s, counted and shown in {time.perf_counter() - started:.3f} s")
    started = time.perf_counter()
    again = exact_feature_count_of(holes)
    print(f"INFO then counted again in {(time.perf_counter() - started) * 1000:.1f} ms")
    check("8 000 hidden features deleted at once: what QGIS shows", first == again == clean[0] - 1, (first, again))
    holes.rollBack()
    check("then taken back", told_and_shown() == clean, told_and_shown())
    # The same feature deleted here, not saved, and in the file by another layer
    holes.startEditing()
    holes.deleteFeature(kept[1])
    before = told_and_shown()
    other = QgsVectorLayer(holes.source().split("|subset=")[0], "other", "ogr")
    other.startEditing()
    other.deleteFeature(kept[1])
    saved = other.commitChanges()
    after = told_and_shown()
    check("a feature deleted here and by another layer in the file: taken off once", saved and before == after
          == (clean[0] - 1,) * 2, (saved, before, after))
    holes.rollBack()
    print(f"INFO taken back here, gone from the file: told and shown {told_and_shown()}")
    # A small table, which QGIS counts under its filter: with more hidden features deleted than kept, it says under 0.
    # Under a condition, and under the filters FilterMate writes, with a query in them (the r-tree, a long list of keys)
    path = make_gpkg(os.path.join(work, "small.gpkg"), "voie", 500)
    keys = ",".join(str(fid) for fid in range(1, 51))
    for name, subset in (
            ("a condition", '"population" <= 5000'), ("a comment after it", '"population" <= 5000 -- few'),
            ("a list of keys", f"\"fid\" IN (SELECT value FROM json_each('[{keys}]'))"),
            ("the r-tree", '"fid" IN (SELECT id FROM "rtree_voie_geom" WHERE maxx <= 600050)')):
        small = QgsVectorLayer(path, "small", "ogr")
        applied = small.setSubsetString(subset)
        small.startEditing()
        small.deleteFeatures(list(range(200, 300)))
        hidden = exact_feature_count_of(small), sum(1 for _feature in small.getFeatures())
        small.deleteFeature(3)
        both = exact_feature_count_of(small), sum(1 for _feature in small.getFeatures())
        check(f"100 hidden features deleted, then a shown one, under {name}: what QGIS shows",
              applied and hidden == (50, 50) and both == (49, 49), (applied, small.featureCount(), hidden, both))
        small.rollBack()


def exact_feature_count_of(layer):
    from filter_mate.adapters.qgis.feature_count import exact_feature_count
    return exact_feature_count(layer)


def main(work):
    from filter_mate.adapters.public_api import introspection
    from filter_mate.core.agent.messages import ToolCallPart
    from filter_mate.core.agent.tool_catalog import chat_tools
    from filter_mate.core.agent.tool_executor import ToolExecutor
    from filter_mate.filtermate_api.agent_tools import build_handlers
    from filter_mate.filtermate_api.accessors.qgis import QGISFilterMateAccessor

    project = QgsProject.instance()

    class PublicApi:  # the plugin applies a filter as setSubsetString does
        @staticmethod
        def apply_filter(layer_name, filter_expr, source_plugin):
            layer = project.mapLayer(layer_name) or (project.mapLayersByName(layer_name) or [None])[0]
            return layer is not None and layer.setSubsetString(filter_expr)

        @staticmethod
        def get_active_filters():
            return {layer.name(): layer.subsetString() for layer in project.mapLayers().values()
                    if isinstance(layer, QgsVectorLayer) and layer.subsetString()}

    executor = ToolExecutor(chat_tools(), build_handlers(QGISFilterMateAccessor(PublicApi(), None),
                                                         os.path.join(work, "exports")))

    def tool(name, **arguments):
        result = executor.execute(ToolCallPart("c", name, arguments))
        return result.is_error, (result.content if result.is_error else json.loads(result.content))

    def add(source, name):
        layer = QgsVectorLayer(source, name, "ogr")
        assert layer.isValid(), source
        project.addMapLayer(layer)
        return layer

    def listed(name):
        error, content = tool("list_layers")
        rows = [] if error else [row for row in content["layers"] if row["name"] == name]
        return rows[0]["feature_count"] if rows else None

    # --- a GeoPackage without gpkg_ogr_contents, below 100 000 features (the communes of the BD TOPO)
    commune = add(make_gpkg(os.path.join(work, "no_contents.gpkg"), "commune", 930, contents=False), "commune")
    error, answer = tool("apply_filter", layer_name="commune", expression='"population" > 92300')
    print(f"INFO no gpkg_ogr_contents, 930 features, 7 kept: QGIS featureCount() {commune.featureCount()}")
    check("apply_filter: 7 kept out of 930", not error and (answer.get("feature_count"), answer.get("total_count"))
          == (7, 930), answer)
    check("describe_layer: 7", introspection.describe_layer(commune.id())["feature_count"] == 7)
    from filter_mate.adapters.qgis import source_capability_probe as probe
    # the number the dock tells after a filter (message bar, history of the source layer)
    check("the dock tells 7, its limits keep the count of QGIS",
          probe.shown_feature_count_or_none(commune) == 7 and probe.feature_count_or_none(commune) == commune.featureCount(),
          f"shown {probe.shown_feature_count_or_none(commune)}, limit {probe.feature_count_or_none(commune)}")
    check("list_layers: 7", listed("commune") == 7, listed("commune"))
    preview = introspection.preview_filter(commune.id(), '"population" <= 1000')
    check("preview_filter: 10", preview["valid"] and preview["feature_count"] == 10, preview)
    error, answer = tool("apply_filter", layer_name="commune", expression='"population" > 1000000')
    check("apply_filter: nothing kept is told", not error and answer.get("feature_count") == 0 and "warning" in answer,
          answer)
    # GDAL reads FROM "commune" m: the layer shows nothing, so no number either; the trial says what it said before.
    commune.setSubsetString('"commune".fid < 5')
    count = introspection.describe_layer(commune.id())["feature_count"]
    check("a subset GDAL cannot read: no number", count == -1, count)
    preview = introspection.preview_filter(commune.id(), '"commune".fid < 5')
    check("preview_filter of a subset GDAL cannot read: no number", preview.get("feature_count", -1) == -1, preview)
    commune.setSubsetString('"population" > 92300')
    try:
        from filter_mate.adapters.qgis import feature_count
    except ImportError:  # before the fix: featureCount() is all there is
        feature_count = None
    budget = getattr(feature_count, "COUNT_BUDGET", None)
    if feature_count is not None:
        feature_count.COUNT_BUDGET = 0
        feature_count._CACHE.clear()  # counted above
    try:
        count = introspection.describe_layer(commune.id())["feature_count"]
        check("not counted in time: no number rather than 930", count == -1, count)
    finally:
        if feature_count is not None:
            feature_count.COUNT_BUDGET = budget
    if getattr(feature_count, "counted_before", None) is not None:
        # What the band of the panels says of a filtered GeoPackage after a reading past its budget: the count made
        # for its file as it is, never featureCount() (930 here), nothing read.
        feature_count._CACHE.clear()
        before = feature_count.counted_before(commune)
        count = feature_count.exact_feature_count(commune)
        check("counted_before: none, then the count made for the file as it is",
              before is None and count == 7 and feature_count.counted_before(commune) == 7, (before, count))
        written = os.path.join(work, "no_contents.gpkg")
        os.utime(written, ns=(os.stat(written).st_atime_ns, os.stat(written).st_mtime_ns + 10 ** 9))
        check("counted_before once the file is written: none", feature_count.counted_before(commune) is None)
    # One rule: the number told is the number of features QGIS reads, or there is none.
    for subset, strict in (("\"nom\" LIKE 'é%'", True), ("lower(\"nom\") = 'école'", True),
                           ('ST_MinX("geom") > 600500', True), ("fid < 10 LIMIT 3", True),
                           ("fid < 10 ORDER BY fid LIMIT 2", True), ("1 GROUP BY nom", True),
                           ("fid < 10 GROUP BY fid", True), ("m.fid < 3", True), ("fid = 1; SELECT 2", False),
                           ("fid < 0 UNION ALL SELECT 42 ORDER BY 1 DESC", False),
                           ("fid < 5 UNION ALL SELECT * FROM commune", False)):
        applied = commune.setSubsetString(subset)
        read = sum(1 for _ in commune.getFeatures())
        count = introspection.describe_layer(commune.id())["feature_count"]
        told = count == read if strict else count in (read, -1)
        check(f"{subset}: what QGIS reads or no number", applied and told, (applied, count, read))
    # A query of its own: no number, whatever QGIS makes of it (3.22 reads it as a filter).
    for subset in ("SELECT * FROM commune WHERE fid < 5", "  SELECT * FROM commune WHERE fid < 5",
                   "WITH c AS (SELECT * FROM commune WHERE fid < 4) SELECT * FROM c"):
        commune.setSubsetString(subset)
        count = introspection.describe_layer(commune.id())["feature_count"]
        check(f"{subset.strip()[:30]}: no number", count == -1, (count, sum(1 for _ in commune.getFeatures())))
    commune.setSubsetString('"population" > 92300')
    # A file of one layer opened by its path alone: QGIS opens its only table.
    alone = add(os.path.join(work, "no_contents.gpkg"), "commune_alone")
    alone.setSubsetString('"population" > 92300')
    count = introspection.describe_layer(alone.id())["feature_count"]
    check("a file opened without a layer name: 7", count == 7, (alone.source(), count))

    # --- a corrupted geometry in the first row: QGIS reads the features, so does the count
    source = make_gpkg(os.path.join(work, "corrupt.gpkg"), "t", 10)
    dataset = ogr.Open(os.path.join(work, "corrupt.gpkg"), 1)
    dataset.ExecuteSQL("UPDATE t SET geom = X'47500003E61000000102' WHERE fid = 1")
    dataset = None
    corrupt = add(source, "corrupt")
    corrupt.setSubsetString('"population" >= 0')
    read = sum(1 for _ in corrupt.getFeatures())
    count = introspection.describe_layer(corrupt.id())["feature_count"]
    check("a corrupted first geometry: what QGIS reads", count == read, (count, read))
    preview = introspection.preview_filter(corrupt.id(), "fid < 5")
    check("a corrupted first geometry: the trial is valid", preview["valid"], preview)

    # --- a file locked by another connection: not waited for, no number
    import sqlite3
    locked = add(make_gpkg(os.path.join(work, "locked.gpkg"), "t", 10), "locked")
    locked.setSubsetString('"population" > 300')
    holder = sqlite3.connect(os.path.join(work, "locked.gpkg"), isolation_level=None, timeout=0)
    holder.execute("BEGIN EXCLUSIVE")
    started = time.perf_counter()
    count = introspection.describe_layer(locked.id())["feature_count"]
    seconds = time.perf_counter() - started
    holder.execute("ROLLBACK")
    holder.close()
    print(f"INFO a file locked by another connection: {count} in {seconds:.2f} s")
    check("a file locked by another connection: no number or what QGIS reads", count in (-1, 7), count)

    # --- a GeoPackage written by GDAL (gpkg_ogr_contents), 100 000 features or more
    big = add(make_gpkg(os.path.join(work, "big.gpkg"), "batiment", 120_000), "batiment")
    error, answer = tool("apply_filter", layer_name="batiment", expression="\"usage\" = 'Industriel'")
    print(f"INFO gpkg_ogr_contents, 120 000 features, 1 200 kept: QGIS featureCount() {big.featureCount()}")
    check("apply_filter: 1 200 kept out of 120 000", not error and (answer.get("feature_count"),
          answer.get("total_count")) == (1200, 120_000), answer)
    limit = introspection.MAX_STAT_FEATURES
    introspection.MAX_STAT_FEATURES = 100_000  # the table is above, the filter below
    try:
        statistics = introspection.layer_statistics(big.id(), "population")
        check("layer_statistics reads a filtered layer of a big table", statistics["statistics"]["count"] == 1200,
              statistics)
    except ValueError as exc:
        check("layer_statistics reads a filtered layer of a big table", False, exc)
    finally:
        introspection.MAX_STAT_FEATURES = limit
    # A plain condition is read by batches where GDAL has them (feature_count.ARROW_FROM), ten times as fast as
    # feature after feature from Python: the same number either way, the number QGIS reads. What is more than a
    # condition (LIMIT, ORDER BY, GROUP BY: by batches GDAL leaves them out) goes feature after feature.
    try:
        from filter_mate.adapters.qgis import feature_count as counts
    except ImportError:
        counts = None
    if counts is not None and hasattr(counts, "ARROW_FROM"):
        batched = int(gdal.VersionInfo("VERSION_NUM")) >= counts.ARROW_FROM and hasattr(ogr.Layer, "GetArrowStream")
        print(f"INFO GDAL {gdal.__version__}: plain filters read by batches: {batched}")
        path, table, index = counts.source_parts(big.source())
        asked = []
        stream = getattr(ogr.Layer, "GetArrowStream", None)
        if stream is not None:
            ogr.Layer.GetArrowStream = lambda layer, *args, **kwargs: asked.append(1) or stream(layer, *args, **kwargs)
        try:
            for subset in ("\"usage\" = 'Industriel'", '"population" > 6000000', '"population" BETWEEN 1000 AND 500000',
                           "\"usage\" IN ('Industriel', 'Agricole')", "\"nom\" LIKE 'é%'", "lower(\"nom\") = 'école'",
                           '"usage" IS NULL', 'NOT ("population" < 100000) OR "usage" = \'x\'', "fid % 7 = 0",
                           "m.fid < 500", 'ST_MinX("geom") > 600500', "1 = 1", "0", '"population" > 1e12',
                           "(fid > 10 AND (fid < 2000 OR \"usage\" = 'Industriel'))", "\"nom\" = 'Ecole' AND fid <= 99999",
                           "fid < 10 LIMIT 3", "fid < 10 ORDER BY fid DESC LIMIT 2", "fid < 100 GROUP BY \"nom\"",
                           "\"usage\" = 'limit 3'"):
                plain = not counts._NOT_PLAIN.search(subset)
                big.setSubsetString(subset)
                read = sum(1 for _ in big.getFeatures())
                del asked[:]
                fast = counts._read_count(path, table, index, subset, 30.0)
                by_batches = bool(asked)
                original, counts.ARROW_FROM = counts.ARROW_FROM, 10 ** 9
                try:
                    slow = counts._read_count(path, table, index, subset, 30.0)
                finally:
                    counts.ARROW_FROM = original
                check(f"{subset}: by batches as feature after feature, as QGIS reads", fast == slow == read
                      and by_batches == (batched and plain), (fast, slow, read, by_batches, plain))
        finally:
            if stream is not None:
                ogr.Layer.GetArrowStream = stream
        started = time.perf_counter()
        big.setSubsetString('"population" > 100')
        counts._CACHE.clear()
        count = counts.exact_feature_count(big)
        print(f"INFO {count} features counted in {time.perf_counter() - started:.3f} s")
        check("nearly every feature of 120 000 is counted", count == 119_999, count)
    # A filter slow on each feature: the clock stops the reading, the main thread waits about the budget (the count
    # alone: describe_layer asks QGIS for the extent too, which reads every feature).
    try:
        from filter_mate.adapters.qgis.feature_count import exact_feature_count
    except ImportError:
        exact_feature_count = None
    if exact_feature_count is not None:
        big.setSubsetString('(SELECT COUNT(*) FROM "batiment" a WHERE a.fid BETWEEN m.fid AND m.fid + 5000) > 0')
        started = time.perf_counter()
        count = exact_feature_count(big)
        seconds = time.perf_counter() - started
        print(f"INFO a filter slow on each feature: {count} in {seconds:.2f} s")
        check("a filter slow on each feature: stopped near the budget", count in (None, 120_000) and seconds < 1.5,
              (count, seconds))

    # --- no gpkg_ogr_contents, 100 000 features or more, holes in the fids: QGIS says MAX(fid) - MIN(fid) + 1
    holes = add(make_gpkg(os.path.join(work, "holes.gpkg"), "troncon", 150_000, contents=False,
                          delete="fid % 5 = 0 AND fid <= 100000"), "troncon")
    print(f"INFO no gpkg_ogr_contents, 130 000 features, fids 1 to 150 000: QGIS featureCount() {holes.featureCount()}")
    count = introspection.describe_layer(holes.id())["feature_count"]
    # 2026-11-18: the count of QGIS was kept as it was and told as exact (150 000 for 130 000 features): the table is
    # counted (the module promises a number that is exact, or none).
    check("describe_layer of a table without filter and without gpkg_ogr_contents: the features, not the fids",
          holes.featureCount() == 150_000 and count == 130_000, (count, holes.featureCount()))
    error, content = tool("list_layers")
    rows = [] if error else [row for row in content["layers"] if row["name"] == "troncon"]
    check("list_layers: 130 000", rows and rows[0]["feature_count"] == 130_000, rows)
    if exact_feature_count is not None:
        budget_was = feature_count.TABLE_BUDGET
        feature_count._CACHE.clear()
        feature_count.TABLE_BUDGET = 0
        try:
            count = introspection.describe_layer(holes.id())["feature_count"]
        finally:
            feature_count.TABLE_BUDGET = budget_was
        check("the same table not counted in time: no number rather than 150 000", count == -1, count)
        started = time.perf_counter()
        feature_count._CACHE.clear()
        count = exact_feature_count(holes)
        print(f"INFO the table without gpkg_ogr_contents counted: {count} in {time.perf_counter() - started:.2f} s")
    # A big layer being edited: the count of QGIS holds the edit buffer, the file does not. QGIS says
    # MAX(fid) - MIN(fid) + 1 with its edits (150 001): the file is counted and the edits added (review of #180).
    holes.startEditing()
    holes.deleteFeature(1)
    for x in (600001, 600002):
        added = QgsFeature(holes.fields())
        added.setGeometry(QgsGeometry.fromWkt(f"POINT ({x} 6200000)"))
        holes.addFeature(added)
    told = holes.dataProvider().featureCount()
    shown = introspection.describe_layer(holes.id())["feature_count"]
    print(f"INFO a big layer being edited: QGIS featureCount() {holes.featureCount()}, its provider {told}, told {shown}")
    expected = 130_001 if getattr(feature_count, "counted_before", None) is not None else holes.featureCount()
    check("a big layer with edits in progress: its features, its edits included",
          holes.isModified() and holes.featureCount() - told == 1 and shown == expected, (shown, holes.featureCount()))
    holes.rollBack()
    # The same under a filter (Q12 of 24/12/2026): QGIS shows what is added, in the filter or not, and what is changed to
    # fall out of it, until it is saved. Its own count leaves the filter out: the file is counted and the edits added.
    if getattr(feature_count, "_buffered", None) is not None:
        population = holes.fields().indexOf("population")
        check("the filter for the edits is set", holes.setSubsetString('"population" <= 5000'))  # fids 1 to 50, 40 left
        if getattr(feature_count, "count_table", None) is not None:
            # « 40 of 130 000 », the total the band of the panels says of a filtered layer: counted in the file, left as
            # it is. A second layer opened on it without the filter gave it before (follow-ups of #185)
            from filter_mate.adapters.backends.source_refusal import unfiltered_copy
            table = feature_count.table_of(holes)

            def state():
                return feature_count._cache_key(*table, "")
            feature_count._CACHE.clear()
            before = state()
            started = time.perf_counter()
            total = feature_count.count_table(table)
            print(f"INFO the table of a filtered layer counted: {total} in {time.perf_counter() - started:.3f} s")
            check("the total of a filtered layer: its table, its file left as it is",
                  total == 130_000 and state() == before, (total, before, state()))
            # What a second layer without the filter does to a file no layer was edited in: told, as QGIS may change it
            fresh = make_gpkg(os.path.join(work, "fresh.gpkg"), "troncon", 500)
            filtered = QgsVectorLayer(fresh + '|subset="population" <= 5000', "fresh", "ogr")
            path = feature_count.table_of(filtered)[0]

            def file_state():
                with open(path, "rb") as file:
                    return file.read(100), feature_count._cache_key(path, "", 0, "")
            states = [file_state()]
            counted = feature_count.count_table(feature_count.table_of(filtered))
            states.append(file_state())
            copy = unfiltered_copy(filtered)
            states.append(file_state())
            copied = copy.featureCount() if copy is not None else None
            del copy
            states.append(file_state())
            check("the total of a layer opened with its filter: its table, its file left as it is",
                  counted == copied == 500 and states[0] == states[1], (counted, copied, states[:2]))
            print("INFO a second layer opened without the filter: the file changed while it is open: "
                  f"{states[2] != states[1]} (its header: {states[2][0] != states[1][0]}), once it is closed: "
                  f"{states[3] != states[1]} (its header: {states[3][0] != states[1][0]})")
            totals_of_views(work)
            held = big.subsetString()
            check("the filter of the large table that GDAL counts is set", big.setSubsetString('"population" <= 5000'))
            check("the total of a filtered layer whose number GDAL holds",
                  feature_count.count_table(feature_count.table_of(big)) == 120_000)
            big.setSubsetString(held)

        def told_and_shown():
            return exact_feature_count(holes), sum(1 for _feature in holes.getFeatures())
        clean = told_and_shown()
        holes.startEditing()
        for value in (999_999, 100):
            added = QgsFeature(holes.fields())
            added.setAttribute("population", value)
            added.setGeometry(QgsGeometry.fromWkt("POINT (600001 6200000)"))
            holes.addFeature(added)
        after_added = told_and_shown()
        holes.changeAttributeValue(2, population, 999_999)
        after_changed = told_and_shown()
        holes.deleteFeature(3)
        after_deleted = told_and_shown()
        print(f"INFO a filtered layer being edited: QGIS featureCount() {holes.featureCount()}, told {after_deleted[0]}")
        check("a filtered layer being edited: what QGIS shows", (clean, after_added, after_changed, after_deleted)
              == ((40, 40), (42, 42), (42, 42), (41, 41)), (clean, after_added, after_changed, after_deleted))
        saved = holes.commitChanges()
        check("then once saved: what falls out of the filter is gone", saved and told_and_shown() == (39, 39),
              (saved, told_and_shown()))
        deleted_not_given(work, told_and_shown, holes)
        holes.setSubsetString("")
    # A row of counts missing, or NULL, for the table: QGIS falls back on its fids, so the table is counted.
    for label, statement in (("no row", "DELETE FROM gpkg_ogr_contents WHERE table_name = 'voie'"),
                             ("a NULL row", "UPDATE gpkg_ogr_contents SET feature_count = NULL WHERE table_name = 'voie'")):
        path = os.path.join(work, f"voie_{label.replace(' ', '_')}.gpkg")
        make_gpkg(path, "voie", 120_000, delete="fid % 5 = 0")
        dataset = ogr.Open(path, 1)
        dataset.ExecuteSQL(statement)
        dataset = None
        voie = add(f"{path}|layername=voie", f"voie {label}")
        print(f"INFO gpkg_ogr_contents with {label}: QGIS featureCount() {voie.featureCount()}")
        check(f"gpkg_ogr_contents with {label} for the table: the features, not the fids",
              introspection.describe_layer(voie.id())["feature_count"] == 96_000, (voie.featureCount(), label))
    # With the table of counts of GDAL, the number it holds is right and is kept.
    plain = add(make_gpkg(os.path.join(work, "plain.gpkg"), "route", 110_000), "route")
    check("a table of 110 000 features with gpkg_ogr_contents: 110 000",
          introspection.describe_layer(plain.id())["feature_count"] == 110_000, plain.featureCount())

    # --- a mixed table: QGIS counts a layer of one geometry type by reading it, its subset included
    if getattr(feature_count, "read_by_qgis", None) is not None:
        path = os.path.join(work, "mixed.gpkg")
        dataset = ogr.GetDriverByName("GPKG").CreateDataSource(path)
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(2154)
        mixed = dataset.CreateLayer("mixte", srs, ogr.wkbUnknown)
        mixed.CreateField(ogr.FieldDefn("population", ogr.OFTInteger))
        for fid in range(1, 201):
            feature = ogr.Feature(mixed.GetLayerDefn())
            feature.SetField("population", fid)
            feature.SetGeometry(ogr.CreateGeometryFromWkt(
                f"POINT ({600000 + fid} 6200000)" if fid % 2 else f"LINESTRING (600000 6200000, {600000 + fid} 6200001)"))
            mixed.CreateFeature(feature)
        mixed = dataset = None
        points = add(f"{path}|layername=mixte|geometrytype=Point", "mixte points")
        points.setSubsetString('"population" <= 50')
        count = feature_count.exact_feature_count(points)
        check("a layer of one geometry type out of a mixed table, filtered: QGIS reads 25, told 25",
              points.featureCount() == 25 and count == 25, (points.featureCount(), count))

    # --- the band of the panels
    if feature_count is not None:
        band(work, add)

    # --- a small GeoPackage written by GDAL: QGIS was right, it stays right
    small = add(make_gpkg(os.path.join(work, "estavar.gpkg"), "bati", 918), "bati")
    error, answer = tool("apply_filter", layer_name="bati", expression='"population" <= 3700')
    check("control: 37 kept out of 918", not error and (answer.get("feature_count"), answer.get("total_count"))
          == (37, 918) and small.featureCount() == 37, answer)

    bdtopo = os.environ.get("FM_BDTOPO")
    if bdtopo:
        for name, expression, expected in (("commune", '"population" > 20000', 7),
                                           ("batiment", "\"usage_1\" = 'Industriel'", 8257)):
            layer = add(f"{bdtopo}|layername={name}", f"bd_{name}")
            layer.setSubsetString(expression)
            started = time.perf_counter()
            count = introspection.describe_layer(layer.id())["feature_count"]
            seconds = time.perf_counter() - started
            print(f"INFO BD TOPO {name}: QGIS featureCount() {layer.featureCount()}, describe_layer {count} "
                  f"in {seconds:.2f} s")
            check(f"BD TOPO {name}: {expected} or no number", count in (expected, -1), count)


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    package_root = tempfile.mkdtemp()
    os.symlink(os.environ.get("FM_REPO", "/src"), os.path.join(package_root, "filter_mate"))
    sys.path.insert(0, package_root)
    sys.dont_write_bytecode = True
    print(f"QGIS {__import__('qgis.core').core.Qgis.QGIS_VERSION}, GDAL {gdal.__version__}")
    work = tempfile.mkdtemp()
    try:
        main(work)
    finally:
        QgsProject.instance().removeAllMapLayers()
        shutil.rmtree(work, ignore_errors=True)
    failed = RESULTS.count(False)
    print(f"{len(RESULTS) - failed}/{len(RESULTS)} passed")
    sys.stdout.flush()
    # A normal end: QGIS must close without a crash (exit code 0 or 1, not 139).
    app.exitQgis()
    sys.exit(1 if failed else 0)
