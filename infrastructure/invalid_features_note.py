# -*- coding: utf-8 -*-
"""Once, a note that Processing skips the features with an invalid geometry (2026-12-24).

FilterMate carries the option « Invalid features filtering » of Processing into what it runs there
(``infrastructure/utils/processing_context.py``: an export, a filter of a file, a spatial index). Set to « Skip
(ignore) features with invalid geometries », the features left out are left out without a word. The default (« Stop
algorithm execution when a geometry is invalid ») says so when it happens, and « Do not filter » keeps them: nothing
to say of either.

Until this note a question stopped the start of QGIS, at each session, while the validation of the *digitizing*
(``qgis/digitizing/validate_geometries``) was on, and its « Yes » turned that validation off: another setting, that
neither the filters nor the exports read, named in the question by the label of the option of Processing. Nothing is
asked any more, and no setting of QGIS is written: one message in the bar of QGIS, the first time the panel opens
while the option is set so, with a button that opens the options of Processing; never again after that
(``SEEN_KEY``).
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Optional

logger = logging.getLogger("FilterMate")

SEEN_KEY = "FilterMate/invalid_features_note_seen"
OPTION = "FILTER_INVALID_GEOMETRIES"  # kept in ``Processing/Configuration/…``, absent at its default
# 0: « Do not filter (better performance) »; 2, the default: « Stop algorithm execution when a geometry is invalid »
SKIP = 1  # « Skip (ignore) features with invalid geometries »
OPTIONS_PAGE = "processingOptions"  # the page of Processing in the options of QGIS (processing/gui/ConfigDialog.py)
# What happens first, then where it is set: the bar of QGIS shows one line, the rest behind two small arrows
MESSAGE = ("Features with an invalid geometry are left out of what FilterMate exports, without notice: option "
           "« {option} » of Processing.")
OPTION_LABEL = "Invalid features filtering"  # as Processing names it, in its own catalogue


def _tr(text: str) -> str:
    from qgis.PyQt.QtCore import QCoreApplication
    return QCoreApplication.translate("FilterMate", text)


def _settings() -> Any:
    from qgis.core import QgsSettings
    return QgsSettings()


def skips() -> bool:
    """Whether what FilterMate runs in Processing skips the features with an invalid geometry: the option as
    Processing reads it for its contexts (``dataobjects.createContext``), those FilterMate carries to its workers
    (``capture_processing_settings``). Processing not loaded, or its options not read yet: none of its contexts
    skips (they stop on an invalid geometry, or check none), whatever its settings keep: nothing to say then."""
    try:
        from processing.core.ProcessingConfig import ProcessingConfig
        value: Any = ProcessingConfig.getSetting(getattr(ProcessingConfig, OPTION, OPTION))
    except Exception:
        return False
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return False  # None, or kept another way by a version of Processing: nothing said of what is not read
    try:
        return int(value) == SKIP
    except ValueError:
        return False


def option_label() -> str:
    """The name of the option as the options of QGIS show it, in the language of QGIS."""
    try:
        from qgis.PyQt.QtCore import QCoreApplication
        return QCoreApplication.translate("ProcessingConfig", OPTION_LABEL) or OPTION_LABEL
    except Exception:
        return OPTION_LABEL


def message() -> str:
    """The sentence of the note; in English when its translation lost the name of the option."""
    # Written out, not ``_tr(MESSAGE)``: the catalogues are filled from the text of the call (the same as MESSAGE)
    words = _tr("Features with an invalid geometry are left out of what FilterMate exports, without notice: option "
                "« {option} » of Processing.")
    return (words if "{option}" in words else MESSAGE).format(option=option_label())


def open_options(iface: Any) -> None:
    """The options of QGIS on the page of Processing, where the option is."""
    try:
        iface.showOptionsDialog(iface.mainWindow(), OPTIONS_PAGE)
    except Exception:  # an older signature, or no such page: the options, on the page they open on
        try:
            iface.showOptionsDialog()
        except Exception:
            logger.debug("The options of QGIS did not open", exc_info=True)


def _opener(iface: Any) -> Callable[..., None]:
    """The slot of the button of the note: the options of Processing. It holds ``iface`` alone, never the item of
    the bar nor the bar. A slot that holds its item is one cycle with it and its button (the item keeps its button,
    the button its slot, the slot its item) that nothing of Python holds once the note is pushed: the garbage
    collector empties the slot while QGIS still shows the button, and QGIS died at the click
    (tests/qgis_headless/check_invalid_features_note.py, 24/12/2026)."""
    def opened(*_args: Any) -> None:
        open_options(iface)
    return opened


def maybe_note(iface: Any, settings: Optional[Any] = None) -> bool:
    """The note in the message bar of QGIS when it is due: Processing skips the invalid features, and it was never
    said. Non blocking; no setting of QGIS is written. True when it was shown. Never raises: the panel opens anyway.
    """
    try:
        settings = settings if settings is not None else _settings()
        seen = settings.value(SEEN_KEY, False)
        if str(seen).lower() in ("true", "1") or not skips():
            return False
        from qgis.core import Qgis
        from qgis.PyQt.QtCore import QCoreApplication, Qt
        from qgis.PyQt.QtWidgets import QPushButton
        bar = iface.messageBar()
        item = bar.createMessage("FilterMate", message())
        button = QPushButton(QCoreApplication.translate("AgentPanel", "Open the settings"))
        button.setObjectName("pushButton_filtermate_processing_options")
        button.clicked.connect(_opener(iface))
        try:
            # Read, the note goes: the slot of its item, by Qt alone (no slot of Python holds the item), and queued:
            # once the options are closed and the click is over, never while its button is still in it
            button.clicked.connect(item.dismiss, Qt.ConnectionType.QueuedConnection)
        except Exception:  # an item without that slot: its cross closes it
            logger.debug("The note on the invalid features stays until its cross", exc_info=True)
        item.layout().addWidget(button)
        bar.pushWidget(item, Qgis.MessageLevel.Info, 0)  # until it is read: closed by its cross, or by its button
        settings.setValue(SEEN_KEY, True)
        logger.info("FilterMate: Processing skips the features with an invalid geometry; said once")
        return True
    except Exception:  # the bar gone, QGIS closing: nothing said, asked again at the next opening
        logger.debug("The note on the invalid features was not shown", exc_info=True)
        return False
