# -*- coding: utf-8 -*-
"""A label and what it says, in one sentence of the language of the user.

« Places: Défiltrer », « Sur la carte: 24 », « Filters: Filtre appliqué » were read in a French dock (audit of
23/12/2026, A9): the title of a panel, of a row or of a layer was joined in code to a text with « : », the colon
glued the English way, where the catalogue writes « Places : Défiltrer » with a non-breaking space. The two parts
are now joined by one sentence of the catalogue, « {label}: {text} », that each language writes its own way.
"""
from typing import Any

from qgis.PyQt.QtCore import QCoreApplication

PATTERN = "{label}: {text}"


def _tr(text: str) -> str:
    return QCoreApplication.translate("FilterMate", text)


def labelled(label: Any, text: Any) -> str:
    """``label`` and what it says: « Places: Unfilter » in English, « Places : Défiltrer » in French."""
    pattern = _tr("{label}: {text}")
    if not isinstance(pattern, str) or "{label}" not in pattern or "{text}" not in pattern:
        pattern = PATTERN  # no catalogue (a unit test), or a translation that lost a name
    try:
        return pattern.format(label=label, text=text)
    except (KeyError, IndexError, ValueError):
        return PATTERN.format(label=label, text=text)
