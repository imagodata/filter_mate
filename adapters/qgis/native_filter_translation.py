"""QGIS attribute predicate to the native SQL of a database or file layer.

Reads the expression tree and the field types in QGIS, the writing itself is
``filtermate_core.filter.native_dialect`` (pure). The translation reads no
feature. A hybrid subset (:func:`subset_for_layer` with ``evaluate``) reads the
layer's features, or those of a copy of it without its subset, to let QGIS
evaluate what is not translated; the layer is never modified.
"""
import logging

try:
    from ...filtermate_core.filter.server_dialect import TranslationStatus, Unsupported
    from ...filtermate_core.filter.native_dialect import (
        BOOL, GEOMETRY_MIN_QGIS, GEOPACKAGE, HYBRID_MAX_KEYS, INT, OGR_SQL, OTHER, POSTGIS, POSTGRESQL, REAL, SQLITE, TEXT,
        NativeGeometry, NativeTranslation, hybrid_sql, key_reference, referenced_variables, translate_native,
        uses_geometry,
    )
    from ...filtermate_core.filter.pk_formatter import is_null_value
except ImportError:  # plugin root on sys.path in pure unit tests
    from filtermate_core.filter.server_dialect import TranslationStatus, Unsupported
    from filtermate_core.filter.native_dialect import (
        BOOL, GEOMETRY_MIN_QGIS, GEOPACKAGE, HYBRID_MAX_KEYS, INT, OGR_SQL, OTHER, POSTGIS, POSTGRESQL, REAL, SQLITE, TEXT,
        NativeGeometry, NativeTranslation, hybrid_sql, key_reference, referenced_variables, translate_native,
        uses_geometry,
    )
    from filtermate_core.filter.pk_formatter import is_null_value

try:
    from ...filtermate_core.domain.layer_facts import layer_features, provider_key_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import layer_features, provider_key_of

logger = logging.getLogger('FilterMate.NativeFilterTranslation')

MAX_EXPRESSION_LENGTH = 65536

# Dialects whose writing was compared with QGIS itself on real layers
# (tests/qgis_headless/check_native_translation.py): only those replace the
# former conversion. PostgreSQL since 2026-11-12, checked on PostGIS in a UTF-8
# and in a C database (QGIS 4.2.3 and 3.44.15).
APPLIED_DIALECTS = (SQLITE, OGR_SQL, POSTGRESQL)

# A hybrid subset evaluates every feature of the layer in QGIS (Python loop, stopped between two blocks of
# features when the task is canceled): beyond this count, or when the count is unknown, the former conversion
# is kept.
HYBRID_MAX_FEATURES = 1_000_000

# Features read between two looks at the cancellation of the task (as its other long readings, filter_task)
CANCEL_CHECK_INTERVAL = 100

# Functions of QGIS that read the feature id (or the selection, made of feature ids)
_FEATURE_ID_FUNCTIONS = frozenset(('$id', 'is_selected', 'num_selected', 'get_feature_by_id', 'feature_id',
                                   '$currentfeature'))
# Variables of QGIS that give the feature id (``@id``, and ``@feature``: ``$id`` of ``attribute(@feature, ...)``)
_FEATURE_ID_VARIABLES = frozenset(('id', 'feature'))
# Functions that read a layer, possibly the layer of the context (``@layer``), through its subset: on the layer
# itself, not on the copy the keys are read on (``get_feature(@layer, 'id', 5)``, ``layer_property(@layer,
# 'feature_count')``, ``overlay_*(@layer, ...)``, ``eval()`` of a text that may hold any of these).
_LAYER_READING_FUNCTIONS = frozenset((
    'get_feature', 'get_feature_by_id', 'layer_property', 'eval', 'eval_template', 'overlay_intersects',
    'overlay_contains', 'overlay_crosses', 'overlay_disjoint', 'overlay_equals', 'overlay_touches',
    'overlay_within', 'overlay_nearest'))

# OGR storages whose attribute filter is run by SQLite, and by the OGR SQL engine.
# Any other storage (a database or a service opened through OGR) is not translated.
_SQLITE_STORAGES = ('gpkg', 'sqlite')
_OGR_SQL_STORAGES = ('esri shapefile', 'mapinfo file', 'geojson', 'geojsonseq', 'flatgeobuf')
# OGR SQL storages whose texts reach the engine as UTF-8 (measured, GDAL 3.10 and 3.12): LIKE's _
# and % match characters there. MapInfo hands over the bytes of its charset (_ matches one byte).
_UTF8_TEXT_STORAGES = ('esri shapefile', 'geojson', 'flatgeobuf')

# QVariant.Type / QMetaType.Type ids (the same numbers in Qt 5 and Qt 6).
_BOOL_ID, _INT_IDS, _DOUBLE_ID, _STRING_ID = 1, (2, 3, 4, 5), 6, 10
_POSTGRES_TEXT = ('text', 'varchar')
# PostgreSQL server encodings that hold neither the long s (U+017F) nor the Kelvin sign (U+212A)
_NO_OTHER_CASES = ('LATIN1', 'LATIN2', 'LATIN9', 'WIN1250', 'WIN1251', 'WIN1252')
_SERVER_ENCODINGS = {}  # connection info of the layer -> server_encoding, read once per session
_NOT_PLAIN_TEXT = ('json', 'jsonb')


def native_dialect_for_layer(layer):
    """``postgresql``, ``sqlite``, ``ogr_sql``, or None when the subset is not native SQL we write."""
    try:
        provider = (provider_key_of(layer) or '').lower()
        if provider == 'postgres':
            return POSTGRESQL
        if provider == 'spatialite':
            return SQLITE
        if provider == 'ogr':
            storage = (layer.dataProvider().storageType() or '').lower()
            if storage in _SQLITE_STORAGES:
                return SQLITE
            if storage in _OGR_SQL_STORAGES:
                return OGR_SQL
    except Exception as exc:  # nosec B110 - deleted layer, provider without storage type
        logger.debug('No native dialect: %s', exc)
    return None


def _type_id(field):
    value = field.type()
    value = getattr(value, 'value', value)  # a Qt 6 enum
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def field_types(fields, dialect):
    """Type of each field for ``native_dialect``: int, real, text, bool or other."""
    types = {}
    for field in fields:
        type_id = _type_id(field)
        name = (field.typeName() or '').lower()
        if type_id in _INT_IDS:
            kind = INT
        elif type_id == _DOUBLE_ID:
            kind = REAL
        elif type_id == _BOOL_ID:
            kind = BOOL
        elif type_id == _STRING_ID and name not in _NOT_PLAIN_TEXT and (
                dialect != POSTGRESQL or name in _POSTGRES_TEXT):
            # PostgreSQL: char(n) is padded, citext ignores case, uuid / enum are not texts
            kind = TEXT
        else:
            kind = OTHER
        types[field.name()] = kind
    return types


def case_sensitive_like(layer):
    """Whether the OGR SQL LIKE of ``layer``'s source keeps the case of texts and reads characters.

    OGR SQL compares texts with = and IN without their case. Its LIKE keeps
    the case from GDAL 3.1 on, unless the configuration option
    OGR_SQL_LIKE_AS_ILIKE is set, and its _ and % match characters where the
    texts are read as UTF-8 (Shapefile, GeoJSON, FlatGeobuf; measured with
    GDAL 3.10 and 3.12).
    """
    try:
        if native_dialect_for_layer(layer) != OGR_SQL:
            return False
        if (layer.dataProvider().storageType() or '').lower() not in _UTF8_TEXT_STORAGES:
            return False
        from osgeo import gdal
        if int(gdal.VersionInfo('VERSION_NUM')) < 3010000:
            return False
        option = gdal.GetConfigOption('OGR_SQL_LIKE_AS_ILIKE')
        # CPLTestBool: any value but NO / FALSE / OFF / 0 sets it
        return option is None or option.strip().upper() in ('NO', 'FALSE', 'OFF', '0')
    except Exception as exc:  # nosec B110 - no GDAL information: texts stay to the former conversion
        logger.debug('OGR SQL LIKE not known to keep the case: %s', exc)
        return False


def server_encoding(layer):
    """``server_encoding`` of the PostgreSQL database of ``layer`` (``UTF8``, ``LATIN1``...), '' when not read.

    Asked once per connection through the provider connection of QGIS, and
    kept for the session: the encoding of a database does not change.
    """
    try:
        uri = layer.dataProvider().uri()
        key = uri.connectionInfo(False)
        if key not in _SERVER_ENCODINGS:
            from qgis.core import QgsProviderRegistry
            connection = QgsProviderRegistry.instance().providerMetadata('postgres').createConnection(uri.uri(False), {})
            rows = connection.executeSql('SHOW server_encoding')
            _SERVER_ENCODINGS[key] = str(rows[0][0]).strip().upper()
        return _SERVER_ENCODINGS[key]
    except Exception as exc:  # nosec B110 - no connection, a layer being deleted: the encoding stays unknown
        logger.debug('PostgreSQL server encoding not read: %s', exc)
        return ''


def ilike_other_cases(layer, dialect):
    """Whether an ILIKE of ``layer``'s database is written with the long s and the Kelvin sign.

    Returns:
        True for a UTF-8 database (and for the dialects that do not ask),
        False for an encoding that holds neither character, None when the
        encoding is another one or was not read (``translate_native`` then
        leaves an ILIKE on s or k to QGIS).
    """
    if dialect != POSTGRESQL:
        return True
    encoding = server_encoding(layer)
    if encoding == 'UTF8':
        return True
    return False if encoding in _NO_OTHER_CASES else None


def translate_for_layer(layer, expression, texts_as_like=False):
    """Write ``expression`` for the data source of ``layer``.

    Args:
        layer: Vector layer whose subset string is native SQL.
        expression: QGIS attribute predicate.
        texts_as_like: OGR SQL: write texts compared outside a NOT with LIKE
            when :func:`case_sensitive_like` holds. The subset must then not
            be negated by the caller.

    Returns:
        NativeTranslation, or None when the layer's subset is not a language
        written here (memory, delimited text, web services, other OGR storages).
    """
    dialect = native_dialect_for_layer(layer)
    if dialect is None:
        return None
    if not expression or len(expression) > MAX_EXPRESSION_LENGTH:
        return NativeTranslation(TranslationStatus.NONE, local_expression=expression or '',
                                 reason='Empty or too large expression')
    from qgis.core import QgsExpression
    from .server_filter_translation import _tree
    parsed = QgsExpression(expression)
    if parsed.hasParserError() or parsed.rootNode() is None:
        return NativeTranslation(TranslationStatus.NONE, local_expression=expression,
                                 reason='Invalid attribute expression')
    # Joined and virtual fields are unknown to the source.
    provider = layer.dataProvider()
    fields = provider.fields() if provider is not None else layer.fields()
    try:
        tree = _tree(parsed.rootNode(), extended=True)
    except (Unsupported, RecursionError):
        return NativeTranslation(TranslationStatus.NONE, local_expression=expression,
                                 reason='Expression complexity limit exceeded')
    return translate_native(tree, dialect, field_types(fields, dialect),
                            case_sensitive_like=texts_as_like and case_sensitive_like(layer),
                            variables=constant_variables(layer, referenced_variables(tree)),
                            geometry=native_geometry(layer) if uses_geometry(tree) else None,
                            other_cases=ilike_other_cases(layer, dialect) if 'ILIKE' in expression.upper() else True)


def constant_variables(layer, names):
    """Values of the variables ``names`` that are constants where ``layer`` is filtered.

    Read in the global, project and layer scopes (the innermost that holds a
    name gives its value, as QGIS reads it), kept when QGIS marks the variable
    static and its value is NULL, a boolean, a number or a text. The subset
    is written with these values once: like every FilterMate subset it does
    not follow a later change of a variable (the filter must be applied
    again). A variable of the feature, the map, a layout... is not in these
    scopes and stays unknown (not written). Called from the filter task's
    thread: the scopes are read on the main one.
    """
    if not names:
        return {}
    values = {}
    context = _layer_context(layer)
    scopes = context.scopes()[::-1]
    for name in names:
        scope = next((scope for scope in scopes if scope.hasVariable(name)), None)
        if scope is None or not scope.isStatic(name):
            continue
        value = scope.variable(name)
        if is_null_value(value) or isinstance(value, (bool, int, float, str)):
            values[name] = None if is_null_value(value) else value
    return values


def native_geometry(layer):
    """The geometry column of ``layer`` for the geometric functions written natively, or None.

    PostGIS (PostgreSQL provider) and GeoPackage files read by GDAL, whose
    functions were compared with QGIS; not SpatiaLite (another blob, not
    compared) nor GDAL's SpatiaLite functions on a GeoPackage (only where GDAL
    is built with SpatiaLite). None before QGIS 3.34, where the bounds of an
    empty geometry are 0 and not what the source answers (``GEOMETRY_MIN_QGIS``).
    """
    from qgis.core import Qgis, QgsDataSourceUri, QgsWkbTypes
    try:
        if Qgis.QGIS_VERSION_INT < GEOMETRY_MIN_QGIS:
            return None
        dialect = native_dialect_for_layer(layer)
        provider = layer.dataProvider()
        if dialect == POSTGRESQL:
            source = POSTGIS
        elif dialect == SQLITE and (provider_key_of(layer) or '').lower() == 'ogr' and (
                provider.storageType() or '').lower() == 'gpkg':
            source = GEOPACKAGE
        else:
            return None
        getter = getattr(provider, 'geometryColumnName', None)
        column = getter() if callable(getter) else ''
        if not column and source == POSTGIS:
            column = QgsDataSourceUri(provider.dataSourceUri()).geometryColumn()
        kind = _geometry_kind(layer)
        if not column or kind is None:
            return None
        return NativeGeometry(column, kind, source, QgsWkbTypes.isCurvedType(layer.wkbType()))
    except Exception as exc:  # nosec B110 - deleted layer, provider without a geometry column
        logger.debug('No geometry column for the native translation: %s', exc)
        return None


def _geometry_kind(layer):
    """``point``, ``line`` or ``polygon``: the layer's geometry type (the same numbers in QGIS 3 and 4)."""
    value = layer.geometryType()
    value = getattr(value, 'value', value)  # a Qt 6 enum
    try:
        return {0: 'point', 1: 'line', 2: 'polygon'}.get(int(value))
    except (TypeError, ValueError):
        return None


def listed_values(expression, at_least):
    """``(field, values)`` of an expression that is one list of ``at_least`` values, ``"fid" IN (1, 2, ...)``; None for any
    other expression. The field is None when something else is listed (``$id``)."""
    if expression.count(',') + 1 < at_least:
        return None
    from qgis.core import (
        QgsExpression, QgsExpressionNodeColumnRef, QgsExpressionNodeInOperator, QgsExpressionNodeLiteral)
    parsed = QgsExpression(expression)
    node = None if parsed.hasParserError() else parsed.rootNode()
    if not isinstance(node, QgsExpressionNodeInOperator) or node.isNotIn():
        return None
    listed = node.list().list()
    if len(listed) < at_least or not all(isinstance(item, QgsExpressionNodeLiteral) for item in listed):
        return None
    left = node.node()
    return left.name() if isinstance(left, QgsExpressionNodeColumnRef) else None, [item.value() for item in listed]


def _long_list_subset(layer, expression):
    """A long list of keys of a GeoPackage / SQLite file, written as its targets have it: one JSON literal; None for any
    other expression, and for keys that are neither integers nor texts, as their field.

    2026-12-28: Filter from the rows ticked in EXPLORING wrote the plain list, which GDAL parses at each read. With
    30,000 rows of a GeoPackage ticked, setSubsetString took 3.6 s, each read then 1.1 s, and QGIS stayed frozen 75 s.
    """
    try:
        from ..backends.ogr.expression_builder import (
            KEY_LIST_JSON_THRESHOLD, is_sqlite_storage, json1_available, json_key_clause)
    except ImportError:  # plugin root on sys.path in pure unit tests: the plain list, as before
        return None
    found = listed_values(expression, KEY_LIST_JSON_THRESHOLD + 1)
    if found is None or provider_key_of(layer) != 'ogr' or not (is_sqlite_storage(layer) and json1_available()):
        return None
    name, keys = found
    kind = field_types(layer.dataProvider().fields(), SQLITE).get(name)
    read_as = {INT: int, TEXT: str}.get(kind)
    if read_as is None or not all(type(key) is read_as for key in keys):
        return None
    column = key_reference(name)
    return json_key_clause(column if kind == INT else column + ' COLLATE BINARY', keys, kind == INT)


def native_subset(layer, expression):
    """The native SQL of the WHOLE expression, or None when any part is left to QGIS."""
    return subset_for_layer(layer, expression)


def subset_for_layer(layer, expression, key_name=None, evaluate=False, negated=False, whole_layer=False,
                     is_canceled=None, listed_keys=0):
    """The subset of ``layer`` for ``expression`` in its source's own language.

    Args:
        layer: Vector layer whose subset string is native SQL.
        expression: QGIS attribute predicate.
        key_name: Unique key field of the layer (a field of its source).
        evaluate: Whether a part left untranslated may be evaluated by QGIS
            and replaced by a list of keys. Never when the subset is negated
            (FALSE and NULL differ under NOT).
        whole_layer: Whether those features are read on the whole layer, not
            through its current subset: the new subset is not ANDed with that
            subset (it replaces it, or is ORed with it). Read on a copy of the
            layer without its subset (``_hybrid_subset``).
        is_canceled: The task's ``isCanceled``: a hybrid subset reads every
            feature of the layer, the reading stops when the task is canceled
            (no list then; the task applies nothing).
        listed_keys: Keys already listed in the subset this one is ORed
            with. They count with the new list against ``HYBRID_MAX_KEYS``:
            beyond it no list is written (the provider's ``setSubsetString``
            is quadratic in the keys of the whole subset).
        negated: Whether the subset will be written under NOT (AND NOT). OGR
            SQL gives FALSE to TRUE AND NULL: a translation holding AND, OR or
            NOT is then left to the former conversion, and so are texts (only
            written with LIKE outside any NOT, :func:`case_sensitive_like`),
            and, on every source, a coordinate of the geometry with AND, OR
            or NOT (``NativeTranslation.geometric``).

    Returns:
        The native SQL of the whole expression, else (``evaluate``, SQLite
        and PostgreSQL sources) a hybrid subset that keeps the same features, else None
        (former conversion). Never a subset the subset sanitizer would
        rewrite (safe_set_subset_string runs it on every subset).
    """
    try:
        if native_dialect_for_layer(layer) not in APPLIED_DIALECTS:
            return None
        listed = _long_list_subset(layer, expression)
        if listed is not None and _survives_sanitizer(layer, listed):
            return listed
        # OGR SQL texts are written with LIKE outside any NOT, never under the NOT of AND NOT
        result = translate_for_layer(layer, expression, texts_as_like=not negated)
    except Exception as exc:  # catch-all: the former conversion stays the fallback
        logger.warning('Native translation failed, former conversion used: %s', exc)
        return None
    if result is None:
        return None
    if negated and result.composite and native_dialect_for_layer(layer) == OGR_SQL:
        logger.info('Native SQL left aside: OGR SQL would negate an AND / OR (TRUE AND NULL is FALSE there)')
        return None
    if negated and result.composite and result.geometric:
        # an empty geometry: NOT (NULL AND FALSE) is TRUE, QGIS stops on the NaN and keeps nothing
        logger.info('Native SQL left aside: a coordinate of the geometry under the NOT of AND NOT, with AND / OR')
        return None
    native_sql = result.sql
    if native_sql and not _survives_sanitizer(layer, native_sql):
        logger.info('Native SQL left aside, the subset sanitizer would rewrite it: %s', native_sql[:200])
        native_sql = ''
    if result.status == TranslationStatus.FULL and native_sql:
        return native_sql
    logger.debug('Not fully translated (%s): %s', result.status.value, result.reason)
    if not evaluate:
        return None
    try:
        subset = _hybrid_subset(layer, expression, result, native_sql, key_name, whole_layer, is_canceled,
                               listed_keys)
    except Unsupported as exc:
        logger.info('No hybrid subset for %s: %s', layer.name(), exc)
        return None
    except Exception as exc:  # catch-all: the former conversion stays the fallback
        logger.warning('Hybrid subset failed, former conversion used: %s', exc)
        return None
    if not _survives_sanitizer(layer, subset):
        logger.info('Hybrid subset left aside, the subset sanitizer would rewrite it')
        return None
    return subset


def _survives_sanitizer(layer, sql):
    """Whether ``safe_set_subset_string`` would apply ``sql`` unchanged."""
    try:
        from ...core.filter import sanitize_subset_string
        from ...infrastructure.database.sql_utils import _text_field_names
    except ImportError:  # plugin root on sys.path in pure unit tests
        from core.filter import sanitize_subset_string
        from infrastructure.database.sql_utils import _text_field_names
    return sanitize_subset_string(sql, text_fields=_text_field_names(layer)) == sql


def _is_true(value):
    """``QVariant::toBool`` for the value of a condition (TRUE, FALSE or NULL)."""
    if is_null_value(value):
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    raise Unsupported('A condition gave a value that is not a boolean')


def _hybrid_subset(layer, expression, result, native_sql, key_name, whole_layer=False, is_canceled=None,
                   listed_keys=0):
    """Let QGIS evaluate the expression on each feature, then list keys (``native_dialect.hybrid_sql``).

    Every feature is read and evaluated locally: the provider's own compiled
    filter is not used, it may differ from QGIS (QGIS compiles = on reals
    without the tolerance it applies locally). The key is read on every
    feature: unique and never NULL, or no list.

    2026-11-18: ``whole_layer`` reads the features of a layer that has a subset
    on a copy without it (source_refusal.unfiltered_copy, made and dropped in
    this thread, the task's), in the context of the layer itself: its
    variables, its CRS for ``$area``. A second filter that replaced the first
    one wrote no list (the features were read through the first subset), and
    the former conversion wrote ``bounds_width("geom") > 2``, which SQLite
    refuses, or ``ST_Area("geom") > 100``, planar where the first filter
    measured on the ellipsoid. A copy that cannot be opened, or that lacks a
    field the expression reads (joined, virtual), gives no list: never keys
    read through the subset the new one replaces. The fields are checked on
    the source's before the copy is opened (and counted), and again on the copy.

    ``listed_keys`` (a subset ORed with the new one, with the keys it lists):
    no list when they and the new list exceed ``HYBRID_MAX_KEYS``, checked
    before any feature is read when they alone reach it.
    """
    from qgis.core import QgsExpression, QgsFeatureRequest
    from .main_thread_reads import evaluated, needs_main_thread, on_main_thread
    from .source_capability_probe import feature_count_or_none
    dialect = native_dialect_for_layer(layer)
    if dialect not in (SQLITE, POSTGRESQL):  # OGR SQL: no index on a list, ~5,000 values at most
        raise Unsupported('Hybrid subsets are written for SQLite and PostgreSQL sources only')
    if not result.predicate:
        raise Unsupported('The expression is not a condition')
    if layer.isEditable():
        raise Unsupported('The layer is being edited: its subset cannot change')
    fields = layer.dataProvider().fields()  # the source's fields: the copy's too
    index = fields.indexFromName(key_name) if key_name else -1
    if index < 0:
        raise Unsupported('No key field of the source: {}'.format(key_name))
    key = key_reference(key_name)
    numeric = fields.at(index).isNumeric()

    context = _layer_context(layer)
    whole = QgsExpression(expression)
    native = QgsExpression(result.native_expression) if native_sql else None
    on_main = needs_main_thread(expression, layer.id())  # it looks into a memory layer of the project
    for parsed in filter(None, (whole, native)):
        if parsed.hasParserError() or not (
                on_main_thread(parsed.prepare, context) if on_main else parsed.prepare(context)):
            raise Unsupported('QGIS cannot prepare the expression: {}'.format(parsed.parserErrorString()))
    if native is not None and not result.native_exact:
        # node.dump() wrote a number of the native part differently (1e-30 as 0): its QGIS text is not its SQL
        logger.info('Native part left aside: its QGIS text does not give back its numbers')
        native, native_sql = None, ''
    elif native is not None and set(native.referencedColumns()) != set(result.native_columns):
        # node.dump() writes the fields "null", "true", "false" unquoted: other values
        logger.info('Native part left aside: its QGIS text reads %s, not %s',
                    sorted(native.referencedColumns()), sorted(result.native_columns))
        native, native_sql = None, ''

    if listed_keys >= HYBRID_MAX_KEYS:
        raise Unsupported('{} keys already listed in the subset this one is ORed with'.format(listed_keys))
    names = set(whole.referencedColumns()) | (set(native.referencedColumns()) if native else set())

    # The copy is opened once the key and the expression are known to serve (review of 2026-11-18: without a key it
    # was opened and counted for nothing, a whole count(*) on PostgreSQL; a joined or virtual field, the same)
    source = layer
    if whole_layer and (layer.subsetString() or '').strip():
        _check_expression_for_copy(whole, dialect, layer)
        _check_fields_of_source(layer, fields, names)
        source = _unfiltered_copy(layer)
        if source is None:
            raise Unsupported('The layer cannot be read without its current subset')
    count = feature_count_or_none(source)
    if count is None or count < 0 or count > HYBRID_MAX_FEATURES:
        raise Unsupported('{} features: unknown, or more than the {} evaluated in QGIS'.format(
            count, HYBRID_MAX_FEATURES))

    request = QgsFeatureRequest()
    if not any(parsed.needsGeometry() for parsed in filter(None, (whole, native))):
        request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
    if source is not layer:
        _check_copy_reads_like_layer(layer, source, names, whole)
    if QgsFeatureRequest.ALL_ATTRIBUTES not in names:
        names.add(key_name)
        request.setSubsetOfAttributes(sorted(names), source.fields())

    passing, failing, seen = [], ([] if native is not None else None), set()
    for number, (feature, kept, error) in enumerate(evaluated(
            whole, context, layer_features(_own_reading(source), request), on_main)):
        if is_canceled is not None and number % CANCEL_CHECK_INTERVAL == 0 and is_canceled():
            raise Unsupported('The task was canceled after {} features'.format(number))
        value = feature[key_name]
        if is_null_value(value) or value in seen:
            raise Unsupported('The key {} is NULL or repeated'.format(key_name))
        seen.add(value)
        kept = _is_true(kept)
        if error is not None:
            raise Unsupported('QGIS cannot evaluate the expression: {}'.format(error))
        in_native = True
        if native is not None:
            context.setFeature(feature)
            in_native = _is_true(native.evaluate(context))
            if native.hasEvalError():
                raise Unsupported('QGIS cannot evaluate the native part: {}'.format(native.evalErrorString()))
        if kept and not in_native:
            raise Unsupported('The native part rejects a feature the expression keeps')
        if kept:
            passing.append(value)
        elif failing is not None and in_native:
            failing.append(value)
    subset = hybrid_sql(native_sql, passing, failing, key, numeric, dialect, already_listed=listed_keys,
                        json_lists=_hybrid_json_lists(layer, dialect, passing, failing))
    logger.info('Hybrid subset for %s: %d kept, %s excluded by QGIS from the native part (%s)%s', layer.name(),
                len(passing), 'no native part' if failing is None else len(failing), result.reason,
                ', read without its subset' if source is not layer else '')
    return subset


def _hybrid_json_lists(layer, dialect, passing, failing) -> bool:
    """Long key lists of a GeoPackage / SQLite subset go as one JSON literal (json_each): a plain IN list of
    50,000 keys froze the main thread 11 s and slowed every read to seconds (audit of 2026-11-24)."""
    if dialect != SQLITE:
        return False
    try:
        from ..backends.ogr.expression_builder import KEY_LIST_JSON_THRESHOLD, is_sqlite_storage, json1_available
    except ImportError:  # plugin root on sys.path in pure unit tests: the plain list, as before
        return False
    try:
        long = len(passing) > KEY_LIST_JSON_THRESHOLD or len(failing or []) > KEY_LIST_JSON_THRESHOLD
    except TypeError:
        return False
    if not long:
        return False
    try:
        return bool(is_sqlite_storage(layer) and json1_available())
    except Exception:  # the plain list, as before
        logger.debug('Hybrid JSON key list not probed', exc_info=True)
        return False


def _unfiltered_copy(layer):
    """source_refusal.unfiltered_copy (a module of the backends, imported where it is read)."""
    try:
        from ..backends.source_refusal import unfiltered_copy
    except ImportError:  # plugin root on sys.path in pure unit tests
        from adapters.backends.source_refusal import unfiltered_copy
    return unfiltered_copy(layer)


def _layer_context(layer):
    """source_refusal.layer_context: read on the main thread for a worker."""
    try:
        from ..backends.source_refusal import layer_context
    except ImportError:  # plugin root on sys.path in pure unit tests
        from adapters.backends.source_refusal import layer_context
    return layer_context(layer)


def _own_reading(layer):
    """source_refusal.own_reading: a layer joined to a memory layer is not read in the project by a worker."""
    try:
        from ..backends.source_refusal import own_reading
    except ImportError:  # plugin root on sys.path in pure unit tests
        from adapters.backends.source_refusal import own_reading
    return own_reading(layer)


def _check_expression_for_copy(whole, dialect, layer):
    """Refuse, before the copy is opened, an expression its features would not give the layer's answer to.

    The feature id of a PostgreSQL layer is a number its provider gives each
    feature (the key itself only for one integer column): it may be another
    one in the copy, so nothing that reads it (``$id``, ``@id``,
    ``feature_id()``, ``$currentfeature``, ``@feature``, ``is_selected()``,
    ``get_feature_by_id``...) is evaluated there. The same for a SQLite or
    GeoPackage layer whose identifier is not a column of its table (a view
    without a first integer column: ids 0, 1, 2... that change under a filter,
    ``primaryKeyAttributes()`` empty); with an identifier that is the key
    column, the copy gives the same ids and ``is_selected()`` reads the
    selection of the layer of the context, the layer itself (measured,
    check_native_translation.selected_path). An aggregate (``mean("pop")``)
    is computed by QGIS on the layer of the context, through its subset,
    while the keys would come from the whole layer: the first filter
    aggregates the whole layer, so no list mixes the two. Likewise a function
    that reads a layer, possibly the layer of the context (``get_feature``,
    ``overlay_*``, ``layer_property``, ``eval``), whatever the source (reviews
    of 2026-11-18). The functions are those of the expression tree: a field
    named ``mean`` or a text ``'is_selected'`` is none.
    """
    from qgis.core import QgsExpression
    functions = set(whole.referencedFunctions())
    index_of = QgsExpression.functionIndex
    all_functions = QgsExpression.Functions()
    aggregates = sorted(name for name in functions if index_of(name) >= 0
                        and 'Aggregates' in all_functions[index_of(name)].groups())
    if aggregates:
        raise Unsupported('An aggregate is read through the subset of the layer: {}'.format(', '.join(aggregates)))
    reading = sorted(functions & _LAYER_READING_FUNCTIONS)
    if reading:
        raise Unsupported('A function reads a layer through its subset: {}'.format(', '.join(reading)))
    if (functions & _FEATURE_ID_FUNCTIONS or whole.referencedVariables() & _FEATURE_ID_VARIABLES) and \
            not _feature_ids_follow_the_key(layer, dialect):
        raise Unsupported('The feature id of this layer is not its key: another number in a copy')


def _feature_ids_follow_the_key(layer, dialect):
    """Whether the feature id of ``layer`` is a column of its table, so the same on a copy without its subset.

    Never for PostgreSQL (its provider numbers the features, whatever the key). SQLite and GeoPackage: when the
    layer has a primary key column, the id is that column; without one the ids count the rows in the order read.
    """
    if dialect != SQLITE:
        return False
    try:
        return len(layer.primaryKeyAttributes()) > 0
    except Exception as exc:  # nosec B110 - a provider that does not say: the id is not known to be a column
        logger.debug('Primary key of %s not read: %s', layer.name(), exc)
        return False


def _check_fields_of_source(layer, source_fields, names):
    """Refuse, before the copy is opened and counted, a field the source does not give as the layer does.

    A joined or virtual field is not a field of the source: the copy has no such field. Each name must be at the
    same index among the layer's fields as among the source's (the expression is prepared in the layer's context).
    """
    from qgis.core import QgsFeatureRequest
    layer_fields = layer.fields()
    if QgsFeatureRequest.ALL_ATTRIBUTES in names:
        if list(layer_fields.names()) != list(source_fields.names()):
            raise Unsupported('The layer has fields its source has not (joined, virtual)')
        return
    for name in names:
        index = layer_fields.indexFromName(name)
        if index < 0 or source_fields.indexFromName(name) != index:
            raise Unsupported('The field {} is not a field of the source, as of the layer'.format(name))


def _check_copy_reads_like_layer(layer, copy, names, whole):
    """Refuse a copy without subset whose features the expression would not read as the layer's.

    The expression is prepared in the context of the layer: each field is read
    at its index among the layer's fields, which the copy's must give back
    (a joined or virtual field is not in the copy). Its geometry must be of
    the layer's type (a URI read back without its geometry column would give
    none).
    """
    from qgis.core import QgsFeatureRequest
    if whole.needsGeometry() and copy.wkbType() != layer.wkbType():
        raise Unsupported('The source gives another geometry than the layer: {}'.format(copy.wkbType()))
    layer_fields, copy_fields = layer.fields(), copy.fields()
    if QgsFeatureRequest.ALL_ATTRIBUTES in names:
        if list(layer_fields.names()) != list(copy_fields.names()):
            raise Unsupported('The layer has fields its source has not (joined, virtual)')
    else:
        for name in names:
            index = layer_fields.indexFromName(name)
            if index < 0 or copy_fields.indexFromName(name) != index:
                raise Unsupported('The field {} is not read in the source as in the layer'.format(name))


__all__ = ['constant_variables', 'field_types', 'native_dialect_for_layer', 'native_geometry', 'native_subset',
           'subset_for_layer', 'translate_for_layer']
