# -*- coding: utf-8 -*-
"""The line of a list of one feature stays empty on its empty entry, where QGIS writes « NULL ».

The first selector of EXPLORING read « NULL » in every language while no feature was chosen (audit of 23/12/2026,
A9): the word QGIS shows for a value that is missing, here for « nothing chosen ». The lists of the custom panels
already leave that line empty (``PickControl._blank_null``); this one does the same for a ``QgsFeaturePickerWidget``
the dock owns, with an invitation in grey, and a name is typed at once, with nothing to erase first.

Only the text of the line changes, by program: the entry of the list, the feature of the picker and what is searched
stay as QGIS has them (the picker listens to what the user types, ``textEdited``, not to this). A text the user is
typing is never touched, « NULL » included.
"""
from typing import Any, Optional

from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtWidgets import QComboBox

_KEPT = "_fm_null_line"


def _null() -> Optional[str]:
    try:
        from qgis.core import QgsApplication
        null = QgsApplication.nullRepresentation()
    except (ImportError, AttributeError, RuntimeError):
        return None
    return null if isinstance(null, str) and null else None


class NullLine(QObject):
    """Empties the line of ``picker`` whenever QGIS writes its word for no value in it, and says ``invitation``."""

    def __init__(self, picker: Any, invitation: str = "") -> None:
        super().__init__(picker)
        combo = picker.findChild(QComboBox)
        self._edit = combo.lineEdit() if combo is not None else None
        self._later = QTimer(self)  # once QGIS is done writing: it puts the text back after it read its list
        self._later.setSingleShot(True)
        self._later.setInterval(0)
        self._later.timeout.connect(self.blank)
        if self._edit is None:
            return
        if invitation:
            self._edit.setPlaceholderText(invitation)
        self._edit.textChanged.connect(self._written)
        self.blank()

    def _written(self, text: str) -> None:
        if text and text == _null():
            self._later.start()

    def blank(self) -> None:
        """The line empty when it reads the word of QGIS for no value and the user is not typing it."""
        edit = self._edit
        try:
            if edit is None or (edit.hasFocus() and edit.isModified()):
                return
            null = _null()
            if null is not None and edit.text() == null:
                edit.clear()
        except RuntimeError:  # the picker went with its dock
            pass


def keep_empty(picker: Any, invitation: str = "") -> Optional[NullLine]:
    """The line of ``picker`` kept empty on its empty entry, once for the life of the picker.

    Args:
        picker: A ``QgsFeaturePickerWidget``.
        invitation: What its empty line says in grey.

    Returns:
        The guard, already there or made; None when the picker has no line to write in.
    """
    kept = getattr(picker, _KEPT, None)
    if isinstance(kept, NullLine):
        return kept
    try:
        guard = NullLine(picker, invitation)
    except (RuntimeError, TypeError, AttributeError):
        return None
    if guard._edit is None:
        return None
    try:
        setattr(picker, _KEPT, guard)
    except (AttributeError, TypeError):
        pass
    return guard
