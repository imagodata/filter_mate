# -*- coding: utf-8 -*-
"""MD5 for the names and the cache keys FilterMate makes (a temporary table, a session, an expression)."""
import hashlib
import sys


def md5(data: bytes = b''):
    """``hashlib.md5(data)``, declared as not used for security where Python can hear it.

    A system in FIPS mode gives an MD5 only with ``usedforsecurity=False``. Python knows that keyword since 3.9: under
    3.8 (QGIS 3.22 on some systems) it raised TypeError and FilterMate did not start (2026-12-27).
    """
    if sys.version_info >= (3, 9):
        return hashlib.md5(data, usedforsecurity=False)
    return hashlib.md5(data)  # nosec B324
