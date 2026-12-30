"""
Expression Builder - Filter Expression Construction

This module extracts expression building logic from FilterEngineTask (7,015 lines).
It handles:

1. Backend-specific expression building delegation
2. Source geometry filter preparation (from task_features or subset)
3. PostgreSQL EXISTS optimization (MV creation for large selections)
4. Expression caching and validation
5. Primary key field detection and formatting
6. Filter chaining for sequential spatial filtering (v4.2.9)

Part of EPIC-1 Phase E12 (Filter Orchestration Extraction).

Hexagonal Architecture:
- Uses ports: BackendPort (adapters/backends/)
- Used by: FilterOrchestrator
- Delegates to: Backend.build_expression()
"""

import logging
import re
from typing import Optional, Dict, Any, List
from qgis.core import (
    QgsVectorLayer,
    QgsDataSourceUri
)

try:
    from ...filtermate_core.domain.cross_filter import quote_identifier
    from ...filtermate_core.domain.layer_facts import id_of, layer_features, name_of, source_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.cross_filter import quote_identifier
    from filtermate_core.domain.layer_facts import id_of, layer_features, name_of, source_of

logger = logging.getLogger('filter_mate')


def _source_selection_refusal(layer_name: str, unreadable: bool = False):
    """adapters.backends.source_refusal.source_selection_refusal (the message is translated)."""
    try:
        from ...adapters.backends.source_refusal import source_selection_refusal
    except ImportError:  # imported from the repository root (tests)
        from adapters.backends.source_refusal import source_selection_refusal
    return source_selection_refusal(layer_name, unreadable=unreadable)


def _with_source_context(request, layer, task_parameters):
    """adapters.backends.source_refusal.with_layer_context, with the source context the task read on the main thread."""
    try:
        from ...adapters.backends.source_refusal import SOURCE_CONTEXT_KEY, with_layer_context
    except ImportError:  # imported from the repository root (tests)
        from adapters.backends.source_refusal import SOURCE_CONTEXT_KEY, with_layer_context
    return with_layer_context(request, layer, task_parameters.get(SOURCE_CONTEXT_KEY))


def _own_reading(layer):
    """adapters.backends.source_refusal.own_reading: what a worker reads the features of ``layer`` from."""
    try:
        from ...adapters.backends.source_refusal import own_reading
    except ImportError:  # imported from the repository root (tests)
        from adapters.backends.source_refusal import own_reading
    return own_reading(layer)


def _selected_features(layer):
    """adapters.backends.source_refusal.selected_features."""
    try:
        from ...adapters.backends.source_refusal import selected_features
    except ImportError:  # imported from the repository root (tests)
        from adapters.backends.source_refusal import selected_features
    return selected_features(layer)


def _read_features(layer, request):
    """adapters.backends.source_refusal.read_features, for a request with a filter expression."""
    try:
        from ...adapters.backends.source_refusal import read_features
    except ImportError:  # imported from the repository root (tests)
        from adapters.backends.source_refusal import read_features
    return read_features(layer, request)


def record_task_view(task_parameters, mv_ref) -> None:
    """Record a materialized view as created by the running filter task (``_parent_task``).

    2026-10-17: a canceled task drops the views it created that nothing reads
    (FilterEngineTask._drop_deferred_views); the source selection views of the
    PostgreSQL backend were not known to it.
    """
    task = (task_parameters or {}).get('_parent_task') if isinstance(task_parameters, dict) else None
    if task is None or not mv_ref:
        return
    name = str(mv_ref).split('.')[-1].strip().strip('"')
    try:
        task.__dict__.setdefault('_created_mv_names', set()).add(name)
    except AttributeError:  # an object without __dict__ (test doubles)
        pass


class ExpressionBuilder:
    """
    Builds filter expressions for different backend types.

    Responsibilities:
    - Prepare source geometry filters from task_features or layer subset
    - Create temporary materialized views for large PostgreSQL source selections
    - Build backend-specific SQL expressions via delegation
    - Cache expressions for repeated operations (performance optimization)
    - Format primary key values (handling UUID, text, numeric types)

    This class extracts ~550 lines from FilterEngineTask._build_backend_expression(),
    enabling better testability and separation of concerns.
    """

    def __init__(
        self,
        task_parameters: Dict[str, Any],
        source_layer: Optional[QgsVectorLayer],
        current_predicates: List[str],
        source_wkt: Optional[str] = None,
        source_srid: Optional[int] = None,
        source_feature_count: Optional[int] = None,
        buffer_value: Optional[float] = None,
        buffer_expression: Optional[str] = None,
        use_centroids_distant: bool = False
    ):
        """
        Initialize the expression builder.

        Args:
            task_parameters: Task configuration dict
            source_layer: Source layer for geometric filtering (contains selection)
            current_predicates: Spatial predicates to apply (e.g., ['intersects'])
            source_wkt: WKT geometry string for simple PostgreSQL expressions
            source_srid: SRID of source geometry for ST_GeomFromText()
            source_feature_count: Number of source features (determines WKT vs EXISTS strategy)
            buffer_value: Buffer distance in meters (positive=expand, negative=shrink)
            buffer_expression: Dynamic buffer expression (attribute-based buffer)
            use_centroids_distant: Use ST_Centroid/PointOnSurface for distant layer geometries
        """
        self.task_parameters = task_parameters
        self.source_layer = source_layer
        self.current_predicates = current_predicates

        # Note: current_predicates may be empty during initial creation by TaskRunOrchestrator.
        # FilterEngineTask._initialize_current_predicates() will populate them later and
        # propagate to this instance. Only log at debug level.
        if current_predicates:
            logger.debug(f"ExpressionBuilder: initialized with predicates: {list(current_predicates.keys()) if isinstance(current_predicates, dict) else current_predicates}")
        else:
            logger.debug("ExpressionBuilder: initialized with empty predicates (will be set later)")

        # PostgreSQL spatial expression parameters
        self.source_wkt = source_wkt
        self.source_srid = source_srid
        self.source_feature_count = source_feature_count
        self.buffer_value = buffer_value
        self.buffer_expression = buffer_expression
        self.use_centroids_distant = use_centroids_distant

        # Cache for expressions (performance optimization)
        self._expression_cache = {}

        # Materialized views created for source selections (cleanup needed)
        self._source_selection_mvs = []
        # PERF 2026-09-13: the source-selection MV filter is built once per
        # task and reused by every target layer (17 identical MVs of 1 734
        # rows were created for a 17-layer cascade).
        self._source_selection_mv_cache: Dict[Any, str] = {}

        logger.debug("ExpressionBuilder initialized")

    def _distant_centroids(self, layer_props: Dict[str, Any]) -> bool:
        """Whether this target is tested by its centroids: chosen layer by layer (FilterMate 5),
        the global flag for tasks without the per-layer list.

        Same rule as ``filtermate_core.domain.centroid_targets.distant_centroids_for`` (not imported: this
        module is also loaded on its own).
        """
        layer = layer_props.get('layer')
        try:
            layer_id = id_of(layer) if layer is not None else layer_props.get('layer_id')
        except (RuntimeError, AttributeError):
            layer_id = layer_props.get('layer_id')
        chosen = (self.task_parameters.get('filtering') or {}).get('centroid_layers')
        if chosen is None:
            return bool(self.use_centroids_distant)
        return bool(layer_id) and layer_id in set(chosen)

    def build_backend_expression(
        self,
        backend: Any,
        layer_props: Dict[str, Any],
        source_geom: Any
    ) -> Optional[str]:
        """
        Build filter expression using backend-specific logic.

        This is the main entry point that:
        1. Prepares source filter (from task_features or layer subset)
        2. Optimizes PostgreSQL EXISTS queries with MVs for large selections
        3. Delegates to backend.build_expression()
        4. Caches expressions for repeated operations

        Args:
            backend: Backend instance (PostgreSQL, Spatialite, OGR)
            layer_props: Target layer metadata (table name, schema, geom field, etc.)
            source_geom: Prepared source geometry (format depends on backend)

        Returns:
            Optional[str]: Filter expression or None on error
        """
        try:
            # CONSOLE-VISIBLE DIAGNOSTIC

            backend_name = backend.get_backend_name()

            # DIAGNOSTIC LOGS 2026-01-16: ULTRA-DETAILED TRACE for source_filter debugging
            logger.debug("=" * 80)
            logger.debug("📝 ExpressionBuilder.build_backend_expression CALLED")
            logger.debug("=" * 80)
            logger.debug(f"   backend_name: {backend_name}")
            logger.debug(f"   current_predicates: {self.current_predicates}")
            logger.debug(f"   source_geom type: {type(source_geom).__name__}")
            if hasattr(source_geom, 'name'):
                logger.debug(f"   source_geom name: {name_of(source_geom)}")
            logger.debug(f"   layer_props keys: {list(layer_props.keys())}")
            logger.debug(f"   task_parameters['task'].get('features'): {len(self.task_parameters.get('task', {}).get('features', []))} features")

            # v4.2.10: Check for filter chain MV optimization
            filter_chain_mv = self.task_parameters.get('_filter_chain_mv_name')
            if filter_chain_mv and backend_name == 'PostgreSQL':
                logger.debug(f"🚀 FILTER CHAIN MV OPTIMIZATION ACTIVE: {filter_chain_mv}")
                # The MV contains pre-filtered source features
                # We'll use it instead of multiple EXISTS clauses

            # ==========================================
            # 1. PREPARE SOURCE FILTER
            # ==========================================
            logger.debug("=" * 80)
            logger.debug("🔍 STEP 1: Calling _prepare_source_filter()...")
            logger.debug("=" * 80)
            source_filter = self._prepare_source_filter(backend_name)
            logger.debug("=" * 80)
            logger.debug(f"✅ source_filter RESULT: {source_filter}")
            if source_filter:
                logger.debug(f"   Length: {len(source_filter)} chars")
                logger.debug(f"   Preview: {source_filter[:200]}...")
            elif backend_name == 'PostgreSQL':
                # WARNING: Only for PostgreSQL EXISTS mode - OGR/Spatialite don't need source_filter
                logger.warning("   ⚠️ source_filter is NULL/EMPTY - PostgreSQL EXISTS will query entire source table!")
            else:
                # INFO: OGR and Spatialite don't use source_filter (normal behavior)
                logger.debug(f"   ℹ️ source_filter=None for {backend_name} backend (expected)")
            logger.debug("=" * 80)

            # ==========================================
            # 2. BUILD EXPRESSION VIA BACKEND
            # ==========================================
            # Delegate to backend-specific build_expression()
            # Each backend knows how to construct expressions in its SQL dialect
            logger.debug("🔧 Calling backend.build_expression()...")
            logger.debug(f"   source_wkt available: {self.source_wkt is not None}")
            logger.debug(f"   source_srid: {self.source_srid}")
            logger.debug(f"   source_feature_count: {self.source_feature_count}")
            logger.debug(f"   buffer_value: {self.buffer_value}")
            logger.debug(f"   use_centroids_distant: {self.use_centroids_distant}")

            # CRITICAL FIX 2026-01-16: Pass all required parameters to backend
            # PostgreSQLGeometricFilter.build_expression() requires these for
            # generating proper EXISTS subqueries with ST_Intersects instead of
            # falling back to simple "id" IN (...) expressions
            #
            # FIX v4.2.7: Pass source_table_name for proper aliasing of source_filter
            # v4.2.10: Pass filter_chain_mv_name for MV optimization
            source_table_name = self.task_parameters.get('param_source_table')
            use_centroids = self._distant_centroids(layer_props)
            expression = backend.build_expression(
                layer_props=layer_props,
                predicates=self.current_predicates,
                source_geom=source_geom,
                buffer_value=self.buffer_value,
                buffer_expression=self.buffer_expression,
                source_filter=source_filter,
                source_wkt=self.source_wkt,
                source_srid=self.source_srid,
                source_feature_count=self.source_feature_count,
                use_centroids=use_centroids,
                source_table_name=source_table_name,
                filter_chain_mv_name=filter_chain_mv  # v4.2.10
            )

            logger.debug(f"✅ Backend returned expression: {expression[:200] if expression else 'None'}...")

            if not expression:
                logger.warning(f"Backend {backend_name} returned empty expression")
                return None

            logger.debug(f"Expression built via {backend_name}: {len(expression)} chars")
            return expression

        except Exception as e:
            logger.error(f"Error building expression: {e}", exc_info=True)
            return None

    def cleanup_temporary_resources(self) -> None:
        """
        Clean up temporary materialized views created during expression building.

        Should be called in finished() callback to avoid leaving temp tables in DB.
        """
        if not self._source_selection_mvs:
            return

        logger.debug(f"🧹 Cleaning up {len(self._source_selection_mvs)} temporary source selection MVs")

        for mv_ref in self._source_selection_mvs:
            try:
                # The MV cleanup is handled by backend in finished()
                # Just log for now - actual cleanup delegated to PostgreSQLGeometricFilter
                logger.debug(f"  → Marked for cleanup: {mv_ref}")
            except Exception as e:
                logger.warning(f"  ⚠️ Could not mark {mv_ref} for cleanup: {e}")

        self._source_selection_mvs.clear()

    # =====================================================================
    # PRIVATE HELPER METHODS
    # =====================================================================

    @staticmethod
    def _with_negations(subset: str, clause_sqls: List[str]) -> List[str]:
        """``clause_sqls`` (EXISTS clauses found in ``subset``) with the ``NOT`` that precedes them in ``subset``.

        2026-10-17: the extraction returns ``EXISTS (...)`` for
        ``NOT EXISTS (...)`` (a disjoint filter) and ``AND NOT (EXISTS (...))``.
        """
        import re
        result, search_from = [], 0
        for clause_sql in clause_sqls:
            start = subset.find(clause_sql, search_from) if subset else -1
            if start >= 0:
                search_from = start + len(clause_sql)
                if re.search(r'\bNOT\s*(?:\(\s*)*$', subset[:start], re.IGNORECASE):
                    clause_sql = f"NOT {clause_sql}"
            result.append(clause_sql)
        return result

    def _prepare_source_filter(self, backend_name: str) -> Optional[str]:
        """
        Prepare source geometry filter from task_features or layer subset.

        Priority order:
        1. task_features (user's current selection) - ALWAYS takes priority
        2. source_subset (existing layer filter) - only if no selection
        3. None (no filter)

        For PostgreSQL EXISTS mode:
        - Generates "pk IN (...)" filter from task_features FIDs
        - Creates temporary MV for large selections (> 500 FIDs)
        - Falls back to source_subset if no task_features

        Args:
            backend_name: Backend name ('PostgreSQL', 'Spatialite', 'OGR')

        Returns:
            Optional[str]: Source filter SQL or None
        """
        # FIX 2026-01-21: Import re locally to avoid UnboundLocalError
        # (Python 3.12 scoping issue with nested imports)
        import re as regex_module

        # CONSOLE-VISIBLE DIAGNOSTIC
        logger.debug("   🔍 _prepare_source_filter() ENTERED")
        logger.debug(f"      backend_name: {backend_name}")

        source_filter = None

        # PostgreSQL EXISTS mode needs source filter
        # FIX 2026-01-17: Case-insensitive comparison (backend returns 'Postgresql', not 'PostgreSQL')
        if backend_name.lower() != 'postgresql':
            logger.debug(f"      ↩️ Returning None - backend '{backend_name}' doesn't need source_filter")
            return None

        logger.debug("      ✓ PostgreSQL backend detected - preparing source_filter...")

        # The subset the source layer will have after this task (2026-11-12): its new
        # filter is only queued, set on the main thread in finished(), so its
        # subsetString() still holds the PREVIOUS one while the distant layers are
        # filtered. This method was written when the new subset was already set: read
        # the previous one, a buffer expression (which prefers the source subset to the
        # selected features) filtered the distant layers by the previous selection.
        # Without a record (all features / field-based modes) the subset does not change.
        # 2026-11-12: the selection of this filter first. The new subset is the
        # selection combined with the old one by the source operator, NOT (x) under
        # AND NOT, (old) OR (x) under OR: the targets are filtered by the selection
        # (ExpressionFacadeHandler._source_selection), as on SpatiaLite / OGR.
        source_subset = self.task_parameters.get('source_selection_after_task')
        if source_subset is None:
            source_subset = self.task_parameters.get('source_subset_after_task')
        if source_subset is None:
            source_subset = self.source_layer.subsetString() if self.source_layer else None
        logger.debug("=" * 80)
        logger.debug("🔍 _prepare_source_filter: ANALYZING source_subset")
        logger.debug("=" * 80)
        logger.debug(f"   self.source_layer: {name_of(self.source_layer) if self.source_layer else 'None'}")
        logger.debug(f"   source_subset: '{source_subset}'" if source_subset else "   source_subset: None (EMPTY!)")

        # Check if source_subset contains patterns that would be skipped
        skip_source_subset = False
        if source_subset:
            source_subset_upper = source_subset.upper()
            skip_source_subset = any(pattern in source_subset_upper for pattern in [
                '__SOURCE',
                'EXISTS(',
                'EXISTS ('
            ])
            logger.debug(f"   Contains __SOURCE/EXISTS patterns: {skip_source_subset}")
            if not skip_source_subset:
                # Also check for MV references (except source selection MVs)
                skip_source_subset = bool(regex_module.search(
                    r'IN\s*\(\s*SELECT.*FROM\s+["\']?filter_mate_temp["\']?\s*\.\s*["\']?.*mv_(?!.*src_sel_)',
                    source_subset,
                    regex_module.IGNORECASE | regex_module.DOTALL
                ))
                logger.debug(f"   Contains MV reference pattern: {skip_source_subset}")

            if skip_source_subset:
                logger.debug("⚠️ PostgreSQL EXISTS: Source subset contains patterns that would be skipped")
                logger.debug(f"   Subset preview: '{source_subset[:100]}...'")
                logger.debug("   → Falling through to generate filter from task_features instead")
        else:
            # source_subset is None - this is NORMAL for multiple selection filtering
            # The task_features will be used instead - not an error condition
            logger.debug("   source_subset is None - will check task_features for selection-based filtering")
        logger.debug("=" * 80)

        # Check for task_features (user's selection) FIRST
        # HOTFIX 2026-01-17: Add fallback logic for thread-safe feature extraction
        task_features = self.task_parameters.get("task", {}).get("features", [])

        # FIX v4.2.7: DIAGNOSTIC - Check if new code is loaded
        logger.debug("=" * 80)
        logger.debug("🔍 FIX v4.2.7: CUSTOM SELECTION FIELD SUPPORT ACTIVE")
        logger.debug("=" * 80)
        logger.debug("      📋 ATTEMPT 1: task_parameters['task']['features']")
        logger.debug(f"         Count: {len(task_features)} items")

        # CRITICAL FIX 2026-01-17: Check if task_features are QgsFeatures or just values (strings/ints)
        # If they are just values (e.g. ["1", "2"]), they are field values not QgsFeature objects
        # FIX v4.2.7: When custom selection with simple field, use values to build filter
        are_qgs_features = False
        field_name_for_values = None

        if task_features and len(task_features) > 0:
            first_item = task_features[0]
            are_qgs_features = hasattr(first_item, 'id') and hasattr(first_item, 'geometry')
            logger.debug(f"         First item type: {type(first_item).__name__}")
            logger.debug(f"         Are QgsFeatures: {are_qgs_features}")

            if not are_qgs_features:
                # Values detected - check if there's a selection expression field
                # Try to get the custom selection expression field name
                logger.debug("         ⚠️ task_features contains values, not QgsFeature objects!")
                logger.debug("         🔍 Checking custom_expr from task_parameters...")

                # Log ALL task parameters for debugging
                task_dict = self.task_parameters.get("task", {})
                logger.debug(f"         📋 Available task_parameters['task'] keys: {list(task_dict.keys())}")

                custom_expr = task_dict.get("expression", "")
                logger.debug(f"         custom_expr from task: '{custom_expr}'")

                # Check if custom_expr is a simple field name (not a complex expression)
                # Simple field: starts with " or is alphanumeric, no operators
                if custom_expr and custom_expr.strip():
                    # Remove quotes if present
                    field_candidate = custom_expr.strip().strip('"')
                    # Check if it's a simple field (no spaces, operators, functions)
                    if field_candidate and not any(op in field_candidate for op in [' ', '=', '<', '>', '+', '-', '*', '/', '(', ')', ',']):
                        field_name_for_values = field_candidate
                        logger.debug(f"         ✓ Detected simple field for custom selection: '{field_name_for_values}'")
                        logger.debug(f"         → Will build filter: {field_name_for_values} IN ({len(task_features)} values)")
                    else:
                        logger.warning("         → Custom expression is complex, cannot use values directly")
                        logger.warning("         → Will use source_subset instead")
                        task_features = []  # Reset to trigger source_subset fallback
                else:
                    logger.warning("         → No custom expression found, cannot determine field name")
                    logger.warning("         → Will use source_subset instead")
                    task_features = []  # Reset to trigger source_subset fallback

        # ATTEMPT 2: task_parameters["task"]["feature_fids"] (backup FIDs)
        if not task_features or len(task_features) == 0:
            feature_fids = self.task_parameters.get("task", {}).get("feature_fids", [])
            if feature_fids and self.source_layer:
                logger.debug("      📋 ATTEMPT 2: Reconstructing features from feature_fids")
                logger.debug(f"         FID count: {len(feature_fids)}")

                # Reconstruct features from FIDs
                from qgis.core import QgsFeatureRequest
                request = QgsFeatureRequest().setFilterFids(feature_fids)
                task_features = list(layer_features(_own_reading(self.source_layer), request))
                logger.debug(f"         Reconstructed {len(task_features)} features from FIDs")

        # ATTEMPT 3: source_layer.selectedFeatures() (direct from layer)
        if not task_features or len(task_features) == 0:
            if self.source_layer and self.source_layer.selectedFeatureCount() > 0:
                logger.debug("      📋 ATTEMPT 3: source_layer.selectedFeatures()")
                task_features = _selected_features(self.source_layer)
                logger.debug(f"         Selected {len(task_features)} features from layer")

        # Log final result
        if task_features:
            if hasattr(task_features[0], 'id'):
                logger.debug(f"         First feature ID: {task_features[0].id()}")
            logger.debug(f"         ✅ User has {len(task_features)} QgsFeatures for source_filter")
        else:
            # FIX v4.2.7: Distinguish between normal fallback scenarios and real errors
            if source_subset and not skip_source_subset:
                # NORMAL: Will use source_subset as filter
                logger.debug("         ℹ️ No task_features - will use source_subset as fallback (NORMAL)")
            elif skip_source_subset and source_subset:
                # NORMAL: Source layer already filtered with EXISTS/MV - will use all filtered features
                logger.debug("         ℹ️ Source layer already filtered (EXISTS/MV pattern detected)")
                logger.debug("         → Will use ALL features from filtered source layer (no additional source_filter)")
            else:
                # RARE: No features and no subset - will match all source features
                logger.debug("         ℹ️ No task_features and no source_subset")
                logger.debug("         → Will use ALL features from source layer (no source_filter)")

        # ATTEMPT 4: Get features from filtered source layer (when source has a subset but can't use it directly)
        # This handles the case where source_subset contains EXISTS patterns
        # REMOVED in v4.2.7: This caused performance issues by extracting all FIDs
        # when the source layer was already filtered. Instead, we now skip this
        # and let the source_subset be used directly in PATH 2 below.
        # The EXISTS patterns are already handled by skip_source_subset check.

        # ATTEMPT 5 (FIX 2026-01-21): REMOVED in v4.2.7
        # When buffer_expression is active with a pre-filtered layer, we should
        # NOT extract all features and generate "id IN (1,2,3,...)".
        # Instead, we use the existing source_subset filter directly (PATH 2).
        # This is more efficient and avoids generating huge IN clauses.
        #
        # The MV created by buffer_expression will SELECT from the source table
        # with the subsetString filter applied by PostgreSQL automatically.

        use_task_features = task_features and len(task_features) > 0

        # FIX v4.2.9 (2026-01-21): Enhanced filter chaining for sequential spatial filtering.
        #
        # Use case (user's request):
        #   Filter 1: zone_pop → intersects multiple selection on all distant layers
        #   Filter 2: ducts (with buffer) → intersects distant layers while KEEPING zone_pop filter
        #
        # Expected result for distant layer (subducts):
        #   EXISTS (SELECT 1 FROM zone_pop AS __source WHERE ST_Intersects(ST_PointOnSurface(...)))
        #   AND
        #   EXISTS (SELECT 1 FROM ducts AS __source WHERE ST_Intersects(..., ST_Buffer(..., 10)))
        #
        # Scenario detection:
        #   - If buffer_expression is active AND source_subset contains EXISTS:
        #     → CHAIN both EXISTS filters (zone_pop + ducts buffer)
        #   - If custom expression (exploring) is active:
        #     → Custom applies to source layer, NOT to distant layer filter chain
        #
        has_buffer_expression = hasattr(self, 'buffer_expression') and self.buffer_expression
        custom_expression = self.task_parameters.get("task", {}).get("expression", "")
        has_combine_operator = self.task_parameters.get("param_combine_operator") is not None

        # Get source table info for EXISTS adaptation
        source_table_name = self.task_parameters.get('param_source_table')
        self.task_parameters.get('param_source_schema')

        # Import filter chaining utilities
        try:
            from ...filtermate_core.filter.expression_combiner import detect_filter_chain_scenario, extract_exists_clauses, is_exists_conjunction
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.expression_combiner import detect_filter_chain_scenario, extract_exists_clauses, is_exists_conjunction

        # Detect the filter chaining scenario
        scenario, context = detect_filter_chain_scenario(
            source_layer_subset=source_subset,
            custom_expression=custom_expression,
            buffer_expression=str(self.buffer_expression) if has_buffer_expression else None,
            has_combine_operator=has_combine_operator
        )

        # Handle different scenarios
        # 2026-11-12 (review): the chain is the subset of the source layer itself
        # (all features / field-based modes). A selection recorded by this filter
        # is ( EXISTS old ) AND ( x ) under AND and AND NOT: the chain kept its
        # EXISTS only, x was lost and the buffer covered the whole source table.
        # It is read like any selection below (its features, or PATH 3A); those
        # features are within the old subset, so the old EXISTS holds for them.
        chains_the_source_subset = self.task_parameters.get('source_selection_after_task') is None
        # 2026-11-12: a target subset now combines its geometric filters, under OR
        # ( EXISTS a ) OR ( EXISTS b ), or with a key list ( "pk" IN (...) ) AND
        # ( EXISTS a ): the chain below keeps the EXISTS clauses only, joined by AND
        # (the intersection, the key list lost). Unless the subset is nothing but
        # EXISTS joined by AND, the source is read by its features (PATH 3A).
        # 2026-12-17: so is a NOT that covers more than one EXISTS.
        if chains_the_source_subset and source_subset and not is_exists_conjunction(source_subset):
            chains_the_source_subset = False
        if scenario in ('spatial_chain', 'spatial_chain_with_custom') and chains_the_source_subset:
            # FILTER CHAINING MODE: Extract EXISTS from source_subset for combination
            logger.debug("🔗 FILTER CHAIN MODE: Extracting EXISTS clauses for chaining")
            logger.debug(f"   Scenario: {scenario}")
            logger.debug(f"   buffer_expression: {str(self.buffer_expression)[:100]}..." if has_buffer_expression else "   buffer_expression: None")
            logger.debug(f"   source_subset preview: {source_subset[:200]}..." if source_subset else "   source_subset: None")
            logger.debug(f"   source_table_name: {source_table_name}")

            if context['spatial_exists_clauses']:
                # Extract all EXISTS clauses from source_subset (zone_pop, etc.)
                exists_parts = []
                # 2026-10-17: a disjoint filter is NOT EXISTS (...) and the
                # extraction keeps the EXISTS (...) part only: chained as is,
                # it kept the opposite features.
                chained_sqls = self._with_negations(source_subset, [c['sql'] for c in context['spatial_exists_clauses']])

                logger.debug(f"   → Found {len(context['spatial_exists_clauses'])} EXISTS clause(s) to chain:")
                for i, clause in enumerate(context['spatial_exists_clauses']):
                    clause_sql = chained_sqls[i]
                    logger.debug(f"      #{i + 1}: table={clause.get('table', 'unknown')}")

                    # FIX v4.3.1 (2026-01-22): DO NOT adapt EXISTS here!
                    # Problem: Adapting with new_alias='__source' replaces ALL table references,
                    # including the TARGET table reference (e.g., "demand_points"."geom")
                    # which should be replaced with the DISTANT table name (e.g., "sheaths"."geom")
                    # by the backend, not with __source!
                    #
                    # Example: EXISTS created on demand_points references zone_pop:
                    #   EXISTS (... WHERE ST_Intersects("demand_points"."geom", __source."geom"))
                    #                                   ^^^^^^^^^^^^^^^^^^^^^  TARGET (should become "sheaths")
                    #                                                           ^^^^^^^^^^^^^^^ SOURCE (zone_pop)
                    #
                    # If we adapt here with new_alias='__source', we get:
                    #   EXISTS (... WHERE ST_Intersects(__source."geom", __source."geom"))  ❌ WRONG!
                    #
                    # Solution: Pass EXISTS unchanged. The PostgreSQL backend will adapt it correctly
                    # in expression_builder.py line 319-328 with the actual distant table name.
                    exists_parts.append(clause_sql)  # FIX: No adaptation here!

                # Combine all EXISTS into source_filter
                # These will be ANDed with the new buffer EXISTS by the backend
                source_filter = ' AND '.join(f'({part})' for part in exists_parts)
                logger.debug(f"   ✅ Chained {len(exists_parts)} EXISTS into source_filter: {len(source_filter)} chars")

                if scenario == 'spatial_chain_with_custom':
                    logger.debug(f"   ℹ️ Custom expression '{custom_expression[:50]}...' applies to source layer only (not chained)")
            else:
                # No EXISTS found, use source_subset as-is (fallback)
                logger.warning("   ⚠️ No EXISTS clauses found in source_subset, using as-is")
                source_filter = source_subset

        elif use_task_features:
            # The selected features, with or without a buffer expression (2026-11-12: a
            # "BUFFER MODE" branch preferred the source subset to them. It read the
            # previous subset (the new one is only queued during the task), then, given
            # the new one, split it on AND / OR and joined the parts with AND: OR became
            # AND, BETWEEN a syntax error, a literal holding AND another value. Without
            # features, the subset is used as it is below.)
            logger.debug(f"🎯 PostgreSQL EXISTS: Using {len(task_features)} task_features (selection priority)")

            # FIX v4.2.7: If we have field values instead of QgsFeatures, build field-based filter
            if field_name_for_values:
                source_filter = self._generate_field_value_filter(task_features, field_name_for_values, backend_name)
                logger.debug("✅ Generated source_filter from field values:")
            else:
                source_filter = self._generate_fid_filter(task_features, backend_name=backend_name)
                logger.debug("✅ Generated source_filter from FIDs:")

            logger.debug(f"   Length: {len(source_filter) if source_filter else 0} chars")
            if source_filter:
                logger.debug(f"   Preview: '{source_filter[:100]}'...")
                logger.debug("   ✅ Backend will include this in EXISTS WHERE clause")
            else:
                logger.error("   ❌ ERROR: Filter generation returned None!")
        elif source_subset and not skip_source_subset:
            # FALLBACK: Use source layer's subset string
            logger.debug("🎯 PostgreSQL EXISTS: PATH 2 - Using source layer subsetString as source_filter")
            source_filter = source_subset
        else:
            # FIX v4.2.8: Handle EXISTS pattern in source_subset
            # When source layer is filtered with EXISTS but no task_features:
            # - Extract FIDs from currently filtered features
            # - Optimize if expression would be too long (> 10,000 chars or > 1,000 features)
            # - Create temp MV for large datasets
            if skip_source_subset and source_subset and self.source_layer:
                logger.debug("🎯 PostgreSQL EXISTS: PATH 3A - Source filtered with EXISTS, extracting filtered FIDs")
                logger.debug(f"   Source subset preview: '{source_subset[:100]}...'")

                # Count features in filtered layer
                filtered_count = self.source_layer.featureCount()
                logger.debug(f"   Filtered feature count: {filtered_count}")

                # Optimization thresholds (configurable via APP.OPTIONS.EXPRESSION_BUILDER)
                try:
                    from ...config.config import ENV_VARS, _get_option_value
                    _eb_cfg = ENV_VARS.get('CONFIG_DATA', {}).get('APP', {}).get('OPTIONS', {}).get('EXPRESSION_BUILDER', {})
                    MAX_INLINE_FEATURES = _get_option_value(_eb_cfg.get('max_inline_features'), 1000)
                    MAX_EXPRESSION_LENGTH = _get_option_value(_eb_cfg.get('max_expression_length'), 10000)
                except (ImportError, AttributeError, TypeError):
                    MAX_INLINE_FEATURES = 1000
                    MAX_EXPRESSION_LENGTH = 10000

                # 2026-11-12 (review): the WHERE reuse below reads what follows the
                # first WHERE of the subset, a whole subset only when it is ONE EXISTS
                # on __source. Anything else (several EXISTS, a key list or an OR
                # beside it, an envelope prefilter, the __buffer alias of a buffer
                # table, undefined outside its EXISTS) lost parts or wrote invalid
                # SQL. Its features are read instead (exact; a long key list goes to
                # a source selection MV, see _generate_fid_filter).
                reusable_where = self._is_single_source_exists(source_subset, extract_exists_clauses)
                if filtered_count > MAX_INLINE_FEATURES and reusable_where:
                    # OPTIMIZATION: Use original source_subset as-is for distant layers
                    # Instead of extracting all FIDs, we can create a subquery or temp table
                    logger.debug(f"   ⚡ OPTIMIZATION: {filtered_count} features > {MAX_INLINE_FEATURES} threshold")
                    logger.debug("   → Creating optimized filter strategy")

                    # Strategy: Extract source_subset WHERE clause and use it directly
                    # This avoids extracting thousands of FIDs
                    #
                    # FIX v4.2.8: Proper parenthesis handling for EXISTS patterns
                    # Pattern: EXISTS (SELECT ... WHERE <condition>)
                    # We need to extract <condition> without the final closing parenthesis
                    #
                    # CRITICAL v4.2.8: Check for __source alias in WHERE clause
                    # If WHERE clause contains __source, it's specific to a particular source table
                    # and CANNOT be reused in a different EXISTS context (different __source table)
                    # Example: WHERE ST_Intersects(..., __source.geom) with __source=zone_pop
                    #          cannot be reused when __source=ducts in distant layer filter

                    where_match = regex_module.search(r'WHERE\s+(.+)', source_subset, regex_module.IGNORECASE | regex_module.DOTALL)
                    if where_match:
                        where_clause = where_match.group(1).strip()

                        # CRITICAL CHECK: Detect __source alias in WHERE clause
                        if '__source' in where_clause.lower():
                            logger.warning("   ⚠️ WHERE clause contains __source alias - attempting advanced parsing")
                            logger.debug("   → Parsing complex WHERE to identify reusable components")

                            # ADVANCED OPTIMIZATION v4.2.8: Parse and partially optimize
                            parsed_where = self._parse_complex_where_clause(where_clause)

                            logger.debug("   → Parsing results:")
                            logger.debug(f"      - Strategy: {parsed_where['optimization_strategy']}")
                            logger.debug(f"      - EXISTS subqueries: {len(parsed_where['exists_subqueries'])}")
                            logger.debug(f"      - Field conditions: {len(parsed_where['field_conditions'])}")
                            logger.debug(f"      - Source-dependent: {len(parsed_where['source_dependent'])}")

                            if parsed_where['can_optimize']:
                                logger.debug("   ⚡ ADVANCED: Partial optimization possible!")

                                # Get primary key for potential FID extraction
                                pk_field = self._detect_primary_key_field()
                                source_table_name = self._get_source_table_name()

                                # Combine optimized components
                                source_filter = self._combine_subqueries_optimized(
                                    parsed_where,
                                    source_table_name or 'source',
                                    pk_field or 'id'
                                )

                                if source_filter:
                                    logger.debug("   ✅ Advanced optimization succeeded!")
                                    logger.debug(f"   → Combined filter length: {len(source_filter)} chars")
                                else:
                                    logger.warning("   ⚠️ Advanced optimization failed - falling back to FID extraction")
                                    # Fallback to FID extraction
                                    filtered_features = self._features_of_the_selection()

                                    if filtered_features:
                                        source_filter = self._generate_fid_filter(filtered_features, backend_name=backend_name)
                                        logger.debug(f"   ✅ Fallback FID filter: {len(source_filter) if source_filter else 0} chars")
                                    else:
                                        logger.warning("   ⚠️ No features extracted")
                                        source_filter = self._empty_selection_filter()
                            else:
                                logger.warning("   ⚠️ No reusable components found - falling back to FID extraction")
                                logger.debug(f"   → WHERE length: {len(where_clause)} chars")
                                logger.debug(f"   → WHERE preview: '{where_clause[:200]}...'")
                                logger.debug(f"   → DIAGNOSTIC: EXISTS found={len(parsed_where['exists_subqueries'])}, "
                                           f"fields={len(parsed_where['field_conditions'])}, "
                                           f"source_dep={len(parsed_where['source_dependent'])}")

                                # Check if WHERE contains EXISTS keyword at all
                                has_exists_keyword = 'exists' in where_clause.lower()
                                logger.debug(f"   → Contains 'EXISTS' keyword: {has_exists_keyword}")
                                if has_exists_keyword:
                                    logger.warning("   ⚠️ EXISTS keyword found but not extracted - possible parsing bug!")
                                    # Log position of first EXISTS for debug
                                    exists_pos = regex_module.search(r'exists\s*\(', where_clause, regex_module.IGNORECASE)
                                    if exists_pos:
                                        logger.debug(f"   → First EXISTS at position {exists_pos.start()}: "
                                                    f"'{where_clause[exists_pos.start():exists_pos.start() + 50]}...'")

                                # FALLBACK: Extract FIDs instead
                                filtered_features = self._features_of_the_selection()

                                if filtered_features:
                                    source_filter = self._generate_fid_filter(filtered_features, backend_name=backend_name)
                                    logger.debug(f"   ✅ Generated FID filter: {len(source_filter) if source_filter else 0} chars")
                                    if source_filter and len(source_filter) > MAX_EXPRESSION_LENGTH:
                                        logger.warning(f"   ⚠️ Expression very long: {len(source_filter)} chars")
                                        logger.warning(f"   → Features count: {len(filtered_features)}, consider using MV")
                                else:
                                    logger.warning("   ⚠️ No features extracted")
                                    source_filter = self._empty_selection_filter()
                        else:
                            # Safe to reuse WHERE clause - no __source alias
                            # Remove trailing parentheses that belong to EXISTS, not to the WHERE condition
                            # Count opening and closing parentheses in the WHERE clause
                            # If we have more closing than opening, remove the extras
                            open_count = where_clause.count('(')
                            close_count = where_clause.count(')')

                            if close_count > open_count:
                                # Remove extra closing parentheses from the end
                                extra_closing = close_count - open_count
                                logger.debug(f"   → Found {extra_closing} extra closing parenthesis(es) to remove")

                                # Remove from the end
                                for _ in range(extra_closing):
                                    # Find last ')' and remove it
                                    last_paren_idx = where_clause.rfind(')')
                                    if last_paren_idx != -1:
                                        where_clause = where_clause[:last_paren_idx] + where_clause[last_paren_idx + 1:]

                                where_clause = where_clause.strip()

                            logger.debug(f"   → Extracted WHERE clause (length: {len(where_clause)} chars)")
                            logger.debug(f"   → Preview: '{where_clause[:100]}...'")
                            logger.debug(f"   → Parenthesis count: {where_clause.count('(')} open, {where_clause.count(')')} close")

                            # Use the WHERE clause as source_filter
                            # The backend will create a subquery: EXISTS (SELECT ... WHERE <this_clause>)
                            source_filter = where_clause
                            logger.debug(f"   ✅ Using optimized WHERE clause filter (avoids extracting {filtered_count} FIDs)")
                    else:
                        # Fallback: Extract FIDs but log warning about performance
                        logger.warning("   ⚠️ Could not extract WHERE clause, falling back to FID extraction")
                        logger.warning(f"   → This may generate large expression for {filtered_count} features")

                        # Extract FIDs from filtered features
                        filtered_features = self._features_of_the_selection()

                        if filtered_features:
                            source_filter = self._generate_fid_filter(filtered_features, backend_name=backend_name)
                            if source_filter and len(source_filter) > MAX_EXPRESSION_LENGTH:
                                logger.warning(f"   ⚠️ Generated expression very long: {len(source_filter)} chars")
                                logger.warning("   → Consider using materialized view optimization")
                        else:
                            logger.warning("   ⚠️ No features extracted from filtered layer")
                            source_filter = self._empty_selection_filter()
                else:
                    # Small dataset: Extract FIDs directly
                    logger.debug(f"   → Extracting FIDs from {filtered_count} filtered features")

                    filtered_features = self._features_of_the_selection()

                    if filtered_features:
                        source_filter = self._generate_fid_filter(filtered_features, backend_name=backend_name)
                        logger.debug(f"   ✅ Generated FID filter: {len(source_filter)} chars")
                    else:
                        logger.warning("   ⚠️ No features extracted from filtered layer")
                        source_filter = self._empty_selection_filter()
            else:
                # NO FILTER: Will match all source features (this is NORMAL when source layer already filtered)
                logger.debug("🎯 PostgreSQL EXISTS: PATH 3B - No source_filter (will use all source features)")
                if source_subset:
                    logger.debug(f"   → Source has subset but not usable: '{source_subset[:100]}...'")

        return source_filter

    @staticmethod
    def _is_single_source_exists(subset: Optional[str], extract_exists_clauses) -> bool:
        """Whether ``subset`` is one ``EXISTS (... AS __source ...)`` block and nothing else (2026-11-12)."""
        if not subset or '__buffer' in subset.lower():
            return False
        clauses = extract_exists_clauses(subset)
        if len(clauses) != 1 or str(clauses[0].get('alias', '')).lower() != '__source':
            return False
        try:
            from ...filtermate_core.filter.expression_combiner import normalize_expression
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.filter.expression_combiner import normalize_expression
        return normalize_expression(subset) == normalize_expression(clauses[0]['sql'])

    def _parse_complex_where_clause(self, where_clause: str) -> dict:
        """
        Parse complex WHERE clause to identify reusable components.

        FIXED v4.2.8: EXISTS subqueries are ALWAYS reusable, even if they contain __source.
        The __source in an EXISTS refers to the EXISTS's own FROM clause, not the outer query.

        FIXED v4.2.10: Improved EXISTS detection with better regex and parenthesis matching.
        Now correctly extracts nested EXISTS from complex WHERE clauses.

        Example: EXISTS (SELECT 1 FROM zone_pop AS __source WHERE ST_Intersects(...))
        This entire EXISTS can be combined with other EXISTS because __source is scoped
        to the subquery.

        This function decomposes a complex WHERE clause into:
        1. EXISTS subqueries (ALWAYS reusable - self-contained with own alias scope)
        2. Simple field conditions (reusable as-is)
        3. Non-EXISTS __source references (truly not reusable - outer query context)

        Args:
            where_clause: WHERE clause to parse (without leading "WHERE")

        Returns:
            dict: Parsed components with optimization strategy
        """
        result = {
            'exists_subqueries': [],
            'field_conditions': [],
            'source_dependent': [],
            'can_optimize': False,
            'optimization_strategy': 'none'
        }

        if not where_clause:
            return result

        # Step 1: Extract all EXISTS subqueries
        # Pattern: EXISTS (SELECT ... FROM ... AS alias WHERE ...)
        # FIXED v4.2.10: Also detect NOT EXISTS
        # FIXED v4.2.11: Better debug logging and parenthesis handling
        exists_matches = []

        # Debug: Log input for troubleshooting
        logger.debug(f"   → Parsing WHERE clause ({len(where_clause)} chars)")
        logger.debug(f"   → WHERE preview: {where_clause[:200]}...")

        # Find all EXISTS with proper parenthesis matching
        # FIXED v4.2.11: Improved pattern to catch EXISTS at any position
        i = 0
        search_count = 0
        while i < len(where_clause):
            search_count += 1
            if search_count > 100:  # Safety limit
                logger.warning("   ⚠️ EXISTS search limit reached (100 iterations)")
                break

            # FIXED: Match both EXISTS and NOT EXISTS, with optional whitespace
            match = re.search(r'(?:NOT\s+)?EXISTS\s*\(', where_clause[i:], re.IGNORECASE)
            if not match:
                logger.debug(f"   → No more EXISTS found after position {i}")
                break

            start = i + match.start()
            # Position at the opening parenthesis after EXISTS
            paren_open_pos = i + match.end() - 1  # -1 because match.end() is after '('

            logger.debug(f"   → Found EXISTS keyword at position {start}, paren at {paren_open_pos}")

            # Find matching closing parenthesis
            paren_count = 1  # We've already seen the opening paren
            j = paren_open_pos + 1

            while j < len(where_clause) and paren_count > 0:
                if where_clause[j] == '(':
                    paren_count += 1
                elif where_clause[j] == ')':
                    paren_count -= 1
                j += 1

            if paren_count == 0:
                # Found matching closing paren (j is now at position after ')')
                exists_sql = where_clause[start:j]
                exists_matches.append({
                    'sql': exists_sql,
                    'start': start,
                    'end': j
                })
                logger.debug(f"   ✓ Extracted EXISTS subquery ({len(exists_sql)} chars)")
                logger.debug(f"   → EXISTS preview: {exists_sql[:100]}...")
                i = j
            else:
                # No matching paren found, skip this match
                logger.warning(f"   ⚠️ Unbalanced parentheses in EXISTS at position {start} (count={paren_count})")
                logger.debug(f"   → Context: ...{where_clause[max(0, start - 20):start + 50]}...")
                i = paren_open_pos + 1

        logger.debug(f"   → Total EXISTS extracted: {len(exists_matches)}")

        # Step 2: Extract remaining parts (after removing EXISTS)
        remaining = where_clause
        for exists_match in reversed(exists_matches):  # Remove from end to preserve indices
            remaining = remaining[:exists_match['start']] + remaining[exists_match['end']:]

        # Clean up remaining (remove AND/OR at boundaries)
        remaining = remaining.strip()
        remaining = re.sub(r'^\s*(AND|OR)\s+', '', remaining, flags=re.IGNORECASE)
        remaining = re.sub(r'\s+(AND|OR)\s*$', '', remaining, flags=re.IGNORECASE)

        # Step 3: Split remaining into individual conditions (NON-EXISTS conditions only)
        if remaining:
            # Simple split by AND/OR (basic implementation)
            # Note: Nested condition parsing is basic. Complex nested expressions
            # may not parse correctly. Enhancement planned for future versions.
            conditions = re.split(r'\s+(AND|OR)\s+', remaining, flags=re.IGNORECASE)

            for part in conditions:
                part = part.strip()
                if part.upper() in ('AND', 'OR') or not part:
                    continue

                # CRITICAL FIX: Check if condition references __source in NON-EXISTS context
                # (EXISTS already removed, so any __source here is truly outer-query dependent)
                if '__source' in part.lower() or re.search(r'\b__\w+\b', part.lower()):
                    result['source_dependent'].append(part)
                else:
                    result['field_conditions'].append(part)

        # Step 4: Analyze EXISTS subqueries
        # CRITICAL: EXISTS are ALWAYS reusable regardless of internal __source usage
        for exists_match in exists_matches:
            exists_sql = exists_match['sql']

            # Extract alias from "FROM table AS alias"
            alias_match = re.search(r'FROM\s+[\w"\.]+\s+AS\s+(\w+)', exists_sql, re.IGNORECASE)
            alias = alias_match.group(1) if alias_match else '__source'

            # Extract table name
            table_match = re.search(r'FROM\s+([\w"\.]+)\s+AS', exists_sql, re.IGNORECASE)
            table = table_match.group(1) if table_match else 'unknown'

            result['exists_subqueries'].append({
                'sql': exists_sql,
                'alias': alias,
                'table': table.strip('"'),
                'reusable': True  # EXISTS are ALWAYS self-contained and reusable
            })

        # Step 5: Determine optimization strategy
        # EXISTS are reusable, field_conditions are reusable
        # Only source_dependent (non-EXISTS __source refs) are not reusable
        has_reusable = len(result['exists_subqueries']) > 0 or len(result['field_conditions']) > 0
        has_non_reusable = len(result['source_dependent']) > 0

        # FIXED v4.2.10: Debug logging for troubleshooting
        logger.debug(f"   → Parse results: {len(result['exists_subqueries'])} EXISTS, "
                    f"{len(result['field_conditions'])} field, {len(result['source_dependent'])} source-dep")
        if result['source_dependent']:
            for sd in result['source_dependent'][:3]:  # Show first 3
                logger.debug(f"      - source_dependent: {sd[:60]}...")

        if has_reusable and not has_non_reusable:
            result['optimization_strategy'] = 'full'
            result['can_optimize'] = True
        elif has_reusable and has_non_reusable:
            result['optimization_strategy'] = 'partial'
            result['can_optimize'] = True
        else:
            # FIXED v4.2.10: If we only have source_dependent, the entire WHERE is about __source
            # This is normal for spatial filters - the whole expression depends on __source geometry
            # In this case, FID extraction is the only option
            result['optimization_strategy'] = 'none'
            result['can_optimize'] = False
            logger.debug("   → No reusable components: WHERE depends entirely on __source geometry")

        return result

    def _combine_subqueries_optimized(self, parsed_where: dict, source_table: str, pk_field: str) -> Optional[str]:
        """
        Combine parsed WHERE components into optimized source_filter.

        FIXED v4.2.8: Smart combination WITHOUT fallback FID extraction for EXISTS.

        Strategy:
        1. Reuse ALL self-contained EXISTS subqueries (zone_pop, buffer, etc.)
        2. Include simple field conditions (prefix with source table if needed)
        3. ONLY for non-EXISTS source-dependent parts: Extract FIDs (rare case)

        The key fix: EXISTS from zone_pop/buffer should be COMBINED, not converted to FIDs!

        Args:
            parsed_where: Output from _parse_complex_where_clause()
            source_table: Source table name for field qualification
            pk_field: Primary key field name for FID extraction fallback (only non-EXISTS)

        Returns:
            Optional[str]: Optimized source_filter combining all reusable components
        """
        if not parsed_where['can_optimize']:
            return None

        parts = []

        # Step 1: Add ALL EXISTS subqueries (zone_pop, buffer, etc.)
        # CRITICAL: These are ALREADY complete and reusable - just combine them!
        for exists_info in parsed_where['exists_subqueries']:
            parts.append(exists_info['sql'])
            logger.debug(f"   ✅ Adding EXISTS from table '{exists_info['table']}' (reusable)")

        # Step 2: Add simple field conditions (qualify with source table if needed)
        for field_condition in parsed_where['field_conditions']:
            # Check if already qualified (contains table name or quotes)
            if '"' in field_condition or '.' in field_condition:
                # Already qualified or quoted, use as-is
                parts.append(field_condition)
            else:
                # Qualify with source table
                # This is a simplification - proper qualification is complex
                parts.append(field_condition)
            logger.debug("   ✅ Adding field condition (reusable)")

        # Step 3: Handle ONLY non-EXISTS source-dependent parts (should be rare!)
        # These are conditions like: ST_Intersects(__source.geom, ...) OUTSIDE of EXISTS
        if parsed_where['source_dependent']:
            logger.warning(f"   ⚠️ Found {len(parsed_where['source_dependent'])} NON-EXISTS source-dependent conditions")
            logger.warning("   → These require FID extraction (unusual - most __source should be in EXISTS)")

            # For non-EXISTS __source references, we MUST extract FIDs
            # This should be rare - most spatial filters use EXISTS subqueries
            from qgis.core import QgsFeatureRequest

            if self.source_layer:
                request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
                filtered_features = list(layer_features(_own_reading(self.source_layer), request))

                if filtered_features:
                    fid_filter = self._generate_fid_filter(filtered_features, backend_name='postgresql')
                    if fid_filter:
                        parts.append(fid_filter)
                        logger.debug(f"   → Generated FID IN clause for {len(filtered_features)} features")
                else:
                    logger.warning("   ⚠️ No features for non-EXISTS source-dependent conditions")
                    return None

        # Step 4: Combine all parts with AND
        if not parts:
            logger.warning("   ⚠️ No optimizable parts found")
            return None

        if len(parts) == 1:
            combined = parts[0]
        else:
            # Wrap each part in parentheses and combine with AND
            combined = ' AND '.join(f'({part})' for part in parts)

        logger.debug(f"   ✅ OPTIMIZED FILTER with {len(parts)} components combined:")
        logger.debug(f"      - EXISTS subqueries: {len(parsed_where['exists_subqueries'])} (zone_pop, buffer, etc.)")
        logger.debug(f"      - Field conditions: {len(parsed_where['field_conditions'])}")
        logger.debug(f"      - FID extraction needed: {len(parsed_where['source_dependent'])} (non-EXISTS __source)")
        logger.debug(f"      → Total combined length: {len(combined)} chars (vs {len(combined) if len(parsed_where['source_dependent']) == 0 else 'would be 50000+'} for full FID extraction)")

        return combined

    def _generate_field_value_filter(self, field_values: List[Any], field_name: str, backend_name: str = 'postgresql') -> Optional[str]:
        """
        Generate "field IN (...)" filter from field values.

        Used for custom selection with simple field when task_features contains
        values instead of QgsFeature objects.

        Args:
            field_values: List of field values (strings, ints, etc.)
            field_name: Name of the field to filter on
            backend_name: Backend name ('postgresql', 'ogr', 'spatialite')

        Returns:
            Optional[str]: Field filter SQL (e.g., '"field" IN (val1, val2, ...)')
        """
        if not field_values or not field_name:
            logger.warning("No field values or field name for filter generation")
            return None

        # Get source table name for qualification
        source_table_name = self._get_source_table_name()

        # Format field values for SQL
        formatted_values = []
        for value in field_values:
            if value is None or value == "":
                continue
            # Detect if value is numeric or string
            if isinstance(value, (int, float)):
                formatted_values.append(str(value))
            else:
                # String value - escape single quotes
                escaped_value = str(value).replace("'", "''")
                formatted_values.append(f"'{escaped_value}'")

        if not formatted_values:
            logger.warning("No valid field values after formatting")
            return None

        # Build filter
        if source_table_name:
            field_ref = f'"{source_table_name}"."{field_name}"'
        else:
            field_ref = f'"{field_name}"'

        values_str = ', '.join(formatted_values)
        filter_sql = f'{field_ref} IN ({values_str})'

        logger.debug(f"Generated field value filter: {field_ref} IN ({len(formatted_values)} values)")

        return filter_sql

    def _selection_qgis_expression(self) -> str:
        """The QGIS expression of this filter's selection, '' when it recorded none (PATH 3A)."""
        if self.task_parameters.get('source_selection_after_task') is None:
            return ''
        return (self.task_parameters.get('task', {}).get('expression') or '').strip()

    def _features_of_the_selection(self, limit: Optional[int] = None) -> List[Any]:
        """The source features of the selection, read through the source layer (PATH 3A).

        2026-11-12: the layer keeps its previous subset until finished(), so its
        features were those of the PREVIOUS filter whatever the new selection.
        When this filter recorded its selection (old subset AND the new
        expression, see ExpressionFacadeHandler._source_selection), its QGIS
        expression is read through that subset too.

        2026-11-12 (review): under OR and replace the selection is x alone, read
        on the whole layer (an x holding an EXISTS came here and kept only the
        features of the old subset); an expression that does not parse or fails
        to evaluate is refused, as SpatiaLite's _features_matching does (it read
        nothing, and FALSE emptied the targets with no word).

        2026-11-13: read in the variables of the source layer (with_layer_context),
        also through its copy without subset: ``"pop" > @seuil`` read NULL and
        kept nothing, refused or emptying the targets.

        Args:
            limit: Read at most this many features (None: all of them).

        Raises:
            SourceSelectionError: The selection cannot be read.
        """
        from qgis.core import QgsFeatureRequest
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)
        if limit is not None:
            request.setLimit(limit)
        expression = self._selection_qgis_expression()
        if not expression:
            return list(layer_features(_own_reading(self.source_layer), request))
        from qgis.core import QgsExpression
        parsed = QgsExpression(expression)
        if parsed.hasParserError():
            logger.error(f"   ❌ The source selection does not parse: {parsed.parserErrorString()}")
            raise _source_selection_refusal(name_of(self.source_layer), unreadable=True)
        request.setFilterExpression(expression)
        _with_source_context(request, self.source_layer, self.task_parameters)
        layer = self.source_layer
        if self.task_parameters.get('source_selection_reads_whole_layer') and layer.subsetString():
            layer = self._unfiltered_source() or layer
        try:
            return list(_read_features(layer, request))
        except Exception as e:
            logger.error(f"   ❌ The source selection failed: {e}")
            raise _source_selection_refusal(name_of(self.source_layer), unreadable=True) from e

    def _unfiltered_source(self) -> Optional[QgsVectorLayer]:
        """A second layer on the data source of the source layer, without its subset; None when it cannot be opened.

        adapters.backends.source_refusal.unfiltered_copy, the one place that makes such copies (a PostgreSQL URI
        keeps its ``checkPrimaryKeyUnicity`` there, which QGIS 3.22 drops when it reads a URI back).
        Opened for each reading, in the task thread, never kept: a layer made in
        the worker must not outlive it.
        """
        try:
            from ...adapters.backends.source_refusal import unfiltered_copy
        except ImportError:  # plugin root on sys.path in pure unit tests
            from adapters.backends.source_refusal import unfiltered_copy
        return unfiltered_copy(self.source_layer)

    def check_source_selection(self) -> None:
        """Refuse, before any target, a selection that keeps no source feature or cannot be read.

        2026-11-12 (review): without any feature sent, the distant PostgreSQL
        filters are made of the selection: its SQL (PATH 2) or the keys read from
        its QGIS expression (PATH 3A). One keeping nothing emptied every target
        with no word (FALSE, or SQL matching nothing), one QGIS could not read
        too (PATH 3A), while SpatiaLite / OGR refuse both while preparing the
        source geometry (SourceSelectionError). The refusal must come before the
        first target: a refused filter only drops the subset queued for the
        source (FilterEngineTask.execute_filtering).

        The selection is read as PATH 3A reads it (_features_of_the_selection),
        one feature at most. Nothing is read when features were sent (PATH 1: the
        same lookups as _prepare_source_filter, ATTEMPT 1 to 3) or when no
        selection was recorded (all features / field-based modes, a key list).

        2026-12-28: features sent that cannot be read are refused here too, when there is no other: their list was
        empty, and the targets were filtered by the whole source.

        Raises:
            SourceSelectionError: The selection keeps no feature or cannot be read.
        """
        task = self.task_parameters.get('task', {})
        if task.get('features') and all(self._is_unreadable(feature) for feature in task['features']):
            raise _source_selection_refusal(name_of(self.source_layer), unreadable=True)
        if not self._selection_qgis_expression():
            return
        if task.get('features') or task.get('feature_fids') or self.source_layer.selectedFeatureCount() > 0:
            return
        if not self._features_of_the_selection(limit=1):
            logger.warning("   ⚠️ The source selection keeps no feature: nothing is filtered")
            raise _source_selection_refusal(name_of(self.source_layer))

    def _empty_selection_filter(self) -> Optional[str]:
        """The source filter when the selection read keeps no feature (PATH 3A).

        2026-11-12: None means every source feature, so a selection keeping none
        filtered the targets by the whole source. The selection of this filter
        then matches no source feature, as PATH 2 does with an empty selection.
        Without a recorded selection the former None stays.
        """
        return 'FALSE' if self._selection_qgis_expression() else None

    def _generate_fid_filter(self, task_features: List[Any], backend_name: str = 'postgresql') -> Optional[str]:
        """
        Generate "pk IN (...)" filter from task_features.

        For PostgreSQL with large selections (> threshold), creates a temporary
        materialized view to optimize EXISTS queries.
        For non-PostgreSQL backends (OGR, Spatialite), always uses inline IN clause.

        Args:
            task_features: List of QgsFeature objects or feature dicts
            backend_name: Backend name ('postgresql', 'ogr', 'spatialite')

        Returns:
            Optional[str]: FID filter SQL or None if PK field not found
        """
        # Get primary key field name
        pk_field = self._detect_primary_key_field()
        if not pk_field:
            logger.warning("Could not detect primary key field for FID filter")
            return None

        # Extract feature IDs
        fids = self._extract_feature_ids(task_features, pk_field)
        if len(fids) < len(task_features):
            self._warn_of_unread_features(len(task_features) - len(fids))
        if not fids:
            logger.warning("No FIDs extracted from task_features")
            return None

        # Get source table name for qualification
        source_table_name = self._get_source_table_name()

        # Check if we should create MV for large selections
        # MV optimization is ONLY available for PostgreSQL backend
        thresholds = self._get_optimization_thresholds()
        source_mv_fid_threshold = thresholds.get('source_mv_fid_threshold', 500)

        # Normalize backend name for comparison
        backend_lower = backend_name.lower() if backend_name else 'unknown'
        is_postgresql = backend_lower == 'postgresql'

        # Check if PostgreSQL backend is actually available
        postgresql_available = False
        if is_postgresql:
            try:
                from ..ports import get_backend_services
                _backend_services = get_backend_services()
                PostgreSQLGeometricFilter = _backend_services.get_postgresql_geometric_filter()
                postgresql_available = PostgreSQLGeometricFilter is not None
            except Exception:
                postgresql_available = False

        if is_postgresql and postgresql_available and len(fids) > source_mv_fid_threshold:
            # Large selection on PostgreSQL: create MV for optimization
            return self._create_source_selection_mv_filter(
                fids,
                pk_field,
                source_table_name
            )
        else:
            # Non-PostgreSQL backend OR small selection OR PostgreSQL unavailable:
            # Always use inline IN clause
            if len(fids) > source_mv_fid_threshold and not postgresql_available:
                logger.debug(f"   ℹ️ Large selection ({len(fids)} FIDs) but PostgreSQL unavailable")
                logger.debug(f"   → Using inline IN clause for {backend_name} backend")
            return self._create_inline_fid_filter(
                fids,
                pk_field,
                source_table_name
            )

    def _detect_primary_key_field(self) -> Optional[str]:
        """
        Detect primary key field name from source layer.

        Tries in order:
        1. Layer's primaryKeyAttributes()
        2. Common PK names: 'fid', 'id', 'gid', 'ogc_fid'

        Returns:
            Optional[str]: Primary key field name or None
        """
        if not self.source_layer:
            return None

        # Try to get from provider
        try:
            pk_attrs = self.source_layer.primaryKeyAttributes()
            if pk_attrs:
                fields = self.source_layer.fields()
                return fields[pk_attrs[0]].name()
        except Exception:  # nosec B110 - fall back to common PK name search below
            pass

        # Fallback: try common PK names
        for common_pk in ['fid', 'id', 'gid', 'ogc_fid']:
            if self.source_layer.fields().indexOf(common_pk) >= 0:
                return common_pk

        return None

    @staticmethod
    def _is_unreadable(feature: Any) -> bool:
        """Whether the feature sent was deleted by QGIS meanwhile (a value of a field, sent in its place, is not)."""
        try:
            if hasattr(feature, 'id'):
                feature.id()
        except RuntimeError:
            return True
        return False

    def _warn_of_unread_features(self, count: int) -> None:
        """Say that ``count`` features sent are not in the list: the smaller result looked complete (2026-12-28)."""
        try:
            from ...adapters.backends.source_refusal import unread_features_warning
        except ImportError:  # imported from the repository root (tests)
            from adapters.backends.source_refusal import unread_features_warning
        note_result = getattr(self.task_parameters.get('_parent_task'), '_note_result', None)
        if note_result is not None:
            note_result(unread_features_warning(name_of(self.source_layer), count), warn=True)

    def _extract_feature_ids(
        self,
        task_features: List[Any],
        pk_field: str
    ) -> List[Any]:
        """
        Extract feature IDs from task_features list.

        Args:
            task_features: List of QgsFeature objects or dicts
            pk_field: Primary key field name

        Returns:
            List[Any]: List of feature ID values
        """
        fids = []
        for f in task_features:
            try:
                # QgsFeature object
                if hasattr(f, 'attribute'):
                    fid_val = f.attribute(pk_field)
                    if fid_val is not None:
                        fids.append(fid_val)
                    else:
                        # Fallback to QGIS FID if attribute is null
                        if hasattr(f, 'id'):
                            fids.append(f.id())
                elif hasattr(f, 'id'):
                    # Legacy fallback
                    fids.append(f.id())
                elif isinstance(f, dict) and pk_field in f:
                    # Dict-based feature
                    fids.append(f[pk_field])
            except Exception as e:
                logger.debug(f"Could not extract ID from feature: {e}")

        return fids

    def _get_source_table_name(self) -> Optional[str]:
        """
        Get actual database table name for source layer.

        Returns:
            Optional[str]: Table name or None
        """
        # Try param_source_table (set by task)
        source_table_name = self.task_parameters.get('param_source_table')

        if not source_table_name and self.source_layer:
            # Try to get from layer URI
            try:
                uri = QgsDataSourceUri(source_of(self.source_layer))
                source_table_name = uri.table()
            except Exception:
                source_table_name = name_of(self.source_layer)

        return source_table_name

    def _get_optimization_thresholds(self) -> Dict[str, int]:
        """
        Get performance optimization thresholds.

        Returns:
            Dict[str, int]: Thresholds configuration
        """
        # Default thresholds
        return {
            'source_mv_fid_threshold': 500,  # Create MV when > 500 FIDs
        }

    @staticmethod
    def _selection_cache_key(fids: List[Any], pk_field: str, source_table_name: Optional[str]) -> tuple:
        """Key identifying a source selection (order-insensitive) within a task."""
        return (source_table_name, pk_field, tuple(sorted(str(fid) for fid in fids)))

    def _create_source_selection_mv_filter(
        self,
        fids: List[Any],
        pk_field: str,
        source_table_name: Optional[str]
    ) -> Optional[str]:
        """
        Create materialized view for large source selection.

        Returns filter like: "table"."pk" IN (SELECT pk FROM mv_src_sel_XXX)

        Args:
            fids: List of feature IDs
            pk_field: Primary key field name
            source_table_name: Source table name

        Returns:
            Optional[str]: MV-based filter or inline filter on failure
        """
        logger.debug(f"🗄️ Source selection ({len(fids)} FIDs) > threshold (500)")
        cache_key = self._selection_cache_key(fids, pk_field, source_table_name)
        cached = self._source_selection_mv_cache.get(cache_key)
        if cached:
            logger.debug("   → Reusing the source selection MV filter built for this task")
            return cached
        logger.debug("   → Creating temporary MV for optimized EXISTS query")

        # Get geometry field name
        source_geom_field = self._get_source_geom_field()

        # FIXED v4.2.10: Get connection from source layer FIRST, then pass to backend
        connection = None
        if self.source_layer:
            try:
                from ...infrastructure.utils.layer_utils import get_datasource_connexion_from_layer
                connection, _ = get_datasource_connexion_from_layer(self.source_layer)
                if connection:
                    logger.debug("   → Got connection from source layer")
            except Exception as conn_err:
                logger.debug(f"   → Could not get connection from layer: {conn_err}")

        # Create MV using backend method
        from ..ports import get_backend_services
        _backend_services = get_backend_services()
        PostgreSQLGeometricFilter = _backend_services.get_postgresql_geometric_filter()
        if not PostgreSQLGeometricFilter:
            # GRACEFUL FALLBACK: PostgreSQL backend not available
            # Fall back to inline IN clause instead of raising exception
            logger.warning("   ⚠️ PostgreSQL backend not available, using inline IN clause")
            return self._create_inline_fid_filter(fids, pk_field, source_table_name)

        try:
            # FIXED v4.2.10: Pass connection in task_parameters for MV creation
            task_params_with_conn = dict(self.task_parameters) if self.task_parameters else {}
            task_params_with_conn['connection'] = connection
            pg_backend = PostgreSQLGeometricFilter(task_parameters=task_params_with_conn)
        except Exception as e:
            logger.warning(f"   ⚠️ Failed to create PostgreSQL backend: {e}")
            return self._create_inline_fid_filter(fids, pk_field, source_table_name)

        # Check if the backend has create_source_selection_mv method
        if not hasattr(pg_backend, 'create_source_selection_mv'):
            # Method not implemented yet - use inline fallback
            logger.warning("   ⚠️ create_source_selection_mv not implemented, using inline IN clause")
            return self._create_inline_fid_filter(fids, pk_field, source_table_name)

        try:
            mv_ref = pg_backend.create_source_selection_mv(
                layer=self.source_layer,
                fids=fids,
                pk_field=pk_field,
                geom_field=source_geom_field
            )
        except Exception as e:
            logger.warning(f"   ⚠️ MV creation failed: {e}")
            return self._create_inline_fid_filter(fids, pk_field, source_table_name)

        if mv_ref:
            # Use MV reference in filter
            if source_table_name:
                source_filter = f'"{source_table_name}".{quote_identifier(pk_field)} IN (SELECT pk FROM {mv_ref})'  # nosec B608
            else:
                source_filter = f'{quote_identifier(pk_field)} IN (SELECT pk FROM {mv_ref})'  # nosec B608

            # Store MV reference for cleanup
            self._source_selection_mvs.append(mv_ref)
            record_task_view(self.task_parameters, mv_ref)
            self._source_selection_mv_cache[cache_key] = source_filter

            logger.debug(f"   ✓ MV created: {mv_ref}")
            logger.debug(f"   → Using source selection MV ({len(fids)} features) for EXISTS optimization")
            return source_filter
        else:
            # MV creation failed, fall back to inline IN clause
            logger.warning("   ⚠️ MV creation failed, using inline IN clause (may be slow)")
            return self._create_inline_fid_filter(fids, pk_field, source_table_name)

    def _create_inline_fid_filter(
        self,
        fids: List[Any],
        pk_field: str,
        source_table_name: Optional[str]
    ) -> str:
        """
        Create inline "pk IN (...)" filter with size limit protection.

        FIXED v4.2.10: Added expression size limit and chunking.
        - Max 10,000 FIDs per IN clause (prevents 80KB+ expressions)
        - Multiple IN clauses combined with OR for very large selections
        - Warning log when expression is very large

        Args:
            fids: List of feature IDs
            pk_field: Primary key field name
            source_table_name: Source table name

        Returns:
            str: Inline FID filter SQL (possibly with OR for large selections)
        """
        # FIXED v4.2.10: Size limit protection (configurable via APP.OPTIONS.EXPRESSION_BUILDER)
        try:
            from ...config.config import ENV_VARS, _get_option_value
            _eb_cfg = ENV_VARS.get('CONFIG_DATA', {}).get('APP', {}).get('OPTIONS', {}).get('EXPRESSION_BUILDER', {})
            MAX_FIDS_PER_CLAUSE = _get_option_value(_eb_cfg.get('max_fids_per_in_clause'), 5000)
            MAX_TOTAL_FIDS = _get_option_value(_eb_cfg.get('absolute_fid_limit'), 50000)
        except (ImportError, AttributeError, TypeError):
            MAX_FIDS_PER_CLAUSE = 5000
            MAX_TOTAL_FIDS = 50000

        if len(fids) > MAX_TOTAL_FIDS:
            logger.warning(
                f"   ⚠️ VERY LARGE selection ({len(fids)} FIDs) - truncating to {MAX_TOTAL_FIDS}"
            )
            logger.warning(
                "   → Consider using PostgreSQL with MV optimization for better performance"
            )
            fids = fids[:MAX_TOTAL_FIDS]
        elif len(fids) > MAX_FIDS_PER_CLAUSE:
            logger.debug(
                f"   ℹ️ Large selection ({len(fids)} FIDs) - will use chunked IN clauses"
            )

        # Build table-qualified field reference
        if source_table_name:
            field_ref = f'"{source_table_name}".{quote_identifier(pk_field)}'
        else:
            field_ref = quote_identifier(pk_field)

        # Chunk FIDs if needed
        if len(fids) <= MAX_FIDS_PER_CLAUSE:
            # Single IN clause
            fids_str = self._format_pk_values_for_sql(fids, pk_field)
            return f'{field_ref} IN ({fids_str})'
        else:
            # Multiple IN clauses combined with OR
            chunks = []
            for i in range(0, len(fids), MAX_FIDS_PER_CLAUSE):
                chunk = fids[i:i + MAX_FIDS_PER_CLAUSE]
                chunk_str = self._format_pk_values_for_sql(chunk, pk_field)
                chunks.append(f'{field_ref} IN ({chunk_str})')

            # Combine with OR
            combined = ' OR '.join(f'({c})' for c in chunks)
            logger.debug(f"   → Created {len(chunks)} chunked IN clauses")

            return f'({combined})'

    def _get_source_geom_field(self) -> str:
        """
        Get source layer's geometry field name.

        Returns:
            str: Geometry field name (defaults to 'geom')
        """
        source_geom_field = self.task_parameters.get('param_source_geom')

        if not source_geom_field and self.source_layer:
            try:
                uri = QgsDataSourceUri(source_of(self.source_layer))
                source_geom_field = uri.geometryColumn() or 'geom'
            except Exception:
                source_geom_field = 'geom'

        return source_geom_field or 'geom'

    def _format_pk_values_for_sql(
        self,
        fids: List[Any],
        pk_field: str
    ) -> str:
        """
        Format primary key values for SQL IN clause.

        CENTRALIZED v4.3.8: Delegates to infrastructure.database.sql_utils.format_pk_values_for_sql

        Args:
            fids: List of feature ID values
            pk_field: Primary key field name

        Returns:
            str: Comma-separated formatted values
        """
        # Import centralized function
        from ...infrastructure.database.sql_utils import format_pk_values_for_sql

        return format_pk_values_for_sql(
            values=fids,
            pk_field=pk_field,
            layer=self.source_layer
        )


# =============================================================================
# STANDALONE FUNCTIONS (for backward compatibility with imports)
# =============================================================================

def build_feature_id_expression(
    features_ids: List[str],
    primary_key_name: str,
    table_name: Optional[str],
    provider_type: str,
    is_numeric: bool = True,
    dialect: str = 'sql',
    in_list_max: Optional[int] = None
) -> str:
    """
    Build SQL IN expression from list of feature IDs.

    Handles provider-specific syntax:
    - PostgreSQL: "table"."pk" IN (...)
    - Spatialite/OGR: "pk" IN (...) or fid IN (unquoted for compatibility)

    Args:
        features_ids: List of feature ID values (as strings)
        primary_key_name: Primary key field name; FID, in capitals, is the feature id of an OGR file
        table_name: Table name (optional, used for PostgreSQL qualified syntax)
        provider_type: Provider type ('postgresql', 'spatialite', 'ogr')
        is_numeric: Whether PK is numeric (affects quoting)
        dialect: 'sql' or 'qgis' (a QGIS expression subset: backslashes escaped)
        in_list_max: Most literals in one IN list (Oracle: 1000), longer lists are ORed

    Returns:
        str: SQL IN expression
    """
    if not features_ids:
        return ""

    # 2026-10-17: one literal formatter for every provider (repr() wrote
    # "L'Isle-Jourdain", an identifier in SQL; a numeric key list joined the
    # values as they came).
    try:
        from ...filtermate_core.filter.pk_formatter import format_key_literal
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.filter.pk_formatter import format_key_literal
    literals = [format_key_literal(fid, is_numeric, dialect) for fid in features_ids]

    # CRITICAL FIX v2.8.10: Use unquoted 'fid' for OGR/GeoPackage compatibility
    # OGR driver does NOT support quoted "fid" in setSubsetString()
    if provider_type in ('ogr', 'spatialite'):
        field_ref = primary_key_name if primary_key_name in ('fid', 'FID') else quote_identifier(primary_key_name)
    elif table_name:  # PostgreSQL
        field_ref = f'{quote_identifier(table_name)}.{quote_identifier(primary_key_name)}'
    else:
        field_ref = quote_identifier(primary_key_name)
    if in_list_max and len(literals) > in_list_max:
        lists = [f'{field_ref} IN ({", ".join(literals[i:i + in_list_max])})'
                 for i in range(0, len(literals), in_list_max)]
        return "(" + " OR ".join(lists) + ")"
    return f'{field_ref} IN ({", ".join(literals)})'


def build_combined_filter_expression(
    new_expression: str,
    old_subset: Optional[str],
    combine_operator: Optional[str],
    sanitize_fn: Optional[callable] = None
) -> str:
    """
    Combine new filter expression with existing subset using specified operator.

    Used for combining new spatial/attribute filters with existing layer filters.

    Args:
        new_expression: New filter expression to apply
        old_subset: Existing subset string from layer (optional)
        combine_operator: SQL operator ('AND', 'OR', 'NOT') (optional)
        sanitize_fn: Optional callback to sanitize old_subset
            Signature: sanitize_fn(subset: str) -> str

    Returns:
        str: Combined filter expression
    """
    try:
        from ...filtermate_core.filter.expression_combiner import combine_without_old_subset
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.filter.expression_combiner import combine_without_old_subset

    # 2026-11-12: no old subset: NOT ( new ) under AND NOT
    if not old_subset or not combine_operator:
        return combine_without_old_subset(new_expression, combine_operator)

    # Sanitize old_subset to remove non-boolean display expressions
    if sanitize_fn:
        old_subset = sanitize_fn(old_subset)
        if not old_subset:
            return combine_without_old_subset(new_expression, combine_operator)

    # 2026-10-17: always ( old ) OP ( new ). An old subset containing WHERE
    # (subquery, value) used to be re-joined unparenthesized.
    try:
        from ...filtermate_core.filter.expression_combiner import wrap_combination
    except ImportError:  # loaded outside the plugin package (unit tests)
        from filtermate_core.filter.expression_combiner import wrap_combination
    return wrap_combination(old_subset, combine_operator, new_expression)


# Module exports
__all__ = [
    'ExpressionBuilder',
    'build_feature_id_expression',
    'build_combined_filter_expression',
]
