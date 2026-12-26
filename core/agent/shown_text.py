# -*- coding: utf-8 -*-
"""Words the agent shows: a text made safe for one line, and what is said when no undo point could be made.

Plain Python, no QGIS.
"""
NO_UNDO_POINT = "The undo point could not be made, so nothing was done."


def one_line(text: str, limit: int = 400) -> str:
    """``text`` safe to show: one line, short, nothing that reorders the text around it."""
    return " ".join("".join(char if char.isprintable() else " " for char in str(text)).split())[:limit]
