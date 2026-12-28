"""
Attribute Filter Executor

Specialized class for attribute-based filtering operations.
Extracted from FilterEngineTask as part of Phase E13 refactoring (January 2026).

Responsibilities:
- QGIS expression processing and validation
- SQL conversion (PostgreSQL, Spatialite, OGR)
- Feature ID expression building
- Expression combination logic

Location: core/tasks/executors/attribute_filter_executor.py
"""

import logging
import re
from typing import Optional, Tuple, List, Any, Callable

from qgis.core import (
    QgsExpression,
    QgsFeature,
    QgsVectorLayer
)

# Import constants
from ....infrastructure.constants import (
    PROVIDER_POSTGRES, PROVIDER_SPATIALITE
)

# Import utilities
from ....infrastructure.utils import safe_set_subset_string
try:
    from ....filtermate_core.filter.sql_quotes import has_comparison_operator, mask_quoted
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.filter.sql_quotes import has_comparison_operator, mask_quoted

try:
    from ....filtermate_core.domain.layer_facts import name_of, provider_key_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import name_of, provider_key_of

logger = logging.getLogger('FilterMate.Tasks.AttributeFilterExecutor')

# What only QGIS reads in an expression: $id, $area, @layer_name... (looked for outside quotes)
_QGIS_ONLY_RE = re.compile(r'[$@]\w')
# The field of a list of keys, or of one key (adapters.native_filter.choice.key_expression)
_KEY_CHOICE_RE = re.compile(r'\s*\(?\s*"((?:[^"]|"")+)"\s+(?:=|IN\s*\()\s*')
# Rows times keys a layer in memory compares at each read: 1.1 to 2.5 s of them (``_compared_list_refusal``)
MOST_COMPARISONS = 100_000_000


def _probe():
    """adapters.qgis.source_capability_probe, imported where it is read."""
    try:
        from ....adapters.qgis import source_capability_probe
    except ImportError:  # loaded outside the plugin package (unit tests)
        from adapters.qgis import source_capability_probe
    return source_capability_probe


def _key_lists():
    """adapters.backends.ogr.expression_builder, which bounds the key lists of the files, imported where it is read."""
    try:
        from ....adapters.backends.ogr import expression_builder
    except ImportError:  # loaded outside the plugin package (unit tests)
        from adapters.backends.ogr import expression_builder
    return expression_builder


def translate(context: str, text: str) -> str:
    """``QCoreApplication.translate``; the source text without Qt (or a mocked one)."""
    try:
        from qgis.PyQt.QtCore import QCoreApplication
        translated = QCoreApplication.translate(context, text)
    except Exception:  # nosec B110 - untranslated message without Qt (unit tests)
        return text
    return translated if isinstance(translated, str) else text


class AttributeFilterExecutor:
    """
    Handles attribute-based filtering operations.

    Responsibilities:
    - Expression validation and processing
    - SQL dialect conversion (QGIS → PostgreSQL/Spatialite/OGR)
    - Feature ID expression building

    Extracted from FilterEngineTask (lines 899-987, 1265-1410) in Phase E13.

    Example:
        executor = AttributeFilterExecutor(
            layer=source_layer,
            provider_type='postgresql',
            primary_key='id',
            table_name='my_table'
        )

        success, expression = executor.process_qgis_expression("population > 1000")
        if success:
            executor.apply_filter(expression)
    """

    def __init__(
        self,
        layer: QgsVectorLayer,
        provider_type: str,
        primary_key: str,
        table_name: Optional[str] = None,
        old_subset: Optional[str] = None,
        combine_operator: str = 'AND',
        task_bridge: Optional[Any] = None,
        geometry_field: Optional[str] = None,
        is_canceled: Optional[Callable[[], bool]] = None
    ):
        """
        Initialize AttributeFilterExecutor.

        Args:
            layer: QGIS vector layer to filter
            provider_type: Provider type (postgresql, spatialite, ogr)
            primary_key: Primary key field name
            table_name: Table/layer name (for PostgreSQL)
            old_subset: Existing subset string (for combination)
            combine_operator: Operator to combine expressions (AND/OR)
            task_bridge: Optional TaskBridge for v3 delegation
            geometry_field: Geometry column of the layer (read from its URI
                when omitted); $geometry and length() of the geometry are
                written against it
            is_canceled: The task's isCanceled, seen by the reading of every
                feature a hybrid subset makes
        """
        self.layer = layer
        self.provider_type = provider_type
        self.primary_key = primary_key
        self.table_name = table_name
        self.old_subset = old_subset
        self.combine_operator = combine_operator
        self.task_bridge = task_bridge
        self.geometry_field = geometry_field
        self.is_canceled = is_canceled
        # Native SQL written by process_qgis_expression -> the QGIS expression it
        # came from: the source-geometry fallbacks evaluate an expression in QGIS,
        # which cannot read GLOB, CAST or COLLATE.
        self.native_origins = {}

        # Get layer field names
        self.field_names = [field.name() for field in layer.fields()]

        logger.debug(
            "AttributeFilterExecutor initialized: "
            f"provider={provider_type}, pk={primary_key}, "
            f"fields={len(self.field_names)}"
        )

    def process_qgis_expression(
        self,
        expression: str
    ) -> Tuple[Optional[str], Optional[bool]]:
        """
        Process and validate a QGIS expression, converting it to appropriate SQL.

        Extracted from FilterEngineTask._process_qgis_expression (lines 1265-1330).

        Args:
            expression: QGIS expression string

        Returns:
            (processed_expression, is_field_expression) or (None, None) if invalid
        """
        # FIXED: Only reject if expression is JUST a field name (no operators)
        # Allow expressions like "HOMECOUNT = 10" or "field > 5"
        # 2026-10-17: isField() alone (the root node is a column reference).
        # The extra "'IN' in expression.upper()" test let "importance",
        # "origine" or "ordre" through, and ( old ) AND ( "importance" )
        # reached the provider (PostgreSQL: argument of AND must be boolean).
        qgs_expr = QgsExpression(expression)
        try:
            from ....filtermate_core.domain.source_capability import classify_layer
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.source_capability import classify_layer
        if classify_layer(self.layer).requires_server_translation:
            from ....adapters.qgis.server_filter_translation import prepare_server_subset
            # A refusal raises before the source executor's ID-list fallback.
            prepare_server_subset(self.layer, expression)
            return expression, False
        if qgs_expr.isField():
            logger.debug(
                f"Rejecting expression '{expression}' - "
                "it's just a field name without comparison"
            )
            return None, None

        if not qgs_expr.isValid():
            logger.warning(f"Invalid QGIS expression: '{expression}'")
            return None, None

        # CRITICAL FIX: Reject "display expressions" that don't return boolean values
        # Display expressions like coalesce("field",'<NULL>') are valid QGIS expressions
        # but they return string/value types, not boolean
        # 2026-10-17: operators searched as words, outside quotes
        # (coalesce("origine", '') held "IN" and "OR").
        has_comparison = has_comparison_operator(expression)

        if not has_comparison:
            # Expression doesn't contain comparison operators - likely a display expression
            logger.debug(
                f"Rejecting expression '{expression}' - "
                "no comparison operators found (display expression, not filter)"
            )
            return None, None

        refusal = self._compared_list_refusal(expression)
        if refusal:
            # Raised as a server's: before the ID-list fallback, which would list the same keys
            try:
                from ....filtermate_core.filter.server_dialect import ServerFilterError
            except ImportError:  # loaded outside the plugin package (unit tests)
                from filtermate_core.filter.server_dialect import ServerFilterError
            raise ServerFilterError(refusal)

        # Add leading space and check for field equality
        expression = " " + expression
        is_field_expression = QgsExpression().isFieldEqualityExpression(expression)

        # Convert to provider-specific SQL. The whole predicate written from its
        # syntax tree for the layer's own source when every part is proven
        # (native_dialect), or the proven part plus the keys QGIS kept for the
        # rest (hybrid); otherwise the former text conversion.
        if self._chooses_by_lost_key(expression):
            return None, None  # the features chosen are listed instead (build_feature_id_expression)
        native = self._native_subset(expression)
        if native is not None:
            self.native_origins[native] = expression.strip()
            expression = native
        elif self.provider_type == PROVIDER_POSTGRES:
            expression = self._convert_to_postgis(expression)
        elif self.provider_type == PROVIDER_SPATIALITE:
            expression = self._convert_to_spatialite(expression)
        # else: OGR providers - keep QGIS expression as-is
        if native is None and self._is_unread_by_file(expression, qgs_expr):
            logger.info(f"'{expression.strip()}' is not read by the file: its features are listed")
            return None, None

        expression = expression.strip()

        # Handle CASE statements
        if expression.startswith("CASE"):
            expression = 'SELECT ' + expression

        return expression, is_field_expression[0] if is_field_expression else False

    def _is_file(self) -> bool:
        """Whether the subset of the layer is read by a file: OGR SQL or SQLite, where a QGIS expression may pass."""
        return provider_key_of(self.layer) in ('ogr', 'spatialite')

    def _chooses_by_lost_key(self, expression: str) -> bool:
        """Whether ``expression`` lists features by a key that no longer tells them apart (keeps_key).

        2026-12-28: the id of a feature copied, then saved, kept both.
        """
        chosen = _KEY_CHOICE_RE.match(expression)
        if chosen is None or chosen.group(1).replace('""', '"') != self.primary_key or not self._is_file():
            return False
        return not _probe().keeps_key(self.layer, self.primary_key)

    def _is_unread_by_file(self, expression: str, parsed: QgsExpression) -> bool:
        """Whether the source would not read ``expression``, the former conversion, as QGIS does.

        2026-12-28: ``$id IN (...)``, what EXPLORING and the panels write for several features of a layer without a
        key, is an error in OGR SQL and a NULL in SQLite: a view of a GeoPackage was left empty without a word. So is
        ``$area``, and a virtual field, which SQLite takes for a text, and OGR SQL for the feature id if named "fid".
        A layer in memory, a text file and a virtual layer read their subset on their own fields alone: a virtual or
        joined field emptied them too.
        """
        if self._is_file() and _QGIS_ONLY_RE.search(mask_quoted(expression)[0]):
            return True
        if not self._is_file() and provider_key_of(self.layer) not in ('memory', 'delimitedtext', 'virtual'):
            return False
        return _probe().reads_beyond_source(self.layer, parsed.referencedColumns())

    def build_feature_id_expression(
        self,
        features_list: List[QgsFeature],
        is_numeric: bool = True
    ) -> Optional[str]:
        """
        Build feature ID expression from feature list.

        Extracted from FilterEngineTask._build_feature_id_expression (lines 1358-1397).

        Args:
            features_list: List of features
            is_numeric: Whether primary key is numeric

        Returns:
            Filter expression string or None
        """
        from ...filter.expression_builder import build_feature_id_expression
        try:
            from ....filtermate_core.filter.expression_combiner import combine_with_old_subset
            from ....filtermate_core.filter.expression_sanitizer import optimize_duplicate_in_clauses
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.expression_combiner import combine_with_old_subset
            from filtermate_core.filter.expression_sanitizer import optimize_duplicate_in_clauses

        try:
            from ....filtermate_core.domain.cross_filter import quote_identifier
            from ....filtermate_core.domain.source_capability import classify_layer
            from ....filtermate_core.filter.pk_formatter import QGIS_EXPRESSION, SQL
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.cross_filter import quote_identifier
            from filtermate_core.domain.source_capability import classify_layer
            from filtermate_core.filter.pk_formatter import QGIS_EXPRESSION, SQL

        # Extract feature IDs
        # CRITICAL FIX: Handle ctid (PostgreSQL internal identifier)
        # 2026-10-17: the values keep their type (the formatter quotes text, a
        # NULL key - None or a null QVariant - is NULL). A key that is no field of
        # the layer ('$id', a legacy 'fid') is the QGIS feature id
        # (filtermate_core.domain.stable_key); the FID of a Shapefile / CSV is its row
        # number, renumbered when the file is edited.
        self.last_refusal = None
        key, is_numeric = self._key_to_list(is_numeric)
        feature_id_key = key != 'ctid' and key not in self.field_names
        if key == 'ctid' or feature_id_key:
            features_ids = [feature.id() for feature in features_list]
        else:
            features_ids = [feature[key] for feature in features_list]

        if not features_ids:
            return None

        capability = classify_layer(self.layer)
        refusal = self._key_list_refusal(capability, feature_id_key, len(features_ids))
        if refusal:
            self.last_refusal = refusal
            logger.warning(refusal)
            return None

        expression = None
        if feature_id_key and provider_key_of(self.layer) in ('memory', 'delimitedtext'):
            # The subset of these providers is a QGIS expression: the feature id is $id
            expression = f'$id IN ({", ".join(str(int(fid)) for fid in features_ids)})'
        elif not feature_id_key and self._is_file():
            lists = _key_lists()  # a long plain list freezes QGIS (KEY_LIST_JSON_THRESHOLD)
            if len(features_ids) > lists.KEY_LIST_JSON_THRESHOLD and lists.is_sqlite_storage(self.layer) \
                    and lists.json1_available():
                expression = lists.json_key_clause(quote_identifier(key), features_ids, is_numeric)

        # Build base IN expression
        if expression is None:
            expression = build_feature_id_expression(
                features_ids=features_ids,
                # In capitals, OGR SQL reads the feature id even next to a field "fid" (feature_ids_refusal)
                primary_key_name='FID' if feature_id_key else key,
                table_name=self.table_name if self.provider_type == PROVIDER_POSTGRES else None,
                provider_type=self.provider_type,
                is_numeric=True if feature_id_key else is_numeric,
                dialect=QGIS_EXPRESSION if capability.subset_is_qgis_expression else SQL,
                in_list_max=capability.in_list_max,
            )

        # Combine with old subset if needed
        if self.old_subset:
            combined = combine_with_old_subset(
                new_expression=expression,
                old_subset=self.old_subset,
                combine_operator=self.combine_operator,
                provider_type=self.provider_type,
                optimize_duplicates_fn=lambda expr: optimize_duplicate_in_clauses(expr)
            )
            return combined

        return expression

    def _key_to_list(self, is_numeric: bool) -> Tuple[str, bool]:
        """The key the features are listed by, and whether its values are numbers.

        The one kept for the layer, but for a file where it no longer tells the features apart (keeps_key, 2026-12-28).
        """
        if not self._is_file() or _probe().keeps_key(self.layer, self.primary_key):
            return self.primary_key, is_numeric
        try:
            from ....filtermate_core.filter.pk_formatter import is_pk_numeric
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.pk_formatter import is_pk_numeric
        choice = _probe().stable_key_for_layer(self.layer)
        if not choice.is_field:
            return '$id', True
        return choice.name, is_pk_numeric(self.layer, choice.name)

    def _key_list_refusal(self, capability, feature_id_key: bool, key_count: int) -> Optional[str]:
        """Why the selected features cannot be listed in the layer's subset (None when they can), 2026-10-17.

        A web service / virtual layer keyed by the QGIS feature id (its ids mean
        nothing to the server, a virtual layer keeps 0 feature), or more keys
        than a web service accepts (SourceCapability.key_list_limit). 2026-12-27:
        or a file where nothing reads the feature id (feature_ids_refusal).
        """
        name = name_of(self.layer)
        if feature_id_key and not capability.lists_feature_ids:
            if capability.is_remote_service:
                return translate(
                    "AttributeFilterExecutor",
                    "{0}: this web service has no unique key field (declared key, id, gml_id, cleabs, "
                    "objectid...), so the selected features cannot be listed for the server."
                ).format(name)
            return translate(
                "AttributeFilterExecutor",
                "{0}: this layer has no unique key field and its feature ids cannot be listed in its filter "
                "(a virtual layer needs a unique id column, its uid)."
            ).format(name)
        if feature_id_key:
            refusal = _probe().feature_ids_refusal(self.layer)
            if refusal:
                return refusal
        limit = capability.key_list_limit if capability.is_remote_service else None
        if limit and key_count > limit:
            return translate(
                "AttributeFilterExecutor",
                "{0}: {1} selected features, more than the {2} sent to a web service. "
                "Narrow the selection or use an attribute filter."
            ).format(name, f"{key_count:,}", f"{limit:,}")
        most = _key_lists().PLAIN_KEY_LIST_MAX if self._is_file() and _probe().reads_ogr_sql(self.layer) else key_count
        if key_count > most:
            # 2026-12-28: as a target of the spatial filter, since an expression the file does not read is listed too
            return translate(
                "AttributeFilterExecutor",
                "{0}: {1} selected features, more than the {2} the filter of this file format can list. "
                "Convert the layer to GeoPackage, then filter again."
            ).format(name, f"{key_count:,}", f"{most:,}")
        return None

    def _compared_list_refusal(self, expression: str) -> Optional[str]:
        """Why a layer QGIS compares with each key cannot list those of ``expression`` (None when it can), 2026-12-28.

        The bound of the targets (PLAIN_KEY_LIST_MAX). OGR refuses a longer list itself, as « SQL Expression Parsing
        Error: memory exhausted ». A layer in memory or a text file takes any list, but each read compares every row with
        every key: 30,000 rows ticked froze QGIS 12 to 16 s a read. The rows of a small one are compared soon enough.
        """
        try:
            from ....adapters.backends.ogr.expression_builder import OGRExpressionBuilder, PLAIN_KEY_LIST_MAX
            from ....adapters.backends.source_refusal import unfiltered_copy
            from ....adapters.qgis.native_filter_translation import listed_values
        except ImportError:  # loaded outside the plugin package (unit tests)
            return None
        listed = listed_values(expression, PLAIN_KEY_LIST_MAX + 1)
        if listed is None or not OGRExpressionBuilder._rescans_key_lists(self.layer):
            return None
        most, count = PLAIN_KEY_LIST_MAX, len(listed[1])
        if provider_key_of(self.layer) != 'ogr':
            # « Replace » compares the rows the filter of now hides too
            whole = unfiltered_copy(self.layer) if self.layer.subsetString() else self.layer
            if whole is not None:
                most = max(most, MOST_COMPARISONS // max(whole.featureCount(), 1))
        if count <= most:
            return None
        return translate(
            "AttributeFilterExecutor",
            "{0}: {1} selected features, more than the {2} this kind of layer can list in its filter. "
            "Narrow the selection, use an attribute filter, or save the layer to a GeoPackage."
        ).format(name_of(self.layer), f"{count:,}", f"{most:,}")

    def combine_with_old_subset(self, expression: str) -> str:
        """
        Combine new expression with existing subset.

        Extracted from FilterEngineTask._combine_with_old_subset (lines 1332-1356).

        Args:
            expression: New filter expression

        Returns:
            Combined expression
        """
        try:
            from ....filtermate_core.filter.expression_combiner import combine_with_old_subset
            from ....filtermate_core.filter.expression_sanitizer import optimize_duplicate_in_clauses
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.expression_combiner import combine_with_old_subset
            from filtermate_core.filter.expression_sanitizer import optimize_duplicate_in_clauses

        # If no existing filter, return new expression
        if not self.old_subset:
            return expression

        # Delegate to core module
        return combine_with_old_subset(
            new_expression=expression,
            old_subset=self.old_subset,
            combine_operator=self.combine_operator,
            provider_type=self.provider_type,
            optimize_duplicates_fn=lambda expr: optimize_duplicate_in_clauses(expr)
        )

    def apply_filter(self, expression: str) -> bool:
        """
        Apply filter expression to layer.

        Args:
            expression: SQL filter expression

        Returns:
            True if successful
        """
        return safe_set_subset_string(self.layer, expression)

    # ========================================================================
    # Private Helper Methods
    # ========================================================================

    def _geometry_column(self) -> str:
        """The layer's geometry column (2026-10-17: it was 'geometry' for every layer)."""
        if self.geometry_field:
            return self.geometry_field
        try:
            from qgis.core import QgsDataSourceUri
            column = QgsDataSourceUri(self.layer.dataProvider().dataSourceUri()).geometryColumn()
            if isinstance(column, str) and column:
                return column
        except Exception:  # nosec B110 - no readable URI: the former default below
            pass
        return 'geometry'

    def _native_subset(self, expression: str) -> Optional[str]:
        """Native (or hybrid) subset of the expression for this layer's source, None when not proven."""
        try:
            from ....adapters.qgis.native_filter_translation import subset_for_layer
            native = subset_for_layer(self.layer, expression, key_name=self.primary_key,
                                      evaluate=self._keys_may_be_evaluated(),
                                      negated='NOT' in (self.combine_operator or '').upper(),
                                      whole_layer=self._keys_read_on_whole_layer(),
                                      is_canceled=self.is_canceled,
                                      listed_keys=self._keys_listed_under_or())
        except Exception as e:  # catch-all: the former conversion stays the fallback
            logger.debug(f"Native translation not available: {e}")
            return None
        if not isinstance(native, str) or not native:
            return None
        logger.info(f"Native translation: {native[:200]}")
        return native

    def _keys_may_be_evaluated(self) -> bool:
        """Whether keys QGIS keeps now may stand for the expression in the new subset.

        A list of keys keeps the same features as the expression but is never
        NULL: under the NOT of an 'AND NOT' combination the rows where the
        expression is NULL would come back. That NOT is written with an old
        subset and, since 2026-11-12, without one too (``NOT (new)``,
        ExpressionFacadeHandler.combine_with_old_subset).
        """
        if 'NOT' in (self.combine_operator or '').upper():
            return False
        return self._current_subset() is not None

    def _keys_read_on_whole_layer(self) -> bool:
        """Whether those features are read on the whole layer rather than through its current subset.

        Through the subset is right when the new subset is ANDed with that same
        subset, wrong when it replaces it or is ORed with it (or ANDed with
        another one). 2026-11-18: these cases wrote no list, and the second
        filter of a GeoPackage by ``bounds_width($geometry) > 2`` became the
        former conversion's ``bounds_width("geom") > 2``, refused by SQLite,
        where the first one listed keys; ``$area > 100`` was measured planar
        by ``ST_Area`` the second time. They are now read as the first filter
        reads them, on the whole layer (a copy of it without its subset).

        Under OR the list holds every key the expression keeps, also those the
        old subset keeps: it is the selection the targets are filtered by
        (ExpressionFacadeHandler._source_selection, the EXISTS of PostgreSQL),
        which a list without them made narrower (review of 2026-11-18). A
        chain of ORs adds one list per filter: the keys already listed count
        with the new list (``_keys_listed_under_or``).
        """
        current = self._current_subset()
        if not current:
            return False
        operator = (self.combine_operator or '').strip().upper()
        return not (operator == 'AND' and current == (self.old_subset or '').strip())

    def _keys_listed_under_or(self) -> int:
        """Keys the subset the new one is ORed with already lists, 0 under any other operator.

        Under OR each filter adds its whole list to the old subset, and the
        provider's ``setSubsetString`` is quadratic in the keys of the whole
        subset (measured on a GeoPackage: 10,000 keys 0.4 s, 30,000 4.1 s,
        99,000 47 s, two lists of 99,000 322 s on the main thread). The old
        subset is not read again from its source: its commas count them (a
        list of n keys has n - 1; a comma of a native part or of a text key
        counts too, which only refuses a list sooner, to the former
        conversion). ``subset_for_layer`` writes no list when they and the
        new one exceed ``HYBRID_MAX_KEYS``, the size one list may reach.
        """
        if (self.combine_operator or '').strip().upper() != 'OR':
            return 0
        return (self.old_subset or '').count(',')

    def _current_subset(self) -> Optional[str]:
        """The layer's subset, stripped; None when the layer cannot be read (deleted)."""
        try:
            return (self.layer.subsetString() or '').strip()
        except (RuntimeError, AttributeError):
            return None

    def _convert_to_postgis(self, expression: str) -> str:
        """
        Convert QGIS expression to PostGIS SQL.

        Delegates to ExpressionService for dialect-specific conversion.

        v4.0: Extracted from FilterEngineTask.qgis_expression_to_postgis
        """
        if not expression:
            return expression

        try:
            from ....filtermate_core.services.expression_service import ExpressionService
            from ....filtermate_core.domain.filter_expression import ProviderType

            return ExpressionService().to_sql(expression, ProviderType.POSTGRESQL, self._geometry_column())
        except ImportError:
            logger.debug("ExpressionService not available, returning expression unchanged")
            return expression
        except (RuntimeError, AttributeError, ValueError) as e:
            logger.warning(f"convert_to_postgis failed: {e}")
            return expression

    def _convert_to_spatialite(self, expression: str) -> str:
        """
        Convert QGIS expression to Spatialite SQL.

        Delegates to ExpressionService for dialect-specific conversion.

        v4.0: Extracted from FilterEngineTask.qgis_expression_to_spatialite
        """
        if not expression:
            return expression

        try:
            from ....filtermate_core.services.expression_service import ExpressionService
            from ....filtermate_core.domain.filter_expression import ProviderType

            return ExpressionService().to_sql(expression, ProviderType.SPATIALITE, self._geometry_column())
        except ImportError:
            logger.debug("ExpressionService not available, returning expression unchanged")
            return expression
        except (RuntimeError, AttributeError, ValueError) as e:
            logger.warning(f"convert_to_spatialite failed: {e}")
            return expression
