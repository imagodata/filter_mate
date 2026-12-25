# -*- coding: utf-8 -*-
"""« Common settings », over the tree of CONFIGURATION: the language, the theme, the layout and the sections.

CONFIGURATION was a tree of 189 keys, and the four settings most people look for were four of them (audit of 23/12/2026,
A8). They are here in the words of the setup; the whole tree stays under them. A choice is applied as an edit of the
tree, or of « Layout ▸ », would be: nothing is kept here, what is shown is read again after every change.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QSettings, Qt, QTimer
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...core.agent import setup_wizard as wizard
from ...core.domain import layout_presets as presets
from .row_card import RowCard

logger = logging.getLogger("FilterMate")

FOLDED_KEY = "FilterMate/common_settings_folded"
SECTIONS = (("filtering", "FILTERING"), ("exporting", "EXPORTING"), ("agent", "AGENT"))  # names, not translated
LINES = ("language", "theme", "layout")
PATHS = {"language": wizard.LANGUAGE, "theme": wizard.THEME}


def _tr(text: str) -> str:
    return QCoreApplication.translate("SetupWizard", text)  # the words of the setup


class _Choice(QComboBox):
    """A list the wheel leaves alone: the page is scrolled over it."""

    def wheelEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        event.ignore()


class CommonSettings(RowCard):
    def __init__(self, dock: Any, parent: Any = None) -> None:
        super().__init__(parent)
        from ..layout.mockup_layout import fit_group
        self._dock = dock
        self.setObjectName("groupBox_common_settings")
        self.setProperty("fm_row_group", True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        for setter in ("setSaveCollapsedState", "setSaveCheckedState"):
            if hasattr(self, setter):
                getattr(self, setter)(False)
        body = QVBoxLayout(self)
        self.fields: Dict[str, _Choice] = {}
        self.names: Dict[str, QLabel] = {}
        self.lines: Dict[str, QWidget] = {}
        for key in LINES:
            line = self.lines[key] = QWidget(self)
            line.setObjectName("widget_common_" + key)
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            name = self.names[key] = QLabel(line)
            name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            name.setWordWrap(True)
            field = self.fields[key] = _Choice(line)
            field.setObjectName("comboBox_common_" + key)
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            field.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            field.activated.connect(lambda _index=0, which=key: self._chosen(which))
            name.setBuddy(field)
            row.addWidget(name, 2)
            row.addWidget(field, 3)
            body.addWidget(line)
        self.names["sections"] = QLabel(self)
        body.addWidget(self.names["sections"])
        boxes = QWidget(self)
        row = QHBoxLayout(boxes)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.boxes: Dict[str, QCheckBox] = {}
        for key, name in SECTIONS:
            box = self.boxes[key] = QCheckBox(name, boxes)
            box.setObjectName("checkBox_common_" + key)
            box.clicked.connect(lambda on=False, which=key: self._switched(which, on))
            row.addWidget(box)
        row.addStretch(1)
        body.addWidget(boxes)
        self.later = QLabel(self)  # AGENT was turned on or off, and the dock is still as it was
        self.later.setObjectName("label_common_later")
        self.later.setWordWrap(True)
        self.later.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.later.hide()
        body.addWidget(self.later)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.sync)
        self._say()
        fit_group(self)
        if hasattr(self, "setCollapsed"):
            self.setCollapsed(str(QSettings().value(FOLDED_KEY, "false")).lower() in ("true", "1"))
            self.collapsedStateChanged.connect(lambda folded: QSettings().setValue(FOLDED_KEY, bool(folded)))

    # --- its words -------------------------------------------------------------------------------

    def _say(self) -> None:
        """Every word, in the language of now; the lists are filled again."""
        self.setTitle(_tr("Common settings"))
        for key, text in (("language", _tr("Language")), ("theme", _tr("Theme")), ("layout", _tr("Layout")),
                          ("sections", _tr("Sections"))):
            self.names[key].setText(text)
        self.later.setText(_tr("AGENT comes or goes when QGIS restarts."))
        for key in LINES:
            self.fields[key].setAccessibleName(self.names[key].text())
        tips = {"filtering": _tr("Filter layers by the features selected in EXPLORING. Off: the source layer is chosen "
                                 "at the top of EXPLORING."),
                "exporting": _tr("Export layers to files (GeoPackage, Shapefile, KML...), QFieldCloud."),
                "agent": _tr("Filter from a sentence, with a FilterMate Cloud account. Without one, it keeps this setup.")}
        for key, box in self.boxes.items():
            box.setToolTip(tips[key])
        self._fill("language", self._languages())
        self._fill("theme", [("auto", _tr("As QGIS"), "", None), ("light", _tr("Light"), "", None),
                             ("dark", _tr("Dark"), "", None), ("default", _tr("FilterMate"), "", None)])

    @staticmethod
    def _languages() -> List[tuple]:
        """The 34 of config.default.json, each in its own language, in the order of their names."""
        from ..controllers.setup_wizard import LANGUAGE_NAMES
        return [("auto", _tr("As QGIS"), "", None)] + [
            (key, name, "", None) for key, name in sorted(LANGUAGE_NAMES.items(), key=lambda pair: pair[1].casefold())]

    def _layouts(self, now: str, movable: bool) -> List[tuple]:
        from ..layout.layout_preset import words
        from ..styles.mockup_design import plugin_is_dark
        from . import layout_icons
        dark = bool(plugin_is_dark(self))
        found = [(key, name, tip, layout_icons.icon(key, dark)) for key, (name, tip) in words().items()
                 if movable or key != presets.PANELS or now == key]
        if now not in [entry[0] for entry in found]:  # made by hand: it is said, and never chosen
            found.append((now, _tr("Custom"), _tr("Yours is none of these three: it stays as it is."), None))
        return found

    def _fill(self, key: str, entries: List[tuple]) -> None:
        field = self.fields[key]
        kept = field.currentData()
        field.blockSignals(True)
        field.clear()
        for value, text, tip, icon in entries:
            if icon is not None:
                field.addItem(icon, text, value)
            else:
                field.addItem(text, value)
            if tip:
                field.setItemData(field.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        if key == "layout":
            from . import layout_icons
            field.setIconSize(layout_icons.SIZE)
        field.setCurrentIndex(max(0, field.findData(kept)))
        field.blockSignals(False)

    # --- what they are now -----------------------------------------------------------------------

    @staticmethod
    def _values() -> Dict[str, Any]:
        from ...adapters.agent import plugin_settings
        return plugin_settings.current_values([*PATHS.values(), *wizard.SECTION_SWITCHES.values()])

    def _layout_now(self) -> Tuple[str, bool]:
        """The layout there is, and whether sections can leave the dock."""
        from ..layout import layout_preset
        return layout_preset.preset_now(self._dock), bool(layout_preset.place_of(getattr(self._dock, "_fm_panels", None)))

    def schedule(self) -> None:
        """Once the change under way is over."""
        self._timer.start()

    def sync(self) -> None:
        """Every field as the configuration and the dock are now; nothing is applied."""
        try:
            values = self._values()
            now, movable = self._layout_now()
        except (ImportError, RuntimeError):  # the dock or the configuration went away
            logger.debug("Common settings not read", exc_info=True)
            return
        for key, path in PATHS.items():
            field = self.fields[key]
            at = field.findData(values.get(path))
            if at != field.currentIndex() or at < 0:
                field.blockSignals(True)
                field.setCurrentIndex(at)  # -1, none shown: a value of the file this list does not know
                field.blockSignals(False)
        self._fill("layout", self._layouts(now, movable))
        self.fields["layout"].setCurrentIndex(self.fields["layout"].findData(now))
        self.fields["layout"].setToolTip(str(self.fields["layout"].currentData(Qt.ItemDataRole.ToolTipRole) or ""))
        for key, path in wizard.SECTION_SWITCHES.items():
            box = self.boxes[key]
            box.blockSignals(True)
            box.setChecked(wizard.read_switch(path, values.get(path, wizard.ABSENT)))
            box.blockSignals(False)
        pages = getattr(getattr(self._dock, "_fm_sections", None), "_pages", None)
        self.later.setVisible(pages is not None and ("agent" in pages) != self.boxes["agent"].isChecked())

    # --- a choice of the user --------------------------------------------------------------------

    def _chosen(self, key: str) -> None:
        value = self.fields[key].currentData()
        if key == "layout":
            view = getattr(getattr(self._dock, "_fm_sections", None), "view", None)
            ask = getattr(view, "ask_layout", None)
            if callable(ask) and value in presets.PLACES:
                ask(value)  # not during a layout session: it says why
            self.schedule()
            return
        self._apply({PATHS[key]: value})

    def _switched(self, key: str, on: bool) -> None:
        self._apply({wizard.SECTION_SWITCHES[key]: bool(on)})

    def _apply(self, values: Dict[str, Any]) -> None:
        from ...adapters.agent import plugin_settings
        now = plugin_settings.current_values(list(values))
        if all(now.get(path) == value and type(now.get(path)) is type(value) for path, value in values.items()):
            return
        # The manager of the dock itself, not the one AGENT gives its tools: there is none while AGENT is off.
        manager = getattr(self._dock, "_config_model_manager", None)
        try:
            if manager is None:
                raise RuntimeError("the FilterMate panel is not ready")
            manager.apply_settings(values)
        except RuntimeError as error:  # put back as it was
            logger.warning(f"Common settings: not applied: {error}")
            self._refused(_tr("Nothing changed: the settings could not be applied."))
        self.schedule()

    def _refused(self, text: str) -> None:
        from ...infrastructure.feedback import show_warning
        show_warning(text)

    # --- Qt ---------------------------------------------------------------------------------------

    def showEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().showEvent(event)
        self.sync()

    def changeEvent(self, event: Any) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if not getattr(self, "later", None):
            return  # still being made
        if event.type() == QEvent.Type.LanguageChange:
            self._say()
            self.schedule()
        elif event.type() == QEvent.Type.PaletteChange and self.isVisible():
            self.schedule()  # the pictures of the layouts are drawn for a light or a dark theme


def install(dock: Any, layout: Any) -> Optional[CommonSettings]:
    """The group at the top of ``layout``, the page of CONFIGURATION, and kept in ``dock.config_common``."""
    card = CommonSettings(dock, layout.parentWidget())
    layout.insertWidget(0, card)
    dock.config_common = card
    card.sync()
    return card
