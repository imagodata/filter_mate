# -*- coding: utf-8 -*-
"""Enter in the field of an expression keeps what is typed (a QgsFieldExpressionWidget).

On Enter, the editable list of a QgsFieldExpressionWidget adds the text to its lines, which its model does not take:
the field showed no line, emptied, and Filter then ran with no expression. Here Enter is taken as a click out of the
field takes it: the widget is given the text (``setExpression``), and its ``fieldChanged`` tells the dock. Nothing is
filtered by it. Simon, 20/12/2026: « Corriger », for EXPLORING with « Filter directly » off; on, the dock filtered
what Enter validated and kept it already (ui/controllers/native_direct.py).

« Filter directly » watches the same line, installed later, so it sees Enter first: when it validates the expression
it keeps the text itself and this filter never sees the key.
"""
from __future__ import annotations

from typing import Any

from qgis.PyQt.QtCore import QEvent, QObject, Qt
from qgis.PyQt.QtWidgets import QComboBox

KEEPER = "fm_enter_keeps"  # a property of the line once it is watched: a dock set up again does not stack them


class EnterKeeps(QObject):
    """The event filter of the line of the list of ``field``."""

    def __init__(self, field: Any, line: Any) -> None:
        super().__init__(line)
        self._field = field

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802 - Qt name
        if event.type() != QEvent.Type.KeyPress or event.key() not in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return False
        try:
            self._field.setExpression(watched.text())
        except (AttributeError, RuntimeError):  # the field went away: Enter is the list's
            return False
        return True


def keep_typed_on_enter(field: Any) -> bool:
    """Enter in ``field`` keeps what is typed. Whether its list has a line to watch."""
    if field is None:
        return False
    for box in field.findChildren(QComboBox):
        line = box.lineEdit()
        if line is None:
            continue
        if not line.property(KEEPER):
            keeper = EnterKeeps(field, line)
            line.installEventFilter(keeper)
            line.setProperty(KEEPER, True)
            # The line is made by Qt: its Python wrapper goes as soon as nothing holds it, and with it the Python part
            # of its children, left as a bare QObject that filters nothing. The field, held by the dock, keeps it.
            field._fm_enter_keeps = keeper
        return True
    return False
