"""
Task Builders Package

Builders extracted from FilterEngineTask as part of Phase E13.

Contains:
- SubsetStringBuilder: Build and manage subset strings
"""

try:
    from ....filtermate_core.tasks.builders.subset_string_builder import SubsetStringBuilder, SubsetRequest, CombineResult  # noqa: F401
except ImportError:  # loaded outside the plugin package (unit tests)
    from filtermate_core.tasks.builders.subset_string_builder import SubsetStringBuilder, SubsetRequest, CombineResult  # noqa: F401

__all__ = [
    'SubsetStringBuilder',
    'SubsetRequest',
    'CombineResult'
]
