"""
Filter Orchestrator - Core Geometric Filtering Coordination

This module extracts the geometric filtering orchestration logic from
the FilterEngineTask God Class (7,015 lines). It coordinates:

1. Backend selection and preparation (PostgreSQL/Spatialite/OGR)
2. Source geometry preparation per backend requirements
3. Filter expression building delegation
4. Backend execution with intelligent fallback mechanisms
5. Subset string management and combination strategies

Part of EPIC-1 Phase E12 (Filter Orchestration Extraction).

Hexagonal Architecture:
- Uses ports: BackendPort (adapters/backends/)
- Used by: FilterEngineTask (modules/tasks/)
- Delegates to: ExpressionBuilder, ResultProcessor
"""

import logging
import re
from typing import Optional, Dict, Any, Tuple
from qgis.core import (
    QgsVectorLayer,
    QgsMessageLog,
    Qgis
)

from ..ports import get_backend_services
try:
    from ...filtermate_core.domain.exceptions import BackendError
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.exceptions import BackendError
try:
    from ...filtermate_core.filter.expression_sanitizer import (
        _is_standalone_display_expression, contains_well_formed_exists)
except ImportError:  # imported from the repository root (tests)
    from filtermate_core.filter.expression_sanitizer import (
        _is_standalone_display_expression, contains_well_formed_exists)
try:
    from ...infrastructure.logging.redaction import mask_sensitive_text
except ImportError:  # imported from the repository root (tests)
    from infrastructure.logging.redaction import mask_sensitive_text
from ...infrastructure.constants import (
    PROVIDER_POSTGRES, PROVIDER_SPATIALITE, PROVIDER_OGR, PROVIDER_MEMORY,
    QGIS_PROVIDER_POSTGRES,
)

try:
    from ...filtermate_core.domain.layer_facts import id_of, name_of, provider_key_of
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.domain.layer_facts import id_of, name_of, provider_key_of

_backend_services = get_backend_services()
BackendFactory = _backend_services.get_backend_factory()

logger = logging.getLogger('filter_mate')

# Returned by a backend's build_expression() to hand the layer to the OGR
# backend (adapters/backends/spatialite/expression_builder.USE_OGR_FALLBACK).
# It must never reach apply_filter() nor a subset string.
OGR_FALLBACK_SENTINEL = "__USE_OGR_FALLBACK__"

# 2026-10-17: a key list written by a previous spatial step: ``"fid" IN (...)``,
# ``"<primary key>" IN (...)`` (PostgreSQL, ``cleabs``, ``ogc_fid``...), the
# JSON form ``"fid" IN (SELECT value FROM json_each('...'))`` (a text key:
# ``"code" COLLATE BINARY IN (...)``), a Disjoint complement ``NOT ("fid" IN (...))``, or an empty / full result.
_KEY_LIST_SUBSET_RE = re.compile(
    r"""^\s*(?:NOT\s*\(\s*)?\(?\s*(["']?)(?P<name>[A-Za-z_]\w*)\1(?:\s+COLLATE\s+BINARY)?\s+(?:IN\s*\(|=\s*-?\d+)""",
    re.IGNORECASE,
)
_CONSTANT_SUBSETS = ("1 = 0", "1 = 1", "1=0", "1=1")
# Shapes of the style / display expressions a layer subset may hold (see _determine_subset_strategy)
_STYLE_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE | re.DOTALL) for pattern in (
    r'AND\s+TRUE\s*\)',                   # Rule-based style
    r'THEN\s+true\b',                     # CASE THEN true
    r'THEN\s+false\b',                    # CASE THEN false
    r"coalesce\s*\([^)]+,\s*'",          # Display expression
    r'SELECT\s+CASE\s+',                  # SELECT CASE expression
    r'\(\s*CASE\s+WHEN\s+.+THEN\s+true',  # CASE WHEN ... THEN true
))


class FilterOrchestrator:
    """
    Orchestrates geometric filtering across different backend types.

    Responsibilities:
    - Select appropriate backend based on layer provider and forced settings
    - Prepare source geometries in formats required by each backend
    - Coordinate filter application with intelligent fallback chains
    - Manage subset string combination strategies (REPLACE vs COMBINE)
    - Handle backend failures gracefully (Spatialite → OGR, PostgreSQL → OGR)

    This class extracts ~500 lines of orchestration logic from FilterEngineTask,
    enabling cleaner separation of concerns and easier testing.
    """

    def __init__(
        self,
        task_parameters: Dict[str, Any],
        subset_queue_callback: callable,
        parent_task: Any,
        get_predicates_callback: callable
    ):
        """
        Initialize the filter orchestrator.

        Args:
            task_parameters: Task configuration dict (contains forced_backends, etc.)
            subset_queue_callback: Callback to queue subset strings for main thread application
            parent_task: Reference to parent FilterEngineTask (for cancellation checks)
            get_predicates_callback: Callable returning current predicates dict
                                     (called lazily during filter execution)

        ARCHITECTURE FIX 2026-01-16 (Winston):
        Callback pattern replaces passing current_predicates by value.
        This ensures predicates are fetched AFTER _initialize_current_predicates()
        has run, preventing empty predicates bug on distant PostgreSQL layers.
        """
        self.task_parameters = task_parameters
        self.subset_queue_callback = subset_queue_callback
        self.parent_task = parent_task
        self._get_predicates_callback = get_predicates_callback
        # Target layers found empty after their filter (PostgreSQL only, a subset
        # applied in place: without a subset queue); reported once per task by
        # report_empty_target_layers() instead of one WARNING per layer.
        self.empty_target_layers = []

        # Inject callbacks into task_parameters for backends to use
        self.task_parameters['_subset_queue_callback'] = subset_queue_callback
        self.task_parameters['_parent_task'] = parent_task

        logger.debug("FilterOrchestrator initialized with callback pattern (predicates fetched lazily)")

    def orchestrate_geometric_filter(
        self,
        layer: QgsVectorLayer,
        layer_provider_type: str,
        layer_props: Dict[str, Any],
        source_geometries: Dict[str, Any],
        expression_builder: Any
    ) -> bool:
        """
        Execute complete geometric filtering workflow on a single layer.

        This is the main entry point that:
        1. Validates layer is still valid
        2. Selects appropriate backend (respecting forced backends)
        3. Prepares source geometry for selected backend
        4. Builds filter expression via ExpressionBuilder
        5. Applies filter with fallback handling
        6. Manages subset string combination (REPLACE geometric, COMBINE attribute)

        Args:
            layer: QGIS vector layer to filter
            layer_provider_type: Original provider type ('postgresql', 'spatialite', 'ogr')
            layer_props: Layer metadata dict (table name, schema, geometry field, etc.)
            source_geometries: Dict mapping provider types to prepared source geometries
                               Keys: 'postgresql', 'spatialite', 'ogr'
                               Values: Geometry in appropriate format for each backend
            expression_builder: ExpressionBuilder instance for building filter expressions

        Returns:
            bool: True if filtering succeeded, False otherwise

        Raises:
            LayerInvalidError: If layer is invalid or deleted
            BackendNotAvailableError: If no backend can handle the layer
        """
        try:
            # ==========================================
            # 1. LAYER VALIDATION
            # ==========================================
            if not self._validate_layer(layer):
                return False

            # ==========================================
            # 2. BACKEND SELECTION
            # ==========================================
            effective_provider_type = layer_props.get("_effective_provider_type", layer_provider_type)
            is_postgresql_fallback = layer_props.get("_postgresql_fallback", False)

            # DIAGNOSTIC LOGS 2026-01-15: Trace predicates et backend selection
            logger.debug(f"🔍 orchestrate_geometric_filter: {name_of(layer)}")
            logger.debug(f"   effective_provider_type: {effective_provider_type}")
            logger.debug(f"   is_postgresql_fallback: {is_postgresql_fallback}")
            logger.debug(f"   source_geometries keys: {list(source_geometries.keys())}")

            # ARCHITECTURE FIX 2026-01-16: Récupérer prédicats dynamiquement via callback
            current_predicates = self._get_predicates_callback()
            logger.debug(f"   current_predicates (fetched via callback): {current_predicates}")

            # Validation robuste des prédicats
            if not current_predicates:
                logger.error("❌ No predicates available for layer: {}".format(name_of(layer)))
                logger.error("   Check TaskRunOrchestrator._initialize_current_predicates()")
                logger.error("   Callback returned empty predicates - aborting geometric filtering.")
                return False

            logger.debug(f"✓ Predicates loaded dynamically: {list(current_predicates.keys())}")

            if is_postgresql_fallback:
                logger.debug(f"Executing geometric filtering for {name_of(layer)} (PostgreSQL → OGR fallback)")
            else:
                logger.debug(f"Executing geometric filtering for {name_of(layer)} ({effective_provider_type})")

            # Check for forced backend
            backend, backend_name, geometry_provider = self._select_backend(
                layer,
                effective_provider_type
            )

            # ==========================================
            # 3. SOURCE GEOMETRY PREPARATION
            # ==========================================
            # FIX v4.1.2: Enhanced logging to diagnose geometry availability issues
            logger.debug(f"📦 SOURCE GEOMETRY CHECK for geometry_provider='{geometry_provider}':")
            for provider_key, geom_value in source_geometries.items():
                status = "✓ AVAILABLE" if geom_value else "✗ None"
                geom_info = ""
                if geom_value:
                    if hasattr(geom_value, 'name'):
                        geom_info = f" ({type(geom_value).__name__}: {geom_value.name()})"
                    elif isinstance(geom_value, str):
                        geom_info = f" (str, len={len(geom_value)}, preview='{geom_value[:50]}...')"
                    else:
                        geom_info = f" ({type(geom_value).__name__})"
                logger.debug(f"   {provider_key}: {status}{geom_info}")

            source_geom = source_geometries.get(geometry_provider)
            if not source_geom:
                logger.error(
                    f"❌ Failed to get source geometry for provider '{geometry_provider}' "
                    f"(backend: {backend_name}, layer: {name_of(layer)})"
                )
                logger.error(f"   Available providers: {[k for k, v in source_geometries.items() if v]}")
                logger.error("   💡 Check if prepare_*_source_geom() was called for this provider type")
                # FIX v4.1.2: Log to QGIS message panel for visibility
                QgsMessageLog.logMessage(
                    f"FilterMate: No source geometry for {geometry_provider} backend (layer: {name_of(layer)})",
                    "FilterMate", Qgis.MessageLevel.Critical
                )
                return False

            logger.debug(f"  ✓ Source geometry ready: {type(source_geom).__name__}")

            # ==========================================
            # 4. PRE-FILTER CLEANUP
            # ==========================================
            self._clean_corrupted_subsets(layer)

            # ==========================================
            # 5. EXPRESSION BUILDING
            # ==========================================
            logger.debug("=" * 80)
            logger.debug("🏗️ STEP 5: EXPRESSION BUILDING")
            logger.debug("=" * 80)
            logger.debug("   Calling expression_builder.build_backend_expression()...")
            logger.debug(f"   Backend: {backend_name}")
            logger.debug(f"   Layer: {name_of(layer)}")
            logger.debug(f"   Source geom type: {type(source_geom).__name__}")

            expression = expression_builder.build_backend_expression(
                backend=backend,
                layer_props=layer_props,
                source_geom=source_geom
            )

            logger.debug("=" * 80)
            logger.debug("✅ EXPRESSION BUILDING COMPLETE")
            logger.debug("=" * 80)

            if not expression or expression == OGR_FALLBACK_SENTINEL:
                # Try OGR fallback if primary backend failed, or hand the
                # layer over when the backend asks for it (2026-10-16: the
                # sentinel used to reach apply_filter(), which "FAILED" first)
                return self._try_fallback_backend(
                    layer=layer,
                    layer_props=layer_props,
                    backend_name=backend_name,
                    source_geometries=source_geometries,
                    expression_builder=expression_builder,
                    requested=bool(expression)
                )

            logger.debug(f"  ✓ Expression built: {len(expression)} chars")
            logger.debug(f"  → Expression preview: {expression[:200]}...")

            # DIAGNOSTIC 2026-01-19: Print expression for console visibility

            # ==========================================
            # 6. SUBSET STRING STRATEGY
            # ==========================================
            old_subset, combine_operator = self._determine_subset_strategy(layer)

            # ==========================================
            # 7. BACKEND EXECUTION
            # ==========================================
            # FIX v4.2.13: Enhanced logging before apply_filter for debugging PostgreSQL failures
            logger.debug("=" * 80)
            logger.debug("🎯 STEP 7: BACKEND EXECUTION")
            logger.debug("=" * 80)
            logger.debug(f"   Backend: {backend_name.upper()}")
            logger.debug(f"   Layer: {name_of(layer)}")
            logger.debug(f"   Expression length: {len(expression)} chars")
            logger.debug(f"   Old subset: {bool(old_subset)}")
            logger.debug(f"   Combine operator: {combine_operator}")

            # Log full expression for PostgreSQL debugging
            if backend_name == PROVIDER_POSTGRES:
                logger.debug("   📝 Full PostgreSQL expression:")
                logger.debug(f"   {expression}")

            result = backend.apply_filter(layer, expression, old_subset, combine_operator)

            logger.debug(f"   → apply_filter() result: {result}")
            if not result:
                logger.warning(f"   ❌ Backend {backend_name.upper()} FAILED for {name_of(layer)}")
            else:
                logger.debug(f"   ✓ Backend {backend_name.upper()} succeeded for {name_of(layer)}")

            logger.debug("=" * 80)

            # Collect warnings from backend
            self._collect_backend_warnings(backend)

            # ==========================================
            # 8. FALLBACK HANDLING
            # ==========================================
            if not result and backend_name in ('spatialite', 'postgresql'):
                return self._handle_backend_failure(
                    layer=layer,
                    layer_props=layer_props,
                    backend_name=backend_name,
                    source_geometries=source_geometries,
                    expression_builder=expression_builder,
                    old_subset=old_subset,
                    combine_operator=combine_operator
                )

            # ==========================================
            # 9. VALIDATION & LOGGING
            # ==========================================
            if result:
                self._log_filter_success(layer, backend_name)
                return True
            else:
                self._log_filter_failure(layer, backend_name)
                error_detail = getattr(backend, 'last_error', None) or f"Backend {backend_name} returned failure"
                raise BackendError(f"{name_of(layer)}: {mask_sensitive_text(str(error_detail))}")

        except BackendError:
            raise
        except Exception as e:
            QgsMessageLog.logMessage(
                f"orchestrate_geometric_filter EXCEPTION for {name_of(layer)}: {mask_sensitive_text(str(e))}",
                "FilterMate", Qgis.MessageLevel.Critical
            )
            logger.error(f"Error in orchestrate_geometric_filter for {name_of(layer)}: {e}", exc_info=True)
            raise BackendError(f"{name_of(layer)}: {mask_sensitive_text(str(e))}") from e

    # =====================================================================
    # PRIVATE HELPER METHODS
    # =====================================================================

    def _validate_layer(self, layer: QgsVectorLayer) -> bool:
        """
        Validate layer is still valid and accessible.

        Args:
            layer: Layer to validate

        Returns:
            bool: True if layer is valid, False otherwise
        """
        try:
            id_of(layer)
            layer_name = name_of(layer)

            if not layer.isValid():
                logger.error(f"Layer {layer_name} is not valid - skipping filtering")
                return False

            return True

        except (RuntimeError, AttributeError) as e:
            logger.error(f"Layer access error (C++ object may be deleted): {e}")
            return False

    def _select_backend(
        self,
        layer: QgsVectorLayer,
        effective_provider_type: str
    ) -> Tuple[Any, str, str]:
        """
        Select appropriate backend for this layer.

        Respects forced backends from task_parameters. Returns backend instance,
        backend name, and geometry provider type.

        Args:
            layer: Layer to filter
            effective_provider_type: Provider type (may be different from layer.providerType())

        Returns:
            Tuple[backend, backend_name, geometry_provider]:
                - backend: Backend instance
                - backend_name: Backend name ('postgresql', 'spatialite', 'ogr', 'memory')
                - geometry_provider: Geometry format needed (PROVIDER_POSTGRES, PROVIDER_SPATIALITE, PROVIDER_OGR)
        """
        # Check if backend is forced for this layer
        forced_backends = self.task_parameters.get('forced_backends', {})
        forced_backend = forced_backends.get(id_of(layer))

        if forced_backend:
            logger.debug(f"  ⚡ Using FORCED backend '{forced_backend}' for layer '{name_of(layer)}'")
            effective_provider_type = forced_backend

        # Get backend from factory
        backend = BackendFactory.get_backend(effective_provider_type, layer, self.task_parameters)
        backend_name = backend.get_backend_name().lower()

        logger.debug(f"_select_backend: {name_of(layer)} → backend={backend_name.upper()}")

        # Log if forced backend differs from actual backend
        if forced_backend and backend_name != forced_backend:
            logger.warning(
                f"  ⚠️ Forced backend '{forced_backend}' but got '{backend_name}' "
                "(backend may not support layer)"
            )
        else:
            logger.debug(f"  ✓ Using backend: {backend_name.upper()}")

        # Store actual backend for UI indicator
        if 'actual_backends' not in self.task_parameters:
            self.task_parameters['actual_backends'] = {}
        self.task_parameters['actual_backends'][id_of(layer)] = backend_name

        # Determine geometry provider based on backend type
        if backend_name == PROVIDER_SPATIALITE:
            geometry_provider = PROVIDER_SPATIALITE
            logger.debug("  → Backend is Spatialite - using WKT geometry format")
        elif backend_name == PROVIDER_OGR:
            geometry_provider = PROVIDER_OGR
            if effective_provider_type == PROVIDER_POSTGRES:
                logger.debug("  → Backend is OGR but provider is PostgreSQL - using OGR geometry format (fallback)")
            else:
                logger.debug("  → Backend is OGR - using QgsVectorLayer geometry format")
        elif backend_name == PROVIDER_POSTGRES:
            geometry_provider = PROVIDER_POSTGRES
            logger.debug("  → Backend is PostgreSQL - using SQL expression geometry format")
        elif backend_name == PROVIDER_MEMORY:
            geometry_provider = PROVIDER_OGR
            logger.debug("  → Backend is Memory - using OGR geometry format (QgsVectorLayer)")
        else:
            geometry_provider = effective_provider_type
            logger.warning(f"  → Unknown backend '{backend_name}' - using provider type {effective_provider_type}")

        return backend, backend_name, geometry_provider

    def _clean_corrupted_subsets(self, layer: QgsVectorLayer) -> None:
        """
        Clean corrupted subset strings containing invalid __source aliases.

        CRITICAL FIX 2026-01-18: Only clean TRULY corrupted subsets, not valid EXISTS expressions!
        Valid EXISTS format: EXISTS (SELECT 1 FROM "schema"."table" AS __source WHERE ...)
        Corrupted format: Partial/malformed expressions from failed operations.

        Args:
            layer: Layer to check and clean
        """
        current_subset = layer.subsetString()

        if not self._is_corrupted_subset(current_subset):
            return

        # If we reach here, it's a CORRUPTED expression with __source
        logger.warning(f"🧹 CLEANING corrupted subset on {name_of(layer)} BEFORE filtering")
        logger.warning(f"  → Corrupted subset found: '{current_subset[:100]}'...")
        logger.warning("  → Clearing it to prevent SQL errors (NOT a valid EXISTS expression)")

        # Queue subset clear for main thread application
        self.subset_queue_callback(layer, "")
        logger.debug(f"  ✓ Queued subset clear for {name_of(layer)} - ready for fresh filter")

    @staticmethod
    def _is_corrupted_subset(subset: Optional[str]) -> bool:
        """A subset holding ``__source`` without a well-formed EXISTS block (cleared by _clean_corrupted_subsets).

        Check if this is a VALID EXISTS expression (well-formed)
        Pattern: EXISTS (SELECT ... FROM ... AS __source WHERE ...)
        2026-09-13: the expression may be preceded by the source envelope
        prefilter ``("t"."geom" && (SELECT ... AS __source WHERE ...)) AND
        EXISTS (...)`` (PostgreSQL builder), so a well-formed EXISTS block
        anywhere in the subset is enough. Clearing such subsets queued an
        empty subset that was applied on the main thread AFTER the worker
        had set the new filter: every PostgreSQL target ended unfiltered.
        2026-11-24 (lot 7): a value may hold the text ``__source``
        (``"name" = '__source'``): only the code outside the single-quoted
        literals decides, so such a subset is kept.
        """
        if not subset or '__source' not in re.sub(r"'(?:''|[^'])*'", '', subset).lower():
            return False
        return not contains_well_formed_exists(subset)

    def _determine_subset_strategy(
        self,
        layer: QgsVectorLayer
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Determine whether to REPLACE or COMBINE existing subset string.

        Strategy:
        - NO OPERATOR (combination unchecked): REPLACE, whatever the subset
          (a key list of a previous step is returned with ``None``)
        - COMBINE under AND / OR / AND NOT: an attribute filter, the subset of a
          previous geometric filter (EXISTS, ST_*, __source) and the key list of a
          previous spatial step alike (2026-11-12, user decision, for AND / OR;
          2026-12-17 for AND NOT, ``(old) AND NOT (new)``)
        - REPLACE: If subset is a style/display expression (returns no boolean)
        - NO SUBSET: ``(None, operator)``; the backends write ``NOT (new)`` under AND NOT

        Args:
            layer: Layer with potential existing subset

        Returns:
            Tuple[old_subset, combine_operator]:
                - old_subset: Existing subset to combine with (or None to replace)
                - combine_operator: SQL operator ('AND', 'OR', 'AND NOT', or None)
        """
        old_subset = layer.subsetString() if layer.subsetString() != '' else None
        combine_operator = self._get_combine_operator()

        # 2026-11-12 (review): a corrupted subset is only QUEUED for clearing
        # (_clean_corrupted_subsets): the layer still returns it here. Holding
        # __source, it was taken for a geometric filter and combined under AND /
        # OR, and finished() applied "" then (corrupted) OR (new), which the
        # provider refuses. It is never kept: the layer counts as unfiltered.
        if self._is_corrupted_subset(old_subset):
            logger.debug(f"  → Corrupted subset on {name_of(layer)} queued for clearing: not combined")
            old_subset = None

        # Store combine operator in task params for cache validation
        self.task_parameters['_current_combine_operator'] = combine_operator

        if not old_subset:
            # 2026-11-12: the operator goes with no subset too: AND NOT on a
            # layer without a filter writes NOT (new) (combine_without_old_subset).
            return None, combine_operator

        old_subset_upper = old_subset.upper()

        # Check for geometric filter patterns
        is_geometric_filter = (
            '__source' in old_subset.lower() or
            'EXISTS (' in old_subset_upper or
            'EXISTS(' in old_subset_upper or
            any(pred in old_subset_upper for pred in [
                'ST_INTERSECTS', 'ST_CONTAINS', 'ST_WITHIN', 'ST_TOUCHES',
                'ST_OVERLAPS', 'ST_CROSSES', 'ST_DISJOINT', 'ST_EQUALS',
                'ST_DWITHIN', 'ST_COVERS', 'ST_COVEREDBY', 'ST_BUFFER'
            ])
        )

        # Check for FID-only filters from previous spatial steps
        # 2026-10-17: any key-list form a backend writes (see
        # _is_key_list_subset); it used to match "fid" only, so "cleabs" IN
        # (...) or "ogc_fid" IN (...) accumulated as an attribute filter.
        is_fid_only_filter = self._is_key_list_subset(layer, old_subset)

        # A style / display expression: one of the shapes these patterns name that
        # also returns no boolean (coalesce("nom", '') alone). 2026-11-12: the
        # patterns alone matched real filters (coalesce("nom", '') = 'route', which
        # the native SQLite translation writes; CASE WHEN ... THEN true), and the
        # display test alone matched any call or column without a comparison
        # ("actif", starts_with(...), regexp_match(...)): replaced without a word.
        is_style_expression = (
            any(pattern.search(old_subset) for pattern in _STYLE_PATTERNS)
            and _is_standalone_display_expression(old_subset)
        )

        # 2026-11-12 (review): a replaced subset went with no operator, and the
        # backends wrote the new selection itself: under AND NOT a second step
        # kept what it was asked to remove. AND NOT keeps excluding: a style
        # subset is replaced by ``NOT (new)`` (combine_without_old_subset), never
        # by ``new``.
        # 2026-12-17: AND NOT combines with a previous geometric filter too. It
        # started again from the whole layer, so the same two filters kept 89
        # polygons of a GeoPackage (a spatial predicate in its subset) and 23 of
        # the same layer as a Shapefile (a key list, which combined): what is
        # excluded is taken out of what is shown, whatever the format.
        and_not = (combine_operator or '').strip().upper() == 'AND NOT'

        # 2026-11-12 (user decision): a new geometric filter COMBINES with the
        # subset of a previous spatial step under AND / OR, as it does with an
        # attribute filter: (old) OR (new) is the union, (old) AND (new) the
        # intersection. They used to be replaced, OR and AND then kept the new
        # selection only. The combination is written at the top level, never
        # nested: each EXISTS keeps its own aliases (__source, __buffer), and the
        # temp objects the old subset reads (buffer tables, source selection MVs)
        # are not dropped by a later filter task: only by reset / unfilter, by
        # the session cleanup, and those of a canceled task when no subset in
        # place names them (FinishedHandler.handle_finished, _drop_deferred_views).
        combines = (combine_operator or '').strip().upper() in ('AND', 'OR', 'AND NOT')
        # 2026-11-12 (review): an OGC API - Features target cannot get a verified
        # (old) OR (keys) filter (apply_remote_spatial_filter refuses it): the
        # previous spatial filter is replaced under OR there, as before. AND
        # stays combined (the new keys are read through the previous filter).
        if combines and combine_operator.strip().upper() == 'OR' and self._provider_type(layer) == 'oapif':
            combines = False

        # Apply strategy
        if is_geometric_filter:
            logger.debug(f"🔄 Existing subset on {name_of(layer)} contains GEOMETRIC filter")
            logger.debug(f"  → Existing: '{old_subset[:100]}...'")
            if combines:
                logger.debug(f"  → Strategy: COMBINED with {combine_operator}")
                return old_subset, combine_operator
            logger.debug("  → Strategy: REPLACED (no combine operator)")
            return None, None

        elif is_fid_only_filter:
            logger.debug(f"🔄 Existing subset on {name_of(layer)} is FID filter from PREVIOUS spatial step")
            logger.debug(f"  → Existing: '{old_subset[:100]}...'")
            if combines:
                logger.debug(f"  → Strategy: COMBINED with {combine_operator}")
                return old_subset, combine_operator
            logger.debug("  → Strategy: REPLACED (no combine operator)")
            return old_subset, None  # combine_operator=None tells backend not to combine

        elif is_style_expression:
            logger.debug(f"🔄 Existing subset on {name_of(layer)} contains STYLE expression - will be REPLACED")
            logger.debug(f"  → Existing: '{old_subset[:100]}...'")
            logger.debug("  → Reason: Style expressions cause type mismatch errors")
            return None, (combine_operator if and_not else None)

        else:
            # Simple attribute filter - combine with new geometric filter
            logger.debug(f"✅ Existing subset on {name_of(layer)} is ATTRIBUTE filter - will be COMBINED")
            logger.debug(f"  → Existing: '{old_subset[:100]}...'")
            logger.debug("  → Reason: Preserving user's attribute filter with geometric filter")
            return old_subset, combine_operator

    @staticmethod
    def _provider_type(layer) -> str:
        """``layer.providerType()``, '' when it cannot be read."""
        try:
            provider = provider_key_of(layer)
        except Exception:  # nosec B110 - deleted layer / mock: no provider
            return ''
        return provider if isinstance(provider, str) else ''

    @staticmethod
    def _is_key_list_subset(layer, subset: str) -> bool:
        """Whether ``subset`` is the key list of a previous spatial step (2026-10-17).

        The key must be the feature id (``fid`` where it is no field, ``FID``,
        ``$id``: names_feature_id), one of the layer's primary-key fields or the
        stable key the OGR backend lists (filtermate_core.domain.stable_key, e.g.
        ``"cleabs"`` / ``"gml_id"`` on a web service, a unique ``"id"``), so a
        user filter such as ``"nature" IN ('Route', 'Chemin')`` stays an
        attribute filter.
        """
        text = (subset or '').strip()
        if text in _CONSTANT_SUBSETS:
            return True
        if re.match(r"^\s*(?:NOT\s*\(\s*)?\(?\s*\$id\s+IN\s*\(", text, re.IGNORECASE):
            return True
        match = _KEY_LIST_SUBSET_RE.match(text)
        if not match:
            return False
        try:
            from ...filtermate_core.domain.stable_key import names_feature_id
        except ImportError:  # loaded outside the plugin package (unit tests)
            from filtermate_core.domain.stable_key import names_feature_id
        keys, names = set(), []
        try:
            fields = layer.fields()
            names = [field.name() for field in fields]
            keys |= {fields.at(index).name().lower() for index in layer.primaryKeyAttributes()}
        except Exception:  # nosec B110 - no primary key info: "fid" only
            pass
        try:
            from ...adapters.qgis.source_capability_probe import stable_key_for_layer
            choice = stable_key_for_layer(layer, scan=False)  # verdicts already proven, no read here
            if choice.is_field:
                keys.add(choice.name.lower())
        except Exception:  # nosec B110 - no stable key: the declared key and "fid" only
            pass
        return match.group('name').lower() in keys or names_feature_id(match.group('name'), bool(match.group(1)), names)

    def _get_combine_operator(self) -> Optional[str]:
        """
        Get the logical operator for combining filters.

        2026-10-17: the task's operator for the target layers
        (ExpressionFacadeHandler.get_combine_operator: translated values
        normalized, None when the combine option is off = replace). This was a
        placeholder reading task_parameters['combine_operator'], a key nothing
        sets: every target was combined with AND whatever the user chose.

        Returns:
            str: 'AND', 'OR', 'AND NOT', or None
        """
        return self.parent_task._get_combine_operator()

    def _try_fallback_backend(
        self,
        layer: QgsVectorLayer,
        layer_props: Dict[str, Any],
        backend_name: str,
        source_geometries: Dict[str, Any],
        expression_builder: Any,
        requested: bool = False
    ) -> bool:
        """
        Try OGR backend when primary backend fails to build expression.

        This handles cases like:
        - Spatialite source geometry not available
        - PostgreSQL WKT too large for embedding
        - The backend asking for it (OGR_FALLBACK_SENTINEL): source WKT too
          large to inline, GeometryCollection, dynamic buffer expression

        Args:
            layer: Layer to filter
            layer_props: Layer metadata
            backend_name: Name of backend that failed
            source_geometries: Available source geometries
            expression_builder: ExpressionBuilder instance
            requested: True when the backend returned OGR_FALLBACK_SENTINEL
                (an expected hand-over, not a failure)

        Returns:
            bool: True if fallback succeeded, False otherwise
        """
        if backend_name not in ('spatialite', 'postgresql'):
            raise BackendError(
                f"{name_of(layer)}: {backend_name} expression building failed (no fallback for this backend)"
            )

        if requested:
            logger.info(f"{name_of(layer)}: {backend_name} hands the layer to the OGR backend (QGIS processing, exact)")
        else:
            logger.warning(f"⚠️ {backend_name.upper()} expression building failed for {name_of(layer)}")
            logger.warning("  → Attempting OGR fallback (QGIS processing)...")

        try:
            ogr_backend = BackendFactory.get_backend('ogr', layer, self.task_parameters)
            ogr_source_geom = source_geometries.get(PROVIDER_OGR)

            if not ogr_source_geom:
                logger.error("  ✗ OGR source geometry not available")
                raise BackendError(
                    f"{name_of(layer)}: {backend_name} expression failed, OGR fallback unavailable (no source geometry)"
                )

            ogr_expression = expression_builder.build_backend_expression(
                backend=ogr_backend,
                layer_props=layer_props,
                source_geom=ogr_source_geom
            )

            if not ogr_expression:
                logger.error("  ✗ Could not build OGR expression for fallback")
                raise BackendError(
                    f"{name_of(layer)}: {backend_name} expression failed, OGR fallback could not build expression"
                )

            logger.debug(f"  → OGR expression built: {ogr_expression[:100]}...")

            # Get subset strategy
            old_subset, combine_operator = self._determine_subset_strategy(layer)

            # Apply OGR filter
            result = ogr_backend.apply_filter(layer, ogr_expression, old_subset, combine_operator)

            self._collect_backend_warnings(ogr_backend)

            if result:
                logger.debug(f"✓ OGR fallback SUCCEEDED for {name_of(layer)}")
                self.task_parameters['actual_backends'][id_of(layer)] = 'ogr'
                return True
            else:
                ogr_error = getattr(ogr_backend, 'last_error', None) or "OGR fallback returned failure"
                logger.error(f"✗ OGR fallback also FAILED for {name_of(layer)}: {ogr_error}")
                raise BackendError(
                    f"{name_of(layer)}: {backend_name} expression failed, OGR fallback also failed: "
                    f"{mask_sensitive_text(str(ogr_error))}"
                )

        except BackendError:
            raise
        except Exception as e:
            logger.error(f"✗ OGR fallback exception: {e}", exc_info=True)
            raise BackendError(
                f"{name_of(layer)}: {backend_name} expression failed, OGR fallback exception: {mask_sensitive_text(str(e))}"
            ) from e

    def _handle_backend_failure(
        self,
        layer: QgsVectorLayer,
        layer_props: Dict[str, Any],
        backend_name: str,
        source_geometries: Dict[str, Any],
        expression_builder: Any,
        old_subset: Optional[str],
        combine_operator: Optional[str]
    ) -> bool:
        """
        Handle backend failure with intelligent OGR fallback.

        Triggers fallback for:
        - Forced backends that fail (layer may not support backend)
        - Spatialite failures (functions not available, geometry issues)
        - PostgreSQL failures (timeout, connection, SQL errors)

        Args:
            layer: Layer that failed to filter
            layer_props: Layer metadata
            backend_name: Name of backend that failed
            source_geometries: Available source geometries
            expression_builder: ExpressionBuilder instance
            old_subset: Existing subset string
            combine_operator: Combination operator

        Returns:
            bool: True if fallback succeeded, False otherwise
        """
        forced_backends = self.task_parameters.get('forced_backends', {})
        was_forced = id_of(layer) in forced_backends

        # Check if this is large PostgreSQL table (skip fallback)
        feature_count = layer.featureCount()
        if feature_count is None or feature_count < 0:
            feature_count = 0

        is_large_pg_table = (
            backend_name == PROVIDER_POSTGRES and
            provider_key_of(layer) == QGIS_PROVIDER_POSTGRES and
            feature_count > 100000
        )

        if is_large_pg_table:
            logger.error(f"⚠️ PostgreSQL query FAILED for large table {name_of(layer)} ({feature_count:,} features)")
            logger.error("  → OGR fallback is NOT available for tables > 100k features")
            logger.error("  → Solutions: Reduce source count, increase timeout, add spatial index")
            QgsMessageLog.logMessage(
                f"⚠️ {name_of(layer)}: PostgreSQL timeout on {feature_count:,} features",
                "FilterMate", Qgis.MessageLevel.Critical
            )
            raise BackendError(
                f"{name_of(layer)}: PostgreSQL failed on large table ({feature_count:,} features), "
                f"OGR fallback disabled for tables > 100k features"
            )

        # Log reason for fallback
        if was_forced:
            logger.warning(f"⚠️ {backend_name.upper()} backend FAILED for forced layer {name_of(layer)}")
        elif backend_name == PROVIDER_POSTGRES:
            logger.warning(f"⚠️ PostgreSQL backend FAILED for {name_of(layer)}")
            logger.warning("  → Query may have timed out or connection failed")
            # FIX v4.9.0: Capture the actual PostgreSQL provider error before it is lost
            try:
                provider = layer.dataProvider()
                if provider and hasattr(provider, 'error') and provider.error():
                    pg_err = mask_sensitive_text(provider.error().message())
                    if pg_err:
                        logger.error(f"  → PostgreSQL provider error: {pg_err}")
                        QgsMessageLog.logMessage(
                            f"FilterMate PostgreSQL error ({name_of(layer)}): {pg_err[:200]}",
                            "FilterMate", Qgis.MessageLevel.Critical
                        )
            except Exception as _err_diag:
                logger.debug(f"  → Could not read provider error: {_err_diag}")
        else:
            logger.warning(f"⚠️ {backend_name.upper()} backend FAILED for {name_of(layer)}")

        logger.warning("  → Attempting OGR fallback...")
        QgsMessageLog.logMessage(
            f"🔄 {name_of(layer)}: Attempting OGR fallback...",
            "FilterMate", Qgis.MessageLevel.Info
        )

        try:
            # FIX v4.9.0: Reload PostgreSQL layer before OGR fallback to reset any broken
            # connection state.  When a complex PostGIS EXISTS query fails, the QGIS
            # PostgreSQL provider leaves its internal connection in an aborted-transaction
            # state.  Calling reload() forces the provider to start a fresh connection,
            # so the subsequent setSubsetString() call in the OGR fallback can succeed.
            if provider_key_of(layer) == QGIS_PROVIDER_POSTGRES:
                try:
                    logger.debug(f"🔄 Reloading PostgreSQL layer '{name_of(layer)}' to reset connection state...")
                    layer.dataProvider().reloadData()
                    logger.debug("  ✓ Layer connection reset")
                except Exception as _reload_err:
                    logger.warning(f"  ⚠️ Could not reload layer (non-fatal): {_reload_err}")

            # Get OGR backend
            ogr_backend = BackendFactory.get_backend('ogr', layer, self.task_parameters, force_ogr=True)
            ogr_source_geom = source_geometries.get(PROVIDER_OGR)

            if not ogr_source_geom:
                logger.error("  ✗ OGR source geometry not available for fallback")
                raise BackendError(
                    f"{name_of(layer)}: {backend_name} failed, OGR fallback unavailable (no source geometry)"
                )

            # Build OGR expression
            ogr_expression = expression_builder.build_backend_expression(
                backend=ogr_backend,
                layer_props=layer_props,
                source_geom=ogr_source_geom
            )

            if not ogr_expression:
                logger.error("  ✗ Could not build OGR expression for fallback")
                raise BackendError(
                    f"{name_of(layer)}: {backend_name} failed, OGR fallback could not build expression"
                )

            logger.debug(f"  → OGR expression built: {ogr_expression[:100]}...")

            # Apply OGR filter
            ogr_backend._is_ogr_fallback = True  # Skip spurious cancellation checks
            result = ogr_backend.apply_filter(layer, ogr_expression, old_subset, combine_operator)

            self._collect_backend_warnings(ogr_backend)

            if result:
                logger.debug(f"✓ OGR fallback SUCCEEDED for {name_of(layer)}")
                QgsMessageLog.logMessage(
                    f"✓ OGR fallback SUCCEEDED for {name_of(layer)}",
                    "FilterMate", Qgis.MessageLevel.Info
                )
                self.task_parameters['actual_backends'][id_of(layer)] = 'ogr'
                return True
            else:
                ogr_error = getattr(ogr_backend, 'last_error', None) or "OGR fallback returned failure"
                logger.error(f"✗ OGR fallback also FAILED for {name_of(layer)}: {ogr_error}")
                QgsMessageLog.logMessage(
                    f"⚠️ OGR fallback FAILED for {name_of(layer)}: {mask_sensitive_text(str(ogr_error))}",
                    "FilterMate", Qgis.MessageLevel.Warning
                )
                raise BackendError(
                    f"{name_of(layer)}: {backend_name} failed, OGR fallback also failed: {mask_sensitive_text(str(ogr_error))}"
                )

        except BackendError:
            raise
        except Exception as e:
            logger.error(f"✗ OGR fallback exception: {e}", exc_info=True)
            QgsMessageLog.logMessage(
                f"⚠️ OGR fallback exception for {name_of(layer)}: {mask_sensitive_text(str(e))[:100]}",
                "FilterMate", Qgis.MessageLevel.Warning
            )
            raise BackendError(
                f"{name_of(layer)}: {backend_name} failed, OGR fallback exception: {mask_sensitive_text(str(e))}"
            ) from e

    def _collect_backend_warnings(self, backend: Any) -> None:
        """
        Collect user warnings from backend for display in finished().

        Args:
            backend: Backend instance that may have warnings
        """
        warnings = getattr(backend, 'user_warnings', None)
        if not isinstance(warnings, list) or not warnings:
            return
        if not hasattr(self.parent_task, 'backend_warnings'):
            self.parent_task.backend_warnings = []
        self.parent_task.backend_warnings.extend(warnings)
        # 2026-10-17: backend_warnings was read by nothing; warning_messages is
        # what the finished handler shows in the message bar.
        messages = getattr(self.parent_task, 'warning_messages', None)
        if isinstance(messages, list):
            messages.extend(w for w in warnings if w not in messages)
        backend.user_warnings = []

    def _log_filter_success(self, layer: QgsVectorLayer, backend_name: str) -> None:
        """
        Log successful filter application.

        Args:
            layer: Filtered layer
            backend_name: Backend that applied the filter
        """
        final_expression = layer.subsetString()

        # PERF 2026-09-12: no featureCount() here. On PostgreSQL it was a second
        # COUNT query per target layer (the subset is applied in this worker);
        # on Spatialite/OGR the subset is only queued for the main thread, so
        # the number was the unfiltered total and misled the reader
        # ("1,173,829 features after filter"). The completion handler reports
        # the real counts once the subsets are applied. No triggerRepaint()
        # from the worker either: the canvas is refreshed once at the end.
        logger.debug(f"✓ orchestrate_geometric_filter: {name_of(layer)} → backend returned SUCCESS")
        logger.debug(f"  - Subset string applied: {final_expression[:200] if final_expression else '(empty)'}")
        logger.debug(f"  - Layer is valid: {layer.isValid()}")
        logger.debug(f"  - Provider: {provider_key_of(layer)}")
        logger.debug(f"  - CRS: {layer.crs().authid()}")

        # Warn if no features after filtering. Only meaningful when the subset
        # is already applied: 2026-10-17, a task queues it for the main thread on
        # every backend (the layer still holds the previous one here); a LIMIT 1
        # probe stops at the first match instead of counting everything.
        if self.subset_queue_callback is None and provider_key_of(layer) == QGIS_PROVIDER_POSTGRES \
                and final_expression and not self._has_any_feature(layer):
            # 2026-09-14: one INFO line here; the task reports every empty
            # target in a single WARNING (7 identical warnings per cascade with
            # the centroid option were noise, the empty result is legitimate).
            self.empty_target_layers.append(name_of(layer))
            logger.info(
                f"{name_of(layer)} has no feature after filtering "
                f"(provider {backend_name}, expression length {len(final_expression)})"
            )

        logger.debug(f"✓ Successfully filtered {name_of(layer)} (counts are reported once the subsets are applied)")

    def report_empty_target_layers(self) -> None:
        """Log once, on the main thread, the target layers left empty by the filter."""
        names = list(self.empty_target_layers)
        self.empty_target_layers = []
        if not names:
            return
        shown = ", ".join(names[:8]) + (f" (+{len(names) - 8} more)" if len(names) > 8 else "")
        logger.warning(f"{len(names)} target layer(s) empty after filtering: {shown}")
        try:
            QgsMessageLog.logMessage(
                f"{len(names)} layer(s) with no feature after filtering: {shown}",
                "FilterMate", Qgis.MessageLevel.Warning
            )
        except Exception as exc:  # headless contexts
            logger.debug(f"QgsMessageLog unavailable: {exc}")

    @staticmethod
    def _has_any_feature(layer: QgsVectorLayer) -> bool:
        """True when the layer yields at least one feature under its current subset."""
        try:
            from qgis.core import QgsFeatureRequest
            request = QgsFeatureRequest()
            request.setFlags(QgsFeatureRequest.Flag.NoGeometry)
            request.setNoAttributes()
            request.setLimit(1)
            for _ in layer.getFeatures(request):
                return True
            return False
        except Exception as e:
            logger.debug(f"_has_any_feature probe failed for {name_of(layer)}: {e}")
            return True

    def _log_filter_failure(self, layer: QgsVectorLayer, backend_name: str) -> None:
        """
        Log filter application failure.

        Args:
            layer: Layer that failed to filter
            backend_name: Backend that failed
        """
        logger.error(f"✗ Backend returned FAILURE for {name_of(layer)}")
        logger.error("  - Check backend logs for details")

        QgsMessageLog.logMessage(
            f"orchestrate_geometric_filter ✗ {name_of(layer)} → backend returned FAILURE",
            "FilterMate", Qgis.MessageLevel.Warning
        )
