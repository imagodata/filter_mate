# -*- coding: utf-8 -*-
"""
QGIS predicates written in the native SQL of the source, compared with QGIS itself.

For a GeoPackage, a Shapefile, a GeoJSON and a FlatGeobuf file (and a PostGIS
table when ``FM_PG_DSN`` is set), each expression is evaluated by QGIS on every
feature of the unfiltered layer (the reference), then written by ``native_filter_translation`` and applied as
the layer's subset string: the features the source returns must be the same.
An expression the translator leaves to QGIS is a ``SKIP`` (its reason is
printed) unless it is listed as one that must be written.

Prints one ``PASS`` / ``FAIL`` / ``SKIP`` line per case and exits with 1 when
one fails. Not a pytest module (on Windows: ``python-qgis.bat`` of the QGIS
installation, with the path of this file):

    docker run --rm --network none -v "$PWD:/src:ro" qgis/qgis:ltr \\
        python3 /src/tests/qgis_headless/check_native_translation.py
    FM_PG_DSN="host=fm-pg port=5432 dbname=postgres user=postgres password=fm" \\
        python3 tests/qgis_headless/check_native_translation.py
"""
import os
import shutil
import sys
import tempfile
import traceback

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
try:
    # Each setSubsetString of an OGR layer keeps one or two files open (QGIS 4.2.3 and 3.44.15,
    # measured): past the 1,024 of a Docker container the next layers read no feature.
    import resource
    resource.setrlimit(resource.RLIMIT_NOFILE, (resource.getrlimit(resource.RLIMIT_NOFILE)[1],) * 2)
except (ImportError, ValueError, OSError):  # Windows, or a hard limit that cannot be reached
    pass

from osgeo import ogr, osr  # noqa: E402
from qgis.core import (  # noqa: E402
    QgsApplication, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsFeatureRequest,
    QgsProviderRegistry, QgsVectorLayer,
)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get('FM_REPO') or os.path.dirname(os.path.dirname(HERE))
PACKAGE = 'filter_mate'
EXCLUDED = ('.git', '.github', '.claude', '.serena', '_bmad', '_bmad-output', 'dist', 'build', 'scripts',
            'knowledge', 'website', 'tests', 'docs', 'logs', '__pycache__', '*.pyc', 'test_*.py')

# id, pop (integer), ratio (real), nom (text), code (text holding digits)
ROWS = [
    (1, 10, 0.5, 'Route', '10'),
    (2, 0, 1.5, 'route', '9'),
    (3, 7, None, 'ROUTE du Sud', '007'),
    (4, None, 2.0, None, None),
    (5, 3, 3.0, "l'Ariège", 'A1'),
    (6, 9, 4.5, 'r*ute', '100'),
    (7, 2, 0.1, 'Éte', ''),
    (8, -4, 0.3, 'route_66', '-4'),
    (9, 1000, 1e-05, '50%', '1e3'),
    (10, 5, 2.5, 'Été', ' 5'),
    (11, 6, 0.3, 'Route\nNord', '6'),
    (12, 1, 0.2, '\u017faint', 's'),        # long s
    (13, 4, 0.7, 'Kelvin \u212a', 'k'),     # Kelvin sign
    (14, 8, 6656395.210250434, 'Grand', '14'),  # SQLite 3.45 reads this literal one ulp off
    (15, 20, 1.0, None, 'x'),                    # no text, another operand TRUE under OR
    (16, 11, 1.25, '', 'vide'),                  # an empty text (a Shapefile reads it NULL)
    (17, 12, 1.75, 'İle', 'tr'),           # dotted capital I: not a case of i in QGIS
    (18, 13, 2.25, 'ile', 'tr2'),
]

# (expression, dialects that MUST write it entirely)
ALL, DB = ('postgresql', 'sqlite', 'ogr_sql'), ('postgresql', 'sqlite')
CASES = [
    ('"pop" > 5', ALL),
    ('"pop" >= 7 AND "ratio" < 2', ALL),
    ('"pop" = 10 OR "id" IN (2, 3)', ALL),
    ('"id" NOT IN (1, 2, 3)', ALL),
    ('NOT ("pop" > 5)', ALL),
    ('NOT ("pop" > 5 OR "ratio" < 2)', ALL),
    ('NOT ("pop" > 5 AND "ratio" < 2)', DB),        # OGR SQL: TRUE AND NULL is FALSE
    ('"pop" IS NULL', ALL),
    ('"nom" IS NOT NULL AND "pop" <> 0', ALL),
    ('"pop" BETWEEN 3 AND 9', ALL),
    ('"pop" NOT BETWEEN 3 AND 9', ALL),
    ('"ratio" BETWEEN 1 AND 2.5', ALL),
    ('"pop" BETWEEN "id" AND 9.5', DB),             # OGR SQL: bound read with the type of the first two
    ('2 NOT BETWEEN "pop" AND 1', DB),
    ('"pop" + "id" > 12', ALL),
    ('"pop" * 2 - 1 = 13', ALL),
    ('"ratio" * 3 = 4.5', ALL),
    ('"ratio" * 3 > 0.8', ALL),
    ('"ratio" * 3 = 0.3', ALL),                     # 0.30000000000000004: qgsDoubleNear
    ('"ratio" * 3 <> 0.3', ALL),
    ('"ratio" = 0.3', ALL),
    ('-"pop" < -8', ()),                                # QGIS: -NULL of an integer field is 0
    ('"pop" > -5', ALL),
    ('"ratio" = 0.00001', ALL),
    ('"ratio" = 6656395.210250434', ALL),
    ('"ratio" >= 6656395.210250434', ALL),
    ('"ratio" < 6656395.210250434', ALL),
    ('"pop" / 2 > 3', ALL),
    ('"pop" / 2 = 3.5', ALL),
    ('"pop" / -2.5 < -1', ALL),
    ('"ratio" / 3 > 0.4', ALL),
    ('"pop" / 0 > 1', DB),
    ('"id" / "pop" > 0', DB),
    ('"pop" / "ratio" > 10', DB),
    ('"nom" = \'Route\'', DB),
    ('"nom" <> \'Route\'', DB),
    ('\'Route\' = "nom"', DB),
    ('"nom" = \'l\'\'Ariège\'', DB),
    ('"nom" IN (\'route\', \'Été\')', DB),
    ('"nom" NOT IN (\'route\', \'Été\')', DB),
    ('"nom" LIKE \'Route%\'', DB),
    ('"nom" LIKE \'%Nord\'', DB),
    ('"nom" LIKE \'Route_Nord\'', DB),
    ('"nom" LIKE \'_oute\'', DB),
    ('"nom" LIKE \'route_66\'', DB),
    ('"nom" NOT LIKE \'Route%\'', DB),
    ('"nom" ILIKE \'route%\'', DB),
    ('"nom" NOT ILIKE \'route%\'', DB),
    ('"nom" ILIKE \'%E\'', DB),
    ('"nom" ILIKE \'saint\'', DB),                # long s
    ('"nom" ILIKE \'% k\'', DB),                  # Kelvin sign
    ('"nom" || \'!\' = \'Route!\'', DB),
    ('coalesce("pop", 100) > 50', DB),
    ('abs("pop" - 10) = 1', DB),
    ('abs("ratio" - 2) < 0.6', DB),
    ('if("pop" > 5, \'grand\', \'petit\') = \'petit\'', DB),
    ('CASE WHEN "pop" > 5 THEN 1 WHEN "pop" > 2 THEN 2 END = 2', DB),
    ('CASE WHEN "nom" LIKE \'R%\' THEN "pop" ELSE "id" END > 6', DB),
    ('upper("nom") = \'ROUTE\'', ()),             # the locale of the database: left to QGIS
    ('lower("nom") = \'été\'', ()),
    ('floor("ratio") = 2', ('postgresql',)),
    ('ceil("ratio") = 2', ('postgresql',)),
    ('coalesce("nom", \'\') LIKE \'R%\'', DB),         # the sanitizer took COALESCE(...) GLOB for a display
    ('"nom" NOT LIKE \'A%\'', DB),
    ('coalesce("pop", 0) > 5 AND "ratio" < 3', DB),
    # left to QGIS today: printed with their reason, compared when written
    ('-"pop" > -1', ()),                                # QGIS: -NULL of an integer field is 0
    ('-"pop" IS NULL', ()),
    ('length("nom") = 5', ()),
    ('coalesce("pop") = 3', ()),
    ('"ratio" IN (0.5, 1.5)', ()),
    ('"code" > 9', ()),
    ('"code" = 10', ()),
    ('"nom" < \'m\'', ()),
    ('"nom" LIKE \'50\\%\'', ()),
    ('"nom" LIKE \'r*%\'', ()),
    ('"nom" ILIKE \'ét%\'', ()),
    ('"pop" % 2 = 0', ()),
    ('"pop" // 2 = 3', ()),
    ('"pop" ^ 2 > 50', ()),
    ('round("ratio") = 2', ()),
    ('regexp_match("nom", \'^R\') > 0', ()),
    ('$id > 3', ()),
    ('"pop" > 5 AND regexp_match("nom", \'^R\') > 0', ()),
    # variables folded to constants (VARIABLES below; @fm_lv on each layer, @fm_gv global)
    ('"pop" > @seuil', ALL),                            # the text '5' compared with a number: 5
    ('"pop" = @seuil', ALL),
    ('var(\'seuil\') < "pop"', ALL),
    ('"pop" < @fm_lv', ALL),                            # a layer variable
    ('"ratio" = @reel', ALL),                           # '0.3': within the tolerance
    ('"pop" >= @grand', ALL),                           # '1e3'
    ('"pop" > @qgis_version_no / 10000', ALL),
    ('"pop" > 3 AND "ratio" < @deux', ALL),
    ('"nom" = @nom_cible', DB),
    ('"nom" = @fm_gv', DB),                             # a global variable
    ('"nom" LIKE @motif', DB),
    ('"nom" = @project_title', DB),
    ('"nom" <> @layer_name', DB),
    ('"code" = @seuil', DB),                            # two texts: '5' is not ' 5'
    ('"nom" IN (@nom_cible, \'route\')', DB),
    ('"pop" > \'5\'', ALL),                             # texts read as numbers, as QGIS reads them
    ('"pop" = \'7\'', ALL),
    ('\'7\' = "pop"', ALL),
    ('"ratio" = \'0.3\'', ALL),
    ('"ratio" > \'1e-05\'', ALL),
    ('"pop" <= \'+3\'', ALL),
    ('"pop" > @espace', ()),                            # ' 5': only the plainest writing
    ('"pop" > \' 5\'', ()),
    ('"pop" > @row_number', ()),                        # not a constant
    ('"pop" > @inconnue', ()),
    ('"pop" > @project_crs', ()),                       # NULL here
    ('"pop" IN (@seuil, 7)', ()),
    ('"pop" BETWEEN @seuil AND 9', ()),
    ('with_variable(\'seuil\', 9, "pop" > @seuil)', ()),
]
# Project / global variables of the check; @fm_lv = '7' is set on each layer.
VARIABLES = {'seuil': '5', 'reel': '0.3', 'grand': '1e3', 'deux': '2', 'nom_cible': 'Route', 'motif': 'Route%',
             'espace': ' 5'}
PROJECT_TITLE = 'Route'

app = QgsApplication([], False)
app.initQgis()
results = []


def report(status, name, detail=''):
    results.append(status)
    print(f"{status:<5} {name}  {detail}".rstrip(), flush=True)


def write_file(path, driver_name, layer_name):
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(2154)
    source = ogr.GetDriverByName(driver_name).CreateDataSource(path)
    layer = source.CreateLayer(layer_name, srs, ogr.wkbPoint, options=['ENCODING=UTF-8'] if 'Shape' in driver_name else [])
    for name, kind in (('id', ogr.OFTInteger), ('pop', ogr.OFTInteger), ('ratio', ogr.OFTReal),
                       ('nom', ogr.OFTString), ('code', ogr.OFTString)):
        layer.CreateField(ogr.FieldDefn(name, kind))
    for index, row in enumerate(ROWS):
        feature = ogr.Feature(layer.GetLayerDefn())
        for name, value in zip(('id', 'pop', 'ratio', 'nom', 'code'), row):
            if value is not None:
                feature.SetField(name, value)
        point = ogr.Geometry(ogr.wkbPoint)
        point.AddPoint_2D(700000.0 + 10 * index, 6600000.0)
        feature.SetGeometry(point)
        layer.CreateFeature(feature)
    source = None


def write_nocase_gpkg(path):
    """A GeoPackage attribute table whose text column is COLLATE NOCASE (made by another tool than OGR)."""
    import sqlite3
    ogr.GetDriverByName('GPKG').CreateDataSource(path).FlushCache()  # an empty GeoPackage, closed
    connection = sqlite3.connect(path)
    connection.execute('CREATE TABLE nocase (fid INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, id INTEGER, '
                       'pop INTEGER, ratio REAL, nom TEXT COLLATE NOCASE, code TEXT COLLATE RTRIM)')
    connection.executemany('INSERT INTO nocase (id, pop, ratio, nom, code) VALUES (?, ?, ?, ?, ?)', ROWS)
    connection.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier) "
                       "VALUES ('nocase', 'attributes', 'nocase')")
    connection.commit()
    connection.close()


def sql_literal(value):
    if value is None:
        return 'NULL'
    return "'" + value.replace("'", "''") + "'" if isinstance(value, str) else repr(value)


def postgres_layers(dsn):
    """Two tables: integer / double precision, then bigint / numeric (exact arithmetic)."""
    connection = QgsProviderRegistry.instance().providerMetadata('postgres').createConnection(dsn, {})
    layers = []
    for table, pop_type, ratio_type in (('fm_native_a', 'integer', 'double precision'),
                                        ('fm_native_b', 'bigint', 'numeric(24,9)')):
        values = ', '.join('({}, {})'.format(
            ', '.join(sql_literal(value) for value in row),
            f'ST_SetSRID(ST_MakePoint({700000 + 10 * index}, 6600000), 2154)') for index, row in enumerate(ROWS))
        connection.executeSql(f'DROP TABLE IF EXISTS public.{table}')
        connection.executeSql(f'CREATE TABLE public.{table} (id integer PRIMARY KEY, pop {pop_type}, '
                              f'ratio {ratio_type}, nom varchar(80), code text, geom geometry(Point, 2154))')
        connection.executeSql(f'INSERT INTO public.{table} VALUES {values}')  # nosec B608 - test data
        uri = f"{dsn} key='id' srid=2154 type=Point table=\"public\".\"{table}\" (geom)"
        layers.append((f'postgres {pop_type}/{ratio_type.split("(")[0]}', QgsVectorLayer(uri, table, 'postgres')))
    return layers


def keys(layer):
    return sorted(feature['id'] for feature in layer.getFeatures(QgsFeatureRequest()))


def reference(layer, text, errors_drop=False):
    """Keys of the features QGIS itself keeps, evaluated one by one without the provider.

    ``errors_drop``: a feature QGIS cannot evaluate is not kept, as QGIS's own
    filter (QgsFeatureRequest) does: the NaN coordinates of an empty geometry
    stop the evaluation with an error at their first use (measured).
    """
    expression = QgsExpression(text)
    context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(layer))
    expression.prepare(context)
    kept = []
    for feature in layer.getFeatures(QgsFeatureRequest()):
        context.setFeature(feature)
        value = expression.evaluate(context)
        if expression.hasEvalError():
            if errors_drop:
                continue
            raise ValueError(expression.evalErrorString())
        if value is not None and value == value and bool(value) and str(value) != 'NULL':
            kept.append(feature['id'])
    return sorted(kept)


def compare(label, layer):
    from filter_mate.adapters.qgis.native_filter_translation import native_dialect_for_layer, translate_for_layer
    dialect = native_dialect_for_layer(layer)
    print(f"--- {label}: dialect {dialect}", flush=True)
    for text, required in CASES:
        layer.setSubsetString('')
        name = f"{label}: {text}"
        try:
            expected = reference(layer, text)
            result = translate_for_layer(layer, text)
        except Exception as exc:
            traceback.print_exc()
            report('FAIL', name, f"raised {type(exc).__name__}: {exc}")
            continue
        if result is None or result.status.value != 'FULL':
            reason = 'no dialect' if result is None else f"{result.status.value}: {result.reason}"
            report('FAIL' if dialect in required else 'SKIP', name, f"not written ({reason})")
            continue
        accepted = layer.setSubsetString(result.sql)
        got = keys(layer) if accepted else None
        layer.setSubsetString('')
        report('PASS' if got == expected else 'FAIL', name,
               f"sql={result.sql!r} expected={expected} got={got} accepted={accepted}")


def executor_path(label, layer, provider_type):
    """The plugin's own entry: AttributeFilterExecutor.process_qgis_expression then the subset.

    A case its dialect writes must give QGIS's answer (OGR SQL: texts with a
    case-sensitive LIKE). Any other goes through the former conversion: its
    answer is printed (``OLD``), right or wrong.
    """
    from filter_mate.adapters.qgis.native_filter_translation import native_dialect_for_layer
    from filter_mate.core.tasks.executors.attribute_filter_executor import AttributeFilterExecutor
    dialect = native_dialect_for_layer(layer)
    for text, required in (('"pop" BETWEEN 3 AND 9', ALL), ('"pop" / 2 = 3.5', ALL),
                           ('"nom" LIKE \'Route%\'', ALL), ('"nom" LIKE \'route%\'', ALL),
                           ('"nom" = \'route\'', ALL), ('"pop" > 5 AND "nom" = \'Route\'', ALL),
                           ('"pop" > @seuil', ALL), ('"nom" = @nom_cible', ALL), ('"pop" = \'7\'', ALL)):
        layer.setSubsetString('')
        expected = reference(layer, text)
        executor = AttributeFilterExecutor(layer=layer, provider_type=provider_type, primary_key='id')
        processed, _ = executor.process_qgis_expression(text)
        accepted = bool(processed) and executor.apply_filter(processed)
        got = keys(layer) if accepted else None
        layer.setSubsetString('')
        written = processed in executor.native_origins
        status = ('PASS' if got == expected else 'FAIL') if written else ('FAIL' if dialect in required else 'OLD')
        report(status, f"{label} executor: {text}", f"sql={processed!r} expected={expected} got={got}")


# Expressions the translation leaves (in part) to QGIS: QGIS evaluates them, the
# subset lists keys (hybrid). Through the plugin's own entry, with its key.
HYBRID_CASES = [
    '"nom" = \'route\'',                                   # Shapefile: OGR SQL ignores case
    '"pop" > 5 AND regexp_match("nom", \'^R\') > 0',
    '"pop" > 5 AND regexp_match("nom", \'zzz\') > 0',      # nothing kept
    '"pop" > 5 AND length("nom") >= 0',                    # QGIS excludes nothing from the native part
    '"pop" >= 0 AND "nom" <> \'r*ute\'',                   # Shapefile: few keys excluded
    '"code" > 9',
    'length("nom") = 5',
    'regexp_match("nom", \'^R\') > 0 OR "pop" > 5',
    '"ratio" IN (0.5, 1.5)',
    'NOT ("pop" > 5 AND "ratio" < 2)',                     # Shapefile: a NOT over an AND
    '-"pop" > -1',                                         # QGIS: -NULL of an integer field is 0
    '-"pop" IS NULL',
    'coalesce(abs("pop"), 7) > 6',                         # the sanitizer truncates COALESCE(abs(CAST(...
    '"ratio" = 6656395.210250434 AND regexp_match("nom", \'^G\') > 0',
    '"pop" > @seuil AND regexp_match("nom", \'^R\') > 0',  # the native part holds a variable
    'with_variable(\'seuil\', 9, "pop" > @seuil)',          # @seuil is 9 there, not the project's 5
    '"ratio" > 1e-30 AND regexp_match("nom", \'^R\') > 0',     # dump() writes 1e-30 as 0: no native part
]
# (old subset, combine operator, expression): never a list of keys under AND NOT; since 2026-11-18 one read on
# the whole layer when the new subset replaces the old one or is ORed with it (through the layer under AND)
COMBINED_CASES = [
    (None, 'AND NOT', 'regexp_match("nom", \'o\') > 0'),     # NOT ( new ): never a list of keys
    (None, 'AND NOT', '"pop" > 5 AND "ratio" < 2'),
    ('"pop" > 2', 'AND', 'regexp_match("nom", \'o\') > 0'),
    ('"pop" > 2', 'AND', '"nom" = \'route\' OR "nom" = \'Route\''),
    ('"pop" > 2', 'OR', 'regexp_match("nom", \'o\') > 0'),
    ('"pop" > 2', 'AND NOT', 'regexp_match("nom", \'o\') > 0'),
    ('"pop" > 2', None, 'regexp_match("nom", \'o\') > 0'),
    ('"id" IN (1, 2, 3)', None, '"pop" > 5 AND regexp_match("nom", \'^R\') > 0'),  # the old subset keeps none
    ('"id" IN (1, 2, 3)', 'OR', '"pop" > 5 AND regexp_match("nom", \'^R\') > 0'),
]
# A second filter on a layer the first one filtered by a list of keys, as the dock runs them (2026-11-18:
# replaced, it was the former conversion's, which SQLite refuses for a function of QGIS)
REFILTER_PAIRS = [
    ('regexp_match("nom", \'^R\') > 0', 'regexp_match("nom", \'o\') > 0'),
    ('length("nom") >= 4', 'length("nom") = 5'),
]


def run_executor(layer, provider_type, text, old=None, operator=None):
    """process_qgis_expression, combination with the old subset and safe_set_subset_string, as the task runs them."""
    from filter_mate.core.tasks.executors.attribute_filter_executor import AttributeFilterExecutor
    layer.setSubsetString(old or '')
    key = 'id' if provider_type == 'postgresql' else 'fid'  # the PostGIS tables' primary key
    executor = AttributeFilterExecutor(layer=layer, provider_type=provider_type, primary_key=key,
                                       old_subset=old, combine_operator=operator)
    processed, _ = executor.process_qgis_expression(text)
    if processed and not old:
        # as ExpressionFacadeHandler.combine_with_old_subset: NOT ( new ) under AND NOT
        from filter_mate.filtermate_core.filter.expression_combiner import combine_without_old_subset
        combined = combine_without_old_subset(processed, operator)
    else:
        combined = executor.combine_with_old_subset(processed) if processed else None
    accepted = bool(combined) and executor.apply_filter(combined)
    got = keys(layer) if accepted else None
    layer.setSubsetString('')
    LAST_RUN.update(executor=executor, processed=processed, combined=combined)
    return processed in executor.native_origins, combined, got


LAST_RUN = {}  # the executor, its subset and the combined one of the last run_executor


def hybrid_path(label, layer, provider_type):
    """The plugin's entry on expressions left to QGIS: the hybrid subset keeps what QGIS keeps.

    Hybrid subsets are written for SQLite and PostgreSQL sources: on a
    Shapefile these cases take the former conversion (OLD, printed, not asserted).
    """
    for text in HYBRID_CASES:
        layer.setSubsetString('')
        expected = reference(layer, text)
        written, subset, got = run_executor(layer, provider_type, text)
        status = ('PASS' if got == expected else 'FAIL') if written else 'OLD'
        report(status, f"{label} hybrid: {text}", f"subset={subset!r:.160} expected={expected} got={got}")
    for old, operator, text in COMBINED_CASES:
        layer.setSubsetString('')
        expected = combined_reference(layer, old, operator, text)
        written, subset, got = run_executor(layer, provider_type, text, old, operator)
        negated = 'NOT' in (operator or '')
        status = ('PASS' if got == expected else 'FAIL') if written else (
            'FAIL' if provider_type in HYBRID_PROVIDERS and not negated else 'OLD')
        if negated and written and ' IN (' in (subset or ''):
            status = 'FAIL'  # a list of keys under NOT: never written
        report(status, f"{label} combined {operator}: {old} / {text}",
               f"subset={subset!r:.160} expected={expected} got={got}")
    refilter_path(label, layer, provider_type, REFILTER_PAIRS)
    selected_path(label, layer, provider_type)


HYBRID_PROVIDERS = ('spatialite', 'postgresql')  # the plugin's provider types of the SQLite and PostgreSQL sources


def long_key_lists(work):
    """Audit of 2026-11-24 (lot 7): 50,000 keys of a GeoPackage go as one JSON literal, not a plain IN list
    (11.1 s of freeze of the main thread, then 3.75 s a read, 0.02 s as JSON)."""
    from filter_mate.core.tasks.executors.attribute_filter_executor import AttributeFilterExecutor
    path = os.path.join(work, 'foules.gpkg')
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(2154)
    source = ogr.GetDriverByName('GPKG').CreateDataSource(path)
    layer_def = source.CreateLayer('foules', srs, ogr.wkbPoint)
    for name, kind in (('id', ogr.OFTInteger), ('nom', ogr.OFTString)):
        layer_def.CreateField(ogr.FieldDefn(name, kind))
    for number in range(1, 50001):
        feature = ogr.Feature(layer_def.GetLayerDefn())
        feature.SetField('id', number)
        feature.SetField('nom', f"R{number}" if number % 2 == 0 else f"P{number}")
        point = ogr.Geometry(ogr.wkbPoint)
        point.AddPoint_2D(700000.0 + number, 6600000.0)
        feature.SetGeometry(point)
        layer_def.CreateFeature(feature)
    source = None
    layer = QgsVectorLayer(f'{path}|layername=foules', 'foules', 'ogr')
    text = 'regexp_match("nom", \'^R\') > 0'
    executor = AttributeFilterExecutor(layer=layer, provider_type='spatialite', primary_key='fid')
    processed, _ = executor.process_qgis_expression(text)
    written = processed in executor.native_origins
    accepted = bool(processed) and executor.apply_filter(processed)
    got = keys(layer) if accepted else None
    layer.setSubsetString('')
    expected = list(range(2, 50001, 2))
    report('PASS' if written and 'json_each' in (processed or '') and got == expected else 'FAIL',
           'foules long keys', f"subset={str(processed)[:120]!r} kept={len(got or [])} of 25000")
    # 2026-12-28: the rows ticked in EXPLORING are such a list from the start. It stayed plain: GDAL parsed it again at
    # each read, and QGIS was held 75 s by 30,000 of them.
    every, ticked = set(range(1, 50001)), set(range(1, 50001, 2))
    for column, listed in (('id', ', '.join(map(str, sorted(ticked)))),
                           ('nom', ', '.join(f"'P{number}'" for number in sorted(ticked)))):
        for old, operator, kept in ((None, None, ticked), (None, 'AND NOT', every - ticked),
                                    ('"id" <= 100', 'AND', {n for n in ticked if n <= 100}),
                                    ('"id" <= 100', 'OR', ticked | set(range(1, 101))),
                                    ('"id" <= 100', 'AND NOT', set(range(2, 101, 2)))):
            written, subset, got = run_executor(layer, 'spatialite', f'"{column}" IN ({listed})', old, operator)
            report('PASS' if written and 'json_each' in (subset or '') and got == sorted(kept) else 'FAIL',
                   f"foules long list of {column}, {operator}: {old}", f"subset={str(subset)[:120]!r} "
                                                                       f"kept={len(got or [])} of {len(kept)}")


def refused_lists():
    """2026-12-28: a layer in memory compares every row with every key, at each read: 30,000 of them held QGIS 12 s
    a read. It says that they are too many; not for a small layer, nor for the 5,000 keys a target may list."""
    from filter_mate.core.tasks.executors.attribute_filter_executor import AttributeFilterExecutor
    for rows, listed, refused in ((30000, 5000, False), (30000, 5001, True), (8000, 7999, False)):
        layer = QgsVectorLayer('NoGeometry?field=id:integer', f'crowd of {rows}', 'memory')
        features = [QgsFeature(layer.fields(), number) for number in range(1, rows + 1)]
        for number, feature in enumerate(features, 1):
            feature.setAttributes([number])
        layer.dataProvider().addFeatures(features)
        executor = AttributeFilterExecutor(layer=layer, provider_type='ogr', primary_key='id')
        said = ''
        try:
            processed, _ = executor.process_qgis_expression(f'"id" IN ({", ".join(map(str, range(1, listed + 1)))})')
        except ValueError as exc:
            processed, said = None, str(exc)
        report('PASS' if bool(said) is refused is (processed is None) else 'FAIL',
               f'memory, {listed} keys of {rows} rows', f'said={said!r} subset={str(processed)[:60]!r}')


def selected_path(label, layer, provider_type):
    """is_selected() in a second filter that replaces a list, read on the copy of the layer without its subset.

    The copy has no selection: is_selected() reads the one of the layer of the
    context (the layer itself) at the id of each feature of the copy. A
    GeoPackage numbers its features in the file (the same ids in the copy): a
    list, the features QGIS keeps, also those outside the first subset. A copy
    of a PostgreSQL layer may number them another way: no list (review of
    2026-11-18). Ids 2 and 5 selected, outside the first list (1, 3, 11).
    """
    first, text = 'regexp_match("nom", \'^R\') > 0', 'is_selected() OR "pop" > 9'
    written, old, _ = run_executor(layer, provider_type, first)
    if not written or ' IN (' not in (old or ''):
        report('OLD', f"{label} selected: {first}", f"first subset={old!r:.160}")
        return
    from filter_mate.core.tasks.executors.attribute_filter_executor import AttributeFilterExecutor
    layer.setSubsetString(old)
    layer.selectByIds([2, 5])  # the feature ids are the ids here (GeoPackage fid, PostgreSQL integer key)
    key = 'id' if provider_type == 'postgresql' else 'fid'
    executor = AttributeFilterExecutor(layer=layer, provider_type=provider_type, primary_key=key, old_subset=old,
                                       combine_operator=None)
    processed, _ = executor.process_qgis_expression(text)
    written = processed in executor.native_origins
    accepted = bool(processed) and executor.apply_filter(processed)
    got = keys(layer) if accepted else None
    layer.removeSelection()
    layer.setSubsetString('')
    expected = sorted({2, 5} | {row[0] for row in ROWS if row[1] is not None and row[1] > 9})
    if provider_type == 'postgresql':
        status = 'FAIL' if written else 'PASS'
    else:
        status = 'PASS' if written and got == expected else 'FAIL'
    report(status, f"{label} selected replace: {first} -> {text}",
           f"subset={processed!r:.160} expected={expected} got={got} written={written}")


def refilter_path(label, layer, provider_type, pairs, errors_drop=False):
    """A second filter on a layer whose first filter listed keys: replaced, ORed and ANDed with that list.

    2026-11-18: replaced or ORed, the keys were not read (the features came
    through the first subset) and the former conversion wrote the second one.
    Where the first is a list, the second must be one too (the same function
    on the same features: QGIS evaluates it there) and keep what QGIS keeps.
    The selection the targets are filtered by (ExpressionFacadeHandler.
    _source_selection: the new subset itself under OR and replace) must keep
    what the second expression keeps on the whole layer, also the features the
    first list keeps (review of 2026-11-18: a list without them under OR).
    """
    from filter_mate.core.tasks.expression_facade_handler import ExpressionFacadeHandler
    for first, second in pairs:
        written, old, _ = run_executor(layer, provider_type, first)
        if not written or ' IN (' not in (old or ''):
            report('OLD', f"{label} refilter: {first}", f"first subset={old!r:.160}")
            continue
        for operator in (None, 'OR', 'AND'):
            expected = combined_reference(layer, old, operator, second, errors_drop)
            written, subset, got = run_executor(layer, provider_type, second, old, operator)
            status = ('PASS' if got == expected else 'FAIL') if written else 'FAIL'
            selection = ExpressionFacadeHandler._source_selection(
                LAST_RUN['executor'], LAST_RUN['processed'], LAST_RUN['combined'])
            layer.setSubsetString(selection or '')
            selected = keys(layer) if selection else None
            layer.setSubsetString('')
            wanted = (expected if operator == 'AND' else reference(layer, second, errors_drop))
            if selected != wanted:
                status = 'FAIL'  # the targets would follow another selection than the second filter's
            report(status, f"{label} refilter {operator}: {first} -> {second}",
                   f"subset={subset!r:.200} expected={expected} got={got} selection={selected} wanted={wanted}")


def combined_reference(layer, old, operator, text, errors_drop=False):
    """What QGIS keeps for ``text`` combined with ``old`` as the task combines them."""
    joined = {'AND': '({}) AND ({})', 'OR': '({}) OR ({})', 'AND NOT': '({}) AND NOT ({})'}.get(operator, '{1}')
    if not old:
        joined = 'NOT ({1})' if operator == 'AND NOT' else '{1}'
    return reference(layer, joined.format(old, text), errors_drop)


# OGR SQL compares texts with = and IN without their case, with LIKE with it
# (GDAL 3.1+): outside any NOT, = to a text without wildcard is written LIKE,
# IN as LIKEs joined by OR (up to 10 values), LIKE / ILIKE as they are with
# each run of % as one. Anything else keeps the former conversion (too wide,
# never too narrow). (old subset, combine operator, expression, written on
# Shapefile / GeoJSON / FlatGeobuf, text the subset must hold)
TEN = '"nom" IN ({})'.format(', '.join("'{}'".format(v) for v in (
    'route', 'Été', 'ROUTE du Sud', 'İle', 'v5', 'v6', 'v7', 'v8', 'v9', 'v10')))
ELEVEN = TEN[:-1] + ", 'v11')"
TEXT_CASES = [
    (None, None, '"nom" = \'route\'', True, 'LIKE'),
    (None, None, '\'Route\' = "nom"', True, 'LIKE'),
    (None, None, '"nom" = \'Éte\'', True, 'LIKE'),
    (None, None, '"nom" = \'\'', True, 'LIKE'),                       # GeoJSON / FGB keep '', a Shapefile reads NULL
    (None, None, '"nom" IN (\'route\', \'Été\')', True, ' OR '),
    (None, None, TEN, True, ' OR '),                                   # 10 values: LIKEs
    (None, None, '"nom" LIKE \'Route%\'', True, None),
    (None, None, '"nom" LIKE \'%oute%\'', True, None),
    (None, None, '"nom" LIKE \'%Nord\'', True, None),
    (None, None, '"nom" LIKE \'%\'', True, None),
    (None, None, '"nom" ILIKE \'route%\'', True, None),
    (None, None, '"nom" ILIKE \'%E\'', True, None),
    (None, None, '"nom" ILIKE \'i%\'', True, None),                   # İ is not i, in QGIS as in OGR
    # runs of %: OGR SQL drops a text that ends where a trailing %% starts
    (None, None, '"nom" LIKE \'Route%%\'', True, "'Route%'"),
    (None, None, '"nom" LIKE \'%%Nord\'', True, "'%Nord'"),
    (None, None, '"nom" LIKE \'Ro%%te\'', True, "'Ro%te'"),
    (None, None, '"nom" LIKE \'%%\'', True, "'%'"),                    # the empty text too
    (None, None, '"nom" LIKE \'%%e%%\'', True, "'%e%'"),
    (None, None, '"nom" ILIKE \'ROUTE%%%\'', True, "'ROUTE%'"),
    (None, None, '"code" LIKE \'%%\'', True, "'%'"),                   # code '' (id 7)
    # inside AND / OR, NULL texts (OGR SQL: NULL OR TRUE is TRUE)
    (None, None, '"pop" > 5 AND "nom" = \'Route\'', True, 'LIKE'),
    (None, None, '"nom" = \'route\' OR "pop" > 15', True, 'LIKE'),    # id 15: no text, pop 20
    (None, None, '"nom" LIKE \'R%\' OR "pop" > 15', True, None),
    (None, None, '"pop" > 15 OR "nom" IN (\'route\', \'Été\')', True, ' OR '),
    (None, None, '"nom" = \'route\' OR "nom" IS NULL', True, 'LIKE'),
    (None, None, '("nom" = \'route\' OR "ratio" > 4) AND "pop" IS NOT NULL', True, 'LIKE'),
    (None, None, 'NOT ("pop" > 5) OR "nom" = \'Route\'', True, 'LIKE'),
    (None, None, '"nom" = @nom_cible', True, 'LIKE'),                 # a variable folded to its text
    (None, None, '"nom" LIKE @motif', True, None),
    # the former conversion: a wildcard in the text, two fields, more than 10 values, a NOT, a
    # negation, _ in a pattern, ILIKE with k / s, AND NOT
    (None, None, '"nom" = \'route_66\'', False, None),
    (None, None, '"nom" = \'50%\'', False, None),
    (None, None, '"nom" = "code"', False, None),
    (None, None, ELEVEN, False, None),
    (None, None, '"nom" IN (\'route\', \'r_ute\')', False, None),
    (None, None, 'NOT ("nom" = \'route\')', False, None),
    (None, None, '"nom" <> \'route\'', False, None),
    (None, None, '"nom" NOT IN (\'route\', \'Été\')', False, None),
    (None, None, '"nom" NOT LIKE \'Route%\'', False, None),
    (None, None, '"nom" LIKE \'Route_Nord\'', False, None),
    (None, None, '"nom" ILIKE \'saint\'', False, None),
    (None, 'AND NOT', '"nom" = \'route\'', False, None),               # NOT ( new )
    ('"pop" > 2', 'AND NOT', '"nom" = \'route\'', False, None),
    # combined with an old subset
    ('"id" < 5', 'AND', TEN, True, ' OR '),
    ('"id" > 10', 'OR', TEN, True, ' OR '),
    ('"id" > 10', None, TEN, True, ' OR '),
    ('"id" > 10', 'OR', '"nom" = \'route\'', True, 'LIKE'),
    ('"nom" LIKE \'Route\'', 'AND', '"nom" LIKE \'%%\'', True, "'%'"),
]


# The QGIS text of a native subset, read again by the source preparations of a geometric filter
# (SpatiaLite FALLBACK, OGR EXPRESSION_FALLBACK: the subset is queued for the main thread, the worker
# still sees the whole layer). It may read @variables: read in the layer's context, not as NULL.
FALLBACK_CASES = ['"pop" > @seuil', '"pop" > @seuil AND "ratio" < @deux', '"pop" < @fm_lv']


def fallback_path(label, layer, provider_type):
    """The features the file backends' source fallbacks read for the QGIS text of the source filter."""
    from qgis.core import QgsFeature, QgsVectorLayer
    for text in FALLBACK_CASES:
        layer.setSubsetString('')
        expected = reference(layer, text)
        try:
            if provider_type == 'spatialite':
                from filter_mate.adapters.backends.spatialite import filter_executor as mod
                context = mod.SpatialiteSourceContext(source_layer=layer, task_parameters={'task': {'features': []}},
                                                      expression=text)
                mode, metadata = mod.determine_spatialite_source_mode(context)
                features, _ = mod.resolve_spatialite_features(context, mode, metadata)
                got = sorted(feature['id'] for feature in features)
            else:
                from filter_mate.adapters.backends.ogr import filter_executor as mod
                read = []

                def memory(features, crs, name):
                    read.extend(features)
                    copy = QgsVectorLayer(f'Point?crs={crs.authid()}&field=id:integer', name, 'memory')
                    copy.dataProvider().addFeatures([QgsFeature(copy.fields()) for _ in features])
                    return copy
                context = mod.OGRSourceContext(source_layer=layer, task_parameters={'task': {'features': []}},
                                               expression=text, create_memory_layer_from_features=memory)
                mode = mod.determine_source_mode(context)[0]
                mod.prepare_ogr_source_geom(context)
                got = sorted(feature['id'] for feature in read)
            detail = f"mode={mode}"
        except Exception as exc:
            got, detail = None, f"raised {type(exc).__name__}: {exc}"
        report('PASS' if got == expected else 'FAIL', f"{label} fallback: {text}",
               f"{detail} expected={expected} got={got}")


def text_path(label, layer, provider_type):
    """OGR SQL texts written with LIKE, through the plugin's entry: QGIS's answer, or the former conversion."""
    for old, operator, text, must_write, form in TEXT_CASES:
        layer.setSubsetString('')
        expected = combined_reference(layer, old, operator, text)
        written, subset, got = run_executor(layer, provider_type, text, old, operator)
        if not written:
            status = 'FAIL' if must_write else 'OLD'
        else:
            status = 'PASS' if must_write and got == expected and (form or '') in subset else 'FAIL'
            if '%%' in subset or 'fid' in subset.lower():
                status = 'FAIL'
        report(status, f"{label} text {operator}: {old} / {text}",
               f"subset={subset!r:.200} expected={expected} got={got}")


# Geometric functions: written where the source returns QGIS's own double (PostGIS: bounds of points
# and lines, x / y / $x / $y of points; GeoPackage: bounds of points), left to QGIS elsewhere (polygons:
# a curved one is bounded by every ring in PostGIS). Empty and NULL geometries, multi-parts, an
# invalid polygon whose hole lies outside its shell, and arcs on PostGIS (a generic column read as
# lines / polygons). (expression, layer tags that MUST write it: 'pg' PostGIS points and lines,
# 'pg_pts' PostGIS points, 'gpkg_pts' GeoPackage points)
X, Y, X0, Y0 = 700500, 6600500, 700123.456789, 6600234.5678
BOUNDS = ('pg', 'gpkg_pts')
GEOM_CASES = [
    (f'x_min($geometry) > {X}', BOUNDS),
    (f'x_max($geometry) <= {X}', BOUNDS),
    (f'y_min($geometry) < {Y}', BOUNDS),
    (f'y_max($geometry) >= {Y}', BOUNDS),
    (f'x_min($geometry) = {X0}', BOUNDS),
    (f'x_min($geometry) <> {X0}', BOUNDS),
    (f'y_min($geometry) = {Y0}', BOUNDS),
    (f'NOT (x_min($geometry) > {X})', BOUNDS),
    (f'x_min($geometry) BETWEEN 700100 AND {X}', BOUNDS),
    (f'x_min($geometry) NOT BETWEEN 700100 AND {X}', BOUNDS),
    ('x_max($geometry) - x_min($geometry) > 100', BOUNDS),
    ('(y_max($geometry) - y_min($geometry)) / 1000 < 0.5', BOUNDS),
    (f'abs(x_min($geometry) - {X}) < 300', BOUNDS),
    (f'x_min($geometry) > {X} AND "pop" > 3', BOUNDS),
    (f'NOT (x_min($geometry) > {X} AND "pop" > 3)', ()),  # QGIS stops on the empty geometry, SQL goes on
    (f'x_min($geometry) > {X} OR "pop" > 6', ()),
    (f'"pop" > 6 OR x_min($geometry) > {X}', ()),
    (f'CASE WHEN x_min($geometry) > {X} THEN 1 ELSE 2 END = 2', ()),
    (f'x($geometry) > {X}', ('pg_pts',)),
    (f'y($geometry) <= {Y}', ('pg_pts',)),
    (f'x($geometry) = {X0}', ('pg_pts',)),
    (f'x($geometry) <> {X0}', ('pg_pts',)),
    (f'$x > {X}', ('pg_pts',)),
    (f'$y < {Y}', ('pg_pts',)),
    (f'NOT ($x > {X})', ('pg_pts',)),
    ('x($geometry) < 1', ('pg_pts',)),                  # an empty multipoint: 0 in QGIS
    # left to QGIS
    ('x_min($geometry) IS NULL', ()),                    # NaN in QGIS for an empty geometry, NULL in the source
    (f'coalesce(x_min($geometry), 0) < {X}', ()),
    ('area($geometry) > 1000', ()),
    ('length($geometry) > 500', ()),
    ('perimeter($geometry) > 500', ()),
    ('num_points($geometry) > 3', ()),
    ('$area > 1000', ()),
    ('$length > 500', ()),
    ('geometry_type($geometry) = \'Point\'', ()),
    (f'x_min(@geometry) > {X}', ()),
]
# Through the plugin's entry (safe_set_subset_string, PostgreSQL type casting, hybrid): (expression,
# tags that must write it natively or as a hybrid subset)
GEOM_EXECUTOR_CASES = [
    (f'x_min($geometry) > {X}', BOUNDS),
    (f'x($geometry) > {X}', ('pg_pts',)),
    (f'$y < {Y}', ('pg_pts',)),
    (f'x_min($geometry) > {X} AND "pop" % 2 = 0', ()),       # hybrid: not where QGIS stops on an empty geometry
    ('length($geometry) > 500', ()),
]
# (old subset, combine operator, expression, tags that must write it): under the NOT of AND NOT an
# empty geometry gives NOT (NULL AND FALSE), TRUE in SQL where QGIS stops on the NaN
GEOM_COMBINED_CASES = [
    (None, 'AND NOT', f'x_min($geometry) > {X}', BOUNDS),
    (None, 'AND NOT', f'x_min($geometry) > {X} AND "pop" > 3', ()),
    ('"pop" > 2', 'AND NOT', f'x_min($geometry) > {X} AND "pop" > 3', ()),
    ('"pop" > 2', 'AND NOT', f'x_min($geometry) < {X}', BOUNDS),
    ('"pop" > 2', 'OR', f'x_min($geometry) > {X}', BOUNDS),
    ('"pop" > 2', 'OR', f'x_min($geometry) > {X} AND "pop" < 5', BOUNDS),
    ('"pop" > 2', 'AND', f'x_min($geometry) > {X}', BOUNDS),
]
# The defect of 2026-11-18 as found in the dock (refilter_path): functions of the geometry no source runs
GEOM_REFILTER_PAIRS = [
    ('bounds_width($geometry) > 1', 'bounds_width($geometry) > 100'),
    ('num_points($geometry) > 1', 'num_points($geometry) > 3'),
    ('$area > 1', '$area > 1000'),
    ('$length > 1', '$length > 500'),
]
POINTS = [
    (1, 1, 'POINT (700123.456789 6600234.5678)'), (2, 2, 'POINT (700500 6600500)'),
    (3, 3, 'POINT (700777.125 6600111.875)'), (4, 4, 'POINT (700499.99999999994 6600500.0000000001)'),
    (5, 1, 'POINT EMPTY'), (6, 6, None), (7, 7, 'POINT (700900.3 6600900.7)'),
    (8, 8, 'POINT (700050.05 6600950.95)'),
]
# GDAL writes a multipoint into a layer of points (with a warning), QGIS reads it as it is
GPKG_POINTS = POINTS + [(9, 9, 'MULTIPOINT ((700100 6600100),(700900.5 6600800.25))')]
PG_ANY_POINTS = GPKG_POINTS + [
    (10, 10, 'MULTIPOINT ((700600 6600400))'), (11, 11, 'MULTIPOINT (EMPTY,(700700 6600700))'),
    (12, 12, 'MULTIPOINT ((700300 6600300),EMPTY)'), (13, 13, 'POINT Z (700400 6600600 12)'),
]
LINES = [
    (1, 1, 'MULTILINESTRING ((700000.5 6600000.25,700300.75 6600400.125))'),
    (2, 2, 'MULTILINESTRING ((700400 6600400,700410 6600410,700420 6600400))'),
    (3, 3, 'MULTILINESTRING ((700100 6600900,700900 6600100),(700950.5 6600950.5,700990 6600990))'),
    (4, 4, 'MULTILINESTRING EMPTY'), (5, 5, None),
    (6, 6, 'MULTILINESTRING ((700123.456789 6600234.5678,700800 6600800))'),
]
PG_ANY_LINES = LINES + [
    (7, 7, 'CIRCULARSTRING (700000 6600000,700500.5 6600400.25,701000 6600000.5)'),
    (8, 8, 'COMPOUNDCURVE ((700200 6600200,700300 6600200),CIRCULARSTRING (700300 6600200,700350 6600250.5,'
           '700400 6600200))'),
    (9, 9, 'LINESTRING (700600.5 6600600.5,700700 6600100)'),
]
POLYGONS = [
    (1, 1, 'MULTIPOLYGON (((700000 6600000,700600 6600000,700600 6600600,700000 6600600,700000 6600000),'
           '(700100 6600100,700200 6600100,700200 6600200,700100 6600100)))'),
    (2, 2, 'MULTIPOLYGON (((700400 6600400,700410 6600400,700410 6600410,700400 6600400)),'
           '((700900.5 6600900.5,700950 6600900.5,700950 6600950,700900.5 6600900.5)))'),
    (3, 3, 'MULTIPOLYGON (((700100 6600100,700200 6600100,700200 6600200,700100 6600200,700100 6600100),'
           '(700600 6600600,700700 6600600,700700 6600700,700600 6600600)))'),     # a hole outside its shell
    (4, 4, 'MULTIPOLYGON EMPTY'), (5, 5, None),
]
PG_ANY_POLYGONS = POLYGONS + [
    (6, 6, 'CURVEPOLYGON (CIRCULARSTRING (700300 6600300,700500.5 6600333.25,700300 6600300))'),
    # a hole outside the shell: ST_XMax 700800, QGIS 700600 (PostGIS bounds every ring of a curve polygon)
    (7, 7, 'CURVEPOLYGON (CIRCULARSTRING (700000 6600000,700600 6600000,700000 6600000),'
           '(700700 6600700,700800 6600700,700800 6600800,700700 6600700))'),
]


def write_geo_file(path, driver_name, layer_name, geometry_type, rows):
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(2154)
    source = ogr.GetDriverByName(driver_name).CreateDataSource(path)
    layer = source.CreateLayer(layer_name, srs, geometry_type)
    for name in ('id', 'pop'):
        layer.CreateField(ogr.FieldDefn(name, ogr.OFTInteger))
    for key, pop, wkt in rows:
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetField('id', key)
        feature.SetField('pop', pop)
        if wkt:
            feature.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
        layer.CreateFeature(feature)
    source = None


def postgres_geo_layers(dsn):
    """Typed columns, then one generic column read as points, lines and polygons (arcs, multipoints)."""
    from qgis.core import Qgis
    connection = QgsProviderRegistry.instance().providerMetadata('postgres').createConnection(dsn, {})
    any_points = PG_ANY_POINTS
    if Qgis.QGIS_VERSION_INT < 40000:  # $x of an empty multipoint crashes QGIS 4.2.3 (3.44.15: 0)
        any_points = any_points + [(14, 14, 'MULTIPOINT EMPTY')]
    layers = []
    for table, column_type, wkb, rows, tags in (
            ('fm_geo_pts', 'geometry(Point, 2154)', 'Point', POINTS, {'pg', 'pg_pts'}),
            ('fm_geo_lines', 'geometry(MultiLineString, 2154)', 'MultiLineString', LINES, {'pg'}),
            ('fm_geo_polys', 'geometry(MultiPolygon, 2154)', 'MultiPolygon', POLYGONS, set()),
            ('fm_geo_any_pts', 'geometry', 'Point', any_points, {'pg', 'pg_pts'}),
            ('fm_geo_any_lines', 'geometry', 'LineString', PG_ANY_LINES, {'pg'}),
            ('fm_geo_any_polys', 'geometry', 'Polygon', PG_ANY_POLYGONS, set())):
        connection.executeSql(f'DROP TABLE IF EXISTS public.{table}')
        connection.executeSql(f'CREATE TABLE public.{table} (id integer PRIMARY KEY, pop integer, geom {column_type})')
        values = ', '.join('({}, {}, {})'.format(key, pop, "ST_GeomFromText('{}', 2154)".format(wkt) if wkt else 'NULL')
                           for key, pop, wkt in rows)
        connection.executeSql(f'INSERT INTO public.{table} VALUES {values}')  # nosec B608 - test data
        uri = f"{dsn} key='id' srid=2154 type={wkb} table=\"public\".\"{table}\" (geom)"
        layers.append((f'postgres {table}', QgsVectorLayer(uri, table, 'postgres'), 'postgresql', tags))
    return layers


def geo_layers(work):
    layers = []
    for name, wkb, rows, tags in (('pts', ogr.wkbPoint, GPKG_POINTS, {'gpkg_pts'}),
                                  ('lines', ogr.wkbMultiLineString, LINES, set()),
                                  ('polys', ogr.wkbMultiPolygon, POLYGONS, set()),
                                  ('curves', ogr.wkbCompoundCurve, [(1, 1, 'COMPOUNDCURVE ((700200 6600200,'
                                                                    '700300 6600200))'), (2, 2, None)], set())):
        path = os.path.join(work, f'geo_{name}.gpkg')
        write_geo_file(path, 'GPKG', name, wkb, rows)
        layers.append((f'gpkg {name}', QgsVectorLayer(f'{path}|layername={name}', name, 'ogr'), 'spatialite', tags))
    path = os.path.join(work, 'geo_pts.shp')
    write_geo_file(path, 'ESRI Shapefile', 'geo_pts', ogr.wkbPoint, POINTS)
    layers.append(('shp pts', QgsVectorLayer(path, 'geo_pts', 'ogr'), 'ogr', set()))
    return layers


def geometry_path(label, layer, provider_type, tags):
    """Geometric functions written by the translation, then through the plugin's entry."""
    from filter_mate.adapters.qgis.native_filter_translation import translate_for_layer
    for text, required in GEOM_CASES:
        layer.setSubsetString('')
        name = f"{label}: {text}"
        try:
            expected = reference(layer, text, errors_drop=True)
            result = translate_for_layer(layer, text)
        except Exception as exc:
            traceback.print_exc()
            report('FAIL', name, f"raised {type(exc).__name__}: {exc}")
            continue
        must = bool(tags & set(required))
        if result is None or result.status.value != 'FULL':
            reason = 'no dialect' if result is None else f"{result.status.value}: {result.reason}"
            report('FAIL' if must else 'SKIP', name, f"not written ({reason})")
            continue
        accepted = layer.setSubsetString(result.sql)
        got = keys(layer) if accepted else None
        layer.setSubsetString('')
        status = 'PASS' if got == expected else 'FAIL'
        if not must:
            status = 'FAIL'  # written where it was not measured equal
        report(status, name, f"sql={result.sql!r:.240} expected={expected} got={got} accepted={accepted}")
    for text, required in GEOM_EXECUTOR_CASES:
        layer.setSubsetString('')
        expected = reference(layer, text, errors_drop=True)
        written, subset, got = run_executor(layer, provider_type, text)
        must = bool(tags & set(required))
        status = ('PASS' if got == expected else 'FAIL') if written else ('FAIL' if must else 'OLD')
        report(status, f"{label} executor: {text}", f"subset={subset!r:.240} expected={expected} got={got}")
    for old, operator, text, required in GEOM_COMBINED_CASES:
        layer.setSubsetString('')
        expected = combined_reference(layer, old, operator, text, errors_drop=True)
        written, subset, got = run_executor(layer, provider_type, text, old, operator)
        must = bool(tags & set(required))
        status = ('PASS' if got == expected else 'FAIL') if written else ('FAIL' if must else 'OLD')
        report(status, f"{label} combined {operator}: {old} / {text}",
               f"subset={subset!r:.240} expected={expected} got={got}")
    refilter_path(label, layer, provider_type, GEOM_REFILTER_PAIRS, errors_drop=True)


def set_variables(layers):
    from qgis.core import QgsProject
    project = QgsProject.instance()
    project.setTitle(PROJECT_TITLE)
    for name, value in VARIABLES.items():
        QgsExpressionContextUtils.setProjectVariable(project, name, value)
    QgsExpressionContextUtils.setGlobalVariable('fm_gv', 'route')
    for _, layer, *_ in layers:
        QgsExpressionContextUtils.setLayerVariable(layer, 'fm_lv', '7')


def main():
    work = tempfile.mkdtemp(prefix='fm_native_')
    plugins = os.path.join(work, 'plugins')
    shutil.copytree(REPO, os.path.join(plugins, PACKAGE), ignore=shutil.ignore_patterns(*EXCLUDED))
    sys.path.insert(0, plugins)
    sys.path.append(os.path.join(QgsApplication.pkgDataPath(), 'python', 'plugins'))
    from qgis.core import Qgis
    print(f"INFO  QGIS {Qgis.QGIS_VERSION}, plugin copied from {REPO}", flush=True)

    gpkg_path, shp_path = os.path.join(work, 'lieux.gpkg'), os.path.join(work, 'lieux.shp')
    write_file(gpkg_path, 'GPKG', 'lieux')
    write_file(shp_path, 'ESRI Shapefile', 'lieux')
    nocase_path = os.path.join(work, 'nocase.gpkg')
    write_nocase_gpkg(nocase_path)
    geojson_path, fgb_path = os.path.join(work, 'lieux.geojson'), os.path.join(work, 'lieux.fgb')
    write_file(geojson_path, 'GeoJSON', 'lieux')
    write_file(fgb_path, 'FlatGeobuf', 'lieux')  # spatial index: features reordered, FIDs too
    layers = [('gpkg', QgsVectorLayer(f'{gpkg_path}|layername=lieux', 'lieux_gpkg', 'ogr'), 'spatialite'),
              ('gpkg nocase', QgsVectorLayer(f'{nocase_path}|layername=nocase', 'nocase', 'ogr'), 'spatialite'),
              ('shp', QgsVectorLayer(shp_path, 'lieux_shp', 'ogr'), 'ogr'),
              ('geojson', QgsVectorLayer(geojson_path, 'lieux_geojson', 'ogr'), 'ogr'),
              ('fgb', QgsVectorLayer(fgb_path, 'lieux_fgb', 'ogr'), 'ogr')]
    dsn = os.environ.get('FM_PG_DSN')
    if dsn:
        layers += [(label, layer, 'postgresql') for label, layer in postgres_layers(dsn)]
    geometric = geo_layers(work) + (postgres_geo_layers(dsn) if dsn else [])
    set_variables(layers + geometric)
    for label, layer, provider_type in layers:
        print(f"INFO  {label}: valid={layer.isValid()} features={len(keys(layer))}", flush=True)
        try:
            compare(label, layer)
            executor_path(label, layer, provider_type)
            hybrid_path(label, layer, provider_type)
            if provider_type == 'ogr':
                text_path(label, layer, provider_type)
            if provider_type in ('ogr', 'spatialite'):
                fallback_path(label, layer, provider_type)
        except Exception as exc:
            traceback.print_exc()
            report('FAIL', f"{label} raised {type(exc).__name__}: {exc}")
    for label, layer, provider_type, tags in geometric:
        print(f"INFO  {label}: valid={layer.isValid()} features={len(keys(layer))} wkbType={layer.wkbType()}",
              flush=True)
        try:
            geometry_path(label, layer, provider_type, tags)
        except Exception as exc:
            traceback.print_exc()
            report('FAIL', f"{label} raised {type(exc).__name__}: {exc}")
    try:
        long_key_lists(work)
        refused_lists()
    except Exception as exc:
        traceback.print_exc()
        report('FAIL', f"long keys raised {type(exc).__name__}: {exc}")
    QgsExpressionContextUtils.removeGlobalVariable('fm_gv')

    failed = results.count('FAIL')
    print(f"\n{results.count('PASS')} passed, {failed} failed, {results.count('SKIP')} left to QGIS, "
          f"{results.count('OLD')} through the former conversion (QGIS {Qgis.QGIS_VERSION})", flush=True)
    shutil.rmtree(work, ignore_errors=True)
    sys.stdout.flush()
    os._exit(1 if failed else 0)  # skip the QGIS teardown, it may crash on exit


if __name__ == '__main__':
    main()
