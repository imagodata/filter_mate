# -*- coding: utf-8 -*-
"""The lines of EXPORTING: those that are ticked are written, and nothing else.

Decided by the user on 24/12/2026 (« oui, seules les lignes cochées »). Export read the fields before, and ticked the
line of each one that held something: the projection and the styles always do, they came back at each export.

The format is the exception: nothing is written without one. The layers are ticked one by one in their list.
"""
from typing import Any, Dict, Mapping

FORMAT = "HAS_DATATYPE_TO_EXPORT"
LAYERS = "HAS_LAYERS_TO_EXPORT"
LINES = (FORMAT, "HAS_PROJECTION_TO_EXPORT", "HAS_STYLES_TO_EXPORT", "HAS_OUTPUT_FOLDER_TO_EXPORT", "HAS_ZIP_TO_EXPORT")
BATCH = {"HAS_OUTPUT_FOLDER_TO_EXPORT": "BATCH_OUTPUT_FOLDER", "HAS_ZIP_TO_EXPORT": "BATCH_ZIP"}  # of these lines only


def value_of(key: str) -> str:
    """The option that holds what the field of the line ``key`` shows."""
    return key[len("HAS_"):]


def none_ticked(exporting: Mapping[str, Any]) -> Dict[str, Any]:
    """The export options of a project FilterMate never saw: no line ticked, nothing of the project before. The format,
    the kind of styles and the projection stay: their field shows one, ticked or not."""
    fresh = dict(exporting)
    fresh.update({key: False for key in (LAYERS, *LINES, *BATCH.values())})
    fresh.update(LAYERS_TO_EXPORT=[], OUTPUT_FOLDER_TO_EXPORT="", ZIP_TO_EXPORT="")
    return fresh
