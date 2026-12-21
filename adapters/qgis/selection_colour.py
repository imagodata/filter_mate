# -*- coding: utf-8 -*-
"""The selection colour of a project that names none: the default one of QGIS, not white.

QGIS gives a new project the colour of its settings (yellow), but reads as opaque white a project file that names no
selection colour (one written by a tool, by a server), and writes that white into it at the next save. A selection
made by a panel is then drawn in white, on white symbols nobody sees it (reported on 21/12/2026).

Only opaque white is replaced, once by project: the project keeps a mark, so a white chosen by hand afterwards stays.
Nothing is asked of the user, and a project that had no change to save still has none.
"""
import logging

logger = logging.getLogger(__name__)

SCOPE, KEY = "FilterMate", "selection_colour_checked"
_SETTINGS = "qgis/default_selection_color_"
_YELLOW = (("red", 255), ("green", 255), ("blue", 0), ("alpha", 255))


def default_colour():
    """The selection colour QGIS gives a new project: Settings > Options > Canvas & Legend, else yellow."""
    from qgis.core import QgsSettings
    from qgis.PyQt.QtGui import QColor
    settings, parts = QgsSettings(), []
    for name, usual in _YELLOW:
        try:
            parts.append(max(0, min(255, int(settings.value(_SETTINGS + name, usual)))))
        except (TypeError, ValueError):
            parts.append(usual)
    return QColor(*parts)


def _white(colour) -> bool:
    return (colour.red(), colour.green(), colour.blue(), colour.alpha()) == (255, 255, 255, 255)


def restore(project, canvas=None) -> bool:
    """Give ``project`` the default colour of QGIS where it was read as opaque white. True when it was changed."""
    if not _white(project.selectionColor()) or project.readBoolEntry(SCOPE, KEY, False)[0]:
        return False
    colour = default_colour()
    if _white(colour):  # what the user set for every project
        return False
    dirty = project.isDirty()
    project.setSelectionColor(colour)
    project.writeEntry(SCOPE, KEY, True)
    project.setDirty(dirty)
    if canvas is not None:
        canvas.setSelectionColor(colour)
        canvas.refresh()
    logger.info("The project was read with a white selection colour: the default one of QGIS is used")
    return True


class SelectionColour:
    """``restore`` for the project open now and for each one read after, until ``close``."""

    def __init__(self, project, canvas) -> None:
        self._project, self._canvas = project, canvas
        project.readProject.connect(self._read)
        self._read()

    def _read(self, *_document) -> None:
        try:
            restore(self._project, self._canvas)
        except Exception:  # noqa: BLE001 - a colour never stops a project from opening
            logger.warning("The selection colour of the project was not checked", exc_info=True)

    def close(self) -> None:
        try:
            self._project.readProject.disconnect(self._read)
        except (RuntimeError, TypeError):  # the project went, or never connected
            pass
