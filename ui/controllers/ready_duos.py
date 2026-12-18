# -*- coding: utf-8 -*-
"""« + »: the duos read in the links of the project, and the panels they make (``core/modules/ready_duos.py``).

Nothing is created, nor any link added to the project, before Add; the panels come in one save, and the first duo opens.
"""
from __future__ import annotations

import logging
from typing import Any, List, Sequence, Tuple

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer

from ...core.modules import model, ready_duos
from ...core.modules.duos import AGENT

logger = logging.getLogger("FilterMate.Modules")


def _tr(text: str) -> str:
    return QCoreApplication.translate("ReadyDuos", text)


def words(message: str) -> str:
    """A message of ``core/modules/ready_duos.py`` in the words of the user; itself when it is not one."""
    return {
        ready_duos.CHOOSE: _tr("Choose"),
        ready_duos.FIGURES: _tr("In figures"),
        ready_duos.COMPARED: _tr("Against the whole"),
        ready_duos.CARD: _tr("Card"),
        ready_duos.LIST: _tr("Results"),
        ready_duos.MEAN: _tr("{} (average)"),
        ready_duos.PER: _tr("{} per {}"),
        ready_duos.WHY_KEYS: _tr("Keys {}"),
        ready_duos.WHY_KEY: _tr("Key {}"),
        ready_duos.WHY_NEAR: _tr("No key: by the distance"),
        ready_duos.WHY_GUESSED: _tr("Guessed link: {}"),
        ready_duos.WHY_GUESSES: _tr("Guessed links: {}"),
        ready_duos.WHY_ALONE: _tr("No link with another layer"),
        ready_duos.NAME_MANY: _tr("{}, in {} duos"),
        ready_duos.NAME_NEAR: _tr("{} around what is kept in {}"),
        ready_duos.CARDS: _tr("{}: cards"),
        ready_duos.NEARBY: _tr("{} nearby"),
        "choice": _tr("choice"),
        "figures": _tr("figures"),
        "comparison": _tr("comparison"),
        "card": _tr("card"),
        "results": _tr("results"),
        "distance": _tr("distance"),
    }.get(message, message)


class ReadyDuos(QObject):
    """The page of « + » over the panels of the dock, for one ``ModulesController``."""

    def __init__(self, panels: Any) -> None:
        super().__init__(panels)
        self._panels = panels
        self.page: Any = None
        self._offers: List[ready_duos.Offer] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._read)

    def _view(self) -> Any:
        view = getattr(self._panels, "_view", None)
        return view if view is not None and view.on else None

    def showing(self) -> bool:
        return self.page is not None and not self.page.isHidden()

    def toggle(self) -> bool:
        """« + » pressed: the page, or the panels back. False when the dock has no row of tabs to put it under."""
        view = self._view()
        if view is None:
            return False
        if self.showing():
            self.close()
            return True
        if self.page is None:
            from ..widgets.ready_duos_page import ReadyDuosPage
            host = self._panels._dock.widget()
            self.page = ReadyDuosPage(host, view.row)
            self.page.added.connect(self._add)
            self.page.by_hand.connect(self._by_hand)
            self.page.to_agent.connect(self._to_agent)
            self.page.closed.connect(lambda: self._told(False))
            for row in (view.row, view.lower_row):
                row.chosen.connect(lambda _key: self.close())  # a tab, or AGENT: the panels are back
            view.row.left_creating = self.close  # a section opened by the agent, or the chain undone
        self._panels._flush_tabs()
        self.page.open_page(agent=AGENT in self._panels._dock._fm_sections._pages)
        self._told(True)
        self._timer.start()
        return True

    def _told(self, shown: bool) -> None:
        """« + » is pressed while its page is there, and the tab under it is not."""
        view = getattr(self._panels, "_view", None)
        if view is not None:
            view.row.set_creating(shown)

    def close(self) -> None:
        self._timer.stop()
        if self.page is not None:
            self.page.close_page()

    def _read(self) -> None:
        if not self.showing():
            return
        from ...adapters.modules import ready_duos as adapter
        project, layer = self._panels._project or QgsProject.instance(), getattr(self._panels._dock, "current_layer", None)
        try:
            current = layer.id() if layer is not None else ""
            self._offers = adapter.offers(project, current, modules=self._panels.modules())
        except Exception:  # « + » still builds a panel by hand, and asks the agent
            logger.warning("The duos of the project were not read", exc_info=True)
            self._offers = []
        def told(duos: Sequence[ready_duos.Duo]) -> List[Tuple[str, str, str]]:
            return [(duo.named(words), *duo.said(words)) for duo in duos]

        # A link to confirm: the card says what « Add » makes without it, then with it once its box is ticked.
        self.page.set_offers([(offer.named(words), offer.reason(words), told(offer.duos),
                               self._link_text(offer, project), told(offer.plain)) for offer in self._offers])

    @staticmethod
    def _link_text(offer: ready_duos.Offer, project: Any) -> str:
        """« Stops.district → Districts.name », one line for each link to confirm."""
        names = {link_id: project.mapLayer(link_id).name() for link in offer.links for link_id in (
            link.parent, link.child) if project.mapLayer(link_id) is not None}
        return "\n".join(f"{names.get(link.child, '')}.{link.child_field} → "
                         f"{names.get(link.parent, '')}.{link.parent_field}" for link in offer.links)

    def _add(self, rank: int, confirmed: bool) -> None:
        if not 0 <= rank < len(self._offers):
            return
        offer = self._offers[rank]
        try:
            self.create(offer.made(confirmed), offer.links if confirmed else ())
        except (model.ModuleError, ValueError, RuntimeError) as error:
            self.page.say(_tr("These panels could not be added: {}").format(error))
            return
        except Exception as error:  # a slot of Qt: nothing goes up to the error box of QGIS
            logger.warning("Ready duos: not added", exc_info=True)
            self.page.say(_tr("These panels could not be added: {}").format(error))
            return
        self.close()

    def create(self, duos: Sequence[ready_duos.Duo], found: Sequence[Any] = ()) -> List[str]:
        """The panels of ``duos`` in one save, the first pair open; ``found``: the links to add to the project first.

        Returns:
            The ids of the upper panels.

        Raises:
            model.ModuleError: The project cannot take them, or a filter runs.
        """
        from ...adapters.modules import ready_duos as adapter, store
        panels = self._panels
        project = panels._project or QgsProject.instance()
        if not store.writable(project):
            raise model.ModuleError(_tr("This project uses a newer custom panel format."))
        if panels._feedback is not None:
            raise model.ModuleError(_tr("Wait for filtering to finish."))
        if panels._closed or panels._loading:  # ``save`` would do nothing, and say nothing
            raise model.ModuleError(_tr("The panels are being rearranged."))
        layout = getattr(panels._dock, "_fm_layout_editor", None)
        if layout is not None and layout.editing and not layout.finish(say=True):
            raise model.ModuleError(_tr("The panels are being rearranged."))
        panels._flush_tabs()
        made = adapter.add_links(found, project)
        try:
            modules, uppers = adapter.panels(panels.modules(), duos, words, project)
            panels.save(modules)
        except Exception:
            adapter.drop_links(made, project)  # a link is written with its panels, or not at all
            raise
        key = model.section_key(uppers[0])
        panels._dock._fm_sections.open_section(key)
        panels.section_opened(key)
        return uppers

    def _by_hand(self) -> None:
        self.close()
        self._panels.edit_module()

    def _to_agent(self) -> None:
        """AGENT opens with the request written, not sent: a request costs the user something."""
        self.close()
        dock = self._panels._dock
        dock._fm_sections.open_top(AGENT, by_user=True)
        field = getattr(getattr(getattr(dock, "_agent_chat", None), "panel", None), "input", None)
        if field is not None and not field.text().strip():
            field.setText(_tr("Offer me duos of panels for this project: "))
            field.setFocus()

    def shutdown(self) -> None:
        self._timer.stop()
        view = getattr(self._panels, "_view", None)
        if view is not None:
            view.row.left_creating = None
        if self.page is not None:
            self._told(False)
            self.page.hide()
            self.page.deleteLater()
            self.page = None
