"""
Filter Expression Module

EPIC-1 Phase E3: Extracted from modules/tasks/filter_task.py

This module provides filter expression operations:
- Expression building and combination
- Expression sanitization and optimization
- Primary key formatting for SQL
- Expression combiners (AND, OR, NOT, REPLACE)

Used by FilterEngineTask for building complex filter expressions.

Author: FilterMate Team
Created: January 2026 (EPIC-1 Phase E3)
"""

# Expression builders
from .expression_builder import (  # noqa: F401
    build_feature_id_expression,
    build_combined_filter_expression,
)

# Expression sanitizers
try:
    from ...filtermate_core.filter.expression_sanitizer import (  # noqa: F401
        sanitize_subset_string,
        contains_well_formed_exists,
        optimize_duplicate_in_clauses,
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.filter.expression_sanitizer import (  # noqa: F401
        sanitize_subset_string,
        contains_well_formed_exists,
        optimize_duplicate_in_clauses,
    )

# PK formatters
try:
    from ...filtermate_core.filter.pk_formatter import (  # noqa: F401
        is_pk_numeric,
        format_pk_values_for_sql,
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.filter.pk_formatter import (  # noqa: F401
        is_pk_numeric,
        format_pk_values_for_sql,
    )

# Expression combiners
try:
    from ...filtermate_core.filter.expression_combiner import (  # noqa: F401
        apply_combine_operator,
        combine_with_old_subset,
        CombineOperator,
    )
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.filter.expression_combiner import (  # noqa: F401
        apply_combine_operator,
        combine_with_old_subset,
        CombineOperator,
    )

# Source filter builders (Phase E5)
from .source_filter_builder import (  # noqa: F401
    should_skip_source_subset,
    get_primary_key_field,
    get_source_table_name,
    extract_feature_ids,
    build_source_filter_inline,
    build_source_filter_with_mv,
    get_visible_feature_ids,
    get_source_wkt_and_srid,
    get_source_feature_count,
)

__all__ = [
    # Builders
    'build_feature_id_expression',
    'build_combined_filter_expression',
    # Sanitizers
    'sanitize_subset_string',
    'contains_well_formed_exists',
    'optimize_duplicate_in_clauses',
    # PK formatters
    'is_pk_numeric',
    'format_pk_values_for_sql',
    # Combiners
    'apply_combine_operator',
    'combine_with_old_subset',
    'CombineOperator',
    # Source filter builders (Phase E5)
    'should_skip_source_subset',
    'get_primary_key_field',
    'get_source_table_name',
    'extract_feature_ids',
    'build_source_filter_inline',
    'build_source_filter_with_mv',
    'get_visible_feature_ids',
    'get_source_wkt_and_srid',
    'get_source_feature_count',
]
