# -*- coding: utf-8 -*-
"""The ends of the buffer as they are shown: a word of the language of the user over the key the filter reads.

« Bouts du tampon : Round » was read in a French dock (audit of 23/12/2026, A9). The catalog of the filter options
keeps « Round », « Flat », « Square »: they are what the filter, the favorites and a project read
(``infrastructure.combo_keys``). Only what is shown is translated, as ``spatial_row.predicate_word`` does for a
predicate.
"""
from qgis.PyQt.QtCore import QCoreApplication


def _tr(text: str) -> str:
    return QCoreApplication.translate("Modules", text)


def end_cap_word(key: str) -> str:
    """An end of the buffer as it is shown. A key the catalog does not have is said as it is."""
    words = {  # written out: the catalogs are filled from the texts found here
        "Round": _tr("Round"), "Flat": _tr("Flat"), "Square": _tr("Square"),
    }
    return words.get(key) or key
